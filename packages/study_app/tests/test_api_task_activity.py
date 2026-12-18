# ruff: noqa: F403,F405,I001

from uuid import UUID, uuid4

import pytest

from .api_helpers import *
from study_app.models import (
    AssignmentDecision,
    Case,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.services.secondary_workflow_lifecycle import (
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.services.study_clock import now as study_now
from study_app.services.task_ownership import release_task_ownership_for_queue
from study_app.services.transitions.planner_publish_ownership import (
    publish_planner_assignment_ownership,
)
from study_app.services.workflow_common import sync_case_state


def _task_restriction_conflict_preview(
    client,
    *,
    task_id: str,
    context_query: str,
    restricted_user_id: UUID,
    reason_note: str,
    reason_code: str = "coverage_decision",
) -> dict:
    response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": reason_note,
            "reason_code": reason_code,
        },
    )
    assert response.status_code == 409, response.text
    return response.json()["conflict_preview"]


def _publish_replacement_owner_for_task(session, *, task, actor_user_id) -> User:
    case = session.get(Case, task.case_id)
    assert case is not None
    original_assignee_id = task.assignee_user_id
    assert original_assignee_id is not None
    active_assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
    assert active_assignment is not None
    replacement = session.exec(
        select(User).where(
            User.username != "admin",
            User.id != original_assignee_id,
        )
    ).first()
    assert replacement is not None
    assert case.block_id is not None
    publish_planner_assignment_ownership(
        session,
        case=case,
        role=task.role if isinstance(task.role, StudyRole) else StudyRole(str(task.role)),
        publish_block_id=case.block_id,
        planned_user_id=replacement.id,
        task=task,
        current_user_id=original_assignee_id,
        active_assignment=active_assignment,
        previous_assignment=active_assignment,
        accepted_version_id=uuid4(),
        accepted_version_number=9,
        actor_user_id=actor_user_id,
        occurred_at=datetime(2030, 3, 18, 18, 30, tzinfo=UTC),
    )
    session.flush()
    return replacement


def _release_secondary_task_for_reassignment_test_setup(
    session,
    *,
    task,
    assignment: AssignmentDecision,
    reason: str,
    case_obj: Case | None = None,
    sync_case: bool = True,
) -> AssignmentDecision:
    release_task_ownership_for_queue(
        session,
        task=task,
        assignment=assignment,
        reason=reason,
        timer_snapshot=None,
        occurred_at=study_now(session),
        actor_user_id=None,
    )
    if sync_case:
        target_case = case_obj or session.get(Case, task.case_id)
        if target_case is not None:
            sync_case_state(session, case=target_case)
    refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))
    return assignment


def _assignment_plan_with_planned_user(
    preview_payload: dict,
    *,
    case_uuid: str,
    task_key: str,
    user_id: str | None,
) -> dict:
    planned_assignments = {
        case_key: dict(task_map)
        for case_key, task_map in preview_payload["working_draft"][
            "planned_assignments_json"
        ].items()
    }
    planned_assignments.setdefault(case_uuid, {})[task_key] = user_id
    return {
        **preview_payload,
        "working_draft": {
            **preview_payload["working_draft"],
            "planned_assignments_json": planned_assignments,
        },
    }


