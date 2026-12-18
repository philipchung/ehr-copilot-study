"""Admin task-workspace preview and planner routes."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Request
from sqlmodel import Session

from study_app.auth.deps import require_role
from study_app.dependencies import get_session
from study_app.models import StudyBlock, User, UserRole
from study_app.routes._helpers import (
    AdminTaskKeyPath,
    PublicCaseIdPath,
    reject_legacy_planner_query_params,
    run_domain_action,
)
from study_app.schemas_admin import (
    AssignmentPreviewAcceptRequest,
    AssignmentPreviewRecomputeRequest,
    AssignmentPreviewResetRequest,
)
from study_app.schemas_admin_cases_preview import (
    AdminPreviewCaseListQuery,
    AdminPreviewCasesContextQuery,
)
from study_app.schemas_admin_workspace import (
    AdminAssignmentPlan,
    AdminAssignmentPlanMutationResponse,
    AdminAssignmentPlanPublishMutationResponse,
    AdminAssignmentPlanPublishRequest,
    AdminWorkspaceCaseDetail,
    AdminWorkspaceCaseListResponse,
    AdminWorkspaceTaskDetail,
)
from study_app.services.admin.task_workspace.commands import (
    publish_planner_version_command,
    recompute_planner_working_draft_command,
    require_preview_block,
    reset_planner_working_draft_command,
    restore_planner_version_command,
    save_planner_version_command,
)
from study_app.services.admin.task_workspace.preview import (
    build_assignment_plan,
    build_case_detail,
    build_case_list,
    build_task_detail,
    ensure_working_assignment_plan,
)


def _reject_legacy_planner_route_query_params(request: Request) -> None:
    reject_legacy_planner_query_params(request.query_params.keys())


router = APIRouter(
    prefix="/admin/task-workspace/preview",
    tags=["admin_task_workspace"],
    dependencies=[Depends(_reject_legacy_planner_route_query_params)],
)


def _require_preview_block(session: Session, block_id: UUID) -> StudyBlock:
    return run_domain_action(session, lambda: require_preview_block(session, block_id))


@router.get("/blocks/{block_id}", response_model=AdminAssignmentPlan)
def admin_assignment_plan(
    block_id: UUID,
    accepted_version_id: UUID | None = None,
    plan_selection: Literal["working_draft", "latest_saved", "accepted_version"] | None = None,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminAssignmentPlan:
    block = _require_preview_block(session, block_id)
    return run_domain_action(
        session,
        lambda: build_assignment_plan(
            session,
            block=block,
            accepted_version_id=accepted_version_id,
            plan_selection=plan_selection,
        ),
        commit=True,
    )


@router.get("/blocks/{block_id}/cases", response_model=AdminWorkspaceCaseListResponse)
def preview_cases(
    block_id: UUID,
    query: Annotated[AdminPreviewCaseListQuery, Depends()],
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceCaseListResponse:
    block = _require_preview_block(session, block_id)
    return run_domain_action(
        session,
        lambda: build_case_list(session, block=block, query=query),
        commit=True,
    )


@router.get("/blocks/{block_id}/cases/{case_id}", response_model=AdminWorkspaceCaseDetail)
def preview_case_detail(
    block_id: UUID,
    case_id: PublicCaseIdPath,
    query: Annotated[AdminPreviewCasesContextQuery, Depends()],
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceCaseDetail:
    block = _require_preview_block(session, block_id)
    return run_domain_action(
        session,
        lambda: build_case_detail(session, block=block, case_id=case_id, query=query),
        commit=True,
    )


@router.get(
    "/blocks/{block_id}/cases/{case_id}/tasks/{task_key}",
    response_model=AdminWorkspaceTaskDetail,
)
def preview_task_detail(
    block_id: UUID,
    case_id: PublicCaseIdPath,
    task_key: AdminTaskKeyPath,
    query: Annotated[AdminPreviewCasesContextQuery, Depends()],
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceTaskDetail:
    block = _require_preview_block(session, block_id)
    return run_domain_action(
        session,
        lambda: build_task_detail(
            session,
            block=block,
            case_id=case_id,
            task_key=task_key,
            query=query,
        ),
        commit=True,
    )


@router.put("/blocks/{block_id}/working-draft", response_model=AdminAssignmentPlanMutationResponse)
def ensure_working_assignment_plan_route(
    block_id: UUID,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminAssignmentPlanMutationResponse:
    block = _require_preview_block(session, block_id)
    return run_domain_action(
        session,
        lambda: ensure_working_assignment_plan(
            session,
            block=block,
            actor_user_id=admin.id,
        ),
        commit=True,
    )


@router.post(
    "/blocks/{block_id}/working-draft/recompute",
    response_model=AdminAssignmentPlanMutationResponse,
)
def recompute_planner_working_draft(
    block_id: UUID,
    payload: AssignmentPreviewRecomputeRequest | None = Body(default=None),
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminAssignmentPlanMutationResponse:
    block = _require_preview_block(session, block_id)
    return run_domain_action(
        session,
        lambda: recompute_planner_working_draft_command(
            session,
            block=block,
            actor_user_id=admin.id,
            payload=payload,
        ),
        commit=True,
    )


@router.post(
    "/blocks/{block_id}/working-draft/reset", response_model=AdminAssignmentPlanMutationResponse
)
def reset_planner_working_draft(
    block_id: UUID,
    payload: AssignmentPreviewResetRequest | None = Body(default=None),
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminAssignmentPlanMutationResponse:
    block = _require_preview_block(session, block_id)
    return run_domain_action(
        session,
        lambda: reset_planner_working_draft_command(
            session,
            block=block,
            actor_user_id=admin.id,
            payload=payload,
        ),
        commit=True,
    )


@router.post("/blocks/{block_id}/versions", response_model=AdminAssignmentPlanMutationResponse)
def save_planner_version(
    block_id: UUID,
    payload: AssignmentPreviewAcceptRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminAssignmentPlanMutationResponse:
    block = _require_preview_block(session, block_id)
    return run_domain_action(
        session,
        lambda: save_planner_version_command(
            session,
            block=block,
            actor_user_id=admin.id,
            payload=payload,
        ),
        commit=True,
    )


@router.post(
    "/blocks/{block_id}/versions/{accepted_version_id}/restore",
    response_model=AdminAssignmentPlanMutationResponse,
)
def restore_planner_version(
    block_id: UUID,
    accepted_version_id: UUID,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminAssignmentPlanMutationResponse:
    block = _require_preview_block(session, block_id)
    return run_domain_action(
        session,
        lambda: restore_planner_version_command(
            session,
            block=block,
            accepted_version_id=accepted_version_id,
            actor_user_id=admin.id,
        ),
        commit=True,
    )


@router.post(
    "/blocks/{block_id}/versions/{accepted_version_id}/publish",
    response_model=AdminAssignmentPlanPublishMutationResponse,
)
def publish_planner_version(
    block_id: UUID,
    accepted_version_id: UUID,
    payload: AdminAssignmentPlanPublishRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminAssignmentPlanPublishMutationResponse:
    block = _require_preview_block(session, block_id)

    return run_domain_action(
        session,
        lambda: publish_planner_version_command(
            session,
            block=block,
            accepted_version_id=accepted_version_id,
            actor_user_id=admin.id,
            payload=payload,
        ),
        commit=True,
    )
