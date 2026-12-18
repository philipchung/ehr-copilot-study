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


def test_assignment_preview_task_stage_uses_assigned_preview_status() -> None:
    assert (
        task_stage_for_task_read(task_status="assigned", task_step=TaskStep.TASK_STARTED)
        == "assigned"
    )


def test_live_task_detail_includes_restrictions_and_candidates(app_client) -> None:
    app, client, _settings = app_client
    block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="live-task-detail-block",
        patient_mrn="LIVE-TASK-DETAIL-001",
        procedure_name="Live task detail workflow",
    )
    _login(client, username="admin", password="admin-password")
    draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert draft_response.status_code == 200, draft_response.text
    context_query = _working_draft_context_query(
        block_id,
        draft_response.json()["assignment_plan"]["working_draft"],
    )
    restriction_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{context_query}",
        json={
            "restricted_user_id": str(_user_id_for_username(app, "rater3")),
            "reason_note": "Coverage decision",
        },
    )
    assert restriction_response.status_code == 200, restriction_response.text

    response = client.get(f"/api/admin/task-workspace/live/tasks/{task_id}/detail")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["context"]["mode"] == "live"
    assert payload["case"]["case_id"] == case_id
    assert payload["task_key"] == "anes_b_evaluation"
    assert payload["active_restriction_count"] == 1
    assert payload["active_restrictions"][0]["restricted_user_id"] == str(
        _user_id_for_username(app, "rater3")
    )
    assert payload["candidate_users"]


def test_live_task_detail_rejects_non_evaluator_tasks(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="live-task-detail-anes-a",
        patient_mrn="LIVE-TASK-DETAIL-A",
        procedure_name="Live task detail rejects Anes-A",
    )
    with app.state.session_factory() as session:
        a_task = _anes_task(session, case_id, StudyRole.A)
        a_task_id = _task_public_id_for(session, a_task)

    _login(client, username="admin", password="admin-password")
    response = client.get(f"/api/admin/task-workspace/live/tasks/{a_task_id}/detail")

    assert response.status_code == 409, response.text
    assert "mutable evaluator tasks" in response.json()["detail"].lower()


def test_admin_task_workspace_supports_admin_queue_filter(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 8, 11, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="admin-queue-filter",
        start=block_start,
        end=datetime(2030, 8, 17, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="admin_queue_filter_anchor")

    _login(client, username="rater1", password="rater-password")
    case_ids: list[str] = []
    for index, procedure_name in enumerate(
        ("Queued evaluator case", "Live evaluator case"),
        start=1,
    ):
        response = client.post(
            "/api/cases",
            json=_case_create_payload(
                **{
                    "patient_mrn": f"QUEUE-FILTER-{index:03d}",
                    "procedure_date": f"2030-08-{12 + index:02d}",
                    "surgical_specialty": "General Surgery",
                    "procedure_name": procedure_name,
                }
            ),
        )
        assert response.status_code == 201, response.text
        case_ids.append(response.json()["id"])
        _post_anes_a_initial_plan_complete_workflow_command(
            client,
            app,
            case_id=case_ids[-1],
            form_json={"manual_chart_review": _manual_chart_review_payload()},
            plan_text=f"Initial plan {index}",
        )
        _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
            client,
            app,
            case_id=case_ids[-1],
            form_json=_chat_ehr_payload(),
        )

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    with app.state.session_factory() as session:
        queued_task = _anes_task(session, case_ids[0], StudyRole.B)
        queue_now = datetime(2030, 8, 13, 12, 0, tzinfo=UTC)
        session.add(
            AssignmentQueueItem(
                case_id=queued_task.case_id,
                block_id=block_id,
                role=StudyRole.B,
                task_id=None,
                status=AssignmentQueueStatus.OPEN,
                reason=AssignmentQueueReason.RELEASED_FOR_REVIEWER_EXPOSURE,
                opened_at=queue_now,
                created_at=queue_now,
                updated_at=queue_now,
            )
        )
        session.commit()

    queued_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}&role=B&admin_queue=yes"
    )
    assert queued_response.status_code == 200, queued_response.text
    queued_payload = queued_response.json()
    assert queued_payload["total"] == 1
    assert [item["case_id"] for item in queued_payload["items"]] == [str(case_ids[0])]
    assert queued_payload["items"][0]["in_admin_queue"] is True
    assert queued_payload["items"][0]["queue_reason"] == "released_for_reviewer_exposure"

    other_role_queued_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}&role=C&admin_queue=yes"
    )
    assert other_role_queued_response.status_code == 200, other_role_queued_response.text
    assert other_role_queued_response.json()["total"] == 0

    live_only_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}&role=B&admin_queue=no"
    )
    assert live_only_response.status_code == 200, live_only_response.text
    live_only_payload = live_only_response.json()
    assert live_only_payload["total"] == 1
    assert [item["case_id"] for item in live_only_payload["items"]] == [str(case_ids[1])]
    assert live_only_payload["items"][0]["in_admin_queue"] is False
    assert live_only_payload["items"][0]["queue_reason"] is None

    legacy_alias_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50"
        f"&block_id={block_id}&role=B&adminQueue=yes"
    )
    assert legacy_alias_response.status_code == 422, legacy_alias_response.text
    assert "admin_queue" in legacy_alias_response.text

    case_detail_response = client.get(f"/api/admin/cases/{case_ids[0]}")
    assert case_detail_response.status_code == 200, case_detail_response.text
    task_details = {
        detail["task_key"]: detail for detail in case_detail_response.json()["task_details"]
    }
    assert task_details["anes_b_evaluation"]["in_admin_queue"] is True
    assert task_details["anes_b_evaluation"]["queue_reason"] == "released_for_reviewer_exposure"
    assert task_details["anes_c_evaluation"]["in_admin_queue"] is False
    assert task_details["anes_c_evaluation"]["queue_reason"] is None


