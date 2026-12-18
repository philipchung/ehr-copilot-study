# ruff: noqa: F403,F405

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event, Lock
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlmodel import select
from study_app.models import (
    CaseArtifact,
    StudyRole,
    TaskEvent,
    TaskEventType,
    TaskFinal,
    TaskStep,
    TaskTimerState,
    TaskWorkArtifactStatus,
    TerminalWorkflowCommand,
    TerminalWorkflowCommandStatus,
)
from study_app.services.task_timer_events import (
    compute_canonical_artifact_timing,
    record_artifact_timing_event,
)
from study_app.services.transitions import terminal_workflow_commands

from .api_helpers import *


def _response_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _create_anes_a_case(app, client, *, procedure_name: str) -> tuple[str, str]:
    _login(client, username="rater1", password="rater-password")
    response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn=f"INV-{uuid4().hex[:8]}",
            procedure_date="2030-03-16",
            surgical_specialty="General Surgery",
            procedure_name=procedure_name,
        ),
    )
    assert response.status_code == 201, response.text
    case_id = response.json()["id"]
    return case_id, _case_role_task_public_id(app, case_id=case_id, role=StudyRole.A)


def _timer_events(command_id: str, *, artifact_id: str, out_of_order: bool = False) -> list[dict]:
    anchor = datetime.now(UTC) - timedelta(seconds=30)
    events = [
        {
            "event_type": "TASK_STARTED",
            "task_work_artifact_id": artifact_id,
            "raw_elapsed_seconds": 0,
            "system_active_seconds": 0,
            "client_event_id": f"{command_id}-started",
            "client_id": f"pytest-invariants-{command_id}",
            "client_session_id": f"pytest-invariants-session-{command_id}",
            "client_sequence": 1,
            "client_occurred_at": anchor.isoformat().replace("+00:00", "Z"),
            "client_sent_at": (anchor + timedelta(seconds=20)).isoformat().replace("+00:00", "Z"),
        },
        {
            "event_type": "TASK_HEARTBEAT",
            "task_work_artifact_id": artifact_id,
            "raw_elapsed_seconds": 10,
            "system_active_seconds": 10,
            "client_event_id": f"{command_id}-heartbeat",
            "client_id": f"pytest-invariants-{command_id}",
            "client_session_id": f"pytest-invariants-session-{command_id}",
            "client_sequence": 2,
            "client_occurred_at": (anchor + timedelta(seconds=10))
            .isoformat()
            .replace("+00:00", "Z"),
            "client_sent_at": (anchor + timedelta(seconds=21)).isoformat().replace("+00:00", "Z"),
        },
    ]
    return list(reversed(events)) if out_of_order else events


def _initial_plan_payload(
    client,
    app,
    *,
    task_id: str,
    command_id: str,
    expected_draft_version: int | None = None,
    expected_final_version: int | str = "current",
    plan_text: str = "Invariant initial anesthetic plan",
    timer_events: list[dict] | None = None,
) -> dict:
    return _workflow_command_payload(
        client,
        app,
        task_id,
        command_id=command_id,
        command_type="ANES_A_INITIAL_PLAN_COMPLETE",
        expected_draft_version=expected_draft_version,
        expected_final_version=expected_final_version,
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        plan_text=plan_text,
        timer_events=timer_events,
        timer_snapshot={
            "raw_elapsed_seconds": 12,
            "system_active_seconds": 10,
        },
    )


def _submit_payload(
    client,
    app,
    *,
    task_id: str,
    command_id: str,
    plan_text: str = "Invariant submitted plan",
    timer_events: list[dict] | None = None,
) -> dict:
    return _workflow_command_payload(
        client,
        app,
        task_id,
        command_id=command_id,
        command_type="TASK_SUBMIT",
        expected_draft_version="current",
        expected_final_version="current",
        form_json={
            "manual_chart_review": _manual_chart_review_payload(),
            "chat_ehr_chart_review": _chat_ehr_payload(),
        },
        questionnaire_json=_utility_questionnaire_payload(),
        plan_text=plan_text,
        timer_events=timer_events,
        timer_snapshot={
            "raw_elapsed_seconds": 42,
            "system_active_seconds": 36,
        },
    )


