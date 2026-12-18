"""Admin dashboard routes."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session

from study_app.auth.deps import get_auth_context, require_role
from study_app.auth.policies import require_any_role
from study_app.auth.session_service import AuthContext
from study_app.dependencies import get_session
from study_app.models import StudyBlock, User, UserRole
from study_app.routes._helpers import run_domain_action
from study_app.schemas_admin import (
    AdminDashboardAnalyticsResponse,
    AdminDashboardSummary,
    BlockReadinessResponse,
)
from study_app.schemas_operations import (
    CompletedCasesByRaterReportResponse,
    CompletedCasesByRaterRow,
    PendingCasesByRaterReportResponse,
    PendingCasesByRaterRow,
    StudyProgressOverviewResponse,
)
from study_app.services.admin.dashboard import (
    build_admin_dashboard,
    build_admin_dashboard_analytics,
    build_block_readiness,
)
from study_app.services.rater_completion_reports import (
    completed_cases_by_rater_rows,
    pending_cases_by_rater_rows,
)
from study_app.services.study_progress import build_study_progress_overview

router = APIRouter(prefix="/admin/dashboard", tags=["admin_dashboard"])


@router.get("/summary", response_model=AdminDashboardSummary)
def admin_dashboard_summary(
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminDashboardSummary:
    return run_domain_action(session, lambda: build_admin_dashboard(session), commit=True)


@router.get("/analytics", response_model=AdminDashboardAnalyticsResponse)
def admin_dashboard_analytics(
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminDashboardAnalyticsResponse:
    return build_admin_dashboard_analytics(session)


@router.get("/progress", response_model=StudyProgressOverviewResponse)
def get_progress_overview(
    case_scope: Literal["all", "selected"] = Query("all"),
    owner_user_ids: list[UUID] | None = Query(None),
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> StudyProgressOverviewResponse:
    require_any_role(auth_context, UserRole.ADMIN)
    resolved_owner_ids = None
    if case_scope == "selected":
        resolved_owner_ids = {user_id for user_id in owner_user_ids or []}
    return build_study_progress_overview(session, owner_user_ids=resolved_owner_ids)


@router.get("/completed-cases-by-rater", response_model=CompletedCasesByRaterReportResponse)
def get_completed_cases_by_rater(
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> CompletedCasesByRaterReportResponse:
    require_any_role(auth_context, UserRole.ADMIN)
    return CompletedCasesByRaterReportResponse(
        rows=[
            CompletedCasesByRaterRow.model_validate(row)
            for row in completed_cases_by_rater_rows(session)
        ]
    )


@router.get("/pending-cases-by-rater", response_model=PendingCasesByRaterReportResponse)
def get_pending_cases_by_rater(
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> PendingCasesByRaterReportResponse:
    require_any_role(auth_context, UserRole.ADMIN)
    return PendingCasesByRaterReportResponse(
        rows=[
            PendingCasesByRaterRow.model_validate(row)
            for row in pending_cases_by_rater_rows(session)
        ]
    )


@router.get("/blocks/{block_id}/readiness", response_model=BlockReadinessResponse)
def admin_block_readiness(
    block_id: UUID,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> BlockReadinessResponse:
    block = session.get(StudyBlock, block_id)
    if block is None:
        raise HTTPException(status_code=404, detail="Block not found")
    return run_domain_action(
        session,
        lambda: build_block_readiness(session, block=block),
        commit=True,
    )
