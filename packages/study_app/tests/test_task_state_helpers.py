from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, literal
from sqlmodel import Session, select
from study_app.models import (
    StudyRole,
    Task,
    TaskStatus,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
)
from study_app.services.task_state_helpers import (
    task_has_started_questionnaire_work,
    task_is_locked_or_submitted,
    task_stage_expression,
    task_stage_for_task_read,
    task_step_for_task_read,
    task_work_artifact_has_questionnaire_work,
    task_work_artifact_is_locked_or_submitted,
)


def _task(**overrides: object) -> Task:
    payload: dict[str, object] = {
        "case_id": uuid4(),
        "role": StudyRole.A,
        "status": TaskStatus.TASK_ASSIGNED,
    }
    payload.update(overrides)
    return Task(**payload)


def _artifact(task: Task, **overrides: object) -> TaskWorkArtifact:
    payload: dict[str, object] = {
        "task_id": task.id,
        "case_id": task.case_id,
        "role": task.role,
        "owner_user_id": uuid4(),
        "attribution_block_id": uuid4(),
        "task_step": TaskStep.TASK_STARTED,
    }
    payload.update(overrides)
    return TaskWorkArtifact(**payload)


def _enum_value(value: object) -> object:
    return value.value if hasattr(value, "value") else value


@pytest.mark.parametrize(
    ("task_status", "task_step"),
    [
        (TaskStatus.TASK_ASSIGNED, None),
        (TaskStatus.TASK_IN_PROGRESS, None),
        ("assigned", TaskStep.TASK_STARTED),
        (TaskStatus.TASK_ASSIGNED, TaskStep.MANUAL_CHART_REVIEW),
        (TaskStatus.TASK_IN_PROGRESS, TaskStep.UPDATED_PLAN),
        (TaskStatus.TASK_LOCKED, TaskStep.SUBMITTED),
        (TaskStatus.TASK_OVERDUE_WARNING, TaskStep.UTILITY_QUESTIONNAIRE),
    ],
)
def test_task_stage_sql_expression_matches_task_read_helper(
    task_status: TaskStatus | str,
    task_step: TaskStep | None,
) -> None:
    expected = task_stage_for_task_read(task_status=task_status, task_step=task_step)
    engine = create_engine("sqlite://")

    with Session(engine) as session:
        actual = session.exec(
            select(
                task_stage_expression(
                    task_status_column=literal(_enum_value(task_status)),
                    task_step_column=literal(_enum_value(task_step)),
                )
            )
        ).one()

    assert actual == expected


def test_task_is_locked_or_submitted_recognizes_submitted_step_without_timestamps() -> None:
    task = _task()
    artifact = _artifact(task, task_step=TaskStep.SUBMITTED)

    assert task_is_locked_or_submitted(task, artifact=artifact) is True
    assert task_work_artifact_is_locked_or_submitted(artifact) is True


def test_task_is_locked_or_submitted_recognizes_locked_status() -> None:
    task = _task()
    artifact = _artifact(task, status=TaskWorkArtifactStatus.LOCKED)

    assert task_is_locked_or_submitted(task, artifact=artifact) is True
    assert task_work_artifact_is_locked_or_submitted(artifact) is True


def test_task_is_locked_or_submitted_recognizes_locked_task_without_artifact() -> None:
    task = _task(status=TaskStatus.TASK_LOCKED)

    assert task_is_locked_or_submitted(task) is True


def test_task_is_locked_or_submitted_locked_task_overrides_active_artifact() -> None:
    task = _task(status=TaskStatus.TASK_LOCKED)
    artifact = _artifact(
        task,
        status=TaskWorkArtifactStatus.ACTIVE,
        task_step=TaskStep.TASK_STARTED,
    )

    assert task_is_locked_or_submitted(task, artifact=artifact) is True


def test_task_is_locked_or_submitted_locked_task_overrides_explicit_started_step() -> None:
    task = _task(status=TaskStatus.TASK_LOCKED)

    assert task_is_locked_or_submitted(task, task_step=TaskStep.TASK_STARTED) is True


def test_task_is_locked_or_submitted_prefers_artifact_step() -> None:
    task = _task()
    artifact = _artifact(task, task_step=TaskStep.SUBMITTED)

    assert task_is_locked_or_submitted(task, artifact=artifact) is True


def test_task_has_started_questionnaire_work_recognizes_utility_questionnaire_step() -> None:
    task = _task()
    artifact = _artifact(task, task_step=TaskStep.UTILITY_QUESTIONNAIRE)

    assert task_has_started_questionnaire_work(task, artifact=artifact) is True
    assert task_work_artifact_has_questionnaire_work(artifact) is True


def test_task_has_started_questionnaire_work_recognizes_efficiency_questionnaire_step() -> None:
    task = _task()
    artifact = _artifact(task, task_step=TaskStep.EFFICIENCY_QUESTIONNAIRE)

    assert task_has_started_questionnaire_work(task, artifact=artifact) is True
    assert task_work_artifact_has_questionnaire_work(artifact) is True


def test_task_has_started_questionnaire_work_recognizes_timestamp() -> None:
    task = _task()
    artifact = _artifact(
        task,
        questionnaire_started_at=datetime(2026, 4, 1, 8, 0, tzinfo=UTC),
    )

    assert task_has_started_questionnaire_work(task, artifact=artifact) is True
    assert task_work_artifact_has_questionnaire_work(artifact) is True


def test_task_has_started_questionnaire_work_returns_false_before_questionnaire_work() -> None:
    task = _task()

    assert task_has_started_questionnaire_work(task) is False


def test_task_has_started_questionnaire_work_prefers_artifact_step() -> None:
    task = _task()
    artifact = _artifact(task, task_step=TaskStep.UTILITY_QUESTIONNAIRE)

    assert task_has_started_questionnaire_work(task, artifact=artifact) is True


def test_task_step_for_task_read_prefers_explicit_artifact_step() -> None:
    task = _task()
    artifact = _artifact(task, task_step=TaskStep.UPDATED_PLAN)

    assert task_step_for_task_read(None, task=task, artifact=artifact) == TaskStep.UPDATED_PLAN
