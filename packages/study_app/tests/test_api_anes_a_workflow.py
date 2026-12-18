# ruff: noqa: F403,F405,I001

from uuid import UUID, uuid4

import pytest

from .api_helpers import *
from study_app.domain_errors import DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    Case,
    User,
)
from study_app.services.secondary_workflow_lifecycle import (
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.services.selection import decide_subset_for_case, reconcile_all_case_subset_decisions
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


def test_non_subset_case_auto_locks_after_chat_ehr(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "12345",
                "procedure_date": "2026-03-14",
                "surgical_specialty": "Orthopedic Surgery & Podiatry",
                "procedure_name": "Arthroplasty",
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
    chat_response = _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )
    assert chat_response.status_code == 200, chat_response.text
    assert _workflow_command_result(chat_response)["subset_selected"] is False

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = current_task_work_artifact(session, task=task)
        case = _case_record(session, case_id)
        task_id = _task_public_id_for(session, task)

    assert task.status == TaskStatus.TASK_LOCKED
    assert artifact is not None
    assert artifact.final_version == 1
    assert artifact.task_step == "submitted"
    assert case is not None
    assert case.subset_selected is False

    locked_activity_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json={
            "lease_identity": _task_edit_lease_identity(app, task_id),
            "event_type": "TASK_RESUMED",
            "task_work_artifact_id": str(artifact.id),
            "raw_elapsed_seconds": 42,
            "system_active_seconds": 30,
            "metadata": {"source": "locked-no-op"},
        },
    )
    assert locked_activity_response.status_code == 409, locked_activity_response.text
    assert locked_activity_response.json()["detail"] == "Completed tasks may not record activity."

    with app.state.session_factory() as session:
        refreshed_task = _task_record(session, task_id)
        refreshed_artifact = (
            current_task_work_artifact(session, task=refreshed_task)
            if refreshed_task is not None
            else None
        )
        questionnaire_events = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == _task_uuid(session, task_id),
                TaskEvent.event_type == TaskEventType.QUESTIONNAIRE_STARTED,
            )
        ).all()

    assert refreshed_task is not None
    assert refreshed_task.status == TaskStatus.TASK_LOCKED
    assert refreshed_artifact is not None
    assert refreshed_artifact.task_step == "submitted"
    assert refreshed_artifact.locked_at is not None
    assert len(questionnaire_events) == 1


def test_subset_decision_ignores_in_progress_anes_a_cases(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    in_progress_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="SUBSET-IN-PROGRESS",
            procedure_date="2026-03-14",
            surgical_specialty="Orthopedic Surgery & Podiatry",
            procedure_name="In-progress case",
        ),
    )
    assert in_progress_response.status_code == 201, in_progress_response.text

    candidate_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="SUBSET-CANDIDATE",
            procedure_date="2026-03-15",
            surgical_specialty="General Surgery",
            procedure_name="Candidate case",
        ),
    )
    assert candidate_response.status_code == 201, candidate_response.text
    candidate_case_id = candidate_response.json()["id"]

    _post_anes_a_initial_plan_complete_workflow_command(
        client,
        app,
        case_id=candidate_case_id,
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        plan_text="Initial anesthetic plan",
    )
    chat_response = _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=candidate_case_id,
        form_json=_chat_ehr_payload(),
    )
    assert chat_response.status_code == 200, chat_response.text

    with app.state.session_factory() as session:
        decision = session.exec(
            select(SubsetDecision).where(
                SubsetDecision.case_id == _case_uuid(session, candidate_case_id)
            )
        ).one()

    assert decision.algorithm_snapshot_json["n"] == 1
    assert decision.algorithm_snapshot_json["prior_decided_count"] == 0
    assert decision.algorithm_snapshot_json["decision_index"] == 1


