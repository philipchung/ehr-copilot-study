# ruff: noqa: I001

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, literal
from sqlmodel import Session, select

from study_app.domain_errors import DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    BlockStatus,
    Case,
    RaterService,
    StudyBlock,
    StudyRole,
    Task,
    TaskStatus,
    TaskStep,
    TaskTimerState,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.services import devtools_core
from study_app.services import task_ownership as task_ownership_service
from study_app.services import workflow_common
from study_app.services.assignment_resolution import require_current_secondary_task_ownership
from study_app.services.task_work_artifact_read_policy import (
    load_task_work_artifacts_for_tasks,
    load_preserved_task_work_artifacts_for_tasks,
    select_latest_terminal_completion_work_artifact,
    task_work_artifact_completion_datetime,
    task_work_artifact_completion_datetime_expression,
    task_work_artifact_has_terminal_completion,
)


@dataclass
class StubTask:
    assignee_user_id: object | None
    status: TaskStatus
    id: object = field(default_factory=uuid4)


def test_terminal_completion_policy_requires_terminal_status_and_timestamp() -> None:
    anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    task = StubTask(assignee_user_id=uuid4(), status=TaskStatus.TASK_IN_PROGRESS)
    status_only = SimpleNamespace(
        id=uuid4(),
        task_id=task.id,
        owner_user_id=task.assignee_user_id,
        status=TaskWorkArtifactStatus.SUBMITTED,
        locked_at=None,
        submitted_at=None,
        updated_at=anchor,
        created_at=anchor,
    )
    timestamp_only = SimpleNamespace(
        id=uuid4(),
        task_id=task.id,
        owner_user_id=task.assignee_user_id,
        status=TaskWorkArtifactStatus.ACTIVE,
        locked_at=None,
        submitted_at=anchor,
        updated_at=anchor + timedelta(minutes=1),
        created_at=anchor + timedelta(minutes=1),
    )
    terminal_completion = SimpleNamespace(
        id=uuid4(),
        task_id=task.id,
        owner_user_id=task.assignee_user_id,
        status=TaskWorkArtifactStatus.LOCKED,
        locked_at=anchor + timedelta(minutes=2),
        submitted_at=None,
        updated_at=anchor + timedelta(minutes=2),
        created_at=anchor + timedelta(minutes=2),
    )

    assert task_work_artifact_has_terminal_completion(status_only) is False
    assert task_work_artifact_has_terminal_completion(timestamp_only) is False
    assert task_work_artifact_has_terminal_completion(terminal_completion) is True
    assert (
        select_latest_terminal_completion_work_artifact(
            task,
            {task.id: [status_only, timestamp_only, terminal_completion]},
        )
        is terminal_completion
    )


@pytest.mark.parametrize(
    ("locked_at", "submitted_at"),
    [
        (datetime(2030, 3, 16, 12, 0, tzinfo=UTC), None),
        (None, datetime(2030, 3, 16, 12, 5, tzinfo=UTC)),
        (
            datetime(2030, 3, 16, 12, 10, tzinfo=UTC),
            datetime(2030, 3, 16, 12, 5, tzinfo=UTC),
        ),
        (
            datetime(2030, 3, 16, 12, 10, tzinfo=UTC),
            datetime(2030, 3, 16, 12, 15, tzinfo=UTC),
        ),
        (None, None),
    ],
)
def test_terminal_completion_sql_expression_matches_python_max(
    locked_at: datetime | None,
    submitted_at: datetime | None,
) -> None:
    artifact = SimpleNamespace(locked_at=locked_at, submitted_at=submitted_at)
    sql_artifact = SimpleNamespace(
        locked_at=literal(locked_at),
        submitted_at=literal(submitted_at),
    )
    engine = create_engine("sqlite://")

    with Session(engine) as session:
        sql_completion = session.exec(
            select(task_work_artifact_completion_datetime_expression(artifact=sql_artifact))
        ).one()

    python_completion = task_work_artifact_completion_datetime(artifact)
    if python_completion is not None:
        python_completion = python_completion.replace(tzinfo=None)
    assert sql_completion == python_completion


