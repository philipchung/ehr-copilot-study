"""Shared study-progress analytics for rater and admin progress pages."""

from __future__ import annotations

from collections import Counter
from uuid import UUID

from sqlmodel import Session
from study_app.config import Settings
from study_app.models import Case, CaseStatus, RuntimeSettings, StudyBlock, StudyRole, Task
from study_app.schemas_operations import (
    StudyProgressOverviewResponse,
    StudyProgressRow,
    StudyProgressSnapshot,
    StudyProgressSpecialtyDistribution,
    StudyProgressSpecialtyDistributionModes,
    StudyProgressStatusBucket,
    StudyProgressTaskCompletionSeries,
)
from study_app.services.progress_metrics import (
    ANALYZABLE_CASE_STATUSES,
    TaskArtifactsByTaskId,
    all_non_void_cases,
    anes_a_eval_in_progress,
    build_case_block_completion_series,
    build_daily_completion_series,
    build_specialty_count_map,
    build_specialty_counts_by_block,
    coerce_case_status,
    phase_1_complete,
    resolve_progress_clock,
    sorted_recent_blocks,
    task_completion_events,
    task_in_progress,
    task_locked,
    task_needs_assignment,
    tasks_by_case_role,
    tasks_for_cases,
)
from study_app.services.runtime_settings import effective_runtime_settings, load_runtime_settings
from study_app.services.task_work_artifact_read_policy import (
    PRESERVED_TASK_WORK_ARTIFACT_STATUSES,
    load_task_work_artifacts_for_tasks,
)


def _build_study_snapshot(cases: list[Case]) -> StudyProgressSnapshot:
    phase_1_completed = sum(
        1 for case in cases if coerce_case_status(case.status) in ANALYZABLE_CASE_STATUSES
    )
    phase_1_in_progress = sum(
        1 for case in cases if coerce_case_status(case.status) == CaseStatus.CASE_PHASE_1_ACTIVE
    )
    phase_2_completed = sum(
        1 for case in cases if coerce_case_status(case.status) == CaseStatus.CASE_COMPLETE
    )
    phase_2_in_progress = sum(
        1
        for case in cases
        if coerce_case_status(case.status)
        in {CaseStatus.CASE_PHASE_1_READY, CaseStatus.CASE_PHASE_2_ACTIVE}
    )
    return StudyProgressSnapshot(
        total_case_count=len(cases),
        phase_1_completed_case_count=phase_1_completed,
        phase_1_in_progress_case_count=phase_1_in_progress,
        phase_2_completed_case_count=phase_2_completed,
        phase_2_in_progress_case_count=phase_2_in_progress,
    )


def _specialty_distribution_for_cases(
    *,
    cases: list[Case],
    recent_blocks: list[StudyBlock],
) -> StudyProgressSpecialtyDistribution:
    return StudyProgressSpecialtyDistribution(
        specialty_counts=build_specialty_count_map(cases),
        specialty_counts_by_block=build_specialty_counts_by_block(
            cases=cases,
            recent_blocks=recent_blocks,
            block_lens="assignment",
        ),
    )


def _build_specialty_distribution(
    *,
    cases: list[Case],
    recent_blocks: list[StudyBlock],
    task_map: dict[tuple[object, StudyRole], Task],
    artifacts_by_task_id: TaskArtifactsByTaskId,
) -> StudyProgressSpecialtyDistributionModes:
    analyzable_cases = [
        case
        for case in cases
        if phase_1_complete(
            case,
            task_map.get((case.id, StudyRole.A)),
            artifacts_by_task_id=artifacts_by_task_id,
        )
    ]
    subset_cases = [case for case in analyzable_cases if case.subset_selected is True]
    return StudyProgressSpecialtyDistributionModes(
        all_cases=_specialty_distribution_for_cases(
            cases=analyzable_cases,
            recent_blocks=recent_blocks,
        ),
        subset_cases=_specialty_distribution_for_cases(
            cases=subset_cases,
            recent_blocks=recent_blocks,
        ),
    )


def _build_status_buckets(
    counts: Counter[str],
    *,
    statuses: list[tuple[str, str]],
) -> list[StudyProgressStatusBucket]:
    return [
        StudyProgressStatusBucket(key=key, label=label, count=counts.get(key, 0))
        for key, label in statuses
    ]


