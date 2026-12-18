# ruff: noqa: F403,F405

from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session as SQLModelSession
from sqlmodel import select
from study_app.models import (
    AssignmentDecision,
    CaseArtifact,
    CaseParticipant,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    TaskEvent,
    TaskTimerState,
    TaskTimingEvidenceContract,
    TaskTimingEvidenceIssue,
    TaskWorkEditLease,
    TerminalWorkflowCommand,
    TerminalWorkflowCommandStatus,
    User,
)
from study_app.schemas_workflow import TerminalWorkflowCommandRequest
from study_app.services.transitions import terminal_workflow_commands

from .api_helpers import *


def _response_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class _RetrySession:
    def __init__(self) -> None:
        self.rollback_count = 0

    def rollback(self) -> None:
        self.rollback_count += 1


class _DbOrig(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


def _dbapi_error(sqlstate: str) -> DBAPIError:
    return DBAPIError("SELECT 1", {}, _DbOrig(sqlstate))


def test_terminal_transition_retries_transient_db_concurrency_errors(monkeypatch) -> None:
    for sqlstate in ("40001", "40P01"):
        session = _RetrySession()
        calls = 0
        sleeps: list[float] = []

        def operation(sqlstate: str = sqlstate) -> dict[str, bool]:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise _dbapi_error(sqlstate)
            return {"ok": True}

        monkeypatch.setattr(terminal_workflow_commands.time, "sleep", sleeps.append)

        result = terminal_workflow_commands._run_terminal_transition_with_transient_db_retries(
            cast(SQLModelSession, session),
            operation,
        )

        assert result == {"ok": True}
        assert calls == 2
        assert session.rollback_count == 1
        assert sleeps == [0.05]


def test_terminal_transition_does_not_retry_non_transient_db_errors(monkeypatch) -> None:
    session = _RetrySession()
    sleeps: list[float] = []
    error = _dbapi_error("23505")

    def operation() -> dict[str, bool]:
        raise error

    monkeypatch.setattr(terminal_workflow_commands.time, "sleep", sleeps.append)

    with pytest.raises(DBAPIError) as exc_info:
        terminal_workflow_commands._run_terminal_transition_with_transient_db_retries(
            cast(SQLModelSession, session),
            operation,
        )

    assert exc_info.value is error
    assert session.rollback_count == 1
    assert sleeps == []


def test_terminal_transition_respects_transient_db_retry_limit(monkeypatch) -> None:
    session = _RetrySession()
    calls = 0
    sleeps: list[float] = []
    error = _dbapi_error("40001")

    def operation() -> dict[str, bool]:
        nonlocal calls
        calls += 1
        raise error

    monkeypatch.setattr(terminal_workflow_commands.time, "sleep", sleeps.append)

    with pytest.raises(DBAPIError) as exc_info:
        terminal_workflow_commands._run_terminal_transition_with_transient_db_retries(
            cast(SQLModelSession, session),
            operation,
        )

    assert exc_info.value is error
    assert calls == 3
    assert session.rollback_count == 3
    assert sleeps == [0.05, 0.1]


def _create_anes_a_case(app, client, *, procedure_name: str = "Command case") -> tuple[str, str]:
    _login(client, username="rater1", password="rater-password")
    response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn=f"CMD-{uuid4().hex[:8]}",
            procedure_date="2030-03-16",
            surgical_specialty="General Surgery",
            procedure_name=procedure_name,
        ),
    )
    assert response.status_code == 201, response.text
    case_id = response.json()["id"]
    return case_id, _case_role_task_public_id(app, case_id=case_id, role=StudyRole.A)


def _prepare_secondary_task_for_command(
    app,
    client,
    *,
    block_slug: str,
    patient_mrn: str,
    procedure_name: str,
) -> tuple[str, str, str]:
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id=block_slug,
        start=block_start,
        end=block_start + timedelta(days=6, hours=23, minutes=59),
    )
    _anchor_clock_within_block(client, start=block_start, reason=f"{block_slug}_anchor")

    _login(client, username="rater1", password="rater-password")
    response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn=patient_mrn,
            procedure_date=(block_start + timedelta(days=1)).date().isoformat(),
            surgical_specialty="General Surgery",
            procedure_name=procedure_name,
        ),
    )
    assert response.status_code == 201, response.text
    case_id = response.json()["id"]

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
        task = _anes_task(session, case_id, StudyRole.B)
        reviewer = session.get(User, task.assignee_user_id)
        assert reviewer is not None
        task_id = _task_public_id_for(session, task)
    return case_id, task_id, reviewer.username


def _force_reassign_current_artifact_for_terminal_test(app, *, task_id: str) -> str:
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        original_assignee_id = task.assignee_user_id
        assert original_assignee_id is not None
        replacement = session.exec(
            select(User).where(
                User.username != "admin",
                User.id != original_assignee_id,
            )
        ).first()
        assert replacement is not None
        artifact = _task_work_artifact_record(session, task)
        assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        assert assignment is not None
        task.assignee_user_id = replacement.id
        assignment.assigned_user_id = replacement.id
        artifact.owner_user_id = replacement.id
        for lease in session.exec(
            select(TaskWorkEditLease).where(TaskWorkEditLease.task_work_artifact_id == artifact.id)
        ).all():
            lease.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            session.add(lease)
        session.add(task)
        session.add(assignment)
        session.add(artifact)
        session.commit()
        return replacement.username


def _initial_plan_command_payload(
    app,
    client,
    *,
    task_id: str,
    command_id: str | None = None,
    plan_text: str = "Initial anesthetic plan from command",
) -> dict:
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    anchor = datetime.now(UTC) - timedelta(seconds=30)
    return {
        "command_id": command_id or f"cmd-{uuid4()}",
        "command_type": "ANES_A_INITIAL_PLAN_COMPLETE",
        "lease_identity": lease_identity,
        "expected_task_work_artifact_id": lease_identity["task_work_artifact_id"],
        "expected_final_version": _task_final_version(app, task_id),
        "form_json": {"manual_chart_review": _manual_chart_review_payload()},
        "plan_text": plan_text,
        "timer_events": [
            {
                "event_type": "TASK_STARTED",
                "task_work_artifact_id": lease_identity["task_work_artifact_id"],
                "raw_elapsed_seconds": 0,
                "system_active_seconds": 0,
                "client_event_id": f"{command_id or 'cmd'}-started",
                "client_id": "pytest-command",
                "client_session_id": "pytest-command-session",
                "client_sequence": 1,
                "client_occurred_at": anchor.isoformat().replace("+00:00", "Z"),
                "client_sent_at": (anchor + timedelta(seconds=1))
                .isoformat()
                .replace("+00:00", "Z"),
            },
            {
                "event_type": "TASK_HEARTBEAT",
                "task_work_artifact_id": lease_identity["task_work_artifact_id"],
                "raw_elapsed_seconds": 10,
                "system_active_seconds": 10,
                "client_event_id": f"{command_id or 'cmd'}-heartbeat",
                "client_id": "pytest-command",
                "client_session_id": "pytest-command-session",
                "client_sequence": 2,
                "client_occurred_at": (anchor + timedelta(seconds=10))
                .isoformat()
                .replace("+00:00", "Z"),
                "client_sent_at": (anchor + timedelta(seconds=11))
                .isoformat()
                .replace("+00:00", "Z"),
            },
        ],
        "timer_snapshot": {
            "raw_elapsed_seconds": 12,
            "system_active_seconds": 10,
        },
    }


def _chat_ehr_command_payload(
    app,
    client,
    *,
    task_id: str,
    command_id: str | None = None,
    form_json: dict | None = None,
) -> dict:
    return _workflow_command_payload(
        client,
        app,
        task_id,
        command_type="ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE",
        command_id=command_id,
        expected_draft_version="current",
        form_json=form_json or _chat_ehr_payload(),
    )


def _decision_command_payload(
    app,
    client,
    *,
    task_id: str,
    command_type: str,
    decision: str,
    reason: str | None = None,
    command_id: str | None = None,
) -> dict:
    resolved_command_id = command_id or f"decision-{uuid4()}"
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    anchor = datetime.now(UTC) - timedelta(seconds=20)
    payload = {
        "command_id": resolved_command_id,
        "command_type": command_type,
        "lease_identity": lease_identity,
        "expected_task_work_artifact_id": lease_identity["task_work_artifact_id"],
        "expected_final_version": _task_final_version(app, task_id),
        "decision": decision,
        "timer_events": [
            {
                "event_type": "TASK_STARTED",
                "task_work_artifact_id": lease_identity["task_work_artifact_id"],
                "raw_elapsed_seconds": 0,
                "system_active_seconds": 0,
                "client_event_id": f"{resolved_command_id}-started",
                "client_id": "pytest-decision-command",
                "client_session_id": "pytest-decision-command-session",
                "client_sequence": 0,
                "client_occurred_at": (anchor - timedelta(seconds=10))
                .isoformat()
                .replace("+00:00", "Z"),
                "client_sent_at": (anchor - timedelta(seconds=9))
                .isoformat()
                .replace("+00:00", "Z"),
            },
            {
                "event_type": "TASK_HEARTBEAT",
                "task_work_artifact_id": lease_identity["task_work_artifact_id"],
                "raw_elapsed_seconds": 7,
                "system_active_seconds": 6,
                "client_event_id": f"{resolved_command_id}-heartbeat",
                "client_id": "pytest-decision-command",
                "client_session_id": "pytest-decision-command-session",
                "client_sequence": 1,
                "client_occurred_at": anchor.isoformat().replace("+00:00", "Z"),
                "client_sent_at": (anchor + timedelta(seconds=1))
                .isoformat()
                .replace("+00:00", "Z"),
            },
        ],
        "timer_snapshot": {
            "raw_elapsed_seconds": 9,
            "system_active_seconds": 6,
        },
    }
    if reason is not None:
        payload["reason"] = reason
    return payload


