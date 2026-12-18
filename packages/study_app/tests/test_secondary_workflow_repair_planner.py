from __future__ import annotations

from datetime import UTC, datetime, timedelta
from importlib import import_module
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlmodel import select
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    AssignmentDecision,
    AssignmentOwnershipEndReason,
    Case,
    CaseClassification,
    CaseStatus,
    RaterService,
    SecondaryWorkflowQuerySummary,
    StudyBlock,
    StudyRole,
    SystemEvent,
    Task,
    TaskEvent,
    TaskStatus,
    TaskWorkArtifact,
    User,
)
from study_app.services.secondary_workflow_lifecycle import (
    SecondaryRoleSlotKey,
    SecondaryWorkflowFindingRepairability,
    refresh_secondary_workflow_query_summary_for_keys,
    resolve_slot,
)

from .api_helpers import (
    _add_task_with_current_artifact,
    _ensure_current_assignment_artifact_for_task,
)


def _repair_api():
    try:
        module = import_module("study_app.services.secondary_workflow_lifecycle")
        return (
            module.build_slot_repair_plan,
            module.apply_safe_slot_repairs_for_key,
        )
    except (ImportError, AttributeError) as exc:
        pytest.fail(
            "Phase 4 repair planner public API is missing: expected "
            "build_slot_repair_plan(session, key) and "
            "apply_safe_slot_repairs_for_key(session, key, actor=None, reason=None). "
            f"Import error: {exc}"
        )


def _action_kinds(plan) -> set[str]:
    return {_enum_value(action.kind) for action in plan.actions}


def _action_safeties(plan) -> set[str]:
    return {_enum_value(action.safety) for action in plan.actions}


def _enum_value(value) -> str:
    return getattr(value, "value", value)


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
        patient_first_name="Repair",
        patient_last_name="Planner",
        procedure_date=datetime.now(UTC).date(),
        case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
        surgical_specialty="General Surgery",
        procedure_name="Repair Planner Test",
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
    )
    session.add(case)
    session.flush()
    return case


def _assigned_task(session, *, case: Case, reviewer: User, role: StudyRole = StudyRole.B) -> Task:
    task = _add_task_with_current_artifact(
        session,
        case_id=case.id,
        role=role,
        assignee_user_id=reviewer.id,
        status=TaskStatus.TASK_ASSIGNED,
    )
    _ensure_current_assignment_artifact_for_task(session, task=task, assigned_user_id=reviewer.id)
    session.flush()
    return task


