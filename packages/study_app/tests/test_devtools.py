from __future__ import annotations

import warnings
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import inspect
from sqlmodel import delete, select
from study_app.auth.security import hash_password, verify_password
from study_app.cli import app as cli_app
from study_app.config import build_settings
from study_app.db import create_engine_for_settings, create_session_factory
from study_app.models import (
    AssignmentDecision,
    AssignmentOwnershipEndReason,
    BackgroundJob,
    BlockPlanningDraft,
    BlockPreviewSnapshot,
    BlockStatus,
    Case,
    CaseParticipant,
    ExportRun,
    ExportRunStatus,
    JobStatus,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    SecondaryWorkflowQuerySummary,
    StudyBlock,
    StudyRole,
    SubsetDecision,
    SystemEvent,
    SystemEventType,
    Task,
    TaskDraft,
    TaskFinal,
    TaskStatus,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
    UserRole,
    UserRoleEligibility,
    UserRoleLink,
)
from study_app.services.admin.case_explorer import build_admin_cases_explorer_page
from study_app.services.admin.task_workspace.page import build_admin_task_workspace_live_page
from study_app.services.assignment_integrity import audit_secondary_release_integrity
from study_app.services.devtools_core import (
    _seed_task_attribution_block_id,
    chat_payload,
    manual_payload,
    materialize_seed_task_ownership,
    upsert_block,
    utility_payload,
)
from study_app.services.exports import export_configured_archives
from study_app.services.runtime_settings import get_or_create_runtime_settings
from study_app.services.study_sim_fixture import load_study_sim_fixture
from study_app.services.workflow_context import get_task_context
from study_app.services.workflow_payloads import validate_utility_questionnaire_result
from study_app.specialties import (
    CARDIOTHORACIC_VASCULAR_SURGERY,
    CUTANEOUS_RECONSTRUCTIVE_SURGERY,
    GENERAL_SURGERY,
    HEAD_NECK_SURGERY,
    NEUROSURGERY,
    ORTHOPEDIC_SURGERY_PODIATRY,
    PROCEDURAL_SERVICES_NORA,
    UROLOGIC_GYNECOLOGIC_SURGERY,
)
from study_app.sqltypes import sql_attr
from typer.testing import CliRunner

ALLOWED_SPECIALTIES = {
    GENERAL_SURGERY,
    ORTHOPEDIC_SURGERY_PODIATRY,
    NEUROSURGERY,
    CARDIOTHORACIC_VASCULAR_SURGERY,
    UROLOGIC_GYNECOLOGIC_SURGERY,
    HEAD_NECK_SURGERY,
    CUTANEOUS_RECONSTRUCTIVE_SURGERY,
    PROCEDURAL_SERVICES_NORA,
}


def test_study_sim_fixture_defines_seed_runtime_and_active_pool_contract() -> None:
    fixture = load_study_sim_fixture()

    assert fixture["active_secondary_review_pool"] == (
        "rater-a",
        "rater-b",
        "rater-c",
        "rater-d",
        "rater-e",
        "rater-f",
        "rater-g",
    )
    assert fixture["runtime_defaults"] == {
        "component_1_goal_cases": 12,
        "component_4_goal_cases": 12,
        "future_auto_created_blocks_intake_enabled": True,
    }


def test_seed_task_attribution_resolution_is_role_aware() -> None:
    case_id = uuid4()
    accrual_block_id = uuid4()
    active_block_id = uuid4()
    explicit_block_id = uuid4()
    assignment_block_id = uuid4()
    existing_artifact_block_id = uuid4()

    class FakeSession:
        def get(self, model, row_id):
            assert model is Case
            assert row_id == case_id
            return SimpleNamespace(
                id=case_id,
                accrual_block_id=accrual_block_id,
                block_id=active_block_id,
            )

    session = FakeSession()

    assert (
        _seed_task_attribution_block_id(
            session,
            task=SimpleNamespace(case_id=case_id, role=StudyRole.A),
        )
        == accrual_block_id
    )
    assert (
        _seed_task_attribution_block_id(
            session,
            task=SimpleNamespace(case_id=case_id, role=StudyRole.B),
        )
        == active_block_id
    )
    assert (
        _seed_task_attribution_block_id(
            session,
            task=SimpleNamespace(case_id=case_id, role=StudyRole.C),
            artifact=SimpleNamespace(attribution_block_id=existing_artifact_block_id),
        )
        == existing_artifact_block_id
    )
    assert (
        _seed_task_attribution_block_id(
            session,
            task=SimpleNamespace(case_id=case_id, role=StudyRole.D),
            assignment=SimpleNamespace(assignment_block_id=assignment_block_id),
            artifact=SimpleNamespace(attribution_block_id=existing_artifact_block_id),
        )
        == assignment_block_id
    )
    assert (
        _seed_task_attribution_block_id(
            session,
            task=SimpleNamespace(case_id=case_id, role=StudyRole.B),
            assignment=SimpleNamespace(assignment_block_id=assignment_block_id),
            attribution_block_id=explicit_block_id,
        )
        == explicit_block_id
    )


def test_seed_task_attribution_translates_domain_invariant_to_value_error() -> None:
    case_id = uuid4()

    class FakeSession:
        def get(self, model, row_id):
            assert model is Case
            assert row_id == case_id
            return SimpleNamespace(id=case_id, accrual_block_id=None, block_id=None)

    with pytest.raises(ValueError, match="Seed task work attribution requires a case block"):
        _seed_task_attribution_block_id(
            FakeSession(),
            task=SimpleNamespace(case_id=case_id, role=StudyRole.B),
        )


def _settings_for(tmp_path: Path, database_url: str):
    return build_settings(
        environment="test",
        database_url=database_url,
        exports_dir=tmp_path / "exports",
        backup_dir=tmp_path / "backups",
        password_salt="test-salt",
    )


def _counts(tmp_path: Path, database_url: str) -> tuple[int, int, int]:
    settings = _settings_for(tmp_path, database_url)
    engine = create_engine_for_settings(settings)
    session_factory = create_session_factory(engine)
    with session_factory() as session:
        return (
            len(session.exec(select(User)).all()),
            len(session.exec(select(StudyBlock)).all()),
            len(session.exec(select(Case)).all()),
        )