def _insert_stale_running_terminal_command(
    app,
    *,
    task_id: str,
    payload: dict,
) -> None:
    parsed_payload = TerminalWorkflowCommandRequest.model_validate(payload)
    request_material = terminal_workflow_commands._request_material(parsed_payload)
    stale_started_at = datetime.now(UTC) - timedelta(minutes=11)

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        actor = session.get(User, task.assignee_user_id)
        assert actor is not None
        command = TerminalWorkflowCommand(
            task_id=task.id,
            actor_user_id=actor.id,
            command_id=payload["command_id"],
            command_type=payload["command_type"],
            material_schema_version=1,
            request_material_json=request_material,
            request_fingerprint=terminal_workflow_commands._request_fingerprint_for_material(
                request_material
            ),
            status=TerminalWorkflowCommandStatus.RUNNING,
            execution_generation=1,
            lease_validated_at=stale_started_at,
            started_at=stale_started_at,
            lease_identity_json=payload["lease_identity"],
            expected_task_work_artifact_id=UUID(payload["expected_task_work_artifact_id"]),
            expected_final_version=payload["expected_final_version"],
            expected_draft_version=payload.get("expected_draft_version"),
            form_json=payload.get("form_json", {}),
            questionnaire_json=payload.get("questionnaire_json", {}),
            plan_text=payload.get("plan_text", ""),
            timer_events_json=payload.get("timer_events", []),
            timer_snapshot_json=payload.get("timer_snapshot"),
        )
        session.add(command)
        artifact_id = UUID(payload["expected_task_work_artifact_id"])
        for lease in session.exec(
            select(TaskWorkEditLease).where(TaskWorkEditLease.task_work_artifact_id == artifact_id)
        ).all():
            lease.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            session.add(lease)
        session.commit()


def test_terminal_workflow_command_success_is_idempotent_and_replays_timer_events(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(app, client, procedure_name="Command success")
    command_id = f"initial-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["command_id"] == command_id
    assert body["result_json"]["next_view"] == "chat_ehr_chart_review"

    duplicate_response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert duplicate_response.status_code == 200, duplicate_response.text
    assert duplicate_response.json()["status"] == "completed"
    assert duplicate_response.json()["id"] == body["id"]

    retry_payload = {**payload, "timer_events": [{**event} for event in payload["timer_events"]]}
    retry_payload["timer_events"][0]["client_sent_at"] = (
        datetime.now(UTC).isoformat().replace("+00:00", "Z")
    )
    retry_response = client.post(f"/api/tasks/{task_id}/workflow-command", json=retry_payload)
    assert retry_response.status_code == 200, retry_response.text
    assert retry_response.json()["status"] == "completed"
    assert retry_response.json()["id"] == body["id"]

    snapshot_reorder_retry_payload = {
        **payload,
        "timer_events": [{**event} for event in reversed(payload["timer_events"])],
    }
    snapshot_reorder_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=snapshot_reorder_retry_payload,
    )
    assert snapshot_reorder_response.status_code == 200, snapshot_reorder_response.text
    assert snapshot_reorder_response.json()["status"] == "completed"
    assert snapshot_reorder_response.json()["id"] == body["id"]

    changed_snapshot_retry_payload = {
        **payload,
        "timer_snapshot": {
            "raw_elapsed_seconds": 999,
            "system_active_seconds": 888,
        },
    }
    changed_snapshot_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=changed_snapshot_retry_payload,
    )
    assert changed_snapshot_response.status_code == 200, changed_snapshot_response.text
    assert changed_snapshot_response.json()["status"] == "rejected"
    assert changed_snapshot_response.json()["error_code"] == "idempotency_payload_mismatch"

    logical_mismatch_payload = {
        **retry_payload,
        "timer_events": [{**event} for event in retry_payload["timer_events"]],
    }
    logical_mismatch_payload["timer_events"][1]["system_active_seconds"] = 9
    logical_mismatch_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=logical_mismatch_payload,
    )
    assert logical_mismatch_response.status_code == 200, logical_mismatch_response.text
    assert logical_mismatch_response.json()["status"] == "rejected"
    assert logical_mismatch_response.json()["error_code"] == "idempotency_payload_mismatch"

    status_response = client.get(f"/api/tasks/{task_id}/workflow-command/{command_id}")
    assert status_response.status_code == 200, status_response.text
    assert status_response.json()["status"] == "completed"

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        command_rows = session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
        ).all()
        assert len(command_rows) == 1
        assert command_rows[0].timer_snapshot_json == {
            "raw_elapsed_seconds": 12,
            "system_active_seconds": 10,
        }
        assert command_rows[0].material_schema_version == 1
        assert command_rows[0].request_material_json["decision"] is None
        assert command_rows[0].request_material_json["reason"] is None
        assert command_rows[0].request_material_json["self_reported_inactive_seconds"] == 0
        assert command_rows[0].request_material_json["timer_snapshot"] == {
            "raw_elapsed_seconds": 12,
            "system_active_seconds": 10,
        }
        assert len(command_rows[0].timer_events_json) == 2
        assert len(command_rows[0].request_material_json["timer_events"]) == 2
        queued_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.client_id == "pytest-command",
            )
        ).all()
        assert {event.client_event_id for event in queued_events} == {
            f"{command_id}-started",
            f"{command_id}-heartbeat",
        }


def test_terminal_workflow_command_abandon_missing_creates_tombstone(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(app, client, procedure_name="Command abandon")
    command_id = f"abandon-missing-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )

    response = client.post(
        f"/api/tasks/{task_id}/workflow-command/{command_id}/abandon",
        json={"command": payload, "abandon_reason": "submit current local version"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "abandoned"
    assert response.json()["error_code"] == "abandoned"

    status_response = client.get(f"/api/tasks/{task_id}/workflow-command/{command_id}")
    assert status_response.status_code == 200, status_response.text
    assert status_response.json()["status"] == "abandoned"

    late_response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert late_response.status_code == 200, late_response.text
    assert late_response.json()["status"] == "abandoned"

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        command_rows = session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
        ).all()
        timer_rows = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.client_id == "pytest-command",
            )
        ).all()

    assert len(command_rows) == 1
    assert command_rows[0].status == TerminalWorkflowCommandStatus.ABANDONED
    assert timer_rows == []


def test_terminal_workflow_command_abandon_existing_terminal_statuses(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command abandon existing",
    )
    completed_command_id = f"abandon-completed-{uuid4()}"
    completed_payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=completed_command_id,
    )
    completed_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=completed_payload,
    )
    assert completed_response.status_code == 200, completed_response.text
    assert completed_response.json()["status"] == "completed"

    abandon_completed_response = client.post(
        f"/api/tasks/{task_id}/workflow-command/{completed_command_id}/abandon",
        json={"command": completed_payload},
    )
    assert abandon_completed_response.status_code == 200, abandon_completed_response.text
    assert abandon_completed_response.json()["status"] == "completed"

    received_command_id = f"abandon-received-{uuid4()}"
    received_payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=received_command_id,
    )
    parsed_payload = TerminalWorkflowCommandRequest.model_validate(received_payload)
    request_material = terminal_workflow_commands._request_material(parsed_payload)
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        actor = session.get(User, task.assignee_user_id)
        assert actor is not None
        command = TerminalWorkflowCommand(
            task_id=task.id,
            actor_user_id=actor.id,
            command_id=received_command_id,
            command_type=received_payload["command_type"],
            material_schema_version=1,
            request_material_json=request_material,
            request_fingerprint=terminal_workflow_commands._request_fingerprint_for_material(
                request_material
            ),
            status=TerminalWorkflowCommandStatus.RECEIVED,
            lease_identity_json=received_payload["lease_identity"],
            expected_task_work_artifact_id=UUID(received_payload["expected_task_work_artifact_id"]),
            expected_final_version=received_payload["expected_final_version"],
            expected_draft_version=received_payload.get("expected_draft_version"),
            form_json=received_payload["form_json"],
            questionnaire_json=received_payload.get("questionnaire_json", {}),
            plan_text=received_payload["plan_text"],
            timer_events_json=received_payload["timer_events"],
            timer_snapshot_json=received_payload["timer_snapshot"],
        )
        session.add(command)
        session.commit()

    abandon_received_response = client.post(
        f"/api/tasks/{task_id}/workflow-command/{received_command_id}/abandon",
        json={"command": received_payload},
    )
    assert abandon_received_response.status_code == 200, abandon_received_response.text
    received_body = abandon_received_response.json()
    assert received_body["status"] == "received"
    assert received_body["server_now"] is not None
    assert received_body["recovery_hint"] == "retry_same_command"
    assert received_body["retry_after_seconds"] == 0
    received_at = _response_datetime(received_body["received_at"])
    stale_after = _response_datetime(received_body["stale_after"])
    assert (
        stale_after
        == received_at + terminal_workflow_commands._TERMINAL_WORKFLOW_RUNNING_STALE_AFTER
    )


