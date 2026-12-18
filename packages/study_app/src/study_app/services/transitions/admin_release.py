"""Admin task-release transitions."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast
from uuid import UUID

from sqlmodel import Session, select
from study_app.domain_errors import DomainBadRequestError, DomainConflictError, DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    Case,
    Task,
    TaskRestrictionReasonCode,
    TaskStatus,
    TaskStep,
    TaskWorkArtifact,
    User,
)
from study_app.schemas_admin import (
    BulkReleasePreviewResponse,
    ReleaseCommandTarget,
    ReleasePreviewAssignmentSummary,
    ReleasePreviewResponse,
    ReleasePreviewTarget,
    ReleasePreviewTaskSummary,
    SecondaryWorkflowRestrictionEffects,
)
from study_app.schemas_admin import (
    SecondaryWorkflowReleaseAction as SecondaryWorkflowReleaseActionSchema,
)
from study_app.schemas_shared import normalize_required_reason
from study_app.schemas_workflow import TaskTimerSnapshot
from study_app.services.admin.shared import coerce_study_role
from study_app.services.public_ids import (
    case_identity_fields,
    resolve_task_by_public_id,
    task_identity_fields,
)
from study_app.services.secondary_workflow_lifecycle import (
    SecondaryRoleSlotFacts,
    SecondaryRoleSlotKey,
    SecondaryWorkflowReleaseAction,
    resolve_slot,
)
from study_app.services.secondary_workflow_lifecycle import (
    SecondaryWorkflowRestrictionEffects as LifecycleRestrictionEffects,
)
from study_app.services.secondary_workflow_lifecycle.admin_release_targets import (
    AdminReleaseCommandTarget,
)
from study_app.services.secondary_workflow_lifecycle.admin_release_targets import (
    admin_release_command_target as _admin_release_command_target,
)
from study_app.services.secondary_workflow_lifecycle.admin_release_targets import (
    admin_release_command_targets as _admin_release_command_targets,
)
from study_app.services.secondary_workflow_lifecycle.admin_release_targets import (
    release_command_target_from_action as _release_command_target_from_action,
)
from study_app.services.secondary_workflow_lifecycle.release_policy import (
    BULK_PREVIEW_ADMIN_RELEASE_CONTRACT,
    RELEASE_AND_BLOCK_CONFLICT_PREVIEW_ADMIN_RELEASE_CONTRACT,
    RELEASE_DIALOG_ADMIN_RELEASE_CONTRACT,
    AdminReleaseCommandContract,
)
from study_app.services.task_state_helpers import task_step_for_task_read
from study_app.services.task_work_evidence import artifact_has_started_work
from study_app.services.transitions.secondary_task_release import (
    SecondaryReleaseCandidate,
    SecondaryTaskReleaseReason,
    SecondaryTaskReleaseRequest,
    release_secondary_tasks,
    validate_secondary_release_candidate,
)
from study_app.sqltypes import sql_attr


@dataclass(frozen=True)
class ReleaseScope:
    tasks: list[Task]
    assignments: list[AssignmentDecision]


@dataclass(frozen=True)
class ReleasePreviewResult:
    preview: ReleasePreviewResponse
    scope: ReleaseScope


@dataclass(frozen=True)
class BulkReleasePreviewResult:
    preview: BulkReleasePreviewResponse
    scope: ReleaseScope


@dataclass(frozen=True)
class GenericReleaseCandidates:
    candidates: list[SecondaryReleaseCandidate]
    command_targets: list[AdminReleaseCommandTarget]


@dataclass(frozen=True)
class ReleaseExecutionResult:
    affected_task_count: int
    affected_tasks: list[Task]
    affected_cases: list[Case]


@dataclass(frozen=True)
class BulkReleaseExecutionResult:
    affected_task_count: int
    affected_tasks: list[Task]
    affected_cases: list[Case]


def _require_reason(reason: str) -> str:
    try:
        return str(normalize_required_reason(reason))
    except ValueError as exc:
        raise DomainBadRequestError("Reason is required.") from exc


def _translate_generic_release_conflict(exc: DomainConflictError) -> DomainConflictError:
    message = str(exc)
    if "Anes-B/C/D" in message or "assignment concern" in message or "authoritative" in message:
        return exc
    return DomainConflictError("This task is not currently eligible for generic release.")


def _schema_restriction_effects(
    effects: LifecycleRestrictionEffects | None,
) -> SecondaryWorkflowRestrictionEffects | None:
    if effects is None:
        return None
    return SecondaryWorkflowRestrictionEffects(
        will_ensure_restrictions=effects.will_ensure_restrictions,
        ensure_count=effects.ensure_count,
        create_new_count=effects.create_new_count,
        reuse_existing_count=effects.reuse_existing_count,
        restricted_user_ids=list(effects.restricted_user_ids),
    )


def _schema_release_action(
    action: SecondaryWorkflowReleaseAction,
) -> SecondaryWorkflowReleaseActionSchema:
    return SecondaryWorkflowReleaseActionSchema(
        kind=action.kind,
        task_id=action.task_id,
        task_uuid=action.task_uuid,
        role=action.role,
        assignment_decision_id=action.assignment_decision_id,
        task_work_artifact_id=action.task_work_artifact_id,
        assignee_user_id=action.assignee_user_id,
        authority_key=action.authority_key,
        reason_code=action.reason_code,
        reason=action.reason,
        restriction_effects=_schema_restriction_effects(action.restriction_effects),
    )


def _combined_restriction_effects(
    effects: list[LifecycleRestrictionEffects | None],
) -> LifecycleRestrictionEffects | None:
    present = [effect for effect in effects if effect is not None]
    if not present:
        return None
    return LifecycleRestrictionEffects(
        will_ensure_restrictions=any(effect.will_ensure_restrictions for effect in present),
        ensure_count=sum(effect.ensure_count for effect in present),
        create_new_count=sum(effect.create_new_count for effect in present),
        reuse_existing_count=sum(effect.reuse_existing_count for effect in present),
        restricted_user_ids=cast(
            tuple[UUID, ...],
            tuple(
                sorted(
                    {
                        restricted_user_id
                        for effect in present
                        for restricted_user_id in effect.restricted_user_ids
                    },
                    key=str,
                )
            ),
        ),
    )


def _validate_release_target_matches_facts(
    *,
    target: ReleasePreviewTarget,
    facts: SecondaryRoleSlotFacts,
) -> None:
    if (
        target.assignment_decision_id != facts.current_assignment_id
        or target.task_work_artifact_id != facts.current_artifact_id
        or target.assignee_user_id != facts.assignee_user_id
    ):
        raise DomainConflictError("This task release target is no longer authoritative.")


def _validate_locked_admin_release_candidates(
    session: Session,
    *,
    candidates: Sequence[SecondaryReleaseCandidate],
    contract: AdminReleaseCommandContract,
    expected_targets_by_task_id: dict[UUID, ReleasePreviewTarget] | None = None,
) -> None:
    _admin_release_command_targets(
        session,
        tasks=[candidate.task for candidate in candidates],
        contract=contract,
        expected_targets_by_task_id=expected_targets_by_task_id,
    )


def _validate_generic_release_candidate(
    session: Session,
    task: Task,
    *,
    contract: AdminReleaseCommandContract = RELEASE_DIALOG_ADMIN_RELEASE_CONTRACT,
    validate_lifecycle_target: bool = True,
) -> SecondaryReleaseCandidate:
    if validate_lifecycle_target:
        _admin_release_command_target(
            session,
            task=task,
            contract=contract,
        )
    try:
        return validate_secondary_release_candidate(
            session,
            task=task,
            actor=None,
            reason_kind=SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE,
            reason_note="Release preview",
            create_restriction=True,
            for_update=False,
        )
    except DomainConflictError as exc:
        raise _translate_generic_release_conflict(exc) from exc


def _validate_generic_release_candidates(
    session: Session,
    tasks: list[Task],
    *,
    contract: AdminReleaseCommandContract = BULK_PREVIEW_ADMIN_RELEASE_CONTRACT,
) -> GenericReleaseCandidates:
    command_targets = _admin_release_command_targets(
        session,
        tasks=tasks,
        contract=contract,
    )
    candidates = [
        _validate_generic_release_candidate(
            session,
            command_target.task,
            contract=contract,
            validate_lifecycle_target=False,
        )
        for command_target in command_targets
    ]
    return GenericReleaseCandidates(
        candidates=candidates,
        command_targets=command_targets,
    )


def _release_scope_from_candidates(
    *,
    candidates: list[SecondaryReleaseCandidate],
) -> ReleaseScope:
    sorted_candidates = sorted(
        candidates,
        key=lambda candidate: (
            str(candidate.task.case_id),
            coerce_study_role(candidate.task.role).value,
            str(candidate.task.id),
        ),
    )
    return ReleaseScope(
        tasks=[candidate.task for candidate in sorted_candidates],
        assignments=[candidate.assignment for candidate in sorted_candidates],
    )


def _normalized_public_task_id(task_id: str) -> str:
    return task_id.strip().upper()


def _resolve_release_task_by_target(
    session: Session,
    *,
    target: ReleasePreviewTarget,
    path_task_id: str | None = None,
) -> Task:
    normalized_target_id = _normalized_public_task_id(target.task_id)
    if path_task_id is not None and normalized_target_id != _normalized_public_task_id(
        path_task_id
    ):
        raise DomainConflictError("This task release target is no longer authoritative.")
    task = resolve_task_by_public_id(session, target.task_id)
    if task is None:
        raise DomainConflictError(f"Task not found: {target.task_id}")
    role = coerce_study_role(task.role)
    if task.id != target.task_uuid or role != coerce_study_role(target.role):
        raise DomainConflictError("This task release target is no longer authoritative.")
    facts = resolve_slot(session, SecondaryRoleSlotKey(case_id=task.case_id, role=role))
    _validate_release_target_matches_facts(target=target, facts=facts)
    return task


def _resolve_release_tasks_by_targets(
    session: Session,
    *,
    targets: Sequence[ReleasePreviewTarget],
) -> list[Task]:
    if not targets:
        raise DomainConflictError("Select at least one task to release.")
    normalized_task_ids = [_normalized_public_task_id(target.task_id) for target in targets]
    if len(set(normalized_task_ids)) != len(normalized_task_ids):
        raise DomainBadRequestError("Duplicate task selected for release.")
    tasks = [_resolve_release_task_by_target(session, target=target) for target in targets]
    if len({task.id for task in tasks}) != len(tasks):
        raise DomainBadRequestError("Duplicate task selected for release.")
    return sorted(
        tasks,
        key=lambda candidate: (
            str(candidate.case_id),
            coerce_study_role(candidate.role).value,
            str(candidate.id),
        ),
    )


def _unique_tasks(tasks: list[Task]) -> list[Task]:
    seen: set[object] = set()
    unique: list[Task] = []
    for task in tasks:
        if task.id in seen:
            continue
        seen.add(task.id)
        unique.append(task)
    return unique


def _unique_cases(cases: list[Case]) -> list[Case]:
    seen: set[object] = set()
    unique: list[Case] = []
    for case in cases:
        if case.id in seen:
            continue
        seen.add(case.id)
        unique.append(case)
    return unique


def _release_preview_started_work(session: Session, *, tasks: Sequence[Task]) -> bool:
    started_statuses = {
        TaskStatus.TASK_IN_PROGRESS,
        TaskStatus.TASK_OVERDUE_WARNING,
        TaskStatus.TASK_OVERDUE_ESCALATED,
    }
    for task in tasks:
        if TaskStatus(str(task.status)) in started_statuses:
            return True
        if task_step_for_task_read(session, task=task) != TaskStep.TASK_STARTED:
            return True
    task_ids = [task.id for task in tasks]
    if task_ids:
        artifacts = session.exec(
            select(TaskWorkArtifact).where(sql_attr(TaskWorkArtifact.task_id).in_(task_ids))
        ).all()
        if any(artifact_has_started_work(artifact) for artifact in artifacts):
            return True
    return False


def _build_release_task_summary(
    session: Session,
    *,
    task: Task,
    case: Case,
    assignee: User | None,
) -> ReleasePreviewTaskSummary:
    return ReleasePreviewTaskSummary(
        task_uuid=task.id,
        case_uuid=task.case_id,
        **task_identity_fields(session, case=case, task=task),
        role=coerce_study_role(task.role),
        assignee_user_id=task.assignee_user_id,
        assignee_display_name=assignee.display_name if assignee else None,
        status=task.status,
        task_step=task_step_for_task_read(session, task=task),
        due_at=task.due_at,
    )


def _build_release_assignment_summary(
    session: Session,
    *,
    assignment: AssignmentDecision,
    case: Case,
    assignee: User | None,
) -> ReleasePreviewAssignmentSummary:
    identity = case_identity_fields(session, case=case)
    return ReleasePreviewAssignmentSummary(
        assignment_id=assignment.id,
        case_id=identity["case_id"],
        case_uuid=assignment.case_id,
        case_display_name=identity["case_display_name"],
        role=coerce_study_role(assignment.role),
        assigned_user_id=assignment.assigned_user_id,
        assigned_display_name=assignee.display_name if assignee else None,
        published_at=assignment.published_at,
        released_at=assignment.released_at,
    )


def preview_release(
    session: Session,
    *,
    target: ReleasePreviewTarget,
    path_task_id: str | None = None,
) -> ReleasePreviewResult:
    task = _resolve_release_task_by_target(
        session,
        target=target,
        path_task_id=path_task_id,
    )
    candidate = _validate_generic_release_candidate(
        session,
        task,
        contract=RELEASE_DIALOG_ADMIN_RELEASE_CONTRACT,
    )
    scope = _release_scope_from_candidates(candidates=[candidate])
    case_ids = {candidate.case_id for candidate in scope.tasks}
    user_ids = {
        user_id
        for user_id in [
            task.assignee_user_id,
            *(candidate.assignee_user_id for candidate in scope.tasks),
        ]
        if user_id is not None
    }
    user_ids |= {assignment.assigned_user_id for assignment in scope.assignments}
    cases = {
        case.id: case
        for case in session.exec(select(Case).where(sql_attr(Case.id).in_(case_ids))).all()
    }
    users = {
        user.id: user
        for user in (
            session.exec(select(User).where(sql_attr(User.id).in_(user_ids))).all()
            if user_ids
            else []
        )
    }

    def build_task_summary(candidate: Task) -> ReleasePreviewTaskSummary:
        case_item = cases.get(candidate.case_id)
        if case_item is None:
            raise DomainInvariantError("Release preview is missing case context")
        assignee = users.get(candidate.assignee_user_id) if candidate.assignee_user_id else None
        return _build_release_task_summary(
            session,
            task=candidate,
            case=case_item,
            assignee=assignee,
        )

    def build_assignment_summary(
        assignment: AssignmentDecision,
    ) -> ReleasePreviewAssignmentSummary:
        case_item = cases.get(assignment.case_id)
        if case_item is None:
            raise DomainInvariantError("Release preview is missing case context")
        assignee = users.get(assignment.assigned_user_id)
        return _build_release_assignment_summary(
            session,
            assignment=assignment,
            case=case_item,
            assignee=assignee,
        )

    command_target = _admin_release_command_target(
        session,
        task=task,
        contract=RELEASE_DIALOG_ADMIN_RELEASE_CONTRACT,
    )
    restriction_effects = _schema_restriction_effects(
        command_target.release_action.restriction_effects
    )
    if restriction_effects is None:
        raise DomainConflictError("This task release cannot ensure assignment restrictions.")
    started_work = _release_preview_started_work(session, tasks=scope.tasks)
    preview = ReleasePreviewResponse(
        release_action=_schema_release_action(command_target.release_action),
        command_target=_release_command_target_from_action(command_target.release_action),
        target_task=build_task_summary(task),
        affected_tasks=[build_task_summary(candidate) for candidate in scope.tasks],
        affected_assignments=[
            build_assignment_summary(assignment) for assignment in scope.assignments
        ],
        affected_task_count=len(scope.tasks),
        affected_assignment_count=len(scope.assignments),
        restriction_effects=restriction_effects,
        started_work=started_work,
        requires_destructive_confirmation=started_work,
    )
    return ReleasePreviewResult(preview=preview, scope=scope)


def preview_bulk_release(
    session: Session,
    *,
    targets: Sequence[ReleasePreviewTarget],
) -> BulkReleasePreviewResult:
    tasks = _resolve_release_tasks_by_targets(session, targets=targets)
    validation = _validate_generic_release_candidates(
        session,
        tasks,
        contract=BULK_PREVIEW_ADMIN_RELEASE_CONTRACT,
    )
    scope = _release_scope_from_candidates(
        candidates=validation.candidates,
    )
    case_ids = {task.case_id for task in scope.tasks}
    user_ids = {task.assignee_user_id for task in scope.tasks if task.assignee_user_id is not None}
    user_ids |= {assignment.assigned_user_id for assignment in scope.assignments}
    cases = {
        case.id: case
        for case in session.exec(select(Case).where(sql_attr(Case.id).in_(case_ids))).all()
    }
    users = {
        user.id: user
        for user in (
            session.exec(select(User).where(sql_attr(User.id).in_(user_ids))).all()
            if user_ids
            else []
        )
    }

    def build_task_summary(candidate: Task) -> ReleasePreviewTaskSummary:
        case_item = cases.get(candidate.case_id)
        if case_item is None:
            raise DomainInvariantError("Bulk release preview is missing case context")
        assignee = users.get(candidate.assignee_user_id) if candidate.assignee_user_id else None
        return _build_release_task_summary(
            session,
            task=candidate,
            case=case_item,
            assignee=assignee,
        )

    def build_assignment_summary(
        assignment: AssignmentDecision,
    ) -> ReleasePreviewAssignmentSummary:
        case_item = cases.get(assignment.case_id)
        if case_item is None:
            raise DomainInvariantError("Bulk release preview is missing case context")
        assignee = users.get(assignment.assigned_user_id)
        return _build_release_assignment_summary(
            session,
            assignment=assignment,
            case=case_item,
            assignee=assignee,
        )

    restriction_effects = _schema_restriction_effects(
        _combined_restriction_effects(
            [target.release_action.restriction_effects for target in validation.command_targets]
        )
    )
    if restriction_effects is None:
        raise DomainConflictError("This bulk release cannot ensure assignment restrictions.")
    started_work = _release_preview_started_work(session, tasks=scope.tasks)
    preview = BulkReleasePreviewResponse(
        release_actions=[
            _schema_release_action(target.release_action) for target in validation.command_targets
        ],
        command_targets=[
            _release_command_target_from_action(target.release_action)
            for target in validation.command_targets
        ],
        affected_tasks=[build_task_summary(task) for task in scope.tasks],
        affected_assignments=[
            build_assignment_summary(assignment) for assignment in scope.assignments
        ],
        affected_task_count=len(scope.tasks),
        affected_assignment_count=len(scope.assignments),
        restriction_effects=restriction_effects,
        started_work=started_work,
        requires_destructive_confirmation=started_work,
    )
    return BulkReleasePreviewResult(preview=preview, scope=scope)


def release_task_for_reassignment(
    session: Session,
    *,
    target: ReleaseCommandTarget,
    actor: User,
    reason: str,
    path_task_id: str | None = None,
    timer_snapshot: TaskTimerSnapshot | None = None,
) -> ReleaseExecutionResult:
    normalized_reason = _require_reason(reason)
    task = _resolve_release_task_by_target(
        session,
        target=target,
        path_task_id=path_task_id,
    )
    expected_targets_by_task_id = {task.id: target}
    _admin_release_command_target(
        session,
        task=task,
        contract=RELEASE_DIALOG_ADMIN_RELEASE_CONTRACT,
        expected_target=target,
    )

    try:
        results = release_secondary_tasks(
            session,
            requests=[
                SecondaryTaskReleaseRequest(
                    task=task,
                    reason_kind=SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE,
                    reason_note=normalized_reason,
                    timer_snapshot=timer_snapshot,
                    create_restriction=True,
                )
            ],
            actor=actor,
            locked_candidate_validator=lambda candidates: _validate_locked_admin_release_candidates(
                session,
                candidates=candidates,
                contract=RELEASE_DIALOG_ADMIN_RELEASE_CONTRACT,
                expected_targets_by_task_id=expected_targets_by_task_id,
            ),
        )
    except DomainConflictError as exc:
        raise _translate_generic_release_conflict(exc) from exc
    return ReleaseExecutionResult(
        affected_task_count=len(results),
        affected_tasks=_unique_tasks([result.task for result in results]),
        affected_cases=_unique_cases([result.case for result in results]),
    )


def release_task_and_ensure_restriction_for_reassignment(
    session: Session,
    *,
    target: ReleaseCommandTarget,
    actor: User,
    reason: str,
    restricted_user_id: UUID,
    restriction_reason_code: TaskRestrictionReasonCode,
    timer_snapshot: TaskTimerSnapshot | None = None,
):
    normalized_reason = _require_reason(reason)
    if target.assignee_user_id != restricted_user_id:
        raise DomainConflictError(
            "Restricted user must match the current task owner being released."
        )
    task = _resolve_release_task_by_target(session, target=target)
    expected_targets_by_task_id = {task.id: target}
    _admin_release_command_target(
        session,
        task=task,
        contract=RELEASE_AND_BLOCK_CONFLICT_PREVIEW_ADMIN_RELEASE_CONTRACT,
        expected_target=target,
    )

    try:
        results = release_secondary_tasks(
            session,
            requests=[
                SecondaryTaskReleaseRequest(
                    task=task,
                    reason_kind=SecondaryTaskReleaseReason.ADMIN_RESTRICTION_RELEASE_AND_BLOCK,
                    reason_note=normalized_reason,
                    timer_snapshot=timer_snapshot,
                    create_restriction=True,
                    restricted_user_id=restricted_user_id,
                    event_metadata={"restriction_reason_code": restriction_reason_code.value},
                )
            ],
            actor=actor,
            locked_candidate_validator=lambda candidates: _validate_locked_admin_release_candidates(
                session,
                candidates=candidates,
                contract=RELEASE_AND_BLOCK_CONFLICT_PREVIEW_ADMIN_RELEASE_CONTRACT,
                expected_targets_by_task_id=expected_targets_by_task_id,
            ),
        )
    except DomainConflictError as exc:
        raise _translate_generic_release_conflict(exc) from exc
    return results[0]


def bulk_release_tasks(
    session: Session,
    *,
    targets: Sequence[ReleaseCommandTarget],
    actor: User,
    reason: str,
) -> BulkReleaseExecutionResult:
    normalized_reason = _require_reason(reason)
    tasks = _resolve_release_tasks_by_targets(session, targets=targets)
    expected_targets_by_task_id = {target.task_uuid: target for target in targets}
    _admin_release_command_targets(
        session,
        tasks=tasks,
        contract=BULK_PREVIEW_ADMIN_RELEASE_CONTRACT,
        expected_targets_by_task_id=expected_targets_by_task_id,
    )

    try:
        results = release_secondary_tasks(
            session,
            requests=[
                SecondaryTaskReleaseRequest(
                    task=task,
                    reason_kind=SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE,
                    reason_note=normalized_reason,
                    create_restriction=True,
                )
                for task in tasks
            ],
            actor=actor,
            locked_candidate_validator=lambda candidates: _validate_locked_admin_release_candidates(
                session,
                candidates=candidates,
                contract=BULK_PREVIEW_ADMIN_RELEASE_CONTRACT,
                expected_targets_by_task_id=expected_targets_by_task_id,
            ),
        )
    except DomainConflictError as exc:
        raise _translate_generic_release_conflict(exc) from exc
    return BulkReleaseExecutionResult(
        affected_task_count=len(results),
        affected_tasks=_unique_tasks([result.task for result in results]),
        affected_cases=_unique_cases([result.case for result in results]),
    )