def test_admin_task_workspace_filters_bcd_by_completion_state_and_rejects_anes_a_role(
    app_client,
) -> None:
    app, client, _settings = app_client
    with app.state.session_factory() as session:
        users = {
            user.username: user
            for user in session.exec(
                select(User).where(User.username.in_(["rater1", "rater2"]))
            ).all()
        }
        rater1_id = users["rater1"].id
        rater2_id = users["rater2"].id
        occurred_at = datetime(2030, 8, 20, 18, 0, tzinfo=UTC)
        task_specs = [
            ("TASK-DRILLDOWN-A-COMPLETE", StudyRole.A, rater1_id, TaskStatus.TASK_LOCKED),
            ("TASK-DRILLDOWN-B-COMPLETE", StudyRole.B, rater2_id, TaskStatus.TASK_LOCKED),
            ("TASK-DRILLDOWN-B-PENDING", StudyRole.B, rater2_id, TaskStatus.TASK_IN_PROGRESS),
        ]
        for index, (patient_mrn, role, assignee_user_id, status) in enumerate(
            task_specs,
            start=1,
        ):
            case = Case(
                anes_a_user_id=rater1_id,
                rater_service="OR",
                patient_mrn=patient_mrn,
                patient_first_name="Task",
                patient_last_name=f"Drilldown {index}",
                index_accrued_at=occurred_at,
                procedure_date=occurred_at.date(),
                case_classification="outpatient_elective",
                surgical_specialty="General Surgery",
                procedure_name=f"Task drilldown case {index}",
            )
            session.add(case)
            session.flush()
            is_locked = status == TaskStatus.TASK_LOCKED
            _add_task_with_current_artifact(
                session,
                case_id=case.id,
                role=role,
                assignee_user_id=assignee_user_id,
                status=status,
                artifact_status=(
                    TaskWorkArtifactStatus.LOCKED if is_locked else TaskWorkArtifactStatus.ACTIVE
                ),
                task_step=(
                    TaskStep.SUBMITTED
                    if is_locked
                    else TaskStep.MANUAL_CHART_REVIEW
                    if role == StudyRole.A
                    else TaskStep.TASK_STARTED
                ),
                started_at=occurred_at,
                submitted_at=occurred_at if is_locked else None,
                locked_at=occurred_at if is_locked else None,
            )
        session.commit()

    _login(client, username="admin", password="admin-password")
    rejected_anes_a_response = client.get(
        "/api/admin/task-workspace/live/tasks"
        f"?page=1&page_size=50&role=A&rater_user_id={rater1_id}"
        "&completion_state=completed"
    )
    assert rejected_anes_a_response.status_code == 422, rejected_anes_a_response.text

    avoided_anes_a_response = client.get(
        "/api/admin/task-workspace/live/tasks"
        f"?page=1&page_size=50&rater_user_id={rater1_id}"
        "&live_task_status=task_locked"
    )
    assert avoided_anes_a_response.status_code == 200, avoided_anes_a_response.text
    assert avoided_anes_a_response.json()["total"] == 0

    legacy_status_response = client.get(
        "/api/admin/task-workspace/live/tasks"
        f"?page=1&page_size=50&role=B&rater_user_id={rater2_id}"
        "&status=task_locked"
    )
    assert legacy_status_response.status_code == 422, legacy_status_response.text

    broad_legacy_status_response = client.get(
        "/api/admin/task-workspace/live/tasks"
        f"?page=1&page_size=50&role=B&rater_user_id={rater2_id}"
        "&status=unassigned"
    )
    assert broad_legacy_status_response.status_code == 422, broad_legacy_status_response.text

    mixed_status_response = client.get(
        "/api/admin/task-workspace/live/tasks"
        f"?page=1&page_size=50&role=B&rater_user_id={rater2_id}"
        "&status=task_locked&live_task_status=task_assigned"
    )
    assert mixed_status_response.status_code == 422, mixed_status_response.text

    invalid_live_status_response = client.get(
        "/api/admin/task-workspace/live/tasks"
        f"?page=1&page_size=50&role=B&rater_user_id={rater2_id}"
        "&live_task_status=unassigned"
    )
    assert invalid_live_status_response.status_code == 422, invalid_live_status_response.text

    completed_b_response = client.get(
        "/api/admin/task-workspace/live/tasks"
        f"?page=1&page_size=50&role=B&rater_user_id={rater2_id}"
        "&completion_state=completed"
    )
    assert completed_b_response.status_code == 200, completed_b_response.text
    completed_b_payload = completed_b_response.json()
    assert completed_b_payload["total"] == 1
    assert completed_b_payload["items"][0]["role"] == "B"
    assert completed_b_payload["items"][0]["current"]["status"] == "task_locked"
    assert completed_b_payload["items"][0]["current"]["locked_at"] is not None

    pending_response = client.get(
        "/api/admin/task-workspace/live/tasks"
        f"?page=1&page_size=50&role=B&rater_user_id={rater2_id}"
        "&completion_state=pending"
    )
    assert pending_response.status_code == 200, pending_response.text
    pending_payload = pending_response.json()
    assert pending_payload["total"] == 1
    assert pending_payload["items"][0]["role"] == "B"
    assert pending_payload["items"][0]["current"]["status"] == "task_in_progress"
    assert pending_payload["items"][0]["current"]["locked_at"] is None


