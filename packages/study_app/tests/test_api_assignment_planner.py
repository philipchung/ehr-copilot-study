# ruff: noqa: F403,F405,I001

from contextlib import contextmanager
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from .api_helpers import *
from study_app.models import (
    AssignmentDecision,
    AssignmentQueueItem,
    AssignmentQueueReason,
    AssignmentQueueStatus,
    AssignmentOwnershipEndReason,
    BlockPlanningAcceptedVersion,
    Case,
    RaterService,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.db import stable_advisory_lock_key
from study_app.services import block_planner, planner_publish_executor
from study_app.services.assignments import ASSIGNMENT_ROLE_LOCK_NAMESPACE
from study_app.services.block_planner_shared import block_planner_mutation_lock_key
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


def test_assignment_decisions_enforce_one_active_assignment_per_case_role(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        anes_a = session.exec(select(User).where(User.username == "rater1")).one()
        rater_two = session.exec(select(User).where(User.username == "rater2")).one()
        rater_three = session.exec(select(User).where(User.username == "rater3")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        case = Case(
            block_id=block.id,
            accrual_block_id=block.id,
            anes_a_user_id=anes_a.id,
            rater_service=RaterService.OR,
            patient_mrn="ACTIVE-UNIQUE-001",
            procedure_date=datetime(2030, 3, 15, 12, 0, tzinfo=UTC).date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Active assignment uniqueness test",
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=rater_two.id,
            status=TaskStatus.TASK_ASSIGNED,
        )
        session.add(task)
        session.flush()
        artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.B,
            owner_user_id=rater_two.id,
            attribution_block_id=block.id,
        )
        session.add(artifact)
        session.flush()
        ended_assignment = AssignmentDecision(
            case_id=case.id,
            role=StudyRole.B,
            assigned_user_id=rater_two.id,
            task_id=task.id,
            task_work_artifact_id=artifact.id,
            assignment_block_id=block.id,
            decided_at=datetime(2030, 3, 15, 12, 0, tzinfo=UTC),
        )
        ended_assignment.released_at = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
        ended_assignment.ownership_ended_at = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
        ended_assignment.ownership_end_reason = AssignmentOwnershipEndReason.RELEASED
        session.add(ended_assignment)
        active_assignment = AssignmentDecision(
            case_id=case.id,
            role=StudyRole.B,
            assigned_user_id=rater_two.id,
            task_id=task.id,
            task_work_artifact_id=artifact.id,
            assignment_block_id=block.id,
        )
        session.add(active_assignment)
        session.flush()
        artifact.current_assignment_id = active_assignment.id
        artifact.created_by_assignment_id = active_assignment.id
        task.current_assignment_decision_id = active_assignment.id
        task.current_work_artifact_id = artifact.id
        session.add(artifact)
        session.add(task)

        session.add(
            AssignmentDecision(
                case_id=case.id,
                role=StudyRole.B,
                assigned_user_id=rater_three.id,
                task_id=task.id,
                task_work_artifact_id=artifact.id,
                assignment_block_id=block.id,
            )
        )
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_assignment_preview_accept_revert_and_publish_selected_version(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-accepted-assignment",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_accepted_assignment_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "ACCEPTED-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Accepted workflow case",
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
    initial_preview_response = _generate_assignment_preview(client, block_id)
    _close_block(client, block_id)

    initial_preview = _assignment_plan_payload(initial_preview_response)
    accept_v1_response = _save_assignment_preview_version(client, block_id, initial_preview)
    assert accept_v1_response.status_code == 200, accept_v1_response.text
    accept_v1 = _assignment_plan_payload(accept_v1_response)
    assert accept_v1["selected_accepted_version"]["version_number"] == 1
    assert len(accept_v1["accepted_versions"]) == 1
    assert accept_v1["live_version"] is None
    assert accept_v1["publish_preview"]["accepted_version_number"] == 1
    version_1 = accept_v1["selected_accepted_version"]

    recompute_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft/recompute",
        json={},
    )
    assert recompute_response.status_code == 200, recompute_response.text

    recompute_payload = _assignment_plan_payload(recompute_response)
    accept_v2_response = _save_assignment_preview_version(client, block_id, recompute_payload)
    assert accept_v2_response.status_code == 200, accept_v2_response.text
    accept_v2 = _assignment_plan_payload(accept_v2_response)
    assert accept_v2["selected_accepted_version"]["version_number"] == 2
    assert len(accept_v2["accepted_versions"]) == 2

    revert_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{version_1['id']}/restore"
    )
    assert revert_response.status_code == 200, revert_response.text
    reverted = _assignment_plan_payload(revert_response)
    reverted_version = reverted["selected_accepted_version"]
    assert reverted_version["id"] == version_1["id"]
    assert reverted_version["version_number"] == 1
    assert reverted["working_draft"]["base_accepted_version_id"] == version_1["id"]
    assert reverted_version["planned_assignments_json"] == version_1["planned_assignments_json"]
    assert len(reverted["accepted_versions"]) == 2
    assert reverted["live_version"] is None

    publish_response = _publish_assignment_preview_version(
        client,
        block_id,
        accepted_version_id=reverted_version["id"],
    )
    assert publish_response.status_code == 200, publish_response.text
    publish_payload = publish_response.json()["publish"]
    assert publish_payload["accepted_version_id"] == reverted_version["id"]
    assert publish_payload["live_version_id"] == reverted_version["id"]

    planner_response = _get_assignment_preview_snapshot(client, block_id)
    assert planner_response.status_code == 200, planner_response.text
    planner = _assignment_plan_payload(planner_response)
    assert planner["live_version"]["id"] == reverted_version["id"]
    assert planner["block"]["accepted_version_count"] == 2
    assert planner["block"]["live_version_published_at"] is not None
    assert planner["block"]["has_unpublished_accepted_version"] is True

    with app.state.session_factory() as session:
        block = session.get(StudyBlock, block_id)
        assert block is not None
        accepted_events = session.exec(
            select(SystemEvent)
            .where(
                SystemEvent.block_id == block.id,
                SystemEvent.event_type == SystemEventType.ASSIGNMENT_VERSION_ACCEPTED,
            )
            .order_by(sql_attr(SystemEvent.occurred_at))
        ).all()

    assert len(accepted_events) == 2


def test_accepted_assignment_version_reports_stale_scoring_weights_until_resaved(
    app_client,
) -> None:
    app, client, settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-stale-scoring-metadata",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
        intake_enabled=True,
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_stale_scoring_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "MRN-STALESCORING",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Scoring metadata refresh procedure",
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
    initial_preview = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    accept_v1 = _assignment_plan_payload(
        _save_assignment_preview_version(client, block_id, initial_preview)
    )
    version_1 = accept_v1["selected_accepted_version"]
    original_scoring_weights = version_1["planner_inputs_json"]["scoring_weights"]
    assert version_1["is_stale"] is False
    assert version_1["has_current_scoring_weights"] is True

    settings.assignment_load_balance_weight = original_scoring_weights["load_balance_weight"] + 0.5

    stale_plan = _assignment_plan_payload(
        _get_assignment_preview_snapshot(
            client,
            block_id,
            accepted_version_id=UUID(version_1["id"]),
        )
    )
    stale_version = stale_plan["selected_accepted_version"]
    assert stale_version["id"] == version_1["id"]
    assert stale_version["is_stale"] is True
    assert stale_version["has_current_scoring_weights"] is False

    recompute_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft/recompute",
        json={},
    )
    assert recompute_response.status_code == 200, recompute_response.text
    recomputed = _assignment_plan_payload(recompute_response)
    assert (
        recomputed["working_draft"]["planned_assignments_json"]
        == version_1["planned_assignments_json"]
    )
    assert (
        recomputed["working_draft"]["planner_inputs_json"]["scoring_weights"]["load_balance_weight"]
        == settings.assignment_load_balance_weight
    )

    accept_v2 = _assignment_plan_payload(
        _save_assignment_preview_version(client, block_id, recomputed)
    )
    version_2 = accept_v2["selected_accepted_version"]
    assert version_2["id"] != version_1["id"]
    assert version_2["is_stale"] is False
    assert version_2["has_current_scoring_weights"] is True
    assert version_2["planner_inputs_json"]["scoring_weights"] != original_scoring_weights


