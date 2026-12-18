from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlmodel import select
from study_app.models import (
    User,
)
from study_app.services.runtime_settings import (
    get_or_create_runtime_settings,
)
from study_app.services.study_clock import (
    _reconcile,
    _update_runtime_audit_fields,
    real_now_utc,
    settings_for_session,
)

from .auth import _login


def _set_study_clock(client, *, override_utc: datetime, reason: str = "test_set_clock"):
    response = client.put(
        "/api/admin/operations/study-clock",
        json={
            "override_utc": override_utc.isoformat().replace("+00:00", "Z"),
            "reason": reason,
        },
    )
    assert response.status_code == 200, response.text
    return response


def _set_study_clock_as_admin(
    client,
    *,
    override_utc: datetime,
    reason: str = "test_set_clock",
):
    _login(client, username="admin", password="admin-password")
    return _set_study_clock(client, override_utc=override_utc, reason=reason)


def _get_effective_study_clock_utc(client) -> datetime:
    _login(client, username="admin", password="admin-password")
    response = client.get("/api/admin/operations/study-clock")
    assert response.status_code == 200, response.text
    effective_now_utc = response.json()["clock"]["effective_now_utc"]
    return datetime.fromisoformat(effective_now_utc.replace("Z", "+00:00"))


def _force_study_clock_as_admin(
    client,
    *,
    override_utc: datetime,
) -> None:
    app = client.app
    with app.state.session_factory() as session:
        settings = settings_for_session(session)
        runtime = get_or_create_runtime_settings(session, settings=settings)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        occurred_at_real_utc = real_now_utc()
        runtime.study_time_override_utc = override_utc
        _update_runtime_audit_fields(
            runtime,
            actor_user_id=admin.id,
            occurred_at_real_utc=occurred_at_real_utc,
        )
        session.add(runtime)
        _reconcile(session, settings=settings, actor_user_id=admin.id)
        session.commit()


def _anchor_clock_within_block(
    client,
    *,
    start: datetime,
    hours_after_start: int = 12,
    reason: str = "test_anchor_block_clock",
) -> None:
    target_utc = start + timedelta(hours=hours_after_start)
    current_effective_now = _get_effective_study_clock_utc(client)
    if target_utc >= current_effective_now:
        _set_study_clock_as_admin(
            client,
            override_utc=target_utc,
            reason=reason,
        )
        return
    _force_study_clock_as_admin(client, override_utc=target_utc)


def _set_runtime_goal_counts(
    client,
    *,
    component_1_goal_cases: int,
    component_4_goal_cases: int,
    reason: str = "test_runtime_goal_update",
):
    _login(client, username="admin", password="admin-password")
    settings_response = client.get("/api/admin/operations/runtime-settings")
    assert settings_response.status_code == 200, settings_response.text
    response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "component_1_goal_cases": component_1_goal_cases,
            "component_4_goal_cases": component_4_goal_cases,
            "expected_updated_at": settings_response.json()["settings"]["updated_at"],
            "reason": reason,
        },
    )
    assert response.status_code == 200, response.text
    return response


def _advance_study_clock(client, *, minutes: int, reason: str = "test_advance_clock"):
    response = client.post(
        "/api/admin/operations/study-clock/advance",
        json={"minutes": minutes, "reason": reason},
    )
    assert response.status_code == 200, response.text
    return response


def _reset_study_clock(client, *, reason: str = "test_reset_clock"):
    response = client.post(
        "/api/admin/operations/study-clock/reset",
        json={"reason": reason},
    )
    assert response.status_code == 200, response.text
    return response


def _parse_api_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


__all__ = [name for name in globals() if not name.startswith("__")]