def test_existing_subset_decision_reconciles_case_subset_cache(app_client) -> None:
    app, client, settings = app_client
    _set_runtime_goal_counts(
        client,
        component_1_goal_cases=1,
        component_4_goal_cases=1,
        reason="force_reconciled_subset_decision",
    )
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="SUBSET-RECONCILE",
            procedure_date="2026-03-16",
            surgical_specialty="General Surgery",
            procedure_name="Reconcile case",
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

    with app.state.session_factory() as session:
        case_uuid = _case_uuid(session, case_id)
        decision = session.exec(
            select(SubsetDecision).where(SubsetDecision.case_id == case_uuid)
        ).one()
        decision_id = decision.id
        decided_at = decision.decided_at
        case = _case_record(session, case_id)
        case.subset_selected = False
        case.subset_locked_at = None
        session.add(case)
        session.commit()

    with app.state.session_factory() as session:
        case_uuid = _case_uuid(session, case_id)
        reconciled_decision = decide_subset_for_case(
            session,
            settings=settings,
            case_id=case_uuid,
        )
        session.commit()
        repaired_case = _case_record(session, case_id)

    assert reconciled_decision.id == decision_id
    assert repaired_case.subset_selected is True
    assert repaired_case.subset_locked_at == decided_at


def test_subset_decision_reuse_mode_requires_existing_decision(app_client) -> None:
    app, client, settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="SUBSET-REUSE-MISSING",
            procedure_date="2026-03-17",
            surgical_specialty="General Surgery",
            procedure_name="Missing decision reuse case",
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    with app.state.session_factory() as session:
        case_uuid = _case_uuid(session, case_id)
        with pytest.raises(DomainInvariantError, match="Subset decision is missing"):
            decide_subset_for_case(
                session,
                settings=settings,
                case_id=case_uuid,
                create_if_missing=False,
            )


def test_subset_decision_backfill_creates_missing_decision_from_case_cache(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="SUBSET-BACKFILL-CACHE",
            procedure_date="2026-03-18",
            surgical_specialty="General Surgery",
            procedure_name="Cache-only subset case",
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]
    decided_at = datetime(2026, 3, 18, 17, 0, tzinfo=UTC)
    updated_at = datetime(2026, 3, 18, 18, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        case.subset_selected = True
        case.subset_locked_at = decided_at
        session.add(case)
        session.commit()

    with app.state.session_factory() as session:
        result = reconcile_all_case_subset_decisions(
            session,
            updated_at=updated_at,
            create_missing_decisions_from_case_cache=True,
        )
        session.commit()
        case_uuid = _case_uuid(session, case_id)
        decision = session.exec(
            select(SubsetDecision).where(SubsetDecision.case_id == case_uuid)
        ).one()
        repaired_case = _case_record(session, case_id)

    assert result.created_decisions == 1
    assert decision.selected is True
    assert decision.decided_at == decided_at
    assert decision.algorithm_snapshot_json["source"] == "case_cache_backfill"
    assert repaired_case.subset_selected is True
    assert repaired_case.subset_locked_at == decided_at


def test_anes_a_completion_workflow_commands_match_expected_task_behavior(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="COMMAND-ROUTES-0001",
            procedure_date="2026-03-18",
            surgical_specialty="General Surgery",
            procedure_name="Command route appendectomy",
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    initial_plan_response = _post_anes_a_initial_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        plan_text="Command route initial anesthetic plan",
    )
    assert initial_plan_response.status_code == 200, initial_plan_response.text

    chat_response = _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )
    assert chat_response.status_code == 200, chat_response.text
    assert _workflow_command_result(chat_response)["subset_selected"] is False

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = current_task_work_artifact(session, task=task)
        case = _case_record(session, case_id)

    assert task.status == TaskStatus.TASK_LOCKED
    assert artifact is not None
    assert artifact.final_version == 1
    assert artifact.task_step == "submitted"
    assert case is not None
    assert case.subset_selected is False


def test_initial_plan_rejects_present_but_malformed_manual_chart_review_payload(
    app_client,
) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="MALFORMED-MANUAL-0001",
            procedure_date="2026-03-18",
            surgical_specialty="General Surgery",
            procedure_name="Malformed manual review fallback case",
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    initial_plan_response = _post_task_workflow_command(
        client,
        app,
        _case_role_task_public_id(app, case_id=case_id, role=StudyRole.A),
        command_type="ANES_A_INITIAL_PLAN_COMPLETE",
        expected_draft_version="current",
        plan_text="Malformed manual review should not fall through",
        form_json={"manual_chart_review": {"sections": "bad"}},
        expect_completed=False,
    )
    rejected = _assert_workflow_command_rejected(initial_plan_response)
    assert "Sections payload must be a list." in rejected["error_message"]


