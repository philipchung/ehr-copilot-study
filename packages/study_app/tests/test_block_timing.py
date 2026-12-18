from __future__ import annotations

from datetime import UTC, datetime

from study_app.config import Settings
from study_app.services.block_timing import study_block_window


def _settings(*, weekday: str = "sunday", duration_days: int = 7) -> Settings:
    return Settings(
        environment="test",
        password_salt="test-salt",
        block_start_weekday=weekday,
        block_duration_days=duration_days,
    )


def test_study_block_window_matches_default_sunday_seven_day_behavior() -> None:
    settings = _settings()
    start, end = study_block_window(datetime(2030, 4, 3, 18, 0, tzinfo=UTC), settings=settings)

    assert start == datetime(2030, 3, 31, 7, 0, tzinfo=UTC)
    assert end == datetime(2030, 4, 7, 7, 0, tzinfo=UTC)


def test_study_block_window_supports_two_day_blocks_from_sunday_anchor() -> None:
    settings = _settings(duration_days=2)
    start, end = study_block_window(datetime(2030, 4, 3, 18, 0, tzinfo=UTC), settings=settings)

    assert start == datetime(2030, 4, 3, 7, 0, tzinfo=UTC)
    assert end == datetime(2030, 4, 5, 7, 0, tzinfo=UTC)


def test_study_block_window_supports_non_sunday_anchor() -> None:
    settings = _settings(weekday="wednesday", duration_days=3)
    start, end = study_block_window(datetime(2030, 4, 5, 18, 0, tzinfo=UTC), settings=settings)

    assert start == datetime(2030, 4, 4, 7, 0, tzinfo=UTC)
    assert end == datetime(2030, 4, 7, 7, 0, tzinfo=UTC)


def test_study_block_window_keeps_local_midnight_across_dst_boundary() -> None:
    settings = _settings(duration_days=2)
    start, end = study_block_window(datetime(2030, 3, 10, 18, 0, tzinfo=UTC), settings=settings)

    assert start == datetime(2030, 3, 10, 8, 0, tzinfo=UTC)
    assert end == datetime(2030, 3, 12, 7, 0, tzinfo=UTC)