def _set_current_artifact_state(
    app,
    task_id: str,
    *,
    draft_version: int | None = None,
    final_version: int | None = None,
    task_step: TaskStep | None = None,
    timer_state: TaskTimerState | None = None,
) -> None:
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        if draft_version is not None:
            artifact.draft_version = draft_version
        if final_version is not None:
            artifact.final_version = final_version
        if task_step is not None:
            artifact.task_step = task_step
        if timer_state is not None:
            artifact.timer_state = timer_state
        if task_step == TaskStep.UTILITY_QUESTIONNAIRE:
            existing_started = session.exec(
                select(TaskEvent.id)
                .where(
                    TaskEvent.task_work_artifact_id == artifact.id,
                    TaskEvent.event_type == TaskEventType.TASK_STARTED,
                )
                .limit(1)
            ).first()
            existing_plan_completed = session.exec(
                select(TaskEvent.id)
                .where(
                    TaskEvent.task_work_artifact_id == artifact.id,
                    TaskEvent.event_type == TaskEventType.PLAN_COMPLETED,
                )
                .limit(1)
            ).first()
            if existing_plan_completed is None:
                started_at = datetime.now(UTC) - timedelta(seconds=90)
                plan_completed_at = started_at + timedelta(seconds=30)
                artifact.started_at = artifact.started_at or started_at
                artifact.initial_plan_completed_at = (
                    artifact.initial_plan_completed_at or plan_completed_at
                )
                artifact.plan_completed_at = artifact.plan_completed_at or plan_completed_at
                if existing_started is None:
                    record_artifact_timing_event(
                        session,
                        task_id=task.id,
                        work_item=artifact,
                        event_type=TaskEventType.TASK_STARTED,
                        actor_user_id=task.assignee_user_id,
                        occurred_at=started_at,
                    )
                record_artifact_timing_event(
                    session,
                    task_id=task.id,
                    work_item=artifact,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    actor_user_id=task.assignee_user_id,
                    payload={"phase": "initial_plan"},
                    occurred_at=plan_completed_at,
                )
        session.add(artifact)
        session.commit()


def _task_state_snapshot(app, task_id: str) -> dict:
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        case = _case_record(session, task.case_id)
        case_artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).one()
        finals = session.exec(
            select(TaskFinal).where(TaskFinal.task_id == task.id).order_by(TaskFinal.final_version)
        ).all()
        events = session.exec(
            select(TaskEvent).where(TaskEvent.task_id == task.id).order_by(TaskEvent.occurred_at)
        ).all()
        return {
            "task": {
                "status": str(task.status),
                "current_work_artifact_id": str(task.current_work_artifact_id),
            },
            "artifact": {
                "status": str(artifact.status),
                "task_step": str(artifact.task_step),
                "timer_state": str(artifact.timer_state),
                "draft_version": artifact.draft_version,
                "final_version": artifact.final_version,
                "raw_elapsed_seconds": artifact.raw_elapsed_seconds,
                "system_active_seconds": artifact.system_active_seconds,
                "adjusted_active_seconds": artifact.adjusted_active_seconds,
                "initial_plan_raw_elapsed_seconds": artifact.initial_plan_raw_elapsed_seconds,
                "initial_plan_active_seconds": artifact.initial_plan_active_seconds,
                "plan_completion_raw_elapsed_seconds": artifact.plan_completion_raw_elapsed_seconds,
                "plan_completion_active_seconds": artifact.plan_completion_active_seconds,
                "milestone_timings_json": artifact.milestone_timings_json,
                "submitted_at": artifact.submitted_at,
                "locked_at": artifact.locked_at,
            },
            "case": {
                "status": str(case.status),
                "subset_selected": case.subset_selected,
            },
            "case_artifact": {
                "manual_chart_review_json": case_artifact.manual_chart_review_json,
                "chat_ehr_chart_review_raw_text": case_artifact.chat_ehr_chart_review_raw_text,
                "chat_ehr_chart_review_structured_json": (
                    case_artifact.chat_ehr_chart_review_structured_json
                ),
            },
            "finals": [
                {
                    "final_version": final.final_version,
                    "plan_text": final.plan_text,
                    "form_json": final.form_json,
                    "questionnaire_json": final.questionnaire_json,
                    "lock_reason": final.lock_reason,
                }
                for final in finals
            ],
            "events": [
                {
                    "event_type": str(event.event_type),
                    "client_event_id": event.client_event_id,
                    "client_id": event.client_id,
                    "task_work_artifact_id": str(event.task_work_artifact_id),
                }
                for event in events
            ],
        }