def test_admin_task_workspace_sorts_task_stage_and_rejects_legacy_task_step_sort(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 8, 24, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="task-stage-sort",
        start=block_start,
        end=datetime(2030, 8, 30, 23, 59, tzinfo=UTC),
    )
    occurred_at = datetime(2030, 8, 24, 18, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        task_specs = [
            (
                "TASK-STAGE-SORT-ASSIGNED-NO-ARTIFACT",
                TaskStatus.TASK_ASSIGNED,
                "Assigned No Artifact Stage",
                None,
            ),
            (
                "TASK-STAGE-SORT-EFFICIENCY",
                TaskStatus.TASK_IN_PROGRESS,
                "Efficiency Stage",
                TaskStep.EFFICIENCY_QUESTIONNAIRE,
            ),
            (
                "TASK-STAGE-SORT-PLAN",
                TaskStatus.TASK_IN_PROGRESS,
                "Plan Stage",
                TaskStep.PLAN,
            ),
        ]
        for patient_mrn, status, last_name, task_step in task_specs:
            case = Case(
                anes_a_user_id=rater.id,
                rater_service="OR",
                patient_mrn=patient_mrn,
                patient_first_name="Task",
                patient_last_name=last_name,
                index_accrued_at=occurred_at,
                procedure_date=occurred_at.date(),
                case_classification="outpatient_elective",
                surgical_specialty="General Surgery",
                procedure_name=last_name,
                block_id=block_id,
                accrual_block_id=block_id,
            )
            session.add(case)
            session.flush()
            if task_step is None:
                session.add(
                    Task(
                        case_id=case.id,
                        role=StudyRole.D,
                        assignee_user_id=rater.id,
                        status=status,
                    )
                )
            else:
                _add_task_with_current_artifact(
                    session,
                    case_id=case.id,
                    role=StudyRole.D,
                    assignee_user_id=rater.id,
                    status=status,
                    task_step=task_step,
                    started_at=occurred_at,
                )
        session.commit()

    _login(client, username="admin", password="admin-password")
    canonical_response = client.get(
        "/api/admin/task-workspace/live/tasks"
        f"?page=1&page_size=50&block_id={block_id}&role=D&sort_key=task_stage"
        "&sort_direction=asc"
    )
    assert canonical_response.status_code == 200, canonical_response.text
    canonical_items = canonical_response.json()["items"]
    assert [item["current"]["status"] for item in canonical_items] == [
        "task_assigned",
        "task_in_progress",
        "task_in_progress",
    ]
    assert [item["current"]["task_step"] for item in canonical_items] == [
        "task_started",
        "plan",
        "efficiency_questionnaire",
    ]
    assert [item["current"]["task_stage"] for item in canonical_items] == [
        "assigned",
        "plan",
        "efficiency_questionnaire",
    ]

    legacy_alias_response = client.get(
        "/api/admin/task-workspace/live/tasks"
        f"?page=1&page_size=50&block_id={block_id}&role=D&sort_key=task_step"
        "&sort_direction=asc"
    )
    assert legacy_alias_response.status_code == 422, legacy_alias_response.text

    assigned_filter_response = client.get(
        "/api/admin/task-workspace/live/tasks"
        f"?page=1&page_size=50&block_id={block_id}&role=D&task_stage=assigned"
    )
    assert assigned_filter_response.status_code == 200, assigned_filter_response.text
    assigned_payload = assigned_filter_response.json()
    assert assigned_payload["total"] == 1
    assert assigned_payload["items"][0]["current"]["task_stage"] == "assigned"
    assert assigned_payload["filter_options"]["task_stages"] == [
        {"value": "assigned", "label": "Assigned"}
    ]


def test_admin_task_workspace_uses_lifecycle_release_contract_on_rows_and_detail(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="task-release-eligibility-read-model",
        patient_mrn="TASK-RELEASE-ELIGIBILITY-001",
        procedure_name="Task release eligibility read model",
    )
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        assert task is not None
        assignment = session.exec(
            select(AssignmentDecision).where(
                AssignmentDecision.task_id == task.id,
                AssignmentDecision.ownership_ended_at.is_(None),
            )
        ).one()
        assert assignment.task_work_artifact_id is not None
        task.current_assignment_decision_id = assignment.id
        task.current_work_artifact_id = assignment.task_work_artifact_id
        session.add(task)
        session.commit()

    _login(client, username="admin", password="admin-password")
    list_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}&role=B"
    )
    assert list_response.status_code == 200, list_response.text
    matching_item = next(
        item for item in list_response.json()["items"] if item["current"]["task_id"] == task_id
    )
    assert "release_action" not in matching_item
    assert "release_eligibility" not in matching_item
    assert "admin_action_status" not in matching_item
    assert "needs_admin_action" not in matching_item
    expected_lifecycle_release_action = {
        "kind": "enabled",
        "task_id": task_id,
        "task_uuid": matching_item["current"]["task_uuid"],
        "role": "B",
        "assignment_decision_id": matching_item["lifecycle"]["release_action"][
            "assignment_decision_id"
        ],
        "task_work_artifact_id": matching_item["lifecycle"]["release_action"][
            "task_work_artifact_id"
        ],
        "assignee_user_id": matching_item["lifecycle"]["release_action"]["assignee_user_id"],
        "authority_key": matching_item["lifecycle"]["release_action"]["authority_key"],
        "reason_code": None,
        "reason": None,
    }
    assert expected_lifecycle_release_action["assignment_decision_id"] is not None
    assert expected_lifecycle_release_action["task_work_artifact_id"] is not None
    assert expected_lifecycle_release_action["assignee_user_id"] is not None
    assert expected_lifecycle_release_action["authority_key"].startswith("secondary-release:v1:")
    assert matching_item["lifecycle"] == {
        "release_action": {
            "kind": "enabled",
            "task_id": task_id,
            "task_uuid": matching_item["current"]["task_uuid"],
            "role": "B",
            "assignment_decision_id": expected_lifecycle_release_action["assignment_decision_id"],
            "task_work_artifact_id": expected_lifecycle_release_action["task_work_artifact_id"],
            "assignee_user_id": expected_lifecycle_release_action["assignee_user_id"],
            "authority_key": expected_lifecycle_release_action["authority_key"],
            "reason_code": None,
            "reason": None,
        },
        "findings": [],
        "finding_summary": {
            "status": "none",
            "primary_code": None,
            "categories": [],
        },
    }

    detail_response = client.get(f"/api/admin/task-workspace/live/tasks/{task_id}/detail")
    assert detail_response.status_code == 200, detail_response.text
    assert "release_action" not in detail_response.json()
    assert "release_eligibility" not in detail_response.json()
    assert detail_response.json()["lifecycle"] == {
        "release_action": expected_lifecycle_release_action,
        "findings": [],
        "finding_summary": {
            "status": "none",
            "primary_code": None,
            "categories": [],
        },
    }
    b_card = next(
        card for card in detail_response.json()["case"]["task_cards"] if card["role"] == "B"
    )
    assert b_card["current"]["task_id"] == task_id
    assert "release_action" not in b_card
    assert "release_eligibility" not in b_card

    case_list_response = client.get(f"/api/admin/cases?page=1&page_size=50&block_id={block_id}")
    assert case_list_response.status_code == 200, case_list_response.text
    case_list_item = next(
        item for item in case_list_response.json()["items"] if item["case_id"] == case_id
    )
    assert "release_action" not in _workspace_case_task_card(case_list_item, "B")
    assert "release_eligibility" not in _workspace_case_task_card(case_list_item, "B")
    release_target = {
        "task_id": task_id,
        "task_uuid": matching_item["current"]["task_uuid"],
        "role": "B",
        "assignment_decision_id": expected_lifecycle_release_action["assignment_decision_id"],
        "task_work_artifact_id": expected_lifecycle_release_action["task_work_artifact_id"],
        "assignee_user_id": expected_lifecycle_release_action["assignee_user_id"],
    }
    release_dialog_preview_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release/preview",
        json={"target": release_target},
    )
    assert release_dialog_preview_response.status_code == 200, release_dialog_preview_response.text
    release_dialog_action = release_dialog_preview_response.json()["preview"]["release_action"]
    release_dialog_command_target = release_dialog_preview_response.json()["preview"][
        "command_target"
    ]
    assert release_dialog_action["kind"] == "enabled"
    assert release_dialog_action["task_id"] == task_id
    assert release_dialog_action["task_uuid"] == matching_item["current"]["task_uuid"]
    assert release_dialog_action["role"] == "B"
    assert release_dialog_command_target["task_id"] == task_id
    assert release_dialog_command_target["authority_key"]
    assert "restriction_effects" in release_dialog_action
    assert "enabled" not in release_dialog_action
    assert "supports_create_restriction" not in release_dialog_action

    bulk_preview_response = client.post(
        "/api/admin/task-workspace/live/tasks/release/preview",
        json={"targets": [release_target]},
    )
    assert bulk_preview_response.status_code == 200, bulk_preview_response.text
    bulk_action = bulk_preview_response.json()["preview"]["release_actions"][0]
    bulk_command_target = bulk_preview_response.json()["preview"]["command_targets"][0]
    assert bulk_action == release_dialog_action
    assert bulk_command_target == release_dialog_command_target

    case_detail_response = client.get(f"/api/admin/cases/{case_id}")
    assert case_detail_response.status_code == 200, case_detail_response.text
    case_detail_payload = case_detail_response.json()
    case_detail_b_card = _workspace_case_task_card(case_detail_payload["case"], "B")
    assert "release_action" not in case_detail_b_card
    assert "release_eligibility" not in case_detail_b_card
    b_detail = next(
        detail
        for detail in case_detail_payload["task_details"]
        if detail["task_key"] == "anes_b_evaluation"
    )
    assert "release_action" not in b_detail
    assert "release_eligibility" not in b_detail
    assert b_detail["lifecycle"] == {
        "release_action": expected_lifecycle_release_action,
        "findings": [],
        "finding_summary": {
            "status": "none",
            "primary_code": None,
            "categories": [],
        },
    }
    c_detail = next(
        detail
        for detail in case_detail_payload["task_details"]
        if detail["task_key"] == "anes_c_evaluation"
    )
    assert "release_action" not in c_detail
    assert "release_eligibility" not in c_detail
    assert c_detail["lifecycle"]["release_action"] == {
        "kind": "no_target",
        "task_id": None,
        "task_uuid": None,
        "role": "C",
        "assignment_decision_id": None,
        "task_work_artifact_id": None,
        "assignee_user_id": None,
        "authority_key": None,
        "reason_code": "task_missing",
        "reason": None,
    }
    a_detail = next(
        detail
        for detail in case_detail_payload["task_details"]
        if detail["task_key"] == "anes_a_workflow"
    )
    assert "release_action" not in a_detail
    assert "release_eligibility" not in a_detail
    assert a_detail["lifecycle"] is None