def test_preserved_artifact_bulk_loader_filters_task_case_role_scope(app_client) -> None:
    app, _client, _settings = app_client
    now = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        user = User(
            username="artifact-scope-owner",
            email="artifact-scope-owner@example.test",
            display_name="Artifact Scope Owner",
            password_hash="hash",
        )
        session.add(user)
        session.flush()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        case = Case(
            public_id_root=901101,
            block_id=block.id,
            accrual_block_id=block.id,
            anes_a_user_id=user.id,
            rater_service=RaterService.OR,
            patient_mrn="ARTIFACT-SCOPE-1",
            index_accrued_at=now,
            procedure_date=now.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Artifact scope one",
        )
        other_case = Case(
            public_id_root=901102,
            block_id=block.id,
            accrual_block_id=block.id,
            anes_a_user_id=user.id,
            rater_service=RaterService.OR,
            patient_mrn="ARTIFACT-SCOPE-2",
            index_accrued_at=now,
            procedure_date=now.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Artifact scope two",
        )
        session.add(case)
        session.add(other_case)
        session.flush()
        task = Task(case_id=case.id, role=StudyRole.B)
        session.add(task)
        session.flush()
        matching_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.B,
            owner_user_id=user.id,
            status=TaskWorkArtifactStatus.RELEASED,
            attribution_block_id=block.id,
            created_at=now,
            updated_at=now + timedelta(minutes=3),
        )
        wrong_case_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=other_case.id,
            role=StudyRole.B,
            owner_user_id=user.id,
            status=TaskWorkArtifactStatus.LOCKED,
            attribution_block_id=block.id,
            created_at=now,
            updated_at=now + timedelta(minutes=2),
        )
        wrong_role_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.C,
            owner_user_id=user.id,
            status=TaskWorkArtifactStatus.LOCKED,
            attribution_block_id=block.id,
            created_at=now,
            updated_at=now + timedelta(minutes=1),
        )
        session.add(matching_artifact)
        session.add(wrong_case_artifact)
        session.add(wrong_role_artifact)
        session.commit()

        artifacts_by_task_id = load_preserved_task_work_artifacts_for_tasks(
            session,
            tasks=[task],
        )
        task_id = task.id
        matching_artifact_id = matching_artifact.id
        loaded_artifact_ids = [artifact.id for artifact in artifacts_by_task_id[task_id]]

    assert loaded_artifact_ids == [matching_artifact_id]


def test_task_artifact_bulk_loader_uses_task_join_instead_of_or_scope() -> None:
    class EmptyResult:
        def all(self) -> list[TaskWorkArtifact]:
            return []

    class CaptureSession:
        statement = None

        def exec(self, statement):
            self.statement = statement
            return EmptyResult()

    task = SimpleNamespace(
        id=uuid4(),
        case_id=uuid4(),
        role=StudyRole.B,
    )
    session = CaptureSession()

    artifacts_by_task_id = load_task_work_artifacts_for_tasks(session, tasks=[task])

    assert artifacts_by_task_id == {task.id: []}
    assert session.statement is not None
    compiled_sql = str(session.statement)
    assert "JOIN tasks" in compiled_sql
    assert "tasks.id IN" in compiled_sql
    assert " OR " not in compiled_sql.upper()


def test_ensure_task_work_artifact_preserves_existing_attribution_without_case_block(
    app_client,
) -> None:
    app, _client, _settings = app_client
    now = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        user = User(
            username="artifact-existing-attribution-owner",
            email="artifact-existing-attribution-owner@example.test",
            display_name="Artifact Existing Attribution Owner",
            password_hash="hash",
        )
        block = StudyBlock(
            block_id="artifact-existing-attribution",
            display_label="Artifact Existing Attribution",
            start_at=now,
            end_at=now + timedelta(days=7),
            phase=BlockStatus.PHASE_2_ACTIVE,
        )
        session.add(user)
        session.add(block)
        session.flush()
        case = Case(
            public_id_root=901104,
            block_id=None,
            accrual_block_id=None,
            anes_a_user_id=user.id,
            rater_service=RaterService.OR,
            patient_mrn="ARTIFACT-EXISTING-ATTRIBUTION",
            index_accrued_at=now,
            procedure_date=now.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Existing attribution",
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=user.id,
            status=TaskStatus.TASK_ASSIGNED,
        )
        session.add(task)
        session.flush()
        artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.B,
            owner_user_id=user.id,
            status=TaskWorkArtifactStatus.RELEASED,
            attribution_block_id=block.id,
            last_released_at=now,
        )
        session.add(artifact)
        session.flush()
        artifact_id = artifact.id
        attribution_block_id = artifact.attribution_block_id

        resumed_artifact = task_ownership_service.ensure_task_work_artifact(
            session,
            task=task,
            owner_user_id=user.id,
        )

    assert resumed_artifact.id == artifact_id
    assert resumed_artifact.attribution_block_id == attribution_block_id
    assert resumed_artifact.status == TaskWorkArtifactStatus.ACTIVE
    assert task.current_work_artifact_id == artifact_id


