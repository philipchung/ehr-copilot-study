from __future__ import annotations

from datetime import UTC, datetime, timedelta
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
    StudyBlock,
    StudyRole,
    Task,
    TaskStatus,
    TaskWorkArtifact,
    User,
)
from study_app.services.secondary_workflow_lifecycle import SecondaryRoleSlotKey, resolve_slot
from study_app.services.secondary_workflow_lifecycle.repair_executor import (
    apply_safe_slot_repairs_for_key,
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
        patient_first_name="Repair",
        patient_last_name="Executor",
        procedure_date=datetime.now(UTC).date(),
        case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
        surgical_specialty="General Surgery",
        procedure_name="Repair Executor Test",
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


def _newer_duplicate_assignment(session, *, task: Task, reviewer: User) -> AssignmentDecision:
    artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
    assert artifact is not None
    duplicate = AssignmentDecision(
        case_id=task.case_id,
        role=task.role,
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


def _source_issues(session, key: SecondaryRoleSlotKey) -> set[str]:
    return {
        str(finding.context.get("source_issue")) for finding in resolve_slot(session, key).findings
    }


def test_duplicate_assignment_repair_clears_duplicate_and_derived_mismatch_findings(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-EXEC-001",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        keep_assignment_id = task.current_assignment_decision_id
        assert keep_assignment_id is not None
        _allow_duplicate_active_case_role(session)
        duplicate = _newer_duplicate_assignment(session, task=task, reviewer=reviewer)
        key = _key(case.id)

        before_issues = _source_issues(session, key)
        assert "duplicate_active_assignments_by_task" in before_issues
        assert "duplicate_active_assignments_by_case_role" in before_issues
        assert "current_assignment_mismatch" in before_issues

        summary = apply_safe_slot_repairs_for_key(
            session,
            key,
            reason="duplicate_derived_mismatch_test",
        )
        session.flush()
        session.refresh(duplicate)
        after_issues = _source_issues(session, key)

    assert summary.applied_action_kinds == ("supersede_duplicate_active_assignments",)
    assert duplicate.ownership_ended_at is not None
    assert duplicate.ownership_end_reason == AssignmentOwnershipEndReason.SUPERSEDED
    assert "duplicate_active_assignments_by_task" not in after_issues
    assert "duplicate_active_assignments_by_case_role" not in after_issues
    assert "current_assignment_mismatch" not in after_issues


def test_executor_raises_when_duplicate_action_covered_mismatch_remains(
    app_client,
    monkeypatch,
) -> None:
    from study_app.services.secondary_workflow_lifecycle import repair_executor

    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-EXEC-002",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        assert task.current_assignment_decision_id is not None
        _allow_duplicate_active_case_role(session)
        _newer_duplicate_assignment(session, task=task, reviewer=reviewer)
        key = _key(case.id)

        monkeypatch.setattr(
            repair_executor,
            "_remaining_source_issues",
            lambda _session, _key: ("current_assignment_mismatch",),
        )
        with pytest.raises(DomainConflictError, match="current_assignment_mismatch"):
            apply_safe_slot_repairs_for_key(
                session,
                key,
                reason="covered_mismatch_remaining_test",
            )