def test_terminal_workflow_command_abandon_rejected_not_found_is_idempotent(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command abandon rejected",
    )
    command_id = f"abandon-rejected-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    payload["expected_task_work_artifact_id"] = str(uuid4())
    payload["lease_identity"] = {
        **payload["lease_identity"],
        "task_work_artifact_id": payload["expected_task_work_artifact_id"],
    }
    for event in payload["timer_events"]:
        event["task_work_artifact_id"] = payload["expected_task_work_artifact_id"]

    rejected_response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert rejected_response.status_code == 200, rejected_response.text
    assert rejected_response.json()["status"] == "rejected"
    assert rejected_response.json()["error_code"] == "not_found"

    abandon_response = client.post(
        f"/api/tasks/{task_id}/workflow-command/{command_id}/abandon",
        json={"command": payload},
    )
    assert abandon_response.status_code == 200, abandon_response.text
    assert abandon_response.json()["status"] == "abandoned"

    repeated_response = client.post(
        f"/api/tasks/{task_id}/workflow-command/{command_id}/abandon",
        json={"command": payload},
    )
    assert repeated_response.status_code == 200, repeated_response.text
    assert repeated_response.json()["status"] == "abandoned"


def test_terminal_workflow_command_abandon_mismatch_and_actor_scope(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command abandon actor",
    )
    command_id = f"abandon-actor-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    response = client.post(
        f"/api/tasks/{task_id}/workflow-command/{command_id}/abandon",
        json={"command": payload},
    )
    assert response.status_code == 200, response.text

    mismatch_payload = {**payload, "plan_text": "Different current local plan"}
    mismatch_response = client.post(
        f"/api/tasks/{task_id}/workflow-command/{command_id}/abandon",
        json={"command": mismatch_payload},
    )
    assert mismatch_response.status_code == 409, mismatch_response.text

    _login(client, username="rater2", password="rater2-password")
    unauthorized_response = client.post(
        f"/api/tasks/{task_id}/workflow-command/{command_id}/abandon",
        json={"command": payload},
    )
    assert unauthorized_response.status_code == 404, unauthorized_response.text


def test_terminal_workflow_command_does_not_commit_received_before_claim(
    app_client,
    monkeypatch,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command claim window",
    )
    command_id = f"claim-window-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    committed_statuses: list[str] = []
    original_commit = SQLModelSession.commit

    def commit_spy(self):
        for candidate in [*self.new, *self.dirty, *self.identity_map.values()]:
            if (
                isinstance(candidate, TerminalWorkflowCommand)
                and candidate.command_id == command_id
            ):
                committed_statuses.append(str(candidate.status))
        return original_commit(self)

    monkeypatch.setattr(SQLModelSession, "commit", commit_spy)

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"

    assert "received" not in committed_statuses
    assert "running" in committed_statuses
    assert "completed" in committed_statuses


def test_terminal_workflow_command_idempotency_normalizes_timer_identity_aliases(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command timer alias",
    )
    command_id = f"initial-alias-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    activity_ids = [str(uuid4()), str(uuid4())]
    for event, activity_id in zip(payload["timer_events"], activity_ids, strict=True):
        event["activity_id"] = activity_id
        event.pop("client_event_id", None)

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"

    retry_payload = {**payload, "timer_events": [{**event} for event in payload["timer_events"]]}
    for event, activity_id in zip(retry_payload["timer_events"], activity_ids, strict=True):
        event["client_event_id"] = activity_id
    retry_response = client.post(f"/api/tasks/{task_id}/workflow-command", json=retry_payload)
    assert retry_response.status_code == 200, retry_response.text
    assert retry_response.json()["status"] == "completed"
    assert retry_response.json()["id"] == response.json()["id"]

    mismatched_identity_payload = {
        **payload,
        "timer_events": [{**event} for event in payload["timer_events"]],
    }
    mismatched_identity_payload["timer_events"][0].pop("activity_id", None)
    mismatched_identity_payload["timer_events"][0]["client_event_id"] = str(uuid4())
    mismatched_identity_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=mismatched_identity_payload,
    )
    assert mismatched_identity_response.status_code == 200, mismatched_identity_response.text
    assert mismatched_identity_response.json()["status"] == "rejected"
    assert mismatched_identity_response.json()["error_code"] == "idempotency_payload_mismatch"


def test_terminal_workflow_command_received_retry_executes_persisted_material(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command persisted material",
    )
    command_id = f"initial-persisted-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    parsed_payload = TerminalWorkflowCommandRequest.model_validate(payload)
    request_material = terminal_workflow_commands._request_material(parsed_payload)
    original_sent_at = payload["timer_events"][0]["client_sent_at"]
    retry_sent_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        actor = session.get(User, task.assignee_user_id)
        assert actor is not None
        command = TerminalWorkflowCommand(
            task_id=task.id,
            actor_user_id=actor.id,
            command_id=command_id,
            command_type=payload["command_type"],
            material_schema_version=1,
            request_material_json=request_material,
            request_fingerprint=terminal_workflow_commands._request_fingerprint_for_material(
                request_material
            ),
            lease_identity_json=payload["lease_identity"],
            expected_task_work_artifact_id=UUID(payload["expected_task_work_artifact_id"]),
            expected_final_version=payload["expected_final_version"],
            expected_draft_version=payload.get("expected_draft_version"),
            form_json=payload["form_json"],
            questionnaire_json=payload.get("questionnaire_json", {}),
            plan_text=payload["plan_text"],
            timer_events_json=payload["timer_events"],
            timer_snapshot_json=payload["timer_snapshot"],
        )
        session.add(command)
        session.commit()

    retry_payload = {**payload, "timer_events": [{**event} for event in payload["timer_events"]]}
    retry_payload["timer_events"][0]["client_sent_at"] = retry_sent_at
    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=retry_payload)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        started_event = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.client_event_id == f"{command_id}-started",
            )
        ).one()

    assert started_event.client_sent_at.isoformat().replace("+00:00", "Z") == original_sent_at
    assert started_event.client_sent_at.isoformat().replace("+00:00", "Z") != retry_sent_at


def test_terminal_workflow_command_stale_running_retry_uses_admitted_lease(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command stale admitted lease",
    )
    command_id = f"initial-stale-admitted-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    _insert_stale_running_terminal_command(app, task_id=task_id, payload=payload)

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["result_json"]["next_view"] == "chat_ehr_chart_review"

    with app.state.session_factory() as session:
        command = session.exec(
            select(TerminalWorkflowCommand).where(TerminalWorkflowCommand.command_id == command_id)
        ).one()
        assert command.execution_generation == 2
        assert command.lease_validated_at is not None


def test_terminal_chat_ehr_stale_retry_replays_when_still_source_step(app_client) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command stale ChatEHR source replay",
    )
    initial_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=_initial_plan_command_payload(app, client, task_id=task_id),
    )
    assert initial_response.status_code == 200, initial_response.text
    assert initial_response.json()["status"] == "completed"
    command_id = f"chat-ehr-stale-source-{uuid4()}"
    payload = _chat_ehr_command_payload(app, client, task_id=task_id, command_id=command_id)
    _insert_stale_running_terminal_command(app, task_id=task_id, payload=payload)

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["result_json"]["next_view"] == "submitted"
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        command = session.exec(
            select(TerminalWorkflowCommand).where(TerminalWorkflowCommand.command_id == command_id)
        ).one()
    assert artifact.task_step == TaskStep.SUBMITTED
    assert command.execution_generation == 2


def test_terminal_chat_ehr_timestamp_diagnostic_completes_without_timer_events(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command ChatEHR degraded timestamp diagnostic",
    )
    initial_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=_initial_plan_command_payload(app, client, task_id=task_id),
    )
    assert initial_response.status_code == 200, initial_response.text
    assert initial_response.json()["status"] == "completed"
    command_id = f"chat-ehr-stale-timer-diagnostic-{uuid4()}"
    payload = _chat_ehr_command_payload(app, client, task_id=task_id, command_id=command_id)
    payload["timer_events"] = []
    payload["malformed_timer_diagnostics"] = [
        {
            "code": "timer_event_timestamp_invalid",
            "client_event_id": "stale-local-timer",
            "event_type": None,
        }
    ]
    payload["timing_degradation_reason"] = "malformed_same_scope_timer_evidence"
    payload["timing_evidence_degraded"] = True

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["result_json"]["next_view"] == "submitted"
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        command = session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
        ).one()
        issues = session.exec(
            select(TaskTimingEvidenceIssue).where(
                TaskTimingEvidenceIssue.task_id == task.id,
                TaskTimingEvidenceIssue.command_id == command_id,
            )
        ).all()

    assert artifact.task_step == TaskStep.SUBMITTED
    assert issues == []
    assert command.request_material_json["timer_events"] == []
    assert command.request_material_json["timing_evidence_degraded"] is True
    assert (
        command.request_material_json["timing_degradation_reason"]
        == "malformed_same_scope_timer_evidence"
    )
    assert command.request_material_json["malformed_timer_diagnostics"] == [
        {"code": "timer_event_timestamp_invalid"}
    ]
    assert "stale-local-timer" not in str(command.request_material_json)


