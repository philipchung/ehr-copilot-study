from __future__ import annotations

from uuid import uuid4

from sqlmodel import select
from study_app.models import (
    AssignmentDecision,
    BlockStatus,
    CaseStatus,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    StudyRole,
    Task,
    TaskDraft,
    TaskStatus,
    TaskWorkArtifact,
    User,
)
from study_app.services.public_ids import resolve_case_by_public_id
from study_app.services.task_ownership import ensure_task_work_artifact
from study_app.sqltypes import sql_attr

from .api_helpers import (
    _post_task_workflow_command as _post_api_task_workflow_command,
)
from .api_helpers import (
    _task_record,
    _utility_questionnaire_payload,
    _with_task_edit_lease,
)
from .study_sim_helpers import (
    PRIMARY_REVIEWERS_BY_ROLE,
    REPLACEMENT_REVIEWERS_BY_ROLE,
    _task_draft_version_for_case_role,
    _task_public_id_for_case_role,
    active_phase_1_block,
    add_case_participant_as_admin,
    advance_study_clock_as_admin,
    advance_task_assignment_concern_to_escalation,
    advance_task_to_due_state,
    advance_to_block_close,
    anchor_clock_within_block,
    assert_case_has_no_open_assignment_concerns,
    assert_no_remaining_admin_action_tasks,
    assigned_secondary_reviewers_for_case,
    complete_anes_a_case,
    complete_secondary_task,
    create_and_complete_anes_a_case,
    create_case_as_anes_a,
    get_task_workspace_preview,
    live_workspace_items,
    login_study_sim_user,
    publish_assignments_for_case,
    publish_task_workspace_preview,
    release_task_as_admin,
    resolve_assignment_concern_as_admin,
    study_blocks_by_label,
)


def _post_task_workflow_command(
    app,
    client,
    *,
    task_id: str,
    command_type: str,
    payload: dict,
):
    return _post_api_task_workflow_command(
        client,
        app,
        task_id,
        command_type=command_type,
        command_id=f"study-sim-{command_type.lower()}-{uuid4()}",
        expected_draft_version=payload.get("draft_version"),
        form_json=payload.get("form_json", {}),
        plan_text=payload.get("plan_text", ""),
        questionnaire_json=payload.get("questionnaire_json", {}),
        decision=payload.get("decision"),
        reason=payload.get("reason"),
        self_reported_inactive_seconds=payload.get(
            "self_reported_inactive_seconds",
            0,
        ),
        timer_snapshot=payload.get("timer_snapshot"),
    )


def _reviewer_eligibility_command_type(role: StudyRole) -> str:
    return f"ANES_{role.value}_REVIEWER_ELIGIBILITY_DECISION"


def test_study_sim_anes_a_rollover_branch(study_sim_app_client) -> None:
    app, client, _settings = study_sim_app_client
    block_1 = active_phase_1_block(app)
    anchor_clock_within_block(client, app, block_id=block_1.id, reason="study_sim_rollover_anchor")

    case_id = create_case_as_anes_a(
        client,
        app,
        mrn="SIM-A-ROLLOVER-001",
        procedure_name="Study sim Anes-A rollover",
    )
    advance_to_block_close(
        client,
        app,
        block_id=block_1.id,
        reason="study_sim_rollover_close_block_1",
    )

    block_2 = active_phase_1_block(app)
    with app.state.session_factory() as session:
        case = resolve_case_by_public_id(session, case_id)
        assert case is not None
        assert case.block_id == block_2.id

    complete_anes_a_case(client, app, case_id=case_id)
    advance_to_block_close(
        client,
        app,
        block_id=block_2.id,
        reason="study_sim_rollover_close_block_2",
    )
    publish_assignments_for_case(
        client,
        app,
        block_id=block_2.id,
        case_id=case_id,
        reviewers_by_role=PRIMARY_REVIEWERS_BY_ROLE,
    )
    for role in (StudyRole.B, StudyRole.C, StudyRole.D):
        complete_secondary_task(
            client,
            app,
            case_id=case_id,
            role=role,
            reviewer_username=PRIMARY_REVIEWERS_BY_ROLE[role],
        )
    advance_study_clock_as_admin(client, minutes=1, reason="study_sim_rollover_finalize")

    blocks = study_blocks_by_label(app)
    assert blocks["Block 1"].phase == BlockStatus.COMPLETE
    assert blocks["Block 2"].phase == BlockStatus.COMPLETE


