"""Shared workflow model helpers and summaries."""

from __future__ import annotations

from datetime import date, datetime
from typing import cast
from uuid import UUID

from sqlalchemy import delete, desc
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from study_app.constants import STUDY_PROMPT_TEXT
from study_app.db import advisory_lock
from study_app.domain_errors import (
    DomainBadRequestError,
    DomainConflictError,
    DomainInvariantError,
)
from study_app.models import (
    AssignmentDecision,
    Case,
    CaseArtifact,
    CaseClassification,
    CaseEvent,
    CaseEventType,
    CaseParticipant,
    CaseStatus,
    RaterService,
    ReviewerAssignmentConcern,
    ReviewerEligibilityStatus,
    StudyRole,
    SubsetDecision,
    Task,
    TaskDraft,
    TaskEvent,
    TaskEventType,
    TaskFinal,
    TaskStatus,
    TaskStep,
    TaskTimerState,
    TaskWorkArtifact,
    TaskWorkEditLease,
    User,
)
from study_app.schemas_shared import (
    DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD,
    DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD,
)
from study_app.schemas_workflow import (
    AssignmentSummary,
    CaseArtifactSummary,
    CaseSummary,
    TaskDraftSummary,
    TaskFinalSummary,
    TaskSummary,
    TaskWorkArtifactSummary,
    TaskWorkMutationResponse,
)
from study_app.services.assignment_exposure import (
    add_case_participant,
    ensure_case_creator_participant,
)
from study_app.services.assignment_resolution import require_current_secondary_task_ownership
from study_app.services.case_duplicates import (
    build_case_identity_key,
    case_identity_lock_key,
    find_case_by_identity_key,
    sync_case_identity_key,
)
from study_app.services.case_participants import resolve_case_participant_users
from study_app.services.events import log_case_event, log_task_event
from study_app.services.intake_lifecycle_lock import intake_lifecycle_lock
from study_app.services.public_ids import (
    case_identity_fields,
    persist_case_with_public_root,
    task_identity_fields,
)
from study_app.services.study_clock import now as study_now
from study_app.services.study_clock import real_now_utc
from study_app.services.task_ownership import (
    task_ownership_time_seconds,
    task_work_artifact_summary,
)
from study_app.services.task_state_helpers import (
    coerce_task_step,
    current_work_artifact_for_task_read,
)
from study_app.services.task_work_context import (
    TaskWorkReadContext,
    open_primary_task_work_context,
    require_task_work_read_context,
    resolve_task_work_read_context,
    validate_task_work_artifact_scope_for_task,
)
from study_app.services.workflow_payloads import (
    canonicalize_chart_review_payload,
    normalize_workflow_owned_write_payload,
)
from study_app.sqltypes import sql_attr


class DuplicateCaseConflictError(DomainConflictError):
    def __init__(self, *, existing_case_id: UUID, case_identity_key: str) -> None:
        self.existing_case_id = existing_case_id
        self.case_identity_key = case_identity_key
        super().__init__("A case with the same MRN, specialty, and procedure date already exists.")


class UnderageCaseBlockedError(DomainBadRequestError):
    def __init__(self, *, age_years: float) -> None:
        self.age_years = age_years
        self.detail = (
            "Case creation blocked. Only adult patients ages 18 and older are considered "
            f"in this study. Patient is {age_years:.1f} years old."
        )
        super().__init__(self.detail)


class AnesAIntakeClosedError(DomainConflictError):
    def __init__(self, *, detail: str) -> None:
        self.detail = detail
        super().__init__(detail)


def coerce_case_status(status: CaseStatus | str) -> CaseStatus:
    return status if isinstance(status, CaseStatus) else CaseStatus(str(status))


def coerce_rater_service(service: RaterService | str) -> RaterService:
    return service if isinstance(service, RaterService) else RaterService(str(service))


def coerce_task_status(status: TaskStatus | str) -> TaskStatus:
    return status if isinstance(status, TaskStatus) else TaskStatus(str(status))


def coerce_study_role(role: StudyRole | str) -> StudyRole:
    return role if isinstance(role, StudyRole) else StudyRole(str(role))


def coerce_reviewer_eligibility_status(
    status: ReviewerEligibilityStatus | str,
) -> ReviewerEligibilityStatus:
    return (
        status
        if isinstance(status, ReviewerEligibilityStatus)
        else ReviewerEligibilityStatus(str(status))
    )


