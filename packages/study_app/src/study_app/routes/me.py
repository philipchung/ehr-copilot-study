"""Current-user routes."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from study_app.auth.deps import get_auth_context, get_current_user
from study_app.auth.session_service import AuthContext
from study_app.config import Settings
from study_app.constants import STUDY_PROMPT_TEXT
from study_app.dependencies import get_app_settings, get_session
from study_app.models import SystemEventType, User
from study_app.routes._helpers import run_domain_action
from study_app.schemas_auth import UserPreferencesUpdateRequest, UserSummary
from study_app.schemas_operations import RaterDashboardResponse
from study_app.schemas_workflow import NewCaseContextResponse, StudyPromptTemplateResponse
from study_app.services.events import log_system_event
from study_app.services.new_case_context import build_new_case_context
from study_app.services.rater_dashboard import build_rater_dashboard
from study_app.services.users import build_user_summary

router = APIRouter(prefix="/me", tags=["me"])


@router.get("", response_model=UserSummary)
def get_me(
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> UserSummary:
    return build_user_summary(
        session,
        user=auth_context.user,
        settings=settings,
        session_expires_at=auth_context.session_token.expires_at,
    )


@router.patch("/preferences", response_model=UserSummary)
def update_my_preferences(
    payload: UserPreferencesUpdateRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> UserSummary:
    user = auth_context.user
    user.display_timezone = payload.display_timezone
    session.add(user)
    log_system_event(
        session,
        event_type=SystemEventType.USER_UPDATED,
        actor_user_id=user.id,
        payload={
            "user_id": str(user.id),
            "display_timezone": user.display_timezone,
            "source": "user_preferences",
        },
    )
    session.commit()
    session.refresh(user)
    return build_user_summary(
        session,
        user=user,
        settings=settings,
        session_expires_at=auth_context.session_token.expires_at,
    )


@router.get("/new-case-context", response_model=NewCaseContextResponse)
def get_my_new_case_context(
    client_timezone: str | None = Query(default=None),
    procedure_date: date | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> NewCaseContextResponse:
    return run_domain_action(
        session,
        lambda: build_new_case_context(
            session,
            user_id=user.id,
            client_timezone=client_timezone,
            procedure_date=procedure_date,
        ),
    )


@router.get("/dashboard", response_model=RaterDashboardResponse)
def get_my_dashboard(
    block_id: UUID | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> RaterDashboardResponse:
    return build_rater_dashboard(session, user_id=user.id, selected_block_id=block_id)


@router.get("/study-prompt-template", response_model=StudyPromptTemplateResponse)
def get_my_study_prompt_template(
    _user: User = Depends(get_current_user),
) -> StudyPromptTemplateResponse:
    return StudyPromptTemplateResponse(prompt_template=STUDY_PROMPT_TEXT)