def test_accept_assignment_preview_rejects_anes_a_as_evaluator(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-accept-reject-anes-a",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="accept_reject_anes_a")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "ACCEPT-ANES-A-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Reject Anes-A evaluator",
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
    preview = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    _close_block(client, block_id)
    with app.state.session_factory() as session:
        case = resolve_case_by_public_id(session, case_id)
        assert case is not None
        case_uuid = str(case.id)
        anes_a_user_id = str(case.anes_a_user_id)

    working_draft = preview["working_draft"]
    planned_assignments = {
        case_key: dict(task_map)
        for case_key, task_map in working_draft["planned_assignments_json"].items()
    }
    planned_assignments[case_uuid]["anes_b_evaluation"] = anes_a_user_id
    response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions",
        json={
            "base_accepted_version_id": working_draft["base_accepted_version_id"],
            "planned_assignments_json": planned_assignments,
        },
    )

    assert response.status_code == 422


def test_accept_assignment_preview_rejects_duplicate_evaluator(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-accept-reject-duplicate",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="accept_reject_duplicate")
    _login(client, username="admin", password="admin-password")
    _set_runtime_goal_counts(
        client,
        component_1_goal_cases=1,
        component_4_goal_cases=1,
        reason="accept_reject_duplicate_subset",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "ACCEPT-DUP-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Reject duplicate evaluator",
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
    preview = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    _close_block(client, block_id)
    with app.state.session_factory() as session:
        case = resolve_case_by_public_id(session, case_id)
        assert case is not None
        assert case.subset_selected is True
        case_uuid = str(case.id)

    working_draft = preview["working_draft"]
    planned_assignments = {
        case_key: dict(task_map)
        for case_key, task_map in working_draft["planned_assignments_json"].items()
    }
    planned_user_id = str(_user_id_for_username(app, "rater2"))
    planned_assignments[case_uuid]["anes_b_evaluation"] = planned_user_id
    planned_assignments[case_uuid]["anes_c_evaluation"] = planned_user_id
    response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions",
        json={
            "base_accepted_version_id": working_draft["base_accepted_version_id"],
            "planned_assignments_json": planned_assignments,
        },
    )

    assert response.status_code == 422


def test_planner_recompute_and_reset_persist_working_draft_state(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-planner-draft-persistence",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client, start=block_start, reason="block_planner_draft_persistence_anchor"
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "DRAFT-PERSIST-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Planner working draft persistence case",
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
    initial_preview = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    _close_block(client, block_id)

    accept_v1_response = _save_assignment_preview_version(client, block_id, initial_preview)
    assert accept_v1_response.status_code == 200, accept_v1_response.text
    accept_v1 = _assignment_plan_payload(accept_v1_response)
    version_1 = accept_v1["selected_accepted_version"]

    recompute_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft/recompute",
    )
    assert recompute_response.status_code == 200, recompute_response.text
    recomputed = _assignment_plan_payload(recompute_response)
    recomputed_working_draft = recomputed["working_draft"]
    assert recomputed_working_draft["base_accepted_version_id"] == version_1["id"]
    assert recomputed_working_draft["exclusions_json"] == {}
    assert recomputed_working_draft["planner_inputs_json"]["version"] == 1
    assert recomputed_working_draft["planner_inputs_json"]["restriction_exclusions"] == {}
    assert "manual_exclusions" not in recomputed_working_draft["planner_inputs_json"]

    persisted_after_recompute = _assignment_plan_payload(
        _get_assignment_preview_snapshot(client, block_id)
    )
    assert persisted_after_recompute["working_draft"] == recomputed_working_draft

    accept_v2_response = _save_assignment_preview_version(client, block_id, recomputed)
    assert accept_v2_response.status_code == 200, accept_v2_response.text

    reset_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft/reset",
        json={"accepted_version_id": version_1["id"]},
    )
    assert reset_response.status_code == 200, reset_response.text
    reset_payload = _assignment_plan_payload(reset_response)
    reset_working_draft = reset_payload["working_draft"]
    assert reset_payload["selected_accepted_version"]["id"] == version_1["id"]
    assert reset_working_draft["base_accepted_version_id"] == version_1["id"]
    assert reset_working_draft["exclusions_json"] == version_1["exclusions_json"]
    assert reset_working_draft["planned_assignments_json"] == version_1["planned_assignments_json"]
    assert (
        reset_working_draft["source_preview_snapshot_id"] == version_1["source_preview_snapshot_id"]
    )
    assert (
        reset_working_draft["source_preview_generated_at"]
        == version_1["source_preview_generated_at"]
    )
    assert reset_working_draft["source_block_updated_at"] == version_1["source_block_updated_at"]
    assert reset_working_draft["planner_inputs_json"] == version_1["planner_inputs_json"]

    persisted_after_reset = _assignment_plan_payload(
        _get_assignment_preview_snapshot(client, block_id)
    )
    assert persisted_after_reset["working_draft"] == reset_working_draft