def test_terminal_chat_ehr_stale_retry_completes_without_mutation_when_already_applied(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command stale ChatEHR already applied",
    )
    initial_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=_initial_plan_command_payload(app, client, task_id=task_id),
    )
    assert initial_response.status_code == 200, initial_response.text
    assert initial_response.json()["status"] == "completed"
    command_id = f"chat-ehr-stale-applied-{uuid4()}"
    form_json = _chat_ehr_payload()
    payload = _chat_ehr_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
        form_json=form_json,
    )
    _insert_stale_running_terminal_command(app, task_id=task_id, payload=payload)
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        case_artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).one()
        artifact.task_step = TaskStep.UPDATED_PLAN
        artifact.chat_ehr_chart_review_completed_at = datetime.now(UTC) - timedelta(seconds=5)
        artifact.final_version += 1
        case_artifact.chat_ehr_chart_review_raw_text = form_json["raw_text"]
        case_artifact.chat_ehr_chart_review_structured_json = form_json
        session.add(artifact)
        session.add(case_artifact)
        session.commit()
        expected_final_version = artifact.final_version

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["result_json"]["next_view"] == "updated_plan"
    assert body["result_json"]["draft_reset"] is False
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        command = session.exec(
            select(TerminalWorkflowCommand).where(TerminalWorkflowCommand.command_id == command_id)
        ).one()
    assert artifact.task_step == TaskStep.UPDATED_PLAN
    assert artifact.final_version == expected_final_version
    assert command.execution_generation == 1


def test_terminal_chat_ehr_stale_retry_rejects_when_later_state_diverged(app_client) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command stale ChatEHR divergent",
    )
    initial_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=_initial_plan_command_payload(app, client, task_id=task_id),
    )
    assert initial_response.status_code == 200, initial_response.text
    assert initial_response.json()["status"] == "completed"
    command_id = f"chat-ehr-stale-diverged-{uuid4()}"
    form_json = _chat_ehr_payload()
    payload = _chat_ehr_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
        form_json=form_json,
    )
    _insert_stale_running_terminal_command(app, task_id=task_id, payload=payload)
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        case_artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).one()
        artifact.task_step = TaskStep.UPDATED_PLAN
        artifact.final_version += 1
        case_artifact.chat_ehr_chart_review_raw_text = "Different already-applied raw text"
        session.add(artifact)
        session.add(case_artifact)
        session.commit()
        expected_final_version = artifact.final_version

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "stale_state_conflict"
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        command = session.exec(
            select(TerminalWorkflowCommand).where(TerminalWorkflowCommand.command_id == command_id)
        ).one()
    assert artifact.task_step == TaskStep.UPDATED_PLAN
    assert artifact.final_version == expected_final_version
    assert command.execution_generation == 1


def test_terminal_plan_complete_stale_running_retry_uses_admitted_lease(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id, reviewer_username = _prepare_secondary_task_for_command(
        app,
        client,
        block_slug="block-terminal-stale-plan-admitted",
        patient_mrn="CMD-STALE-PLAN-001",
        procedure_name="Terminal stale plan admitted",
    )
    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    eligibility_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=_decision_command_payload(
            app,
            client,
            task_id=task_id,
            command_type="ANES_B_REVIEWER_ELIGIBILITY_DECISION",
            decision="attested_eligible",
        ),
    )
    assert eligibility_response.status_code == 200, eligibility_response.text
    command_id = f"plan-stale-admitted-{uuid4()}"
    payload = _workflow_command_payload(
        client,
        app,
        task_id,
        command_type="TASK_PLAN_COMPLETE",
        command_id=command_id,
        plan_text="Secondary plan completed after stale admitted retry.",
    )
    _insert_stale_running_terminal_command(app, task_id=task_id, payload=payload)

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["result_json"]["next_view"] == "questionnaire"
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        command = session.exec(
            select(TerminalWorkflowCommand).where(TerminalWorkflowCommand.command_id == command_id)
        ).one()
    assert artifact.plan_completed_at is not None
    assert command.execution_generation == 2


def test_terminal_submit_stale_running_retry_uses_admitted_lease(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id, reviewer_username = _prepare_secondary_task_for_command(
        app,
        client,
        block_slug="block-terminal-stale-submit-admitted",
        patient_mrn="CMD-STALE-SUBMIT-001",
        procedure_name="Terminal stale submit admitted",
    )
    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    eligibility_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=_decision_command_payload(
            app,
            client,
            task_id=task_id,
            command_type="ANES_B_REVIEWER_ELIGIBILITY_DECISION",
            decision="attested_eligible",
        ),
    )
    assert eligibility_response.status_code == 200, eligibility_response.text
    plan_response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_PLAN_COMPLETE",
        plan_text="Secondary plan before stale submit.",
    )
    assert plan_response.json()["status"] == "completed"
    command_id = f"submit-stale-admitted-{uuid4()}"
    payload = _workflow_command_payload(
        client,
        app,
        task_id,
        command_type="TASK_SUBMIT",
        command_id=command_id,
        plan_text="Secondary plan before stale submit.",
        questionnaire_json=_utility_questionnaire_payload(),
    )
    _insert_stale_running_terminal_command(app, task_id=task_id, payload=payload)

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["result_json"]["next_view"] == "submitted"
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        command = session.exec(
            select(TerminalWorkflowCommand).where(TerminalWorkflowCommand.command_id == command_id)
        ).one()
    assert task.status == TaskStatus.TASK_LOCKED
    assert command.execution_generation == 2


def test_terminal_reviewer_eligibility_release_stale_running_retry_uses_admitted_lease(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id, reviewer_username = _prepare_secondary_task_for_command(
        app,
        client,
        block_slug="block-terminal-stale-eligibility-release",
        patient_mrn="CMD-STALE-ELIG-RELEASE",
        procedure_name="Terminal stale eligibility release",
    )
    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    command_id = f"eligibility-release-stale-admitted-{uuid4()}"
    payload = _decision_command_payload(
        app,
        client,
        task_id=task_id,
        command_type="ANES_B_REVIEWER_ELIGIBILITY_DECISION",
        decision="declined_prior_care",
        reason="I previously cared for this patient.",
        command_id=command_id,
    )
    _insert_stale_running_terminal_command(app, task_id=task_id, payload=payload)

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["result_json"]["task_released"] is True
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        command = session.exec(
            select(TerminalWorkflowCommand).where(TerminalWorkflowCommand.command_id == command_id)
        ).one()
    assert task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert command.execution_generation == 2


def test_terminal_assignment_concern_release_stale_running_retry_uses_admitted_lease(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-terminal-stale-concern-release",
        patient_mrn="CMD-STALE-CONCERN-RELEASE",
        procedure_name="Terminal stale concern release",
    )
    reviewer_user_id = _user_id_for_username(app, reviewer_username)

    _login(client, username="admin", password="admin-password")
    add_participant_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(reviewer_user_id)},
    )
    assert add_participant_response.status_code == 200, add_participant_response.text

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    command_id = f"concern-release-stale-admitted-{uuid4()}"
    payload = _decision_command_payload(
        app,
        client,
        task_id=task_id,
        command_type="ANES_B_ASSIGNMENT_CONCERN_RESPONSE",
        decision="confirm_concern",
        reason="Reviewer confirmed prior patient care.",
        command_id=command_id,
    )
    _insert_stale_running_terminal_command(app, task_id=task_id, payload=payload)

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["result_json"]["task_released"] is True
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        concern = session.exec(
            select(ReviewerAssignmentConcern).where(ReviewerAssignmentConcern.task_id == task.id)
        ).one()
        command = session.exec(
            select(TerminalWorkflowCommand).where(TerminalWorkflowCommand.command_id == command_id)
        ).one()
    assert task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert concern.status == ReviewerAssignmentConcernStatus.REVIEWER_CONFIRMED_CONCERN
    assert command.execution_generation == 2


