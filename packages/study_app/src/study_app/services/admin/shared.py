"""Shared admin helpers."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, TypeVar, cast
from uuid import UUID

from sqlmodel import Session
from study_app.models import (
    AdminCaseActionStatus,
    AdminTaskActionStatus,
    Case,
    ReviewerAssignmentConcernStatus,
    StudyBlock,
    StudyRole,
    Task,
    TaskStatus,
    TaskWorkArtifact,
    User,
)
from study_app.schemas_admin import AdminCaseTaskCellSummary
from study_app.schemas_admin_workspace import AdminWorkspaceRefreshHint
from study_app.services.public_ids import case_identity_fields, task_identity_fields
from study_app.services.task_state_helpers import (
    current_work_artifact_for_task_read,
    task_stage_for_task_read,
    task_step_for_task_read,
)

MAX_ADMIN_PAGE_SIZE = 50
ROLE_SEQUENCE = (StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D)
TASK_COMPLETION_BUCKET_KEYS = (
    "chart_review_plan_creation",
    "anes_a_eval",
    "anes_b_eval",
    "anes_c_eval",
    "anes_d_eval",
)
ACTIONABLE_ADMIN_ACTION_STATUSES = {
    AdminTaskActionStatus.NEEDS_REASSIGNMENT,
    AdminTaskActionStatus.ASSIGNMENT_CONCERN_ESCALATED,
    AdminTaskActionStatus.PROTOCOL_DEVIATION,
}
ADMIN_ACTION_PRIORITY: tuple[AdminTaskActionStatus, ...] = (
    AdminTaskActionStatus.NEEDS_REASSIGNMENT,
    AdminTaskActionStatus.ASSIGNMENT_CONCERN_ESCALATED,
    AdminTaskActionStatus.PROTOCOL_DEVIATION,
)
TItem = TypeVar("TItem")
OPEN_TASK_STATUSES = {
    TaskStatus.TASK_ASSIGNED.value,
    TaskStatus.TASK_IN_PROGRESS.value,
    TaskStatus.TASK_OVERDUE_WARNING.value,
    TaskStatus.TASK_OVERDUE_ESCALATED.value,
    TaskStatus.TASK_NEEDS_REASSIGNMENT.value,
}
OVERDUE_TASK_STATUSES = {
    TaskStatus.TASK_OVERDUE_WARNING.value,
    TaskStatus.TASK_OVERDUE_ESCALATED.value,
}
_ARTIFACT_NOT_PROVIDED = object()


def enum_value(value: Any) -> str:
    return str(value.value) if hasattr(value, "value") else str(value)


def role_label(role: StudyRole | str) -> str:
    value = enum_value(role)
    return f"Anes-{value}"


def coerce_study_role(role: StudyRole | str) -> StudyRole:
    return role if isinstance(role, StudyRole) else StudyRole(enum_value(role))


def study_component_label(role: StudyRole | str) -> str:
    value = enum_value(role)
    return {
        "A": "Study Component 1",
        "B": "Study Component 2",
        "C": "Study Component 3",
        "D": "Study Component 4",
    }.get(value, f"Study Component {value}")


def workflow_label(role: StudyRole | str) -> str:
    value = enum_value(role)
    return {
        "A": "Anes-A Workflow",
        "B": "Anes-B Evaluation",
        "C": "Anes-C Evaluation",
        "D": "Anes-D Evaluation",
    }.get(value, value)


def humanize(value: Any) -> str:
    return " ".join(part.capitalize() for part in enum_value(value).split("_"))


def normalize_page_size(page_size: int | None) -> int:
    if page_size is None:
        return MAX_ADMIN_PAGE_SIZE
    return max(1, min(MAX_ADMIN_PAGE_SIZE, page_size))


def paginate(items: list[TItem], page: int, page_size: int) -> tuple[list[TItem], int, int]:
    normalized_page = max(1, page)
    normalized_page_size = normalize_page_size(page_size)
    start = (normalized_page - 1) * normalized_page_size
    end = start + normalized_page_size
    return items[start:end], normalized_page, normalized_page_size


def role_task_cell(
    *,
    session: Session,
    role: StudyRole,
    case: Case,
    task: Task | None,
    user_by_id: dict[UUID, User],
    draft_task: Any | None = None,
    artifact: TaskWorkArtifact | None | object = _ARTIFACT_NOT_PROVIDED,
) -> AdminCaseTaskCellSummary:
    if task is None:
        return AdminCaseTaskCellSummary(
            role=role,
            draft_present=bool(
                draft_task
                and getattr(draft_task, "status", None) not in {None, "not_applicable"}
                and not getattr(draft_task, "informational_only", False)
            ),
            draft_assignee_user_id=getattr(draft_task, "planned_assignee_user_id", None),
            draft_assignee_display_name=getattr(draft_task, "planned_assignee_display_name", None),
            draft_status=getattr(draft_task, "status", None),
            draft_task_stage=getattr(draft_task, "task_stage", None),
            draft_candidate_count=int(getattr(draft_task, "candidate_count", 0) or 0),
            draft_unassignable=bool(getattr(draft_task, "is_unassignable", False)),
        )
    assignee = user_by_id.get(task.assignee_user_id) if task.assignee_user_id else None
    identity = task_identity_fields(session, case=case, task=task)
    resolved_artifact: TaskWorkArtifact | None = (
        current_work_artifact_for_task_read(session, task=task)
        if artifact is _ARTIFACT_NOT_PROVIDED
        else cast(TaskWorkArtifact | None, artifact)
    )
    task_step = task_step_for_task_read(session, task=task, artifact=resolved_artifact)
    work_kind = (
        resolved_artifact.work_kind.value
        if resolved_artifact is not None and hasattr(resolved_artifact.work_kind, "value")
        else str(resolved_artifact.work_kind)
        if resolved_artifact is not None
        else "standard"
    )
    return AdminCaseTaskCellSummary(
        role=role,
        task_id=identity["task_id"],
        task_uuid=task.id,
        assignee_user_id=task.assignee_user_id,
        assignee_display_name=assignee.display_name if assignee else None,
        status=task.status,
        task_stage=task_stage_for_task_read(task_status=task.status, task_step=task_step),
        task_step=task_step,
        work_kind=work_kind,
        correction_request_id=(
            resolved_artifact.correction_request_id if resolved_artifact is not None else None
        ),
        due_at=task.due_at,
        submitted_at=resolved_artifact.submitted_at if resolved_artifact is not None else None,
        locked_at=resolved_artifact.locked_at if resolved_artifact is not None else None,
        draft_present=bool(
            draft_task
            and getattr(draft_task, "status", None) not in {None, "not_applicable"}
            and not getattr(draft_task, "informational_only", False)
        ),
        draft_assignee_user_id=getattr(draft_task, "planned_assignee_user_id", None),
        draft_assignee_display_name=getattr(draft_task, "planned_assignee_display_name", None),
        draft_status=getattr(draft_task, "status", None),
        draft_task_stage=getattr(draft_task, "task_stage", None),
        draft_candidate_count=int(getattr(draft_task, "candidate_count", 0) or 0),
        draft_unassignable=bool(getattr(draft_task, "is_unassignable", False)),
    )


def role_task_attr(role_value: str) -> str:
    return {
        "A": "anes_a_workflow",
        "B": "anes_b_evaluation",
        "C": "anes_c_evaluation",
        "D": "anes_d_evaluation",
    }.get(role_value.upper(), f"anes_{role_value.lower()}_evaluation")


def sort_direction_desc(sort_direction: str) -> bool:
    return sort_direction != "asc"


def utcnow_sort_default(value: Any, fallback: Any) -> Any:
    return value if value is not None else fallback


def case_block_context(
    *,
    case: Case,
    assignment_block: StudyBlock | None,
    accrual_block: StudyBlock | None,
) -> dict[str, Any]:
    assignment_block_id = case.block_id
    accrual_block_id = case.accrual_block_id
    return {
        "block_id": assignment_block_id,
        "block_label": assignment_block.display_label if assignment_block is not None else None,
        "block_phase": assignment_block.phase if assignment_block is not None else None,
        "assignment_block_id": assignment_block_id,
        "assignment_block_label": (
            assignment_block.display_label if assignment_block is not None else None
        ),
        "accrual_block_id": accrual_block_id,
        "accrual_block_label": accrual_block.display_label if accrual_block is not None else None,
        "index_accrued_at": case.index_accrued_at,
        "is_carry_forward": bool(
            assignment_block_id is not None
            and accrual_block_id is not None
            and assignment_block_id != accrual_block_id
        ),
    }


def admin_action_label(status: AdminCaseActionStatus | AdminTaskActionStatus | str) -> str:
    return {
        AdminTaskActionStatus.NONE.value: "None",
        AdminTaskActionStatus.NEEDS_REASSIGNMENT.value: "Needs Assignment",
        AdminTaskActionStatus.ASSIGNMENT_CONCERN_ESCALATED.value: "Assignment concern escalated",
        AdminTaskActionStatus.PROTOCOL_DEVIATION.value: "Protocol deviation",
        AdminCaseActionStatus.MULTIPLE.value: "Multiple",
    }.get(enum_value(status), humanize(status))


def task_admin_action_status(
    *,
    task_status: TaskStatus | str | None,
    active_assignment_concern_status: ReviewerAssignmentConcernStatus | str | None,
    has_protocol_deviation: bool,
) -> AdminTaskActionStatus:
    task_status_value = enum_value(task_status) if task_status is not None else None
    active_assignment_concern_status_value = (
        enum_value(active_assignment_concern_status)
        if active_assignment_concern_status is not None
        else None
    )
    if task_status_value == TaskStatus.TASK_NEEDS_REASSIGNMENT.value:
        return AdminTaskActionStatus.NEEDS_REASSIGNMENT
    if (
        active_assignment_concern_status_value
        == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN.value
    ):
        return AdminTaskActionStatus.ASSIGNMENT_CONCERN_ESCALATED
    if has_protocol_deviation:
        return AdminTaskActionStatus.PROTOCOL_DEVIATION
    return AdminTaskActionStatus.NONE


def needs_admin_action(status: AdminCaseActionStatus | AdminTaskActionStatus | str) -> bool:
    return any(
        enum_value(status) == actionable.value for actionable in ACTIONABLE_ADMIN_ACTION_STATUSES
    )


def summarize_case_admin_actions(
    actions: list[tuple[StudyRole, AdminTaskActionStatus]],
) -> tuple[AdminCaseActionStatus, bool, list[str]]:
    active_actions = [
        (role, status) for role, status in actions if status != AdminTaskActionStatus.NONE
    ]
    unique_statuses: set[AdminTaskActionStatus] = {status for _role, status in active_actions}
    if not active_actions:
        return AdminCaseActionStatus.NONE, False, []
    reasons = [
        f"{role_label(role)}: {admin_action_label(status)}"
        for role, status in sorted(active_actions, key=lambda item: item[0].value)
    ]
    if len(unique_statuses) == 1:
        status: AdminTaskActionStatus = next(iter(unique_statuses))
        return AdminCaseActionStatus(enum_value(status)), needs_admin_action(status), reasons
    ordered_statuses = [status for status in ADMIN_ACTION_PRIORITY if status in unique_statuses]
    summary_status = AdminCaseActionStatus.MULTIPLE
    actionable = any(needs_admin_action(status) for status in ordered_statuses)
    return summary_status, actionable, reasons


def build_refresh_hint(
    session: Session,
    *,
    cases: Iterable[Case],
    tasks: Iterable[Task] = (),
    affected_block_ids: Iterable[UUID] = (),
    invalidate_case_lists: bool = True,
    invalidate_task_lists: bool = True,
    invalidate_planner: bool = True,
) -> AdminWorkspaceRefreshHint:
    case_list = list(cases)
    task_list = list(tasks)
    case_ids = [case_identity_fields(session, case=case)["case_id"] for case in case_list]
    task_ids: list[str] = []
    for task in task_list:
        case = next((candidate for candidate in case_list if candidate.id == task.case_id), None)
        if case is None:
            case = session.get(Case, task.case_id)
        if case is None:
            continue
        task_ids.append(task_identity_fields(session, case=case, task=task)["task_id"])
    block_ids = {str(case.block_id) for case in case_list if case.block_id is not None}
    block_ids.update(str(block_id) for block_id in affected_block_ids)
    return AdminWorkspaceRefreshHint(
        affected_case_ids=case_ids,
        affected_task_ids=task_ids,
        affected_block_ids=sorted(block_ids),
        invalidate_case_lists=invalidate_case_lists,
        invalidate_task_lists=invalidate_task_lists,
        invalidate_planner=invalidate_planner and bool(block_ids),
    )