def _prepare_secondary_task(
    app,
    client,
    *,
    block_slug: str,
    patient_mrn: str,
    procedure_name: str,
    role: StudyRole = StudyRole.B,
    block_start: datetime | None = None,
) -> tuple[UUID, str, str]:
    block_start = block_start or datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    procedure_date = (block_start + timedelta(days=1)).date().isoformat()
    if role == StudyRole.D:
        _set_runtime_goal_counts(
            client,
            component_1_goal_cases=1,
            component_4_goal_cases=1,
            reason=f"{block_slug}_force_subset_selection",
        )
    block_id = _create_block(
        client,
        block_id=block_slug,
        start=block_start,
        end=block_start + timedelta(days=6, hours=23, minutes=59),
    )
    _anchor_clock_within_block(client, start=block_start, reason=f"{block_slug}_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": patient_mrn,
                "procedure_date": procedure_date,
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
    if role == StudyRole.D:
        _post_anes_a_updated_plan_complete_workflow_command(
            client,
            app,
            case_id=case_id,
            plan_text="Updated anesthetic plan",
        )
        with app.state.session_factory() as session:
            a_task = _anes_task(session, case_id, StudyRole.A)
            a_task_id = _task_public_id_for(session, a_task)
        _post_task_submit_workflow_command(
            client,
            app,
            a_task_id,
            plan_text="Updated anesthetic plan",
            form_json={},
            questionnaire_json=_utility_questionnaire_payload(),
            self_reported_inactive_seconds=0,
        )

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    with app.state.session_factory() as session:
        b_task = _anes_task(session, case_id, role)
        case = resolve_case_by_public_id(session, case_id)
        assert case is not None
        assert b_task.assignee_user_id is not None
        reviewer = session.get(User, b_task.assignee_user_id)
        assert reviewer is not None
        public_task_id = task_public_id(b_task, case_root=case.public_id_root)

    return case_id, public_task_id, reviewer.username


def _attest_reviewer_eligible(client, app, task_id: str):
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        role = task.role if isinstance(task.role, StudyRole) else StudyRole(str(task.role))
    return _post_reviewer_eligibility_workflow_command(
        client,
        app,
        task_id,
        role=role,
        decision="attested_eligible",
    )


def _mark_reviewer_attested(app, task_id: str) -> None:
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        assert assignment is not None
        assert task.assignee_user_id is not None
        assignment.reviewer_eligibility_status = ReviewerEligibilityStatus.ATTESTED_ELIGIBLE
        assignment.reviewer_eligibility_recorded_at = study_now(session)
        assignment.reviewer_eligibility_recorded_by_user_id = task.assignee_user_id
        assignment.reviewer_eligibility_note = "Test setup attestation."
        session.add(assignment)
        session.commit()


def _capture_task_activity_collision_logs(monkeypatch) -> list[dict]:
    from study_app.routes import tasks as task_routes

    records: list[dict] = []

    class CapturingLogger:
        def warning(self, message: str, *, extra: dict | None = None) -> None:
            records.append({"message": message, "extra": extra or {}})

    monkeypatch.setattr(task_routes, "logger", CapturingLogger())
    return records


def test_live_task_activity_requires_current_artifact_pointer(app_client) -> None:
    app, client, _settings = app_client
    _case_id, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-live-work-artifact-pointer",
        patient_mrn="LIVE-WORK-POINTER-001",
        procedure_name="Live work pointer boundary",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    lease_identity = _acquire_task_edit_lease(client, app, task_id)

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact_id = task.current_work_artifact_id
        assert artifact_id is not None
        task.current_work_artifact_id = None
        session.add(task)
        session.commit()

    response = client.post(
        f"/api/tasks/{task_id}/activity",
        json={
            "lease_identity": lease_identity,
            "event_type": "TASK_STARTED",
            "task_work_artifact_id": str(artifact_id),
            "raw_elapsed_seconds": 90,
            "system_active_seconds": 70,
            "metadata": {"source": "strict-pointer-test"},
        },
    )

    assert response.status_code == 500, response.text
    with app.state.session_factory() as session:
        artifact = session.get(TaskWorkArtifact, artifact_id)
    assert artifact is not None
    assert artifact.status == TaskWorkArtifactStatus.ACTIVE
    assert artifact.raw_elapsed_seconds == 0
    assert artifact.system_active_seconds == 0


def test_live_task_activity_requires_artifact_assignment_pointer_match(app_client) -> None:
    app, client, _settings = app_client
    _case_id, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-live-work-assignment-pointer",
        patient_mrn="LIVE-WORK-ASSIGNMENT-001",
        procedure_name="Live work assignment boundary",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    lease_identity = _acquire_task_edit_lease(client, app, task_id)

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        artifact_id = artifact.id
        assert task.current_assignment_decision_id is not None
        artifact.current_assignment_id = None
        session.add(artifact)
        session.commit()

    response = client.post(
        f"/api/tasks/{task_id}/activity",
        json={
            "lease_identity": lease_identity,
            "event_type": "TASK_STARTED",
            "task_work_artifact_id": str(artifact_id),
            "raw_elapsed_seconds": 90,
            "system_active_seconds": 70,
            "metadata": {"source": "strict-assignment-test"},
        },
    )

    assert response.status_code == 500, response.text


def test_task_context_and_activity_for_assigned_task(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-task-context",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    assert block_id
    _anchor_clock_within_block(client, start=block_start, reason="block_task_context_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "33333",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "Orthopedic Surgery & Podiatry",
                "procedure_name": "ACL Reconstruction",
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
    uninitialized_preview_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}"
    )
    assert uninitialized_preview_response.status_code == 409, uninitialized_preview_response.text
    assert (
        uninitialized_preview_response.json()["detail"]
        == "Assignment preview must be initialized for this block."
    )

    with app.state.session_factory() as session:
        preview_snapshot = session.exec(
            select(BlockPreviewSnapshot).where(BlockPreviewSnapshot.block_id == block_id)
        ).first()
        planner_draft = session.exec(
            select(BlockPlanningDraft).where(BlockPlanningDraft.block_id == block_id)
        ).first()

    assert preview_snapshot is None
    assert planner_draft is None

    preview_response = _generate_assignment_preview(client, block_id)
    assert preview_response.status_code == 200, preview_response.text
    preview_payload = _assignment_plan_payload(preview_response)
    preview = preview_payload["preview"]
    block_summary = preview_payload["block"]
    assert preview["finalized_case_count"] == 1
    assert preview["generated_at"] is not None
    assert preview["source_block_updated_at"] is not None
    assert preview["is_stale"] is False
    assert preview["predicted_assignments"]
    assert preview["finalized_cases"][0]["case_id"] == case_response.json()["id"]
    assert preview["finalized_cases"][0]["surgical_specialty"] == "Orthopedic Surgery & Podiatry"
    assert preview["finalized_cases"][0]["anes_a_user_id"]
    assert "anes_a_display_name" in preview["finalized_cases"][0]
    assert preview["predicted_assignments"][0]["candidate_map"]["B"]
    assert "display_name" in preview["predicted_assignments"][0]["candidate_map"]["B"][0]
    assert block_summary["phase"] == "phase_1_active"
    assert block_summary["draft_view_available"] is True
    assert block_summary["default_view_mode"] == "live"
    assert block_summary["live_view_available"] is True

    preview_get_response = _get_assignment_preview_snapshot(client, block_id)
    assert preview_get_response.status_code == 200, preview_get_response.text
    preview_get_payload = _assignment_plan_payload(preview_get_response)
    preview_get = preview_get_payload["preview"]
    assert preview_get["block_id"] == preview["block_id"]
    assert _parse_api_datetime(preview_get["generated_at"]) == _parse_api_datetime(
        preview["generated_at"]
    )
    assert preview_get["finalized_cases"][0]["case_id"] == preview["finalized_cases"][0]["case_id"]
    assert (
        preview_get["predicted_assignments"][0]["surgical_specialty"]
        == "Orthopedic Surgery & Podiatry"
    )
    assert preview_get_payload["block"]["draft_view_available"] is True

    _close_block(client, block_id)
    publish_response = _publish_assignment_preview(client, block_id)
    assert publish_response.status_code == 200, publish_response.text
    assert publish_response.json()["publish"]["published_count"] >= 1

    planner_response = _get_assignment_preview_snapshot(client, block_id)
    assert planner_response.status_code == 200, planner_response.text
    planner = _assignment_plan_payload(planner_response)
    assert planner["task_rows"]
    b_row = next(row for row in planner["task_rows"] if row["task_key"] == "anes_b_evaluation")
    assert b_row["current_assignee_user_id"] == b_row["planned_assignee_user_id"]
    assert b_row["planned_assignee_display_name"]
    assert b_row["planned_assignee_display_name"] != b_row["planned_assignee_user_id"]
    assert b_row["is_changed_from_current"] is False

    recompute_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft/recompute",
        json={},
    )
    assert recompute_response.status_code == 200, recompute_response.text
    recomputed_b_row = next(
        row
        for row in _assignment_plan_payload(recompute_response)["task_rows"]
        if row["task_key"] == "anes_b_evaluation"
    )
    assert (
        recomputed_b_row["current_assignee_user_id"] == recomputed_b_row["planned_assignee_user_id"]
    )
    assert recomputed_b_row["planned_assignee_display_name"]
    assert (
        recomputed_b_row["planned_assignee_display_name"]
        != recomputed_b_row["planned_assignee_user_id"]
    )
    assert recomputed_b_row["is_changed_from_current"] is False

    _login(client, username="rater2", password="rater2-password")
    tasks_response = client.get("/api/tasks")
    assert tasks_response.status_code == 200, tasks_response.text
    b_task = next(task for task in tasks_response.json() if task["role"] == "B")

    context_response = client.get(f"/api/tasks/{b_task['id']}/context")
    assert context_response.status_code == 200, context_response.text
    context = context_response.json()
    assert context["workflow"]["questionnaire_kind"] == "utility"
    assert context["workflow"]["source_panels"] == [
        "manual_chart_review",
        "chat_ehr_chart_review",
        "plan",
    ]
    assert [step["key"] for step in context["workflow"]["steps"]] == [
        "plan",
        "utility_questionnaire",
        "submitted",
    ]
    with app.state.session_factory() as session:
        b_task_record = _task_record(session, b_task["id"])
        draft_rows = session.exec(
            select(TaskDraft).where(TaskDraft.task_id == b_task_record.id)
        ).all()
        assert draft_rows == []

    repeated_context_response = client.get(f"/api/tasks/{b_task['id']}/context")
    assert repeated_context_response.status_code == 200, repeated_context_response.text
    repeated_context = repeated_context_response.json()
    assert repeated_context["draft"] is None
    with app.state.session_factory() as session:
        b_task_record = _task_record(session, b_task["id"])
        repeated_draft_rows = session.exec(
            select(TaskDraft).where(TaskDraft.task_id == b_task_record.id)
        ).all()
        assert repeated_draft_rows == []
    assert context["workflow"]["steps"][0]["can_view"] is True
    assert context["workflow"]["steps"][0]["can_edit"] is False
    assert context["workflow"]["steps"][0]["is_current"] is True
    assert context["workflow"]["steps"][1]["can_view"] is False
    assert context["workflow"]["can_edit"] is False
    assert context["workflow"]["reviewer_attestation_required"] is True
    assert context["workflow"]["reviewer_eligibility_status"] == "pending"
    assert context["draft"] is None
    eligibility_response = _attest_reviewer_eligible(client, app, b_task["id"])
    assert eligibility_response.status_code == 200, eligibility_response.text

    editable_context_response = client.get(f"/api/tasks/{b_task['id']}/context")
    assert editable_context_response.status_code == 200, editable_context_response.text
    editable_context = editable_context_response.json()
    assert editable_context["workflow"]["can_edit"] is True
    assert editable_context["workflow"]["reviewer_attestation_required"] is False
    assert editable_context["workflow"]["reviewer_eligibility_status"] == "attested_eligible"
    assert editable_context["workflow"]["steps"][0]["can_edit"] is True
    assert editable_context["draft"] is None

    first_save_response = client.post(
        f"/api/tasks/{b_task['id']}/draft",
        json=_with_task_edit_lease(
            client,
            app,
            b_task["id"],
            {
                "draft_version": editable_context["current_work_artifact"]["draft_version"],
                "base_final_version": editable_context["current_work_artifact"]["final_version"],
                "plan_text": "Bootstrap utility plan",
                "form_json": {},
                "questionnaire_json": _utility_questionnaire_payload(),
            },
        ),
    )
    assert first_save_response.status_code == 200, first_save_response.text

    saved_context_response = client.get(f"/api/tasks/{b_task['id']}/context")
    assert saved_context_response.status_code == 200, saved_context_response.text
    saved_context = saved_context_response.json()
    assert saved_context["draft"] is not None
    assert (
        saved_context["draft"]["draft_version"]
        == first_save_response.json()["draft"]["draft_version"]
    )

    start_response = client.post(
        f"/api/tasks/{b_task['id']}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            b_task["id"],
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 5,
                "system_active_seconds": 5,
                "metadata": {"source": "test"},
            },
        ),
    )
    assert start_response.status_code == 200, start_response.text
    assert start_response.json()["current_work_artifact"]["timer_state"] == "running"

    pause_response = client.post(
        f"/api/tasks/{b_task['id']}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            b_task["id"],
            {
                "event_type": "TASK_PAUSED",
                "raw_elapsed_seconds": 30,
                "system_active_seconds": 18,
                "metadata": {"reason": "idle"},
            },
        ),
    )
    assert pause_response.status_code == 200, pause_response.text
    assert pause_response.json()["current_work_artifact"]["timer_state"] == "paused"

    with app.state.session_factory() as session:
        stored_task = _task_record(session, b_task["id"])
        stored_artifact = _task_work_artifact_record(session, stored_task)
        events = session.exec(
            select(TaskEvent)
            .where(TaskEvent.task_id == _task_uuid(session, b_task["id"]))
            .order_by(sql_attr(TaskEvent.occurred_at))
        ).all()

    assert stored_task is not None
    assert stored_task.status == TaskStatus.TASK_IN_PROGRESS
    assert stored_artifact.timer_state == TaskTimerState.PAUSED
    assert stored_artifact.raw_elapsed_seconds >= 0
    assert stored_artifact.system_active_seconds <= stored_artifact.raw_elapsed_seconds
    assert {event.event_type for event in events} >= {
        TaskEventType.TASK_OPENED,
        TaskEventType.TASK_STARTED,
        TaskEventType.TASK_PAUSED,
    }


