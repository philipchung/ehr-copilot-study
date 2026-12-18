"""Admin block routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc
from sqlmodel import Session, select

from study_app.auth.deps import get_auth_context, require_role
from study_app.auth.policies import require_any_role
from study_app.auth.session_service import AuthContext
from study_app.dependencies import get_session
from study_app.models import StudyBlock, User, UserRole
from study_app.routes._helpers import run_domain_action
from study_app.schemas_admin import BlockIntakeAuditHistoryResponse
from study_app.schemas_operations import (
    BlockCreateOrUpdateRequest,
    BlockSummary,
)
from study_app.services.admin.blocks import (
    build_block_intake_history,
)
from study_app.services.admin.blocks import upsert_block as upsert_block_summary
from study_app.services.block_planner import build_block_summaries
from study_app.sqltypes import sql_attr

router = APIRouter(prefix="/admin/blocks", tags=["admin_blocks"])


@router.get("", response_model=list[BlockSummary])
def list_blocks(
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> list[BlockSummary]:
    require_any_role(auth_context, UserRole.ADMIN, UserRole.RATER)
    include_admin_action_counts = UserRole.ADMIN in auth_context.roles
    return run_domain_action(
        session,
        lambda: build_block_summaries(
            session,
            blocks=list(
                session.exec(select(StudyBlock).order_by(desc(sql_attr(StudyBlock.start_at)))).all()
            ),
            include_admin_action_counts=include_admin_action_counts,
            ensure_accepted_versions=include_admin_action_counts,
        ),
        commit=include_admin_action_counts,
    )


@router.post("", response_model=BlockSummary, status_code=201)
def upsert_block(
    payload: BlockCreateOrUpdateRequest,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> BlockSummary:
    return run_domain_action(
        session,
        lambda: upsert_block_summary(
            session,
            payload=payload,
        ),
        commit=True,
    )


@router.get("/{block_id}/intake-history", response_model=BlockIntakeAuditHistoryResponse)
def get_block_intake_history(
    block_id: UUID,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> BlockIntakeAuditHistoryResponse:
    block = session.get(StudyBlock, block_id)
    if block is None:
        raise HTTPException(status_code=404, detail="Block not found")
    return run_domain_action(
        session,
        lambda: build_block_intake_history(session, block=block),
        commit=True,
    )
