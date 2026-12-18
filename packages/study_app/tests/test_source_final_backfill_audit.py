from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
import study_app.cli as cli
from sqlalchemy import create_engine
from sqlmodel import Session, select
from study_app.cli import app as cli_app
from study_app.models import (
    BlockStatus,
    Case,
    CaseClassification,
    RaterService,
    StudyAppModel,
    StudyBlock,
    StudyRole,
    Task,
    TaskFinal,
    TaskStatus,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.services.source_final_backfill_audit import (
    _anchor_from_task,
    build_source_final_backfill_audit,
)
from typer.testing import CliRunner


@pytest.fixture
def db_session() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    StudyAppModel.metadata.create_all(engine)
    with Session(engine) as session:
        _seed_users_and_block(session)
        yield session


def _seed_users_and_block(session: Session) -> None:
    owner = User(
        username="rater1",
        email="rater1@example.test",
        display_name="Rater One",
        password_hash="test",
        force_password_reset=False,
    )
    reviewer = User(
        username="rater2",
        email="rater2@example.test",
        display_name="Rater Two",
        password_hash="test",
        force_password_reset=False,
    )
    block = StudyBlock(
        block_id=f"source-final-{uuid4()}",
        display_label="Source Final Audit",
        start_at=datetime(2026, 5, 31, tzinfo=UTC),
        end_at=datetime(2026, 6, 7, tzinfo=UTC),
        phase=BlockStatus.PHASE_2_ACTIVE,
    )
    session.add_all([owner, reviewer, block])
    session.commit()


def _users_and_block(session) -> tuple[User, User, StudyBlock]:
    owner = session.exec(select(User).where(User.username == "rater1")).one()
    reviewer = session.exec(select(User).where(User.username == "rater2")).one()
    block = session.exec(select(StudyBlock)).one()
    return owner, reviewer, block


def _case(session, *, owner: User, block: StudyBlock, public_id_root: int) -> Case:
    case = Case(
        public_id_root=public_id_root,
        block_id=block.id,
        accrual_block_id=block.id,
        anes_a_user_id=owner.id,
        rater_service=RaterService.OR,
        patient_mrn=f"SRC-FINAL-{public_id_root}",
        procedure_date=date(2026, 6, 1),
        case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
        surgical_specialty="general",
        procedure_name="Source final audit procedure",
    )
    session.add(case)
    session.flush()
    return case


def _task_with_artifact(
    session,
    *,
    case: Case,
    role: StudyRole,
    owner: User,
    block: StudyBlock,
    created_at: datetime,
    status: TaskStatus = TaskStatus.TASK_LOCKED,
    artifact_status: TaskWorkArtifactStatus = TaskWorkArtifactStatus.SUBMITTED,
) -> tuple[Task, TaskWorkArtifact]:
    task = Task(
        case_id=case.id,
        role=role,
        assignee_user_id=owner.id,
        status=status,
        created_at=created_at,
        updated_at=created_at,
    )
    session.add(task)
    session.flush()
    artifact = TaskWorkArtifact(
        task_id=task.id,
        case_id=case.id,
        role=role,
        owner_user_id=owner.id,
        attribution_block_id=block.id,
        status=artifact_status,
        opened_at=created_at,
        submitted_at=created_at + timedelta(minutes=30),
    )
    session.add(artifact)
    session.flush()
    task.current_work_artifact_id = artifact.id
    session.add(task)
    session.flush()
    return task, artifact


def _final(
    session,
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    owner: User,
    submitted_at: datetime,
    final_version: int = 1,
) -> TaskFinal:
    final = TaskFinal(
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        final_version=final_version,
        submitted_by_user_id=owner.id,
        plan_text=f"final {final_version}",
        form_json={"version": final_version},
        questionnaire_json={},
        submitted_at=submitted_at,
        created_at=submitted_at,
        updated_at=submitted_at,
    )
    session.add(final)
    session.flush()
    return final


def test_source_final_backfill_audit_classifies_core_candidate_shapes(
    db_session: Session,
) -> None:
    base = datetime(2026, 6, 3, 12, tzinfo=UTC)
    session = db_session
    owner, reviewer, block = _users_and_block(session)

    unambiguous_case = _case(session, owner=owner, block=block, public_id_root=920001)
    a_task, a_artifact = _task_with_artifact(
        session,
        case=unambiguous_case,
        role=StudyRole.A,
        owner=owner,
        block=block,
        created_at=base - timedelta(hours=3),
    )
    selected_final = _final(
        session,
        task=a_task,
        artifact=a_artifact,
        owner=owner,
        submitted_at=base - timedelta(hours=2),
    )
    b_task, _b_artifact = _task_with_artifact(
        session,
        case=unambiguous_case,
        role=StudyRole.B,
        owner=reviewer,
        block=block,
        created_at=base - timedelta(hours=1),
    )

    missing_case = _case(session, owner=owner, block=block, public_id_root=920002)
    _task_with_artifact(
        session,
        case=missing_case,
        role=StudyRole.A,
        owner=owner,
        block=block,
        created_at=base - timedelta(hours=3),
    )
    c_task, _c_artifact = _task_with_artifact(
        session,
        case=missing_case,
        role=StudyRole.C,
        owner=reviewer,
        block=block,
        created_at=base - timedelta(hours=1),
    )

    ambiguous_case = _case(session, owner=owner, block=block, public_id_root=920003)
    ambiguous_a_task, ambiguous_a_artifact = _task_with_artifact(
        session,
        case=ambiguous_case,
        role=StudyRole.A,
        owner=owner,
        block=block,
        created_at=base - timedelta(hours=5),
    )
    _final(
        session,
        task=ambiguous_a_task,
        artifact=ambiguous_a_artifact,
        owner=owner,
        submitted_at=base - timedelta(hours=4),
        final_version=1,
    )
    _final(
        session,
        task=ambiguous_a_task,
        artifact=ambiguous_a_artifact,
        owner=owner,
        submitted_at=base - timedelta(hours=3),
        final_version=2,
    )
    d_task, _d_artifact = _task_with_artifact(
        session,
        case=ambiguous_case,
        role=StudyRole.D,
        owner=reviewer,
        block=block,
        created_at=base - timedelta(hours=1),
    )
    session.commit()

    result = build_source_final_backfill_audit(session)

    rows = {row.task_id: row for row in result.rows}
    assert rows[b_task.id].classification == "unambiguous"
    assert rows[b_task.id].selected_source_anes_a_final_id == selected_final.id
    assert rows[b_task.id].anchor_source == "task.created_at"
    assert rows[c_task.id].classification == "missing_source"
    assert rows[d_task.id].classification == "ambiguous"
    assert result.summary_counts["unambiguous"] == 1
    assert result.summary_counts["missing_source"] == 1
    assert result.summary_counts["ambiguous"] == 1
    assert result.would_update_count == 1
    assert result.updated_count == 0


def test_source_final_anchor_falls_back_to_assignment_before_artifact() -> None:
    assignment_time = datetime(2026, 6, 3, 10, tzinfo=UTC)
    artifact_time = datetime(2026, 6, 3, 9, tzinfo=UTC)
    task = SimpleNamespace(id=uuid4(), created_at=None)
    assignment = SimpleNamespace(
        created_at=None,
        decided_at=assignment_time,
        published_at=assignment_time + timedelta(minutes=5),
    )
    artifact = SimpleNamespace(opened_at=artifact_time)

    class _Result:
        def __init__(self, value):
            self.value = value

        def all(self):
            return self.value

        def first(self):
            return self.value[0] if self.value else None

    class _Session:
        def __init__(self):
            self.calls = 0

        def exec(self, _statement):
            self.calls += 1
            if self.calls == 1:
                return _Result([assignment])
            return _Result([artifact])

    anchor_at, anchor_source = _anchor_from_task(_Session(), task=task)

    assert anchor_at == assignment_time
    assert anchor_source == "assignment.decided_at"


def test_source_final_backfill_cli_emits_json_and_defaults_to_dry_run(monkeypatch) -> None:
    calls: list[bool] = []

    def fake_audit(*, settings, apply_backfill: bool):
        calls.append(apply_backfill)
        return {
            "mode": "apply" if apply_backfill else "dry_run",
            "scanned_count": 1,
            "would_update_count": 1,
            "updated_count": 0,
            "summary_counts": {"unambiguous": 1},
            "integration_notes": [],
            "rows": [],
        }

    monkeypatch.setattr(cli, "_settings_for", lambda _database_url: object())
    monkeypatch.setattr(cli, "_source_final_backfill_audit", fake_audit)

    result = CliRunner().invoke(
        cli_app,
        [
            "source-final-backfill-audit",
            "--database-url",
            "postgresql+psycopg://example/test",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["mode"] == "dry_run"
    assert payload["summary_counts"]["unambiguous"] == 1
    assert payload["would_update_count"] == 1
    assert payload["updated_count"] == 0
    assert calls == [False]
