# ruff: noqa: F403,F405,I001

from uuid import UUID, uuid4


from .api_helpers import *
from study_app.models import (
    AssignmentDecision,
    Case,
    Task,
    TaskStatus,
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


def test_admin_correction_creates_new_final_version_and_notification(
    app_client_all_selected,
) -> None:
    app, client, _settings = app_client_all_selected
    _set_runtime_goal_counts(
        client,
        component_1_goal_cases=1,
        component_4_goal_cases=1,
        reason="force_correction_case_into_subset",
    )
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="CORRECTION-0001",
            procedure_date="2030-03-14",
            surgical_specialty="General Surgery",
            procedure_name="Correction workflow case",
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
    chat_response = _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )
    assert chat_response.status_code == 200, chat_response.text
    assert _workflow_command_result(chat_response)["subset_selected"] is True
    _post_anes_a_updated_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        plan_text="Updated anesthetic plan",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        task_id = _task_public_id_for(session, task)

    submit_response = _post_task_submit_workflow_command(
        client,
        app,
        task_id,
        plan_text="Updated anesthetic plan",
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        questionnaire_json=_utility_questionnaire_payload(),
        self_reported_inactive_seconds=0,
    )
    assert submit_response.status_code == 200, submit_response.text
    submit_result = _workflow_command_result(submit_response)
    assert submit_result["latest_final"]["final_version"] == 1
    assert submit_result["current_work_artifact"]["final_version"] == 1

    with app.state.session_factory() as session:
        submitted_task = _task_record(session, task_id)
        submitted_artifact = _task_work_artifact_record(session, submitted_task)
        submitted_final = session.exec(
            select(TaskFinal).where(
                TaskFinal.task_id == submitted_task.id, TaskFinal.final_version == 1
            )
        ).one()

    _login(client, username="admin", password="admin-password")
    correction_response = client.post(
        f"/api/admin/cases/corrections/{task_id}",
        json={
            "base_final_version": submitted_artifact.final_version,
            "reason": "Clarified plan after admin review.",
            "supersedes_final_id": str(submitted_final.id),
            "plan_text": "Corrected anesthetic plan",
            "form_json": dict(submitted_final.form_json or {}),
            "questionnaire_json": dict(submitted_final.questionnaire_json or {}),
        },
    )
    assert correction_response.status_code == 200, correction_response.text
    assert correction_response.json() == {"final_version": 2}

    with app.state.session_factory() as session:
        corrected_task = _task_record(session, task_id)
        corrected_artifact = _task_work_artifact_record(session, corrected_task)
        task_finals = session.exec(
            select(TaskFinal)
            .where(TaskFinal.task_id == corrected_task.id)
            .order_by(sql_attr(TaskFinal.final_version))
        ).all()
        system_events = session.exec(
            select(SystemEvent).where(
                SystemEvent.task_id == corrected_task.id,
                SystemEvent.event_type == SystemEventType.TASK_CORRECTION_CREATED,
            )
        ).all()
        notifications = session.exec(
            select(AdminNotification).where(
                AdminNotification.entity_id == task_id,
                AdminNotification.category == "correction",
            )
        ).all()

    assert corrected_task.status == TaskStatus.TASK_LOCKED
    assert corrected_artifact.final_version == 2
    assert len(task_finals) == 2
    assert task_finals[-1].final_version == 2
    assert task_finals[-1].supersedes_final_id == submitted_final.id
    assert task_finals[-1].lock_reason == "admin_correction"
    assert task_finals[-1].plan_text == "Corrected anesthetic plan"
    assert (
        task_finals[-1].form_json["manual_chart_review"]
        == submitted_final.form_json["manual_chart_review"]
    )
    assert task_finals[-1].questionnaire_json == submitted_final.questionnaire_json
    assert system_events
    assert notifications
    assert notifications[-1].message == "Clarified plan after admin review."