def test_secondary_activity_can_start_before_attestation_without_unlocking_editing(
    app_client,
) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-activity-before-attestation",
        patient_mrn="ACTIVITY-BEFORE-ATTEST-001",
        procedure_name="Activity before attestation case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 5,
                "system_active_seconds": 5,
                "metadata": {"source": "pre_attestation_timer"},
            },
        ),
    )
    assert start_response.status_code == 200, start_response.text
    assert start_response.json()["current_work_artifact"]["timer_state"] == "running"

    context_response = client.get(f"/api/tasks/{task_id}/context")
    assert context_response.status_code == 200, context_response.text
    workflow = context_response.json()["workflow"]
    assert workflow["reviewer_attestation_required"] is True
    assert workflow["can_edit"] is False


def test_task_started_activity_sets_core_engagement_state(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    _, first_task_id, first_reviewer = _prepare_secondary_task(
        app,
        client,
        block_slug="block-started-activity-first",
        patient_mrn="PARITY-START-001",
        procedure_name="Started activity first case",
    )
    _, activity_task_id, activity_reviewer = _prepare_secondary_task(
        app,
        client,
        block_slug="block-start-activity-parity",
        patient_mrn="PARITY-START-002",
        procedure_name="Start activity parity case",
        block_start=datetime(2030, 3, 21, 0, 0, tzinfo=UTC),
    )

    _login(client, username=first_reviewer, password=_reviewer_password(first_reviewer))
    assert _attest_reviewer_eligible(client, app, first_task_id).status_code == 200
    first_response = client.post(
        f"/api/tasks/{first_task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            first_task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 0,
                "system_active_seconds": 0,
                "metadata": {"source": "started_activity"},
            },
        ),
    )
    assert first_response.status_code == 200, first_response.text
    first_body = first_response.json()
    assert first_body["task"]["id"] == first_task_id
    assert first_body["current_work_artifact"]["task_id"] == first_task_id
    assert first_body["current_work_artifact"]["status"] == "active"
    assert first_body["current_work_artifact"]["timer_state"] == "running"
    assert first_body["current_work_artifact"]["started_at"] is not None
    assert first_body["draft"]["task_work_artifact_id"] == first_body["current_work_artifact"]["id"]

    _login(client, username=activity_reviewer, password=_reviewer_password(activity_reviewer))
    assert _attest_reviewer_eligible(client, app, activity_task_id).status_code == 200
    activity_response = client.post(
        f"/api/tasks/{activity_task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            activity_task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 5,
                "system_active_seconds": 5,
                "metadata": {"source": "parity"},
            },
        ),
    )
    assert activity_response.status_code == 200, activity_response.text
    activity_body = activity_response.json()
    assert activity_body["task"]["id"] == activity_task_id
    assert activity_body["current_work_artifact"]["task_id"] == activity_task_id
    assert activity_body["current_work_artifact"]["status"] == "active"
    assert activity_body["current_work_artifact"]["timer_state"] == "running"
    assert activity_body["current_work_artifact"]["started_at"] is not None
    assert (
        activity_body["draft"]["task_work_artifact_id"]
        == activity_body["current_work_artifact"]["id"]
    )

    with app.state.session_factory() as session:
        first_task = _task_record(session, first_task_id)
        activity_task = _task_record(session, activity_task_id)
        first_artifact = (
            current_task_work_artifact(session, task=first_task) if first_task is not None else None
        )
        activity_artifact = (
            current_task_work_artifact(session, task=activity_task)
            if activity_task is not None
            else None
        )
        first_events = session.exec(
            select(TaskEvent)
            .where(TaskEvent.task_id == _task_uuid(session, first_task_id))
            .order_by(sql_attr(TaskEvent.occurred_at))
        ).all()
        activity_events = session.exec(
            select(TaskEvent)
            .where(TaskEvent.task_id == _task_uuid(session, activity_task_id))
            .order_by(sql_attr(TaskEvent.occurred_at))
        ).all()

    assert first_task is not None
    assert activity_task is not None
    for task, artifact in ((first_task, first_artifact), (activity_task, activity_artifact)):
        assert artifact is not None
        assert artifact.opened_at is not None
        assert artifact.started_at is not None
        assert task.status == TaskStatus.TASK_IN_PROGRESS
        assert artifact.task_step == TaskStep.PLAN
        assert artifact.draft_version >= 1
    assert [
        event.event_type for event in first_events if event.event_type == TaskEventType.TASK_OPENED
    ] == [TaskEventType.TASK_OPENED]
    assert [
        event.event_type for event in first_events if event.event_type == TaskEventType.TASK_STARTED
    ] == [TaskEventType.TASK_STARTED]
    assert [
        event.event_type
        for event in activity_events
        if event.event_type == TaskEventType.TASK_OPENED
    ] == [TaskEventType.TASK_OPENED]
    assert [
        event.event_type
        for event in activity_events
        if event.event_type == TaskEventType.TASK_STARTED
    ] == [TaskEventType.TASK_STARTED]


def test_task_engagement_preserves_overdue_statuses(app_client) -> None:
    app, client, _settings = app_client
    tasks = [
        (
            "block-overdue-started-activity",
            "OVERDUE-START-001",
            "Overdue started activity",
            TaskStatus.TASK_OVERDUE_WARNING,
            "start",
        ),
        (
            "block-overdue-started-activity-escalated",
            "OVERDUE-ACTIVITY-001",
            "Overdue started activity escalated",
            TaskStatus.TASK_OVERDUE_ESCALATED,
            "started_activity",
        ),
        (
            "block-overdue-resumed-activity",
            "OVERDUE-RESUME-001",
            "Overdue resumed activity",
            TaskStatus.TASK_OVERDUE_WARNING,
            "resumed_activity",
        ),
    ]
    prepared: list[tuple[str, str, TaskStatus, str]] = []
    for index, (block_slug, mrn, procedure_name, status, action) in enumerate(tasks):
        _case_id, task_id, reviewer_username = _prepare_secondary_task(
            app,
            client,
            block_slug=block_slug,
            patient_mrn=mrn,
            procedure_name=procedure_name,
            block_start=datetime(2030, 4, 1 + (index * 7), 0, 0, tzinfo=UTC),
        )
        with app.state.session_factory() as session:
            task = _task_record(session, task_id)
            task.status = status
            session.add(task)
            session.commit()
        prepared.append((task_id, reviewer_username, status, action))

    for task_id, reviewer_username, _status, action in prepared:
        _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
        _attest_reviewer_eligible(client, app, task_id).raise_for_status()
        if action == "start":
            response = client.post(
                f"/api/tasks/{task_id}/activity",
                json=_with_task_edit_lease(
                    client,
                    app,
                    task_id,
                    {
                        "event_type": "TASK_STARTED",
                        "raw_elapsed_seconds": 0,
                        "system_active_seconds": 0,
                        "metadata": {"source": "start"},
                    },
                ),
            )
        else:
            response = client.post(
                f"/api/tasks/{task_id}/activity",
                json=_with_task_edit_lease(
                    client,
                    app,
                    task_id,
                    {
                        "event_type": (
                            "TASK_STARTED" if action == "started_activity" else "TASK_RESUMED"
                        ),
                        "raw_elapsed_seconds": 10,
                        "system_active_seconds": 8,
                        "metadata": {"source": action},
                    },
                ),
            )
        assert response.status_code == 200, response.text

    with app.state.session_factory() as session:
        for task_id, _reviewer_username, expected_status, _action in prepared:
            task = _task_record(session, task_id)
            artifact = _task_work_artifact_record(session, task)
            assert task.status == expected_status
            assert artifact.opened_at is not None
            assert artifact.started_at is not None
            assert artifact.task_step == TaskStep.PLAN


