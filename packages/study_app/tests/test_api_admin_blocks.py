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


def _add_block_secondary_task_repair_fixture(
    app,
    client,
    *,
    label: str,
    add_case_level_protocol: bool = False,
) -> tuple[UUID, UUID]:
    block_start = datetime(2030, 6, 1, 0, 0, tzinfo=UTC)
    block_uuid = _create_block(
        client,
        block_id=label,
        start=block_start,
        end=block_start + timedelta(days=6, hours=23, minutes=59),
    )
    with app.state.session_factory() as session:
        block = session.get(StudyBlock, block_uuid)
        assert block is not None
        block.phase = BlockStatus.PHASE_2_ACTIVE
        session.add(block)
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        case = Case(
            block_id=block.id,
            accrual_block_id=block.id,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn=f"{label}-MRN",
            patient_first_name="Read",
            patient_last_name="Repair",
            index_accrued_at=block_start + timedelta(hours=12),
            procedure_date=(block_start + timedelta(days=1)).date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Block summary read repair",
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
            subset_selected=True,
        )
        persist_case_with_public_root(session, case=case)
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_ASSIGNED,
            created_at=block_start,
            updated_at=block_start,
        )
        session.add(task)
        session.flush()
        if add_case_level_protocol:
            session.add(
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case.id,
                    task_id=None,
                    block_id=block.id,
                    occurred_at=block_start + timedelta(hours=1),
                    payload_json={"reason": "case-level protocol boundary"},
                )
            )
        task_id = task.id
        session.commit()
    return block_uuid, task_id


def _assert_query_summary_exists(app, *, task_id: UUID) -> None:
    with app.state.session_factory() as session:
        summary = session.exec(
            select(SecondaryWorkflowQuerySummary).where(
                SecondaryWorkflowQuerySummary.task_uuid == task_id
            )
        ).first()
    assert summary is not None


def _assert_query_summary_missing(app, *, task_id: UUID) -> None:
    with app.state.session_factory() as session:
        summary = session.exec(
            select(SecondaryWorkflowQuerySummary).where(
                SecondaryWorkflowQuerySummary.task_uuid == task_id
            )
        ).first()
    assert summary is None


def _assert_accepted_version_exists(app, *, block_id: UUID) -> None:
    with app.state.session_factory() as session:
        accepted_version = session.exec(
            select(BlockPlanningAcceptedVersion).where(
                BlockPlanningAcceptedVersion.block_id == block_id
            )
        ).first()
    assert accepted_version is not None


def _assert_accepted_version_missing(app, *, block_id: UUID) -> None:
    with app.state.session_factory() as session:
        accepted_version = session.exec(
            select(BlockPlanningAcceptedVersion).where(
                BlockPlanningAcceptedVersion.block_id == block_id
            )
        ).first()
    assert accepted_version is None


def test_admin_block_readiness_commits_query_summary_read_repair(app_client) -> None:
    app, client, _settings = app_client
    block_uuid, task_id = _add_block_secondary_task_repair_fixture(
        app,
        client,
        label="readiness-summary-repair",
    )

    _login(client, username="admin", password="admin-password")
    response = client.get(f"/api/admin/dashboard/blocks/{block_uuid}/readiness")

    assert response.status_code == 200, response.text
    _assert_query_summary_exists(app, task_id=task_id)


def test_admin_block_intake_history_commits_query_summary_read_repair(app_client) -> None:
    app, client, _settings = app_client
    block_uuid, task_id = _add_block_secondary_task_repair_fixture(
        app,
        client,
        label="intake-history-summary-repair",
    )

    _login(client, username="admin", password="admin-password")
    response = client.get(f"/api/admin/blocks/{block_uuid}/intake-history")

    assert response.status_code == 200, response.text
    _assert_query_summary_exists(app, task_id=task_id)


def test_rater_block_list_hides_admin_counts_and_does_not_repair_summaries(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_uuid, task_id = _add_block_secondary_task_repair_fixture(
        app,
        client,
        label="rater-block-summary-boundary",
        add_case_level_protocol=True,
    )

    _login(client, username="rater1", password="rater-password")
    response = client.get("/api/admin/blocks")

    assert response.status_code == 200, response.text
    block_row = next(row for row in response.json() if row["id"] == str(block_uuid))
    assert block_row["live_admin_intervention_count"] == 0
    assert block_row["live_admin_action_counts"] == {
        "needs_reassignment": 0,
        "assignment_concern_escalated": 0,
        "protocol_deviation": 0,
    }
    _assert_query_summary_missing(app, task_id=task_id)
    _assert_accepted_version_missing(app, block_id=block_uuid)


def test_admin_block_list_includes_case_level_protocol_counts(app_client) -> None:
    app, client, _settings = app_client
    block_uuid, task_id = _add_block_secondary_task_repair_fixture(
        app,
        client,
        label="admin-block-summary-protocol",
        add_case_level_protocol=True,
    )

    _login(client, username="admin", password="admin-password")
    response = client.get("/api/admin/blocks")

    assert response.status_code == 200, response.text
    block_row = next(row for row in response.json() if row["id"] == str(block_uuid))
    assert block_row["live_admin_intervention_count"] == 1
    assert block_row["live_admin_action_counts"]["protocol_deviation"] == 1
    _assert_query_summary_exists(app, task_id=task_id)
    _assert_accepted_version_exists(app, block_id=block_uuid)


def test_admin_read_models_do_not_treat_submitted_step_without_timestamps_as_complete(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 6, 22, 0, 0, tzinfo=UTC)
    block_uuid = _create_block(
        client,
        block_id="readiness-submitted-step",
        start=block_start,
        end=datetime(2030, 6, 28, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="readiness_submitted_step")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="READY-STEP-0001",
            procedure_date="2030-06-23",
            surgical_specialty="General Surgery",
            procedure_name="Submitted step readiness",
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        case.subset_selected = True
        case.status = CaseStatus.CASE_PHASE_1_ACTIVE
        task = session.exec(
            select(Task).where(Task.case_id == case.id, Task.role == StudyRole.A)
        ).one()
        task.status = TaskStatus.TASK_ASSIGNED
        artifact = session.exec(
            select(TaskWorkArtifact).where(TaskWorkArtifact.task_id == task.id)
        ).one()
        artifact.task_step = TaskStep.SUBMITTED
        artifact.submitted_at = None
        artifact.locked_at = None
        session.add(case)
        session.add(task)
        session.add(artifact)
        session.commit()

    _login(client, username="admin", password="admin-password")
    readiness_response = client.get(f"/api/admin/dashboard/blocks/{block_uuid}/readiness")
    assert readiness_response.status_code == 200, readiness_response.text
    readiness_row = next(
        row for row in readiness_response.json()["case_rows"] if row["case_id"] == case_id
    )
    assert readiness_row["preview_ready"] is False
    assert readiness_row["anes_a_workflow_ready"] is False
    assert readiness_row["anes_a_evaluation_ready"] is False

    cases_response = client.get("/api/admin/cases?page=1&page_size=50")
    assert cases_response.status_code == 200, cases_response.text
    stage_counts = {
        item["key"]: item["count"] for item in cases_response.json()["summary"]["task_stage_counts"]
    }
    assert stage_counts.get("anes_a_complete", 0) == 0
