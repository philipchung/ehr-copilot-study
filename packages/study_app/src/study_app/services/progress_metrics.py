"""Shared study-progress analytics helpers."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import desc
from sqlmodel import Session, select
from study_app.config import Settings
from study_app.models import (
    Case,
    CaseStatus,
    StudyBlock,
    StudyRole,
    Task,
    TaskStatus,
    TaskWorkArtifact,
)
from study_app.schemas_operations import (
    AdminTaskCompletionSeriesBucket,
    RaterSpecialtyCountsByBlockBucket,
)
from study_app.services.study_clock import now as study_now
from study_app.services.study_clock import settings_for_session
from study_app.services.task_state_helpers import (
    task_work_artifact_has_questionnaire_work,
)
from study_app.services.task_work_artifact_read_policy import (
    PRESERVED_TASK_WORK_ARTIFACT_STATUSES,
    TaskArtifactsByTaskId,
    load_task_work_artifacts_for_tasks,
    select_current_active_work_artifact,
    select_current_work_artifact,
    task_work_artifact_has_terminal_completion,
)
from study_app.services.task_work_artifact_read_policy import (
    latest_task_work_artifact_datetime as policy_latest_task_work_artifact_datetime,
)
from study_app.services.task_work_artifact_read_policy import (
    terminal_completion_datetime as policy_terminal_completion_datetime,
)
from study_app.services.task_work_artifact_read_policy import (
    terminal_work_artifact_datetime as policy_terminal_work_artifact_datetime,
)
from study_app.specialties import SURGICAL_SPECIALTY_VALUES
from study_app.sqltypes import sql_attr

ANALYZABLE_CASE_STATUSES = {
    CaseStatus.CASE_PHASE_1_READY,
    CaseStatus.CASE_PHASE_2_ACTIVE,
    CaseStatus.CASE_COMPLETE,
}
LIVE_IN_PROGRESS_TASK_STATUSES = {
    TaskStatus.TASK_IN_PROGRESS,
    TaskStatus.TASK_OVERDUE_WARNING,
    TaskStatus.TASK_OVERDUE_ESCALATED,
}
TASK_BUCKET_TEMPLATE = {
    "chart_review_plan_creation": 0,
    "anes_a_eval": 0,
    "anes_b_eval": 0,
    "anes_c_eval": 0,
    "anes_d_eval": 0,
}
ROLE_TO_TASK_BUCKET = {
    StudyRole.A: "anes_a_eval",
    StudyRole.B: "anes_b_eval",
    StudyRole.C: "anes_c_eval",
    StudyRole.D: "anes_d_eval",
}
SECONDARY_REVIEW_ROLES = (StudyRole.B, StudyRole.C, StudyRole.D)
BlockLens = Literal["assignment", "accrual"]


def copy_task_bucket_template() -> dict[str, int]:
    return dict(TASK_BUCKET_TEMPLATE)


def coerce_case_status(status: CaseStatus | str) -> CaseStatus:
    return status if isinstance(status, CaseStatus) else CaseStatus(str(status))


def coerce_task_status(status: TaskStatus | str) -> TaskStatus:
    return status if isinstance(status, TaskStatus) else TaskStatus(str(status))


def coerce_study_role(role: StudyRole | str) -> StudyRole:
    return role if isinstance(role, StudyRole) else StudyRole(str(role))


def local_study_day_start(value: datetime, *, timezone: str) -> datetime:
    return value.astimezone(ZoneInfo(timezone)).replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )


def resolve_progress_clock(
    session: Session,
    *,
    settings: Settings | None = None,
) -> tuple[Settings, datetime]:
    resolved_settings = settings_for_session(session, settings=settings)
    today = local_study_day_start(
        study_now(session, settings=resolved_settings),
        timezone=resolved_settings.default_timezone,
    )
    return resolved_settings, today


def case_block_id_for_lens(case: Case, *, block_lens: BlockLens) -> UUID | None:
    if block_lens == "accrual":
        return case.accrual_block_id or case.block_id
    return case.block_id


def sorted_recent_blocks(session: Session, *, limit: int = 8) -> list[StudyBlock]:
    recent_blocks = list(
        session.exec(
            select(StudyBlock).order_by(desc(sql_attr(StudyBlock.start_at))).limit(limit)
        ).all()
    )
    recent_blocks.reverse()
    return recent_blocks


def all_non_void_cases(
    session: Session,
    *,
    owner_user_ids: set[UUID] | None = None,
) -> list[Case]:
    statement = select(Case).where(sql_attr(Case.status) != CaseStatus.CASE_VOID)
    if owner_user_ids is not None:
        if not owner_user_ids:
            return []
        statement = statement.where(sql_attr(Case.anes_a_user_id).in_(tuple(owner_user_ids)))
    return list(session.exec(statement).all())


def tasks_for_cases(session: Session, *, case_ids: list[object]) -> list[Task]:
    if not case_ids:
        return []
    return list(session.exec(select(Task).where(sql_attr(Task.case_id).in_(tuple(case_ids)))).all())


def tasks_by_case_role(tasks: list[Task]) -> dict[tuple[object, StudyRole], Task]:
    return {(task.case_id, coerce_study_role(task.role)): task for task in tasks}


def _work_artifacts_for_task(
    session: Session | None,
    *,
    task: Task | None,
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> list[TaskWorkArtifact]:
    if task is None:
        return []
    if artifacts_by_task_id is not None:
        return list(artifacts_by_task_id.get(task.id, []))
    if session is None:
        return []
    return load_task_work_artifacts_for_tasks(
        session,
        tasks=[task],
        statuses=PRESERVED_TASK_WORK_ARTIFACT_STATUSES,
    ).get(task.id, [])


def _policy_artifacts_by_task_id(
    session: Session | None,
    *,
    task: Task | None,
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> TaskArtifactsByTaskId:
    if task is None:
        return {}
    return {
        task.id: _work_artifacts_for_task(
            session,
            task=task,
            artifacts_by_task_id=artifacts_by_task_id,
        )
    }


def current_active_work_artifact(
    session: Session | None,
    *,
    task: Task | None,
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> TaskWorkArtifact | None:
    if task is None or task.current_work_artifact_id is None:
        return None
    artifacts = _work_artifacts_for_task(
        session,
        task=task,
        artifacts_by_task_id=artifacts_by_task_id,
    )
    return select_current_active_work_artifact(task, {task.id: artifacts})


def current_work_artifact(
    session: Session | None,
    *,
    task: Task | None,
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> TaskWorkArtifact | None:
    if task is None or task.current_work_artifact_id is None:
        return None
    artifacts = _work_artifacts_for_task(
        session,
        task=task,
        artifacts_by_task_id=artifacts_by_task_id,
    )
    return select_current_work_artifact(task, {task.id: artifacts})


def latest_work_artifact_datetime(
    session: Session | None,
    *,
    task: Task | None,
    field_name: str,
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> datetime | None:
    return policy_latest_task_work_artifact_datetime(
        task,
        _policy_artifacts_by_task_id(
            session,
            task=task,
            artifacts_by_task_id=artifacts_by_task_id,
        ),
        field_name,
    )


def terminal_completion_datetime(
    session: Session | None,
    *,
    task: Task | None,
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> datetime | None:
    return policy_terminal_completion_datetime(
        task,
        _policy_artifacts_by_task_id(
            session,
            task=task,
            artifacts_by_task_id=artifacts_by_task_id,
        ),
    )


def terminal_work_artifact_datetime(
    session: Session | None,
    *,
    task: Task | None,
    field_name: str,
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> datetime | None:
    return policy_terminal_work_artifact_datetime(
        task,
        _policy_artifacts_by_task_id(
            session,
            task=task,
            artifacts_by_task_id=artifacts_by_task_id,
        ),
        field_name,
    )


def task_locked(
    task: Task | None,
    *,
    artifact: TaskWorkArtifact | None = None,
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> bool:
    if task is None:
        return False
    current_artifact = artifact or current_work_artifact(
        None,
        task=task,
        artifacts_by_task_id=artifacts_by_task_id,
    )
    return task_work_artifact_has_terminal_completion(current_artifact)


def task_needs_assignment(task: Task | None) -> bool:
    if task is None:
        return True
    if task.assignee_user_id is None:
        return True
    return coerce_task_status(task.status) == TaskStatus.TASK_NEEDS_REASSIGNMENT


def task_in_progress(
    task: Task | None,
    *,
    artifact: TaskWorkArtifact | None = None,
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> bool:
    if task is None:
        return False
    current_artifact = artifact or current_active_work_artifact(
        None,
        task=task,
        artifacts_by_task_id=artifacts_by_task_id,
    )
    if current_artifact is not None and (
        current_artifact.questionnaire_started_at or current_artifact.started_at
    ):
        return True
    if current_artifact is not None and task_work_artifact_has_questionnaire_work(current_artifact):
        return True
    return False


def anes_a_eval_in_progress(
    task: Task | None,
    *,
    artifact: TaskWorkArtifact | None = None,
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> bool:
    if task is None:
        return False
    current_artifact = artifact or current_active_work_artifact(
        None,
        task=task,
        artifacts_by_task_id=artifacts_by_task_id,
    )
    return task_work_artifact_has_questionnaire_work(current_artifact)


def anes_a_workflow_completed_at(
    task: Task | None,
    *,
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> datetime | None:
    if task is None:
        return None
    return terminal_work_artifact_datetime(
        None,
        task=task,
        field_name="updated_plan_completed_at",
        artifacts_by_task_id=artifacts_by_task_id,
    ) or terminal_work_artifact_datetime(
        None,
        task=task,
        field_name="chat_ehr_chart_review_completed_at",
        artifacts_by_task_id=artifacts_by_task_id,
    )


def phase_1_complete(
    case: Case,
    a_task: Task | None,
    *,
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> bool:
    if a_task is not None and task_locked(a_task, artifacts_by_task_id=artifacts_by_task_id):
        return True
    return coerce_case_status(case.status) in ANALYZABLE_CASE_STATUSES


def task_completion_events(
    cases: list[Case],
    task_map: dict[tuple[object, StudyRole], Task],
    *,
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> list[tuple[datetime, str]]:
    events: list[tuple[datetime, str]] = []
    for case in cases:
        a_task = task_map.get((case.id, StudyRole.A))
        workflow_completed_at = anes_a_workflow_completed_at(
            a_task,
            artifacts_by_task_id=artifacts_by_task_id,
        )
        if workflow_completed_at is not None:
            events.append((workflow_completed_at, "chart_review_plan_creation"))
        a_locked_at = terminal_completion_datetime(
            None, task=a_task, artifacts_by_task_id=artifacts_by_task_id
        )
        if case.subset_selected is True and a_task is not None and a_locked_at is not None:
            events.append((a_locked_at, ROLE_TO_TASK_BUCKET[StudyRole.A]))
        for role in SECONDARY_REVIEW_ROLES:
            task = task_map.get((case.id, role))
            locked_at = terminal_completion_datetime(
                None, task=task, artifacts_by_task_id=artifacts_by_task_id
            )
            if task is not None and locked_at is not None:
                events.append((locked_at, ROLE_TO_TASK_BUCKET[role]))
    return events


def role_completion_events(
    tasks: list[Task],
    *,
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> list[tuple[datetime, str]]:
    events: list[tuple[datetime, str]] = []
    for task in tasks:
        locked_at = terminal_completion_datetime(
            None, task=task, artifacts_by_task_id=artifacts_by_task_id
        )
        if locked_at is None:
            continue
        role = coerce_study_role(task.role)
        task_key = ROLE_TO_TASK_BUCKET.get(role)
        if task_key is None:
            continue
        events.append((locked_at, task_key))
    return events


def build_daily_completion_series(
    *,
    events: list[tuple[datetime, str]],
    settings: Settings,
    today: datetime,
    window_days: int | None = None,
) -> list[AdminTaskCompletionSeriesBucket]:
    timezone = settings.default_timezone
    if window_days is None:
        first_day = min(
            (
                local_study_day_start(completed_at, timezone=timezone)
                for completed_at, _task_key in events
            ),
            default=today,
        )
    else:
        first_day = today - timedelta(days=window_days - 1)
    total_days = max(1, (today.date() - first_day.date()).days + 1)
    daily_buckets: list[AdminTaskCompletionSeriesBucket] = []
    for index in range(total_days):
        day_start = first_day + timedelta(days=index)
        daily_buckets.append(
            AdminTaskCompletionSeriesBucket(
                label=f"{day_start.month}/{day_start.day}",
                start_at=day_start,
                end_at=day_start + timedelta(days=1),
                tasks=copy_task_bucket_template(),
                total=0,
            )
        )
    bucket_by_day = {
        bucket.start_at.date().isoformat(): bucket
        for bucket in daily_buckets
        if bucket.start_at is not None
    }
    for completed_at, task_key in events:
        local_day = local_study_day_start(completed_at, timezone=timezone).date().isoformat()
        bucket = bucket_by_day.get(local_day)
        if bucket is None:
            continue
        bucket.tasks[task_key] += 1
        bucket.total += 1
    return daily_buckets


def build_case_block_completion_series(
    *,
    cases: list[Case],
    recent_blocks: list[StudyBlock],
    task_map: dict[tuple[object, StudyRole], Task],
    block_lens: BlockLens = "assignment",
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> list[AdminTaskCompletionSeriesBucket]:
    block_buckets = [
        AdminTaskCompletionSeriesBucket(
            label=block.display_label,
            start_at=block.start_at,
            end_at=block.end_at,
            block_id=block.id,
            tasks=copy_task_bucket_template(),
            total=0,
        )
        for block in recent_blocks
    ]
    bucket_by_block_id = {bucket.block_id: bucket for bucket in block_buckets if bucket.block_id}
    for case in cases:
        bucket = bucket_by_block_id.get(case_block_id_for_lens(case, block_lens=block_lens))
        if bucket is None:
            continue
        a_task = task_map.get((case.id, StudyRole.A))
        if (
            anes_a_workflow_completed_at(a_task, artifacts_by_task_id=artifacts_by_task_id)
            is not None
        ):
            bucket.tasks["chart_review_plan_creation"] += 1
            bucket.total += 1
        if (
            case.subset_selected is True
            and a_task is not None
            and terminal_completion_datetime(
                None, task=a_task, artifacts_by_task_id=artifacts_by_task_id
            )
            is not None
        ):
            bucket.tasks[ROLE_TO_TASK_BUCKET[StudyRole.A]] += 1
            bucket.total += 1
        for role in SECONDARY_REVIEW_ROLES:
            task = task_map.get((case.id, role))
            if (
                task is not None
                and terminal_completion_datetime(
                    None, task=task, artifacts_by_task_id=artifacts_by_task_id
                )
                is not None
            ):
                bucket.tasks[ROLE_TO_TASK_BUCKET[role]] += 1
                bucket.total += 1
    return block_buckets


def build_role_block_completion_series(
    *,
    tasks: list[Task],
    recent_blocks: list[StudyBlock],
    case_by_id: dict[object, Case],
    block_lens: BlockLens = "assignment",
    artifacts_by_task_id: TaskArtifactsByTaskId | None = None,
) -> list[AdminTaskCompletionSeriesBucket]:
    block_buckets = [
        AdminTaskCompletionSeriesBucket(
            label=block.display_label,
            start_at=block.start_at,
            end_at=block.end_at,
            block_id=block.id,
            tasks=copy_task_bucket_template(),
            total=0,
        )
        for block in recent_blocks
    ]
    bucket_by_block_id = {bucket.block_id: bucket for bucket in block_buckets if bucket.block_id}
    for task in tasks:
        if (
            terminal_completion_datetime(None, task=task, artifacts_by_task_id=artifacts_by_task_id)
            is None
        ):
            continue
        case = case_by_id.get(task.case_id)
        if case is None:
            continue
        bucket = bucket_by_block_id.get(case_block_id_for_lens(case, block_lens=block_lens))
        if bucket is None:
            continue
        task_key = ROLE_TO_TASK_BUCKET.get(coerce_study_role(task.role))
        if task_key is None:
            continue
        bucket.tasks[task_key] += 1
        bucket.total += 1
    return block_buckets


def build_specialty_count_map(cases: list[Case]) -> dict[str, int]:
    specialty_counts = Counter(case.surgical_specialty for case in cases)
    return {
        specialty: specialty_counts.get(specialty, 0) for specialty in SURGICAL_SPECIALTY_VALUES
    }


def build_specialty_counts_by_block(
    *,
    cases: list[Case],
    recent_blocks: list[StudyBlock],
    block_lens: BlockLens = "assignment",
) -> list[RaterSpecialtyCountsByBlockBucket]:
    block_buckets = [
        RaterSpecialtyCountsByBlockBucket(
            block_id=block.id,
            label=block.display_label,
            start_at=block.start_at,
            end_at=block.end_at,
            specialty_counts={specialty: 0 for specialty in SURGICAL_SPECIALTY_VALUES},
            total=0,
        )
        for block in recent_blocks
    ]
    bucket_by_block_id = {bucket.block_id: bucket for bucket in block_buckets}
    for case in cases:
        bucket = bucket_by_block_id.get(case_block_id_for_lens(case, block_lens=block_lens))
        if bucket is None:
            continue
        bucket.specialty_counts[case.surgical_specialty] = (
            bucket.specialty_counts.get(case.surgical_specialty, 0) + 1
        )
        bucket.total += 1
    return block_buckets


def low_representation_specialties_from_counts(
    specialty_counts: dict[str, int],
    *,
    count: int = 3,
) -> list[str]:
    return [
        specialty
        for specialty, _case_count in sorted(
            specialty_counts.items(),
            key=lambda item: (item[1], item[0]),
        )[:count]
    ]