def test_admin_correction_rejects_blank_reason(app_client_all_selected) -> None:
    app, client, _settings = app_client_all_selected
    (
        task_id,
        submitted_final_id,
        submitted_form_json,
        submitted_questionnaire_json,
        submitted_final_version,
    ) = _create_submitted_anes_a_task_for_correction(
        app,
        client,
        patient_mrn="CORRECTION-BLANK-0001",
        procedure_name="Correction blank reason case",
    )

    _login(client, username="admin", password="admin-password")
    correction_response = client.post(
        f"/api/admin/cases/corrections/{task_id}",
        json={
            "base_final_version": submitted_final_version,
            "reason": "   ",
            "supersedes_final_id": str(submitted_final_id),
            "plan_text": "Corrected anesthetic plan",
            "form_json": submitted_form_json,
            "questionnaire_json": submitted_questionnaire_json,
        },
    )

    assert correction_response.status_code == 422, correction_response.text


def test_admin_correction_requires_base_final_version(app_client_all_selected) -> None:
    app, client, _settings = app_client_all_selected
    (
        task_id,
        submitted_final_id,
        submitted_form_json,
        submitted_questionnaire_json,
        _submitted_final_version,
    ) = _create_submitted_anes_a_task_for_correction(
        app,
        client,
        patient_mrn="CORRECTION-MISSING-BASE-0001",
        procedure_name="Correction missing base version case",
    )

    _login(client, username="admin", password="admin-password")
    correction_response = client.post(
        f"/api/admin/cases/corrections/{task_id}",
        json={
            "reason": "Missing base version.",
            "supersedes_final_id": str(submitted_final_id),
            "plan_text": "Corrected anesthetic plan",
            "form_json": submitted_form_json,
            "questionnaire_json": submitted_questionnaire_json,
        },
    )

    assert correction_response.status_code == 422, correction_response.text

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        finals = session.exec(select(TaskFinal).where(TaskFinal.task_id == task.id)).all()

    assert artifact.final_version == 1
    assert len(finals) == 1


