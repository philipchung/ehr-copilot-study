# ruff: noqa: F403,F405,I001

from uuid import UUID, uuid4


from .api_helpers import *
from study_app.models import (
    AssignmentDecision,
    AssignmentQueueItem,
    AssignmentOwnershipEndReason,
    Case,
    TaskAssignmentRestriction,
    TaskRestrictionReasonCode,
    TaskRestrictionSource,
    TaskRestrictionStatus,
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


def test_task_restriction_routes_recompute_planner_and_resolve(app_client) -> None:
    app, client, _settings = app_client
    block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-task-restriction-routes",
        patient_mrn="TASK-RESTRICT-001",
        procedure_name="Restriction recompute coverage",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        case_uuid = _case_uuid(session, case_id)
        restricted_user_id = task.assignee_user_id
        assert restricted_user_id is not None

    _login(client, username="admin", password="admin-password")
    working_draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert working_draft_response.status_code == 200, working_draft_response.text
    context_query = _working_draft_context_query(
        block_id,
        working_draft_response.json()["assignment_plan"]["working_draft"],
    )
    create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Coverage conflict for this evaluator on this task.",
            "reason_code": "coverage_decision",
        },
    )
    assert create_response.status_code == 409, create_response.text
    conflict_payload = create_response.json()["conflict_preview"]
    assert conflict_payload["task_id"] == task_id
    assert conflict_payload["restricted_user_id"] == str(restricted_user_id)

    create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Coverage conflict for this evaluator on this task.",
            "reason_code": "coverage_decision",
            "conflict_resolution": "block_only",
        },
    )
    assert create_response.status_code == 200, create_response.text
    restriction_payload = create_response.json()["restriction"]
    restriction_id = restriction_payload["id"]
    assert restriction_payload["restricted_user_id"] == str(restricted_user_id)
    assert restriction_payload["status"] == "active"

    list_response = client.get(
        f"/api/admin/task-workspace/restrictions?case_uuid={case_uuid}&task_key=anes_b_evaluation"
    )
    assert list_response.status_code == 200, list_response.text
    assert [item["id"] for item in list_response.json()["restrictions"]] == [restriction_id]

    preview_response = client.get(f"/api/admin/task-workspace/preview/blocks/{block_id}")
    assert preview_response.status_code == 200, preview_response.text
    b_row = next(
        row
        for row in preview_response.json()["task_rows"]
        if row["case_id"] == case_id and row["task_key"] == "anes_b_evaluation"
    )
    assert b_row["active_restriction_count"] == 1
    assert b_row["active_restrictions"][0]["id"] == restriction_id

    legacy_recompute_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft/recompute",
        json={"exclusions": {}},
    )
    assert legacy_recompute_response.status_code == 422, legacy_recompute_response.text

    no_body_recompute_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft/recompute"
    )
    assert no_body_recompute_response.status_code == 200, no_body_recompute_response.text
    empty_body_recompute_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft/recompute",
        json={},
    )
    assert empty_body_recompute_response.status_code == 200, empty_body_recompute_response.text

    refreshed_working_draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert refreshed_working_draft_response.status_code == 200, (
        refreshed_working_draft_response.text
    )
    working_b_row = next(
        row
        for row in refreshed_working_draft_response.json()["assignment_plan"]["task_rows"]
        if row["case_id"] == case_id and row["task_key"] == "anes_b_evaluation"
    )
    assert working_b_row["planned_assignee_user_id"] != str(restricted_user_id)
    working_draft = refreshed_working_draft_response.json()["assignment_plan"]["working_draft"]
    assert working_draft["exclusions_json"] == {
        str(case_uuid): {"anes_b_evaluation": [str(restricted_user_id)]}
    }
    assert "manual_exclusions" not in working_draft["planner_inputs_json"]
    assert working_draft["planner_inputs_json"]["restriction_exclusions"] == {
        str(case_uuid): {"anes_b_evaluation": [str(restricted_user_id)]}
    }

    restricted_assignment_plan = dict(working_draft["planned_assignments_json"])
    restricted_assignment_plan[str(case_uuid)] = {
        **restricted_assignment_plan[str(case_uuid)],
        "anes_b_evaluation": str(restricted_user_id),
    }
    save_restricted_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions",
        json={
            "base_accepted_version_id": working_draft["base_accepted_version_id"],
            "planned_assignments_json": restricted_assignment_plan,
        },
    )
    assert save_restricted_response.status_code == 422, save_restricted_response.text
    save_legacy_exclusions_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions",
        json={
            "base_accepted_version_id": working_draft["base_accepted_version_id"],
            "exclusions": working_draft["exclusions_json"],
            "planned_assignments_json": working_draft["planned_assignments_json"],
        },
    )
    assert save_legacy_exclusions_response.status_code == 422, save_legacy_exclusions_response.text

    with app.state.session_factory() as session:
        c_task = Task(case_id=case_uuid, role=StudyRole.C)
        session.add(c_task)
        session.flush()
        c_task_id = _task_public_id_for(session, c_task)
        session.commit()
    wrong_task_resolve_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{c_task_id}/restrictions/{restriction_id}/resolve"
        f"?{_working_draft_context_query(block_id, working_draft)}",
        json={"resolution_note": "Wrong task should not resolve this restriction."},
    )
    assert wrong_task_resolve_response.status_code == 409, wrong_task_resolve_response.text
    assert "does not belong" in wrong_task_resolve_response.json()["detail"]

    resolve_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions/{restriction_id}/resolve"
        f"?{_working_draft_context_query(block_id, working_draft)}",
        json={"resolution_note": "Restriction cleared after staffing changed."},
    )
    assert resolve_response.status_code == 200, resolve_response.text
    assert resolve_response.json()["restriction"]["status"] == "resolved"

    active_list_response = client.get(
        f"/api/admin/task-workspace/restrictions?case_uuid={case_uuid}&task_key=anes_b_evaluation"
    )
    assert active_list_response.status_code == 200, active_list_response.text
    assert active_list_response.json()["restrictions"] == []

    resolved_list_response = client.get(
        "/api/admin/task-workspace/restrictions"
        f"?case_uuid={case_uuid}&task_key=anes_b_evaluation&status=resolved"
    )
    assert resolved_list_response.status_code == 200, resolved_list_response.text
    assert resolved_list_response.json()["restrictions"][0]["id"] == restriction_id

    preview_after_resolve = client.get(f"/api/admin/task-workspace/preview/blocks/{block_id}")
    assert preview_after_resolve.status_code == 200, preview_after_resolve.text
    resolved_row = next(
        row
        for row in preview_after_resolve.json()["task_rows"]
        if row["case_id"] == case_id and row["task_key"] == "anes_b_evaluation"
    )
    assert resolved_row["active_restriction_count"] == 0

    reset_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft/reset",
        json={"accepted_version_id": None, "exclusions": {}},
    )
    assert reset_response.status_code == 422, reset_response.text

    with app.state.session_factory() as session:
        restrictions = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == case_uuid,
                TaskAssignmentRestriction.task_key == "anes_b_evaluation",
            )
        ).all()

    assert len(restrictions) == 1
    assert restrictions[0].status == TaskRestrictionStatus.RESOLVED


