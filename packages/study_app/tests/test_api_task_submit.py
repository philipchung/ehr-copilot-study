# ruff: noqa: F403,F405,I001

from uuid import UUID, uuid4


from .api_helpers import *
from study_app.models import (
    AssignmentDecision,
    Case,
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


def test_failed_submit_does_not_persist_task_locked_history(app_client) -> None:
    app, client, _settings = app_client
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-submit-failure-lock-history",
        patient_mrn="SUBMIT-FAIL-001",
        procedure_name="Submit failure lock history case",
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
                "metadata": {"source": "submit-failure-start"},
            },
        ),
    ).raise_for_status()
    plan_response = _post_secondary_plan_complete_workflow_command(
        client,
        app,
        task_id,
        plan_text="Submit failure plan",
        timer_snapshot={
            "raw_elapsed_seconds": 60,
            "system_active_seconds": 45,
        },
    )
    assert plan_response.status_code == 200, plan_response.text

    submit_response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_SUBMIT",
        expected_draft_version="current",
        plan_text="Submit failure plan",
        form_json={},
        questionnaire_json={},
        self_reported_inactive_seconds=0,
        timer_snapshot={
            "raw_elapsed_seconds": 120,
            "system_active_seconds": 90,
        },
        expect_completed=False,
    )
    _assert_workflow_command_rejected(submit_response)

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
    assert stored_task.status != TaskStatus.TASK_LOCKED
    assert stored_artifact.locked_at is None
    assert stored_artifact.submitted_at is None
    assert lock_events == []


def test_submit_rejects_malformed_questionnaire_shape_without_locking_task(app_client) -> None:
    app, client, _settings = app_client
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-submit-malformed-questionnaire",
        patient_mrn="SUBMIT-MALFORMED-001",
        procedure_name="Submit malformed questionnaire case",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _attest_reviewer_eligible(client, app, task_id).raise_for_status()
    start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 10,
                "system_active_seconds": 10,
                "metadata": {"source": "submit-malformed-start"},
            },
        ),
    )
    assert start_response.status_code == 200, start_response.text
    plan_response = _post_secondary_plan_complete_workflow_command(
        client,
        app,
        task_id,
        plan_text="Submit malformed questionnaire plan",
        timer_snapshot={
            "raw_elapsed_seconds": 60,
            "system_active_seconds": 45,
        },
    )
    assert plan_response.status_code == 200, plan_response.text

    submit_response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_SUBMIT",
        expected_draft_version="current",
        plan_text="Submit malformed questionnaire plan",
        form_json={},
        questionnaire_json={
            "sections": "bad",
            "near_miss": False,
            "clinical_impact": "No Impact",
        },
        self_reported_inactive_seconds=0,
        timer_snapshot={
            "raw_elapsed_seconds": 120,
            "system_active_seconds": 90,
        },
        expect_completed=False,
    )
    rejected = _assert_workflow_command_rejected(submit_response)
    assert "Sections payload must be a list." in rejected["error_message"]

    with app.state.session_factory() as session:
        stored_task = _task_record(session, task_id)
        stored_artifact = _task_work_artifact_record(session, stored_task)

    assert stored_task is not None
    assert stored_task.status != TaskStatus.TASK_LOCKED
    assert stored_artifact.locked_at is None
    assert stored_artifact.submitted_at is None


def test_submit_rejects_stale_base_final_version_without_locking_task(app_client) -> None:
    app, client, _settings = app_client
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-submit-stale-final-version",
        patient_mrn="SUBMIT-STALE-FINAL-001",
        procedure_name="Submit stale final version case",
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
                "metadata": {"source": "submit-stale-final-start"},
            },
        ),
    ).raise_for_status()
    plan_response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_PLAN_COMPLETE",
        expected_draft_version="current",
        expected_final_version=0,
        plan_text="Submit stale final version plan",
    )
    assert plan_response.status_code == 200, plan_response.text

    submit_response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_SUBMIT",
        expected_draft_version="current",
        expected_final_version=1,
        plan_text="Submit stale final version plan",
        form_json={},
        questionnaire_json=_utility_questionnaire_payload(),
        self_reported_inactive_seconds=0,
        expect_completed=False,
    )
    _assert_workflow_command_rejected(submit_response, detail="Base final version conflict.")

    with app.state.session_factory() as session:
        stored_task = _task_record(session, task_id)
        stored_artifact = _task_work_artifact_record(session, stored_task)

    assert stored_task is not None
    assert stored_task.status != TaskStatus.TASK_LOCKED
    assert stored_artifact.locked_at is None
    assert stored_artifact.submitted_at is None


