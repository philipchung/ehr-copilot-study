"""Live admin task-workspace services."""

from __future__ import annotations

from sqlmodel import Session
from study_app.schemas_admin_workspace import (
    AdminWorkspaceTaskListAggregates,
    AdminWorkspaceTaskListQuery,
    AdminWorkspaceTaskListResponse,
    AdminWorkspaceTaskMutationResponse,
)
from study_app.services.admin.shared import build_refresh_hint, enum_value
from study_app.services.admin.task_workspace.page import build_admin_task_workspace_live_page


def build_task_list(
    session: Session,
    *,
    query: AdminWorkspaceTaskListQuery,
) -> AdminWorkspaceTaskListResponse:
    page = build_admin_task_workspace_live_page(
        session,
        page=query.page,
        page_size=query.page_size,
        block_id=query.block_id,
        case_id=query.case_id,
        admin_queue=query.admin_queue,
        subset_state=query.subset_state,
        role=enum_value(query.role) if query.role is not None else None,
        rater_user_id=query.rater_user_id,
        status=enum_value(query.live_task_status) if query.live_task_status is not None else None,
        completion_state=query.completion_state,
        task_stage=query.task_stage,
        due_state=query.due_state,
        submitted_state=query.submitted_state,
        assignment_attention_state=query.assignment_attention_state,
        admin_action=(enum_value(query.admin_action) if query.admin_action is not None else None),
        sort_key=query.sort_key,
        sort_direction=query.sort_direction,
    )
    from study_app.services.admin_workspace_projections import _task_list_item_from_live_row

    return AdminWorkspaceTaskListResponse(
        items=[_task_list_item_from_live_row(row) for row in page.items],
        total=page.total,
        page=page.page,
        page_size=page.page_size,
        summary=page.summary,
        aggregates=AdminWorkspaceTaskListAggregates(
            matrix_cells=page.matrix_cells,
            rater_summaries=page.rater_summaries,
            task_summaries=page.task_summaries,
        ),
        filter_options=page.filter_options,
    )


def task_mutation_response(
    *,
    status: str,
    affected_task_count: int,
    refresh_hint,
) -> AdminWorkspaceTaskMutationResponse:
    return AdminWorkspaceTaskMutationResponse(
        status=status,
        affected_task_count=affected_task_count,
        refresh_hint=refresh_hint,
    )


__all__ = [
    "build_refresh_hint",
    "build_task_list",
    "task_mutation_response",
]
