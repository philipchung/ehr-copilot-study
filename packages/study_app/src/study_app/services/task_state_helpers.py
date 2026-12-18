"""Shared task-step semantics used by read models and planners."""

from __future__ import annotations

from typing import Any, overload

from sqlalchemy import case as sa_case
from sqlalchemy import func
from sqlalchemy.orm import object_session
from sqlmodel import Session
from study_app.models import Task, TaskStatus, TaskStep, TaskWorkArtifact, TaskWorkArtifactStatus
from study_app.services.task_work_artifact_read_policy import (
    TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUSES,
)
from study_app.sqltypes import sql_attr

TASK_STAGE_ASSIGNED = "assigned"
TASK_STAGE_OPTIONS = (
    TASK_STAGE_ASSIGNED,
    TaskStep.MANUAL_CHART_REVIEW.value,
    TaskStep.INITIAL_PLAN.value,
    TaskStep.CHAT_EHR_CHART_REVIEW.value,
    TaskStep.UPDATED_PLAN.value,
    TaskStep.PLAN.value,
    TaskStep.UTILITY_QUESTIONNAIRE.value,
    TaskStep.EFFICIENCY_QUESTIONNAIRE.value,
    TaskStep.SUBMITTED.value,
)


@overload
def coerce_task_step(task_step: TaskStep | str) -> TaskStep: ...


@overload
def coerce_task_step(task_step: TaskStep | str | None) -> TaskStep | None: ...


def coerce_task_step(task_step: TaskStep | str | None) -> TaskStep | None:
    if task_step is None:
        return None
    if isinstance(task_step, TaskStep):
        return task_step
    return TaskStep(str(task_step))


def current_work_artifact_for_task_read(
    session: Session | None,
    *,
    task: Task | None,
) -> TaskWorkArtifact | None:
    if task is None or task.current_work_artifact_id is None:
        return None
    db_session = session or object_session(task)
    if db_session is None:
        return None
    artifact = db_session.get(TaskWorkArtifact, task.current_work_artifact_id)
    if artifact is None:
        return None
    if (
        artifact.task_id != task.id
        or artifact.case_id != task.case_id
        or str(artifact.role) != str(task.role)
    ):
        return None
    return artifact


def task_step_for_task_read(
    session: Session | None,
    *,
    task: Task,
    artifact: TaskWorkArtifact | None = None,
    task_step: TaskStep | str | None = None,
) -> TaskStep:
    if task_step is not None:
        return coerce_task_step(task_step) or TaskStep.TASK_STARTED
    current_artifact = artifact or current_work_artifact_for_task_read(session, task=task)
    if current_artifact is not None:
        return coerce_task_step(current_artifact.task_step) or TaskStep.TASK_STARTED
    return TaskStep.TASK_STARTED


def task_stage_for_task_read(
    *,
    task_status: TaskStatus | str | None,
    task_step: TaskStep | str | None,
) -> str:
    normalized_step = (
        task_step.value
        if isinstance(task_step, TaskStep)
        else str(task_step)
        if task_step is not None
        else TaskStep.TASK_STARTED.value
    )
    normalized_status = (
        task_status.value
        if isinstance(task_status, TaskStatus)
        else str(task_status)
        if task_status is not None
        else None
    )
    if normalized_step == TaskStep.TASK_STARTED.value:
        return (
            TASK_STAGE_ASSIGNED
            if normalized_status in {TaskStatus.TASK_ASSIGNED.value, "assigned"}
            else TaskStep.PLAN.value
        )
    return normalized_step


def task_stage_expression(
    *,
    task_status_column: Any | None = None,
    task_step_column: Any | None = None,
    task=Task,
    work_artifact=TaskWorkArtifact,
):
    normalized_step_column = func.coalesce(
        task_step_column if task_step_column is not None else sql_attr(work_artifact.task_step),
        TaskStep.TASK_STARTED.value,
    )
    status_column = task_status_column if task_status_column is not None else sql_attr(task.status)
    return sa_case(
        (
            (normalized_step_column == TaskStep.TASK_STARTED.value)
            & status_column.in_((TaskStatus.TASK_ASSIGNED.value, "assigned")),
            TASK_STAGE_ASSIGNED,
        ),
        (normalized_step_column == TaskStep.TASK_STARTED.value, TaskStep.PLAN.value),
        else_=normalized_step_column,
    )


