from __future__ import annotations

import gzip
import os
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from study_app.config import Settings, build_settings
from typer.testing import CliRunner

from study_app import cli

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def _settings_for(*, database_url: str, environment: str = "development") -> Settings:
    return build_settings(
        load_env_file=False,
        load_env_vars=False,
        prepare_runtime=False,
        database_url=database_url,
        environment=environment,
        debug=environment in {"development", "test"},
        password_salt="restore-cli-test-salt",
        public_app_base_url=(
            "https://study.example.org" if environment == "production" else "http://127.0.0.1:5174"
        ),
        allowed_origins=(
            ("https://study.example.org",)
            if environment == "production"
            else ("http://127.0.0.1:5174",)
        ),
        smtp_host="smtp.example.test" if environment == "production" else None,
    )


def _patch_settings(
    monkeypatch,
    *,
    environment: str = "development",
    calls: list[str | None] | None = None,
) -> str:
    database_url = (
        "postgresql+psycopg://study_app:super-secret@127.0.0.1:55432/study_app_restore_cli_test"
    )
    settings = _settings_for(database_url=database_url, environment=environment)

    def fake_settings(_database_url=None):
        if calls is not None:
            calls.append(_database_url)
        return settings

    monkeypatch.setattr(cli, "_settings_for", fake_settings)
    return database_url


def _plain_cli_output(output: str) -> str:
    return ANSI_ESCAPE_RE.sub("", output)


def _patch_postgres_tools(monkeypatch) -> None:
    def fake_which(name: str) -> str:
        return f"/usr/local/bin/{name}"

    if hasattr(cli, "shutil"):
        monkeypatch.setattr(cli.shutil, "which", fake_which)
    else:
        monkeypatch.setattr(cli, "shutil", SimpleNamespace(which=fake_which), raising=False)


def _patch_subprocess_run(monkeypatch, calls: list[dict[str, object]]) -> None:
    def fake_run(args, **kwargs):
        command = [str(part) for part in args]
        calls.append({"args": command, "kwargs": kwargs})
        return subprocess.CompletedProcess(command, 0, stdout="ok\n", stderr="")

    if hasattr(cli, "subprocess"):
        monkeypatch.setattr(cli.subprocess, "run", fake_run)
    else:
        monkeypatch.setattr(
            cli,
            "subprocess",
            SimpleNamespace(
                run=fake_run,
                CalledProcessError=subprocess.CalledProcessError,
                CompletedProcess=subprocess.CompletedProcess,
            ),
            raising=False,
        )


def _backup_file(tmp_path: Path) -> Path:
    backup = tmp_path / "study_app-dev.pgdump"
    backup.write_bytes(b"custom pg_dump archive placeholder")
    return backup


def _sql_gzip_backup_file(tmp_path: Path) -> Path:
    backup = tmp_path / "pgdump-restore-cli.sql.gz"
    backup.write_bytes(b"compressed plain SQL placeholder")
    return backup


def _flattened_command(call: dict[str, object]) -> str:
    return " ".join(call["args"])


def _calls_named(calls: list[dict[str, object]], executable_name: str) -> list[dict[str, object]]:
    return [
        call
        for call in calls
        if Path(str(call["args"][0])).name == executable_name
        or Path(str(call["args"][0])).name == f"{executable_name}.exe"
    ]


def _verified_payload(database_url: str) -> dict[str, object]:
    return {
        "ok": True,
        "database": f"engine=postgresql database_url={database_url}",
        "alembic": {
            "current_heads": ["head-1"],
            "expected_heads": ["head-1"],
        },
        "missing_tables": [],
        "table_counts": {
            "users": 2,
            "runtime_settings": 1,
            "study_blocks": 1,
            "cases": 3,
            "tasks": 4,
            "task_work_artifacts": 4,
            "export_runs": 1,
        },
        "dangling_references": {
            "tasks_current_work_artifact": 0,
            "tasks_current_assignment_decision": 0,
        },
        "errors": [],
    }


def _skip_unless_restore_integration_enabled() -> None:
    if os.environ.get("STUDY_APP_RUN_RESTORE_TESTS") != "1":
        pytest.skip("set STUDY_APP_RUN_RESTORE_TESTS=1 to run real restore integration tests")
    missing_tools = [
        executable_name
        for executable_name in ("pg_dump", "pg_restore", "psql")
        if shutil.which(executable_name) is None
    ]
    if missing_tools:
        pytest.skip(f"missing PostgreSQL client tools: {', '.join(missing_tools)}")


