"""Assignment ledger integrity checks and repairs."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlmodel import Session, select
from study_app.models import (
    AssignmentDecision,
    AssignmentOwnershipEndReason,
    AssignmentQueueItem,
    AssignmentQueueReason,
    AssignmentQueueStatus,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    ReviewerEligibilityStatus,
    StudyRole,
    Task,
    TaskAssignmentRestriction,
    TaskRestrictionReasonCode,
    TaskRestrictionStatus,
    TaskStatus,
    TaskWorkArtifact,
)
from study_app.services.admin.shared import enum_value
from study_app.services.assignment_resolution import inspect_active_secondary_assignment_for_audit
from study_app.services.block_planner_shared import task_key_for_role
from study_app.services.secondary_workflow_lifecycle import (
    SecondaryRoleSlotKey,
    refresh_secondary_workflow_query_summary_for_keys,
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.sqltypes import sql_attr


@dataclass(frozen=True)
class ActiveAssignmentRepairResult:
    duplicate_groups: int
    repaired_assignments: int


@dataclass(frozen=True)
class ReleaseIntegrityIssue:
    code: str
    detail: str
    task_id: UUID | None = None
    case_id: UUID | None = None
    role: str | None = None
    user_id: UUID | None = None


def repair_duplicate_active_assignment_decisions(
    session: Session,
    *,
    repaired_at: datetime,
) -> ActiveAssignmentRepairResult:
    active_assignments = list(
        session.exec(
            select(AssignmentDecision).where(
                sql_attr(AssignmentDecision.ownership_ended_at).is_(None)
            )
        ).all()
    )
    assignments_by_case_role: dict[tuple[UUID, str], list[AssignmentDecision]] = defaultdict(list)
    for assignment in active_assignments:
        assignments_by_case_role[(assignment.case_id, enum_value(assignment.role))].append(
            assignment
        )

    duplicate_groups = 0
    repaired_assignments = 0
    summary_keys_to_refresh: set[SecondaryRoleSlotKey] = set()
    summary_task_ids_to_refresh: set[UUID] = set()
    for (case_id, role_value), assignments in assignments_by_case_role.items():
        if len(assignments) <= 1:
            continue
        duplicate_groups += 1
        role = StudyRole(role_value)
        if role != StudyRole.A:
            summary_keys_to_refresh.add(SecondaryRoleSlotKey(case_id=case_id, role=role))
        summary_task_ids_to_refresh.update(
            task_id
            for assignment in assignments
            for task_id in (getattr(assignment, "task_id", None),)
            if task_id is not None
        )
        task = session.exec(
            select(Task).where(Task.case_id == case_id, Task.role == role_value)
        ).first()
        if task is not None and getattr(task, "id", None) is not None:
            summary_task_ids_to_refresh.add(task.id)
        current_assignment_id = (
            task.current_assignment_decision_id
            if task is not None and task.current_assignment_decision_id is not None
            else None
        )
        keep_assignment = next(
            (assignment for assignment in assignments if assignment.id == current_assignment_id),
            None,
        )
        if keep_assignment is None:
            keep_assignment = max(
                assignments,
                key=lambda assignment: (
                    assignment.decided_at,
                    assignment.created_at,
                    str(assignment.id),
                ),
            )
        for assignment in assignments:
            if assignment.id == keep_assignment.id:
                continue
            assignment.ownership_ended_at = repaired_at
            assignment.ownership_end_reason = AssignmentOwnershipEndReason.SUPERSEDED
            assignment.updated_at = repaired_at
            session.add(assignment)
            repaired_assignments += 1
    session.flush()
    if summary_task_ids_to_refresh:
        refresh_secondary_workflow_query_summary_for_tasks(session, summary_task_ids_to_refresh)
    if summary_keys_to_refresh:
        refresh_secondary_workflow_query_summary_for_keys(session, summary_keys_to_refresh)
    return ActiveAssignmentRepairResult(
        duplicate_groups=duplicate_groups,
        repaired_assignments=repaired_assignments,
    )


def audit_secondary_release_integrity(session: Session) -> list[ReleaseIntegrityIssue]:
    issues: list[ReleaseIntegrityIssue] = []
    tasks = list(
        session.exec(
            select(Task).where(sql_attr(Task.role).in_([StudyRole.B, StudyRole.C, StudyRole.D]))
        ).all()
    )
    tasks_by_id = {task.id: task for task in tasks}
    tasks_by_case_role: dict[tuple[UUID, str], list[Task]] = defaultdict(list)
    for task in tasks:
        tasks_by_case_role[(task.case_id, enum_value(task.role))].append(task)
    task_ids = tuple(task.id for task in tasks)
    artifacts_by_task_id: dict[UUID, list[TaskWorkArtifact]] = defaultdict(list)
    if task_ids:
        for artifact in session.exec(
            select(TaskWorkArtifact).where(sql_attr(TaskWorkArtifact.task_id).in_(task_ids))
        ).all():
            artifacts_by_task_id[artifact.task_id].append(artifact)
    all_assignments = list(session.exec(select(AssignmentDecision)).all())
    active_assignments = list(
        assignment for assignment in all_assignments if assignment.ownership_ended_at is None
    )
    active_by_task_id: dict[UUID, list[AssignmentDecision]] = defaultdict(list)
    active_by_case_role: dict[tuple[UUID, str], list[AssignmentDecision]] = defaultdict(list)
    for assignment in active_assignments:
        if assignment.task_id is not None:
            active_by_task_id[assignment.task_id].append(assignment)
        active_by_case_role[(assignment.case_id, enum_value(assignment.role))].append(assignment)
    task_restrictions = list(session.exec(select(TaskAssignmentRestriction)).all())
    expected_skip_restrictions_by_case_task_user = {
        (
            restriction.case_id,
            restriction.task_key,
            restriction.restricted_user_id,
            restriction.reason_code,
        )
        for restriction in task_restrictions
        if restriction.status in {TaskRestrictionStatus.ACTIVE, TaskRestrictionStatus.RESOLVED}
    }

    def task_requires_active_assignment(task: Task) -> bool:
        if task.assignee_user_id is None:
            return False
        return task.status not in {TaskStatus.TASK_LOCKED, TaskStatus.TASK_NEEDS_REASSIGNMENT}

    def current_active_assignment_for_task(task: Task) -> AssignmentDecision | None:
        if task.assignee_user_id is None or task.current_assignment_decision_id is None:
            return None
        for assignment in active_by_task_id.get(task.id, []):
            if (
                assignment.id == task.current_assignment_decision_id
                and assignment.assigned_user_id == task.assignee_user_id
            ):
                return assignment
        return None

    def task_can_have_started_override_confirmation(
        task: Task,
        *,
        queue_item: AssignmentQueueItem,
    ) -> bool:
        if queue_item.task_id != task.id:
            return False
        if queue_item.case_id != task.case_id or enum_value(queue_item.role) != enum_value(
            task.role
        ):
            return False
        if task.status not in {
            TaskStatus.TASK_ASSIGNED,
            TaskStatus.TASK_IN_PROGRESS,
            TaskStatus.TASK_OVERDUE_WARNING,
            TaskStatus.TASK_OVERDUE_ESCALATED,
        }:
            return False
        assignment = current_active_assignment_for_task(task)
        if assignment is None:
            return False
        return queue_item.source_assignment_decision_id == assignment.id

    for task in tasks:
        role_value = enum_value(task.role)
        has_terminal_artifact = any(
            artifact.locked_at is not None or artifact.submitted_at is not None
            for artifact in artifacts_by_task_id.get(task.id, [])
        )
        if has_terminal_artifact and task.status != TaskStatus.TASK_LOCKED:
            issues.append(
                ReleaseIntegrityIssue(
                    code="task_terminal_timestamp_status_mismatch",
                    detail="Task has terminal timestamps but is not in completed status.",
                    task_id=task.id,
                    case_id=task.case_id,
                    role=role_value,
                    user_id=task.assignee_user_id,
                )
            )
        requires_active_assignment = task_requires_active_assignment(task)
        resolution = inspect_active_secondary_assignment_for_audit(
            session,
            task=task,
            strict=False,
        )
        active_assignment = resolution.assignment
        for resolution_issue in resolution.issues:
            if (
                resolution_issue == "assigned_task_missing_active_assignment"
                and not requires_active_assignment
            ):
                continue
            issues.append(
                ReleaseIntegrityIssue(
                    code=resolution_issue,
                    detail=f"Active assignment resolution reported {resolution_issue}.",
                    task_id=task.id,
                    case_id=task.case_id,
                    role=role_value,
                    user_id=task.assignee_user_id,
                )
            )
        if task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT and task.assignee_user_id is not None:
            issues.append(
                ReleaseIntegrityIssue(
                    code="released_task_has_assignee",
                    detail="B/C/D task needs assignment but still has an assignee.",
                    task_id=task.id,
                    case_id=task.case_id,
                    role=role_value,
                    user_id=task.assignee_user_id,
                )
            )
        if (
            requires_active_assignment
            and active_assignment is None
            and "assigned_task_missing_active_assignment" not in resolution.issues
        ):
            issues.append(
                ReleaseIntegrityIssue(
                    code="assigned_task_missing_active_assignment",
                    detail="B/C/D task has an assignee but no active assignment.",
                    task_id=task.id,
                    case_id=task.case_id,
                    role=role_value,
                    user_id=task.assignee_user_id,
                )
            )
        if (
            active_assignment is not None
            and task.current_assignment_decision_id != active_assignment.id
        ):
            issues.append(
                ReleaseIntegrityIssue(
                    code="active_assignment_not_current",
                    detail="Active assignment is not referenced by task current assignment.",
                    task_id=task.id,
                    case_id=task.case_id,
                    role=role_value,
                    user_id=active_assignment.assigned_user_id,
                )
            )
        if active_assignment is not None and task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT:
            issues.append(
                ReleaseIntegrityIssue(
                    code="active_assignment_on_released_task",
                    detail="Active assignment exists on a task awaiting reassignment.",
                    task_id=task.id,
                    case_id=task.case_id,
                    role=role_value,
                    user_id=active_assignment.assigned_user_id,
                )
            )
        if task.current_assignment_decision_id is not None:
            assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
            if assignment is not None and assignment.ownership_ended_at is not None:
                issues.append(
                    ReleaseIntegrityIssue(
                        code="task_current_assignment_ended",
                        detail="Task current assignment points to an ended assignment.",
                        task_id=task.id,
                        case_id=task.case_id,
                        role=role_value,
                    )
                )
        if (
            active_assignment is not None
            and task.assignee_user_id is not None
            and active_assignment.assigned_user_id != task.assignee_user_id
        ):
            issues.append(
                ReleaseIntegrityIssue(
                    code="active_assignment_assignee_mismatch",
                    detail="Active assignment user does not match task assignee.",
                    task_id=task.id,
                    case_id=task.case_id,
                    role=role_value,
                    user_id=task.assignee_user_id,
                )
            )
    for task_id, assignments in active_by_task_id.items():
        if len(assignments) > 1:
            task = tasks_by_id.get(task_id)
            issues.append(
                ReleaseIntegrityIssue(
                    code="duplicate_active_assignments_by_task",
                    detail="Duplicate active assignments exist for the same task.",
                    task_id=task_id,
                    case_id=task.case_id if task is not None else None,
                    role=enum_value(task.role) if task is not None else None,
                )
            )
    for (case_id, role_value), assignments in active_by_case_role.items():
        if len(assignments) > 1:
            issues.append(
                ReleaseIntegrityIssue(
                    code="duplicate_active_assignments_by_case_role",
                    detail="Duplicate active assignments exist for the same case and role.",
                    case_id=case_id,
                    role=role_value,
                )
            )
    for assignment in active_assignments:
        if assignment.role not in {StudyRole.B, StudyRole.C, StudyRole.D}:
            continue
        role_value = enum_value(assignment.role)
        if assignment.task_id is None:
            related_tasks = tasks_by_case_role.get((assignment.case_id, role_value), [])
            related_task = related_tasks[0] if len(related_tasks) == 1 else None
            issues.append(
                ReleaseIntegrityIssue(
                    code="active_assignment_missing_task_link",
                    detail="Active B/C/D assignment is missing its task link.",
                    task_id=related_task.id if related_task is not None else None,
                    case_id=assignment.case_id,
                    role=role_value,
                    user_id=assignment.assigned_user_id,
                )
            )
            if related_task is not None:
                if related_task.current_assignment_decision_id != assignment.id:
                    issues.append(
                        ReleaseIntegrityIssue(
                            code="active_assignment_not_current",
                            detail=(
                                "Active assignment is not referenced by task current assignment."
                            ),
                            task_id=related_task.id,
                            case_id=related_task.case_id,
                            role=role_value,
                            user_id=assignment.assigned_user_id,
                        )
                    )
                if related_task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT:
                    issues.append(
                        ReleaseIntegrityIssue(
                            code="active_assignment_on_released_task",
                            detail="Active assignment exists on a task awaiting reassignment.",
                            task_id=related_task.id,
                            case_id=related_task.case_id,
                            role=role_value,
                            user_id=assignment.assigned_user_id,
                        )
                    )
            continue
        if assignment.task_id not in tasks_by_id:
            issues.append(
                ReleaseIntegrityIssue(
                    code="active_assignment_task_missing",
                    detail="Active B/C/D assignment points to a missing or non-secondary task.",
                    task_id=assignment.task_id,
                    case_id=assignment.case_id,
                    role=role_value,
                    user_id=assignment.assigned_user_id,
                )
            )
    for assignment in all_assignments:
        if assignment.role not in {StudyRole.B, StudyRole.C, StudyRole.D}:
            continue
        task = tasks_by_id.get(assignment.task_id) if assignment.task_id is not None else None
        expected_reason_code = None
        if assignment.reviewer_eligibility_status == ReviewerEligibilityStatus.DECLINED_PRIOR_CARE:
            expected_reason_code = TaskRestrictionReasonCode.PRIOR_CARE_RELATIONSHIP
        elif (
            assignment.reviewer_eligibility_status
            == ReviewerEligibilityStatus.DECLINED_INSUFFICIENT_EXPERTISE
        ):
            expected_reason_code = TaskRestrictionReasonCode.COVERAGE_DECISION
        if expected_reason_code is not None:
            key = (
                assignment.case_id,
                task_key_for_role(StudyRole(str(assignment.role))),
                assignment.assigned_user_id,
                expected_reason_code,
            )
            if key not in expected_skip_restrictions_by_case_task_user:
                issues.append(
                    ReleaseIntegrityIssue(
                        code="reviewer_skip_missing_restriction",
                        detail=(
                            "Reviewer skip release is missing its expected "
                            "restriction ledger entry."
                        ),
                        task_id=task.id if task is not None else assignment.task_id,
                        case_id=assignment.case_id,
                        role=enum_value(assignment.role),
                        user_id=assignment.assigned_user_id,
                    )
                )

    unresolved_statuses = {
        ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
    }
    release_statuses = {
        ReviewerAssignmentConcernStatus.REVIEWER_CONFIRMED_CONCERN,
        ReviewerAssignmentConcernStatus.ADMIN_RELEASED_TASK,
    }
    concerns = list(session.exec(select(ReviewerAssignmentConcern)).all())
    for concern in concerns:
        task = tasks_by_id.get(concern.task_id)
        if task is None:
            continue
        if (
            concern.status in unresolved_statuses
            and task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
            and task.assignee_user_id is None
        ):
            issues.append(
                ReleaseIntegrityIssue(
                    code="active_concern_on_released_task",
                    detail="Active assignment concern exists on a released/unassigned task.",
                    task_id=task.id,
                    case_id=task.case_id,
                    role=enum_value(task.role),
                    user_id=concern.reviewer_user_id,
                )
            )
        if (
            concern.status in unresolved_statuses
            and task.assignee_user_id != concern.reviewer_user_id
        ):
            issues.append(
                ReleaseIntegrityIssue(
                    code="active_concern_reviewer_mismatch",
                    detail="Active assignment concern reviewer no longer matches task assignee.",
                    task_id=task.id,
                    case_id=task.case_id,
                    role=enum_value(task.role),
                    user_id=concern.reviewer_user_id,
                )
            )
        if concern.status in release_statuses and task.assignee_user_id == concern.reviewer_user_id:
            issues.append(
                ReleaseIntegrityIssue(
                    code="released_concern_task_still_assigned_to_reviewer",
                    detail="Assignment concern was resolved as release but task remains assigned.",
                    task_id=task.id,
                    case_id=task.case_id,
                    role=enum_value(task.role),
                    user_id=concern.reviewer_user_id,
                )
            )

    open_queue_items = list(
        session.exec(
            select(AssignmentQueueItem).where(
                AssignmentQueueItem.status == AssignmentQueueStatus.OPEN
            )
        ).all()
    )
    queue_groups: dict[tuple[UUID, str], list[AssignmentQueueItem]] = defaultdict(list)
    for item in open_queue_items:
        queue_groups[(item.case_id, enum_value(item.role))].append(item)
        task = tasks_by_id.get(item.task_id) if item.task_id is not None else None
        if item.reason == AssignmentQueueReason.STARTED_TASK_OVERRIDE_REQUIRED:
            if task is None or not task_can_have_started_override_confirmation(
                task,
                queue_item=item,
            ):
                issues.append(
                    ReleaseIntegrityIssue(
                        code="invalid_started_task_override_queue_item",
                        detail=(
                            "Started-task override queue item is not attached to the "
                            "current live task ownership that requires confirmation."
                        ),
                        task_id=item.task_id,
                        case_id=item.case_id,
                        role=enum_value(item.role),
                        user_id=task.assignee_user_id if task is not None else None,
                    )
                )
            continue
        if task is not None and task.status != TaskStatus.TASK_NEEDS_REASSIGNMENT:
            issues.append(
                ReleaseIntegrityIssue(
                    code="open_queue_task_not_awaiting_reassignment",
                    detail="Open queue item points to a task not awaiting reassignment.",
                    task_id=task.id,
                    case_id=task.case_id,
                    role=enum_value(task.role),
                )
            )
    for (case_id, role), items in queue_groups.items():
        if len(items) > 1:
            issues.append(
                ReleaseIntegrityIssue(
                    code="duplicate_open_queue_items",
                    detail="Duplicate open queue items exist for the same case and role.",
                    task_id=items[0].task_id,
                    case_id=case_id,
                    role=role,
                )
            )
    return issues
