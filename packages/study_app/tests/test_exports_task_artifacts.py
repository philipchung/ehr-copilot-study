from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sqlmodel import select
from study_app.models import (
    Case,
    StudyBlock,
    StudyRole,
    Task,
    TaskStatus,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.services.exports import (
    _json_archive_artifact,
    _jsonl_archive_artifact,
    _task_rows,
    _task_work_artifact_rows,
)
from study_app.services.task_ownership import ensure_task_work_artifact


def test_resuming_work_preserves_existing_artifact_attribution_block(app_client) -> None:
    app, _client, _settings = app_client
    source_start = datetime(2030, 5, 1, 12, 0, tzinfo=UTC)
    target_start = datetime(2030, 5, 8, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        source_block = StudyBlock(
            block_id="resume-attribution-source",
            display_label="Resume Attribution Source",
            start_at=source_start,
            end_at=target_start,
        )
        target_block = StudyBlock(
            block_id="resume-attribution-target",
            display_label="Resume Attribution Target",
            start_at=target_start,
            end_at=target_start + timedelta(days=7),
        )
        session.add_all([source_block, target_block])
        session.flush()
        case = Case(
            block_id=target_block.id,
            accrual_block_id=source_block.id,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="ATTR-RESUME",
            patient_first_name="Attribution",
            patient_last_name="Resume",
            index_accrued_at=source_start,
            procedure_date=source_start.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Resume attribution preservation",
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_ASSIGNED,
        )
        session.add(task)
        session.flush()
        released_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.B,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.RELEASED,
            attribution_block_id=source_block.id,
            started_at=source_start + timedelta(hours=1),
            last_released_at=source_start + timedelta(days=1),
        )
        session.add(released_artifact)
        session.flush()
        resumed_artifact = ensure_task_work_artifact(
            session,
            task=task,
            owner_user_id=rater.id,
            attribution_block_id=target_block.id,
        )
        released_artifact_id = released_artifact.id
        resumed_artifact_id = resumed_artifact.id
        resumed_attribution_block_id = resumed_artifact.attribution_block_id
        source_block_id = source_block.id
        session.commit()

    assert resumed_artifact_id == released_artifact_id
    assert resumed_attribution_block_id == source_block_id


def test_empty_released_artifact_with_old_attribution_is_replaced(app_client) -> None:
    app, _client, _settings = app_client
    source_start = datetime(2030, 5, 1, 12, 0, tzinfo=UTC)
    target_start = datetime(2030, 5, 8, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        source_block = StudyBlock(
            block_id="empty-resume-attribution-source",
            display_label="Empty Resume Attribution Source",
            start_at=source_start,
            end_at=target_start,
        )
        target_block = StudyBlock(
            block_id="empty-resume-attribution-target",
            display_label="Empty Resume Attribution Target",
            start_at=target_start,
            end_at=target_start + timedelta(days=7),
        )
        session.add_all([source_block, target_block])
        session.flush()
        case = Case(
            block_id=target_block.id,
            accrual_block_id=source_block.id,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="ATTR-EMPTY-REPLACE",
            patient_first_name="Attribution",
            patient_last_name="Empty",
            index_accrued_at=source_start,
            procedure_date=source_start.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Empty attribution shell replacement",
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_ASSIGNED,
        )
        session.add(task)
        session.flush()
        released_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.B,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.RELEASED,
            attribution_block_id=source_block.id,
            last_released_at=source_start + timedelta(days=1),
        )
        session.add(released_artifact)
        session.flush()

        replacement_artifact = ensure_task_work_artifact(
            session,
            task=task,
            owner_user_id=rater.id,
            attribution_block_id=target_block.id,
        )
        released_artifact_id = released_artifact.id
        replacement_artifact_id = replacement_artifact.id
        replacement_attribution_block_id = replacement_artifact.attribution_block_id
        target_block_id = target_block.id
        released_status = released_artifact.status
        current_work_artifact_id = task.current_work_artifact_id
        session.commit()

    assert replacement_artifact_id != released_artifact_id
    assert replacement_attribution_block_id == target_block_id
    assert released_status == TaskWorkArtifactStatus.SUPERSEDED
    assert current_work_artifact_id == replacement_artifact_id


def test_archive_exports_include_full_task_work_artifact_history_but_tasks_are_current_projection(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        created_at = datetime(2030, 4, 7, 12, 0, tzinfo=UTC)
        abandoned_at = datetime(2030, 4, 7, 18, 0, tzinfo=UTC)
        case = Case(
            created_at=created_at,
            updated_at=created_at,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-ARTIFACT-ARCHIVE",
            patient_first_name="Artifact",
            patient_last_name="Archive",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=created_at,
            procedure_date=created_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Artifact archive export",
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.A,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_IN_PROGRESS,
        )
        session.add(task)
        session.flush()
        active_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.A,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.ACTIVE,
            attribution_block_id=block.id,
            task_step=TaskStep.INITIAL_PLAN,
            started_at=created_at,
        )
        abandoned_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.A,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.ABANDONED,
            attribution_block_id=block.id,
            task_step=TaskStep.SUBMITTED,
            submitted_at=abandoned_at,
            locked_at=abandoned_at,
        )
        session.add_all([active_artifact, abandoned_artifact])
        session.flush()
        task.current_work_artifact_id = active_artifact.id
        session.add(task)
        task_id = task.id
        active_artifact_id = active_artifact.id
        abandoned_artifact_id = abandoned_artifact.id
        session.commit()

        task_row = next(row for row in _task_rows(session) if row["task_uuid"] == str(task_id))
        artifact_rows = [
            row for row in _task_work_artifact_rows(session) if row["task_uuid"] == str(task_id)
        ]
        archive_payload = json.loads(_json_archive_artifact(session).content.decode("utf-8"))
        jsonl_records = [
            json.loads(line)
            for line in _jsonl_archive_artifact(session).content.decode("utf-8").splitlines()
        ]

    assert task_row["task_step"] == "initial_plan"
    assert {row["status"] for row in artifact_rows} >= {"active", "abandoned"}
    assert {row["task_work_artifact_uuid"] for row in archive_payload["task_work_artifacts"]} >= {
        str(active_artifact_id),
        str(abandoned_artifact_id),
    }
    assert any(record["record_type"] == "task_work_artifact" for record in jsonl_records)