def test_terminal_workflow_command_late_original_cannot_overwrite_newer_execution(
    app_client,
    monkeypatch,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command stale execution fence",
    )
    command_id = f"initial-fenced-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    original_execute = terminal_workflow_commands._execute_terminal_workflow_transition

    def complete_command_from_newer_execution(*args, **kwargs):
        with app.state.session_factory() as other_session:
            command = other_session.exec(
                select(TerminalWorkflowCommand).where(
                    TerminalWorkflowCommand.command_id == command_id
                )
            ).one()
            command.status = TerminalWorkflowCommandStatus.COMPLETED
            command.execution_generation += 1
            command.completed_at = datetime.now(UTC)
            command.result_json = {"race_winner": "newer_execution"}
            other_session.add(command)
            other_session.commit()
        return {"race_winner": "late_original"}

    monkeypatch.setattr(
        terminal_workflow_commands,
        "_execute_terminal_workflow_transition",
        complete_command_from_newer_execution,
    )
    try:
        response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    finally:
        monkeypatch.setattr(
            terminal_workflow_commands,
            "_execute_terminal_workflow_transition",
            original_execute,
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["result_json"] == {"race_winner": "newer_execution"}

    with app.state.session_factory() as session:
        command = session.exec(
            select(TerminalWorkflowCommand).where(TerminalWorkflowCommand.command_id == command_id)
        ).one()
        assert command.result_json == {"race_winner": "newer_execution"}
        assert command.execution_generation == 2


def test_terminal_workflow_command_rejects_timer_event_missing_artifact_id(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command timer missing artifact",
    )
    command_id = f"timer-missing-artifact-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    del payload["timer_events"][0]["task_work_artifact_id"]

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        task_step_before = artifact.task_step

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 422, response.text

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        assert artifact.task_step == task_step_before
        assert (
            session.exec(
                select(TerminalWorkflowCommand).where(
                    TerminalWorkflowCommand.task_id == task.id,
                    TerminalWorkflowCommand.command_id == command_id,
                )
            ).first()
            is None
        )
        assert (
            session.exec(
                select(TaskEvent).where(
                    TaskEvent.task_id == task.id,
                    TaskEvent.client_id == "pytest-command",
                )
            ).first()
            is None
        )


def test_terminal_workflow_command_rejects_mismatched_timer_artifact_before_transition(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command timer mismatched artifact",
    )
    command_id = f"timer-mismatched-artifact-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    payload["timer_events"][0]["task_work_artifact_id"] = str(uuid4())

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        task_step_before = artifact.task_step

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "conflict"
    assert "timer event does not match expected work artifact" in body["error_message"]

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        assert artifact.task_step == task_step_before
        command = session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
        ).one()
        assert command.status == "rejected"
        assert command.error_code == "conflict"
        assert (
            session.exec(
                select(TaskEvent).where(
                    TaskEvent.task_id == task.id,
                    TaskEvent.client_id == "pytest-command",
                )
            ).first()
            is None
        )


def test_terminal_workflow_command_rejects_timer_lifecycle_before_task_started(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id, reviewer_username = _prepare_secondary_task_for_command(
        app,
        client,
        block_slug="block-terminal-lifecycle-before-start",
        patient_mrn="TERMINAL-LIFECYCLE-001",
        procedure_name="Command timer lifecycle before start",
    )
    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    command_id = f"timer-lifecycle-before-start-{uuid4()}"
    payload = _decision_command_payload(
        app,
        client,
        task_id=task_id,
        command_type="ANES_B_REVIEWER_ELIGIBILITY_DECISION",
        decision="attested_eligible",
        command_id=command_id,
    )
    artifact_id = payload["expected_task_work_artifact_id"]
    anchor = datetime.now(UTC) - timedelta(seconds=10)
    payload["timer_events"] = [
        {
            "event_type": "TASK_HEARTBEAT",
            "task_work_artifact_id": artifact_id,
            "raw_elapsed_seconds": 10,
            "system_active_seconds": 10,
            "client_event_id": f"{command_id}-heartbeat-before-start",
            "client_id": "pytest-terminal-lifecycle",
            "client_session_id": "pytest-terminal-lifecycle-session",
            "client_sequence": 1,
            "client_occurred_at": anchor.isoformat().replace("+00:00", "Z"),
            "client_sent_at": (anchor + timedelta(seconds=1)).isoformat().replace("+00:00", "Z"),
        }
    ]

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        task_step_before = artifact.task_step

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "conflict"
    assert body["error_message"] == (
        "TASK_HEARTBEAT requires TASK_STARTED before it can be recorded."
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        rejected_event = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.client_event_id == f"{command_id}-heartbeat-before-start",
            )
        ).first()

    assert artifact.task_step == task_step_before
    assert rejected_event is None


def test_terminal_workflow_command_rejects_implausible_timer_client_timestamp(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command timer bad timestamp",
    )
    command_id = f"timer-bad-timestamp-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    future_client_time = datetime.now(UTC) + timedelta(minutes=10)
    payload["timer_events"][0]["client_event_id"] = f"{command_id}-future-start"
    payload["timer_events"][0]["client_occurred_at"] = future_client_time.isoformat().replace(
        "+00:00",
        "Z",
    )

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "conflict"
    assert (
        body["error_message"] == "Timer event client timestamps are outside the allowed clock skew."
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        rejected_event = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.client_event_id == f"{command_id}-future-start",
            )
        ).first()

    assert rejected_event is None


def test_terminal_workflow_command_rejects_timer_start_after_plan_boundary(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command timer future start",
    )
    command_id = f"timer-future-start-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        for event in session.exec(select(TaskEvent).where(TaskEvent.task_id == task.id)).all():
            session.delete(event)
        session.commit()
    future_start = datetime.now(UTC) + timedelta(minutes=4)
    payload["timer_events"] = [
        {
            **payload["timer_events"][0],
            "client_occurred_at": future_start.isoformat().replace("+00:00", "Z"),
            "client_sent_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        }
    ]

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "timing_evidence_missing"
    assert body["error_message"] == "Durable timing evidence is required for this workflow command."


def test_terminal_initial_plan_requires_client_authored_timing_without_implicit_start(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command no client timing",
    )
    command_id = f"initial-no-client-timing-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    payload["timer_events"] = []

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        task_step_before = artifact.task_step
        assert artifact.started_at is None
        assert (
            session.exec(
                select(TaskEvent).where(
                    TaskEvent.task_id == task.id,
                    TaskEvent.event_type == TaskEventType.TASK_STARTED,
                )
            ).first()
            is None
        )

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "timing_evidence_missing"
    assert body["error_message"] == "Durable timing evidence is required for this workflow command."
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        plan_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.event_type == TaskEventType.PLAN_COMPLETED,
            )
        ).all()
    assert artifact.task_step == task_step_before
    assert plan_events == []


def test_terminal_initial_plan_accepts_reviewed_legacy_server_start(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command accepted legacy timing",
    )
    command_id = f"initial-accepted-legacy-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    payload["timer_events"] = []
    anchor = datetime.now(UTC) - timedelta(minutes=2)
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        artifact.timing_evidence_contract = (
            TaskTimingEvidenceContract.LEGACY_SERVER_START_ACCEPTED_V1
        )
        artifact.reason = "legacy_server_start_accepted"
        artifact.legacy_timing_accepted_at = anchor
        artifact.legacy_timing_acceptance_source = "migration"
        artifact.legacy_timing_acceptance_reason = (
            "legacy_server_start_accepted_by_compatibility_policy"
        )
        session.add(
            TaskEvent(
                task_id=task.id,
                task_work_artifact_id=artifact.id,
                actor_user_id=artifact.owner_user_id,
                event_type=TaskEventType.TASK_STARTED,
                occurred_at=anchor,
                server_received_at=anchor,
            )
        )
        session.add(artifact)
        session.commit()

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    timing_evidence = body["result_json"]["current_work_artifact"]["timing_evidence"]
    assert timing_evidence["status"] == "satisfied"
    assert timing_evidence["source"] == "legacy_server_start_accepted_v1"
    assert timing_evidence["has_client_authored_task_started"] is False
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        assert (
            artifact.timing_evidence_contract
            == TaskTimingEvidenceContract.LEGACY_SERVER_START_ACCEPTED_V1
        )
        assert artifact.initial_plan_raw_elapsed_seconds > 0


def test_terminal_initial_plan_client_forged_degraded_flag_without_diagnostics_rejected(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command forged degraded flag",
    )
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=f"initial-forged-degraded-{uuid4()}",
    )
    payload["timer_events"] = []
    payload["timing_evidence_degraded"] = True
    payload["timing_degradation_reason"] = "timer_flush_failed"

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "timing_evidence_missing"
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        issue = session.exec(
            select(TaskTimingEvidenceIssue).where(TaskTimingEvidenceIssue.task_id == task.id)
        ).first()
        command = session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == payload["command_id"],
            )
        ).one()

    assert issue is None
    assert command.request_material_json["timing_evidence_degraded"] is False
    assert command.request_material_json["timing_degradation_reason"] is None


