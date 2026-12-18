"""Server-owned terminal workflow command execution."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlmodel import Session, select
from study_app.config import Settings
from study_app.domain_errors import (
    DomainBadRequestError,
    DomainConflictError,
    DomainError,
    DomainForbiddenError,
    DomainInvariantError,
    DomainNotFoundError,
    TimingEvidenceMissingError,
)
from study_app.models import (
    CaseArtifact,
    StudyRole,
    Task,
    TaskEventType,
    TaskStep,
    TaskTimingEvidenceIssue,
    TaskWorkArtifact,
    TerminalWorkflowCommand,
    TerminalWorkflowCommandStatus,
    User,
)
from study_app.schemas_workflow import (
    MalformedTimerDiagnostic,
    TerminalWorkflowCommandAbandonRequest,
    TerminalWorkflowCommandRecoveryHint,
    TerminalWorkflowCommandRequest,
    TerminalWorkflowCommandResponse,
)
from study_app.services.rater_corrections import (
    is_rater_correction_artifact,
    submit_rater_correction_from_terminal_command,
)
from study_app.services.study_clock import now as study_now
from study_app.services.study_clock import real_now_utc
from study_app.services.task_edit_leases import (
    require_admitted_task_work_context,
    require_lease_validated_task_work_context,
)
from study_app.services.task_timer_events import (
    TimerEventIngestionMode,
    TimerEventIngestionStatus,
    durable_task_started_exists,
    ingest_task_timer_event,
)
from study_app.services.task_timer_idempotency import (
    canonical_timer_event_equivalence_material,
    timer_event_retry_materials_equivalent,
)
from study_app.services.task_timing_evidence import (
    ArtifactTimingEvidenceStatusCode,
    task_work_artifact_timing_evidence_status,
    timing_phase_for_command,
)
from study_app.services.transitions.anes_a_workflow import (
    complete_chat_ehr_chart_review,
    complete_initial_plan,
    complete_updated_plan,
)
from study_app.services.transitions.reviewer_assignment_eligibility import (
    record_reviewer_eligibility,
    resolve_task_assignment_concern,
)
from study_app.services.transitions.task_progression import (
    complete_task_plan,
    project_task_timer_engagement,
    submit_task_from_terminal_command,
)
from study_app.services.workflow_common import build_task_summary, build_task_work_mutation_response
from study_app.services.workflow_drafts import draft_for_task

_TRANSIENT_DB_CONCURRENCY_SQLSTATES = {"40001", "40P01"}
_TERMINAL_WORKFLOW_TRANSIENT_DB_MAX_ATTEMPTS = 3
_TERMINAL_WORKFLOW_RUNNING_STALE_AFTER = timedelta(minutes=10)
_TERMINAL_COMMAND_MATERIAL_SCHEMA_VERSION = 1
_SERVER_SOURCE_PRECONDITIONS_KEY = "_server_source_preconditions"
LeaseValidationMode = Literal["live", "admitted"]
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _TerminalCommandCommitPolicy:
    require_request_manual_chart_review: bool = False


_DEFAULT_TERMINAL_COMMAND_COMMIT_POLICY = _TerminalCommandCommitPolicy()
_TERMINAL_COMMAND_COMMIT_POLICIES = {
    "ANES_A_INITIAL_PLAN_COMPLETE": _TerminalCommandCommitPolicy(
        require_request_manual_chart_review=True,
    ),
}


def _json_default(value: Any) -> str:
    return str(value)


def _terminal_command_commit_policy(command_type: str) -> _TerminalCommandCommitPolicy:
    return _TERMINAL_COMMAND_COMMIT_POLICIES.get(
        command_type,
        _DEFAULT_TERMINAL_COMMAND_COMMIT_POLICY,
    )


def _timer_event_fingerprint_sort_key(event: dict[str, Any]) -> tuple[str, int, str, str]:
    identity = (
        event.get("timer_event_identity")
        or event.get("client_event_id")
        or event.get("activity_id")
    )
    sequence = event.get("client_sequence")
    encoded = json.dumps(event, sort_keys=True, separators=(",", ":"), default=_json_default)
    return (
        str(identity or ""),
        sequence if isinstance(sequence, int) else 2**31 - 1,
        str(event.get("client_occurred_at") or ""),
        encoded,
    )


def _request_material(payload: TerminalWorkflowCommandRequest) -> dict[str, Any]:
    return _sanitized_request_material(payload)


def _sanitized_request_material(payload: TerminalWorkflowCommandRequest) -> dict[str, Any]:
    material = payload.model_dump(mode="json")
    diagnostics = _same_scope_malformed_timer_diagnostics(payload)
    material["malformed_timer_diagnostics"] = [
        _safe_diagnostic_payload(diagnostic) for diagnostic in diagnostics
    ]
    degraded = len(diagnostics) > 0
    material["timing_evidence_degraded"] = degraded
    material["timing_degradation_reason"] = (
        _timing_degradation_reason_for_diagnostics(diagnostics) if degraded else None
    )
    return material


def _sanitize_request_material_dict(material: dict[str, Any]) -> dict[str, Any]:
    sanitized = dict(material)
    raw_diagnostics = sanitized.get("malformed_timer_diagnostics")
    if isinstance(raw_diagnostics, list):
        diagnostics = [
            _safe_diagnostic_payload(diagnostic)
            for diagnostic in raw_diagnostics
            if _raw_diagnostic_has_known_code(diagnostic)
        ]
    else:
        diagnostics = []
    sanitized["malformed_timer_diagnostics"] = diagnostics
    degraded = len(diagnostics) > 0
    sanitized["timing_evidence_degraded"] = degraded
    sanitized["timing_degradation_reason"] = (
        _timing_degradation_reason_for_sanitized_diagnostics(diagnostics) if degraded else None
    )
    return sanitized


def _client_request_material(material: dict[str, Any]) -> dict[str, Any]:
    client_material = dict(material)
    client_material.pop(_SERVER_SOURCE_PRECONDITIONS_KEY, None)
    return client_material


def _canonical_request_material_for_fingerprint(material: dict[str, Any]) -> dict[str, Any]:
    canonical = _client_request_material(material)
    timer_events = canonical.get("timer_events")
    if isinstance(timer_events, list):
        canonical_events = [
            canonical_timer_event_equivalence_material(event)
            for event in timer_events
            if isinstance(event, dict)
        ]
        canonical["timer_events"] = sorted(
            canonical_events,
            key=_timer_event_fingerprint_sort_key,
        )
    return canonical


def _request_fingerprint_for_material(material: dict[str, Any]) -> str:
    canonical = _canonical_request_material_for_fingerprint(material)
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=_json_default)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _request_fingerprint(payload: TerminalWorkflowCommandRequest) -> str:
    return _request_fingerprint_for_material(_request_material(payload))


def _timer_event_lists_equivalent(
    left_events: list[Any],
    right_events: list[Any],
) -> bool:
    if len(left_events) != len(right_events):
        return False
    unmatched_right = list(right_events)
    for left_event in left_events:
        match_index = next(
            (
                index
                for index, right_event in enumerate(unmatched_right)
                if isinstance(left_event, dict)
                and isinstance(right_event, dict)
                and timer_event_retry_materials_equivalent(left_event, right_event)
            ),
            None,
        )
        if match_index is None:
            return False
        unmatched_right.pop(match_index)
    return not unmatched_right


def _request_materials_equivalent(
    left_material: dict[str, Any],
    right_material: dict[str, Any],
) -> bool:
    left = _client_request_material(left_material)
    right = _client_request_material(right_material)
    left_events = left.pop("timer_events", [])
    right_events = right.pop("timer_events", [])
    return (
        left == right
        and isinstance(left_events, list)
        and isinstance(right_events, list)
        and _timer_event_lists_equivalent(left_events, right_events)
    )


def _legacy_request_material_from_command(command: TerminalWorkflowCommand) -> dict[str, Any]:
    lease_identity = dict(command.lease_identity_json or {})
    lease_identity.setdefault("lease_generation", 1)
    if command.expected_task_work_artifact_id is None:
        raise DomainInvariantError("Legacy terminal command is missing expected artifact material.")
    return {
        "command_id": command.command_id,
        "command_type": command.command_type,
        "lease_identity": lease_identity,
        "expected_task_work_artifact_id": str(command.expected_task_work_artifact_id),
        "expected_final_version": command.expected_final_version,
        "expected_draft_version": command.expected_draft_version,
        "form_json": command.form_json,
        "plan_text": command.plan_text,
        "questionnaire_json": command.questionnaire_json,
        "decision": None,
        "reason": None,
        "self_reported_inactive_seconds": 0,
        "timer_events": command.timer_events_json,
        "timer_snapshot": command.timer_snapshot_json,
        "timing_evidence_degraded": False,
        "timing_degradation_reason": None,
        "malformed_timer_diagnostics": [],
    }


def _request_material_from_command(command: TerminalWorkflowCommand) -> dict[str, Any]:
    material = command.request_material_json or {}
    if material.get("command_id") == command.command_id:
        hydrated = _client_request_material(material)
        hydrated.setdefault("timing_evidence_degraded", False)
        hydrated.setdefault("timing_degradation_reason", None)
        hydrated.setdefault("malformed_timer_diagnostics", [])
        return _sanitize_request_material_dict(hydrated)
    return _sanitize_request_material_dict(_legacy_request_material_from_command(command))


def _payload_from_command(command: TerminalWorkflowCommand) -> TerminalWorkflowCommandRequest:
    return TerminalWorkflowCommandRequest.model_validate(_request_material_from_command(command))


def _coerce_utc(value) -> Any:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _command_stale_after(command: TerminalWorkflowCommand):
    status = TerminalWorkflowCommandStatus(str(command.status))
    if status == TerminalWorkflowCommandStatus.RECEIVED:
        anchor = command.received_at
    elif status == TerminalWorkflowCommandStatus.RUNNING:
        anchor = command.started_at or command.received_at
    else:
        return None
    anchor = _coerce_utc(anchor)
    return anchor + _TERMINAL_WORKFLOW_RUNNING_STALE_AFTER if anchor is not None else None


def _command_retry_after_seconds(command: TerminalWorkflowCommand, *, now) -> int | None:
    status = TerminalWorkflowCommandStatus(str(command.status))
    if status == TerminalWorkflowCommandStatus.RECEIVED:
        return 0
    if status != TerminalWorkflowCommandStatus.RUNNING:
        return None
    stale_after = _command_stale_after(command)
    if stale_after is None:
        return None
    return max(0, math.ceil((stale_after - now).total_seconds()))


def _command_recovery_hint(
    command: TerminalWorkflowCommand,
    *,
    now,
) -> TerminalWorkflowCommandRecoveryHint | None:
    status = TerminalWorkflowCommandStatus(str(command.status))
    if status == TerminalWorkflowCommandStatus.RECEIVED:
        return "retry_same_command"
    if status == TerminalWorkflowCommandStatus.RUNNING:
        retry_after = _command_retry_after_seconds(command, now=now)
        if retry_after == 0:
            return "retry_same_command_after_stale"
        return "server_running"
    if status == TerminalWorkflowCommandStatus.COMPLETED:
        return "terminal"
    if status == TerminalWorkflowCommandStatus.ABANDONED:
        return "abandoned"
    if status in {
        TerminalWorkflowCommandStatus.FAILED,
        TerminalWorkflowCommandStatus.REJECTED,
    }:
        return "failed"
    return None


def _command_response(
    session: Session,
    *,
    task: Task,
    command: TerminalWorkflowCommand,
) -> TerminalWorkflowCommandResponse:
    now = real_now_utc()
    return TerminalWorkflowCommandResponse(
        id=command.id,
        task_id=build_task_summary(session, task=task).task_id,
        task_uuid=task.id,
        actor_user_id=command.actor_user_id,
        command_id=command.command_id,
        command_type=command.command_type,
        status=command.status,
        received_at=command.received_at,
        started_at=command.started_at,
        completed_at=command.completed_at,
        result_json=command.result_json,
        error_code=command.error_code,
        error_message=command.error_message,
        server_now=now,
        recovery_hint=_command_recovery_hint(command, now=now),
        retry_after_seconds=_command_retry_after_seconds(command, now=now),
        stale_after=_command_stale_after(command),
    )


def _domain_error_code(exc: Exception) -> str:
    explicit_code = getattr(exc, "error_code", None)
    if isinstance(explicit_code, str) and explicit_code:
        return explicit_code
    if isinstance(exc, DomainConflictError):
        return "conflict"
    if isinstance(exc, (DomainForbiddenError, PermissionError)):
        return "permission_denied"
    if isinstance(exc, DomainBadRequestError):
        return "bad_request"
    if isinstance(exc, DomainNotFoundError):
        return "not_found"
    if isinstance(exc, DomainInvariantError):
        return "invariant"
    return "domain_error"


def _is_transient_db_concurrency_error(exc: DBAPIError) -> bool:
    original = exc.orig
    sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    return sqlstate in _TRANSIENT_DB_CONCURRENCY_SQLSTATES


def _transient_db_retry_delay_seconds(attempt_index: int) -> float:
    return 0.05 * (attempt_index + 1)


def _run_terminal_transition_with_transient_db_retries(
    session: Session,
    operation: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    for attempt_index in range(_TERMINAL_WORKFLOW_TRANSIENT_DB_MAX_ATTEMPTS):
        try:
            return operation()
        except DBAPIError as exc:
            session.rollback()
            if (
                not _is_transient_db_concurrency_error(exc)
                or attempt_index >= _TERMINAL_WORKFLOW_TRANSIENT_DB_MAX_ATTEMPTS - 1
            ):
                raise
            time.sleep(_transient_db_retry_delay_seconds(attempt_index))
    raise DomainInvariantError("Workflow command did not produce a result.")


def _running_command_is_stale(command: TerminalWorkflowCommand) -> bool:
    if TerminalWorkflowCommandStatus(str(command.status)) != TerminalWorkflowCommandStatus.RUNNING:
        return False
    anchor = command.started_at or command.received_at
    if anchor.tzinfo is None:
        anchor = anchor.replace(tzinfo=UTC)
    return anchor <= real_now_utc() - _TERMINAL_WORKFLOW_RUNNING_STALE_AFTER


def _reject_command_response(
    session: Session,
    *,
    task: Task,
    command: TerminalWorkflowCommand,
    error_code: str,
    error_message: str,
) -> TerminalWorkflowCommandResponse:
    command.status = TerminalWorkflowCommandStatus.REJECTED
    command.completed_at = real_now_utc()
    command.result_json = {}
    command.error_code = error_code
    command.error_message = error_message
    session.add(command)
    session.commit()
    session.refresh(command)
    logger.warning(
        "Terminal workflow command rejected: command_record_id=%s task_id=%s "
        "actor_user_id=%s command_id=%s command_type=%s error_code=%s",
        command.id,
        task.id,
        command.actor_user_id,
        command.command_id,
        command.command_type,
        error_code,
    )
    return _command_response(session, task=task, command=command)


def _abandon_command_response(
    session: Session,
    *,
    task: Task,
    command: TerminalWorkflowCommand,
    reason: str | None = None,
) -> TerminalWorkflowCommandResponse:
    command.status = TerminalWorkflowCommandStatus.ABANDONED
    command.completed_at = real_now_utc()
    command.result_json = {}
    command.error_code = "abandoned"
    command.error_message = (
        reason
        or "This saved workflow command was abandoned before retrying with current local work."
    )
    session.add(command)
    session.commit()
    session.refresh(command)
    return _command_response(session, task=task, command=command)


def _enum_value(value: Any) -> str:
    return str(value.value if hasattr(value, "value") else value)


def _command_source_preconditions(artifact: TaskWorkArtifact) -> dict[str, Any]:
    return {
        "task_work_artifact_id": str(artifact.id),
        "task_step": _enum_value(artifact.task_step),
        "draft_version": artifact.draft_version,
        "final_version": artifact.final_version,
    }


def _stored_source_preconditions(command: TerminalWorkflowCommand) -> dict[str, Any] | None:
    material = command.request_material_json or {}
    preconditions = material.get(_SERVER_SOURCE_PRECONDITIONS_KEY)
    return preconditions if isinstance(preconditions, dict) else None


def _persist_source_preconditions(
    *,
    command: TerminalWorkflowCommand,
    artifact: TaskWorkArtifact,
) -> None:
    material = dict(command.request_material_json or {})
    material.setdefault(_SERVER_SOURCE_PRECONDITIONS_KEY, _command_source_preconditions(artifact))
    command.request_material_json = material


def _source_preconditions_match(
    *,
    artifact: TaskWorkArtifact,
    preconditions: dict[str, Any],
) -> bool:
    return (
        preconditions.get("task_work_artifact_id") == str(artifact.id)
        and preconditions.get("task_step") == _enum_value(artifact.task_step)
        and preconditions.get("draft_version") == artifact.draft_version
        and preconditions.get("final_version") == artifact.final_version
    )


def _legacy_stale_replay_source_steps(command_type: str) -> set[str]:
    if command_type == "ANES_A_INITIAL_PLAN_COMPLETE":
        return {TaskStep.MANUAL_CHART_REVIEW.value, TaskStep.INITIAL_PLAN.value}
    if command_type == "ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE":
        return {TaskStep.CHAT_EHR_CHART_REVIEW.value}
    if command_type == "ANES_A_UPDATED_PLAN_COMPLETE":
        return {TaskStep.UPDATED_PLAN.value}
    if command_type == "TASK_PLAN_COMPLETE":
        return {TaskStep.PLAN.value, TaskStep.TASK_STARTED.value}
    if command_type == "TASK_SUBMIT":
        return {TaskStep.UTILITY_QUESTIONNAIRE.value, TaskStep.EFFICIENCY_QUESTIONNAIRE.value}
    return {_enum_value(step) for step in TaskStep}


def _chat_ehr_command_raw_text(payload: TerminalWorkflowCommandRequest) -> str:
    raw_text = payload.form_json.get("raw_text")
    return str(raw_text or "")


def _chat_ehr_command_matches_persisted_case_artifact(
    session: Session,
    *,
    task: Task,
    payload: TerminalWorkflowCommandRequest,
) -> bool:
    artifact = session.exec(
        select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
    ).first()
    if artifact is None:
        return False
    return artifact.chat_ehr_chart_review_raw_text == _chat_ehr_command_raw_text(payload)


def _chat_ehr_already_applied_result(
    session: Session,
    *,
    task: Task,
    artifact: TaskWorkArtifact,
) -> dict[str, Any]:
    selected = _enum_value(artifact.task_step) != TaskStep.SUBMITTED.value
    return _result_payload(
        session,
        task=task,
        subset_selected=selected,
        draft_reset=False,
        revisited=False,
        next_view="updated_plan" if selected else "submitted",
    )


def _stale_admitted_command_already_applied_result(
    session: Session,
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    payload: TerminalWorkflowCommandRequest,
) -> dict[str, Any] | None:
    command_type = str(payload.command_type)
    if command_type != "ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE":
        return None
    current_step = _enum_value(artifact.task_step)
    if current_step == TaskStep.CHAT_EHR_CHART_REVIEW.value:
        return None
    if not _chat_ehr_command_matches_persisted_case_artifact(
        session,
        task=task,
        payload=payload,
    ):
        return None
    return _chat_ehr_already_applied_result(session, task=task, artifact=artifact)


def _legacy_stale_command_can_replay(
    *,
    artifact: TaskWorkArtifact,
    command_type: str,
) -> bool:
    return _enum_value(artifact.task_step) in _legacy_stale_replay_source_steps(command_type)


def _complete_stale_admitted_command_without_mutation(
    session: Session,
    *,
    task: Task,
    command: TerminalWorkflowCommand,
    result_json: dict[str, Any],
) -> TerminalWorkflowCommandResponse:
    command.status = TerminalWorkflowCommandStatus.COMPLETED
    command.completed_at = real_now_utc()
    command.result_json = result_json
    command.error_code = None
    command.error_message = None
    session.add(command)
    session.commit()
    session.refresh(command)
    logger.info(
        "Stale admitted terminal workflow command completed without mutation: "
        "command_record_id=%s task_id=%s actor_user_id=%s command_id=%s command_type=%s",
        command.id,
        task.id,
        command.actor_user_id,
        command.command_id,
        command.command_type,
    )
    return _command_response(session, task=task, command=command)


def _stale_admitted_command_recovery_response(
    session: Session,
    *,
    task: Task,
    command: TerminalWorkflowCommand,
) -> TerminalWorkflowCommandResponse | None:
    if command.lease_validated_at is None:
        return None
    try:
        payload = _payload_from_command(command)
        artifact = _terminal_command_artifact(session, task=task, payload=payload)
    except (DomainError, ValueError) as exc:
        return _reject_command_response(
            session,
            task=task,
            command=command,
            error_code=_domain_error_code(exc),
            error_message=str(exc),
        )

    already_applied_result = _stale_admitted_command_already_applied_result(
        session,
        task=task,
        artifact=artifact,
        payload=payload,
    )
    if already_applied_result is not None:
        return _complete_stale_admitted_command_without_mutation(
            session,
            task=task,
            command=command,
            result_json=already_applied_result,
        )

    preconditions = _stored_source_preconditions(command)
    if preconditions is not None:
        if _source_preconditions_match(artifact=artifact, preconditions=preconditions):
            return None
        return _reject_command_response(
            session,
            task=task,
            command=command,
            error_code="stale_state_conflict",
            error_message=(
                "This stale workflow command no longer matches the current workflow state."
            ),
        )

    if _legacy_stale_command_can_replay(
        artifact=artifact,
        command_type=str(payload.command_type),
    ):
        return None
    return _reject_command_response(
        session,
        task=task,
        command=command,
        error_code="stale_state_conflict",
        error_message="This stale workflow command no longer matches the current workflow state.",
    )


def _prevalidate_new_command_reference(
    session: Session,
    *,
    task: Task,
    payload: TerminalWorkflowCommandRequest,
) -> tuple[str, str] | None:
    artifact = session.get(TaskWorkArtifact, payload.expected_task_work_artifact_id)
    if artifact is None or artifact.task_id != task.id:
        return ("not_found", "Task work artifact not found.")
    return None


def _admit_terminal_command_execution(
    session: Session,
    *,
    task: Task,
    actor: User,
    command: TerminalWorkflowCommand,
    payload: TerminalWorkflowCommandRequest,
) -> tuple[str, str] | None:
    if command.lease_validated_at is not None:
        return None
    reference_error = _prevalidate_new_command_reference(
        session,
        task=task,
        payload=payload,
    )
    if reference_error is not None:
        return reference_error
    if payload.lease_identity.task_work_artifact_id != payload.expected_task_work_artifact_id:
        return ("conflict", "Workflow command artifact does not match the active edit lease.")
    work = require_lease_validated_task_work_context(
        session,
        task=task,
        actor=actor,
        identity=payload.lease_identity,
        permission_message="Only the assignee may run this workflow command.",
        locked_message="Completed tasks may not be edited.",
    )
    if work.artifact.id != payload.expected_task_work_artifact_id:
        return ("conflict", "Workflow command artifact does not match the active edit lease.")
    _persist_source_preconditions(command=command, artifact=work.artifact)
    command.lease_validated_at = real_now_utc()
    session.add(command)
    return None


def _claim_terminal_command_execution(
    session: Session,
    *,
    command: TerminalWorkflowCommand,
) -> int:
    command.status = TerminalWorkflowCommandStatus.RUNNING
    command.execution_generation = (command.execution_generation or 0) + 1
    command.started_at = real_now_utc()
    command.completed_at = None
    command.error_code = None
    command.error_message = None
    session.add(command)
    session.commit()
    session.refresh(command)
    return command.execution_generation


def _load_terminal_command_for_update(
    session: Session,
    *,
    command_id: UUID,
) -> TerminalWorkflowCommand | None:
    return session.exec(
        select(TerminalWorkflowCommand)
        .where(TerminalWorkflowCommand.id == command_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()


def _current_command_response(
    session: Session,
    *,
    task_id: UUID,
    command_id: UUID,
) -> TerminalWorkflowCommandResponse:
    session.expire_all()
    task = session.get(Task, task_id)
    command = session.get(TerminalWorkflowCommand, command_id)
    if task is None:
        raise DomainNotFoundError("Task not found.")
    if command is None:
        raise DomainNotFoundError("Workflow command not found.")
    return _command_response(session, task=task, command=command)


def _finish_terminal_command_if_current(
    session: Session,
    *,
    task_id: UUID,
    command_id: UUID,
    execution_generation: int,
    status: TerminalWorkflowCommandStatus,
    result_json: dict[str, Any] | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> TerminalWorkflowCommandResponse:
    command = _load_terminal_command_for_update(session, command_id=command_id)
    if command is None:
        raise DomainNotFoundError("Workflow command not found.")
    if (
        TerminalWorkflowCommandStatus(str(command.status)) != TerminalWorkflowCommandStatus.RUNNING
        or command.execution_generation != execution_generation
    ):
        session.rollback()
        return _current_command_response(session, task_id=task_id, command_id=command_id)
    command.status = status
    command.completed_at = real_now_utc()
    command.result_json = result_json or {}
    command.error_code = error_code
    command.error_message = error_message
    session.add(command)
    session.commit()
    session.refresh(command)
    task = session.get(Task, task_id)
    if task is None:
        raise DomainNotFoundError("Task not found.")
    return _command_response(session, task=task, command=command)


def _expected_task_work_artifact_fk(
    session: Session,
    *,
    payload: TerminalWorkflowCommandRequest,
    task: Task,
) -> UUID | None:
    artifact = session.get(TaskWorkArtifact, payload.expected_task_work_artifact_id)
    if artifact is None or artifact.task_id != task.id:
        return None
    return artifact.id


def get_terminal_workflow_command_status(
    session: Session,
    *,
    task: Task,
    actor: User,
    command_id: str,
) -> TerminalWorkflowCommandResponse | None:
    command = session.exec(
        select(TerminalWorkflowCommand).where(
            TerminalWorkflowCommand.task_id == task.id,
            TerminalWorkflowCommand.actor_user_id == actor.id,
            TerminalWorkflowCommand.command_id == command_id,
        )
    ).first()
    if command is None:
        return None
    return _command_response(session, task=task, command=command)


def abandon_terminal_workflow_command(
    session: Session,
    *,
    task: Task,
    actor: User,
    command_id: str,
    payload: TerminalWorkflowCommandAbandonRequest,
) -> TerminalWorkflowCommandResponse:
    command_payload = payload.command
    if command_payload.command_id != command_id:
        raise DomainBadRequestError("Workflow command id does not match abandon request.")

    request_material = _request_material(command_payload)
    fingerprint = _request_fingerprint_for_material(request_material)
    abandon_message = (
        payload.abandon_reason
        or "This saved workflow command was abandoned before retrying with current local work."
    )
    command = session.exec(
        select(TerminalWorkflowCommand)
        .where(
            TerminalWorkflowCommand.task_id == task.id,
            TerminalWorkflowCommand.actor_user_id == actor.id,
            TerminalWorkflowCommand.command_id == command_id,
        )
        .with_for_update()
    ).first()
    if command is not None:
        if not _request_materials_equivalent(
            _request_material_from_command(command),
            request_material,
        ):
            raise DomainConflictError(
                "This workflow command id was already used with different data."
            )
        status = TerminalWorkflowCommandStatus(str(command.status))
        if status == TerminalWorkflowCommandStatus.ABANDONED:
            return _command_response(session, task=task, command=command)
        if status in {
            TerminalWorkflowCommandStatus.RECEIVED,
            TerminalWorkflowCommandStatus.RUNNING,
            TerminalWorkflowCommandStatus.COMPLETED,
        }:
            return _command_response(session, task=task, command=command)
        if status == TerminalWorkflowCommandStatus.REJECTED and command.error_code == "not_found":
            return _abandon_command_response(
                session,
                task=task,
                command=command,
                reason=abandon_message,
            )
        return _command_response(session, task=task, command=command)

    command = TerminalWorkflowCommand(
        task_id=task.id,
        actor_user_id=actor.id,
        command_id=command_payload.command_id,
        command_type=command_payload.command_type,
        material_schema_version=_TERMINAL_COMMAND_MATERIAL_SCHEMA_VERSION,
        request_material_json=request_material,
        request_fingerprint=fingerprint,
        status=TerminalWorkflowCommandStatus.ABANDONED,
        lease_identity_json=command_payload.lease_identity.model_dump(mode="json"),
        expected_task_work_artifact_id=_expected_task_work_artifact_fk(
            session,
            payload=command_payload,
            task=task,
        ),
        expected_final_version=command_payload.expected_final_version,
        expected_draft_version=command_payload.expected_draft_version,
        form_json=command_payload.form_json,
        questionnaire_json=command_payload.questionnaire_json,
        plan_text=command_payload.plan_text,
        timer_events_json=[event.model_dump(mode="json") for event in command_payload.timer_events],
        timer_snapshot_json=(
            command_payload.timer_snapshot.model_dump(mode="json")
            if command_payload.timer_snapshot
            else None
        ),
        result_json={},
        error_code="abandoned",
        error_message=abandon_message,
        received_at=real_now_utc(),
        completed_at=real_now_utc(),
    )
    session.add(command)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        existing = session.exec(
            select(TerminalWorkflowCommand)
            .where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.actor_user_id == actor.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
            .with_for_update()
        ).first()
        if existing is None:
            raise
        if not _request_materials_equivalent(
            _request_material_from_command(existing),
            request_material,
        ):
            raise DomainConflictError(
                "This workflow command id was already used with different data."
            ) from exc
        status = TerminalWorkflowCommandStatus(str(existing.status))
        if status == TerminalWorkflowCommandStatus.ABANDONED:
            return _command_response(session, task=task, command=existing)
        if status == TerminalWorkflowCommandStatus.REJECTED and existing.error_code == "not_found":
            return _abandon_command_response(
                session,
                task=task,
                command=existing,
                reason=abandon_message,
            )
        return _command_response(session, task=task, command=existing)
    session.refresh(command)
    return _command_response(session, task=task, command=command)


def execute_terminal_workflow_command(
    session: Session,
    *,
    settings: Settings,
    task: Task,
    actor: User,
    payload: TerminalWorkflowCommandRequest,
) -> TerminalWorkflowCommandResponse:
    request_material = _request_material(payload)
    fingerprint = _request_fingerprint_for_material(request_material)
    command = session.exec(
        select(TerminalWorkflowCommand)
        .where(
            TerminalWorkflowCommand.task_id == task.id,
            TerminalWorkflowCommand.actor_user_id == actor.id,
            TerminalWorkflowCommand.command_id == payload.command_id,
        )
        .with_for_update()
    ).first()
    if command is not None:
        if not _request_materials_equivalent(
            _request_material_from_command(command),
            request_material,
        ):
            return TerminalWorkflowCommandResponse(
                id=command.id,
                task_id=build_task_summary(session, task=task).task_id,
                task_uuid=task.id,
                actor_user_id=actor.id,
                command_id=payload.command_id,
                command_type=payload.command_type,
                status=TerminalWorkflowCommandStatus.REJECTED,
                received_at=command.received_at,
                started_at=command.started_at,
                completed_at=real_now_utc(),
                result_json=command.result_json,
                error_code="idempotency_payload_mismatch",
                error_message="This workflow command id was already used with different data.",
            )
        if (
            TerminalWorkflowCommandStatus(str(command.status))
            != TerminalWorkflowCommandStatus.RECEIVED
        ):
            if not _running_command_is_stale(command):
                return _command_response(session, task=task, command=command)
            recovery_response = _stale_admitted_command_recovery_response(
                session,
                task=task,
                command=command,
            )
            if recovery_response is not None:
                return recovery_response
            command.status = TerminalWorkflowCommandStatus.RECEIVED
            command.started_at = None
            command.completed_at = None
            command.error_code = None
            command.error_message = None
            session.add(command)
    else:
        command = TerminalWorkflowCommand(
            task_id=task.id,
            actor_user_id=actor.id,
            command_id=payload.command_id,
            command_type=payload.command_type,
            material_schema_version=_TERMINAL_COMMAND_MATERIAL_SCHEMA_VERSION,
            request_material_json=request_material,
            request_fingerprint=fingerprint,
            status=TerminalWorkflowCommandStatus.RECEIVED,
            lease_identity_json=payload.lease_identity.model_dump(mode="json"),
            expected_task_work_artifact_id=_expected_task_work_artifact_fk(
                session,
                payload=payload,
                task=task,
            ),
            expected_final_version=payload.expected_final_version,
            expected_draft_version=payload.expected_draft_version,
            form_json=payload.form_json,
            questionnaire_json=payload.questionnaire_json,
            plan_text=payload.plan_text,
            timer_events_json=[event.model_dump(mode="json") for event in payload.timer_events],
            timer_snapshot_json=(
                payload.timer_snapshot.model_dump(mode="json") if payload.timer_snapshot else None
            ),
            received_at=real_now_utc(),
        )
        session.add(command)
        try:
            session.flush()
        except IntegrityError:
            session.rollback()
            existing = session.exec(
                select(TerminalWorkflowCommand)
                .where(
                    TerminalWorkflowCommand.task_id == task.id,
                    TerminalWorkflowCommand.actor_user_id == actor.id,
                    TerminalWorkflowCommand.command_id == payload.command_id,
                )
                .with_for_update()
            ).first()
            if existing is None:
                raise
            if not _request_materials_equivalent(
                _request_material_from_command(existing),
                request_material,
            ):
                return TerminalWorkflowCommandResponse(
                    id=existing.id,
                    task_id=build_task_summary(session, task=task).task_id,
                    task_uuid=task.id,
                    actor_user_id=actor.id,
                    command_id=payload.command_id,
                    command_type=payload.command_type,
                    status=TerminalWorkflowCommandStatus.REJECTED,
                    received_at=existing.received_at,
                    started_at=existing.started_at,
                    completed_at=real_now_utc(),
                    result_json=existing.result_json,
                    error_code="idempotency_payload_mismatch",
                    error_message="This workflow command id was already used with different data.",
                )
            if (
                TerminalWorkflowCommandStatus(str(existing.status))
                != TerminalWorkflowCommandStatus.RECEIVED
            ):
                if not _running_command_is_stale(existing):
                    return _command_response(session, task=task, command=existing)
                recovery_response = _stale_admitted_command_recovery_response(
                    session,
                    task=task,
                    command=existing,
                )
                if recovery_response is not None:
                    return recovery_response
                existing.status = TerminalWorkflowCommandStatus.RECEIVED
                existing.started_at = None
                existing.completed_at = None
                existing.error_code = None
                existing.error_message = None
                session.add(existing)
            command = existing

    execution_payload = _payload_from_command(command)
    try:
        admission_error = _admit_terminal_command_execution(
            session,
            task=task,
            actor=actor,
            command=command,
            payload=execution_payload,
        )
    except (DomainError, PermissionError, ValueError) as exc:
        admission_error = (_domain_error_code(exc), str(exc))
    if admission_error is not None:
        error_code, error_message = admission_error
        return _reject_command_response(
            session,
            task=task,
            command=command,
            error_code=error_code,
            error_message=error_message,
        )
    execution_generation = _claim_terminal_command_execution(session, command=command)
    command_id = command.id

    task_id = task.id
    actor_id = actor.id
    try:

        def _operation() -> dict[str, Any]:
            current_task = session.get(Task, task_id)
            current_actor = session.get(User, actor_id)
            if current_task is None:
                raise DomainNotFoundError("Task not found.")
            if current_actor is None:
                raise DomainNotFoundError("Workflow command actor not found.")
            return _execute_terminal_workflow_transition(
                session,
                settings=settings,
                task=current_task,
                actor=current_actor,
                payload=execution_payload,
                server_received_at=command.received_at,
                lease_validation_mode="admitted",
            )

        result_json = _run_terminal_transition_with_transient_db_retries(session, _operation)
    except (DomainError, PermissionError, ValueError) as exc:
        session.rollback()
        return _finish_terminal_command_if_current(
            session,
            task_id=task_id,
            command_id=command_id,
            execution_generation=execution_generation,
            status=TerminalWorkflowCommandStatus.REJECTED,
            error_code=_domain_error_code(exc),
            error_message=str(exc),
        )
    except Exception as exc:  # pragma: no cover - defensive command audit path.
        session.rollback()
        return _finish_terminal_command_if_current(
            session,
            task_id=task_id,
            command_id=command_id,
            execution_generation=execution_generation,
            status=TerminalWorkflowCommandStatus.FAILED,
            error_code="internal_error",
            error_message=str(exc) or "Terminal workflow command failed.",
        )

    return _finish_terminal_command_if_current(
        session,
        task_id=task_id,
        command_id=command_id,
        execution_generation=execution_generation,
        status=TerminalWorkflowCommandStatus.COMPLETED,
        result_json=result_json,
    )


def _execute_terminal_workflow_transition(
    session: Session,
    *,
    settings: Settings,
    task: Task,
    actor: User,
    payload: TerminalWorkflowCommandRequest,
    server_received_at,
    lease_validation_mode: LeaseValidationMode = "live",
) -> dict[str, Any]:
    if payload.lease_identity.task_work_artifact_id != payload.expected_task_work_artifact_id:
        raise DomainConflictError("Workflow command artifact does not match the active edit lease.")
    command_type = payload.command_type
    artifact = _terminal_command_artifact(session, task=task, payload=payload)
    policy = _terminal_command_commit_policy(command_type)
    _record_terminal_timer_events(
        session,
        task=task,
        actor=actor,
        payload=payload,
        artifact=artifact,
        server_received_at=server_received_at,
        lease_validation_mode=lease_validation_mode,
    )
    if command_type == "ANES_A_INITIAL_PLAN_COMPLETE":
        complete_initial_plan(
            session,
            task=task,
            actor=actor,
            plan_text=payload.plan_text,
            lease_identity=payload.lease_identity,
            expected_draft_version=None,
            expected_base_final_version=payload.expected_final_version,
            form_json=payload.form_json,
            timer_snapshot=payload.timer_snapshot,
            require_request_manual_chart_review=policy.require_request_manual_chart_review,
            lease_validation_mode=lease_validation_mode,
        )
        _require_terminal_timing_postcondition(
            session,
            task=task,
            actor=actor,
            artifact=artifact,
            payload=payload,
        )
        return _result_payload(session, task=task, next_view="chat_ehr_chart_review")
    if command_type == "ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE":
        selected, draft_reset = complete_chat_ehr_chart_review(
            session,
            settings=settings,
            task=task,
            actor=actor,
            form_payload=payload.form_json,
            lease_identity=payload.lease_identity,
            expected_draft_version=None,
            expected_base_final_version=payload.expected_final_version,
            timer_snapshot=payload.timer_snapshot,
            lease_validation_mode=lease_validation_mode,
        )
        result = _result_payload(
            session,
            task=task,
            subset_selected=selected,
            draft_reset=draft_reset,
            revisited=draft_reset,
            next_view="updated_plan" if selected else "submitted",
        )
        if not selected:
            from study_app.services.study_goals import reconcile_study_goal_milestones

            reconcile_study_goal_milestones(
                session,
                settings=settings,
                source="task_completed:A_non_subset",
                actor_user_id=actor.id,
            )
        return result
    if command_type == "ANES_A_UPDATED_PLAN_COMPLETE":
        complete_updated_plan(
            session,
            task=task,
            actor=actor,
            plan_text=payload.plan_text,
            lease_identity=payload.lease_identity,
            expected_draft_version=None,
            expected_base_final_version=payload.expected_final_version,
            timer_snapshot=payload.timer_snapshot,
            lease_validation_mode=lease_validation_mode,
        )
        _require_terminal_timing_postcondition(
            session,
            task=task,
            actor=actor,
            artifact=artifact,
            payload=payload,
        )
        return _result_payload(session, task=task, next_view="utility_questionnaire")
    if command_type == "TASK_PLAN_COMPLETE":
        complete_task_plan(
            session,
            task=task,
            actor=actor,
            plan_text=payload.plan_text,
            lease_identity=payload.lease_identity,
            expected_draft_version=None,
            expected_base_final_version=payload.expected_final_version,
            timer_snapshot=payload.timer_snapshot,
            allow_implicit_start=_terminal_timing_degradation_requested(payload),
            lease_validation_mode=lease_validation_mode,
        )
        _require_terminal_timing_postcondition(
            session,
            task=task,
            actor=actor,
            artifact=artifact,
            payload=payload,
        )
        return _result_payload(session, task=task, next_view="questionnaire")
    if command_type == "TASK_SUBMIT":
        if is_rater_correction_artifact(artifact):
            submit_rater_correction_from_terminal_command(
                session,
                task=task,
                actor=actor,
                lease_identity=payload.lease_identity,
                expected_base_final_version=payload.expected_final_version,
                plan_text=payload.plan_text,
                form_json=payload.form_json,
                questionnaire_json=payload.questionnaire_json,
                self_reported_inactive_seconds=payload.self_reported_inactive_seconds,
                timer_snapshot=payload.timer_snapshot,
                lease_validation_mode=lease_validation_mode,
            )
            return _result_payload(session, task=task, next_view="submitted")
        submit_task_from_terminal_command(
            session,
            task=task,
            actor=actor,
            lease_identity=payload.lease_identity,
            expected_base_final_version=payload.expected_final_version,
            plan_text=payload.plan_text,
            form_json=payload.form_json,
            questionnaire_json=payload.questionnaire_json,
            self_reported_inactive_seconds=payload.self_reported_inactive_seconds,
            timer_snapshot=payload.timer_snapshot,
            lease_validation_mode=lease_validation_mode,
        )
        _require_terminal_timing_postcondition(
            session,
            task=task,
            actor=actor,
            artifact=artifact,
            payload=payload,
        )
        result = _result_payload(session, task=task, next_view="submitted")
        from study_app.services.study_goals import reconcile_study_goal_milestones

        reconcile_study_goal_milestones(
            session,
            settings=settings,
            source=f"task_completed:{StudyRole(str(task.role)).value}",
            actor_user_id=actor.id,
        )
        return result
    if command_type.endswith("_REVIEWER_ELIGIBILITY_DECISION"):
        _require_secondary_role_command_match(task=task, command_type=command_type)
        response = record_reviewer_eligibility(
            session,
            task=task,
            actor=actor,
            decision=_required_decision(payload, command_type=command_type),
            reason=payload.reason,
            lease_identity=payload.lease_identity,
            timer_snapshot=payload.timer_snapshot,
            lease_validation_mode=lease_validation_mode,
        )
        return _terminal_action_result_payload(
            session,
            task=task,
            **response.model_dump(mode="json"),
        )
    if command_type.endswith("_ASSIGNMENT_CONCERN_RESPONSE"):
        _require_secondary_role_command_match(task=task, command_type=command_type)
        response = resolve_task_assignment_concern(
            session,
            task=task,
            actor=actor,
            decision=_required_decision(payload, command_type=command_type),
            reason=payload.reason,
            lease_identity=payload.lease_identity,
            timer_snapshot=payload.timer_snapshot,
            lease_validation_mode=lease_validation_mode,
        )
        return _terminal_action_result_payload(
            session,
            task=task,
            **response.model_dump(mode="json"),
        )
    raise DomainConflictError(f"Unsupported workflow command type: {command_type}.")


def _required_decision(
    payload: TerminalWorkflowCommandRequest,
    *,
    command_type: str,
) -> str:
    if payload.decision is None:
        raise DomainBadRequestError(f"{command_type} requires a decision.")
    return str(payload.decision)


def _require_secondary_role_command_match(
    *,
    task: Task,
    command_type: str,
) -> None:
    role = StudyRole(str(task.role))
    expected_prefix = f"ANES_{role.value}_"
    if role == StudyRole.A or not command_type.startswith(expected_prefix):
        raise DomainConflictError("Workflow command type does not match the task role.")


def _terminal_command_artifact(
    session: Session,
    *,
    task: Task,
    payload: TerminalWorkflowCommandRequest,
) -> TaskWorkArtifact:
    artifact = session.get(TaskWorkArtifact, payload.expected_task_work_artifact_id)
    if artifact is None or artifact.task_id != task.id:
        raise DomainNotFoundError("Task work artifact not found.")
    return artifact


def _require_terminal_timing_postcondition(
    session: Session,
    *,
    task: Task,
    actor: User,
    artifact: TaskWorkArtifact,
    payload: TerminalWorkflowCommandRequest,
) -> None:
    command_type = str(payload.command_type)
    status = task_work_artifact_timing_evidence_status(
        session,
        task=task,
        actor=actor,
        artifact=artifact,
        command_type=command_type,
    )
    degradation_requested = _terminal_timing_degradation_requested(payload)
    degradation_allowed = _terminal_timing_degradation_allowed(
        task=task,
        command_type=command_type,
    )
    if degradation_requested and degradation_allowed:
        _record_task_timing_evidence_issue(
            session,
            task=task,
            actor=actor,
            artifact=artifact,
            payload=payload,
        )
        return
    if status.ok:
        return
    if (
        status.status == ArtifactTimingEvidenceStatusCode.MISSING
        and degradation_requested
        and degradation_allowed
    ):
        _record_task_timing_evidence_issue(
            session,
            task=task,
            actor=actor,
            artifact=artifact,
            payload=payload,
        )
        return
    raise TimingEvidenceMissingError(
        "Durable timing evidence is required for this workflow command."
    )


def _terminal_timing_degradation_requested(payload: TerminalWorkflowCommandRequest) -> bool:
    return len(_same_scope_malformed_timer_diagnostics(payload)) > 0


def _terminal_timing_degradation_allowed(*, task: Task, command_type: str) -> bool:
    return timing_phase_for_command(task=task, command_type=command_type) is not None


_KNOWN_MALFORMED_TIMER_DIAGNOSTIC_CODES = {
    "missing_timer_events",
    "missing_task_started",
    "missing_plan_completed",
    "timer_event_identity_missing",
    "timer_event_provenance_missing",
    "timer_event_timestamp_invalid",
    "timer_event_artifact_mismatch",
    "timer_event_lifecycle_invalid",
    "timer_event_queue_corrupt",
    "timer_flush_failed",
}
_KNOWN_MALFORMED_TIMER_DIAGNOSTIC_EVENT_TYPES = {
    TaskEventType.TASK_STARTED.value,
    TaskEventType.TASK_RESUMED.value,
    TaskEventType.TASK_PAUSED.value,
    TaskEventType.TASK_HEARTBEAT.value,
    TaskEventType.QUESTIONNAIRE_STARTED.value,
    TaskEventType.PLAN_COMPLETED.value,
}


def _diagnostic_value(diagnostic: Any, key: str) -> Any:
    if isinstance(diagnostic, dict):
        return diagnostic.get(key)
    return getattr(diagnostic, key, None)


def _raw_diagnostic_has_known_code(diagnostic: Any) -> bool:
    return _diagnostic_code(diagnostic) in _KNOWN_MALFORMED_TIMER_DIAGNOSTIC_CODES


def _diagnostic_code(diagnostic: Any) -> str | None:
    code = _diagnostic_value(diagnostic, "code")
    if code is None:
        return None
    text = str(code).strip()
    return text or None


def _diagnostic_event_type(diagnostic: Any) -> str | None:
    event_type = _diagnostic_value(diagnostic, "event_type")
    if event_type is None:
        return None
    text = str(event_type).strip()
    return text if text in _KNOWN_MALFORMED_TIMER_DIAGNOSTIC_EVENT_TYPES else None


def _diagnostic_client_sequence(diagnostic: Any) -> int | None:
    sequence = _diagnostic_value(diagnostic, "client_sequence")
    return sequence if isinstance(sequence, int) and sequence >= 0 else None


def _same_scope_malformed_timer_diagnostics(
    payload: TerminalWorkflowCommandRequest,
) -> list[MalformedTimerDiagnostic]:
    return [
        diagnostic
        for diagnostic in payload.malformed_timer_diagnostics
        if _raw_diagnostic_has_known_code(diagnostic)
    ]


def _timing_degradation_reason_for_diagnostics(
    diagnostics: list[MalformedTimerDiagnostic],
) -> str:
    return _timing_degradation_reason_for_sanitized_diagnostics(
        [_safe_diagnostic_payload(diagnostic) for diagnostic in diagnostics]
    )


def _timing_degradation_reason_for_sanitized_diagnostics(
    diagnostics: list[dict[str, Any]],
) -> str:
    if any(diagnostic.get("code") == "timer_flush_failed" for diagnostic in diagnostics):
        return "timer_flush_failed"
    return "malformed_same_scope_timer_evidence"


def _diagnostic_counts(payload: TerminalWorkflowCommandRequest) -> dict[str, Any]:
    diagnostics = _same_scope_malformed_timer_diagnostics(payload)
    codes = Counter(str(diagnostic.code) for diagnostic in diagnostics)
    event_types = Counter(
        event_type
        for diagnostic in diagnostics
        for event_type in [_diagnostic_event_type(diagnostic)]
        if event_type is not None
    )
    return {
        "total": len(diagnostics),
        "by_code": dict(sorted(codes.items())),
        "by_event_type": dict(sorted(event_types.items())),
    }


def _safe_diagnostic_payload(diagnostic: Any) -> dict[str, Any]:
    payload = {
        "code": _diagnostic_code(diagnostic),
        "event_type": _diagnostic_event_type(diagnostic),
        "client_sequence": _diagnostic_client_sequence(diagnostic),
    }
    return {key: value for key, value in payload.items() if value is not None}


def _record_task_timing_evidence_issue(
    session: Session,
    *,
    task: Task,
    actor: User,
    artifact: TaskWorkArtifact,
    payload: TerminalWorkflowCommandRequest,
) -> TaskTimingEvidenceIssue:
    timing_phase = timing_phase_for_command(task=task, command_type=str(payload.command_type))
    if timing_phase is None:
        raise TimingEvidenceMissingError(
            "Durable timing evidence is required for this workflow command."
        )
    existing = session.exec(
        select(TaskTimingEvidenceIssue).where(
            TaskTimingEvidenceIssue.task_id == task.id,
            TaskTimingEvidenceIssue.actor_user_id == actor.id,
            TaskTimingEvidenceIssue.command_id == payload.command_id,
            TaskTimingEvidenceIssue.timing_phase == timing_phase,
        )
    ).first()
    if existing is not None:
        return existing
    issue = TaskTimingEvidenceIssue(
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        actor_user_id=actor.id,
        command_id=payload.command_id,
        command_type=str(payload.command_type),
        timing_phase=timing_phase,
        reason=_timing_degradation_reason_for_diagnostics(
            _same_scope_malformed_timer_diagnostics(payload)
        ),
        diagnostic_counts_json=_diagnostic_counts(payload),
        diagnostics_json=[
            _safe_diagnostic_payload(diagnostic)
            for diagnostic in _same_scope_malformed_timer_diagnostics(payload)
        ],
    )
    session.add(issue)
    session.flush()
    logger.warning(
        "Degraded task timing evidence recorded: issue_id=%s task_id=%s "
        "task_work_artifact_id=%s actor_user_id=%s command_id=%s command_type=%s "
        "timing_phase=%s reason=%s",
        issue.id,
        task.id,
        artifact.id,
        actor.id,
        payload.command_id,
        payload.command_type,
        issue.timing_phase,
        issue.reason,
    )
    return issue


def _terminal_timer_start_exists(
    session: Session,
    *,
    task: Task,
    actor: User,
    artifact: TaskWorkArtifact,
) -> bool:
    return durable_task_started_exists(
        session,
        task_id=task.id,
        artifact_id=artifact.id,
        actor_user_id=actor.id,
    )


def _ordered_terminal_timer_events(payload: TerminalWorkflowCommandRequest) -> list:
    fallback_time = real_now_utc()
    return sorted(
        payload.timer_events,
        key=lambda event: (
            event.client_sequence if event.client_sequence is not None else 2**31 - 1,
            event.client_occurred_at or event.client_sent_at or fallback_time,
        ),
    )


def _record_terminal_timer_events(
    session: Session,
    *,
    task: Task,
    actor: User,
    payload: TerminalWorkflowCommandRequest,
    artifact: TaskWorkArtifact,
    server_received_at,
    lease_validation_mode: LeaseValidationMode = "live",
) -> list:
    has_started = _terminal_timer_start_exists(
        session,
        task=task,
        actor=actor,
        artifact=artifact,
    )
    if lease_validation_mode == "admitted":
        work = require_admitted_task_work_context(
            session,
            task=task,
            actor=actor,
            identity=payload.lease_identity,
            permission_message="Only the assignee may run this workflow command.",
            locked_message="Completed tasks may not be edited.",
        )
    else:
        work = require_lease_validated_task_work_context(
            session,
            task=task,
            actor=actor,
            identity=payload.lease_identity,
            permission_message="Only the assignee may run this workflow command.",
            locked_message="Completed tasks may not be edited.",
        )
    if work.artifact.id != artifact.id:
        raise DomainConflictError("Workflow command artifact does not match the active edit lease.")
    outcomes = []
    for event in _ordered_terminal_timer_events(payload):
        event_type = TaskEventType(str(event.event_type))
        if event.task_work_artifact_id != artifact.id:
            raise DomainConflictError(
                "Workflow command timer event does not match expected work artifact."
            )
        outcome = ingest_task_timer_event(
            session,
            mode=TimerEventIngestionMode.TERMINAL_BUNDLE,
            task_id=task.id,
            work_item=artifact,
            actor_user_id=actor.id,
            event=event,
            logger=logger,
            log_message="Terminal workflow timer idempotency collision",
            server_received_at=server_received_at,
            has_started=has_started,
        )
        outcomes.append(outcome)
        if outcome.status == TimerEventIngestionStatus.RECORDED and event_type in {
            TaskEventType.TASK_STARTED,
            TaskEventType.TASK_RESUMED,
        }:
            has_started = True
            project_task_timer_engagement(
                session,
                work=work,
                event_type=event_type,
                now=event.client_occurred_at or study_now(session),
                ensure_draft=False,
            )
        elif event_type in {TaskEventType.TASK_STARTED, TaskEventType.TASK_RESUMED}:
            has_started = True
    return outcomes


def _result_payload(session: Session, *, task: Task, **extra: Any) -> dict[str, Any]:
    result = build_task_work_mutation_response(
        session,
        task=task,
        draft=draft_for_task(session, task),
    ).model_dump(mode="json")
    result.update(extra)
    return result


def _terminal_action_result_payload(
    session: Session,
    *,
    task: Task,
    **extra: Any,
) -> dict[str, Any]:
    if task.current_work_artifact_id is None:
        result = {"task": build_task_summary(session, task=task).model_dump(mode="json")}
    else:
        result = build_task_work_mutation_response(
            session,
            task=task,
            draft=draft_for_task(session, task),
        ).model_dump(mode="json")
    result.update(extra)
    return result