def test_plan_complete_direct_call_implicitly_engages_and_preserves_status_rules(
    app_client,
) -> None:
    app, client, _settings = app_client
    assigned_case_id, assigned_task_id, assigned_reviewer = _prepare_secondary_task(
        app,
        client,
        block_slug="block-direct-plan-assigned",
        patient_mrn="DIRECT-PLAN-ASSIGNED-001",
        procedure_name="Direct plan assigned",
    )
    _overdue_case_id, overdue_task_id, overdue_reviewer = _prepare_secondary_task(
        app,
        client,
        block_slug="block-direct-plan-overdue",
        patient_mrn="DIRECT-PLAN-OVERDUE-001",
        procedure_name="Direct plan overdue",
        block_start=datetime(2030, 3, 21, 0, 0, tzinfo=UTC),
    )
    with app.state.session_factory() as session:
        overdue_task = _task_record(session, overdue_task_id)
        overdue_task.status = TaskStatus.TASK_OVERDUE_ESCALATED
        session.add(overdue_task)
        session.commit()

    for task_id, reviewer_username, plan_text in [
        (assigned_task_id, assigned_reviewer, f"Plan for {assigned_case_id}"),
        (overdue_task_id, overdue_reviewer, "Plan for overdue direct completion"),
    ]:
        _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
        _attest_reviewer_eligible(client, app, task_id).raise_for_status()
        response = _post_secondary_plan_complete_workflow_command(
            client,
            app,
            task_id,
            plan_text=plan_text,
            timer_snapshot={
                "raw_elapsed_seconds": 25,
                "system_active_seconds": 20,
            },
        )
        assert response.status_code == 200, response.text
        response_body = _workflow_command_result(response)
        assert response_body["task"]["id"] == task_id
        assert response_body["current_work_artifact"]["task_id"] == task_id
        assert response_body["current_work_artifact"]["status"] == "active"
        assert response_body["current_work_artifact"]["task_step"] == "utility_questionnaire"
        assert response_body["current_work_artifact"]["timer_state"] == "paused"
        assert response_body["current_work_artifact"]["plan_completed_at"] is not None
        assert (
            response_body["draft"]["draft_version"]
            == response_body["current_work_artifact"]["draft_version"]
        )

    with app.state.session_factory() as session:
        assigned_task = _task_record(session, assigned_task_id)
        overdue_task = _task_record(session, overdue_task_id)
        assigned_artifact = _task_work_artifact_record(session, assigned_task)
        overdue_artifact = _task_work_artifact_record(session, overdue_task)
        assigned_events = session.exec(
            select(TaskEvent)
            .where(TaskEvent.task_id == assigned_task.id)
            .order_by(sql_attr(TaskEvent.occurred_at))
        ).all()

    assert assigned_task.status == TaskStatus.TASK_IN_PROGRESS
    assert overdue_task.status == TaskStatus.TASK_OVERDUE_ESCALATED
    for artifact in (assigned_artifact, overdue_artifact):
        assert artifact.opened_at is not None
        assert artifact.started_at is not None
        assert artifact.task_step == TaskStep.UTILITY_QUESTIONNAIRE
        assert artifact.timer_state == TaskTimerState.PAUSED
        assert artifact.draft_version >= 1
    engaged_event_types = [
        event.event_type
        for event in assigned_events
        if event.event_type
        in {
            TaskEventType.TASK_OPENED,
            TaskEventType.TASK_STARTED,
            TaskEventType.PLAN_COMPLETED,
        }
    ]
    assert engaged_event_types == [
        TaskEventType.TASK_STARTED,
        TaskEventType.TASK_OPENED,
        TaskEventType.PLAN_COMPLETED,
    ]


def test_plan_complete_stale_draft_version_is_audit_only_for_terminal_command(
    app_client,
) -> None:
    app, client, _settings = app_client
    _case_id, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-direct-plan-stale-version",
        patient_mrn="DIRECT-PLAN-STALE-001",
        procedure_name="Direct plan stale draft",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _attest_reviewer_eligible(client, app, task_id).raise_for_status()
    response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_PLAN_COMPLETE",
        expected_draft_version=_task_draft_version(app, task_id) + 1,
        plan_text="Stale draft terminal payload is authoritative",
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        draft_rows = session.exec(select(TaskDraft).where(TaskDraft.task_id == task.id)).all()

    assert artifact.opened_at is not None
    assert artifact.started_at is not None
    assert artifact.task_step == TaskStep.UTILITY_QUESTIONNAIRE
    assert task.status == TaskStatus.TASK_IN_PROGRESS
    assert len(draft_rows) == 1
    assert draft_rows[0].plan_text == "Stale draft terminal payload is authoritative"


def test_plan_complete_stale_base_final_version_does_not_implicitly_engage(app_client) -> None:
    app, client, _settings = app_client
    _case_id, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-direct-plan-stale-final-version",
        patient_mrn="DIRECT-PLAN-STALE-FINAL-001",
        procedure_name="Direct plan stale final version",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _attest_reviewer_eligible(client, app, task_id).raise_for_status()
    response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_PLAN_COMPLETE",
        expected_draft_version="current",
        expected_final_version=1,
        plan_text="Stale base final version should not engage",
        expect_completed=False,
    )
    _assert_workflow_command_rejected(response, detail="Base final version conflict.")

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        draft_rows = session.exec(select(TaskDraft).where(TaskDraft.task_id == task.id)).all()

    assert artifact.opened_at is None
    assert artifact.started_at is None
    assert task.status == TaskStatus.TASK_ASSIGNED
    assert draft_rows == []


def test_task_activity_is_idempotent_for_duplicate_activity_id(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-activity-idempotent",
        patient_mrn="ACTIVITY-IDEMPOTENT-001",
        procedure_name="Duplicate activity id case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _mark_reviewer_attested(app, task_id)

    activity_id = str(uuid4())
    payload = {
        "event_type": "TASK_STARTED",
        "raw_elapsed_seconds": 5,
        "system_active_seconds": 4,
        "metadata": {"source": "idempotency"},
        "activity_id": activity_id,
    }
    first_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(client, app, task_id, payload),
    )
    second_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(client, app, task_id, payload),
    )

    assert first_response.status_code == 200, first_response.text
    assert second_response.status_code == 200, second_response.text

    with app.state.session_factory() as session:
        matching_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.activity_id == UUID(activity_id),
            )
        ).all()

    assert len(matching_events) == 1


