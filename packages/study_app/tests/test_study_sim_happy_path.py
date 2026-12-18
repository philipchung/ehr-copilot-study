from __future__ import annotations

from sqlmodel import select
from study_app.models import (
    BlockStatus,
    StudyRole,
    Task,
    TaskStatus,
)

from .study_sim_helpers import (
    PRIMARY_REVIEWERS_BY_ROLE,
    active_phase_1_block,
    advance_study_clock_as_admin,
    advance_to_block_close,
    anchor_clock_within_block,
    assert_case_has_no_open_assignment_concerns,
    assert_no_remaining_admin_action_tasks,
    complete_case_reviewers,
    create_and_complete_anes_a_case,
    login_study_sim_user,
    publish_assignments_for_case,
    study_blocks_by_label,
)


def test_study_sim_happy_path(study_sim_app_client) -> None:
    app, client, _settings = study_sim_app_client

    initial_block = active_phase_1_block(app)
    anchor_clock_within_block(
        client,
        app,
        block_id=initial_block.id,
        reason="study_sim_happy_anchor",
    )

    pending_review_case = None

    for block_number in range(1, 5):
        current_block = active_phase_1_block(app)
        sim_case = create_and_complete_anes_a_case(
            client,
            app,
            block_id=current_block.id,
            mrn=f"SIM-B{block_number}-001",
            procedure_name=f"Study simulation block {block_number}",
        )

        if pending_review_case is not None:
            complete_case_reviewers(
                client,
                app,
                case_id=pending_review_case.case_id,
                reviewers_by_role=PRIMARY_REVIEWERS_BY_ROLE,
            )
            assert_case_has_no_open_assignment_concerns(app, case_id=pending_review_case.case_id)
        advance_to_block_close(
            client,
            app,
            block_id=current_block.id,
            reason=f"study_sim_close_block_{block_number}",
        )
        publish_assignments_for_case(
            client,
            app,
            block_id=current_block.id,
            case_id=sim_case.case_id,
            reviewers_by_role=PRIMARY_REVIEWERS_BY_ROLE,
        )
        pending_review_case = sim_case

    assert pending_review_case is not None
    complete_case_reviewers(
        client,
        app,
        case_id=pending_review_case.case_id,
        reviewers_by_role=PRIMARY_REVIEWERS_BY_ROLE,
    )
    assert_case_has_no_open_assignment_concerns(app, case_id=pending_review_case.case_id)
    advance_study_clock_as_admin(client, minutes=1, reason="study_sim_happy_finalize")

    blocks = study_blocks_by_label(app)
    assert blocks["Block 1"].phase == BlockStatus.COMPLETE
    assert blocks["Block 2"].phase == BlockStatus.COMPLETE
    assert blocks["Block 3"].phase == BlockStatus.COMPLETE
    assert blocks["Block 4"].phase == BlockStatus.COMPLETE
    assert blocks["Block 5"].phase == BlockStatus.PHASE_1_ACTIVE

    with app.state.session_factory() as session:
        locked_roles = {
            task.role
            for task in session.exec(
                select(Task).where(Task.status == TaskStatus.TASK_LOCKED)
            ).all()
        }

    assert {StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D} <= locked_roles
    assert_no_remaining_admin_action_tasks(app)

    login_study_sim_user(client, "admin")
    overview_response = client.get("/api/admin/dashboard/progress")
    assert overview_response.status_code == 200, overview_response.text
    overview = overview_response.json()

    component_completed = {
        row["key"]: row["completed_case_count"] for row in overview["study_component_progress"]
    }
    assert overview["anes_a_workflow_progress"]["completed_case_count"] >= 4
    assert component_completed["study_component_1"] >= 4
    assert component_completed["study_component_2"] >= 4
    assert component_completed["study_component_3"] >= 4
    assert component_completed["study_component_4"] >= 4
