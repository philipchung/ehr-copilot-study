from __future__ import annotations

from study_app.models import (
    AssignmentDecision,
    ReviewerAssignmentConcernStatus,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
)
from study_app.services.secondary_workflow_lifecycle import (
    SecondaryWorkflowFindingRepairability,
)

from .test_secondary_workflow_lifecycle import _concern
from .test_secondary_workflow_repair_planner import (
    _action_kinds,
    _action_safeties,
    _assigned_task,
    _case,
    _default_block,
    _enum_value,
    _key,
    _repair_api,
    _user,
)


def test_planner_does_not_auto_repair_when_matching_artifact_is_final(app_client) -> None:
    build_slot_repair_plan, _apply_safe_slot_repairs_for_key = _repair_api()
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-SAFETY-FINAL",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        artifact.status = TaskWorkArtifactStatus.LOCKED
        task.current_assignment_decision_id = None
        session.add_all([artifact, task])
        session.flush()

        plan = build_slot_repair_plan(session, _key(case.id))

    assert "restore_task_assignment_pointer" in _action_kinds(plan)
    assert plan.safe_to_apply_automatically is False
    assert plan.requires_confirmation is True
    assert _enum_value(SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE) in (
        _action_safeties(plan)
    )


def test_planner_does_not_auto_repair_when_open_concern_makes_pointer_ambiguous(
    app_client,
) -> None:
    build_slot_repair_plan, _apply_safe_slot_repairs_for_key = _repair_api()
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        participant = _user(session, "rater3")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-SAFETY-CONCERN",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        assert assignment is not None
        _concern(
            session,
            task=task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        )
        task.current_work_artifact_id = None
        session.add(task)
        session.flush()

        plan = build_slot_repair_plan(session, _key(case.id))

    assert "restore_task_artifact_pointer" in _action_kinds(plan)
    assert plan.safe_to_apply_automatically is False
    assert plan.requires_confirmation is True
    assert _enum_value(SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE) in (
        _action_safeties(plan)
    )
