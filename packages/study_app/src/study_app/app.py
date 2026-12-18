"""FastAPI application factory for study_app."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Scope

from study_app.auth.session_service import SessionTouch, persist_session_touch
from study_app.config import (
    Settings,
    get_settings,
    prepare_settings,
    trusted_hosts,
    validate_settings,
)
from study_app.db import (
    create_engine_for_settings,
    create_session_factory,
    init_db,
    log_database_startup,
)
from study_app.routes import api_router
from study_app.routes import dev as dev_router
from study_app.services.email import build_email_sender

SPA_INDEX_CACHE_CONTROL = "no-cache, must-revalidate"
STATIC_ASSET_CACHE_CONTROL = "public, max-age=31536000, immutable"
HEALTHZ_CACHE_CONTROL = "no-store"


def _resolve_app_version() -> str:
    try:
        return version("study-app")
    except PackageNotFoundError:
        return "unknown"


class CacheControlledStaticFiles(StaticFiles):
    def __init__(self, *args: Any, cache_control: str, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._cache_control = cache_control

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code < 400:
            response.headers["Cache-Control"] = self._cache_control
        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db(app.state.engine, settings=app.state.settings)
    log_database_startup(component="run-api", settings=app.state.settings)
    from study_app.services.study_goals import reconcile_study_goals_at_startup

    reconcile_study_goals_at_startup(
        app.state.session_factory,
        settings=app.state.settings,
    )
    yield


def create_app(
    *,
    settings: Settings | None = None,
    include_dev_routes: bool | None = None,
    prepare_runtime: bool = True,
) -> FastAPI:
    settings = settings or get_settings()
    settings = prepare_settings(settings) if prepare_runtime else validate_settings(settings)
    engine = create_engine_for_settings(settings)
    session_factory = create_session_factory(engine, settings=settings)

    app = FastAPI(title=settings.app_name, lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.email_outbox = []
    app.state.email_sender = build_email_sender(settings, outbox=app.state.email_outbox)
    app.state.backend_started_at = datetime.now(UTC)
    app.state.app_version = _resolve_app_version()
    app.state.code_revision = settings.code_revision or "unknown"

    app.add_middleware(
        cast(Any, CORSMiddleware),
        allow_origins=list(settings.allowed_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    if settings.environment == "production":
        app.add_middleware(
            cast(Any, TrustedHostMiddleware),
            allowed_hosts=list(trusted_hosts(settings)),
        )
    app.include_router(api_router)
    should_include_dev_routes = (
        settings.environment in {"development", "test"}
        if include_dev_routes is None
        else include_dev_routes
    )
    if should_include_dev_routes:
        app.include_router(dev_router.router)

    @app.middleware("http")
    async def enforce_csrf(request: Request, call_next):
        if (
            settings.environment != "test"
            and request.url.path.startswith("/api")
            and request.method.upper() not in {"GET", "HEAD", "OPTIONS"}
            and request.headers.get("x-study-app-csrf") != "1"
        ):
            return JSONResponse({"detail": "Missing CSRF header"}, status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def persist_auth_session_updates(request: Request, call_next):
        response = await call_next(request)
        session_touch = getattr(request.state, "auth_session_touch", None)
        if isinstance(session_touch, SessionTouch):
            with request.app.state.session_factory() as session:
                persist_session_touch(session, session_touch)
                session.commit()
        return response

    dist_dir = Path(settings.frontend_dist_dir)
    assets_dir = dist_dir / "assets"
    if assets_dir.exists():
        app.mount(
            "/assets",
            CacheControlledStaticFiles(
                directory=str(assets_dir),
                cache_control=STATIC_ASSET_CACHE_CONTROL,
            ),
            name="assets",
        )

    @app.get("/healthz")
    def healthz():
        return JSONResponse(
            {
                "status": "ok",
                "environment": settings.environment,
                "runtime": {
                    "app_version": app.state.app_version,
                    "backend_started_at": app.state.backend_started_at.isoformat().replace(
                        "+00:00", "Z"
                    ),
                    "code_revision": app.state.code_revision,
                },
            },
            headers={"Cache-Control": HEALTHZ_CACHE_CONTROL},
        )

    @app.get("/")
    def root():
        index_path = dist_dir / "index.html"
        if index_path.exists():
            return FileResponse(
                index_path,
                headers={"Cache-Control": SPA_INDEX_CACHE_CONTROL},
            )
        return JSONResponse(
            {
                "name": settings.app_name,
                "api": "/api",
                "frontend": "frontend assets not built yet",
            }
        )

    @app.get("/{path:path}")
    def spa_fallback(path: str):
        if path.startswith("api") or path.startswith("assets") or path == "healthz":
            return JSONResponse({"detail": "Not found"}, status_code=404)
        index_path = dist_dir / "index.html"
        if index_path.exists():
            return FileResponse(
                index_path,
                headers={"Cache-Control": SPA_INDEX_CACHE_CONTROL},
            )
        return JSONResponse(
            {
                "name": settings.app_name,
                "frontend": "frontend assets not built yet",
                "path": path,
            }
        )

    return app
