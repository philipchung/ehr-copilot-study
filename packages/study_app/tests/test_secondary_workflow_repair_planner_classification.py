from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import text
from sqlmodel import select
from study_app.models import (
    AssignmentDecision,
    Case,
    CaseClassification,
    CaseStatus,
    RaterService,
    StudyBlock,
    StudyRole,
    Task,
    TaskStatus,
    TaskWorkArtifact,
    User,
)
from study_app.services.secondary_workflow_lifecycle import (
    ConcernState,
    OwnershipState,
    SecondaryRoleSlotFacts,
    SecondaryRoleSlotFinding,
    SecondaryRoleSlotKey,
    SecondaryWorkflowFindingCategory,
    SecondaryWorkflowFindingCode,
    SecondaryWorkflowFindingOwner,
    SecondaryWorkflowFindingRepairability,
    SecondaryWorkflowFindingSeverity,
    SlotRepairActionKind,
    SlotRepairSafety,
    WorkState,
    build_slot_repair_plan,
    build_slot_repair_plan_for_facts,
)

from .api_helpers import (
    _add_task_with_current_artifact,
    _ensure_current_assignment_artifact_for_task,
)


def _user(session, username: str) -> User:
    user = session.exec(select(User).where(User.username == username)).one()
    assert user is not None
    return user


def _default_block(session) -> StudyBlock:
    block = session.exec(select(StudyBlock)).first()
    assert block is not None
    return block


def _case(session, *, anes_a_user: User, block: StudyBlock, mrn: str) -> Case:
    case = Case(
        block_id=block.id,
        accrual_block_id=block.id,
        anes_a_user_id=anes_a_user.id,
        rater_service=RaterService.OR,
        patient_mrn=mrn,
        patient_first_name="Planner",
        patient_last_name="Classification",
        procedure_date=datetime.now(UTC).date(),
        case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
        surgical_specialty="General Surgery",
        procedure_name="Planner Classification Test",
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
    )
    session.add(case)
    session.flush()
    return case


def _assigned_task(session, *, case: Case, reviewer: User) -> Task:
    task = _add_task_with_current_artifact(
        session,
        case_id=case.id,
        role=StudyRole.B,
        assignee_user_id=reviewer.id,
        status=TaskStatus.TASK_ASSIGNED,
    )
    _ensure_current_assignment_artifact_for_task(session, task=task, assigned_user_id=reviewer.id)
    session.flush()
    return task


def _allow_duplicate_active_case_role(session) -> None:
    session.execute(text("DROP INDEX IF EXISTS ix_assignment_decisions_one_active_case_role"))
    session.flush()