def test_task_activity_duplicate_allows_changed_client_sent_at_before_validation(
    app_client,
) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-activity-sent-at-audit",
        patient_mrn="ACTIVITY-SENT-AT-AUDIT-001",
        procedure_name="Duplicate sent-at audit case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _mark_reviewer_attested(app, task_id)

    anchor = datetime.now(UTC) - timedelta(minutes=2)
    start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "client_event_id": "sent-at-start",
                "client_id": "timer-client",
                "client_session_id": "timer-session",
                "client_sequence": 1,
                "client_occurred_at": anchor.isoformat(),
                "client_sent_at": (anchor + timedelta(seconds=1)).isoformat(),
            },
        ),
    )
    assert start_response.status_code == 200, start_response.text

    heartbeat_payload = {
        "event_type": "TASK_HEARTBEAT",
        "client_event_id": "sent-at-heartbeat",
        "client_id": "timer-client",
        "client_session_id": "timer-session",
        "client_sequence": 2,
        "client_occurred_at": (anchor + timedelta(seconds=10)).isoformat(),
        "client_sent_at": (anchor + timedelta(seconds=11)).isoformat(),
        "metadata": {"source": "sent-at-audit"},
    }
    first_heartbeat_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(client, app, task_id, heartbeat_payload),
    )
    assert first_heartbeat_response.status_code == 200, first_heartbeat_response.text

    implausible_sent_at = datetime.now(UTC) + timedelta(minutes=10)
    duplicate_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {**heartbeat_payload, "client_sent_at": implausible_sent_at.isoformat()},
        ),
    )
    assert duplicate_response.status_code == 200, duplicate_response.text

    new_event_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                **heartbeat_payload,
                "client_event_id": "sent-at-heartbeat-new",
                "client_sequence": 3,
                "client_sent_at": implausible_sent_at.isoformat(),
            },
        ),
    )
    assert new_event_response.status_code == 409, new_event_response.text
    assert (
        new_event_response.json()["detail"]
        == "Timer event client timestamps are outside the allowed clock skew."
    )

    with app.state.session_factory() as session:
        heartbeat_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.event_type == TaskEventType.TASK_HEARTBEAT,
            )
        ).all()

    assert [event.client_event_id for event in heartbeat_events] == ["sent-at-heartbeat"]
    assert heartbeat_events[0].client_sent_at == anchor + timedelta(seconds=11)


def test_task_activity_rejects_new_timer_event_without_client_contract(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-activity-client-contract",
        patient_mrn="ACTIVITY-CLIENT-CONTRACT-001",
        procedure_name="Activity client contract case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _mark_reviewer_attested(app, task_id)

    missing_identity_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "activity_id": None,
                "client_event_id": None,
            },
        ),
    )
    assert missing_identity_response.status_code == 409, missing_identity_response.text
    assert missing_identity_response.json()["detail"] == "Timer event client identity is required."

    missing_provenance_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "client_event_id": "missing-client-provenance",
                "client_id": None,
            },
        ),
    )
    assert missing_provenance_response.status_code == 409, missing_provenance_response.text
    assert (
        missing_provenance_response.json()["detail"] == "Timer event client provenance is required."
    )


def test_task_activity_idempotency_binds_client_event_alias_for_activity_id(
    app_client,
) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-activity-id-alias",
        patient_mrn="ACTIVITY-ID-ALIAS-001",
        procedure_name="Activity alias case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _mark_reviewer_attested(app, task_id)

    start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 0,
                "system_active_seconds": 0,
                "metadata": {"source": "legacy-activity-id-start"},
                "client_event_id": "legacy-activity-id-start",
            },
        ),
    )
    assert start_response.status_code == 200, start_response.text

    activity_id = str(uuid4())
    client_occurred_at = datetime.now(UTC) - timedelta(seconds=5)
    legacy_payload = {
        "event_type": "TASK_HEARTBEAT",
        "raw_elapsed_seconds": 5,
        "system_active_seconds": 4,
        "metadata": {"source": "legacy-activity-id"},
        "activity_id": activity_id,
        "client_id": "legacy-activity-id-client",
        "client_session_id": "legacy-activity-id-session",
        "client_sequence": 3,
        "client_occurred_at": client_occurred_at.isoformat(),
        "client_sent_at": (client_occurred_at + timedelta(seconds=1)).isoformat(),
    }
    first_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(client, app, task_id, legacy_payload),
    )
    assert first_response.status_code == 200, first_response.text

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        current_artifact_id = task.current_work_artifact_id
        assert current_artifact_id is not None
        other_actor = session.exec(
            select(User).where(
                User.username != "admin",
                User.id != task.assignee_user_id,
            )
        ).first()
        assert other_actor is not None
        matching_event = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.activity_id == UUID(activity_id),
            )
        ).one()
        assert matching_event.client_event_id == activity_id
        matching_event.client_event_id = None
        matching_event.task_work_artifact_id = None
        session.add(matching_event)
        session.add(
            TaskEvent(
                task_id=task.id,
                task_work_artifact_id=current_artifact_id,
                event_type=TaskEventType.TASK_HEARTBEAT,
                occurred_at=client_occurred_at,
                actor_user_id=other_actor.id,
                client_event_id="aliased-heartbeat",
                client_id="other-actor-client",
                client_session_id="other-actor-session",
                client_sequence=99,
                client_occurred_at=client_occurred_at,
                client_sent_at=client_occurred_at + timedelta(seconds=1),
                payload_json={
                    "raw_elapsed_seconds": 5,
                    "system_active_seconds": 4,
                    "metadata": {"source": "other-actor-same-alias"},
                    "source": "direct",
                },
            )
        )
        session.commit()

    malformed_duplicate_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                **legacy_payload,
                "task_work_artifact_id": str(uuid4()),
                "client_event_id": "aliased-heartbeat",
            },
        ),
    )
    assert malformed_duplicate_response.status_code == 409, malformed_duplicate_response.text

    with app.state.session_factory() as session:
        matching_event = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.activity_id == UUID(activity_id),
            )
        ).one()
        assert matching_event.client_event_id is None
        assert matching_event.task_work_artifact_id is None

    alias_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {**legacy_payload, "client_event_id": "aliased-heartbeat"},
        ),
    )
    assert alias_response.status_code == 200, alias_response.text

    with app.state.session_factory() as session:
        matching_event = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.activity_id == UUID(activity_id),
            )
        ).one()
        assert matching_event.client_event_id == "aliased-heartbeat"
        assert matching_event.task_work_artifact_id == current_artifact_id

    alias_only_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                **{key: value for key, value in legacy_payload.items() if key != "activity_id"},
                "client_event_id": "aliased-heartbeat",
            },
        ),
    )
    legacy_activity_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            legacy_payload,
        ),
    )

    assert alias_only_response.status_code == 200, alias_only_response.text
    assert legacy_activity_response.status_code == 200, legacy_activity_response.text

    collision_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                **legacy_payload,
                "client_event_id": "aliased-start",
            },
        ),
    )
    assert collision_response.status_code == 409, collision_response.text
    assert (
        collision_response.json()["detail"]
        == "Timer event idempotency key already exists for different data."
    )

    with app.state.session_factory() as session:
        matching_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.activity_id == UUID(activity_id),
            )
        ).all()

    assert len(matching_events) == 1
    assert matching_events[0].client_event_id == "aliased-heartbeat"


def test_task_activity_idempotency_binds_activity_alias_for_client_event_id(
    app_client,
) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-client-event-id-alias",
        patient_mrn="CLIENT-EVENT-ID-ALIAS-001",
        procedure_name="Client event alias case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _mark_reviewer_attested(app, task_id)

    start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 0,
                "system_active_seconds": 0,
                "metadata": {"source": "client-event-id-start"},
                "client_event_id": "client-event-id-start",
            },
        ),
    )
    assert start_response.status_code == 200, start_response.text

    client_event_id = "client-event-id-heartbeat"
    activity_id = str(uuid4())
    client_occurred_at = datetime.now(UTC) - timedelta(seconds=5)
    heartbeat_payload = {
        "event_type": "TASK_HEARTBEAT",
        "raw_elapsed_seconds": 9,
        "system_active_seconds": 7,
        "metadata": {"source": "client-event-id-alias"},
        "client_event_id": client_event_id,
        "client_id": "client-event-id-client",
        "client_session_id": "client-event-id-session",
        "client_sequence": 4,
        "client_occurred_at": client_occurred_at.isoformat(),
        "client_sent_at": (client_occurred_at + timedelta(seconds=1)).isoformat(),
    }
    first_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(client, app, task_id, heartbeat_payload),
    )
    assert first_response.status_code == 200, first_response.text

    alias_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {**heartbeat_payload, "activity_id": activity_id},
        ),
    )
    assert alias_response.status_code == 200, alias_response.text

    legacy_activity_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {**heartbeat_payload, "activity_id": activity_id, "client_event_id": None},
        ),
    )
    assert legacy_activity_response.status_code == 200, legacy_activity_response.text

    with app.state.session_factory() as session:
        matching_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.client_event_id == client_event_id,
            )
        ).all()

    assert len(matching_events) == 1
    assert matching_events[0].activity_id == UUID(activity_id)


