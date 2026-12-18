from __future__ import annotations

from datetime import UTC, datetime

from study_app.routes import health
from study_app.schemas_health import DatabaseReadinessCheck, ReadinessStatus


def test_readiness_reports_ok_without_auth(app_client) -> None:
    _app, client, _settings = app_client

    response = client.get("/api/health/readiness")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["checked_at"].endswith("Z")
    assert payload["checks"]["database"]["status"] == "ok"
    assert payload["checks"]["database"]["latency_ms"] >= 0
    assert payload["workflow_writes"]["status"] == "ok"


def test_readiness_reports_degraded_database_latency(monkeypatch, app_client) -> None:
    _app, client, _settings = app_client

    def degraded_database(_session):
        return (
            DatabaseReadinessCheck(
                status=ReadinessStatus.DEGRADED,
                latency_ms=health.DATABASE_DEGRADED_LATENCY_MS + 1,
            ),
            True,
        )

    monkeypatch.setattr(health, "_measure_database", degraded_database)

    response = client.get("/api/health/readiness")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "degraded"
    assert payload["checks"]["database"] == {
        "status": "degraded",
        "latency_ms": health.DATABASE_DEGRADED_LATENCY_MS + 1,
    }
    assert payload["workflow_writes"]["status"] == "ok"


def test_readiness_reports_unavailable_database(monkeypatch, app_client) -> None:
    _app, client, _settings = app_client

    def unavailable_database(_session):
        return (
            DatabaseReadinessCheck(
                status=ReadinessStatus.UNAVAILABLE,
                latency_ms=health.DATABASE_TIMEOUT_MS,
            ),
            False,
        )

    monkeypatch.setattr(health, "_measure_database", unavailable_database)

    response = client.get("/api/health/readiness")

    assert response.status_code == 503, response.text
    payload = response.json()
    assert payload["status"] == "unavailable"
    assert payload["checks"]["database"] == {
        "status": "unavailable",
        "latency_ms": health.DATABASE_TIMEOUT_MS,
    }
    assert payload["workflow_writes"]["status"] == "unavailable"


def test_readiness_reports_unavailable_workflow_writes(monkeypatch, app_client) -> None:
    _app, client, _settings = app_client

    def readonly_database(_session):
        return (
            DatabaseReadinessCheck(
                status=ReadinessStatus.OK,
                latency_ms=1,
            ),
            False,
        )

    monkeypatch.setattr(health, "_measure_database", readonly_database)

    response = client.get("/api/health/readiness")

    assert response.status_code == 503, response.text
    payload = response.json()
    assert payload["status"] == "unavailable"
    assert payload["checks"]["database"] == {
        "status": "ok",
        "latency_ms": 1,
    }
    assert payload["workflow_writes"]["status"] == "unavailable"


def test_healthz_remains_liveness(app_client) -> None:
    _app, client, _settings = app_client

    response = client.get("/healthz")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "ok"
    assert "checked_at" not in payload
    assert "checks" not in payload


def test_readiness_checked_at_is_utc(app_client) -> None:
    _app, client, _settings = app_client

    response = client.get("/api/health/readiness")

    assert response.status_code == 200, response.text
    checked_at = datetime.fromisoformat(response.json()["checked_at"].replace("Z", "+00:00"))
    assert checked_at.tzinfo == UTC