def test_restore_dev_requires_explicit_confirmation_before_subprocess(
    monkeypatch,
    tmp_path: Path,
) -> None:
    settings_calls: list[str | None] = []
    _patch_settings(monkeypatch, calls=settings_calls)
    _patch_postgres_tools(monkeypatch)
    calls: list[dict[str, object]] = []
    _patch_subprocess_run(monkeypatch, calls)

    result = CliRunner().invoke(
        cli.app,
        ["restore-dev", str(_backup_file(tmp_path)), "--database-url", "ignored-by-test"],
    )

    assert result.exit_code != 0
    assert "requires --yes" in _plain_cli_output(result.output).lower()
    assert settings_calls == []
    assert calls == []


def test_reset_dev_requires_explicit_confirmation_before_settings(monkeypatch) -> None:
    settings_calls: list[str | None] = []
    _patch_settings(monkeypatch, calls=settings_calls)

    result = CliRunner().invoke(
        cli.app,
        ["reset-dev", "--database-url", "ignored-by-test"],
    )

    assert result.exit_code != 0
    assert "requires --yes" in _plain_cli_output(result.output).lower()
    assert settings_calls == []


def test_restore_dev_rejects_production_database_before_subprocess(
    monkeypatch,
    tmp_path: Path,
) -> None:
    _patch_settings(monkeypatch, environment="production")
    _patch_postgres_tools(monkeypatch)
    calls: list[dict[str, object]] = []
    _patch_subprocess_run(monkeypatch, calls)

    result = CliRunner().invoke(
        cli.app,
        [
            "restore-dev",
            str(_backup_file(tmp_path)),
            "--yes",
            "--database-url",
            "ignored-by-test",
        ],
    )

    assert result.exit_code != 0
    assert "development or test" in _plain_cli_output(result.output).lower()
    assert calls == []


def test_restore_dev_runs_pg_restore_and_keeps_password_out_of_argv(
    monkeypatch,
    tmp_path: Path,
) -> None:
    database_url = _patch_settings(monkeypatch)
    _patch_postgres_tools(monkeypatch)
    calls: list[dict[str, object]] = []
    _patch_subprocess_run(monkeypatch, calls)
    verification_calls: list[bool] = []

    def fake_verify(*, settings: Settings, require_data: bool):
        assert settings.database_url == database_url
        verification_calls.append(require_data)
        return _verified_payload(database_url)

    monkeypatch.setattr(cli, "_verify_restored_state", fake_verify)

    result = CliRunner().invoke(
        cli.app,
        [
            "restore-dev",
            str(_backup_file(tmp_path)),
            "--yes",
            "--require-data",
            "--database-url",
            database_url,
        ],
    )

    assert result.exit_code == 0, result.output
    pg_restore_calls = _calls_named(calls, "pg_restore")
    assert len(pg_restore_calls) == 1
    pg_restore_args = pg_restore_calls[0]["args"]
    assert "--single-transaction" in pg_restore_args
    assert "--exit-on-error" in pg_restore_args
    assert "--no-owner" in pg_restore_args
    assert "--no-acl" in pg_restore_args
    assert "--clean" in pg_restore_args
    assert "--if-exists" in pg_restore_args
    assert "--dbname" in pg_restore_args

    for call in calls:
        assert "super-secret" not in _flattened_command(call)

    restore_env = pg_restore_calls[0]["kwargs"].get("env", {})
    assert restore_env["PGPASSWORD"] == "super-secret"
    assert verification_calls == [True]
    assert "restore" in result.output.lower()


def test_restore_dev_dispatches_sql_gzip_to_plain_sql_restore(
    monkeypatch,
    tmp_path: Path,
) -> None:
    database_url = _patch_settings(monkeypatch)
    calls: list[dict[str, object]] = []
    _patch_subprocess_run(monkeypatch, calls)
    plain_restore_calls: list[tuple[Path, bool]] = []

    def fake_restore_plain_sql_gzip(*, settings: Settings, backup_path: Path, clean: bool) -> None:
        assert settings.database_url == database_url
        plain_restore_calls.append((backup_path, clean))

    monkeypatch.setattr(cli, "_restore_plain_sql_gzip", fake_restore_plain_sql_gzip)
    monkeypatch.setattr(
        cli,
        "_verify_restored_state",
        lambda *, settings, require_data: _verified_payload(database_url),
    )

    backup_path = _sql_gzip_backup_file(tmp_path)
    result = CliRunner().invoke(
        cli.app,
        ["restore-dev", str(backup_path), "--yes", "--database-url", database_url],
    )

    assert result.exit_code == 0, result.output
    assert plain_restore_calls == [(backup_path.resolve(), True)]
    assert _calls_named(calls, "pg_restore") == []
    assert "plain_sql_gzip" in result.output


