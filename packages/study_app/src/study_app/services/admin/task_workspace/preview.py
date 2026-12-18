"""Preview admin task-workspace services."""

from __future__ import annotations

from typing import cast
from uuid import UUID

from sqlmodel import Session
from study_app.domain_errors import DomainNotFoundError
from study_app.models import StudyBlock
from study_app.schemas_admin import AssignmentPreviewResponse
from study_app.schemas_admin_cases_preview import (
    AdminPreviewCaseListQuery,
    AdminPreviewCasesContextQuery,
)
from study_app.schemas_admin_workspace import (
    AdminAssignmentPlan,
    AdminAssignmentPlanMutationResponse,
    AdminAssignmentPlanPublishMutationResponse,
    AdminWorkspaceCaseDetail,
    AdminWorkspaceCaseListResponse,
    AdminWorkspaceDetailCaseItem,
    AdminWorkspaceRefreshHint,
    AdminWorkspaceTaskDetail,
)
from study_app.services.admin.case_explorer import build_admin_cases_explorer_result
from study_app.services.admin.shared import build_refresh_hint, enum_value
from study_app.services.admin.task_workspace.detail import build_preview_task_detail
from study_app.services.admin.task_workspace.preview_source import resolve_preview_plan_source
from study_app.services.admin.timeline import (
    build_admin_case_timeline,
    list_case_assignment_history,
)
from study_app.services.admin_workspace_projections import (
    _assignment_plan_from_response,
    _available_participant_raters,
    _case_item_from_row,
    _case_item_with_selected_assignment_block,
    _context_metadata,
    _detail_case_item_from_row,
    _draft_task_rows_by_case_role,
    build_additional_restriction_blocked_evaluators,
    build_admin_task_details,
    build_exposure_blocked_evaluators,
    case_lifecycle_summaries_by_case_id,
)
from study_app.services.assignment_exposure import get_case_participants_payload
from study_app.services.block_planner import (
    get_block_planner,
)
from study_app.services.public_ids import resolve_case_by_public_id


def build_assignment_plan(
    session: Session,
    *,
    block: StudyBlock,
    accepted_version_id: UUID | None = None,
    plan_selection: str | None = None,
) -> AdminAssignmentPlan:
    source = resolve_preview_plan_source(
        session,
        block=block,
        accepted_version_id=accepted_version_id,
        plan_selection=plan_selection,
    )
    return _assignment_plan_from_response(
        block=block,
        response=source.response,
        accepted_version_id=source.accepted_version_id,
        plan_selection=source.plan_selection,
    )


def ensure_working_assignment_plan(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
) -> AdminAssignmentPlanMutationResponse:
    response = get_block_planner(session, block=block, actor_user_id=actor_user_id)
    return AdminAssignmentPlanMutationResponse(
        assignment_plan=_assignment_plan_from_response(
            block=block,
            response=response,
            accepted_version_id=None,
            plan_selection="working_draft",
        ),
        refresh_hint=AdminWorkspaceRefreshHint(
            affected_block_ids=[str(block.id)],
            invalidate_case_lists=True,
            invalidate_planner=True,
        ),
    )


