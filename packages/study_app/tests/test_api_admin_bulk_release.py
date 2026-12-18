# ruff: noqa: F403,F405,I001,F401


from .api_helpers import *
from datetime import UTC, datetime, timedelta
from uuid import uuid4
import pytest
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    AssignmentDecision,
    AssignmentOwnershipEndReason,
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
from study_app.services.task_ownership import prepare_task_for_ownership_queue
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


def _release_preview_target_for_task(session, task) -> dict[str, str]:
    # Identity-only target for preview requests; execution must use preview-returned commands.
    role = task.role.value if isinstance(task.role, StudyRole) else str(task.role)
    assert task.current_assignment_decision_id is not None
    assert task.current_work_artifact_id is not None
    assert task.assignee_user_id is not None
    return {
        "task_id": _task_public_id_for(session, task),
        "task_uuid": str(task.id),
        "role": role,
        "assignment_decision_id": str(task.current_assignment_decision_id),
        "task_work_artifact_id": str(task.current_work_artifact_id),
        "assignee_user_id": str(task.assignee_user_id),
    }


def _release_command_target_for_preview(client, *, task_id: str, target: dict[str, str]):
    preview_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release/preview",
        json={"target": target},
    )
    assert preview_response.status_code == 200, preview_response.text
    return preview_response.json()["preview"]["command_target"]


def _bulk_release_command_targets_for_preview(client, *, targets: list[dict[str, str]]):
    preview_response = client.post(
        "/api/admin/task-workspace/live/tasks/release/preview",
        json={"targets": targets},
    )
    assert preview_response.status_code == 200, preview_response.text
    return preview_response.json()["preview"]["command_targets"]


def test_bulk_release_endpoints_release_selected_tasks(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="bulk-release-block",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="bulk_release_block_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "BULK-REL-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Bulk release workflow",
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
        plan_text="Initial bulk-release plan",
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
        b_target = _release_preview_target_for_task(session, b_task)
        assignment = session.exec(
            select(AssignmentDecision).where(
                AssignmentDecision.case_id == _case_uuid(session, case_id),
                AssignmentDecision.role == StudyRole.B,
            )
        ).one()

    preview_response = client.post(
        "/api/admin/task-workspace/live/tasks/release/preview",
        json={"targets": [b_target]},
    )
    assert preview_response.status_code == 200, preview_response.text
    preview_payload = preview_response.json()["preview"]
    assert preview_payload["affected_task_count"] == 1
    assert preview_payload["affected_assignment_count"] >= 1
    assert preview_payload["started_work"] is False
    assert preview_payload["requires_destructive_confirmation"] is False
    command_targets = preview_payload["command_targets"]

    stale_snapshot_response = client.post(
        "/api/admin/task-workspace/live/tasks/release",
        json={
            "targets": command_targets,
            "reason": "Bulk release reassignment test",
            "timer_snapshot": {"raw_elapsed_seconds": 12, "system_active_seconds": 8},
        },
    )
    assert stale_snapshot_response.status_code == 422, stale_snapshot_response.text

    release_response = client.post(
        "/api/admin/task-workspace/live/tasks/release",
        json={
            "targets": command_targets,
            "reason": "Bulk release reassignment test",
        },
    )
    assert release_response.status_code == 200, release_response.text
    assert release_response.json()["affected_task_count"] == 1

    with app.state.session_factory() as session:
        refreshed_task = session.get(Task, b_task.id)
        refreshed_assignment = session.get(AssignmentDecision, assignment.id)

    assert refreshed_task is not None
    assert refreshed_task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert refreshed_task.assignee_user_id is None
    assert refreshed_task.due_at is None
    assert refreshed_assignment is not None
    assert refreshed_assignment.released_at is not None


def test_release_preview_flags_started_work_for_destructive_confirmation(app_client) -> None:
    app, client, _settings = app_client
    _block_id, _case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="bulk-release-started-preview",
        patient_mrn="BULK-REL-STARTED-PREVIEW",
        procedure_name="Bulk release started preview",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        target = _release_preview_target_for_task(session, task)

    _login(client, username="admin", password="admin-password")
    preview_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release/preview",
        json={"target": target},
    )

    assert preview_response.status_code == 200, preview_response.text
    preview_payload = preview_response.json()["preview"]
    assert preview_payload["started_work"] is True
    assert preview_payload["requires_destructive_confirmation"] is True


