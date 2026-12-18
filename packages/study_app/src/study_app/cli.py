"""CLI entrypoints for local development and operations."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

import typer
import uvicorn
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.engine.url import make_url
from sqlmodel import select

from study_app.app import create_app
from study_app.config import Settings, build_settings, get_settings
from study_app.db import (
    create_engine_for_settings,
    create_session_factory,
    describe_database,
    wait_for_database_ready,
)
from study_app.domain_errors import DomainConflictError
from study_app.migrations import alembic_config, alembic_script_heads, database_alembic_heads
from study_app.models import (
    BackgroundJob,
    ExportRunStatus,
    JobStatus,
    StudyAppModel,
    StudyRole,
    Task,
    User,
    utcnow,
)
from study_app.services.assignment_integrity import (
    repair_duplicate_active_assignment_decisions,
)
from study_app.services.devtools import (
    create_or_update_admin_user,
    get_demo_login_credentials,
    get_demo_usernames,
    reset_database,
    seed_demo_data,
    seed_demo_users,
    seed_users_from_file,
)
from study_app.services.exports import export_configured_archives, export_pg_dump_backup
from study_app.services.legacy_timing_acceptance import (
    DEFAULT_LEGACY_TIMING_ACCEPTANCE_REASON,
    DEFAULT_LEGACY_TIMING_ACCEPTANCE_SOURCE,
    LEGACY_TIMING_ACCEPTANCE_SOURCES,
    LegacyTimingAcceptanceCandidate,
    LegacyTimingAcceptanceResult,
)
from study_app.services.legacy_timing_acceptance import (
    accept_legacy_timing_evidence as accept_legacy_timing_evidence_service,
)
from study_app.services.runtime_settings import (
    effective_runtime_settings,
    get_or_create_runtime_settings,
    load_runtime_settings,
)
from study_app.services.secondary_workflow_lifecycle import (
    SECONDARY_ROLES,
    AppliedSlotRepairSummary,
    SecondaryRoleSlotKey,
    SlotRepairPlan,
    apply_safe_slot_repairs_for_key,
    build_slot_repair_plan,
)
from study_app.services.selection import reconcile_all_case_subset_decisions
from study_app.services.source_final_backfill_audit import (
    build_source_final_backfill_audit,
    source_final_backfill_audit_payload,
)
from study_app.services.study_clock import now as study_now
from study_app.services.task_timer_events import (
    TimingRepairChange,
    TimingRepairResult,
    repair_task_artifact_timing,
)
from study_app.services.timing_recovery_audit import build_timing_recovery_audit
from study_app.workers.runner import run_forever, start_worker_process_supervisor

app = typer.Typer(add_completion=False, no_args_is_help=True)
_VALID_SEED_SCENARIOS = {"dev", "e2e", "study_sim"}
_STABLE_OPENAPI_DATABASE_URL = (
    "postgresql+psycopg://study_app:schema_generation@127.0.0.1:1/study_app"
)
_LOCAL_RESTORE_HOSTS = {"", "localhost", "127.0.0.1", "::1", "study_app_postgres"}
_RESTORE_SENTINEL_TABLES = (
    "users",
    "runtime_settings",
    "study_blocks",
    "cases",
    "tasks",
    "task_work_artifacts",
    "export_runs",
)


def _settings_for(database_url: str | None = None) -> Settings:
    if database_url:
        return build_settings(database_url=database_url, load_env_file=True)
    return get_settings()


def _log_database_target(*, component: str, settings: Settings) -> None:
    typer.echo(f"{component} using {describe_database(settings)}", err=True)


def _validate_seed_scenario(scenario: str) -> None:
    if scenario not in _VALID_SEED_SCENARIOS:
        raise typer.BadParameter("scenario must be 'dev', 'e2e', or 'study_sim'")


def _confirm_or_abort(message: str) -> None:
    if not typer.confirm(message):
        raise typer.Abort()


def _require_seed_confirmation_for_production(
    settings: Settings,
    *,
    yes: bool,
    action: str,
) -> None:
    if settings.environment != "production" or yes:
        return
    _confirm_or_abort(f"{action} will modify production data. Continue?")


def _run_migrations(*, settings: Settings) -> None:
    command.upgrade(alembic_config(settings=settings), "head")


def _postgres_client_command_and_env(
    settings: Settings,
    *,
    executable_name: str,
) -> tuple[list[str], dict[str, str]]:
    executable = shutil.which(executable_name)
    if executable is None:
        raise RuntimeError(f"{executable_name} is not installed or not available on PATH")

    parsed_url = make_url(settings.database_url)
    database_name = parsed_url.database
    if not database_name:
        raise RuntimeError("Database URL must include a database name for restore operations")

    command_parts = [executable, "--dbname", database_name]
    if parsed_url.host:
        command_parts.extend(["--host", parsed_url.host])
    if parsed_url.port is not None:
        command_parts.extend(["--port", str(parsed_url.port)])
    if parsed_url.username:
        command_parts.extend(["--username", parsed_url.username])

    env = os.environ.copy()
    if parsed_url.password is not None:
        env["PGPASSWORD"] = str(parsed_url.password)
    return command_parts, env


def _restore_backup_format(backup_path: Path) -> str:
    name = backup_path.name.lower()
    if name.endswith(".sql.gz"):
        return "plain_sql_gzip"
    if name.endswith(".pgdump") or name.endswith(".dump") or name.endswith(".backup"):
        return "custom_pg_dump"
    raise typer.BadParameter(
        "backup must be a custom-format .pgdump/.dump/.backup file or a plain SQL .sql.gz file"
    )


def _ensure_restore_allowed(
    settings: Settings,
    *,
    allow_nonlocal_target: bool,
) -> None:
    if settings.environment not in {"development", "test"}:
        raise typer.BadParameter("restore-dev is only allowed in development or test environments")

    parsed_url = make_url(settings.database_url)
    if parsed_url.get_backend_name() != "postgresql":
        raise typer.BadParameter("restore-dev supports only PostgreSQL database URLs")
    if not parsed_url.database:
        raise typer.BadParameter("restore target database URL must include a database name")
    if parsed_url.database in {"postgres", "template0", "template1"}:
        raise typer.BadParameter("restore target database must not be a postgres template database")

    host = parsed_url.host or ""
    if not allow_nonlocal_target and host not in _LOCAL_RESTORE_HOSTS:
        raise typer.BadParameter(
            "restore target must be local unless --allow-nonlocal-target is provided"
        )


def _run_checked_restore_command(
    command_parts: list[str],
    *,
    env: dict[str, str],
) -> None:
    completed = subprocess.run(
        command_parts,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "restore command failed").strip()
        raise RuntimeError(detail)


def _clean_public_schema_with_psql(*, settings: Settings) -> None:
    command_parts, env = _postgres_client_command_and_env(settings, executable_name="psql")
    command_parts.extend(
        [
            "--set",
            "ON_ERROR_STOP=1",
            "--command",
            "DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;",
        ]
    )
    _run_checked_restore_command(command_parts, env=env)


def _restore_custom_pg_dump(
    *,
    settings: Settings,
    backup_path: Path,
    clean: bool,
    if_exists: bool,
) -> None:
    command_parts, env = _postgres_client_command_and_env(settings, executable_name="pg_restore")
    restore_command = [
        command_parts[0],
        "--single-transaction",
        "--exit-on-error",
        "--no-owner",
        "--no-acl",
        *command_parts[1:],
    ]
    if clean:
        restore_command.append("--clean")
    if if_exists:
        restore_command.append("--if-exists")
    restore_command.append(str(backup_path))
    _run_checked_restore_command(restore_command, env=env)


def _restore_plain_sql_gzip(
    *,
    settings: Settings,
    backup_path: Path,
    clean: bool,
) -> None:
    if clean:
        _clean_public_schema_with_psql(settings=settings)

    command_parts, env = _postgres_client_command_and_env(settings, executable_name="psql")
    command_parts.extend(["--set", "ON_ERROR_STOP=1"])
    with backup_path.open("rb") as compressed_handle:
        gzip_process = subprocess.Popen(
            ["gzip", "-dc"],
            stdin=compressed_handle,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=False,
        )
        if gzip_process.stdout is None or gzip_process.stderr is None:
            gzip_process.kill()
            raise RuntimeError("gzip pipe was not created")
        psql_process = subprocess.Popen(
            command_parts,
            stdin=gzip_process.stdout,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            text=True,
        )
        gzip_process.stdout.close()
        psql_stdout, psql_stderr = psql_process.communicate()
        gzip_stderr = gzip_process.stderr.read().decode("utf-8", errors="replace")
        gzip_returncode = gzip_process.wait()
    if gzip_returncode != 0:
        raise RuntimeError(gzip_stderr.strip() or "gzip failed while reading backup")
    if psql_process.returncode != 0:
        raise RuntimeError((psql_stderr or psql_stdout or "psql restore failed").strip())


def _restore_database_backup(
    *,
    settings: Settings,
    backup_path: Path,
    clean: bool,
    if_exists: bool,
) -> str:
    if not backup_path.is_file():
        raise typer.BadParameter(f"backup file does not exist: {backup_path}")
    if backup_path.stat().st_size <= 0:
        raise typer.BadParameter(f"backup file is empty: {backup_path}")

    backup_format = _restore_backup_format(backup_path)
    if backup_format == "custom_pg_dump":
        _restore_custom_pg_dump(
            settings=settings,
            backup_path=backup_path,
            clean=clean,
            if_exists=if_exists,
        )
    else:
        _restore_plain_sql_gzip(settings=settings, backup_path=backup_path, clean=clean)
    return backup_format


def _relationship_probe_queries() -> tuple[tuple[str, str], ...]:
    return (
        (
            "tasks_current_work_artifact",
            """
            SELECT COUNT(*)
            FROM tasks t
            LEFT JOIN task_work_artifacts twa ON twa.id = t.current_work_artifact_id
            WHERE t.current_work_artifact_id IS NOT NULL AND twa.id IS NULL
            """,
        ),
        (
            "tasks_current_assignment_decision",
            """
            SELECT COUNT(*)
            FROM tasks t
            LEFT JOIN assignment_decisions ad ON ad.id = t.current_assignment_decision_id
            WHERE t.current_assignment_decision_id IS NOT NULL AND ad.id IS NULL
            """,
        ),
        (
            "task_artifacts_task",
            """
            SELECT COUNT(*)
            FROM task_work_artifacts twa
            LEFT JOIN tasks t ON t.id = twa.task_id
            WHERE t.id IS NULL
            """,
        ),
        (
            "cases_block",
            """
            SELECT COUNT(*)
            FROM cases c
            LEFT JOIN study_blocks b ON b.id = c.block_id
            WHERE c.block_id IS NOT NULL AND b.id IS NULL
            """,
        ),
    )


def _verify_restored_state_payload(
    *,
    settings: Settings,
    require_data: bool,
) -> dict[str, Any]:
    engine = create_engine_for_settings(settings)
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    required_tables = set(StudyAppModel.metadata.tables)
    missing_tables = sorted(required_tables - existing_tables)
    current_heads = database_alembic_heads(engine)
    expected_heads = alembic_script_heads(settings=settings)
    table_counts: dict[str, int | None] = {}
    dangling_references: dict[str, int] = {}
    errors: list[str] = []

    if missing_tables:
        errors.append(f"Missing tables: {', '.join(missing_tables)}")
    if current_heads != expected_heads:
        current = ", ".join(current_heads) if current_heads else "<none>"
        expected = ", ".join(expected_heads) if expected_heads else "<none>"
        errors.append(f"Alembic head mismatch: current={current}; expected={expected}")

    with engine.connect() as connection:
        for table_name in _RESTORE_SENTINEL_TABLES:
            if table_name not in existing_tables:
                table_counts[table_name] = None
                continue
            count = connection.execute(text(f"SELECT COUNT(*) FROM {table_name}")).scalar_one()
            table_counts[table_name] = int(count)

        if require_data and not any((count or 0) > 0 for count in table_counts.values()):
            errors.append("No rows found in sentinel tables.")

        if not missing_tables:
            for probe_name, probe_sql in _relationship_probe_queries():
                count = connection.execute(text(probe_sql)).scalar_one()
                dangling_references[probe_name] = int(count)
            bad_probes = {
                probe_name: count for probe_name, count in dangling_references.items() if count > 0
            }
            if bad_probes:
                details = ", ".join(
                    f"{probe_name}={count}" for probe_name, count in sorted(bad_probes.items())
                )
                errors.append(f"Dangling relationship probes failed: {details}")

    return {
        "ok": not errors,
        "database": describe_database(settings),
        "alembic": {
            "current_heads": current_heads,
            "expected_heads": expected_heads,
        },
        "missing_tables": missing_tables,
        "table_counts": table_counts,
        "dangling_references": dangling_references,
        "errors": errors,
    }


def _verify_restored_state(
    *,
    settings: Settings,
    require_data: bool,
) -> dict[str, Any]:
    payload = _verify_restored_state_payload(settings=settings, require_data=require_data)
    if not payload["ok"]:
        raise RuntimeError("; ".join(payload["errors"]))
    return payload


def _reset_dev_database(
    *,
    settings: Settings,
    keep_users: bool = False,
    keep_blocks: bool = False,
) -> None:
    if settings.environment not in {"development", "test"}:
        raise typer.BadParameter("reset-dev is only allowed in development or test environments")
    reset_database(settings=settings, keep_users=keep_users, keep_blocks=keep_blocks)


def _seed_dev_data(*, settings: Settings, scenario: str) -> None:
    _validate_seed_scenario(scenario)
    seed_demo_data(settings=settings, scenario=scenario)
    typer.echo(f"Seeded {scenario} demo data.")
    typer.echo("Demo logins:")
    for username, password in get_demo_login_credentials():
        typer.echo(f"- {username} / {password}")


def _configured_user_seed_intake_default(*, settings: Settings) -> bool:
    session_factory = create_session_factory(create_engine_for_settings(settings))
    with session_factory() as session:
        if settings.environment not in {"development", "test"}:
            runtime = effective_runtime_settings(load_runtime_settings(session), settings=settings)
            return runtime.future_auto_created_blocks_intake_enabled
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.future_auto_created_blocks_intake_enabled = True
        session.add(runtime)
        session.commit()
        return runtime.future_auto_created_blocks_intake_enabled


def _reconcile_subset_decisions(
    *,
    settings: Settings,
    create_missing_decisions_from_case_cache: bool,
) -> None:
    _log_database_target(component="reconcile-subset-decisions", settings=settings)
    wait_for_database_ready(settings=settings)
    session_factory = create_session_factory(
        create_engine_for_settings(settings),
        settings=settings,
    )
    with session_factory() as session:
        result = reconcile_all_case_subset_decisions(
            session,
            updated_at=study_now(session, settings=settings),
            create_missing_decisions_from_case_cache=create_missing_decisions_from_case_cache,
        )
        session.commit()
    typer.echo(
        "Subset decision reconciliation complete: "
        f"existing_decisions={result.existing_decisions}, "
        f"already_consistent_cases={result.already_consistent_cases}, "
        f"repaired_cases={result.repaired_cases}, "
        f"created_decisions={result.created_decisions}, "
        f"skipped_missing_cache_cases={result.skipped_missing_cache_cases}."
    )


def _repair_active_assignments(*, settings: Settings) -> None:
    _log_database_target(component="repair-active-assignments", settings=settings)
    wait_for_database_ready(settings=settings)
    session_factory = create_session_factory(
        create_engine_for_settings(settings),
        settings=settings,
    )
    with session_factory() as session:
        result = repair_duplicate_active_assignment_decisions(
            session,
            repaired_at=study_now(session, settings=settings),
        )
        session.commit()
    typer.echo(
        "Active assignment repair complete: "
        f"duplicate_groups={result.duplicate_groups}, "
        f"repaired_assignments={result.repaired_assignments}."
    )


def _role_from_cli(value: str | None) -> StudyRole:
    if value is None:
        raise typer.BadParameter("--role is required when --task-id is not provided")
    try:
        role = StudyRole(value.upper())
    except ValueError as exc:
        raise typer.BadParameter("role must be one of B, C, or D", param_hint="--role") from exc
    if role not in SECONDARY_ROLES:
        raise typer.BadParameter("role must be one of B, C, or D", param_hint="--role")
    return role


def _secondary_slot_key_from_cli(
    session,
    *,
    case_id: UUID | None,
    role: str | None,
    task_id: UUID | None,
) -> SecondaryRoleSlotKey:
    if task_id is not None:
        if case_id is not None or role is not None:
            raise typer.BadParameter("--task-id cannot be combined with --case-id or --role")
        task = session.get(Task, task_id)
        if task is None:
            raise typer.BadParameter(f"task not found: {task_id}", param_hint="--task-id")
        task_role = StudyRole(str(task.role))
        if task_role not in SECONDARY_ROLES:
            raise typer.BadParameter("task must belong to secondary role B, C, or D")
        return SecondaryRoleSlotKey(case_id=task.case_id, role=task_role)

    if case_id is None:
        raise typer.BadParameter("--case-id is required when --task-id is not provided")
    return SecondaryRoleSlotKey(case_id=case_id, role=_role_from_cli(role))


def _actor_from_cli(
    session,
    *,
    actor_user_id: UUID | None,
    actor_username: str | None,
) -> User | None:
    if actor_user_id is not None and actor_username is not None:
        raise typer.BadParameter("--actor-user-id cannot be combined with --actor-username")
    if actor_user_id is not None:
        actor = session.get(User, actor_user_id)
        if actor is None:
            raise typer.BadParameter(f"actor user not found: {actor_user_id}")
        return actor
    if actor_username is not None:
        actor = session.exec(select(User).where(User.username == actor_username.lower())).first()
        if actor is None:
            raise typer.BadParameter(f"actor user not found: {actor_username}")
        return actor
    return None


def _json_safe(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, tuple | list | set | frozenset):
        return [_json_safe(item) for item in value]
    return value


def _timing_repair_change_payload(change: TimingRepairChange) -> dict[str, Any]:
    return {
        "artifact_id": str(change.artifact_id),
        "task_id": str(change.task_id),
        "before": change.before,
        "after": change.after,
    }


def _timing_repair_payload(
    result: TimingRepairResult,
    *,
    mode: str,
) -> dict[str, Any]:
    return {
        "mode": mode,
        "scanned_count": result.scanned_count,
        "changed_count": result.changed_count,
        "changes": [_timing_repair_change_payload(change) for change in result.changes],
    }


def _legacy_timing_acceptance_candidate_payload(
    candidate: LegacyTimingAcceptanceCandidate,
) -> dict[str, Any]:
    return {
        "artifact_id": str(candidate.artifact_id),
        "task_id": str(candidate.task_id),
        "role": candidate.role,
        "status": candidate.status,
        "task_step": candidate.task_step,
        "eligible": candidate.eligible,
        "reason": candidate.reason,
    }


def _legacy_timing_acceptance_payload(
    result: LegacyTimingAcceptanceResult,
) -> dict[str, Any]:
    return {
        "mode": result.mode,
        "scanned_count": result.scanned_count,
        "eligible_count": result.eligible_count,
        "accepted_count": result.accepted_count,
        "by_role": result.by_role,
        "by_status": result.by_status,
        "by_reason": result.by_reason,
        "examples": [
            _legacy_timing_acceptance_candidate_payload(candidate) for candidate in result.examples
        ],
    }


def _accept_legacy_timing_evidence(
    *,
    settings: Settings,
    artifact_ids: list[UUID] | None,
    apply_acceptance: bool,
    reason: str | None,
    acceptance_source: str,
    actor_user_id: UUID | None,
    actor_username: str | None,
) -> None:
    _log_database_target(component="accept-legacy-timing-evidence", settings=settings)
    wait_for_database_ready(settings=settings)
    session_factory = create_session_factory(
        create_engine_for_settings(settings),
        settings=settings,
    )
    with session_factory() as session:
        actor = _actor_from_cli(
            session,
            actor_user_id=actor_user_id,
            actor_username=actor_username,
        )
        if acceptance_source not in LEGACY_TIMING_ACCEPTANCE_SOURCES:
            raise typer.BadParameter(
                "acceptance source must be one of: "
                + ", ".join(sorted(LEGACY_TIMING_ACCEPTANCE_SOURCES)),
                param_hint="--acceptance-source",
            )
        result = accept_legacy_timing_evidence_service(
            session,
            apply=apply_acceptance,
            artifact_ids=artifact_ids,
            accepted_by=actor,
            acceptance_source=acceptance_source,
            acceptance_reason=reason or DEFAULT_LEGACY_TIMING_ACCEPTANCE_REASON,
        )
        if apply_acceptance:
            session.commit()
        else:
            session.rollback()
    _echo_json(_legacy_timing_acceptance_payload(result))


def _repair_task_timing(
    *,
    settings: Settings,
    artifact_ids: list[UUID] | None,
    apply_repairs: bool,
) -> None:
    _log_database_target(component="repair-task-timing", settings=settings)
    wait_for_database_ready(settings=settings)
    session_factory = create_session_factory(
        create_engine_for_settings(settings),
        settings=settings,
    )
    with session_factory() as session:
        result = repair_task_artifact_timing(
            session,
            artifact_ids=artifact_ids,
            dry_run=not apply_repairs,
        )
        if apply_repairs:
            session.commit()
        else:
            session.rollback()
    _echo_json(_timing_repair_payload(result, mode="apply" if apply_repairs else "dry_run"))


def _audit_timing_recovery(
    *,
    include_examples: bool,
    settings: Settings,
    sample_limit: int,
) -> dict[str, Any]:
    session_factory = create_session_factory(
        create_engine_for_settings(settings),
        settings=settings,
    )
    with session_factory() as session:
        payload = build_timing_recovery_audit(
            session,
            settings=settings,
            include_examples=include_examples,
            sample_limit=sample_limit,
        )
        session.rollback()
    return payload


def _source_final_backfill_audit(
    *,
    settings: Settings,
    apply_backfill: bool,
) -> dict[str, Any]:
    _log_database_target(component="source-final-backfill-audit", settings=settings)
    wait_for_database_ready(settings=settings)
    session_factory = create_session_factory(
        create_engine_for_settings(settings),
        settings=settings,
    )
    with session_factory() as session:
        result = build_source_final_backfill_audit(
            session,
            apply=apply_backfill,
        )
        if apply_backfill:
            session.commit()
        else:
            session.rollback()
    return source_final_backfill_audit_payload(result)


def _echo_timing_recovery_audit(payload: Mapping[str, Any]) -> None:
    typer.echo(f"audit-timing-recovery using {payload['database']}")
    typer.echo(f"Audit status: {'ok' if payload['ok'] else 'findings require review'}")
    typer.echo(
        "Example rows: "
        + (
            "included; treat output as restricted operational data"
            if payload.get("examples_included")
            else "omitted unless --include-examples is supplied"
        )
    )
    analysis = payload["analysis_readiness"]
    typer.echo(
        "Analysis timing evidence: "
        f"ready={analysis['analysis_ready_count']} "
        f"not_ready={analysis['analysis_not_ready_count']} "
        f"evaluated={analysis['evaluated_artifact_count']}"
    )
    artifact_shape = payload["data_shape"]["task_work_artifacts"]
    typer.echo(
        "Legacy timing contracts: "
        f"proven={artifact_shape['legacy_contract_proven_count']} "
        f"unproven={artifact_shape['legacy_contract_unproven_count']} "
        f"accepted={artifact_shape.get('accepted_legacy_contract_count', 0)} "
        f"candidates={artifact_shape.get('legacy_acceptance_candidate_count', 0)}"
    )
    terminal_shape = payload["data_shape"]["terminal_workflow_commands"]
    typer.echo(
        "Terminal command recovery: "
        f"unfinished={terminal_shape['unfinished_count']} "
        f"stale_received={terminal_shape['stale_received_count']} "
        f"stale_running={terminal_shape['stale_running_count']} "
        f"degraded_timing_requests={terminal_shape['degraded_timing_request_count']}"
    )
    findings = payload["findings"]
    if not findings:
        typer.echo("Findings: none")
        return
    typer.echo("Findings:")
    for finding in findings:
        typer.echo(
            f"- [{finding['severity']}] {finding['code']}: "
            f"{finding['count']} - {finding['message']}"
        )


def _slot_repair_plan_payload(plan: SlotRepairPlan, *, mode: str) -> dict[str, Any]:
    return {
        "mode": mode,
        "key": {
            "case_id": str(plan.key.case_id),
            "role": str(plan.key.role),
        },
        "safe_to_apply_automatically": plan.safe_to_apply_automatically,
        "requires_confirmation": plan.requires_confirmation,
        "finding_count": len(plan.findings),
        "findings": [_slot_repair_finding_payload(finding) for finding in plan.findings],
        "action_count": len(plan.actions),
        "actions": [_slot_repair_action_payload(action) for action in plan.actions],
    }


def _slot_repair_finding_payload(finding: Any) -> dict[str, Any]:
    context = dict(getattr(finding, "context", {}) or {})
    return {
        "code": str(getattr(finding, "code", "")),
        "category": str(getattr(finding, "category", "")),
        "severity": str(getattr(finding, "severity", "")),
        "owner": str(getattr(finding, "owner", "")),
        "repairability": str(getattr(finding, "repairability", "")),
        "source_issue": _json_safe(context.get("source_issue")),
        "entity_ids": _json_safe(dict(getattr(finding, "entity_ids", {}) or {})),
        "context": _json_safe(context),
    }


def _slot_repair_action_payload(action: Any) -> dict[str, Any]:
    target_names = (
        "task_id",
        "target_assignment_id",
        "target_artifact_id",
        "artifact_id",
        "keep_assignment_id",
        "supersede_assignment_ids",
    )
    return {
        "kind": str(getattr(action, "kind", "")),
        "safety": str(getattr(action, "safety", "")),
        "reason": str(getattr(action, "reason", "")),
        "details": str(getattr(action, "details", "")),
        "entity_ids": _json_safe(dict(getattr(action, "entity_ids", {}) or {})),
        "context": _json_safe(dict(getattr(action, "context", {}) or {})),
        "targets": _json_safe(
            {
                name: getattr(action, name)
                for name in target_names
                if getattr(action, name, None) not in (None, ())
            }
        ),
    }


def _slot_repair_summary_payload(summary: AppliedSlotRepairSummary) -> dict[str, Any]:
    return {
        "task_id": str(summary.task_id),
        "applied_action_count": summary.applied_action_count,
        "applied_action_kinds": list(summary.applied_action_kinds),
        "superseded_assignment_ids": [str(value) for value in summary.superseded_assignment_ids],
        "refreshed_keys": [
            {"case_id": str(key.case_id), "role": str(key.role)} for key in summary.refreshed_keys
        ],
    }


def _echo_json(payload: Mapping[str, Any]) -> None:
    typer.echo(json.dumps(payload, indent=2, sort_keys=True))


def _repair_secondary_slot(
    *,
    settings: Settings,
    case_id: UUID | None,
    role: str | None,
    task_id: UUID | None,
    apply_repairs: bool,
    actor_user_id: UUID | None,
    actor_username: str | None,
    reason: str | None,
) -> None:
    _log_database_target(component="repair-secondary-slot", settings=settings)
    wait_for_database_ready(settings=settings)
    session_factory = create_session_factory(
        create_engine_for_settings(settings),
        settings=settings,
    )
    with session_factory() as session:
        key = _secondary_slot_key_from_cli(session, case_id=case_id, role=role, task_id=task_id)
        actor = _actor_from_cli(
            session,
            actor_user_id=actor_user_id,
            actor_username=actor_username,
        )
        plan = build_slot_repair_plan(session, key)
        payload = _slot_repair_plan_payload(plan, mode="apply" if apply_repairs else "dry_run")
        if reason:
            payload["reason"] = reason

        if not apply_repairs:
            session.rollback()
            _echo_json(payload)
            return

        try:
            summary = apply_safe_slot_repairs_for_key(
                session,
                key,
                actor=actor,
                reason=reason,
            )
        except DomainConflictError as exc:
            session.rollback()
            payload["error"] = str(exc)
            _echo_json(payload)
            raise typer.Exit(code=1) from exc

        session.commit()
        payload["applied"] = _slot_repair_summary_payload(summary)
        _echo_json(payload)


def _tmp_artifact_root(source_root: Path) -> Path:
    return source_root.parent / "tmp" / source_root.name


def _prune_empty_dirs(*, start: Path, stop: Path) -> None:
    current = start
    while current != stop and current != current.parent:
        try:
            current.rmdir()
        except OSError:
            return
        current = current.parent


def _move_smoke_artifact_to_tmp(*, artifact_path: Path, roots: tuple[Path, ...]) -> Path:
    source = artifact_path
    resolved_roots = tuple(root.resolve() for root in roots)
    resolved_source = source.resolve()
    for root in resolved_roots:
        try:
            relative_path = resolved_source.relative_to(root)
        except ValueError:
            continue

        destination = _tmp_artifact_root(root) / relative_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            raise RuntimeError(f"smoke artifact destination already exists: {destination}")
        shutil.move(str(source), str(destination))
        _prune_empty_dirs(start=source.parent, stop=root)
        return destination

    roots_text = ", ".join(str(root) for root in roots)
    raise RuntimeError(
        f"smoke artifact path is outside configured artifact roots: {source}; roots={roots_text}"
    )


def _move_successful_smoke_artifacts_to_tmp(
    *,
    session,
    runs,
    roots: tuple[Path, ...],
) -> list[Path]:
    moved_paths: list[Path] = []
    moved_by_source: dict[Path, Path] = {}
    for run in runs:
        if run.status != ExportRunStatus.CREATED or not run.artifact_path:
            continue
        source_path = Path(run.artifact_path).resolve()
        if source_path in moved_by_source:
            run.artifact_path = str(moved_by_source[source_path])
            session.add(run)
            continue
        moved_path = _move_smoke_artifact_to_tmp(
            artifact_path=Path(run.artifact_path),
            roots=roots,
        )
        moved_by_source[source_path] = moved_path
        run.artifact_path = str(moved_path)
        session.add(run)
        moved_paths.append(moved_path)
    return moved_paths


def _smoke_pg_dump_backup(*, settings: Settings) -> None:
    _log_database_target(component="smoke-pg-dump", settings=settings)
    wait_for_database_ready(settings=settings)
    session_factory = create_session_factory(
        create_engine_for_settings(settings),
        settings=settings,
    )
    with session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        started_at = utcnow()
        job = BackgroundJob(
            job_type=f"deploy_pg_dump_smoke:{uuid4().hex[:12]}",
            status=JobStatus.RUNNING,
            source="deploy-smoke",
            payload_json={"source": "deploy-smoke"},
            scheduled_at=started_at,
            started_at=started_at,
        )
        session.add(job)
        session.commit()
        session.refresh(job)

        try:
            runs = export_pg_dump_backup(
                session,
                settings=settings,
                runtime=runtime,
                background_job_id=job.id,
            )
        except Exception as exc:
            job.finished_at = utcnow()
            job.status = JobStatus.FAILED
            job.error_text = str(exc) or "pg_dump smoke backup failed."
            session.add(job)
            session.commit()
            raise RuntimeError(job.error_text) from exc
        job.finished_at = utcnow()
        failed_runs = [run for run in runs if run.status == ExportRunStatus.FAILED]
        run = runs[0] if runs else None
        if failed_runs or run is None or run.status != ExportRunStatus.CREATED:
            job.status = JobStatus.FAILED
            job.error_text = (
                "; ".join(
                    f"{failed_run.export_type}: {failed_run.error_text or 'failed'}"
                    for failed_run in failed_runs
                )
                or (run.error_text if run is not None else None)
                or "pg_dump smoke backup failed."
            )
            session.add(job)
            session.commit()
            raise RuntimeError(job.error_text)
        if not run.artifact_path:
            job.status = JobStatus.FAILED
            job.error_text = "pg_dump smoke backup did not record an artifact path."
            session.add(job)
            session.commit()
            raise RuntimeError(job.error_text)
        artifact_path = Path(run.artifact_path)
        if not artifact_path.is_file() or artifact_path.stat().st_size <= 0:
            job.status = JobStatus.FAILED
            job.error_text = f"pg_dump smoke artifact is missing or empty: {artifact_path}"
            session.add(job)
            session.commit()
            raise RuntimeError(job.error_text)

        moved_paths = _move_successful_smoke_artifacts_to_tmp(
            session=session,
            runs=runs,
            roots=tuple(
                root
                for root in (
                    Path(runtime.backup_dir) if runtime.backup_dir else settings.backup_dir,
                    Path(runtime.secondary_backup_dir)
                    if runtime.secondary_backup_dir
                    else settings.secondary_backup_dir,
                )
                if root is not None
            ),
        )
        artifact_path = Path(run.artifact_path)
        job.status = JobStatus.SUCCEEDED
        session.add(job)
        session.commit()
        moved_text = ", ".join(str(path) for path in moved_paths)
        typer.echo(
            f"pg_dump smoke backup created {artifact_path} ({run.size_bytes} bytes); "
            f"moved smoke artifacts to {moved_text}."
        )


def _smoke_exports(*, settings: Settings) -> None:
    _log_database_target(component="smoke-exports", settings=settings)
    wait_for_database_ready(settings=settings)
    session_factory = create_session_factory(
        create_engine_for_settings(settings),
        settings=settings,
    )
    with session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        started_at = utcnow()
        job = BackgroundJob(
            job_type=f"deploy_exports_smoke:{uuid4().hex[:12]}",
            status=JobStatus.RUNNING,
            source="deploy-smoke",
            payload_json={"source": "deploy-smoke"},
            scheduled_at=started_at,
            started_at=started_at,
        )
        session.add(job)
        session.commit()
        session.refresh(job)

        try:
            runs = export_configured_archives(
                session,
                settings=settings,
                runtime=runtime,
                background_job_id=job.id,
            )
        except Exception as exc:
            job.finished_at = utcnow()
            job.status = JobStatus.FAILED
            job.error_text = str(exc) or "export smoke test failed."
            session.add(job)
            session.commit()
            raise RuntimeError(job.error_text) from exc

        job.finished_at = utcnow()
        failed_runs = [run for run in runs if run.status == ExportRunStatus.FAILED]
        created_runs = [run for run in runs if run.status == ExportRunStatus.CREATED]
        if failed_runs or not created_runs:
            job.status = JobStatus.FAILED
            job.error_text = (
                "; ".join(
                    f"{failed_run.export_type}: {failed_run.error_text or 'failed'}"
                    for failed_run in failed_runs
                )
                or "export smoke test did not create any artifacts."
            )
            session.add(job)
            session.commit()
            raise RuntimeError(job.error_text)

        for run in created_runs:
            if not run.artifact_path:
                job.status = JobStatus.FAILED
                job.error_text = f"{run.export_type} smoke export did not record an artifact path."
                session.add(job)
                session.commit()
                raise RuntimeError(job.error_text)
            artifact_path = Path(run.artifact_path)
            if not artifact_path.is_file() or artifact_path.stat().st_size <= 0:
                job.status = JobStatus.FAILED
                job.error_text = (
                    f"{run.export_type} smoke artifact is missing or empty: {artifact_path}"
                )
                session.add(job)
                session.commit()
                raise RuntimeError(job.error_text)

        moved_paths = _move_successful_smoke_artifacts_to_tmp(
            session=session,
            runs=runs,
            roots=tuple(
                root
                for root in (
                    Path(runtime.primary_export_dir)
                    if runtime.primary_export_dir
                    else settings.exports_dir,
                    Path(runtime.secondary_export_dir)
                    if runtime.secondary_export_dir
                    else settings.secondary_export_dir,
                )
                if root is not None
            ),
        )
        job.status = JobStatus.SUCCEEDED
        session.add(job)
        session.commit()
        typer.echo(
            f"export smoke test created {len(created_runs)} artifacts; "
            f"moved smoke artifacts to {', '.join(str(path) for path in moved_paths)}."
        )


def _stable_openapi_settings(*, environment: str, database_url: str | None) -> Settings:
    return build_settings(
        load_env_file=False,
        load_env_vars=False,
        prepare_runtime=False,
        database_url=database_url or _STABLE_OPENAPI_DATABASE_URL,
        environment=environment,
        debug=environment == "development",
        password_salt="schema-generation",
        public_app_base_url="https://study.example.org",
        allowed_origins=("https://study.example.org",),
        smtp_host="smtp.example.test",
    )


def _serve_api(*, settings: Settings, host: str, port: int, with_worker: bool) -> None:
    _log_database_target(component="run-api", settings=settings)
    try:
        wait_for_database_ready(settings=settings)
    except RuntimeError as exc:
        typer.echo(f"run-api could not start because the database is not ready: {exc}")
        raise typer.Exit(code=1) from exc
    supervisor = start_worker_process_supervisor(settings=settings) if with_worker else None
    try:
        if settings.api_workers <= 1:
            uvicorn.run(create_app(settings=settings), host=host, port=port)
            return
        uvicorn.run(
            "study_app.app:create_app",
            host=host,
            port=port,
            factory=True,
            workers=settings.api_workers,
        )
    finally:
        if supervisor is not None:
            supervisor.stop()


@app.command("migrate")
def migrate(
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Apply Alembic migrations."""

    settings = _settings_for(database_url)
    _log_database_target(component="migrate", settings=settings)
    _run_migrations(settings=settings)
    typer.echo("Migrations applied.")