def test_terminal_initial_plan_degraded_timing_persists_issue_idempotently(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command degraded timing",
    )
    command_id = f"initial-degraded-timing-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    payload["timer_events"] = []
    payload["malformed_timer_diagnostics"] = [
        {
            "code": "timer_flush_failed",
            "event_type": "TASK_STARTED",
            "client_event_id": "raw-diagnostic-client-event",
            "detail": "local timer events could not be serialized",
        }
    ]

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["result_json"]["next_view"] == "chat_ehr_chart_review"
    timing_evidence = body["result_json"]["current_work_artifact"]["timing_evidence"]
    assert timing_evidence["status"] == "degraded"
    assert timing_evidence["source"] == "degraded_issue"
    assert timing_evidence["reason_code"] == "timing_evidence_degraded"

    retry_response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert retry_response.status_code == 200, retry_response.text
    assert retry_response.json()["status"] == "completed"
    assert retry_response.json()["id"] == body["id"]

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        command = session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
        ).one()
        issues = session.exec(
            select(TaskTimingEvidenceIssue).where(
                TaskTimingEvidenceIssue.task_id == task.id,
                TaskTimingEvidenceIssue.command_id == command_id,
            )
        ).all()
        started_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.event_type == TaskEventType.TASK_STARTED,
            )
        ).all()

    assert artifact.task_step == TaskStep.CHAT_EHR_CHART_REVIEW
    assert len(issues) == 1
    assert issues[0].task_work_artifact_id == artifact.id
    assert issues[0].actor_user_id == artifact.owner_user_id
    assert issues[0].command_type == "ANES_A_INITIAL_PLAN_COMPLETE"
    assert issues[0].timing_phase == "initial_plan"
    assert issues[0].reason == "timer_flush_failed"
    assert issues[0].diagnostic_counts_json == {
        "total": 1,
        "by_code": {"timer_flush_failed": 1},
        "by_event_type": {"TASK_STARTED": 1},
    }
    assert issues[0].diagnostics_json == [
        {
            "code": "timer_flush_failed",
            "event_type": "TASK_STARTED",
        }
    ]
    assert started_events == []
    assert command.request_material_json["timing_evidence_degraded"] is True
    assert command.request_material_json["timing_degradation_reason"] == "timer_flush_failed"
    assert command.request_material_json["malformed_timer_diagnostics"] == [
        {
            "code": "timer_flush_failed",
            "event_type": "TASK_STARTED",
        }
    ]
    assert "raw-diagnostic-client-event" not in str(command.request_material_json)


def test_terminal_initial_plan_degraded_timing_records_issue_with_valid_start(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command degraded valid start",
    )
    command_id = f"initial-degraded-with-start-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    payload["timing_evidence_degraded"] = False
    payload["malformed_timer_diagnostics"] = [
        {
            "code": "timer_event_queue_corrupt",
            "client_event_id": "malformed-local-row",
            "client_sequence": 42,
            "detail": "patient name or other unsafe client text must not persist",
        }
    ]

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        command = session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
        ).one()
        issues = session.exec(
            select(TaskTimingEvidenceIssue).where(
                TaskTimingEvidenceIssue.task_id == task.id,
                TaskTimingEvidenceIssue.command_id == command_id,
            )
        ).all()
        started_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.event_type == TaskEventType.TASK_STARTED,
            )
        ).all()

    assert len(started_events) == 1
    assert len(issues) == 1
    assert issues[0].timing_phase == "initial_plan"
    assert issues[0].reason == "malformed_same_scope_timer_evidence"
    assert issues[0].diagnostic_counts_json == {
        "total": 1,
        "by_code": {"timer_event_queue_corrupt": 1},
        "by_event_type": {},
    }
    assert issues[0].diagnostics_json == [
        {
            "code": "timer_event_queue_corrupt",
            "client_sequence": 42,
        }
    ]
    assert "malformed-local-row" not in str(issues[0].diagnostics_json)
    assert command.request_material_json["timing_evidence_degraded"] is True
    assert command.request_material_json["malformed_timer_diagnostics"] == [
        {
            "code": "timer_event_queue_corrupt",
            "client_sequence": 42,
        }
    ]
    assert "malformed-local-row" not in str(
        command.request_material_json["malformed_timer_diagnostics"]
    )


def test_terminal_initial_plan_degraded_timing_rejects_free_text_reason(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command degraded unsafe reason",
    )
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=f"initial-degraded-unsafe-reason-{uuid4()}",
    )
    payload["timer_events"] = []
    payload["timing_evidence_degraded"] = True
    payload["timing_degradation_reason"] = "patient-specific unsafe free text"
    payload["malformed_timer_diagnostics"] = [{"code": "timer_flush_failed"}]

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 422, response.text


def test_terminal_initial_plan_degraded_timing_drops_unknown_diagnostic_event_type(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command degraded unknown diagnostic event type",
    )
    command_id = f"initial-degraded-unknown-event-type-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    payload["timer_events"] = []
    payload["malformed_timer_diagnostics"] = [
        {
            "code": "timer_flush_failed",
            "event_type": "unknown-client-event",
            "client_sequence": True,
            "client_event_id": "unsafe-client-event-id",
        }
    ]

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        issue = session.exec(
            select(TaskTimingEvidenceIssue).where(
                TaskTimingEvidenceIssue.task_id == task.id,
                TaskTimingEvidenceIssue.command_id == command_id,
            )
        ).one()
        command = session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
        ).one()

    assert issue.diagnostics_json == [{"code": "timer_flush_failed"}]
    assert issue.diagnostic_counts_json == {
        "total": 1,
        "by_code": {"timer_flush_failed": 1},
        "by_event_type": {},
    }
    assert command.request_material_json["malformed_timer_diagnostics"] == [
        {"code": "timer_flush_failed"}
    ]
    assert "unknown-client-event" not in str(command.request_material_json)
    assert "unsafe-client-event-id" not in str(command.request_material_json)


def test_terminal_degraded_timing_does_not_bypass_malformed_timer_events(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command degraded malformed timer",
    )
    command_id = f"initial-degraded-malformed-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    payload["timer_events"][0]["task_work_artifact_id"] = str(uuid4())
    payload["timing_evidence_degraded"] = True
    payload["timing_degradation_reason"] = "timer_flush_failed"
    payload["malformed_timer_diagnostics"] = [{"code": "timer_flush_failed"}]

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        task_step_before = artifact.task_step

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "conflict"
    assert "timer event does not match expected work artifact" in body["error_message"]
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        issue = session.exec(
            select(TaskTimingEvidenceIssue).where(
                TaskTimingEvidenceIssue.task_id == task.id,
                TaskTimingEvidenceIssue.command_id == command_id,
            )
        ).first()
    assert artifact.task_step == task_step_before
    assert issue is None


def test_terminal_workflow_command_records_unknown_artifact_rejection(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command unknown artifact",
    )
    command_id = f"unknown-artifact-{uuid4()}"
    unknown_artifact_id = str(uuid4())
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    payload["expected_task_work_artifact_id"] = unknown_artifact_id
    payload["lease_identity"] = {
        **payload["lease_identity"],
        "task_work_artifact_id": unknown_artifact_id,
    }
    payload["timer_events"] = []

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] is not None
    assert body["status"] == "rejected"
    assert body["error_code"] == "not_found"
    assert body["error_message"] == "Task work artifact not found."

    status_response = client.get(f"/api/tasks/{task_id}/workflow-command/{command_id}")
    assert status_response.status_code == 200, status_response.text
    assert status_response.json()["status"] == "rejected"

    mismatch_payload = {**payload, "plan_text": "Changed plan with same missing artifact command"}
    mismatch_response = client.post(f"/api/tasks/{task_id}/workflow-command", json=mismatch_payload)
    assert mismatch_response.status_code == 200, mismatch_response.text
    assert mismatch_response.json()["status"] == "rejected"
    assert mismatch_response.json()["error_code"] == "idempotency_payload_mismatch"

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        command = session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
        ).one()
        assert command.expected_task_work_artifact_id is None
        assert command.status == "rejected"


def test_terminal_workflow_command_records_wrong_task_artifact_rejection(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command wrong task artifact",
    )
    _other_case_id, other_task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command other task artifact",
    )
    command_id = f"wrong-task-artifact-{uuid4()}"
    other_lease_identity = _acquire_task_edit_lease(client, app, other_task_id)
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    payload["expected_task_work_artifact_id"] = other_lease_identity["task_work_artifact_id"]
    payload["lease_identity"] = {
        **payload["lease_identity"],
        "task_work_artifact_id": other_lease_identity["task_work_artifact_id"],
    }
    payload["timer_events"] = []

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] is not None
    assert body["status"] == "rejected"
    assert body["error_code"] == "not_found"
    assert body["error_message"] == "Task work artifact not found."

    status_response = client.get(f"/api/tasks/{task_id}/workflow-command/{command_id}")
    assert status_response.status_code == 200, status_response.text
    assert status_response.json()["status"] == "rejected"

    mismatch_payload = {**payload, "plan_text": "Changed plan with same wrong artifact command"}
    mismatch_response = client.post(f"/api/tasks/{task_id}/workflow-command", json=mismatch_payload)
    assert mismatch_response.status_code == 200, mismatch_response.text
    assert mismatch_response.json()["status"] == "rejected"
    assert mismatch_response.json()["error_code"] == "idempotency_payload_mismatch"

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        other_task = _task_record(session, other_task_id)
        command = session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
        ).one()
        assert command.expected_task_work_artifact_id is None
        assert command.status == "rejected"
        assert (
            session.exec(
                select(TerminalWorkflowCommand).where(
                    TerminalWorkflowCommand.task_id == other_task.id,
                    TerminalWorkflowCommand.command_id == command_id,
                )
            ).first()
            is None
        )