def test_publish_selected_version_blocks_unassignable_rows(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-unassignable-preview",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client, start=block_start, reason="block_unassignable_preview_anchor"
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "UNASSIGN-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Unassignable preview case",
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
    preview = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    _close_block(client, block_id)
    b_row = next(row for row in preview["task_rows"] if row["task_key"] == "anes_b_evaluation")
    recomputed = _assignment_plan_with_planned_user(
        preview,
        case_uuid=b_row["case_uuid"],
        task_key="anes_b_evaluation",
        user_id=None,
    )
    recomputed_b_row = next(
        row for row in recomputed["task_rows"] if row["task_key"] == "anes_b_evaluation"
    )
    recomputed_b_row = {**recomputed_b_row, "planned_assignee_user_id": None}

    accept_response = _save_assignment_preview_version(client, block_id, recomputed)
    assert accept_response.status_code == 200, accept_response.text
    accepted_payload = _assignment_plan_payload(accept_response)
    accepted_version_id = accepted_payload["selected_accepted_version"]["id"]
    assert accepted_payload["publish_preview"]["blocker_count"] == 0
    assert accepted_payload["publish_preview"]["publishable_count"] == 0
    assert accepted_payload["publish_preview"]["queued_without_confirmation_count"] == 1
    issue = next(
        issue
        for issue in accepted_payload["publish_preview"]["issues"]
        if issue["code"] == "unassignable_evaluator_rows"
    )
    assert issue["severity"] == "warning"
    assert issue["row_scoped"] is True
    assert issue["affected_case_ids"] == [recomputed_b_row["case_id"]]
    assert issue["affected_roles"] == ["B"]
    assert issue["affected_rows"][0]["case_id"] == recomputed_b_row["case_id"]
    assert issue["affected_rows"][0]["task_key"] == "anes_b_evaluation"
    impact_row = next(
        row
        for row in accepted_payload["publish_preview"]["impact_rows"]
        if row["task_key"] == "anes_b_evaluation"
    )
    assert impact_row["apply_policy"] == "queue"
    assert impact_row["policy_reason_code"] == "no_planned_assignee"
    assert impact_row["will_queue"] is True
    assert impact_row["will_publish"] is False

    publish_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{accepted_version_id}/publish",
        json={
            "confirmed_force_release_confirmation_keys": [],
        },
    )
    assert publish_response.status_code == 200, publish_response.text
    assert publish_response.json()["publish"]["published_count"] == 0
    assert publish_response.json()["publish"]["queued_count"] == 1


def test_publish_selected_version_rejects_mixed_row_scoped_blockers(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-mixed-row-blocker",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_mixed_row_blocker_anchor")

    case_ids = []
    for index in range(2):
        _login(client, username="rater1", password="rater-password")
        case_response = client.post(
            "/api/cases",
            json=_case_create_payload(
                **{
                    "patient_mrn": f"MIXED-BLOCKER-00{index + 1}",
                    "procedure_date": "2030-03-15",
                    "surgical_specialty": "General Surgery",
                    "procedure_name": f"Mixed blocker case {index + 1}",
                }
            ),
        )
        assert case_response.status_code == 201, case_response.text
        case_id = case_response.json()["id"]
        case_ids.append(case_id)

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
    _publish_assignments_for_block(client, block_id)

    live_snapshot = _assignment_plan_payload(_get_assignment_preview_snapshot(client, block_id))
    live_rows = [
        row
        for row in live_snapshot["task_rows"]
        if row["case_id"] in case_ids and row["task_key"] == "anes_b_evaluation"
    ]
    assert len(live_rows) == 2
    assert all(row["current_assignee_user_id"] for row in live_rows)

    recomputed = live_snapshot
    for row in live_rows:
        alternate_candidate = next(
            candidate["user_id"]
            for candidate in row["candidate_users"]
            if candidate["user_id"] != row["current_assignee_user_id"]
        )
        recomputed = _assignment_plan_with_planned_user(
            recomputed,
            case_uuid=row["case_uuid"],
            task_key="anes_b_evaluation",
            user_id=alternate_candidate,
        )
    recomputed_rows = [
        {
            **row,
            "planned_assignee_user_id": recomputed["working_draft"]["planned_assignments_json"][
                row["case_uuid"]
            ]["anes_b_evaluation"],
        }
        for row in live_snapshot["task_rows"]
        if row["case_id"] in case_ids and row["task_key"] == "anes_b_evaluation"
    ]
    assert len(recomputed_rows) == 2
    assert all(row["planned_assignee_user_id"] for row in recomputed_rows)
    assert all(
        row["planned_assignee_user_id"] != row["current_assignee_user_id"]
        for row in recomputed_rows
    )

    accept_response = _save_assignment_preview_version(client, block_id, recomputed)
    accepted = _assignment_plan_payload(accept_response)
    accepted_version_id = accepted["selected_accepted_version"]["id"]
    locked_case_id, publishable_case_id = case_ids

    with app.state.session_factory() as session:
        locked_task = _anes_task(session, locked_case_id, StudyRole.B)
        publishable_task = _anes_task(session, publishable_case_id, StudyRole.B)
        original_publishable_assignment_id = publishable_task.current_assignment_decision_id
        original_publishable_assignee_id = publishable_task.assignee_user_id
        assert original_publishable_assignment_id is not None
        assert original_publishable_assignee_id is not None

        locked_at = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
        locked_artifact = _task_work_artifact_record(session, locked_task)
        locked_task.status = TaskStatus.TASK_LOCKED
        locked_artifact.status = TaskWorkArtifactStatus.LOCKED
        locked_artifact.locked_at = locked_at
        locked_artifact.task_step = TaskStep.SUBMITTED
        locked_task.updated_at = locked_at
        session.add_all([locked_task, locked_artifact])
        session.commit()

    stale_snapshot = _assignment_plan_payload(
        _get_assignment_preview_snapshot(
            client,
            block_id,
            accepted_version_id=UUID(accepted_version_id),
        )
    )
    publish_preview = stale_snapshot["publish_preview"]
    assert publish_preview["blocker_count"] == 2
    assert publish_preview["hard_blocked_count"] == 1
    assert publish_preview["publishable_count"] == 1
    assert publish_preview["publish_gate_status"] == "blocked"
    issue = next(
        item for item in publish_preview["issues"] if item["code"] == "locked_or_submitted_rows"
    )
    assert issue["severity"] == "blocker"
    assert issue["row_scoped"] is True
    stale_issue = next(
        item for item in publish_preview["issues"] if item["code"] == "stale_accepted_version"
    )
    assert stale_issue["severity"] == "blocker"
    assert stale_issue["row_scoped"] is False

    publish_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{accepted_version_id}/publish",
        json={"confirmed_force_release_confirmation_keys": []},
    )
    assert publish_response.status_code == 409, publish_response.text

    with app.state.session_factory() as session:
        accepted_version = session.get(BlockPlanningAcceptedVersion, UUID(accepted_version_id))
        assert accepted_version is not None
        publishable_task = _anes_task(session, publishable_case_id, StudyRole.B)
        assert accepted_version.published_at is None
        assert publishable_task.current_assignment_decision_id == original_publishable_assignment_id
        assert publishable_task.assignee_user_id == original_publishable_assignee_id