def test_prepare_task_for_queue_closes_detached_active_assignment(app_client) -> None:
    app, client, _settings = app_client
    _block_id, _case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="bulk-release-detached-assignment",
        patient_mrn="BULK-REL-DETACHED-ASSIGNMENT",
        procedure_name="Bulk release detached assignment",
    )
    occurred_at = datetime.now(UTC)

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        assert task.current_assignment_decision_id is not None
        assert task.current_work_artifact_id is not None
        assignment_id = task.current_assignment_decision_id
        artifact_id = task.current_work_artifact_id
        task.current_assignment_decision_id = None
        session.add(task)
        session.commit()
        session.refresh(task)

        prepare_task_for_ownership_queue(session, task=task, occurred_at=occurred_at)
        session.commit()

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        assignment = session.get(AssignmentDecision, assignment_id)
        artifact = session.get(TaskWorkArtifact, artifact_id)

    assert task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert task.current_assignment_decision_id is None
    assert task.current_work_artifact_id is None
    assert assignment is not None
    assert assignment.ownership_ended_at == occurred_at
    assert assignment.ownership_end_reason == AssignmentOwnershipEndReason.RELEASED
    assert assignment.released_at == occurred_at
    assert artifact is not None
    assert artifact.status == TaskWorkArtifactStatus.RELEASED
    assert artifact.current_assignment_id is None


def test_bulk_release_endpoints_reject_case_insensitive_duplicate_public_task_ids(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, _case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="bulk-release-duplicate-public-id",
        patient_mrn="BULK-REL-DUP-PUBLIC",
        procedure_name="Bulk release duplicate public task id",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        case = session.get(Case, task.case_id)
        assert case is not None
        case.public_id_root = 0xABCDEF
        session.add(case)
        session.commit()
        session.refresh(task)
        canonical_task_id = _task_public_id_for(session, task)
        target = _release_preview_target_for_task(session, task)

    duplicate_task_id = canonical_task_id.lower()
    assert duplicate_task_id != canonical_task_id
    duplicate_target = {**target, "task_id": duplicate_task_id}

    _login(client, username="admin", password="admin-password")
    command_target = _release_command_target_for_preview(
        client,
        task_id=canonical_task_id,
        target=target,
    )
    duplicate_command_target = {**command_target, "task_id": duplicate_task_id}
    preview_response = client.post(
        "/api/admin/task-workspace/live/tasks/release/preview",
        json={"targets": [target, duplicate_target]},
    )
    assert preview_response.status_code == 400, preview_response.text
    assert "duplicate task" in preview_response.json()["detail"].lower()

    release_response = client.post(
        "/api/admin/task-workspace/live/tasks/release",
        json={
            "targets": [command_target, duplicate_command_target],
            "reason": "Reject canonical duplicate public IDs",
        },
    )
    assert release_response.status_code == 400, release_response.text
    assert "duplicate task" in release_response.json()["detail"].lower()


def test_bulk_release_endpoints_reject_stale_target_identity(app_client) -> None:
    app, client, _settings = app_client
    _block_id, _case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="bulk-release-stale-target",
        patient_mrn="BULK-REL-STALE-TARGET",
        procedure_name="Bulk release stale target",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        target = _release_preview_target_for_task(session, task)

    stale_uuid_target = {**target, "task_uuid": str(uuid4())}
    stale_role_target = {**target, "role": "C"}

    _login(client, username="admin", password="admin-password")
    command_target = _release_command_target_for_preview(client, task_id=task_id, target=target)
    stale_pairs = [
        (stale_uuid_target, {**command_target, "task_uuid": stale_uuid_target["task_uuid"]}),
        (stale_role_target, {**command_target, "role": stale_role_target["role"]}),
    ]
    for preview_target, release_target in stale_pairs:
        preview_response = client.post(
            "/api/admin/task-workspace/live/tasks/release/preview",
            json={"targets": [preview_target]},
        )
        assert preview_response.status_code == 409, preview_response.text
        assert "authoritative" in preview_response.json()["detail"].lower()

        release_response = client.post(
            "/api/admin/task-workspace/live/tasks/release",
            json={
                "targets": [release_target],
                "reason": "Reject stale target identity",
            },
        )
        assert release_response.status_code == 409, release_response.text
        assert "authoritative" in release_response.json()["detail"].lower()


def test_bulk_release_endpoints_reject_blank_reason(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="bulk-release-blank-reason",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="bulk_release_blank_reason_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "BULK-REL-BLANK-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Bulk release blank reason",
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
        plan_text="Initial bulk-release plan",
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
        b_target = _release_preview_target_for_task(session, b_task)

    command_targets = _bulk_release_command_targets_for_preview(client, targets=[b_target])
    release_response = client.post(
        "/api/admin/task-workspace/live/tasks/release",
        json={
            "targets": command_targets,
            "reason": "   ",
        },
    )

    assert release_response.status_code == 422, release_response.text


def test_bulk_release_endpoints_reject_unresolved_assignment_concerns(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-bulk-release-blocked",
        patient_mrn="BULK-REL-BLOCKED",
        procedure_name="Bulk release blocked by challenge",
    )

    with app.state.session_factory() as session:
        b_task = _task_record(session, task_id)
        assert b_task is not None
        reviewer_user_id = b_task.assignee_user_id
        assert reviewer_user_id is not None
        b_target = _release_preview_target_for_task(session, b_task)

    _login(client, username="admin", password="admin-password")
    command_targets = _bulk_release_command_targets_for_preview(client, targets=[b_target])
    client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(reviewer_user_id)},
    ).raise_for_status()

    preview_response = client.post(
        "/api/admin/task-workspace/live/tasks/release/preview",
        json={"targets": [b_target]},
    )
    assert preview_response.status_code == 409, preview_response.text
    assert "assignment concern" in preview_response.json()["detail"].lower()

    release_response = client.post(
        "/api/admin/task-workspace/live/tasks/release",
        json={
            "targets": command_targets,
            "reason": "Should be blocked by unresolved challenge",
        },
    )
    assert release_response.status_code == 409, release_response.text
    assert "assignment concern" in release_response.json()["detail"].lower()


