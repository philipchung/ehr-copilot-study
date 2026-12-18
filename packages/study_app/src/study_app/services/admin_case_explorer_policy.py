"""Policy helpers for admin case explorer summaries and stage derivation."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import object_session
from study_app.models import (
    Case,
    CaseStatus,
    StudyBlock,
    StudyRole,
    Task,
    TaskStep,
    TaskWorkArtifact,
)
from study_app.schemas_admin import (
    AdminCaseExplorerBlockContext,
    AdminCaseExplorerStageCount,
    AdminCaseExplorerSummary,
)
from study_app.services.admin.shared import enum_value
from study_app.services.task_work_artifact_read_policy import (
    latest_task_work_artifact_datetime,
    load_preserved_task_work_artifacts_for_tasks,
    select_latest_terminal_completion_work_artifact,
)

TASK_STAGE_DEFINITIONS = [
    ("anes_a_assigned", "Anes-A Assigned"),
    ("anes_a_workflow_in_progress", "Anes-A Workflow In Progress"),
    ("anes_a_eval_in_progress", "Anes-A Evaluation In Progress"),
    ("anes_a_complete", "Anes-A Complete"),
    ("anes_b_assigned", "Anes-B Assigned"),
    ("anes_b_eval_in_progress", "Anes-B Evaluation In Progress"),
    ("anes_b_complete", "Anes-B Complete"),
    ("anes_c_assigned", "Anes-C Assigned"),
    ("anes_c_eval_in_progress", "Anes-C Evaluation In Progress"),
    ("anes_c_complete", "Anes-C Complete"),
    ("anes_d_assigned", "Anes-D Assigned"),
    ("anes_d_eval_in_progress", "Anes-D Evaluation In Progress"),
    ("anes_d_complete", "Anes-D Complete"),
]


def _task_session(task: Task | None):
    if task is None:
        return None
    try:
        return object_session(task)
    except Exception:
        return None


def _artifacts_for_task(
    task: Task | None,
    *,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]] | None = None,
) -> list[TaskWorkArtifact]:
    if task is not None and artifacts_by_task_id is not None:
        return artifacts_by_task_id.get(getattr(task, "id", None), [])
    if task is None:
        return []
    task_id = task.id
    db_session = _task_session(task)
    if task_id is None or db_session is None:
        return []
    return load_preserved_task_work_artifacts_for_tasks(
        db_session,
        tasks=[task],
    ).get(task_id, [])


def _artifacts_for_tasks(
    tasks: list[Task],
) -> dict[object, list[TaskWorkArtifact]]:
    task_ids = tuple(task.id for task in tasks if getattr(task, "id", None) is not None)
    db_session = _task_session(tasks[0]) if tasks else None
    if not task_ids or db_session is None:
        return {}
    return load_preserved_task_work_artifacts_for_tasks(db_session, tasks=tasks)


def _policy_artifacts_by_task_id(
    task: Task | None,
    *,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]] | None = None,
) -> dict[object, list[TaskWorkArtifact]]:
    if task is None:
        return {}
    return {
        task.id: _artifacts_for_task(
            task,
            artifacts_by_task_id=artifacts_by_task_id,
        )
    }


def _latest_artifact_value(
    task: Task | None,
    field_name: str,
    *,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]] | None = None,
) -> datetime | None:
    return latest_task_work_artifact_datetime(
        task,
        _policy_artifacts_by_task_id(
            task,
            artifacts_by_task_id=artifacts_by_task_id,
        ),
        field_name,
    )


def _artifact_has_any(
    task: Task | None,
    *field_names: str,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]] | None = None,
) -> bool:
    return any(
        _latest_artifact_value(
            task,
            field_name,
            artifacts_by_task_id=artifacts_by_task_id,
        )
        is not None
        for field_name in field_names
    )


def _value_matches(value, candidates: set) -> bool:
    normalized = value.value if hasattr(value, "value") else value
    return any(
        normalized == (candidate.value if hasattr(candidate, "value") else candidate)
        for candidate in candidates
    )


def _artifact_has_step(
    task: Task | None,
    candidates: set[TaskStep],
    *,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]] | None = None,
) -> bool:
    artifacts = _artifacts_for_task(task, artifacts_by_task_id=artifacts_by_task_id)
    return any(_value_matches(artifact.task_step, candidates) for artifact in artifacts)


def _is_locked_or_submitted(
    task: Task | None,
    *,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]] | None = None,
) -> bool:
    if task is None:
        return False
    return (
        select_latest_terminal_completion_work_artifact(
            task,
            _policy_artifacts_by_task_id(
                task,
                artifacts_by_task_id=artifacts_by_task_id,
            ),
        )
        is not None
    )


def _has_questionnaire_work(
    task: Task | None,
    *,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]] | None = None,
) -> bool:
    artifacts = _artifacts_for_task(task, artifacts_by_task_id=artifacts_by_task_id)
    return bool(
        any(
            getattr(artifact, "questionnaire_started_at", None) is not None
            or _value_matches(
                getattr(artifact, "task_step", None),
                {
                    TaskStep.UTILITY_QUESTIONNAIRE,
                    TaskStep.EFFICIENCY_QUESTIONNAIRE,
                },
            )
            for artifact in artifacts
        )
        or _artifact_has_any(
            task,
            "questionnaire_started_at",
            artifacts_by_task_id=artifacts_by_task_id,
        )
        or _artifact_has_step(
            task,
            {
                TaskStep.UTILITY_QUESTIONNAIRE,
                TaskStep.EFFICIENCY_QUESTIONNAIRE,
            },
            artifacts_by_task_id=artifacts_by_task_id,
        )
    )


def block_phase_value(
    *,
    block_phase,
) -> str | None:
    return enum_value(block_phase) if block_phase is not None else None


def block_phase_label(phase_key: str | None) -> str:
    return {
        "phase_1_active": "Phase 1 - Anes-A Window",
        "phase_2_queue": "Phase 2 - Queue",
        "phase_2_active": "Phase 2 - Active",
        "complete": "Complete",
    }.get(phase_key or "", "Mixed")


def anes_a_stage(
    case: Case,
    task: Task | None,
    *,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]] | None = None,
) -> str | None:
    if task is None or task.assignee_user_id is None:
        return None
    if case.subset_selected is True:
        if _is_locked_or_submitted(task, artifacts_by_task_id=artifacts_by_task_id):
            return "anes_a_complete"
        if _has_questionnaire_work(task, artifacts_by_task_id=artifacts_by_task_id):
            return "anes_a_eval_in_progress"
        if _artifact_has_any(
            task,
            "started_at",
            "manual_chart_review_completed_at",
            "initial_plan_completed_at",
            "chat_ehr_chart_review_completed_at",
            "updated_plan_completed_at",
            artifacts_by_task_id=artifacts_by_task_id,
        ):
            return "anes_a_workflow_in_progress"
        return "anes_a_assigned"
    if case.subset_selected is False:
        if _artifact_has_any(
            task,
            "updated_plan_completed_at",
            "chat_ehr_chart_review_completed_at",
            artifacts_by_task_id=artifacts_by_task_id,
        ) or case.status in {
            CaseStatus.CASE_PHASE_1_READY,
            CaseStatus.CASE_PHASE_2_ACTIVE,
            CaseStatus.CASE_COMPLETE,
        }:
            return "anes_a_complete"
        if _artifact_has_any(
            task,
            "started_at",
            "manual_chart_review_completed_at",
            "initial_plan_completed_at",
            artifacts_by_task_id=artifacts_by_task_id,
        ):
            return "anes_a_workflow_in_progress"
        return "anes_a_assigned"
    if _artifact_has_any(
        task,
        "started_at",
        "manual_chart_review_completed_at",
        "initial_plan_completed_at",
        artifacts_by_task_id=artifacts_by_task_id,
    ):
        return "anes_a_workflow_in_progress"
    return "anes_a_assigned"


def evaluator_stage(
    task: Task | None,
    role: str,
    *,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]] | None = None,
) -> str | None:
    if task is None or task.assignee_user_id is None:
        return None
    prefix = f"anes_{role.lower()}"
    if _is_locked_or_submitted(task, artifacts_by_task_id=artifacts_by_task_id):
        return f"{prefix}_complete"
    if _artifact_has_any(task, "started_at", artifacts_by_task_id=artifacts_by_task_id):
        return f"{prefix}_eval_in_progress"
    return f"{prefix}_assigned"


def build_admin_case_explorer_summary(
    *,
    total: int,
    cases: list[Case],
    tasks_by_case_role: dict[tuple[UUID, str], Task],
    selected_block: StudyBlock | None,
) -> AdminCaseExplorerSummary:
    stage_counts = Counter()
    subset_cases = 0
    artifacts_by_task_id = _artifacts_for_tasks(list(tasks_by_case_role.values()))
    for case in cases:
        if case.subset_selected is True:
            subset_cases += 1
        a_stage = anes_a_stage(
            case,
            tasks_by_case_role.get((case.id, StudyRole.A.value)),
            artifacts_by_task_id=artifacts_by_task_id,
        )
        if a_stage:
            stage_counts[a_stage] += 1
        for role in ("B", "C", "D"):
            stage = evaluator_stage(
                tasks_by_case_role.get((case.id, role)),
                role,
                artifacts_by_task_id=artifacts_by_task_id,
            )
            if stage:
                stage_counts[stage] += 1
    return build_admin_case_explorer_summary_from_counts(
        total=total,
        subset_cases=subset_cases,
        stage_counts=stage_counts,
        selected_block=selected_block,
    )


def build_admin_case_explorer_summary_from_counts(
    *,
    total: int,
    subset_cases: int,
    stage_counts: Counter[str],
    selected_block: StudyBlock | None,
) -> AdminCaseExplorerSummary:
    block_context = None
    if selected_block is not None:
        phase_key = block_phase_value(
            block_phase=selected_block.phase,
        )
        block_context = AdminCaseExplorerBlockContext(
            block_id=selected_block.id,
            display_label=selected_block.display_label,
            start_at=selected_block.start_at,
            end_at=selected_block.end_at,
            phase=selected_block.phase,
            phase_key=phase_key or "complete",
            phase_label=block_phase_label(phase_key),
        )
    return AdminCaseExplorerSummary(
        total_cases=total,
        subset_cases=subset_cases,
        task_stage_counts=[
            AdminCaseExplorerStageCount(key=key, label=label, count=stage_counts[key])
            for key, label in TASK_STAGE_DEFINITIONS
            if stage_counts[key] > 0
        ],
        block_context=block_context,
    )