def _duplicate_assignment(
    session,
    *,
    task: Task,
    reviewer: User,
    role: StudyRole = StudyRole.B,
) -> AssignmentDecision:
    artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
    assert artifact is not None
    duplicate = AssignmentDecision(
        case_id=task.case_id,
        role=role,
        assigned_user_id=reviewer.id,
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        assignment_block_id=artifact.attribution_block_id,
        decided_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    session.add(duplicate)
    session.flush()
    return duplicate


def _key(case_id: UUID) -> SecondaryRoleSlotKey:
    return SecondaryRoleSlotKey(case_id=case_id, role=StudyRole.B)


def _duplicate_actions(plan):
    actions = [
        action
        for action in plan.actions
        if action.kind == SlotRepairActionKind.SUPERSEDE_DUPLICATE_ACTIVE_ASSIGNMENTS
    ]
    assert actions
    return actions


def test_duplicate_active_assignments_missing_task_pointer_are_operator_confirmable(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-CLASS-001",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        original_assignment_id = task.current_assignment_decision_id
        assert original_assignment_id is not None
        _allow_duplicate_active_case_role(session)
        duplicate = _duplicate_assignment(session, task=task, reviewer=reviewer)
        task.current_assignment_decision_id = None
        session.add(task)
        session.flush()

        plan = build_slot_repair_plan(session, _key(case.id))
        actions = _duplicate_actions(plan)

    assert plan.safe_to_apply_automatically is False
    assert plan.requires_confirmation is True
    assert {action.safety for action in actions} == {SlotRepairSafety.OPERATOR_CONFIRMABLE}
    assert {action.keep_assignment_id for action in actions} == {None}
    assert {action.supersede_assignment_ids for action in actions} == {()}
    assert all(
        set(action.context["candidate_assignment_ids"]) == {original_assignment_id, duplicate.id}
        for action in actions
    )


def test_duplicate_active_assignments_auto_only_when_pointer_identifies_coherent_keep_row(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-CLASS-002",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        keep_assignment_id = task.current_assignment_decision_id
        assert keep_assignment_id is not None
        _allow_duplicate_active_case_role(session)
        duplicate = _duplicate_assignment(session, task=task, reviewer=reviewer)

        plan = build_slot_repair_plan(session, _key(case.id))
        actions = _duplicate_actions(plan)

    assert plan.safe_to_apply_automatically is True
    assert plan.requires_confirmation is False
    assert {action.safety for action in actions} == {SlotRepairSafety.AUTO_REPAIRABLE}
    assert {action.keep_assignment_id for action in actions} == {keep_assignment_id}
    assert {action.supersede_assignment_ids for action in actions} == {(duplicate.id,)}


def test_duplicate_active_assignments_cross_slot_rows_are_manual_only(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-CLASS-003",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        _duplicate_assignment(session, task=task, reviewer=reviewer, role=StudyRole.C)

        plan = build_slot_repair_plan(session, _key(case.id))
        actions = _duplicate_actions(plan)

    assert plan.safe_to_apply_automatically is False
    assert {action.safety for action in actions} == {SlotRepairSafety.MANUAL_ONLY}
    assert {action.keep_assignment_id for action in actions} == {None}
    assert {action.supersede_assignment_ids for action in actions} == {()}


def test_duplicate_active_assignments_missing_row_source_issue_is_manual_only(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-CLASS-004",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        assignment_id = task.current_assignment_decision_id
        artifact_id = task.current_work_artifact_id
        assert assignment_id is not None
        assert artifact_id is not None
        _allow_duplicate_active_case_role(session)
        _duplicate_assignment(session, task=task, reviewer=reviewer)
        facts = SecondaryRoleSlotFacts(
            case_id=case.id,
            role=StudyRole.B,
            task_uuid=task.id,
            public_task_id=None,
            assignee_user_id=reviewer.id,
            current_assignment_id=assignment_id,
            current_artifact_id=artifact_id,
            ownership_state=OwnershipState.ASSIGNED,
            work_state=WorkState.NOT_STARTED,
            concern_state=ConcernState.NONE,
            findings=(
                SecondaryRoleSlotFinding(
                    code=SecondaryWorkflowFindingCode.DUPLICATE_ACTIVE_ASSIGNMENT,
                    category=SecondaryWorkflowFindingCategory.INTEGRITY,
                    severity=SecondaryWorkflowFindingSeverity.BLOCKED,
                    owner=SecondaryWorkflowFindingOwner.SYSTEM,
                    repairability=SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
                    entity_ids={"case_id": case.id, "task_id": task.id},
                    context={"source_issue": "task_current_assignment_missing"},
                ),
            ),
        )

        plan = build_slot_repair_plan_for_facts(session, facts)
        actions = _duplicate_actions(plan)

    assert plan.safe_to_apply_automatically is False
    assert {action.safety for action in actions} == {SlotRepairSafety.MANUAL_ONLY}
    assert {action.keep_assignment_id for action in actions} == {None}
    assert {action.supersede_assignment_ids for action in actions} == {()}


def test_duplicate_active_assignments_final_task_pointer_keep_is_non_auto(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-CLASS-005",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        keep_assignment_id = task.current_assignment_decision_id
        assert keep_assignment_id is not None
        _allow_duplicate_active_case_role(session)
        duplicate = _duplicate_assignment(session, task=task, reviewer=reviewer)
        task.status = TaskStatus.TASK_LOCKED
        session.add(task)
        session.flush()

        plan = build_slot_repair_plan(session, _key(case.id))
        actions = _duplicate_actions(plan)

    assert plan.safe_to_apply_automatically is False
    assert plan.requires_confirmation is True
    assert {action.safety for action in actions} == {SlotRepairSafety.OPERATOR_CONFIRMABLE}
    assert {action.keep_assignment_id for action in actions} == {keep_assignment_id}
    assert {action.supersede_assignment_ids for action in actions} == {(duplicate.id,)}