def test_submit_persists_normalized_questionnaire_payload(app_client) -> None:
    app, client, _settings = app_client
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-submit-normalized-questionnaire",
        patient_mrn="SUBMIT-NORMALIZED-001",
        procedure_name="Submit normalized questionnaire case",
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
                "metadata": {"source": "submit-normalized-start"},
            },
        ),
    ).raise_for_status()
    plan_response = _post_secondary_plan_complete_workflow_command(
        client,
        app,
        task_id,
        plan_text="Submit normalized questionnaire plan",
        timer_snapshot={
            "raw_elapsed_seconds": 60,
            "system_active_seconds": 45,
        },
    )
    assert plan_response.status_code == 200, plan_response.text

    questionnaire_payload = _utility_questionnaire_payload()
    questionnaire_payload["near_miss"] = "false"

    submit_response = _post_task_submit_workflow_command(
        client,
        app,
        task_id,
        plan_text="Submit normalized questionnaire plan",
        form_json={},
        questionnaire_json=questionnaire_payload,
        self_reported_inactive_seconds=0,
        timer_snapshot={
            "raw_elapsed_seconds": 120,
            "system_active_seconds": 90,
        },
    )
    assert submit_response.status_code == 200, submit_response.text

    with app.state.session_factory() as session:
        stored_task = _task_record(session, task_id)
        stored_artifact = _task_work_artifact_record(session, stored_task)
        stored_final = session.exec(
            select(TaskFinal).where(
                TaskFinal.task_id == stored_task.id,
                TaskFinal.final_version == stored_artifact.final_version,
            )
        ).one()

    assert stored_final.questionnaire_json["near_miss"] is False


def test_submit_without_timer_snapshot_records_replayable_questionnaire_start(app_client) -> None:
    app, client, _settings = app_client
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-submit-no-timer-snapshot",
        patient_mrn="SUBMIT-NO-SNAPSHOT-001",
        procedure_name="Submit without timer snapshot case",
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
                "metadata": {"source": "submit-no-snapshot-start"},
            },
        ),
    ).raise_for_status()
    plan_response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_PLAN_COMPLETE",
        expected_draft_version="current",
        expected_final_version=0,
        plan_text="Submit without timer snapshot plan",
    )
    assert plan_response.status_code == 200, plan_response.text

    submit_response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="TASK_SUBMIT",
        expected_draft_version="current",
        expected_final_version=0,
        plan_text="Submit without timer snapshot plan",
        form_json={},
        questionnaire_json=_utility_questionnaire_payload(),
        self_reported_inactive_seconds=0,
    )
    assert submit_response.status_code == 200, submit_response.text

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

    assert stored_artifact.questionnaire_started_at is not None
    assert stored_artifact.timer_state == TaskTimerState.PAUSED
    assert len(questionnaire_events) == 1
    assert questionnaire_events[0].occurred_at == stored_artifact.questionnaire_started_at
    assert "questionnaire_started" not in (stored_artifact.milestone_timings_json or {})


def test_successful_submit_emits_exactly_one_task_locked_event(app_client) -> None:
    app, client, _settings = app_client
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-submit-success-lock-history",
        patient_mrn="SUBMIT-SUCCESS-001",
        procedure_name="Submit success lock history case",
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
                "metadata": {"source": "submit-success-start"},
            },
        ),
    ).raise_for_status()
    plan_response = _post_secondary_plan_complete_workflow_command(
        client,
        app,
        task_id,
        plan_text="Submit success plan",
        timer_snapshot={
            "raw_elapsed_seconds": 60,
            "system_active_seconds": 45,
        },
    )
    assert plan_response.status_code == 200, plan_response.text

    submit_response = _post_task_submit_workflow_command(
        client,
        app,
        task_id,
        plan_text="Submit success plan",
        form_json={},
        questionnaire_json=_utility_questionnaire_payload(),
        self_reported_inactive_seconds=0,
        timer_snapshot={
            "raw_elapsed_seconds": 120,
            "system_active_seconds": 90,
        },
    )
    assert submit_response.status_code == 200, submit_response.text

    with app.state.session_factory() as session:
        stored_task = _task_record(session, task_id)
        stored_artifact = _task_work_artifact_record(session, stored_task)
        lock_events = session.exec(
            select(TaskEvent)
            .where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.event_type == TaskEventType.TASK_LOCKED,
            )
            .order_by(sql_attr(TaskEvent.occurred_at))
        ).all()

    assert stored_task is not None
    assert stored_task.status == TaskStatus.TASK_LOCKED
    assert stored_artifact.locked_at is not None
    assert len(lock_events) == 1
    assert lock_events[0].occurred_at == stored_artifact.locked_at