def _adult_threshold_date(patient_dob: date) -> date:
    try:
        return patient_dob.replace(year=patient_dob.year + 18)
    except ValueError:
        # Leap-day birthdays become adult on Feb 28 in non-leap years.
        return patient_dob.replace(year=patient_dob.year + 18, month=2, day=28)


def calculate_age_years_at(*, patient_dob: date, accrued_at: datetime) -> float:
    accrual_date = accrued_at.date()
    return round(max((accrual_date - patient_dob).days, 0) / 365.2425, 1)


def underage_case_blocked(
    *,
    patient_dob: date,
    accrued_at: datetime,
) -> UnderageCaseBlockedError | None:
    accrual_date = accrued_at.date()
    if accrual_date >= _adult_threshold_date(patient_dob):
        return None
    return UnderageCaseBlockedError(
        age_years=calculate_age_years_at(patient_dob=patient_dob, accrued_at=accrued_at)
    )


def format_study_prompt_text(
    prompt_template: str,
    *,
    procedure_name: str,
    procedure_date: str,
) -> str:
    formatted_prompt = prompt_template
    for placeholder, replacement in (
        ("- Procedure: [PROCEDURE]", f"- Procedure: {procedure_name}"),
        ("- Procedure Date: [DATE]", f"- Procedure Date: {procedure_date}"),
        (
            "[Name] is a [Age] [Language]-speaking [Sex] scheduled for [Procedure] on [Date].",
            (
                "[Name] is a [Age] [Language]-speaking [Sex] scheduled for "
                f"{procedure_name} on {procedure_date}."
            ),
        ),
    ):
        formatted_prompt = formatted_prompt.replace(placeholder, replacement)
    return formatted_prompt


def _require_case(session: Session, *, case_id: UUID) -> Case:
    case = session.get(Case, case_id)
    if case is None:
        raise DomainInvariantError("Related case context is missing.")
    return case


def sync_case_state(session: Session, *, case: Case) -> Case:
    if coerce_case_status(case.status) == CaseStatus.CASE_VOID:
        sync_case_identity_key(session, case=case)
        session.add(case)
        return case

    tasks = session.exec(select(Task).where(Task.case_id == case.id)).all()
    locked_roles = {
        coerce_study_role(task.role)
        for task in tasks
        if coerce_task_status(task.status) == TaskStatus.TASK_LOCKED
    }
    needs_reassignment_roles = {
        coerce_study_role(task.role)
        for task in tasks
        if coerce_task_status(task.status) == TaskStatus.TASK_NEEDS_REASSIGNMENT
    }
    live_secondary_roles = {
        coerce_study_role(task.role)
        for task in tasks
        if coerce_study_role(task.role) != StudyRole.A
        and coerce_task_status(task.status)
        in {
            TaskStatus.TASK_ASSIGNED,
            TaskStatus.TASK_IN_PROGRESS,
            TaskStatus.TASK_OVERDUE_WARNING,
            TaskStatus.TASK_OVERDUE_ESCALATED,
            TaskStatus.TASK_NEEDS_REASSIGNMENT,
            TaskStatus.TASK_LOCKED,
        }
    }
    required_roles = {StudyRole.A, StudyRole.B}
    if case.subset_selected:
        required_roles |= {StudyRole.C, StudyRole.D}
    a_task = next((task for task in tasks if coerce_study_role(task.role) == StudyRole.A), None)

    if required_roles.issubset(locked_roles):
        case.status = CaseStatus.CASE_COMPLETE
    elif needs_reassignment_roles or live_secondary_roles:
        case.status = CaseStatus.CASE_PHASE_2_ACTIVE
    elif a_task is not None and coerce_task_status(a_task.status) == TaskStatus.TASK_LOCKED:
        case.status = CaseStatus.CASE_PHASE_1_READY
    else:
        case.status = CaseStatus.CASE_PHASE_1_ACTIVE
    sync_case_identity_key(session, case=case)
    session.add(case)
    from study_app.services.blocks import refresh_block_phase_for_case

    refresh_block_phase_for_case(session, case=case)
    return case