def test_task_restriction_conflict_preview_uses_lifecycle_assignee_when_task_pointer_stale(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_id, _case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-task-restriction-stale-task-assignee",
        patient_mrn="TASK-RESTRICT-STALE-ASSIGNEE",
        procedure_name="Restriction stale task assignee coverage",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        assert assignment is not None
        effective_assignee_id = assignment.assigned_user_id
        stale_user = session.exec(
            select(User).where(
                User.username != "admin",
                User.id != effective_assignee_id,
            )
        ).first()
        assert stale_user is not None
        task.assignee_user_id = stale_user.id
        session.add(task)
        session.commit()

    _login(client, username="admin", password="admin-password")
    draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert draft_response.status_code == 200, draft_response.text
    context_query = _working_draft_context_query(
        block_id,
        draft_response.json()["assignment_plan"]["working_draft"],
    )
    create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{context_query}",
        json={
            "restricted_user_id": str(effective_assignee_id),
            "reason_note": "Attempt block with stale task assignee pointer.",
            "reason_code": "coverage_decision",
        },
    )

    assert create_response.status_code == 409, create_response.text
    conflict_preview = create_response.json()["conflict_preview"]
    assert conflict_preview["restricted_user_id"] == str(effective_assignee_id)
    assert conflict_preview["current_assignee_user_id"] == str(effective_assignee_id)
    assert conflict_preview["release_target"] is None
    assert conflict_preview["choices"] == ["block_only", "cancel"]

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        restrictions = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == task.case_id,
                TaskAssignmentRestriction.task_key == "anes_b_evaluation",
            )
        ).all()

    assert restrictions == []


