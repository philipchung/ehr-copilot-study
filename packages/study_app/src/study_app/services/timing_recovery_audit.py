"""Read-only timing and workflow command recovery audit helpers."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlmodel import Session, select
from study_app.config import Settings
from study_app.db import describe_database
from study_app.migrations import alembic_script_heads, database_alembic_heads
from study_app.models import (
    Task,
    TaskTimingEvidenceContract,
    TaskWorkArtifact,
    User,
    utcnow,
)
from study_app.services.task_timing_evidence import (
    ArtifactTimingEvidenceStatusCode,
    analysis_timing_command_for_task,
    task_work_artifact_timing_evidence_status,
)
from study_app.services.task_work_artifact_read_policy import (
    TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUSES,
)
from study_app.sqltypes import sql_attr

_TERMINAL_COMMAND_STALE_AFTER = timedelta(minutes=10)
_SOURCE_PRECONDITIONS_KEY = "_server_source_preconditions"


def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, tuple | list | set | frozenset):
        return [_json_safe(item) for item in value]
    if hasattr(value, "value"):
        return value.value
    return str(value) if value.__class__.__module__ == "uuid" else value


def _enum_value(value: Any) -> str:
    return str(value.value if hasattr(value, "value") else value)


def _count_sql(session: Session, sql: str, params: Mapping[str, Any] | None = None) -> int:
    value = session.connection().execute(text(sql), params or {}).scalar_one()
    return int(value or 0)


def _group_counts_sql(session: Session, sql: str) -> dict[str, int]:
    rows = session.connection().execute(text(sql)).mappings().all()
    counts: dict[str, int] = {}
    for row in rows:
        raw_key = row.get("key")
        key = "<null>" if raw_key is None else str(raw_key)
        counts[key] = int(row.get("count") or 0)
    return counts


def _mapping_rows(
    session: Session,
    sql: str,
    *,
    sample_limit: int,
    params: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    merged_params = {"limit": sample_limit, **dict(params or {})}
    rows = session.connection().execute(text(sql), merged_params).mappings().all()
    return [_json_safe(dict(row)) for row in rows]


def _bounded_sample_limit(*, include_examples: bool, sample_limit: int) -> int:
    if not include_examples:
        return 0
    return max(0, min(sample_limit, 100))


def _json_true_count(
    session: Session,
    *,
    table_name: str,
    column_name: str,
    key: str,
) -> int:
    dialect_name = session.get_bind().dialect.name
    if dialect_name == "postgresql":
        return _count_sql(
            session,
            f"""
            SELECT COUNT(*)
            FROM {table_name}
            WHERE {column_name} ->> :key = 'true'
            """,
            {"key": key},
        )
    if dialect_name == "sqlite":
        return _count_sql(
            session,
            f"""
            SELECT COUNT(*)
            FROM {table_name}
            WHERE json_extract({column_name}, :path) IN (1, 'true')
            """,
            {"path": f"$.{key}"},
        )
    return 0


def _admitted_json_key_present_count(
    session: Session,
    *,
    table_name: str,
    column_name: str,
    key: str,
) -> int:
    dialect_name = session.get_bind().dialect.name
    if dialect_name == "postgresql":
        return _count_sql(
            session,
            f"""
            SELECT COUNT(*)
            FROM {table_name}
            WHERE lease_validated_at IS NOT NULL
              AND {column_name} -> :key IS NOT NULL
            """,
            {"key": key},
        )
    if dialect_name == "sqlite":
        return _count_sql(
            session,
            f"""
            SELECT COUNT(*)
            FROM {table_name}
            WHERE lease_validated_at IS NOT NULL
              AND json_type({column_name}, :path) IS NOT NULL
            """,
            {"path": f"$.{key}"},
        )
    return 0


def _postgres_valid_source_preconditions_expression(column_name: str) -> str:
    return f"""
    json_typeof({column_name} -> :source_preconditions_key) = 'object'
    AND json_typeof(
      ({column_name} -> :source_preconditions_key) -> 'task_work_artifact_id'
    ) = 'string'
    AND json_typeof(({column_name} -> :source_preconditions_key) -> 'task_step') = 'string'
    AND json_typeof(({column_name} -> :source_preconditions_key) -> 'draft_version') = 'number'
    AND json_typeof(({column_name} -> :source_preconditions_key) -> 'final_version') = 'number'
    AND NULLIF(
      ({column_name} -> :source_preconditions_key) ->> 'task_work_artifact_id',
      ''
    ) IS NOT NULL
    AND NULLIF(({column_name} -> :source_preconditions_key) ->> 'task_step', '') IS NOT NULL
    """


def _admitted_valid_source_preconditions_count(session: Session) -> int:
    dialect_name = session.get_bind().dialect.name
    if dialect_name == "postgresql":
        return _count_sql(
            session,
            f"""
            SELECT COUNT(*)
            FROM terminal_workflow_commands
            WHERE lease_validated_at IS NOT NULL
              AND {_postgres_valid_source_preconditions_expression("request_material_json")}
            """,
            {"source_preconditions_key": _SOURCE_PRECONDITIONS_KEY},
        )
    if dialect_name == "sqlite":
        return _count_sql(
            session,
            """
            SELECT COUNT(*)
            FROM terminal_workflow_commands
            WHERE lease_validated_at IS NOT NULL
              AND json_type(request_material_json, :source_preconditions_path) = 'object'
              AND json_type(request_material_json, :artifact_path) = 'text'
              AND json_type(request_material_json, :step_path) = 'text'
              AND json_type(request_material_json, :draft_version_path) = 'integer'
              AND json_type(request_material_json, :final_version_path) = 'integer'
              AND NULLIF(json_extract(request_material_json, :artifact_path), '') IS NOT NULL
              AND NULLIF(json_extract(request_material_json, :step_path), '') IS NOT NULL
            """,
            {
                "source_preconditions_path": f"$.{_SOURCE_PRECONDITIONS_KEY}",
                "artifact_path": f"$.{_SOURCE_PRECONDITIONS_KEY}.task_work_artifact_id",
                "step_path": f"$.{_SOURCE_PRECONDITIONS_KEY}.task_step",
                "draft_version_path": f"$.{_SOURCE_PRECONDITIONS_KEY}.draft_version",
                "final_version_path": f"$.{_SOURCE_PRECONDITIONS_KEY}.final_version",
            },
        )
    return 0


def _legacy_artifact_shape(
    session: Session,
    *,
    sample_limit: int,
) -> dict[str, Any]:
    legacy_contract = TaskTimingEvidenceContract.LEGACY_EXPORTED_SERVER_START_V1.value
    accepted_contract = TaskTimingEvidenceContract.LEGACY_SERVER_START_ACCEPTED_V1.value
    legacy_server_start_exists_sql = """
          AND EXISTS (
            SELECT 1
            FROM task_events
            WHERE task_events.task_id = task_work_artifacts.task_id
              AND task_events.task_work_artifact_id = task_work_artifacts.id
              AND task_events.actor_user_id = task_work_artifacts.owner_user_id
              AND task_events.event_type = 'TASK_STARTED'
              AND NOT (
                (task_events.activity_id IS NOT NULL OR task_events.client_event_id IS NOT NULL)
                AND task_events.client_id IS NOT NULL
                AND task_events.client_session_id IS NOT NULL
                AND task_events.client_sequence IS NOT NULL
                AND task_events.client_occurred_at IS NOT NULL
              )
          )
    """
    client_authored_start_missing_sql = """
          AND NOT EXISTS (
            SELECT 1
            FROM task_events
            WHERE task_events.task_id = task_work_artifacts.task_id
              AND task_events.task_work_artifact_id = task_work_artifacts.id
              AND task_events.actor_user_id = task_work_artifacts.owner_user_id
              AND task_events.event_type = 'TASK_STARTED'
              AND (task_events.activity_id IS NOT NULL OR task_events.client_event_id IS NOT NULL)
              AND task_events.client_id IS NOT NULL
              AND task_events.client_session_id IS NOT NULL
              AND task_events.client_sequence IS NOT NULL
              AND task_events.client_occurred_at IS NOT NULL
          )
    """
    legacy_contract_count = _count_sql(
        session,
        """
        SELECT COUNT(*)
        FROM task_work_artifacts
        WHERE timing_evidence_contract = :legacy_contract
        """,
        {"legacy_contract": legacy_contract},
    )
    legacy_contract_proven_fields_present_count = _count_sql(
        session,
        """
        SELECT COUNT(*)
        FROM task_work_artifacts
        WHERE timing_evidence_contract = :legacy_contract
          AND legacy_timing_export_run_id IS NOT NULL
          AND legacy_timing_exported_at IS NOT NULL
        """,
        {"legacy_contract": legacy_contract},
    )
    legacy_contract_policy_satisfied_count = _count_sql(
        session,
        f"""
        SELECT COUNT(*)
        FROM task_work_artifacts
        WHERE timing_evidence_contract = :legacy_contract
          AND legacy_timing_export_run_id IS NOT NULL
          AND legacy_timing_exported_at IS NOT NULL
          {legacy_server_start_exists_sql}
        """,
        {"legacy_contract": legacy_contract},
    )
    legacy_contract_proven_count = legacy_contract_policy_satisfied_count
    legacy_contract_unproven_count = legacy_contract_count - legacy_contract_proven_count
    accepted_contract_count = _count_sql(
        session,
        """
        SELECT COUNT(*)
        FROM task_work_artifacts
        WHERE timing_evidence_contract = :accepted_contract
        """,
        {"accepted_contract": accepted_contract},
    )
    accepted_contract_missing_metadata_count = _count_sql(
        session,
        """
        SELECT COUNT(*)
        FROM task_work_artifacts
        WHERE timing_evidence_contract = :accepted_contract
          AND (
            legacy_timing_accepted_at IS NULL
            OR legacy_timing_acceptance_source IS NULL
            OR legacy_timing_acceptance_reason IS NULL
          )
        """,
        {"accepted_contract": accepted_contract},
    )
    accepted_contract_policy_satisfied_count = _count_sql(
        session,
        f"""
        SELECT COUNT(*)
        FROM task_work_artifacts
        WHERE timing_evidence_contract = :accepted_contract
          {legacy_server_start_exists_sql}
          {client_authored_start_missing_sql}
        """,
        {"accepted_contract": accepted_contract},
    )
    legacy_acceptance_candidate_count = _count_sql(
        session,
        f"""
        SELECT COUNT(*)
        FROM task_work_artifacts
        WHERE timing_evidence_contract = 'strict'
          AND reason = 'legacy_server_start_unproven'
          {legacy_server_start_exists_sql}
          {client_authored_start_missing_sql}
        """,
    )
    return {
        "legacy_contract_count": legacy_contract_count,
        "legacy_contract_proven_count": legacy_contract_proven_count,
        "legacy_contract_policy_satisfied_count": legacy_contract_policy_satisfied_count,
        "legacy_contract_proven_fields_present_count": legacy_contract_proven_fields_present_count,
        "legacy_contract_proven_fields_without_server_start_count": max(
            0,
            legacy_contract_proven_fields_present_count - legacy_contract_policy_satisfied_count,
        ),
        "legacy_contract_unproven_count": legacy_contract_unproven_count,
        "accepted_legacy_contract_count": accepted_contract_count,
        "accepted_legacy_contract_missing_metadata_count": (
            accepted_contract_missing_metadata_count
        ),
        "accepted_legacy_contract_policy_satisfied_count": (
            accepted_contract_policy_satisfied_count
        ),
        "accepted_legacy_contract_policy_unsatisfied_count": max(
            0,
            accepted_contract_count - accepted_contract_policy_satisfied_count,
        ),
        "legacy_acceptance_candidate_count": legacy_acceptance_candidate_count,
        "legacy_unproven_examples": _mapping_rows(
            session,
            """
            SELECT id,
                   task_id,
                   owner_user_id,
                   status,
                   task_step,
                   legacy_timing_export_run_id,
                   legacy_timing_exported_at
            FROM task_work_artifacts
            WHERE timing_evidence_contract = :legacy_contract
              AND (
                legacy_timing_export_run_id IS NULL
                OR legacy_timing_exported_at IS NULL
                OR NOT EXISTS (
                  SELECT 1
                  FROM task_events
                  WHERE task_events.task_id = task_work_artifacts.task_id
                    AND task_events.task_work_artifact_id = task_work_artifacts.id
                    AND task_events.actor_user_id = task_work_artifacts.owner_user_id
                    AND task_events.event_type = 'TASK_STARTED'
                    AND NOT (
                      (
                        task_events.activity_id IS NOT NULL
                        OR task_events.client_event_id IS NOT NULL
                      )
                      AND task_events.client_id IS NOT NULL
                      AND task_events.client_session_id IS NOT NULL
                      AND task_events.client_sequence IS NOT NULL
                      AND task_events.client_occurred_at IS NOT NULL
                    )
                )
              )
            ORDER BY created_at, id
            LIMIT :limit
            """,
            sample_limit=sample_limit,
            params={"legacy_contract": legacy_contract},
        ),
        "legacy_acceptance_candidate_examples": _mapping_rows(
            session,
            f"""
            SELECT id,
                   task_id,
                   owner_user_id,
                   role,
                   status,
                   task_step,
                   reason
            FROM task_work_artifacts
            WHERE timing_evidence_contract = 'strict'
              AND reason = 'legacy_server_start_unproven'
              {legacy_server_start_exists_sql}
              {client_authored_start_missing_sql}
            ORDER BY created_at, id
            LIMIT :limit
            """,
            sample_limit=sample_limit,
        ),
    }


def _task_artifact_shape(session: Session, *, sample_limit: int) -> dict[str, Any]:
    return {
        "total": _count_sql(session, "SELECT COUNT(*) FROM task_work_artifacts"),
        "by_status": _group_counts_sql(
            session,
            """
            SELECT status AS key, COUNT(*) AS count
            FROM task_work_artifacts
            GROUP BY status
            ORDER BY status
            """,
        ),
        "by_timing_evidence_contract": _group_counts_sql(
            session,
            """
            SELECT timing_evidence_contract AS key, COUNT(*) AS count
            FROM task_work_artifacts
            GROUP BY timing_evidence_contract
            ORDER BY timing_evidence_contract
            """,
        ),
        **_legacy_artifact_shape(session, sample_limit=sample_limit),
    }


def _timing_evidence_issue_shape(session: Session, *, sample_limit: int) -> dict[str, Any]:
    return {
        "total": _count_sql(session, "SELECT COUNT(*) FROM task_timing_evidence_issues"),
        "by_reason": _group_counts_sql(
            session,
            """
            SELECT reason AS key, COUNT(*) AS count
            FROM task_timing_evidence_issues
            GROUP BY reason
            ORDER BY reason
            """,
        ),
        "by_phase": _group_counts_sql(
            session,
            """
            SELECT timing_phase AS key, COUNT(*) AS count
            FROM task_timing_evidence_issues
            GROUP BY timing_phase
            ORDER BY timing_phase
            """,
        ),
        "examples": _mapping_rows(
            session,
            """
            SELECT id,
                   task_id,
                   task_work_artifact_id,
                   command_id,
                   command_type,
                   timing_phase,
                   reason,
                   created_at
            FROM task_timing_evidence_issues
            ORDER BY created_at DESC, id
            LIMIT :limit
            """,
            sample_limit=sample_limit,
        ),
    }


def _terminal_command_problem_examples(
    session: Session,
    *,
    stale_before: datetime,
    sample_limit: int,
) -> list[dict[str, Any]]:
    dialect_name = session.get_bind().dialect.name
    source_precondition_problem_sql = ""
    params: dict[str, Any] = {"stale_before": stale_before}
    if dialect_name == "postgresql":
        source_precondition_problem_sql = (
            "OR (lease_validated_at IS NOT NULL "
            "AND request_material_json -> :source_preconditions_key IS NOT NULL "
            f"AND NOT ({_postgres_valid_source_preconditions_expression('request_material_json')}))"
        )
        params["source_preconditions_key"] = _SOURCE_PRECONDITIONS_KEY
    return _mapping_rows(
        session,
        f"""
        SELECT id,
               task_id,
               actor_user_id,
               command_id,
               command_type,
               status,
               error_code,
               received_at,
               started_at,
               completed_at,
               lease_validated_at
        FROM terminal_workflow_commands
        WHERE (status = 'received' AND received_at <= :stale_before)
           OR (status = 'running' AND COALESCE(started_at, received_at) <= :stale_before)
           OR error_code IN ('stale_state_conflict', 'timing_evidence_missing')
           OR request_material_json ->> 'timing_evidence_degraded' = 'true'
           {source_precondition_problem_sql}
        ORDER BY COALESCE(completed_at, started_at, received_at) DESC, id
        LIMIT :limit
        """,
        sample_limit=sample_limit,
        params=params,
    )


def _terminal_command_shape(
    session: Session,
    *,
    now: datetime,
    sample_limit: int,
) -> dict[str, Any]:
    stale_before = now - _TERMINAL_COMMAND_STALE_AFTER
    source_preconditions_present_count = _admitted_json_key_present_count(
        session,
        table_name="terminal_workflow_commands",
        column_name="request_material_json",
        key=_SOURCE_PRECONDITIONS_KEY,
    )
    source_preconditions_valid_count = _admitted_valid_source_preconditions_count(session)
    admitted_count = _count_sql(
        session,
        """
        SELECT COUNT(*)
        FROM terminal_workflow_commands
        WHERE lease_validated_at IS NOT NULL
        """,
    )
    degraded_timing_request_count = _json_true_count(
        session,
        table_name="terminal_workflow_commands",
        column_name="request_material_json",
        key="timing_evidence_degraded",
    )
    return {
        "total": _count_sql(session, "SELECT COUNT(*) FROM terminal_workflow_commands"),
        "by_status": _group_counts_sql(
            session,
            """
            SELECT status AS key, COUNT(*) AS count
            FROM terminal_workflow_commands
            GROUP BY status
            ORDER BY status
            """,
        ),
        "by_error_code": _group_counts_sql(
            session,
            """
            SELECT error_code AS key, COUNT(*) AS count
            FROM terminal_workflow_commands
            WHERE error_code IS NOT NULL
            GROUP BY error_code
            ORDER BY error_code
            """,
        ),
        "unfinished_count": _count_sql(
            session,
            """
            SELECT COUNT(*)
            FROM terminal_workflow_commands
            WHERE status IN ('received', 'running')
            """,
        ),
        "stale_received_count": _count_sql(
            session,
            """
            SELECT COUNT(*)
            FROM terminal_workflow_commands
            WHERE status = 'received' AND received_at <= :stale_before
            """,
            {"stale_before": stale_before},
        ),
        "stale_running_count": _count_sql(
            session,
            """
            SELECT COUNT(*)
            FROM terminal_workflow_commands
            WHERE status = 'running'
              AND COALESCE(started_at, received_at) <= :stale_before
            """,
            {"stale_before": stale_before},
        ),
        "stale_after_seconds": int(_TERMINAL_COMMAND_STALE_AFTER.total_seconds()),
        "degraded_timing_request_count": degraded_timing_request_count,
        "admitted_count": admitted_count,
        "source_preconditions_present_count": source_preconditions_present_count,
        "source_preconditions_valid_count": source_preconditions_valid_count,
        "source_preconditions_malformed_count": max(
            0,
            source_preconditions_present_count - source_preconditions_valid_count,
        ),
        "admitted_without_valid_source_preconditions_count": max(
            0,
            admitted_count - source_preconditions_valid_count,
        ),
        "admitted_without_source_preconditions_count": max(
            0,
            admitted_count - source_preconditions_present_count,
        ),
        "problem_examples": _terminal_command_problem_examples(
            session,
            stale_before=stale_before,
            sample_limit=sample_limit,
        ),
    }


def _analysis_readiness(
    session: Session,
    *,
    sample_limit: int,
) -> dict[str, Any]:
    rows = session.exec(
        select(TaskWorkArtifact, Task, User)
        .join(Task, sql_attr(TaskWorkArtifact.task_id) == sql_attr(Task.id))
        .join(User, sql_attr(TaskWorkArtifact.owner_user_id) == sql_attr(User.id))
    ).all()
    by_status: Counter[str] = Counter()
    by_reason_code: Counter[str] = Counter()
    by_source: Counter[str] = Counter()
    by_requirement: Counter[str] = Counter()
    by_contract: Counter[str] = Counter()
    problem_examples: list[dict[str, Any]] = []
    evaluated_artifact_count = 0
    analysis_eligible_artifact_count = 0
    analysis_ready_count = 0
    not_yet_analysis_eligible_count = 0
    not_yet_analysis_eligible_by_status: Counter[str] = Counter()

    for artifact, task, actor in rows:
        command_type = analysis_timing_command_for_task(task)
        if command_type is None:
            continue
        evaluated_artifact_count += 1
        artifact_status_key = _enum_value(artifact.status)
        if artifact.status not in TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUSES:
            not_yet_analysis_eligible_count += 1
            not_yet_analysis_eligible_by_status[artifact_status_key] += 1
            continue
        analysis_eligible_artifact_count += 1
        status = task_work_artifact_timing_evidence_status(
            session,
            task=task,
            artifact=artifact,
            actor=actor,
            command_type=command_type,
        )
        status_key = _enum_value(status.status)
        by_status[status_key] += 1
        by_reason_code[status.reason_code or "<none>"] += 1
        by_source[_enum_value(status.source)] += 1
        by_requirement[_enum_value(status.requirement)] += 1
        by_contract[_enum_value(status.contract)] += 1
        if status.status == ArtifactTimingEvidenceStatusCode.SATISFIED:
            analysis_ready_count += 1
            continue
        if len(problem_examples) < sample_limit:
            problem_examples.append(
                {
                    "task_work_artifact_id": str(artifact.id),
                    "task_id": str(task.id),
                    "owner_user_id": str(actor.id),
                    "role": _enum_value(task.role),
                    "artifact_status": artifact_status_key,
                    "task_step": _enum_value(artifact.task_step),
                    "command_type": command_type,
                    "timing_evidence_status": status_key,
                    "timing_evidence_requirement": _enum_value(status.requirement),
                    "timing_evidence_source": _enum_value(status.source),
                    "timing_evidence_reason_code": status.reason_code,
                    "timing_evidence_contract": _enum_value(status.contract),
                    "legacy_timing_export_run_id": (
                        str(status.legacy_timing_export_run_id)
                        if status.legacy_timing_export_run_id is not None
                        else None
                    ),
                    "legacy_timing_exported_at": _json_safe(status.legacy_timing_exported_at),
                    "degradation_issue_id": (
                        str(status.degradation_issue_id)
                        if status.degradation_issue_id is not None
                        else None
                    ),
                    "degradation_command_id": status.degradation_command_id,
                }
            )

    analysis_not_ready_count = analysis_eligible_artifact_count - analysis_ready_count
    return {
        "evaluated_artifact_count": evaluated_artifact_count,
        "analysis_eligible_artifact_count": analysis_eligible_artifact_count,
        "not_yet_analysis_eligible_count": not_yet_analysis_eligible_count,
        "not_yet_analysis_eligible_by_status": dict(
            sorted(not_yet_analysis_eligible_by_status.items())
        ),
        "analysis_ready_count": analysis_ready_count,
        "analysis_not_ready_count": analysis_not_ready_count,
        "by_status": dict(sorted(by_status.items())),
        "by_reason_code": dict(sorted(by_reason_code.items())),
        "by_source": dict(sorted(by_source.items())),
        "by_requirement": dict(sorted(by_requirement.items())),
        "by_contract": dict(sorted(by_contract.items())),
        "problem_examples": problem_examples,
    }


def _finding(
    *,
    severity: str,
    code: str,
    count: int,
    message: str,
) -> dict[str, Any]:
    return {
        "severity": severity,
        "code": code,
        "count": count,
        "message": message,
    }


def _findings(
    *,
    current_heads: tuple[str, ...],
    expected_heads: tuple[str, ...],
    artifact_shape: Mapping[str, Any],
    issue_shape: Mapping[str, Any],
    terminal_shape: Mapping[str, Any],
    analysis: Mapping[str, Any],
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    if current_heads != expected_heads:
        findings.append(
            _finding(
                severity="error",
                code="schema_head_mismatch",
                count=1,
                message="Database Alembic heads do not match the application migration heads.",
            )
        )
    analysis_not_ready_count = int(analysis.get("analysis_not_ready_count") or 0)
    if analysis_not_ready_count:
        findings.append(
            _finding(
                severity="error",
                code="analysis_timing_evidence_not_ready",
                count=analysis_not_ready_count,
                message=(
                    "One or more analysis-relevant artifacts are missing satisfied timing "
                    "evidence. Degraded evidence is intentionally not analysis-ready."
                ),
            )
        )
    legacy_unproven_count = int(artifact_shape.get("legacy_contract_unproven_count") or 0)
    if legacy_unproven_count:
        findings.append(
            _finding(
                severity="warning",
                code="legacy_timing_contract_unproven",
                count=legacy_unproven_count,
                message=(
                    "Legacy timing contract rows exist without export provenance fields; "
                    "they should not be treated as proven legacy exports."
                ),
            )
        )
    legacy_fields_without_server_start_count = int(
        artifact_shape.get("legacy_contract_proven_fields_without_server_start_count") or 0
    )
    if legacy_fields_without_server_start_count:
        findings.append(
            _finding(
                severity="warning",
                code="legacy_timing_contract_policy_unsatisfied",
                count=legacy_fields_without_server_start_count,
                message=(
                    "Legacy timing provenance fields are present on rows that still lack the "
                    "server-authored TASK_STARTED event required by runtime policy."
                ),
            )
        )
    accepted_missing_metadata_count = int(
        artifact_shape.get("accepted_legacy_contract_missing_metadata_count") or 0
    )
    if accepted_missing_metadata_count:
        findings.append(
            _finding(
                severity="warning",
                code="accepted_legacy_timing_missing_metadata",
                count=accepted_missing_metadata_count,
                message=(
                    "Accepted legacy timing rows must retain acceptance timestamp, source, "
                    "and reason metadata."
                ),
            )
        )
    accepted_policy_unsatisfied_count = int(
        artifact_shape.get("accepted_legacy_contract_policy_unsatisfied_count") or 0
    )
    if accepted_policy_unsatisfied_count:
        findings.append(
            _finding(
                severity="warning",
                code="accepted_legacy_timing_policy_unsatisfied",
                count=accepted_policy_unsatisfied_count,
                message=(
                    "Accepted legacy timing rows exist without the server-start/no-client-start "
                    "shape required by runtime policy."
                ),
            )
        )
    legacy_acceptance_candidate_count = int(
        artifact_shape.get("legacy_acceptance_candidate_count") or 0
    )
    if legacy_acceptance_candidate_count:
        findings.append(
            _finding(
                severity="warning",
                code="legacy_timing_acceptance_candidates_present",
                count=legacy_acceptance_candidate_count,
                message=(
                    "Strict rows with reviewed legacy server-start shape remain unaccepted; "
                    "run accept-legacy-timing-evidence before production audit."
                ),
            )
        )
    degraded_issue_count = int(issue_shape.get("total") or 0)
    if degraded_issue_count:
        findings.append(
            _finding(
                severity="warning",
                code="degraded_timing_evidence_present",
                count=degraded_issue_count,
                message=(
                    "Degraded timing evidence issue rows are present and require analysis review."
                ),
            )
        )
    stale_unfinished_count = int(terminal_shape.get("stale_received_count") or 0) + int(
        terminal_shape.get("stale_running_count") or 0
    )
    if stale_unfinished_count:
        findings.append(
            _finding(
                severity="warning",
                code="stale_terminal_commands_present",
                count=stale_unfinished_count,
                message=(
                    "Received or running terminal workflow commands are past stale recovery age."
                ),
            )
        )
    admitted_without_preconditions_count = int(
        terminal_shape.get("admitted_without_source_preconditions_count") or 0
    )
    if admitted_without_preconditions_count:
        findings.append(
            _finding(
                severity="warning",
                code="admitted_commands_without_source_preconditions",
                count=admitted_without_preconditions_count,
                message=(
                    "Admitted terminal workflow commands lack stored source preconditions. "
                    "Only compatibility recovery should replay these rows."
                ),
            )
        )
    malformed_source_preconditions_count = int(
        terminal_shape.get("source_preconditions_malformed_count") or 0
    )
    if malformed_source_preconditions_count:
        findings.append(
            _finding(
                severity="warning",
                code="admitted_commands_with_malformed_source_preconditions",
                count=malformed_source_preconditions_count,
                message=(
                    "Admitted terminal workflow commands contain source precondition material "
                    "but it is missing required typed fields."
                ),
            )
        )
    stale_conflict_count = int(
        terminal_shape.get("by_error_code", {}).get("stale_state_conflict", 0)
    )
    if stale_conflict_count:
        findings.append(
            _finding(
                severity="info",
                code="stale_state_conflicts_recorded",
                count=stale_conflict_count,
                message="Stale command conflict rejections are present in the command journal.",
            )
        )
    return findings


def build_timing_recovery_audit(
    session: Session,
    *,
    settings: Settings,
    include_examples: bool = False,
    now: datetime | None = None,
    sample_limit: int = 20,
) -> dict[str, Any]:
    """Build a read-only report for timing evidence and terminal command recovery data."""

    generated_at = now or utcnow()
    if generated_at.tzinfo is None:
        generated_at = generated_at.replace(tzinfo=UTC)
    bind = cast(Engine, session.get_bind())
    current_heads = database_alembic_heads(bind)
    expected_heads = alembic_script_heads(settings=settings)
    bounded_sample_limit = _bounded_sample_limit(
        include_examples=include_examples,
        sample_limit=sample_limit,
    )
    artifact_shape = _task_artifact_shape(session, sample_limit=bounded_sample_limit)
    issue_shape = _timing_evidence_issue_shape(session, sample_limit=bounded_sample_limit)
    terminal_shape = _terminal_command_shape(
        session,
        now=generated_at,
        sample_limit=bounded_sample_limit,
    )
    analysis = _analysis_readiness(session, sample_limit=bounded_sample_limit)
    findings = _findings(
        current_heads=current_heads,
        expected_heads=expected_heads,
        artifact_shape=artifact_shape,
        issue_shape=issue_shape,
        terminal_shape=terminal_shape,
        analysis=analysis,
    )
    return {
        "ok": not any(finding["severity"] == "error" for finding in findings),
        "generated_at": _json_safe(generated_at),
        "examples_included": include_examples,
        "database": describe_database(settings),
        "alembic": {
            "current_heads": current_heads,
            "expected_heads": expected_heads,
        },
        "data_shape": {
            "task_work_artifacts": artifact_shape,
            "task_timing_evidence_issues": issue_shape,
            "terminal_workflow_commands": terminal_shape,
        },
        "analysis_readiness": analysis,
        "findings": findings,
    }
