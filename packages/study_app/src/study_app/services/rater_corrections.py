"""Admin-authorized rater correction workflow helpers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass
from typing import Any, Literal, cast
from uuid import UUID

import study_app.models as models
from sqlalchemy import desc
from sqlmodel import Session, select
from study_app.db import advisory_lock
from study_app.domain_errors import DomainBadRequestError, DomainConflictError, DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    AssignmentKind,
    AssignmentOwnershipEndReason,
    Case,
    ReviewerEligibilityStatus,
    StudyBlock,
    StudyRole,
    Task,
    TaskCorrectionStatus,
    TaskEventType,
    TaskFinal,
    TaskStatus,
    TaskStep,
    TaskTimerState,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TaskWorkKind,
    User,
)
from study_app.schemas_admin import (
    RaterCorrectionMutationResponse,
    RaterCorrectionOpenRequest,
)
from study_app.schemas_shared import normalize_required_reason
from study_app.schemas_workflow import TaskEditLeaseIdentity, TaskSubmitRequest, TaskTimerSnapshot
from study_app.services.block_planner_shared import block_planner_mutation_lock_key
from study_app.services.block_timing import reviewer_task_due_at
from study_app.services.events import log_task_event
from study_app.services.intake_lifecycle_lock import intake_lifecycle_lock
from study_app.services.secondary_workflow_lifecycle import (
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.services.study_clock import now as study_now
from study_app.services.task_edit_leases import (
    require_admitted_task_work_context,
    require_lease_validated_task_work_context,
)
from study_app.services.task_ownership import task_work_artifact_lock
from study_app.services.task_timer_events import (
    recompute_adjusted_active_seconds,
    record_artifact_timing_event,
)
from study_app.services.task_work_context import require_terminal_task_work_context
from study_app.services.transitions.common import (
    create_canonical_task_final,
    record_milestone_snapshot,
)
from study_app.services.workflow_common import sync_case_state
from study_app.services.workflow_drafts import replace_task_draft
from study_app.services.workflow_payloads import (
    normalize_workflow_owned_write_payload,
    validate_workflow_completion_payload,
)
from study_app.sqltypes import sql_attr

RATER_CORRECTION_KIND = "rater_correction"
_OPEN_CORRECTION_STATUSES = (TaskCorrectionStatus.OPEN.value,)
_SECONDARY_ROLES = {StudyRole.B, StudyRole.C, StudyRole.D}
LeaseValidationMode = Literal["live", "admitted"]
CorrectionProfile = Literal[
    "anes_a_non_subset",
    "anes_a_subset_evaluation",
    "secondary_utility",
    "secondary_efficiency",
]


@dataclass(frozen=True)
class _CorrectionSchema:
    request_model: type[Any]


def is_rater_correction_artifact(artifact: TaskWorkArtifact) -> bool:
    return str(getattr(artifact, "work_kind", "")) == TaskWorkKind.RATER_CORRECTION.value


def _require_correction_schema(*, secondary: bool) -> _CorrectionSchema:
    request_model = getattr(models, "TaskCorrectionRequest", None)
    missing: list[str] = []
    if request_model is None:
        missing.append("TaskCorrectionRequest")
    for model, field_names in (
        (TaskWorkArtifact, ("work_kind", "correction_request_id")),
        (TaskFinal, ("correction_request_id",)),
    ):
        missing.extend(
            f"{model.__name__}.{field_name}"
            for field_name in field_names
            if not hasattr(model, field_name)
        )
    if secondary and not hasattr(AssignmentDecision, "assignment_kind"):
        missing.append("AssignmentDecision.assignment_kind")
    if missing:
        raise DomainInvariantError(
            "Rater correction schema is not installed: " + ", ".join(missing)
        )
    request_model = cast(type[Any], request_model)
    return _CorrectionSchema(request_model=request_model)


def _normalize_reason(payload: RaterCorrectionOpenRequest | str) -> str:
    raw_reason = payload.reason if isinstance(payload, RaterCorrectionOpenRequest) else payload
    try:
        return str(normalize_required_reason(raw_reason))
    except ValueError as exc:
        raise DomainBadRequestError("Reason is required.") from exc


def _task_role(task: Task) -> StudyRole:
    return StudyRole(str(task.role))


@contextmanager
def _anes_a_planner_locks(
    session: Session,
    *,
    task: Task,
    block_ids: tuple[UUID | None, ...] = (),
) -> Iterator[None]:
    case = session.get(Case, task.case_id)
    candidate_block_ids = [case.block_id if case is not None else None, *block_ids]
    lock_block_ids = sorted({block_id for block_id in candidate_block_ids if block_id is not None})
    with ExitStack() as stack:
        for block_id in lock_block_ids:
            stack.enter_context(advisory_lock(session, block_planner_mutation_lock_key(block_id)))
        yield


@contextmanager
def anes_a_correction_lifecycle_lock(
    session: Session,
    *,
    task: Task,
    block_ids: tuple[UUID | None, ...] = (),
) -> Iterator[None]:
    if _task_role(task) != StudyRole.A:
        yield
        return
    with intake_lifecycle_lock(session):
        with _anes_a_planner_locks(session, task=task, block_ids=block_ids):
            yield


def _correction_task_step_for_profile(profile: CorrectionProfile) -> TaskStep:
    if profile == "anes_a_non_subset":
        return TaskStep.CHAT_EHR_CHART_REVIEW
    if profile == "secondary_efficiency":
        return TaskStep.EFFICIENCY_QUESTIONNAIRE
    return TaskStep.UTILITY_QUESTIONNAIRE


def _correction_timing_phase(role: StudyRole) -> str:
    return "initial_plan" if role == StudyRole.A else "task_plan"


def _anes_a_base_final_has_completed_utility_questionnaire(base_final: TaskFinal) -> bool:
    return validate_workflow_completion_payload(
        role=StudyRole.A,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        questionnaire_json=(
            dict(base_final.questionnaire_json)
            if isinstance(base_final.questionnaire_json, dict)
            else {}
        ),
    ).is_valid


def _correction_profile_for_base_final(
    *,
    role: StudyRole,
    case: Case,
    base_final: TaskFinal,
) -> CorrectionProfile:
    if role == StudyRole.D:
        return "secondary_efficiency"
    if role in {StudyRole.B, StudyRole.C}:
        return "secondary_utility"
    if role != StudyRole.A:
        raise DomainConflictError("Unsupported correction task role.")
    if case.subset_selected is True:
        if _anes_a_base_final_has_completed_utility_questionnaire(base_final):
            return "anes_a_subset_evaluation"
        raise DomainConflictError(
            "Anes-A correction cannot be opened because the base final is missing its "
            "required utility questionnaire."
        )
    if case.subset_selected is False:
        return "anes_a_non_subset"
    if _anes_a_base_final_has_completed_utility_questionnaire(base_final):
        return "anes_a_subset_evaluation"
    return "anes_a_non_subset"


def _correction_profile_for_request(
    session: Session,
    *,
    task: Task,
    request: Any,
) -> CorrectionProfile:
    case = session.get(Case, task.case_id)
    if case is None:
        raise DomainInvariantError("Correction task is missing its case.")
    base_final = session.get(TaskFinal, request.base_final_id)
    if base_final is None:
        raise DomainInvariantError("Correction request is missing its base final.")
    return _correction_profile_for_base_final(
        role=_task_role(task),
        case=case,
        base_final=base_final,
    )


def _latest_final_for_artifact(
    session: Session,
    *,
    artifact_id: UUID,
) -> TaskFinal | None:
    return session.exec(
        select(TaskFinal)
        .where(TaskFinal.task_work_artifact_id == artifact_id)
        .order_by(desc(sql_attr(TaskFinal.final_version)))
    ).first()


def _open_correction_request(session: Session, *, task: Task, schema: _CorrectionSchema):
    request_model = schema.request_model
    return session.exec(
        select(request_model).where(
            request_model.task_id == task.id,
            sql_attr(request_model.status).in_(_OPEN_CORRECTION_STATUSES),
        )
    ).first()


def _require_no_open_correction(
    session: Session,
    *,
    task: Task,
    schema: _CorrectionSchema,
) -> None:
    if _open_correction_request(session, task=task, schema=schema) is not None:
        raise DomainConflictError("Task already has an open rater correction.")


def has_blocking_downstream_for_anes_a(session: Session, *, task: Task) -> bool:
    if _task_role(task) != StudyRole.A:
        return False
    downstream_roles = (StudyRole.B, StudyRole.C, StudyRole.D)
    task_exists = session.exec(
        select(Task.id).where(
            Task.case_id == task.case_id,
            sql_attr(Task.role).in_(downstream_roles),
        )
    ).first()
    if task_exists is not None:
        return True
    assignment_exists = session.exec(
        select(AssignmentDecision.id).where(
            AssignmentDecision.case_id == task.case_id,
            sql_attr(AssignmentDecision.role).in_(downstream_roles),
            (sql_attr(AssignmentDecision.ownership_end_reason).is_(None))
            | (
                sql_attr(AssignmentDecision.ownership_end_reason)
                != AssignmentOwnershipEndReason.VOIDED
            ),
        )
    ).first()
    if assignment_exists is not None:
        return True
    artifact_exists = session.exec(
        select(TaskWorkArtifact.id).where(
            TaskWorkArtifact.case_id == task.case_id,
            sql_attr(TaskWorkArtifact.role).in_(downstream_roles),
        )
    ).first()
    if artifact_exists is not None:
        return True
    final_exists = session.exec(
        select(TaskFinal.id)
        .join(Task, sql_attr(Task.id) == sql_attr(TaskFinal.task_id))
        .where(
            Task.case_id == task.case_id,
            sql_attr(Task.role).in_(downstream_roles),
        )
    ).first()
    return final_exists is not None


def _next_correction_sequence(session: Session, *, task: Task, schema: _CorrectionSchema) -> int:
    request_model = schema.request_model
    latest = session.exec(
        select(request_model.sequence)
        .where(request_model.task_id == task.id)
        .order_by(desc(sql_attr(request_model.sequence)))
    ).first()
    return int(latest or 0) + 1


def _effective_block_and_due_at(
    session: Session,
    *,
    role: StudyRole,
    base_artifact: TaskWorkArtifact,
    opened_at,
) -> tuple[UUID | None, Any]:
    if role in _SECONDARY_ROLES:
        return base_artifact.attribution_block_id, reviewer_task_due_at(opened_at)

    from study_app.services.blocks import resolve_current_intake_context_block

    block = resolve_current_intake_context_block(session, now=opened_at)
    if block is None:
        block = session.get(StudyBlock, base_artifact.attribution_block_id)
    if block is not None:
        return block.id, block.end_at
    return base_artifact.attribution_block_id, None


def _sync_case_after_correction_mutation(
    session: Session,
    *,
    task: Task,
    role: StudyRole,
    effective_block_id: UUID | None = None,
) -> None:
    case = session.get(Case, task.case_id)
    if case is None:
        raise DomainInvariantError("Correction task is missing its case.")
    if role == StudyRole.A and effective_block_id is not None:
        case.block_id = effective_block_id
        session.add(case)
    sync_case_state(session, case=case)


def _seed_correction_artifact(
    session: Session,
    *,
    task: Task,
    owner_user_id: UUID,
    base_artifact: TaskWorkArtifact,
    base_final: TaskFinal,
    correction_request_id: UUID,
    correction_profile: CorrectionProfile,
) -> TaskWorkArtifact:
    now = study_now(session)
    artifact = TaskWorkArtifact(
        task_id=task.id,
        case_id=task.case_id,
        role=task.role,
        owner_user_id=owner_user_id,
        status=TaskWorkArtifactStatus.ACTIVE,
        attribution_block_id=base_artifact.attribution_block_id,
        resumed_from_artifact_id=base_artifact.id,
        task_step=_correction_task_step_for_profile(correction_profile),
        timer_state=TaskTimerState.NOT_STARTED,
        opened_at=now,
        assigned_at=now,
        final_version=base_final.final_version,
        created_at=now,
        updated_at=now,
    )
    artifact.work_kind = TaskWorkKind.RATER_CORRECTION
    artifact.correction_request_id = correction_request_id
    session.add(artifact)
    session.flush([artifact])
    return artifact


def _create_secondary_correction_assignment(
    session: Session,
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    owner_user_id: UUID,
    admin: User,
) -> AssignmentDecision:
    now = study_now(session)
    assignment = AssignmentDecision(
        case_id=task.case_id,
        role=task.role,
        assigned_user_id=owner_user_id,
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        assignment_block_id=artifact.attribution_block_id,
        decided_by_user_id=admin.id,
        decided_at=now,
        published_at=now,
        reviewer_eligibility_status=ReviewerEligibilityStatus.ATTESTED_ELIGIBLE,
        reviewer_eligibility_recorded_at=now,
        reviewer_eligibility_recorded_by_user_id=admin.id,
        reviewer_eligibility_note="Rater correction assigned to original submitter.",
        override_reason=RATER_CORRECTION_KIND,
        created_at=now,
        updated_at=now,
    )
    assignment.assignment_kind = AssignmentKind.RATER_CORRECTION
    session.add(assignment)
    session.flush([assignment])
    artifact.current_assignment_id = assignment.id
    artifact.created_by_assignment_id = assignment.id
    task.current_assignment_decision_id = assignment.id
    session.add(artifact)
    session.add(task)
    return assignment


def open_rater_correction(
    session: Session,
    *,
    task: Task,
    admin: User,
    payload: RaterCorrectionOpenRequest,
) -> RaterCorrectionMutationResponse:
    reason = _normalize_reason(payload)
    role = _task_role(task)
    if role == StudyRole.A:
        with intake_lifecycle_lock(session):
            return _open_rater_correction_after_intake_lock(
                session,
                task=task,
                admin=admin,
                reason=reason,
                role=role,
            )
    return _open_rater_correction_after_intake_lock(
        session,
        task=task,
        admin=admin,
        reason=reason,
        role=role,
    )


def _open_rater_correction_after_intake_lock(
    session: Session,
    *,
    task: Task,
    admin: User,
    reason: str,
    role: StudyRole,
) -> RaterCorrectionMutationResponse:
    schema = _require_correction_schema(secondary=role in _SECONDARY_ROLES)
    _require_no_open_correction(session, task=task, schema=schema)
    work = require_terminal_task_work_context(session, task=task, actor=admin)
    base_artifact = work.artifact
    base_final = _latest_final_for_artifact(session, artifact_id=base_artifact.id)
    if base_final is None:
        raise DomainConflictError("Rater correction requires a canonical task final.")
    now = study_now(session)
    effective_block_id, due_at = _effective_block_and_due_at(
        session,
        role=role,
        base_artifact=base_artifact,
        opened_at=now,
    )
    lock_context = (
        _anes_a_planner_locks(
            session,
            task=task,
            block_ids=(base_artifact.attribution_block_id, effective_block_id),
        )
        if role == StudyRole.A
        else nullcontext()
    )
    with lock_context:
        if role == StudyRole.A and has_blocking_downstream_for_anes_a(session, task=task):
            raise DomainConflictError(
                "Anes-A correction is blocked because downstream B/C/D work exists."
            )
        return _create_open_rater_correction(
            session,
            task=task,
            admin=admin,
            reason=reason,
            role=role,
            schema=schema,
            base_artifact=base_artifact,
            base_final=base_final,
            now=now,
            effective_block_id=effective_block_id,
            due_at=due_at,
        )


def _create_open_rater_correction(
    session: Session,
    *,
    task: Task,
    admin: User,
    reason: str,
    role: StudyRole,
    schema: _CorrectionSchema,
    base_artifact: TaskWorkArtifact,
    base_final: TaskFinal,
    now,
    effective_block_id: UUID | None,
    due_at,
) -> RaterCorrectionMutationResponse:
    case = session.get(Case, task.case_id)
    if case is None:
        raise DomainInvariantError("Correction task is missing its case.")
    correction_profile = _correction_profile_for_base_final(
        role=role,
        case=case,
        base_final=base_final,
    )
    request = schema.request_model(
        task_id=task.id,
        case_id=task.case_id,
        role=task.role,
        status=TaskCorrectionStatus.OPEN,
        sequence=_next_correction_sequence(session, task=task, schema=schema),
        requested_by_user_id=admin.id,
        assigned_to_user_id=base_final.submitted_by_user_id,
        base_final_id=base_final.id,
        base_artifact_id=base_artifact.id,
        effective_planning_block_id=effective_block_id,
        reason=reason,
        opened_at=now,
        created_at=now,
        updated_at=now,
    )
    session.add(request)
    session.flush([request])
    with task_work_artifact_lock(session, task=task):
        artifact = _seed_correction_artifact(
            session,
            task=task,
            owner_user_id=base_final.submitted_by_user_id,
            base_artifact=base_artifact,
            base_final=base_final,
            correction_request_id=request.id,
            correction_profile=correction_profile,
        )
        request.correction_artifact_id = artifact.id
        artifact.attribution_block_id = effective_block_id or artifact.attribution_block_id
        task.assignee_user_id = base_final.submitted_by_user_id
        task.status = TaskStatus.TASK_ASSIGNED
        task.due_at = due_at
        task.current_work_artifact_id = artifact.id
        task.updated_at = now
        assignment = None
        if role in _SECONDARY_ROLES:
            assignment = _create_secondary_correction_assignment(
                session,
                task=task,
                artifact=artifact,
                owner_user_id=base_final.submitted_by_user_id,
                admin=admin,
            )
        session.add(task)
        session.add(request)
        draft = replace_task_draft(
            session,
            work=require_lease_free_correction_work(
                task=task,
                artifact=artifact,
                actor=None,
                assignment=assignment,
            ),
            plan_text=base_final.plan_text,
            form_json=base_final.form_json,
            questionnaire_json=base_final.questionnaire_json,
        )
        session.add(draft)
        _sync_case_after_correction_mutation(
            session,
            task=task,
            role=role,
            effective_block_id=effective_block_id,
        )
    log_task_event(
        session,
        task_id=task.id,
        event_type=TaskEventType.TASK_REOPENED,
        actor_user_id=admin.id,
        task_work_artifact_id=artifact.id,
        payload={"reason": reason, "correction_request_id": str(request.id)},
        occurred_at=now,
    )
    return RaterCorrectionMutationResponse(
        status=TaskCorrectionStatus.OPEN.value,
        task_uuid=task.id,
        correction_request_id=request.id,
        task_work_artifact_id=artifact.id,
    )


def require_lease_free_correction_work(
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    actor: User | None,
    assignment: AssignmentDecision | None,
):
    from study_app.services.task_work_context import TaskWorkContext

    return TaskWorkContext(task=task, artifact=artifact, actor=actor, assignment=assignment)


def _require_open_correction_for_artifact(
    session: Session,
    *,
    task: Task,
    artifact: TaskWorkArtifact,
) -> Any:
    schema = _require_correction_schema(secondary=_task_role(task) in _SECONDARY_ROLES)
    request = _open_correction_request(session, task=task, schema=schema)
    if request is None or getattr(request, "correction_artifact_id", None) != artifact.id:
        raise DomainConflictError("Task does not have an open rater correction.")
    if getattr(artifact, "correction_request_id", None) != request.id:
        raise DomainInvariantError("Correction artifact does not match correction request.")
    return request


def submit_rater_correction(
    session: Session,
    *,
    task: Task,
    actor: User,
    payload: TaskSubmitRequest,
) -> RaterCorrectionMutationResponse:
    return _submit_rater_correction_with_goal_reconciliation(
        session,
        task=task,
        actor=actor,
        payload=payload,
        validate_draft_version=True,
        lease_validation_mode="live",
    )


def submit_rater_correction_from_terminal_command(
    session: Session,
    *,
    task: Task,
    actor: User,
    lease_identity: TaskEditLeaseIdentity,
    expected_base_final_version: int,
    plan_text: str,
    form_json: dict[str, object],
    questionnaire_json: dict[str, object],
    self_reported_inactive_seconds: int = 0,
    timer_snapshot: TaskTimerSnapshot | None = None,
    lease_validation_mode: LeaseValidationMode = "live",
) -> RaterCorrectionMutationResponse:
    payload = TaskSubmitRequest(
        lease_identity=lease_identity,
        draft_version=0,
        base_final_version=expected_base_final_version,
        plan_text=plan_text,
        form_json=form_json,
        questionnaire_json=questionnaire_json,
        self_reported_inactive_seconds=self_reported_inactive_seconds,
        timer_snapshot=timer_snapshot,
    )
    return _submit_rater_correction_with_goal_reconciliation(
        session,
        task=task,
        actor=actor,
        payload=payload,
        validate_draft_version=False,
        lease_validation_mode=lease_validation_mode,
    )


def _submit_rater_correction_with_goal_reconciliation(
    session: Session,
    *,
    task: Task,
    actor: User,
    payload: TaskSubmitRequest,
    validate_draft_version: bool,
    lease_validation_mode: LeaseValidationMode,
) -> RaterCorrectionMutationResponse:
    role = _task_role(task)

    def submit_and_reconcile() -> RaterCorrectionMutationResponse:
        result = _submit_rater_correction_impl(
            session,
            task=task,
            actor=actor,
            payload=payload,
            validate_draft_version=validate_draft_version,
            lease_validation_mode=lease_validation_mode,
        )
        from study_app.services.study_goals import reconcile_study_goal_milestones

        reconcile_study_goal_milestones(
            session,
            source=f"correction_completed:{role.value}",
            actor_user_id=actor.id,
        )
        return result

    if role == StudyRole.A:
        with intake_lifecycle_lock(session):
            return submit_and_reconcile()
    return submit_and_reconcile()


def _require_correction_work_context_for_lease(
    session: Session,
    *,
    task: Task,
    actor: User,
    identity: TaskEditLeaseIdentity,
    lease_validation_mode: LeaseValidationMode,
):
    if lease_validation_mode == "admitted":
        return require_admitted_task_work_context(
            session,
            task=task,
            actor=actor,
            identity=identity,
            permission_message="Only the assigned rater may submit this correction.",
            locked_message="Completed corrections may not be submitted again.",
        )
    return require_lease_validated_task_work_context(
        session,
        task=task,
        actor=actor,
        identity=identity,
        permission_message="Only the assigned rater may submit this correction.",
        locked_message="Completed corrections may not be submitted again.",
    )


def _submit_rater_correction_impl(
    session: Session,
    *,
    task: Task,
    actor: User,
    payload: TaskSubmitRequest,
    validate_draft_version: bool,
    lease_validation_mode: LeaseValidationMode,
) -> RaterCorrectionMutationResponse:
    work = _require_correction_work_context_for_lease(
        session,
        task=task,
        actor=actor,
        identity=payload.lease_identity,
        lease_validation_mode=lease_validation_mode,
    )
    request = _require_open_correction_for_artifact(
        session,
        task=task,
        artifact=work.artifact,
    )
    artifact = work.artifact
    if not is_rater_correction_artifact(artifact):
        raise DomainConflictError("Task is not open for rater correction.")
    if validate_draft_version and payload.draft_version != artifact.draft_version:
        raise DomainConflictError("Draft version conflict.")
    if payload.base_final_version != artifact.final_version:
        raise DomainConflictError("Base final version conflict.")
    if not payload.plan_text.strip():
        raise DomainConflictError("Written anesthetic plan is required.")
    role = _task_role(task)
    correction_profile = _correction_profile_for_request(
        session,
        task=task,
        request=request,
    )
    expected_task_step = _correction_task_step_for_profile(correction_profile)
    if artifact.task_step != expected_task_step:
        raise DomainConflictError("Correction is not ready to submit.")
    write_result = normalize_workflow_owned_write_payload(
        role=task.role,
        task_step=artifact.task_step,
        form_json=payload.form_json,
        questionnaire_json=payload.questionnaire_json,
    )
    blocking_messages = write_result.blocking_messages()
    if blocking_messages:
        raise DomainConflictError(" ".join(blocking_messages))
    completion_result = validate_workflow_completion_payload(
        role=task.role,
        task_step=artifact.task_step,
        questionnaire_json=write_result.normalized.questionnaire_json,
    )
    if not completion_result.is_valid:
        raise DomainConflictError(" ".join(completion_result.messages()))
    now = study_now(session)
    with work.mutation(session, require_active=True):
        artifact.questionnaire_started_at = artifact.questionnaire_started_at or now
        record_milestone_snapshot(
            artifact,
            milestone_key="questionnaire_started",
            occurred_at=artifact.questionnaire_started_at,
            snapshot=payload.timer_snapshot,
        )
        artifact.submitted_at = now
        artifact.locked_at = now
        record_milestone_snapshot(
            artifact,
            milestone_key="submitted",
            occurred_at=artifact.submitted_at,
            snapshot=payload.timer_snapshot,
        )
        record_milestone_snapshot(
            artifact,
            milestone_key="task_locked",
            occurred_at=artifact.locked_at,
            snapshot=payload.timer_snapshot,
        )
        artifact.task_step = TaskStep.SUBMITTED
        artifact.final_version += 1
        artifact.self_reported_inactive_seconds = payload.self_reported_inactive_seconds
        recompute_adjusted_active_seconds(artifact)
        artifact.updated_at = now
        record_artifact_timing_event(
            session,
            task_id=task.id,
            work_item=artifact,
            event_type=TaskEventType.PLAN_COMPLETED,
            actor_user_id=actor.id,
            payload={"phase": _correction_timing_phase(role)},
            occurred_at=now,
        )
        closeout_snapshot = work.close_for_submission(
            session,
            timer_snapshot=payload.timer_snapshot,
            occurred_at=now,
        )
        record_artifact_timing_event(
            session,
            task_id=task.id,
            work_item=artifact,
            event_type=TaskEventType.TASK_PAUSED,
            actor_user_id=actor.id,
            payload={
                "raw_elapsed_seconds": closeout_snapshot.raw_elapsed_seconds,
                "system_active_seconds": closeout_snapshot.system_active_seconds,
                "metadata": {"reason": "rater_correction_submitted"},
            },
            occurred_at=now,
        )
        final = create_canonical_task_final(
            task=task,
            artifact=artifact,
            actor_user_id=actor.id,
            plan_text=payload.plan_text,
            form_json=write_result.normalized.form_json,
            questionnaire_json=write_result.normalized.questionnaire_json,
            submitted_at=now,
            updated_at=now,
            lock_reason=RATER_CORRECTION_KIND,
            supersedes_final_id=getattr(request, "base_final_id", None),
        )
        final.correction_request_id = request.id
        session.add(final)
        session.flush([final])
        request.status = TaskCorrectionStatus.SUBMITTED
        request.submitted_at = now
        request.submitted_final_id = final.id
        request.updated_at = now
        session.add(request)
        log_task_event(
            session,
            task_id=task.id,
            event_type=TaskEventType.QUESTIONNAIRE_SUBMITTED,
            actor_user_id=actor.id,
            task_work_artifact_id=artifact.id,
            payload={"correction_request_id": str(request.id)},
            occurred_at=now,
        )
        record_artifact_timing_event(
            session,
            task_id=task.id,
            work_item=artifact,
            event_type=TaskEventType.TASK_LOCKED,
            actor_user_id=actor.id,
            payload={"correction_request_id": str(request.id)},
            occurred_at=now,
        )
        _sync_case_after_correction_mutation(session, task=task, role=role)
        if role in _SECONDARY_ROLES:
            refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))
    return RaterCorrectionMutationResponse(
        status=TaskCorrectionStatus.SUBMITTED.value,
        task_uuid=task.id,
        correction_request_id=request.id,
        task_work_artifact_id=artifact.id,
        final_version=final.final_version,
    )


def cancel_rater_correction(
    session: Session,
    *,
    task: Task,
    admin: User,
    reason: str,
) -> RaterCorrectionMutationResponse:
    normalized_reason = _normalize_reason(reason)
    role = _task_role(task)
    if role == StudyRole.A:
        with intake_lifecycle_lock(session):
            return _cancel_rater_correction_after_intake_lock(
                session,
                task=task,
                admin=admin,
                normalized_reason=normalized_reason,
                role=role,
            )
    return _cancel_rater_correction_after_intake_lock(
        session,
        task=task,
        admin=admin,
        normalized_reason=normalized_reason,
        role=role,
    )


def _cancel_rater_correction_after_intake_lock(
    session: Session,
    *,
    task: Task,
    admin: User,
    normalized_reason: str,
    role: StudyRole,
) -> RaterCorrectionMutationResponse:
    schema = _require_correction_schema(secondary=role in _SECONDARY_ROLES)
    request = _open_correction_request(session, task=task, schema=schema)
    if request is None:
        raise DomainConflictError("Task does not have an open rater correction.")
    artifact = session.get(TaskWorkArtifact, request.correction_artifact_id)
    if artifact is None:
        raise DomainInvariantError("Correction artifact is missing.")
    base_artifact = session.get(TaskWorkArtifact, request.base_artifact_id)
    if base_artifact is None:
        raise DomainInvariantError("Correction base artifact is missing.")
    lock_context = (
        _anes_a_planner_locks(
            session,
            task=task,
            block_ids=(
                base_artifact.attribution_block_id,
                getattr(request, "effective_planning_block_id", None),
            ),
        )
        if role == StudyRole.A
        else nullcontext()
    )
    now = study_now(session)
    with lock_context:
        with task_work_artifact_lock(session, task=task):
            if task.current_assignment_decision_id is not None:
                assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
                if assignment is not None:
                    assignment.ownership_ended_at = now
                    assignment.ownership_end_reason = AssignmentOwnershipEndReason.ADMIN_CORRECTION
                    assignment.override_reason = normalized_reason
                    assignment.updated_at = now
                    session.add(assignment)
            artifact.status = TaskWorkArtifactStatus.ABANDONED
            artifact.current_assignment_id = None
            artifact.timer_state = TaskTimerState.PAUSED
            artifact.updated_at = now
            request.status = TaskCorrectionStatus.CANCELED
            request.canceled_at = now
            request.canceled_by_user_id = admin.id
            request.cancel_reason = normalized_reason
            request.updated_at = now
            task.current_work_artifact_id = base_artifact.id
            task.current_assignment_decision_id = None
            task.assignee_user_id = None
            task.status = TaskStatus.TASK_LOCKED
            task.due_at = None
            task.updated_at = now
            session.add(artifact)
            session.add(request)
            session.add(task)
            _sync_case_after_correction_mutation(session, task=task, role=role)
    record_artifact_timing_event(
        session,
        task_id=task.id,
        work_item=artifact,
        event_type=TaskEventType.TASK_RELEASED,
        actor_user_id=admin.id,
        payload={"reason": normalized_reason, "correction_request_id": str(request.id)},
        occurred_at=now,
    )
    from study_app.services.study_goals import reconcile_study_goal_milestones

    reconcile_study_goal_milestones(
        session,
        source=f"correction_canceled:{role.value}",
        actor_user_id=admin.id,
    )
    return RaterCorrectionMutationResponse(
        status=TaskCorrectionStatus.CANCELED.value,
        task_uuid=task.id,
        correction_request_id=request.id,
        task_work_artifact_id=artifact.id,
    )
