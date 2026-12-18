"""Dry-run audit/backfill helpers for secondary task Anes-A final sources."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import asc
from sqlmodel import Session, select
from study_app.models import (
    AssignmentDecision,
    StudyRole,
    Task,
    TaskFinal,
    TaskWorkArtifact,
)
from study_app.sqltypes import sql_attr

SECONDARY_SOURCE_ROLES = (StudyRole.B, StudyRole.C, StudyRole.D)
SOURCE_FINAL_FIELD = "source_anes_a_final_id"


@dataclass(frozen=True)
class SourceFinalAuditRow:
    task_id: UUID
    case_id: UUID
    role: str
    classification: str
    anchor_at: datetime | None
    anchor_source: str | None
    current_source_anes_a_final_id: UUID | None
    selected_source_anes_a_final_id: UUID | None
    candidate_anes_a_final_ids: tuple[UUID, ...]
    flags: tuple[str, ...] = ()
    reason: str | None = None


@dataclass(frozen=True)
class SourceFinalBackfillAudit:
    mode: str
    scanned_count: int
    would_update_count: int
    updated_count: int
    summary_counts: dict[str, int]
    rows: tuple[SourceFinalAuditRow, ...]
    integration_notes: tuple[str, ...] = ()


def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, tuple | list | set | frozenset):
        return [_json_safe(item) for item in value]
    return value


def _row_payload(row: SourceFinalAuditRow) -> dict[str, Any]:
    return _json_safe(
        {
            "task_id": row.task_id,
            "case_id": row.case_id,
            "role": row.role,
            "classification": row.classification,
            "anchor_at": row.anchor_at,
            "anchor_source": row.anchor_source,
            "current_source_anes_a_final_id": row.current_source_anes_a_final_id,
            "selected_source_anes_a_final_id": row.selected_source_anes_a_final_id,
            "candidate_anes_a_final_ids": row.candidate_anes_a_final_ids,
            "flags": row.flags,
            "reason": row.reason,
        }
    )


def source_final_backfill_audit_payload(result: SourceFinalBackfillAudit) -> dict[str, Any]:
    return {
        "mode": result.mode,
        "scanned_count": result.scanned_count,
        "would_update_count": result.would_update_count,
        "updated_count": result.updated_count,
        "summary_counts": dict(result.summary_counts),
        "integration_notes": list(result.integration_notes),
        "rows": [_row_payload(row) for row in result.rows],
    }


def _role_value(role: Any) -> str:
    return str(role.value if hasattr(role, "value") else role)


def _source_field_available() -> bool:
    return hasattr(Task, SOURCE_FINAL_FIELD)


def _task_source_final_id(task: Task) -> UUID | None:
    value = getattr(task, SOURCE_FINAL_FIELD, None)
    return value if isinstance(value, UUID) else None


def _anchor_from_task(session: Session, *, task: Task) -> tuple[datetime | None, str | None]:
    if task.created_at is not None:
        return task.created_at, "task.created_at"

    assignment_timestamps: list[tuple[datetime, str]] = []
    assignments = session.exec(
        select(AssignmentDecision)
        .where(AssignmentDecision.task_id == task.id)
        .order_by(asc(sql_attr(AssignmentDecision.created_at)))
    ).all()
    for assignment in assignments:
        for field_name in ("created_at", "decided_at", "published_at"):
            value = getattr(assignment, field_name, None)
            if value is not None:
                assignment_timestamps.append((value, f"assignment.{field_name}"))
    if assignment_timestamps:
        assignment_timestamps.sort(key=lambda item: item[0])
        return assignment_timestamps[0]

    artifact = session.exec(
        select(TaskWorkArtifact)
        .where(TaskWorkArtifact.task_id == task.id, TaskWorkArtifact.opened_at.is_not(None))
        .order_by(asc(sql_attr(TaskWorkArtifact.opened_at)))
    ).first()
    if artifact is not None:
        return artifact.opened_at, "task_work_artifact.opened_at"
    return None, None


def _candidate_anes_a_finals(
    session: Session,
    *,
    task: Task,
    anchor_at: datetime,
) -> list[TaskFinal]:
    return list(
        session.exec(
            select(TaskFinal)
            .join(Task, sql_attr(TaskFinal.task_id) == sql_attr(Task.id))
            .where(
                Task.case_id == task.case_id,
                Task.role == StudyRole.A,
                TaskFinal.submitted_at <= anchor_at,
            )
            .order_by(
                asc(sql_attr(TaskFinal.submitted_at)),
                asc(sql_attr(TaskFinal.created_at)),
                asc(sql_attr(TaskFinal.final_version)),
                asc(sql_attr(TaskFinal.id)),
            )
        ).all()
    )


def _classify_task(session: Session, *, task: Task) -> SourceFinalAuditRow:
    current_source_id = _task_source_final_id(task)
    anchor_at, anchor_source = _anchor_from_task(session, task=task)
    if anchor_at is None:
        return SourceFinalAuditRow(
            task_id=task.id,
            case_id=task.case_id,
            role=_role_value(task.role),
            classification="missing_source",
            anchor_at=None,
            anchor_source=None,
            current_source_anes_a_final_id=current_source_id,
            selected_source_anes_a_final_id=None,
            candidate_anes_a_final_ids=(),
            reason="No task, assignment, or work-artifact anchor timestamp was available.",
        )

    candidates = _candidate_anes_a_finals(session, task=task, anchor_at=anchor_at)
    candidate_ids = tuple(candidate.id for candidate in candidates)
    if current_source_id is not None:
        if current_source_id in candidate_ids:
            return SourceFinalAuditRow(
                task_id=task.id,
                case_id=task.case_id,
                role=_role_value(task.role),
                classification="already_set",
                anchor_at=anchor_at,
                anchor_source=anchor_source,
                current_source_anes_a_final_id=current_source_id,
                selected_source_anes_a_final_id=current_source_id,
                candidate_anes_a_final_ids=candidate_ids,
                reason="Task already points at a valid same-case Anes-A final.",
            )
        selected_id = candidate_ids[0] if len(candidate_ids) == 1 else None
        return SourceFinalAuditRow(
            task_id=task.id,
            case_id=task.case_id,
            role=_role_value(task.role),
            classification="payload_mismatch",
            anchor_at=anchor_at,
            anchor_source=anchor_source,
            current_source_anes_a_final_id=current_source_id,
            selected_source_anes_a_final_id=selected_id,
            candidate_anes_a_final_ids=candidate_ids,
            flags=("payload_mismatch",),
            reason=(
                "Existing source_anes_a_final_id is not a same-case Anes-A final submitted "
                "before or at the selected anchor."
            ),
        )

    if not candidates:
        return SourceFinalAuditRow(
            task_id=task.id,
            case_id=task.case_id,
            role=_role_value(task.role),
            classification="missing_source",
            anchor_at=anchor_at,
            anchor_source=anchor_source,
            current_source_anes_a_final_id=None,
            selected_source_anes_a_final_id=None,
            candidate_anes_a_final_ids=(),
            reason="No same-case Anes-A final was submitted before or at the selected anchor.",
        )
    if len(candidates) > 1:
        return SourceFinalAuditRow(
            task_id=task.id,
            case_id=task.case_id,
            role=_role_value(task.role),
            classification="ambiguous",
            anchor_at=anchor_at,
            anchor_source=anchor_source,
            current_source_anes_a_final_id=None,
            selected_source_anes_a_final_id=None,
            candidate_anes_a_final_ids=candidate_ids,
            reason=(
                "Multiple same-case Anes-A finals were submitted before or at the selected anchor."
            ),
        )
    return SourceFinalAuditRow(
        task_id=task.id,
        case_id=task.case_id,
        role=_role_value(task.role),
        classification="unambiguous",
        anchor_at=anchor_at,
        anchor_source=anchor_source,
        current_source_anes_a_final_id=None,
        selected_source_anes_a_final_id=candidates[0].id,
        candidate_anes_a_final_ids=candidate_ids,
        reason="Exactly one same-case Anes-A final was submitted before or at the selected anchor.",
    )


def build_source_final_backfill_audit(
    session: Session,
    *,
    apply: bool = False,
) -> SourceFinalBackfillAudit:
    rows: list[SourceFinalAuditRow] = []
    updated_count = 0
    source_field_available = _source_field_available()
    tasks = session.exec(
        select(Task)
        .where(sql_attr(Task.role).in_([role.value for role in SECONDARY_SOURCE_ROLES]))
        .order_by(asc(sql_attr(Task.case_id)), asc(sql_attr(Task.role)), asc(sql_attr(Task.id)))
    ).all()
    for task in tasks:
        row = _classify_task(session, task=task)
        rows.append(row)
        if not apply or row.classification != "unambiguous":
            continue
        if not source_field_available:
            continue
        setattr(task, SOURCE_FINAL_FIELD, row.selected_source_anes_a_final_id)
        session.add(task)
        updated_count += 1

    summary_counts = Counter(row.classification for row in rows)
    for key in ("unambiguous", "missing_source", "ambiguous", "already_set", "payload_mismatch"):
        summary_counts.setdefault(key, 0)
    integration_notes: list[str] = []
    if not source_field_available:
        integration_notes.append(
            "Task.source_anes_a_final_id is not present in this workspace; apply mode cannot "
            "persist backfill updates until the nullable Task field and migration are integrated."
        )
    return SourceFinalBackfillAudit(
        mode="apply" if apply else "dry_run",
        scanned_count=len(rows),
        would_update_count=summary_counts["unambiguous"],
        updated_count=updated_count,
        summary_counts=dict(summary_counts),
        rows=tuple(rows),
        integration_notes=tuple(integration_notes),
    )