def get_case_summary(session: Session, *, case: Case) -> CaseSummary:
    anes_a_workflow_task = session.exec(
        select(Task).where(Task.case_id == case.id, Task.role == StudyRole.A)
    ).first()
    case_identity = case_identity_fields(session, case=case)
    anes_a_workflow_identity = (
        task_identity_fields(session, case=case, task=anes_a_workflow_task)
        if anes_a_workflow_task is not None
        else None
    )
    return CaseSummary(
        id=case_identity["case_id"],
        case_id=case_identity["case_id"],
        case_uuid=case.id,
        case_display_name=case_identity["case_display_name"],
        block_id=case.block_id,
        assignment_block_id=case.block_id,
        accrual_block_id=case.accrual_block_id,
        index_accrued_at=case.index_accrued_at,
        anes_a_user_id=case.anes_a_user_id,
        rater_service=coerce_rater_service(case.rater_service),
        patient_mrn=case.patient_mrn,
        patient_first_name=case.patient_first_name,
        patient_last_name=case.patient_last_name,
        procedure_date=case.procedure_date,
        surgical_specialty=case.surgical_specialty,
        procedure_name=case.procedure_name,
        status=coerce_case_status(case.status),
        subset_selected=case.subset_selected,
        subset_locked_at=case.subset_locked_at,
        anes_a_workflow_task_id=(
            anes_a_workflow_identity["task_id"] if anes_a_workflow_identity else None
        ),
        anes_a_workflow_task_uuid=(anes_a_workflow_task.id if anes_a_workflow_task else None),
    )


def build_task_summary(session: Session, *, task: Task) -> TaskSummary:
    case = _require_case(session, case_id=task.case_id)
    role = coerce_study_role(task.role)
    status = coerce_task_status(task.status)
    identity = task_identity_fields(session, case=case, task=task)
    ownership_time = task_ownership_time_seconds(session, task=task)
    artifact = current_work_artifact_for_task_read(session, task=task)
    work_kind = (
        artifact.work_kind.value
        if artifact is not None and hasattr(artifact.work_kind, "value")
        else str(artifact.work_kind)
        if artifact is not None
        else "standard"
    )
    return TaskSummary(
        id=identity["task_id"],
        task_id=identity["task_id"],
        task_uuid=task.id,
        case_id=identity["case_id"],
        case_uuid=case.id,
        role=role.value,
        assignee_user_id=task.assignee_user_id,
        status=status.value,
        due_at=task.due_at,
        current_work_artifact_id=task.current_work_artifact_id,
        current_assignment_decision_id=task.current_assignment_decision_id,
        current_work_kind=work_kind,
        current_correction_request_id=(
            artifact.correction_request_id if artifact is not None else None
        ),
        source_anes_a_final_id=getattr(task, "source_anes_a_final_id", None),
        ownership_time_seconds=ownership_time,
    )


def build_current_work_artifact_summary(
    session: Session,
    *,
    task: Task,
    read_context: TaskWorkReadContext | None = None,
) -> TaskWorkArtifactSummary | None:
    context = resolve_task_work_read_context(session, task=task, read_context=read_context)
    if context is None:
        return None
    artifact = context.artifact
    return task_work_artifact_summary(
        session,
        artifact=artifact,
        owner=session.get(User, artifact.owner_user_id),
    )


def _latest_final_for_current_work_artifact(
    session: Session,
    *,
    artifact: TaskWorkArtifact,
) -> TaskFinal | None:
    return session.exec(
        select(TaskFinal)
        .where(TaskFinal.task_work_artifact_id == artifact.id)
        .order_by(desc(sql_attr(TaskFinal.final_version)))
    ).first()


def build_task_work_mutation_response(
    session: Session,
    *,
    task: Task,
    draft: TaskDraft | None = None,
    read_context: TaskWorkReadContext | None = None,
) -> TaskWorkMutationResponse:
    context = require_task_work_read_context(session, task=task, read_context=read_context)
    artifact = context.artifact
    latest_final = _latest_final_for_current_work_artifact(session, artifact=artifact)
    return TaskWorkMutationResponse(
        task=build_task_summary(session, task=task),
        current_work_artifact=task_work_artifact_summary(
            session,
            artifact=artifact,
            owner=session.get(User, artifact.owner_user_id),
        ),
        draft=(
            build_task_draft_summary(
                session,
                task=task,
                draft=draft,
                read_context=context,
            )
            if draft
            else None
        ),
        latest_final=(
            build_task_final_summary(session, task=task, final=latest_final)
            if latest_final
            else None
        ),
    )


