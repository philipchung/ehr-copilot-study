from __future__ import annotations

import os
import re
import subprocess
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine as sa_create_engine
from sqlalchemy import text
from study_app.app import create_app
from study_app.auth.security import hash_password
from study_app.config import Settings
from study_app.migrations import alembic_config
from study_app.models import (
    BlockStatus,
    StudyBlock,
    User,
    UserRole,
    UserRoleEligibility,
    UserRoleLink,
)
from study_app.services.devtools_seed import seed_demo_data

POSTGRES_CONTROL_URL = os.environ.get(
    "STUDY_APP_TEST_CONTROL_URL",
    "postgresql+psycopg://study_app:demo-local-only@127.0.0.1:55432/study_app",
)
POSTGRES_URL_TEMPLATE = POSTGRES_CONTROL_URL.rsplit("/", 1)[0] + "/{database_name}"
POSTGRES_CONTAINER_NAME = "study_app_postgres"
COMPOSE_FILE = Path(__file__).resolve().parents[1] / "docker-compose.yml"


def pytest_configure(config) -> None:
    config.addinivalue_line(
        "filterwarnings",
        "ignore:Pydantic serializer warnings:UserWarning",
    )


def _sanitize_database_name(value: str) -> str:
    sanitized = re.sub(r"[^a-z0-9_]+", "_", value.lower()).strip("_")
    return sanitized or "test"


def _postgres_database_url(database_name: str) -> str:
    return POSTGRES_URL_TEMPLATE.format(database_name=database_name)


