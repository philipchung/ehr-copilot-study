"""Public Alembic helpers for study_app."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from study_app.config import Settings


def _package_root() -> Path:
    return Path(__file__).resolve().parents[2]


def alembic_config(*, settings: Settings) -> AlembicConfig:
    package_root = _package_root()
    config = AlembicConfig(str(package_root / "alembic.ini"))
    config.set_main_option("script_location", str(package_root / "alembic"))
    config.attributes["settings"] = settings
    return config


def alembic_script_heads(*, settings: Settings) -> tuple[str, ...]:
    script = ScriptDirectory.from_config(alembic_config(settings=settings))
    return tuple(sorted(script.get_heads()))


def database_alembic_heads(engine: Engine) -> tuple[str, ...]:
    with engine.connect() as connection:
        inspector = inspect(connection)
        if "alembic_version" not in inspector.get_table_names():
            return ()
        rows = connection.execute(text("SELECT version_num FROM alembic_version")).scalars()
        return tuple(sorted(str(row) for row in rows))


def database_has_exact_alembic_heads(engine: Engine, *, settings: Settings) -> bool:
    return database_alembic_heads(engine) == alembic_script_heads(settings=settings)


def assert_database_at_exact_alembic_heads(engine: Engine, *, settings: Settings) -> None:
    current_heads = database_alembic_heads(engine)
    expected_heads = alembic_script_heads(settings=settings)
    if current_heads == expected_heads:
        return
    current = ", ".join(current_heads) if current_heads else "<none>"
    expected = ", ".join(expected_heads) if expected_heads else "<none>"
    raise RuntimeError(
        "Database schema is not at the exact Alembic head. "
        f"Current heads: {current}. Expected heads: {expected}. "
        "Run `study-app migrate` first."
    )