def build_task_draft_summary(
    session: Session,
    *,
    task: Task,
    draft: TaskDraft,
    read_context: TaskWorkReadContext | None = None,
) -> TaskDraftSummary:
    case = _require_case(session, case_id=task.case_id)
    identity = task_identity_fields(session, case=case, task=task)
    task_step = _task_step_for_draft_summary(
        session,
        task=task,
        draft=draft,
        read_context=read_context,
    )
    repaired_draft_payload = normalize_workflow_owned_write_payload(
        role=task.role,
        task_step=task_step,
        form_json=cast(dict[str, object], draft.form_json)
        if isinstance(draft.form_json, dict)
        else {},
        questionnaire_json=cast(dict[str, object], draft.questionnaire_json)
        if isinstance(draft.questionnaire_json, dict)
        else {},
    )
    return TaskDraftSummary(
        id=draft.id,
        task_id=identity["task_id"],
        task_uuid=task.id,
        task_work_artifact_id=draft.task_work_artifact_id,
        draft_version=draft.draft_version,
        base_final_version=draft.base_final_version,
        plan_text=draft.plan_text,
        form_json=repaired_draft_payload.normalized.form_json,
        questionnaire_json=repaired_draft_payload.normalized.questionnaire_json,
        last_autosaved_at=draft.last_autosaved_at,
    )


def _task_step_for_draft_summary(
    session: Session,
    *,
    task: Task,
    draft: TaskDraft,
    read_context: TaskWorkReadContext | None = None,
) -> TaskStep:
    if draft.task_work_artifact_id is None:
        return TaskStep.TASK_STARTED
    artifact = (
        read_context.artifact
        if read_context is not None and read_context.artifact.id == draft.task_work_artifact_id
        else session.get(TaskWorkArtifact, draft.task_work_artifact_id)
    )
    if artifact is None:
        raise DomainInvariantError("Task draft work artifact is missing.")
    validate_task_work_artifact_scope_for_task(
        task=task,
        artifact=artifact,
        validate_current_status=False,
    )
    return coerce_task_step(artifact.task_step)


def build_task_final_summary(
    session: Session,
    *,
    task: Task,
    final: TaskFinal,
) -> TaskFinalSummary:
    case = _require_case(session, case_id=task.case_id)
    identity = task_identity_fields(session, case=case, task=task)
    return TaskFinalSummary(
        id=final.id,
        task_id=identity["task_id"],
        task_uuid=task.id,
        task_work_artifact_id=final.task_work_artifact_id,
        final_version=final.final_version,
        supersedes_final_id=final.supersedes_final_id,
        submitted_by_user_id=final.submitted_by_user_id,
        plan_text=final.plan_text,
        form_json=final.form_json,
        questionnaire_json=final.questionnaire_json,
        submitted_at=final.submitted_at,
        lock_reason=final.lock_reason,
    )


def get_case_artifact_summary(
    session: Session,
    *,
    case: Case,
    artifact: CaseArtifact,
    viewer_role: StudyRole | None = None,
    is_admin: bool = False,
) -> CaseArtifactSummary:
    normalized_viewer_role = coerce_study_role(viewer_role) if viewer_role is not None else None
    hide_manual_chart_review = not is_admin and normalized_viewer_role == StudyRole.D
    return CaseArtifactSummary(
        manual_chart_review=(
            None
            if hide_manual_chart_review
            else canonicalize_chart_review_payload(artifact.manual_chart_review_json)
        ),
        chat_ehr_chart_review_raw_text=artifact.chat_ehr_chart_review_raw_text,
        chat_ehr_chart_review_structured=(
            canonicalize_chart_review_payload(artifact.chat_ehr_chart_review_structured_json) or {}
        ),
        study_prompt_text=format_study_prompt_text(
            artifact.study_prompt_text,
            procedure_name=case.procedure_name,
            procedure_date=case.procedure_date.isoformat(),
        ),
    )