def _wait_for_postgres_ready(*, timeout_seconds: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            engine = sa_create_engine(POSTGRES_CONTROL_URL, pool_pre_ping=True)
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            engine.dispose()
            return
        except Exception:
            time.sleep(1.0)
    raise RuntimeError("study_app_postgres did not become ready in time")


def _ensure_postgres_service() -> None:
    try:
        _wait_for_postgres_ready(timeout_seconds=1.0)
        return
    except RuntimeError:
        subprocess.run(
            ["docker", "compose", "-f", str(COMPOSE_FILE), "up", "-d", POSTGRES_CONTAINER_NAME],
            check=True,
        )
        _wait_for_postgres_ready()


def _create_postgres_database(database_name: str) -> None:
    engine = sa_create_engine(
        POSTGRES_CONTROL_URL,
        isolation_level="AUTOCOMMIT",
        pool_pre_ping=True,
    )
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')
            connection.exec_driver_sql(f'CREATE DATABASE "{database_name}"')
    finally:
        engine.dispose()


def _drop_postgres_database(database_name: str) -> None:
    engine = sa_create_engine(
        POSTGRES_CONTROL_URL,
        isolation_level="AUTOCOMMIT",
        pool_pre_ping=True,
    )
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')
    finally:
        engine.dispose()


def build_test_settings(
    tmp_path: Path,
    *,
    database_url: str,
    subset_selection_fraction: float = 0.30,
    environment: str = "test",
    default_timezone: str = "America/Los_Angeles",
    block_start_weekday: str = "sunday",
    block_duration_days: int = 7,
) -> Settings:
    tmp_path.mkdir(parents=True, exist_ok=True)
    return Settings(
        environment=environment,
        debug=environment != "production",
        database_url=database_url,
        exports_dir=tmp_path / "exports",
        backup_dir=tmp_path / "backups",
        password_salt="test-salt",
        subset_selection_fraction=subset_selection_fraction,
        default_timezone=default_timezone,
        block_start_weekday=block_start_weekday,
        block_duration_days=block_duration_days,
        public_app_base_url=(
            "https://study.example.org" if environment == "production" else "http://127.0.0.1:5174"
        ),
        allowed_origins=(
            ("https://study.example.org",)
            if environment == "production"
            else ("http://127.0.0.1:5174", "http://localhost:5174")
        ),
        support_alert_emails=("support@example.org",),
        rater_status_email_app_url="https://study.example.org",
        smtp_host="smtp.example.test" if environment == "production" else None,
    )


@pytest.fixture(scope="session")
def postgres_service() -> None:
    _ensure_postgres_service()


@pytest.fixture
def postgres_database_factory(request, postgres_service):
    created_databases: list[str] = []

    def factory(name: str) -> str:
        database_name = f"study_app_test_{_sanitize_database_name(name)}_{uuid4().hex[:8]}"
        _create_postgres_database(database_name)
        created_databases.append(database_name)
        return _postgres_database_url(database_name)

    def cleanup() -> None:
        for database_name in reversed(created_databases):
            _drop_postgres_database(database_name)

    request.addfinalizer(cleanup)
    return factory


def seed_users(app, settings: Settings) -> None:
    session_factory = app.state.session_factory
    with session_factory() as session:
        admin = User(
            username="admin",
            email="demo+admin@example.org",
            display_name="Admin User",
            password_hash=hash_password("admin-password", settings=settings),
            force_password_reset=False,
        )
        rater = User(
            username="rater1",
            email="demo+rater1@example.org",
            display_name="Rater One",
            password_hash=hash_password("rater-password", settings=settings),
            force_password_reset=False,
        )
        rater_two = User(
            username="rater2",
            email="demo+rater2@example.org",
            display_name="Rater Two",
            password_hash=hash_password("rater2-password", settings=settings),
            force_password_reset=False,
        )
        rater_three = User(
            username="rater3",
            email="demo+rater3@example.org",
            display_name="Rater Three",
            password_hash=hash_password("rater3-password", settings=settings),
            force_password_reset=False,
        )
        rater_four = User(
            username="rater4",
            email="demo+rater4@example.org",
            display_name="Rater Four",
            password_hash=hash_password("rater4-password", settings=settings),
            force_password_reset=False,
        )
        rater_five = User(
            username="rater5",
            email="demo+rater5@example.org",
            display_name="Rater Five",
            password_hash=hash_password("rater5-password", settings=settings),
            force_password_reset=False,
        )
        session.add(admin)
        session.add(rater)
        session.add(rater_two)
        session.add(rater_three)
        session.add(rater_four)
        session.add(rater_five)
        session.flush()
        session.add(UserRoleLink(user_id=admin.id, role=UserRole.ADMIN))
        session.add(UserRoleLink(user_id=rater.id, role=UserRole.RATER))
        session.add(UserRoleLink(user_id=rater_two.id, role=UserRole.RATER))
        session.add(UserRoleLink(user_id=rater_three.id, role=UserRole.RATER))
        session.add(UserRoleLink(user_id=rater_four.id, role=UserRole.RATER))
        session.add(UserRoleLink(user_id=rater_five.id, role=UserRole.RATER))
        session.add(
            UserRoleEligibility(
                user_id=admin.id,
                active_secondary_review_pool=False,
            )
        )
        session.add(
            UserRoleEligibility(
                user_id=rater.id,
                active_secondary_review_pool=False,
            )
        )
        session.add(
            UserRoleEligibility(
                user_id=rater_two.id,
                active_secondary_review_pool=True,
            )
        )
        session.add(
            UserRoleEligibility(
                user_id=rater_three.id,
                active_secondary_review_pool=True,
            )
        )
        session.add(
            UserRoleEligibility(
                user_id=rater_four.id,
                active_secondary_review_pool=True,
            )
        )
        session.add(
            UserRoleEligibility(
                user_id=rater_five.id,
                active_secondary_review_pool=True,
            )
        )
        session.commit()


def seed_default_intake_block(app) -> None:
    session_factory = app.state.session_factory
    with session_factory() as session:
        now = datetime.now(UTC)
        block = StudyBlock(
            block_id="TEST-DEFAULT-INTAKE",
            display_label="Test Default Intake",
            start_at=now - timedelta(days=1),
            end_at=now + timedelta(days=1),
            intake_enabled=True,
            phase=BlockStatus.PHASE_1_ACTIVE,
        )
        session.add(block)
        session.commit()


@pytest.fixture
def app_factory(tmp_path: Path, postgres_database_factory):
    def factory(
        *,
        subset_selection_fraction: float = 0.30,
        environment: str = "test",
        base_url: str = "http://testserver",
        default_timezone: str = "America/Los_Angeles",
        seed_scenario: str | None = None,
        block_start_weekday: str = "sunday",
        block_duration_days: int = 7,
    ):
        database_name = f"db_{str(subset_selection_fraction).replace('.', '_')}"
        database_url = postgres_database_factory(database_name)
        settings = build_test_settings(
            tmp_path / f"db-{str(subset_selection_fraction).replace('.', '_')}",
            database_url=database_url,
            subset_selection_fraction=subset_selection_fraction,
            environment=environment,
            default_timezone=default_timezone,
            block_start_weekday=block_start_weekday,
            block_duration_days=block_duration_days,
        )
        command.upgrade(alembic_config(settings=settings), "head")
        app = create_app(settings=settings)
        with TestClient(app, base_url=base_url) as client:
            if seed_scenario is None:
                seed_users(app, settings)
                seed_default_intake_block(app)
            else:
                seed_demo_data(settings=settings, scenario=seed_scenario)
            yield app, client, settings

    return factory


@pytest.fixture
def app_client(app_factory) -> Iterator[tuple]:
    yield from app_factory()


@pytest.fixture
def app_client_all_selected(app_factory) -> Iterator[tuple]:
    yield from app_factory(subset_selection_fraction=1.0)


@pytest.fixture
def study_sim_app_client(app_factory) -> Iterator[tuple]:
    yield from app_factory(
        subset_selection_fraction=1.0,
        seed_scenario="study_sim",
    )


@pytest.fixture
def production_app_client(app_factory) -> Iterator[tuple]:
    yield from app_factory(environment="production", base_url="https://localhost")


@pytest.fixture
def app_client_new_york(app_factory) -> Iterator[tuple]:
    yield from app_factory(default_timezone="America/New_York")


@pytest.fixture
def two_day_block_app_client(app_factory) -> Iterator[tuple]:
    yield from app_factory(
        block_start_weekday="sunday",
        block_duration_days=2,
    )