def test_publish_selected_version_logs_case_event_for_carry_forward_case(app_client) -> None:
    app, client, _settings = app_client
    first_block_start = datetime(2030, 4, 4, 0, 0, tzinfo=UTC)
    second_block_start = datetime(2030, 4, 11, 0, 0, tzinfo=UTC)
    first_block_id = _create_block(
        client,
        block_id="block-carry-forward-source",
        start=first_block_start,
        end=datetime(2030, 4, 10, 23, 59, tzinfo=UTC),
    )
    second_block_id = _create_block(
        client,
        block_id="block-carry-forward-publish",
        start=second_block_start,
        end=datetime(2030, 4, 17, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=first_block_start,
        hours_after_start=12,
        reason="carry_forward_source_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "CARRY-FORWARD-001",
                "procedure_date": "2030-04-05",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Carry-forward publish case",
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
        plan_text="Initial carry-forward plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )

    seeded_assignee_id = _user_id_for_username(app, "rater2")
    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        session.add(
            Task(
                case_id=case.id,
                role=StudyRole.B,
                assignee_user_id=seeded_assignee_id,
                status=TaskStatus.TASK_ASSIGNED,
                created_at=datetime(2030, 4, 5, 18, 0, tzinfo=UTC),
                updated_at=datetime(2030, 4, 5, 18, 0, tzinfo=UTC),
                due_at=datetime(2030, 4, 12, 18, 0, tzinfo=UTC),
            )
        )
        session.commit()

    _anchor_clock_within_block(
        client,
        start=second_block_start,
        hours_after_start=12,
        reason="carry_forward_publish_anchor",
    )

    _login(client, username="admin", password="admin-password")
    _close_block(client, second_block_id)
    preview = _assignment_plan_payload(_generate_assignment_preview(client, second_block_id))
    carry_forward_row = next(
        row for row in preview["task_rows"] if row["case_id"] == case_id and row["role"] == "B"
    )
    assert carry_forward_row["current_assignee_user_id"] == str(seeded_assignee_id)
    alternate_candidate_ids = [
        candidate["user_id"]
        for candidate in carry_forward_row["candidate_users"]
        if candidate["user_id"] != carry_forward_row["current_assignee_user_id"]
    ]
    assert alternate_candidate_ids

    recomputed_preview = _assignment_plan_with_planned_user(
        preview,
        case_uuid=carry_forward_row["case_uuid"],
        task_key=carry_forward_row["task_key"],
        user_id=alternate_candidate_ids[0],
    )

    accepted_response = _save_assignment_preview_version(
        client,
        second_block_id,
        recomputed_preview,
    )
    accepted_payload = _assignment_plan_payload(accepted_response)
    accepted_version_id = accepted_payload["selected_accepted_version"]["id"]

    publish_response = _publish_assignment_preview_version(
        client,
        second_block_id,
        accepted_version_id=accepted_version_id,
    )
    assert publish_response.status_code == 200, publish_response.text
    assert sorted(publish_response.json()["refresh_hint"]["affected_block_ids"]) == sorted(
        [str(first_block_id), str(second_block_id)]
    )

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        assert case.block_id == second_block_id
        assert case.accrual_block_id == first_block_id
        publish_events = session.exec(
            select(SystemEvent)
            .where(
                SystemEvent.case_id == case.id,
                SystemEvent.block_id == second_block_id,
                SystemEvent.event_type == SystemEventType.ASSIGNMENTS_PUBLISHED,
            )
            .order_by(sql_attr(SystemEvent.occurred_at).desc())
        ).all()

    assert publish_events
    expected_status = publish_events[0].payload_json["role_changes"]["B"]["status"]
    expected_timeline_detail = f"Anes-B: {expected_status.replace('_', ' ')}"
    assert publish_events[0].payload_json["is_carry_forward"] is True
    assert publish_events[0].payload_json["source_block_id"] == str(first_block_id)

    case_detail_response = client.get(f"/api/admin/cases/{case_id}")
    assert case_detail_response.status_code == 200, case_detail_response.text
    timeline_events = case_detail_response.json()["timeline"]["events"]
    publish_timeline_event = next(
        event
        for event in timeline_events
        if event["source"] == "system"
        and event["event_type"] == "ASSIGNMENTS_PUBLISHED"
        and expected_timeline_detail in event["details"]
    )
    assert publish_timeline_event["title"] == "Assignments published"
    assert publish_events[0].payload_json["role_changes"]["B"]["status"] in {
        "assign",
        "reassign",
    }


def test_publish_selected_version_allows_unchanged_live_unassignable_rows(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-live-unassignable-noop",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_live_unassignable_noop")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "LIVE-UNASSIGN-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Live unassignable no-op publish",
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
    _generate_assignment_preview(client, block_id)
    _close_block(client, block_id)
    _publish_assignment_preview(client, block_id)

    with app.state.session_factory() as session:
        b_task = _anes_task(session, case_id, StudyRole.B)
        assignment = session.get(AssignmentDecision, b_task.current_assignment_decision_id)
        assert assignment is not None
        _release_secondary_task_for_reassignment_test_setup(
            session,
            task=b_task,
            assignment=assignment,
            reason="test_live_unassignable_noop",
        )
        queue_item = AssignmentQueueItem(
            task_id=b_task.id,
            case_id=b_task.case_id,
            block_id=block_id,
            role=StudyRole.B,
            reason=AssignmentQueueReason.RELEASED_FROM_LIVE,
            source_assignment_decision_id=assignment.id,
            metadata_json={"source": "test_live_unassignable_noop"},
        )
        session.add(queue_item)
        queue_item_id = queue_item.id
        session.commit()
        refreshed_queue_item = session.get(AssignmentQueueItem, queue_item_id)
        assert refreshed_queue_item is not None
        assert refreshed_queue_item.status == AssignmentQueueStatus.OPEN
        assert refreshed_queue_item.resolved_at is None

    live_preview_response = _get_assignment_preview_snapshot(client, block_id)
    assert live_preview_response.status_code == 200, live_preview_response.text
    live_preview = _assignment_plan_payload(live_preview_response)
    b_row = next(row for row in live_preview["task_rows"] if row["task_key"] == "anes_b_evaluation")
    assert b_row["current_assignee_user_id"] is None
    recomputed = _assignment_plan_with_planned_user(
        live_preview,
        case_uuid=b_row["case_uuid"],
        task_key="anes_b_evaluation",
        user_id=None,
    )
    recomputed_b_row = next(
        row for row in recomputed["task_rows"] if row["task_key"] == "anes_b_evaluation"
    )
    assert recomputed_b_row["current_assignee_user_id"] is None

    accept_response = _save_assignment_preview_version(client, block_id, recomputed)
    assert accept_response.status_code == 200, accept_response.text
    accepted = _assignment_plan_payload(accept_response)
    accepted_version_id = accepted["selected_accepted_version"]["id"]
    assert accepted["publish_preview"]["change_count"] == 0
    assert accepted["publish_preview"]["unassignable_count"] == 0

    publish_response = _publish_assignment_preview_version(
        client,
        block_id,
        accepted_version_id=accepted_version_id,
    )
    assert publish_response.status_code == 200, publish_response.text
    assert publish_response.json()["publish"]["published_count"] == 0
    assert publish_response.json()["publish"]["queued_count"] == 0

    with app.state.session_factory() as session:
        refreshed_queue_item = session.get(AssignmentQueueItem, queue_item_id)
        assert refreshed_queue_item is not None
        assert refreshed_queue_item.status == AssignmentQueueStatus.OPEN


def test_planner_restore_returns_404_for_unknown_accepted_version(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-restore-missing-version",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="restore_missing_version_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="RESTORE-404-0001",
            procedure_date="2030-03-15",
            surgical_specialty="General Surgery",
            procedure_name="Missing restore version case",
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
    _generate_assignment_preview(client, block_id)
    _close_block(client, block_id)

    response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{uuid4()}/restore"
    )

    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "Accepted assignment version not found for this block."


def test_planner_publish_returns_404_for_unknown_accepted_version(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-publish-missing-version",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="publish_missing_version_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="PUBLISH-404-0001",
            procedure_date="2030-03-15",
            surgical_specialty="General Surgery",
            procedure_name="Missing publish version case",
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
    _generate_assignment_preview(client, block_id)
    _close_block(client, block_id)

    response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{uuid4()}/publish",
        json={"confirmed_force_release_confirmation_keys": []},
    )

    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "Accepted assignment version not found for this block."


def test_planner_save_version_rejects_cross_block_base_accepted_version(app_client) -> None:
    app, client, _settings = app_client
    first_block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    second_block_start = datetime(2030, 3, 21, 0, 0, tzinfo=UTC)
    first_block_id = _create_block(
        client,
        block_id="block-save-cross-base-one",
        start=first_block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    second_block_id = _create_block(
        client,
        block_id="block-save-cross-base-two",
        start=second_block_start,
        end=datetime(2030, 3, 27, 23, 59, tzinfo=UTC),
    )

    _login(client, username="rater1", password="rater-password")
    first_case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="SAVE-CROSS-BASE-0001",
            procedure_date="2030-03-15",
            surgical_specialty="General Surgery",
            procedure_name="Cross block base version one",
        ),
    )
    assert first_case_response.status_code == 201, first_case_response.text
    first_case_id = first_case_response.json()["id"]
    _post_anes_a_initial_plan_complete_workflow_command(
        client,
        app,
        case_id=first_case_id,
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        plan_text="Initial anesthetic plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=first_case_id,
        form_json=_chat_ehr_payload(),
    )

    second_case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="SAVE-CROSS-BASE-0002",
            procedure_date="2030-03-22",
            surgical_specialty="General Surgery",
            procedure_name="Cross block base version two",
        ),
    )
    assert second_case_response.status_code == 201, second_case_response.text
    second_case_id = second_case_response.json()["id"]
    _post_anes_a_initial_plan_complete_workflow_command(
        client,
        app,
        case_id=second_case_id,
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        plan_text="Initial anesthetic plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=second_case_id,
        form_json=_chat_ehr_payload(),
    )

    _login(client, username="admin", password="admin-password")
    _anchor_clock_within_block(
        client,
        start=first_block_start,
        reason="save_cross_block_base_one_anchor",
    )
    first_preview = _assignment_plan_payload(_generate_assignment_preview(client, first_block_id))
    first_saved_version = _save_assignment_preview_version(
        client,
        first_block_id,
        first_preview,
    ).json()["assignment_plan"]["selected_accepted_version"]["id"]

    _anchor_clock_within_block(
        client,
        start=second_block_start,
        reason="save_cross_block_base_two_anchor",
    )
    second_preview = _assignment_plan_payload(_generate_assignment_preview(client, second_block_id))
    response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{second_block_id}/versions",
        json={
            "base_accepted_version_id": first_saved_version,
            "planned_assignments_json": second_preview["working_draft"]["planned_assignments_json"],
        },
    )

    assert response.status_code == 422, response.text


