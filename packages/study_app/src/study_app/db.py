"""Database helpers for the study app."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from logging import getLogger
from time import monotonic, sleep

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.engine.url import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker
from sqlmodel import Session, create_engine

from study_app.config import Settings
from study_app.migrations import assert_database_at_exact_alembic_heads
from study_app.models import StudyAppModel

logger = getLogger(__name__)


def create_engine_for_settings(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
    )


def create_session_factory(
    engine: Engine,
    *,
    settings: Settings | None = None,
) -> sessionmaker[Session]:
    info = {"settings": settings} if settings is not None else None
    return sessionmaker(engine, class_=Session, expire_on_commit=False, info=info)


def init_db(engine: Engine, *, settings: Settings) -> None:
    ensure_database_ready(engine, settings=settings)


def describe_database(settings: Settings) -> str:
    url = make_url(settings.database_url)
    rendered_url = url.render_as_string(hide_password=True)
    return f"engine={url.get_backend_name()} database_url={rendered_url}"


def log_database_startup(*, component: str, settings: Settings) -> None:
    logger.info("%s using %s", component, describe_database(settings))


def ensure_database_ready(engine: Engine, *, settings: Settings) -> None:
    assert_database_at_exact_alembic_heads(engine, settings=settings)
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    required_tables = set(StudyAppModel.metadata.tables)
    missing_tables = sorted(required_tables - existing_tables)
    if missing_tables:
        raise RuntimeError(
            "Database schema is not ready. Missing tables: "
            f"{', '.join(missing_tables)}. Run `study-app migrate` first."
        )


def wait_for_database_ready(
    *, settings: Settings, timeout_seconds: float = 30.0, interval_seconds: float = 1.0
) -> None:
    deadline = monotonic() + timeout_seconds
    last_error: Exception | None = None
    while monotonic() < deadline:
        try:
            ensure_database_ready(create_engine_for_settings(settings), settings=settings)
            return
        except (RuntimeError, SQLAlchemyError) as exc:
            last_error = exc
            sleep(interval_seconds)
    detail = f" Database wait timed out after {timeout_seconds:.0f}s." if timeout_seconds else ""
    raise RuntimeError(f"{last_error}{detail}" if last_error else "Database is not ready.")


def stable_advisory_lock_key(namespace: str, *parts: object) -> int:
    digest = hashlib.blake2b(digest_size=8)
    digest.update(namespace.encode("utf-8"))
    for part in parts:
        digest.update(b"\0")
        digest.update(str(part).encode("utf-8"))
    return int.from_bytes(digest.digest(), byteorder="big", signed=True)


@contextmanager
def advisory_lock(session: Session, lock_key: int) -> Iterator[None]:
    """Acquire a transaction-scoped PostgreSQL advisory lock."""

    if session.get_bind().dialect.name != "postgresql":
        yield
        return
    session.connection().execute(
        text("SELECT pg_advisory_xact_lock(:lock_key)"),
        {"lock_key": lock_key},
    )
    yield