@app.command("seed-dev")
def seed_dev(
    scenario: str = typer.Option("dev", help="Seed scenario: dev, e2e, or study_sim"),
    yes: bool = typer.Option(
        False,
        "--yes",
        help="Confirm production demo-data seeding when STUDY_APP_ENVIRONMENT=production.",
    ),
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Seed deterministic demo data."""

    settings = _settings_for(database_url)
    _require_seed_confirmation_for_production(
        settings,
        yes=yes,
        action="seed-dev",
    )
    _seed_dev_data(settings=settings, scenario=scenario)


@app.command("reconcile-subset-decisions")
def reconcile_subset_decisions(
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
    create_missing_decisions_from_case_cache: bool = typer.Option(
        True,
        "--create-missing-decisions/--cache-only",
        help=(
            "Create SubsetDecision rows for legacy cases that have subset cache fields "
            "but no canonical decision."
        ),
    ),
) -> None:
    """Reconcile denormalized case subset fields with canonical subset decisions."""

    settings = _settings_for(database_url)
    _reconcile_subset_decisions(
        settings=settings,
        create_missing_decisions_from_case_cache=create_missing_decisions_from_case_cache,
    )


@app.command("repair-active-assignments")
def repair_active_assignments(
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Repair duplicate active assignment decisions before enforcing uniqueness."""

    settings = _settings_for(database_url)
    _repair_active_assignments(settings=settings)


@app.command("repair-task-timing")
def repair_task_timing(
    artifact_ids: list[UUID] | None = typer.Option(
        None,
        "--artifact-id",
        help="Task work artifact UUID to inspect or repair. Repeat to target multiple artifacts.",
    ),
    apply_repairs: bool = typer.Option(
        False,
        "--apply",
        help="Persist canonical timing counters. Without this flag, the command is a dry run.",
    ),
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Dry-run or apply canonical TaskEvent timing counter repairs."""

    settings = _settings_for(database_url)
    _repair_task_timing(
        settings=settings,
        artifact_ids=artifact_ids,
        apply_repairs=apply_repairs,
    )


@app.command("accept-legacy-timing-evidence")
def accept_legacy_timing_evidence(
    artifact_ids: list[UUID] | None = typer.Option(
        None,
        "--artifact-id",
        help="Task work artifact UUID to inspect or accept. Repeat to target multiple artifacts.",
    ),
    apply_acceptance: bool = typer.Option(
        False,
        "--apply",
        help=(
            "Persist accepted legacy timing metadata. Without this flag, the command is a dry run."
        ),
    ),
    reason: str | None = typer.Option(
        None,
        "--reason",
        help=(
            "Optional acceptance reason. Defaults to the compatibility policy reason when omitted."
        ),
    ),
    acceptance_source: str = typer.Option(
        DEFAULT_LEGACY_TIMING_ACCEPTANCE_SOURCE,
        "--acceptance-source",
        hidden=True,
        help="Acceptance source label: migration, deploy_default, or admin_cli.",
    ),
    actor_user_id: UUID | None = typer.Option(
        default=None,
        help="Optional admin actor user UUID to record on accepted rows.",
    ),
    actor_username: str | None = typer.Option(
        default=None,
        help="Optional admin actor username to record on accepted rows.",
    ),
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Dry-run or apply accepted legacy server-start timing classification."""

    settings = _settings_for(database_url)
    _accept_legacy_timing_evidence(
        settings=settings,
        artifact_ids=artifact_ids,
        apply_acceptance=apply_acceptance,
        reason=reason,
        acceptance_source=acceptance_source,
        actor_user_id=actor_user_id,
        actor_username=actor_username,
    )


@app.command("audit-timing-recovery")
def audit_timing_recovery(
    include_examples: bool = typer.Option(
        False,
        "--include-examples",
        help=(
            "Include sampled row identifiers in the output. Treat example output as "
            "restricted operational data."
        ),
    ),
    sample_limit: int = typer.Option(
        20,
        "--sample-limit",
        min=0,
        max=100,
        help="Maximum example rows to include for each audited problem shape.",
    ),
    as_json: bool = typer.Option(
        False,
        "--json",
        help="Emit machine-readable JSON.",
    ),
    fail_on_findings: bool = typer.Option(
        False,
        "--fail-on-findings",
        help="Exit non-zero when blocking findings are present.",
    ),
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Audit timing evidence and terminal command recovery data without mutating rows."""

    settings = _settings_for(database_url)
    payload = _audit_timing_recovery(
        include_examples=include_examples,
        settings=settings,
        sample_limit=sample_limit,
    )
    if as_json:
        _echo_json(payload)
    else:
        _echo_timing_recovery_audit(payload)
    if fail_on_findings and not payload["ok"]:
        raise typer.Exit(code=1)


@app.command("source-final-backfill-audit")
def source_final_backfill_audit(
    apply_backfill: bool = typer.Option(
        False,
        "--apply",
        help=(
            "Persist source_anes_a_final_id for unambiguous B/C/D tasks. Without this flag, "
            "the command is a dry run."
        ),
    ),
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Dry-run or apply Anes-A source-final binding for secondary tasks."""

    settings = _settings_for(database_url)
    payload = _source_final_backfill_audit(
        settings=settings,
        apply_backfill=apply_backfill,
    )
    _echo_json(payload)


@app.command("repair-secondary-slot")
def repair_secondary_slot(
    case_id: UUID | None = typer.Option(
        default=None,
        help="Case UUID for the secondary role slot to inspect or repair.",
    ),
    role: str | None = typer.Option(
        default=None,
        help="Secondary study role for --case-id: B, C, or D.",
    ),
    task_id: UUID | None = typer.Option(
        default=None,
        help="Task UUID for the secondary role slot to inspect or repair.",
    ),
    apply_repairs: bool = typer.Option(
        False,
        "--apply",
        help="Apply safe automatic repairs. Without this flag, the command is a dry run.",
    ),
    actor_user_id: UUID | None = typer.Option(
        default=None,
        help="Admin actor user UUID to include in repair audit events.",
    ),
    actor_username: str | None = typer.Option(
        default=None,
        help="Admin actor username to include in repair audit events.",
    ),
    reason: str | None = typer.Option(
        default=None,
        help="Maintenance reason to include in repair audit events.",
    ),
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Dry-run or apply safe secondary workflow lifecycle slot repairs."""

    settings = _settings_for(database_url)
    _repair_secondary_slot(
        settings=settings,
        case_id=case_id,
        role=role,
        task_id=task_id,
        apply_repairs=apply_repairs,
        actor_user_id=actor_user_id,
        actor_username=actor_username,
        reason=reason,
    )


@app.command("seed-dev-users")
def seed_dev_users(
    users_file: Path | None = typer.Option(
        default=None,
        help="Optional TOML file of users to create or update.",
    ),
    show_passwords: bool = typer.Option(
        True,
        "--show-passwords/--no-show-passwords",
        help="Print seeded login passwords after updating users.",
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        help="Confirm production user seeding when STUDY_APP_ENVIRONMENT=production.",
    ),
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Create or update canonical demo users without seeding cases."""

    settings = _settings_for(database_url)
    _require_seed_confirmation_for_production(
        settings,
        yes=yes,
        action="seed-dev-users",
    )
    if users_file is None:
        seeded_usernames = seed_demo_users(settings=settings)
        typer.echo(f"Seeded {len(seeded_usernames)} demo users.")
        typer.echo("Demo logins:" if show_passwords else "Demo usernames:")
        credentials = get_demo_login_credentials()
    else:
        try:
            seeded_users = seed_users_from_file(settings=settings, users_file=users_file)
        except (FileNotFoundError, ValueError) as exc:
            raise typer.BadParameter(str(exc), param_hint="--users-file") from exc
        typer.echo(f"Seeded {len(seeded_users)} custom users from {users_file}.")
        typer.echo("Seeded logins:" if show_passwords else "Seeded usernames:")
        credentials = tuple((seed_user.username, seed_user.password) for seed_user in seeded_users)
    for username, password in credentials:
        if show_passwords:
            typer.echo(f"- {username} / {password}")
        else:
            typer.echo(f"- {username}")
    if users_file is None:
        missing_usernames = set(get_demo_usernames()) - set(seeded_usernames)
        if missing_usernames:
            raise RuntimeError(f"Expected demo users were not created: {sorted(missing_usernames)}")
    intake_default_open = _configured_user_seed_intake_default(settings=settings)
    typer.echo(
        f"Future auto-created block intake default: {'open' if intake_default_open else 'paused'}."
    )


@app.command("reset-dev")
def reset_dev(
    yes: bool = typer.Option(False, "--yes", help="Confirm destructive reset"),
    keep_users: bool = typer.Option(False, help="Preserve users, roles, eligibility, and sessions"),
    keep_blocks: bool = typer.Option(False, help="Preserve study blocks"),
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Reset development or test data."""

    if not yes:
        raise typer.BadParameter("reset-dev requires --yes", param_hint="--yes")

    settings = _settings_for(database_url)
    _reset_dev_database(settings=settings, keep_users=keep_users, keep_blocks=keep_blocks)
    if not keep_users and not keep_blocks:
        _run_migrations(settings=settings)
    typer.echo("Development database reset complete.")


@app.command("restore-dev")
def restore_dev(
    backup_path: Path = typer.Argument(..., help="Path to a .pgdump/.dump/.backup or .sql.gz file"),
    yes: bool = typer.Option(False, "--yes", help="Confirm destructive restore"),
    clean: bool = typer.Option(
        True,
        "--clean/--no-clean",
        help="Clean existing database objects before restoring.",
    ),
    if_exists: bool = typer.Option(
        True,
        "--if-exists/--strict-drop",
        help="Use pg_restore --if-exists when cleaning custom-format dumps.",
    ),
    migrate_after: bool = typer.Option(
        False,
        "--migrate-after",
        help="Run Alembic migrations after restoring the backup.",
    ),
    verify: bool = typer.Option(
        True,
        "--verify/--no-verify",
        help="Run restored-state verification after the restore.",
    ),
    require_data: bool = typer.Option(
        False,
        "--require-data/--schema-only-ok",
        help="Fail verification if sentinel tables are all empty.",
    ),
    allow_nonlocal_target: bool = typer.Option(
        False,
        "--allow-nonlocal-target",
        help="Allow restoring to a non-local PostgreSQL host.",
    ),
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Restore a PostgreSQL backup into a development or test database."""

    if not yes:
        raise typer.BadParameter("restore-dev requires --yes", param_hint="--yes")

    settings = _settings_for(database_url)
    _ensure_restore_allowed(settings, allow_nonlocal_target=allow_nonlocal_target)
    resolved_backup_path = backup_path.expanduser().resolve()
    _log_database_target(component="restore-dev", settings=settings)
    typer.echo(f"Restoring backup: {resolved_backup_path}")
    backup_format = _restore_database_backup(
        settings=settings,
        backup_path=resolved_backup_path,
        clean=clean,
        if_exists=if_exists,
    )
    typer.echo(f"Restore completed from {backup_format}.")

    if migrate_after:
        _run_migrations(settings=settings)
        typer.echo("Migrations applied after restore.")

    if verify:
        _verify_restored_state(settings=settings, require_data=require_data)
        typer.echo("Restored-state verification passed.")


@app.command("verify-restored-state")
def verify_restored_state(
    require_data: bool = typer.Option(
        False,
        "--require-data/--schema-only-ok",
        help="Fail if sentinel tables are all empty.",
    ),
    as_json: bool = typer.Option(
        False,
        "--json",
        help="Emit machine-readable JSON.",
    ),
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Check that a restored database is structurally usable by the app."""

    settings = _settings_for(database_url)
    payload = _verify_restored_state_payload(settings=settings, require_data=require_data)
    if as_json:
        _echo_json(payload)
    else:
        typer.echo(f"verify-restored-state using {payload['database']}")
        typer.echo(f"Alembic current heads: {', '.join(payload['alembic']['current_heads'])}")
        typer.echo(f"Alembic expected heads: {', '.join(payload['alembic']['expected_heads'])}")
        typer.echo("Sentinel table counts:")
        for table_name, count in payload["table_counts"].items():
            typer.echo(f"- {table_name}: {'missing' if count is None else count}")
        if payload["dangling_references"]:
            typer.echo("Relationship probes:")
            for probe_name, count in payload["dangling_references"].items():
                typer.echo(f"- {probe_name}: {count}")
        if payload["errors"]:
            typer.echo("Errors:")
            for error in payload["errors"]:
                typer.echo(f"- {error}")
        else:
            typer.echo("Restored-state verification passed.")
    if not payload["ok"]:
        raise typer.Exit(code=1)


@app.command("refresh-dev")
def refresh_dev(
    seed: bool = typer.Option(
        False,
        "--seed",
        help="Reset and reseed demo data instead of preserving existing records.",
    ),
    scenario: str = typer.Option(
        "dev",
        help="Seed scenario to use with --seed: dev, e2e, or study_sim.",
    ),
    keep_users: bool = typer.Option(
        False,
        help="When used with --seed, preserve users, roles, eligibility, and sessions.",
    ),
    keep_blocks: bool = typer.Option(
        False,
        help="When used with --seed, preserve study blocks.",
    ),
    run_api_after_refresh: bool = typer.Option(
        False,
        "--run-api/--no-run-api",
        help="Start the API after refreshing development state.",
    ),
    host: str = typer.Option("127.0.0.1"),
    port: int = typer.Option(8740),
    with_worker: bool = typer.Option(
        True,
        "--with-worker/--api-only",
        help="Start the background worker loop when --run-api is set.",
    ),
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Refresh local development state with optional reseeding and API startup."""

    settings = _settings_for(database_url)
    _log_database_target(component="refresh-dev", settings=settings)
    if not seed and (keep_users or keep_blocks):
        raise typer.BadParameter("--keep-users and --keep-blocks require --seed")

    if seed:
        if keep_users or keep_blocks:
            _run_migrations(settings=settings)
            _reset_dev_database(settings=settings, keep_users=keep_users, keep_blocks=keep_blocks)
        else:
            _reset_dev_database(settings=settings)
            _run_migrations(settings=settings)
        _seed_dev_data(settings=settings, scenario=scenario)
        typer.echo("Development database refreshed with demo data.")
    else:
        _run_migrations(settings=settings)
        typer.echo("Development database refreshed while preserving existing data.")

    if run_api_after_refresh:
        _serve_api(settings=settings, host=host, port=port, with_worker=with_worker)


@app.command("create-admin")
def create_admin(
    username: str = typer.Option(..., prompt=True),
    email: str = typer.Option(..., prompt=True),
    display_name: str = typer.Option(..., prompt=True),
    password: str = typer.Option(..., prompt=True, hide_input=True, confirmation_prompt=True),
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Create or update a local admin account."""

    settings = _settings_for(database_url)
    user = create_or_update_admin_user(
        settings=settings,
        username=username,
        email=email,
        display_name=display_name,
        password=password,
    )
    typer.echo(f"Admin account ready for {user.username}.")


@app.command("run-api")
def run_api(
    host: str = typer.Option("127.0.0.1"),
    port: int = typer.Option(8740),
    with_worker: bool = typer.Option(
        True,
        "--with-worker/--api-only",
        help="Start the background worker loop inside the API process.",
    ),
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Run the FastAPI app."""

    settings = _settings_for(database_url)
    _serve_api(settings=settings, host=host, port=port, with_worker=with_worker)


@app.command("run-worker")
def run_worker(
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Run the background worker."""

    settings = _settings_for(database_url)
    _log_database_target(component="run-worker", settings=settings)
    run_forever(settings=settings)


@app.command("smoke-pg-dump")
def smoke_pg_dump(
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Create and verify one pg_dump backup artifact."""

    settings = _settings_for(database_url)
    try:
        _smoke_pg_dump_backup(settings=settings)
    except RuntimeError as exc:
        typer.echo(f"smoke-pg-dump failed: {exc}")
        raise typer.Exit(code=1) from exc


@app.command("smoke-exports")
def smoke_exports(
    database_url: str | None = typer.Option(default=None, help="Override database URL"),
) -> None:
    """Create and verify export artifacts, then move them under tmp/exports."""

    settings = _settings_for(database_url)
    try:
        _smoke_exports(settings=settings)
    except RuntimeError as exc:
        typer.echo(f"smoke-exports failed: {exc}")
        raise typer.Exit(code=1) from exc


@app.command("dump-openapi")
def dump_openapi(
    output: Annotated[Path, typer.Option(help="Where to write the OpenAPI JSON document")],
    environment: Annotated[
        str,
        typer.Option(help="Settings environment to use while generating the schema."),
    ] = "test",
    database_url: Annotated[str | None, typer.Option(help="Override database URL")] = None,
    stable: Annotated[
        bool,
        typer.Option(
            "--stable",
            help=(
                "Generate a deterministic contract schema without loading .env, process "
                "STUDY_APP_* variables, or preparing runtime directories."
            ),
        ),
    ] = False,
    include_dev_routes: Annotated[
        bool,
        typer.Option(
            "--include-dev-routes",
            help="Include /api/dev helper routes when --stable is used.",
        ),
    ] = False,
) -> None:
    """Write the app OpenAPI schema without starting the server."""

    if stable:
        settings = _stable_openapi_settings(environment=environment, database_url=database_url)
        schema_app = create_app(
            settings=settings,
            include_dev_routes=include_dev_routes,
            prepare_runtime=False,
        )
    else:
        settings = build_settings(
            load_env_file=True,
            database_url=database_url or get_settings().database_url,
            environment=environment,
            debug=environment == "development",
        )
        schema_app = create_app(settings=settings)
    schema = schema_app.openapi()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(f"{json.dumps(schema, indent=2, sort_keys=True)}\n", encoding="utf-8")
    typer.echo(f"Wrote OpenAPI schema to {output}")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app()