def test_publish_selected_version_uses_stable_role_lock_keys(app_client, monkeypatch) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-stable-lock-keys",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_stable_lock_keys")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "LOCK-KEYS-0001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Stable lock publish",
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
    preview_payload = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    _close_block(client, block_id)

    observed_keys: list[int] = []

    @contextmanager
    def recording_advisory_lock(session, lock_key):
        _ = session
        observed_keys.append(lock_key)
        yield

    monkeypatch.setattr(block_planner, "advisory_lock", recording_advisory_lock)
    monkeypatch.setattr(planner_publish_executor, "advisory_lock", recording_advisory_lock)

    publish_response = _publish_assignment_preview(
        client,
        block_id,
        preview_payload=preview_payload,
    )

    assert publish_response.status_code == 200, publish_response.text
    assert observed_keys == [
        block_planner_mutation_lock_key(block_id),
        block_planner_mutation_lock_key(block_id),
        *[
            stable_advisory_lock_key(ASSIGNMENT_ROLE_LOCK_NAMESPACE, block_id, role.value)
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        ],
    ]


def test_publish_selected_version_requires_force_release_confirmation(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-force-release",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_force_release_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "FORCE-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Force release preview case",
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
    _generate_assignment_preview(client, block_id)
    _close_block(client, block_id)
    _publish_assignment_preview(client, block_id)

    with app.state.session_factory() as session:
        b_task = _anes_task(session, case_id, StudyRole.B)
        assert b_task.assignee_user_id is not None
        current_assignee = session.get(User, b_task.assignee_user_id)
        assert current_assignee is not None
        b_task_id = _task_public_id_for(session, b_task)

    _login(
        client,
        username=current_assignee.username,
        password=_reviewer_password(current_assignee.username),
    )
    eligibility_response = _attest_reviewer_eligible(client, app, b_task_id)
    assert eligibility_response.status_code == 200, eligibility_response.text
    start_response = client.post(
        f"/api/tasks/{b_task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            b_task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 5,
                "system_active_seconds": 5,
                "metadata": {"source": "force-release-test"},
            },
        ),
    )
    assert start_response.status_code == 200, start_response.text

    _login(client, username="admin", password="admin-password")
    preview = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    b_row = next(row for row in preview["task_rows"] if row["task_key"] == "anes_b_evaluation")
    alternate_candidate_ids = [
        candidate["user_id"]
        for candidate in b_row["candidate_users"]
        if candidate["user_id"] != b_row["current_assignee_user_id"]
    ]
    assert alternate_candidate_ids
    recomputed = _assignment_plan_with_planned_user(
        preview,
        case_uuid=b_row["case_uuid"],
        task_key="anes_b_evaluation",
        user_id=alternate_candidate_ids[0],
    )
    accept_response = _save_assignment_preview_version(client, block_id, recomputed)
    assert accept_response.status_code == 200, accept_response.text
    accepted = _assignment_plan_payload(accept_response)
    accepted_version_id = accepted["selected_accepted_version"]["id"]
    assert accepted["publish_preview"]["force_release_required_count"] == 1
    impact_row = next(
        row
        for row in accepted["publish_preview"]["impact_rows"]
        if row["task_id"] == b_row["task_id"]
    )
    confirmation_key = impact_row["force_release_confirmation_key"]
    assert (
        confirmation_key in accepted["publish_preview"]["force_release_required_confirmation_keys"]
    )
    assert b_row["task_id"] in impact_row["force_release_required_task_ids"]
    assert "force_release_task_ids" not in impact_row
    assert accepted["publish_preview"]["blocker_count"] == 0
    issue = next(
        issue
        for issue in accepted["publish_preview"]["issues"]
        if issue["code"] == "force_release_confirmation_required"
    )
    assert issue["severity"] == "warning"
    assert issue["row_scoped"] is True
    assert issue["affected_task_ids"] == [b_row["task_id"]]
    assert issue["affected_roles"] == ["B"]
    assert issue["affected_rows"][0]["task_id"] == b_row["task_id"]

    publish_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{accepted_version_id}/publish",
        json={
            "confirmed_force_release_confirmation_keys": [],
        },
    )
    assert publish_response.status_code == 200, publish_response.text
    assert publish_response.json()["publish"]["published_count"] == 0
    assert publish_response.json()["publish"]["queued_count"] == 1
    assert publish_response.json()["publish"]["force_released_task_ids"] == []

    stale_key_publish_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{accepted_version_id}/publish",
        json={
            "confirmed_force_release_confirmation_keys": ["task_ownership_v1:stale"],
        },
    )
    assert stale_key_publish_response.status_code == 200, stale_key_publish_response.text
    assert stale_key_publish_response.json()["publish"]["published_count"] == 0
    assert stale_key_publish_response.json()["publish"]["queued_count"] == 1
    assert stale_key_publish_response.json()["publish"]["force_released_task_ids"] == []

    deprecated_task_id_publish_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{accepted_version_id}/publish",
        json={
            "confirmed_force_release_confirmation_keys": [],
            "confirmed_force_release_task_ids": [b_row["task_id"]],
        },
    )
    assert deprecated_task_id_publish_response.status_code == 422
    assert deprecated_task_id_publish_response.json()["detail"][0]["loc"] == [
        "body",
        "confirmed_force_release_task_ids",
    ]

    confirmed_publish_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{accepted_version_id}/publish",
        json={
            "confirmed_force_release_confirmation_keys": [confirmation_key],
        },
    )
    assert confirmed_publish_response.status_code == 200, confirmed_publish_response.text
    assert confirmed_publish_response.json()["publish"]["published_count"] == 1
    assert confirmed_publish_response.json()["publish"]["queued_count"] == 0
    assert confirmed_publish_response.json()["publish"]["force_released_task_ids"] == [
        b_row["task_id"]
    ]

    with app.state.session_factory() as session:
        refreshed_b_task = _anes_task(session, case_id, StudyRole.B)

    assert refreshed_b_task.assignee_user_id is not None
    assert refreshed_b_task.assignee_user_id != current_assignee.id


