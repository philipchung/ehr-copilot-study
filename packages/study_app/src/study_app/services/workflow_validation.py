"""Workflow step metadata helpers."""

from __future__ import annotations

from study_app.models import (
    Case,
    StudyRole,
    Task,
    TaskStatus,
    TaskStep,
    TaskWorkKind,
    WorkflowStepKey,
)
from study_app.schemas_workflow import WorkflowStepDescriptor
from study_app.services.public_ids import (
    require_case_public_root,
    workflow_step_key_for_task_step,
    workflow_step_public_id_from_root,
    workstream_key_for_task_step,
    workstream_public_id_from_root,
)
from study_app.services.task_state_helpers import task_step_for_task_read


def questionnaire_kind_for_role(role: StudyRole) -> str:
    return "efficiency" if role == StudyRole.D else "utility"


def questionnaire_step_key_for_role(role: StudyRole) -> WorkflowStepKey:
    return (
        WorkflowStepKey.EFFICIENCY_QUESTIONNAIRE
        if role == StudyRole.D
        else WorkflowStepKey.UTILITY_QUESTIONNAIRE
    )


def source_panels_for_role(role: StudyRole) -> list[str]:
    if role == StudyRole.D:
        return [WorkflowStepKey.CHAT_EHR_CHART_REVIEW.value, "plan"]
    return [
        WorkflowStepKey.MANUAL_CHART_REVIEW.value,
        WorkflowStepKey.CHAT_EHR_CHART_REVIEW.value,
        "plan",
    ]


def normalized_task_step(
    task: Task,
    *,
    task_step: TaskStep | str | None = None,
) -> WorkflowStepKey:
    current_step = task_step_for_task_read(None, task=task, task_step=task_step)
    if task.role != StudyRole.A and current_step == TaskStep.TASK_STARTED:
        return WorkflowStepKey.PLAN
    if task.role == StudyRole.A and current_step == TaskStep.INITIAL_PLAN:
        return WorkflowStepKey.MANUAL_CHART_REVIEW
    return WorkflowStepKey(current_step)


def visible_step_keys_for_task(
    task: Task,
    *,
    case: Case,
    task_step: TaskStep | str | None = None,
    work_kind: TaskWorkKind | str | None = None,
) -> list[WorkflowStepKey]:
    current_step = task_step_for_task_read(None, task=task, task_step=task_step)
    if task.role == StudyRole.A:
        uses_subset_path = case.subset_selected is True or current_step in (
            TaskStep.UPDATED_PLAN,
            TaskStep.UTILITY_QUESTIONNAIRE,
        )
        return (
            [
                WorkflowStepKey.MANUAL_CHART_REVIEW,
                WorkflowStepKey.CHAT_EHR_CHART_REVIEW,
                WorkflowStepKey.UPDATED_PLAN,
                WorkflowStepKey.UTILITY_QUESTIONNAIRE,
                WorkflowStepKey.SUBMITTED,
            ]
            if uses_subset_path
            else [
                WorkflowStepKey.MANUAL_CHART_REVIEW,
                WorkflowStepKey.CHAT_EHR_CHART_REVIEW,
                WorkflowStepKey.SUBMITTED,
            ]
        )
    return [
        WorkflowStepKey.PLAN,
        questionnaire_step_key_for_role(task.role),
        WorkflowStepKey.SUBMITTED,
    ]


