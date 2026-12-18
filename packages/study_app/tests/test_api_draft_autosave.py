# ruff: noqa: F403,F405,I001

from uuid import UUID, uuid4


from .api_helpers import *
from study_app.models import (
    AssignmentDecision,
    Case,
    TaskStep,
    TaskWorkArtifact,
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


def test_draft_autosave_normalizes_chat_ehr_payload_for_anes_a(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="DRAFT-CHAT-NORMALIZED-0001",
            procedure_date="2026-03-16",
            surgical_specialty="General Surgery",
            procedure_name="Draft autosave ChatEHR normalization",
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

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        draft = _latest_task_draft(session, task.id)
        task_id = _task_public_id_for(session, task)
        draft_version = draft.draft_version

    chat_payload = _chat_ehr_payload(
        lookback={
            "option": "custom",
            "custom_start_date": "2030-03-01",
            "custom_end_date": "2030-03-05",
        }
    )
    for section in chat_payload["sections"]:
        section.pop("label", None)

    save_draft_response = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "draft_version": draft_version,
                "base_final_version": 0,
                "plan_text": "Working ChatEHR autosave draft",
                "form_json": {
                    "chat_ehr_chart_review": chat_payload,
                    "initial_plan_snapshot": "Initial anesthetic plan",
                },
                "questionnaire_json": _utility_questionnaire_payload(),
            },
        ),
    )
    assert save_draft_response.status_code == 200, save_draft_response.text
    saved_payload = save_draft_response.json()
    assert saved_payload["task"]["id"] == task_id
    assert saved_payload["current_work_artifact"]["task_id"] == task_id
    assert saved_payload["current_work_artifact"]["status"] == "active"
    assert saved_payload["current_work_artifact"]["draft_version"] == draft_version + 1
    assert (
        saved_payload["draft"]["task_work_artifact_id"]
        == saved_payload["current_work_artifact"]["id"]
    )
    assert saved_payload["draft"]["draft_version"] == draft_version + 1
    assert saved_payload["draft"]["plan_text"] == "Working ChatEHR autosave draft"
    assert saved_payload["draft"]["questionnaire_json"] == {}

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        draft = _latest_task_draft(session, task.id)

    assert draft.draft_version == draft_version + 1
    assert draft.form_json["initial_plan_snapshot"] == "Initial anesthetic plan"
    assert draft.questionnaire_json == {}
    assert all(
        "label" in section for section in draft.form_json["chat_ehr_chart_review"]["sections"]
    )
    assert draft.form_json["chat_ehr_chart_review"]["lookback"] == {
        "option": "custom",
        "custom_start_date": "2030-03-01",
        "custom_end_date": "2030-03-05",
    }


def test_draft_autosave_allocates_above_latest_draft_when_artifact_counter_is_stale(
    app_client,
) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="DRAFT-COUNTER-STALE-0001",
            procedure_date="2026-03-16",
            surgical_specialty="General Surgery",
            procedure_name="Draft counter stale allocation",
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

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        task_id = _task_public_id_for(session, task)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        stale_counter = artifact.draft_version
        latest = _latest_task_draft(session, task.id)
        out_of_band_version = latest.draft_version + 3
        session.add(
            TaskDraft(
                task_id=task.id,
                task_work_artifact_id=artifact.id,
                created_at=latest.created_at,
                updated_at=latest.updated_at,
                draft_version=out_of_band_version,
                base_final_version=latest.base_final_version,
                plan_text="Out-of-band newest draft",
                form_json=latest.form_json,
                questionnaire_json=latest.questionnaire_json,
                last_autosaved_at=latest.last_autosaved_at,
                editor_user_id=latest.editor_user_id,
            )
        )
        artifact.draft_version = stale_counter
        session.add(artifact)
        session.commit()

    save_draft_response = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "draft_version": out_of_band_version,
                "base_final_version": 0,
                "plan_text": "Save after stale artifact counter",
                "form_json": {
                    "chat_ehr_chart_review": _chat_ehr_payload(),
                    "initial_plan_snapshot": "Initial anesthetic plan",
                },
                "questionnaire_json": {},
            },
        ),
    )
    assert save_draft_response.status_code == 200, save_draft_response.text

    expected_version = out_of_band_version + 1
    saved_payload = save_draft_response.json()
    assert saved_payload["draft"]["draft_version"] == expected_version
    assert saved_payload["current_work_artifact"]["draft_version"] == expected_version

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        assert artifact.draft_version == expected_version


def test_draft_autosave_rejects_malformed_chat_ehr_payload_without_mutation(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="DRAFT-CHAT-MALFORMED-0001",
            procedure_date="2026-03-16",
            surgical_specialty="General Surgery",
            procedure_name="Draft autosave malformed ChatEHR",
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

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        task_id = _task_public_id_for(session, task)
        artifact = current_task_work_artifact(session, task=task)
        assert artifact is not None
        draft_version = artifact.draft_version
        draft_rows_before = session.exec(
            select(TaskDraft).where(TaskDraft.task_id == task.id)
        ).all()

    save_draft_response = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "draft_version": draft_version,
                "base_final_version": 0,
                "plan_text": "Working malformed ChatEHR draft",
                "form_json": {
                    "chat_ehr_chart_review": _chat_ehr_payload(lookback="bad"),
                },
                "questionnaire_json": {},
            },
        ),
    )
    assert save_draft_response.status_code == 409, save_draft_response.text
    assert "ChatEHR lookback payload must be an object." in save_draft_response.json()["detail"]

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = current_task_work_artifact(session, task=task)
        draft_rows_after = session.exec(select(TaskDraft).where(TaskDraft.task_id == task.id)).all()

    assert artifact is not None
    assert artifact.draft_version == draft_version
    assert len(draft_rows_after) == len(draft_rows_before)