def _command_rows(app, task_id: str, command_id: str) -> list[TerminalWorkflowCommand]:
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        return session.exec(
            select(TerminalWorkflowCommand).where(
                TerminalWorkflowCommand.task_id == task.id,
                TerminalWorkflowCommand.command_id == command_id,
            )
        ).all()


def _assert_no_stuck_command(app, task_id: str, command_id: str) -> None:
    statuses = {
        TerminalWorkflowCommandStatus(str(command.status))
        for command in _command_rows(app, task_id, command_id)
    }
    assert TerminalWorkflowCommandStatus.RECEIVED not in statuses
    assert TerminalWorkflowCommandStatus.RUNNING not in statuses


def _event_count_for_client(app, task_id: str, client_id: str) -> int:
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        return len(
            session.exec(
                select(TaskEvent).where(
                    TaskEvent.task_id == task.id,
                    TaskEvent.client_id == client_id,
                )
            ).all()
        )


def _post_workflow_command_in_new_session(app, task_id: str, payload: dict) -> dict:
    thread_client = TestClient(app)
    try:
        _login(thread_client, username="rater1", password="rater-password")
        response = thread_client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
        return {
            "status_code": response.status_code,
            "text": response.text,
            "json": response.json(),
        }
    finally:
        thread_client.close()


def _assert_single_completed_submit_side_effects(
    app,
    *,
    task_id: str,
    command_id: str,
    client_id: str,
    plan_text: str,
) -> dict:
    rows = _command_rows(app, task_id, command_id)
    assert len(rows) == 1
    assert (
        TerminalWorkflowCommandStatus(str(rows[0].status))
        == TerminalWorkflowCommandStatus.COMPLETED
    )
    _assert_no_stuck_command(app, task_id, command_id)

    snapshot = _task_state_snapshot(app, task_id)
    assert snapshot["artifact"]["final_version"] == 1
    assert [final["final_version"] for final in snapshot["finals"]] == [1]
    assert snapshot["finals"][0]["plan_text"] == plan_text
    assert _event_count_for_client(app, task_id, client_id) == 2
    assert len(snapshot["events"]) == len(
        {
            (
                event["event_type"],
                event["client_event_id"],
                event["client_id"],
                event["task_work_artifact_id"],
            )
            for event in snapshot["events"]
        }
    )
    return snapshot