def test_task_restriction_conflict_release_and_block_refreshes_planner(app_client) -> None:
    app, client, _settings = app_client
    block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-task-restriction-release-and-block",
        patient_mrn="TASK-RESTRICT-REL-001",
        procedure_name="Restriction release and block coverage",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        restricted_user_id = task.assignee_user_id
        assignment_id = task.current_assignment_decision_id
        artifact_id = task.current_work_artifact_id
        task_uuid = task.id
        assert restricted_user_id is not None
        assert assignment_id is not None
        assert artifact_id is not None
        assignment = session.get(AssignmentDecision, assignment_id)
        artifact = session.get(TaskWorkArtifact, artifact_id)
        assert assignment is not None
        assert artifact is not None
        assert assignment.ownership_ended_at is None
        assert assignment.ownership_end_reason is None

    _login(client, username="admin", password="admin-password")
    draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert draft_response.status_code == 200, draft_response.text
    context_query = _working_draft_context_query(
        block_id,
        draft_response.json()["assignment_plan"]["working_draft"],
    )
    conflict_preview = _task_restriction_conflict_preview(
        client,
        task_id=task_id,
        context_query=context_query,
        restricted_user_id=restricted_user_id,
        reason_note="Block after live release for this evaluator.",
    )
    release_target = conflict_preview["release_target"]
    assert release_target is not None
    assert set(release_target) == {
        "task_id",
        "task_uuid",
        "role",
        "assignment_decision_id",
        "task_work_artifact_id",
        "assignee_user_id",
        "authority_key",
    }
    assert release_target["task_id"] == task_id
    assert release_target["task_uuid"] == str(task_uuid)
    assert release_target["role"] == "B"
    assert release_target["assignment_decision_id"] == str(assignment_id)
    assert release_target["task_work_artifact_id"] == str(artifact_id)
    assert release_target["assignee_user_id"] == str(restricted_user_id)
    assert release_target["authority_key"].startswith("secondary-release:v1:")
    assert conflict_preview["choices"] == ["block_only", "release_and_block", "cancel"]

    create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Block after live release for this evaluator.",
            "reason_code": "coverage_decision",
            "conflict_resolution": "release_and_block",
            "release_target": release_target,
        },
    )
    assert create_response.status_code == 200, create_response.text
    restriction_payload = create_response.json()["restriction"]
    assert restriction_payload["restricted_user_id"] == str(restricted_user_id)
    assert restriction_payload["reason_code"] == "coverage_decision"

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        assignment = session.get(AssignmentDecision, assignment_id)
        artifact = session.get(TaskWorkArtifact, artifact_id)
        assert task.assignee_user_id is None
        assert assignment is not None
        assert artifact is not None
        assert assignment.ownership_ended_at is not None
        assert assignment.ownership_end_reason == AssignmentOwnershipEndReason.RELEASED
        assert artifact.id == artifact_id
        assert artifact.status == TaskWorkArtifactStatus.RELEASED
        restriction = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == task.case_id,
                TaskAssignmentRestriction.task_key == "anes_b_evaluation",
                TaskAssignmentRestriction.restricted_user_id == restricted_user_id,
            )
        ).one()
        assert restriction.reason_code == TaskRestrictionReasonCode.COVERAGE_DECISION

    working_draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert working_draft_response.status_code == 200, working_draft_response.text
    working_b_row = next(
        row
        for row in working_draft_response.json()["assignment_plan"]["task_rows"]
        if row["case_id"] == case_id and row["task_key"] == "anes_b_evaluation"
    )
    assert working_b_row["active_restriction_count"] == 1
    assert working_b_row["planned_assignee_user_id"] != str(restricted_user_id)