def _build_anes_a_workflow_progress_row(
    *,
    cases: list[Case],
    task_map: dict[tuple[object, StudyRole], Task],
    runtime: RuntimeSettings,
    artifacts_by_task_id: TaskArtifactsByTaskId,
) -> StudyProgressRow:
    counts: Counter[str] = Counter()
    for case in cases:
        a_task = task_map.get((case.id, StudyRole.A))
        status_key = (
            "completed"
            if phase_1_complete(case, a_task, artifacts_by_task_id=artifacts_by_task_id)
            else "in_progress"
        )
        counts[status_key] += 1
    return StudyProgressRow(
        key="anes_a_workflow",
        label="Chart Review & Plan Creation",
        subtitle="Shared Phase 1 accrual across all index cases.",
        completed_case_count=counts.get("completed", 0),
        goal_case_count=runtime.component_1_goal_cases,
        status_buckets=_build_status_buckets(
            counts,
            statuses=[
                ("in_progress", "In Progress"),
                ("completed", "Completed"),
            ],
        ),
    )


def _build_component_progress_rows(
    *,
    cases: list[Case],
    task_map: dict[tuple[object, StudyRole], Task],
    runtime: RuntimeSettings,
    artifacts_by_task_id: TaskArtifactsByTaskId,
) -> list[StudyProgressRow]:
    component_1_counts: Counter[str] = Counter()
    for case in cases:
        a_task = task_map.get((case.id, StudyRole.A))
        b_task = task_map.get((case.id, StudyRole.B))
        if task_locked(b_task, artifacts_by_task_id=artifacts_by_task_id):
            component_1_counts["complete"] += 1
        elif not phase_1_complete(case, a_task, artifacts_by_task_id=artifacts_by_task_id):
            component_1_counts["phase_1_in_progress"] += 1
        elif task_needs_assignment(b_task):
            component_1_counts["ready_for_anes_b"] += 1
        elif task_in_progress(b_task, artifacts_by_task_id=artifacts_by_task_id):
            component_1_counts["anes_b_in_progress"] += 1
        else:
            component_1_counts["anes_b_assigned"] += 1

    subset_cases = [case for case in cases if case.subset_selected is True]

    component_2_counts: Counter[str] = Counter()
    component_3_counts: Counter[str] = Counter()
    component_4_counts: Counter[str] = Counter()
    for case in subset_cases:
        a_task = task_map.get((case.id, StudyRole.A))
        c_task = task_map.get((case.id, StudyRole.C))
        d_task = task_map.get((case.id, StudyRole.D))

        if task_locked(a_task, artifacts_by_task_id=artifacts_by_task_id):
            component_2_counts["complete"] += 1
        elif anes_a_eval_in_progress(a_task, artifacts_by_task_id=artifacts_by_task_id):
            component_2_counts["anes_a_eval_in_progress"] += 1
        else:
            component_2_counts["awaiting_anes_a_eval"] += 1

        if task_locked(c_task, artifacts_by_task_id=artifacts_by_task_id):
            component_3_counts["complete"] += 1
        elif task_needs_assignment(c_task):
            component_3_counts["waiting_for_anes_c"] += 1
        elif task_in_progress(c_task, artifacts_by_task_id=artifacts_by_task_id):
            component_3_counts["anes_c_in_progress"] += 1
        else:
            component_3_counts["anes_c_assigned"] += 1

        if task_locked(d_task, artifacts_by_task_id=artifacts_by_task_id):
            component_4_counts["complete"] += 1
        elif task_needs_assignment(d_task):
            component_4_counts["waiting_for_anes_d"] += 1
        elif task_in_progress(d_task, artifacts_by_task_id=artifacts_by_task_id):
            component_4_counts["anes_d_in_progress"] += 1
        else:
            component_4_counts["anes_d_assigned"] += 1

    return [
        StudyProgressRow(
            key="study_component_1",
            label="Study Component 1",
            subtitle="Anes-B Evaluation (independent utility)",
            completed_case_count=component_1_counts.get("complete", 0),
            goal_case_count=runtime.component_1_goal_cases,
            status_buckets=_build_status_buckets(
                component_1_counts,
                statuses=[
                    ("phase_1_in_progress", "Phase 1 In Progress"),
                    ("ready_for_anes_b", "Ready for Anes-B"),
                    ("anes_b_assigned", "Anes-B Assigned"),
                    ("anes_b_in_progress", "Anes-B In Progress"),
                    ("complete", "Complete"),
                ],
            ),
        ),
        StudyProgressRow(
            key="study_component_2",
            label="Study Component 2",
            subtitle="Anes-A Evaluation (self-assessed utility)",
            completed_case_count=component_2_counts.get("complete", 0),
            goal_case_count=runtime.component_2_goal_cases,
            status_buckets=_build_status_buckets(
                component_2_counts,
                statuses=[
                    ("awaiting_anes_a_eval", "Awaiting Anes-A Evaluation"),
                    ("anes_a_eval_in_progress", "Anes-A Evaluation In Progress"),
                    ("complete", "Complete"),
                ],
            ),
        ),
        StudyProgressRow(
            key="study_component_3",
            label="Study Component 3",
            subtitle="Anes-C Evaluation (inter-rater agreement)",
            completed_case_count=component_3_counts.get("complete", 0),
            goal_case_count=runtime.component_3_goal_cases,
            status_buckets=_build_status_buckets(
                component_3_counts,
                statuses=[
                    ("waiting_for_anes_c", "Waiting for Anes-C"),
                    ("anes_c_assigned", "Anes-C Assigned"),
                    ("anes_c_in_progress", "Anes-C In Progress"),
                    ("complete", "Complete"),
                ],
            ),
        ),
        StudyProgressRow(
            key="study_component_4",
            label="Study Component 4",
            subtitle="Anes-D Evaluation (efficiency)",
            completed_case_count=component_4_counts.get("complete", 0),
            goal_case_count=runtime.component_4_goal_cases,
            status_buckets=_build_status_buckets(
                component_4_counts,
                statuses=[
                    ("waiting_for_anes_d", "Waiting for Anes-D"),
                    ("anes_d_assigned", "Anes-D Assigned"),
                    ("anes_d_in_progress", "Anes-D In Progress"),
                    ("complete", "Complete"),
                ],
            ),
        ),
    ]