def test_stale_expected_draft_version_does_not_block_terminal_command(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(app, client, procedure_name="Stale draft invariant")
    _set_current_artifact_state(
        app,
        task_id,
        draft_version=1,
        timer_state=TaskTimerState.RUNNING,
    )
    command_id = f"stale-draft-{uuid4()}"
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    payload = _initial_plan_payload(
        client,
        app,
        task_id=task_id,
        command_id=command_id,
        expected_draft_version=0,
        timer_events=_timer_events(command_id, artifact_id=lease_identity["task_work_artifact_id"]),
    )
    payload["lease_identity"] = lease_identity
    payload["expected_task_work_artifact_id"] = lease_identity["task_work_artifact_id"]

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["error_code"] is None
    after = _task_state_snapshot(app, task_id)
    assert after["artifact"]["task_step"] == str(TaskStep.CHAT_EHR_CHART_REVIEW)
    assert after["case_artifact"]["manual_chart_review_json"] == _manual_chart_review_payload()
    rows = _command_rows(app, task_id, command_id)
    assert len(rows) == 1
    assert rows[0].expected_draft_version == 0
    _assert_no_stuck_command(app, task_id, command_id)


def test_stale_expected_final_version_rejects_terminal_command_without_mutation(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(app, client, procedure_name="Stale final invariant")
    _set_current_artifact_state(
        app,
        task_id,
        final_version=1,
        timer_state=TaskTimerState.RUNNING,
    )
    command_id = f"stale-final-{uuid4()}"
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    payload = _initial_plan_payload(
        client,
        app,
        task_id=task_id,
        command_id=command_id,
        expected_draft_version="current",
        expected_final_version=0,
        timer_events=_timer_events(command_id, artifact_id=lease_identity["task_work_artifact_id"]),
    )
    payload["lease_identity"] = lease_identity
    payload["expected_task_work_artifact_id"] = lease_identity["task_work_artifact_id"]
    before = _task_state_snapshot(app, task_id)

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "conflict"
    assert "Base final version conflict" in body["error_message"]
    assert _task_state_snapshot(app, task_id) == before
    _assert_no_stuck_command(app, task_id, command_id)


def test_terminal_submit_requires_durable_timing_evidence(app_client) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(app, client, procedure_name="Submit no timing")
    _set_current_artifact_state(
        app,
        task_id,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        timer_state=TaskTimerState.RUNNING,
    )
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        for event in session.exec(select(TaskEvent).where(TaskEvent.task_id == task.id)).all():
            session.delete(event)
        session.commit()
    command_id = f"submit-no-timing-{uuid4()}"
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    payload = _submit_payload(
        client,
        app,
        task_id=task_id,
        command_id=command_id,
        timer_events=[],
    )
    assert payload["timer_events"] == []
    payload["lease_identity"] = lease_identity
    payload["expected_task_work_artifact_id"] = lease_identity["task_work_artifact_id"]
    before = _task_state_snapshot(app, task_id)

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "timing_evidence_missing"
    assert body["error_message"] == "Durable timing evidence is required for this workflow command."
    assert _task_state_snapshot(app, task_id) == before
    _assert_no_stuck_command(app, task_id, command_id)


def test_duplicate_terminal_submit_is_idempotent_without_double_final_or_timer_events(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(app, client, procedure_name="Submit idempotent")
    _set_current_artifact_state(
        app,
        task_id,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        timer_state=TaskTimerState.RUNNING,
    )
    command_id = f"submit-{uuid4()}"
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    client_id = f"pytest-invariants-{command_id}"
    payload = _submit_payload(
        client,
        app,
        task_id=task_id,
        command_id=command_id,
        timer_events=_timer_events(command_id, artifact_id=lease_identity["task_work_artifact_id"]),
    )
    payload["lease_identity"] = lease_identity
    payload["expected_task_work_artifact_id"] = lease_identity["task_work_artifact_id"]

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    after_first = _task_state_snapshot(app, task_id)
    assert after_first["artifact"]["final_version"] == 1
    assert [final["final_version"] for final in after_first["finals"]] == [1]
    assert _event_count_for_client(app, task_id, client_id) == 2

    duplicate_response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert duplicate_response.status_code == 200, duplicate_response.text
    duplicate_body = duplicate_response.json()
    assert duplicate_body["status"] == "completed"
    assert duplicate_body["id"] == body["id"]
    assert _task_state_snapshot(app, task_id) == after_first
    assert _event_count_for_client(app, task_id, client_id) == 2
    _assert_no_stuck_command(app, task_id, command_id)


def test_duplicate_terminal_submit_while_running_reuses_command_without_double_final_or_events(
    app_client,
    monkeypatch,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(app, client, procedure_name="Submit running duplicate")
    _set_current_artifact_state(
        app,
        task_id,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        timer_state=TaskTimerState.RUNNING,
    )
    command_id = f"submit-running-{uuid4()}"
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    client_id = f"pytest-invariants-{command_id}"
    plan_text = "Concurrent submitted plan"
    payload = _submit_payload(
        client,
        app,
        task_id=task_id,
        command_id=command_id,
        plan_text=plan_text,
        timer_events=_timer_events(command_id, artifact_id=lease_identity["task_work_artifact_id"]),
    )
    payload["lease_identity"] = lease_identity
    payload["expected_task_work_artifact_id"] = lease_identity["task_work_artifact_id"]

    original_execute = terminal_workflow_commands._execute_terminal_workflow_transition
    first_command_running = Event()
    release_first_command = Event()
    pause_lock = Lock()
    pause_first = {"value": True}

    def pause_first_running_command(*args, **kwargs):
        should_pause = False
        with pause_lock:
            if pause_first["value"]:
                pause_first["value"] = False
                should_pause = True
        if should_pause:
            first_command_running.set()
            assert release_first_command.wait(timeout=10)
        return original_execute(*args, **kwargs)

    monkeypatch.setattr(
        terminal_workflow_commands,
        "_execute_terminal_workflow_transition",
        pause_first_running_command,
    )

    with ThreadPoolExecutor(max_workers=2) as executor:
        first_future = executor.submit(_post_workflow_command_in_new_session, app, task_id, payload)
        first_started = first_command_running.wait(timeout=10)
        if not first_started:
            release_first_command.set()
        assert first_started

        rows = _command_rows(app, task_id, command_id)
        assert len(rows) == 1
        assert (
            TerminalWorkflowCommandStatus(str(rows[0].status))
            == TerminalWorkflowCommandStatus.RUNNING
        )

        duplicate_future = executor.submit(
            _post_workflow_command_in_new_session,
            app,
            task_id,
            payload,
        )
        duplicate = duplicate_future.result(timeout=10)
        release_first_command.set()
        first = first_future.result(timeout=10)

    assert duplicate["status_code"] == 200, duplicate["text"]
    duplicate_body = duplicate["json"]
    assert duplicate_body["status"] == "running"
    assert duplicate_body["server_now"] is not None
    assert duplicate_body["recovery_hint"] == "server_running"
    duplicate_started_at = _response_datetime(duplicate_body["started_at"])
    duplicate_stale_after = _response_datetime(duplicate_body["stale_after"])
    duplicate_server_now = _response_datetime(duplicate_body["server_now"])
    assert (
        duplicate_stale_after
        == duplicate_started_at + terminal_workflow_commands._TERMINAL_WORKFLOW_RUNNING_STALE_AFTER
    )
    assert duplicate_body["retry_after_seconds"] > 0
    assert duplicate_stale_after > duplicate_server_now
    assert first["status_code"] == 200, first["text"]
    assert first["json"]["status"] == "completed"
    assert duplicate_body["id"] == first["json"]["id"]

    after_concurrent_posts = _assert_single_completed_submit_side_effects(
        app,
        task_id=task_id,
        command_id=command_id,
        client_id=client_id,
        plan_text=plan_text,
    )

    _login(client, username="rater1", password="rater-password")
    replay_response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert replay_response.status_code == 200, replay_response.text
    assert replay_response.json()["status"] == "completed"
    assert replay_response.json()["id"] == first["json"]["id"]
    assert _task_state_snapshot(app, task_id) == after_concurrent_posts


def test_stale_running_terminal_command_retries_same_payload(app_client) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(app, client, procedure_name="Stale running retry")
    command_id = f"stale-running-{uuid4()}"
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    stale_started_at = datetime.now(UTC) - timedelta(minutes=30)
    timer_events = _timer_events(
        command_id,
        artifact_id=lease_identity["task_work_artifact_id"],
    )
    for index, event in enumerate(timer_events, start=1):
        client_occurred_at = stale_started_at - timedelta(seconds=30 - (index * 10))
        event["client_occurred_at"] = client_occurred_at.isoformat().replace("+00:00", "Z")
        event["client_sent_at"] = (
            (stale_started_at + timedelta(seconds=index))
            .isoformat()
            .replace(
                "+00:00",
                "Z",
            )
        )
    payload = _initial_plan_payload(
        client,
        app,
        task_id=task_id,
        command_id=command_id,
        timer_events=timer_events,
    )
    payload["lease_identity"] = lease_identity
    payload["expected_task_work_artifact_id"] = lease_identity["task_work_artifact_id"]
    parsed_payload = terminal_workflow_commands.TerminalWorkflowCommandRequest.model_validate(
        payload
    )
    request_material = terminal_workflow_commands._request_material(parsed_payload)
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        assert task.assignee_user_id is not None
        command = TerminalWorkflowCommand(
            task_id=task.id,
            actor_user_id=task.assignee_user_id,
            command_id=command_id,
            command_type=payload["command_type"],
            material_schema_version=1,
            request_material_json=request_material,
            request_fingerprint=terminal_workflow_commands._request_fingerprint_for_material(
                request_material
            ),
            status=TerminalWorkflowCommandStatus.RUNNING,
            lease_identity_json=payload["lease_identity"],
            expected_task_work_artifact_id=UUID(lease_identity["task_work_artifact_id"]),
            expected_final_version=payload["expected_final_version"],
            expected_draft_version=payload.get("expected_draft_version"),
            form_json=payload["form_json"],
            questionnaire_json=payload["questionnaire_json"],
            plan_text=payload["plan_text"],
            timer_events_json=payload["timer_events"],
            timer_snapshot_json=payload["timer_snapshot"],
            received_at=stale_started_at,
            started_at=stale_started_at,
        )
        session.add(command)
        session.commit()
        command_row_id = str(command.id)

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == command_row_id
    assert body["status"] == "completed", body
    assert body["server_now"] is not None
    assert body["recovery_hint"] == "terminal"
    assert body["retry_after_seconds"] is None
    assert body["stale_after"] is None
    assert body["result_json"]["next_view"] == "chat_ehr_chart_review"
    _assert_no_stuck_command(app, task_id, command_id)


def test_duplicate_terminal_submit_changed_payload_does_not_reexecute_or_mutate(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(app, client, procedure_name="Submit mismatch")
    _set_current_artifact_state(
        app,
        task_id,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        timer_state=TaskTimerState.RUNNING,
    )
    command_id = f"submit-mismatch-{uuid4()}"
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    original_plan = "Original submitted invariant plan"
    payload = _submit_payload(
        client,
        app,
        task_id=task_id,
        command_id=command_id,
        plan_text=original_plan,
        timer_events=_timer_events(command_id, artifact_id=lease_identity["task_work_artifact_id"]),
    )
    payload["lease_identity"] = lease_identity
    payload["expected_task_work_artifact_id"] = lease_identity["task_work_artifact_id"]
    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"
    after_first = _task_state_snapshot(app, task_id)

    changed_payload = {
        **payload,
        "plan_text": "Changed payload must not replace the stored final",
    }
    mismatch_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=changed_payload,
    )

    assert mismatch_response.status_code == 200, mismatch_response.text
    mismatch_body = mismatch_response.json()
    assert mismatch_body["status"] == "rejected"
    assert mismatch_body["error_code"] == "idempotency_payload_mismatch"
    assert _task_state_snapshot(app, task_id) == after_first
    assert after_first["finals"][0]["plan_text"] == original_plan
    _assert_no_stuck_command(app, task_id, command_id)


def test_duplicate_terminal_submit_changed_payload_while_running_rejects_without_mutation(
    app_client,
    monkeypatch,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(app, client, procedure_name="Submit running mismatch")
    _set_current_artifact_state(
        app,
        task_id,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        timer_state=TaskTimerState.RUNNING,
    )
    command_id = f"submit-running-mismatch-{uuid4()}"
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    client_id = f"pytest-invariants-{command_id}"
    original_plan = "Original concurrent submitted invariant plan"
    payload = _submit_payload(
        client,
        app,
        task_id=task_id,
        command_id=command_id,
        plan_text=original_plan,
        timer_events=_timer_events(command_id, artifact_id=lease_identity["task_work_artifact_id"]),
    )
    payload["lease_identity"] = lease_identity
    payload["expected_task_work_artifact_id"] = lease_identity["task_work_artifact_id"]
    changed_payload = {
        **payload,
        "plan_text": "Concurrent mismatch must not replace the stored final",
    }

    original_execute = terminal_workflow_commands._execute_terminal_workflow_transition
    first_command_running = Event()
    release_first_command = Event()
    pause_lock = Lock()
    pause_first = {"value": True}

    def pause_first_running_command(*args, **kwargs):
        should_pause = False
        with pause_lock:
            if pause_first["value"]:
                pause_first["value"] = False
                should_pause = True
        if should_pause:
            first_command_running.set()
            assert release_first_command.wait(timeout=10)
        return original_execute(*args, **kwargs)

    monkeypatch.setattr(
        terminal_workflow_commands,
        "_execute_terminal_workflow_transition",
        pause_first_running_command,
    )

    with ThreadPoolExecutor(max_workers=2) as executor:
        first_future = executor.submit(_post_workflow_command_in_new_session, app, task_id, payload)
        first_started = first_command_running.wait(timeout=10)
        if not first_started:
            release_first_command.set()
        assert first_started

        rows = _command_rows(app, task_id, command_id)
        assert len(rows) == 1
        assert (
            TerminalWorkflowCommandStatus(str(rows[0].status))
            == TerminalWorkflowCommandStatus.RUNNING
        )

        mismatch_future = executor.submit(
            _post_workflow_command_in_new_session,
            app,
            task_id,
            changed_payload,
        )
        mismatch = mismatch_future.result(timeout=10)
        release_first_command.set()
        first = first_future.result(timeout=10)

    assert mismatch["status_code"] == 200, mismatch["text"]
    assert mismatch["json"]["status"] == "rejected"
    assert mismatch["json"]["error_code"] == "idempotency_payload_mismatch"
    assert first["status_code"] == 200, first["text"]
    assert first["json"]["status"] == "completed"
    assert mismatch["json"]["id"] == first["json"]["id"]

    _assert_single_completed_submit_side_effects(
        app,
        task_id=task_id,
        command_id=command_id,
        client_id=client_id,
        plan_text=original_plan,
    )


def test_out_of_order_terminal_timer_events_replay_to_canonical_artifact_timing(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(app, client, procedure_name="Timer ordering")
    command_id = f"out-of-order-{uuid4()}"
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    payload = _initial_plan_payload(
        client,
        app,
        task_id=task_id,
        command_id=command_id,
        expected_draft_version="current",
        timer_events=_timer_events(
            command_id,
            artifact_id=lease_identity["task_work_artifact_id"],
            out_of_order=True,
        ),
    )
    payload["lease_identity"] = lease_identity
    payload["expected_task_work_artifact_id"] = lease_identity["task_work_artifact_id"]

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        events = session.exec(
            select(TaskEvent).where(TaskEvent.task_work_artifact_id == artifact.id)
        ).all()
        canonical = compute_canonical_artifact_timing(
            events,
            self_reported_inactive_seconds=artifact.self_reported_inactive_seconds,
        )
        assert artifact.raw_elapsed_seconds == canonical.raw_elapsed_seconds
        assert artifact.system_active_seconds == canonical.system_active_seconds
        assert artifact.adjusted_active_seconds == canonical.adjusted_active_seconds
        assert artifact.raw_elapsed_seconds >= artifact.system_active_seconds >= 0
        assert artifact.status == TaskWorkArtifactStatus.ACTIVE
        assert artifact.timer_state == TaskTimerState.PAUSED


def test_rejected_command_leaves_no_stuck_command_and_preserves_case_consistency(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id = _create_anes_a_case(app, client, procedure_name="Rejected invariant")
    command_id = f"rejected-{uuid4()}"
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    payload = _initial_plan_payload(
        client,
        app,
        task_id=task_id,
        command_id=command_id,
        expected_draft_version="current",
        timer_events=_timer_events(command_id, artifact_id=lease_identity["task_work_artifact_id"]),
    )
    payload["lease_identity"] = {
        **lease_identity,
        "task_work_artifact_id": str(uuid4()),
    }
    before = _task_state_snapshot(app, task_id)

    response = client.post(f"/api/tasks/{task_id}/workflow-command", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "rejected"
    assert body["error_code"] == "conflict"
    assert "does not match the active edit lease" in body["error_message"]
    assert _task_state_snapshot(app, task_id) == before
    _assert_no_stuck_command(app, task_id, command_id)