def test_admin_correction_rejects_stale_base_final_version_without_mutating_final_state(
    app_client_all_selected,
) -> None:
    app, client, _settings = app_client_all_selected
    (
        task_id,
        submitted_final_id,
        submitted_form_json,
        submitted_questionnaire_json,
        submitted_final_version,
    ) = _create_submitted_anes_a_task_for_correction(
        app,
        client,
        patient_mrn="CORRECTION-STALE-BASE-0001",
        procedure_name="Correction stale base version case",
    )

    _login(client, username="admin", password="admin-password")
    correction_response = client.post(
        f"/api/admin/cases/corrections/{task_id}",
        json={
            "base_final_version": submitted_final_version - 1,
            "reason": "Stale base version.",
            "supersedes_final_id": str(submitted_final_id),
            "plan_text": "Corrected anesthetic plan",
            "form_json": submitted_form_json,
            "questionnaire_json": submitted_questionnaire_json,
        },
    )

    assert correction_response.status_code == 409, correction_response.text
    assert (
        correction_response.json()["detail"]
        == "Correction base_final_version must match the current final version."
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        finals = session.exec(select(TaskFinal).where(TaskFinal.task_id == task.id)).all()

    assert artifact.final_version == submitted_final_version
    assert len(finals) == 1


def test_admin_correction_rejects_anes_a_when_downstream_task_exists(
    app_client_all_selected,
) -> None:
    app, client, _settings = app_client_all_selected
    (
        task_id,
        submitted_final_id,
        submitted_form_json,
        submitted_questionnaire_json,
        submitted_final_version,
    ) = _create_submitted_anes_a_task_for_correction(
        app,
        client,
        patient_mrn="CORRECTION-DOWNSTREAM-0001",
        procedure_name="Correction downstream blocker case",
    )

    with app.state.session_factory() as session:
        anes_a_task = _task_record(session, task_id)
        downstream_task = Task(
            case_id=anes_a_task.case_id,
            role=StudyRole.B,
            status=TaskStatus.TASK_ASSIGNED,
        )
        session.add(downstream_task)
        session.commit()

    _login(client, username="admin", password="admin-password")
    correction_response = client.post(
        f"/api/admin/cases/corrections/{task_id}",
        json={
            "base_final_version": submitted_final_version,
            "reason": "Unsafe after downstream exists.",
            "supersedes_final_id": str(submitted_final_id),
            "plan_text": "Corrected anesthetic plan",
            "form_json": submitted_form_json,
            "questionnaire_json": submitted_questionnaire_json,
        },
    )

    assert correction_response.status_code == 409, correction_response.text
    assert (
        correction_response.json()["detail"]
        == "Anes-A correction is blocked because downstream B/C/D work exists."
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        finals = session.exec(select(TaskFinal).where(TaskFinal.task_id == task.id)).all()

    assert artifact.final_version == submitted_final_version
    assert len(finals) == 1


def _create_submitted_anes_a_task_for_correction(
    app,
    client,
    *,
    patient_mrn: str,
    procedure_name: str,
) -> tuple[str, UUID, dict[str, object], dict[str, object], int]:
    with app.state.session_factory() as session:
        existing_subset_count = len(
            session.exec(select(Case).where(sql_attr(Case.subset_selected).is_(True))).all()
        )
    target_subset_goal = existing_subset_count + 1
    _set_runtime_goal_counts(
        client,
        component_1_goal_cases=target_subset_goal,
        component_4_goal_cases=target_subset_goal,
        reason=f"force_subset_for_{patient_mrn.lower()}",
    )
    intake_response = client.get("/api/admin/operations/anes-a-intake")
    assert intake_response.status_code == 200, intake_response.text
    intake_status = intake_response.json()["anes_a_intake"]
    if not intake_status["is_open"]:
        assert intake_status["resume_allowed"] is True, intake_status
        resume_response = client.patch(
            "/api/admin/operations/anes-a-intake",
            json={
                "intake_enabled": True,
                "reason": f"resume_intake_for_{patient_mrn.lower()}",
            },
        )
        assert resume_response.status_code == 200, resume_response.text
        assert resume_response.json()["anes_a_intake"]["is_open"] is True
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn=patient_mrn,
            procedure_date="2030-03-14",
            surgical_specialty="General Surgery",
            procedure_name=procedure_name,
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
    chat_response = _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )
    assert chat_response.status_code == 200, chat_response.text
    assert _workflow_command_result(chat_response)["subset_selected"] is True
    _post_anes_a_updated_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        plan_text="Updated anesthetic plan",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        task_id = _task_public_id_for(session, task)

    submit_response = _post_task_submit_workflow_command(
        client,
        app,
        task_id,
        plan_text="Updated anesthetic plan",
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        questionnaire_json=_utility_questionnaire_payload(),
        self_reported_inactive_seconds=0,
    )
    assert submit_response.status_code == 200, submit_response.text
    submit_result = _workflow_command_result(submit_response)
    assert submit_result["latest_final"]["final_version"] == 1
    assert submit_result["current_work_artifact"]["final_version"] == 1

    with app.state.session_factory() as session:
        submitted_task = _task_record(session, task_id)
        submitted_artifact = _task_work_artifact_record(session, submitted_task)
        submitted_final = session.exec(
            select(TaskFinal).where(
                TaskFinal.task_id == submitted_task.id, TaskFinal.final_version == 1
            )
        ).one()

    return (
        task_id,
        submitted_final.id,
        dict(submitted_final.form_json or {}),
        dict(submitted_final.questionnaire_json or {}),
        submitted_artifact.final_version,
    )


def test_admin_correction_defaults_to_latest_final_when_supersedes_id_omitted(
    app_client_all_selected,
) -> None:
    app, client, _settings = app_client_all_selected
    (
        task_id,
        submitted_final_id,
        submitted_form_json,
        submitted_questionnaire_json,
        submitted_final_version,
    ) = _create_submitted_anes_a_task_for_correction(
        app,
        client,
        patient_mrn="CORRECTION-DEFAULT-0001",
        procedure_name="Correction default lineage",
    )

    _login(client, username="admin", password="admin-password")
    response = client.post(
        f"/api/admin/cases/corrections/{task_id}",
        json={
            "base_final_version": submitted_final_version,
            "reason": "Default latest final lineage.",
            "plan_text": "Corrected anesthetic plan",
            "form_json": submitted_form_json,
            "questionnaire_json": submitted_questionnaire_json,
        },
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"final_version": 2}

    with app.state.session_factory() as session:
        corrected_task = _task_record(session, task_id)
        latest_final = session.exec(
            select(TaskFinal)
            .where(TaskFinal.task_id == corrected_task.id)
            .order_by(sql_attr(TaskFinal.final_version).desc())
        ).first()

    assert latest_final is not None
    assert latest_final.supersedes_final_id == submitted_final_id


def test_admin_correction_rejects_unknown_superseded_final(app_client_all_selected) -> None:
    app, client, _settings = app_client_all_selected
    (
        task_id,
        _submitted_final_id,
        submitted_form_json,
        submitted_questionnaire_json,
        submitted_final_version,
    ) = _create_submitted_anes_a_task_for_correction(
        app,
        client,
        patient_mrn="CORRECTION-MISSING-0001",
        procedure_name="Correction missing lineage",
    )

    _login(client, username="admin", password="admin-password")
    response = client.post(
        f"/api/admin/cases/corrections/{task_id}",
        json={
            "base_final_version": submitted_final_version,
            "reason": "Unknown final lineage.",
            "supersedes_final_id": str(uuid4()),
            "plan_text": "Corrected anesthetic plan",
            "form_json": submitted_form_json,
            "questionnaire_json": submitted_questionnaire_json,
        },
    )

    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "Task final not found"


def test_admin_correction_rejects_superseded_final_from_other_task(app_client_all_selected) -> None:
    app, client, _settings = app_client_all_selected
    (
        task_id,
        _submitted_final_id,
        submitted_form_json,
        submitted_questionnaire_json,
        submitted_final_version,
    ) = _create_submitted_anes_a_task_for_correction(
        app,
        client,
        patient_mrn="CORRECTION-CROSS-0001",
        procedure_name="Correction primary task",
    )
    _login(client, username="admin", password="admin-password")
    client.post("/api/auth/logout").raise_for_status()
    (
        other_task_id,
        other_submitted_final_id,
        _other_form_json,
        _other_questionnaire_json,
        _other_submitted_final_version,
    ) = _create_submitted_anes_a_task_for_correction(
        app,
        client,
        patient_mrn="CORRECTION-CROSS-0002",
        procedure_name="Correction secondary task",
    )
    assert other_task_id != task_id

    _login(client, username="admin", password="admin-password")
    response = client.post(
        f"/api/admin/cases/corrections/{task_id}",
        json={
            "base_final_version": submitted_final_version,
            "reason": "Cross-task lineage.",
            "supersedes_final_id": str(other_submitted_final_id),
            "plan_text": "Corrected anesthetic plan",
            "form_json": submitted_form_json,
            "questionnaire_json": submitted_questionnaire_json,
        },
    )

    assert response.status_code == 409, response.text
    assert (
        response.json()["detail"] == "Correction supersedes_final_id must belong to the same task."
    )


def test_admin_correction_rejects_stale_superseded_final(app_client_all_selected) -> None:
    app, client, _settings = app_client_all_selected
    (
        task_id,
        submitted_final_id,
        submitted_form_json,
        submitted_questionnaire_json,
        submitted_final_version,
    ) = _create_submitted_anes_a_task_for_correction(
        app,
        client,
        patient_mrn="CORRECTION-STALE-0001",
        procedure_name="Correction stale lineage",
    )

    _login(client, username="admin", password="admin-password")
    first_response = client.post(
        f"/api/admin/cases/corrections/{task_id}",
        json={
            "base_final_version": submitted_final_version,
            "reason": "First correction.",
            "supersedes_final_id": str(submitted_final_id),
            "plan_text": "First corrected anesthetic plan",
            "form_json": submitted_form_json,
            "questionnaire_json": submitted_questionnaire_json,
        },
    )
    assert first_response.status_code == 200, first_response.text

    stale_response = client.post(
        f"/api/admin/cases/corrections/{task_id}",
        json={
            "base_final_version": submitted_final_version + 1,
            "reason": "Stale correction.",
            "supersedes_final_id": str(submitted_final_id),
            "plan_text": "Second corrected anesthetic plan",
            "form_json": submitted_form_json,
            "questionnaire_json": submitted_questionnaire_json,
        },
    )

    assert stale_response.status_code == 409, stale_response.text
    assert (
        stale_response.json()["detail"]
        == "Correction supersedes_final_id must reference the latest final."
    )