def test_terminal_workflow_command_payload_mismatch_returns_rejection_without_reexecution(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(app, client, procedure_name="Command mismatch")
    command_id = f"initial-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"

    mismatch_payload = {**payload, "plan_text": "Different plan with same command id"}
    mismatch_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=mismatch_payload,
    )
    assert mismatch_response.status_code == 200, mismatch_response.text
    mismatch_body = mismatch_response.json()
    assert mismatch_body["status"] == "rejected"
    assert mismatch_body["error_code"] == "idempotency_payload_mismatch"

    status_response = client.get(f"/api/tasks/{task_id}/workflow-command/{command_id}")
    assert status_response.status_code == 200, status_response.text
    assert status_response.json()["status"] == "completed"

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        assert (
            len(
                session.exec(
                    select(TerminalWorkflowCommand).where(
                        TerminalWorkflowCommand.task_id == task.id,
                        TerminalWorkflowCommand.command_id == command_id,
                    )
                ).all()
            )
            == 1
        )


def test_terminal_workflow_command_rejection_status_survives_for_get(app_client) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(app, client, procedure_name="Command rejection")
    command_id = f"stale-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    payload["lease_identity"] = {
        **payload["lease_identity"],
        "task_work_artifact_id": str(uuid4()),
    }

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "conflict"
    assert "does not match the active edit lease" in body["error_message"]

    status_response = client.get(f"/api/tasks/{task_id}/workflow-command/{command_id}")
    assert status_response.status_code == 200, status_response.text
    status_body = status_response.json()
    assert status_body["status"] == "rejected"
    assert status_body["error_code"] == "conflict"


def test_terminal_workflow_command_treats_expected_draft_version_as_audit_only(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command stale draft",
    )
    command_id = f"stale-draft-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    payload["expected_draft_version"] = _task_draft_version(app, task_id) + 1

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["error_code"] is None

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        command = session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
        ).one()
        assert command.expected_draft_version == payload["expected_draft_version"]
        assert artifact.task_step == TaskStep.CHAT_EHR_CHART_REVIEW


def test_terminal_initial_plan_requires_request_manual_chart_review(app_client) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(
        app,
        client,
        procedure_name="Command manual required",
    )
    draft_lease_identity = _acquire_task_edit_lease(client, app, task_id)
    draft_response = client.post(
        f"/api/tasks/{task_id}/draft",
        json={
            "lease_identity": draft_lease_identity,
            "draft_version": _task_draft_version(app, task_id),
            "base_final_version": _task_final_version(app, task_id),
            "form_json": {"manual_chart_review": _manual_chart_review_payload()},
            "plan_text": "Draft plan with manual chart review",
            "questionnaire_json": {},
        },
    )
    assert draft_response.status_code == 200, draft_response.text

    command_id = f"manual-required-{uuid4()}"
    payload = _initial_plan_command_payload(
        app,
        client,
        task_id=task_id,
        command_id=command_id,
    )
    payload["form_json"] = {}

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "conflict"
    assert body["error_message"] == "Manual Chart Review payload is required."

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        command = session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
        ).one()
        assert command.status == "rejected"
        assert artifact.task_step == TaskStep.MANUAL_CHART_REVIEW


def test_secondary_reviewer_eligibility_terminal_command_is_idempotent(app_client) -> None:
    app, client, _settings = app_client
    _case_id, task_id, reviewer_username = _prepare_secondary_task_for_command(
        app,
        client,
        block_slug="block-terminal-command-reviewer-eligibility",
        patient_mrn="CMD-ELIG-001",
        procedure_name="Terminal command reviewer eligibility",
    )
    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    command_id = f"eligibility-{uuid4()}"
    payload = _decision_command_payload(
        app,
        client,
        task_id=task_id,
        command_type="ANES_B_REVIEWER_ELIGIBILITY_DECISION",
        decision="attested_eligible",
        command_id=command_id,
    )

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["result_json"]["reviewer_eligibility_status"] == "attested_eligible"
    assert body["result_json"]["task_released"] is False

    duplicate_response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert duplicate_response.status_code == 200, duplicate_response.text
    assert duplicate_response.json()["id"] == body["id"]
    assert duplicate_response.json()["status"] == "completed"

    status_response = client.get(f"/api/tasks/{task_id}/workflow-command/{command_id}")
    assert status_response.status_code == 200, status_response.text
    assert status_response.json()["status"] == "completed"

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        command = session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
        ).one()
        assert command.timer_snapshot_json == {
            "raw_elapsed_seconds": 9,
            "system_active_seconds": 6,
        }
        queued_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.client_id == "pytest-decision-command",
            )
        ).all()
        assert {event.client_event_id for event in queued_events} == {
            f"{command_id}-started",
            f"{command_id}-heartbeat",
        }


def test_terminal_secondary_plan_complete_requires_client_authored_timing(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id, reviewer_username = _prepare_secondary_task_for_command(
        app,
        client,
        block_slug="block-terminal-plan-no-client-timing",
        patient_mrn="CMD-PLAN-NO-TIMING-001",
        procedure_name="Terminal command secondary plan no timing",
    )
    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    eligibility_payload = _decision_command_payload(
        app,
        client,
        task_id=task_id,
        command_type="ANES_B_REVIEWER_ELIGIBILITY_DECISION",
        decision="attested_eligible",
    )
    eligibility_payload["timer_events"] = []
    eligibility_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=eligibility_payload,
    )
    assert eligibility_response.status_code == 200, eligibility_response.text
    assert eligibility_response.json()["status"] == "completed"

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        assert artifact.started_at is None

    response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_PLAN_COMPLETE",
        plan_text="Secondary plan without client-authored timing",
        timer_events=[],
        expect_completed=False,
    )

    body = response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "timing_evidence_missing"
    assert body["error_message"] == "Durable timing evidence is required for this workflow command."
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        task_events = session.exec(select(TaskEvent).where(TaskEvent.task_id == task.id)).all()
    assert artifact.started_at is None
    assert artifact.plan_completed_at is None
    assert TaskEventType.TASK_STARTED not in {event.event_type for event in task_events}
    assert TaskEventType.PLAN_COMPLETED not in {event.event_type for event in task_events}


def test_terminal_timer_bundle_accepts_exact_duplicate_recorded_by_activity(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id, reviewer_username = _prepare_secondary_task_for_command(
        app,
        client,
        block_slug="block-terminal-activity-duplicate-timer",
        patient_mrn="CMD-TIMER-DUP-001",
        procedure_name="Terminal command duplicate timer",
    )
    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    eligibility_payload = _decision_command_payload(
        app,
        client,
        task_id=task_id,
        command_type="ANES_B_REVIEWER_ELIGIBILITY_DECISION",
        decision="attested_eligible",
    )
    eligibility_payload["timer_events"] = []
    eligibility_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=eligibility_payload,
    )
    assert eligibility_response.status_code == 200, eligibility_response.text
    assert eligibility_response.json()["status"] == "completed"

    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    anchor = datetime.now(UTC) - timedelta(seconds=20)
    timer_event = {
        "event_type": "TASK_STARTED",
        "task_work_artifact_id": lease_identity["task_work_artifact_id"],
        "raw_elapsed_seconds": 0,
        "system_active_seconds": 0,
        "metadata": {"source": "cross-surface-idempotency"},
        "activity_id": str(uuid4()),
        "client_event_id": "cross-surface-start",
        "client_id": "pytest-cross-surface",
        "client_session_id": "pytest-cross-surface-session",
        "client_sequence": 1,
        "client_occurred_at": anchor.isoformat().replace("+00:00", "Z"),
        "client_sent_at": (anchor + timedelta(seconds=1)).isoformat().replace("+00:00", "Z"),
    }
    activity_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json={
            **timer_event,
            "lease_identity": lease_identity,
        },
    )
    assert activity_response.status_code == 200, activity_response.text

    response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_PLAN_COMPLETE",
        plan_text="Secondary plan with duplicate terminal timer bundle",
        timer_events=[timer_event],
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        duplicate_key_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.client_event_id == "cross-surface-start",
            )
        ).all()
        artifact = _task_work_artifact_record(session, task)

    assert len(duplicate_key_events) == 1
    assert duplicate_key_events[0].payload_json["source"] == "active_activity"
    assert artifact.plan_completed_at is not None