def editable_step_keys_for_task(
    task: Task,
    *,
    can_edit: bool,
    task_step: TaskStep | str | None = None,
    work_kind: TaskWorkKind | str | None = None,
) -> set[WorkflowStepKey]:
    if not can_edit or task.status == TaskStatus.TASK_LOCKED:
        return set()
    current_step = task_step_for_task_read(None, task=task, task_step=task_step)
    if task.role == StudyRole.A:
        if str(work_kind or "") == TaskWorkKind.RATER_CORRECTION.value:
            if current_step == TaskStep.CHAT_EHR_CHART_REVIEW:
                return {
                    WorkflowStepKey.MANUAL_CHART_REVIEW,
                    WorkflowStepKey.CHAT_EHR_CHART_REVIEW,
                }
            if current_step == TaskStep.UTILITY_QUESTIONNAIRE:
                return {
                    WorkflowStepKey.MANUAL_CHART_REVIEW,
                    WorkflowStepKey.CHAT_EHR_CHART_REVIEW,
                    WorkflowStepKey.UPDATED_PLAN,
                    WorkflowStepKey.UTILITY_QUESTIONNAIRE,
                }
        if current_step in {TaskStep.MANUAL_CHART_REVIEW, TaskStep.INITIAL_PLAN}:
            return {WorkflowStepKey.MANUAL_CHART_REVIEW}
        if current_step == TaskStep.CHAT_EHR_CHART_REVIEW:
            return {WorkflowStepKey.CHAT_EHR_CHART_REVIEW}
        if current_step == TaskStep.UPDATED_PLAN:
            return {WorkflowStepKey.CHAT_EHR_CHART_REVIEW, WorkflowStepKey.UPDATED_PLAN}
        if current_step == TaskStep.UTILITY_QUESTIONNAIRE:
            return {WorkflowStepKey.UTILITY_QUESTIONNAIRE}
        return set()
    normalized_step = normalized_task_step(task, task_step=current_step)
    if normalized_step == WorkflowStepKey.PLAN:
        return {WorkflowStepKey.PLAN}
    if normalized_step in {
        WorkflowStepKey.UTILITY_QUESTIONNAIRE,
        WorkflowStepKey.EFFICIENCY_QUESTIONNAIRE,
    }:
        return {normalized_step}
    return set()


def label_for_step(step_key: WorkflowStepKey | str) -> str:
    return {
        WorkflowStepKey.MANUAL_CHART_REVIEW: "Manual Chart Review & Plan",
        WorkflowStepKey.INITIAL_PLAN: "Manual Chart Review & Plan",
        WorkflowStepKey.CHAT_EHR_CHART_REVIEW: "ChatEHR Chart Review",
        WorkflowStepKey.UPDATED_PLAN: "Updated Plan",
        WorkflowStepKey.PLAN: "Anesthetic Plan",
        WorkflowStepKey.UTILITY_QUESTIONNAIRE: "Questionnaire",
        WorkflowStepKey.EFFICIENCY_QUESTIONNAIRE: "Questionnaire",
        WorkflowStepKey.SUBMITTED: "Submitted",
    }.get(step_key, str(step_key).replace("_", " ").title())


def workflow_steps_for_task(
    task: Task,
    *,
    case: Case,
    can_edit: bool,
    task_step: TaskStep | str | None = None,
    work_kind: TaskWorkKind | str | None = None,
) -> list[WorkflowStepDescriptor]:
    current_step = task_step_for_task_read(None, task=task, task_step=task_step)
    visible_steps = visible_step_keys_for_task(
        task,
        case=case,
        task_step=current_step,
        work_kind=work_kind,
    )
    current_task_step = normalized_task_step(task, task_step=current_step)
    try:
        current_index = visible_steps.index(current_task_step)
    except ValueError:
        current_index = max(len(visible_steps) - 1, 0)
    editable_steps = editable_step_keys_for_task(
        task,
        can_edit=can_edit,
        task_step=current_step,
        work_kind=work_kind,
    )
    return [
        WorkflowStepDescriptor(
            key=step_key,
            label=label_for_step(step_key),
            workstream_id=workstream_public_id_from_root(
                require_case_public_root(case),
                key=workstream_key_for_task_step(
                    task.role,
                    step_key=step_key,
                    uses_subset_path=case.subset_selected is True,
                ),
            ),
            workflow_step_id=workflow_step_public_id_from_root(
                require_case_public_root(case),
                key=workflow_step_key_for_task_step(task.role, step_key),
            ),
            can_view=index <= current_index,
            can_edit=step_key in editable_steps,
            is_complete=index < current_index,
            is_current=index == current_index,
        )
        for index, step_key in enumerate(visible_steps)
    ]
