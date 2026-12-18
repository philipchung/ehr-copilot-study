from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from study_app.models import (
    StudyRole,
    TaskEventType,
    TaskTimerState,
    User,
)
from study_app.services.public_ids import (
    resolve_case_by_public_id,
    task_public_id,
)
from study_app.services.study_clock import now as study_now
from study_app.services.task_ownership import current_task_work_artifact

from .auth import _login, _reviewer_password
from .blocks import _create_block
from .cases import _case_create_payload, _chat_ehr_payload, _manual_chart_review_payload
from .clock import _anchor_clock_within_block
from .planner import _publish_assignments_for_block
from .tasks import (
    _acquire_task_edit_lease,
    _anes_task,
    _case_role_task_public_id,
    _task_draft_version,
    _task_final_version,
    _task_public_id_for,
    _task_record,
)


def _workflow_timer_event(
    event_type: str | TaskEventType,
    *,
    raw_elapsed_seconds: int = 0,
    system_active_seconds: int = 0,
    metadata: dict[str, Any] | None = None,
    task_work_artifact_id: str | UUID | None = None,
    client_event_id: str | None = None,
    client_id: str | None = None,
    client_session_id: str | None = None,
    client_sequence: int | None = None,
    client_occurred_at: datetime | None = None,
    client_sent_at: datetime | None = None,
) -> dict[str, Any]:
    occurred_at = client_occurred_at or datetime.now(UTC)
    sent_at = client_sent_at or occurred_at + timedelta(seconds=1)
    return {
        "event_type": event_type.value if isinstance(event_type, TaskEventType) else event_type,
        "task_work_artifact_id": (
            str(task_work_artifact_id) if task_work_artifact_id is not None else None
        ),
        "raw_elapsed_seconds": raw_elapsed_seconds,
        "system_active_seconds": system_active_seconds,
        "metadata": metadata or {},
        "client_event_id": client_event_id or f"pytest-timer-{uuid4()}",
        "client_id": client_id or "pytest-workflow-command",
        "client_session_id": client_session_id or "pytest-workflow-command-session",
        "client_sequence": 0 if client_sequence is None else client_sequence,
        "client_occurred_at": occurred_at.isoformat(),
        "client_sent_at": sent_at.isoformat(),
    }


def _default_workflow_command_timer_events(
    command_type: str,
    command_id: str,
) -> list[dict[str, Any]]:
    if command_type not in {
        "ANES_A_INITIAL_PLAN_COMPLETE",
        "ANES_A_UPDATED_PLAN_COMPLETE",
        "TASK_PLAN_COMPLETE",
        "TASK_SUBMIT",
    }:
        return []
    anchor = datetime.now(UTC) - timedelta(seconds=10)
    return [
        _workflow_timer_event(
            TaskEventType.TASK_STARTED,
            raw_elapsed_seconds=0,
            system_active_seconds=0,
            client_event_id=f"{command_id}-default-started",
            client_sequence=0,
            client_occurred_at=anchor - timedelta(seconds=10),
            client_sent_at=anchor - timedelta(seconds=9),
        ),
        _workflow_timer_event(
            TaskEventType.TASK_HEARTBEAT,
            raw_elapsed_seconds=10,
            system_active_seconds=10,
            client_event_id=f"{command_id}-default-heartbeat",
            client_sequence=1,
            client_occurred_at=anchor,
            client_sent_at=anchor + timedelta(seconds=1),
        ),
    ]