def build_case_list(
    session: Session,
    *,
    block: StudyBlock,
    query: AdminPreviewCaseListQuery,
) -> AdminWorkspaceCaseListResponse:
    source = resolve_preview_plan_source(
        session,
        block=block,
        accepted_version_id=query.accepted_version_id,
        plan_selection=query.plan_selection,
    )
    planner = source.response
    visible_case_uuids = {row.case_uuid for row in planner.task_rows}
    preview_a_not_applicable_case_uuids = {
        row.case_uuid
        for row in planner.task_rows
        if enum_value(row.role) == "A"
        and row.task_key == "anes_a_evaluation"
        and row.status == "not_applicable"
    }
    if query.block_phase is not None and enum_value(query.block_phase) != enum_value(block.phase):
        visible_case_uuids = set()
    include_a_not_applicable_filter_option = bool(
        visible_case_uuids.intersection(preview_a_not_applicable_case_uuids)
    )
    explorer_result = build_admin_cases_explorer_result(
        session,
        page=query.page,
        page_size=query.page_size,
        case_id=query.case_id,
        search=query.search,
        constrained_case_uuids=visible_case_uuids,
        selected_block_id=block.id,
        block_phase=None,
        admin_action=(enum_value(query.admin_action) if query.admin_action is not None else None),
        subset_state=query.subset_state,
        case_status=enum_value(query.case_status) if query.case_status is not None else None,
        specialty=query.specialty,
        role_task_statuses={
            "A": enum_value(query.a_status) if query.a_status is not None else "all",
            "B": enum_value(query.b_status) if query.b_status is not None else "all",
            "C": enum_value(query.c_status) if query.c_status is not None else "all",
            "D": enum_value(query.d_status) if query.d_status is not None else "all",
        },
        role_assignees={
            "A": str(query.a_assignee) if query.a_assignee is not None else "all",
            "B": str(query.b_assignee) if query.b_assignee is not None else "all",
            "C": str(query.c_assignee) if query.c_assignee is not None else "all",
            "D": str(query.d_assignee) if query.d_assignee is not None else "all",
        },
        sort_key=query.sort_key,
        sort_direction=query.sort_direction,
        workflow_role=enum_value(query.workflow_role) if query.workflow_role is not None else None,
        workflow_progress=query.workflow_progress,
        draft_task_rows_by_case_role=_draft_task_rows_by_case_role(planner),
        use_draft_role_filters=True,
        use_draft_role_sorts=True,
        include_a_not_applicable_filter_option=include_a_not_applicable_filter_option,
    )
    explorer = explorer_result.response
    rows = list(explorer.items)
    lifecycle_summaries = case_lifecycle_summaries_by_case_id(
        rows,
        summaries_by_case_role=explorer_result.summaries_by_case_role,
        case_level_protocol_case_ids=explorer_result.case_level_protocol_case_ids,
    )
    return AdminWorkspaceCaseListResponse(
        context=_context_metadata(
            mode="preview",
            block_id=block.id,
            accepted_version_id=source.accepted_version_id,
            plan_selection=source.plan_selection,
        ),
        items=[
            _case_item_with_selected_assignment_block(
                _case_item_from_row(
                    session,
                    row,
                    lifecycle_summary=lifecycle_summaries[row.case_uuid],
                ),
                block=block,
            )
            for row in rows
        ],
        total=explorer.total,
        page=explorer.page,
        page_size=explorer.page_size,
        summary=explorer.summary,
        filter_options=explorer.filter_options,
    )


def build_case_detail(
    session: Session,
    *,
    block: StudyBlock,
    case_id: str,
    query: AdminPreviewCasesContextQuery,
) -> AdminWorkspaceCaseDetail:
    source = resolve_preview_plan_source(
        session,
        block=block,
        accepted_version_id=query.accepted_version_id,
        plan_selection=query.plan_selection,
    )
    planner = source.response
    if not any(row.case_id == case_id for row in planner.task_rows):
        raise DomainNotFoundError("Case not found")
    explorer_result = build_admin_cases_explorer_result(
        session,
        page=1,
        page_size=1,
        case_id=case_id,
        constrained_case_uuids={row.case_uuid for row in planner.task_rows},
        selected_block_id=block.id,
        draft_task_rows_by_case_role=_draft_task_rows_by_case_role(planner),
    )
    explorer = explorer_result.response
    if not explorer.items:
        raise DomainNotFoundError("Case not found")
    case = resolve_case_by_public_id(session, case_id)
    if case is None:
        raise DomainNotFoundError("Case not found")
    context = _context_metadata(
        mode="preview",
        block_id=block.id,
        accepted_version_id=source.accepted_version_id,
        plan_selection=source.plan_selection,
    )
    row = explorer.items[0]
    lifecycle_summaries = case_lifecycle_summaries_by_case_id(
        [row],
        summaries_by_case_role=explorer_result.summaries_by_case_role,
        case_level_protocol_case_ids=explorer_result.case_level_protocol_case_ids,
    )
    case_item = _case_item_with_selected_assignment_block(
        _detail_case_item_from_row(
            session,
            row,
            lifecycle_summary=lifecycle_summaries[row.case_uuid],
        ),
        block=block,
    )
    case_item = cast(AdminWorkspaceDetailCaseItem, case_item)
    preview_rows = [row for row in planner.task_rows if row.case_id == case_id]
    return AdminWorkspaceCaseDetail(
        context=context,
        case=case_item,
        task_details=build_admin_task_details(
            session,
            case=case,
            case_item=case_item,
            context=context,
            preview_rows=preview_rows,
        ),
        participants=get_case_participants_payload(session, case=case),
        available_participant_raters=_available_participant_raters(session, case=case),
        additional_restriction_blocked_evaluators=build_additional_restriction_blocked_evaluators(
            session,
            case=case,
        ),
        exposure_blocked_evaluators=build_exposure_blocked_evaluators(
            session,
            case=case,
        ),
        assignment_history=list_case_assignment_history(session, case_id=case_id),
        timeline=build_admin_case_timeline(session, case_id=case_id),
    )