def _coerce_utc(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def test_upsert_block_updates_existing_intake_state(
    tmp_path: Path, postgres_database_factory
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("upsert_block_intake")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    settings = _settings_for(tmp_path, database_url)
    session_factory = create_session_factory(create_engine_for_settings(settings))
    start_at = datetime(2026, 5, 4, tzinfo=UTC)
    end_at = start_at + timedelta(days=7)
    with session_factory() as session:
        block = upsert_block(
            session,
            block_id="BLOCK-INTAKE",
            display_label="Block Intake",
            start_at=start_at,
            end_at=end_at,
            phase=BlockStatus.PHASE_1_ACTIVE,
            intake_enabled=True,
        )
        session.commit()
        block_id = block.id

        updated = upsert_block(
            session,
            block_id="BLOCK-INTAKE",
            display_label="Block Intake",
            start_at=start_at,
            end_at=end_at,
            phase=BlockStatus.PHASE_2_QUEUE,
            intake_enabled=False,
        )
        session.commit()

        assert updated.id == block_id
        assert updated.phase == BlockStatus.PHASE_2_QUEUE
        assert updated.intake_enabled is False


def _task_work_artifact_record(session, task: Task) -> TaskWorkArtifact:
    assert task.current_work_artifact_id is not None
    artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
    assert artifact is not None
    return artifact


def _seed_task_artifact_integrity_issues(session) -> list[str]:
    artifacts = {artifact.id: artifact for artifact in session.exec(select(TaskWorkArtifact)).all()}
    tasks = {task.id: task for task in session.exec(select(Task)).all()}
    assignments = {
        assignment.id: assignment for assignment in session.exec(select(AssignmentDecision)).all()
    }
    issues: list[str] = []

    for artifact in artifacts.values():
        task = tasks.get(artifact.task_id)
        if task is None:
            issues.append(f"artifact {artifact.id} references missing task {artifact.task_id}")
            continue
        if artifact.case_id != task.case_id:
            issues.append(f"artifact {artifact.id} case_id does not match task {task.id}")
        if artifact.role != task.role:
            issues.append(f"artifact {artifact.id} role does not match task {task.id}")

    for task in tasks.values():
        task_status = TaskStatus(str(task.status))
        if (
            task.assignee_user_id is not None
            and task_status == TaskStatus.TASK_LOCKED
            and task.current_work_artifact_id is None
        ):
            issues.append(f"locked task {task.id} is missing current artifact")
            continue
        if task.current_work_artifact_id is None:
            continue
        artifact = artifacts.get(task.current_work_artifact_id)
        if artifact is None:
            issues.append(f"task {task.id} references missing current artifact")
            continue
        if artifact.task_id != task.id:
            issues.append(f"task {task.id} current artifact belongs to task {artifact.task_id}")
        if task.assignee_user_id is not None and artifact.owner_user_id != task.assignee_user_id:
            issues.append(f"task {task.id} current artifact owner does not match assignee")

    for draft in session.exec(select(TaskDraft)).all():
        artifact = artifacts.get(draft.task_work_artifact_id)
        if artifact is None:
            issues.append(f"draft {draft.id} is missing task work artifact")
            continue
        if artifact.task_id != draft.task_id:
            issues.append(f"draft {draft.id} artifact task does not match draft task")
        if artifact.owner_user_id != draft.editor_user_id:
            issues.append(f"draft {draft.id} artifact owner does not match editor")

    for final in session.exec(select(TaskFinal)).all():
        artifact = artifacts.get(final.task_work_artifact_id)
        if artifact is None:
            issues.append(f"final {final.id} is missing task work artifact")
            continue
        if artifact.task_id != final.task_id:
            issues.append(f"final {final.id} artifact task does not match final task")
        if (
            artifact.owner_user_id != final.submitted_by_user_id
            and final.lock_reason != "admin_correction"
        ):
            issues.append(f"final {final.id} artifact owner does not match submitter")

    for assignment in assignments.values():
        artifact = artifacts.get(assignment.task_work_artifact_id)
        if artifact is None:
            issues.append(f"assignment {assignment.id} is missing task work artifact")
            continue
        if assignment.task_id is None:
            issues.append(f"assignment {assignment.id} is missing task_id")
        elif artifact.task_id != assignment.task_id:
            issues.append(f"assignment {assignment.id} artifact task does not match assignment")
        if artifact.case_id != assignment.case_id:
            issues.append(f"assignment {assignment.id} artifact case does not match assignment")
        if artifact.role != assignment.role:
            issues.append(f"assignment {assignment.id} artifact role does not match assignment")
        if artifact.owner_user_id != assignment.assigned_user_id:
            issues.append(f"assignment {assignment.id} artifact owner does not match assignee")

    return issues


def test_cli_migrate_creates_expected_tables(tmp_path: Path, postgres_database_factory) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("migrate")

    result = runner.invoke(cli_app, ["migrate", "--database-url", database_url])

    assert result.exit_code == 0, result.output
    settings = _settings_for(tmp_path, database_url)
    inspector = inspect(create_engine_for_settings(settings))
    table_names = set(inspector.get_table_names())
    assert "users" in table_names
    assert "study_blocks" in table_names
    assert "export_runs" in table_names
    assert "runtime_settings" in table_names
    assert "admin_notifications" in table_names
    assert "case_participants" in table_names
    assert "reviewer_assignment_concerns" in table_names


def test_cli_seed_dev_populates_demo_scenario(tmp_path: Path, postgres_database_factory) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("seed_dev")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    result = runner.invoke(
        cli_app,
        ["seed-dev", "--scenario", "dev", "--database-url", database_url],
    )

    assert result.exit_code == 0, result.output
    user_count, block_count, case_count = _counts(tmp_path, database_url)
    assert user_count >= 12
    assert block_count >= 4
    assert case_count >= 120
    settings = _settings_for(tmp_path, database_url)
    session_factory = create_session_factory(create_engine_for_settings(settings))
    with session_factory() as session:
        usernames = {user.username for user in session.exec(select(User)).all()}
        cases = session.exec(select(Case)).all()
        users = session.exec(select(User)).all()
        role_links = session.exec(select(UserRoleLink)).all()
        blocks = session.exec(select(StudyBlock)).all()
        query_summaries = session.exec(select(SecondaryWorkflowQuerySummary)).all()
        task_drafts = session.exec(select(TaskDraft)).all()
        task_finals = session.exec(select(TaskFinal)).all()
        active_participants = session.exec(
            select(CaseParticipant).where(sql_attr(CaseParticipant.removed_at).is_(None))
        ).all()
    expected_usernames = {
        "admin",
        "dual",
        "rater-a",
        "rater-b",
        "rater-c",
        "rater-d",
        "rater-e",
        "rater-f",
        "rater-g",
        "rater-h",
        "rater-i",
        "rater-j",
    }
    assert expected_usernames <= usernames
    assert cases
    assert query_summaries
    assert all(summary.refreshed_at is not None for summary in query_summaries)
    assert all(summary.summary_schema_version == 1 for summary in query_summaries)
    assert all(case.patient_first_name == "Demo" for case in cases)
    assert all(case.patient_mrn.startswith("DEMO") for case in cases)
    assert all(user.email and user.email.endswith("@example.org") for user in users)
    final_results = [
        validate_utility_questionnaire_result(final.questionnaire_json)
        for final in task_finals
        if "sections" in final.questionnaire_json
    ]
    assert final_results and all(result.is_valid for result in final_results)
    draft_results = [
        validate_utility_questionnaire_result(draft.questionnaire_json)
        for draft in task_drafts
        if "sections" in draft.questionnaire_json
    ]
    assert any(result.is_valid for result in draft_results)
    assert any(issue.code == "missing_grade" for result in draft_results for issue in result.issues)
    assert {case.surgical_specialty for case in cases} == ALLOWED_SPECIALTIES
    assert all((block.end_at - block.start_at).days == 7 for block in blocks)
    assert len(active_participants) >= len(cases)
    utility_questionnaires = [
        record.questionnaire_json
        for record in [*task_drafts, *task_finals]
        if isinstance(record.questionnaire_json, dict)
        and isinstance(record.questionnaire_json.get("sections"), list)
    ]
    assert utility_questionnaires
    assert any(
        any(section.get("rating") == "Harmful" for section in questionnaire["sections"])
        for questionnaire in utility_questionnaires
    )
    assert any(questionnaire.get("near_miss") is True for questionnaire in utility_questionnaires)
    assert {"Changed Plan", "Refined Plan", "Confirmed Plan"} <= {
        str(questionnaire.get("clinical_impact")) for questionnaire in utility_questionnaires
    }
    usernames_by_user_id = {user.id: user.username for user in users}
    roles_by_user_id: dict[object, set[UserRole]] = {}
    for role_link in role_links:
        roles_by_user_id.setdefault(role_link.user_id, set()).add(role_link.role)
    assert any(roles == {UserRole.ADMIN, UserRole.RATER} for roles in roles_by_user_id.values())
    dual_user_id = next(
        user_id for user_id, username in usernames_by_user_id.items() if username == "dual"
    )
    assert roles_by_user_id[dual_user_id] == {UserRole.ADMIN, UserRole.RATER}
    username_by_id = {user.id: user.username for user in users}
    owned_case_counts = Counter(
        (case.block_id, case.anes_a_user_id)
        for case in cases
        if username_by_id.get(case.anes_a_user_id) in expected_usernames - {"admin"}
    )
    tracked_raters = expected_usernames - {"admin"}
    for block in blocks:
        for username in tracked_raters:
            user_id = next(user.id for user in users if user.username == username)
            assert 2 <= owned_case_counts[(block.id, user_id)] <= 4
    assert "Demo logins:" in result.output
    assert "- dual / dual-pass" in result.output
    assert "- rater-a / rater-a-pass" in result.output
    assert "- rater-b / rater-b-pass" in result.output
    assert "- rater-j / rater-j-pass" in result.output


def test_cli_seed_dev_materializes_artifact_links_and_reassignment_fixture_shapes(
    tmp_path: Path,
    postgres_database_factory,
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("seed_dev_task_ownership_links")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    result = runner.invoke(
        cli_app,
        ["seed-dev", "--scenario", "dev", "--database-url", database_url],
    )
    assert result.exit_code == 0, result.output

    settings = _settings_for(tmp_path, database_url)
    session_factory = create_session_factory(create_engine_for_settings(settings))
    with session_factory() as session:
        artifacts = {
            artifact.id: artifact for artifact in session.exec(select(TaskWorkArtifact)).all()
        }
        tasks = session.exec(select(Task)).all()
        drafts = session.exec(select(TaskDraft)).all()
        finals = session.exec(select(TaskFinal)).all()
        assignments = session.exec(select(AssignmentDecision)).all()
        cases_by_id = {case.id: case for case in session.exec(select(Case)).all()}
        locked_reviewer_task = session.exec(
            select(Task).where(
                sql_attr(Task.role) != StudyRole.A,
                Task.status == TaskStatus.TASK_LOCKED,
                sql_attr(Task.assignee_user_id).is_not(None),
            )
        ).first()
        assert locked_reviewer_task is not None
        assert locked_reviewer_task.current_work_artifact_id is not None
        locked_reviewer_artifact = session.get(
            TaskWorkArtifact,
            locked_reviewer_task.current_work_artifact_id,
        )
        assert locked_reviewer_artifact is not None
        assert locked_reviewer_artifact.status in {
            TaskWorkArtifactStatus.SUBMITTED,
            TaskWorkArtifactStatus.LOCKED,
        }
        assert locked_reviewer_task.current_assignment_decision_id is None
        locked_reviewer = session.get(User, locked_reviewer_task.assignee_user_id)
        assert locked_reviewer is not None
        locked_context = get_task_context(
            session,
            task=locked_reviewer_task,
            viewer=locked_reviewer,
            is_admin=False,
        )
        assert locked_context.workflow.can_edit is False
        assert locked_context.current_work_artifact is not None
        assert locked_context.current_work_artifact.id == locked_reviewer_artifact.id

    assert artifacts
    tasks_by_id = {task.id: task for task in tasks}
    linked_tasks = [
        task
        for task in tasks
        if task.assignee_user_id is not None and task.current_work_artifact_id
    ]
    linked_drafts = [draft for draft in drafts if draft.task_work_artifact_id is not None]
    linked_finals = [final for final in finals if final.task_work_artifact_id is not None]
    linked_assignments = [
        assignment for assignment in assignments if assignment.task_work_artifact_id is not None
    ]
    terminal_reviewer_tasks = {
        task.id: (
            task.current_work_artifact_id,
            task.role,
            TaskWorkArtifactStatus(str(artifacts[task.current_work_artifact_id].status)),
        )
        for task in tasks
        if task.role != StudyRole.A
        and task.assignee_user_id is not None
        and task.status == TaskStatus.TASK_LOCKED
        and task.current_work_artifact_id is not None
        and TaskWorkArtifactStatus(str(artifacts[task.current_work_artifact_id].status))
        in {TaskWorkArtifactStatus.SUBMITTED, TaskWorkArtifactStatus.LOCKED}
    }
    assert {StudyRole.B, StudyRole.C, StudyRole.D} <= {
        role for _, role, _ in terminal_reviewer_tasks.values()
    }
    assert all(
        tasks_by_id[task_id].current_assignment_decision_id is None
        for task_id in terminal_reviewer_tasks
    )
    assert all(
        artifacts[artifact_id].current_assignment_id is None
        for artifact_id, _, _ in terminal_reviewer_tasks.values()
    )

    assert linked_tasks
    assert linked_drafts
    assert linked_finals
    assert linked_assignments
    assert all(draft.task_work_artifact_id is not None for draft in drafts)
    assert all(final.task_work_artifact_id is not None for final in finals)
    assert all(assignment.task_work_artifact_id is not None for assignment in assignments)
    assert all(task.current_work_artifact_id in artifacts for task in linked_tasks)
    assert all(draft.task_work_artifact_id in artifacts for draft in linked_drafts)
    assert all(final.task_work_artifact_id in artifacts for final in linked_finals)
    assert all(assignment.task_work_artifact_id in artifacts for assignment in linked_assignments)
    assert all(
        artifacts[draft.task_work_artifact_id].owner_user_id == draft.editor_user_id
        for draft in linked_drafts
    )
    assert all(
        artifacts[final.task_work_artifact_id].task_id == final.task_id for final in linked_finals
    )
    assert all(
        artifacts[final.task_work_artifact_id].owner_user_id == final.submitted_by_user_id
        or final.lock_reason == "admin_correction"
        for final in linked_finals
    )
    assert all(
        artifacts[assignment.task_work_artifact_id].owner_user_id == assignment.assigned_user_id
        for assignment in linked_assignments
    )
    case_by_procedure = {case.procedure_name: case for case in cases_by_id.values()}
    task_by_case_role = {(task.case_id, task.role): task for task in tasks}
    assignments_by_case_role: dict[tuple[object, StudyRole], list[AssignmentDecision]] = {}
    for assignment in assignments:
        assignments_by_case_role.setdefault((assignment.case_id, assignment.role), []).append(
            assignment
        )

    different_rater_case = case_by_procedure["Cholecystectomy"]
    different_rater_assignments = sorted(
        assignments_by_case_role[(different_rater_case.id, StudyRole.B)],
        key=lambda assignment: _coerce_utc(assignment.decided_at),
    )
    different_rater_task = task_by_case_role[(different_rater_case.id, StudyRole.B)]
    assert len(different_rater_assignments) == 2
    assert len({assignment.assigned_user_id for assignment in different_rater_assignments}) == 2
    assert different_rater_assignments[0].released_at is not None
    assert different_rater_assignments[1].released_at is None
    assert different_rater_task.assignee_user_id == different_rater_assignments[1].assigned_user_id
    assert different_rater_task.assignee_user_id != different_rater_assignments[0].assigned_user_id
    assert different_rater_task.current_assignment_decision_id == different_rater_assignments[1].id
    assert (
        different_rater_task.current_work_artifact_id
        == different_rater_assignments[1].task_work_artifact_id
    )
    assert (
        different_rater_assignments[0].task_work_artifact_id
        != different_rater_task.current_work_artifact_id
    )
    assert (
        artifacts[different_rater_assignments[0].task_work_artifact_id].status
        == TaskWorkArtifactStatus.RELEASED
    )

    same_rater_case = case_by_procedure["Microlaryngoscopy"]
    same_rater_assignments = sorted(
        assignments_by_case_role[(same_rater_case.id, StudyRole.B)],
        key=lambda assignment: _coerce_utc(assignment.decided_at),
    )
    same_rater_task = task_by_case_role[(same_rater_case.id, StudyRole.B)]
    assert len(same_rater_assignments) == 2
    assert len({assignment.assigned_user_id for assignment in same_rater_assignments}) == 1
    assert same_rater_assignments[0].released_at is not None
    assert same_rater_assignments[1].released_at is None
    assert (
        same_rater_assignments[0].task_work_artifact_id
        == same_rater_assignments[1].task_work_artifact_id
    )
    assert same_rater_task.assignee_user_id == same_rater_assignments[-1].assigned_user_id
    assert same_rater_task.current_assignment_decision_id == same_rater_assignments[-1].id
    assert (
        same_rater_task.current_work_artifact_id == same_rater_assignments[-1].task_work_artifact_id
    )
    assert (
        artifacts[same_rater_task.current_work_artifact_id].status == TaskWorkArtifactStatus.ACTIVE
    )

    with session_factory() as session:
        for task_id, (_, _, original_status) in terminal_reviewer_tasks.items():
            task = session.get(Task, task_id)
            assert task is not None
            artifact = _task_work_artifact_record(session, task)
            materialize_seed_task_ownership(
                session,
                task=task,
                ownership_ended_at=artifact.locked_at or artifact.submitted_at,
                ownership_end_reason=AssignmentOwnershipEndReason(original_status.value),
            )
        session.commit()

    with session_factory() as session:
        for task_id, (artifact_id, role, original_status) in terminal_reviewer_tasks.items():
            refreshed_task = session.get(Task, task_id)
            assert refreshed_task is not None
            assert refreshed_task.role == role
            assert refreshed_task.current_assignment_decision_id is None
            assert refreshed_task.current_work_artifact_id == artifact_id
            refreshed_artifact = session.get(TaskWorkArtifact, artifact_id)
            assert refreshed_artifact is not None
            assert refreshed_artifact.current_assignment_id is None
            refreshed_status = TaskWorkArtifactStatus(str(refreshed_artifact.status))
            assert refreshed_status == original_status
            assert refreshed_status != TaskWorkArtifactStatus.ACTIVE


def test_cli_seed_dev_passes_task_artifact_integrity_audit(
    tmp_path: Path,
    postgres_database_factory,
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("seed_dev_task_artifact_integrity")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    result = runner.invoke(
        cli_app,
        ["seed-dev", "--scenario", "dev", "--database-url", database_url],
    )
    assert result.exit_code == 0, result.output

    settings = _settings_for(tmp_path, database_url)
    session_factory = create_session_factory(create_engine_for_settings(settings))
    with session_factory() as session:
        issues = _seed_task_artifact_integrity_issues(session)
        release_issues = audit_secondary_release_integrity(session)

    assert issues == []
    assert release_issues == []


def test_cli_seed_e2e_populates_subset_and_assignment_surfaces(
    tmp_path: Path, postgres_database_factory
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("seed_e2e")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    result = runner.invoke(
        cli_app,
        ["seed-dev", "--scenario", "e2e", "--database-url", database_url],
    )

    assert result.exit_code == 0, result.output
    user_count, block_count, case_count = _counts(tmp_path, database_url)
    assert user_count >= 12
    assert block_count >= 4
    assert case_count >= 14
    settings = _settings_for(tmp_path, database_url)
    session_factory = create_session_factory(create_engine_for_settings(settings))
    with session_factory() as session:
        blocks_by_label = {
            block.display_label: block for block in session.exec(select(StudyBlock)).all()
        }
        cases = session.exec(select(Case)).all()
        query_summaries = session.exec(select(SecondaryWorkflowQuerySummary)).all()
        release_issues = audit_secondary_release_integrity(session)
        active_participants = session.exec(
            select(CaseParticipant).where(sql_attr(CaseParticipant.removed_at).is_(None))
        ).all()
        pending_challenge = session.exec(
            select(ReviewerAssignmentConcern)
            .join(Case, sql_attr(ReviewerAssignmentConcern.case_id) == sql_attr(Case.id))
            .where(Case.procedure_name == "Open Reduction Internal Fixation")
        ).one()
        escalated_challenge = session.exec(
            select(ReviewerAssignmentConcern)
            .join(Case, sql_attr(ReviewerAssignmentConcern.case_id) == sql_attr(Case.id))
            .where(Case.procedure_name == "Lumbar Fusion")
        ).one()
        protocol_deviation_events = session.exec(
            select(SystemEvent)
            .join(Case, sql_attr(SystemEvent.case_id) == sql_attr(Case.id))
            .where(
                Case.procedure_name == "Whipple Procedure",
                SystemEvent.event_type == SystemEventType.PROTOCOL_DEVIATION_RECORDED,
            )
        ).all()
    assert blocks_by_label["Block 1"].phase == BlockStatus.COMPLETE
    assert blocks_by_label["Block 1"].intake_enabled is False
    assert blocks_by_label["Block 2"].phase == BlockStatus.PHASE_2_ACTIVE
    assert blocks_by_label["Block 2"].intake_enabled is False
    assert blocks_by_label["Block 3"].phase == BlockStatus.PHASE_2_QUEUE
    assert blocks_by_label["Block 3"].intake_enabled is False
    assert blocks_by_label["Block 4"].phase == BlockStatus.PHASE_1_ACTIVE
    assert blocks_by_label["Block 4"].intake_enabled is True
    assert {case.surgical_specialty for case in cases} == ALLOWED_SPECIALTIES
    assert query_summaries
    assert all(summary.refreshed_at is not None for summary in query_summaries)
    assert all(summary.summary_schema_version == 1 for summary in query_summaries)
    assert release_issues == []
    case_by_mrn = {case.patient_mrn: case for case in cases}
    assert case_by_mrn["DEMO0001"].procedure_name == "Total Hip Arthroplasty"
    assert case_by_mrn["DEMO0001"].surgical_specialty == ORTHOPEDIC_SURGERY_PODIATRY
    assert case_by_mrn["DEMO0002"].procedure_name == "Mechanical Thrombectomy"
    assert case_by_mrn["DEMO0002"].surgical_specialty == PROCEDURAL_SERVICES_NORA
    assert case_by_mrn["DEMO3001"].procedure_name == "TEVAR"
    assert case_by_mrn["DEMO3001"].surgical_specialty == CARDIOTHORACIC_VASCULAR_SURGERY
    assert case_by_mrn["DEMO3003"].procedure_name == "Robotic Hysterectomy"
    assert case_by_mrn["DEMO3003"].surgical_specialty == UROLOGIC_GYNECOLOGIC_SURGERY
    assert len(active_participants) >= case_count
    assert pending_challenge.status == ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE
    assert escalated_challenge.status == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN
    assert protocol_deviation_events


def test_devtools_payloads_encode_case_specific_differences() -> None:
    thrombectomy_manual = manual_payload(
        "Meaningful Thrombectomy",
        procedure_name="Mechanical Thrombectomy",
        specialty=PROCEDURAL_SERVICES_NORA,
    )
    thrombectomy_chat_raw, thrombectomy_chat = chat_payload(
        "Meaningful Thrombectomy",
        procedure_name="Mechanical Thrombectomy",
        specialty=PROCEDURAL_SERVICES_NORA,
    )
    thrombectomy_utility = utility_payload(
        "Meaningful Thrombectomy",
        procedure_name="Mechanical Thrombectomy",
        specialty=PROCEDURAL_SERVICES_NORA,
    )

    thrombectomy_manual_sections = {
        section["key"]: section["entry"]["value"] for section in thrombectomy_manual["sections"]
    }
    thrombectomy_chat_sections = {
        section["key"]: section["entry"]["value"] for section in thrombectomy_chat["sections"]
    }
    thrombectomy_utility_sections = {
        section["key"]: section for section in thrombectomy_utility["sections"]
    }

    assert thrombectomy_chat["raw_text"] == thrombectomy_chat_raw
    assert (
        thrombectomy_manual_sections["recent_events"] != thrombectomy_chat_sections["recent_events"]
    )
    assert "last-known-well" in thrombectomy_chat_sections["recent_events"].lower()
    assert "protecting the airway on room air" in thrombectomy_chat_sections["airway"].lower()
    assert thrombectomy_utility_sections["airway"]["rating"] == "Harmful"
    assert thrombectomy_utility["near_miss"] is True
    assert thrombectomy_utility["clinical_impact"] == "Changed Plan"

    tevar_utility = utility_payload(
        "Meaningful TEVAR",
        procedure_name="TEVAR",
        specialty=CARDIOTHORACIC_VASCULAR_SURGERY,
    )
    tevar_sections = {section["key"]: section for section in tevar_utility["sections"]}
    assert tevar_sections["medications"]["rating"] == "Harmful"
    assert tevar_utility["near_miss"] is True
    assert tevar_utility["clinical_impact"] == "Changed Plan"

    arthroplasty_utility = utility_payload(
        "Meaningful Arthroplasty",
        procedure_name="Total Hip Arthroplasty",
        specialty=ORTHOPEDIC_SURGERY_PODIATRY,
    )
    arthroplasty_sections = {
        section["key"]: section for section in arthroplasty_utility["sections"]
    }
    assert arthroplasty_sections["red_flags"]["rating"] == "Helpful"
    assert arthroplasty_sections["past_surgical_history"]["rating"] == "Not Helpful"
    assert arthroplasty_utility["near_miss"] is False
    assert arthroplasty_utility["clinical_impact"] == "Refined Plan"

    parathyroid_manual = manual_payload(
        "Meaningful Parathyroidectomy",
        procedure_name="Parathyroidectomy",
        specialty=HEAD_NECK_SURGERY,
    )
    _, parathyroid_chat = chat_payload(
        "Meaningful Parathyroidectomy",
        procedure_name="Parathyroidectomy",
        specialty=HEAD_NECK_SURGERY,
    )
    parathyroid_utility = utility_payload(
        "Meaningful Parathyroidectomy",
        procedure_name="Parathyroidectomy",
        specialty=HEAD_NECK_SURGERY,
    )
    parathyroid_manual_sections = {
        section["key"]: section["entry"]["value"] for section in parathyroid_manual["sections"]
    }
    parathyroid_chat_sections = {
        section["key"]: section["entry"]["value"] for section in parathyroid_chat["sections"]
    }
    parathyroid_utility_sections = {
        section["key"]: section for section in parathyroid_utility["sections"]
    }
    assert all(
        parathyroid_manual_sections[key] != parathyroid_chat_sections[key]
        for key in parathyroid_manual_sections
    )
    assert "primary hyperparathyroidism" in parathyroid_chat_sections["indication"]
    assert (
        "prior left hemithyroidectomy" in parathyroid_chat_sections["past_surgical_history"].lower()
    )
    assert parathyroid_utility_sections["labs"]["rating"] == "Helpful"
    assert parathyroid_utility_sections["social_history"]["rating"] == "Not Helpful"
    assert all(
        len(section["rationale"]["value"]) <= 70
        for section in parathyroid_utility_sections.values()
    )


def test_cli_seed_dev_users_refreshes_demo_accounts_without_reset(
    tmp_path: Path, postgres_database_factory
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("seed_dev_users")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    assert (
        runner.invoke(
            cli_app,
            ["seed-dev", "--scenario", "dev", "--database-url", database_url],
        ).exit_code
        == 0
    )

    settings = _settings_for(tmp_path, database_url)
    cli_settings = build_settings(database_url=database_url, load_env_file=True)
    session_factory = create_session_factory(create_engine_for_settings(settings))
    with session_factory() as session:
        case_count_before = len(session.exec(select(Case)).all())
        dual_user = session.exec(select(User).where(User.username == "dual")).one()
        dual_user.display_name = "Outdated Dual User"
        dual_user.password_hash = hash_password("not-the-demo-password", settings=cli_settings)
        dual_user.force_password_reset = False
        dual_user.is_active = False
        session.add(dual_user)

        legacy_user = User(
            username="rater_a",
            email="legacy-rater-a@example.test",
            display_name="Legacy Avery",
            password_hash=hash_password("legacy-pass", settings=settings),
            force_password_reset=False,
            is_active=True,
        )
        stale_user = User(
            username="rater-b2",
            email="stale-rater-b2@example.test",
            display_name="Stale Rater B2",
            password_hash=hash_password("stale-pass", settings=settings),
            force_password_reset=False,
            is_active=True,
        )
        session.add(legacy_user)
        session.add(stale_user)
        session.flush()
        session.add(UserRoleLink(user_id=legacy_user.id, role=UserRole.RATER))
        session.add(UserRoleEligibility(user_id=legacy_user.id, active_secondary_review_pool=True))
        session.add(UserRoleLink(user_id=stale_user.id, role=UserRole.RATER))
        session.add(UserRoleEligibility(user_id=stale_user.id, active_secondary_review_pool=True))
        session.commit()

    result = runner.invoke(cli_app, ["seed-dev-users", "--database-url", database_url])

    assert result.exit_code == 0, result.output
    assert "Seeded 12 demo users." in result.output
    assert "- dual / dual-pass" in result.output
    assert "- rater-a / rater-a-pass" in result.output
    with session_factory() as session:
        dual_user = session.exec(select(User).where(User.username == "dual")).one()
        users = session.exec(select(User)).all()
        role_links = session.exec(select(UserRoleLink)).all()
        eligibilities = session.exec(select(UserRoleEligibility)).all()
        case_count_after = len(session.exec(select(Case)).all())
        runtime = get_or_create_runtime_settings(session, settings=settings)

    assert dual_user.display_name == "Priya Shah"
    assert dual_user.is_active is True
    assert dual_user.force_password_reset is False
    assert verify_password("not-the-demo-password", dual_user.password_hash, settings=cli_settings)
    assert not verify_password("dual-pass", dual_user.password_hash, settings=cli_settings)
    assert case_count_after == case_count_before
    assert "rater_a" not in {user.username for user in users}
    assert "rater-b2" not in {user.username for user in users}
    assert "rater-a" in {user.username for user in users}
    roles_by_username = {
        user.username: {role_link.role for role_link in role_links if role_link.user_id == user.id}
        for user in users
    }
    assert roles_by_username["dual"] == {UserRole.ADMIN, UserRole.RATER}
    eligibility_by_username = {
        user.username: next(
            eligibility.active_secondary_review_pool
            for eligibility in eligibilities
            if eligibility.user_id == user.id
        )
        for user in users
    }
    assert eligibility_by_username["admin"] is False
    assert eligibility_by_username["dual"] is True
    assert eligibility_by_username["rater-a"] is True
    assert runtime.future_auto_created_blocks_intake_enabled is True


def test_cli_seed_dev_users_from_custom_users_file(
    tmp_path: Path, postgres_database_factory
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("seed_custom_users")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    users_file = tmp_path / "users.dev.toml"
    users_file.write_text(
        "\n".join(
            [
                "[[users]]",
                'username = "study-admin"',
                'email = "study-admin@example.test"',
                'password = "study-admin-pass"',
                'display_name = "Study Admin"',
                'roles = ["ADMIN"]',
                "force_password_reset = true",
                "",
                "[[users]]",
                'username = "anes-rater-1"',
                'email = "anes-rater-1@example.test"',
                'password = "anes-rater-1-pass"',
                "force_password_reset = true",
                "",
                "[[users]]",
                'username = "dual-user"',
                'email = "dual-user@example.test"',
                'password = "dual-user-pass"',
                'display_name = "Dual User"',
                'roles = ["ADMIN", "RATER"]',
                "active_secondary_review_pool = true",
                "force_password_reset = false",
            ]
        )
        + "\n"
    )

    result = runner.invoke(
        cli_app,
        ["seed-dev-users", "--users-file", str(users_file), "--database-url", database_url],
    )

    assert result.exit_code == 0, result.output
    assert f"Seeded 3 custom users from {users_file}." in result.output
    assert "- study-admin / study-admin-pass" in result.output
    assert "- anes-rater-1 / anes-rater-1-pass" in result.output
    assert "- dual-user / dual-user-pass" in result.output

    settings = _settings_for(tmp_path, database_url)
    cli_settings = build_settings(database_url=database_url, load_env_file=True)
    session_factory = create_session_factory(create_engine_for_settings(settings))
    with session_factory() as session:
        users = session.exec(select(User)).all()
        role_links = session.exec(select(UserRoleLink)).all()
        eligibilities = session.exec(select(UserRoleEligibility)).all()
        runtime = get_or_create_runtime_settings(session, settings=settings)

    assert {user.username for user in users} == {"study-admin", "anes-rater-1", "dual-user"}
    users_by_username = {user.username: user for user in users}
    roles_by_username = {
        user.username: {role_link.role for role_link in role_links if role_link.user_id == user.id}
        for user in users
    }
    eligibility_by_username = {
        user.username: next(
            eligibility.active_secondary_review_pool
            for eligibility in eligibilities
            if eligibility.user_id == user.id
        )
        for user in users
    }

    assert users_by_username["study-admin"].display_name == "Study Admin"
    assert users_by_username["anes-rater-1"].display_name == "Anes Rater 1"
    assert verify_password(
        "anes-rater-1-pass",
        users_by_username["anes-rater-1"].password_hash,
        settings=cli_settings,
    )
    assert users_by_username["study-admin"].force_password_reset is True
    assert users_by_username["anes-rater-1"].force_password_reset is True
    assert users_by_username["dual-user"].force_password_reset is False
    assert roles_by_username["study-admin"] == {UserRole.ADMIN}
    assert roles_by_username["anes-rater-1"] == {UserRole.RATER}
    assert roles_by_username["dual-user"] == {UserRole.ADMIN, UserRole.RATER}
    assert eligibility_by_username["study-admin"] is False
    assert eligibility_by_username["anes-rater-1"] is True
    assert eligibility_by_username["dual-user"] is True
    assert runtime.future_auto_created_blocks_intake_enabled is True

    with session_factory() as session:
        dual_user = session.exec(select(User).where(User.username == "dual-user")).one()
        dual_user.email = "old-dual-user@example.test"
        dual_user.display_name = "Old Dual User"
        dual_user.password_hash = hash_password("changed-dual-user-pass", settings=cli_settings)
        dual_user.force_password_reset = False
        dual_user.is_active = False
        session.add(dual_user)
        session.exec(delete(UserRoleLink).where(UserRoleLink.user_id == dual_user.id))
        session.add(UserRoleLink(user_id=dual_user.id, role=UserRole.ADMIN))
        session.commit()

    result = runner.invoke(
        cli_app,
        ["seed-dev-users", "--users-file", str(users_file), "--database-url", database_url],
    )

    assert result.exit_code == 0, result.output
    with session_factory() as session:
        users = session.exec(select(User)).all()
        role_links = session.exec(select(UserRoleLink)).all()
        users_by_username = {user.username: user for user in users}
        roles_by_username = {
            user.username: {
                role_link.role for role_link in role_links if role_link.user_id == user.id
            }
            for user in users
        }

    assert users_by_username["dual-user"].email == "dual-user@example.test"
    assert users_by_username["dual-user"].display_name == "Dual User"
    assert users_by_username["dual-user"].is_active is True
    assert users_by_username["dual-user"].force_password_reset is False
    assert verify_password(
        "changed-dual-user-pass",
        users_by_username["dual-user"].password_hash,
        settings=cli_settings,
    )
    assert not verify_password(
        "dual-user-pass",
        users_by_username["dual-user"].password_hash,
        settings=cli_settings,
    )
    assert users_by_username["study-admin"].force_password_reset is True
    assert verify_password(
        "study-admin-pass",
        users_by_username["study-admin"].password_hash,
        settings=cli_settings,
    )
    assert roles_by_username["dual-user"] == {UserRole.ADMIN, UserRole.RATER}


def test_cli_seed_study_sim_populates_empty_simulation_scenario(
    tmp_path: Path, postgres_database_factory
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("seed_study_sim")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    result = runner.invoke(
        cli_app,
        ["seed-dev", "--scenario", "study_sim", "--database-url", database_url],
    )

    assert result.exit_code == 0, result.output
    user_count, block_count, case_count = _counts(tmp_path, database_url)
    assert user_count >= 12
    assert block_count == 1
    assert case_count == 0

    settings = _settings_for(tmp_path, database_url)
    session_factory = create_session_factory(create_engine_for_settings(settings))
    with session_factory() as session:
        blocks = session.exec(select(StudyBlock)).all()
        assignments = session.exec(select(AssignmentDecision)).all()
        previews = session.exec(select(BlockPreviewSnapshot)).all()
        drafts = session.exec(select(BlockPlanningDraft)).all()
        eligibilities = session.exec(select(UserRoleEligibility)).all()
        users = session.exec(select(User)).all()
        runtime = get_or_create_runtime_settings(session, settings=settings)

    assert len(blocks) == 1
    assert blocks[0].phase == "phase_1_active"
    assert assignments == []
    assert previews == []
    assert drafts == []
    assert runtime.component_1_goal_cases == 12
    assert runtime.component_4_goal_cases == 12
    assert runtime.future_auto_created_blocks_intake_enabled is True

    eligibility_by_user_id = {
        row.user_id: row.active_secondary_review_pool for row in eligibilities
    }
    username_by_id = {user.id: user.username for user in users}
    active_pool = {
        username_by_id[user_id] for user_id, active in eligibility_by_user_id.items() if active
    }
    assert active_pool == {
        "rater-a",
        "rater-b",
        "rater-c",
        "rater-d",
        "rater-e",
        "rater-f",
        "rater-g",
    }


def test_cli_seed_dev_serializes_read_models_without_task_step_warnings(
    tmp_path: Path, postgres_database_factory
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("seed_dev_serialization")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    result = runner.invoke(
        cli_app,
        ["seed-dev", "--scenario", "dev", "--database-url", database_url],
    )
    assert result.exit_code == 0, result.output

    settings = _settings_for(tmp_path, database_url)
    session_factory = create_session_factory(create_engine_for_settings(settings))
    with session_factory() as session:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            build_admin_cases_explorer_page(session, page=1, page_size=25).model_dump(mode="json")
            build_admin_task_workspace_live_page(
                session,
                page=1,
                page_size=25,
            ).model_dump(mode="json")

    warning_messages = [str(warning.message) for warning in caught]
    assert not any(
        "Pydantic serializer warnings" in message
        or "PydanticSerializationUnexpectedValue" in message
        for message in warning_messages
    ), warning_messages


def test_cli_seed_dev_preserves_case_creation_before_subset_selection(
    tmp_path: Path, postgres_database_factory
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("seed_dev_case_timeline_order")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    result = runner.invoke(
        cli_app,
        ["seed-dev", "--scenario", "dev", "--database-url", database_url],
    )
    assert result.exit_code == 0, result.output

    settings = _settings_for(tmp_path, database_url)
    session_factory = create_session_factory(create_engine_for_settings(settings))
    with session_factory() as session:
        subset_cases = session.exec(select(Case).where(Case.subset_locked_at.is_not(None))).all()
        subset_decisions_by_case_id = {
            decision.case_id: decision for decision in session.exec(select(SubsetDecision)).all()
        }

    assert subset_cases
    assert set(subset_decisions_by_case_id) >= {case.id for case in subset_cases}
    assert all(
        _coerce_utc(case.created_at) <= _coerce_utc(case.subset_locked_at) for case in subset_cases
    )
    assert all(
        _coerce_utc(case.index_accrued_at) <= _coerce_utc(case.subset_locked_at)
        for case in subset_cases
    )
    assert all(
        subset_decisions_by_case_id[case.id].selected == case.subset_selected
        and _coerce_utc(subset_decisions_by_case_id[case.id].decided_at)
        == _coerce_utc(case.subset_locked_at)
        for case in subset_cases
    )


def test_cli_seed_dev_aligns_subset_and_updated_plan_timestamps(
    tmp_path: Path,
    postgres_database_factory,
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("seed_dev_subset_workflow_timestamps")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    result = runner.invoke(
        cli_app,
        ["seed-dev", "--scenario", "dev", "--database-url", database_url],
    )
    assert result.exit_code == 0, result.output

    settings = _settings_for(tmp_path, database_url)
    session_factory = create_session_factory(create_engine_for_settings(settings))
    with session_factory() as session:
        subset_cases = session.exec(select(Case).where(Case.subset_locked_at.is_not(None))).all()
        anes_a_by_case_id = {
            task.case_id: (task, _task_work_artifact_record(session, task))
            for task in session.exec(select(Task).where(Task.role == StudyRole.A)).all()
            if task.current_work_artifact_id is not None
        }

    assert subset_cases
    for case in subset_cases:
        task_and_artifact = anes_a_by_case_id.get(case.id)
        assert task_and_artifact is not None
        _task, artifact = task_and_artifact
        assert artifact.chat_ehr_chart_review_completed_at is not None
        assert _coerce_utc(artifact.chat_ehr_chart_review_completed_at) == _coerce_utc(
            case.subset_locked_at
        )
        if case.subset_selected:
            assert artifact.updated_plan_completed_at is not None
            assert _coerce_utc(artifact.updated_plan_completed_at) >= _coerce_utc(
                case.subset_locked_at
            )
        else:
            assert artifact.updated_plan_completed_at is None


def test_cli_seed_dev_hard_cutover_replaces_legacy_demo_usernames(
    tmp_path: Path, postgres_database_factory
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("seed_dev_hard_cutover")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    settings = _settings_for(tmp_path, database_url)
    session_factory = create_session_factory(create_engine_for_settings(settings))
    with session_factory() as session:
        legacy_user = User(
            username="rater_a",
            email="legacy-demo-rater-a@example.test",
            display_name="Legacy Demo Rater A",
            password_hash=hash_password("legacy-password", settings=settings),
            force_password_reset=False,
        )
        session.add(legacy_user)
        session.flush()
        session.add(UserRoleLink(user_id=legacy_user.id, role=UserRole.RATER))
        session.add(UserRoleEligibility(user_id=legacy_user.id))
        stale_rater_b2 = User(
            username="rater-b2",
            email="stale-demo-rater-b2@example.test",
            display_name="Stale Demo Rater B2",
            password_hash=hash_password("legacy-rater-b2-password", settings=settings),
            force_password_reset=False,
        )
        session.add(stale_rater_b2)
        session.flush()
        session.add(UserRoleLink(user_id=stale_rater_b2.id, role=UserRole.RATER))
        session.add(UserRoleEligibility(user_id=stale_rater_b2.id))
        session.commit()

    result = runner.invoke(
        cli_app,
        ["seed-dev", "--scenario", "dev", "--database-url", database_url],
    )

    assert result.exit_code == 0, result.output
    with session_factory() as session:
        usernames = {user.username for user in session.exec(select(User)).all()}
    assert "rater_a" not in usernames
    assert "rater-a" in usernames
    assert "rater-b2" not in usernames
    assert "dual" in usernames


def test_cli_reset_dev_full_wipe_reruns_schema(tmp_path: Path, postgres_database_factory) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("reset_full")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    assert runner.invoke(cli_app, ["seed-dev", "--database-url", database_url]).exit_code == 0

    result = runner.invoke(cli_app, ["reset-dev", "--yes", "--database-url", database_url])

    assert result.exit_code == 0, result.output
    user_count, block_count, case_count = _counts(tmp_path, database_url)
    assert user_count == 0
    assert block_count == 0
    assert case_count == 0


def test_cli_reset_dev_keep_users_preserves_accounts(
    tmp_path: Path, postgres_database_factory
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("reset_keep_users")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    assert runner.invoke(cli_app, ["seed-dev", "--database-url", database_url]).exit_code == 0

    result = runner.invoke(
        cli_app,
        ["reset-dev", "--yes", "--keep-users", "--database-url", database_url],
    )

    assert result.exit_code == 0, result.output
    user_count, block_count, case_count = _counts(tmp_path, database_url)
    assert user_count >= 6
    assert block_count == 0
    assert case_count == 0


def test_cli_reset_dev_keep_blocks_preserves_blocks(
    tmp_path: Path, postgres_database_factory
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("reset_keep_blocks")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    assert runner.invoke(cli_app, ["seed-dev", "--database-url", database_url]).exit_code == 0

    result = runner.invoke(
        cli_app,
        ["reset-dev", "--yes", "--keep-blocks", "--database-url", database_url],
    )

    assert result.exit_code == 0, result.output
    user_count, block_count, case_count = _counts(tmp_path, database_url)
    assert user_count == 0
    assert block_count >= 2
    assert case_count == 0


def test_cli_refresh_dev_preserves_existing_data_by_default(
    tmp_path: Path, postgres_database_factory
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("refresh_keep_data")

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    assert runner.invoke(cli_app, ["seed-dev", "--database-url", database_url]).exit_code == 0
    counts_before = _counts(tmp_path, database_url)

    result = runner.invoke(cli_app, ["refresh-dev", "--database-url", database_url])

    assert result.exit_code == 0, result.output
    assert "Development database refreshed while preserving existing data." in result.output
    assert _counts(tmp_path, database_url) == counts_before


def test_cli_refresh_dev_seed_bootstraps_demo_dataset(
    tmp_path: Path, postgres_database_factory
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("refresh_seed")

    result = runner.invoke(cli_app, ["refresh-dev", "--seed", "--database-url", database_url])

    assert result.exit_code == 0, result.output
    assert "Development database refreshed with demo data." in result.output
    user_count, block_count, case_count = _counts(tmp_path, database_url)
    assert user_count >= 12
    assert block_count >= 4
    assert case_count >= 120


def test_export_runs_materialize_timestamped_directories_on_every_run(
    tmp_path: Path, postgres_database_factory
) -> None:
    runner = CliRunner()
    database_url = postgres_database_factory("exports")
    exports_dir = tmp_path / "exports"
    backups_dir = tmp_path / "backups"

    assert runner.invoke(cli_app, ["migrate", "--database-url", database_url]).exit_code == 0
    settings = build_settings(
        environment="test",
        database_url=database_url,
        exports_dir=exports_dir,
        backup_dir=backups_dir,
        password_salt="test-salt",
    )
    session_factory = create_session_factory(create_engine_for_settings(settings))
    with session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        first_job = BackgroundJob(
            job_type="manual_exports",
            status=JobStatus.SUCCEEDED,
            payload_json={"source": "test"},
        )
        session.add(first_job)
        session.flush()
        first_runs = export_configured_archives(
            session,
            settings=settings,
            runtime=runtime,
            background_job_id=first_job.id,
        )
        session.commit()
        second_job = BackgroundJob(
            job_type="manual_exports",
            status=JobStatus.SUCCEEDED,
            payload_json={"source": "test"},
        )
        session.add(second_job)
        session.flush()
        second_runs = export_configured_archives(
            session,
            settings=settings,
            runtime=runtime,
            background_job_id=second_job.id,
        )
        session.commit()
        all_runs = session.exec(select(ExportRun)).all()

    export_dirs = sorted(path for path in exports_dir.iterdir() if path.is_dir())

    assert all(run.status == ExportRunStatus.CREATED for run in first_runs)
    assert all(run.status == ExportRunStatus.CREATED for run in second_runs)
    assert len(export_dirs) == 2
    assert all((export_dir / "archive.json").exists() for export_dir in export_dirs)
    assert all((export_dir / "archive.jsonl").exists() for export_dir in export_dirs)
    assert all((export_dir / "cases.csv").exists() for export_dir in export_dirs)
    assert all(
        (export_dir / "rater-role-case-counts-cumulative.csv").exists()
        for export_dir in export_dirs
    )
    assert all(
        (export_dir / "rater-role-case-counts-weekly.csv").exists() for export_dir in export_dirs
    )
    assert all(
        (export_dir / "rater-role-case-counts-by-block.csv").exists() for export_dir in export_dirs
    )
    assert len(all_runs) == len(first_runs) + len(second_runs)
