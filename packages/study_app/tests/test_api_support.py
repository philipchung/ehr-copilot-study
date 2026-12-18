from __future__ import annotations

from uuid import UUID, uuid4

from sqlmodel import select
from study_app.models import StudyRole, SystemEvent, SystemEventType

from .helpers.cases import _case_create_payload
from .helpers.tasks import _case_role_task_public_id


def _login(client, *, username: str, password: str) -> None:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text


def _assert_safe_diagnostic_id(value: str) -> None:
    assert value.startswith("diag-")
    UUID(value.removeprefix("diag-"))


def _create_anes_a_case(app, client, *, patient_mrn: str = "SUPPORT-001") -> tuple[str, str]:
    response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn=patient_mrn,
            procedure_date="2030-03-16",
            surgical_specialty="General Surgery",
            procedure_name="Support diagnostics case",
        ),
    )
    assert response.status_code == 201, response.text
    case_id = response.json()["id"]
    return case_id, _case_role_task_public_id(app, case_id=case_id, role=StudyRole.A)


def test_sync_issue_report_requires_authentication(app_client) -> None:
    _app, client, _settings = app_client

    response = client.post(
        "/api/support/sync-issue",
        json={"diagnostic_id": "diag-unauthenticated"},
    )

    assert response.status_code == 401, response.text


def test_local_discard_diagnostic_requires_authentication(app_client) -> None:
    _app, client, _settings = app_client

    response = client.post(
        "/api/support/local-discard-diagnostic",
        json={"diagnostic_id": "discard-unauthenticated"},
    )

    assert response.status_code == 401, response.text