def build_assignment_summary(
    session: Session,
    *,
    assignment: AssignmentDecision,
) -> AssignmentSummary:
    case = session.get(Case, assignment.case_id)
    assignee = session.get(User, assignment.assigned_user_id)
    if case is None or assignee is None:
        raise DomainInvariantError("Assignment summary is missing related case or user.")
    case_identity = case_identity_fields(session, case=case)
    task_identity = None
    if assignment.task_id is not None:
        task = session.get(Task, assignment.task_id)
        if task is not None:
            task_identity = task_identity_fields(session, case=case, task=task)
    return AssignmentSummary(
        id=assignment.id,
        case_id=case_identity["case_id"],
        case_uuid=assignment.case_id,
        case_display_name=case_identity["case_display_name"],
        role=coerce_study_role(assignment.role),
        assigned_user_id=assignment.assigned_user_id,
        assigned_display_name=assignee.display_name,
        task_id=task_identity["task_id"] if task_identity is not None else None,
        task_uuid=assignment.task_id if task_identity is not None else None,
        task_work_artifact_id=assignment.task_work_artifact_id,
        decided_by_user_id=assignment.decided_by_user_id,
        decided_at=assignment.decided_at,
        published_at=assignment.published_at,
        released_at=assignment.released_at,
        ownership_ended_at=assignment.ownership_ended_at,
        ownership_end_reason=assignment.ownership_end_reason,
        replaces_assignment_id=assignment.replaces_assignment_id,
        override_reason=assignment.override_reason,
        reviewer_eligibility_status=coerce_reviewer_eligibility_status(
            assignment.reviewer_eligibility_status
        ),
        reviewer_eligibility_recorded_at=assignment.reviewer_eligibility_recorded_at,
        reviewer_eligibility_recorded_by_user_id=assignment.reviewer_eligibility_recorded_by_user_id,
        reviewer_eligibility_note=assignment.reviewer_eligibility_note,
        score_json=assignment.score_json,
    )


def get_active_assignment_for_task(session: Session, *, task: Task) -> AssignmentDecision | None:
    if (
        coerce_study_role(task.role) != StudyRole.A
        and coerce_task_status(task.status) == TaskStatus.TASK_LOCKED
        and task.current_assignment_decision_id is None
    ):
        return None
    return require_current_secondary_task_ownership(session, task=task).assignment


def reviewer_eligibility_blocks_editing(
    task: Task,
    assignment: AssignmentDecision | None,
) -> bool:
    if coerce_study_role(task.role) == StudyRole.A:
        return False
    if assignment is None:
        return True
    return (
        coerce_reviewer_eligibility_status(assignment.reviewer_eligibility_status)
        != ReviewerEligibilityStatus.ATTESTED_ELIGIBLE
    )


def ensure_secondary_reviewer_attested(session: Session, *, task: Task) -> None:
    assignment = get_active_assignment_for_task(session, task=task)
    if reviewer_eligibility_blocks_editing(task, assignment):
        raise PermissionError(
            "Eligibility-review attestation is required before this task can be edited."
        )


def create_case_for_anes_a(
    session: Session,
    *,
    actor: User,
    rater_service,
    patient_mrn: str,
    patient_first_name: str,
    patient_last_name: str,
    patient_dob: date,
    procedure_date: date,
    case_classification: CaseClassification,
    surgical_specialty: str,
    procedure_name: str,
    participant_user_ids: list[UUID] | None = None,
) -> Case:
    with intake_lifecycle_lock(session):
        return _create_case_for_anes_a_locked(
            session,
            actor=actor,
            rater_service=rater_service,
            patient_mrn=patient_mrn,
            patient_first_name=patient_first_name,
            patient_last_name=patient_last_name,
            patient_dob=patient_dob,
            procedure_date=procedure_date,
            case_classification=case_classification,
            surgical_specialty=surgical_specialty,
            procedure_name=procedure_name,
            participant_user_ids=participant_user_ids,
        )