def test_manual_chart_review_completion_persists_normalized_payload(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="NORMALIZED-MANUAL-0001",
            procedure_date="2026-03-18",
            surgical_specialty="General Surgery",
            procedure_name="Normalized manual review case",
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    manual_payload = _manual_chart_review_payload()
    for section in manual_payload["sections"]:
        section.pop("label", None)
    next(section for section in manual_payload["sections"] if section["key"] == "airway")[
        "label"
    ] = "Airway"

    manual_response = _post_anes_a_initial_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json={"manual_chart_review": manual_payload},
        plan_text="Initial anesthetic plan",
    )
    assert manual_response.status_code == 200, manual_response.text

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).one()

    assert all("label" in section for section in artifact.manual_chart_review_json["sections"])
    assert (
        next(
            section
            for section in artifact.manual_chart_review_json["sections"]
            if section["key"] == "airway"
        )["label"]
        == "Airway & Lines"
    )


def test_chat_ehr_completion_rejects_malformed_lookback_without_advancing_task(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="MALFORMED-CHAT-0001",
            procedure_date="2026-03-18",
            surgical_specialty="General Surgery",
            procedure_name="Malformed ChatEHR lookback case",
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

    chat_response = _post_task_workflow_command(
        client,
        app,
        _case_role_task_public_id(app, case_id=case_id, role=StudyRole.A),
        command_type="ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE",
        expected_draft_version="current",
        form_json=_chat_ehr_payload(lookback="bad"),
        expect_completed=False,
    )
    rejected = _assert_workflow_command_rejected(chat_response)
    assert "ChatEHR lookback payload must be an object." in rejected["error_message"]

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = current_task_work_artifact(session, task=task)

    assert artifact is not None
    assert artifact.task_step == "chat_ehr_chart_review"
    assert artifact.chat_ehr_chart_review_completed_at is None


def test_chat_ehr_completion_persists_normalized_lookback_payload(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="NORMALIZED-CHAT-0001",
            procedure_date="2026-03-18",
            surgical_specialty="General Surgery",
            procedure_name="Normalized ChatEHR payload case",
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

    lookback = {
        "option": "custom",
        "custom_start_date": "2030-03-01",
        "custom_end_date": "2030-03-05",
    }
    chat_payload = _chat_ehr_payload(lookback=lookback)
    next(section for section in chat_payload["sections"] if section["key"] == "airway")["label"] = (
        "Airway"
    )
    chat_response = _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=chat_payload,
    )
    assert chat_response.status_code == 200, chat_response.text

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        draft = _latest_task_draft(session, task.id)
        artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).one()

    assert draft.form_json["chat_ehr_chart_review"]["lookback"] == lookback
    assert artifact.chat_ehr_chart_review_structured_json["lookback"] == lookback
    assert artifact.manual_chart_review_json == draft.form_json["manual_chart_review"]
    assert (
        next(
            section
            for section in artifact.chat_ehr_chart_review_structured_json["sections"]
            if section["key"] == "airway"
        )["label"]
        == "Airway & Lines"
    )


def test_task_context_canonicalizes_historical_airway_labels_in_case_artifact(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="LEGACY-AIRWAY-LABEL-0001",
            procedure_date="2026-03-18",
            surgical_specialty="General Surgery",
            procedure_name="Legacy airway label case",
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

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        task_id = _task_public_id_for(session, task)
        artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).one()
        manual_payload = dict(artifact.manual_chart_review_json)
        manual_sections = [dict(section) for section in manual_payload["sections"]]
        next(section for section in manual_sections if section["key"] == "airway")["label"] = (
            "Airway"
        )
        manual_payload["sections"] = manual_sections
        chat_payload = dict(artifact.chat_ehr_chart_review_structured_json)
        chat_sections = [dict(section) for section in chat_payload["sections"]]
        next(section for section in chat_sections if section["key"] == "airway")["label"] = "Airway"
        chat_payload["sections"] = chat_sections
        artifact.manual_chart_review_json = manual_payload
        artifact.chat_ehr_chart_review_structured_json = chat_payload
        session.add(artifact)
        session.commit()

    context_response = client.get(f"/api/tasks/{task_id}/context")
    assert context_response.status_code == 200, context_response.text
    context_payload = context_response.json()
    artifact_payload = context_payload["case_artifact"]
    assert "artifact" not in context_payload
    assert (
        next(
            section
            for section in artifact_payload["manual_chart_review"]["sections"]
            if section["key"] == "airway"
        )["label"]
        == "Airway & Lines"
    )
    assert (
        next(
            section
            for section in artifact_payload["chat_ehr_chart_review_structured"]["sections"]
            if section["key"] == "airway"
        )["label"]
        == "Airway & Lines"
    )


