# ruff: noqa: F403,F405,I001

from uuid import UUID, uuid4


from .api_helpers import *
from study_app.models import (
    AssignmentDecision,
    Case,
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


def test_phase_1_transition_rolls_unfinished_case_until_anes_a_locks(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 17, 0, 0, tzinfo=UTC)
    block_1_id = _create_block(
        client,
        block_id="rollover-block-1",
        start=block_start,
        end=datetime(2030, 3, 23, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        hours_after_start=6,
        reason="rollover_block_1_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "ROLLOVER-0001",
                "procedure_date": "2030-03-18",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Unfinished rollover case",
            }
        ),
    )
    assert create_response.status_code == 201, create_response.text
    case_id = create_response.json()["id"]

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        assert case.block_id == block_1_id
        assert case.accrual_block_id == block_1_id
        first_close_at = session.get(StudyBlock, block_1_id)
        assert first_close_at is not None
        first_close_time = first_close_at.end_at + timedelta(minutes=61)

    _set_study_clock_as_admin(
        client,
        override_utc=first_close_time,
        reason="rollover_close_block_1",
    )

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        first_assignment_block_id = case.block_id
        assert first_assignment_block_id is not None
        assert first_assignment_block_id != block_1_id
        assert case.accrual_block_id == block_1_id
        original_block = session.get(StudyBlock, block_1_id)
        assert original_block is not None
        assert original_block.phase == BlockStatus.COMPLETE
        first_assignment_block = session.get(StudyBlock, first_assignment_block_id)
        assert first_assignment_block is not None
        second_close_time = first_assignment_block.end_at + timedelta(minutes=61)

    _set_study_clock_as_admin(
        client,
        override_utc=second_close_time,
        reason="rollover_close_block_2",
    )

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        second_assignment_block_id = case.block_id
        assert second_assignment_block_id is not None
        assert second_assignment_block_id not in {None, block_1_id, first_assignment_block_id}
        assert case.accrual_block_id == block_1_id
        rolled_events = session.exec(
            select(CaseEvent).where(
                CaseEvent.case_id == _case_uuid(session, case_id),
                CaseEvent.event_type == CaseEventType.CASE_ROLLED_TO_NEXT_BLOCK,
            )
        ).all()
        assert len(rolled_events) == 2

        a_task = _anes_task(session, case_id, StudyRole.A)
        lock_time = second_close_time - timedelta(minutes=30)
        a_artifact = _task_work_artifact_record(session, a_task)
        a_task.status = TaskStatus.TASK_LOCKED
        a_artifact.status = TaskWorkArtifactStatus.LOCKED
        a_artifact.task_step = "submitted"
        a_artifact.submitted_at = lock_time
        a_artifact.locked_at = lock_time
        case.status = CaseStatus.CASE_PHASE_1_READY
        case.updated_at = lock_time
        session.add(a_task)
        session.add(a_artifact)
        session.add(case)
        session.commit()

        second_assignment_block = session.get(StudyBlock, second_assignment_block_id)
        assert second_assignment_block is not None
        third_close_time = second_assignment_block.end_at + timedelta(minutes=61)

    _set_study_clock_as_admin(
        client,
        override_utc=third_close_time,
        reason="rollover_close_block_3_ready_case",
    )

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        assert case.block_id == second_assignment_block_id
        assert case.accrual_block_id == block_1_id
        final_block = session.get(StudyBlock, second_assignment_block_id)
        assert final_block is not None
        assert final_block.phase == BlockStatus.PHASE_2_ACTIVE
