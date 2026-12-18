from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import text
from sqlmodel import select
from study_app.cli import app as cli_app
from study_app.models import (
    AssignmentDecision,
    Case,
    CaseClassification,
    CaseStatus,
    RaterService,
    StudyBlock,
    StudyRole,
    SystemEvent,
    Task,
    TaskEvent,
    TaskStatus,
    TaskWorkArtifact,
    User,
)
from typer.testing import CliRunner

from .api_helpers import (
    _add_task_with_current_artifact,
    _ensure_current_assignment_artifact_for_task,
)


def _cli_json(output: str) -> dict:
    return json.loads(output[output.index("{") :])


def _user(session, username: str) -> User:
    return session.exec(select(User).where(User.username == username)).one()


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
        patient_last_name="Cli",
        procedure_date=datetime.now(UTC).date(),
        case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
        surgical_specialty="General Surgery",
        procedure_name="Repair CLI Test",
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


def _duplicate_active_assignment(
    session,
    *,
    task: Task,
    reviewer: User,
) -> AssignmentDecision:
    artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
    assert artifact is not None
    duplicate = AssignmentDecision(
        case_id=task.case_id,
        role=StudyRole.B,
        assigned_user_id=reviewer.id,
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        assignment_block_id=artifact.attribution_block_id,
        decided_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    session.add(duplicate)
    session.flush()
    return duplicate


def _case_with_missing_assignment_pointer(app) -> tuple[str, str, str]:
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-CLI-AUTO",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        assignment_id = task.current_assignment_decision_id
        assert assignment_id is not None
        task.current_assignment_decision_id = None
        session.add(task)
        session.commit()
        return str(case.id), str(task.id), str(assignment_id)


def test_repair_secondary_slot_dry_run_reports_plan_without_mutating(app_client) -> None:
    app, _client, settings = app_client
    case_id, task_id, assignment_id = _case_with_missing_assignment_pointer(app)

    result = CliRunner().invoke(
        cli_app,
        [
            "repair-secondary-slot",
            "--case-id",
            case_id,
            "--role",
            "B",
            "--database-url",
            settings.database_url,
        ],
    )

    assert result.exit_code == 0, result.output
    payload = _cli_json(result.output)
    assert payload["mode"] == "dry_run"
    assert payload["safe_to_apply_automatically"] is True
    assert payload["requires_confirmation"] is False
    assert "restore_task_assignment_pointer" in {action["kind"] for action in payload["actions"]}

    with app.state.session_factory() as session:
        task = session.get(Task, UUID(task_id))
        assignment = session.get(AssignmentDecision, UUID(assignment_id))
        assert task is not None
        assert assignment is not None
        assert task.current_assignment_decision_id is None
        assert assignment.ownership_ended_at is None


def test_repair_secondary_slot_apply_commits_safe_repair_and_audit_context(app_client) -> None:
    app, _client, settings = app_client
    _case_id, task_id, assignment_id = _case_with_missing_assignment_pointer(app)

    result = CliRunner().invoke(
        cli_app,
        [
            "repair-secondary-slot",
            "--task-id",
            task_id,
            "--apply",
            "--actor-username",
            "admin",
            "--reason",
            "phase_4_cli_test",
            "--database-url",
            settings.database_url,
        ],
    )

    assert result.exit_code == 0, result.output
    payload = _cli_json(result.output)
    assert payload["mode"] == "apply"
    assert payload["applied"]["applied_action_count"] == 1
    assert payload["applied"]["applied_action_kinds"] == ["restore_task_assignment_pointer"]

    with app.state.session_factory() as session:
        task = session.get(Task, UUID(task_id))
        assert task is not None
        assert str(task.current_assignment_decision_id) == assignment_id
        task_events = session.exec(select(TaskEvent).where(TaskEvent.task_id == task.id)).all()
        system_events = session.exec(
            select(SystemEvent).where(SystemEvent.task_id == task.id)
        ).all()

    assert any(event.payload_json.get("reason") == "phase_4_cli_test" for event in task_events)
    assert any(event.payload_json.get("reason") == "phase_4_cli_test" for event in system_events)


def test_repair_secondary_slot_apply_rejects_non_auto_plan_without_mutating(app_client) -> None:
    app, _client, settings = app_client
    with app.state.session_factory() as session:
        reviewer = _user(session, "rater2")
        case = _case(
            session,
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
            mrn="REPAIR-CLI-NON-AUTO",
        )
        task = _assigned_task(session, case=case, reviewer=reviewer)
        _allow_duplicate_active_case_role(session)
        duplicate = _duplicate_active_assignment(session, task=task, reviewer=reviewer)
        task.current_assignment_decision_id = None
        session.add(task)
        session.commit()
        case_id = str(case.id)
        task_id = str(task.id)
        duplicate_id = str(duplicate.id)

    result = CliRunner().invoke(
        cli_app,
        [
            "repair-secondary-slot",
            "--case-id",
            case_id,
            "--role",
            "B",
            "--apply",
            "--reason",
            "phase_4_cli_non_auto_test",
            "--database-url",
            settings.database_url,
        ],
    )

    assert result.exit_code == 1, result.output
    payload = _cli_json(result.output)
    assert payload["safe_to_apply_automatically"] is False
    assert payload["requires_confirmation"] is True
    assert "cannot be auto-applied" in payload["error"]

    with app.state.session_factory() as session:
        task = session.get(Task, UUID(task_id))
        duplicate = session.get(AssignmentDecision, UUID(duplicate_id))
        assert task is not None
        assert duplicate is not None
        assert task.current_assignment_decision_id is None
        assert duplicate.ownership_ended_at is None