def _create_case_for_anes_a_locked(
    session: Session,
    *,
    actor: User,
    rater_service,
    patient_mrn: str,
    patient_first_name: str,
    patient_last_name: str,
    patient_dob: date,
    procedure_date: date,
    case_classification: CaseClassification,
    surgical_specialty: str,
    procedure_name: str,
    participant_user_ids: list[UUID] | None = None,
) -> Case:
    now = study_now(session)
    from study_app.services.blocks import resolve_current_intake_context_block_for_update
    from study_app.services.runtime_settings import get_or_create_runtime_settings_for_update
    from study_app.services.study_goals import anes_a_accrual_snapshot

    runtime = get_or_create_runtime_settings_for_update(session)
    progress = anes_a_accrual_snapshot(session)
    if progress.completed_count >= progress.goal_count:
        raise AnesAIntakeClosedError(
            detail=(
                "Case creation is blocked because the Anes-A accrual goal has been reached "
                f"({progress.completed_count} of {progress.goal_count} cases completed)."
            )
        )
    if runtime.anes_a_goal_pause_goal_cases is not None:
        raise AnesAIntakeClosedError(
            detail=(
                "Case creation remains paused after the Anes-A accrual goal was reached. "
                "A study administrator must resume intake before new cases can be created."
            )
        )

    block = resolve_current_intake_context_block_for_update(session, now=now)
    if block is None or not block.intake_enabled:
        raise AnesAIntakeClosedError(
            detail=(
                "Case creation is blocked because Anes-A intake is closed for the current "
                "study window."
            )
        )

    blocked_error = underage_case_blocked(patient_dob=patient_dob, accrued_at=now)
    if blocked_error is not None:
        raise blocked_error

    participant_users = resolve_case_participant_users(
        session,
        participant_user_ids=participant_user_ids,
        actor_user_id=actor.id,
    )
    case_identity_key = build_case_identity_key(
        patient_mrn=patient_mrn,
        procedure_date=procedure_date,
        surgical_specialty=surgical_specialty,
    )
    with advisory_lock(session, case_identity_lock_key(case_identity_key)):
        duplicate_case = find_case_by_identity_key(
            session,
            case_identity_key=case_identity_key,
        )
        if duplicate_case is not None:
            raise DuplicateCaseConflictError(
                existing_case_id=duplicate_case.id,
                case_identity_key=case_identity_key,
            )
        case = Case(
            created_at=now,
            updated_at=now,
            block_id=block.id if block else None,
            accrual_block_id=block.id if block else None,
            anes_a_user_id=actor.id,
            rater_service=rater_service,
            patient_mrn=patient_mrn,
            patient_first_name=patient_first_name,
            patient_last_name=patient_last_name,
            patient_dob=patient_dob,
            index_accrued_at=now,
            procedure_date=procedure_date,
            case_classification=case_classification,
            surgical_specialty=surgical_specialty,
            procedure_name=procedure_name,
            case_identity_key=case_identity_key,
        )
        try:
            with session.begin_nested():
                persist_case_with_public_root(session, case=case)
        except IntegrityError as exc:
            duplicate_case = find_case_by_identity_key(
                session,
                case_identity_key=case_identity_key,
            )
            if duplicate_case is not None:
                raise DuplicateCaseConflictError(
                    existing_case_id=duplicate_case.id,
                    case_identity_key=case_identity_key,
                ) from exc
            raise

        artifact = CaseArtifact(
            created_at=now,
            updated_at=now,
            case_id=case.id,
            manual_chart_review_json=DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD.model_dump(),
            chat_ehr_chart_review_structured_json=DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD.model_dump(),
            study_prompt_text=STUDY_PROMPT_TEXT,
        )
        session.add(artifact)
        task = Task(
            created_at=now,
            updated_at=now,
            case_id=case.id,
            role=StudyRole.A,
            assignee_user_id=actor.id,
            status=TaskStatus.TASK_IN_PROGRESS,
        )
        session.add(task)
        session.flush()
        work = open_primary_task_work_context(
            session,
            task=task,
            owner_user_id=actor.id,
            occurred_at=now,
            actor=actor,
        )
        real_now = real_now_utc()
        work.artifact.task_step = TaskStep.MANUAL_CHART_REVIEW
        work.artifact.timer_state = TaskTimerState.NOT_STARTED
        work.artifact.opened_at = now
        work.artifact.elapsed_timer_anchor_at = real_now
        work.artifact.draft_version = 1
        work.artifact.updated_at = now
        work.project(session, occurred_at=now)
        ensure_case_creator_participant(session, case=case, actor_user_id=actor.id)
        for participant_user in participant_users:
            add_case_participant(
                session,
                case=case,
                participant_user=participant_user,
                actor=actor,
            )
        draft = TaskDraft(
            created_at=now,
            updated_at=now,
            task_id=task.id,
            task_work_artifact_id=work.artifact.id,
            draft_version=1,
            base_final_version=0,
            plan_text="",
            form_json={
                "manual_chart_review": DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD.model_dump(),
                "chat_ehr_chart_review": DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD.model_dump(),
            },
            questionnaire_json={},
            last_autosaved_at=now,
            editor_user_id=actor.id,
        )
        session.add(draft)
        log_case_event(
            session,
            case_id=case.id,
            event_type=CaseEventType.CASE_CREATED,
            actor_user_id=actor.id,
            occurred_at=now,
        )
        log_task_event(
            session,
            task_id=task.id,
            event_type=TaskEventType.TASK_OPENED,
            actor_user_id=actor.id,
            task_work_artifact_id=work.artifact.id,
            occurred_at=now,
        )
        return case


