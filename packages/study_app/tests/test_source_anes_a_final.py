from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session
from study_app.config import Settings
from study_app.models import (
    AssignmentDecision,
    Case,
    CaseArtifact,
    CaseClassification,
    RaterService,
    ReviewerEligibilityStatus,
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
from study_app.schemas_shared import (
    DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD,
    DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD,
    DEFAULT_UTILITY_QUESTIONNAIRE,
)
from study_app.services import task_ownership
from study_app.services.source_anes_a_final import (
    SOURCE_STATUS_FROZEN_FINAL,
    SOURCE_STATUS_LEGACY_FALLBACK,
)
from study_app.services.workflow_context import get_task_context


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    monkeypatch.setattr(task_ownership, "study_now", lambda _session: datetime(2030, 3, 16, 13))
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    StudyAppModel.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session


def _seed_source_case(session: Session) -> tuple[User, Task, TaskFinal]:
    now = datetime(2030, 3, 16, 12)
    rater_a = User(
        username="rater-a",
        email="rater-a@example.test",
        display_name="Rater A",
        password_hash="hash",
        force_password_reset=False,
    )
    rater_b = User(
        username="rater-b",
        email="rater-b@example.test",
        display_name="Rater B",
        password_hash="hash",
        force_password_reset=False,
    )
    block = StudyBlock(
        block_id="source-final-context",
        display_label="Source Final Context",
        start_at=now - timedelta(days=1),
        end_at=now + timedelta(days=6),
        phase="phase_2_active",
    )
    session.add_all([rater_a, rater_b, block])
    session.flush()
    case = Case(
        public_id_root=930001,
        block_id=block.id,
        accrual_block_id=block.id,
        anes_a_user_id=rater_a.id,
        rater_service=RaterService.OR,
        patient_mrn="SRC-FINAL-CONTEXT",
        procedure_date=date(2030, 3, 16),
        case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
        surgical_specialty="General Surgery",
        procedure_name="Source final context procedure",
    )
    session.add(case)
    session.flush()
    session.add(
        CaseArtifact(
            case_id=case.id,
            manual_chart_review_json=_manual_payload_with_pmh("MUTATED mutable case artifact PMH"),
            chat_ehr_chart_review_raw_text="MUTATED mutable ChatEHR text",
            chat_ehr_chart_review_structured_json={
                **DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD.model_dump(),
                "raw_text": "MUTATED mutable ChatEHR text",
            },
            study_prompt_text="Prompt",
        )
    )
    a_task = Task(
        case_id=case.id,
        role=StudyRole.A,
        assignee_user_id=None,
        status=TaskStatus.TASK_LOCKED,
        created_at=now,
        updated_at=now,
    )
    session.add(a_task)
    session.flush()
    a_artifact = TaskWorkArtifact(
        task_id=a_task.id,
        case_id=case.id,
        role=StudyRole.A,
        owner_user_id=rater_a.id,
        status=TaskWorkArtifactStatus.LOCKED,
        attribution_block_id=block.id,
        task_step=TaskStep.SUBMITTED,
        final_version=1,
        submitted_at=now,
        locked_at=now,
    )
    session.add(a_artifact)
    session.flush()
    a_task.current_work_artifact_id = a_artifact.id
    session.add(a_task)
    a_final = TaskFinal(
        task_id=a_task.id,
        task_work_artifact_id=a_artifact.id,
        final_version=1,
        submitted_by_user_id=rater_a.id,
        plan_text="Prior A plan",
        form_json={
            "manual_chart_review": _manual_payload_with_pmh("FROZEN final PMH"),
            "chat_ehr_chart_review": {
                **DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD.model_dump(),
                "raw_text": "FROZEN final ChatEHR text",
            },
        },
        questionnaire_json=DEFAULT_UTILITY_QUESTIONNAIRE.model_dump(),
        submitted_at=now,
    )
    session.add(a_final)
    session.flush()
    b_task = Task(
        case_id=case.id,
        role=StudyRole.B,
        assignee_user_id=rater_b.id,
        status=TaskStatus.TASK_ASSIGNED,
        source_anes_a_final_id=a_final.id,
        created_at=now + timedelta(hours=1),
        updated_at=now + timedelta(hours=1),
    )
    session.add(b_task)
    session.flush()
    b_artifact = TaskWorkArtifact(
        task_id=b_task.id,
        case_id=case.id,
        role=StudyRole.B,
        owner_user_id=rater_b.id,
        status=TaskWorkArtifactStatus.ACTIVE,
        attribution_block_id=block.id,
        task_step=TaskStep.PLAN,
    )
    session.add(b_artifact)
    session.flush()
    assignment = AssignmentDecision(
        case_id=case.id,
        role=StudyRole.B,
        assigned_user_id=rater_b.id,
        task_id=b_task.id,
        task_work_artifact_id=b_artifact.id,
        assignment_block_id=block.id,
        reviewer_eligibility_status=ReviewerEligibilityStatus.ATTESTED_ELIGIBLE,
        reviewer_eligibility_recorded_at=now + timedelta(hours=1),
    )
    session.add(assignment)
    session.flush()
    b_artifact.current_assignment_id = assignment.id
    b_artifact.created_by_assignment_id = assignment.id
    b_task.current_work_artifact_id = b_artifact.id
    b_task.current_assignment_decision_id = assignment.id
    session.add_all([b_artifact, b_task])
    session.flush()
    return rater_b, b_task, a_final


def _manual_payload_with_pmh(value: str) -> dict:
    payload = DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD.model_dump()
    for section in payload["sections"]:
        if section["key"] == "past_medical_history":
            section["entry"]["value"] = value
            break
    return payload


def _manual_pmh_value(payload: dict) -> str | None:
    for section in payload["sections"]:
        if section["key"] == "past_medical_history":
            return section["entry"]["value"]
    return None


def test_task_context_uses_frozen_anes_a_final_when_resolution_flag_enabled(
    session: Session,
) -> None:
    viewer, task, a_final = _seed_source_case(session)

    context = get_task_context(
        session,
        task=task,
        viewer=viewer,
        is_admin=False,
        settings=Settings(frozen_source_resolution_enabled=True),
    )

    assert context.source_anes_a_resolution_status == SOURCE_STATUS_FROZEN_FINAL
    assert context.source_anes_a_final_id == a_final.id
    assert _manual_pmh_value(context.case_artifact.manual_chart_review) == "FROZEN final PMH"
    assert context.case_artifact.chat_ehr_chart_review_raw_text == "FROZEN final ChatEHR text"


def test_task_context_preserves_legacy_case_artifact_when_resolution_flag_disabled(
    session: Session,
) -> None:
    viewer, task, _a_final = _seed_source_case(session)

    context = get_task_context(
        session,
        task=task,
        viewer=viewer,
        is_admin=False,
        settings=Settings(frozen_source_resolution_enabled=False),
    )

    assert context.source_anes_a_resolution_status is None
    assert context.source_anes_a_final_id is None
    assert (
        _manual_pmh_value(context.case_artifact.manual_chart_review)
        == "MUTATED mutable case artifact PMH"
    )
    assert context.case_artifact.chat_ehr_chart_review_raw_text == "MUTATED mutable ChatEHR text"


def test_task_context_marks_legacy_fallback_when_secondary_task_has_no_source_final(
    session: Session,
) -> None:
    viewer, task, _a_final = _seed_source_case(session)
    task.source_anes_a_final_id = None
    session.add(task)
    session.flush()

    context = get_task_context(
        session,
        task=task,
        viewer=viewer,
        is_admin=False,
        settings=Settings(frozen_source_resolution_enabled=True),
    )

    assert context.source_anes_a_resolution_status == SOURCE_STATUS_LEGACY_FALLBACK
    assert context.source_anes_a_final_id is None
    assert (
        _manual_pmh_value(context.case_artifact.manual_chart_review)
        == "MUTATED mutable case artifact PMH"
    )
