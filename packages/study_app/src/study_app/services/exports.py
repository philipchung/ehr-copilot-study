"""Export and backup helpers."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from io import StringIO
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import desc, func, inspect
from sqlalchemy.engine.url import make_url
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from study_app.config import Settings
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    BackgroundJob,
    ExportRun,
    ExportRunPersistenceTarget,
    ExportRunStatus,
    RuntimeSettings,
)
from study_app.services.rater_completion_reports import (
    rater_role_block_report_rows,
    rater_role_cumulative_report_rows,
    rater_role_weekly_report_rows,
)
from study_app.services.runtime_settings import ensure_directory
from study_app.services.task_state_helpers import task_step_for_task_read
from study_app.services.task_timing_evidence import analysis_timing_command_for_task
from study_app.services.task_work_artifact_read_policy import (
    TaskArtifactsByTaskId,
    load_full_history_task_work_artifacts_for_tasks,
    load_preserved_task_work_artifacts_for_tasks,
    select_current_or_latest_preserved_work_artifact,
    terminal_completion_datetime,
    terminal_work_artifact_datetime,
)
from study_app.services.workflow_payloads import canonicalize_chart_review_payload
from study_app.sqltypes import sql_attr

PG_DUMP_COPY_CHUNK_SIZE = 1024 * 1024
PG_DUMP_STDERR_LIMIT_BYTES = 8192
PG_DUMP_BACKUP_EXPORT_TYPE = "pg_dump_backup"
PG_DUMP_CUSTOM_BACKUP_EXPORT_TYPE = "pg_dump_custom_backup"
EXPORT_ARTIFACT_FILE_MODE = 0o640
EXPORT_ARTIFACT_DIR_MODE = 0o750
LEGACY_ACCEPTED_TIMING_SOURCE = "legacy_server_start_accepted_v1"
LEGACY_EXPORTED_TIMING_SOURCE = "legacy_exported_server_start_v1"
CORRECTION_STEP_TIMING_KEYS = (
    ("manual_chart_review", "manual_chart_review"),
    ("chat_ehr_chart_review", "chat_ehr_preop"),
    ("updated_plan", "updated_plan"),
    ("utility_questionnaire", "utility_questionnaire"),
)
TASK_STEP_TIMING_FIELDNAMES = [
    "step_timing_source",
    "step_timing_status",
    "step_timing_missing_reason",
    "step_timing_tagged_event_count",
    *[
        field_name
        for _step_key, field_prefix in CORRECTION_STEP_TIMING_KEYS
        for field_name in (
            f"step_{field_prefix}_raw_elapsed_seconds",
            f"step_{field_prefix}_system_active_seconds",
        )
    ],
    "step_unattributed_raw_elapsed_seconds",
    "step_unattributed_system_active_seconds",
]
TASK_STEP_TIMING_SUM_FIELDNAMES = tuple(
    field_name
    for field_name in TASK_STEP_TIMING_FIELDNAMES
    if field_name.endswith("_raw_elapsed_seconds") or field_name.endswith("_system_active_seconds")
)
COMPONENT_4_CORRECTION_STEP_FIELD_MAP = (
    *[
        (
            f"step_{field_prefix}_raw_elapsed_seconds",
            f"anes_a_{field_prefix}_correction_raw_seconds",
        )
        for _step_key, field_prefix in CORRECTION_STEP_TIMING_KEYS
    ],
    *[
        (
            f"step_{field_prefix}_system_active_seconds",
            f"anes_a_{field_prefix}_correction_active_seconds",
        )
        for _step_key, field_prefix in CORRECTION_STEP_TIMING_KEYS
    ],
    (
        "step_unattributed_raw_elapsed_seconds",
        "anes_a_unattributed_correction_raw_seconds",
    ),
    (
        "step_unattributed_system_active_seconds",
        "anes_a_unattributed_correction_active_seconds",
    ),
)
COMPONENT_4_CORRECTION_STEP_TIMING_FIELDNAMES = [
    "anes_a_correction_step_timing_status",
    "anes_a_correction_step_timing_missing_reason",
    *[
        field_name
        for _step_key, field_prefix in CORRECTION_STEP_TIMING_KEYS
        for field_name in (
            f"anes_a_{field_prefix}_correction_raw_seconds",
            f"anes_a_{field_prefix}_correction_active_seconds",
        )
    ],
    "anes_a_unattributed_correction_raw_seconds",
    "anes_a_unattributed_correction_active_seconds",
]
STEP_TIMING_BLOCKING_STATUSES = {"legacy_unattributed", "partial"}


@dataclass(slots=True)
class ExportArtifact:
    export_type: str
    filename: str
    content: bytes
    dedupe_enabled: bool = True


def _wire_value(value: Any) -> Any:
    return value.value if isinstance(value, Enum) else value


def _model_dump_json_with_wire_values(
    row: Any,
    *,
    wire_fields: set[str],
) -> dict[str, Any]:
    payload: dict[str, Any] = row.model_dump(mode="json", exclude=wire_fields)
    for field_name in wire_fields:
        payload[field_name] = _wire_value(getattr(row, field_name))
    return payload


def _coerce_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _timestamp(value: datetime) -> str:
    return _coerce_utc(value).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _require_background_job_id(background_job_id: UUID | None) -> UUID:
    if background_job_id is None:
        raise ValueError("background_job_id is required for export run recording")
    return background_job_id


def _hash_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _hash_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size_bytes = 0
    with path.open("rb") as handle:
        while chunk := handle.read(PG_DUMP_COPY_CHUNK_SIZE):
            digest.update(chunk)
            size_bytes += len(chunk)
    return digest.hexdigest(), size_bytes


def _ensure_artifact_directory(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(EXPORT_ARTIFACT_DIR_MODE)
    return path


def _normalize_artifact_file(path: Path) -> Path:
    path.chmod(EXPORT_ARTIFACT_FILE_MODE)
    return path


def _background_job_run_at(session: Session, *, background_job_id: UUID) -> datetime:
    background_job = session.get(BackgroundJob, background_job_id)
    if background_job is None:
        raise ValueError(f"background job {background_job_id} was not found")
    return _coerce_utc(background_job.scheduled_at)


def _job_run_stamp(*, run_at: datetime, background_job_id: UUID) -> str:
    return f"{_timestamp(run_at)}-{background_job_id}"


def _job_run_directory(
    root: Path,
    *,
    run_at: datetime,
    background_job_id: UUID,
) -> tuple[str, Path]:
    stamp = _job_run_stamp(run_at=run_at, background_job_id=background_job_id)
    return stamp, root / stamp


def _latest_export_run(
    session: Session,
    export_type: str,
    *,
    persistence_target: ExportRunPersistenceTarget,
) -> ExportRun | None:
    return session.exec(
        select(ExportRun)
        .where(
            ExportRun.export_type == export_type,
            ExportRun.persistence_target == persistence_target,
        )
        .order_by(desc(sql_attr(ExportRun.created_at)))
    ).first()


def _export_run_for_job(
    session: Session,
    *,
    background_job_id: UUID,
    export_type: str,
    persistence_target: ExportRunPersistenceTarget,
) -> ExportRun | None:
    return session.exec(
        select(ExportRun).where(
            ExportRun.background_job_id == background_job_id,
            ExportRun.export_type == export_type,
            ExportRun.persistence_target == persistence_target,
        )
    ).first()


def _mirror_path_for(source: Path, mirror_dir: Path) -> Path:
    mirror_path = mirror_dir / source.name
    if mirror_path.resolve() == source.resolve():
        return source
    return mirror_path


def _copy_to_mirror(source: Path, mirror_dir: Path) -> Path:
    _ensure_artifact_directory(mirror_dir)
    mirror_path = _mirror_path_for(source, mirror_dir)
    if mirror_path == source:
        return mirror_path
    shutil.copy2(source, mirror_path)
    return _normalize_artifact_file(mirror_path)


def _record_export_run(
    session: Session,
    *,
    artifact: ExportArtifact,
    output_dir: Path,
    background_job_id: UUID,
    persistence_target: ExportRunPersistenceTarget = ExportRunPersistenceTarget.PRIMARY,
) -> ExportRun:
    existing = _export_run_for_job(
        session,
        background_job_id=background_job_id,
        export_type=artifact.export_type,
        persistence_target=persistence_target,
    )
    if existing is not None:
        return existing
    _ensure_artifact_directory(output_dir)
    latest = _latest_export_run(
        session,
        artifact.export_type,
        persistence_target=persistence_target,
    )
    content_hash = _hash_bytes(artifact.content)
    if artifact.dedupe_enabled and latest is not None and latest.content_hash == content_hash:
        skipped = ExportRun(
            export_type=artifact.export_type,
            status=ExportRunStatus.SKIPPED,
            persistence_target=persistence_target,
            artifact_path=latest.artifact_path,
            content_hash=content_hash,
            size_bytes=len(artifact.content),
            background_job_id=background_job_id,
            previous_export_run_id=latest.id,
        )
        try:
            with session.begin_nested():
                session.add(skipped)
                session.flush()
        except IntegrityError:
            existing = _export_run_for_job(
                session,
                background_job_id=background_job_id,
                export_type=artifact.export_type,
                persistence_target=persistence_target,
            )
            if existing is None:
                raise
            return existing
        return skipped

    path = output_dir / artifact.filename
    path.write_bytes(artifact.content)
    _normalize_artifact_file(path)
    created = ExportRun(
        export_type=artifact.export_type,
        status=ExportRunStatus.CREATED,
        persistence_target=persistence_target,
        artifact_path=str(path),
        content_hash=content_hash,
        size_bytes=len(artifact.content),
        background_job_id=background_job_id,
        previous_export_run_id=latest.id if latest is not None else None,
    )
    try:
        with session.begin_nested():
            session.add(created)
            session.flush()
    except IntegrityError:
        existing = _export_run_for_job(
            session,
            background_job_id=background_job_id,
            export_type=artifact.export_type,
            persistence_target=persistence_target,
        )
        if existing is None:
            raise
        return existing
    return created


def _record_failed_export(
    session: Session,
    *,
    export_type: str,
    error_text: str,
    background_job_id: UUID,
    persistence_target: ExportRunPersistenceTarget = ExportRunPersistenceTarget.PRIMARY,
) -> ExportRun:
    existing = _export_run_for_job(
        session,
        background_job_id=background_job_id,
        export_type=export_type,
        persistence_target=persistence_target,
    )
    if existing is not None:
        return existing
    latest = _latest_export_run(
        session,
        export_type,
        persistence_target=persistence_target,
    )
    failed = ExportRun(
        export_type=export_type,
        status=ExportRunStatus.FAILED,
        persistence_target=persistence_target,
        artifact_path=None,
        content_hash="",
        size_bytes=0,
        background_job_id=background_job_id,
        previous_export_run_id=latest.id if latest is not None else None,
        error_text=error_text,
    )
    try:
        with session.begin_nested():
            session.add(failed)
            session.flush()
    except IntegrityError:
        existing = _export_run_for_job(
            session,
            background_job_id=background_job_id,
            export_type=export_type,
            persistence_target=persistence_target,
        )
        if existing is None:
            raise
        return existing
    return failed


def _record_file_export_run(
    session: Session,
    *,
    export_type: str,
    path: Path,
    background_job_id: UUID,
    persistence_target: ExportRunPersistenceTarget = ExportRunPersistenceTarget.PRIMARY,
) -> ExportRun:
    existing = _export_run_for_job(
        session,
        background_job_id=background_job_id,
        export_type=export_type,
        persistence_target=persistence_target,
    )
    if existing is not None:
        return existing

    latest = _latest_export_run(
        session,
        export_type,
        persistence_target=persistence_target,
    )
    _normalize_artifact_file(path)
    content_hash, size_bytes = _hash_file(path)
    created = ExportRun(
        export_type=export_type,
        status=ExportRunStatus.CREATED,
        persistence_target=persistence_target,
        artifact_path=str(path),
        content_hash=content_hash,
        size_bytes=size_bytes,
        background_job_id=background_job_id,
        previous_export_run_id=latest.id if latest is not None else None,
    )
    try:
        with session.begin_nested():
            session.add(created)
            session.flush()
    except IntegrityError:
        existing = _export_run_for_job(
            session,
            background_job_id=background_job_id,
            export_type=export_type,
            persistence_target=persistence_target,
        )
        if existing is None:
            raise
        return existing
    return created


def _export_case_display_name(session: Session, *, case) -> str:
    first_initial = (case.patient_first_name[:1] or "?").upper()
    last_initial = (case.patient_last_name[:1] or "?").upper()
    specialty = case.surgical_specialty.strip() or "Unknown specialty"
    return f"{first_initial}{last_initial} | {case.procedure_date.isoformat()} | {specialty}"


def _user_username(users: dict[UUID, Any], user_id: UUID | None) -> str | None:
    if user_id is None:
        return None
    user = users.get(user_id)
    return user.username if user is not None else None


def _user_display_name(users: dict[UUID, Any], user_id: UUID | None) -> str | None:
    if user_id is None:
        return None
    user = users.get(user_id)
    return user.display_name if user is not None else None


TASK_WORK_FIELD_NAMES = {
    "task_step",
    "timer_state",
    "opened_at",
    "elapsed_timer_anchor_at",
    "started_at",
    "plan_completed_at",
    "manual_chart_review_completed_at",
    "initial_plan_completed_at",
    "chat_ehr_chart_review_completed_at",
    "updated_plan_completed_at",
    "questionnaire_started_at",
    "submitted_at",
    "locked_at",
    "draft_version",
    "final_version",
    "raw_elapsed_seconds",
    "system_active_seconds",
    "self_reported_inactive_seconds",
    "adjusted_active_seconds",
    "initial_plan_raw_elapsed_seconds",
    "initial_plan_active_seconds",
    "plan_completion_raw_elapsed_seconds",
    "plan_completion_active_seconds",
}

TASK_TIMER_EVENT_TYPES = {
    "TASK_STARTED",
    "TASK_RESUMED",
    "TASK_PAUSED",
    "TASK_HEARTBEAT",
    "PLAN_COMPLETED",
    "QUESTIONNAIRE_STARTED",
    "QUESTIONNAIRE_SUBMITTED",
    "TASK_LOCKED",
    "TASK_RELEASED",
}

ARCHIVE_RECORD_TYPES: tuple[tuple[str, str], ...] = (
    ("cases", "case"),
    ("tasks", "task"),
    ("task_timing_summaries", "task_timing_summary"),
    ("task_timing_diagnostics", "task_timing_diagnostic"),
    ("task_timing_evidence_issues", "task_timing_evidence_issue"),
    ("task_timer_events", "task_timer_event"),
    ("task_work_artifacts", "task_work_artifact"),
    ("task_finals", "task_final"),
    ("task_correction_requests", "task_correction_request"),
    ("case_artifacts", "case_artifact"),
    ("task_drafts", "task_draft"),
    ("assignment_decisions", "assignment_decision"),
    ("case_participants", "case_participant"),
    ("subset_decisions", "subset_decision"),
    ("reviewer_assignment_concerns", "task_assignment_concern"),
    ("case_events", "case_event"),
    ("task_events", "task_event"),
    ("system_events", "system_event"),
)


def _latest_task_artifact_datetime(
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
    field_name: str,
) -> datetime | None:
    return terminal_work_artifact_datetime(task, artifacts_by_task_id, field_name)


def _task_completion_at(
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
) -> datetime | None:
    return terminal_completion_datetime(task, artifacts_by_task_id)


def _task_status_value(task: Any | None) -> str | None:
    if task is None:
        return None
    return task.status.value if hasattr(task.status, "value") else str(task.status)


def _export_datetime(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat().replace("+00:00", "Z")


def _export_uuid(value: Any | None) -> str | None:
    if value is None:
        return None
    return str(value)


def _legacy_timing_acceptance_export_fields(
    *,
    artifact: Any,
    timing_evidence: Any,
) -> dict[str, Any]:
    accepted_by_user_id = getattr(
        timing_evidence, "legacy_timing_accepted_by_user_id", None
    ) or getattr(artifact, "legacy_timing_accepted_by_user_id", None)
    return {
        "legacy_timing_accepted_at": _export_datetime(
            getattr(timing_evidence, "legacy_timing_accepted_at", None)
            or getattr(artifact, "legacy_timing_accepted_at", None)
        ),
        "legacy_timing_accepted_by_user_id": _export_uuid(accepted_by_user_id),
        "legacy_timing_acceptance_source": (
            getattr(timing_evidence, "legacy_timing_acceptance_source", None)
            or getattr(artifact, "legacy_timing_acceptance_source", None)
        ),
        "legacy_timing_acceptance_reason": (
            getattr(timing_evidence, "legacy_timing_acceptance_reason", None)
            or getattr(artifact, "legacy_timing_acceptance_reason", None)
        ),
    }


def _anes_a_questionnaire_completion_at(
    *,
    case: Any,
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
) -> datetime | None:
    if task is None or case.subset_selected is not True:
        return None
    return _task_completion_at(task, artifacts_by_task_id)


def _case_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import AssignmentDecision, Case, StudyRole, Task, User
    from study_app.services.public_ids import case_identity_fields
    from study_app.services.workflow_common import calculate_age_years_at

    users = {user.id: user for user in session.exec(select(User)).all()}
    tasks = list(session.exec(select(Task)).all())
    artifacts_by_task_id = load_full_history_task_work_artifacts_for_tasks(
        session,
        tasks=tasks,
    )
    tasks_by_case_role = {
        (task.case_id, task.role.value if hasattr(task.role, "value") else str(task.role)): task
        for task in tasks
    }
    active_assignments_by_case_role: dict[tuple[UUID, str], AssignmentDecision] = {}
    for assignment in session.exec(
        select(AssignmentDecision)
        .where(sql_attr(AssignmentDecision.ownership_ended_at).is_(None))
        .order_by(desc(sql_attr(AssignmentDecision.decided_at)))
    ).all():
        role_value = (
            assignment.role.value if hasattr(assignment.role, "value") else str(assignment.role)
        )
        active_assignments_by_case_role.setdefault((assignment.case_id, role_value), assignment)
    rows = []
    for row in session.exec(select(Case).order_by(sql_attr(Case.created_at))).all():
        identity = case_identity_fields(session, case=row)
        a_task = tasks_by_case_role.get((row.id, StudyRole.A.value))
        b_task = tasks_by_case_role.get((row.id, StudyRole.B.value))
        c_task = tasks_by_case_role.get((row.id, StudyRole.C.value))
        d_task = tasks_by_case_role.get((row.id, StudyRole.D.value))
        b_assignment = active_assignments_by_case_role.get((row.id, StudyRole.B.value))
        c_assignment = active_assignments_by_case_role.get((row.id, StudyRole.C.value))
        d_assignment = active_assignments_by_case_role.get((row.id, StudyRole.D.value))
        payload = _model_dump_json_with_wire_values(
            row,
            wire_fields={"case_classification", "rater_service", "status"},
        )
        payload["case_uuid"] = payload.pop("id")
        rows.append(
            {
                **payload,
                **identity,
                "assignment_block_id": payload["block_id"],
                "anes_a_username": _user_username(
                    users,
                    a_task.assignee_user_id if a_task is not None else row.anes_a_user_id,
                ),
                "anes_a_display_name": _user_display_name(
                    users,
                    a_task.assignee_user_id if a_task is not None else row.anes_a_user_id,
                ),
                "anes_b_username": _user_username(
                    users,
                    b_task.assignee_user_id
                    if b_task is not None and b_task.assignee_user_id is not None
                    else b_assignment.assigned_user_id
                    if b_assignment is not None
                    else None,
                ),
                "anes_a_task_status": _task_status_value(a_task),
                "anes_b_task_status": _task_status_value(b_task),
                "anes_c_task_status": _task_status_value(c_task),
                "anes_d_task_status": _task_status_value(d_task),
                "anes_c_username": _user_username(
                    users,
                    c_task.assignee_user_id
                    if c_task is not None and c_task.assignee_user_id is not None
                    else c_assignment.assigned_user_id
                    if c_assignment is not None
                    else None,
                ),
                "anes_d_username": _user_username(
                    users,
                    d_task.assignee_user_id
                    if d_task is not None and d_task.assignee_user_id is not None
                    else d_assignment.assigned_user_id
                    if d_assignment is not None
                    else None,
                ),
                "anes_a_case_created_at": _export_datetime(row.created_at),
                "anes_a_manual_preop_chat_ehr_completed_at": _export_datetime(
                    _latest_task_artifact_datetime(
                        a_task,
                        artifacts_by_task_id,
                        "updated_plan_completed_at",
                    )
                    or _latest_task_artifact_datetime(
                        a_task,
                        artifacts_by_task_id,
                        "chat_ehr_chart_review_completed_at",
                    )
                ),
                "anes_a_questionnaire_completed_at": _export_datetime(
                    _anes_a_questionnaire_completion_at(
                        case=row,
                        task=a_task,
                        artifacts_by_task_id=artifacts_by_task_id,
                    )
                ),
                "anes_b_questionnaire_completed_at": _export_datetime(
                    _task_completion_at(b_task, artifacts_by_task_id)
                ),
                "anes_c_questionnaire_completed_at": _export_datetime(
                    _task_completion_at(c_task, artifacts_by_task_id)
                ),
                "anes_d_questionnaire_completed_at": _export_datetime(
                    _task_completion_at(d_task, artifacts_by_task_id)
                ),
                "patient_age_years_at_accrual": (
                    calculate_age_years_at(
                        patient_dob=row.patient_dob,
                        accrued_at=row.index_accrued_at,
                    )
                    if row.patient_dob is not None
                    else None
                ),
            }
        )
    return rows


def _task_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import Case, Task, User
    from study_app.services.public_ids import task_identity_fields

    rows: list[dict[str, Any]] = []
    cases = {case.id: case for case in session.exec(select(Case)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    tasks = list(session.exec(select(Task).order_by(sql_attr(Task.created_at))).all())
    artifacts_by_task_id = load_preserved_task_work_artifacts_for_tasks(
        session,
        tasks=tasks,
    )
    for row in tasks:
        case = cases.get(row.case_id)
        if case is None:
            continue
        identity = task_identity_fields(session, case=case, task=row)
        artifact = select_current_or_latest_preserved_work_artifact(row, artifacts_by_task_id)
        payload = row.model_dump(
            mode="json",
            exclude={"role", "status", *TASK_WORK_FIELD_NAMES},
        )
        payload["task_uuid"] = payload.pop("id")
        payload["case_uuid"] = payload.pop("case_id")
        payload["task_id"] = identity["task_id"]
        payload["case_id"] = identity["case_id"]
        payload["case_display_name"] = identity["case_display_name"]
        payload["workstream_id"] = identity["workstream_id"]
        payload["workflow_step_id"] = identity["workflow_step_id"]
        payload["role"] = row.role.value if hasattr(row.role, "value") else str(row.role)
        payload["status"] = row.status.value if hasattr(row.status, "value") else str(row.status)
        payload["attribution_block_id"] = (
            str(artifact.attribution_block_id)
            if artifact is not None and artifact.attribution_block_id is not None
            else None
        )
        for field_name in sorted(TASK_WORK_FIELD_NAMES - {"task_step"}):
            value = getattr(artifact, field_name, None) if artifact is not None else None
            if isinstance(value, datetime):
                payload[field_name] = _export_datetime(value)
            elif hasattr(value, "value"):
                payload[field_name] = value.value
            else:
                payload[field_name] = value
        payload["client_reported_milestone_timings_json"] = (
            artifact.milestone_timings_json if artifact is not None else None
        )
        payload["task_step"] = (
            normalized_step.value
            if hasattr(
                normalized_step := task_step_for_task_read(session, task=row, artifact=artifact),
                "value",
            )
            else str(normalized_step)
        )
        payload["assignee_username"] = (
            users[row.assignee_user_id].username
            if row.assignee_user_id is not None and row.assignee_user_id in users
            else None
        )
        payload["assignee_display_name"] = (
            users[row.assignee_user_id].display_name
            if row.assignee_user_id is not None and row.assignee_user_id in users
            else None
        )
        rows.append(payload)
    return rows


def _nonnegative_int(value: Any) -> int:
    if value is None:
        return 0
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


def _canonical_raw_active(raw_elapsed_seconds: Any, active_seconds: Any) -> tuple[int, int]:
    raw = _nonnegative_int(raw_elapsed_seconds)
    active = _nonnegative_int(active_seconds)
    return max(raw, active), active


def _canonical_adjusted_active(
    *,
    raw_elapsed_seconds: Any,
    system_active_seconds: Any,
    adjusted_active_seconds: Any,
) -> int:
    raw, active = _canonical_raw_active(raw_elapsed_seconds, system_active_seconds)
    return min(_nonnegative_int(adjusted_active_seconds), active, raw)


def _client_timestamp_from_metadata(metadata: Any) -> str | None:
    if not isinstance(metadata, dict):
        return None
    for key in (
        "client_occurred_at",
        "client_timestamp",
        "client_timestamp_utc",
        "client_time",
        "timestamp",
    ):
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def _event_occurred_at_source(row: Any) -> str:
    event_occurred_at = getattr(row, "occurred_at", None)
    client_occurred_at = getattr(row, "client_occurred_at", None)
    if event_occurred_at is not None and client_occurred_at is not None:
        if _coerce_utc(event_occurred_at) == _coerce_utc(client_occurred_at):
            return "client_occurred_at"
    return "task_event.occurred_at"


def _task_identity_export_fields(session: Session, *, task: Any, case: Any) -> dict[str, Any]:
    from study_app.services.public_ids import task_identity_fields

    identity = task_identity_fields(session, case=case, task=task)
    return {
        "task_uuid": str(task.id),
        "case_uuid": str(case.id),
        "task_id": identity["task_id"],
        "case_id": identity["case_id"],
        "case_display_name": identity["case_display_name"],
        "workstream_id": identity["workstream_id"],
        "workflow_step_id": identity["workflow_step_id"],
        "role": task.role.value if hasattr(task.role, "value") else str(task.role),
    }


def _task_timer_event_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import Case, Task, TaskEvent, User

    tasks = {task.id: task for task in session.exec(select(Task)).all()}
    cases = {case.id: case for case in session.exec(select(Case)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    artifacts_by_task_id = load_full_history_task_work_artifacts_for_tasks(
        session,
        tasks=list(tasks.values()),
    )
    rows: list[dict[str, Any]] = []
    for row in session.exec(
        select(TaskEvent).order_by(
            sql_attr(TaskEvent.occurred_at),
            sql_attr(TaskEvent.id),
        )
    ).all():
        event_type = (
            row.event_type.value if hasattr(row.event_type, "value") else str(row.event_type)
        )
        payload = row.payload_json or {}
        has_timer_payload = "raw_elapsed_seconds" in payload or "system_active_seconds" in payload
        if event_type not in TASK_TIMER_EVENT_TYPES and not has_timer_payload:
            continue
        task = tasks.get(row.task_id)
        case = cases.get(task.case_id) if task is not None else None
        if task is None or case is None:
            continue
        artifact = None
        scope_status = "unscoped"
        if row.task_work_artifact_id is not None:
            for candidate in artifacts_by_task_id.get(row.task_id, []):
                if candidate.id == row.task_work_artifact_id:
                    artifact = candidate
                    scope_status = "explicit"
                    break
            if artifact is None:
                scope_status = "unknown_artifact"
        reported_raw = payload.get("raw_elapsed_seconds")
        reported_active = payload.get("system_active_seconds")
        raw_elapsed_seconds, system_active_seconds = _canonical_raw_active(
            reported_raw,
            reported_active,
        )
        metadata = payload.get("metadata") if isinstance(payload, dict) else None
        event_client_occurred_at = getattr(row, "client_occurred_at", None)
        client_occurred_at = _export_datetime(event_client_occurred_at)
        metadata_client_occurred_at = _client_timestamp_from_metadata(metadata)
        reconstructed_client_occurred_at = None
        client_timestamp_source = None
        if client_occurred_at is not None:
            client_timestamp_source = "task_event.client_occurred_at"
        elif metadata_client_occurred_at is not None:
            client_occurred_at = metadata_client_occurred_at
            client_timestamp_source = "metadata"
        elif artifact is not None and artifact.elapsed_timer_anchor_at is not None:
            elapsed_anchor = artifact.elapsed_timer_anchor_at
            reconstructed_client_occurred_at = _export_datetime(
                _coerce_utc(elapsed_anchor) + timedelta(seconds=raw_elapsed_seconds)
            )
            client_timestamp_source = (
                "reconstructed_from_elapsed_timer_anchor_at_and_raw_elapsed_seconds"
            )
        elif artifact is not None and artifact.opened_at is not None:
            elapsed_anchor = artifact.opened_at
            reconstructed_client_occurred_at = _export_datetime(
                _coerce_utc(elapsed_anchor) + timedelta(seconds=raw_elapsed_seconds)
            )
            client_timestamp_source = "reconstructed_from_opened_at_and_raw_elapsed_seconds"
        actor = users.get(row.actor_user_id) if row.actor_user_id is not None else None
        rows.append(
            {
                **_task_identity_export_fields(session, task=task, case=case),
                "task_timer_event_uuid": str(row.id),
                "task_work_artifact_uuid": (
                    str(row.task_work_artifact_id)
                    if row.task_work_artifact_id is not None
                    else None
                ),
                "artifact_scope_status": scope_status,
                "event_type": event_type,
                "event_occurred_at": _export_datetime(row.occurred_at),
                "event_occurred_at_source": _event_occurred_at_source(row),
                "server_received_at": _export_datetime(getattr(row, "server_received_at", None)),
                "client_occurred_at": client_occurred_at,
                "client_sent_at": _export_datetime(getattr(row, "client_sent_at", None)),
                "reconstructed_client_occurred_at": reconstructed_client_occurred_at,
                "client_timestamp_source": client_timestamp_source,
                "activity_id": str(row.activity_id) if row.activity_id is not None else None,
                "client_activity_id": str(row.activity_id) if row.activity_id is not None else None,
                "client_event_id": getattr(row, "client_event_id", None),
                "client_id": getattr(row, "client_id", None),
                "client_session_id": getattr(row, "client_session_id", None),
                "client_sequence": getattr(row, "client_sequence", None),
                "raw_elapsed_seconds": raw_elapsed_seconds,
                "system_active_seconds": system_active_seconds,
                "client_reported_raw_elapsed_seconds": reported_raw,
                "client_reported_system_active_seconds": reported_active,
                "client_reported_active_exceeded_raw": _nonnegative_int(reported_active)
                > _nonnegative_int(reported_raw),
                "metadata": metadata if isinstance(metadata, dict) else {},
                "actor_username": actor.username if actor is not None else None,
                "actor_display_name": actor.display_name if actor is not None else None,
                "source_record_type": "task_event",
                "source_event_uuid": str(row.id),
            }
        )
    return rows


def _optional_task_timing_evidence_issue_model() -> Any | None:
    try:
        import study_app.models as models
    except ImportError:
        return None
    return getattr(models, "TaskTimingEvidenceIssue", None)


def _first_present_attr(row: Any, names: tuple[str, ...]) -> Any:
    for name in names:
        if hasattr(row, name):
            return getattr(row, name)
    return None


def _export_wire_string(value: Any) -> str | None:
    if value is None:
        return None
    return value.value if hasattr(value, "value") else str(value)


def _task_timing_evidence_issue_rows(session: Session) -> list[dict[str, Any]]:
    model = _optional_task_timing_evidence_issue_model()
    if model is None:
        return []
    bind = session.get_bind()
    if bind is not None and not inspect(bind).has_table(model.__tablename__):
        return []

    from study_app.models import Case, Task
    from study_app.services.public_ids import task_identity_fields

    tasks = {task.id: task for task in session.exec(select(Task)).all()}
    cases = {case.id: case for case in session.exec(select(Case)).all()}
    statement = select(model)
    order_columns = []
    if hasattr(model, "created_at"):
        order_columns.append(sql_attr(model.created_at))
    if hasattr(model, "id"):
        order_columns.append(sql_attr(model.id))
    if order_columns:
        statement = statement.order_by(*order_columns)
    issues = list(session.exec(statement).all())

    rows: list[dict[str, Any]] = []
    for issue in issues:
        task_id = _first_present_attr(issue, ("task_id", "task_uuid"))
        case_id = _first_present_attr(issue, ("case_id", "case_uuid"))
        artifact_id = _first_present_attr(
            issue,
            ("task_work_artifact_id", "artifact_id", "task_work_artifact_uuid"),
        )
        task = tasks.get(task_id)
        case = cases.get(case_id) if case_id is not None else None
        if case is None and task is not None:
            case = cases.get(task.case_id)
        payload: dict[str, Any] = {
            "task_timing_evidence_issue_uuid": (
                str(issue.id) if getattr(issue, "id", None) is not None else None
            ),
            "task_uuid": str(task_id) if task_id is not None else None,
            "case_uuid": str(case.id) if case is not None else (str(case_id) if case_id else None),
            "task_work_artifact_uuid": str(artifact_id) if artifact_id is not None else None,
            "phase": _export_wire_string(
                _first_present_attr(issue, ("phase", "timing_phase", "task_phase"))
            ),
            "status": _export_wire_string(
                _first_present_attr(issue, ("status", "evidence_status", "issue_status"))
            ),
            "severity": _export_wire_string(_first_present_attr(issue, ("severity", "level"))),
            "issue_code": _export_wire_string(
                _first_present_attr(issue, ("issue_code", "code", "reason_code", "reason"))
            ),
            "command_id": _export_wire_string(_first_present_attr(issue, ("command_id",))),
            "command_type": _export_wire_string(_first_present_attr(issue, ("command_type",))),
            "degradation_kind": _export_wire_string(
                _first_present_attr(issue, ("degradation_kind", "kind", "issue_kind"))
            ),
            "source": _export_wire_string(
                _first_present_attr(issue, ("source", "evidence_source", "detected_source"))
            ),
            "source_event_uuid": (
                str(_first_present_attr(issue, ("source_event_id", "task_event_id")))
                if _first_present_attr(issue, ("source_event_id", "task_event_id")) is not None
                else None
            ),
            "detected_at": _export_datetime(
                _first_present_attr(issue, ("detected_at", "created_at"))
            ),
            "resolved_at": _export_datetime(_first_present_attr(issue, ("resolved_at",))),
            "diagnostic_counts_json": (
                _first_present_attr(issue, ("diagnostic_counts_json",)) or {}
            ),
        }
        if task is not None and case is not None:
            identity = task_identity_fields(session, case=case, task=task)
            payload.update(
                {
                    "task_id": identity["task_id"],
                    "case_id": identity["case_id"],
                    "case_display_name": identity["case_display_name"],
                    "workstream_id": identity["workstream_id"],
                    "workflow_step_id": identity["workflow_step_id"],
                    "role": task.role.value if hasattr(task.role, "value") else str(task.role),
                }
            )
        else:
            payload.update(
                {
                    "task_id": None,
                    "case_id": None,
                    "case_display_name": None,
                    "workstream_id": None,
                    "workflow_step_id": None,
                    "role": None,
                }
            )
        rows.append(payload)
    return rows


def _timing_issue_is_active_degradation(issue: dict[str, Any]) -> bool:
    status = issue.get("status")
    if isinstance(status, str) and status in {"resolved", "suppressed", "cleared"}:
        return False
    return issue.get("resolved_at") is None and isinstance(issue.get("phase"), str)


def _timing_issue_summary_fields(issues: list[dict[str, Any]]) -> dict[str, Any]:
    active_issues = [issue for issue in issues if _timing_issue_is_active_degradation(issue)]
    phases = sorted(
        {
            phase
            for phase in (issue.get("phase") for issue in active_issues)
            if isinstance(phase, str) and phase
        }
    )
    issue_codes = sorted(
        {
            issue_code
            for issue_code in (issue.get("issue_code") for issue in active_issues)
            if isinstance(issue_code, str) and issue_code
        }
    )
    return {
        "degraded_timing_issue_count": len(active_issues),
        "degraded_timing_phases_json": phases,
        "degraded_timing_issue_codes_json": issue_codes,
        "initial_plan_timing_degraded": "initial_plan" in phases,
        "task_plan_timing_degraded": "task_plan" in phases,
    }


def _task_step_timing_export_fields(
    *,
    role_value: str | None,
    work_kind_value: str | None,
    timing: Any,
    step_timing: Any,
) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "step_timing_source": "task_events",
        "step_timing_status": "not_applicable",
        "step_timing_missing_reason": None,
        "step_timing_tagged_event_count": step_timing.tagged_event_count,
    }
    valid_raw_seconds = 0
    valid_active_seconds = 0
    for step_key, field_prefix in CORRECTION_STEP_TIMING_KEYS:
        step = step_timing.by_step.get(step_key)
        raw_seconds = step.raw_elapsed_seconds if step is not None else 0
        active_seconds = step.system_active_seconds if step is not None else 0
        fields[f"step_{field_prefix}_raw_elapsed_seconds"] = raw_seconds
        fields[f"step_{field_prefix}_system_active_seconds"] = active_seconds
        valid_raw_seconds += raw_seconds
        valid_active_seconds += active_seconds
    fields["step_unattributed_raw_elapsed_seconds"] = step_timing.unattributed_raw_elapsed_seconds
    fields["step_unattributed_system_active_seconds"] = (
        step_timing.unattributed_system_active_seconds
    )

    requires_step_timing = role_value == "A" and work_kind_value == "rater_correction"
    if not requires_step_timing:
        return fields

    has_any_timing = timing.raw_elapsed_seconds > 0 or timing.system_active_seconds > 0
    has_valid_timing = valid_raw_seconds > 0 or valid_active_seconds > 0
    has_unattributed_timing = step_timing.has_unattributed_timing
    if not has_any_timing:
        fields["step_timing_status"] = "satisfied"
    elif not has_valid_timing:
        fields["step_timing_status"] = "legacy_unattributed"
        fields["step_timing_missing_reason"] = "legacy_unattributed_anes_a_correction_step_timing"
    elif has_unattributed_timing:
        fields["step_timing_status"] = "partial"
        fields["step_timing_missing_reason"] = "partial_unattributed_anes_a_correction_step_timing"
    else:
        fields["step_timing_status"] = "satisfied"
    return fields


def _task_timing_summary_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import Case, Task, TaskEvent, User
    from study_app.services.task_timer_events import (
        compute_canonical_artifact_timing,
        compute_step_timing_summary,
    )
    from study_app.services.task_timing_evidence import task_work_artifact_timing_evidence_status

    tasks = list(session.exec(select(Task).order_by(sql_attr(Task.created_at))).all())
    cases = {case.id: case for case in session.exec(select(Case)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    artifacts_by_task_id = load_full_history_task_work_artifacts_for_tasks(
        session,
        tasks=tasks,
    )
    events_by_artifact_id: dict[UUID, list[TaskEvent]] = {}
    for event in session.exec(select(TaskEvent)).all():
        if event.task_work_artifact_id is not None:
            events_by_artifact_id.setdefault(event.task_work_artifact_id, []).append(event)
    issues_by_artifact_uuid: dict[str, list[dict[str, Any]]] = {}
    for issue in _task_timing_evidence_issue_rows(session):
        artifact_uuid = issue.get("task_work_artifact_uuid")
        if isinstance(artifact_uuid, str):
            issues_by_artifact_uuid.setdefault(artifact_uuid, []).append(issue)
    rows: list[dict[str, Any]] = []
    for task in tasks:
        case = cases.get(task.case_id)
        if case is None:
            continue
        for artifact in artifacts_by_task_id.get(task.id, []):
            task_events = events_by_artifact_id.get(artifact.id, [])
            timing = compute_canonical_artifact_timing(
                task_events,
                self_reported_inactive_seconds=artifact.self_reported_inactive_seconds,
            )
            step_timing = compute_step_timing_summary(task_events)
            role_value = _role_value(task.role)
            work_kind_value = (
                artifact.work_kind.value
                if hasattr(artifact.work_kind, "value")
                else str(artifact.work_kind)
            )
            timing_evidence = task_work_artifact_timing_evidence_status(
                session,
                task=task,
                artifact=artifact,
                actor=users.get(artifact.owner_user_id),
                command_type=analysis_timing_command_for_task(task),
            )
            timing_issue_fields = _timing_issue_summary_fields(
                issues_by_artifact_uuid.get(str(artifact.id), [])
            )
            rows.append(
                {
                    **_task_identity_export_fields(session, task=task, case=case),
                    "task_work_artifact_uuid": str(artifact.id),
                    "artifact_status": artifact.status.value
                    if hasattr(artifact.status, "value")
                    else str(artifact.status),
                    "work_kind": artifact.work_kind.value
                    if hasattr(artifact.work_kind, "value")
                    else str(artifact.work_kind),
                    "correction_request_id": (
                        str(artifact.correction_request_id)
                        if artifact.correction_request_id is not None
                        else None
                    ),
                    "timer_state": artifact.timer_state.value
                    if hasattr(artifact.timer_state, "value")
                    else str(artifact.timer_state),
                    "opened_at": _export_datetime(artifact.opened_at),
                    "elapsed_timer_anchor_at": _export_datetime(artifact.elapsed_timer_anchor_at),
                    "started_at": _export_datetime(artifact.started_at),
                    "questionnaire_started_at": _export_datetime(artifact.questionnaire_started_at),
                    "submitted_at": _export_datetime(artifact.submitted_at),
                    "locked_at": _export_datetime(artifact.locked_at),
                    "timing_evidence_contract": str(timing_evidence.contract),
                    "timing_evidence_status": timing_evidence.status.value,
                    "timing_evidence_requirement": timing_evidence.requirement.value,
                    "timing_evidence_source": timing_evidence.source.value,
                    "timing_evidence_reason_code": timing_evidence.reason_code,
                    "has_client_authored_task_started": (
                        timing_evidence.has_client_authored_task_started
                    ),
                    "legacy_timing_export_run_id": (
                        str(timing_evidence.legacy_timing_export_run_id)
                        if timing_evidence.legacy_timing_export_run_id is not None
                        else None
                    ),
                    "legacy_timing_exported_at": _export_datetime(
                        timing_evidence.legacy_timing_exported_at
                    ),
                    **_legacy_timing_acceptance_export_fields(
                        artifact=artifact,
                        timing_evidence=timing_evidence,
                    ),
                    "timing_evidence_degradation_issue_id": (
                        str(timing_evidence.degradation_issue_id)
                        if getattr(timing_evidence, "degradation_issue_id", None) is not None
                        else None
                    ),
                    "timing_evidence_degradation_command_id": getattr(
                        timing_evidence,
                        "degradation_command_id",
                        None,
                    ),
                    **timing_issue_fields,
                    "canonical_timing_source": "task_events",
                    "raw_elapsed_seconds": timing.raw_elapsed_seconds,
                    "system_active_seconds": timing.system_active_seconds,
                    "self_reported_inactive_seconds": _nonnegative_int(
                        artifact.self_reported_inactive_seconds
                    ),
                    "adjusted_active_seconds": timing.adjusted_active_seconds,
                    "initial_plan_raw_elapsed_seconds": timing.initial_plan_raw_elapsed_seconds,
                    "initial_plan_active_seconds": timing.initial_plan_active_seconds,
                    "plan_completion_raw_elapsed_seconds": (
                        timing.plan_completion_raw_elapsed_seconds
                    ),
                    "plan_completion_active_seconds": timing.plan_completion_active_seconds,
                    **_task_step_timing_export_fields(
                        role_value=role_value,
                        work_kind_value=work_kind_value,
                        timing=timing,
                        step_timing=step_timing,
                    ),
                    "client_reported_terminal_snapshot_source": (
                        "task_work_artifact.milestone_timings_json"
                    ),
                    "client_reported_milestone_timings_json": (
                        artifact.milestone_timings_json or {}
                    ),
                    "persisted_timing_source": "task_work_artifact",
                    "persisted_raw_elapsed_seconds": artifact.raw_elapsed_seconds,
                    "persisted_system_active_seconds": artifact.system_active_seconds,
                    "persisted_adjusted_active_seconds": artifact.adjusted_active_seconds,
                    "persisted_initial_plan_raw_elapsed_seconds": (
                        artifact.initial_plan_raw_elapsed_seconds
                    ),
                    "persisted_initial_plan_active_seconds": (artifact.initial_plan_active_seconds),
                    "persisted_plan_completion_raw_elapsed_seconds": (
                        artifact.plan_completion_raw_elapsed_seconds
                    ),
                    "persisted_plan_completion_active_seconds": (
                        artifact.plan_completion_active_seconds
                    ),
                    "persisted_active_exceeded_raw": _nonnegative_int(
                        artifact.system_active_seconds
                    )
                    > _nonnegative_int(artifact.raw_elapsed_seconds),
                }
            )
    return rows


def _role_value(value: Any) -> str | None:
    if value is None:
        return None
    return value.value if hasattr(value, "value") else str(value)


def _study_component_4_timing_rows(session: Session) -> list[dict[str, Any]]:
    case_rows = _case_rows(session)
    timing_summary_rows = _task_timing_summary_rows(session)
    return _study_component_4_timing_rows_from_sources(
        session,
        case_rows=case_rows,
        timing_summary_rows=timing_summary_rows,
    )


def _component_timing_data_quality(
    *,
    analysis_ready: bool,
    selected_timing_sources: set[str],
) -> str:
    if not analysis_ready:
        return "incomplete"
    if LEGACY_ACCEPTED_TIMING_SOURCE in selected_timing_sources:
        return LEGACY_ACCEPTED_TIMING_SOURCE
    if LEGACY_EXPORTED_TIMING_SOURCE in selected_timing_sources:
        return LEGACY_EXPORTED_TIMING_SOURCE
    return "durable_task_events"


def _aggregate_step_timing_status(rows: list[dict[str, Any]]) -> tuple[str, str | None]:
    statuses = [
        status
        for row in rows
        if isinstance(status := row.get("step_timing_status"), str) and status != "not_applicable"
    ]
    reasons = sorted(
        {
            reason
            for row in rows
            if isinstance(reason := row.get("step_timing_missing_reason"), str) and reason
        }
    )
    if any(status == "partial" for status in statuses):
        return "partial", ";".join(reasons) or "partial_unattributed_anes_a_correction_step_timing"
    if any(status == "legacy_unattributed" for status in statuses):
        return (
            "legacy_unattributed",
            ";".join(reasons) or "legacy_unattributed_anes_a_correction_step_timing",
        )
    if any(status == "satisfied" for status in statuses):
        return "satisfied", None
    return "not_applicable", None


def _study_component_4_timing_rows_from_sources(
    session: Session,
    *,
    case_rows: list[dict[str, Any]],
    timing_summary_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    from study_app.models import Case, StudyRole, Task, TaskFinal

    cases = list(session.exec(select(Case).order_by(sql_attr(Case.created_at), sql_attr(Case.id))))
    tasks = list(session.exec(select(Task).order_by(sql_attr(Task.created_at), sql_attr(Task.id))))
    task_ids = [task.id for task in tasks]
    if task_ids:
        task_finals = list(
            session.exec(select(TaskFinal).where(sql_attr(TaskFinal.task_id).in_(task_ids))).all()
        )
    else:
        task_finals = []
    case_export_rows = {row["case_uuid"]: row for row in case_rows}
    summaries_by_artifact_uuid = {
        row["task_work_artifact_uuid"]: row for row in timing_summary_rows
    }
    summaries_by_case_role: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in timing_summary_rows:
        role = row.get("role")
        case_uuid = row.get("case_uuid")
        if isinstance(role, str) and isinstance(case_uuid, str):
            summaries_by_case_role.setdefault((case_uuid, role), []).append(row)

    tasks_by_case_role: dict[tuple[UUID, str], Task] = {}
    for task in tasks:
        role = _role_value(task.role)
        if role is None:
            continue
        tasks_by_case_role[(task.case_id, role)] = task

    finals_by_id = {final.id: final for final in task_finals}
    finals_by_task_id: dict[UUID, list[TaskFinal]] = {}
    for final in task_finals:
        finals_by_task_id.setdefault(final.task_id, []).append(final)

    def final_sort_key(final: TaskFinal) -> tuple[int, datetime, datetime, str]:
        return (
            int(final.final_version or 0),
            final.submitted_at,
            final.created_at,
            str(final.id),
        )

    def canonical_artifact_uuids(task: Task | None) -> set[str] | None:
        if task is None:
            return None
        finals = finals_by_task_id.get(task.id)
        if not finals:
            return None
        current = max(finals, key=final_sort_key)
        chain_artifact_ids: set[str] = set()
        visited_final_ids: set[UUID] = set()
        while current is not None and current.id not in visited_final_ids:
            visited_final_ids.add(current.id)
            chain_artifact_ids.add(str(current.task_work_artifact_id))
            if current.supersedes_final_id is None:
                break
            current = finals_by_id.get(current.supersedes_final_id)
        return chain_artifact_ids

    component_4_case_ids = {
        task.case_id for task in tasks if _role_value(task.role) == StudyRole.D.value
    }

    timing_sum_fields = (
        "raw_elapsed_seconds",
        "system_active_seconds",
        "adjusted_active_seconds",
        "initial_plan_raw_elapsed_seconds",
        "initial_plan_active_seconds",
        "plan_completion_raw_elapsed_seconds",
        "plan_completion_active_seconds",
        *TASK_STEP_TIMING_SUM_FIELDNAMES,
    )

    def summary_sort_key(row: dict[str, Any]) -> tuple[str, str, str, str]:
        return (
            row.get("locked_at") or "",
            row.get("submitted_at") or "",
            row.get("opened_at") or "",
            row.get("task_work_artifact_uuid") or "",
        )

    def terminal_summary(row: dict[str, Any]) -> bool:
        return row.get("artifact_status") in {"submitted", "locked"}

    def aggregate_role_summaries(
        candidates: list[dict[str, Any]],
        *,
        current_artifact_id: UUID | None,
        canonical_artifact_ids: set[str] | None,
    ) -> dict[str, Any] | None:
        if not candidates:
            return None
        current_summary = (
            summaries_by_artifact_uuid.get(str(current_artifact_id))
            if current_artifact_id is not None
            else None
        )
        if current_summary is not None and not terminal_summary(current_summary):
            return current_summary
        terminal_candidates = [row for row in candidates if terminal_summary(row)]
        if canonical_artifact_ids:
            terminal_candidates = [
                row
                for row in terminal_candidates
                if row.get("task_work_artifact_uuid") in canonical_artifact_ids
            ]
        if not terminal_candidates:
            return current_summary or max(candidates, key=summary_sort_key)
        base = (
            current_summary
            if current_summary is not None
            and terminal_summary(current_summary)
            and (
                not canonical_artifact_ids
                or current_summary.get("task_work_artifact_uuid") in canonical_artifact_ids
            )
            else max(terminal_candidates, key=summary_sort_key)
        )
        aggregate = dict(base)
        for field_name in timing_sum_fields:
            aggregate[field_name] = sum(
                value
                for value in (summary_int(row, field_name) for row in terminal_candidates)
                if value is not None
            )
        evidence_statuses = [
            row.get("timing_evidence_status")
            for row in terminal_candidates
            if isinstance(row.get("timing_evidence_status"), str)
        ]
        aggregate["timing_evidence_status"] = (
            "satisfied"
            if evidence_statuses and all(status == "satisfied" for status in evidence_statuses)
            else next((status for status in evidence_statuses if status != "satisfied"), None)
        )
        aggregate["initial_plan_timing_degraded"] = any(
            summary_bool(row, "initial_plan_timing_degraded") for row in terminal_candidates
        )
        aggregate["task_plan_timing_degraded"] = any(
            summary_bool(row, "task_plan_timing_degraded") for row in terminal_candidates
        )
        aggregate["degraded_timing_issue_count"] = sum(
            summary_int(row, "degraded_timing_issue_count") or 0 for row in terminal_candidates
        )
        aggregate["degraded_timing_phases_json"] = sorted(
            {
                phase
                for row in terminal_candidates
                for phase in row.get("degraded_timing_phases_json", [])
                if isinstance(phase, str)
            }
        )
        aggregate["degraded_timing_issue_codes_json"] = sorted(
            {
                issue_code
                for row in terminal_candidates
                for issue_code in row.get("degraded_timing_issue_codes_json", [])
                if isinstance(issue_code, str)
            }
        )
        step_status, step_missing_reason = _aggregate_step_timing_status(terminal_candidates)
        aggregate["step_timing_status"] = step_status
        aggregate["step_timing_missing_reason"] = step_missing_reason
        return aggregate

    def select_role_summary(case: Case, role: StudyRole) -> dict[str, Any] | None:
        role_value = role.value
        task = tasks_by_case_role.get((case.id, role_value))
        candidates = summaries_by_case_role.get((str(case.id), role_value), [])
        return aggregate_role_summaries(
            candidates,
            current_artifact_id=task.current_work_artifact_id if task is not None else None,
            canonical_artifact_ids=canonical_artifact_uuids(task),
        )

    def summary_int(summary: dict[str, Any] | None, key: str) -> int | None:
        value = summary.get(key) if summary is not None else None
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    def summary_bool(summary: dict[str, Any] | None, key: str) -> bool:
        value = summary.get(key) if summary is not None else None
        return bool(value) if isinstance(value, bool) else False

    rows: list[dict[str, Any]] = []
    for case in cases:
        if case.id not in component_4_case_ids:
            continue
        case_row = case_export_rows.get(str(case.id), {})
        anes_a = select_role_summary(case, StudyRole.A)
        anes_d = select_role_summary(case, StudyRole.D)
        missing_reasons: list[str] = []
        if anes_a is None:
            missing_reasons.append("missing_anes_a_timing")
        if anes_d is None:
            missing_reasons.append("missing_anes_d_timing")
        if anes_a is not None and anes_a.get("artifact_status") not in {"submitted", "locked"}:
            missing_reasons.append("anes_a_artifact_not_submitted_or_locked")
        if anes_d is not None and anes_d.get("artifact_status") not in {"submitted", "locked"}:
            missing_reasons.append("anes_d_artifact_not_submitted_or_locked")
        if anes_a is not None and anes_a.get("timing_evidence_status") != "satisfied":
            missing_reasons.append("missing_anes_a_timing_evidence")
        if anes_d is not None and anes_d.get("timing_evidence_status") != "satisfied":
            missing_reasons.append("missing_anes_d_timing_evidence")
        if anes_a is not None and anes_a.get("timing_evidence_status") == "degraded":
            missing_reasons.append("degraded_anes_a_timing_evidence")
        if anes_d is not None and anes_d.get("timing_evidence_status") == "degraded":
            missing_reasons.append("degraded_anes_d_timing_evidence")
        if summary_bool(anes_a, "initial_plan_timing_degraded"):
            missing_reasons.append("degraded_anes_a_initial_plan_timing_evidence")
        if summary_bool(anes_d, "task_plan_timing_degraded"):
            missing_reasons.append("degraded_anes_d_task_plan_timing_evidence")
        anes_a_step_timing_status = anes_a.get("step_timing_status") if anes_a is not None else None
        if anes_a_step_timing_status in STEP_TIMING_BLOCKING_STATUSES:
            missing_reasons.append("anes_a_correction_step_timing_unattributed")

        anes_a_actual = summary_int(anes_a, "initial_plan_raw_elapsed_seconds")
        anes_a_active = summary_int(anes_a, "initial_plan_active_seconds")
        anes_d_actual = summary_int(anes_d, "plan_completion_raw_elapsed_seconds")
        anes_d_active = summary_int(anes_d, "plan_completion_active_seconds")
        for value, reason in (
            (anes_a_actual, "missing_anes_a_actual_seconds_to_anesthetic_plan"),
            (anes_d_actual, "missing_anes_d_actual_seconds_to_anesthetic_plan"),
        ):
            if value is None or value <= 0:
                missing_reasons.append(reason)
        for value, reason in (
            (anes_a_active, "missing_anes_a_active_seconds_to_anesthetic_plan"),
            (anes_d_active, "missing_anes_d_active_seconds_to_anesthetic_plan"),
        ):
            if value is None:
                missing_reasons.append(reason)

        analysis_ready = not missing_reasons
        actual_delta = (
            anes_d_actual - anes_a_actual
            if anes_d_actual is not None and anes_a_actual is not None
            else None
        )
        active_delta = (
            anes_d_active - anes_a_active
            if anes_d_active is not None and anes_a_active is not None
            else None
        )
        selected_timing_sources = {
            source
            for source in (
                anes_a.get("timing_evidence_source") if anes_a is not None else None,
                anes_d.get("timing_evidence_source") if anes_d is not None else None,
            )
            if isinstance(source, str) and source != "none"
        }
        timing_data_quality = _component_timing_data_quality(
            analysis_ready=analysis_ready,
            selected_timing_sources=selected_timing_sources,
        )
        rows.append(
            {
                "case_uuid": str(case.id),
                "case_id": case_row.get("case_id"),
                "case_display_name": case_row.get("case_display_name"),
                "subset_selected": bool(getattr(case, "subset_selected", False)),
                "analysis_ready": analysis_ready,
                "missing_reason": ";".join(missing_reasons),
                "anes_a_task_uuid": anes_a.get("task_uuid") if anes_a is not None else None,
                "anes_a_task_id": anes_a.get("task_id") if anes_a is not None else None,
                "anes_a_task_work_artifact_uuid": (
                    anes_a.get("task_work_artifact_uuid") if anes_a is not None else None
                ),
                "anes_a_artifact_status": (
                    anes_a.get("artifact_status") if anes_a is not None else None
                ),
                "anes_a_submitted_at": anes_a.get("submitted_at") if anes_a is not None else None,
                "anes_a_locked_at": anes_a.get("locked_at") if anes_a is not None else None,
                "anes_a_timing_evidence_contract": (
                    anes_a.get("timing_evidence_contract") if anes_a is not None else None
                ),
                "anes_a_timing_evidence_status": (
                    anes_a.get("timing_evidence_status") if anes_a is not None else None
                ),
                "anes_a_timing_evidence_source": (
                    anes_a.get("timing_evidence_source") if anes_a is not None else None
                ),
                "anes_a_timing_evidence_degradation_issue_id": (
                    anes_a.get("timing_evidence_degradation_issue_id")
                    if anes_a is not None
                    else None
                ),
                "anes_a_timing_evidence_degradation_command_id": (
                    anes_a.get("timing_evidence_degradation_command_id")
                    if anes_a is not None
                    else None
                ),
                "anes_a_legacy_timing_accepted_at": (
                    anes_a.get("legacy_timing_accepted_at") if anes_a is not None else None
                ),
                "anes_a_legacy_timing_accepted_by_user_id": (
                    anes_a.get("legacy_timing_accepted_by_user_id") if anes_a is not None else None
                ),
                "anes_a_legacy_timing_acceptance_source": (
                    anes_a.get("legacy_timing_acceptance_source") if anes_a is not None else None
                ),
                "anes_a_legacy_timing_acceptance_reason": (
                    anes_a.get("legacy_timing_acceptance_reason") if anes_a is not None else None
                ),
                "anes_a_initial_plan_timing_degraded": summary_bool(
                    anes_a,
                    "initial_plan_timing_degraded",
                ),
                "anes_a_degraded_timing_issue_count": (
                    anes_a.get("degraded_timing_issue_count") if anes_a is not None else None
                ),
                "anes_a_degraded_timing_phases_json": (
                    anes_a.get("degraded_timing_phases_json") if anes_a is not None else []
                ),
                "anes_a_degraded_timing_issue_codes_json": (
                    anes_a.get("degraded_timing_issue_codes_json") if anes_a is not None else []
                ),
                "anes_a_correction_step_timing_status": (
                    anes_a.get("step_timing_status") if anes_a is not None else None
                ),
                "anes_a_correction_step_timing_missing_reason": (
                    anes_a.get("step_timing_missing_reason") if anes_a is not None else None
                ),
                **{
                    component_field: summary_int(anes_a, task_field)
                    for task_field, component_field in COMPONENT_4_CORRECTION_STEP_FIELD_MAP
                },
                "anes_a_actual_seconds_to_anesthetic_plan": anes_a_actual,
                "anes_a_active_seconds_to_anesthetic_plan": anes_a_active,
                "anes_d_task_uuid": anes_d.get("task_uuid") if anes_d is not None else None,
                "anes_d_task_id": anes_d.get("task_id") if anes_d is not None else None,
                "anes_d_task_work_artifact_uuid": (
                    anes_d.get("task_work_artifact_uuid") if anes_d is not None else None
                ),
                "anes_d_artifact_status": (
                    anes_d.get("artifact_status") if anes_d is not None else None
                ),
                "anes_d_submitted_at": anes_d.get("submitted_at") if anes_d is not None else None,
                "anes_d_locked_at": anes_d.get("locked_at") if anes_d is not None else None,
                "anes_d_timing_evidence_contract": (
                    anes_d.get("timing_evidence_contract") if anes_d is not None else None
                ),
                "anes_d_timing_evidence_status": (
                    anes_d.get("timing_evidence_status") if anes_d is not None else None
                ),
                "anes_d_timing_evidence_source": (
                    anes_d.get("timing_evidence_source") if anes_d is not None else None
                ),
                "anes_d_timing_evidence_degradation_issue_id": (
                    anes_d.get("timing_evidence_degradation_issue_id")
                    if anes_d is not None
                    else None
                ),
                "anes_d_timing_evidence_degradation_command_id": (
                    anes_d.get("timing_evidence_degradation_command_id")
                    if anes_d is not None
                    else None
                ),
                "anes_d_legacy_timing_accepted_at": (
                    anes_d.get("legacy_timing_accepted_at") if anes_d is not None else None
                ),
                "anes_d_legacy_timing_accepted_by_user_id": (
                    anes_d.get("legacy_timing_accepted_by_user_id") if anes_d is not None else None
                ),
                "anes_d_legacy_timing_acceptance_source": (
                    anes_d.get("legacy_timing_acceptance_source") if anes_d is not None else None
                ),
                "anes_d_legacy_timing_acceptance_reason": (
                    anes_d.get("legacy_timing_acceptance_reason") if anes_d is not None else None
                ),
                "anes_d_task_plan_timing_degraded": summary_bool(
                    anes_d,
                    "task_plan_timing_degraded",
                ),
                "anes_d_degraded_timing_issue_count": (
                    anes_d.get("degraded_timing_issue_count") if anes_d is not None else None
                ),
                "anes_d_degraded_timing_phases_json": (
                    anes_d.get("degraded_timing_phases_json") if anes_d is not None else []
                ),
                "anes_d_degraded_timing_issue_codes_json": (
                    anes_d.get("degraded_timing_issue_codes_json") if anes_d is not None else []
                ),
                "anes_d_actual_seconds_to_anesthetic_plan": anes_d_actual,
                "anes_d_active_seconds_to_anesthetic_plan": anes_d_active,
                "anes_d_minus_anes_a_actual_seconds": actual_delta if analysis_ready else None,
                "anes_d_minus_anes_a_active_seconds": active_delta if analysis_ready else None,
                "canonical_timing_source": "task_events",
                "timing_data_quality": timing_data_quality,
            }
        )
    return rows


@dataclass(slots=True)
class ExportDataset:
    case_rows: list[dict[str, Any]]
    utility_questionnaire_response_rows: list[dict[str, Any]]
    task_timing_summary_rows: list[dict[str, Any]]
    study_component_4_timing_rows: list[dict[str, Any]]


def _export_dataset(session: Session) -> ExportDataset:
    case_rows = _case_rows(session)
    utility_questionnaire_response_rows = _utility_questionnaire_response_rows(session)
    task_timing_summary_rows = _task_timing_summary_rows(session)
    study_component_4_timing_rows = _study_component_4_timing_rows_from_sources(
        session,
        case_rows=case_rows,
        timing_summary_rows=task_timing_summary_rows,
    )
    return ExportDataset(
        case_rows=case_rows,
        utility_questionnaire_response_rows=utility_questionnaire_response_rows,
        task_timing_summary_rows=task_timing_summary_rows,
        study_component_4_timing_rows=study_component_4_timing_rows,
    )


def _task_timing_diagnostic_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import TaskEvent
    from study_app.services.task_timer_events import compute_canonical_timing

    summaries = _task_timing_summary_rows(session)
    timer_events = _task_timer_event_rows(session)
    events_by_artifact_uuid: dict[str, list[dict[str, Any]]] = {}
    for event in timer_events:
        artifact_uuid = event.get("task_work_artifact_uuid")
        if artifact_uuid is not None:
            events_by_artifact_uuid.setdefault(artifact_uuid, []).append(event)

    rows: list[dict[str, Any]] = []
    for summary in summaries:
        artifact_uuid = summary["task_work_artifact_uuid"]
        task_events = events_by_artifact_uuid.get(artifact_uuid, [])
        source_events = session.exec(
            select(TaskEvent).where(TaskEvent.task_work_artifact_id == UUID(artifact_uuid))
        ).all()
        reconstructed = compute_canonical_timing(source_events)
        event_raw_values = [
            _nonnegative_int(event.get("client_reported_raw_elapsed_seconds"))
            for event in task_events
            if event.get("client_reported_raw_elapsed_seconds") is not None
        ]
        event_active_values = [
            _nonnegative_int(event.get("client_reported_system_active_seconds"))
            for event in task_events
            if event.get("client_reported_system_active_seconds") is not None
        ]
        event_max_raw = max(event_raw_values, default=0)
        event_max_active = max(event_active_values, default=0)
        rows.append(
            {
                "diagnostic_kind": "artifact_timing",
                "task_uuid": summary["task_uuid"],
                "case_uuid": summary["case_uuid"],
                "task_id": summary["task_id"],
                "case_id": summary["case_id"],
                "case_display_name": summary["case_display_name"],
                "workstream_id": summary["workstream_id"],
                "workflow_step_id": summary["workflow_step_id"],
                "role": summary["role"],
                "task_work_artifact_uuid": summary["task_work_artifact_uuid"],
                "event_count": len(task_events),
                "client_activity_id_count": sum(
                    1 for event in task_events if event.get("client_activity_id") is not None
                ),
                "client_event_id_count": sum(
                    1 for event in task_events if event.get("client_event_id") is not None
                ),
                "client_timer_identity_count": sum(
                    1
                    for event in task_events
                    if event.get("client_event_id") is not None
                    or event.get("client_activity_id") is not None
                ),
                "client_timestamp_count": sum(
                    1 for event in task_events if event.get("client_occurred_at") is not None
                ),
                "reconstructed_client_timestamp_count": sum(
                    1
                    for event in task_events
                    if event.get("reconstructed_client_occurred_at") is not None
                ),
                "client_event_max_raw_elapsed_seconds": max(
                    event_max_raw,
                    event_max_active,
                ),
                "client_event_max_system_active_seconds": event_max_active,
                "reconstructed_raw_elapsed_seconds": reconstructed.raw_elapsed_seconds,
                "recomputed_timing_source": "task_events",
                "recomputed_system_active_seconds": reconstructed.system_active_seconds,
                "reconstructed_active_segment_count": len(reconstructed.active_segments),
                "reconstructed_active_segments": [
                    {
                        "started_at": _export_datetime(segment.started_at),
                        "ended_at": _export_datetime(segment.ended_at),
                        "active_seconds": segment.active_seconds,
                        "capped": segment.capped,
                    }
                    for segment in reconstructed.active_segments
                ],
                "canonical_raw_elapsed_seconds": summary["raw_elapsed_seconds"],
                "canonical_system_active_seconds": summary["system_active_seconds"],
                "canonical_adjusted_active_seconds": summary["adjusted_active_seconds"],
                "persisted_raw_elapsed_seconds": summary["persisted_raw_elapsed_seconds"],
                "persisted_system_active_seconds": summary["persisted_system_active_seconds"],
                "persisted_active_exceeded_raw": summary["persisted_active_exceeded_raw"],
                "client_reported_active_exceeded_raw": any(
                    bool(event.get("client_reported_active_exceeded_raw")) for event in task_events
                ),
                "has_client_activity_ids": any(
                    event.get("client_activity_id") is not None for event in task_events
                ),
                "has_client_event_ids": any(
                    event.get("client_event_id") is not None for event in task_events
                ),
                "has_client_timer_identity": any(
                    event.get("client_event_id") is not None
                    or event.get("client_activity_id") is not None
                    for event in task_events
                ),
                "has_client_or_reconstructed_timestamps": any(
                    event.get("client_occurred_at") is not None
                    or event.get("reconstructed_client_occurred_at") is not None
                    for event in task_events
                ),
            }
        )
    for event in timer_events:
        if event.get("artifact_scope_status") == "explicit":
            continue
        rows.append(
            {
                "diagnostic_kind": "unscoped_or_unknown_timing_event",
                "task_uuid": event["task_uuid"],
                "case_uuid": event["case_uuid"],
                "task_id": event["task_id"],
                "case_id": event["case_id"],
                "case_display_name": event["case_display_name"],
                "workstream_id": event["workstream_id"],
                "workflow_step_id": event["workflow_step_id"],
                "role": event["role"],
                "task_work_artifact_uuid": event.get("task_work_artifact_uuid"),
                "event_count": 1,
                "client_activity_id_count": 1 if event.get("client_activity_id") else 0,
                "client_event_id_count": 1 if event.get("client_event_id") else 0,
                "client_timer_identity_count": (
                    1 if event.get("client_event_id") or event.get("client_activity_id") else 0
                ),
                "client_timestamp_count": 1 if event.get("client_occurred_at") else 0,
                "reconstructed_client_timestamp_count": 0,
                "client_event_max_raw_elapsed_seconds": max(
                    _nonnegative_int(event.get("client_reported_raw_elapsed_seconds")),
                    _nonnegative_int(event.get("client_reported_system_active_seconds")),
                ),
                "client_event_max_system_active_seconds": _nonnegative_int(
                    event.get("client_reported_system_active_seconds")
                ),
                "reconstructed_raw_elapsed_seconds": 0,
                "recomputed_timing_source": "task_events",
                "recomputed_system_active_seconds": 0,
                "reconstructed_active_segment_count": 0,
                "reconstructed_active_segments": [],
                "canonical_raw_elapsed_seconds": 0,
                "canonical_system_active_seconds": 0,
                "canonical_adjusted_active_seconds": 0,
                "persisted_raw_elapsed_seconds": 0,
                "persisted_system_active_seconds": 0,
                "persisted_active_exceeded_raw": False,
                "client_reported_active_exceeded_raw": bool(
                    event.get("client_reported_active_exceeded_raw")
                ),
                "has_client_activity_ids": event.get("client_activity_id") is not None,
                "has_client_event_ids": event.get("client_event_id") is not None,
                "has_client_timer_identity": event.get("client_event_id") is not None
                or event.get("client_activity_id") is not None,
                "has_client_or_reconstructed_timestamps": event.get("client_occurred_at")
                is not None,
                "artifact_scope_status": event.get("artifact_scope_status"),
                "task_timer_event_uuid": event.get("task_timer_event_uuid"),
                "event_type": event.get("event_type"),
            }
        )
    return rows


def _task_work_artifact_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import Case, Task, TaskWorkArtifact, User
    from study_app.services.public_ids import task_identity_fields

    tasks = {task.id: task for task in session.exec(select(Task)).all()}
    cases = {case.id: case for case in session.exec(select(Case)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    rows: list[dict[str, Any]] = []
    for row in session.exec(
        select(TaskWorkArtifact).order_by(
            sql_attr(TaskWorkArtifact.created_at),
            sql_attr(TaskWorkArtifact.id),
        )
    ).all():
        payload = _model_dump_json_with_wire_values(
            row,
            wire_fields={
                "role",
                "status",
                "task_step",
                "timer_state",
                "timing_evidence_contract",
                "work_kind",
            },
        )
        payload["task_work_artifact_uuid"] = payload.pop("id")
        payload["task_uuid"] = payload.pop("task_id")
        payload["case_uuid"] = payload.pop("case_id")
        payload["client_reported_milestone_timings_json"] = payload.pop(
            "milestone_timings_json",
            {},
        )
        task = tasks.get(row.task_id)
        case = cases.get(row.case_id)
        if task is not None and case is not None:
            identity = task_identity_fields(session, case=case, task=task)
            payload["task_id"] = identity["task_id"]
            payload["case_id"] = identity["case_id"]
            payload["case_display_name"] = identity["case_display_name"]
            payload["workstream_id"] = identity["workstream_id"]
            payload["workflow_step_id"] = identity["workflow_step_id"]
        else:
            payload["task_id"] = None
            payload["case_id"] = None
            payload["case_display_name"] = None
            payload["workstream_id"] = None
            payload["workflow_step_id"] = None
        owner = users.get(row.owner_user_id)
        payload["owner_username"] = owner.username if owner is not None else None
        payload["owner_display_name"] = owner.display_name if owner is not None else None
        rows.append(payload)
    return rows


def _task_final_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import Case, Task, TaskFinal, User
    from study_app.services.public_ids import task_identity_fields

    tasks = {task.id: task for task in session.exec(select(Task)).all()}
    cases = {case.id: case for case in session.exec(select(Case)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    rows: list[dict[str, Any]] = []
    for row in session.exec(select(TaskFinal).order_by(sql_attr(TaskFinal.created_at))).all():
        task = tasks.get(row.task_id)
        if task is None:
            continue
        case = cases.get(task.case_id)
        if case is None:
            continue
        identity = task_identity_fields(session, case=case, task=task)
        payload: dict[str, Any] = row.model_dump(mode="json")
        payload["task_uuid"] = str(task.id)
        payload["case_uuid"] = str(case.id)
        payload["task_id"] = identity["task_id"]
        payload["case_id"] = identity["case_id"]
        payload["case_display_name"] = identity["case_display_name"]
        payload["workstream_id"] = identity["workstream_id"]
        payload["workflow_step_id"] = identity["workflow_step_id"]
        payload["role"] = task.role.value if hasattr(task.role, "value") else str(task.role)
        payload["submitted_by_username"] = (
            users[row.submitted_by_user_id].username if row.submitted_by_user_id in users else None
        )
        payload["submitted_by_display_name"] = (
            users[row.submitted_by_user_id].display_name
            if row.submitted_by_user_id in users
            else None
        )
        rows.append(payload)
    return rows


def _text_entry_value(value: Any) -> Any:
    if isinstance(value, dict):
        return value.get("value")
    return value


def _utility_questionnaire_response_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.constants import CHART_REVIEW_SECTIONS
    from study_app.models import Case, StudyRole, Task, TaskFinal, User

    tasks = {task.id: task for task in session.exec(select(Task)).all()}
    cases = {case.id: case for case in session.exec(select(Case)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    rows: list[dict[str, Any]] = []
    utility_role_values = {StudyRole.A.value, StudyRole.B.value, StudyRole.C.value}
    for final in session.exec(
        select(TaskFinal).order_by(sql_attr(TaskFinal.submitted_at), sql_attr(TaskFinal.id))
    ).all():
        task = tasks.get(final.task_id)
        role_value = (
            task.role.value
            if task is not None and hasattr(task.role, "value")
            else str(task.role)
            if task is not None
            else None
        )
        if task is None or role_value not in utility_role_values:
            continue
        case = cases.get(task.case_id)
        if case is None:
            continue
        questionnaire = final.questionnaire_json
        if not isinstance(questionnaire, dict):
            continue
        section_payloads = {
            section.get("key"): section
            for section in questionnaire.get("sections", [])
            if isinstance(section, dict) and isinstance(section.get("key"), str)
        }
        identity = _task_identity_export_fields(session, task=task, case=case)
        submitter = users.get(final.submitted_by_user_id)
        row: dict[str, Any] = {
            **identity,
            "subset_selected": bool(case.subset_selected),
            "task_final_uuid": str(final.id),
            "task_work_artifact_uuid": str(final.task_work_artifact_id),
            "final_version": final.final_version,
            "submitted_at": _export_datetime(final.submitted_at),
            "submitted_by_username": submitter.username if submitter is not None else None,
            "submitted_by_display_name": (
                submitter.display_name if submitter is not None else None
            ),
            "questionnaire_type": "utility_questionnaire",
            "workflow_step": "utility_questionnaire",
            "near_miss": questionnaire.get("near_miss"),
            "near_miss_harm_severity": questionnaire.get("near_miss_harm_severity"),
            "near_miss_operational_consequence": questionnaire.get(
                "near_miss_operational_consequence"
            ),
            "near_miss_rationale": _text_entry_value(questionnaire.get("near_miss_rationale")),
            "changed_plan": questionnaire.get("clinical_impact") == "Changed Plan",
            "clinical_impact": questionnaire.get("clinical_impact"),
            "clinical_impact_harm_severity": questionnaire.get("clinical_impact_harm_severity"),
            "clinical_impact_operational_consequence": questionnaire.get(
                "clinical_impact_operational_consequence"
            ),
            "clinical_impact_rationale": _text_entry_value(
                questionnaire.get("clinical_impact_rationale")
            ),
        }
        for section in CHART_REVIEW_SECTIONS:
            section_payload = section_payloads.get(section.key, {})
            rationale = None
            comment = None
            if isinstance(section_payload, dict):
                rationale = _text_entry_value(section_payload.get("rationale"))
                comment = _text_entry_value(section_payload.get("comment"))
            row[f"{section.key}_rating"] = (
                section_payload.get("rating") if isinstance(section_payload, dict) else None
            )
            for grade in ("harm_severity", "operational_consequence"):
                row[f"{section.key}_{grade}"] = section_payload.get(grade)
            row[f"{section.key}_rationale"] = rationale
            row[f"{section.key}_comment"] = comment
        rows.append(row)
    return rows


def _case_artifact_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import Case, CaseArtifact
    from study_app.services.public_ids import case_identity_fields

    cases = {case.id: case for case in session.exec(select(Case)).all()}
    rows: list[dict[str, Any]] = []
    for row in session.exec(select(CaseArtifact).order_by(sql_attr(CaseArtifact.created_at))).all():
        case = cases.get(row.case_id)
        if case is None:
            continue
        payload: dict[str, Any] = row.model_dump(mode="json")
        payload["manual_chart_review_json"] = canonicalize_chart_review_payload(
            payload.get("manual_chart_review_json")
        )
        payload["chat_ehr_chart_review_structured_json"] = canonicalize_chart_review_payload(
            payload.get("chat_ehr_chart_review_structured_json")
        )
        payload["case_uuid"] = payload.pop("case_id")
        case_identity = case_identity_fields(session, case=case)
        payload["case_id"] = case_identity["case_id"]
        payload["case_display_name"] = case_identity["case_display_name"]
        rows.append(payload)
    return rows


def _task_draft_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import Case, Task, TaskDraft, User
    from study_app.services.public_ids import task_identity_fields

    tasks = {task.id: task for task in session.exec(select(Task)).all()}
    cases = {case.id: case for case in session.exec(select(Case)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    rows: list[dict[str, Any]] = []
    for row in session.exec(select(TaskDraft).order_by(sql_attr(TaskDraft.created_at))).all():
        task = tasks.get(row.task_id)
        if task is None:
            continue
        case = cases.get(task.case_id)
        if case is None:
            continue
        identity = task_identity_fields(session, case=case, task=task)
        payload: dict[str, Any] = row.model_dump(mode="json")
        payload["task_uuid"] = str(task.id)
        payload["case_uuid"] = str(case.id)
        payload["task_id"] = identity["task_id"]
        payload["case_id"] = identity["case_id"]
        payload["case_display_name"] = identity["case_display_name"]
        payload["workstream_id"] = identity["workstream_id"]
        payload["workflow_step_id"] = identity["workflow_step_id"]
        payload["role"] = task.role.value if hasattr(task.role, "value") else str(task.role)
        payload["editor_username"] = (
            users[row.editor_user_id].username if row.editor_user_id in users else None
        )
        payload["editor_display_name"] = (
            users[row.editor_user_id].display_name if row.editor_user_id in users else None
        )
        rows.append(payload)
    return rows


def _assignment_decision_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import AssignmentDecision, Case, User
    from study_app.services.public_ids import case_identity_fields, task_public_id_from_root

    cases = {case.id: case for case in session.exec(select(Case)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    rows: list[dict[str, Any]] = []
    for row in session.exec(
        select(AssignmentDecision).order_by(sql_attr(AssignmentDecision.decided_at))
    ).all():
        case = cases.get(row.case_id)
        if case is None:
            continue
        payload = _model_dump_json_with_wire_values(
            row,
            wire_fields={
                "assignment_kind",
                "role",
                "reviewer_eligibility_status",
                "ownership_end_reason",
            },
        )
        payload["case_uuid"] = payload.pop("case_id")
        case_identity = case_identity_fields(session, case=case)
        payload["case_id"] = case_identity["case_id"]
        payload["case_display_name"] = case_identity["case_display_name"]
        payload["task_id"] = (
            task_public_id_from_root(case.public_id_root, role=row.role)
            if case.public_id_root is not None
            else None
        )
        payload["assigned_username"] = (
            users[row.assigned_user_id].username if row.assigned_user_id in users else None
        )
        payload["assigned_display_name"] = (
            users[row.assigned_user_id].display_name if row.assigned_user_id in users else None
        )
        payload["decided_by_username"] = (
            users[row.decided_by_user_id].username
            if row.decided_by_user_id is not None and row.decided_by_user_id in users
            else None
        )
        payload["decided_by_display_name"] = (
            users[row.decided_by_user_id].display_name
            if row.decided_by_user_id is not None and row.decided_by_user_id in users
            else None
        )
        payload["reviewer_eligibility_recorded_by_username"] = (
            users[row.reviewer_eligibility_recorded_by_user_id].username
            if row.reviewer_eligibility_recorded_by_user_id is not None
            and row.reviewer_eligibility_recorded_by_user_id in users
            else None
        )
        payload["reviewer_eligibility_recorded_by_display_name"] = (
            users[row.reviewer_eligibility_recorded_by_user_id].display_name
            if row.reviewer_eligibility_recorded_by_user_id is not None
            and row.reviewer_eligibility_recorded_by_user_id in users
            else None
        )
        payload["is_active_assignment"] = row.ownership_ended_at is None
        rows.append(payload)
    return rows


def _task_correction_request_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import Case, Task, TaskCorrectionRequest, User
    from study_app.services.public_ids import task_identity_fields

    tasks = {task.id: task for task in session.exec(select(Task)).all()}
    cases = {case.id: case for case in session.exec(select(Case)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    rows: list[dict[str, Any]] = []
    for row in session.exec(
        select(TaskCorrectionRequest).order_by(
            sql_attr(TaskCorrectionRequest.opened_at),
            sql_attr(TaskCorrectionRequest.id),
        )
    ).all():
        payload = _model_dump_json_with_wire_values(row, wire_fields={"role", "status"})
        payload["task_correction_request_uuid"] = payload.pop("id")
        payload["task_uuid"] = payload.pop("task_id")
        payload["case_uuid"] = payload.pop("case_id")
        task = tasks.get(row.task_id)
        case = cases.get(row.case_id)
        if task is not None and case is not None:
            identity = task_identity_fields(session, case=case, task=task)
            payload["task_id"] = identity["task_id"]
            payload["case_id"] = identity["case_id"]
            payload["case_display_name"] = identity["case_display_name"]
            payload["workstream_id"] = identity["workstream_id"]
            payload["workflow_step_id"] = identity["workflow_step_id"]
        else:
            payload["task_id"] = None
            payload["case_id"] = None
            payload["case_display_name"] = None
            payload["workstream_id"] = None
            payload["workflow_step_id"] = None
        requested_by = users.get(row.requested_by_user_id)
        assigned_to = users.get(row.assigned_to_user_id)
        canceled_by = (
            users.get(row.canceled_by_user_id) if row.canceled_by_user_id is not None else None
        )
        payload["requested_by_username"] = (
            requested_by.username if requested_by is not None else None
        )
        payload["requested_by_display_name"] = (
            requested_by.display_name if requested_by is not None else None
        )
        payload["assigned_to_username"] = assigned_to.username if assigned_to is not None else None
        payload["assigned_to_display_name"] = (
            assigned_to.display_name if assigned_to is not None else None
        )
        payload["canceled_by_username"] = canceled_by.username if canceled_by is not None else None
        payload["canceled_by_display_name"] = (
            canceled_by.display_name if canceled_by is not None else None
        )
        rows.append(payload)
    return rows


def _case_participant_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import Case, CaseParticipant, User
    from study_app.services.public_ids import case_identity_fields

    cases = {case.id: case for case in session.exec(select(Case)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    rows: list[dict[str, Any]] = []
    for row in session.exec(
        select(CaseParticipant).order_by(sql_attr(CaseParticipant.added_at))
    ).all():
        case = cases.get(row.case_id)
        if case is None:
            continue
        payload: dict[str, Any] = row.model_dump(mode="json")
        payload["case_uuid"] = payload.pop("case_id")
        case_identity = case_identity_fields(session, case=case)
        payload["case_id"] = case_identity["case_id"]
        payload["case_display_name"] = case_identity["case_display_name"]
        payload["user_username"] = users[row.user_id].username if row.user_id in users else None
        payload["user_display_name"] = (
            users[row.user_id].display_name if row.user_id in users else None
        )
        payload["added_by_username"] = (
            users[row.added_by_user_id].username
            if row.added_by_user_id is not None and row.added_by_user_id in users
            else None
        )
        payload["added_by_display_name"] = (
            users[row.added_by_user_id].display_name
            if row.added_by_user_id is not None and row.added_by_user_id in users
            else None
        )
        payload["removed_by_username"] = (
            users[row.removed_by_user_id].username
            if row.removed_by_user_id is not None and row.removed_by_user_id in users
            else None
        )
        payload["removed_by_display_name"] = (
            users[row.removed_by_user_id].display_name
            if row.removed_by_user_id is not None and row.removed_by_user_id in users
            else None
        )
        rows.append(payload)
    return rows


def _subset_decision_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import Case, SubsetDecision, User
    from study_app.services.public_ids import case_identity_fields

    cases = {case.id: case for case in session.exec(select(Case)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    rows: list[dict[str, Any]] = []
    for row in session.exec(
        select(SubsetDecision).order_by(sql_attr(SubsetDecision.decided_at))
    ).all():
        case = cases.get(row.case_id)
        if case is None:
            continue
        payload: dict[str, Any] = row.model_dump(mode="json")
        payload["case_uuid"] = payload.pop("case_id")
        case_identity = case_identity_fields(session, case=case)
        payload["case_id"] = case_identity["case_id"]
        payload["case_display_name"] = case_identity["case_display_name"]
        payload["decided_by_username"] = (
            users[row.decided_by_user_id].username
            if row.decided_by_user_id is not None and row.decided_by_user_id in users
            else None
        )
        payload["decided_by_display_name"] = (
            users[row.decided_by_user_id].display_name
            if row.decided_by_user_id is not None and row.decided_by_user_id in users
            else None
        )
        rows.append(payload)
    return rows


def _task_assignment_concern_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import Case, ReviewerAssignmentConcern, Task, User
    from study_app.services.public_ids import task_identity_fields

    tasks = {task.id: task for task in session.exec(select(Task)).all()}
    cases = {case.id: case for case in session.exec(select(Case)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    rows: list[dict[str, Any]] = []
    for row in session.exec(
        select(ReviewerAssignmentConcern).order_by(sql_attr(ReviewerAssignmentConcern.opened_at))
    ).all():
        task = tasks.get(row.task_id)
        if task is None:
            continue
        case = cases.get(task.case_id)
        if case is None:
            continue
        identity = task_identity_fields(session, case=case, task=task)
        payload = _model_dump_json_with_wire_values(row, wire_fields={"kind", "status"})
        payload["task_uuid"] = str(task.id)
        payload["case_uuid"] = str(case.id)
        payload["task_id"] = identity["task_id"]
        payload["case_id"] = identity["case_id"]
        payload["case_display_name"] = identity["case_display_name"]
        payload["workstream_id"] = identity["workstream_id"]
        payload["workflow_step_id"] = identity["workflow_step_id"]
        payload["reviewer_username"] = (
            users[row.reviewer_user_id].username if row.reviewer_user_id in users else None
        )
        payload["reviewer_display_name"] = (
            users[row.reviewer_user_id].display_name if row.reviewer_user_id in users else None
        )
        payload["participant_username"] = (
            users[row.participant_user_id].username if row.participant_user_id in users else None
        )
        payload["participant_display_name"] = (
            users[row.participant_user_id].display_name
            if row.participant_user_id in users
            else None
        )
        payload["opened_by_username"] = (
            users[row.opened_by_user_id].username
            if row.opened_by_user_id is not None and row.opened_by_user_id in users
            else None
        )
        payload["opened_by_display_name"] = (
            users[row.opened_by_user_id].display_name
            if row.opened_by_user_id is not None and row.opened_by_user_id in users
            else None
        )
        payload["resolved_by_username"] = (
            users[row.resolved_by_user_id].username
            if row.resolved_by_user_id is not None and row.resolved_by_user_id in users
            else None
        )
        payload["resolved_by_display_name"] = (
            users[row.resolved_by_user_id].display_name
            if row.resolved_by_user_id is not None and row.resolved_by_user_id in users
            else None
        )
        rows.append(payload)
    return rows


def _case_event_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import Case, CaseEvent, User
    from study_app.services.public_ids import case_identity_fields

    cases = {case.id: case for case in session.exec(select(Case)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    rows: list[dict[str, Any]] = []
    for row in session.exec(select(CaseEvent).order_by(sql_attr(CaseEvent.occurred_at))).all():
        case = cases.get(row.case_id)
        if case is None:
            continue
        payload = _model_dump_json_with_wire_values(row, wire_fields={"event_type"})
        payload["case_uuid"] = payload.pop("case_id")
        case_identity = case_identity_fields(session, case=case)
        payload["case_id"] = case_identity["case_id"]
        payload["case_display_name"] = case_identity["case_display_name"]
        payload["actor_username"] = (
            users[row.actor_user_id].username
            if row.actor_user_id is not None and row.actor_user_id in users
            else None
        )
        payload["actor_display_name"] = (
            users[row.actor_user_id].display_name
            if row.actor_user_id is not None and row.actor_user_id in users
            else None
        )
        rows.append(payload)
    return rows


def _task_event_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import Case, Task, TaskEvent, User
    from study_app.services.public_ids import task_identity_fields

    tasks = {task.id: task for task in session.exec(select(Task)).all()}
    cases = {case.id: case for case in session.exec(select(Case)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    rows: list[dict[str, Any]] = []
    for row in session.exec(select(TaskEvent).order_by(sql_attr(TaskEvent.occurred_at))).all():
        task = tasks.get(row.task_id)
        if task is None:
            continue
        case = cases.get(task.case_id)
        if case is None:
            continue
        identity = task_identity_fields(session, case=case, task=task)
        payload = _model_dump_json_with_wire_values(row, wire_fields={"event_type"})
        payload["task_uuid"] = payload.pop("task_id")
        payload["task_work_artifact_uuid"] = payload.pop("task_work_artifact_id", None)
        payload["case_uuid"] = str(case.id)
        payload["task_id"] = identity["task_id"]
        payload["case_id"] = identity["case_id"]
        payload["case_display_name"] = identity["case_display_name"]
        payload["workstream_id"] = identity["workstream_id"]
        payload["workflow_step_id"] = identity["workflow_step_id"]
        payload["role"] = task.role.value if hasattr(task.role, "value") else str(task.role)
        payload["actor_username"] = (
            users[row.actor_user_id].username
            if row.actor_user_id is not None and row.actor_user_id in users
            else None
        )
        payload["actor_display_name"] = (
            users[row.actor_user_id].display_name
            if row.actor_user_id is not None and row.actor_user_id in users
            else None
        )
        rows.append(payload)
    return rows


def _system_event_rows(session: Session) -> list[dict[str, Any]]:
    from study_app.models import Case, SystemEvent, Task, User
    from study_app.services.public_ids import case_identity_fields, task_identity_fields

    cases = {case.id: case for case in session.exec(select(Case)).all()}
    tasks = {task.id: task for task in session.exec(select(Task)).all()}
    users = {user.id: user for user in session.exec(select(User)).all()}
    rows: list[dict[str, Any]] = []
    for row in session.exec(select(SystemEvent).order_by(sql_attr(SystemEvent.occurred_at))).all():
        payload = _model_dump_json_with_wire_values(row, wire_fields={"event_type"})
        case = cases.get(row.case_id) if row.case_id is not None else None
        task = tasks.get(row.task_id) if row.task_id is not None else None
        if case is not None:
            payload["case_uuid"] = str(case.id)
            case_identity = case_identity_fields(session, case=case)
            payload["case_id"] = case_identity["case_id"]
            payload["case_display_name"] = case_identity["case_display_name"]
        else:
            payload["case_uuid"] = None
            payload["case_id"] = None
            payload["case_display_name"] = None
        if task is not None and case is not None:
            identity = task_identity_fields(session, case=case, task=task)
            payload["task_uuid"] = str(task.id)
            payload["task_id"] = identity["task_id"]
            payload["workstream_id"] = identity["workstream_id"]
            payload["workflow_step_id"] = identity["workflow_step_id"]
            payload["role"] = task.role.value if hasattr(task.role, "value") else str(task.role)
        else:
            payload["task_uuid"] = str(row.task_id) if row.task_id is not None else None
            payload["task_id"] = None
            payload["workstream_id"] = None
            payload["workflow_step_id"] = None
            payload["role"] = None
        payload["actor_username"] = (
            users[row.actor_user_id].username
            if row.actor_user_id is not None and row.actor_user_id in users
            else None
        )
        payload["actor_display_name"] = (
            users[row.actor_user_id].display_name
            if row.actor_user_id is not None and row.actor_user_id in users
            else None
        )
        rows.append(payload)
    return rows


def _validate_timing_export_payload(payload: dict[str, list[dict[str, Any]]]) -> None:
    issues: list[str] = []
    if payload.get("tasks") and not payload.get("task_timing_summaries"):
        issues.append("task timing summaries are missing from archive payload")
    for collection_name in (
        "task_timing_summaries",
        "task_timing_diagnostics",
        "task_timer_events",
    ):
        for index, row in enumerate(payload.get(collection_name, [])):
            raw = (
                row["raw_elapsed_seconds"]
                if "raw_elapsed_seconds" in row
                else row.get("canonical_raw_elapsed_seconds")
            )
            active = (
                row["system_active_seconds"]
                if "system_active_seconds" in row
                else row.get("canonical_system_active_seconds")
            )
            if raw is None or active is None:
                continue
            if _nonnegative_int(active) > _nonnegative_int(raw):
                issues.append(
                    f"{collection_name}[{index}] has active seconds greater than raw seconds"
                )
    if issues:
        raise ValueError("; ".join(issues))


def _archive_payload(session: Session) -> dict[str, list[dict[str, Any]]]:
    payload = {
        "cases": _case_rows(session),
        "tasks": _task_rows(session),
        "task_timing_summaries": _task_timing_summary_rows(session),
        "task_timing_diagnostics": _task_timing_diagnostic_rows(session),
        "task_timing_evidence_issues": _task_timing_evidence_issue_rows(session),
        "task_timer_events": _task_timer_event_rows(session),
        "task_work_artifacts": _task_work_artifact_rows(session),
        "task_finals": _task_final_rows(session),
        "task_correction_requests": _task_correction_request_rows(session),
        "case_artifacts": _case_artifact_rows(session),
        "task_drafts": _task_draft_rows(session),
        "assignment_decisions": _assignment_decision_rows(session),
        "case_participants": _case_participant_rows(session),
        "subset_decisions": _subset_decision_rows(session),
        "reviewer_assignment_concerns": _task_assignment_concern_rows(session),
        "case_events": _case_event_rows(session),
        "task_events": _task_event_rows(session),
        "system_events": _system_event_rows(session),
    }
    _validate_timing_export_payload(payload)
    return payload


def _json_archive_artifact(session: Session, *, filename: str = "archive.json") -> ExportArtifact:
    payload = _archive_payload(session)
    content = json.dumps(payload, indent=2, sort_keys=True, default=str).encode("utf-8")
    return ExportArtifact("json_archive", filename, content, dedupe_enabled=False)


def _jsonl_archive_artifact(session: Session, *, filename: str = "archive.jsonl") -> ExportArtifact:
    lines: list[str] = []
    payload = _archive_payload(session)
    for collection_name, record_type in ARCHIVE_RECORD_TYPES:
        for row in payload[collection_name]:
            lines.append(json.dumps({"record_type": record_type, "payload": row}, default=str))
    content = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
    return ExportArtifact("jsonl_archive", filename, content, dedupe_enabled=False)


CASES_CSV_FIELDNAMES = [
    "case_uuid",
    "case_id",
    "case_display_name",
    "anes_a_username",
    "anes_b_username",
    "anes_c_username",
    "anes_d_username",
    "anes_a_task_status",
    "anes_b_task_status",
    "anes_c_task_status",
    "anes_d_task_status",
    "anes_a_case_created_at",
    "anes_a_manual_preop_chat_ehr_completed_at",
    "anes_a_questionnaire_completed_at",
    "anes_b_questionnaire_completed_at",
    "anes_c_questionnaire_completed_at",
    "anes_d_questionnaire_completed_at",
    "accrual_block_id",
    "assignment_block_id",
    "rater_service",
    "patient_mrn",
    "index_accrued_at",
    "patient_age_years_at_accrual",
    "procedure_date",
    "case_classification",
    "surgical_specialty",
    "procedure_name",
    "status",
    "subset_selected",
]


def _cases_csv_artifact(
    session: Session,
    *,
    filename: str = "cases.csv",
    rows: list[dict[str, Any]] | None = None,
) -> ExportArtifact:
    rows = [
        {
            **row,
            "case_display_name": str(row.get("case_display_name") or "").replace(" · ", " | "),
        }
        for row in (rows if rows is not None else _case_rows(session))
    ]
    handle = StringIO()
    writer = csv.DictWriter(
        handle,
        fieldnames=CASES_CSV_FIELDNAMES,
        extrasaction="ignore",
    )
    writer.writeheader()
    writer.writerows(rows)
    return ExportArtifact(
        "cases_csv",
        filename,
        handle.getvalue().encode("utf-8"),
        dedupe_enabled=False,
    )


def _parquet_artifact(
    *,
    export_type: str,
    filename: str,
    rows: list[dict[str, Any]],
    fieldnames: list[str] | None = None,
    empty_fieldnames: list[str] | None = None,
) -> ExportArtifact:
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ModuleNotFoundError as exc:  # pragma: no cover - dependency failure
        raise RuntimeError("pyarrow is required for Parquet exports") from exc

    selected_fieldnames = fieldnames
    parquet_rows = []
    for row in rows:
        values = (
            {key: row.get(key) for key in selected_fieldnames}
            if selected_fieldnames is not None
            else row
        )
        parquet_rows.append(
            {
                key: json.dumps(value, sort_keys=True) if isinstance(value, (dict, list)) else value
                for key, value in values.items()
            }
        )
    if parquet_rows:
        table = pa.Table.from_pylist(parquet_rows)
    else:
        schema_fieldnames = fieldnames or empty_fieldnames
        if schema_fieldnames is None:
            table = pa.Table.from_pylist(parquet_rows)
        else:
            table = pa.table(
                {fieldname: pa.array([], type=pa.string()) for fieldname in schema_fieldnames}
            )
    if export_type == "task_final_utility_questionnaire_responses_parquet":
        # Keep grades numeric even if no submitted answer has a grade yet.
        for index, name in enumerate(table.column_names):
            if name.endswith(("_harm_severity", "_operational_consequence")):
                table = table.set_column(index, name, table.column(index).cast(pa.int64()))
    sink = pa.BufferOutputStream()
    pq.write_table(table, sink)
    return ExportArtifact(
        export_type,
        filename,
        sink.getvalue().to_pybytes(),
        dedupe_enabled=False,
    )


def _cases_parquet_artifact(
    session: Session,
    *,
    filename: str = "cases.parquet",
    rows: list[dict[str, Any]] | None = None,
) -> ExportArtifact:
    return _parquet_artifact(
        export_type="cases_parquet",
        filename=filename,
        rows=rows if rows is not None else _case_rows(session),
        empty_fieldnames=CASES_CSV_FIELDNAMES,
    )


def _write_csv_bytes(*, rows: list[dict[str, Any]], fieldnames: list[str]) -> bytes:
    handle = StringIO()
    writer = csv.DictWriter(handle, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(
        {
            key: json.dumps(value, sort_keys=True) if isinstance(value, (dict, list)) else value
            for key, value in row.items()
        }
        for row in rows
    )
    return handle.getvalue().encode("utf-8")


def _utility_questionnaire_response_fieldnames() -> list[str]:
    from study_app.constants import CHART_REVIEW_SECTIONS

    section_fieldnames = [
        fieldname
        for section in CHART_REVIEW_SECTIONS
        for fieldname in (
            f"{section.key}_rating",
            f"{section.key}_harm_severity",
            f"{section.key}_operational_consequence",
            f"{section.key}_rationale",
            f"{section.key}_comment",
        )
    ]
    return [
        "task_final_uuid",
        "task_work_artifact_uuid",
        "task_uuid",
        "case_uuid",
        "task_id",
        "case_id",
        "case_display_name",
        "subset_selected",
        "workstream_id",
        "workflow_step_id",
        "role",
        "questionnaire_type",
        "workflow_step",
        "final_version",
        "submitted_at",
        "submitted_by_username",
        "submitted_by_display_name",
        *section_fieldnames,
        "near_miss",
        "near_miss_harm_severity",
        "near_miss_operational_consequence",
        "near_miss_rationale",
        "changed_plan",
        "clinical_impact",
        "clinical_impact_harm_severity",
        "clinical_impact_operational_consequence",
        "clinical_impact_rationale",
    ]


def _utility_questionnaire_responses_csv_artifact(
    session: Session,
    *,
    filename: str = "task-final-utility-questionnaire-responses.csv",
    rows: list[dict[str, Any]] | None = None,
) -> ExportArtifact:
    content = _write_csv_bytes(
        rows=rows if rows is not None else _utility_questionnaire_response_rows(session),
        fieldnames=_utility_questionnaire_response_fieldnames(),
    )
    return ExportArtifact(
        "task_final_utility_questionnaire_responses_csv",
        filename,
        content,
        dedupe_enabled=False,
    )


TASK_TIMING_SUMMARY_FIELDNAMES = [
    "task_uuid",
    "case_uuid",
    "task_id",
    "case_id",
    "case_display_name",
    "workstream_id",
    "workflow_step_id",
    "role",
    "task_work_artifact_uuid",
    "artifact_status",
    "work_kind",
    "correction_request_id",
    "timer_state",
    "opened_at",
    "elapsed_timer_anchor_at",
    "started_at",
    "questionnaire_started_at",
    "submitted_at",
    "locked_at",
    "timing_evidence_contract",
    "timing_evidence_status",
    "timing_evidence_requirement",
    "timing_evidence_source",
    "timing_evidence_reason_code",
    "has_client_authored_task_started",
    "legacy_timing_export_run_id",
    "legacy_timing_exported_at",
    "legacy_timing_accepted_at",
    "legacy_timing_accepted_by_user_id",
    "legacy_timing_acceptance_source",
    "legacy_timing_acceptance_reason",
    "timing_evidence_degradation_issue_id",
    "timing_evidence_degradation_command_id",
    "degraded_timing_issue_count",
    "degraded_timing_phases_json",
    "degraded_timing_issue_codes_json",
    "initial_plan_timing_degraded",
    "task_plan_timing_degraded",
    "canonical_timing_source",
    "raw_elapsed_seconds",
    "system_active_seconds",
    "self_reported_inactive_seconds",
    "adjusted_active_seconds",
    "initial_plan_raw_elapsed_seconds",
    "initial_plan_active_seconds",
    "plan_completion_raw_elapsed_seconds",
    "plan_completion_active_seconds",
    "client_reported_terminal_snapshot_source",
    "client_reported_milestone_timings_json",
    "persisted_timing_source",
    "persisted_raw_elapsed_seconds",
    "persisted_system_active_seconds",
    "persisted_adjusted_active_seconds",
    "persisted_initial_plan_raw_elapsed_seconds",
    "persisted_initial_plan_active_seconds",
    "persisted_plan_completion_raw_elapsed_seconds",
    "persisted_plan_completion_active_seconds",
    "persisted_active_exceeded_raw",
    *TASK_STEP_TIMING_FIELDNAMES,
]


def _task_timing_summaries_csv_artifact(
    session: Session,
    *,
    filename: str = "task-timing-summaries.csv",
    rows: list[dict[str, Any]] | None = None,
) -> ExportArtifact:
    content = _write_csv_bytes(
        rows=rows if rows is not None else _task_timing_summary_rows(session),
        fieldnames=TASK_TIMING_SUMMARY_FIELDNAMES,
    )
    return ExportArtifact(
        "task_timing_summaries_csv",
        filename,
        content,
        dedupe_enabled=False,
    )


STUDY_COMPONENT_4_TIMING_FIELDNAMES = [
    "case_uuid",
    "case_id",
    "case_display_name",
    "subset_selected",
    "analysis_ready",
    "missing_reason",
    "anes_a_task_uuid",
    "anes_a_task_id",
    "anes_a_task_work_artifact_uuid",
    "anes_a_artifact_status",
    "anes_a_submitted_at",
    "anes_a_locked_at",
    "anes_a_timing_evidence_contract",
    "anes_a_timing_evidence_status",
    "anes_a_timing_evidence_source",
    "anes_a_timing_evidence_degradation_issue_id",
    "anes_a_timing_evidence_degradation_command_id",
    "anes_a_legacy_timing_accepted_at",
    "anes_a_legacy_timing_accepted_by_user_id",
    "anes_a_legacy_timing_acceptance_source",
    "anes_a_legacy_timing_acceptance_reason",
    "anes_a_initial_plan_timing_degraded",
    "anes_a_degraded_timing_issue_count",
    "anes_a_degraded_timing_phases_json",
    "anes_a_degraded_timing_issue_codes_json",
    "anes_a_actual_seconds_to_anesthetic_plan",
    "anes_a_active_seconds_to_anesthetic_plan",
    "anes_d_task_uuid",
    "anes_d_task_id",
    "anes_d_task_work_artifact_uuid",
    "anes_d_artifact_status",
    "anes_d_submitted_at",
    "anes_d_locked_at",
    "anes_d_timing_evidence_contract",
    "anes_d_timing_evidence_status",
    "anes_d_timing_evidence_source",
    "anes_d_timing_evidence_degradation_issue_id",
    "anes_d_timing_evidence_degradation_command_id",
    "anes_d_legacy_timing_accepted_at",
    "anes_d_legacy_timing_accepted_by_user_id",
    "anes_d_legacy_timing_acceptance_source",
    "anes_d_legacy_timing_acceptance_reason",
    "anes_d_task_plan_timing_degraded",
    "anes_d_degraded_timing_issue_count",
    "anes_d_degraded_timing_phases_json",
    "anes_d_degraded_timing_issue_codes_json",
    "anes_d_actual_seconds_to_anesthetic_plan",
    "anes_d_active_seconds_to_anesthetic_plan",
    "anes_d_minus_anes_a_actual_seconds",
    "anes_d_minus_anes_a_active_seconds",
    "canonical_timing_source",
    "timing_data_quality",
    *COMPONENT_4_CORRECTION_STEP_TIMING_FIELDNAMES,
]


def _study_component_4_timing_csv_artifact(
    session: Session,
    *,
    filename: str = "study-component-4-timing.csv",
    rows: list[dict[str, Any]] | None = None,
) -> ExportArtifact:
    content = _write_csv_bytes(
        rows=rows if rows is not None else _study_component_4_timing_rows(session),
        fieldnames=STUDY_COMPONENT_4_TIMING_FIELDNAMES,
    )
    return ExportArtifact(
        "study_component_4_timing_csv",
        filename,
        content,
        dedupe_enabled=False,
    )


def _utility_questionnaire_responses_parquet_artifact(
    session: Session,
    *,
    filename: str = "task-final-utility-questionnaire-responses.parquet",
    rows: list[dict[str, Any]] | None = None,
) -> ExportArtifact:
    return _parquet_artifact(
        export_type="task_final_utility_questionnaire_responses_parquet",
        filename=filename,
        rows=rows if rows is not None else _utility_questionnaire_response_rows(session),
        fieldnames=_utility_questionnaire_response_fieldnames(),
    )


def _task_timing_summaries_parquet_artifact(
    session: Session,
    *,
    filename: str = "task-timing-summaries.parquet",
    rows: list[dict[str, Any]] | None = None,
) -> ExportArtifact:
    return _parquet_artifact(
        export_type="task_timing_summaries_parquet",
        filename=filename,
        rows=rows if rows is not None else _task_timing_summary_rows(session),
        fieldnames=TASK_TIMING_SUMMARY_FIELDNAMES,
    )


def _study_component_4_timing_parquet_artifact(
    session: Session,
    *,
    filename: str = "study-component-4-timing.parquet",
    rows: list[dict[str, Any]] | None = None,
) -> ExportArtifact:
    return _parquet_artifact(
        export_type="study_component_4_timing_parquet",
        filename=filename,
        rows=rows if rows is not None else _study_component_4_timing_rows(session),
        fieldnames=STUDY_COMPONENT_4_TIMING_FIELDNAMES,
    )


def _rater_role_cumulative_report_artifact(
    session: Session,
    *,
    filename: str = "rater-role-case-counts-cumulative.csv",
) -> ExportArtifact:
    report_rows = rater_role_cumulative_report_rows(session)
    content = _write_csv_bytes(
        rows=report_rows,
        fieldnames=[
            "user_id",
            "username",
            "display_name",
            "role",
            "completed_case_count",
            "correction_count",
        ],
    )
    return ExportArtifact(
        "rater_role_case_counts_cumulative_csv",
        filename,
        content,
        dedupe_enabled=False,
    )


def _rater_role_block_report_artifact(
    session: Session,
    *,
    settings: Settings,
    filename: str = "rater-role-case-counts-by-block.csv",
) -> ExportArtifact:
    report_rows = rater_role_block_report_rows(session, settings=settings)
    content = _write_csv_bytes(
        rows=report_rows,
        fieldnames=[
            "block_start_local",
            "block_end_local_exclusive",
            "timezone",
            "user_id",
            "username",
            "display_name",
            "role",
            "completed_case_count",
            "cumulative_completed_case_count",
            "correction_count",
            "cumulative_correction_count",
        ],
    )
    return ExportArtifact(
        "rater_role_case_counts_by_block_csv",
        filename,
        content,
        dedupe_enabled=False,
    )


def _rater_role_weekly_report_artifact(
    session: Session,
    *,
    settings: Settings,
    filename: str = "rater-role-case-counts-weekly.csv",
) -> ExportArtifact:
    report_rows = rater_role_weekly_report_rows(session, settings=settings)
    content = _write_csv_bytes(
        rows=report_rows,
        fieldnames=[
            "week_start_local",
            "week_end_local_exclusive",
            "timezone",
            "user_id",
            "username",
            "display_name",
            "role",
            "completed_case_count",
            "cumulative_completed_case_count",
            "correction_count",
            "cumulative_correction_count",
        ],
    )
    return ExportArtifact(
        "rater_role_case_counts_weekly_csv",
        filename,
        content,
        dedupe_enabled=False,
    )


def _pg_dump_command_and_env(settings: Settings) -> tuple[list[str], dict[str, str]]:
    executable = shutil.which("pg_dump")
    if executable is None:
        raise RuntimeError("pg_dump is not installed or not available on PATH")
    parsed_url = make_url(settings.database_url)
    database_name = parsed_url.database
    if not database_name:
        raise RuntimeError("Database URL must include a database name for pg_dump backups")
    command = [executable, "--dbname", database_name]
    if parsed_url.host:
        command.extend(["--host", parsed_url.host])
    if parsed_url.port is not None:
        command.extend(["--port", str(parsed_url.port)])
    if parsed_url.username:
        command.extend(["--username", parsed_url.username])
    env = os.environ.copy()
    if parsed_url.password is not None:
        env["PGPASSWORD"] = str(parsed_url.password)
    return command, env


def _read_text_file_bounded(path: Path, *, limit_bytes: int) -> str:
    with path.open("rb") as handle:
        content = handle.read(limit_bytes + 1)
    suffix = "\n[stderr truncated]" if len(content) > limit_bytes else ""
    return content[:limit_bytes].decode("utf-8", errors="replace") + suffix


def _write_pg_dump_backup_file(
    *,
    settings: Settings,
    output_dir: Path,
    filename: str,
) -> Path:
    command, env = _pg_dump_command_and_env(settings)
    _ensure_artifact_directory(output_dir)
    final_path = output_dir / filename
    temp_path: Path | None = None
    stderr_path: Path | None = None
    process: subprocess.Popen[bytes] | None = None
    raw_size_bytes = 0
    try:
        with (
            tempfile.NamedTemporaryFile(
                prefix=f".{filename}.",
                suffix=".tmp",
                dir=output_dir,
                delete=False,
            ) as temp_file,
            tempfile.NamedTemporaryFile(
                prefix=f".{filename}.stderr.",
                suffix=".tmp",
                dir=output_dir,
                delete=False,
            ) as stderr_file,
        ):
            temp_path = Path(temp_file.name)
            stderr_path = Path(stderr_file.name)
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=stderr_file,
                env=env,
            )
            if process.stdout is None:
                raise RuntimeError("pg_dump stdout pipe was not created")
            try:
                with gzip.GzipFile(
                    filename="",
                    mode="wb",
                    fileobj=temp_file,
                    mtime=0,
                ) as gzip_file:
                    while chunk := process.stdout.read(PG_DUMP_COPY_CHUNK_SIZE):
                        raw_size_bytes += len(chunk)
                        gzip_file.write(chunk)
            except Exception:
                process.kill()
                process.wait()
                raise
            finally:
                process.stdout.close()
            returncode = process.wait()

        if returncode != 0:
            assert stderr_path is not None
            stderr = _read_text_file_bounded(
                stderr_path,
                limit_bytes=PG_DUMP_STDERR_LIMIT_BYTES,
            )
            raise RuntimeError(stderr.strip() or "pg_dump failed")
        assert temp_path is not None
        if raw_size_bytes == 0 or temp_path.stat().st_size == 0:
            raise RuntimeError("pg_dump produced no output")
        os.replace(temp_path, final_path)
        temp_path = None
        return _normalize_artifact_file(final_path)
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        if stderr_path is not None:
            stderr_path.unlink(missing_ok=True)


def _write_pg_dump_custom_backup_file(
    *,
    settings: Settings,
    output_dir: Path,
    filename: str,
) -> Path:
    command, env = _pg_dump_command_and_env(settings)
    command = [
        command[0],
        "--format=custom",
        "--no-owner",
        "--no-acl",
        *command[1:],
    ]
    pg_restore = shutil.which("pg_restore")
    if pg_restore is None:
        raise RuntimeError("pg_restore is not installed or not available on PATH")

    _ensure_artifact_directory(output_dir)
    final_path = output_dir / filename
    temp_path: Path | None = None
    stderr_path: Path | None = None
    verify_stderr_path: Path | None = None
    try:
        with (
            tempfile.NamedTemporaryFile(
                prefix=f".{filename}.",
                suffix=".tmp",
                dir=output_dir,
                delete=False,
            ) as temp_file,
            tempfile.NamedTemporaryFile(
                prefix=f".{filename}.stderr.",
                suffix=".tmp",
                dir=output_dir,
                delete=False,
            ) as stderr_file,
        ):
            temp_path = Path(temp_file.name)
            stderr_path = Path(stderr_file.name)
            result = subprocess.run(
                command,
                stdout=temp_file,
                stderr=stderr_file,
                env=env,
                check=False,
            )

        if result.returncode != 0:
            assert stderr_path is not None
            stderr = _read_text_file_bounded(
                stderr_path,
                limit_bytes=PG_DUMP_STDERR_LIMIT_BYTES,
            )
            raise RuntimeError(stderr.strip() or "pg_dump failed")
        assert temp_path is not None
        if temp_path.stat().st_size == 0:
            raise RuntimeError("pg_dump produced no output")

        with tempfile.NamedTemporaryFile(
            prefix=f".{filename}.pg_restore_stderr.",
            suffix=".tmp",
            dir=output_dir,
            delete=False,
        ) as verify_stderr_file:
            verify_stderr_path = Path(verify_stderr_file.name)
            verify_result = subprocess.run(
                [pg_restore, "--list", str(temp_path)],
                stdout=subprocess.DEVNULL,
                stderr=verify_stderr_file,
                check=False,
            )
        if verify_result.returncode != 0:
            assert verify_stderr_path is not None
            stderr = _read_text_file_bounded(
                verify_stderr_path,
                limit_bytes=PG_DUMP_STDERR_LIMIT_BYTES,
            )
            raise RuntimeError(stderr.strip() or "pg_restore could not read pg_dump archive")

        os.replace(temp_path, final_path)
        temp_path = None
        return _normalize_artifact_file(final_path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        if stderr_path is not None:
            stderr_path.unlink(missing_ok=True)
        if verify_stderr_path is not None:
            verify_stderr_path.unlink(missing_ok=True)


def _configured_csv_artifacts(session: Session, dataset: ExportDataset) -> list[ExportArtifact]:
    return [
        _cases_csv_artifact(session, rows=dataset.case_rows),
        _utility_questionnaire_responses_csv_artifact(
            session,
            rows=dataset.utility_questionnaire_response_rows,
        ),
        _task_timing_summaries_csv_artifact(
            session,
            rows=dataset.task_timing_summary_rows,
        ),
        _study_component_4_timing_csv_artifact(
            session,
            rows=dataset.study_component_4_timing_rows,
        ),
    ]


def _configured_parquet_artifact(
    session: Session,
    dataset: ExportDataset,
    *,
    export_type: str,
) -> ExportArtifact:
    if export_type == "cases_parquet":
        return _cases_parquet_artifact(session, rows=dataset.case_rows)
    if export_type == "task_final_utility_questionnaire_responses_parquet":
        return _utility_questionnaire_responses_parquet_artifact(
            session,
            rows=dataset.utility_questionnaire_response_rows,
        )
    if export_type == "task_timing_summaries_parquet":
        return _task_timing_summaries_parquet_artifact(
            session,
            rows=dataset.task_timing_summary_rows,
        )
    if export_type == "study_component_4_timing_parquet":
        return _study_component_4_timing_parquet_artifact(
            session,
            rows=dataset.study_component_4_timing_rows,
        )
    raise ValueError(f"Unsupported parquet export type: {export_type}")


def export_configured_archives(
    session: Session,
    *,
    settings: Settings,
    runtime: RuntimeSettings,
    background_job_id: UUID,
) -> list[ExportRun]:
    linked_job_id = _require_background_job_id(background_job_id)
    run_at = _background_job_run_at(session, background_job_id=linked_job_id)
    output_root = ensure_directory(runtime.primary_export_dir or str(settings.exports_dir))
    mirror_dir_setting = runtime.secondary_export_dir or (
        str(settings.secondary_export_dir) if settings.secondary_export_dir is not None else None
    )
    run_stamp, output_dir = _job_run_directory(
        output_root,
        run_at=run_at,
        background_job_id=linked_job_id,
    )
    mirror_run_dir = (
        ensure_directory(mirror_dir_setting) / run_stamp if mirror_dir_setting else None
    )
    runs: list[ExportRun] = []
    artifacts: list[ExportArtifact] = []
    dataset = (
        _export_dataset(session)
        if runtime.csv_export_enabled or runtime.parquet_export_enabled
        else None
    )
    if runtime.json_export_enabled:
        artifacts.append(_json_archive_artifact(session))
    if runtime.jsonl_export_enabled:
        artifacts.append(_jsonl_archive_artifact(session))
    if runtime.csv_export_enabled:
        assert dataset is not None
        artifacts.extend(_configured_csv_artifacts(session, dataset))
    if runtime.parquet_export_enabled:
        assert dataset is not None
        for export_type in (
            "cases_parquet",
            "task_final_utility_questionnaire_responses_parquet",
            "task_timing_summaries_parquet",
            "study_component_4_timing_parquet",
        ):
            try:
                artifacts.append(
                    _configured_parquet_artifact(
                        session,
                        dataset,
                        export_type=export_type,
                    )
                )
            except Exception as exc:
                runs.append(
                    _record_failed_export(
                        session,
                        export_type=export_type,
                        error_text=str(exc),
                        background_job_id=linked_job_id,
                    )
                )
    artifacts.extend(
        [
            _rater_role_cumulative_report_artifact(session),
            _rater_role_weekly_report_artifact(session, settings=settings),
            _rater_role_block_report_artifact(session, settings=settings),
        ]
    )
    for artifact in artifacts:
        try:
            primary_run = _record_export_run(
                session,
                artifact=artifact,
                output_dir=output_dir,
                background_job_id=linked_job_id,
            )
            runs.append(primary_run)
        except Exception as exc:  # pragma: no cover - filesystem dependent
            runs.append(
                _record_failed_export(
                    session,
                    export_type=artifact.export_type,
                    error_text=str(exc),
                    background_job_id=linked_job_id,
                )
            )
            continue
        if mirror_run_dir is not None and primary_run.status != ExportRunStatus.FAILED:
            try:
                runs.append(
                    _record_export_run(
                        session,
                        artifact=artifact,
                        output_dir=mirror_run_dir,
                        background_job_id=linked_job_id,
                        persistence_target=ExportRunPersistenceTarget.MIRROR,
                    )
                )
            except Exception as exc:  # pragma: no cover - filesystem dependent
                runs.append(
                    _record_failed_export(
                        session,
                        export_type=artifact.export_type,
                        error_text=str(exc),
                        background_job_id=linked_job_id,
                        persistence_target=ExportRunPersistenceTarget.MIRROR,
                    )
                )
    return runs


def export_pg_dump_backup(
    session: Session,
    *,
    settings: Settings,
    runtime: RuntimeSettings,
    background_job_id: UUID,
) -> list[ExportRun]:
    linked_job_id = _require_background_job_id(background_job_id)
    runs: list[ExportRun] = []
    run_at = _background_job_run_at(session, background_job_id=linked_job_id)
    if not runtime.pg_dump_enabled:
        raise DomainConflictError("pg_dump backups are disabled in runtime settings.")
    output_dir = ensure_directory(runtime.backup_dir or str(settings.backup_dir))
    mirror_dir_setting = runtime.secondary_backup_dir or (
        str(settings.secondary_backup_dir) if settings.secondary_backup_dir is not None else None
    )
    stamp = _job_run_stamp(run_at=run_at, background_job_id=linked_job_id)
    backup_specs = (
        (
            PG_DUMP_BACKUP_EXPORT_TYPE,
            f"pgdump-{stamp}.sql.gz",
            _write_pg_dump_backup_file,
        ),
        (
            PG_DUMP_CUSTOM_BACKUP_EXPORT_TYPE,
            f"pgdump-{stamp}.pgdump",
            _write_pg_dump_custom_backup_file,
        ),
    )
    for export_type, filename, write_backup_file in backup_specs:
        existing_primary = _export_run_for_job(
            session,
            background_job_id=linked_job_id,
            export_type=export_type,
            persistence_target=ExportRunPersistenceTarget.PRIMARY,
        )
        if existing_primary is not None:
            primary_run = existing_primary
        else:
            try:
                path = write_backup_file(
                    settings=settings,
                    output_dir=output_dir,
                    filename=filename,
                )
                primary_run = _record_file_export_run(
                    session,
                    export_type=export_type,
                    path=path,
                    background_job_id=linked_job_id,
                )
            except Exception as exc:  # pragma: no cover - external executable dependent
                primary_run = _record_failed_export(
                    session,
                    export_type=export_type,
                    error_text=str(exc),
                    background_job_id=linked_job_id,
                )
        runs.append(primary_run)

        if not mirror_dir_setting or primary_run.status == ExportRunStatus.FAILED:
            continue
        try:
            existing_mirror = _export_run_for_job(
                session,
                background_job_id=linked_job_id,
                export_type=export_type,
                persistence_target=ExportRunPersistenceTarget.MIRROR,
            )
            if existing_mirror is not None:
                runs.append(existing_mirror)
            elif primary_run.artifact_path is None:
                raise RuntimeError("primary pg_dump artifact path is unavailable")
            else:
                mirror_path = _copy_to_mirror(
                    Path(primary_run.artifact_path),
                    ensure_directory(mirror_dir_setting),
                )
                runs.append(
                    _record_file_export_run(
                        session,
                        export_type=export_type,
                        path=mirror_path,
                        background_job_id=linked_job_id,
                        persistence_target=ExportRunPersistenceTarget.MIRROR,
                    )
                )
        except Exception as exc:  # pragma: no cover - filesystem dependent
            runs.append(
                _record_failed_export(
                    session,
                    export_type=export_type,
                    error_text=str(exc),
                    background_job_id=linked_job_id,
                    persistence_target=ExportRunPersistenceTarget.MIRROR,
                )
            )
    return runs


def list_recent_export_runs(session: Session, *, limit: int = 50) -> list[ExportRun]:
    return list(
        session.exec(
            select(ExportRun).order_by(desc(sql_attr(ExportRun.created_at))).limit(limit)
        ).all()
    )


def list_export_runs_page(
    session: Session,
    *,
    page: int = 1,
    page_size: int = 50,
    export_type: str | None = None,
    status: ExportRunStatus | None = None,
) -> tuple[list[ExportRun], int]:
    query = select(ExportRun)
    count_query = select(func.count()).select_from(ExportRun)

    if export_type:
        query = query.where(ExportRun.export_type == export_type)
        count_query = count_query.where(ExportRun.export_type == export_type)
    if status is not None:
        query = query.where(ExportRun.status == status)
        count_query = count_query.where(ExportRun.status == status)

    total = session.exec(count_query).one()
    offset = max(page - 1, 0) * page_size
    items = list(
        session.exec(
            query.order_by(desc(sql_attr(ExportRun.created_at))).offset(offset).limit(page_size)
        ).all()
    )
    return items, int(total)