def test_study_sim_non_subset_case_dispatches_only_anes_b(study_sim_app_client) -> None:
    app, client, _settings = study_sim_app_client
    block = active_phase_1_block(app)
    anchor_clock_within_block(client, app, block_id=block.id, reason="study_sim_a_only_anchor")
    login_study_sim_user(client, "admin")
    settings_response = client.get("/api/admin/operations/runtime-settings")
    assert settings_response.status_code == 200, settings_response.text
    runtime_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "component_1_goal_cases": 1,
            "component_4_goal_cases": 1,
            "expected_updated_at": settings_response.json()["settings"]["updated_at"],
            "reason": "study_sim_a_only_seed_subset_runtime",
        },
    )
    assert runtime_response.status_code == 200, runtime_response.text

    subset_case = create_and_complete_anes_a_case(
        client,
        app,
        block_id=block.id,
        mrn="SIM-A-ONLY-SUBSET-001",
        procedure_name="Appendectomy",
        surgical_specialty="General Surgery",
    )
    login_study_sim_user(client, "admin")
    settings_response = client.get("/api/admin/operations/runtime-settings")
    assert settings_response.status_code == 200, settings_response.text
    runtime_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "component_1_goal_cases": 12,
            "component_4_goal_cases": 1,
            "expected_updated_at": settings_response.json()["settings"]["updated_at"],
            "reason": "study_sim_a_only_runtime",
        },
    )
    assert runtime_response.status_code == 200, runtime_response.text
    resume_response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": True,
            "reason": "study_sim_a_only_resume_after_goal_increase",
        },
    )
    assert resume_response.status_code == 200, resume_response.text
    assert resume_response.json()["anes_a_intake"]["is_open"] is True

    case_id = create_case_as_anes_a(
        client,
        app,
        mrn="SIM-A-ONLY-001",
        procedure_name="Arthroplasty",
        surgical_specialty="Orthopedic Surgery & Podiatry",
    )
    anes_a_workflow_task_id = complete_anes_a_case(client, app, case_id=case_id)

    with app.state.session_factory() as session:
        subset_seed_case = resolve_case_by_public_id(session, subset_case.case_id)
        assert subset_seed_case is not None
        case = resolve_case_by_public_id(session, case_id)
        assert case is not None
        anes_a_workflow_task = _task_record(session, anes_a_workflow_task_id)
        secondary_tasks = [
            task
            for task in session.exec(select(Task).where(Task.case_id == case.id)).all()
            if task.role in {StudyRole.B, StudyRole.C, StudyRole.D}
        ]

    assert subset_seed_case.subset_selected is True
    assert case.status == CaseStatus.CASE_PHASE_1_READY
    assert case.subset_selected is False
    assert anes_a_workflow_task.status == TaskStatus.TASK_LOCKED
    assert secondary_tasks == []

    advance_to_block_close(client, app, block_id=block.id, reason="study_sim_a_only_close")
    preview = get_task_workspace_preview(client, block_id=block.id)
    case_rows = [
        row
        for row in preview["task_rows"]
        if row["case_id"] == case_id and row.get("role") in {"B", "C", "D"}
    ]
    assert len(case_rows) == 3
    preview_rows_by_role = {row["role"]: row for row in case_rows}
    assert preview_rows_by_role["B"]["status"] != "not_applicable"
    assert preview_rows_by_role["B"]["planned_assignee_user_id"] is not None
    assert preview_rows_by_role["C"]["status"] == "not_applicable"
    assert preview_rows_by_role["C"]["planned_assignee_user_id"] is None
    assert preview_rows_by_role["D"]["status"] == "not_applicable"
    assert preview_rows_by_role["D"]["planned_assignee_user_id"] is None

    publish_task_workspace_preview(client, block_id=block.id)
    live_rows = live_workspace_items(client, block_id=block.id, case_id=case_id)
    assert len(live_rows) == 1
    assert live_rows[0]["role"] == StudyRole.B.value

    login_study_sim_user(client, "admin")
    overview_response = client.get("/api/admin/dashboard/progress")
    assert overview_response.status_code == 200, overview_response.text
    overview = overview_response.json()
    component_completed = {
        row["key"]: row["completed_case_count"] for row in overview["study_component_progress"]
    }
    assert overview["anes_a_workflow_progress"]["completed_case_count"] == 2
    assert component_completed["study_component_3"] == 0
    assert component_completed["study_component_4"] == 0
    assert_no_remaining_admin_action_tasks(app)


