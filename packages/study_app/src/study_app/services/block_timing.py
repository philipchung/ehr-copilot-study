"""Helpers for study block timing and reviewer deadlines."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from study_app.config import Settings
from study_app.constants import DEFAULT_REVIEWER_TASK_DUE_DAYS

_REFERENCE_WEEKDAY_DATES: dict[str, date] = {
    "monday": date(1970, 1, 5),
    "tuesday": date(1970, 1, 6),
    "wednesday": date(1970, 1, 7),
    "thursday": date(1970, 1, 1),
    "friday": date(1970, 1, 2),
    "saturday": date(1970, 1, 3),
    "sunday": date(1970, 1, 4),
}


def _coerce_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def study_timezone(settings: Settings) -> ZoneInfo:
    return ZoneInfo(settings.default_timezone)


def study_block_window(moment: datetime, *, settings: Settings) -> tuple[datetime, datetime]:
    tz = study_timezone(settings)
    localized = _coerce_utc(moment).astimezone(tz)
    local_midnight = localized.replace(hour=0, minute=0, second=0, microsecond=0)
    anchor_date = _REFERENCE_WEEKDAY_DATES[settings.block_start_weekday]
    delta_days = (local_midnight.date() - anchor_date).days
    block_index = delta_days // settings.block_duration_days
    start_date = anchor_date + timedelta(days=block_index * settings.block_duration_days)
    start_local = datetime.combine(start_date, time.min, tzinfo=tz)
    end_local = start_local + timedelta(days=settings.block_duration_days)
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


def study_week_window(moment: datetime, *, settings: Settings) -> tuple[datetime, datetime]:
    tz = study_timezone(settings)
    localized = _coerce_utc(moment).astimezone(tz)
    local_midnight = localized.replace(hour=0, minute=0, second=0, microsecond=0)
    anchor_date = _REFERENCE_WEEKDAY_DATES[settings.block_start_weekday]
    delta_days = (local_midnight.date() - anchor_date).days
    week_index = delta_days // 7
    start_date = anchor_date + timedelta(days=week_index * 7)
    start_local = datetime.combine(start_date, time.min, tzinfo=tz)
    end_local = start_local + timedelta(days=7)
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


def next_study_block_window(
    start_at: datetime,
    *,
    settings: Settings,
) -> tuple[datetime, datetime]:
    return shift_study_block_window(start_at, block_count=1, settings=settings)


def shift_study_block_window(
    start_at: datetime,
    *,
    block_count: int,
    settings: Settings,
) -> tuple[datetime, datetime]:
    tz = study_timezone(settings)
    start_local = _coerce_utc(start_at).astimezone(tz)
    next_start_local = start_local + timedelta(days=settings.block_duration_days * block_count)
    next_end_local = next_start_local + timedelta(days=settings.block_duration_days)
    return next_start_local.astimezone(UTC), next_end_local.astimezone(UTC)


def reviewer_task_due_at(reference_at: datetime) -> datetime:
    return reference_at + timedelta(days=DEFAULT_REVIEWER_TASK_DUE_DAYS)