def test_non_owner_task_and_case_mutations_are_masked_as_not_found(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="MASKED-CASE-0001",
            procedure_date="2026-03-14",
            surgical_specialty="General Surgery",
            procedure_name="Masked mutation case",
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    with app.state.session_factory() as session:
        anes_a_workflow_task = _anes_task(session, case_id, StudyRole.A)
        artifact_id = str(anes_a_workflow_task.current_work_artifact_id)
        task_id = _task_public_id_for(session, anes_a_workflow_task)

    _login(client, username="rater2", password="rater2-password")

    task_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json={
            "lease_identity": {
                "client_device_id": "masked-device",
                "client_session_id": "masked-session",
                "tab_instance_id": "masked-tab",
                "task_work_artifact_id": artifact_id,
            },
            "event_type": "TASK_STARTED",
            "task_work_artifact_id": artifact_id,
            "raw_elapsed_seconds": 0,
            "system_active_seconds": 0,
        },
    )
    assert task_response.status_code == 404, task_response.text
    assert task_response.json()["detail"] == "Task not found"

    case_step_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json={
            "command_id": f"masked-command-{uuid4()}",
            "command_type": "ANES_A_INITIAL_PLAN_COMPLETE",
            "lease_identity": _task_edit_lease_identity(app, task_id),
            "expected_task_work_artifact_id": _task_edit_lease_identity(app, task_id)[
                "task_work_artifact_id"
            ],
            "expected_final_version": _task_final_version(app, task_id),
            "expected_draft_version": _task_draft_version_for_case_role(
                app,
                case_id=case_id,
                role=StudyRole.A,
            ),
            "plan_text": "Masked command plan",
            "form_json": _manual_chart_review_payload(),
        },
    )
    assert case_step_response.status_code == 404, case_step_response.text
    assert case_step_response.json()["detail"] == "Task not found"

    delete_response = client.delete(f"/api/cases/{case_id}")
    assert delete_response.status_code == 404, delete_response.text
    assert delete_response.json()["detail"] == "Case not found"