def test_publish_preview_marks_reassign_rows_as_publishable(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-reassign-policy",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_reassign_policy_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "REASSIGN-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Reassign policy case",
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
    _generate_assignment_preview(client, block_id)
    _close_block(client, block_id)
    _publish_assignment_preview(client, block_id)

    preview = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    b_row = next(row for row in preview["task_rows"] if row["task_key"] == "anes_b_evaluation")
    alternate_candidate_id = next(
        candidate["user_id"]
        for candidate in b_row["candidate_users"]
        if candidate["user_id"] != b_row["current_assignee_user_id"]
    )
    recomputed = _assignment_plan_with_planned_user(
        preview,
        case_uuid=b_row["case_uuid"],
        task_key="anes_b_evaluation",
        user_id=alternate_candidate_id,
    )
    accept_response = _save_assignment_preview_version(client, block_id, recomputed)
    assert accept_response.status_code == 200, accept_response.text
    accepted = _assignment_plan_payload(accept_response)

    impact_row = next(
        row
        for row in accepted["publish_preview"]["impact_rows"]
        if row["task_key"] == "anes_b_evaluation"
    )
    assert impact_row["change_type"] == "reassign"
    assert impact_row["apply_policy"] == "publish"
    assert impact_row["policy_reason_code"] == "planned_reassign"
    assert impact_row["requires_confirmation"] is False
    assert impact_row["will_queue"] is False
    assert impact_row["will_publish"] is True
    assert accepted["publish_preview"]["publishable_count"] == 1
    assert accepted["publish_preview"]["queued_without_confirmation_count"] == 0
    assert accepted["publish_preview"]["hard_blocked_count"] == 0
    assert accepted["publish_preview"]["publish_gate_status"] == "ready"
    assert accepted["publish_preview"]["has_global_blockers"] is False
    assert accepted["publish_preview"]["global_blocker_count"] == 0

    with app.state.session_factory() as session:
        refreshed_b_task = _anes_task(session, case_id, StudyRole.B)

    assert refreshed_b_task.assignee_user_id is not None


def test_publish_preview_marks_release_rows_as_publishable(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-release-policy",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_release_policy_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "RELEASE-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Release policy case",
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
    _generate_assignment_preview(client, block_id)
    _close_block(client, block_id)
    _publish_assignment_preview(client, block_id)

    preview = _assignment_plan_payload(_get_assignment_preview_snapshot(client, block_id))
    b_row = next(row for row in preview["task_rows"] if row["task_key"] == "anes_b_evaluation")
    candidate_user_ids = [candidate["user_id"] for candidate in b_row["candidate_users"]]
    assert candidate_user_ids
    recomputed = _assignment_plan_with_planned_user(
        preview,
        case_uuid=b_row["case_uuid"],
        task_key="anes_b_evaluation",
        user_id=None,
    )
    accept_response = _save_assignment_preview_version(client, block_id, recomputed)
    assert accept_response.status_code == 200, accept_response.text
    accepted = _assignment_plan_payload(accept_response)
    accepted_version_id = accepted["selected_accepted_version"]["id"]

    impact_row = next(
        row
        for row in accepted["publish_preview"]["impact_rows"]
        if row["task_key"] == "anes_b_evaluation"
    )
    assert impact_row["change_type"] == "release"
    assert impact_row["apply_policy"] == "publish"
    assert impact_row["policy_reason_code"] == "planned_release"
    assert impact_row["requires_confirmation"] is False
    assert impact_row["will_queue"] is True
    assert impact_row["will_publish"] is True
    assert accepted["publish_preview"]["publishable_count"] == 1
    assert accepted["publish_preview"]["queued_without_confirmation_count"] == 0
    assert accepted["publish_preview"]["hard_blocked_count"] == 0
    assert accepted["publish_preview"]["publish_gate_status"] == "ready"
    assert accepted["publish_preview"]["has_global_blockers"] is False

    publish_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{accepted_version_id}/publish",
        json={
            "confirmed_force_release_confirmation_keys": [],
        },
    )
    assert publish_response.status_code == 200, publish_response.text
    assert publish_response.json()["publish"]["queued_count"] == 1

    with app.state.session_factory() as session:
        refreshed_b_task = _anes_task(session, case_id, StudyRole.B)

    assert refreshed_b_task.assignee_user_id is None
    assert refreshed_b_task.current_assignment_decision_id is None
    assert refreshed_b_task.current_work_artifact_id is None


def test_publish_preview_flags_started_needs_reassignment_rows_for_confirmation(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-needs-reassignment-force-release",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="block_needs_reassignment_force_release_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "FORCE-REASSIGN-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Needs reassignment force release case",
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
    _generate_assignment_preview(client, block_id)
    _close_block(client, block_id)
    _publish_assignment_preview(client, block_id)

    with app.state.session_factory() as session:
        b_task = _anes_task(session, case_id, StudyRole.B)
        assignment = session.get(AssignmentDecision, b_task.current_assignment_decision_id)
        assert assignment is not None
        assert b_task.current_work_artifact_id is not None
        artifact = session.get(TaskWorkArtifact, b_task.current_work_artifact_id)
        assert artifact is not None
        artifact.opened_at = datetime(2030, 3, 15, 13, 0, tzinfo=UTC)
        artifact.draft_version = 1
        session.add(artifact)
        _release_secondary_task_for_reassignment_test_setup(
            session,
            task=b_task,
            assignment=assignment,
            reason="test_started_needs_reassignment",
            sync_case=False,
        )
        session.add(b_task)
        session.commit()
        assert b_task.current_work_artifact_id is None
        assert artifact.status == TaskWorkArtifactStatus.RELEASED
        b_task_id = _task_public_id_for(session, b_task)

    preview = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    b_row = next(row for row in preview["task_rows"] if row["task_key"] == "anes_b_evaluation")
    assert b_row["current_assignee_user_id"] is None
    assert b_row["planned_assignee_user_id"] is not None

    accept_response = _save_assignment_preview_version(client, block_id, preview)
    assert accept_response.status_code == 200, accept_response.text
    accepted = _assignment_plan_payload(accept_response)
    accepted_version_id = accepted["selected_accepted_version"]["id"]

    impact_row = next(
        row
        for row in accepted["publish_preview"]["impact_rows"]
        if row["task_key"] == "anes_b_evaluation"
    )
    assert impact_row["change_type"] == "assign"
    assert impact_row["force_release_required"] is True
    assert impact_row["apply_policy"] == "publish_with_confirmation"
    assert impact_row["policy_reason_code"] == "started_work_confirmation_required"
    assert impact_row["requires_confirmation"] is True
    assert impact_row["will_queue"] is True
    assert impact_row["will_publish"] is False
    assert accepted["publish_preview"]["force_release_required_count"] == 1
    assert accepted["publish_preview"]["confirmation_required_count"] == 1
    confirmation_key = impact_row["force_release_confirmation_key"]
    assert confirmation_key is not None
    assert confirmation_key.startswith("task_preserved_artifact_v1:")
    assert (
        confirmation_key in accepted["publish_preview"]["force_release_required_confirmation_keys"]
    )
    assert b_task_id in impact_row["force_release_required_task_ids"]
    assert "force_release_task_ids" not in impact_row
    force_release_issue = next(
        issue
        for issue in accepted["publish_preview"]["issues"]
        if issue["code"] == "force_release_confirmation_required"
    )
    assert force_release_issue["severity"] == "warning"
    assert force_release_issue["row_scoped"] is True
    assert force_release_issue["affected_case_ids"] == [case_id]
    assert accepted["publish_preview"]["blocker_count"] == 0
    assert accepted["publish_preview"]["publish_gate_status"] == "requires_confirmation"
    assert accepted["publish_preview"]["has_global_blockers"] is False

    publish_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{accepted_version_id}/publish",
        json={
            "confirmed_force_release_confirmation_keys": [],
        },
    )
    assert publish_response.status_code == 200, publish_response.text
    assert publish_response.json()["publish"]["published_count"] == 0
    assert publish_response.json()["publish"]["queued_count"] == 1
    assert publish_response.json()["publish"]["force_released_task_ids"] == []

    deprecated_task_id_publish_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{accepted_version_id}/publish",
        json={
            "confirmed_force_release_confirmation_keys": [],
            "confirmed_force_release_task_ids": [b_task_id],
        },
    )
    assert deprecated_task_id_publish_response.status_code == 422
    assert deprecated_task_id_publish_response.json()["detail"][0]["loc"] == [
        "body",
        "confirmed_force_release_task_ids",
    ]

    confirmed_publish_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{accepted_version_id}/publish",
        json={
            "confirmed_force_release_confirmation_keys": [confirmation_key],
        },
    )
    assert confirmed_publish_response.status_code == 200, confirmed_publish_response.text
    assert confirmed_publish_response.json()["publish"]["published_count"] == 1
    assert confirmed_publish_response.json()["publish"]["queued_count"] == 0
    assert confirmed_publish_response.json()["publish"]["force_released_task_ids"] == [b_task_id]


