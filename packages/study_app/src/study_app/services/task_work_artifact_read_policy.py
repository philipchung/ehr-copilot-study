"""Read-only loading and selection policy for task work artifacts."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, case
from sqlmodel import Session, select
from study_app.models import Task, TaskWorkArtifact, TaskWorkArtifactStatus
from study_app.sqltypes import sql_attr

PRESERVED_TASK_WORK_ARTIFACT_STATUS_VALUES = (
    TaskWorkArtifactStatus.ACTIVE.value,
    TaskWorkArtifactStatus.RELEASED.value,
    TaskWorkArtifactStatus.SUBMITTED.value,
    TaskWorkArtifactStatus.LOCKED.value,
)
PRESERVED_TASK_WORK_ARTIFACT_STATUSES = frozenset(
    TaskWorkArtifactStatus(value) for value in PRESERVED_TASK_WORK_ARTIFACT_STATUS_VALUES
)
TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUS_VALUES = (
    TaskWorkArtifactStatus.SUBMITTED.value,
    TaskWorkArtifactStatus.LOCKED.value,
)
TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUSES = frozenset(
    TaskWorkArtifactStatus(value) for value in TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUS_VALUES
)
CURRENT_ACTIVE_TASK_WORK_ARTIFACT_STATUSES = frozenset({TaskWorkArtifactStatus.ACTIVE})

TaskWorkArtifactStatusFilter = Iterable[TaskWorkArtifactStatus | str] | None
TaskArtifactsByTaskId = dict[object, list[TaskWorkArtifact]]


@dataclass(frozen=True, slots=True)
class TaskWorkArtifactReadPolicy:
    name: str
    statuses: tuple[TaskWorkArtifactStatus, ...] | None


FULL_HISTORY_TASK_WORK_ARTIFACT_POLICY = TaskWorkArtifactReadPolicy(
    name="full_history",
    statuses=None,
)
PRESERVED_TASK_WORK_ARTIFACT_POLICY = TaskWorkArtifactReadPolicy(
    name="preserved",
    statuses=tuple(
        TaskWorkArtifactStatus(value) for value in PRESERVED_TASK_WORK_ARTIFACT_STATUS_VALUES
    ),
)


def _coerce_statuses(
    statuses: TaskWorkArtifactStatusFilter,
) -> tuple[TaskWorkArtifactStatus, ...] | None:
    if statuses is None:
        return None
    return tuple(
        status
        if isinstance(status, TaskWorkArtifactStatus)
        else TaskWorkArtifactStatus(str(status))
        for status in statuses
    )


def load_task_work_artifacts_for_tasks(
    session: Session,
    *,
    tasks: Iterable[Task],
    statuses: TaskWorkArtifactStatusFilter = None,
    policy: TaskWorkArtifactReadPolicy | None = None,
) -> TaskArtifactsByTaskId:
    """Load artifacts for tasks in deterministic newest-first order.

    ``statuses=None`` intentionally means full history, including abandoned and
    superseded artifacts. Callers that need live/progress semantics should pass
    ``PRESERVED_TASK_WORK_ARTIFACT_STATUSES`` explicitly.
    """

    if policy is not None:
        statuses = policy.statuses
    task_list = list(tasks)
    task_ids = tuple(task.id for task in task_list if getattr(task, "id", None) is not None)
    if not task_ids:
        return {}
    artifacts_by_task_id: TaskArtifactsByTaskId = {task.id: [] for task in task_list}
    normalized_statuses = _coerce_statuses(statuses)
    if normalized_statuses == ():
        return artifacts_by_task_id

    statement = (
        select(TaskWorkArtifact)
        .join(Task, task_work_artifact_matches_task_predicate())
        .where(sql_attr(Task.id).in_(task_ids))
    )
    if normalized_statuses is not None:
        statement = statement.where(sql_attr(TaskWorkArtifact.status).in_(normalized_statuses))
    statement = statement.order_by(
        sql_attr(TaskWorkArtifact.updated_at).desc(),
        sql_attr(TaskWorkArtifact.created_at).desc(),
        sql_attr(TaskWorkArtifact.id).desc(),
    )
    for artifact in session.exec(statement).all():
        artifacts_by_task_id.setdefault(artifact.task_id, []).append(artifact)
    return artifacts_by_task_id


def load_preserved_task_work_artifacts_for_tasks(
    session: Session,
    *,
    tasks: Iterable[Task],
) -> TaskArtifactsByTaskId:
    return load_task_work_artifacts_for_tasks(
        session,
        tasks=tasks,
        policy=PRESERVED_TASK_WORK_ARTIFACT_POLICY,
    )


def load_full_history_task_work_artifacts_for_tasks(
    session: Session,
    *,
    tasks: Iterable[Task],
) -> TaskArtifactsByTaskId:
    return load_task_work_artifacts_for_tasks(
        session,
        tasks=tasks,
        policy=FULL_HISTORY_TASK_WORK_ARTIFACT_POLICY,
    )


def _coerce_artifact_status(status: TaskWorkArtifactStatus | str) -> TaskWorkArtifactStatus:
    return (
        status
        if isinstance(status, TaskWorkArtifactStatus)
        else TaskWorkArtifactStatus(str(status))
    )


def _artifacts_for_task(
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
    *,
    statuses: TaskWorkArtifactStatusFilter = None,
    owner_user_id: UUID | None = None,
) -> list[TaskWorkArtifact]:
    if task is None:
        return []
    normalized_statuses = _coerce_statuses(statuses)
    artifacts = list(artifacts_by_task_id.get(task.id, []))
    if normalized_statuses is not None:
        status_set = set(normalized_statuses)
        artifacts = [
            artifact
            for artifact in artifacts
            if _coerce_artifact_status(artifact.status) in status_set
        ]
    if owner_user_id is not None:
        artifacts = [artifact for artifact in artifacts if artifact.owner_user_id == owner_user_id]
    return artifacts


def select_current_or_latest_work_artifact(
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
    *,
    statuses: TaskWorkArtifactStatusFilter = None,
) -> TaskWorkArtifact | None:
    if task is None:
        return None
    artifacts = _artifacts_for_task(task, artifacts_by_task_id, statuses=statuses)
    current_work_artifact_id = getattr(task, "current_work_artifact_id", None)
    if current_work_artifact_id is not None:
        current_artifact = next(
            (artifact for artifact in artifacts if artifact.id == current_work_artifact_id),
            None,
        )
        if current_artifact is not None:
            return current_artifact
    return artifacts[0] if artifacts else None


def select_current_or_latest_preserved_work_artifact(
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
) -> TaskWorkArtifact | None:
    return select_current_or_latest_work_artifact(
        task,
        artifacts_by_task_id,
        statuses=PRESERVED_TASK_WORK_ARTIFACT_STATUSES,
    )


def select_current_or_latest_history_work_artifact(
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
) -> TaskWorkArtifact | None:
    return select_current_or_latest_work_artifact(task, artifacts_by_task_id)


def select_current_work_artifact(
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
) -> TaskWorkArtifact | None:
    if task is None or getattr(task, "current_work_artifact_id", None) is None:
        return None
    return next(
        (
            artifact
            for artifact in artifacts_by_task_id.get(task.id, [])
            if artifact.id == task.current_work_artifact_id
        ),
        None,
    )


def select_current_active_work_artifact(
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
) -> TaskWorkArtifact | None:
    artifact = select_current_work_artifact(task, artifacts_by_task_id)
    if artifact is None:
        return None
    return (
        artifact
        if _coerce_artifact_status(artifact.status) in CURRENT_ACTIVE_TASK_WORK_ARTIFACT_STATUSES
        else None
    )


def task_work_artifact_completion_datetime(
    artifact: TaskWorkArtifact | None,
) -> datetime | None:
    if artifact is None:
        return None
    values = [
        value
        for value in (
            getattr(artifact, "locked_at", None),
            getattr(artifact, "submitted_at", None),
        )
        if value is not None
    ]
    return max(values) if values else None


def task_work_artifact_has_terminal_completion(
    artifact: TaskWorkArtifact | None,
) -> bool:
    if artifact is None:
        return False
    return (
        _coerce_artifact_status(artifact.status) in TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUSES
        and task_work_artifact_completion_datetime(artifact) is not None
    )


def task_work_artifact_completion_datetime_expression(*, artifact=TaskWorkArtifact):
    locked_at = sql_attr(artifact.locked_at)
    submitted_at = sql_attr(artifact.submitted_at)
    return case(
        (locked_at.is_(None), submitted_at),
        (submitted_at.is_(None), locked_at),
        (locked_at >= submitted_at, locked_at),
        else_=submitted_at,
    )


def task_work_artifact_terminal_completion_predicate(*, artifact=TaskWorkArtifact):
    return and_(
        sql_attr(artifact.status).in_(TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUS_VALUES),
        task_work_artifact_completion_datetime_expression(artifact=artifact).is_not(None),
    )


def task_work_artifact_matches_task_predicate(*, artifact=TaskWorkArtifact, task=Task):
    return and_(
        sql_attr(artifact.task_id) == sql_attr(task.id),
        sql_attr(artifact.case_id) == sql_attr(task.case_id),
        sql_attr(artifact.role) == sql_attr(task.role),
    )


def current_live_task_work_artifact_join_condition(
    *,
    task=Task,
    artifact=TaskWorkArtifact,
):
    return and_(
        sql_attr(task.current_work_artifact_id) == sql_attr(artifact.id),
        task_work_artifact_matches_task_predicate(task=task, artifact=artifact),
    )


def latest_terminal_completion_task_work_artifact_exists_condition(
    *,
    task=Task,
    artifact=TaskWorkArtifact,
):
    return (
        select(artifact.id)
        .where(
            task_work_artifact_matches_task_predicate(task=task, artifact=artifact),
            task_work_artifact_terminal_completion_predicate(artifact=artifact),
        )
        .exists()
    )


def _datetime_sort_value(value: datetime | None) -> float:
    return value.timestamp() if value is not None else float("-inf")


def select_latest_terminal_completion_work_artifact(
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
    *,
    owner_user_id: UUID | None = None,
) -> TaskWorkArtifact | None:
    candidates = [
        artifact
        for artifact in _artifacts_for_task(
            task,
            artifacts_by_task_id,
            statuses=TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUSES,
            owner_user_id=owner_user_id,
        )
        if task_work_artifact_has_terminal_completion(artifact)
    ]
    if not candidates:
        return None
    return max(
        candidates,
        key=lambda artifact: (
            _datetime_sort_value(task_work_artifact_completion_datetime(artifact)),
            _datetime_sort_value(getattr(artifact, "updated_at", None)),
            _datetime_sort_value(getattr(artifact, "created_at", None)),
            str(artifact.id),
        ),
    )


def select_latest_terminal_completion_work_artifact_for_owner(
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
    *,
    owner_user_id: UUID,
) -> TaskWorkArtifact | None:
    return select_latest_terminal_completion_work_artifact(
        task,
        artifacts_by_task_id,
        owner_user_id=owner_user_id,
    )


def latest_task_work_artifact_datetime(
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
    field_name: str,
    *,
    statuses: TaskWorkArtifactStatusFilter = None,
    owner_user_id: UUID | None = None,
) -> datetime | None:
    values = [
        value
        for artifact in _artifacts_for_task(
            task,
            artifacts_by_task_id,
            statuses=statuses,
            owner_user_id=owner_user_id,
        )
        if (value := getattr(artifact, field_name, None)) is not None
    ]
    return max(values) if values else None


def terminal_work_artifact_datetime(
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
    field_name: str,
    *,
    owner_user_id: UUID | None = None,
) -> datetime | None:
    return latest_task_work_artifact_datetime(
        task,
        artifacts_by_task_id,
        field_name,
        statuses=TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUSES,
        owner_user_id=owner_user_id,
    )


def terminal_completion_datetime(
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
    *,
    owner_user_id: UUID | None = None,
) -> datetime | None:
    return task_work_artifact_completion_datetime(
        select_latest_terminal_completion_work_artifact(
            task,
            artifacts_by_task_id,
            owner_user_id=owner_user_id,
        )
    )


def terminal_completion_datetime_for_owner(
    task: Any | None,
    artifacts_by_task_id: TaskArtifactsByTaskId,
    *,
    owner_user_id: UUID,
) -> datetime | None:
    return task_work_artifact_completion_datetime(
        select_latest_terminal_completion_work_artifact_for_owner(
            task,
            artifacts_by_task_id,
            owner_user_id=owner_user_id,
        )
    )