def _workflow_command_payload(
    client,
    app,
    task_id: str | UUID,
    *,
    command_type: str,
    command_id: str | None = None,
    expected_draft_version: int | Literal["current"] | None = None,
    expected_final_version: int | Literal["current"] = "current",
    expected_task_work_artifact_id: str | UUID | None = None,
    form_json: dict[str, Any] | None = None,
    lease_identity: dict[str, str] | None = None,
    plan_text: str = "",
    questionnaire_json: dict[str, Any] | None = None,
    decision: str | None = None,
    reason: str | None = None,
    self_reported_inactive_seconds: int = 0,
    timer_events: list[dict[str, Any]] | None = None,
    timer_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    lease_identity = lease_identity or _acquire_task_edit_lease(client, app, task_id)
    resolved_command_id = command_id or f"{command_type.lower()}-{uuid4()}"
    resolved_timer_events = (
        _default_workflow_command_timer_events(command_type, resolved_command_id)
        if timer_events is None
        else timer_events
    )
    resolved_final_version = (
        _task_final_version(app, task_id)
        if expected_final_version == "current"
        else expected_final_version
    )
    payload: dict[str, Any] = {
        "command_id": resolved_command_id,
        "command_type": command_type,
        "lease_identity": lease_identity,
        "expected_task_work_artifact_id": str(
            expected_task_work_artifact_id or lease_identity["task_work_artifact_id"]
        ),
        "expected_final_version": resolved_final_version,
        "form_json": form_json or {},
        "plan_text": plan_text,
        "questionnaire_json": questionnaire_json or {},
        "self_reported_inactive_seconds": self_reported_inactive_seconds,
        "timer_events": [
            {
                **event,
                "task_work_artifact_id": (
                    event.get("task_work_artifact_id") or lease_identity["task_work_artifact_id"]
                ),
            }
            for event in resolved_timer_events
        ],
        "timer_snapshot": timer_snapshot,
    }
    if expected_draft_version == "current":
        payload["expected_draft_version"] = _task_draft_version(app, task_id)
    elif expected_draft_version is not None:
        payload["expected_draft_version"] = expected_draft_version
    if decision is not None:
        payload["decision"] = decision
    if reason is not None:
        payload["reason"] = reason
    return payload


def _post_task_workflow_command(
    client,
    app,
    task_id: str | UUID,
    *,
    command_type: str,
    command_id: str | None = None,
    expected_draft_version: int | Literal["current"] | None = None,
    expected_final_version: int | Literal["current"] = "current",
    expected_task_work_artifact_id: str | UUID | None = None,
    form_json: dict[str, Any] | None = None,
    lease_identity: dict[str, str] | None = None,
    plan_text: str = "",
    questionnaire_json: dict[str, Any] | None = None,
    decision: str | None = None,
    reason: str | None = None,
    self_reported_inactive_seconds: int = 0,
    timer_events: list[dict[str, Any]] | None = None,
    timer_snapshot: dict[str, Any] | None = None,
    expect_completed: bool = True,
):
    with app.state.session_factory() as session:
        public_task_id = _task_public_id_for(session, _task_record(session, task_id))
    payload = _workflow_command_payload(
        client,
        app,
        public_task_id,
        command_type=command_type,
        command_id=command_id,
        expected_draft_version=expected_draft_version,
        expected_final_version=expected_final_version,
        expected_task_work_artifact_id=expected_task_work_artifact_id,
        form_json=form_json,
        lease_identity=lease_identity,
        plan_text=plan_text,
        questionnaire_json=questionnaire_json,
        decision=decision,
        reason=reason,
        self_reported_inactive_seconds=self_reported_inactive_seconds,
        timer_events=timer_events,
        timer_snapshot=timer_snapshot,
    )
    response = client.post(f"/api/tasks/{public_task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    if expect_completed:
        assert body["status"] == "completed", response.text
    return response


def _workflow_command_result(response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed", response.text
    return body.get("result_json") or {}


def _assert_workflow_command_rejected(response, *, detail: str | None = None) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected", response.text
    if detail is not None:
        assert body["error_message"] == detail
    return body


def _post_anes_a_initial_plan_complete_workflow_command(
    client,
    app,
    *,
    case_id: str | UUID,
    form_json: dict[str, Any],
    plan_text: str,
    timer_events: list[dict[str, Any]] | None = None,
    timer_snapshot: dict[str, Any] | None = None,
):
    task_id = _case_role_task_public_id(app, case_id=case_id, role=StudyRole.A)
    return _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="ANES_A_INITIAL_PLAN_COMPLETE",
        expected_draft_version="current",
        form_json=form_json,
        plan_text=plan_text,
        timer_events=timer_events,
        timer_snapshot=timer_snapshot,
    )


def _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
    client,
    app,
    *,
    case_id: str | UUID,
    form_json: dict[str, Any],
    timer_events: list[dict[str, Any]] | None = None,
    timer_snapshot: dict[str, Any] | None = None,
):
    task_id = _case_role_task_public_id(app, case_id=case_id, role=StudyRole.A)
    return _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE",
        expected_draft_version="current",
        form_json=form_json,
        timer_events=timer_events,
        timer_snapshot=timer_snapshot,
    )


def _post_anes_a_updated_plan_complete_workflow_command(
    client,
    app,
    *,
    case_id: str | UUID,
    plan_text: str,
    timer_events: list[dict[str, Any]] | None = None,
    timer_snapshot: dict[str, Any] | None = None,
):
    task_id = _case_role_task_public_id(app, case_id=case_id, role=StudyRole.A)
    return _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="ANES_A_UPDATED_PLAN_COMPLETE",
        expected_draft_version="current",
        plan_text=plan_text,
        timer_events=timer_events,
        timer_snapshot=timer_snapshot,
    )