def test_publish_preview_emits_stale_accepted_version_issue(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-stale-version",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_stale_version_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "STALE-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Stale accepted version preview case",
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
    preview_payload = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    _close_block(client, block_id)
    accept_response = _save_assignment_preview_version(client, block_id, preview_payload)
    assert accept_response.status_code == 200, accept_response.text
    accepted_version_id = _assignment_plan_payload(accept_response)["selected_accepted_version"][
        "id"
    ]

    with app.state.session_factory() as session:
        block = session.get(StudyBlock, block_id)
        assert block is not None
        block.updated_at = block.updated_at + timedelta(minutes=5)
        accepted_version = session.exec(
            select(BlockPlanningAcceptedVersion)
            .where(BlockPlanningAcceptedVersion.block_id == block_id)
            .order_by(sql_attr(BlockPlanningAcceptedVersion.version_number).desc())
        ).first()
        assert accepted_version is not None
        planner_inputs = dict(accepted_version.planner_inputs_json)
        planner_fingerprint = dict(planner_inputs.get("planner_fingerprint") or {})
        planner_payload = dict(planner_fingerprint.get("payload") or {})
        planner_payload["planner_countable_assignment_count"] = (
            int(planner_payload.get("planner_countable_assignment_count") or 0) + 1
        )
        planner_fingerprint["payload"] = planner_payload
        planner_fingerprint["hash"] = f"{planner_fingerprint.get('hash')}-stale"
        planner_inputs["planner_fingerprint"] = planner_fingerprint
        accepted_version.planner_inputs_json = planner_inputs
        session.add(block)
        session.add(accepted_version)
        session.commit()

    stale_preview_response = _get_assignment_preview_snapshot(
        client,
        block_id,
        accepted_version_id=UUID(accepted_version_id),
    )
    assert stale_preview_response.status_code == 200, stale_preview_response.text
    stale_preview = _assignment_plan_payload(stale_preview_response)
    assert stale_preview["publish_preview"]["blocker_count"] == 1
    issue = next(
        issue
        for issue in stale_preview["publish_preview"]["issues"]
        if issue["code"] == "stale_accepted_version"
    )
    assert issue["severity"] == "blocker"
    assert issue["row_scoped"] is False
    assert issue["affected_case_ids"] == []
    assert issue["affected_task_ids"] == []
    assert issue["affected_rows"] == []
    assert "current planner inputs" in issue["detail"]
    assert stale_preview["publish_preview"]["blockers"] == [issue["detail"]]
    assert stale_preview["publish_preview"]["publish_gate_status"] == "blocked"
    assert stale_preview["publish_preview"]["has_global_blockers"] is True
