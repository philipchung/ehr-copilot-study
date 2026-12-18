"""New-case intake context helpers."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import desc
from sqlmodel import Session, select
from study_app.models import Case, CaseStatus
from study_app.schemas_workflow import NewCaseContextResponse
from study_app.services.blocks import build_anes_a_intake_status
from study_app.services.progress_metrics import (
    ANALYZABLE_CASE_STATUSES,
    all_non_void_cases,
    build_specialty_count_map,
    coerce_case_status,
)
from study_app.services.study_clock import now as study_now
from study_app.services.study_clock import settings_for_session
from study_app.sqltypes import sql_attr


def _coerce_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _resolve_timezone_name(*, client_timezone: str | None, default_timezone: str) -> str:
    candidate = (client_timezone or "").strip()
    if candidate:
        try:
            ZoneInfo(candidate)
            return candidate
        except ZoneInfoNotFoundError:
            pass
    return default_timezone


def _format_local_datetime(value: datetime, *, timezone_name: str) -> str:
    localized = _coerce_utc(value).astimezone(ZoneInfo(timezone_name))
    return localized.strftime("%b %d, %Y %I:%M %p %Z")


def build_new_case_context(
    session: Session,
    *,
    user_id: UUID,
    client_timezone: str | None = None,
    procedure_date: date | None = None,
) -> NewCaseContextResponse:
    resolved_settings = settings_for_session(session)
    study_timezone_name = resolved_settings.default_timezone
    resolved_timezone_name = _resolve_timezone_name(
        client_timezone=client_timezone,
        default_timezone=study_timezone_name,
    )
    current_time = study_now(session, settings=resolved_settings)
    user_cases = session.exec(
        select(Case)
        .where(sql_attr(Case.anes_a_user_id) == user_id)
        .order_by(
            desc(sql_attr(Case.index_accrued_at)),
            desc(sql_attr(Case.created_at)),
        )
    ).all()
    non_void_user_cases = [
        case for case in user_cases if CaseStatus(str(case.status)) != CaseStatus.CASE_VOID
    ]
    last_anes_a_case_entered_at: datetime | None = (
        non_void_user_cases[0].index_accrued_at if non_void_user_cases else None
    )
    if procedure_date is not None:
        last_anes_a_case_entered_at = next(
            (
                case.index_accrued_at
                for case in non_void_user_cases
                if case.procedure_date == procedure_date
            ),
            None,
        )

    show_repeat_anes_a_case_reminder = False
    if procedure_date is not None and last_anes_a_case_entered_at is not None:
        show_repeat_anes_a_case_reminder = True

    analyzable_cases = [
        case
        for case in all_non_void_cases(session)
        if coerce_case_status(case.status) in ANALYZABLE_CASE_STATUSES
    ]

    return NewCaseContextResponse(
        anes_a_intake=build_anes_a_intake_status(
            session,
            now=current_time,
            settings=resolved_settings,
        ),
        specialty_counts=build_specialty_count_map(analyzable_cases),
        last_anes_a_case_created_at=last_anes_a_case_entered_at,
        last_anes_a_case_created_at_local_display=(
            _format_local_datetime(
                last_anes_a_case_entered_at,
                timezone_name=resolved_timezone_name,
            )
            if last_anes_a_case_entered_at is not None
            else None
        ),
        show_repeat_anes_a_case_reminder=show_repeat_anes_a_case_reminder,
    )
