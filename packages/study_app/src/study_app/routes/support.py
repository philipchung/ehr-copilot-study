"""Support and diagnostics routes."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, NamedTuple, get_args
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlmodel import Session

from study_app.auth.deps import get_auth_context
from study_app.auth.policies import can_access_case, has_role
from study_app.auth.session_service import AuthContext
from study_app.config import Settings
from study_app.dependencies import get_app_settings, get_session
from study_app.models import Case, SystemEventType, Task, TaskWorkArtifact, UserRole
from study_app.schemas_support import (
    LocalDiscardDiagnosticRequest,
    LocalDiscardDiagnosticResponse,
    SyncIssueReportRequest,
    SyncIssueReportResponse,
)
from study_app.schemas_workflow import TerminalWorkflowCommandType
from study_app.services.email import EmailDeliveryError, EmailSender
from study_app.services.events import log_system_event
from study_app.services.public_ids import (
    case_identity_fields,
    resolve_case_by_public_id,
    resolve_task_by_public_id,
    task_identity_fields,
)

router = APIRouter(prefix="/support", tags=["support"])

_CONNECTIVITY_QUALITIES = frozenset(
    {"degraded", "offline", "online", "server_unreachable", "unknown"}
)
_PENDING_WORK_STATUSES = frozenset({"blocked", "failed", "idle", "pending", "scan_failed"})
_ISSUE_KINDS = frozenset({"draft", "local_storage", "scan", "timer"})
_ISSUE_SEVERITIES = frozenset({"attention", "support"})
_TERMINAL_JOURNAL_STATUSES = frozenset(
    {"idle", "pending", "unreachable", "not_found", "scan_failed"}
)
_TERMINAL_RECORD_STATUSES = frozenset({"pending", "not_found", "completed", "failed", "abandoned"})
_TERMINAL_PROJECTION_STATUSES = frozenset(
    {
        "received",
        "running",
        "completed",
        "failed",
        "rejected",
        "abandoned",
        "not_found",
        "unreachable",
    }
)
_TERMINAL_COMMAND_TYPES = frozenset(get_args(TerminalWorkflowCommandType))
_TERMINAL_RECOVERY_KINDS = frozenset(
    {
        "retry_saved_command",
        "submit_current_version",
        "legacy_unrecoverable",
        "pending_server_resolution",
        "server_unreachable",
    }
)
_EDIT_LEASE_STATUSES = frozenset(
    {"available", "blocked", "disabled", "failed", "owned", "pending", "stale"}
)
_ISSUE_RESOLUTION_KINDS = frozenset(
    {
        "local_discard_confirmation",
        "refresh_server_wins",
        "retry_after_reauth",
        "support_required",
    }
)
_DISCARDED_WORK_KINDS = frozenset({"draft", "timer", "mixed", "unknown"})


class _DiagnosticIdentity(NamedTuple):
    diagnostic_id: str
    client_diagnostic_id_present: bool
    client_diagnostic_id_accepted: bool


class _ResolvedSupportReferences(NamedTuple):
    task: Task | None
    case: Case | None
    artifact: TaskWorkArtifact | None
    client_case_accepted: bool


def _email_sender(request: Request) -> EmailSender:
    sender = getattr(request.app.state, "email_sender", None)
    if not isinstance(sender, EmailSender):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email sender is not configured.",
        )
    return sender


def _bool_or_none(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int) else None


def _known_string_or_none(value: Any, allowed: frozenset[str]) -> str | None:
    return value if isinstance(value, str) and value in allowed else None


def _allowlisted_connectivity(value: dict[str, Any]) -> dict[str, Any]:
    return {
        "apiReachable": _bool_or_none(value.get("apiReachable")),
        "browserOnline": _bool_or_none(value.get("browserOnline")),
        "consecutiveFailures": _int_or_none(value.get("consecutiveFailures")),
        "lastLatencyMs": _int_or_none(value.get("lastLatencyMs")),
        "lastProbeAt": _int_or_none(value.get("lastProbeAt")),
        "quality": _known_string_or_none(value.get("quality"), _CONNECTIVITY_QUALITIES),
        "recentFailureCount": _int_or_none(value.get("recentFailureCount")),
    }


def _allowlisted_issue(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    return {
        "kind": _known_string_or_none(value.get("kind"), _ISSUE_KINDS),
        "resolutionKind": _known_string_or_none(
            value.get("resolutionKind"),
            _ISSUE_RESOLUTION_KINDS,
        ),
        "severity": _known_string_or_none(value.get("severity"), _ISSUE_SEVERITIES),
    }


def _allowlisted_pending_work(value: dict[str, Any]) -> dict[str, Any]:
    raw_issues = value.get("issues")
    issues = [
        _allowlisted_issue(issue)
        for issue in (raw_issues[:20] if isinstance(raw_issues, list) else [])
    ]
    return {
        "status": _known_string_or_none(value.get("status"), _PENDING_WORK_STATUSES),
        "issueCount": _int_or_none(value.get("issueCount")),
        "issues": [issue for issue in issues if issue is not None],
        "pendingBatchCount": _int_or_none(value.get("pendingBatchCount")),
        "pendingDraftBatchCount": _int_or_none(value.get("pendingDraftBatchCount")),
        "pendingTimerBatchCount": _int_or_none(value.get("pendingTimerBatchCount")),
        "failedBatchCount": _int_or_none(value.get("failedBatchCount")),
        "blockedBatchCount": _int_or_none(value.get("blockedBatchCount")),
        "scanFailed": _bool_or_none(value.get("scanFailed")),
    }


def _allowlisted_timer_queue(value: dict[str, Any]) -> dict[str, Any]:
    return {
        "batchCount": _int_or_none(value.get("batchCount")),
        "eventCount": _int_or_none(value.get("eventCount")),
        "malformedOwnedTimerEventCount": _int_or_none(value.get("malformedOwnedTimerEventCount")),
        "malformedTimerEventCount": _int_or_none(value.get("malformedTimerEventCount")),
        "malformedUnknownOwnerTimerEventCount": _int_or_none(
            value.get("malformedUnknownOwnerTimerEventCount")
        ),
        "pendingRawTimerEventCount": _int_or_none(value.get("pendingRawTimerEventCount")),
        "pendingTimerBatchCount": _int_or_none(value.get("pendingTimerBatchCount")),
        "pendingTimerEventCount": _int_or_none(value.get("pendingTimerEventCount")),
        "scanFailed": _bool_or_none(value.get("scanFailed")),
        "syncMetadataUpdated": _bool_or_none(value.get("syncMetadataUpdated")),
    }


def _allowlisted_terminal_command_journal(value: dict[str, Any]) -> dict[str, Any]:
    selected = value.get("selected")
    selected_command = selected if isinstance(selected, dict) else {}
    return {
        "status": _known_string_or_none(value.get("status"), _TERMINAL_JOURNAL_STATUSES),
        "activeRecordCount": _int_or_none(value.get("activeRecordCount")),
        "notFoundCount": _int_or_none(value.get("notFoundCount")),
        "pendingCount": _int_or_none(value.get("pendingCount")),
        "unreachableCount": _int_or_none(value.get("unreachableCount")),
        "scanFailed": _bool_or_none(value.get("scanFailed")),
        "selected": {
            "commandType": _known_string_or_none(
                selected_command.get("commandType"),
                _TERMINAL_COMMAND_TYPES,
            ),
            "status": _known_string_or_none(
                selected_command.get("status"),
                _TERMINAL_RECORD_STATUSES,
            ),
            "projectionStatus": _known_string_or_none(
                selected_command.get("projectionStatus"),
                _TERMINAL_PROJECTION_STATUSES,
            ),
            "recoveryKind": _known_string_or_none(
                selected_command.get("recoveryKind"),
                _TERMINAL_RECOVERY_KINDS,
            ),
            "commandIdPresent": _bool_or_none(selected_command.get("commandIdPresent")),
        },
    }


def _allowlisted_edit_lease(value: dict[str, Any]) -> dict[str, Any]:
    return {
        "localStatus": _known_string_or_none(value.get("localStatus"), _EDIT_LEASE_STATUSES),
        "serverStatus": _known_string_or_none(value.get("serverStatus"), _EDIT_LEASE_STATUSES),
        "canEdit": _bool_or_none(value.get("canEdit")),
        "canTakeOver": _bool_or_none(value.get("canTakeOver")),
        "leaseGenerationPresent": _bool_or_none(value.get("leaseGenerationPresent")),
        "taskWorkArtifactIdPresent": _bool_or_none(value.get("taskWorkArtifactIdPresent")),
    }


def _allowlisted_browser(value: dict[str, Any]) -> dict[str, Any]:
    return {
        "online": _bool_or_none(value.get("online")),
        "userAgentPresent": _bool_or_none(value.get("userAgentPresent"))
        if "userAgentPresent" in value
        else isinstance(value.get("userAgent"), str) and bool(value.get("userAgent")),
    }


def _allowlisted_discarded_work(value: dict[str, Any]) -> dict[str, Any]:
    raw_issues = value.get("issues")
    issues = [
        _allowlisted_issue(issue)
        for issue in (raw_issues[:20] if isinstance(raw_issues, list) else [])
    ]
    return {
        "kind": _known_string_or_none(value.get("kind"), _DISCARDED_WORK_KINDS),
        "issueCount": _int_or_none(value.get("issueCount")),
        "draftIssueCount": _int_or_none(value.get("draftIssueCount")),
        "timerIssueCount": _int_or_none(value.get("timerIssueCount")),
        "scanIssueCount": _int_or_none(value.get("scanIssueCount")),
        "pendingBatchCount": _int_or_none(value.get("pendingBatchCount")),
        "pendingDraftBatchCount": _int_or_none(value.get("pendingDraftBatchCount")),
        "pendingTimerBatchCount": _int_or_none(value.get("pendingTimerBatchCount")),
        "failedBatchCount": _int_or_none(value.get("failedBatchCount")),
        "blockedBatchCount": _int_or_none(value.get("blockedBatchCount")),
        "issues": [issue for issue in issues if issue is not None],
    }


def _diagnostic_identity(raw_diagnostic_id: str | None) -> _DiagnosticIdentity:
    if raw_diagnostic_id is not None:
        stripped = raw_diagnostic_id.strip()
        try:
            return _DiagnosticIdentity(
                diagnostic_id=f"diag-{UUID(stripped).hex}",
                client_diagnostic_id_present=True,
                client_diagnostic_id_accepted=True,
            )
        except ValueError:
            pass
    return _DiagnosticIdentity(
        diagnostic_id=f"diag-{uuid4().hex}",
        client_diagnostic_id_present=raw_diagnostic_id is not None,
        client_diagnostic_id_accepted=False,
    )


def _accessible_task(
    session: Session,
    *,
    public_task_id: str | None,
    context: AuthContext,
) -> Task | None:
    if not public_task_id:
        return None
    task = resolve_task_by_public_id(session, public_task_id)
    if task is None:
        return None
    if has_role(context, UserRole.ADMIN) or task.assignee_user_id == context.user.id:
        return task
    return None


def _accessible_case(
    session: Session,
    *,
    public_case_id: str | None,
    context: AuthContext,
) -> Case | None:
    if not public_case_id:
        return None
    case = resolve_case_by_public_id(session, public_case_id)
    if case is None:
        return None
    if can_access_case(session, case_id=case.id, context=context):
        return case
    return None


def _resolved_support_references(
    session: Session,
    *,
    payload: SyncIssueReportRequest | LocalDiscardDiagnosticRequest,
    context: AuthContext,
) -> _ResolvedSupportReferences:
    task = _accessible_task(session, public_task_id=payload.task_id, context=context)
    task_case = session.get(Case, task.case_id) if task is not None else None
    client_case = _accessible_case(session, public_case_id=payload.case_id, context=context)
    case = task_case or client_case
    artifact = (
        session.get(TaskWorkArtifact, payload.task_work_artifact_id)
        if payload.task_work_artifact_id is not None
        else None
    )
    if artifact is not None and (task is None or artifact.task_id != task.id):
        artifact = None
    return _ResolvedSupportReferences(
        task=task,
        case=case,
        artifact=artifact,
        client_case_accepted=(
            client_case is not None and case is not None and client_case.id == case.id
        ),
    )


def _client_identifier_flags(
    *,
    payload: SyncIssueReportRequest | LocalDiscardDiagnosticRequest,
    diagnostic: _DiagnosticIdentity,
    refs: _ResolvedSupportReferences,
) -> dict[str, bool]:
    return {
        "client_diagnostic_id_present": diagnostic.client_diagnostic_id_present,
        "client_diagnostic_id_accepted": diagnostic.client_diagnostic_id_accepted,
        "client_case_id_present": payload.case_id is not None,
        "client_case_id_accepted": refs.client_case_accepted,
        "client_task_id_present": payload.task_id is not None,
        "client_task_id_accepted": refs.task is not None,
        "task_work_artifact_id_present": payload.task_work_artifact_id is not None,
        "task_work_artifact_id_accepted": refs.artifact is not None,
    }


def _trusted_context(
    session: Session,
    *,
    payload: SyncIssueReportRequest,
    context: AuthContext,
    settings: Settings,
    diagnostic: _DiagnosticIdentity,
) -> dict[str, Any]:
    refs = _resolved_support_references(session, payload=payload, context=context)
    task = refs.task
    case = refs.case
    artifact = refs.artifact
    task_identity = task_identity_fields(session, case=case, task=task) if task and case else None
    case_identity = case_identity_fields(session, case=case) if case else None
    return {
        "environment": settings.environment,
        "code_revision": settings.code_revision,
        "reported_at": datetime.now(UTC).isoformat(),
        "user": {
            "id": str(context.user.id),
            "username": context.user.username,
            "display_name": context.user.display_name,
            "email": context.user.email,
        },
        "task": {
            "id": task_identity["task_id"] if task_identity else None,
            "uuid": str(task.id) if task else None,
            "role": str(task.role) if task else None,
            "status": str(task.status) if task else None,
        },
        "case": {
            "id": case_identity["case_id"] if case_identity else None,
            "uuid": str(case.id) if case else None,
        },
        "artifact": {
            "id": str(artifact.id) if artifact else None,
            "status": str(artifact.status) if artifact else None,
            "step": str(artifact.task_step) if artifact else None,
            "owner_user_id": str(artifact.owner_user_id) if artifact else None,
        },
        "client_identifiers": _client_identifier_flags(
            payload=payload,
            diagnostic=diagnostic,
            refs=refs,
        ),
    }


def _email_body(
    *,
    payload: SyncIssueReportRequest,
    trusted_context: dict[str, Any],
    diagnostic: _DiagnosticIdentity,
) -> str:
    client_diagnostics = {
        "diagnostic_id": diagnostic.diagnostic_id,
        **trusted_context["client_identifiers"],
        "sync_status_present": bool(payload.sync_status),
        "message_present": bool(payload.message),
        "connectivity": _allowlisted_connectivity(payload.connectivity),
        "pending_work": _allowlisted_pending_work(payload.pending_work),
        "timer_queue": _allowlisted_timer_queue(payload.timer_queue),
        "terminal_command_journal": _allowlisted_terminal_command_journal(
            payload.terminal_command_journal
        ),
        "edit_lease": _allowlisted_edit_lease(payload.edit_lease),
        "browser": _allowlisted_browser(payload.browser),
    }
    return (
        "ChatEHR Preop sync issue report\n\n"
        "Trusted context:\n"
        f"{json.dumps(trusted_context, indent=2, sort_keys=True)}\n\n"
        "Client diagnostics, PHI-filtered:\n"
        f"{json.dumps(client_diagnostics, indent=2, sort_keys=True)}\n\n"
        "Screenshots, patient names, MRNs, procedure details, and chart/form payloads "
        "are intentionally omitted."
    )


@router.post("/sync-issue", response_model=SyncIssueReportResponse)
def report_sync_issue(
    payload: SyncIssueReportRequest,
    request: Request,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> SyncIssueReportResponse:
    recipients = tuple(settings.support_alert_emails)
    if not recipients:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Support alert email recipients are not configured.",
        )
    diagnostic = _diagnostic_identity(payload.diagnostic_id)
    trusted_context = _trusted_context(
        session,
        payload=payload,
        context=auth_context,
        settings=settings,
        diagnostic=diagnostic,
    )
    raw_task_uuid = trusted_context["task"].get("uuid")
    raw_case_uuid = trusted_context["case"].get("uuid")
    task_uuid = UUID(raw_task_uuid) if isinstance(raw_task_uuid, str) else None
    case_uuid = UUID(raw_case_uuid) if isinstance(raw_case_uuid, str) else None
    log_system_event(
        session,
        event_type=SystemEventType.SYNC_ISSUE_REPORTED,
        actor_user_id=auth_context.user.id,
        case_id=case_uuid,
        task_id=task_uuid,
        payload={
            "diagnostic_id": diagnostic.diagnostic_id,
            **trusted_context["client_identifiers"],
            "sync_status_present": bool(payload.sync_status),
            "message_present": bool(payload.message),
        },
    )
    session.commit()
    subject_task_id = trusted_context["task"].get("id") or diagnostic.diagnostic_id
    subject = f"ChatEHR Preop sync issue: task {subject_task_id}"
    text_body = _email_body(
        payload=payload,
        trusted_context=trusted_context,
        diagnostic=diagnostic,
    )
    try:
        for recipient in recipients:
            _email_sender(request).send_message(
                kind="sync_issue_report",
                to_email=recipient,
                subject=subject,
                text_body=text_body,
            )
    except EmailDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Support report email could not be sent right now.",
        ) from exc
    return SyncIssueReportResponse(diagnostic_id=diagnostic.diagnostic_id)


@router.post("/local-discard-diagnostic", response_model=LocalDiscardDiagnosticResponse)
def report_local_discard_diagnostic(
    payload: LocalDiscardDiagnosticRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> LocalDiscardDiagnosticResponse:
    diagnostic = _diagnostic_identity(payload.diagnostic_id)
    refs = _resolved_support_references(session, payload=payload, context=auth_context)
    task = refs.task
    case = refs.case
    artifact = refs.artifact
    log_system_event(
        session,
        event_type=SystemEventType.LOCAL_COPY_DISCARD_DIAGNOSTIC,
        actor_user_id=auth_context.user.id,
        case_id=case.id if case else None,
        task_id=task.id if task else None,
        payload={
            "diagnostic_id": diagnostic.diagnostic_id,
            "environment": settings.environment,
            "code_revision": settings.code_revision,
            "reported_at": datetime.now(UTC).isoformat(),
            "task_context_present": task is not None,
            "case_context_present": case is not None,
            "artifact_context_present": artifact is not None,
            **_client_identifier_flags(payload=payload, diagnostic=diagnostic, refs=refs),
            "connectivity": _allowlisted_connectivity(payload.connectivity),
            "pending_work": _allowlisted_pending_work(payload.pending_work),
            "timer_queue": _allowlisted_timer_queue(payload.timer_queue),
            "terminal_command_journal": _allowlisted_terminal_command_journal(
                payload.terminal_command_journal
            ),
            "edit_lease": _allowlisted_edit_lease(payload.edit_lease),
            "browser": _allowlisted_browser(payload.browser),
            "discarded_work": _allowlisted_discarded_work(payload.discarded_work),
        },
    )
    session.commit()
    return LocalDiscardDiagnosticResponse(diagnostic_id=diagnostic.diagnostic_id)