def test_study_sim_anes_b_overdue_release_and_reassignment(study_sim_app_client) -> None:
    app, client, settings = study_sim_app_client
    block = active_phase_1_block(app)
    anchor_clock_within_block(client, app, block_id=block.id, reason="study_sim_b_anchor")

    sim_case = create_and_complete_anes_a_case(
        client,
        app,
        block_id=block.id,
        mrn="SIM-B-OVERDUE-001",
        procedure_name="Study sim overdue B",
    )
    advance_to_block_close(client, app, block_id=block.id, reason="study_sim_b_close")
    publish_assignments_for_case(
        client,
        app,
        block_id=block.id,
        case_id=sim_case.case_id,
        reviewers_by_role=PRIMARY_REVIEWERS_BY_ROLE,
    )

    b_task_id = _task_public_id_for_case_role(app, case_id=sim_case.case_id, role=StudyRole.B)
    advance_task_to_due_state(
        client,
        app,
        task_id=b_task_id,
        days_after_due=settings.overdue_warning_days,
        reason="study_sim_b_warning",
    )
    with app.state.session_factory() as session:
        task = _task_record(session, b_task_id)
        assert task.status == TaskStatus.TASK_OVERDUE_WARNING

    advance_task_to_due_state(
        client,
        app,
        task_id=b_task_id,
        days_after_due=settings.overdue_escalation_days,
        reason="study_sim_b_escalation",
    )
    with app.state.session_factory() as session:
        task = _task_record(session, b_task_id)
        assert task.status == TaskStatus.TASK_OVERDUE_ESCALATED

    escalated_rows = live_workspace_items(
        client,
        block_id=block.id,
        case_id=sim_case.case_id,
        role=StudyRole.B,
        status=TaskStatus.TASK_OVERDUE_ESCALATED.value,
    )
    assert len(escalated_rows) == 1

    release_task_as_admin(
        client,
        task_id=b_task_id,
        reason="Study simulation overdue reassignment",
    )
    reassignment_rows = live_workspace_items(
        client,
        block_id=block.id,
        case_id=sim_case.case_id,
        role=StudyRole.B,
        status=TaskStatus.TASK_NEEDS_REASSIGNMENT.value,
    )
    assert len(reassignment_rows) == 1

    publish_assignments_for_case(
        client,
        app,
        block_id=block.id,
        case_id=sim_case.case_id,
        reviewers_by_role=REPLACEMENT_REVIEWERS_BY_ROLE,
    )
    reassigned_reviewers = assigned_secondary_reviewers_for_case(app, case_id=sim_case.case_id)
    complete_secondary_task(
        client,
        app,
        case_id=sim_case.case_id,
        role=StudyRole.B,
        reviewer_username=reassigned_reviewers[StudyRole.B],
    )
    complete_secondary_task(
        client,
        app,
        case_id=sim_case.case_id,
        role=StudyRole.C,
        reviewer_username=reassigned_reviewers[StudyRole.C],
    )
    complete_secondary_task(
        client,
        app,
        case_id=sim_case.case_id,
        role=StudyRole.D,
        reviewer_username=reassigned_reviewers[StudyRole.D],
    )
    advance_study_clock_as_admin(client, minutes=1, reason="study_sim_b_finalize")

    with app.state.session_factory() as session:
        case = resolve_case_by_public_id(session, sim_case.case_id)
        assert case is not None
        assignments = session.exec(
            select(AssignmentDecision)
            .where(
                AssignmentDecision.case_id == case.id,
                AssignmentDecision.role == StudyRole.B,
            )
            .order_by(sql_attr(AssignmentDecision.decided_at))
        ).all()
        replacement_task = session.exec(
            select(Task).where(Task.case_id == case.id, Task.role == StudyRole.B)
        ).one()
        replacement_user = session.get(User, replacement_task.assignee_user_id)

    assert len(assignments) == 2
    assert assignments[0].assigned_user_id != assignments[1].assigned_user_id
    assert replacement_user is not None
    assert replacement_user.username == REPLACEMENT_REVIEWERS_BY_ROLE[StudyRole.B]
    assert replacement_task.status == TaskStatus.TASK_LOCKED
    assert_no_remaining_admin_action_tasks(app)


