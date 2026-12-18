from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session
from study_app.models import (
    AssignmentDecision,
    AssignmentOwnershipEndReason,
    BlockStatus,
    Case,
    RaterService,
    StudyAppModel,
    StudyBlock,
    StudyRole,
    Task,
    TaskFinal,
    TaskStatus,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.schemas_admin import RaterCorrectionOpenRequest
from study_app.schemas_shared import (
    DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD,
    DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD,
    DEFAULT_UTILITY_QUESTIONNAIRE,
)
from study_app.services.rater_corrections import (
    has_blocking_downstream_for_anes_a,
    open_rater_correction,
)


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    StudyAppModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _block(session: Session) -> StudyBlock:
    now = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    block = StudyBlock(
        block_id="rater-correction-block",
        display_label="Rater Correction Block",
        start_at=now,
        end_at=now + timedelta(days=7),
        phase=BlockStatus.PHASE_1_ACTIVE,
    )
    session.add(block)
    session.flush([block])
    return block


def _user(session: Session, username: str) -> User:
    user = User(
        username=username,
        email=f"{username}@example.test",
        display_name=username.title(),
        password_hash="hash",
        force_password_reset=False,
    )
    session.add(user)
    session.flush([user])
    return user


def _case(
    session: Session,
    *,
    public_id_root: int,
    anes_a_user_id,
    block_id,
    procedure_name: str,
) -> Case:
    now = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    case = Case(
        public_id_root=public_id_root,
        block_id=block_id,
        accrual_block_id=block_id,
        anes_a_user_id=anes_a_user_id,
        rater_service=RaterService.OR,
        patient_mrn=f"RATER-CORR-{public_id_root}",
        index_accrued_at=now,
        procedure_date=now.date(),
        case_classification="outpatient_elective",
        surgical_specialty="General Surgery",
        procedure_name=procedure_name,
    )
    session.add(case)
    session.flush([case])
    return case


def _terminal_task(
    session: Session,
    *,
    case: Case,
    role: StudyRole,
    owner: User,
    block_id,
) -> tuple[Task, TaskWorkArtifact, TaskFinal]:
    now = datetime(2030, 3, 16, 12, 5, tzinfo=UTC)
    task = Task(
        case_id=case.id,
        role=role,
        assignee_user_id=None,
        status=TaskStatus.TASK_LOCKED,
        created_at=now,
        updated_at=now,
    )
    session.add(task)
    session.flush([task])
    artifact = TaskWorkArtifact(
        task_id=task.id,
        case_id=case.id,
        role=role,
        owner_user_id=owner.id,
        status=TaskWorkArtifactStatus.LOCKED,
        attribution_block_id=block_id,
        task_step=TaskStep.SUBMITTED,
        submitted_at=now,
        locked_at=now,
        final_version=1,
        created_at=now,
        updated_at=now,
    )
    session.add(artifact)
    session.flush([artifact])
    task.current_work_artifact_id = artifact.id
    session.add(task)
    final = TaskFinal(
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        final_version=1,
        submitted_by_user_id=owner.id,
        plan_text="Prior plan",
        form_json={
            "manual_chart_review": DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD.model_dump(),
            "chat_ehr_chart_review": DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD.model_dump(),
        },
        questionnaire_json=DEFAULT_UTILITY_QUESTIONNAIRE.model_dump(),
        submitted_at=now,
        lock_reason="submitted",
        created_at=now,
        updated_at=now,
    )
    session.add(final)
    session.flush([task, final])
    return task, artifact, final


def test_open_rater_correction_seeds_active_work_for_original_submitter(
    session: Session,
) -> None:
    block = _block(session)
    admin = _user(session, "admin")
    rater = _user(session, "rater1")
    case = _case(
        session,
        public_id_root=910101,
        anes_a_user_id=rater.id,
        block_id=block.id,
        procedure_name="Rater correction schema guard",
    )
    task, artifact, _final = _terminal_task(
        session,
        case=case,
        role=StudyRole.A,
        owner=rater,
        block_id=block.id,
    )

    response = open_rater_correction(
        session,
        task=task,
        admin=admin,
        payload=RaterCorrectionOpenRequest(reason="Correct by original rater."),
    )

    task = session.get(Task, task.id)
    assert task is not None
    assert response.status == "correction_open"
    assert task.status == TaskStatus.TASK_ASSIGNED
    assert task.assignee_user_id == rater.id
    assert task.due_at is not None
    assert task.current_work_artifact_id != artifact.id
    correction_artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
    assert correction_artifact is not None
    assert correction_artifact.owner_user_id == rater.id
    assert correction_artifact.correction_request_id == response.correction_request_id


def test_anes_a_downstream_block_counts_downstream_task_without_artifact(
    session: Session,
) -> None:
    block = _block(session)
    rater = _user(session, "rater1")
    case = _case(
        session,
        public_id_root=910104,
        anes_a_user_id=rater.id,
        block_id=block.id,
        procedure_name="Anes-A downstream task blocker",
    )
    a_task, _a_artifact, _a_final = _terminal_task(
        session,
        case=case,
        role=StudyRole.A,
        owner=rater,
        block_id=block.id,
    )
    session.add(
        Task(
            case_id=case.id,
            role=StudyRole.C,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
        )
    )
    session.commit()

    assert has_blocking_downstream_for_anes_a(session, task=a_task) is True


def test_anes_a_downstream_block_counts_non_voided_assignment_alone(
    session: Session,
) -> None:
    now = datetime(2030, 3, 16, 12, 12, tzinfo=UTC)
    block = _block(session)
    rater = _user(session, "rater1")
    case = _case(
        session,
        public_id_root=910105,
        anes_a_user_id=rater.id,
        block_id=block.id,
        procedure_name="Anes-A downstream assignment blocker",
    )
    a_task, a_artifact, _a_final = _terminal_task(
        session,
        case=case,
        role=StudyRole.A,
        owner=rater,
        block_id=block.id,
    )
    session.add(
        AssignmentDecision(
            case_id=case.id,
            role=StudyRole.D,
            assigned_user_id=rater.id,
            task_id=a_task.id,
            task_work_artifact_id=a_artifact.id,
            assignment_block_id=block.id,
            decided_at=now,
            created_at=now,
            updated_at=now,
        )
    )
    session.commit()

    assert has_blocking_downstream_for_anes_a(session, task=a_task) is True


def test_anes_a_downstream_block_counts_abandoned_artifact(session: Session) -> None:
    now = datetime(2030, 3, 16, 12, 10, tzinfo=UTC)
    block = _block(session)
    rater = _user(session, "rater1")
    case = _case(
        session,
        public_id_root=910102,
        anes_a_user_id=rater.id,
        block_id=block.id,
        procedure_name="Anes-A downstream artifact blocker",
    )
    a_task, _a_artifact, _a_final = _terminal_task(
        session,
        case=case,
        role=StudyRole.A,
        owner=rater,
        block_id=block.id,
    )
    b_task = Task(
        case_id=case.id,
        role=StudyRole.B,
        status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
    )
    session.add(b_task)
    session.flush([b_task])
    session.add(
        TaskWorkArtifact(
            task_id=b_task.id,
            case_id=case.id,
            role=StudyRole.B,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.ABANDONED,
            attribution_block_id=block.id,
            created_at=now,
            updated_at=now,
        )
    )
    session.commit()

    assert has_blocking_downstream_for_anes_a(session, task=a_task) is True


def test_anes_a_downstream_block_ignores_explicitly_voided_assignment_alone(
    session: Session,
) -> None:
    now = datetime(2030, 3, 16, 12, 15, tzinfo=UTC)
    block = _block(session)
    rater = _user(session, "rater1")
    case = _case(
        session,
        public_id_root=910103,
        anes_a_user_id=rater.id,
        block_id=block.id,
        procedure_name="Anes-A voided downstream assignment",
    )
    a_task, a_artifact, _a_final = _terminal_task(
        session,
        case=case,
        role=StudyRole.A,
        owner=rater,
        block_id=block.id,
    )
    assignment = AssignmentDecision(
        case_id=case.id,
        role=StudyRole.B,
        assigned_user_id=rater.id,
        task_id=a_task.id,
        task_work_artifact_id=a_artifact.id,
        assignment_block_id=block.id,
        decided_at=now,
        ownership_ended_at=now,
        ownership_end_reason=AssignmentOwnershipEndReason.VOIDED,
        created_at=now,
        updated_at=now,
    )
    session.add(assignment)
    session.commit()

    assert has_blocking_downstream_for_anes_a(session, task=a_task) is False
