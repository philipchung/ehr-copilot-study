"""Timing evidence policy and status helpers for task work artifacts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlmodel import Session, col, select
from study_app.models import (
    StudyRole,
    Task,
    TaskEvent,
    TaskEventType,
    TaskTimingEvidenceContract,
    TaskTimingEvidenceIssue,
    TaskWorkArtifact,
    User,
)
from study_app.services.legacy_timing_acceptance import (
    legacy_timing_acceptance_shape_satisfied_for_requirement,
)
from study_app.services.task_timer_events import (
    TIMING_RELEVANT_EVENT_TYPES,
    canonical_timing_has_client_authored_task_start_through_event,
    is_client_authored_timer_event,
)


class TimingEvidenceRequirement(StrEnum):
    NONE = "none"
    INITIAL_PLAN_INTERVAL = "requires_initial_plan_interval"
    UPDATED_PLAN_INTERVAL = "requires_updated_plan_interval"
    TASK_PLAN_INTERVAL = "requires_task_plan_interval"


class ArtifactTimingEvidenceStatusCode(StrEnum):
    NOT_REQUIRED = "not_required"
    NOT_EVALUATED = "not_evaluated"
    SATISFIED = "satisfied"
    MISSING = "missing"
    DEGRADED = "degraded"


class ArtifactTimingEvidenceSource(StrEnum):
    NONE = "none"
    STRICT = "strict"
    LEGACY_EXPORTED_SERVER_START_V1 = "legacy_exported_server_start_v1"
    LEGACY_SERVER_START_ACCEPTED_V1 = "legacy_server_start_accepted_v1"
    DEGRADED_ISSUE = "degraded_issue"


@dataclass(frozen=True)
class ArtifactTimingEvidenceStatus:
    contract: TaskTimingEvidenceContract
    status: ArtifactTimingEvidenceStatusCode
    requirement: TimingEvidenceRequirement
    has_client_authored_task_started: bool = False
    source: ArtifactTimingEvidenceSource = ArtifactTimingEvidenceSource.NONE
    reason_code: str | None = None
    assigned_at: datetime | None = None
    reason: str | None = None
    legacy_timing_export_run_id: UUID | None = None
    legacy_timing_exported_at: datetime | None = None
    legacy_timing_accepted_at: datetime | None = None
    legacy_timing_accepted_by_user_id: UUID | None = None
    legacy_timing_acceptance_source: str | None = None
    legacy_timing_acceptance_reason: str | None = None
    degradation_issue_id: UUID | None = None
    degradation_command_id: str | None = None

    @property
    def ok(self) -> bool:
        return self.status in {
            ArtifactTimingEvidenceStatusCode.NOT_REQUIRED,
            ArtifactTimingEvidenceStatusCode.SATISFIED,
            ArtifactTimingEvidenceStatusCode.DEGRADED,
        }


_COMMAND_REQUIREMENTS = {
    "ANES_A_INITIAL_PLAN_COMPLETE": TimingEvidenceRequirement.INITIAL_PLAN_INTERVAL,
    "ANES_A_UPDATED_PLAN_COMPLETE": TimingEvidenceRequirement.UPDATED_PLAN_INTERVAL,
    "TASK_PLAN_COMPLETE": TimingEvidenceRequirement.TASK_PLAN_INTERVAL,
    "TASK_SUBMIT": TimingEvidenceRequirement.TASK_PLAN_INTERVAL,
}


def timing_evidence_requirement_for_command(
    *,
    task: Task,
    command_type: str | None,
) -> TimingEvidenceRequirement:
    if command_type is None:
        return TimingEvidenceRequirement.NONE
    if command_type == "TASK_SUBMIT" and task.role == StudyRole.A:
        return TimingEvidenceRequirement.INITIAL_PLAN_INTERVAL
    return _COMMAND_REQUIREMENTS.get(command_type, TimingEvidenceRequirement.NONE)


def analysis_timing_command_for_task(task: Task) -> str | None:
    role = str(task.role.value if hasattr(task.role, "value") else task.role)
    if role == StudyRole.A.value:
        return "TASK_SUBMIT"
    if role in {StudyRole.B.value, StudyRole.C.value, StudyRole.D.value}:
        return "TASK_PLAN_COMPLETE"
    return None


def _artifact_timing_evidence_status(
    *,
    artifact: TaskWorkArtifact,
    contract: TaskTimingEvidenceContract,
    status: ArtifactTimingEvidenceStatusCode,
    requirement: TimingEvidenceRequirement,
    has_client_authored_task_started: bool = False,
    source: ArtifactTimingEvidenceSource = ArtifactTimingEvidenceSource.NONE,
    reason_code: str | None = None,
    degradation_issue_id: UUID | None = None,
    degradation_command_id: str | None = None,
) -> ArtifactTimingEvidenceStatus:
    return ArtifactTimingEvidenceStatus(
        contract=contract,
        status=status,
        requirement=requirement,
        has_client_authored_task_started=has_client_authored_task_started,
        source=source,
        reason_code=reason_code,
        assigned_at=getattr(artifact, "assigned_at", None),
        reason=getattr(artifact, "reason", None),
        legacy_timing_export_run_id=getattr(artifact, "legacy_timing_export_run_id", None),
        legacy_timing_exported_at=getattr(artifact, "legacy_timing_exported_at", None),
        legacy_timing_accepted_at=getattr(artifact, "legacy_timing_accepted_at", None),
        legacy_timing_accepted_by_user_id=getattr(
            artifact,
            "legacy_timing_accepted_by_user_id",
            None,
        ),
        legacy_timing_acceptance_source=getattr(
            artifact,
            "legacy_timing_acceptance_source",
            None,
        ),
        legacy_timing_acceptance_reason=getattr(
            artifact,
            "legacy_timing_acceptance_reason",
            None,
        ),
        degradation_issue_id=degradation_issue_id,
        degradation_command_id=degradation_command_id,
    )


def task_work_artifact_timing_evidence_status(
    session: Session,
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    actor: User | None,
    command_type: str | None,
) -> ArtifactTimingEvidenceStatus:
    contract = _artifact_contract(artifact)
    requirement = timing_evidence_requirement_for_command(
        task=task,
        command_type=command_type,
    )
    if actor is None:
        status = (
            ArtifactTimingEvidenceStatusCode.NOT_REQUIRED
            if requirement == TimingEvidenceRequirement.NONE
            else ArtifactTimingEvidenceStatusCode.NOT_EVALUATED
        )
        return _artifact_timing_evidence_status(
            artifact=artifact,
            contract=contract,
            status=status,
            requirement=requirement,
            reason_code="actor_required" if requirement != TimingEvidenceRequirement.NONE else None,
        )

    events = _timing_events(session, task=task, actor=actor, artifact=artifact)
    has_client_authored_task_started = _has_client_authored_task_started(events)
    if requirement == TimingEvidenceRequirement.NONE:
        return _artifact_timing_evidence_status(
            artifact=artifact,
            contract=contract,
            status=ArtifactTimingEvidenceStatusCode.NOT_REQUIRED,
            requirement=requirement,
            has_client_authored_task_started=has_client_authored_task_started,
        )
    issue = task_timing_evidence_issue_for_phase(
        session,
        task=task,
        artifact=artifact,
        actor=actor,
        timing_phase=timing_phase_for_requirement(requirement),
    )
    if issue is not None:
        return _artifact_timing_evidence_status(
            artifact=artifact,
            contract=contract,
            status=ArtifactTimingEvidenceStatusCode.DEGRADED,
            requirement=requirement,
            has_client_authored_task_started=has_client_authored_task_started,
            source=ArtifactTimingEvidenceSource.DEGRADED_ISSUE,
            reason_code="timing_evidence_degraded",
            degradation_issue_id=issue.id,
            degradation_command_id=issue.command_id,
        )
    if _has_strict_timing_evidence(events, requirement=requirement):
        return _artifact_timing_evidence_status(
            artifact=artifact,
            contract=contract,
            status=ArtifactTimingEvidenceStatusCode.SATISFIED,
            requirement=requirement,
            has_client_authored_task_started=has_client_authored_task_started,
            source=ArtifactTimingEvidenceSource.STRICT,
        )
    if _has_legacy_timing_evidence(
        events,
        contract=contract,
        legacy_timing_export_run_id=getattr(artifact, "legacy_timing_export_run_id", None),
        legacy_timing_exported_at=getattr(artifact, "legacy_timing_exported_at", None),
    ):
        return _artifact_timing_evidence_status(
            artifact=artifact,
            contract=contract,
            status=ArtifactTimingEvidenceStatusCode.SATISFIED,
            requirement=requirement,
            has_client_authored_task_started=has_client_authored_task_started,
            source=ArtifactTimingEvidenceSource.LEGACY_EXPORTED_SERVER_START_V1,
        )
    if _has_accepted_legacy_timing_evidence(
        artifact=artifact,
        events=events,
        contract=contract,
        requirement=requirement,
    ):
        return _artifact_timing_evidence_status(
            artifact=artifact,
            contract=contract,
            status=ArtifactTimingEvidenceStatusCode.SATISFIED,
            requirement=requirement,
            has_client_authored_task_started=has_client_authored_task_started,
            source=ArtifactTimingEvidenceSource.LEGACY_SERVER_START_ACCEPTED_V1,
        )
    if contract == TaskTimingEvidenceContract.LEGACY_SERVER_START_ACCEPTED_V1:
        return _artifact_timing_evidence_status(
            artifact=artifact,
            contract=contract,
            status=ArtifactTimingEvidenceStatusCode.MISSING,
            requirement=requirement,
            has_client_authored_task_started=has_client_authored_task_started,
            reason_code="accepted_legacy_server_start_policy_unsatisfied",
        )
    if _has_unproven_legacy_timing_evidence(
        events,
        contract=contract,
        legacy_timing_export_run_id=getattr(artifact, "legacy_timing_export_run_id", None),
        legacy_timing_exported_at=getattr(artifact, "legacy_timing_exported_at", None),
    ):
        return _artifact_timing_evidence_status(
            artifact=artifact,
            contract=contract,
            status=ArtifactTimingEvidenceStatusCode.MISSING,
            requirement=requirement,
            has_client_authored_task_started=has_client_authored_task_started,
            reason_code="legacy_server_start_unproven",
        )
    return _artifact_timing_evidence_status(
        artifact=artifact,
        contract=contract,
        status=ArtifactTimingEvidenceStatusCode.MISSING,
        requirement=requirement,
        has_client_authored_task_started=has_client_authored_task_started,
        reason_code="timing_evidence_missing",
    )


def timing_phase_for_requirement(requirement: TimingEvidenceRequirement) -> str | None:
    if requirement == TimingEvidenceRequirement.INITIAL_PLAN_INTERVAL:
        return "initial_plan"
    if requirement == TimingEvidenceRequirement.UPDATED_PLAN_INTERVAL:
        return "updated_plan"
    if requirement == TimingEvidenceRequirement.TASK_PLAN_INTERVAL:
        return "task_plan"
    return None


def timing_phase_for_command(*, task: Task, command_type: str | None) -> str | None:
    requirement = timing_evidence_requirement_for_command(task=task, command_type=command_type)
    return timing_phase_for_requirement(requirement)


def task_timing_evidence_issue_for_phase(
    session: Session,
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    actor: User,
    timing_phase: str | None,
) -> TaskTimingEvidenceIssue | None:
    if timing_phase is None:
        return None
    session.flush()
    return session.exec(
        select(TaskTimingEvidenceIssue)
        .where(
            TaskTimingEvidenceIssue.task_id == task.id,
            TaskTimingEvidenceIssue.task_work_artifact_id == artifact.id,
            TaskTimingEvidenceIssue.actor_user_id == actor.id,
            TaskTimingEvidenceIssue.timing_phase == timing_phase,
        )
        .order_by(col(TaskTimingEvidenceIssue.created_at).desc())
        .limit(1)
    ).first()


def _artifact_contract(artifact: TaskWorkArtifact) -> TaskTimingEvidenceContract:
    value = getattr(artifact, "timing_evidence_contract", TaskTimingEvidenceContract.STRICT)
    return TaskTimingEvidenceContract(str(value))


def _timing_events(
    session: Session,
    *,
    task: Task,
    actor: User,
    artifact: TaskWorkArtifact,
) -> list[TaskEvent]:
    session.flush()
    event_type_values = tuple(event_type.value for event_type in TIMING_RELEVANT_EVENT_TYPES)
    return list(
        session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.actor_user_id == actor.id,
                col(TaskEvent.task_work_artifact_id) == artifact.id,
                col(TaskEvent.event_type).in_(event_type_values),
            )
        ).all()
    )


def _has_strict_timing_evidence(
    events: list[TaskEvent],
    *,
    requirement: TimingEvidenceRequirement,
) -> bool:
    if requirement == TimingEvidenceRequirement.INITIAL_PLAN_INTERVAL:
        return _has_reconstructable_initial_plan_timing(events)
    if requirement == TimingEvidenceRequirement.UPDATED_PLAN_INTERVAL:
        return _has_reconstructable_plan_completion_timing(events, phase="updated_plan")
    if requirement == TimingEvidenceRequirement.TASK_PLAN_INTERVAL:
        return _has_reconstructable_plan_completion_timing(events, phase="task_plan")
    return True


def _has_reconstructable_initial_plan_timing(events: list[TaskEvent]) -> bool:
    if canonical_timing_has_client_authored_task_start_through_event(
        events,
        event_type=TaskEventType.PLAN_COMPLETED,
        occurrence="first",
        predicate=lambda event: (event.payload_json or {}).get("phase") == "initial_plan",
    ):
        return True
    return canonical_timing_has_client_authored_task_start_through_event(
        events,
        event_type=TaskEventType.PLAN_COMPLETED,
        occurrence="first",
        predicate=lambda event: (event.payload_json or {}).get("phase") is None,
    )


def _has_client_authored_task_started(events: list[TaskEvent]) -> bool:
    return any(
        _is_task_started_event(event) and is_client_authored_timer_event(event) for event in events
    )


def _has_reconstructable_plan_completion_timing(
    events: list[TaskEvent],
    *,
    phase: str,
) -> bool:
    return canonical_timing_has_client_authored_task_start_through_event(
        events,
        event_type=TaskEventType.PLAN_COMPLETED,
        occurrence="last",
        predicate=lambda event: (event.payload_json or {}).get("phase") == phase,
    )


def _has_legacy_timing_evidence(
    events: list[TaskEvent],
    *,
    contract: TaskTimingEvidenceContract,
    legacy_timing_export_run_id: UUID | None,
    legacy_timing_exported_at: datetime | None,
) -> bool:
    if contract != TaskTimingEvidenceContract.LEGACY_EXPORTED_SERVER_START_V1:
        return False
    if legacy_timing_export_run_id is None or legacy_timing_exported_at is None:
        return False
    return any(
        _is_task_started_event(event) and not is_client_authored_timer_event(event)
        for event in events
    )


def _has_accepted_legacy_timing_evidence(
    *,
    artifact: TaskWorkArtifact,
    events: list[TaskEvent],
    contract: TaskTimingEvidenceContract,
    requirement: TimingEvidenceRequirement,
) -> bool:
    if contract != TaskTimingEvidenceContract.LEGACY_SERVER_START_ACCEPTED_V1:
        return False
    if getattr(artifact, "legacy_timing_accepted_at", None) is None:
        return False
    return legacy_timing_acceptance_shape_satisfied_for_requirement(
        artifact=artifact,
        events=events,
        requirement=requirement.value,
    )


def _has_unproven_legacy_timing_evidence(
    events: list[TaskEvent],
    *,
    contract: TaskTimingEvidenceContract,
    legacy_timing_export_run_id: UUID | None,
    legacy_timing_exported_at: datetime | None,
) -> bool:
    if contract != TaskTimingEvidenceContract.LEGACY_EXPORTED_SERVER_START_V1:
        return False
    if legacy_timing_export_run_id is not None and legacy_timing_exported_at is not None:
        return False
    return any(
        _is_task_started_event(event) and not is_client_authored_timer_event(event)
        for event in events
    )


def _is_task_started_event(event: TaskEvent) -> bool:
    return str(event.event_type) == TaskEventType.TASK_STARTED.value