def test_study_sim_anes_b_same_rater_resume_reuses_work_artifact(study_sim_app_client) -> None:
    app, client, _settings = study_sim_app_client
    block = active_phase_1_block(app)
    anchor_clock_within_block(client, app, block_id=block.id, reason="study_sim_b_resume_anchor")

    sim_case = create_and_complete_anes_a_case(
        client,
        app,
        block_id=block.id,
        mrn="SIM-B-RESUME-001",
        procedure_name="Study sim same-rater resume B",
    )
    advance_to_block_close(client, app, block_id=block.id, reason="study_sim_b_resume_close")
    publish_assignments_for_case(
        client,
        app,
        block_id=block.id,
        case_id=sim_case.case_id,
        reviewers_by_role=PRIMARY_REVIEWERS_BY_ROLE,
    )

    b_task_id = _task_public_id_for_case_role(app, case_id=sim_case.case_id, role=StudyRole.B)
    login_study_sim_user(client, PRIMARY_REVIEWERS_BY_ROLE[StudyRole.B])
    eligibility_response = _post_task_workflow_command(
        app,
        client,
        task_id=b_task_id,
        command_type=_reviewer_eligibility_command_type(StudyRole.B),
        payload={"decision": "attested_eligible"},
    )
    assert eligibility_response.status_code == 200, eligibility_response.text
    start_response = client.post(
        f"/api/tasks/{b_task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            b_task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 8,
                "system_active_seconds": 8,
                "metadata": {"source": "study_sim_resume"},
            },
        ),
    )
    assert start_response.status_code == 200, start_response.text
    first_save_response = client.post(
        f"/api/tasks/{b_task_id}/draft",
        json=_with_task_edit_lease(
            client,
            app,
            b_task_id,
            {
                "draft_version": 1,
                "base_final_version": 0,
                "plan_text": "Preserved same-rater B draft",
                "form_json": {},
                "questionnaire_json": _utility_questionnaire_payload(),
            },
        ),
    )
    assert first_save_response.status_code == 200, first_save_response.text

    with app.state.session_factory() as session:
        initial_task = _task_record(session, b_task_id)
        initial_assignment = session.exec(
            select(AssignmentDecision)
            .where(
                AssignmentDecision.case_id == initial_task.case_id,
                AssignmentDecision.role == StudyRole.B,
            )
            .order_by(sql_attr(AssignmentDecision.decided_at))
        ).one()
        initial_draft = session.exec(
            select(TaskDraft)
            .where(TaskDraft.task_work_artifact_id == initial_task.current_work_artifact_id)
            .order_by(sql_attr(TaskDraft.draft_version).desc())
        ).first()

    assert initial_task.current_work_artifact_id is not None
    assert initial_task.assignee_user_id is not None
    assert initial_draft is not None
    assert initial_draft.plan_text == "Preserved same-rater B draft"
    initial_artifact_id = initial_task.current_work_artifact_id
    initial_assignee_user_id = initial_task.assignee_user_id

    release_task_as_admin(
        client,
        task_id=b_task_id,
        reason="Study simulation same-rater resume release",
    )

    with app.state.session_factory() as session:
        resumed_task = _task_record(session, b_task_id)
        admin_user = session.exec(select(User).where(User.username == "admin")).one()
        released_assignment = session.get(AssignmentDecision, initial_assignment.id)
        assert released_assignment is not None
        resumed_task.assignee_user_id = initial_assignee_user_id
        resumed_task.status = TaskStatus.TASK_ASSIGNED
        session.add(resumed_task)
        session.flush()
        resumed_artifact = ensure_task_work_artifact(
            session,
            task=resumed_task,
            owner_user_id=initial_assignee_user_id,
            assignment=None,
            attribution_block_id=released_assignment.assignment_block_id,
        )
        resumed_assignment = AssignmentDecision(
            case_id=resumed_task.case_id,
            role=StudyRole.B,
            assigned_user_id=initial_assignee_user_id,
            task_id=resumed_task.id,
            task_work_artifact_id=resumed_artifact.id,
            assignment_block_id=released_assignment.assignment_block_id,
            decided_by_user_id=admin_user.id,
            published_at=resumed_task.updated_at,
            replaces_assignment_id=released_assignment.id,
            score_json={"source": "study_sim_same_rater_resume"},
            reviewer_eligibility_status=released_assignment.reviewer_eligibility_status,
            reviewer_eligibility_recorded_at=released_assignment.reviewer_eligibility_recorded_at,
            reviewer_eligibility_recorded_by_user_id=(
                released_assignment.reviewer_eligibility_recorded_by_user_id
            ),
            reviewer_eligibility_note=released_assignment.reviewer_eligibility_note,
        )
        session.add(resumed_assignment)
        session.flush()
        resumed_artifact = ensure_task_work_artifact(
            session,
            task=resumed_task,
            owner_user_id=initial_assignee_user_id,
            assignment=resumed_assignment,
        )
        resumed_assignment.task_id = resumed_task.id
        resumed_assignment.task_work_artifact_id = resumed_artifact.id
        resumed_task.current_assignment_decision_id = resumed_assignment.id
        resumed_task.current_work_artifact_id = resumed_artifact.id
        session.add(resumed_assignment)
        session.add(resumed_task)
        session.commit()

    login_study_sim_user(client, PRIMARY_REVIEWERS_BY_ROLE[StudyRole.B])
    resumed_context_response = client.get(f"/api/tasks/{b_task_id}/context")
    assert resumed_context_response.status_code == 200, resumed_context_response.text
    resumed_context = resumed_context_response.json()
    resumed_draft_response = client.get(f"/api/tasks/{b_task_id}/draft")
    assert resumed_draft_response.status_code == 200, resumed_draft_response.text
    assert resumed_context["current_work_artifact"]["id"] == str(initial_artifact_id)
    assert resumed_context["draft"]["plan_text"] == "Preserved same-rater B draft"
    assert resumed_draft_response.json()["draft"]["plan_text"] == "Preserved same-rater B draft"

    with app.state.session_factory() as session:
        resumed_task = _task_record(session, b_task_id)
        resumed_assignments = session.exec(
            select(AssignmentDecision)
            .where(
                AssignmentDecision.case_id == resumed_task.case_id,
                AssignmentDecision.role == StudyRole.B,
            )
            .order_by(sql_attr(AssignmentDecision.decided_at))
        ).all()

    assert resumed_task.current_work_artifact_id == initial_artifact_id
    assert len(resumed_assignments) == 2
    assert len({assignment.assigned_user_id for assignment in resumed_assignments}) == 1
    assert {assignment.task_work_artifact_id for assignment in resumed_assignments} == {
        initial_artifact_id
    }
    assert any(
        assignment.id == initial_assignment.id and assignment.ownership_ended_at is not None
        for assignment in resumed_assignments
    )
    assert sum(assignment.ownership_ended_at is None for assignment in resumed_assignments) == 1


