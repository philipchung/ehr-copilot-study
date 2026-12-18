"""Live admin case services."""

from __future__ import annotations

from sqlmodel import Session
from study_app.domain_errors import DomainNotFoundError
from study_app.models import Case
from study_app.schemas_admin_cases_live import (
    AdminLiveCaseListQuery,
    AdminLiveCasesContextQuery,
)
from study_app.schemas_admin_workspace import (
    AdminWorkspaceCaseDetail,
    AdminWorkspaceCaseListResponse,
    AdminWorkspaceCaseMutationResponse,
)
from study_app.services.admin.case_explorer import build_admin_cases_explorer_result
from study_app.services.admin.shared import build_refresh_hint, enum_value
from study_app.services.admin.timeline import (
    build_admin_case_timeline,
    list_case_assignment_history,
)
from study_app.services.admin_workspace_projections import (
    _available_participant_raters,
    _case_item_from_row,
    _context_metadata,
    _detail_case_item_from_row,
    build_additional_restriction_blocked_evaluators,
    build_admin_task_details,
    build_exposure_blocked_evaluators,
    case_lifecycle_summaries_by_case_id,
)
from study_app.services.assignment_exposure import get_case_participants_payload
from study_app.services.public_ids import case_identity_fields, resolve_case_by_public_id


def build_admin_case_list(
    session: Session,
    *,
    query: AdminLiveCaseListQuery,
) -> AdminWorkspaceCaseListResponse:
    explorer_result = build_admin_cases_explorer_result(
        session,
        page=query.page,
        page_size=query.page_size,
        case_id=query.case_id,
        search=query.search,
        block_id=query.block_id,
        block_phase=enum_value(query.block_phase) if query.block_phase is not None else None,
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
        include_a_not_applicable_filter_option=True,
    )
    explorer = explorer_result.response
    rows = list(explorer.items)
    lifecycle_summaries = case_lifecycle_summaries_by_case_id(
        rows,
        summaries_by_case_role=explorer_result.summaries_by_case_role,
        case_level_protocol_case_ids=explorer_result.case_level_protocol_case_ids,
    )
    return AdminWorkspaceCaseListResponse(
        context=_context_metadata(mode="live", block_id=query.block_id),
        items=[
            _case_item_from_row(
                session,
                row,
                lifecycle_summary=lifecycle_summaries[row.case_uuid],
            )
            for row in rows
        ],
        total=explorer.total,
        page=explorer.page,
        page_size=explorer.page_size,
        summary=explorer.summary,
        filter_options=explorer.filter_options,
    )


def build_admin_case_detail(
    session: Session,
    *,
    case_id: str,
    query: AdminLiveCasesContextQuery,
) -> AdminWorkspaceCaseDetail:
    explorer_result = build_admin_cases_explorer_result(
        session,
        page=1,
        page_size=1,
        case_id=case_id,
    )
    explorer = explorer_result.response
    if not explorer.items:
        raise DomainNotFoundError("Case not found")
    case = resolve_case_by_public_id(session, case_id)
    if case is None:
        raise DomainNotFoundError("Case not found")
    context = _context_metadata(mode="live", block_id=query.block_id)
    row = explorer.items[0]
    lifecycle_summaries = case_lifecycle_summaries_by_case_id(
        [row],
        summaries_by_case_role=explorer_result.summaries_by_case_role,
        case_level_protocol_case_ids=explorer_result.case_level_protocol_case_ids,
    )
    case_item = _detail_case_item_from_row(
        session,
        row,
        lifecycle_summary=lifecycle_summaries[row.case_uuid],
    )
    return AdminWorkspaceCaseDetail(
        context=context,
        case=case_item,
        task_details=build_admin_task_details(
            session,
            case=case,
            case_item=case_item,
            context=context,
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


def case_mutation_response(
    session: Session,
    *,
    case: Case,
    query: AdminLiveCasesContextQuery,
) -> AdminWorkspaceCaseMutationResponse:
    identity = case_identity_fields(session, case=case)
    return AdminWorkspaceCaseMutationResponse(
        case_detail=build_admin_case_detail(
            session,
            case_id=identity["case_id"],
            query=query,
        ),
        refresh_hint=build_refresh_hint(
            session,
            cases=[case],
            invalidate_case_lists=True,
            invalidate_task_lists=True,
            invalidate_planner=True,
        ),
    )
