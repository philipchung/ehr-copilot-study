"""Admin case-management routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlmodel import Session

from study_app.auth.deps import require_role
from study_app.auth.policies import get_task_or_404
from study_app.dependencies import get_session
from study_app.models import User, UserRole
from study_app.routes._helpers import PublicCaseIdPath, PublicTaskIdPath, run_domain_action
from study_app.schemas_admin import CorrectionRequest, CorrectionResponse
from study_app.schemas_admin_cases_live import (
    AdminLiveCaseListQuery,
    AdminLiveCasesContextQuery,
)
from study_app.schemas_admin_workspace import (
    AdminWorkspaceCaseDetail,
    AdminWorkspaceCaseListResponse,
)
from study_app.services.admin.cases import (
    build_admin_case_detail,
    build_admin_case_list,
)
from study_app.services.admin_corrections import create_admin_correction

router = APIRouter(prefix="/admin/cases", tags=["admin_cases"])


@router.get("", response_model=AdminWorkspaceCaseListResponse)
def admin_cases(
    query: Annotated[AdminLiveCaseListQuery, Depends()],
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceCaseListResponse:
    return run_domain_action(
        session,
        lambda: build_admin_case_list(session, query=query),
        commit=True,
    )


@router.get("/{case_id}", response_model=AdminWorkspaceCaseDetail)
def admin_case_detail(
    case_id: PublicCaseIdPath,
    query: Annotated[AdminLiveCasesContextQuery, Depends()],
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceCaseDetail:
    return run_domain_action(
        session,
        lambda: build_admin_case_detail(session, case_id=case_id, query=query),
        commit=True,
    )


@router.post("/corrections/{task_id}", response_model=CorrectionResponse)
def create_correction(
    task_id: PublicTaskIdPath,
    payload: CorrectionRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> CorrectionResponse:
    task = get_task_or_404(session, task_id)
    correction = run_domain_action(
        session,
        lambda: create_admin_correction(
            session,
            task=task,
            admin=admin,
            payload=payload,
            public_task_id=task_id,
        ),
        commit=True,
    )
    return CorrectionResponse(final_version=correction.final_version)