def test_study_sim_anes_c_assignment_concern_reassignment(study_sim_app_client) -> None:
    app, client, _settings = study_sim_app_client
    block = active_phase_1_block(app)
    anchor_clock_within_block(client, app, block_id=block.id, reason="study_sim_c_anchor")

    sim_case = create_and_complete_anes_a_case(
        client,
        app,
        block_id=block.id,
        mrn="SIM-C-FRESH-001",
        procedure_name="Study sim reviewer exposure C",
    )
    advance_to_block_close(client, app, block_id=block.id, reason="study_sim_c_close")
    publish_assignments_for_case(
        client,
        app,
        block_id=block.id,
        case_id=sim_case.case_id,
        reviewers_by_role=PRIMARY_REVIEWERS_BY_ROLE,
    )

    c_task_id = _task_public_id_for_case_role(app, case_id=sim_case.case_id, role=StudyRole.C)
    login_study_sim_user(client, PRIMARY_REVIEWERS_BY_ROLE[StudyRole.C])
    eligibility_response = _post_task_workflow_command(
        app,
        client,
        task_id=c_task_id,
        command_type=_reviewer_eligibility_command_type(StudyRole.C),
        payload={"decision": "attested_eligible"},
    )
    assert eligibility_response.status_code == 200, eligibility_response.text
    start_response = client.post(
        f"/api/tasks/{c_task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            c_task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 5,
                "system_active_seconds": 5,
                "metadata": {"source": "study_sim"},
            },
        ),
    )
    assert start_response.status_code == 200, start_response.text
    original_plan_response = _post_task_workflow_command(
        app,
        client,
        task_id=c_task_id,
        command_type="TASK_PLAN_COMPLETE",
        payload={
            "draft_version": _task_draft_version_for_case_role(
                app,
                case_id=sim_case.case_id,
                role=StudyRole.C,
            ),
            "plan_text": "Original reviewer exposure draft",
            "timer_snapshot": {
                "raw_elapsed_seconds": 135,
                "system_active_seconds": 135,
            },
        },
    )
    assert original_plan_response.status_code == 200, original_plan_response.text
    with app.state.session_factory() as session:
        original_task = _task_record(session, c_task_id)
        original_assignment = session.exec(
            select(AssignmentDecision)
            .where(
                AssignmentDecision.case_id == original_task.case_id,
                AssignmentDecision.role == StudyRole.C,
                AssignmentDecision.assigned_user_id == original_task.assignee_user_id,
            )
            .order_by(sql_attr(AssignmentDecision.decided_at).desc())
        ).first()
        original_draft = session.exec(
            select(TaskDraft)
            .where(TaskDraft.task_work_artifact_id == original_task.current_work_artifact_id)
            .order_by(sql_attr(TaskDraft.draft_version).desc())
        ).first()
    assert original_assignment is not None
    assert original_draft is not None
    assert original_draft.plan_text == "Original reviewer exposure draft"
    original_artifact_id = original_assignment.task_work_artifact_id

    participant_payload = add_case_participant_as_admin(
        client,
        app,
        case_id=sim_case.case_id,
        username=PRIMARY_REVIEWERS_BY_ROLE[StudyRole.C],
    )
    assert participant_payload["active_assignment_concerns"]

    advance_task_assignment_concern_to_escalation(
        client,
        app,
        task_id=c_task_id,
        reason="study_sim_c_escalation",
    )
    with app.state.session_factory() as session:
        challenge = session.exec(
            select(ReviewerAssignmentConcern).where(
                ReviewerAssignmentConcern.task_id == _task_record(session, c_task_id).id
            )
        ).one()
        assert challenge.status == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN

    escalated_rows = live_workspace_items(
        client,
        block_id=block.id,
        case_id=sim_case.case_id,
        role=StudyRole.C,
        assignment_attention_state=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN.value,
    )
    assert len(escalated_rows) == 1

    resolve_assignment_concern_as_admin(
        client,
        task_id=c_task_id,
        decision="release",
        reason="Study simulation escalated assignment concern release",
    )
    publish_assignments_for_case(
        client,
        app,
        block_id=block.id,
        case_id=sim_case.case_id,
        reviewers_by_role=REPLACEMENT_REVIEWERS_BY_ROLE,
    )
    c_task_id = _task_public_id_for_case_role(app, case_id=sim_case.case_id, role=StudyRole.C)
    with app.state.session_factory() as session:
        replacement_task = _task_record(session, c_task_id)
        replacement_assignments = session.exec(
            select(AssignmentDecision)
            .where(
                AssignmentDecision.case_id == replacement_task.case_id,
                AssignmentDecision.role == StudyRole.C,
            )
            .order_by(sql_attr(AssignmentDecision.decided_at))
        ).all()
        replacement_reviewer = session.get(User, replacement_task.assignee_user_id)
    assert len(replacement_assignments) == 2
    assert original_task.assignee_user_id is not None
    assert replacement_task.assignee_user_id is not None
    assert replacement_task.assignee_user_id != original_task.assignee_user_id
    assert replacement_assignments[0].task_work_artifact_id == original_artifact_id
    assert (
        replacement_assignments[1].task_work_artifact_id
        == replacement_task.current_work_artifact_id
    )
    assert replacement_assignments[1].task_work_artifact_id != original_artifact_id
    assert replacement_reviewer is not None
    assert replacement_reviewer.username == REPLACEMENT_REVIEWERS_BY_ROLE[StudyRole.C]
    login_study_sim_user(client, replacement_reviewer.username)
    replacement_eligibility_response = _post_task_workflow_command(
        app,
        client,
        task_id=c_task_id,
        command_type=_reviewer_eligibility_command_type(StudyRole.C),
        payload={"decision": "attested_eligible"},
    )
    assert replacement_eligibility_response.status_code == 200, (
        replacement_eligibility_response.text
    )
    replacement_start_response = client.post(
        f"/api/tasks/{c_task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            c_task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": 4,
                "system_active_seconds": 4,
                "metadata": {"source": "study_sim_assignment_concern_replacement"},
            },
        ),
    )
    assert replacement_start_response.status_code == 200, replacement_start_response.text
    replacement_draft_response = client.get(f"/api/tasks/{c_task_id}/draft")
    assert replacement_draft_response.status_code == 200, replacement_draft_response.text
    assert replacement_draft_response.json()["draft"]["plan_text"] == ""
    assert replacement_draft_response.json()["draft"]["task_work_artifact_id"] == str(
        replacement_task.current_work_artifact_id
    )
    complete_secondary_task(
        client,
        app,
        case_id=sim_case.case_id,
        role=StudyRole.B,
        reviewer_username=REPLACEMENT_REVIEWERS_BY_ROLE[StudyRole.B],
    )
    login_study_sim_user(client, replacement_reviewer.username)
    replacement_plan_text = f"{StudyRole.C.value} plan for {sim_case.case_id}"
    replacement_plan_response = _post_task_workflow_command(
        app,
        client,
        task_id=c_task_id,
        command_type="TASK_PLAN_COMPLETE",
        payload={
            "draft_version": _task_draft_version_for_case_role(
                app,
                case_id=sim_case.case_id,
                role=StudyRole.C,
            ),
            "plan_text": replacement_plan_text,
            "timer_snapshot": {
                "raw_elapsed_seconds": 120,
                "system_active_seconds": 120,
            },
        },
    )
    assert replacement_plan_response.status_code == 200, replacement_plan_response.text
    replacement_submit_response = _post_task_workflow_command(
        app,
        client,
        task_id=c_task_id,
        command_type="TASK_SUBMIT",
        payload={
            "draft_version": replacement_plan_response.json()["result_json"][
                "current_work_artifact"
            ]["draft_version"],
            "plan_text": replacement_plan_text,
            "form_json": {},
            "questionnaire_json": _utility_questionnaire_payload(),
            "self_reported_inactive_seconds": 0,
            "timer_snapshot": {
                "raw_elapsed_seconds": 240,
                "system_active_seconds": 240,
            },
        },
    )
    assert replacement_submit_response.status_code == 200, replacement_submit_response.text
    complete_secondary_task(
        client,
        app,
        case_id=sim_case.case_id,
        role=StudyRole.D,
        reviewer_username=REPLACEMENT_REVIEWERS_BY_ROLE[StudyRole.D],
    )
    advance_study_clock_as_admin(client, minutes=1, reason="study_sim_c_finalize")

    with app.state.session_factory() as session:
        final_task = _task_record(session, c_task_id)
        replacement_assignment = session.exec(
            select(AssignmentDecision)
            .where(
                AssignmentDecision.case_id == final_task.case_id,
                AssignmentDecision.role == StudyRole.C,
            )
            .order_by(sql_attr(AssignmentDecision.decided_at))
        ).all()[-1]
        replacement_artifact = session.get(
            TaskWorkArtifact,
            replacement_assignment.task_work_artifact_id,
        )
        preserved_original_draft = session.exec(
            select(TaskDraft)
            .where(TaskDraft.task_work_artifact_id == original_artifact_id)
            .order_by(sql_attr(TaskDraft.draft_version).desc())
        ).first()
        replacement_drafts = session.exec(
            select(TaskDraft).where(
                TaskDraft.task_work_artifact_id == replacement_assignment.task_work_artifact_id
            )
        ).all()
    assert replacement_assignment.task_work_artifact_id != original_artifact_id
    assert replacement_artifact is not None
    assert preserved_original_draft is not None
    assert preserved_original_draft.plan_text == "Original reviewer exposure draft"
    assert final_task.current_work_artifact_id == replacement_assignment.task_work_artifact_id
    assert replacement_assignment.assigned_user_id != original_task.assignee_user_id
    assert all(
        draft.plan_text != "Original reviewer exposure draft" for draft in replacement_drafts
    )

    assert_case_has_no_open_assignment_concerns(app, case_id=sim_case.case_id)
    assert_no_remaining_admin_action_tasks(app)