def build_task_detail(
    session: Session,
    *,
    block: StudyBlock,
    case_id: str,
    task_key: str,
    query: AdminPreviewCasesContextQuery,
) -> AdminWorkspaceTaskDetail:
    return build_preview_task_detail(
        session,
        block=block,
        case_id=case_id,
        task_key=task_key,
        accepted_version_id=query.accepted_version_id,
        plan_selection=query.plan_selection,
    )


def assignment_plan_mutation_response(
    *,
    block: StudyBlock,
    response: AssignmentPreviewResponse,
    accepted_version_id: UUID | None,
    invalidate_case_lists: bool = True,
    invalidate_task_lists: bool = False,
) -> AdminAssignmentPlanMutationResponse:
    return AdminAssignmentPlanMutationResponse(
        assignment_plan=_assignment_plan_from_response(
            block=block,
            response=response,
            accepted_version_id=accepted_version_id,
            plan_selection=(
                "accepted_version" if accepted_version_id is not None else "working_draft"
            ),
        ),
        refresh_hint=AdminWorkspaceRefreshHint(
            affected_block_ids=[str(block.id)],
            invalidate_case_lists=invalidate_case_lists,
            invalidate_task_lists=invalidate_task_lists,
            invalidate_planner=True,
        ),
    )


def assignment_plan_from_response(
    *,
    block: StudyBlock,
    response: AssignmentPreviewResponse,
) -> AdminAssignmentPlan:
    return _assignment_plan_from_response(
        block=block,
        response=response,
        accepted_version_id=None,
        plan_selection="working_draft",
    )


def assignment_plan_publish_mutation_response(
    *,
    block: StudyBlock,
    publish,
    snapshot: AssignmentPreviewResponse,
    affected_block_ids: tuple[UUID, ...] | list[UUID] | None = None,
) -> AdminAssignmentPlanPublishMutationResponse:
    refresh_block_ids = {str(block.id)}
    if affected_block_ids is not None:
        refresh_block_ids.update(str(block_id) for block_id in affected_block_ids)
    return AdminAssignmentPlanPublishMutationResponse(
        publish=publish,
        assignment_plan=_assignment_plan_from_response(
            block=block,
            response=snapshot,
            accepted_version_id=publish.accepted_version_id,
            plan_selection="accepted_version",
        ),
        refresh_hint=AdminWorkspaceRefreshHint(
            affected_block_ids=sorted(refresh_block_ids),
            invalidate_case_lists=True,
            invalidate_task_lists=True,
            invalidate_planner=True,
        ),
    )


__all__ = [
    "assignment_plan_from_response",
    "assignment_plan_mutation_response",
    "assignment_plan_publish_mutation_response",
    "build_assignment_plan",
    "build_case_detail",
    "build_case_list",
    "build_task_detail",
    "build_refresh_hint",
    "ensure_working_assignment_plan",
]