def test_task_activity_idempotency_rejects_corrupted_dual_alias_rows(
    app_client,
) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-dual-alias-corruption",
        patient_mrn="DUAL-ALIAS-CORRUPTION-001",
        procedure_name="Dual alias corruption case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _mark_reviewer_attested(app, task_id)

    start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 0,
                "system_active_seconds": 0,
                "metadata": {"source": "dual-alias-start"},
                "client_event_id": "dual-alias-start",
            },
        ),
    )
    assert start_response.status_code == 200, start_response.text

    activity_id = uuid4()
    client_event_id = "dual-alias-canonical"
    client_occurred_at = datetime.now(UTC) - timedelta(seconds=5)
    payload_json = {
        "raw_elapsed_seconds": 12,
        "system_active_seconds": 9,
        "metadata": {"source": "dual-alias-corruption"},
        "source": "active_activity",
    }
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        assert task.assignee_user_id is not None
        session.add_all(
            [
                TaskEvent(
                    task_id=task.id,
                    task_work_artifact_id=artifact.id,
                    event_type=TaskEventType.TASK_HEARTBEAT,
                    actor_user_id=task.assignee_user_id,
                    activity_id=activity_id,
                    client_event_id=None,
                    client_id="dual-alias-client",
                    client_session_id="dual-alias-session",
                    client_sequence=7,
                    client_occurred_at=client_occurred_at,
                    client_sent_at=client_occurred_at + timedelta(seconds=1),
                    server_received_at=client_occurred_at + timedelta(seconds=1),
                    occurred_at=client_occurred_at,
                    payload_json=payload_json,
                ),
                TaskEvent(
                    task_id=task.id,
                    task_work_artifact_id=artifact.id,
                    event_type=TaskEventType.TASK_HEARTBEAT,
                    actor_user_id=task.assignee_user_id,
                    activity_id=None,
                    client_event_id=client_event_id,
                    client_id="dual-alias-client",
                    client_session_id="dual-alias-session",
                    client_sequence=7,
                    client_occurred_at=client_occurred_at,
                    client_sent_at=client_occurred_at + timedelta(seconds=1),
                    server_received_at=client_occurred_at + timedelta(seconds=1),
                    occurred_at=client_occurred_at,
                    payload_json=payload_json,
                ),
            ]
        )
        session.commit()

    response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_HEARTBEAT",
                "raw_elapsed_seconds": 12,
                "system_active_seconds": 9,
                "metadata": {"source": "dual-alias-corruption"},
                "activity_id": str(activity_id),
                "client_event_id": client_event_id,
                "client_id": "dual-alias-client",
                "client_session_id": "dual-alias-session",
                "client_sequence": 7,
                "client_occurred_at": client_occurred_at.isoformat(),
                "client_sent_at": (client_occurred_at + timedelta(seconds=1)).isoformat(),
            },
        ),
    )

    assert response.status_code == 409, response.text
    assert (
        response.json()["detail"]
        == "Timer event idempotency key already exists for different data."
    )
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        matching_rows = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                (TaskEvent.activity_id == activity_id)
                | (TaskEvent.client_event_id == client_event_id),
            )
        ).all()

    assert len(matching_rows) == 2
    assert sorted(row.client_event_id or "" for row in matching_rows) == ["", client_event_id]


def test_task_activity_duplicate_succeeds_after_stale_lease_only_when_exact(
    app_client,
    monkeypatch,
) -> None:
    app, client, _settings = app_client
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-activity-idempotent-stale-lease",
        patient_mrn="ACTIVITY-IDEMPOTENT-STALE-LEASE-001",
        procedure_name="Duplicate activity stale lease case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _mark_reviewer_attested(app, task_id)

    activity_id = str(uuid4())
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    client_occurred_at = datetime.now(UTC) - timedelta(minutes=1)
    payload = {
        "lease_identity": lease_identity,
        "event_type": "TASK_STARTED",
        "task_work_artifact_id": lease_identity["task_work_artifact_id"],
        "raw_elapsed_seconds": 5,
        "system_active_seconds": 4,
        "metadata": {"source": "stale-lease-idempotency"},
        "activity_id": activity_id,
        "client_event_id": "stale-lease-start",
        "client_id": "timer-client",
        "client_session_id": "timer-session",
        "client_sequence": 1,
        "client_occurred_at": client_occurred_at.isoformat(),
    }

    first_response = client.post(f"/api/tasks/{task_id}/activity", json=payload)
    assert first_response.status_code == 200, first_response.text

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        lease = session.exec(
            select(TaskWorkEditLease).where(
                TaskWorkEditLease.task_id == task.id,
                TaskWorkEditLease.task_work_artifact_id
                == UUID(lease_identity["task_work_artifact_id"]),
            )
        ).one()
        expired_at = datetime.now(UTC) - timedelta(seconds=1)
        lease.renewed_at = expired_at - timedelta(seconds=60)
        lease.expires_at = expired_at
        session.add(lease)
        session.commit()

    duplicate_response = client.post(f"/api/tasks/{task_id}/activity", json=payload)
    assert duplicate_response.status_code == 200, duplicate_response.text

    collision_logs = _capture_task_activity_collision_logs(monkeypatch)
    changed_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json={**payload, "raw_elapsed_seconds": 6},
    )
    assert changed_response.status_code == 409, changed_response.text
    assert (
        changed_response.json()["detail"]
        == "Timer event idempotency key already exists for different data."
    )
    assert collision_logs
    assert collision_logs[-1]["message"] == "Task activity timer idempotency collision"
    assert collision_logs[-1]["extra"]["activity_id"] == activity_id
    assert (
        collision_logs[-1]["extra"]["task_work_artifact_id"]
        == lease_identity["task_work_artifact_id"]
    )
    assert collision_logs[-1]["extra"]["existing_event_ids"]

    new_event_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json={
            **payload,
            "activity_id": str(uuid4()),
            "client_event_id": "stale-lease-new-start",
        },
    )
    assert new_event_response.status_code == 409, new_event_response.text
    assert new_event_response.json()["detail"] == "Task edit lease has expired."

    with app.state.session_factory() as session:
        matching_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.activity_id == UUID(activity_id),
            )
        ).all()

    assert len(matching_events) == 1