def test_task_restriction_release_and_block_fails_closed_for_ineligible_task(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_id, _case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-task-restriction-release-and-block-fail-closed",
        patient_mrn="TASK-RESTRICT-REL-CLOSED",
        procedure_name="Restriction release and block fail closed coverage",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        restricted_user_id = task.assignee_user_id
        assignment_id = task.current_assignment_decision_id
        artifact_id = task.current_work_artifact_id
        assert restricted_user_id is not None
        assert assignment_id is not None
        assert artifact_id is not None

    _login(client, username="admin", password="admin-password")
    draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert draft_response.status_code == 200, draft_response.text
    context_query = _working_draft_context_query(
        block_id,
        draft_response.json()["assignment_plan"]["working_draft"],
    )
    conflict_preview = _task_restriction_conflict_preview(
        client,
        task_id=task_id,
        context_query=context_query,
        restricted_user_id=restricted_user_id,
        reason_note="Preview before the task becomes locked.",
    )
    release_target = conflict_preview["release_target"]
    assert release_target is not None
    assert "release_and_block" in conflict_preview["choices"]

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = _task_work_artifact_record(session, task)
        task.status = TaskStatus.TASK_LOCKED
        artifact.status = TaskWorkArtifactStatus.LOCKED
        artifact.locked_at = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
        session.add(task)
        session.add(artifact)
        session.commit()

    create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Attempt release-and-block after the task became locked.",
            "reason_code": "coverage_decision",
            "conflict_resolution": "release_and_block",
            "release_target": release_target,
        },
    )
    assert create_response.status_code == 409, create_response.text
    assert "release-and-block" in create_response.json()["detail"].lower()

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        assignment = session.get(AssignmentDecision, assignment_id)
        restrictions = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == task.case_id,
                TaskAssignmentRestriction.task_key == "anes_b_evaluation",
            )
        ).all()
        queue_items = session.exec(
            select(AssignmentQueueItem).where(AssignmentQueueItem.task_id == task.id)
        ).all()

    assert task.status == TaskStatus.TASK_LOCKED
    assert task.assignee_user_id == restricted_user_id
    assert task.current_assignment_decision_id == assignment_id
    assert assignment is not None
    assert assignment.released_at is None
    assert restrictions == []
    assert queue_items == []


def test_task_restriction_release_and_block_fails_closed_for_restriction_effect_drift(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_id, _case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-task-restriction-release-and-block-effect-drift",
        patient_mrn="TASK-RESTRICT-REL-EFFECT-DRIFT",
        procedure_name="Restriction release and block effect drift coverage",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        restricted_user_id = task.assignee_user_id
        assignment_id = task.current_assignment_decision_id
        assert restricted_user_id is not None
        assert assignment_id is not None

    _login(client, username="admin", password="admin-password")
    draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert draft_response.status_code == 200, draft_response.text
    context_query = _working_draft_context_query(
        block_id,
        draft_response.json()["assignment_plan"]["working_draft"],
    )
    conflict_preview = _task_restriction_conflict_preview(
        client,
        task_id=task_id,
        context_query=context_query,
        restricted_user_id=restricted_user_id,
        reason_note="Preview before restriction effects change.",
    )
    release_target = conflict_preview["release_target"]
    assert release_target is not None

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        case = session.get(Case, task.case_id)
        assert case is not None
        session.add(
            TaskAssignmentRestriction(
                case_id=task.case_id,
                block_id=case.block_id,
                role=StudyRole.B,
                task_key="anes_b_evaluation",
                restricted_user_id=restricted_user_id,
                status=TaskRestrictionStatus.ACTIVE,
                source=TaskRestrictionSource.MANUAL_ADMIN,
                reason_code=TaskRestrictionReasonCode.ADMIN_OVERRIDE,
                reason_note="Created after release-and-block preview.",
            )
        )
        session.commit()

    draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert draft_response.status_code == 200, draft_response.text
    context_query = _working_draft_context_query(
        block_id,
        draft_response.json()["assignment_plan"]["working_draft"],
    )
    create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Attempt release-and-block after restriction effects changed.",
            "reason_code": "coverage_decision",
            "conflict_resolution": "release_and_block",
            "release_target": release_target,
        },
    )
    assert create_response.status_code == 409, create_response.text
    assert "authoritative" in create_response.json()["detail"].lower()

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        assignment = session.get(AssignmentDecision, assignment_id)
        restrictions = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == task.case_id,
                TaskAssignmentRestriction.task_key == "anes_b_evaluation",
            )
        ).all()

    assert task.assignee_user_id == restricted_user_id
    assert task.current_assignment_decision_id == assignment_id
    assert assignment is not None
    assert assignment.released_at is None
    assert len(restrictions) == 1