def test_sync_issue_report_sends_phi_safe_email(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")
    case_id, task_id = _create_anes_a_case(app, client)
    client_diagnostic_id = uuid4()

    response = client.post(
        "/api/support/sync-issue",
        json={
            "diagnostic_id": str(client_diagnostic_id),
            "case_id": case_id,
            "task_id": task_id,
            "task_work_artifact_id": str(uuid4()),
            "sync_status": "Server unavailable; saved locally",
            "connectivity": {
                "apiReachable": False,
                "browserOnline": True,
                "quality": "server_unreachable",
                "online": True,
                "patientFullName": "Example Patient",
                "patient_name": "Example Patient",
                "mrn": "00012345",
            },
            "pending_work": {
                "pendingBatchCount": 3,
                "issues": [
                    {
                        "kind": "timer",
                        "severity": "support",
                        "title": "Patient Example Patient timer issue",
                    },
                    {
                        "kind": "scan",
                        "resolutionKind": "support_required",
                        "severity": "attention",
                        "title": "Patient Example Patient scan issue",
                    },
                ],
                "form_json": {"plan": "Do not email this chart text"},
            },
            "timer_queue": {
                "malformedOwnedTimerEventCount": 1,
                "malformedTimerEventCount": 2,
                "malformedUnknownOwnerTimerEventCount": 1,
                "pendingTimerBatchCount": 5,
                "pendingTimerEventCount": 2,
            },
            "terminal_command_journal": {
                "status": "pending",
                "activeRecordCount": 2,
                "pendingCount": 1,
                "selected": {
                    "commandType": "TASK_SUBMIT",
                    "status": "pending",
                    "projectionStatus": "running",
                    "recoveryKind": "pending_server_resolution",
                    "commandIdPresent": True,
                    "commandId": "cmd-patient-Example-Patient",
                },
            },
            "edit_lease": {
                "localStatus": "owned",
                "serverStatus": "blocked",
                "canEdit": False,
                "canTakeOver": True,
                "leaseGenerationPresent": True,
                "taskWorkArtifactIdPresent": True,
                "ownerName": "Example Patient",
            },
            "browser": {
                "userAgent": "test-browser",
                "screenshot": "screenshot-binary-data",
                "procedureDescription": "Pars plana vitrectomy with gas exchange",
                "procedure_name": "Pars plana vitrectomy with gas exchange",
            },
            "message": "Patient Example Patient MRN 00012345 is stuck.",
        },
    )

    assert response.status_code == 200, response.text
    diagnostic_id = response.json()["diagnostic_id"]
    assert response.json() == {"diagnostic_id": diagnostic_id, "sent": True}
    assert diagnostic_id == f"diag-{client_diagnostic_id.hex}"

    outbox = client.app.state.email_outbox
    assert len(outbox) == 1
    message = outbox[0]
    assert message.kind == "sync_issue_report"
    assert message.to_email == "support@example.org"
    assert message.subject == f"ChatEHR Preop sync issue: task {task_id}"
    assert diagnostic_id in message.text_body
    assert case_id in message.text_body
    assert task_id in message.text_body
    assert "rater1" in message.text_body
    assert '"client_diagnostic_id_accepted": true' in message.text_body
    assert '"client_case_id_accepted": true' in message.text_body
    assert '"client_task_id_accepted": true' in message.text_body
    assert '"message_present": true' in message.text_body
    assert '"sync_status_present": true' in message.text_body
    assert '"quality": "server_unreachable"' in message.text_body
    assert '"pendingBatchCount": 3' in message.text_body
    assert '"malformedTimerEventCount": 2' in message.text_body
    assert '"pendingTimerBatchCount": 5' in message.text_body
    assert '"pendingTimerEventCount": 2' in message.text_body
    assert '"kind": "scan"' in message.text_body
    assert '"terminal_command_journal"' in message.text_body
    assert '"commandType": "TASK_SUBMIT"' in message.text_body
    assert '"projectionStatus": "running"' in message.text_body
    assert '"recoveryKind": "pending_server_resolution"' in message.text_body
    assert '"edit_lease"' in message.text_body
    assert '"localStatus": "owned"' in message.text_body
    assert '"canTakeOver": true' in message.text_body
    assert "Server unavailable; saved locally" not in message.text_body
    assert "Example Patient" not in message.text_body
    assert "cmd-patient-Example-Patient" not in message.text_body
    assert "00012345" not in message.text_body
    assert "Do not email this chart text" not in message.text_body
    assert "screenshot-binary-data" not in message.text_body
    assert "procedureDescription" not in message.text_body
    assert "Pars plana vitrectomy with gas exchange" not in message.text_body

    with app.state.session_factory() as session:
        event = session.exec(
            select(SystemEvent).where(SystemEvent.event_type == SystemEventType.SYNC_ISSUE_REPORTED)
        ).one()
    assert event.payload_json["diagnostic_id"] == diagnostic_id
    assert event.payload_json["client_diagnostic_id_present"] is True
    assert event.payload_json["client_diagnostic_id_accepted"] is True
    assert event.payload_json["client_case_id_present"] is True
    assert event.payload_json["client_case_id_accepted"] is True
    assert event.payload_json["client_task_id_present"] is True
    assert event.payload_json["client_task_id_accepted"] is True
    assert event.payload_json["sync_status_present"] is True
    assert "sync_status" not in event.payload_json


def test_sync_issue_report_generates_safe_diagnostic_and_drops_unresolved_client_ids(
    app_client,
) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")
    raw_diagnostic_id = "patient-Example-Patient"
    raw_case_id = "case-Example-Patient"
    raw_task_id = "task-MRN-00012345"

    response = client.post(
        "/api/support/sync-issue",
        json={
            "diagnostic_id": raw_diagnostic_id,
            "case_id": raw_case_id,
            "task_id": raw_task_id,
            "sync_status": "Do not echo raw status.",
            "message": "Do not echo raw message.",
        },
    )

    assert response.status_code == 200, response.text
    diagnostic_id = response.json()["diagnostic_id"]
    _assert_safe_diagnostic_id(diagnostic_id)
    assert diagnostic_id != raw_diagnostic_id

    outbox = client.app.state.email_outbox
    assert len(outbox) == 1
    message = outbox[0]
    assert message.subject == f"ChatEHR Preop sync issue: task {diagnostic_id}"
    serialized_email = f"{message.subject}\n{message.text_body}"
    assert raw_diagnostic_id not in serialized_email
    assert raw_case_id not in serialized_email
    assert raw_task_id not in serialized_email
    assert '"client_diagnostic_id_present": true' in message.text_body
    assert '"client_diagnostic_id_accepted": false' in message.text_body
    assert '"client_case_id_present": true' in message.text_body
    assert '"client_case_id_accepted": false' in message.text_body
    assert '"client_task_id_present": true' in message.text_body
    assert '"client_task_id_accepted": false' in message.text_body
    assert "Do not echo raw status." not in message.text_body
    assert "Do not echo raw message." not in message.text_body

    with app.state.session_factory() as session:
        event = session.exec(
            select(SystemEvent).where(SystemEvent.event_type == SystemEventType.SYNC_ISSUE_REPORTED)
        ).one()
    assert event.payload_json["diagnostic_id"] == diagnostic_id
    assert event.payload_json["client_diagnostic_id_present"] is True
    assert event.payload_json["client_diagnostic_id_accepted"] is False
    assert event.payload_json["client_case_id_present"] is True
    assert event.payload_json["client_case_id_accepted"] is False
    assert event.payload_json["client_task_id_present"] is True
    assert event.payload_json["client_task_id_accepted"] is False
    serialized_event = str(event.payload_json)
    assert raw_diagnostic_id not in serialized_event
    assert raw_case_id not in serialized_event
    assert raw_task_id not in serialized_event
    assert "Do not echo raw status." not in serialized_event
    assert "Do not echo raw message." not in serialized_event


def test_local_discard_diagnostic_logs_aggregate_only_event(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    response = client.post(
        "/api/support/local-discard-diagnostic",
        json={
            "diagnostic_id": "discard-diag-1",
            "case_id": "00001D00",
            "task_id": "00001D01",
            "task_work_artifact_id": str(uuid4()),
            "connectivity": {
                "apiReachable": True,
                "browserOnline": True,
                "quality": "online",
                "patientFullName": "Example Patient",
                "mrn": "00012345",
            },
            "pending_work": {
                "status": "blocked",
                "pendingBatchCount": 2,
                "pendingDraftBatchCount": 1,
                "pendingTimerBatchCount": 1,
                "blockedBatchCount": 2,
                "issues": [
                    {
                        "kind": "draft",
                        "resolutionKind": "local_discard_confirmation",
                        "severity": "attention",
                        "title": "Patient Example Patient draft",
                    },
                ],
                "form_json": {"plan": "Do not persist this draft content"},
            },
            "timer_queue": {
                "malformedOwnedTimerEventCount": 1,
                "malformedTimerEventCount": 1,
                "malformedUnknownOwnerTimerEventCount": 0,
                "pendingTimerBatchCount": 6,
                "pendingTimerEventCount": 4,
                "activityIds": ["activity-1"],
                "timerPayload": {"procedure": "Pars plana vitrectomy"},
            },
            "terminal_command_journal": {
                "status": "not_found",
                "activeRecordCount": 1,
                "notFoundCount": 1,
                "selected": {
                    "commandType": "TASK_PLAN_COMPLETE",
                    "status": "not_found",
                    "projectionStatus": "not_found",
                    "recoveryKind": "submit_current_version",
                    "commandIdPresent": True,
                    "commandId": "discard-command-Example-Patient",
                },
            },
            "edit_lease": {
                "localStatus": "stale",
                "serverStatus": "owned",
                "canEdit": True,
                "canTakeOver": False,
                "leaseGenerationPresent": True,
                "taskWorkArtifactIdPresent": True,
                "ownerName": "Example Patient",
            },
            "browser": {
                "online": True,
                "userAgent": "test-browser",
                "screenshot": "screenshot-binary-data",
            },
            "discarded_work": {
                "kind": "mixed",
                "issueCount": 2,
                "draftIssueCount": 1,
                "timerIssueCount": 1,
                "pendingBatchCount": 2,
                "issues": [
                    {
                        "kind": "timer",
                        "resolutionKind": "local_discard_confirmation",
                        "severity": "attention",
                        "detail": "raw server error text",
                    },
                ],
            },
        },
    )

    assert response.status_code == 200, response.text
    diagnostic_id = response.json()["diagnostic_id"]
    assert response.json() == {"diagnostic_id": diagnostic_id, "recorded": True}
    _assert_safe_diagnostic_id(diagnostic_id)
    assert diagnostic_id != "discard-diag-1"

    with app.state.session_factory() as session:
        event = session.exec(
            select(SystemEvent).where(
                SystemEvent.event_type == SystemEventType.LOCAL_COPY_DISCARD_DIAGNOSTIC
            )
        ).one()

    assert event.actor_user_id is not None
    assert event.payload_json["diagnostic_id"] == diagnostic_id
    assert event.payload_json["client_diagnostic_id_present"] is True
    assert event.payload_json["client_diagnostic_id_accepted"] is False
    assert event.payload_json["client_case_id_present"] is True
    assert event.payload_json["client_case_id_accepted"] is False
    assert event.payload_json["client_task_id_present"] is True
    assert event.payload_json["client_task_id_accepted"] is False
    assert event.payload_json["pending_work"]["pendingBatchCount"] == 2
    assert event.payload_json["timer_queue"]["pendingTimerEventCount"] == 4
    assert event.payload_json["timer_queue"]["pendingTimerBatchCount"] == 6
    assert event.payload_json["timer_queue"]["malformedOwnedTimerEventCount"] == 1
    assert event.payload_json["timer_queue"]["malformedTimerEventCount"] == 1
    assert event.payload_json["terminal_command_journal"]["status"] == "not_found"
    assert event.payload_json["terminal_command_journal"]["selected"] == {
        "commandType": "TASK_PLAN_COMPLETE",
        "status": "not_found",
        "projectionStatus": "not_found",
        "recoveryKind": "submit_current_version",
        "commandIdPresent": True,
    }
    assert event.payload_json["edit_lease"] == {
        "localStatus": "stale",
        "serverStatus": "owned",
        "canEdit": True,
        "canTakeOver": False,
        "leaseGenerationPresent": True,
        "taskWorkArtifactIdPresent": True,
    }
    assert event.payload_json["browser"] == {
        "online": True,
        "userAgentPresent": True,
    }
    assert event.payload_json["discarded_work"]["issueCount"] == 2
    assert event.payload_json["discarded_work"]["issues"] == [
        {
            "kind": "timer",
            "resolutionKind": "local_discard_confirmation",
            "severity": "attention",
        }
    ]
    serialized = str(event.payload_json)
    assert "discard-diag-1" not in serialized
    assert "00001D00" not in serialized
    assert "00001D01" not in serialized
    assert "Example Patient" not in serialized
    assert "discard-command-Example-Patient" not in serialized
    assert "00012345" not in serialized
    assert "Do not persist this draft content" not in serialized
    assert "activity-1" not in serialized
    assert "timerPayload" not in serialized
    assert "raw server error text" not in serialized
    assert "screenshot-binary-data" not in serialized
    assert "Pars plana vitrectomy" not in serialized