def delete_case_for_anes_a(session: Session, *, case: Case, actor: User) -> None:
    with intake_lifecycle_lock(session):
        return _delete_case_for_anes_a_locked(session, case=case, actor=actor)


def _delete_case_for_anes_a_locked(session: Session, *, case: Case, actor: User) -> None:
    locked_case = session.exec(
        select(Case)
        .where(Case.id == case.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if locked_case is None:
        raise DomainConflictError("Case can no longer be deleted.")
    case = locked_case
    if case.anes_a_user_id != actor.id:
        raise PermissionError("Only the Anes-A owner may delete this case.")

    tasks = list(session.exec(select(Task).where(Task.case_id == case.id)).all())
    if not tasks:
        raise DomainInvariantError("Case tasks are missing.")
    if any(coerce_study_role(task.role) != StudyRole.A for task in tasks):
        raise DomainConflictError("Cases with downstream reviewer work may not be deleted.")

    if session.exec(
        select(AssignmentDecision).where(AssignmentDecision.case_id == case.id)
    ).first():
        raise DomainConflictError("Cases with downstream reviewer work may not be deleted.")

    locked_or_submitted_statuses = {
        TaskStatus.TASK_LOCKED,
        TaskStatus.TASK_NEEDS_REASSIGNMENT,
        TaskStatus.TASK_OVERDUE_WARNING,
        TaskStatus.TASK_OVERDUE_ESCALATED,
    }
    if any(coerce_task_status(task.status) in locked_or_submitted_statuses for task in tasks):
        raise DomainConflictError("Submitted or completed cases may not be deleted.")
    task_ids = [task.id for task in tasks]

    if session.exec(select(TaskFinal).where(sql_attr(TaskFinal.task_id).in_(task_ids))).first():
        raise DomainConflictError("Submitted or completed cases may not be deleted.")

    for task in tasks:
        task.current_work_artifact_id = None
        session.add(task)
    session.flush()
    session.exec(delete(TaskDraft).where(sql_attr(TaskDraft.task_id).in_(task_ids)))
    session.exec(delete(TaskFinal).where(sql_attr(TaskFinal.task_id).in_(task_ids)))
    session.exec(delete(TaskEvent).where(sql_attr(TaskEvent.task_id).in_(task_ids)))
    session.exec(delete(TaskWorkEditLease).where(sql_attr(TaskWorkEditLease.task_id).in_(task_ids)))
    session.exec(delete(TaskWorkArtifact).where(sql_attr(TaskWorkArtifact.task_id).in_(task_ids)))
    session.exec(
        delete(ReviewerAssignmentConcern).where(
            sql_attr(ReviewerAssignmentConcern.case_id) == case.id
        )
    )
    session.exec(delete(CaseParticipant).where(sql_attr(CaseParticipant.case_id) == case.id))
    session.exec(delete(CaseArtifact).where(sql_attr(CaseArtifact.case_id) == case.id))
    session.exec(delete(SubsetDecision).where(sql_attr(SubsetDecision.case_id) == case.id))
    session.exec(delete(CaseEvent).where(sql_attr(CaseEvent.case_id) == case.id))
    session.exec(delete(Task).where(sql_attr(Task.case_id) == case.id))
    session.exec(delete(Case).where(sql_attr(Case.id) == case.id))
