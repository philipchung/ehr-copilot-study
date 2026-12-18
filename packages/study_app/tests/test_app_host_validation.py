from __future__ import annotations

from pathlib import Path

from alembic import command
from fastapi.testclient import TestClient
from study_app.app import create_app
from study_app.config import Settings
from study_app.migrations import alembic_config


def _production_settings(tmp_path: Path, *, database_url: str) -> Settings:
    runtime_root = tmp_path / "production-runtime"
    return Settings(
        environment="production",
        debug=False,
        hostname="study.example.org",
        fallback_hostname_1="backup1.example.org",
        fallback_hostname_2="backup2.example.org",
        allowed_origins=("https://study.example.org",),
        public_app_base_url="https://study.example.org",
        database_url=database_url,
        exports_dir=runtime_root / "exports",
        backup_dir=runtime_root / "backups",
        password_salt="test-salt",
        smtp_host="smtp.example.test",
    )


def test_primary_and_fallback_hosts_are_allowed(tmp_path: Path, postgres_database_factory) -> None:
    database_url = postgres_database_factory("production_hosts_allowed")
    settings = _production_settings(tmp_path, database_url=database_url)
    command.upgrade(alembic_config(settings=settings), "head")

    app = create_app(settings=settings)
    for host in (
        "study.example.org",
        "backup1.example.org",
        "backup2.example.org",
    ):
        with TestClient(app, base_url=f"http://{host}") as client:
            response = client.get("/healthz")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["status"] == "ok"
        assert payload["environment"] == "production"
        assert payload["runtime"]["app_version"]
        assert payload["runtime"]["backend_started_at"].endswith("Z")
        assert payload["runtime"]["code_revision"] == "unknown"


def test_invalid_production_host_is_rejected(tmp_path: Path, postgres_database_factory) -> None:
    database_url = postgres_database_factory("production_hosts_rejected")
    settings = _production_settings(tmp_path, database_url=database_url)
    command.upgrade(alembic_config(settings=settings), "head")

    app = create_app(settings=settings)
    with TestClient(app, base_url="http://unexpected-host.example.org") as client:
        response = client.get("/healthz")

    assert response.status_code == 400
    assert "Invalid host header" in response.text


def test_healthz_reports_configured_code_revision(
    tmp_path: Path,
    postgres_database_factory,
) -> None:
    database_url = postgres_database_factory("production_hosts_healthz_revision")
    settings = _production_settings(tmp_path, database_url=database_url)
    settings.code_revision = "abc1234"
    command.upgrade(alembic_config(settings=settings), "head")

    app = create_app(settings=settings)
    with TestClient(app, base_url="http://study.example.org") as client:
        response = client.get("/healthz")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["environment"] == "production"
    assert payload["runtime"]["app_version"]
    assert payload["runtime"]["backend_started_at"].endswith("Z")
    assert payload["runtime"]["code_revision"] == "abc1234"
