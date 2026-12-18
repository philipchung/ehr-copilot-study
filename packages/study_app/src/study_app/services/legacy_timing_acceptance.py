"""Backfill helpers for explicitly accepted legacy server-start timing."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlmodel import Session, col, select
from study_app.models import (
    StudyRole,
    Task,
    TaskEvent,
    TaskEventType,
    TaskTimingEvidenceContract,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
    utcnow,
)
from study_app.services.task_timer_events import (
    canonical_timing_has_task_start_through_event,
    is_client_authored_timer_event,
)
from study_app.sqltypes import sql_attr

DEFAULT_LEGACY_TIMING_ACCEPTANCE_REASON = "legacy_server_start_accepted_by_compatibility_policy"
DEFAULT_LEGACY_TIMING_ACCEPTANCE_SOURCE = "admin_cli"
LEGACY_TIMING_ACCEPTANCE_SOURCES = frozenset({"migration", "deploy_default", "admin_cli"})


@dataclass(frozen=True)
class LegacyTimingAcceptanceCandidate:
    artifact_id: UUID
    task_id: UUID
    role: str
    status: str
    task_step: str
    eligible: bool
    reason: str


@dataclass(frozen=True)
class LegacyTimingAcceptanceResult:
    mode: str
    scanned_count: int
    eligible_count: int
    accepted_count: int
    by_role: dict[str, int]
    by_status: dict[str, int]
    by_reason: dict[str, int]
    examples: tuple[LegacyTimingAcceptanceCandidate, ...]


def legacy_timing_acceptance_shape_satisfied(
    *,
    artifact: TaskWorkArtifact,
    events: list[TaskEvent],
    require_completion: bool,
) -> bool:
    """Return whether an artifact has the reviewed legacy timing shape."""

    if not _has_legacy_server_start(events):
        return False
    if _has_client_authored_start(events):
        return False
    if not require_completion:
        return True
    role = StudyRole(str(artifact.role))
    if role == StudyRole.A:
        return _has_initial_plan_completed(events) and (
            artifact.initial_plan_raw_elapsed_seconds > 0
            or artifact.initial_plan_active_seconds > 0
        )
    if role in {StudyRole.B, StudyRole.C, StudyRole.D}:
        return _has_plan_completed(events, phase="task_plan") and (
            artifact.plan_completion_raw_elapsed_seconds > 0
            or artifact.plan_completion_active_seconds > 0
        )
    return False


def legacy_timing_acceptance_shape_satisfied_for_requirement(
    *,
    artifact: TaskWorkArtifact,
    events: list[TaskEvent],
    requirement: str,
) -> bool:
    """Return whether accepted legacy evidence satisfies a timing requirement."""

    if not _has_legacy_server_start(events):
        return False
    if _has_client_authored_start(events):
        return False
    if requirement == "requires_initial_plan_interval":
        return _has_initial_plan_completed(events) and (
            artifact.initial_plan_raw_elapsed_seconds > 0
            or artifact.initial_plan_active_seconds > 0
        )
    if requirement == "requires_updated_plan_interval":
        return _has_plan_completed(events, phase="updated_plan") and (
            artifact.plan_completion_raw_elapsed_seconds > 0
            or artifact.plan_completion_active_seconds > 0
        )
    if requirement == "requires_task_plan_interval":
        return _has_plan_completed(events, phase="task_plan") and (
            artifact.plan_completion_raw_elapsed_seconds > 0
            or artifact.plan_completion_active_seconds > 0
        )
    return False


def accept_legacy_timing_evidence(
    session: Session,
    *,
    apply: bool,
    artifact_ids: list[UUID] | None = None,
    accepted_by: User | None = None,
    acceptance_source: str = DEFAULT_LEGACY_TIMING_ACCEPTANCE_SOURCE,
    acceptance_reason: str = DEFAULT_LEGACY_TIMING_ACCEPTANCE_REASON,
    sample_limit: int = 20,
    now: datetime | None = None,
) -> LegacyTimingAcceptanceResult:
    """Dry-run or apply accepted legacy timing classification for eligible artifacts."""

    if acceptance_source not in LEGACY_TIMING_ACCEPTANCE_SOURCES:
        raise ValueError(
            "acceptance_source must be one of: "
            + ", ".join(sorted(LEGACY_TIMING_ACCEPTANCE_SOURCES))
        )
    accepted_at = now or utcnow()
    rows = _candidate_rows(session, artifact_ids=artifact_ids)
    by_role: Counter[str] = Counter()
    by_status: Counter[str] = Counter()
    by_reason: Counter[str] = Counter()
    examples: list[LegacyTimingAcceptanceCandidate] = []
    accepted_count = 0
    eligible_count = 0

    for artifact, task in rows:
        role = str(task.role.value if hasattr(task.role, "value") else task.role)
        status = str(
            artifact.status.value if hasattr(artifact.status, "value") else artifact.status
        )
        task_step = str(
            artifact.task_step.value if hasattr(artifact.task_step, "value") else artifact.task_step
        )
        events = _timing_events(session, artifact=artifact)
        eligible, reason = _candidate_eligibility(artifact=artifact, task=task, events=events)
        by_reason[reason] += 1
        if eligible:
            eligible_count += 1
            by_role[role] += 1
            by_status[status] += 1
            if apply:
                artifact.timing_evidence_contract = (
                    TaskTimingEvidenceContract.LEGACY_SERVER_START_ACCEPTED_V1
                )
                artifact.reason = "legacy_server_start_accepted"
                artifact.legacy_timing_accepted_at = accepted_at
                artifact.legacy_timing_accepted_by_user_id = (
                    accepted_by.id if accepted_by is not None else None
                )
                artifact.legacy_timing_acceptance_source = acceptance_source
                artifact.legacy_timing_acceptance_reason = acceptance_reason
                session.add(artifact)
                accepted_count += 1
        if len(examples) < sample_limit:
            examples.append(
                LegacyTimingAcceptanceCandidate(
                    artifact_id=artifact.id,
                    task_id=task.id,
                    role=role,
                    status=status,
                    task_step=task_step,
                    eligible=eligible,
                    reason=reason,
                )
            )

    return LegacyTimingAcceptanceResult(
        mode="apply" if apply else "dry_run",
        scanned_count=len(rows),
        eligible_count=eligible_count,
        accepted_count=accepted_count,
        by_role=dict(sorted(by_role.items())),
        by_status=dict(sorted(by_status.items())),
        by_reason=dict(sorted(by_reason.items())),
        examples=tuple(examples),
    )


def _candidate_rows(
    session: Session,
    *,
    artifact_ids: list[UUID] | None,
) -> list[tuple[TaskWorkArtifact, Task]]:
    statement = (
        select(TaskWorkArtifact, Task)
        .join(Task, sql_attr(TaskWorkArtifact.task_id) == sql_attr(Task.id))
        .where(
            TaskWorkArtifact.timing_evidence_contract == TaskTimingEvidenceContract.STRICT,
            TaskWorkArtifact.reason == "legacy_server_start_unproven",
        )
    )
    if artifact_ids:
        statement = statement.where(col(TaskWorkArtifact.id).in_(tuple(artifact_ids)))
    return list(session.exec(statement).all())


def _candidate_eligibility(
    *,
    artifact: TaskWorkArtifact,
    task: Task,
    events: list[TaskEvent],
) -> tuple[bool, str]:
    role = StudyRole(str(task.role))
    if role not in {StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D}:
        return False, "unsupported_role"
    if not _has_legacy_server_start(events):
        return False, "missing_legacy_server_start"
    if _has_client_authored_start(events):
        return False, "has_client_authored_start"
    status = TaskWorkArtifactStatus(str(artifact.status))
    if status == TaskWorkArtifactStatus.ACTIVE:
        return True, "eligible_active_legacy_start"
    if status not in {TaskWorkArtifactStatus.SUBMITTED, TaskWorkArtifactStatus.LOCKED}:
        return False, "unsupported_status"
    if legacy_timing_acceptance_shape_satisfied(
        artifact=artifact,
        events=events,
        require_completion=True,
    ):
        return True, f"eligible_completed_role_{role.value.lower()}"
    return False, "missing_required_completion_evidence"


def _timing_events(session: Session, *, artifact: TaskWorkArtifact) -> list[TaskEvent]:
    return list(
        session.exec(
            select(TaskEvent).where(
                TaskEvent.task_work_artifact_id == artifact.id,
                TaskEvent.task_id == artifact.task_id,
                TaskEvent.actor_user_id == artifact.owner_user_id,
            )
        ).all()
    )


def _has_legacy_server_start(events: list[TaskEvent]) -> bool:
    return any(
        _is_task_started_event(event) and not is_client_authored_timer_event(event)
        for event in events
    )


def _has_client_authored_start(events: list[TaskEvent]) -> bool:
    return any(
        _is_task_started_event(event) and is_client_authored_timer_event(event) for event in events
    )


def _has_initial_plan_completed(events: list[TaskEvent]) -> bool:
    return _has_plan_completed(
        events,
        phase="initial_plan",
    ) or canonical_timing_has_task_start_through_event(
        events,
        event_type=TaskEventType.PLAN_COMPLETED,
        occurrence="first",
        predicate=lambda event: (event.payload_json or {}).get("phase") is None,
    )


def _has_plan_completed(events: list[TaskEvent], *, phase: str) -> bool:
    return canonical_timing_has_task_start_through_event(
        events,
        event_type=TaskEventType.PLAN_COMPLETED,
        occurrence="last",
        predicate=lambda event: (event.payload_json or {}).get("phase") == phase,
    )


def _is_task_started_event(event: TaskEvent) -> bool:
    return str(event.event_type) == TaskEventType.TASK_STARTED.value