def test_task_activity_duplicate_succeeds_after_reassignment_only_when_exact(
    app_client,
    monkeypatch,
) -> None:
    app, client, _settings = app_client
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-activity-idempotent-reassigned",
        patient_mrn="ACTIVITY-IDEMPOTENT-REASSIGNED-001",
        procedure_name="Duplicate activity reassigned case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _mark_reviewer_attested(app, task_id)

    activity_id = str(uuid4())
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    original_artifact_id = lease_identity["task_work_artifact_id"]
    client_occurred_at = datetime.now(UTC) - timedelta(minutes=1)
    payload = {
        "lease_identity": lease_identity,
        "event_type": "TASK_STARTED",
        "task_work_artifact_id": original_artifact_id,
        "raw_elapsed_seconds": 5,
        "system_active_seconds": 4,
        "metadata": {"source": "reassignment-idempotency"},
        "activity_id": activity_id,
        "client_event_id": "reassigned-start",
        "client_id": "timer-client",
        "client_session_id": "timer-session",
        "client_sequence": 1,
        "client_occurred_at": client_occurred_at.isoformat(),
    }

    first_response = client.post(f"/api/tasks/{task_id}/activity", json=payload)
    assert first_response.status_code == 200, first_response.text

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        replacement = _publish_replacement_owner_for_task(
            session,
            task=task,
            actor_user_id=admin.id,
        )
        session.commit()
        assert replacement.username
        reassigned_task = _task_record(session, task_id)
        assert str(reassigned_task.current_work_artifact_id) != original_artifact_id

    duplicate_response = client.post(f"/api/tasks/{task_id}/activity", json=payload)
    assert duplicate_response.status_code == 204, duplicate_response.text
    assert duplicate_response.content == b""

    collision_logs = _capture_task_activity_collision_logs(monkeypatch)
    changed_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json={**payload, "system_active_seconds": 3},
    )
    assert changed_response.status_code == 409, changed_response.text
    assert (
        changed_response.json()["detail"]
        == "Timer event idempotency key already exists for different data."
    )
    assert collision_logs
    assert collision_logs[-1]["message"] == "Task activity timer idempotency collision"
    assert collision_logs[-1]["extra"]["activity_id"] == activity_id
    assert collision_logs[-1]["extra"]["task_work_artifact_id"] == original_artifact_id
    assert collision_logs[-1]["extra"]["existing_event_ids"]

    new_event_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json={
            **payload,
            "activity_id": str(uuid4()),
            "client_event_id": "reassigned-new-start",
        },
    )
    assert new_event_response.status_code == 404, new_event_response.text

    with app.state.session_factory() as session:
        matching_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.activity_id == UUID(activity_id),
            )
        ).all()

    assert len(matching_events) == 1


def test_task_activity_heartbeat_events_drive_canonical_active_time(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-heartbeat-canonical",
        patient_mrn="HEARTBEAT-CANONICAL-001",
        procedure_name="Heartbeat canonical case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    assert _attest_reviewer_eligible(client, app, task_id).status_code == 200

    anchor = datetime.now(UTC) - timedelta(minutes=5)
    with app.state.session_factory() as session:
        artifact_id = str(_task_work_artifact_record(session, _task_record(session, task_id)).id)
    events = [
        ("TASK_STARTED", "start-1", 1, 0),
        ("TASK_PAUSED", "pause-1", 4, 60),
        ("TASK_HEARTBEAT", "heartbeat-1", 2, 10),
        ("TASK_HEARTBEAT", "heartbeat-2", 3, 20),
    ]
    for event_type, client_event_id, sequence, offset_seconds in events:
        response = client.post(
            f"/api/tasks/{task_id}/activity",
            json=_with_task_edit_lease(
                client,
                app,
                task_id,
                {
                    "event_type": event_type,
                    "task_work_artifact_id": artifact_id,
                    "client_event_id": client_event_id,
                    "client_id": "timer-client",
                    "client_session_id": "timer-session",
                    "client_sequence": sequence,
                    "client_occurred_at": (anchor + timedelta(seconds=offset_seconds)).isoformat(),
                    "client_sent_at": (anchor + timedelta(seconds=offset_seconds + 1)).isoformat(),
                    "metadata": {"source": "heartbeat-test"},
                },
            ),
        )
        assert response.status_code == 200, response.text

    duplicate_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_HEARTBEAT",
                "task_work_artifact_id": artifact_id,
                "client_event_id": "heartbeat-2",
                "client_id": "timer-client",
                "client_session_id": "timer-session",
                "client_sequence": 3,
                "client_occurred_at": (anchor + timedelta(seconds=20)).isoformat(),
                "client_sent_at": (anchor + timedelta(seconds=21)).isoformat(),
                "metadata": {"source": "heartbeat-test"},
            },
        ),
    )
    assert duplicate_response.status_code == 200, duplicate_response.text

    collision_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_HEARTBEAT",
                "task_work_artifact_id": artifact_id,
                "client_event_id": "heartbeat-2",
                "client_id": "timer-client",
                "client_session_id": "timer-session",
                "client_sequence": 99,
                "client_occurred_at": (anchor + timedelta(seconds=90)).isoformat(),
                "metadata": {"source": "duplicate"},
            },
        ),
    )
    assert collision_response.status_code == 409, collision_response.text

    lease_payload = _with_task_edit_lease(
        client,
        app,
        task_id,
        {
            "event_type": "TASK_HEARTBEAT",
            "client_event_id": "heartbeat-missing-artifact",
            "client_id": "timer-client",
            "client_session_id": "timer-session",
            "client_sequence": 100,
            "client_occurred_at": (anchor + timedelta(seconds=100)).isoformat(),
            "metadata": {"source": "missing-artifact"},
        },
        include_task_work_artifact_id=False,
    )
    missing_artifact_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=lease_payload,
    )
    assert missing_artifact_response.status_code == 422, missing_artifact_response.text

    wrong_artifact_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_HEARTBEAT",
                "task_work_artifact_id": str(uuid4()),
                "client_event_id": "heartbeat-wrong-artifact",
                "client_id": "timer-client",
                "client_session_id": "timer-session",
                "client_sequence": 101,
                "client_occurred_at": (anchor + timedelta(seconds=101)).isoformat(),
                "metadata": {"source": "wrong-artifact"},
            },
        ),
    )
    assert wrong_artifact_response.status_code == 409, wrong_artifact_response.text

    with app.state.session_factory() as session:
        stored_task = _task_record(session, task_id)
        stored_artifact = _task_work_artifact_record(session, stored_task)
        heartbeat_events = session.exec(
            select(TaskEvent)
            .where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.event_type == TaskEventType.TASK_HEARTBEAT,
            )
            .order_by(sql_attr(TaskEvent.client_sequence))
        ).all()
        pause_event = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.client_event_id == "pause-1",
            )
        ).one()

    assert stored_artifact.system_active_seconds <= stored_artifact.raw_elapsed_seconds
    assert stored_artifact.raw_elapsed_seconds == 60
    assert stored_artifact.system_active_seconds == 50
    assert stored_artifact.timer_state == TaskTimerState.PAUSED
    assert [event.client_event_id for event in heartbeat_events] == [
        "heartbeat-1",
        "heartbeat-2",
    ]
    assert pause_event.client_id == "timer-client"
    assert pause_event.client_session_id == "timer-session"
    assert pause_event.client_sequence == 4
    assert pause_event.client_occurred_at == anchor + timedelta(seconds=60)
    assert pause_event.server_received_at is not None
    assert pause_event.server_received_at != pause_event.occurred_at
    assert pause_event.task_work_artifact_id == stored_artifact.id
    assert pause_event.payload_json["metadata"] == {"source": "heartbeat-test"}


@pytest.mark.parametrize(
    "event_type",
    [
        "TASK_HEARTBEAT",
        "TASK_PAUSED",
        "QUESTIONNAIRE_STARTED",
    ],
)
def test_task_activity_rejects_timer_lifecycle_events_before_task_started(
    app_client,
    event_type: str,
) -> None:
    app, client, _settings = app_client
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug=f"block-lifecycle-before-start-{event_type.lower()}",
        patient_mrn=f"LIFECYCLE-{event_type}-001",
        procedure_name=f"Lifecycle before start {event_type}",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _attest_reviewer_eligible(client, app, task_id).raise_for_status()

    with app.state.session_factory() as session:
        stored_task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, stored_task)
        artifact_id = str(artifact.id)

    response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": event_type,
                "task_work_artifact_id": artifact_id,
                "client_event_id": f"{event_type.lower()}-before-start",
                "client_id": "timer-client",
                "client_session_id": "timer-session",
                "client_sequence": 1,
                "client_occurred_at": datetime.now(UTC).isoformat(),
                "metadata": {"source": "timer-lifecycle-before-start"},
            },
        ),
    )

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == (
        f"{event_type} requires TASK_STARTED before it can be recorded."
    )

    with app.state.session_factory() as session:
        stored_task = _task_record(session, task_id)
        stored_artifact = _task_work_artifact_record(session, stored_task)
        rejected_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.event_type == TaskEventType(event_type),
            )
        ).all()

    assert stored_artifact.started_at is None
    assert stored_artifact.questionnaire_started_at is None
    assert stored_artifact.timer_state == TaskTimerState.NOT_STARTED
    assert stored_artifact.raw_elapsed_seconds == 0
    assert stored_artifact.system_active_seconds == 0
    assert rejected_events == []