def test_bulk_release_endpoints_reject_requests_containing_anes_a(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, b_task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-bulk-release-anes-a",
        patient_mrn="BULK-REL-A",
        procedure_name="Bulk release rejects Anes-A",
    )

    with app.state.session_factory() as session:
        a_task = _anes_task(session, case_id, StudyRole.A)
        b_task = _task_record(session, b_task_id)
        assert b_task is not None
        a_target = {
            "task_id": _task_public_id_for(session, a_task),
            "task_uuid": str(a_task.id),
            "role": "A",
            "assignment_decision_id": str(uuid4()),
            "task_work_artifact_id": str(uuid4()),
            "assignee_user_id": str(uuid4()),
        }
        b_target = _release_preview_target_for_task(session, b_task)
        original_assignee_user_id = b_task.assignee_user_id
        original_status = b_task.status

    _login(client, username="admin", password="admin-password")
    preview_response = client.post(
        "/api/admin/task-workspace/live/tasks/release/preview",
        json={"targets": [b_target, a_target]},
    )
    assert preview_response.status_code == 422, preview_response.text
    assert any(
        tuple(error.get("loc", ())) == ("body", "targets", 1, "role")
        and error.get("type") == "literal_error"
        for error in preview_response.json()["detail"]
    )

    release_response = client.post(
        "/api/admin/task-workspace/live/tasks/release",
        json={
            "targets": [b_target, a_target],
            "reason": "Should reject mixed bulk release with Anes-A",
        },
    )
    assert release_response.status_code == 422, release_response.text
    assert any(
        tuple(error.get("loc", ())) == ("body", "targets", 1, "role")
        and error.get("type") == "literal_error"
        for error in release_response.json()["detail"]
    )

    with app.state.session_factory() as session:
        refreshed_b_task = _task_record(session, b_task_id)

    assert refreshed_b_task is not None
    assert refreshed_b_task.assignee_user_id == original_assignee_user_id
    assert refreshed_b_task.status == original_status