def test_ensure_task_work_artifact_rejects_missing_attribution_before_flush(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    now = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        user = User(
            username="artifact-missing-attribution-owner",
            email="artifact-missing-attribution-owner@example.test",
            display_name="Artifact Missing Attribution Owner",
            password_hash="hash",
        )
        session.add(user)
        session.flush()
        case = Case(
            public_id_root=901105,
            block_id=None,
            accrual_block_id=None,
            anes_a_user_id=user.id,
            rater_service=RaterService.OR,
            patient_mrn="ARTIFACT-MISSING-ATTRIBUTION",
            index_accrued_at=now,
            procedure_date=now.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Missing attribution",
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=user.id,
            status=TaskStatus.TASK_ASSIGNED,
        )
        session.add(task)
        session.flush()

        def fail_flush(*_args, **_kwargs):
            raise AssertionError("flush should not run before attribution is resolved")

        monkeypatch.setattr(session, "flush", fail_flush)

        with pytest.raises(DomainInvariantError, match="requires a case block"):
            task_ownership_service.ensure_task_work_artifact(
                session,
                task=task,
                owner_user_id=user.id,
            )


def test_devtools_seed_assignment_materializes_non_null_block_attribution(
    app_client,
) -> None:
    app, _client, _settings = app_client
    now = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        user = User(
            username="devtools-seed-attribution-owner",
            email="devtools-seed-attribution-owner@example.test",
            display_name="Devtools Seed Attribution Owner",
            password_hash="hash",
        )
        accrual_block = StudyBlock(
            block_id="devtools-seed-attribution-accrual",
            display_label="Devtools Seed Attribution Accrual",
            start_at=now - timedelta(days=7),
            end_at=now,
            phase=BlockStatus.PHASE_1_ACTIVE,
        )
        assignment_block = StudyBlock(
            block_id="devtools-seed-attribution-assignment",
            display_label="Devtools Seed Attribution Assignment",
            start_at=now,
            end_at=now + timedelta(days=7),
            phase=BlockStatus.PHASE_2_ACTIVE,
        )
        session.add(user)
        session.add(accrual_block)
        session.add(assignment_block)
        session.flush()
        case = Case(
            public_id_root=901106,
            block_id=assignment_block.id,
            accrual_block_id=accrual_block.id,
            anes_a_user_id=user.id,
            rater_service=RaterService.OR,
            patient_mrn="DEVTOOLS-SEED-ATTRIBUTION",
            index_accrued_at=now,
            procedure_date=now.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Devtools seed attribution",
        )
        session.add(case)
        session.flush()

        task = devtools_core.upsert_task(
            session,
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=user.id,
            status=TaskStatus.TASK_IN_PROGRESS,
            task_step=TaskStep.PLAN,
            opened_at=now,
            started_at=now,
        )
        assignment = devtools_core.upsert_assignment(
            session,
            case_id=case.id,
            role=StudyRole.B,
            assigned_user_id=user.id,
            decided_by_user_id=user.id,
            decided_at=now,
            published_at=now,
            score_json={"seed": 1},
            task=task,
        )
        session.flush()
        artifact = session.get(TaskWorkArtifact, assignment.task_work_artifact_id)

    assert assignment.assignment_block_id == assignment_block.id
    assert artifact is not None
    assert artifact.attribution_block_id == assignment_block.id


def test_strict_ownership_rejects_current_artifact_without_assignment_pointer(
    app_client,
) -> None:
    app, _client, _settings = app_client
    now = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        user = User(
            username="missing-current-assignment-owner",
            email="missing-current-assignment-owner@example.test",
            display_name="Missing Current Assignment Owner",
            password_hash="hash",
        )
        session.add(user)
        session.flush()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        case = Case(
            public_id_root=901103,
            block_id=block.id,
            accrual_block_id=block.id,
            anes_a_user_id=user.id,
            rater_service=RaterService.OR,
            patient_mrn="MISSING-CURRENT-ASSIGNMENT",
            index_accrued_at=now,
            procedure_date=now.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Missing current assignment",
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=user.id,
            status=TaskStatus.TASK_ASSIGNED,
        )
        session.add(task)
        session.flush()
        artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.B,
            owner_user_id=user.id,
            status=TaskWorkArtifactStatus.ACTIVE,
            current_assignment_id=None,
            attribution_block_id=block.id,
            created_at=now,
            updated_at=now,
        )
        session.add(artifact)
        session.flush()
        assignment = AssignmentDecision(
            case_id=case.id,
            role=StudyRole.B,
            assigned_user_id=user.id,
            task_id=task.id,
            task_work_artifact_id=artifact.id,
            assignment_block_id=block.id,
            decided_at=now,
            created_at=now,
            updated_at=now,
        )
        session.add(assignment)
        session.flush()
        task.current_work_artifact_id = artifact.id
        task.current_assignment_decision_id = assignment.id
        session.add(task)
        session.commit()

        with pytest.raises(DomainInvariantError, match="missing its active assignment"):
            require_current_secondary_task_ownership(session, task=task)