def test_draft_autosave_normalizes_anes_a_utility_questionnaire(app_client_all_selected) -> None:
    app, client, _settings = app_client_all_selected
    _set_runtime_goal_counts(
        client,
        component_1_goal_cases=1,
        component_4_goal_cases=1,
        reason="force_questionnaire_autosave_case",
    )
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="DRAFT-QUESTIONNAIRE-0001",
            procedure_date="2026-03-16",
            surgical_specialty="General Surgery",
            procedure_name="Draft autosave utility questionnaire",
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
    _post_anes_a_updated_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        plan_text="Updated anesthetic plan",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        draft = _latest_task_draft(session, task.id)
        task_id = _task_public_id_for(session, task)
        draft_version = draft.draft_version

    save_draft_response = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "draft_version": draft_version,
                "base_final_version": 0,
                "plan_text": "Working utility questionnaire draft",
                "form_json": {},
                "questionnaire_json": {
                    "sections": [
                        {
                            "key": "patient_info",
                            "rating": "Helpful",
                            "harm_severity": 0,
                            "rationale": {"value": "Useful summary", "explicit_blank": False},
                        }
                    ]
                },
            },
        ),
    )
    assert save_draft_response.status_code == 200, save_draft_response.text
    saved_draft = save_draft_response.json()["draft"]
    assert len(saved_draft["questionnaire_json"]["sections"]) > 1
    assert saved_draft["questionnaire_json"]["sections"][0]["rating"] == "Helpful"

    # A stale editor must not overwrite the saved grade.
    stale = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "draft_version": draft_version,
                "base_final_version": 0,
                "plan_text": "Stale utility draft",
                "form_json": {},
                "questionnaire_json": _utility_questionnaire_payload(),
            },
        ),
    )
    assert stale.status_code == 409, stale.text

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = current_task_work_artifact(session, task=task)
        draft = _latest_task_draft(session, task.id)

    assert artifact is not None
    assert artifact.task_step == TaskStep.UTILITY_QUESTIONNAIRE
    assert len(draft.questionnaire_json["sections"]) > 1
    assert draft.questionnaire_json["sections"][0]["rating"] == "Helpful"
    assert draft.questionnaire_json == saved_draft["questionnaire_json"]
    assert draft.questionnaire_json["sections"][0]["harm_severity"] == 0
    assert draft.questionnaire_json["sections"][0]["operational_consequence"] is None


def test_efficiency_reviewer_draft_autosave_persists_normalized_payload(
    app_client_all_selected,
) -> None:
    app, client, _settings = app_client_all_selected
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-draft-efficiency",
        patient_mrn="DRAFT-EFFICIENCY-0001",
        procedure_name="Efficiency autosave",
        role=StudyRole.D,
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
                "raw_elapsed_seconds": 5,
                "system_active_seconds": 5,
                "metadata": {"source": "d-draft-start"},
            },
        ),
    ).raise_for_status()
    plan_response = _post_secondary_plan_complete_workflow_command(
        client,
        app,
        task_id,
        plan_text="Efficiency draft plan",
    )
    assert plan_response.status_code == 200, plan_response.text
    plan_result = _workflow_command_result(plan_response)

    save_draft_response = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "draft_version": plan_result["current_work_artifact"]["draft_version"],
                "base_final_version": 0,
                "plan_text": "Efficiency draft plan",
                "form_json": {},
                "questionnaire_json": {
                    "additional_manual_chart_review": "true",
                    "reason": {"value": "Need extra review", "explicit_blank": False},
                },
            },
        ),
    )
    assert save_draft_response.status_code == 200, save_draft_response.text

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        draft = _latest_task_draft(session, task.id)

    assert task.role == StudyRole.D
    assert draft.questionnaire_json == {
        "additional_manual_chart_review": True,
        "reason": {"value": "Need extra review", "explicit_blank": False},
    }


def test_efficiency_reviewer_draft_autosave_rejects_malformed_payload(
    app_client_all_selected,
) -> None:
    app, client, _settings = app_client_all_selected
    _, task_id, reviewer_username = _prepare_secondary_task(
        app,
        client,
        block_slug="block-draft-efficiency-malformed",
        patient_mrn="DRAFT-EFFICIENCY-0002",
        procedure_name="Efficiency autosave malformed",
        role=StudyRole.D,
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
                "raw_elapsed_seconds": 5,
                "system_active_seconds": 5,
                "metadata": {"source": "d-draft-start"},
            },
        ),
    ).raise_for_status()
    plan_response = _post_secondary_plan_complete_workflow_command(
        client,
        app,
        task_id,
        plan_text="Efficiency draft plan",
    )
    assert plan_response.status_code == 200, plan_response.text

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        draft_rows_before = session.exec(
            select(TaskDraft).where(TaskDraft.task_id == task.id)
        ).all()
    draft_version_before = _task_draft_version(app, task_id)

    save_draft_response = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "draft_version": draft_version_before,
                "base_final_version": 0,
                "plan_text": "Efficiency draft plan",
                "form_json": {},
                "questionnaire_json": {
                    "additional_manual_chart_review": "bad",
                    "reason": {"value": "", "explicit_blank": False},
                },
            },
        ),
    )
    assert save_draft_response.status_code == 409, save_draft_response.text

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = current_task_work_artifact(session, task=task)
        draft_rows_after = session.exec(select(TaskDraft).where(TaskDraft.task_id == task.id)).all()

    assert artifact is not None
    assert artifact.draft_version == draft_version_before
    assert len(draft_rows_after) == len(draft_rows_before)
