from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from study_app.domain_errors import DomainConflictError
from study_app.models import StudyRole
from study_app.schemas_admin import CorrectionRequest
from study_app.schemas_workflow import (
    CaseParticipantAddRequest,
    CaseParticipantRemoveRequest,
    ReviewerAssignmentConcernAdminOverridePendingRequest,
    TaskActivityRequest,
    TaskEditLeaseIdentity,
    TaskSubmitRequest,
    TaskTimerSnapshot,
    TerminalWorkflowCommandRequest,
)
from study_app.services.transitions import anes_a_workflow
from study_app.services.workflow_drafts import validate_expected_base_final_version

from .api_helpers import _login


def _assert_extra_field_rejected(response, *, field_name: str) -> None:
    assert response.status_code == 422, response.text
    assert any(
        error.get("type") == "extra_forbidden"
        and tuple(error.get("loc", ())) == ("body", field_name)
        for error in response.json()["detail"]
    )


def _lease_identity() -> dict[str, str]:
    return {
        "client_device_id": "strict-device",
        "client_session_id": "strict-session",
        "tab_instance_id": "strict-tab",
        "task_work_artifact_id": "00000000-0000-0000-0000-000000000001",
    }


def test_workflow_mutation_requests_reject_extra_fields(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")
    lease_identity = _lease_identity()

    requests = [
        (
            "/api/tasks/0BAD0404/draft",
            {
                "lease_identity": lease_identity,
                "draft_version": 1,
                "base_final_version": 0,
                "plan_text": "Draft plan",
                "form_json": {},
                "questionnaire_json": {},
            },
        ),
        (
            "/api/tasks/0BAD0404/workflow-command",
            {
                "command_id": "strict-command-extra-field",
                "command_type": "TASK_PLAN_COMPLETE",
                "lease_identity": lease_identity,
                "expected_task_work_artifact_id": lease_identity["task_work_artifact_id"],
                "expected_final_version": 0,
                "expected_draft_version": 1,
                "plan_text": "Step plan",
                "form_json": {},
                "self_reported_inactive_seconds": 0,
                "timer_events": [],
            },
        ),
        (
            "/api/tasks/0BAD0404/activity",
            {
                "lease_identity": lease_identity,
                "event_type": "TASK_STARTED",
                "task_work_artifact_id": lease_identity["task_work_artifact_id"],
                "raw_elapsed_seconds": 1,
                "system_active_seconds": 1,
                "metadata": {},
            },
        ),
    ]

    for path, payload in requests:
        response = client.post(path, json={**payload, "unexpected_field": "reject me"})
        _assert_extra_field_rejected(response, field_name="unexpected_field")


def test_workflow_mutation_request_openapi_contracts_are_closed(app_client) -> None:
    app, _client, _settings = app_client
    schemas = app.openapi()["components"]["schemas"]

    assert "TaskStartRequest" not in schemas

    for schema_name in [
        "DraftSaveRequest",
        "TerminalWorkflowCommandAbandonRequest",
        "TerminalWorkflowCommandRequest",
        "TerminalWorkflowTimerEvent",
        "TaskTimerSnapshot",
        "TaskActivityRequest",
        "TaskEditLeaseCheckRequest",
        "CaseParticipantAddRequest",
        "CaseParticipantRemoveRequest",
        "ReviewerAssignmentConcernAdminOverridePendingRequest",
        "CorrectionRequest",
    ]:
        assert schemas[schema_name]["additionalProperties"] is False


def _assert_model_extra_forbidden(model_type, payload: dict, *, loc: tuple[str, ...]) -> None:
    with pytest.raises(ValidationError) as exc_info:
        model_type.model_validate(payload)
    assert any(
        error.get("type") == "extra_forbidden" and tuple(error.get("loc", ())) == loc
        for error in exc_info.value.errors()
    )


def test_remaining_workflow_request_models_reject_extra_fields() -> None:
    user_id = "00000000-0000-0000-0000-000000000001"
    lease_identity = {
        "client_device_id": "device",
        "client_session_id": "session",
        "tab_instance_id": "tab",
        "task_work_artifact_id": user_id,
    }

    top_level_cases = [
        (
            TaskTimerSnapshot,
            {"raw_elapsed_seconds": 1, "system_active_seconds": 1},
        ),
        (
            TerminalWorkflowCommandRequest,
            {
                "command_id": "strict-command",
                "command_type": "TASK_PLAN_COMPLETE",
                "lease_identity": lease_identity,
                "expected_task_work_artifact_id": user_id,
                "expected_final_version": 0,
                "plan_text": "Plan",
            },
        ),
        (
            CaseParticipantAddRequest,
            {"user_id": user_id},
        ),
        (
            CaseParticipantRemoveRequest,
            {"reason": "Participant should be removed."},
        ),
        (
            ReviewerAssignmentConcernAdminOverridePendingRequest,
            {"reason": "Admin reviewed the pending concern."},
        ),
        (
            CorrectionRequest,
            {
                "base_final_version": 0,
                "reason": "Correcting terminal artifact.",
                "plan_text": "Corrected plan.",
            },
        ),
    ]
    for model_type, payload in top_level_cases:
        _assert_model_extra_forbidden(
            model_type,
            {**payload, "unexpected_field": "reject me"},
            loc=("unexpected_field",),
        )


def test_terminal_workflow_command_timer_snapshot_rejects_extra_fields() -> None:
    lease_identity = {
        "client_device_id": "device",
        "client_session_id": "session",
        "tab_instance_id": "tab",
        "task_work_artifact_id": "00000000-0000-0000-0000-000000000001",
    }
    _assert_model_extra_forbidden(
        TerminalWorkflowCommandRequest,
        {
            "command_id": "strict-command-timer-snapshot",
            "command_type": "ANES_B_REVIEWER_ELIGIBILITY_DECISION",
            "lease_identity": lease_identity,
            "expected_task_work_artifact_id": lease_identity["task_work_artifact_id"],
            "expected_final_version": 0,
            "decision": "attested_eligible",
            "timer_snapshot": {
                "raw_elapsed_seconds": 1,
                "system_active_seconds": 1,
                "unexpected_field": "reject me",
            },
        },
        loc=("timer_snapshot", "unexpected_field"),
    )


def test_submit_timer_snapshot_is_optional_without_synthetic_default() -> None:
    lease_identity = TaskEditLeaseIdentity(
        client_device_id="strict-device",
        client_session_id="strict-session",
        tab_instance_id="strict-tab",
        task_work_artifact_id="00000000-0000-0000-0000-000000000001",
    )

    submit_payload = TaskSubmitRequest(
        lease_identity=lease_identity,
        draft_version=1,
        base_final_version=0,
        plan_text="Plan",
    )

    assert submit_payload.timer_snapshot is None


def test_terminal_workflow_command_timer_snapshot_is_optional_without_synthetic_default() -> None:
    payload = TerminalWorkflowCommandRequest(
        command_id="strict-command",
        command_type="TASK_PLAN_COMPLETE",
        lease_identity=TaskEditLeaseIdentity(
            client_device_id="strict-device",
            client_session_id="strict-session",
            tab_instance_id="strict-tab",
            task_work_artifact_id="00000000-0000-0000-0000-000000000001",
        ),
        expected_task_work_artifact_id="00000000-0000-0000-0000-000000000001",
        expected_final_version=0,
        plan_text="Plan",
    )

    assert payload.timer_snapshot is None


@pytest.mark.parametrize(
    ("model_type", "payload", "missing_field"),
    [
        (
            TerminalWorkflowCommandRequest,
            {
                "command_id": "strict-command",
                "command_type": "TASK_PLAN_COMPLETE",
                "lease_identity": _lease_identity(),
                "expected_final_version": 0,
                "plan_text": "Plan",
            },
            "expected_task_work_artifact_id",
        ),
        (
            TerminalWorkflowCommandRequest,
            {
                "command_id": "strict-command",
                "command_type": "TASK_PLAN_COMPLETE",
                "lease_identity": _lease_identity(),
                "expected_task_work_artifact_id": "00000000-0000-0000-0000-000000000001",
                "plan_text": "Plan",
            },
            "expected_final_version",
        ),
        (
            TaskActivityRequest,
            {
                "lease_identity": _lease_identity(),
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 1,
                "system_active_seconds": 1,
            },
            "task_work_artifact_id",
        ),
        (
            TaskSubmitRequest,
            {
                "lease_identity": _lease_identity(),
                "draft_version": 1,
                "plan_text": "Plan",
            },
            "base_final_version",
        ),
        (
            CorrectionRequest,
            {
                "reason": "Correcting terminal artifact.",
                "plan_text": "Corrected plan.",
            },
            "base_final_version",
        ),
    ],
)
def test_terminal_workflow_requests_require_version_field(
    model_type,
    payload: dict,
    missing_field: str,
) -> None:
    with pytest.raises(ValidationError) as exc_info:
        model_type.model_validate(payload)

    assert any(
        error.get("type") == "missing" and tuple(error.get("loc", ())) == (missing_field,)
        for error in exc_info.value.errors()
    )


def test_terminal_base_final_version_is_required_in_openapi(app_client) -> None:
    app, _client, _settings = app_client
    schemas = app.openapi()["components"]["schemas"]

    assert "expected_task_work_artifact_id" in schemas["TerminalWorkflowCommandRequest"]["required"]
    assert "expected_final_version" in schemas["TerminalWorkflowCommandRequest"]["required"]
    assert "task_work_artifact_id" in schemas["TaskActivityRequest"]["required"]
    assert "TaskStartRequest" not in schemas
    assert "base_final_version" in schemas["CorrectionRequest"]["required"]
    response_id_schema = schemas["TerminalWorkflowCommandResponse"]["properties"]["id"]
    assert {"type": "null"} in response_id_schema["anyOf"]
    response_properties = schemas["TerminalWorkflowCommandResponse"]["properties"]
    request_properties = schemas["TerminalWorkflowCommandRequest"]["properties"]
    for response_only_field in (
        "server_now",
        "recovery_hint",
        "retry_after_seconds",
        "stale_after",
    ):
        assert response_only_field in response_properties
        assert response_only_field not in request_properties


@pytest.mark.parametrize("expected_base_final_version", [None, 1])
def test_validate_expected_base_final_version_rejects_missing_or_stale(
    expected_base_final_version,
) -> None:
    work = SimpleNamespace(artifact=SimpleNamespace(final_version=2))

    with pytest.raises(DomainConflictError, match="Base final version conflict"):
        validate_expected_base_final_version(
            work=work,
            expected_base_final_version=expected_base_final_version,
        )


def test_complete_initial_plan_rejects_non_anes_a_before_work_lookup(monkeypatch) -> None:
    def fail_work_lookup(*_args, **_kwargs):
        raise AssertionError("complete_initial_plan should reject role before work lookup")

    monkeypatch.setattr(
        anes_a_workflow,
        "study_now",
        lambda _session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        anes_a_workflow,
        "require_lease_validated_task_work_context",
        fail_work_lookup,
    )

    with pytest.raises(DomainConflictError, match="only valid for Anes-A tasks"):
        anes_a_workflow.complete_initial_plan(
            SimpleNamespace(),
            task=SimpleNamespace(role=StudyRole.B),
            actor=SimpleNamespace(),
            plan_text="Initial plan",
            lease_identity=TaskEditLeaseIdentity(
                client_device_id="strict-device",
                client_session_id="strict-session",
                tab_instance_id="strict-tab",
                task_work_artifact_id="00000000-0000-0000-0000-000000000001",
            ),
            expected_base_final_version=0,
        )
