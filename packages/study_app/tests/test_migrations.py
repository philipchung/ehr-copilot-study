"""Exercise the publishable schema on an empty, disposable PostgreSQL database."""

from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import CheckConstraint, inspect, text
from sqlmodel import Session
from study_app.config import build_settings
from study_app.db import create_engine_for_settings
from study_app.migrations import alembic_config, database_alembic_heads
from study_app.models import StudyAppModel
from study_app.services.runtime_settings import get_or_create_runtime_settings_for_update


@pytest.mark.filterwarnings("ignore:Cannot correctly sort tables.*:sqlalchemy.exc.SAWarning")
def test_baseline_round_trip(tmp_path: Path, postgres_database_factory) -> None:
    settings = build_settings(
        environment="test",
        database_url=postgres_database_factory("baseline"),
        exports_dir=tmp_path / "exports",
        backup_dir=tmp_path / "backups",
        password_salt="test-salt",
    )
    config = alembic_config(settings=settings)
    scripts = ScriptDirectory.from_config(config)
    assert [r.revision for r in scripts.walk_revisions()] == ["0001_baseline"]
    engine = create_engine_for_settings(settings)
    try:
        command.upgrade(config, "head")
        assert database_alembic_heads(engine) == ("0001_baseline",)
        with engine.connect() as conn:
            context = MigrationContext.configure(conn, opts={"compare_server_default": True})
            assert compare_metadata(context, StudyAppModel.metadata) == []
            # Alembic does not compare check constraints or sequence ownership.
            inspector = inspect(conn)
            for table in StudyAppModel.metadata.tables.values():
                assert {c["name"] for c in inspector.get_check_constraints(table.name)} == {
                    c.name for c in table.constraints if isinstance(c, CheckConstraint)
                }
                assert {
                    tuple(c["constrained_columns"]) for c in inspector.get_foreign_keys(table.name)
                } == {tuple(fk.column_keys) for fk in table.foreign_key_constraints}
            assert (
                conn.scalar(text("SELECT pg_get_serial_sequence('cases','public_id_root')"))
                == "public.cases_public_id_root_seq"
            )
            assert (
                conn.scalar(
                    text(
                        "SELECT max_value FROM pg_sequences "
                        "WHERE sequencename='cases_public_id_root_seq'"
                    )
                )
                == 16777215
            )
            assert list(
                conn.scalars(
                    text("SELECT nextval('cases_public_id_root_seq') FROM generate_series(1,2)")
                )
            ) == [1, 2]
        with Session(engine) as session:
            get_or_create_runtime_settings_for_update(session)
            session.commit()
            get_or_create_runtime_settings_for_update(session)
            assert session.scalar(text("SELECT count(*) FROM runtime_settings")) == 1
        command.downgrade(config, "base")
        assert database_alembic_heads(engine) == ()
        assert set(inspect(engine).get_table_names()) == {"alembic_version"}
        assert not inspect(engine).has_sequence("cases_public_id_root_seq")
        command.upgrade(config, "head")
        assert database_alembic_heads(engine) == ("0001_baseline",)
    finally:
        engine.dispose()
