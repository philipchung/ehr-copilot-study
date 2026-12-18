"""Shared task-detail builders for Browse and Planner Studio."""

from __future__ import annotations

from uuid import UUID

from sqlmodel import Session
from study_app.domain_errors import DomainConflictError, DomainNotFoundError
from study_app.models import Case, StudyBlock, StudyRole, Task
from study_app.schemas_admin_workspace import AdminWorkspaceTaskDetail
from study_app.services.admin.case_explorer import build_admin_cases_explorer_result
from study_app.services.admin.task_workspace.preview_source import resolve_preview_plan_source
from study_app.services.admin_workspace_projections import (
    _case_item_with_selected_assignment_block,
    _context_metadata,
    _detail_case_item_from_row,
    _draft_task_rows_by_case_role,
    build_admin_task_details,
    case_lifecycle_summaries_by_case_id,
)
from study_app.services.assignment_exposure import case_assignment_exposure_excluded_user_ids
from study_app.services.block_planner_candidates import _build_candidate_users
from study_app.services.block_planner_shared import TASK_KEY_TO_ROLE
from study_app.services.public_ids import (
    case_identity_fields,
    resolve_case_by_public_id,
)
from study_app.services.task_restrictions import (
    active_task_restriction_map,
)


def _task_key_for_role(role: StudyRole) -> str:
    for task_key, candidate_role in TASK_KEY_TO_ROLE.items():
        if candidate_role == role:
            return task_key
    raise DomainConflictError("Task detail is only available for mutable evaluator tasks.")


def _validate_mutable_evaluator_role(role: StudyRole) -> StudyRole:
    if role not in {StudyRole.B, StudyRole.C, StudyRole.D}:
        raise DomainConflictError("Live task detail is only available for mutable evaluator tasks.")
    return role


def _live_case_item(session: Session, *, case_id: str):
    explorer_result = build_admin_cases_explorer_result(
        session,
        page=1,
        page_size=1,
        case_id=case_id,
    )
    explorer = explorer_result.response
    if not explorer.items:
        raise DomainNotFoundError("Case not found")
    row = explorer.items[0]
    lifecycle_summaries = case_lifecycle_summaries_by_case_id(
        [row],
        summaries_by_case_role=explorer_result.summaries_by_case_role,
        case_level_protocol_case_ids=explorer_result.case_level_protocol_case_ids,
    )
    return _detail_case_item_from_row(
        session,
        row,
        lifecycle_summary=lifecycle_summaries[row.case_uuid],
    )


def _preview_case_item(session: Session, *, block: StudyBlock, case_id: str, planner):
    explorer_result = build_admin_cases_explorer_result(
        session,
        page=1,
        page_size=1,
        case_id=case_id,
        draft_task_rows_by_case_role=_draft_task_rows_by_case_role(planner),
    )
    explorer = explorer_result.response
    if not explorer.items:
        raise DomainNotFoundError("Case not found")
    row = explorer.items[0]
    lifecycle_summaries = case_lifecycle_summaries_by_case_id(
        [row],
        summaries_by_case_role=explorer_result.summaries_by_case_role,
        case_level_protocol_case_ids=explorer_result.case_level_protocol_case_ids,
    )
    return _case_item_with_selected_assignment_block(
        _detail_case_item_from_row(
            session,
            row,
            lifecycle_summary=lifecycle_summaries[row.case_uuid],
        ),
        block=block,
    )


def _live_candidate_users(
    session: Session,
    *,
    case: Case,
    role: StudyRole,
    current_user_id: UUID | None,
):
    task_key = _task_key_for_role(role)
    restriction_map = active_task_restriction_map(session, case_ids={case.id})
    restriction_exclusions = {
        restriction.restricted_user_id
        for restriction in restriction_map.get((case.id, task_key), [])
    }
    _users, descriptors = _build_candidate_users(
        session,
        role=role,
        current_user_id=current_user_id,
        hard_excluded_ids=case_assignment_exposure_excluded_user_ids(session, case=case),
        explicit_exclusions=set(),
        restriction_exclusions=restriction_exclusions,
    )
    return descriptors, restriction_map.get((case.id, task_key), [])


def _build_task_detail_for_case(
    session: Session,
    *,
    case: Case,
    case_item,
    task_key: str,
    context,
    preview_rows: list | None = None,
) -> AdminWorkspaceTaskDetail:
    task_details = build_admin_task_details(
        session,
        case=case,
        case_item=case_item,
        context=context,
        preview_rows=preview_rows,
        task_keys={task_key},
    )
    detail = next((detail for detail in task_details if detail.task_key == task_key), None)
    if detail is None:
        raise DomainNotFoundError("Task detail unavailable for this evaluator task.")
    return detail


def build_live_task_detail(
    session: Session,
    *,
    task: Task,
) -> AdminWorkspaceTaskDetail:
    case = session.get(Case, task.case_id)
    if case is None:
        raise DomainNotFoundError("Case not found")
    task_role = task.role if isinstance(task.role, StudyRole) else StudyRole(str(task.role))
    task_role = _validate_mutable_evaluator_role(task_role)
    task_key = _task_key_for_role(task_role)
    case_identity = case_identity_fields(session, case=case)
    case_item = _live_case_item(session, case_id=case_identity["case_id"])
    return _build_task_detail_for_case(
        session,
        case=case,
        case_item=case_item,
        task_key=task_key,
        context=_context_metadata(mode="live", block_id=case.block_id),
    )


def build_preview_task_detail(
    session: Session,
    *,
    block: StudyBlock,
    case_id: str,
    task_key: str,
    accepted_version_id: UUID | None = None,
    plan_selection: str | None = "working_draft",
) -> AdminWorkspaceTaskDetail:
    source = resolve_preview_plan_source(
        session,
        block=block,
        accepted_version_id=accepted_version_id,
        plan_selection=plan_selection,
    )
    planner = source.response
    matching_row = next(
        (row for row in planner.task_rows if row.case_id == case_id and row.task_key == task_key),
        None,
    )
    if matching_row is None or matching_row.role is None:
        raise DomainNotFoundError("Task not found")
    case = resolve_case_by_public_id(session, case_id)
    if case is None:
        raise DomainNotFoundError("Case not found")
    case_item = _preview_case_item(session, block=block, case_id=case_id, planner=planner)
    return _build_task_detail_for_case(
        session,
        case=case,
        case_item=case_item,
        task_key=task_key,
        context=_context_metadata(
            mode="preview",
            block_id=block.id,
            accepted_version_id=source.accepted_version_id,
            plan_selection=source.plan_selection,
        ),
        preview_rows=[row for row in planner.task_rows if row.case_id == case_id],
    )
