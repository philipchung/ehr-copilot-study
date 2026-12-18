# ruff: noqa: F403,F405,I001,F401


from .api_helpers import *
from datetime import UTC, datetime, timedelta
from uuid import uuid4
import pytest
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    AssignmentDecision,
    AssignmentQueueItem,
    AssignmentQueueReason,
    AssignmentQueueStatus,
    BlockPlanningAcceptedVersion,
    BlockStatus,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    SecondaryWorkflowQuerySummary,
    StudyRole,
    SystemEventType,
    TaskAssignmentExposureOverrideMode,
    TaskStatus,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TaskAssignmentRestriction,
    TaskRestrictionReasonCode,
    TaskRestrictionSource,
    TaskRestrictionStatus,
)
from study_app.models import TaskStep
from study_app.services.block_planner_context import BlockPlannerContext
from study_app.services.planner_publish_executor import execute_planner_publish_plan
from study_app.services.planner_publish_plan import (
    PlannerPublishAssignmentDelta,
    PlannerPublishPlan,
    PlannerPublishQueueDisposition,
    PlannerPublishReviewerConstraints,
    PlannerPublishRowDecision,
    PlannerPublishRowSubject,
    PlannerPublishTaskState,
    PublishAssignmentAction,
)
from study_app.services.public_ids import case_public_id, persist_case_with_public_root
from study_app.services.rater_completion_reports import completed_task_rows, pending_task_rows
from study_app.services.secondary_workflow_lifecycle import (
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.services.admin.task_workspace.detail import build_preview_task_detail
from study_app.services.admin_workspace_projections import (
    COMPLETED_EXPOSURE_OVERRIDE_DISABLED_REASON,
    build_exposure_blocked_evaluators,
)
from study_app.services.task_assignment_exposure_overrides import (
    create_task_assignment_exposure_override,
)
from study_app.services.task_state_helpers import task_stage_for_task_read
from study_app.sqltypes import sql_attr


def test_admin_progress_read_models_do_not_mutate_runtime_settings(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    runtime_settings_before = _runtime_settings_state(app)

    progress_response = client.get("/api/admin/dashboard/progress")
    analytics_response = client.get("/api/admin/dashboard/analytics")

    assert progress_response.status_code == 200, progress_response.text
    assert analytics_response.status_code == 200, analytics_response.text
    assert _runtime_settings_state(app) == runtime_settings_before


def test_admin_dashboard_summary_includes_anes_a_intake_status(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    response = client.get("/api/admin/dashboard/summary")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert isinstance(payload["anes_a_intake"]["is_open"], bool)
    current_block = payload["anes_a_intake"]["current_block"]
    if current_block is not None:
        assert isinstance(current_block["id"], str)
        assert current_block["intake_enabled"] is payload["anes_a_intake"]["is_open"]
    phase_focus = payload["phase_focus"]
    assert "future_auto_created_block_intake_default" in phase_focus
    assert isinstance(
        phase_focus["future_auto_created_block_intake_default"]["intake_enabled"], bool
    )


def test_admin_dashboard_summary_types_phase_focus_intake_fields(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 10, 0, 0, tzinfo=UTC)
    _create_block(
        client,
        block_id="dashboard-intake-contract",
        start=block_start,
        end=datetime(2030, 3, 16, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="dashboard_intake_contract")
    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings_for_session(session))
        runtime.future_auto_created_blocks_intake_enabled = True
        session.add(runtime)
        session.commit()
    _login(client, username="admin", password="admin-password")
    initial_response = client.get("/api/admin/dashboard/summary")
    assert initial_response.status_code == 200, initial_response.text
    current_phase_1_block = initial_response.json()["phase_focus"]["current_phase_1_block"]
    assert current_phase_1_block is not None
    current_phase_1_block_id = UUID(current_phase_1_block["id"])
    _set_block_intake_status(
        client,
        block_id=current_phase_1_block_id,
        intake_enabled=False,
        reason="Pause current intake for dashboard contract coverage.",
    )

    response = client.get("/api/admin/dashboard/summary")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["anes_a_intake"]["is_open"] is False
    assert payload["anes_a_intake"]["current_block"] is not None
    assert payload["anes_a_intake"]["current_block"]["intake_enabled"] is False

    phase_focus = payload["phase_focus"]
    assert phase_focus["current_phase_1_block"] is not None
    assert isinstance(phase_focus["current_phase_1_block"]["id"], str)
    assert "active_block" not in phase_focus
    assert phase_focus["assignment_preview_block"] is not None
    assert isinstance(phase_focus["assignment_preview_block"]["id"], str)
    assert phase_focus["phase_2_focus_block"] is None

    intake_audit = phase_focus["current_phase_1_intake_audit"]
    if intake_audit is not None:
        assert intake_audit["event_type"] in {"BLOCK_INTAKE_OPENED", "BLOCK_INTAKE_CLOSED"}
        assert intake_audit["occurred_at"]
        assert intake_audit["source"] is None or isinstance(intake_audit["source"], str)
        assert intake_audit["reason"] is None or isinstance(intake_audit["reason"], str)
        assert intake_audit["actor_display_name"] is None or isinstance(
            intake_audit["actor_display_name"], str
        )

    assignment_preview_status = phase_focus["assignment_preview_status"]
    assert assignment_preview_status == {
        "generated_at": None,
        "is_stale": False,
        "ready_count": 0,
        "blocked_count": 0,
    }
    assert phase_focus["future_auto_created_block_intake_default"] == {"intake_enabled": False}


def test_admin_view_endpoints_and_timeline(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="admin-view-block",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="admin_view_block_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "ADMIN-VIEW-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Admin view workflow",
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
        plan_text="Initial admin-view plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    analytics_response = client.get("/api/admin/dashboard/analytics")
    assert analytics_response.status_code == 200, analytics_response.text
    analytics = analytics_response.json()
    assert len(analytics["completed_task_series"]["daily_28d"]) == 28
    assert len(analytics["workflow_case_progress"]) == 4

    assignments_live_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}&role=B"
    )
    assert assignments_live_response.status_code == 200, assignments_live_response.text
    assignments_live = assignments_live_response.json()
    assert assignments_live["page"] == 1
    assert assignments_live["page_size"] == 50
    assert "summary" in assignments_live
    assert "filter_options" in assignments_live
    assert any(item["role"] == "B" for item in assignments_live["items"])
    assert all("subset_selected" in item for item in assignments_live["items"])

    cases_response = client.get(f"/api/admin/cases?page=1&page_size=50&block_id={block_id}")
    assert cases_response.status_code == 200, cases_response.text
    cases_payload = cases_response.json()
    assert cases_payload["items"]
    assert cases_payload["items"][0]["block_id"] == str(block_id)
    assert "filter_options" in cases_payload

    case_detail_response = client.get(f"/api/admin/cases/{case_id}")
    assert case_detail_response.status_code == 200, case_detail_response.text
    case_detail = case_detail_response.json()
    assert case_detail["assignment_history"]
    assert case_detail["task_details"]
    assert any(detail["task_key"] == "anes_b_evaluation" for detail in case_detail["task_details"])

    timeline = case_detail["timeline"]
    assert timeline["case_id"] == str(case_id)
    assert timeline["events"]
    assert any(event["source"] == "assignment" for event in timeline["events"])

    with app.state.session_factory() as session:
        assert _case_record(session, case_id) is not None