def test_devtools_artifact_version_advancement_keeps_existing_higher_counters() -> None:
    artifact = SimpleNamespace(
        id=uuid4(),
        draft_version=2,
        final_version=5,
        updated_at=datetime(2030, 3, 20, 11, 0, tzinfo=UTC),
    )
    added: list[object] = []

    class FakeSession:
        def get(self, model, row_id):
            assert model is TaskWorkArtifact
            assert row_id == artifact.id
            return artifact

        def add(self, row):
            added.append(row)

    devtools_core._advance_task_work_artifact_versions(
        FakeSession(),
        task_work_artifact_id=artifact.id,
        draft_version=3,
        final_version=4,
    )

    assert artifact.draft_version == 3
    assert artifact.final_version == 5
    assert added == [artifact]


def test_task_summary_is_routing_only_and_ignores_artifact_owned_fields(
    monkeypatch,
) -> None:
    case_id = uuid4()
    task_id = uuid4()
    owner_id = uuid4()
    task = SimpleNamespace(
        id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=owner_id,
        status=TaskStatus.TASK_ASSIGNED,
        task_step=TaskStep.TASK_STARTED,
        timer_state=TaskTimerState.NOT_STARTED,
        due_at=datetime(2030, 3, 21, 12, 0, tzinfo=UTC),
        draft_version=1,
        final_version=0,
        raw_elapsed_seconds=10,
        system_active_seconds=8,
        self_reported_inactive_seconds=1,
        adjusted_active_seconds=7,
        milestone_timings_json={},
        initial_plan_raw_elapsed_seconds=0,
        initial_plan_active_seconds=0,
        plan_completion_raw_elapsed_seconds=0,
        plan_completion_active_seconds=0,
        current_work_artifact_id=None,
        current_assignment_decision_id=uuid4(),
    )
    monkeypatch.setattr(
        workflow_common,
        "_require_case",
        lambda session, *, case_id: SimpleNamespace(id=case_id),
    )
    monkeypatch.setattr(
        workflow_common,
        "task_identity_fields",
        lambda session, *, case, task: {"case_id": "CASE-00001", "task_id": "TASK-00001"},
    )
    monkeypatch.setattr(workflow_common, "task_ownership_time_seconds", lambda session, *, task: 0)

    summary = workflow_common.build_task_summary(SimpleNamespace(), task=task)

    assert summary.task_id == "TASK-00001"
    assert summary.task_uuid == task_id
    assert summary.status == TaskStatus.TASK_ASSIGNED
    assert summary.due_at == task.due_at
    assert summary.current_work_artifact_id is None
    assert summary.current_assignment_decision_id == task.current_assignment_decision_id
    artifact_owned_fields = {
        "task_step",
        "timer_state",
        "draft_version",
        "final_version",
        "raw_elapsed_seconds",
        "system_active_seconds",
        "self_reported_inactive_seconds",
        "adjusted_active_seconds",
        "milestone_timings_json",
        "initial_plan_raw_elapsed_seconds",
        "initial_plan_active_seconds",
        "plan_completion_raw_elapsed_seconds",
        "plan_completion_active_seconds",
    }
    assert artifact_owned_fields.isdisjoint(type(summary).model_fields)