def test_admin_live_task_read_model_prefers_current_artifact_over_stale_task_projection(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 6, 29, 0, 0, tzinfo=UTC)
    _create_block(
        client,
        block_id="admin-live-artifact-canonical",
        start=block_start,
        end=datetime(2030, 7, 5, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="admin_live_artifact_canonical")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="ADMIN-LIVE-CANONICAL",
            procedure_date="2030-06-30",
            surgical_specialty="General Surgery",
            procedure_name="Admin live artifact canonical",
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        rater_id = str(rater.id)
        case = _case_record(session, case_id)
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_LOCKED,
        )
        session.add(task)
        session.flush()
        task.status = TaskStatus.TASK_LOCKED
        task.assignee_user_id = rater.id
        attribution_block_id = case.block_id
        assert attribution_block_id is not None
        active_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=task.case_id,
            role=StudyRole.B,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.ACTIVE,
            attribution_block_id=attribution_block_id,
            task_step=TaskStep.PLAN,
            submitted_at=None,
            locked_at=None,
        )
        session.add(active_artifact)
        session.flush()
        historical_locked_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=task.case_id,
            role=StudyRole.B,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.LOCKED,
            attribution_block_id=attribution_block_id,
            task_step=TaskStep.SUBMITTED,
            submitted_at=block_start + timedelta(days=1),
            locked_at=block_start + timedelta(days=1, minutes=5),
            updated_at=block_start + timedelta(days=2),
        )
        session.add(historical_locked_artifact)
        session.flush()
        task.current_work_artifact_id = active_artifact.id
        session.add(task)
        session.commit()

    _login(client, username="admin", password="admin-password")
    completed_response = client.get(
        "/api/admin/task-workspace/live/tasks?page=1&page_size=50&role=B&completion_state=completed"
    )
    assert completed_response.status_code == 200, completed_response.text
    completed_ids = {row["case_id"] for row in completed_response.json()["items"]}
    assert case_id not in completed_ids

    historical_completed_response = client.get(
        "/api/admin/cases?page=1&page_size=50&workflow_role=B&workflow_progress=completed"
    )
    assert historical_completed_response.status_code == 200, historical_completed_response.text
    historical_completed_ids = {
        row["case_id"] for row in historical_completed_response.json()["items"]
    }
    assert case_id in historical_completed_ids
    historical_completed_row = next(
        row for row in historical_completed_response.json()["items"] if row["case_id"] == case_id
    )
    historical_completed_current = _workspace_case_task_card(
        historical_completed_row,
        "B",
    )["current"]
    assert historical_completed_current["task_step"] == "submitted"
    assert historical_completed_current["submitted_at"] is not None
    assert historical_completed_current["locked_at"] is not None

    pending_response = client.get(
        "/api/admin/task-workspace/live/tasks?page=1&page_size=50&role=B&completion_state=pending"
    )
    assert pending_response.status_code == 200, pending_response.text
    pending_row = next(row for row in pending_response.json()["items"] if row["case_id"] == case_id)
    assert pending_row["current"]["task_step"] == "plan"
    assert pending_row["current"]["submitted_at"] is None
    assert pending_row["current"]["locked_at"] is None
    pending_payload = pending_response.json()
    aggregates = pending_payload["aggregates"]
    matrix_cell = next(
        cell
        for cell in aggregates["matrix_cells"]
        if cell["rater_user_id"] == rater_id and cell["role"] == "B"
    )
    assert matrix_cell["completed_count"] == 0
    rater_summary = next(
        summary for summary in aggregates["rater_summaries"] if summary["user_id"] == rater_id
    )
    assert rater_summary["completed_count"] == 0
    task_summary = next(
        summary for summary in aggregates["task_summaries"] if summary["role"] == "B"
    )
    assert task_summary["completed_count"] == 0
