"""Task/work-artifact status compatibility rules."""

from __future__ import annotations

from study_app.models import TaskStatus, TaskWorkArtifactStatus
from study_app.services.task_work_artifact_read_policy import (
    CURRENT_ACTIVE_TASK_WORK_ARTIFACT_STATUSES,
    TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUSES,
)

RESUMABLE_ARTIFACT_STATUSES = {
    TaskWorkArtifactStatus.ACTIVE,
    TaskWorkArtifactStatus.RELEASED,
}
CURRENT_ACTIVE_ARTIFACT_STATUSES = CURRENT_ACTIVE_TASK_WORK_ARTIFACT_STATUSES
TERMINAL_ARTIFACT_STATUSES = TERMINAL_COMPLETION_TASK_WORK_ARTIFACT_STATUSES
CURRENT_ARTIFACT_STATUSES_BY_TASK_STATUS = {
    TaskStatus.TASK_ASSIGNED: CURRENT_ACTIVE_ARTIFACT_STATUSES,
    TaskStatus.TASK_IN_PROGRESS: CURRENT_ACTIVE_ARTIFACT_STATUSES,
    TaskStatus.TASK_OVERDUE_WARNING: CURRENT_ACTIVE_ARTIFACT_STATUSES,
    TaskStatus.TASK_OVERDUE_ESCALATED: CURRENT_ACTIVE_ARTIFACT_STATUSES,
    TaskStatus.TASK_LOCKED: TERMINAL_ARTIFACT_STATUSES,
    TaskStatus.TASK_NEEDS_REASSIGNMENT: set(),
    TaskStatus.TASK_SUPERSEDED: set(),
}


def coerce_task_work_artifact_status(
    status: TaskWorkArtifactStatus | str,
) -> TaskWorkArtifactStatus:
    return (
        status
        if isinstance(status, TaskWorkArtifactStatus)
        else TaskWorkArtifactStatus(str(status))
    )


def task_work_artifact_status_matches_task(
    *,
    task_status: TaskStatus | str,
    artifact_status: TaskWorkArtifactStatus | str,
) -> bool:
    normalized_task_status = (
        task_status if isinstance(task_status, TaskStatus) else TaskStatus(str(task_status))
    )
    normalized_artifact_status = coerce_task_work_artifact_status(artifact_status)
    return (
        normalized_artifact_status
        in CURRENT_ARTIFACT_STATUSES_BY_TASK_STATUS[normalized_task_status]
    )
