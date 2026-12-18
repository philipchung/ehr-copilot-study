"""Devtools database reset helpers."""

from __future__ import annotations

from time import monotonic, sleep

from sqlalchemy import text
from study_app.config import Settings
from study_app.db import create_engine_for_settings, create_session_factory
from study_app.services.devtools_core import wipe_tables


def _active_other_database_session_count(engine) -> int:
    if engine.dialect.name != "postgresql":
        return 0
    with engine.begin() as connection:
        return int(
            connection.execute(
                text(
                    """
                    SELECT count(*)
                    FROM pg_stat_activity
                    WHERE datname = current_database()
                      AND pid <> pg_backend_pid()
                      AND state = 'active'
                    """
                )
            ).scalar_one()
        )


def _wait_for_other_database_sessions_to_settle(engine) -> None:
    deadline = monotonic() + 10.0
    while monotonic() < deadline:
        if _active_other_database_session_count(engine) == 0:
            return
        sleep(0.1)


def _wait_for_reset_safe_database_state(engine) -> None:
    if engine.dialect.name != "postgresql":
        return
    _wait_for_other_database_sessions_to_settle(engine)


def reset_database(
    *,
    settings: Settings,
    keep_users: bool = False,
    keep_blocks: bool = False,
    drop_schema: bool = True,
) -> None:
    engine = create_engine_for_settings(settings)
    try:
        if drop_schema and not keep_users and not keep_blocks:
            with engine.begin() as connection:
                connection.exec_driver_sql("DROP SCHEMA IF EXISTS public CASCADE")
                connection.exec_driver_sql("CREATE SCHEMA public")
                connection.exec_driver_sql("GRANT ALL ON SCHEMA public TO CURRENT_USER")
                return
        _wait_for_reset_safe_database_state(engine)
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            wipe_tables(session, keep_users=keep_users, keep_blocks=keep_blocks)
            session.commit()
    finally:
        engine.dispose()