def test_task_activity_rejects_implausible_timer_client_timestamp(app_client) -> None:
    app, client, _settings = app_client
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-activity-implausible-timestamp",
        patient_mrn="ACTIVITY-BAD-TIMESTAMP-001",
        procedure_name="Activity bad timestamp case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _attest_reviewer_eligible(client, app, task_id).raise_for_status()

    future_client_time = datetime.now(UTC) + timedelta(minutes=10)
    response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "client_event_id": "activity-start-future-clock",
                "client_id": "timer-client",
                "client_session_id": "timer-session",
                "client_sequence": 1,
                "client_occurred_at": future_client_time.isoformat(),
            },
        ),
    )

    assert response.status_code == 409, response.text
    assert (
        response.json()["detail"]
        == "Timer event client timestamps are outside the allowed clock skew."
    )

    with app.state.session_factory() as session:
        rejected_event = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.client_event_id == "activity-start-future-clock",
            )
        ).first()

    assert rejected_event is None


def test_duplicate_task_started_activity_is_idempotent_after_existing_started_at(
    app_client,
) -> None:
    app, client, _settings = app_client
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-task-start-idempotent",
        patient_mrn="TASK-START-001",
        procedure_name="Task start idempotent case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _attest_reviewer_eligible(client, app, task_id).raise_for_status()

    first_start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 10,
                "system_active_seconds": 10,
                "metadata": {"source": "task-start-first"},
            },
        ),
    )
    assert first_start_response.status_code == 200, first_start_response.text

    with app.state.session_factory() as session:
        started_task = _task_record(session, task_id)
        assert started_task is not None
        started_artifact = current_task_work_artifact(session, task=started_task)
        assert started_artifact is not None
        first_started_at = started_artifact.started_at
        first_raw_elapsed_seconds = started_artifact.raw_elapsed_seconds
        first_system_active_seconds = started_artifact.system_active_seconds

    second_start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 30,
                "system_active_seconds": 20,
                "metadata": {"source": "task-start-second"},
            },
        ),
    )
    assert second_start_response.status_code == 200, second_start_response.text

    with app.state.session_factory() as session:
        stored_task = _task_record(session, task_id)
        stored_artifact = (
            current_task_work_artifact(session, task=stored_task)
            if stored_task is not None
            else None
        )
        started_events = session.exec(
            select(TaskEvent)
            .where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.event_type == TaskEventType.TASK_STARTED,
            )
            .order_by(sql_attr(TaskEvent.occurred_at))
        ).all()

    assert stored_task is not None
    assert stored_artifact is not None
    assert stored_artifact.started_at == first_started_at
    assert len(started_events) == 1
    assert stored_artifact.raw_elapsed_seconds == first_raw_elapsed_seconds
    assert stored_artifact.system_active_seconds == first_system_active_seconds


def test_duplicate_task_started_activity_does_not_resume_paused_timer(app_client) -> None:
    app, client, _settings = app_client
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-task-start-paused-idempotent",
        patient_mrn="TASK-START-PAUSED-001",
        procedure_name="Task start paused idempotent case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _attest_reviewer_eligible(client, app, task_id).raise_for_status()

    client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "metadata": {"source": "task-start-first"},
            },
        ),
    ).raise_for_status()
    client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_PAUSED",
                "metadata": {"source": "task-paused"},
            },
        ),
    ).raise_for_status()

    duplicate_start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "metadata": {"source": "stale-task-start"},
            },
        ),
    )
    assert duplicate_start_response.status_code == 200, duplicate_start_response.text

    with app.state.session_factory() as session:
        stored_task = _task_record(session, task_id)
        stored_artifact = _task_work_artifact_record(session, stored_task)
        started_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.event_type == TaskEventType.TASK_STARTED,
            )
        ).all()

    assert stored_artifact.timer_state == TaskTimerState.PAUSED
    assert len(started_events) == 1


def test_duplicate_questionnaire_started_activity_is_idempotent(app_client) -> None:
    app, client, _settings = app_client
    case_id, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-questionnaire-start-idempotent",
        patient_mrn="QUESTIONNAIRE-START-001",
        procedure_name="Questionnaire start idempotent case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _attest_reviewer_eligible(client, app, task_id).raise_for_status()
    client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 10,
                "system_active_seconds": 10,
                "metadata": {"source": "questionnaire-start-idempotent"},
            },
        ),
    ).raise_for_status()
    plan_response = _post_secondary_plan_complete_workflow_command(
        client,
        app,
        task_id,
        plan_text=f"Plan for {case_id}",
        timer_snapshot={
            "raw_elapsed_seconds": 50,
            "system_active_seconds": 40,
        },
    )
    assert plan_response.status_code == 200, plan_response.text

    first_start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "QUESTIONNAIRE_STARTED",
                "raw_elapsed_seconds": 60,
                "system_active_seconds": 45,
                "metadata": {"source": "questionnaire-first"},
            },
        ),
    )
    assert first_start_response.status_code == 200, first_start_response.text

    with app.state.session_factory() as session:
        first_task = _task_record(session, task_id)
        assert first_task is not None
        first_artifact = _task_work_artifact_record(session, first_task)
        first_started_at = first_artifact.questionnaire_started_at
        first_raw_elapsed_seconds = first_artifact.raw_elapsed_seconds
        first_system_active_seconds = first_artifact.system_active_seconds

    second_start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "QUESTIONNAIRE_STARTED",
                "raw_elapsed_seconds": 80,
                "system_active_seconds": 65,
                "metadata": {"source": "questionnaire-second"},
            },
        ),
    )
    assert second_start_response.status_code == 200, second_start_response.text

    with app.state.session_factory() as session:
        stored_task = _task_record(session, task_id)
        stored_artifact = _task_work_artifact_record(session, stored_task)
        questionnaire_events = session.exec(
            select(TaskEvent)
            .where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.event_type == TaskEventType.QUESTIONNAIRE_STARTED,
            )
            .order_by(sql_attr(TaskEvent.occurred_at))
        ).all()

    assert stored_task is not None
    assert stored_artifact.questionnaire_started_at == first_started_at
    assert len(questionnaire_events) == 1
    assert questionnaire_events[0].occurred_at == first_started_at
    assert stored_artifact.raw_elapsed_seconds == first_raw_elapsed_seconds
    assert stored_artifact.system_active_seconds == first_system_active_seconds


def test_task_activity_rejects_non_client_timer_event_type(app_client) -> None:
    app, client, _settings = app_client
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-task-locked-compat",
        patient_mrn="LOCK-COMPAT-001",
        procedure_name="Task locked compatibility case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _attest_reviewer_eligible(client, app, task_id).raise_for_status()
    client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 10,
                "system_active_seconds": 10,
                "metadata": {"source": "lock-compat-start"},
            },
        ),
    ).raise_for_status()
    with app.state.session_factory() as session:
        started_task = _task_record(session, task_id)
        started_artifact = _task_work_artifact_record(session, started_task)
        started_raw_elapsed_seconds = started_artifact.raw_elapsed_seconds
        started_system_active_seconds = started_artifact.system_active_seconds

    lock_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_LOCKED",
                "raw_elapsed_seconds": 90,
                "system_active_seconds": 70,
                "metadata": {"source": "legacy-lock-event"},
            },
        ),
    )
    assert lock_response.status_code == 422, lock_response.text

    with app.state.session_factory() as session:
        stored_task = _task_record(session, task_id)
        stored_artifact = _task_work_artifact_record(session, stored_task)
        lock_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.event_type == TaskEventType.TASK_LOCKED,
            )
        ).all()

    assert stored_task is not None
    assert stored_task.status == TaskStatus.TASK_IN_PROGRESS
    assert stored_artifact.locked_at is None
    assert stored_artifact.submitted_at is None
    assert stored_artifact.raw_elapsed_seconds == started_raw_elapsed_seconds
    assert stored_artifact.system_active_seconds == started_system_active_seconds
    assert lock_events == []