def task_stage_sort_expression(task_stage_column):
    return sa_case(
        *[
            (task_stage_column == value, ordinal)
            for ordinal, value in enumerate(TASK_STAGE_OPTIONS)
        ],
        else_=len(TASK_STAGE_OPTIONS),
    )


def task_stage_label(value: str) -> str:
    return {
        TASK_STAGE_ASSIGNED: "Assigned",
        TaskStep.MANUAL_CHART_REVIEW.value: "Manual Chart Review & Plan",
        TaskStep.INITIAL_PLAN.value: "Manual Chart Review & Plan",
        TaskStep.CHAT_EHR_CHART_REVIEW.value: "ChatEHR Chart Review",
        TaskStep.UPDATED_PLAN.value: "Updated Plan",
        TaskStep.PLAN.value: "Plan",
        TaskStep.UTILITY_QUESTIONNAIRE.value: "Utility Questionnaire",
        TaskStep.EFFICIENCY_QUESTIONNAIRE.value: "Efficiency Questionnaire",
        TaskStep.SUBMITTED.value: "Submitted",
    }.get(value, " ".join(part.capitalize() for part in str(value).split("_")))


def task_work_artifact_is_locked_or_submitted(
    artifact: TaskWorkArtifact | None,
    *,
    task_step: TaskStep | str | None = None,
    submitted_at=None,
    locked_at=None,
) -> bool:
    if artifact is None:
        return False
    current_step = (
        coerce_task_step(task_step)
        if task_step is not None
        else coerce_task_step(artifact.task_step)
    )
    artifact_status = TaskWorkArtifactStatus(str(artifact.status))
    return bool(
        (locked_at if locked_at is not None else artifact.locked_at)
        or (submitted_at if submitted_at is not None else artifact.submitted_at)
        or current_step == TaskStep.SUBMITTED
        or artifact_status in TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUSES
    )


def task_work_artifact_has_questionnaire_work(
    artifact: TaskWorkArtifact | None,
    *,
    task_step: TaskStep | str | None = None,
    questionnaire_started_at=None,
) -> bool:
    if artifact is None:
        return False
    current_step = (
        coerce_task_step(task_step)
        if task_step is not None
        else coerce_task_step(artifact.task_step)
    )
    return bool(
        (
            questionnaire_started_at
            if questionnaire_started_at is not None
            else artifact.questionnaire_started_at
        )
        or current_step
        in {
            TaskStep.UTILITY_QUESTIONNAIRE,
            TaskStep.EFFICIENCY_QUESTIONNAIRE,
        }
    )


def task_is_locked_or_submitted(
    task: Task | None,
    *,
    artifact: TaskWorkArtifact | None = None,
    task_step: TaskStep | str | None = None,
    submitted_at=None,
    locked_at=None,
) -> bool:
    if task is None:
        return False
    if TaskStatus(str(task.status)) == TaskStatus.TASK_LOCKED:
        return True
    current_artifact = artifact or current_work_artifact_for_task_read(None, task=task)
    current_step = (
        coerce_task_step(task_step)
        if task_step is not None
        else (
            coerce_task_step(current_artifact.task_step)
            if current_artifact is not None
            else TaskStep.TASK_STARTED
        )
    )
    artifact_status = (
        TaskWorkArtifactStatus(str(current_artifact.status))
        if current_artifact is not None
        else None
    )
    return bool(
        (locked_at if locked_at is not None else getattr(current_artifact, "locked_at", None))
        or (
            submitted_at
            if submitted_at is not None
            else getattr(current_artifact, "submitted_at", None)
        )
        or current_step == TaskStep.SUBMITTED
        or artifact_status in TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUSES
    )


def task_has_started_questionnaire_work(
    task: Task | None,
    *,
    artifact: TaskWorkArtifact | None = None,
    task_step: TaskStep | str | None = None,
    questionnaire_started_at=None,
) -> bool:
    if task is None:
        return False
    current_artifact = artifact or current_work_artifact_for_task_read(None, task=task)
    current_step = (
        coerce_task_step(task_step)
        if task_step is not None
        else (
            coerce_task_step(current_artifact.task_step)
            if current_artifact is not None
            else TaskStep.TASK_STARTED
        )
    )
    return bool(
        (
            questionnaire_started_at
            if questionnaire_started_at is not None
            else getattr(current_artifact, "questionnaire_started_at", None)
        )
        or current_step
        in {
            TaskStep.UTILITY_QUESTIONNAIRE,
            TaskStep.EFFICIENCY_QUESTIONNAIRE,
        }
    )