def build_study_goal_progress_rows(
    session: Session,
    *,
    settings: Settings | None = None,
) -> tuple[StudyProgressRow, tuple[StudyProgressRow, ...]]:
    """Load only the canonical rows needed for goal enforcement and notifications."""

    resolved_settings, _today = resolve_progress_clock(session, settings=settings)
    runtime = effective_runtime_settings(
        load_runtime_settings(session),
        settings=resolved_settings,
    )
    cases = all_non_void_cases(session)
    tasks = tasks_for_cases(session, case_ids=[case.id for case in cases])
    task_map = tasks_by_case_role(tasks)
    artifacts_by_task_id = load_task_work_artifacts_for_tasks(
        session,
        tasks=tasks,
        statuses=PRESERVED_TASK_WORK_ARTIFACT_STATUSES,
    )
    anes_a_row = _build_anes_a_workflow_progress_row(
        cases=cases,
        task_map=task_map,
        runtime=runtime,
        artifacts_by_task_id=artifacts_by_task_id,
    )
    component_rows = tuple(
        _build_component_progress_rows(
            cases=cases,
            task_map=task_map,
            runtime=runtime,
            artifacts_by_task_id=artifacts_by_task_id,
        )
    )
    return anes_a_row, component_rows


def build_study_progress_overview(
    session: Session,
    *,
    settings: Settings | None = None,
    owner_user_ids: set[UUID] | None = None,
) -> StudyProgressOverviewResponse:
    resolved_settings, today = resolve_progress_clock(session, settings=settings)
    runtime = effective_runtime_settings(
        load_runtime_settings(session),
        settings=resolved_settings,
    )
    cases = all_non_void_cases(session, owner_user_ids=owner_user_ids)
    tasks = tasks_for_cases(session, case_ids=[case.id for case in cases])
    task_map = tasks_by_case_role(tasks)
    artifacts_by_task_id = load_task_work_artifacts_for_tasks(
        session,
        tasks=tasks,
        statuses=PRESERVED_TASK_WORK_ARTIFACT_STATUSES,
    )
    recent_blocks = sorted_recent_blocks(session)

    return StudyProgressOverviewResponse(
        study_snapshot=_build_study_snapshot(cases),
        completed_task_series=StudyProgressTaskCompletionSeries(
            daily=build_daily_completion_series(
                events=task_completion_events(
                    cases,
                    task_map,
                    artifacts_by_task_id=artifacts_by_task_id,
                ),
                settings=resolved_settings,
                today=today,
            ),
            by_block_8=build_case_block_completion_series(
                cases=cases,
                recent_blocks=recent_blocks,
                task_map=task_map,
                block_lens="assignment",
                artifacts_by_task_id=artifacts_by_task_id,
            ),
        ),
        anes_a_workflow_progress=_build_anes_a_workflow_progress_row(
            cases=cases,
            task_map=task_map,
            runtime=runtime,
            artifacts_by_task_id=artifacts_by_task_id,
        ),
        study_component_progress=_build_component_progress_rows(
            cases=cases,
            task_map=task_map,
            runtime=runtime,
            artifacts_by_task_id=artifacts_by_task_id,
        ),
        specialty_distribution=_build_specialty_distribution(
            cases=cases,
            recent_blocks=recent_blocks,
            task_map=task_map,
            artifacts_by_task_id=artifacts_by_task_id,
        ),
    )