def test_restore_dev_stops_when_pg_restore_fails(
    monkeypatch,
    tmp_path: Path,
) -> None:
    database_url = _patch_settings(monkeypatch)
    _patch_postgres_tools(monkeypatch)
    calls: list[dict[str, object]] = []

    def fake_run(args, **kwargs):
        command = [str(part) for part in args]
        calls.append({"args": command, "kwargs": kwargs})
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="archive is not valid")

    if hasattr(cli, "subprocess"):
        monkeypatch.setattr(cli.subprocess, "run", fake_run)
    else:
        monkeypatch.setattr(
            cli,
            "subprocess",
            SimpleNamespace(
                run=fake_run,
                CalledProcessError=subprocess.CalledProcessError,
                CompletedProcess=subprocess.CompletedProcess,
            ),
            raising=False,
        )

    verification_calls: list[bool] = []
    monkeypatch.setattr(
        cli,
        "_verify_restored_state",
        lambda *, settings, require_data: verification_calls.append(require_data),
    )

    result = CliRunner().invoke(
        cli.app,
        ["restore-dev", str(_backup_file(tmp_path)), "--yes", "--database-url", database_url],
    )

    assert result.exit_code != 0
    assert isinstance(result.exception, RuntimeError)
    assert "archive is not valid" in str(result.exception)
    assert len(_calls_named(calls, "pg_restore")) == 1
    assert verification_calls == []


def test_verify_restored_state_prints_payload_without_mutating_database(
    monkeypatch,
) -> None:
    database_url = _patch_settings(monkeypatch, environment="test")
    payload_calls: list[bool] = []

    def fake_payload(*, settings: Settings, require_data: bool):
        assert settings.database_url == database_url
        payload_calls.append(require_data)
        return _verified_payload(database_url)

    monkeypatch.setattr(cli, "_verify_restored_state_payload", fake_payload)

    result = CliRunner().invoke(
        cli.app,
        ["verify-restored-state", "--require-data", "--database-url", database_url],
    )

    assert result.exit_code == 0, result.output
    assert payload_calls == [True]
    assert "verify-restored-state using engine=postgresql" in result.output
    assert "Alembic current heads: head-1" in result.output
    assert "- users: 2" in result.output
    assert "Restored-state verification passed." in result.output


def test_restore_dev_custom_archive_restores_into_fresh_database(
    app_client,
    postgres_database_factory,
    tmp_path: Path,
) -> None:
    _skip_unless_restore_integration_enabled()
    _app, _client, source_settings = app_client
    target_database_url = postgres_database_factory("restore_cli_custom_archive_target")
    backup_path = tmp_path / "study_app-source.pgdump"

    dump_command, dump_env = cli._postgres_client_command_and_env(
        source_settings,
        executable_name="pg_dump",
    )
    dump_command = [
        dump_command[0],
        "--format=custom",
        "--no-owner",
        "--no-acl",
        "--file",
        str(backup_path),
        *dump_command[1:],
    ]
    dump_result = subprocess.run(
        dump_command,
        env=dump_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert dump_result.returncode == 0, dump_result.stderr
    assert backup_path.stat().st_size > 0

    result = CliRunner().invoke(
        cli.app,
        ["restore-dev", str(backup_path), "--yes", "--database-url", target_database_url],
    )

    assert result.exit_code == 0, result.output
    assert "Restored-state verification passed." in result.output

    verify_result = CliRunner().invoke(
        cli.app,
        ["verify-restored-state", "--require-data", "--database-url", target_database_url],
    )
    assert verify_result.exit_code == 0, verify_result.output
    assert "- users:" in verify_result.output
    assert "- study_blocks:" in verify_result.output


def test_restore_dev_sql_gzip_restores_into_fresh_database(
    app_client,
    postgres_database_factory,
    tmp_path: Path,
) -> None:
    _skip_unless_restore_integration_enabled()
    _app, _client, source_settings = app_client
    target_database_url = postgres_database_factory("restore_cli_plain_sql_target")
    backup_path = tmp_path / "pgdump-source.sql.gz"

    dump_command, dump_env = cli._postgres_client_command_and_env(
        source_settings,
        executable_name="pg_dump",
    )
    dump_result = subprocess.run(
        dump_command,
        env=dump_env,
        capture_output=True,
        check=False,
    )
    assert dump_result.returncode == 0, dump_result.stderr.decode("utf-8", errors="replace")
    with gzip.open(backup_path, "wb") as handle:
        handle.write(dump_result.stdout)
    assert backup_path.stat().st_size > 0

    result = CliRunner().invoke(
        cli.app,
        ["restore-dev", str(backup_path), "--yes", "--database-url", target_database_url],
    )

    assert result.exit_code == 0, result.output
    assert "plain_sql_gzip" in result.output
    assert "Restored-state verification passed." in result.output

    verify_result = CliRunner().invoke(
        cli.app,
        ["verify-restored-state", "--require-data", "--database-url", target_database_url],
    )
    assert verify_result.exit_code == 0, verify_result.output
    assert "- users:" in verify_result.output
    assert "- study_blocks:" in verify_result.output