def test_non_owner_task_and_case_reads_are_masked_as_not_found(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="MASKED-READ-0001",
            procedure_date="2026-03-15",
            surgical_specialty="General Surgery",
            procedure_name="Masked read case",
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    with app.state.session_factory() as session:
        anes_a_workflow_task = _anes_task(session, case_id, StudyRole.A)
        task_id = _task_public_id_for(session, anes_a_workflow_task)

    _login(client, username="rater2", password="rater2-password")

    case_response = client.get(f"/api/cases/{case_id}")
    assert case_response.status_code == 404, case_response.text
    assert case_response.json()["detail"] == "Case not found"

    artifact_response = client.get(f"/api/cases/{case_id}/artifact")
    assert artifact_response.status_code == 404, artifact_response.text
    assert artifact_response.json()["detail"] == "Case not found"

    participants_response = client.get(f"/api/cases/{case_id}/participants")
    assert participants_response.status_code == 404, participants_response.text
    assert participants_response.json()["detail"] == "Case not found"

    task_response = client.get(f"/api/tasks/{task_id}")
    assert task_response.status_code == 404, task_response.text
    assert task_response.json()["detail"] == "Task not found"

    draft_response = client.get(f"/api/tasks/{task_id}/draft")
    assert draft_response.status_code == 404, draft_response.text
    assert draft_response.json()["detail"] == "Task not found"

    context_response = client.get(f"/api/tasks/{task_id}/context")
    assert context_response.status_code == 404, context_response.text
    assert context_response.json()["detail"] == "Task not found"


def test_subset_selected_case_requires_updated_plan_and_submit(app_client_all_selected) -> None:
    app, client, _settings = app_client_all_selected
    _set_runtime_goal_counts(
        client,
        component_1_goal_cases=1,
        component_4_goal_cases=1,
        reason="force_first_case_into_subset",
    )
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "67890",
                "procedure_date": "2026-03-14",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Appendectomy",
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
    chat_response = _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )
    assert chat_response.status_code == 200, chat_response.text
    assert _workflow_command_result(chat_response)["subset_selected"] is True

    updated_plan_response = _post_anes_a_updated_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        plan_text="Updated anesthetic plan",
    )
    assert updated_plan_response.status_code == 200, updated_plan_response.text

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        task_id = _task_public_id_for(session, task)

    submit_response = _post_task_submit_workflow_command(
        client,
        app,
        task_id,
        plan_text="Updated anesthetic plan",
        form_json={},
        questionnaire_json=_utility_questionnaire_payload(),
        self_reported_inactive_seconds=0,
    )
    assert submit_response.status_code == 200, submit_response.text
    submit_result = _workflow_command_result(submit_response)
    assert submit_result["latest_final"]["final_version"] == 1
    assert submit_result["current_work_artifact"]["final_version"] == 1

    with app.state.session_factory() as session:
        refreshed_task = session.get(Task, task.id)
        task_events = session.exec(
            select(TaskEvent)
            .where(TaskEvent.task_id == task.id)
            .order_by(sql_attr(TaskEvent.occurred_at))
        ).all()

    assert refreshed_task is not None
    assert refreshed_task.status == TaskStatus.TASK_LOCKED
    paused_event = next(
        event for event in task_events if event.event_type == TaskEventType.TASK_PAUSED
    )
    submitted_event = next(
        event for event in task_events if event.event_type == TaskEventType.QUESTIONNAIRE_SUBMITTED
    )
    assert paused_event.payload_json["metadata"] == {"reason": "workflow_submitted"}
    assert (
        paused_event.payload_json["raw_elapsed_seconds"]
        == submit_result["current_work_artifact"]["raw_elapsed_seconds"]
    )
    assert (
        paused_event.payload_json["system_active_seconds"]
        == submit_result["current_work_artifact"]["system_active_seconds"]
    )
    assert paused_event.occurred_at <= submitted_event.occurred_at


def test_anes_a_submit_persists_canonical_workflow_form_json(app_client_all_selected) -> None:
    app, client, _settings = app_client_all_selected
    _set_runtime_goal_counts(
        client,
        component_1_goal_cases=1,
        component_4_goal_cases=1,
        reason="force_submit_canonical_case",
    )
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="SUBMIT-CANONICAL-A-0001",
            procedure_date="2026-03-16",
            surgical_specialty="General Surgery",
            procedure_name="Canonical submit case",
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    manual_payload = _manual_chart_review_payload()
    for section in manual_payload["sections"]:
        section.pop("label", None)
    _post_anes_a_initial_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json={"manual_chart_review": manual_payload},
        plan_text="Initial anesthetic plan",
    )

    chat_payload = _chat_ehr_payload(
        lookback={
            "option": "custom",
            "custom_start_date": "2030-03-01",
            "custom_end_date": "2030-03-05",
        }
    )
    for section in chat_payload["sections"]:
        section.pop("label", None)
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=chat_payload,
    )
    _post_anes_a_updated_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        plan_text="Updated anesthetic plan",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        task_id = _task_public_id_for(session, task)
        submitted_form_json = {
            "manual_chart_review": manual_payload,
            "chat_ehr_chart_review": chat_payload,
            "updated_plan_snapshot": "Updated anesthetic plan",
        }

    submit_response = _post_task_submit_workflow_command(
        client,
        app,
        task_id,
        plan_text="Updated anesthetic plan",
        form_json=submitted_form_json,
        questionnaire_json=_utility_questionnaire_payload(),
        self_reported_inactive_seconds=0,
    )
    assert submit_response.status_code == 200, submit_response.text

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        final = session.exec(
            select(TaskFinal).where(
                TaskFinal.task_id == task.id,
                TaskFinal.final_version == artifact.final_version,
            )
        ).one()

    assert all("label" in section for section in final.form_json["manual_chart_review"]["sections"])
    assert all(
        "label" in section for section in final.form_json["chat_ehr_chart_review"]["sections"]
    )
    assert final.form_json["chat_ehr_chart_review"]["lookback"] == {
        "option": "custom",
        "custom_start_date": "2030-03-01",
        "custom_end_date": "2030-03-05",
    }


