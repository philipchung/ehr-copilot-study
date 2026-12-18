from __future__ import annotations

from pathlib import Path

from alembic import command
from fastapi.testclient import TestClient
from study_app.app import create_app
from study_app.config import Settings
from study_app.migrations import alembic_config


def _settings(tmp_path: Path, *, database_url: str) -> Settings:
    runtime_root = tmp_path / "runtime"
    dist_dir = tmp_path / "frontend-dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text(
        '<div id="root"></div><script type="module" src="/assets/index-test.js"></script>',
        encoding="utf-8",
    )
    (assets_dir / "index-test.js").write_text(
        "export const ok = true;\n",
        encoding="utf-8",
    )
    return Settings(
        environment="test",
        database_url=database_url,
        exports_dir=runtime_root / "exports",
        backup_dir=runtime_root / "backups",
        frontend_dist_dir=dist_dir,
        password_salt="test-salt",
        code_revision="test-revision",
    )


def test_spa_shell_and_healthz_are_revalidated(
    tmp_path: Path,
    postgres_database_factory,
) -> None:
    settings = _settings(
        tmp_path,
        database_url=postgres_database_factory("static_cache_headers_shell"),
    )
    command.upgrade(alembic_config(settings=settings), "head")

    app = create_app(settings=settings)
    with TestClient(app) as client:
        root_response = client.get("/")
        fallback_response = client.get("/tasks/TASK-1")
        health_response = client.get("/healthz")

    assert root_response.status_code == 200, root_response.text
    assert fallback_response.status_code == 200, fallback_response.text
    assert health_response.status_code == 200, health_response.text
    assert root_response.headers["Cache-Control"] == "no-cache, must-revalidate"
    assert fallback_response.headers["Cache-Control"] == "no-cache, must-revalidate"
    assert health_response.headers["Cache-Control"] == "no-store"
    assert health_response.json()["runtime"]["code_revision"] == "test-revision"


def test_hashed_frontend_assets_are_immutable(
    tmp_path: Path,
    postgres_database_factory,
) -> None:
    settings = _settings(
        tmp_path,
        database_url=postgres_database_factory("static_cache_headers_assets"),
    )
    command.upgrade(alembic_config(settings=settings), "head")

    app = create_app(settings=settings)
    with TestClient(app) as client:
        response = client.get("/assets/index-test.js")

    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "public, max-age=31536000, immutable"
    assert "export const ok" in response.text
