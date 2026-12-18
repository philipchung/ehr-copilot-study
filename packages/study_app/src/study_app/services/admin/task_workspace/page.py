"""Admin task workspace live read-model helpers."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import case, false, func, or_
from sqlalchemy import select as sa_select
from sqlalchemy.orm import aliased
from sqlmodel import Session, select
from study_app.models import (
    AdminTaskActionStatus,
    AssignmentQueueItem,
    AssignmentQueueReason,
    AssignmentQueueStatus,
    BlockStatus,
    Case,
    CaseParticipant,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    StudyBlock,
    StudyRole,
    Task,
    TaskStatus,
    TaskStep,
    TaskWorkArtifact,
    User,
)
from study_app.schemas_admin import (
    AdminFilterOption,
    AdminTaskWorkspaceFilterOptions,
    AdminTaskWorkspaceMatrixCell,
    AdminTaskWorkspacePageResponse,
    AdminTaskWorkspaceRaterSummary,
    AdminTaskWorkspaceSummary,
    AdminTaskWorkspaceTaskRow,
    AdminTaskWorkspaceTaskSummary,
)
from study_app.schemas_admin_workspace import SecondaryWorkflowLifecyclePayload
from study_app.services.admin.shared import (
    MAX_ADMIN_PAGE_SIZE,
    OPEN_TASK_STATUSES,
    OVERDUE_TASK_STATUSES,
    case_block_context,
    enum_value,
    humanize,
    normalize_page_size,
    role_label,
    sort_direction_desc,
)
from study_app.services.admin_workspace_projections import secondary_lifecycle_payloads_for_keys
from study_app.services.block_planner_shared import LIVE_TASK_WORKSPACE_ROLES
from study_app.services.public_ids import (
    parse_public_id,
    task_identity_fields,
)
from study_app.services.secondary_workflow_lifecycle import (
    SecondaryRoleSlotKey,
    normalize_admin_action_filter,
)
from study_app.services.secondary_workflow_lifecycle.query_summary import (
    repair_secondary_workflow_query_summary_for_task_id_statement_if_needed,
    repair_secondary_workflow_query_summary_for_tasks_if_needed,
    select_secondary_workflow_query_summary,
    task_ids_for_secondary_workflow_admin_action_subquery,
    task_missing_current_secondary_workflow_query_summary,
)
from study_app.services.study_clock import now as study_now
from study_app.services.task_state_helpers import (
    TASK_STAGE_OPTIONS,
    coerce_task_step,
    task_stage_expression,
    task_stage_for_task_read,
    task_stage_label,
    task_stage_sort_expression,
)
from study_app.services.task_work_artifact_read_policy import (
    current_live_task_work_artifact_join_condition,
    task_work_artifact_has_terminal_completion,
    task_work_artifact_terminal_completion_predicate,
)
from study_app.sqltypes import sql_attr

ASSIGNMENT_ROLES = LIVE_TASK_WORKSPACE_ROLES
ASSIGNMENT_ROLE_VALUES = tuple(role.value for role in ASSIGNMENT_ROLES)
LIVE_ASSIGNMENT_STATUS_OPTIONS = (
    TaskStatus.TASK_ASSIGNED.value,
    TaskStatus.TASK_IN_PROGRESS.value,
    TaskStatus.TASK_LOCKED.value,
    TaskStatus.TASK_OVERDUE_WARNING.value,
    TaskStatus.TASK_OVERDUE_ESCALATED.value,
    TaskStatus.TASK_NEEDS_REASSIGNMENT.value,
    TaskStatus.TASK_SUPERSEDED.value,
)
LIVE_ASSIGNMENT_ATTENTION_STATE_OPTIONS = (
    "clear",
    ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE.value,
    ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN.value,
    "protocol_deviation",
)
LIFECYCLE_ADMIN_ACTION_FILTERS = frozenset(
    {
        AdminTaskActionStatus.NEEDS_REASSIGNMENT.value,
        AdminTaskActionStatus.ASSIGNMENT_CONCERN_ESCALATED.value,
        AdminTaskActionStatus.PROTOCOL_DEVIATION.value,
        "action_required",
        "no_action",
        AdminTaskActionStatus.NONE.value,
    }
)


def _task_workspace_filters(
    *,
    statement,
    block_id: UUID | None,
    case_id: str | None,
    admin_queue: str | None,
    subset_state: str | None,
    role: str | None,
    rater_user_id: UUID | None,
    status: str | None,
    completion_state: str | None,
    task_stage: str | None,
    due_state: str | None,
    submitted_state: str | None,
    assignment_attention_state: str | None,
    admin_action: str | None,
    task_stage_column,
    active_assignment_concern_status_column,
    queue_reason_column,
    protocol_task_id_column,
):
    statement = statement.where(sql_attr(Task.role).in_(ASSIGNMENT_ROLE_VALUES))
    if block_id:
        statement = statement.where(sql_attr(Case.block_id) == block_id)
    if case_id:
        try:
            root, suffix = parse_public_id(case_id)
        except ValueError:
            return statement.where(false())
        if suffix != 0x00:
            return statement.where(false())
        statement = statement.where(sql_attr(Case.public_id_root) == root)
    if admin_queue == "yes":
        statement = statement.where(queue_reason_column.is_not(None))
    elif admin_queue == "no":
        statement = statement.where(queue_reason_column.is_(None))
    if subset_state == "yes":
        statement = statement.where(sql_attr(Case.subset_selected).is_(True))
    elif subset_state == "no":
        statement = statement.where(sql_attr(Case.subset_selected).is_(False))
    elif subset_state == "pending":
        statement = statement.where(sql_attr(Case.subset_selected).is_(None))
    if role:
        statement = statement.where(sql_attr(Task.role) == StudyRole(role).value)
    if rater_user_id:
        statement = statement.where(sql_attr(Task.assignee_user_id) == rater_user_id)
    if status:
        statement = statement.where(sql_attr(Task.status) == enum_value(status))
    if completion_state == "completed":
        statement = statement.where(
            sql_attr(Task.assignee_user_id).is_not(None),
            task_work_artifact_terminal_completion_predicate(),
        )
    elif completion_state == "pending":
        statement = statement.where(
            sql_attr(Task.assignee_user_id).is_not(None),
            or_(
                sql_attr(TaskWorkArtifact.id).is_(None),
                ~task_work_artifact_terminal_completion_predicate(),
            ),
        )
    if task_stage:
        statement = statement.where(task_stage_column == task_stage)
    if due_state == "overdue":
        statement = statement.where(
            sql_attr(Task.due_at).is_not(None),
            sql_attr(Task.status).in_(OVERDUE_TASK_STATUSES),
        )
    elif due_state == "scheduled":
        statement = statement.where(
            sql_attr(Task.due_at).is_not(None),
            sql_attr(Task.status).not_in(OVERDUE_TASK_STATUSES),
        )
    elif due_state == "missing":
        statement = statement.where(sql_attr(Task.due_at).is_(None))
    if submitted_state == "submitted":
        statement = statement.where(sql_attr(TaskWorkArtifact.submitted_at).is_not(None))
    elif submitted_state == "locked_only":
        statement = statement.where(
            sql_attr(TaskWorkArtifact.submitted_at).is_(None),
            sql_attr(TaskWorkArtifact.locked_at).is_not(None),
        )
    elif submitted_state == "missing":
        statement = statement.where(
            sql_attr(TaskWorkArtifact.submitted_at).is_(None),
            sql_attr(TaskWorkArtifact.locked_at).is_(None),
        )
    if (
        assignment_attention_state
        == ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE.value
    ):
        statement = statement.where(
            active_assignment_concern_status_column
            == ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE.value
        )
    elif assignment_attention_state == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN.value:
        statement = statement.where(
            active_assignment_concern_status_column
            == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN.value
        )
    elif assignment_attention_state == "protocol_deviation":
        statement = statement.where(protocol_task_id_column.is_not(None))
    elif assignment_attention_state == "clear":
        statement = statement.where(
            active_assignment_concern_status_column.is_(None),
            protocol_task_id_column.is_(None),
        )
    if admin_action == "needs_reassignment":
        statement = statement.where(
            sql_attr(Task.status) == TaskStatus.TASK_NEEDS_REASSIGNMENT.value
        )
    elif admin_action == "assignment_concern_escalated":
        statement = statement.where(
            active_assignment_concern_status_column
            == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN.value
        )
    elif admin_action == "protocol_deviation":
        statement = statement.where(protocol_task_id_column.is_not(None))
    elif admin_action == "action_required":
        statement = statement.where(
            or_(
                sql_attr(Task.status) == TaskStatus.TASK_NEEDS_REASSIGNMENT.value,
                active_assignment_concern_status_column
                == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN.value,
                protocol_task_id_column.is_not(None),
            )
        )
    elif admin_action in {"no_action", "none"}:
        action_task = aliased(Task)
        action_concern_task = aliased(Task)
        action_concern = aliased(ReviewerAssignmentConcern)
        action_protocol_task_ids = task_ids_for_secondary_workflow_admin_action_subquery(
            "protocol_deviation",
            roles=ASSIGNMENT_ROLES,
            include_lifecycle_issue=False,
        )
        action_protocol_task_ids = cast(Any, action_protocol_task_ids)
        statement = statement.where(
            ~sa_select(sql_attr(action_task.id))
            .where(
                sql_attr(action_task.case_id) == sql_attr(Task.case_id),
                sql_attr(action_task.role).in_([StudyRole.B, StudyRole.C, StudyRole.D]),
                sql_attr(action_task.status) == TaskStatus.TASK_NEEDS_REASSIGNMENT.value,
            )
            .correlate(Task)
            .exists(),
            ~sa_select(sql_attr(action_concern.id))
            .join(
                action_concern_task,
                sql_attr(action_concern.task_id) == sql_attr(action_concern_task.id),
            )
            .where(
                sql_attr(action_concern_task.case_id) == sql_attr(Task.case_id),
                sql_attr(action_concern_task.role).in_([StudyRole.B, StudyRole.C, StudyRole.D]),
                sql_attr(action_concern.status)
                == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN.value,
                sql_attr(action_concern.assignment_decision_id)
                == sql_attr(action_concern_task.current_assignment_decision_id),
                sql_attr(action_concern.task_work_artifact_id)
                == sql_attr(action_concern_task.current_work_artifact_id),
            )
            .correlate(Task)
            .exists(),
            ~sa_select(sql_attr(action_protocol_task_ids.c.task_id))
            .where(
                sql_attr(action_protocol_task_ids.c.task_id) == sql_attr(Task.id),
            )
            .correlate(Task)
            .exists(),
        )
    return statement


def _task_workspace_sort_columns(sort_key: str, now: datetime, task_stage_column):
    task_stage_sort = task_stage_sort_expression(task_stage_column)
    return {
        "case_id": [Case.public_id_root],
        "block_label": [func.coalesce(StudyBlock.display_label, "")],
        "assignee_display_name": [func.coalesce(User.display_name, "")],
        "status": [Task.status],
        "task_stage": [task_stage_sort],
        "due_at": [func.coalesce(Task.due_at, now)],
        "submitted_at": [func.coalesce(TaskWorkArtifact.submitted_at, now)],
        "locked_at": [func.coalesce(TaskWorkArtifact.locked_at, now)],
    }.get(sort_key, [func.coalesce(TaskWorkArtifact.locked_at, now)])


def _task_workspace_identity_tie_breaker_columns():
    return [Case.public_id_root, Task.role, Task.id]


def _secondary_slot_key_for_task(*, task: Task, case: Case) -> SecondaryRoleSlotKey:
    return SecondaryRoleSlotKey(
        case_id=case.id,
        role=task.role if isinstance(task.role, StudyRole) else StudyRole(str(task.role)),
    )


def _repair_live_query_summaries_for_statement(
    session: Session,
    statement,
) -> tuple[UUID, ...]:
    return repair_secondary_workflow_query_summary_for_task_id_statement_if_needed(
        session,
        sql_attr(
            statement.with_only_columns(Task.id)
            .where(task_missing_current_secondary_workflow_query_summary(sql_attr(Task.id)))
            .order_by(None)
            .distinct()
        ),
    )


def _task_stage_for_live_row(
    *,
    task: Task,
    work_artifact: TaskWorkArtifact | None,
) -> str:
    task_step = (
        coerce_task_step(work_artifact.task_step) if work_artifact else TaskStep.TASK_STARTED
    )
    return task_stage_for_task_read(task_status=task.status, task_step=task_step)


def _status_bucket_for_live_row(
    *,
    task: Task,
    work_artifact: TaskWorkArtifact | None,
) -> str:
    if task_work_artifact_has_terminal_completion(work_artifact):
        return "completed"
    if task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT:
        return "needs_reassignment"
    if task.status in OVERDUE_TASK_STATUSES:
        return "overdue"
    if task.status == TaskStatus.TASK_IN_PROGRESS:
        return "in_progress"
    return "assigned"


def _task_workspace_status_bucket_expression():
    return case(
        (task_work_artifact_terminal_completion_predicate(), "completed"),
        (
            sql_attr(Task.status) == TaskStatus.TASK_NEEDS_REASSIGNMENT.value,
            "needs_reassignment",
        ),
        (sql_attr(Task.status).in_(OVERDUE_TASK_STATUSES), "overdue"),
        (sql_attr(Task.status) == TaskStatus.TASK_IN_PROGRESS.value, "in_progress"),
        else_="assigned",
    )


def _accumulate_live_row_matrix_counts(
    *,
    task: Task,
    assignee: User | None,
    work_artifact: TaskWorkArtifact | None,
    rater_display_names: dict[UUID, str],
    cell_counts: dict[tuple[UUID, StudyRole], dict[str, int]],
    rater_totals: dict[UUID, dict[str, int]],
    role_totals: dict[StudyRole, dict[str, int]],
) -> None:
    if task.assignee_user_id is None or assignee is None:
        return
    role_value = task.role if isinstance(task.role, StudyRole) else StudyRole(str(task.role))
    bucket = _status_bucket_for_live_row(task=task, work_artifact=work_artifact)
    rater_display_names[task.assignee_user_id] = assignee.display_name
    cell_counts[(task.assignee_user_id, role_value)]["total"] += 1
    cell_counts[(task.assignee_user_id, role_value)][bucket] += 1
    rater_totals[task.assignee_user_id]["total"] += 1
    rater_totals[task.assignee_user_id][bucket] += 1
    role_totals[role_value]["total"] += 1
    role_totals[role_value][bucket] += 1


def _task_row(
    session: Session,
    task: Task,
    case: Case,
    assignment_block: StudyBlock | None,
    accrual_block: StudyBlock | None,
    assignee: User | None,
    work_artifact: TaskWorkArtifact | None,
    *,
    participant_count: int,
    active_assignment_concern_status: ReviewerAssignmentConcernStatus | None,
    queue_reason: AssignmentQueueReason | None,
    queue_entered_at: datetime | None,
    lifecycle: SecondaryWorkflowLifecyclePayload | None = None,
    query_summary=None,
) -> AdminTaskWorkspaceTaskRow:
    query_summary_has_protocol_deviation = bool(
        query_summary is not None and query_summary.has_visible_protocol_deviation
    )
    assignment_attention_state = (
        "protocol_deviation"
        if query_summary_has_protocol_deviation
        else enum_value(active_assignment_concern_status)
        if active_assignment_concern_status is not None
        else "clear"
    )
    task_step = (
        coerce_task_step(work_artifact.task_step) if work_artifact else TaskStep.TASK_STARTED
    )
    task_stage = _task_stage_for_live_row(task=task, work_artifact=work_artifact)
    return AdminTaskWorkspaceTaskRow(
        task_uuid=task.id,
        case_uuid=task.case_id,
        **task_identity_fields(session, case=case, task=task),
        **case_block_context(
            case=case,
            assignment_block=assignment_block,
            accrual_block=accrual_block,
        ),
        subset_selected=case.subset_selected,
        role=task.role if isinstance(task.role, StudyRole) else StudyRole(str(task.role)),
        assignee_user_id=task.assignee_user_id,
        assignee_display_name=assignee.display_name if assignee else None,
        status=task.status,
        task_stage=task_stage,
        task_step=task_step,
        due_at=task.due_at,
        opened_at=work_artifact.opened_at if work_artifact else None,
        started_at=work_artifact.started_at if work_artifact else None,
        submitted_at=work_artifact.submitted_at if work_artifact else None,
        locked_at=work_artifact.locked_at if work_artifact else None,
        case_status=case.status,
        participant_count=participant_count,
        assignment_attention_state=assignment_attention_state,
        active_assignment_concern_status=active_assignment_concern_status,
        in_admin_queue=queue_reason is not None,
        queue_reason=queue_reason,
        queue_entered_at=queue_entered_at,
        has_protocol_deviation=query_summary_has_protocol_deviation,
        lifecycle=lifecycle,
    )


def build_admin_task_workspace_live_page(
    session: Session,
    *,
    page: int = 1,
    page_size: int = MAX_ADMIN_PAGE_SIZE,
    block_id: UUID | None = None,
    case_id: str | None = None,
    admin_queue: str | None = None,
    subset_state: str | None = None,
    role: str | None = None,
    rater_user_id: UUID | None = None,
    status: str | None = None,
    completion_state: str | None = None,
    task_stage: str | None = None,
    due_state: str | None = None,
    submitted_state: str | None = None,
    assignment_attention_state: str | None = None,
    admin_action: str | None = None,
    sort_key: str = "locked_at",
    sort_direction: str = "desc",
) -> AdminTaskWorkspacePageResponse:
    normalized_page = max(1, page)
    normalized_page_size = normalize_page_size(page_size)
    admin_action = normalize_admin_action_filter(admin_action)
    now = study_now(session).astimezone()
    lifecycle_admin_action_filter = (
        admin_action if admin_action in LIFECYCLE_ADMIN_ACTION_FILTERS else None
    )

    concern_subquery = (
        sa_select(
            sql_attr(ReviewerAssignmentConcern.task_id).label("task_id"),
            sql_attr(ReviewerAssignmentConcern.status).label("active_assignment_concern_status"),
        )
        .join(Task, sql_attr(ReviewerAssignmentConcern.task_id) == sql_attr(Task.id))
        .where(
            sql_attr(ReviewerAssignmentConcern.status).in_(
                [
                    ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
                    ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
                ]
            ),
            sql_attr(ReviewerAssignmentConcern.assignment_decision_id)
            == sql_attr(Task.current_assignment_decision_id),
            sql_attr(ReviewerAssignmentConcern.task_work_artifact_id)
            == sql_attr(Task.current_work_artifact_id),
        )
        .subquery()
    )
    protocol_subquery = cast(
        Any,
        task_ids_for_secondary_workflow_admin_action_subquery(
            "protocol_deviation",
            roles=ASSIGNMENT_ROLES,
            include_lifecycle_issue=False,
        ),
    ).alias("live_protocol_deviation_task_ids")
    queue_ranked_subquery = (
        sa_select(
            sql_attr(AssignmentQueueItem.case_id).label("case_id"),
            sql_attr(AssignmentQueueItem.role).label("role"),
            sql_attr(AssignmentQueueItem.reason).label("queue_reason"),
            sql_attr(AssignmentQueueItem.opened_at).label("queue_opened_at"),
            func.row_number()
            .over(
                partition_by=(
                    sql_attr(AssignmentQueueItem.case_id),
                    sql_attr(AssignmentQueueItem.role),
                ),
                order_by=sql_attr(AssignmentQueueItem.opened_at).desc(),
            )
            .label("queue_rank"),
        )
        .where(sql_attr(AssignmentQueueItem.status) == AssignmentQueueStatus.OPEN)
        .subquery()
    )
    queue_subquery = (
        sa_select(
            sql_attr(queue_ranked_subquery.c.case_id),
            sql_attr(queue_ranked_subquery.c.role),
            sql_attr(queue_ranked_subquery.c.queue_reason),
            sql_attr(queue_ranked_subquery.c.queue_opened_at),
        )
        .where(sql_attr(queue_ranked_subquery.c.queue_rank) == 1)
        .subquery()
    )
    task_stage_column = task_stage_expression().label("task_stage")
    base_statement = (
        sa_select(
            Task,
            Case,
            StudyBlock,
            User,
            TaskWorkArtifact,
            sql_attr(concern_subquery.c.active_assignment_concern_status),
            sql_attr(queue_subquery.c.queue_reason),
            sql_attr(queue_subquery.c.queue_opened_at),
            sql_attr(protocol_subquery.c.task_id).label("protocol_task_id"),
        )
        .join(Case, sql_attr(Task.case_id) == sql_attr(Case.id))
        .join(StudyBlock, sql_attr(Case.block_id) == sql_attr(StudyBlock.id), isouter=True)
        .join(User, sql_attr(Task.assignee_user_id) == sql_attr(User.id), isouter=True)
        .join(
            TaskWorkArtifact,
            current_live_task_work_artifact_join_condition(),
            isouter=True,
        )
        .join(
            concern_subquery,
            sql_attr(Task.id) == sql_attr(concern_subquery.c.task_id),
            isouter=True,
        )
        .join(
            queue_subquery,
            (sql_attr(Task.case_id) == sql_attr(queue_subquery.c.case_id))
            & (sql_attr(Task.role) == sql_attr(queue_subquery.c.role)),
            isouter=True,
        )
        .join(
            protocol_subquery,
            sql_attr(Task.id) == sql_attr(protocol_subquery.c.task_id),
            isouter=True,
        )
    )
    summary_dependent_attention_filter = assignment_attention_state in {
        "protocol_deviation",
        "clear",
    }
    if lifecycle_admin_action_filter or summary_dependent_attention_filter:
        repair_candidate_statement = _task_workspace_filters(
            statement=base_statement,
            block_id=block_id,
            case_id=case_id,
            admin_queue=admin_queue,
            subset_state=subset_state,
            role=role,
            rater_user_id=rater_user_id,
            status=status,
            completion_state=completion_state,
            task_stage=task_stage,
            due_state=due_state,
            submitted_state=submitted_state,
            assignment_attention_state=None
            if summary_dependent_attention_filter
            else assignment_attention_state,
            admin_action=None,
            task_stage_column=task_stage_column,
            active_assignment_concern_status_column=(
                concern_subquery.c.active_assignment_concern_status
            ),
            queue_reason_column=queue_subquery.c.queue_reason,
            protocol_task_id_column=protocol_subquery.c.task_id,
        )
        _repair_live_query_summaries_for_statement(session, repair_candidate_statement)

    filtered_statement = _task_workspace_filters(
        statement=base_statement,
        block_id=block_id,
        case_id=case_id,
        admin_queue=admin_queue,
        subset_state=subset_state,
        role=role,
        rater_user_id=rater_user_id,
        status=status,
        completion_state=completion_state,
        task_stage=task_stage,
        due_state=due_state,
        submitted_state=submitted_state,
        assignment_attention_state=assignment_attention_state,
        admin_action=None if lifecycle_admin_action_filter else admin_action,
        task_stage_column=task_stage_column,
        active_assignment_concern_status_column=concern_subquery.c.active_assignment_concern_status,
        queue_reason_column=queue_subquery.c.queue_reason,
        protocol_task_id_column=protocol_subquery.c.task_id,
    )
    lifecycle_matched_task_ids_subquery: Any | None = None
    if lifecycle_admin_action_filter:
        lifecycle_matched_task_ids_subquery = cast(
            Any,
            task_ids_for_secondary_workflow_admin_action_subquery(
                lifecycle_admin_action_filter,
                roles=ASSIGNMENT_ROLES,
                include_lifecycle_issue=False,
            ),
        )
        filtered_statement = filtered_statement.join(
            lifecycle_matched_task_ids_subquery,
            sql_attr(Task.id) == sql_attr(lifecycle_matched_task_ids_subquery.c.task_id),
        )
    ordered_statement = filtered_statement
    for column in _task_workspace_sort_columns(sort_key, now, task_stage_column):
        ordered_statement = ordered_statement.order_by(
            column.asc() if not sort_direction_desc(sort_direction) else column.desc()
        )
    for column in _task_workspace_identity_tie_breaker_columns():
        ordered_statement = ordered_statement.order_by(column.asc())

    rater_display_names: dict[UUID, str] = {}
    cell_counts: dict[tuple[UUID, StudyRole], dict[str, int]] = defaultdict(
        lambda: defaultdict(int)
    )
    rater_totals: dict[UUID, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    role_totals: dict[StudyRole, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    filtered_subquery = filtered_statement.with_only_columns(
        Task.id,
        Task.status,
        task_stage_column,
    ).subquery()
    total = int(
        session.exec(sql_attr(sa_select(func.count()).select_from(filtered_subquery))).one()[0]
    )
    status_counts = {
        enum_value(status_value): int(count)
        for status_value, count in session.exec(
            sql_attr(
                sa_select(sql_attr(filtered_subquery.c.status), func.count())
                .select_from(filtered_subquery)
                .group_by(filtered_subquery.c.status)
            )
        ).all()
    }
    stage_counts = {
        str(stage_value): int(count)
        for stage_value, count in session.exec(
            sql_attr(
                sa_select(sql_attr(filtered_subquery.c.task_stage), func.count())
                .select_from(filtered_subquery)
                .where(sql_attr(filtered_subquery.c.task_stage).is_not(None))
                .group_by(filtered_subquery.c.task_stage)
            )
        ).all()
    }
    page_rows = list(
        session.exec(
            sql_attr(
                ordered_statement.offset((normalized_page - 1) * normalized_page_size).limit(
                    normalized_page_size
                )
            )
        ).all()
    )
    page_task_ids = tuple(task.id for task, *_rest in page_rows)
    repair_secondary_workflow_query_summary_for_tasks_if_needed(
        session,
        page_task_ids,
        limit=normalized_page_size,
    )
    lifecycle_keys = tuple(
        _secondary_slot_key_for_task(task=task, case=case) for task, case, *_rest in page_rows
    )
    lifecycle_payloads: dict[SecondaryRoleSlotKey, SecondaryWorkflowLifecyclePayload]
    lifecycle_payloads = secondary_lifecycle_payloads_for_keys(
        session,
        keys=lifecycle_keys,
        surface="live_row",
        include_restriction_effects=False,
    )
    query_summaries_by_task_id = {
        summary.task_uuid: summary
        for summary in (
            session.exec(
                select_secondary_workflow_query_summary(
                    task_ids=page_task_ids,
                    roles=ASSIGNMENT_ROLES,
                )
            ).all()
            if page_task_ids
            else ()
        )
        if summary.task_uuid is not None
    }
    page_case_ids = {
        case.id
        for (
            _task,
            case,
            _block,
            _assignee,
            _work_artifact,
            _active_assignment_concern_status,
            _queue_reason,
            _queue_opened_at,
            _protocol_task_id,
        ) in page_rows
    }
    participant_counts = {
        case_id: count
        for case_id, count in (
            session.exec(
                sql_attr(
                    sa_select(sql_attr(CaseParticipant.case_id), func.count())
                    .where(
                        sql_attr(CaseParticipant.case_id).in_(page_case_ids),
                        sql_attr(CaseParticipant.removed_at).is_(None),
                    )
                    .group_by(CaseParticipant.case_id)
                )
            ).all()
            if page_case_ids
            else []
        )
    }
    accrual_block_ids = {
        case.accrual_block_id
        for (
            _task,
            case,
            _block,
            _assignee,
            _work_artifact,
            _active_assignment_concern_status,
            _queue_reason,
            _queue_opened_at,
            _protocol_task_id,
        ) in page_rows
        if case.accrual_block_id is not None
    }
    accrual_blocks = {
        block.id: block
        for block in (
            session.exec(
                select(StudyBlock).where(sql_attr(StudyBlock.id).in_(accrual_block_ids))
            ).all()
            if accrual_block_ids
            else []
        )
    }
    items = [
        _task_row(
            session,
            task,
            case,
            block,
            (
                accrual_blocks.get(case.accrual_block_id)
                if case.accrual_block_id is not None
                else None
            ),
            assignee,
            work_artifact,
            participant_count=participant_counts.get(case.id, 0),
            active_assignment_concern_status=(
                active_assignment_concern_status
                if isinstance(active_assignment_concern_status, ReviewerAssignmentConcernStatus)
                else ReviewerAssignmentConcernStatus(str(active_assignment_concern_status))
                if active_assignment_concern_status is not None
                else None
            ),
            queue_reason=(
                queue_reason
                if isinstance(queue_reason, AssignmentQueueReason)
                else AssignmentQueueReason(str(queue_reason))
                if queue_reason is not None
                else None
            ),
            queue_entered_at=queue_opened_at,
            lifecycle=lifecycle_payloads.get(_secondary_slot_key_for_task(task=task, case=case)),
            query_summary=query_summaries_by_task_id.get(task.id),
        )
        for (
            task,
            case,
            block,
            assignee,
            work_artifact,
            active_assignment_concern_status,
            queue_reason,
            queue_opened_at,
            protocol_task_id,
        ) in page_rows
    ]

    matrix_bucket_column = _task_workspace_status_bucket_expression().label("status_bucket")
    block_matrix_statement = _task_workspace_filters(
        statement=(
            sa_select(
                sql_attr(Task.assignee_user_id).label("rater_user_id"),
                sql_attr(User.display_name).label("rater_display_name"),
                sql_attr(Task.role).label("role"),
                matrix_bucket_column,
                func.count().label("bucket_count"),
            )
            .join(Case, sql_attr(Task.case_id) == sql_attr(Case.id))
            .join(StudyBlock, sql_attr(Case.block_id) == sql_attr(StudyBlock.id), isouter=True)
            .join(User, sql_attr(Task.assignee_user_id) == sql_attr(User.id), isouter=True)
            .join(
                TaskWorkArtifact,
                current_live_task_work_artifact_join_condition(),
                isouter=True,
            )
            .join(
                concern_subquery,
                sql_attr(Task.id) == sql_attr(concern_subquery.c.task_id),
                isouter=True,
            )
            .join(
                queue_subquery,
                (sql_attr(Task.case_id) == sql_attr(queue_subquery.c.case_id))
                & (sql_attr(Task.role) == sql_attr(queue_subquery.c.role)),
                isouter=True,
            )
            .join(
                protocol_subquery,
                sql_attr(Task.id) == sql_attr(protocol_subquery.c.task_id),
                isouter=True,
            )
        ),
        block_id=block_id,
        case_id=case_id,
        admin_queue=admin_queue,
        subset_state=None,
        role=None,
        rater_user_id=None,
        status=None,
        completion_state=None,
        task_stage=None,
        due_state=None,
        submitted_state=None,
        assignment_attention_state=None,
        admin_action=None if lifecycle_admin_action_filter else admin_action,
        task_stage_column=task_stage_column,
        active_assignment_concern_status_column=concern_subquery.c.active_assignment_concern_status,
        queue_reason_column=queue_subquery.c.queue_reason,
        protocol_task_id_column=protocol_subquery.c.task_id,
    )
    if lifecycle_matched_task_ids_subquery is not None:
        block_matrix_statement = block_matrix_statement.join(
            lifecycle_matched_task_ids_subquery,
            sql_attr(Task.id) == sql_attr(lifecycle_matched_task_ids_subquery.c.task_id),
        )
    matrix_rows = session.exec(
        sql_attr(
            block_matrix_statement.where(sql_attr(User.id).is_not(None))
            .group_by(
                sql_attr(Task.assignee_user_id),
                sql_attr(User.display_name),
                sql_attr(Task.role),
                matrix_bucket_column,
            )
            .order_by(sql_attr(User.display_name).asc(), sql_attr(Task.role).asc())
        )
    ).all()
    for rater_user_id, rater_display_name, role, bucket, bucket_count in matrix_rows:
        role_value = role if isinstance(role, StudyRole) else StudyRole(str(role))
        count = int(bucket_count)
        rater_display_names[rater_user_id] = str(rater_display_name)
        cell_counts[(rater_user_id, role_value)]["total"] += count
        cell_counts[(rater_user_id, role_value)][str(bucket)] += count
        rater_totals[rater_user_id]["total"] += count
        rater_totals[rater_user_id][str(bucket)] += count
        role_totals[role_value]["total"] += count
        role_totals[role_value][str(bucket)] += count

    matrix_cells = [
        AdminTaskWorkspaceMatrixCell(
            rater_user_id=user_id,
            rater_display_name=rater_display_names[user_id],
            role=role_value,
            total_count=counts.get("total", 0),
            assigned_count=counts.get("assigned", 0),
            in_progress_count=counts.get("in_progress", 0),
            completed_count=counts.get("completed", 0),
            needs_reassignment_count=counts.get("needs_reassignment", 0),
            overdue_count=counts.get("overdue", 0),
        )
        for (user_id, role_value), counts in sorted(
            cell_counts.items(),
            key=lambda item: (rater_display_names[item[0][0]], item[0][1].value),
        )
    ]
    rater_summaries = [
        AdminTaskWorkspaceRaterSummary(
            user_id=user_id,
            display_name=rater_display_names[user_id],
            total_count=counts.get("total", 0),
            assigned_count=counts.get("assigned", 0),
            in_progress_count=counts.get("in_progress", 0),
            completed_count=counts.get("completed", 0),
            needs_reassignment_count=counts.get("needs_reassignment", 0),
            overdue_count=counts.get("overdue", 0),
        )
        for user_id, counts in sorted(
            rater_totals.items(),
            key=lambda item: rater_display_names[item[0]],
        )
    ]
    task_summaries = [
        AdminTaskWorkspaceTaskSummary(
            role=role_value,
            label=role_label(role_value),
            total_count=counts.get("total", 0),
            assigned_count=counts.get("assigned", 0),
            in_progress_count=counts.get("in_progress", 0),
            completed_count=counts.get("completed", 0),
            needs_reassignment_count=counts.get("needs_reassignment", 0),
            overdue_count=counts.get("overdue", 0),
        )
        for role_value, counts in role_totals.items()
    ]

    phase_2_blocks = list(
        session.exec(
            select(StudyBlock)
            .where(
                sql_attr(StudyBlock.phase).in_(
                    (
                        BlockStatus.PHASE_2_QUEUE,
                        BlockStatus.PHASE_2_ACTIVE,
                        BlockStatus.COMPLETE,
                    )
                )
            )
            .order_by(sql_attr(StudyBlock.start_at).desc())
        ).all()
    )
    raters = [
        AdminFilterOption(value=str(summary.user_id), label=summary.display_name)
        for summary in rater_summaries
    ]
    statuses = [
        AdminFilterOption(value=value, label=humanize(value))
        for value in LIVE_ASSIGNMENT_STATUS_OPTIONS
    ]
    return AdminTaskWorkspacePageResponse(
        summary=AdminTaskWorkspaceSummary(
            open_count=sum(status_counts.get(value, 0) for value in OPEN_TASK_STATUSES),
            locked_count=status_counts.get(TaskStatus.TASK_LOCKED.value, 0),
            needs_reassignment_count=status_counts.get(TaskStatus.TASK_NEEDS_REASSIGNMENT.value, 0),
            overdue_count=sum(status_counts.get(value, 0) for value in OVERDUE_TASK_STATUSES),
        ),
        items=items,
        total=total,
        page=normalized_page,
        page_size=normalized_page_size,
        matrix_cells=matrix_cells,
        rater_summaries=rater_summaries,
        task_summaries=sorted(task_summaries, key=lambda item: enum_value(item.role)),
        filter_options=AdminTaskWorkspaceFilterOptions(
            blocks=[
                AdminFilterOption(value=str(block.id), label=block.display_label)
                for block in phase_2_blocks
            ],
            raters=raters,
            statuses=statuses,
            task_stages=[
                AdminFilterOption(value=value, label=task_stage_label(value))
                for value in TASK_STAGE_OPTIONS
                if stage_counts.get(value, 0) > 0
            ],
            roles=[
                AdminFilterOption(value=role.value, label=role_label(role))
                for role in ASSIGNMENT_ROLES
            ],
            assignment_attention_states=[
                AdminFilterOption(value=value, label=humanize(value))
                for value in LIVE_ASSIGNMENT_ATTENTION_STATE_OPTIONS
            ],
        ),
    )