def test_task_restriction_release_and_block_fails_closed_when_conflict_disappears(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_id, _case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-task-restriction-release-and-block-stale",
        patient_mrn="TASK-RESTRICT-REL-STALE",
        procedure_name="Restriction release and block stale conflict coverage",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        restricted_user_id = task.assignee_user_id
        assignment_id = task.current_assignment_decision_id
        artifact_id = task.current_work_artifact_id
        assert restricted_user_id is not None
        assert assignment_id is not None
        assert artifact_id is not None

    _login(client, username="admin", password="admin-password")
    draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert draft_response.status_code == 200, draft_response.text
    context_query = _working_draft_context_query(
        block_id,
        draft_response.json()["assignment_plan"]["working_draft"],
    )
    conflict_preview = _task_restriction_conflict_preview(
        client,
        task_id=task_id,
        context_query=context_query,
        restricted_user_id=restricted_user_id,
        reason_note="Preview before the live conflict disappears.",
    )
    release_target = conflict_preview["release_target"]
    assert release_target is not None

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        assignment = session.get(AssignmentDecision, assignment_id)
        assert assignment is not None
        _release_secondary_task_for_reassignment_test_setup(
            session,
            task=task,
            assignment=assignment,
            reason="test_release_and_block_conflict_disappeared",
            sync_case=False,
        )
        session.add(task)
        session.commit()

    draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert draft_response.status_code == 200, draft_response.text
    context_query = _working_draft_context_query(
        block_id,
        draft_response.json()["assignment_plan"]["working_draft"],
    )
    create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Attempt release-and-block after the live conflict disappeared.",
            "reason_code": "coverage_decision",
            "conflict_resolution": "release_and_block",
            "release_target": release_target,
        },
    )
    assert create_response.status_code == 409, create_response.text
    assert "no longer active" in create_response.json()["detail"].lower()

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        restrictions = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == task.case_id,
                TaskAssignmentRestriction.task_key == "anes_b_evaluation",
            )
        ).all()

    assert task.assignee_user_id is None
    assert task.current_assignment_decision_id is None
    assert restrictions == []


def test_task_restriction_release_and_block_fails_closed_for_stale_owner(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_id, _case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-task-restriction-release-and-block-stale-owner",
        patient_mrn="TASK-RESTRICT-REL-STALE-OWNER",
        procedure_name="Restriction release and block stale owner coverage",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        restricted_user_id = task.assignee_user_id
        assert restricted_user_id is not None

    _login(client, username="admin", password="admin-password")
    draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert draft_response.status_code == 200, draft_response.text
    context_query = _working_draft_context_query(
        block_id,
        draft_response.json()["assignment_plan"]["working_draft"],
    )
    conflict_preview = _task_restriction_conflict_preview(
        client,
        task_id=task_id,
        context_query=context_query,
        restricted_user_id=restricted_user_id,
        reason_note="Preview before ownership changes.",
    )
    release_target = conflict_preview["release_target"]
    assert release_target is not None

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        replacement = _publish_replacement_owner_for_task(
            session,
            task=task,
            actor_user_id=admin.id,
        )
        replacement_id = replacement.id
        session.commit()

    draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert draft_response.status_code == 200, draft_response.text
    context_query = _working_draft_context_query(
        block_id,
        draft_response.json()["assignment_plan"]["working_draft"],
    )
    create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Attempt release-and-block after ownership changed.",
            "reason_code": "coverage_decision",
            "conflict_resolution": "release_and_block",
            "release_target": release_target,
        },
    )
    assert create_response.status_code == 409, create_response.text
    assert "no longer active" in create_response.json()["detail"].lower()

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        restrictions = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == task.case_id,
                TaskAssignmentRestriction.task_key == "anes_b_evaluation",
            )
        ).all()

    assert task.assignee_user_id == replacement_id
    assert restrictions == []