def _duplicate_active_assignment(
    session,
    *,
    task: Task,
    reviewer: User,
    role: StudyRole = StudyRole.C,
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


def _allow_duplicate_active_case_role(session) -> None:
    session.execute(text("DROP INDEX IF EXISTS ix_assignment_decisions_one_active_case_role"))
    session.flush()


def _key(case_id: UUID, role: StudyRole = StudyRole.B) -> SecondaryRoleSlotKey:
    return SecondaryRoleSlotKey(case_id=case_id, role=role)


def _summary_row(session, key: SecondaryRoleSlotKey) -> SecondaryWorkflowQuerySummary | None:
    return session.exec(
        select(SecondaryWorkflowQuerySummary).where(
            SecondaryWorkflowQuerySummary.case_id == key.case_id,
            SecondaryWorkflowQuerySummary.role == key.role,
        )
    ).one_or_none()


def _source_issues(session, key: SecondaryRoleSlotKey) -> set[str]:
    return {
        str(finding.context.get("source_issue")) for finding in resolve_slot(session, key).findings
    }


def _assert_plan_auto_action(plan, kind: str) -> None:
    assert plan.safe_to_apply_automatically is True
    assert plan.requires_confirmation is False
    assert kind in _action_kinds(plan)
    assert _action_safeties(plan) == {
        _enum_value(SecondaryWorkflowFindingRepairability.AUTO_REPAIRABLE)
    }


def test_planner_promotes_missing_task_assignment_pointer_when_one_coherent_active_assignment(
    app_client,
) -> None:
    build_slot_repair_plan, _apply_safe_slot_repairs_for_key = _repair_api()
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-001",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        assignment_id = task.current_assignment_decision_id
        task.current_assignment_decision_id = None
        session.add(task)
        session.flush()

        plan = build_slot_repair_plan(session, _key(case.id))

    assert assignment_id is not None
    _assert_plan_auto_action(plan, "restore_task_assignment_pointer")


def test_planner_keeps_duplicate_active_assignment_without_task_pointer_operator_confirmable(
    app_client,
) -> None:
    build_slot_repair_plan, _apply_safe_slot_repairs_for_key = _repair_api()
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-002",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        _allow_duplicate_active_case_role(session)
        _duplicate_active_assignment(
            session,
            task=task,
            reviewer=reviewer,
            role=StudyRole.B,
        )
        task.current_assignment_decision_id = None
        session.add(task)
        session.flush()

        plan = build_slot_repair_plan(session, _key(case.id))

    assert plan.safe_to_apply_automatically is False
    assert plan.requires_confirmation is True
    assert "supersede_duplicate_active_assignments" in _action_kinds(plan)
    assert any(
        finding.repairability == SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE
        for finding in plan.findings
    )


def test_planner_promotes_missing_task_artifact_pointer_from_assignment_artifact(
    app_client,
) -> None:
    build_slot_repair_plan, _apply_safe_slot_repairs_for_key = _repair_api()
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-003",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        assert assignment is not None
        task.current_work_artifact_id = None
        session.add(task)
        session.flush()

        plan = build_slot_repair_plan(session, _key(case.id))

    assert assignment.task_work_artifact_id is not None
    _assert_plan_auto_action(plan, "restore_task_artifact_pointer")


def test_planner_promotes_missing_artifact_assignment_pointer_when_task_and_assignment_agree(
    app_client,
) -> None:
    build_slot_repair_plan, _apply_safe_slot_repairs_for_key = _repair_api()
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-004",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        artifact.current_assignment_id = None
        session.add(artifact)
        session.flush()

        plan = build_slot_repair_plan(session, _key(case.id))

    _assert_plan_auto_action(plan, "restore_artifact_assignment_pointer")


def test_duplicate_active_assignment_auto_repairs_only_when_task_pointer_identifies_keep_row(
    app_client,
) -> None:
    build_slot_repair_plan, apply_safe_slot_repairs_for_key = _repair_api()
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-005",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        keep_assignment_id = task.current_assignment_decision_id
        _allow_duplicate_active_case_role(session)
        duplicate = _duplicate_active_assignment(
            session,
            task=task,
            reviewer=reviewer,
            role=StudyRole.B,
        )
        key = _key(case.id)

        plan = build_slot_repair_plan(session, key)
        _assert_plan_auto_action(plan, "supersede_duplicate_active_assignments")
        apply_safe_slot_repairs_for_key(session, key, reason="phase_4_test")
        session.flush()
        session.refresh(duplicate)

    assert keep_assignment_id is not None
    assert duplicate.ownership_ended_at is not None
    assert duplicate.ownership_end_reason == AssignmentOwnershipEndReason.SUPERSEDED


def test_executor_refuses_non_auto_plan(app_client) -> None:
    build_slot_repair_plan, apply_safe_slot_repairs_for_key = _repair_api()
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-006",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        original_assignment_id = task.current_assignment_decision_id
        _allow_duplicate_active_case_role(session)
        duplicate = _duplicate_active_assignment(
            session,
            task=task,
            reviewer=reviewer,
            role=StudyRole.B,
        )
        task.current_assignment_decision_id = None
        session.add(task)
        session.flush()
        key = _key(case.id)

        plan = build_slot_repair_plan(session, key)
        assert plan.safe_to_apply_automatically is False
        with pytest.raises(DomainConflictError):
            apply_safe_slot_repairs_for_key(session, key, reason="phase_4_non_auto_test")
        session.refresh(task)
        session.refresh(duplicate)

    assert original_assignment_id is not None
    assert task.current_assignment_decision_id is None
    assert duplicate.ownership_ended_at is None


def test_executor_clears_corresponding_findings_after_repair(app_client) -> None:
    _build_slot_repair_plan, apply_safe_slot_repairs_for_key = _repair_api()
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-007",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        task.current_assignment_decision_id = None
        session.add(task)
        session.flush()
        key = _key(case.id)
        assert "assigned_task_missing_current_assignment_pointer" in _source_issues(session, key)

        apply_safe_slot_repairs_for_key(session, key, reason="phase_4_clear_findings_test")
        session.flush()

        source_issues = _source_issues(session, key)

    assert "assigned_task_missing_current_assignment_pointer" not in source_issues


def test_executor_logs_integrity_repair_events_and_refreshes_query_summary(app_client) -> None:
    _build_slot_repair_plan, apply_safe_slot_repairs_for_key = _repair_api()
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        actor = _user(session, "admin")
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-008",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        key = _key(case.id)
        refresh_secondary_workflow_query_summary_for_keys(session, (key,))
        stale_summary = _summary_row(session, key)
        assert stale_summary is not None
        stale_refreshed_at = stale_summary.refreshed_at
        task.current_assignment_decision_id = None
        session.add(task)
        session.flush()

        apply_safe_slot_repairs_for_key(
            session,
            key,
            actor=actor,
            reason="phase_4_audit_summary_test",
        )
        session.flush()
        summary = _summary_row(session, key)
        task_events = session.exec(select(TaskEvent).where(TaskEvent.task_id == task.id)).all()
        system_events = session.exec(
            select(SystemEvent).where(SystemEvent.task_id == task.id)
        ).all()

    assert summary is not None
    assert summary.refreshed_at is not None
    assert stale_refreshed_at is None or summary.refreshed_at >= stale_refreshed_at
    assert any(_enum_value(event.event_type) == "INTEGRITY_REPAIR_APPLIED" for event in task_events)
    assert any(
        _enum_value(event.event_type) == "INTEGRITY_REPAIR_APPLIED" for event in system_events
    )


def test_read_resolver_and_planner_do_not_mutate_data(app_client) -> None:
    build_slot_repair_plan, _apply_safe_slot_repairs_for_key = _repair_api()
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-009",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        assignment_id = task.current_assignment_decision_id
        artifact_id = task.current_work_artifact_id
        artifact = session.get(TaskWorkArtifact, artifact_id)
        assert artifact is not None
        task.current_assignment_decision_id = None
        artifact.current_assignment_id = None
        session.add(task)
        session.add(artifact)
        session.flush()
        key = _key(case.id)
        before = session.execute(
            text(
                "SELECT current_assignment_decision_id, current_work_artifact_id "
                "FROM tasks WHERE id = :task_id"
            ),
            {"task_id": task.id},
        ).one()
        before_artifact = session.execute(
            text("SELECT current_assignment_id FROM task_work_artifacts WHERE id = :artifact_id"),
            {"artifact_id": artifact.id},
        ).one()

        resolve_slot(session, key)
        build_slot_repair_plan(session, key)
        session.flush()
        after = session.execute(
            text(
                "SELECT current_assignment_decision_id, current_work_artifact_id "
                "FROM tasks WHERE id = :task_id"
            ),
            {"task_id": task.id},
        ).one()
        after_artifact = session.execute(
            text("SELECT current_assignment_id FROM task_work_artifacts WHERE id = :artifact_id"),
            {"artifact_id": artifact.id},
        ).one()

    assert assignment_id is not None
    assert artifact_id is not None
    assert before == after
    assert before_artifact == after_artifact