def test_terminal_timer_bundle_duplicate_start_does_not_reproject_engagement(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id, reviewer_username = _prepare_secondary_task_for_command(
        app,
        client,
        block_slug="block-terminal-duplicate-start-no-project",
        patient_mrn="CMD-TIMER-DUP-START",
        procedure_name="Terminal duplicate start projection",
    )
    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    anchor = datetime.now(UTC) - timedelta(seconds=30)
    started_event = {
        "event_type": "TASK_STARTED",
        "task_work_artifact_id": lease_identity["task_work_artifact_id"],
        "raw_elapsed_seconds": 0,
        "system_active_seconds": 0,
        "activity_id": str(uuid4()),
        "client_event_id": "terminal-duplicate-start-no-project",
        "client_id": "pytest-terminal-duplicate-start",
        "client_session_id": "pytest-terminal-duplicate-start-session",
        "client_sequence": 1,
        "client_occurred_at": anchor.isoformat().replace("+00:00", "Z"),
        "client_sent_at": (anchor + timedelta(seconds=1)).isoformat().replace("+00:00", "Z"),
    }
    start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json={**started_event, "lease_identity": lease_identity},
    )
    assert start_response.status_code == 200, start_response.text
    pause_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_PAUSED",
                "raw_elapsed_seconds": 20,
                "system_active_seconds": 15,
                "client_event_id": "terminal-duplicate-start-pause",
                "client_id": "pytest-terminal-duplicate-start",
                "client_session_id": "pytest-terminal-duplicate-start-session",
                "client_sequence": 2,
                "client_occurred_at": (anchor + timedelta(seconds=20))
                .isoformat()
                .replace("+00:00", "Z"),
                "client_sent_at": (anchor + timedelta(seconds=21))
                .isoformat()
                .replace("+00:00", "Z"),
            },
        ),
    )
    assert pause_response.status_code == 200, pause_response.text

    payload = _decision_command_payload(
        app,
        client,
        task_id=task_id,
        command_type="ANES_B_REVIEWER_ELIGIBILITY_DECISION",
        decision="attested_eligible",
    )
    payload["timer_events"] = [started_event]
    command_response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert command_response.status_code == 200, command_response.text
    assert command_response.json()["status"] == "completed"

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        duplicate_key_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.client_event_id == "terminal-duplicate-start-no-project",
            )
        ).all()

    assert len(duplicate_key_events) == 1
    assert artifact.timer_state == TaskTimerState.PAUSED


def test_terminal_timer_bundle_binds_equivalent_alias_for_legacy_activity_event(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id, reviewer_username = _prepare_secondary_task_for_command(
        app,
        client,
        block_slug="block-terminal-alias-backfill",
        patient_mrn="CMD-TIMER-ALIAS-001",
        procedure_name="Terminal command alias backfill",
    )
    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    eligibility_payload = _decision_command_payload(
        app,
        client,
        task_id=task_id,
        command_type="ANES_B_REVIEWER_ELIGIBILITY_DECISION",
        decision="attested_eligible",
    )
    eligibility_payload["timer_events"] = []
    eligibility_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=eligibility_payload,
    )
    assert eligibility_response.status_code == 200, eligibility_response.text
    assert eligibility_response.json()["status"] == "completed"

    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    artifact_id = lease_identity["task_work_artifact_id"]
    anchor = datetime.now(UTC) - timedelta(seconds=30)
    start_event = {
        "event_type": "TASK_STARTED",
        "task_work_artifact_id": artifact_id,
        "raw_elapsed_seconds": 0,
        "system_active_seconds": 0,
        "metadata": {"source": "terminal-alias-start"},
        "client_event_id": "terminal-alias-start",
        "client_id": "pytest-terminal-alias",
        "client_session_id": "pytest-terminal-alias-session",
        "client_sequence": 1,
        "client_occurred_at": anchor.isoformat().replace("+00:00", "Z"),
        "client_sent_at": (anchor + timedelta(seconds=1)).isoformat().replace("+00:00", "Z"),
    }
    start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json={**start_event, "lease_identity": lease_identity},
    )
    assert start_response.status_code == 200, start_response.text

    heartbeat_activity_id = str(uuid4())
    heartbeat_client_event_id = "terminal-heartbeat-canonical"
    heartbeat_event = {
        "event_type": "TASK_HEARTBEAT",
        "task_work_artifact_id": artifact_id,
        "raw_elapsed_seconds": 20,
        "system_active_seconds": 15,
        "metadata": {"source": "terminal-alias-heartbeat"},
        "activity_id": heartbeat_activity_id,
        "client_id": "pytest-terminal-alias",
        "client_session_id": "pytest-terminal-alias-session",
        "client_sequence": 2,
        "client_occurred_at": (anchor + timedelta(seconds=20)).isoformat().replace("+00:00", "Z"),
        "client_sent_at": (anchor + timedelta(seconds=21)).isoformat().replace("+00:00", "Z"),
    }
    heartbeat_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json={**heartbeat_event, "lease_identity": lease_identity},
    )
    assert heartbeat_response.status_code == 200, heartbeat_response.text

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        heartbeat_row = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.activity_id == UUID(heartbeat_activity_id),
            )
        ).one()
        heartbeat_row.client_event_id = None
        session.add(heartbeat_row)
        session.commit()

    response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_PLAN_COMPLETE",
        plan_text="Secondary plan with terminal alias backfill",
        timer_events=[{**heartbeat_event, "client_event_id": heartbeat_client_event_id}],
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        heartbeat_rows = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.activity_id == UUID(heartbeat_activity_id),
            )
        ).all()

    assert len(heartbeat_rows) == 1
    assert heartbeat_rows[0].client_event_id == heartbeat_client_event_id
    assert heartbeat_rows[0].payload_json["source"] == "active_activity"


def test_terminal_submit_rejects_prior_actor_timing_after_same_artifact_reassignment(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id, reviewer_username = _prepare_secondary_task_for_command(
        app,
        client,
        block_slug="block-terminal-actor-scoped-timing",
        patient_mrn="CMD-ACTOR-TIMER-001",
        procedure_name="Terminal command actor timing",
    )
    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    eligibility_payload = _decision_command_payload(
        app,
        client,
        task_id=task_id,
        command_type="ANES_B_REVIEWER_ELIGIBILITY_DECISION",
        decision="attested_eligible",
    )
    eligibility_payload["timer_events"] = []
    eligibility_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=eligibility_payload,
    )
    assert eligibility_response.status_code == 200, eligibility_response.text
    assert eligibility_response.json()["status"] == "completed"

    plan_response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_PLAN_COMPLETE",
        plan_text="Prior reviewer secondary plan",
    )
    assert plan_response.json()["status"] == "completed"

    replacement_username = _force_reassign_current_artifact_for_terminal_test(
        app,
        task_id=task_id,
    )
    _login(
        client,
        username=replacement_username,
        password=_reviewer_password(replacement_username),
    )
    replacement_start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 1,
                "system_active_seconds": 1,
                "metadata": {"source": "replacement-start"},
            },
        ),
    )
    assert replacement_start_response.status_code == 200, replacement_start_response.text
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        replacement = session.exec(select(User).where(User.username == replacement_username)).one()
        replacement_starts = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.actor_user_id == replacement.id,
                TaskEvent.event_type == TaskEventType.TASK_STARTED,
            )
        ).all()
    assert len(replacement_starts) == 1

    submit_response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_SUBMIT",
        expected_draft_version="current",
        plan_text="Prior reviewer secondary plan",
        questionnaire_json=_utility_questionnaire_payload(),
        timer_events=[],
        expect_completed=False,
    )
    body = submit_response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "timing_evidence_missing"
    assert body["error_message"] == "Durable timing evidence is required for this workflow command."


def test_assignment_concern_release_terminal_command_shares_idempotency(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-terminal-command-assignment-concern",
        patient_mrn="CMD-CONCERN-001",
        procedure_name="Terminal command assignment concern",
    )
    reviewer_user_id = _user_id_for_username(app, reviewer_username)

    _login(client, username="admin", password="admin-password")
    add_participant_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(reviewer_user_id)},
    )
    assert add_participant_response.status_code == 200, add_participant_response.text

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    command_id = f"concern-{uuid4()}"
    payload = _decision_command_payload(
        app,
        client,
        task_id=task_id,
        command_type="ANES_B_ASSIGNMENT_CONCERN_RESPONSE",
        decision="confirm_concern",
        reason="Reviewer confirmed prior patient care.",
        command_id=command_id,
    )

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["result_json"]["task_released"] is True
    assert (
        body["result_json"]["concern"]["status"]
        == ReviewerAssignmentConcernStatus.REVIEWER_CONFIRMED_CONCERN
    )

    duplicate_response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert duplicate_response.status_code == 200, duplicate_response.text
    assert duplicate_response.json()["id"] == body["id"]
    assert duplicate_response.json()["status"] == "completed"

    mismatch_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json={**payload, "reason": "Different concern reason."},
    )
    assert mismatch_response.status_code == 200, mismatch_response.text
    assert mismatch_response.json()["status"] == "rejected"
    assert mismatch_response.json()["error_code"] == "idempotency_payload_mismatch"

    status_response = client.get(f"/api/tasks/{task_id}/workflow-command/{command_id}")
    assert status_response.status_code == 200, status_response.text
    assert status_response.json()["status"] == "completed"

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        command_rows = session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
        ).all()
        assert len(command_rows) == 1
        concern = session.exec(
            select(ReviewerAssignmentConcern).where(ReviewerAssignmentConcern.task_id == task.id)
        ).one()
        assert concern.status == ReviewerAssignmentConcernStatus.REVIEWER_CONFIRMED_CONCERN
        participant = session.exec(
            select(CaseParticipant).where(
                CaseParticipant.case_id == _case_uuid(session, case_id),
                CaseParticipant.user_id == reviewer_user_id,
            )
        ).one()
        assert participant.removed_at is None