def test_task_work_artifact_summary_includes_artifact_owned_fields(monkeypatch) -> None:
    case_id = uuid4()
    task_id = uuid4()
    owner_id = uuid4()
    assignment_id = uuid4()
    created_assignment_id = uuid4()
    resumed_artifact_id = uuid4()
    opened_at = datetime(2030, 3, 20, 9, 0, tzinfo=UTC)
    task = SimpleNamespace(id=task_id, case_id=case_id, role=StudyRole.B)
    artifact = SimpleNamespace(
        id=uuid4(),
        task_id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        owner_user_id=owner_id,
        status=TaskWorkArtifactStatus.ACTIVE,
        current_assignment_id=assignment_id,
        created_by_assignment_id=created_assignment_id,
        resumed_from_artifact_id=resumed_artifact_id,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        timer_state=TaskTimerState.PAUSED,
        draft_version=4,
        final_version=3,
        opened_at=opened_at,
        elapsed_timer_anchor_at=opened_at + timedelta(minutes=2),
        started_at=opened_at + timedelta(minutes=1),
        plan_completed_at=opened_at + timedelta(hours=1),
        manual_chart_review_completed_at=opened_at + timedelta(minutes=10),
        initial_plan_completed_at=opened_at + timedelta(minutes=20),
        chat_ehr_chart_review_completed_at=opened_at + timedelta(minutes=30),
        updated_plan_completed_at=opened_at + timedelta(minutes=40),
        questionnaire_started_at=opened_at + timedelta(minutes=50),
        submitted_at=opened_at + timedelta(hours=2),
        locked_at=opened_at + timedelta(hours=3),
        raw_elapsed_seconds=300,
        system_active_seconds=240,
        self_reported_inactive_seconds=30,
        adjusted_active_seconds=210,
        milestone_timings_json={"initial_plan": 25},
        initial_plan_raw_elapsed_seconds=100,
        initial_plan_active_seconds=80,
        plan_completion_raw_elapsed_seconds=75,
        plan_completion_active_seconds=60,
        last_resumed_at=opened_at - timedelta(days=1),
        last_released_at=opened_at - timedelta(hours=1),
    )

    class FakeSession:
        def flush(self):
            pass

        def get(self, model, row_id):
            if model is Task and row_id == task_id:
                return task
            return None

        def exec(self, _statement):
            return SimpleNamespace(all=lambda: [], first=lambda: None)

    monkeypatch.setattr(
        task_ownership_service,
        "_artifact_identity_fields",
        lambda session, *, task: {"case_id": "CASE-00002", "task_id": "TASK-00002"},
    )

    summary = task_ownership_service.task_work_artifact_summary(
        FakeSession(),
        artifact=artifact,
        owner=SimpleNamespace(id=owner_id, display_name="Reviewer Two"),
    )

    assert summary.current_assignment_id == assignment_id
    assert summary.created_by_assignment_id == created_assignment_id
    assert summary.resumed_from_artifact_id == resumed_artifact_id
    assert summary.task_step == TaskStep.UTILITY_QUESTIONNAIRE
    assert summary.timer_state == TaskTimerState.PAUSED
    assert summary.draft_version == 4
    assert summary.final_version == 3
    assert summary.manual_chart_review_completed_at == opened_at + timedelta(minutes=10)
    assert summary.raw_elapsed_seconds == 300
    assert summary.system_active_seconds == 240
    assert summary.plan_completion_raw_elapsed_seconds == 75
    assert summary.self_reported_inactive_seconds == 30
    assert summary.adjusted_active_seconds == 210
    assert summary.milestone_timings_json == {"initial_plan": 25}
    assert summary.last_resumed_at == opened_at - timedelta(days=1)
    assert summary.last_released_at == opened_at - timedelta(hours=1)
    assert summary.timing_evidence.contract == "strict"
    assert summary.timing_evidence.status == "missing"
    assert summary.timing_evidence.requirement == "requires_task_plan_interval"
    assert summary.timing_evidence.reason_code == "timing_evidence_missing"
    assert summary.timing_evidence.has_client_authored_task_started is False