def _post_secondary_plan_complete_workflow_command(
    client,
    app,
    task_id: str | UUID,
    *,
    plan_text: str,
    timer_events: list[dict[str, Any]] | None = None,
    timer_snapshot: dict[str, Any] | None = None,
):
    return _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_PLAN_COMPLETE",
        expected_draft_version="current",
        plan_text=plan_text,
        timer_events=timer_events,
        timer_snapshot=timer_snapshot,
    )


def _post_task_submit_workflow_command(
    client,
    app,
    task_id: str | UUID,
    *,
    plan_text: str,
    form_json: dict[str, Any] | None = None,
    questionnaire_json: dict[str, Any] | None = None,
    self_reported_inactive_seconds: int = 0,
    timer_events: list[dict[str, Any]] | None = None,
    timer_snapshot: dict[str, Any] | None = None,
):
    return _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_SUBMIT",
        expected_draft_version="current",
        plan_text=plan_text,
        form_json=form_json,
        questionnaire_json=questionnaire_json,
        self_reported_inactive_seconds=self_reported_inactive_seconds,
        timer_events=timer_events,
        timer_snapshot=timer_snapshot,
    )


def _post_reviewer_eligibility_workflow_command(
    client,
    app,
    task_id: str | UUID,
    *,
    role: StudyRole,
    decision: str,
    reason: str | None = None,
    timer_events: list[dict[str, Any]] | None = None,
    timer_snapshot: dict[str, Any] | None = None,
):
    return _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type=f"ANES_{role.value}_REVIEWER_ELIGIBILITY_DECISION",
        decision=decision,
        reason=reason,
        timer_events=timer_events,
        timer_snapshot=timer_snapshot,
    )


def _post_assignment_concern_response_workflow_command(
    client,
    app,
    task_id: str | UUID,
    *,
    role: StudyRole,
    decision: str,
    reason: str | None = None,
    timer_events: list[dict[str, Any]] | None = None,
    timer_snapshot: dict[str, Any] | None = None,
):
    return _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type=f"ANES_{role.value}_ASSIGNMENT_CONCERN_RESPONSE",
        decision=decision,
        reason=reason,
        timer_events=timer_events,
        timer_snapshot=timer_snapshot,
    )


def _prepare_started_b_task(
    app,
    client,
    *,
    block_slug: str,
    patient_mrn: str,
    procedure_name: str,
    block_start: datetime | None = None,
) -> tuple[UUID, str, str, str]:
    block_start = block_start or datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    procedure_at = block_start + timedelta(days=1, hours=14)
    block_id = _create_block(
        client,
        block_id=block_slug,
        start=block_start,
        end=block_start + timedelta(days=7) - timedelta(minutes=1),
        intake_enabled=True,
    )
    _anchor_clock_within_block(client, start=block_start, reason=f"{block_slug}_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": patient_mrn,
                "procedure_date": procedure_at.date().isoformat(),
                "surgical_specialty": "General Surgery",
                "procedure_name": procedure_name,
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _post_anes_a_initial_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        plan_text="Initial anesthetic plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    with app.state.session_factory() as session:
        b_task = _anes_task(session, case_id, StudyRole.B)
        case = resolve_case_by_public_id(session, case_id)
        assert case is not None
        assert b_task.assignee_user_id is not None
        reviewer = session.get(User, b_task.assignee_user_id)
        assert reviewer is not None
        reviewer_username = reviewer.username
        public_task_id = task_public_id(b_task, case_root=case.public_id_root)

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _post_reviewer_eligibility_workflow_command(
        client,
        app,
        public_task_id,
        role=StudyRole.B,
        decision="attested_eligible",
        timer_events=[
            _workflow_timer_event(
                TaskEventType.TASK_STARTED,
                raw_elapsed_seconds=5,
                system_active_seconds=5,
                metadata={"source": "assignment-concern-test"},
            )
        ],
    )
    with app.state.session_factory() as session:
        task = _task_record(session, public_task_id)
        artifact = current_task_work_artifact(session, task=task)
        assert artifact is not None
        if artifact.started_at is None:
            artifact.started_at = study_now(session)
        artifact.timer_state = TaskTimerState.RUNNING
        session.add(artifact)
        session.commit()
    return block_id, case_id, public_task_id, reviewer_username


__all__ = [name for name in globals() if not name.startswith("__")]