def test_chat_ehr_revisit_from_updated_plan_preserves_subset_and_keeps_updated_plan_draft(
    app_client_all_selected,
) -> None:
    app, client, _settings = app_client_all_selected
    _set_runtime_goal_counts(
        client,
        component_1_goal_cases=1,
        component_4_goal_cases=1,
        reason="force_revisit_subset_case",
    )
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "REVISIT-A2",
                "procedure_date": "2026-03-16",
                "surgical_specialty": "Cardiothoracic & Vascular Surgery",
                "procedure_name": "ChatEHR revisit",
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

    first_chat_response = _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )
    assert _workflow_command_result(first_chat_response)["subset_selected"] is True

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = current_task_work_artifact(session, task=task)
        draft = _latest_task_draft(session, task.id)
        case = _case_record(session, case_id)
        decision_count_before = session.exec(
            select(SubsetDecision).where(SubsetDecision.case_id == _case_uuid(session, case_id))
        ).all()
        subset_locked_at = case.subset_locked_at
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
                "plan_text": "Working updated plan draft",
                "form_json": {
                    "manual_chart_review": _manual_chart_review_payload(),
                    "chat_ehr_chart_review": _chat_ehr_payload(),
                    "initial_plan_snapshot": "Initial anesthetic plan",
                    "updated_plan_snapshot": "Stale updated plan snapshot",
                },
                "questionnaire_json": {"draft_note": "clear me"},
            },
        ),
    )
    assert save_draft_response.status_code == 200, save_draft_response.text

    revised_chat_payload = _chat_ehr_payload()
    revised_chat_payload["raw_text"] = revised_chat_payload["raw_text"].replace(
        "ChatEHR Allergies",
        "Revised ChatEHR Allergies",
    )
    revised_chat_payload["lookback"] = {
        "option": "custom",
        "custom_start_date": "2030-03-01",
        "custom_end_date": "2030-03-05",
    }
    revised_chat_payload["sections"][0]["entry"]["value"] = "Revised ChatEHR section"
    revisit_response = _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=revised_chat_payload,
    )
    revisit_body = _workflow_command_result(revisit_response)
    assert revisit_body["subset_selected"] is True
    assert revisit_body["draft_reset"] is True
    assert revisit_body["revisited"] is True
    assert revisit_body["next_view"] == "updated_plan"

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        draft = _latest_task_draft(session, task.id)
        case = _case_record(session, case_id)
        reopen_event = session.exec(
            select(TaskEvent)
            .where(
                TaskEvent.task_id == task.id,
                TaskEvent.event_type == TaskEventType.TASK_REOPENED,
            )
            .order_by(sql_attr(TaskEvent.occurred_at).desc())
        ).first()
        decisions = session.exec(
            select(SubsetDecision).where(SubsetDecision.case_id == _case_uuid(session, case_id))
        ).all()

    assert artifact.task_step == "updated_plan"
    assert draft.plan_text == "Working updated plan draft"
    assert draft.questionnaire_json == {}
    assert draft.form_json["chat_ehr_chart_review"]["raw_text"] == revised_chat_payload["raw_text"]
    assert draft.form_json["chat_ehr_chart_review"]["lookback"] == revised_chat_payload["lookback"]
    assert draft.form_json["chat_ehr_chart_review"]["sections"][0]["entry"]["value"] == (
        "Revised ChatEHR section"
    )
    assert draft.form_json["initial_plan_snapshot"] == "Initial anesthetic plan"
    assert "updated_plan_snapshot" not in draft.form_json
    assert case is not None
    assert case.subset_selected is True
    assert case.subset_locked_at == subset_locked_at
    assert len(decisions) == len(decision_count_before) == 1
    assert reopen_event is not None
    assert reopen_event.payload_json["step"] == "chat_ehr_chart_review"
    assert reopen_event.payload_json["from_step"] == "updated_plan"
    assert reopen_event.payload_json["draft_reset"] is True
    assert reopen_event.payload_json["subset_locked"] is True
