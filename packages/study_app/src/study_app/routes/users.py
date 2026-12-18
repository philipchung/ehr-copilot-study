"""Shared user routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlmodel import Session

from study_app.auth.deps import get_current_user
from study_app.dependencies import get_session
from study_app.models import User
from study_app.schemas_auth import ActiveRaterOption
from study_app.services.assignment_exposure import get_active_rater_options

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/active-raters", response_model=list[ActiveRaterOption])
def list_active_raters(
    _: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[ActiveRaterOption]:
    return get_active_rater_options(session)