def test_study_sim_anes_d_skip_and_reassignment(study_sim_app_client) -> None:
    app, client, _settings = study_sim_app_client
    block = active_phase_1_block(app)
    anchor_clock_within_block(client, app, block_id=block.id, reason="study_sim_d_anchor")

    sim_case = create_and_complete_anes_a_case(
        client,
        app,
        block_id=block.id,
        mrn="SIM-D-SKIP-001",
        procedure_name="Study sim skip D",
    )
    advance_to_block_close(client, app, block_id=block.id, reason="study_sim_d_close")
    publish_assignments_for_case(
        client,
        app,
        block_id=block.id,
        case_id=sim_case.case_id,
        reviewers_by_role=PRIMARY_REVIEWERS_BY_ROLE,
    )

    d_task_id = _task_public_id_for_case_role(app, case_id=sim_case.case_id, role=StudyRole.D)
    login_study_sim_user(client, PRIMARY_REVIEWERS_BY_ROLE[StudyRole.D])
    skip_response = _post_task_workflow_command(
        app,
        client,
        task_id=d_task_id,
        command_type=_reviewer_eligibility_command_type(StudyRole.D),
        payload={
            "decision": "declined_prior_care",
            "reason": "I previously cared for this patient.",
        },
    )
    assert skip_response.status_code == 200, skip_response.text
    assert skip_response.json()["result_json"]["task_released"] is True

    reassignment_rows = live_workspace_items(
        client,
        block_id=block.id,
        case_id=sim_case.case_id,
        role=StudyRole.D,
        status=TaskStatus.TASK_NEEDS_REASSIGNMENT.value,
    )
    assert len(reassignment_rows) == 1

    publish_assignments_for_case(
        client,
        app,
        block_id=block.id,
        case_id=sim_case.case_id,
        reviewers_by_role=REPLACEMENT_REVIEWERS_BY_ROLE,
    )
    reassigned_reviewers = assigned_secondary_reviewers_for_case(app, case_id=sim_case.case_id)
    complete_secondary_task(
        client,
        app,
        case_id=sim_case.case_id,
        role=StudyRole.D,
        reviewer_username=reassigned_reviewers[StudyRole.D],
    )
    advance_study_clock_as_admin(client, minutes=1, reason="study_sim_d_finalize")

    with app.state.session_factory() as session:
        case = resolve_case_by_public_id(session, sim_case.case_id)
        assert case is not None
        assignments = session.exec(
            select(AssignmentDecision)
            .where(
                AssignmentDecision.case_id == case.id,
                AssignmentDecision.role == StudyRole.D,
            )
            .order_by(sql_attr(AssignmentDecision.decided_at))
        ).all()
    assert len(assignments) == 2
    assert assignments[0].assigned_user_id != assignments[1].assigned_user_id
    assert_no_remaining_admin_action_tasks(app)
