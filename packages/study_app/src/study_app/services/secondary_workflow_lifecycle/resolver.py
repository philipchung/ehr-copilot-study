"""Batch resolver for secondary workflow lifecycle facts."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from uuid import UUID

from sqlmodel import Session, select
from study_app.models import (
    AssignmentDecision,
    Case,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    StudyRole,
    Task,
    TaskStatus,
    TaskWorkArtifact,
)
from study_app.services.public_ids import task_public_id
from study_app.services.task_work_artifact_status import (
    RESUMABLE_ARTIFACT_STATUSES,
    TERMINAL_ARTIFACT_STATUSES,
    task_work_artifact_status_matches_task,
)
from study_app.services.task_work_evidence import artifact_has_started_work
from study_app.sqltypes import sql_attr

from .enums import (
    ConcernState,
    OwnershipState,
    SecondaryWorkflowFindingCategory,
    SecondaryWorkflowFindingCode,
    SecondaryWorkflowFindingOwner,
    SecondaryWorkflowFindingRepairability,
    SecondaryWorkflowFindingSeverity,
    WorkState,
)
from .facts import SecondaryRoleSlotFacts
from .findings import SecondaryRoleSlotFinding, map_ownership_issue_to_finding
from .keys import SecondaryRoleSlotKey

OPEN_CONCERN_STATUSES = (
    ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
    ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
)
TERMINAL_TASK_STATUSES = {
    TaskStatus.TASK_LOCKED,
    TaskStatus.TASK_SUPERSEDED,
}
ACTIVE_TASK_STATUSES = {
    TaskStatus.TASK_IN_PROGRESS,
    TaskStatus.TASK_OVERDUE_WARNING,
    TaskStatus.TASK_OVERDUE_ESCALATED,
}


def resolve_slot(session: Session, key: SecondaryRoleSlotKey) -> SecondaryRoleSlotFacts:
    return resolve_slots(session, [key])[key]


def resolve_slots(
    session: Session,
    keys: Iterable[SecondaryRoleSlotKey],
) -> dict[SecondaryRoleSlotKey, SecondaryRoleSlotFacts]:
    normalized_keys = tuple(dict.fromkeys(_normalize_key(key) for key in keys))
    if not normalized_keys:
        return {}

    case_ids = {key.case_id for key in normalized_keys}
    roles = {key.role for key in normalized_keys}
    cases_by_id = _load_cases_by_id(session, case_ids)
    tasks_by_key = _load_tasks_by_key(session, case_ids=case_ids, roles=roles)
    task_ids = {task.id for task in tasks_by_key.values()}
    assignments_by_task_id = _load_active_assignments_by_task_id(session, task_ids)
    pointer_assignments_by_id = _load_assignments_by_id(
        session,
        {
            task.current_assignment_decision_id
            for task in tasks_by_key.values()
            if task.current_assignment_decision_id is not None
        },
    )
    assignments_by_case_role = _load_active_assignments_by_case_role(
        session,
        case_ids=case_ids,
        roles=roles,
    )
    assignment_artifact_ids = {
        assignment.task_work_artifact_id
        for assignment_rows in (
            tuple(assignments_by_task_id.values())
            + (tuple(pointer_assignments_by_id.values()),)
            + tuple(assignments_by_case_role.values())
        )
        for assignment in assignment_rows
    }
    artifacts_by_id = _load_artifacts_by_id(
        session,
        {
            task.current_work_artifact_id
            for task in tasks_by_key.values()
            if task.current_work_artifact_id is not None
        }
        | assignment_artifact_ids,
    )
    fallback_artifacts_by_task_id = _load_fallback_artifacts_by_task_id(session, task_ids)
    concerns_by_task_id = _load_open_concerns_by_task_id(session, task_ids)

    resolved: dict[SecondaryRoleSlotKey, SecondaryRoleSlotFacts] = {}
    for key in normalized_keys:
        task = tasks_by_key.get((key.case_id, key.role))
        task_id = task.id if task is not None else None
        pointer_assignment_id = (
            task.current_assignment_decision_id
            if task is not None and task.current_assignment_decision_id is not None
            else None
        )
        resolved[key] = _facts_for_key(
            key,
            task=task,
            case=cases_by_id.get(key.case_id),
            assignments=assignments_by_task_id.get(task_id, ()) if task_id is not None else (),
            pointer_assignment=(
                pointer_assignments_by_id.get(pointer_assignment_id)
                if pointer_assignment_id is not None
                else None
            ),
            case_role_assignments=assignments_by_case_role.get((key.case_id, key.role), ()),
            artifacts_by_id=artifacts_by_id,
            fallback_artifacts=(
                fallback_artifacts_by_task_id.get(task_id, ()) if task_id is not None else ()
            ),
            concerns=concerns_by_task_id.get(task_id, ()) if task_id is not None else (),
        )
    return resolved


def _normalize_key(key: SecondaryRoleSlotKey) -> SecondaryRoleSlotKey:
    return SecondaryRoleSlotKey(
        case_id=key.case_id,
        role=key.role if isinstance(key.role, StudyRole) else StudyRole(str(key.role)),
    )


def _load_cases_by_id(session: Session, case_ids: set[UUID]) -> dict[UUID, Case]:
    return {
        case.id: case
        for case in session.exec(select(Case).where(sql_attr(Case.id).in_(case_ids))).all()
    }


def _load_tasks_by_key(
    session: Session,
    *,
    case_ids: set[UUID],
    roles: set[StudyRole],
) -> dict[tuple[UUID, StudyRole], Task]:
    tasks = session.exec(
        select(Task).where(
            sql_attr(Task.case_id).in_(case_ids),
            sql_attr(Task.role).in_(tuple(roles)),
        )
    ).all()
    return {(task.case_id, StudyRole(str(task.role))): task for task in tasks}


def _load_active_assignments_by_task_id(
    session: Session,
    task_ids: set[UUID],
) -> dict[UUID, tuple[AssignmentDecision, ...]]:
    if not task_ids:
        return {}
    assignments = session.exec(
        select(AssignmentDecision)
        .where(
            sql_attr(AssignmentDecision.task_id).in_(task_ids),
            sql_attr(AssignmentDecision.ownership_ended_at).is_(None),
        )
        .order_by(
            sql_attr(AssignmentDecision.decided_at).desc(),
            sql_attr(AssignmentDecision.id).desc(),
        )
    ).all()
    grouped: dict[UUID, list[AssignmentDecision]] = defaultdict(list)
    for assignment in assignments:
        grouped[assignment.task_id].append(assignment)
    return {task_id: tuple(rows) for task_id, rows in grouped.items()}


def _load_assignments_by_id(
    session: Session,
    assignment_ids: set[UUID],
) -> dict[UUID, AssignmentDecision]:
    if not assignment_ids:
        return {}
    return {
        assignment.id: assignment
        for assignment in session.exec(
            select(AssignmentDecision).where(sql_attr(AssignmentDecision.id).in_(assignment_ids))
        ).all()
    }


def _load_active_assignments_by_case_role(
    session: Session,
    *,
    case_ids: set[UUID],
    roles: set[StudyRole],
) -> dict[tuple[UUID, StudyRole], tuple[AssignmentDecision, ...]]:
    assignments = session.exec(
        select(AssignmentDecision)
        .where(
            sql_attr(AssignmentDecision.case_id).in_(case_ids),
            sql_attr(AssignmentDecision.role).in_(tuple(roles)),
            sql_attr(AssignmentDecision.ownership_ended_at).is_(None),
        )
        .order_by(
            sql_attr(AssignmentDecision.decided_at).desc(),
            sql_attr(AssignmentDecision.id).desc(),
        )
    ).all()
    grouped: dict[tuple[UUID, StudyRole], list[AssignmentDecision]] = defaultdict(list)
    for assignment in assignments:
        grouped[(assignment.case_id, StudyRole(str(assignment.role)))].append(assignment)
    return {key: tuple(rows) for key, rows in grouped.items()}


def _load_artifacts_by_id(
    session: Session,
    artifact_ids: set[UUID | None],
) -> dict[UUID, TaskWorkArtifact]:
    ids = {artifact_id for artifact_id in artifact_ids if artifact_id is not None}
    if not ids:
        return {}
    return {
        artifact.id: artifact
        for artifact in session.exec(
            select(TaskWorkArtifact).where(sql_attr(TaskWorkArtifact.id).in_(ids))
        ).all()
    }


def _load_fallback_artifacts_by_task_id(
    session: Session,
    task_ids: set[UUID],
) -> dict[UUID, tuple[TaskWorkArtifact, ...]]:
    if not task_ids:
        return {}
    artifacts = session.exec(
        select(TaskWorkArtifact)
        .where(
            sql_attr(TaskWorkArtifact.task_id).in_(task_ids),
            sql_attr(TaskWorkArtifact.status).in_(tuple(RESUMABLE_ARTIFACT_STATUSES)),
        )
        .order_by(
            sql_attr(TaskWorkArtifact.updated_at).desc(),
            sql_attr(TaskWorkArtifact.created_at).desc(),
            sql_attr(TaskWorkArtifact.id).desc(),
        )
    ).all()
    grouped: dict[UUID, list[TaskWorkArtifact]] = defaultdict(list)
    for artifact in artifacts:
        grouped[artifact.task_id].append(artifact)
    return {task_id: tuple(rows) for task_id, rows in grouped.items()}


def _load_open_concerns_by_task_id(
    session: Session,
    task_ids: set[UUID],
) -> dict[UUID, tuple[ReviewerAssignmentConcern, ...]]:
    if not task_ids:
        return {}
    concerns = session.exec(
        select(ReviewerAssignmentConcern)
        .where(
            sql_attr(ReviewerAssignmentConcern.task_id).in_(task_ids),
            sql_attr(ReviewerAssignmentConcern.status).in_(OPEN_CONCERN_STATUSES),
        )
        .order_by(
            sql_attr(ReviewerAssignmentConcern.opened_at).desc(),
            sql_attr(ReviewerAssignmentConcern.id).desc(),
        )
    ).all()
    grouped: dict[UUID, list[ReviewerAssignmentConcern]] = defaultdict(list)
    for concern in concerns:
        grouped[concern.task_id].append(concern)
    return {task_id: tuple(rows) for task_id, rows in grouped.items()}


def _facts_for_key(
    key: SecondaryRoleSlotKey,
    *,
    task: Task | None,
    case: Case | None,
    assignments: Sequence[AssignmentDecision],
    pointer_assignment: AssignmentDecision | None,
    case_role_assignments: Sequence[AssignmentDecision],
    artifacts_by_id: dict[UUID, TaskWorkArtifact],
    fallback_artifacts: Sequence[TaskWorkArtifact],
    concerns: Sequence[ReviewerAssignmentConcern],
) -> SecondaryRoleSlotFacts:
    if task is None:
        return SecondaryRoleSlotFacts(
            case_id=key.case_id,
            role=key.role,
            task_uuid=None,
            public_task_id=None,
            assignee_user_id=None,
            current_assignment_id=None,
            current_artifact_id=None,
            ownership_state=OwnershipState.NO_TASK,
            work_state=WorkState.UNKNOWN,
            concern_state=ConcernState.NONE,
            findings=(),
        )

    entity_ids = {"case_id": task.case_id, "task_id": task.id}
    issues: list[str] = []
    task_status = _coerce_task_status(task, issues)
    assignment, assignment_evidence = _assignment_for_task(
        task,
        task_status,
        pointer_assignment,
        assignments,
        case_role_assignments,
        issues,
    )
    effective_assignee_user_id = (
        assignment.assigned_user_id if assignment is not None else task.assignee_user_id
    )
    artifact = _artifact_for_task(
        task,
        assignment,
        artifacts_by_id,
        fallback_artifacts,
        effective_assignee_user_id=effective_assignee_user_id,
        issues=issues,
    )
    for assignment_row in assignment_evidence:
        _validate_assignment(task, assignment_row, issues)
    _validate_artifact(
        task,
        task_status,
        assignment,
        artifact,
        effective_assignee_user_id=effective_assignee_user_id,
        issues=issues,
    )
    findings = [
        map_ownership_issue_to_finding(
            source_issue,
            entity_ids=entity_ids,
            context=(
                {"task_status": str(task.status)} if source_issue == "task_invalid_status" else None
            ),
        )
        for source_issue in dict.fromkeys(issues)
    ]
    findings.extend(_reassignment_findings(task, task_status))
    current_concerns, stale_concerns = _partition_concerns(
        task,
        concerns,
        task_status=task_status,
        current_assignment_id=assignment.id if assignment is not None else None,
        current_artifact_id=artifact.id if artifact is not None else None,
        effective_assignee_user_id=effective_assignee_user_id,
    )
    findings.extend(
        _concern_findings(
            task,
            current_concerns,
            stale_concerns,
            task_status=task_status,
            current_assignment_id=assignment.id if assignment is not None else None,
            current_artifact_id=artifact.id if artifact is not None else None,
            effective_assignee_user_id=effective_assignee_user_id,
        )
    )

    return SecondaryRoleSlotFacts(
        case_id=task.case_id,
        role=StudyRole(str(task.role)),
        task_uuid=task.id,
        public_task_id=(
            task_public_id(task, case_root=case.public_id_root)
            if case is not None and case.public_id_root is not None
            else None
        ),
        assignee_user_id=effective_assignee_user_id,
        current_assignment_id=assignment.id if assignment is not None else None,
        current_artifact_id=artifact.id if artifact is not None else None,
        ownership_state=(
            OwnershipState.ASSIGNED
            if effective_assignee_user_id is not None
            else OwnershipState.UNASSIGNED
        ),
        work_state=_work_state(task_status, artifact, findings),
        concern_state=_concern_state(current_concerns),
        findings=tuple(findings),
    )


def _assignment_for_task(
    task: Task,
    task_status: TaskStatus | None,
    pointer_assignment: AssignmentDecision | None,
    assignments: Sequence[AssignmentDecision],
    case_role_assignments: Sequence[AssignmentDecision],
    issues: list[str],
) -> tuple[AssignmentDecision | None, tuple[AssignmentDecision, ...]]:
    active_pointer_assignment = pointer_assignment
    if task.current_assignment_decision_id is not None:
        if pointer_assignment is None:
            issues.append("task_current_assignment_missing")
        elif pointer_assignment.ownership_ended_at is not None:
            issues.append("task_current_assignment_ended")
            active_pointer_assignment = None
    task_released_for_reassignment = task_status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    if task_released_for_reassignment and task.assignee_user_id is not None:
        issues.append("released_task_has_assignee")
    if len(assignments) > 1:
        issues.append("duplicate_active_assignments_by_task")
    if len(case_role_assignments) > 1:
        issues.append("duplicate_active_assignments_by_case_role")
    task_assignment = assignments[0] if assignments else None
    task_is_terminal = task_status == TaskStatus.TASK_LOCKED
    selected_assignment = (
        active_pointer_assignment
        if active_pointer_assignment is not None
        and _assignment_identity_matches_task(task, active_pointer_assignment)
        else task_assignment
    )
    if (
        active_pointer_assignment is not None
        and task_assignment is not None
        and active_pointer_assignment.id != task_assignment.id
    ):
        issues.append("current_assignment_mismatch")
    if (
        task.assignee_user_id is not None
        and active_pointer_assignment is None
        and task_assignment is None
        and not task_is_terminal
    ):
        issues.append("assigned_task_missing_active_assignment")
    if task.assignee_user_id is None and task_assignment is not None:
        issues.append(
            "active_assignment_on_released_task"
            if task_released_for_reassignment
            else "unassigned_task_has_active_assignment"
        )
    if (
        task.assignee_user_id is not None
        and task.current_assignment_decision_id is None
        and not task_is_terminal
    ):
        issues.append("assigned_task_missing_current_assignment_pointer")
    if task.assignee_user_id is None and task.current_assignment_decision_id is not None:
        issues.append("unassigned_task_has_current_assignment")
    for case_role_assignment in case_role_assignments:
        if case_role_assignment.task_id != task.id:
            issues.append("active_assignment_task_mismatch")
    assignment_evidence = tuple(
        {
            assignment.id: assignment
            for assignment in (
                (active_pointer_assignment,) + tuple(assignments) + tuple(case_role_assignments)
            )
            if assignment is not None
        }.values()
    )
    return selected_assignment, assignment_evidence


def _assignment_identity_matches_task(task: Task, assignment: AssignmentDecision) -> bool:
    if assignment.task_id != task.id or assignment.case_id != task.case_id:
        return False
    try:
        return StudyRole(str(assignment.role)) == StudyRole(str(task.role))
    except ValueError:
        return False


def _coerce_task_status(task: Task, issues: list[str]) -> TaskStatus | None:
    try:
        return TaskStatus(str(task.status))
    except ValueError:
        issues.append("task_invalid_status")
        return None


def _reassignment_findings(
    task: Task,
    task_status: TaskStatus | None,
) -> list[SecondaryRoleSlotFinding]:
    if task_status != TaskStatus.TASK_NEEDS_REASSIGNMENT:
        return []
    return [
        SecondaryRoleSlotFinding(
            code=SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT,
            category=SecondaryWorkflowFindingCategory.REASSIGNMENT,
            severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
            owner=SecondaryWorkflowFindingOwner.ADMIN,
            entity_ids={"case_id": task.case_id, "task_id": task.id},
            context={
                "source_issue": "task_needs_reassignment",
                "task_status": str(task.status),
            },
        )
    ]


def _artifact_for_task(
    task: Task,
    assignment: AssignmentDecision | None,
    artifacts_by_id: dict[UUID, TaskWorkArtifact],
    fallback_artifacts: Sequence[TaskWorkArtifact],
    *,
    effective_assignee_user_id: UUID | None,
    issues: list[str],
) -> TaskWorkArtifact | None:
    task_artifact = None
    if task.current_work_artifact_id is not None:
        task_artifact = artifacts_by_id.get(task.current_work_artifact_id)
        if task_artifact is None:
            issues.append("current_artifact_missing")
        if task.assignee_user_id is None:
            issues.append("unassigned_task_has_current_artifact")

    assignment_artifact = (
        artifacts_by_id.get(assignment.task_work_artifact_id) if assignment is not None else None
    )
    if (
        assignment is not None
        and task.current_work_artifact_id is not None
        and task.current_work_artifact_id != assignment.task_work_artifact_id
    ):
        issues.append("current_artifact_pointer_mismatch")
    if task_artifact is not None and (
        assignment is None or task_artifact.id == assignment.task_work_artifact_id
    ):
        return task_artifact
    if assignment_artifact is not None:
        if task.current_work_artifact_id is None:
            issues.append("assigned_task_missing_current_artifact_pointer")
        return assignment_artifact
    if effective_assignee_user_id is not None:
        has_matching_fallback = any(
            _fallback_artifact_matches_task(
                task,
                artifact,
                effective_assignee_user_id=effective_assignee_user_id,
                issues=issues,
            )
            for artifact in fallback_artifacts
        )
        if has_matching_fallback:
            issues.append("assigned_task_missing_current_artifact_pointer")
        elif task.current_work_artifact_id is None:
            issues.append("assigned_task_missing_current_artifact_pointer")
    if task_artifact is not None:
        return task_artifact
    return None


def _fallback_artifact_matches_task(
    task: Task,
    artifact: TaskWorkArtifact,
    *,
    effective_assignee_user_id: UUID,
    issues: list[str],
) -> bool:
    if artifact.case_id != task.case_id or artifact.owner_user_id != effective_assignee_user_id:
        return False
    try:
        artifact_role = StudyRole(str(artifact.role))
    except ValueError:
        issues.append("current_artifact_invalid_role")
        return False
    return artifact_role == StudyRole(str(task.role))


def _validate_assignment(
    task: Task,
    assignment: AssignmentDecision | None,
    issues: list[str],
) -> None:
    if assignment is None:
        return
    if assignment.case_id != task.case_id:
        issues.append("active_assignment_case_mismatch")
    try:
        assignment_role = StudyRole(str(assignment.role))
    except ValueError:
        issues.append("active_assignment_invalid_role")
    else:
        if assignment_role != StudyRole(str(task.role)):
            issues.append("active_assignment_role_mismatch")
    if assignment.task_id != task.id:
        issues.append("active_assignment_task_mismatch")
    if task.assignee_user_id is not None and assignment.assigned_user_id != task.assignee_user_id:
        issues.append("active_assignment_assignee_mismatch")


def _validate_artifact(
    task: Task,
    task_status: TaskStatus | None,
    assignment: AssignmentDecision | None,
    artifact: TaskWorkArtifact | None,
    *,
    effective_assignee_user_id: UUID | None,
    issues: list[str],
) -> None:
    if artifact is None:
        return
    if artifact.task_id != task.id:
        issues.append("current_artifact_task_mismatch")
    if artifact.case_id != task.case_id:
        issues.append("current_artifact_case_mismatch")
    try:
        artifact_role = StudyRole(str(artifact.role))
    except ValueError:
        issues.append("current_artifact_invalid_role")
    else:
        if artifact_role != StudyRole(str(task.role)):
            issues.append("current_artifact_role_mismatch")
    if (
        effective_assignee_user_id is not None
        and artifact.owner_user_id != effective_assignee_user_id
    ):
        issues.append("current_artifact_owner_mismatch")
    if assignment is not None:
        if artifact.current_assignment_id is None:
            issues.append("current_artifact_assignment_missing")
        elif artifact.current_assignment_id != assignment.id:
            issues.append("current_artifact_assignment_mismatch")
        if assignment.task_work_artifact_id != artifact.id:
            issues.append("active_assignment_artifact_mismatch")
    try:
        if task_status is not None:
            if not task_work_artifact_status_matches_task(
                task_status=task_status,
                artifact_status=artifact.status,
            ):
                issues.append("current_artifact_status_mismatch")
    except ValueError:
        issues.append("current_artifact_status_mismatch")


def _partition_concerns(
    task: Task,
    concerns: Sequence[ReviewerAssignmentConcern],
    *,
    task_status: TaskStatus | None,
    current_assignment_id: UUID | None,
    current_artifact_id: UUID | None,
    effective_assignee_user_id: UUID | None,
) -> tuple[tuple[ReviewerAssignmentConcern, ...], tuple[ReviewerAssignmentConcern, ...]]:
    if task_status == TaskStatus.TASK_NEEDS_REASSIGNMENT:
        return (), tuple(concerns)
    if current_assignment_id is None or current_artifact_id is None:
        return (), tuple(concerns)
    current: list[ReviewerAssignmentConcern] = []
    stale: list[ReviewerAssignmentConcern] = []
    for concern in concerns:
        if (
            concern.assignment_decision_id == current_assignment_id
            and concern.task_work_artifact_id == current_artifact_id
            and concern.reviewer_user_id == effective_assignee_user_id
        ):
            current.append(concern)
        else:
            stale.append(concern)
    return tuple(current), tuple(stale)


def _concern_findings(
    task: Task,
    current_concerns: Sequence[ReviewerAssignmentConcern],
    stale_concerns: Sequence[ReviewerAssignmentConcern],
    *,
    task_status: TaskStatus | None,
    current_assignment_id: UUID | None,
    current_artifact_id: UUID | None,
    effective_assignee_user_id: UUID | None,
) -> list[SecondaryRoleSlotFinding]:
    findings: list[SecondaryRoleSlotFinding] = []
    entity_ids = {"case_id": task.case_id, "task_id": task.id}
    if len(current_concerns) > 1:
        findings.append(
            SecondaryRoleSlotFinding(
                code=SecondaryWorkflowFindingCode.DUPLICATE_ACTIVE_CONCERN,
                category=SecondaryWorkflowFindingCategory.INTEGRITY,
                severity=SecondaryWorkflowFindingSeverity.BLOCKED,
                owner=SecondaryWorkflowFindingOwner.SYSTEM,
                repairability=SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
                entity_ids=entity_ids,
                context={
                    "source_issue": "duplicate_active_concern",
                    "count": len(current_concerns),
                },
            )
        )
    if stale_concerns:
        findings.extend(
            _stale_concern_findings(
                task,
                stale_concerns,
                task_status=task_status,
                current_assignment_id=current_assignment_id,
                current_artifact_id=current_artifact_id,
                effective_assignee_user_id=effective_assignee_user_id,
            )
        )
    current = current_concerns[0] if current_concerns else None
    if current is None:
        return findings
    if current.status == ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE:
        findings.append(
            SecondaryRoleSlotFinding(
                code=SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_PENDING,
                category=SecondaryWorkflowFindingCategory.CONCERN,
                severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
                owner=SecondaryWorkflowFindingOwner.REVIEWER,
                entity_ids={**entity_ids, "concern_id": current.id},
                context={
                    "source_issue": "assignment_concern_pending",
                    "status": str(current.status),
                },
            )
        )
    elif current.status == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN:
        findings.append(
            SecondaryRoleSlotFinding(
                code=SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_ESCALATED,
                category=SecondaryWorkflowFindingCategory.CONCERN,
                severity=SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
                owner=SecondaryWorkflowFindingOwner.ADMIN,
                entity_ids={**entity_ids, "concern_id": current.id},
                context={
                    "source_issue": "assignment_concern_escalated",
                    "status": str(current.status),
                },
            )
        )
    return findings


def _stale_concern_findings(
    task: Task,
    stale_concerns: Sequence[ReviewerAssignmentConcern],
    *,
    task_status: TaskStatus | None,
    current_assignment_id: UUID | None,
    current_artifact_id: UUID | None,
    effective_assignee_user_id: UUID | None,
) -> list[SecondaryRoleSlotFinding]:
    findings: list[SecondaryRoleSlotFinding] = []
    for concern in stale_concerns:
        source_issue = _stale_concern_source_issue(
            concern,
            task_status=task_status,
            effective_assignee_user_id=effective_assignee_user_id,
        )
        repairability = (
            SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE
            if source_issue == "released_concern_task_still_assigned_to_reviewer"
            else SecondaryWorkflowFindingRepairability.AUTO_REPAIRABLE
        )
        findings.append(
            SecondaryRoleSlotFinding(
                code=SecondaryWorkflowFindingCode.STALE_CONCERN_OWNERSHIP,
                category=SecondaryWorkflowFindingCategory.INTEGRITY,
                severity=SecondaryWorkflowFindingSeverity.BLOCKED,
                owner=SecondaryWorkflowFindingOwner.SYSTEM,
                repairability=repairability,
                entity_ids={
                    "case_id": task.case_id,
                    "task_id": task.id,
                    "concern_id": concern.id,
                },
                context={
                    "source_issue": source_issue,
                    "status": str(concern.status),
                    "concern_assignment_decision_id": concern.assignment_decision_id,
                    "current_assignment_decision_id": current_assignment_id,
                    "raw_task_current_assignment_decision_id": (
                        task.current_assignment_decision_id
                    ),
                    "concern_task_work_artifact_id": concern.task_work_artifact_id,
                    "current_work_artifact_id": current_artifact_id,
                    "raw_task_current_work_artifact_id": task.current_work_artifact_id,
                    "concern_reviewer_user_id": concern.reviewer_user_id,
                    "task_assignee_user_id": task.assignee_user_id,
                    "effective_assignee_user_id": effective_assignee_user_id,
                },
            )
        )
    return findings


def _stale_concern_source_issue(
    concern: ReviewerAssignmentConcern,
    *,
    task_status: TaskStatus | None,
    effective_assignee_user_id: UUID | None,
) -> str:
    if (
        task_status == TaskStatus.TASK_NEEDS_REASSIGNMENT
        and effective_assignee_user_id is not None
        and concern.reviewer_user_id == effective_assignee_user_id
    ):
        return "released_concern_task_still_assigned_to_reviewer"
    if effective_assignee_user_id is None:
        return "active_concern_on_released_task"
    if concern.reviewer_user_id != effective_assignee_user_id:
        return "active_concern_reviewer_mismatch"
    return "stale_concern_ownership"


def _concern_state(
    current_concerns: Sequence[ReviewerAssignmentConcern],
) -> ConcernState:
    current = current_concerns[0] if current_concerns else None
    if current is None:
        return ConcernState.NONE
    if current.status == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN:
        return ConcernState.ESCALATED_TO_ADMIN
    return ConcernState.PENDING_REVIEWER_RESPONSE


def _work_state(
    task_status: TaskStatus | None,
    artifact: TaskWorkArtifact | None,
    findings: Sequence[SecondaryRoleSlotFinding],
) -> WorkState:
    if task_status is None:
        return WorkState.UNKNOWN
    if task_status in TERMINAL_TASK_STATUSES:
        return WorkState.TERMINAL
    if artifact is not None and artifact.status in TERMINAL_ARTIFACT_STATUSES:
        return WorkState.TERMINAL
    if any(finding.severity == SecondaryWorkflowFindingSeverity.BLOCKED for finding in findings):
        return WorkState.UNKNOWN
    if task_status in ACTIVE_TASK_STATUSES:
        return WorkState.ACTIVE
    if artifact_has_started_work(artifact):
        return WorkState.ACTIVE
    return WorkState.NOT_STARTED