def test_task_restriction_release_and_block_rejects_mismatched_restricted_user(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_id, _case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-task-restriction-release-and-block-mismatch",
        patient_mrn="TASK-RESTRICT-REL-MISMATCH",
        procedure_name="Restriction release and block mismatch coverage",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        restricted_user_id = task.assignee_user_id
        assert restricted_user_id is not None
        other_user = session.exec(
            select(User).where(
                User.username != "admin",
                User.id != restricted_user_id,
            )
        ).first()
        assert other_user is not None
        other_user_id = other_user.id

    _login(client, username="admin", password="admin-password")
    draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert draft_response.status_code == 200, draft_response.text
    context_query = _working_draft_context_query(
        block_id,
        draft_response.json()["assignment_plan"]["working_draft"],
    )
    conflict_preview = _task_restriction_conflict_preview(
        client,
        task_id=task_id,
        context_query=context_query,
        restricted_user_id=restricted_user_id,
        reason_note="Preview before submitting a mismatched restricted user.",
    )
    release_target = conflict_preview["release_target"]
    assert release_target is not None
    create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{context_query}",
        json={
            "restricted_user_id": str(other_user_id),
            "reason_note": "Attempt release-and-block for a different evaluator.",
            "reason_code": "coverage_decision",
            "conflict_resolution": "release_and_block",
            "release_target": release_target,
        },
    )
    assert create_response.status_code == 409, create_response.text
    assert "restricted user must match" in create_response.json()["detail"].lower()

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        restrictions = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == task.case_id,
                TaskAssignmentRestriction.task_key == "anes_b_evaluation",
            )
        ).all()

    assert task.assignee_user_id == UUID(release_target["assignee_user_id"])
    assert restrictions == []


def test_task_restriction_terminal_conflict_preview_allows_block_only(app_client) -> None:
    app, client, _settings = app_client
    block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-task-restriction-closed-history",
        patient_mrn="TASK-RESTRICT-CLOSED-001",
        procedure_name="Restriction closed task history coverage",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        restricted_user_id = task.assignee_user_id
        assert restricted_user_id is not None
        artifact = _task_work_artifact_record(session, task)
        task.status = TaskStatus.TASK_LOCKED
        task.current_assignment_decision_id = None
        artifact.status = TaskWorkArtifactStatus.LOCKED
        artifact.locked_at = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
        session.add(task)
        session.add(artifact)
        session.commit()

    _login(client, username="admin", password="admin-password")
    draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert draft_response.status_code == 200, draft_response.text
    context_query = _working_draft_context_query(
        block_id,
        draft_response.json()["assignment_plan"]["working_draft"],
    )
    conflict_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Closed-task historical restriction.",
            "reason_code": "coverage_decision",
        },
    )
    assert conflict_response.status_code == 409, conflict_response.text
    conflict_preview = conflict_response.json()["conflict_preview"]
    assert conflict_preview["task_id"] == task_id
    assert conflict_preview["restricted_user_id"] == str(restricted_user_id)
    assert conflict_preview["release_target"] is None
    assert "block_only" in conflict_preview["choices"]
    assert "release_and_block" not in conflict_preview["choices"]

    create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Closed-task historical restriction.",
            "reason_code": "coverage_decision",
            "conflict_resolution": "block_only",
        },
    )
    assert create_response.status_code == 200, create_response.text
