"""Admin dashboard analytics queries."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy import select as sa_select
from sqlmodel import Session
from study_app.models import Case, StudyBlock, StudyRole, Task, TaskWorkArtifact
from study_app.schemas_admin import AdminDashboardAnalyticsResponse
from study_app.schemas_operations import (
    AdminTaskCompletionSeries,
    AdminTaskCompletionSeriesBucket,
    AdminWorkflowCaseProgressPoint,
)
from study_app.services.admin.shared import study_component_label, workflow_label
from study_app.services.progress_metrics import (
    build_daily_completion_series,
    copy_task_bucket_template,
    resolve_progress_clock,
    sorted_recent_blocks,
)
from study_app.services.task_work_artifact_read_policy import (
    TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUS_VALUES,
    task_work_artifact_completion_datetime_expression,
    task_work_artifact_matches_task_predicate,
    task_work_artifact_terminal_completion_predicate,
)
from study_app.sqltypes import sql_attr

WORKFLOW_ROLES = (StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D)
SECONDARY_REVIEW_ROLES = (StudyRole.B, StudyRole.C, StudyRole.D)
ROLE_TO_TASK_BUCKET = {
    StudyRole.A: "anes_a_eval",
    StudyRole.B: "anes_b_eval",
    StudyRole.C: "anes_c_eval",
    StudyRole.D: "anes_d_eval",
}


def _non_void_case_condition():
    return sql_attr(Case.status) != "case_void"


def _terminal_artifact_status_condition():
    return sql_attr(TaskWorkArtifact.status).in_(
        TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUS_VALUES
    )


def _case_accrual_block_expression():
    return func.coalesce(sql_attr(Case.accrual_block_id), sql_attr(Case.block_id))


def _completion_datetime_expression():
    return task_work_artifact_completion_datetime_expression(artifact=TaskWorkArtifact)


def _completion_event_rows_for_role(
    session: Session,
    *,
    role: StudyRole,
) -> list[tuple[datetime, str]]:
    rows = session.exec(
        sql_attr(
            sa_select(
                func.max(_completion_datetime_expression()).label("completed_at"),
            )
            .select_from(Case)
            .join(Task, sql_attr(Task.case_id) == sql_attr(Case.id))
            .join(TaskWorkArtifact, task_work_artifact_matches_task_predicate())
            .where(
                _non_void_case_condition(),
                sql_attr(Task.role) == role,
                task_work_artifact_terminal_completion_predicate(),
            )
            .group_by(sql_attr(Task.id))
        )
    ).all()
    task_key = ROLE_TO_TASK_BUCKET[role]
    return [(completed_at, task_key) for (completed_at,) in rows if completed_at is not None]


def _anes_a_workflow_completion_events(session: Session) -> list[tuple[datetime, str]]:
    rows = session.exec(
        sql_attr(
            sa_select(
                func.coalesce(
                    func.max(sql_attr(TaskWorkArtifact.updated_plan_completed_at)),
                    func.max(sql_attr(TaskWorkArtifact.chat_ehr_chart_review_completed_at)),
                ).label("completed_at"),
            )
            .select_from(Case)
            .join(Task, sql_attr(Task.case_id) == sql_attr(Case.id))
            .join(TaskWorkArtifact, task_work_artifact_matches_task_predicate())
            .where(
                _non_void_case_condition(),
                sql_attr(Task.role) == StudyRole.A,
                _terminal_artifact_status_condition(),
                or_(
                    sql_attr(TaskWorkArtifact.updated_plan_completed_at).is_not(None),
                    sql_attr(TaskWorkArtifact.chat_ehr_chart_review_completed_at).is_not(None),
                ),
            )
            .group_by(sql_attr(Task.id))
        )
    ).all()
    return [
        (completed_at, "chart_review_plan_creation")
        for (completed_at,) in rows
        if completed_at is not None
    ]


def _anes_a_subset_completion_events(session: Session) -> list[tuple[datetime, str]]:
    rows = session.exec(
        sql_attr(
            sa_select(
                func.max(_completion_datetime_expression()).label("completed_at"),
            )
            .select_from(Case)
            .join(Task, sql_attr(Task.case_id) == sql_attr(Case.id))
            .join(TaskWorkArtifact, task_work_artifact_matches_task_predicate())
            .where(
                _non_void_case_condition(),
                sql_attr(Case.subset_selected).is_(True),
                sql_attr(Task.role) == StudyRole.A,
                task_work_artifact_terminal_completion_predicate(),
            )
            .group_by(sql_attr(Task.id))
        )
    ).all()
    return [
        (completed_at, ROLE_TO_TASK_BUCKET[StudyRole.A])
        for (completed_at,) in rows
        if completed_at is not None
    ]


def _task_completion_events(session: Session) -> list[tuple[datetime, str]]:
    events = _anes_a_workflow_completion_events(session)
    events.extend(_anes_a_subset_completion_events(session))
    for role in SECONDARY_REVIEW_ROLES:
        events.extend(_completion_event_rows_for_role(session, role=role))
    return events


def _count_rows_by_block(
    session: Session,
    *,
    role: StudyRole | None,
    task_key: str,
    block_ids: Iterable[UUID],
    subset_selected: bool | None = None,
    workflow_completion: bool = False,
) -> list[tuple[UUID, str, int]]:
    block_id_tuple = tuple(block_ids)
    if not block_id_tuple:
        return []
    block_expression = _case_accrual_block_expression().label("block_id")
    statement = (
        sa_select(block_expression, func.count(func.distinct(sql_attr(Case.id))).label("count"))
        .select_from(Case)
        .join(Task, sql_attr(Task.case_id) == sql_attr(Case.id))
        .join(TaskWorkArtifact, task_work_artifact_matches_task_predicate())
        .where(
            _non_void_case_condition(),
            block_expression.in_(block_id_tuple),
        )
        .group_by(block_expression)
    )
    if role is not None:
        statement = statement.where(sql_attr(Task.role) == role)
    if subset_selected is not None:
        statement = statement.where(sql_attr(Case.subset_selected).is_(subset_selected))
    if workflow_completion:
        statement = statement.where(
            _terminal_artifact_status_condition(),
            or_(
                sql_attr(TaskWorkArtifact.updated_plan_completed_at).is_not(None),
                sql_attr(TaskWorkArtifact.chat_ehr_chart_review_completed_at).is_not(None),
            ),
        )
    else:
        statement = statement.where(task_work_artifact_terminal_completion_predicate())

    return [
        (block_id, task_key, int(count))
        for block_id, count in session.exec(sql_attr(statement)).all()
        if block_id is not None
    ]


def _case_block_completion_series(
    session: Session,
    *,
    recent_blocks: list[StudyBlock],
) -> list[AdminTaskCompletionSeriesBucket]:
    block_buckets = [
        AdminTaskCompletionSeriesBucket(
            label=block.display_label,
            start_at=block.start_at,
            end_at=block.end_at,
            block_id=block.id,
            tasks=copy_task_bucket_template(),
            total=0,
        )
        for block in recent_blocks
    ]
    bucket_by_block_id = {bucket.block_id: bucket for bucket in block_buckets if bucket.block_id}
    block_ids = tuple(bucket_by_block_id)

    rows: list[tuple[UUID, str, int]] = []
    rows.extend(
        _count_rows_by_block(
            session,
            role=StudyRole.A,
            task_key="chart_review_plan_creation",
            block_ids=block_ids,
            workflow_completion=True,
        )
    )
    rows.extend(
        _count_rows_by_block(
            session,
            role=StudyRole.A,
            task_key=ROLE_TO_TASK_BUCKET[StudyRole.A],
            block_ids=block_ids,
            subset_selected=True,
        )
    )
    for role in SECONDARY_REVIEW_ROLES:
        rows.extend(
            _count_rows_by_block(
                session,
                role=role,
                task_key=ROLE_TO_TASK_BUCKET[role],
                block_ids=block_ids,
            )
        )

    for block_id, task_key, count in rows:
        bucket = bucket_by_block_id.get(block_id)
        if bucket is None:
            continue
        bucket.tasks[task_key] += count
        bucket.total += count
    return block_buckets


def _workflow_case_progress(session: Session) -> list[AdminWorkflowCaseProgressPoint]:
    assigned_counts = {
        StudyRole(str(role)): int(count)
        for role, count in session.exec(
            sql_attr(
                sa_select(sql_attr(Task.role), func.count(func.distinct(sql_attr(Task.case_id))))
                .select_from(Case)
                .join(Task, sql_attr(Task.case_id) == sql_attr(Case.id))
                .where(
                    _non_void_case_condition(),
                    sql_attr(Task.role).in_(WORKFLOW_ROLES),
                    sql_attr(Task.assignee_user_id).is_not(None),
                )
                .group_by(sql_attr(Task.role))
            )
        ).all()
    }
    completed_counts = {
        StudyRole(str(role)): int(count)
        for role, count in session.exec(
            sql_attr(
                sa_select(sql_attr(Task.role), func.count(func.distinct(sql_attr(Task.case_id))))
                .select_from(Case)
                .join(Task, sql_attr(Task.case_id) == sql_attr(Case.id))
                .join(TaskWorkArtifact, task_work_artifact_matches_task_predicate())
                .where(
                    _non_void_case_condition(),
                    sql_attr(Task.role).in_(WORKFLOW_ROLES),
                    task_work_artifact_terminal_completion_predicate(),
                )
                .group_by(sql_attr(Task.role))
            )
        ).all()
    }
    return [
        AdminWorkflowCaseProgressPoint(
            workflow_role=role,
            component_label=study_component_label(role),
            workflow_label=workflow_label(role),
            assigned_count=assigned_counts.get(role, 0),
            completed_count=completed_counts.get(role, 0),
        )
        for role in WORKFLOW_ROLES
    ]


def build_admin_dashboard_analytics(session: Session) -> AdminDashboardAnalyticsResponse:
    resolved_settings, today = resolve_progress_clock(session)
    recent_blocks = sorted_recent_blocks(session)

    return AdminDashboardAnalyticsResponse(
        completed_task_series=AdminTaskCompletionSeries(
            daily_28d=build_daily_completion_series(
                events=_task_completion_events(session),
                settings=resolved_settings,
                today=today,
                window_days=28,
            ),
            by_block_8=_case_block_completion_series(session, recent_blocks=recent_blocks),
        ),
        workflow_case_progress=_workflow_case_progress(session),
    )
