from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError
from starlette.middleware.cors import CORSMiddleware
from study_app.app import create_app
from study_app.cli import app as cli_app
from study_app.config import Settings, build_settings
from study_app.services.password_resets import build_reset_url
from study_app.study_algorithm_defaults import (
    ASSIGNMENT_DIRECTED_DYAD_WEIGHT,
    ASSIGNMENT_LOAD_WEIGHT,
    ASSIGNMENT_RECIPROCAL_DYAD_WEIGHT,
    ASSIGNMENT_SPECIALTY_EXPOSURE_WEIGHT,
    SUBSET_ANES_A_PROPORTIONALITY_WEIGHT,
    SUBSET_SPECIALTY_BALANCE_WEIGHT,
    SUBSET_TARGET_FRACTION_WEIGHT,
)
from typer.testing import CliRunner


def _base_settings_kwargs(tmp_path: Path) -> dict[str, object]:
    return {
        "database_url": "postgresql+psycopg://study_app:pw@127.0.0.1:55432/study_app",
        "exports_dir": tmp_path / "exports",
        "backup_dir": tmp_path / "backups",
        "password_salt": "test-salt",
    }


def test_settings_reads_public_app_base_url_from_env(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("STUDY_APP_PUBLIC_APP_BASE_URL", "https://example.test")

    settings = Settings(_env_file=None, **_base_settings_kwargs(tmp_path))

    assert settings.public_app_base_url == "https://example.test"


def test_settings_reads_allowed_origins_from_env(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv(
        "STUDY_APP_ALLOWED_ORIGINS",
        "http://127.0.0.1:5174, http://localhost:5174",
    )

    settings = Settings(_env_file=None, **_base_settings_kwargs(tmp_path))

    assert settings.allowed_origins == (
        "http://127.0.0.1:5174",
        "http://localhost:5174",
    )


def test_settings_reads_support_alert_emails_from_env(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv(
        "STUDY_APP_SUPPORT_ALERT_EMAILS",
        "support@example.org, study-support@example.test",
    )

    settings = Settings(_env_file=None, **_base_settings_kwargs(tmp_path))

    assert settings.support_alert_emails == (
        "support@example.org",
        "study-support@example.test",
    )


def test_settings_reads_secondary_export_dir_from_env(monkeypatch, tmp_path: Path) -> None:
    secondary_dir = tmp_path / "secondary-exports"
    monkeypatch.setenv("STUDY_APP_SECONDARY_EXPORT_DIR", str(secondary_dir))

    settings = Settings(_env_file=None, **_base_settings_kwargs(tmp_path))

    assert settings.secondary_export_dir == secondary_dir


def test_settings_treats_blank_secondary_export_dir_as_none(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("STUDY_APP_SECONDARY_EXPORT_DIR", "   ")

    settings = Settings(_env_file=None, **_base_settings_kwargs(tmp_path))

    assert settings.secondary_export_dir is None


def test_settings_reads_secondary_backup_dir_from_env(monkeypatch, tmp_path: Path) -> None:
    secondary_dir = tmp_path / "secondary-backups"
    monkeypatch.setenv("STUDY_APP_SECONDARY_BACKUP_DIR", str(secondary_dir))

    settings = Settings(_env_file=None, **_base_settings_kwargs(tmp_path))

    assert settings.secondary_backup_dir == secondary_dir


def test_settings_derives_database_url_from_components(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("STUDY_APP_DB_HOST", "study_app_postgres")
    monkeypatch.setenv("STUDY_APP_DB_PORT", "6543")
    monkeypatch.setenv("STUDY_APP_DB_USER", "study/app")
    monkeypatch.setenv("STUDY_APP_DB_PASSWORD", "p@ss/w:rd")
    monkeypatch.setenv("STUDY_APP_DB_NAME", "study app")
    kwargs = _base_settings_kwargs(tmp_path)
    kwargs.pop("database_url")

    settings = Settings(_env_file=None, **kwargs)

    assert settings.database_url == (
        "postgresql+psycopg://study%2Fapp:p%40ss%2Fw%3Ard@study_app_postgres:6543/study%20app"
    )


def test_nonblank_database_url_env_wins_over_component_env(monkeypatch, tmp_path: Path) -> None:
    database_url = "postgresql+psycopg://env:pw@db.example.test:5432/env_db"
    monkeypatch.setenv("STUDY_APP_DATABASE_URL", database_url)
    monkeypatch.setenv("STUDY_APP_DB_HOST", "study_app_postgres")
    monkeypatch.setenv("STUDY_APP_DB_PORT", "5432")
    monkeypatch.setenv("STUDY_APP_DB_USER", "study_app")
    monkeypatch.setenv("STUDY_APP_DB_PASSWORD", "secret")
    monkeypatch.setenv("STUDY_APP_DB_NAME", "study_app")
    kwargs = _base_settings_kwargs(tmp_path)
    kwargs.pop("database_url")

    settings = build_settings(environment="development", **kwargs)

    assert settings.database_url == database_url


def test_explicit_default_database_url_env_wins_over_component_env(
    monkeypatch, tmp_path: Path
) -> None:
    database_url = "postgresql+psycopg://study_app:demo-local-only@127.0.0.1:55432/study_app"
    monkeypatch.setenv("STUDY_APP_DATABASE_URL", database_url)
    monkeypatch.setenv("STUDY_APP_DB_HOST", "study_app_postgres")
    monkeypatch.setenv("STUDY_APP_DB_PORT", "5432")
    monkeypatch.setenv("STUDY_APP_DB_USER", "study_app")
    monkeypatch.setenv("STUDY_APP_DB_PASSWORD", "secret")
    monkeypatch.setenv("STUDY_APP_DB_NAME", "study_app")
    kwargs = _base_settings_kwargs(tmp_path)
    kwargs.pop("database_url")

    settings = build_settings(environment="development", **kwargs)

    assert settings.database_url == database_url


def test_build_settings_derives_database_url_from_component_env(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("STUDY_APP_DB_HOST", "study_app_postgres")
    monkeypatch.setenv("STUDY_APP_DB_PORT", "6543")
    monkeypatch.setenv("STUDY_APP_DB_USER", "study/app")
    monkeypatch.setenv("STUDY_APP_DB_PASSWORD", "p@ss/w:rd")
    monkeypatch.setenv("STUDY_APP_DB_NAME", "study app")
    kwargs = _base_settings_kwargs(tmp_path)
    kwargs.pop("database_url")

    settings = build_settings(environment="development", **kwargs)

    assert settings.database_url == (
        "postgresql+psycopg://study%2Fapp:p%40ss%2Fw%3Ard@study_app_postgres:6543/study%20app"
    )


def test_build_settings_database_url_override_wins_over_env_components(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("STUDY_APP_DB_HOST", "study_app_postgres")
    monkeypatch.setenv("STUDY_APP_DB_PORT", "6543")
    monkeypatch.setenv("STUDY_APP_DB_USER", "study_app")
    monkeypatch.setenv("STUDY_APP_DB_PASSWORD", "secret")
    monkeypatch.setenv("STUDY_APP_DB_NAME", "study_app")
    database_url = "postgresql+psycopg://explicit:pw@db.example.test:5432/explicit_db"
    kwargs = _base_settings_kwargs(tmp_path)
    kwargs.pop("database_url")

    settings = build_settings(
        database_url=database_url,
        environment="development",
        **kwargs,
    )

    assert settings.database_url == database_url


def test_build_settings_database_url_override_wins_over_component_overrides(
    tmp_path: Path,
) -> None:
    database_url = "postgresql+psycopg://explicit:pw@db.example.test:5432/explicit_db"
    kwargs = _base_settings_kwargs(tmp_path)
    kwargs.pop("database_url")

    settings = build_settings(
        database_url=database_url,
        db_host="component-host",
        db_port=5433,
        db_user="component_user",
        db_password="component_pw",
        db_name="component_db",
        environment="development",
        **kwargs,
    )

    assert settings.database_url == database_url


def test_build_settings_blank_database_url_derives_from_components(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("STUDY_APP_DATABASE_URL", "")
    monkeypatch.setenv("STUDY_APP_DB_HOST", "study_app_postgres")
    monkeypatch.setenv("STUDY_APP_DB_PORT", "5432")
    monkeypatch.setenv("STUDY_APP_DB_USER", "study_app")
    monkeypatch.setenv("STUDY_APP_DB_PASSWORD", "secret")
    monkeypatch.setenv("STUDY_APP_DB_NAME", "study_app")
    kwargs = _base_settings_kwargs(tmp_path)
    kwargs.pop("database_url")

    settings = build_settings(environment="development", **kwargs)

    assert settings.database_url == (
        "postgresql+psycopg://study_app:secret@study_app_postgres:5432/study_app"
    )


def test_cli_database_url_override_wins_over_env_components(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("STUDY_APP_DB_HOST", "study_app_postgres")
    monkeypatch.setenv("STUDY_APP_DB_PORT", "5432")
    monkeypatch.setenv("STUDY_APP_DB_USER", "study_app")
    monkeypatch.setenv("STUDY_APP_DB_PASSWORD", "secret")
    monkeypatch.setenv("STUDY_APP_DB_NAME", "study_app")
    database_url = "postgresql+psycopg://cli:pw@db.example.test:5432/cli_db"
    captured: dict[str, Settings] = {}

    def capture_migrations(*, settings: Settings) -> None:
        captured["settings"] = settings

    monkeypatch.setattr("study_app.cli._run_migrations", capture_migrations)

    result = CliRunner().invoke(cli_app, ["migrate", "--database-url", database_url])

    assert result.exit_code == 0
    assert captured["settings"].database_url == database_url


def test_build_settings_keeps_local_default_database_url_without_db_host(tmp_path: Path) -> None:
    kwargs = _base_settings_kwargs(tmp_path)
    kwargs.pop("database_url")

    settings = build_settings(environment="development", **kwargs)

    assert settings.database_url == (
        "postgresql+psycopg://study_app:demo-local-only@127.0.0.1:55432/study_app"
    )


def test_build_settings_expands_user_paths(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))

    settings = build_settings(
        environment="development",
        data_dir="~/study-data",
        secondary_export_dir="~/secondary-exports",
        secondary_backup_dir="~/secondary-backups",
        **_base_settings_kwargs(tmp_path),
    )

    assert settings.data_dir == (tmp_path / "study-data").expanduser()
    assert settings.secondary_export_dir == (tmp_path / "secondary-exports").expanduser()
    assert settings.secondary_backup_dir == (tmp_path / "secondary-backups").expanduser()


def test_settings_treats_blank_secondary_backup_dir_as_none(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("STUDY_APP_SECONDARY_BACKUP_DIR", "   ")

    settings = Settings(_env_file=None, **_base_settings_kwargs(tmp_path))

    assert settings.secondary_backup_dir is None


def test_settings_reads_block_cadence_from_env(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("STUDY_APP_BLOCK_START_WEEKDAY", "monday")
    monkeypatch.setenv("STUDY_APP_BLOCK_DURATION_DAYS", "2")

    settings = Settings(_env_file=None, **_base_settings_kwargs(tmp_path))

    assert settings.block_start_weekday == "monday"
    assert settings.block_duration_days == 2


def test_settings_defaults_to_tuned_selection_and_assignment_weights(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, **_base_settings_kwargs(tmp_path))

    assert settings.subset_selection_target_fraction_weight == SUBSET_TARGET_FRACTION_WEIGHT
    assert settings.subset_selection_specialty_balance_weight == SUBSET_SPECIALTY_BALANCE_WEIGHT
    assert (
        settings.subset_selection_anes_a_proportionality_weight
        == SUBSET_ANES_A_PROPORTIONALITY_WEIGHT
    )
    assert settings.assignment_load_balance_weight == ASSIGNMENT_LOAD_WEIGHT
    assert settings.assignment_directed_dyad_weight == ASSIGNMENT_DIRECTED_DYAD_WEIGHT
    assert settings.assignment_reciprocal_dyad_weight == ASSIGNMENT_RECIPROCAL_DYAD_WEIGHT
    assert settings.assignment_specialty_exposure_weight == ASSIGNMENT_SPECIALTY_EXPOSURE_WEIGHT


def test_settings_reads_algorithm_weights_from_env(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("STUDY_APP_SUBSET_SELECTION_TARGET_FRACTION_WEIGHT", "0.2")
    monkeypatch.setenv("STUDY_APP_SUBSET_SELECTION_SPECIALTY_BALANCE_WEIGHT", "0.7")
    monkeypatch.setenv("STUDY_APP_SUBSET_SELECTION_ANES_A_PROPORTIONALITY_WEIGHT", "0.1")
    monkeypatch.setenv("STUDY_APP_ASSIGNMENT_LOAD_BALANCE_WEIGHT", "0.3")
    monkeypatch.setenv("STUDY_APP_ASSIGNMENT_DIRECTED_DYAD_WEIGHT", "0.2")
    monkeypatch.setenv("STUDY_APP_ASSIGNMENT_RECIPROCAL_DYAD_WEIGHT", "0.1")
    monkeypatch.setenv("STUDY_APP_ASSIGNMENT_SPECIALTY_EXPOSURE_WEIGHT", "0.4")

    settings = Settings(_env_file=None, **_base_settings_kwargs(tmp_path))

    assert settings.subset_selection_target_fraction_weight == 0.2
    assert settings.subset_selection_specialty_balance_weight == 0.7
    assert settings.subset_selection_anes_a_proportionality_weight == 0.1
    assert settings.assignment_load_balance_weight == 0.3
    assert settings.assignment_directed_dyad_weight == 0.2
    assert settings.assignment_reciprocal_dyad_weight == 0.1
    assert settings.assignment_specialty_exposure_weight == 0.4


def test_settings_rejects_zero_algorithm_weight_groups(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="subset selection weight"):
        Settings(
            _env_file=None,
            subset_selection_target_fraction_weight=0,
            subset_selection_specialty_balance_weight=0,
            subset_selection_anes_a_proportionality_weight=0,
            **_base_settings_kwargs(tmp_path),
        )

    with pytest.raises(ValidationError, match="assignment scoring weight"):
        Settings(
            _env_file=None,
            assignment_load_balance_weight=0,
            assignment_directed_dyad_weight=0,
            assignment_reciprocal_dyad_weight=0,
            assignment_specialty_exposure_weight=0,
            **_base_settings_kwargs(tmp_path),
        )


def test_settings_rejects_invalid_block_start_weekday(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("STUDY_APP_BLOCK_START_WEEKDAY", "funday")

    with pytest.raises(ValidationError, match="block_start_weekday"):
        Settings(_env_file=None, **_base_settings_kwargs(tmp_path))


def test_settings_rejects_invalid_block_duration_days(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("STUDY_APP_BLOCK_DURATION_DAYS", "0")

    with pytest.raises(ValidationError, match="block_duration_days"):
        Settings(_env_file=None, **_base_settings_kwargs(tmp_path))


def test_build_settings_defaults_to_local_browser_public_url(tmp_path: Path) -> None:
    settings = build_settings(environment="development", **_base_settings_kwargs(tmp_path))

    assert settings.public_app_base_url == "http://127.0.0.1:5174"
    assert "http://127.0.0.1:5174" in settings.allowed_origins
    assert "http://localhost:5174" in settings.allowed_origins


def test_build_settings_rejects_localhost_public_url_in_production(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="public_app_base_url"):
        build_settings(
            environment="production",
            debug=False,
            public_app_base_url="http://127.0.0.1:5174",
            allowed_origins=("https://study.example.org",),
            smtp_host="smtp.example.test",
            **_base_settings_kwargs(tmp_path),
        )


def test_build_settings_only_reads_env_file_when_opted_in(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "STUDY_APP_PUBLIC_APP_BASE_URL=https://env-file.example.test\n",
        encoding="utf-8",
    )

    without_env_file = build_settings(
        environment="development",
        env_file=env_file,
        load_env_file=False,
        **_base_settings_kwargs(tmp_path),
    )
    with_env_file = build_settings(
        environment="development",
        env_file=env_file,
        load_env_file=True,
        **_base_settings_kwargs(tmp_path),
    )

    assert without_env_file.public_app_base_url == "http://127.0.0.1:5174"
    assert with_env_file.public_app_base_url == "https://env-file.example.test"


def test_build_settings_requires_smtp_in_production(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="smtp_host"):
        build_settings(
            environment="production",
            debug=False,
            public_app_base_url="https://study.example.org",
            allowed_origins=("https://study.example.org",),
            **_base_settings_kwargs(tmp_path),
        )


def test_build_reset_url_uses_configured_public_app_base_url(tmp_path: Path) -> None:
    settings = build_settings(
        environment="development",
        public_app_base_url="https://study.example.org",
        **_base_settings_kwargs(tmp_path),
    )

    assert build_reset_url(token="abc123", settings=settings) == (
        "https://study.example.org/reset-password#token=abc123"
    )


def test_create_app_uses_settings_allowed_origins_for_cors(tmp_path: Path) -> None:
    settings = build_settings(
        environment="development",
        allowed_origins="http://127.0.0.1:5174,http://localhost:5174",
        **_base_settings_kwargs(tmp_path),
    )

    app = create_app(settings=settings)
    cors_middleware = next(
        middleware for middleware in app.user_middleware if middleware.cls is CORSMiddleware
    )

    assert cors_middleware.kwargs["allow_origins"] == [
        "http://127.0.0.1:5174",
        "http://localhost:5174",
    ]


def test_create_app_validates_production_smtp_requirements(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        environment="production",
        debug=False,
        public_app_base_url="https://study.example.org",
        allowed_origins=("https://study.example.org",),
        **_base_settings_kwargs(tmp_path),
    )

    with pytest.raises(ValueError, match="smtp_host"):
        create_app(settings=settings)


def test_build_settings_rejects_invalid_smtp_tls_mode(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="smtp_tls_mode"):
        build_settings(
            environment="development",
            smtp_tls_mode="typo",
            **_base_settings_kwargs(tmp_path),
        )
