"""Admin-authorized active Anes-A workflow step reopen helpers."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import desc
from sqlmodel import Session, select
from study_app.domain_errors import DomainBadRequestError, DomainConflictError, DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    Case,
    StudyRole,
    Task,
    TaskCorrectionRequest,
    TaskDraft,
    TaskEventType,
    TaskFinal,
    TaskStatus,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TaskWorkEditLease,
    TaskWorkKind,
    User,
)
from study_app.schemas_admin_workspace import (
    AnesAStepReopenPreviewResponse,
    AnesAStepReopenRequest,
    AnesAStepReopenTarget,
)
from study_app.schemas_shared import normalize_required_reason
from study_app.services.events import log_task_event
from study_app.services.public_ids import case_identity_fields, task_identity_fields
from study_app.services.study_clock import now as study_now
from study_app.services.task_ownership import task_work_artifact_lock
from study_app.sqltypes import sql_attr

_SUPPORTED_CURRENT_STEPS = {
    TaskStep.CHAT_EHR_CHART_REVIEW,
    TaskStep.UPDATED_PLAN,
    TaskStep.UTILITY_QUESTIONNAIRE,
}
_TARGET_LABELS = {
    TaskStep.MANUAL_CHART_REVIEW: "Manual Chart Review & Plan",
    TaskStep.CHAT_EHR_CHART_REVIEW: "ChatEHR Chart Review",
    TaskStep.UPDATED_PLAN: "Updated Plan",
}
_PRESERVED_CONTENT_SUMMARY = [
    (
        "All draft text boxes, structured sections, checkbox/radio answers, raw ChatEHR "
        "text, plans, and questionnaire answers are preserved."
    ),
    "Subset selection is not recalculated.",
    "Assignment ownership and case identity are not changed.",
]
_TIMESTAMP_FIELDS_BY_MILESTONE: dict[str, tuple[str, ...]] = {
    "manual_chart_review_completed": ("manual_chart_review_completed_at",),
    "initial_plan_completed": ("initial_plan_completed_at",),
    "chat_ehr_chart_review_completed": ("chat_ehr_chart_review_completed_at",),
    "updated_plan_completed": ("updated_plan_completed_at",),
    "questionnaire_started": ("questionnaire_started_at",),
}


@dataclass(frozen=True)
class _ReopenContext:
    case: Case
    task: Task
    artifact: TaskWorkArtifact | None
    latest_draft: TaskDraft | None


@dataclass(frozen=True)
class _TargetSpec:
    target_step: TaskStep
    cleared_milestones: tuple[str, ...]


@dataclass(frozen=True)
class AnesAStepReopenResult:
    case: Case
    task: Task
    case_id: str
    task_id: str
    task_work_artifact_id: UUID
    from_step: TaskStep
    target_step: TaskStep
    previous_draft_version: int
    new_draft_version: int
    new_draft_id: UUID
    cleared_milestones: list[str]


def _normalize_task_step(value: TaskStep | str | None) -> TaskStep | None:
    if value is None:
        return None
    return value if isinstance(value, TaskStep) else TaskStep(str(value))


def _target_specs_for_current_step(
    *,
    current_step: TaskStep | None,
    subset_selected: bool | None,
) -> list[_TargetSpec]:
    if current_step not in _SUPPORTED_CURRENT_STEPS:
        return []
    if current_step == TaskStep.CHAT_EHR_CHART_REVIEW:
        return [
            _TargetSpec(
                target_step=TaskStep.MANUAL_CHART_REVIEW,
                cleared_milestones=(
                    "manual_chart_review_completed",
                    "initial_plan_completed",
                    "chat_ehr_chart_review_completed",
                ),
            )
        ]
    if current_step == TaskStep.UPDATED_PLAN:
        if subset_selected is not True:
            return []
        return [
            _TargetSpec(
                target_step=TaskStep.CHAT_EHR_CHART_REVIEW,
                cleared_milestones=(
                    "chat_ehr_chart_review_completed",
                    "updated_plan_completed",
                ),
            ),
            _TargetSpec(
                target_step=TaskStep.MANUAL_CHART_REVIEW,
                cleared_milestones=(
                    "manual_chart_review_completed",
                    "initial_plan_completed",
                    "chat_ehr_chart_review_completed",
                    "updated_plan_completed",
                ),
            ),
        ]
    if current_step == TaskStep.UTILITY_QUESTIONNAIRE:
        if subset_selected is not True:
            return []
        return [
            _TargetSpec(
                target_step=TaskStep.UPDATED_PLAN,
                cleared_milestones=(
                    "updated_plan_completed",
                    "questionnaire_started",
                ),
            ),
            _TargetSpec(
                target_step=TaskStep.CHAT_EHR_CHART_REVIEW,
                cleared_milestones=(
                    "chat_ehr_chart_review_completed",
                    "updated_plan_completed",
                    "questionnaire_started",
                ),
            ),
            _TargetSpec(
                target_step=TaskStep.MANUAL_CHART_REVIEW,
                cleared_milestones=(
                    "manual_chart_review_completed",
                    "initial_plan_completed",
                    "chat_ehr_chart_review_completed",
                    "updated_plan_completed",
                    "questionnaire_started",
                ),
            ),
        ]
    return []


def _target_label(step: TaskStep) -> str:
    return _TARGET_LABELS.get(step, step.value.replace("_", " ").title())


def _load_context(session: Session, *, task: Task) -> _ReopenContext:
    case = session.get(Case, task.case_id)
    if case is None:
        raise DomainInvariantError("Anes-A step reopen task is missing its case.")
    artifact = (
        session.get(TaskWorkArtifact, task.current_work_artifact_id)
        if task.current_work_artifact_id is not None
        else None
    )
    latest_draft = (
        session.exec(
            select(TaskDraft)
            .where(TaskDraft.task_work_artifact_id == artifact.id)
            .order_by(desc(sql_attr(TaskDraft.draft_version)))
        ).first()
        if artifact is not None
        else None
    )
    return _ReopenContext(case=case, task=task, artifact=artifact, latest_draft=latest_draft)


def _display_ids(session: Session, *, case: Case, task: Task) -> tuple[str, str]:
    case_fields = case_identity_fields(session, case=case)
    task_fields = task_identity_fields(session, case=case, task=task)
    return case_fields["case_id"], task_fields["task_id"]


def _assignee_display_name(session: Session, *, task: Task) -> str | None:
    if task.assignee_user_id is None:
        return None
    user = session.get(User, task.assignee_user_id)
    return user.display_name if user is not None else None


def _active_edit_lease(
    session: Session,
    *,
    task: Task,
    artifact: TaskWorkArtifact,
) -> TaskWorkEditLease | None:
    now = study_now(session)
    return session.exec(
        select(TaskWorkEditLease)
        .where(
            TaskWorkEditLease.task_id == task.id,
            TaskWorkEditLease.task_work_artifact_id == artifact.id,
            sql_attr(TaskWorkEditLease.expires_at) > now,
        )
        .order_by(desc(sql_attr(TaskWorkEditLease.expires_at)))
    ).first()


def _has_any_rows(session: Session, statement) -> bool:
    return session.exec(statement).first() is not None


def _blocking_reasons(
    session: Session,
    *,
    context: _ReopenContext,
    expected_task_work_artifact_id: UUID | None = None,
    expected_draft_version: int | None = None,
) -> list[str]:
    task = context.task
    artifact = context.artifact
    draft = context.latest_draft
    reasons: list[str] = []
    if StudyRole(str(task.role)) != StudyRole.A:
        reasons.append("Only Anes-A tasks can be reopened through this control.")
    if TaskStatus(str(task.status)) == TaskStatus.TASK_LOCKED:
        reasons.append("Submitted or locked tasks must use the correction flow.")
    if task.status not in {
        TaskStatus.TASK_ASSIGNED,
        TaskStatus.TASK_IN_PROGRESS,
        TaskStatus.TASK_OVERDUE_WARNING,
        TaskStatus.TASK_OVERDUE_ESCALATED,
    }:
        reasons.append("Task must be active and assigned.")
    if task.assignee_user_id is None:
        reasons.append("Task must have a live assignee.")
    if artifact is None:
        reasons.append("Task is missing its current work artifact.")
        return reasons
    if expected_task_work_artifact_id is not None and artifact.id != expected_task_work_artifact_id:
        reasons.append("Task work artifact has changed; refresh and try again.")
    if (
        artifact.task_id != task.id
        or artifact.case_id != task.case_id
        or str(artifact.role) != str(task.role)
    ):
        reasons.append("Task work artifact does not match the current task.")
    if TaskWorkArtifactStatus(str(artifact.status)) != TaskWorkArtifactStatus.ACTIVE:
        reasons.append("Only active task work can be reopened.")
    if artifact.owner_user_id != task.assignee_user_id:
        reasons.append("Task work artifact owner does not match the assignee.")
    if TaskWorkKind(str(artifact.work_kind)) != TaskWorkKind.STANDARD:
        reasons.append("Correction artifacts cannot be reopened through this control.")
    if (
        task.current_assignment_decision_id is not None
        or artifact.current_assignment_id is not None
    ):
        reasons.append("Anes-A reopen requires primary task ownership without assignment pointers.")
    if artifact.submitted_at is not None or artifact.locked_at is not None:
        reasons.append("Submitted or locked task artifacts must use the correction flow.")
    if artifact.final_version != 0:
        reasons.append("Tasks with final versions must use the correction flow.")
    if draft is None:
        reasons.append("Task is missing its latest draft.")
    else:
        if draft.task_id != task.id or draft.task_work_artifact_id != artifact.id:
            reasons.append("Latest draft does not belong to the current task artifact.")
        if draft.draft_version != artifact.draft_version:
            reasons.append("Latest draft version does not match the current artifact.")
        if draft.base_final_version != artifact.final_version:
            reasons.append("Latest draft base final version does not match the current artifact.")
        if expected_draft_version is not None and draft.draft_version != expected_draft_version:
            reasons.append("Draft version has changed; refresh and try again.")
    current_step = _normalize_task_step(artifact.task_step)
    if not _target_specs_for_current_step(
        current_step=current_step,
        subset_selected=context.case.subset_selected,
    ):
        reasons.append("Current Anes-A workflow step has no eligible rollback target.")
    if _has_any_rows(session, select(TaskFinal.id).where(TaskFinal.task_id == task.id)):
        reasons.append("Tasks with final submissions must use the correction flow.")
    if _has_any_rows(
        session,
        select(TaskCorrectionRequest.id).where(TaskCorrectionRequest.task_id == task.id),
    ):
        reasons.append("Tasks with correction requests cannot be reopened through this control.")
    if _has_any_rows(
        session,
        select(Task.id).where(
            Task.case_id == task.case_id,
            sql_attr(Task.role).in_((StudyRole.B, StudyRole.C, StudyRole.D)),
        ),
    ):
        reasons.append("Anes-A reopen is blocked because downstream B/C/D work exists.")
    if _has_any_rows(
        session,
        select(TaskWorkArtifact.id).where(
            TaskWorkArtifact.case_id == task.case_id,
            sql_attr(TaskWorkArtifact.role).in_((StudyRole.B, StudyRole.C, StudyRole.D)),
        ),
    ):
        reasons.append("Anes-A reopen is blocked because downstream B/C/D work exists.")
    if _has_any_rows(
        session,
        select(AssignmentDecision.id).where(
            AssignmentDecision.case_id == task.case_id,
            sql_attr(AssignmentDecision.role).in_((StudyRole.B, StudyRole.C, StudyRole.D)),
        ),
    ):
        reasons.append("Anes-A reopen is blocked because downstream B/C/D work exists.")
    if _active_edit_lease(session, task=task, artifact=artifact) is not None:
        reasons.append("The rater has an active edit session; ask them to close or refresh first.")
    return list(dict.fromkeys(reasons))


def preview_anes_a_step_reopen(
    session: Session,
    *,
    task: Task,
    expected_task_work_artifact_id: UUID | None = None,
    expected_draft_version: int | None = None,
) -> AnesAStepReopenPreviewResponse:
    context = _load_context(session, task=task)
    case_id, task_id = _display_ids(session, case=context.case, task=task)
    current_step = (
        _normalize_task_step(context.artifact.task_step) if context.artifact is not None else None
    )
    targets = [
        AnesAStepReopenTarget(
            target_step=target.target_step,
            label=_target_label(target.target_step),
            cleared_milestones=list(target.cleared_milestones),
        )
        for target in _target_specs_for_current_step(
            current_step=current_step,
            subset_selected=context.case.subset_selected,
        )
    ]
    blocking_reasons = _blocking_reasons(
        session,
        context=context,
        expected_task_work_artifact_id=expected_task_work_artifact_id,
        expected_draft_version=expected_draft_version,
    )
    return AnesAStepReopenPreviewResponse(
        eligible=not blocking_reasons and bool(targets),
        blocking_reasons=blocking_reasons,
        case_id=case_id,
        case_uuid=context.case.id,
        task_id=task_id,
        task_uuid=task.id,
        task_work_artifact_id=context.artifact.id if context.artifact is not None else None,
        current_step=current_step,
        current_step_label=_target_label(current_step) if current_step is not None else None,
        targets=targets if not blocking_reasons else [],
        latest_draft_version=(
            context.latest_draft.draft_version if context.latest_draft is not None else None
        ),
        latest_draft_id=context.latest_draft.id if context.latest_draft is not None else None,
        assignee_user_id=task.assignee_user_id,
        assignee_display_name=_assignee_display_name(session, task=task),
        preserved_content_summary=list(_PRESERVED_CONTENT_SUMMARY),
    )


def _target_spec(
    *,
    current_step: TaskStep,
    target_step: TaskStep,
    subset_selected: bool | None,
) -> _TargetSpec:
    for spec in _target_specs_for_current_step(
        current_step=current_step,
        subset_selected=subset_selected,
    ):
        if spec.target_step == target_step:
            return spec
    raise DomainBadRequestError("Selected reopen target is not eligible for the current step.")


def _next_draft_version(session: Session, *, artifact: TaskWorkArtifact) -> int:
    latest = session.exec(
        select(TaskDraft.draft_version)
        .where(TaskDraft.task_work_artifact_id == artifact.id)
        .order_by(desc(sql_attr(TaskDraft.draft_version)))
    ).first()
    return int(latest or 0) + 1


def _copy_draft(
    session: Session,
    *,
    draft: TaskDraft,
    artifact: TaskWorkArtifact,
    next_draft_version: int,
) -> TaskDraft:
    now = study_now(session)
    copied = TaskDraft(
        task_id=draft.task_id,
        task_work_artifact_id=draft.task_work_artifact_id,
        draft_version=next_draft_version,
        base_final_version=artifact.final_version,
        plan_text=draft.plan_text,
        form_json=deepcopy(draft.form_json) if isinstance(draft.form_json, dict) else {},
        questionnaire_json=(
            deepcopy(draft.questionnaire_json) if isinstance(draft.questionnaire_json, dict) else {}
        ),
        last_autosaved_at=now,
        editor_user_id=artifact.owner_user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(copied)
    session.flush([copied])
    return copied


def _clear_artifact_completion_state(
    artifact: TaskWorkArtifact,
    *,
    cleared_milestones: tuple[str, ...],
) -> None:
    for milestone in cleared_milestones:
        for field_name in _TIMESTAMP_FIELDS_BY_MILESTONE.get(milestone, ()):
            setattr(artifact, field_name, None)
    milestone_timings = (
        dict(artifact.milestone_timings_json)
        if isinstance(artifact.milestone_timings_json, dict)
        else {}
    )
    for milestone in cleared_milestones:
        milestone_timings.pop(milestone, None)
    artifact.milestone_timings_json = milestone_timings
    if "initial_plan_completed" in cleared_milestones:
        artifact.plan_completed_at = None
    elif "updated_plan_completed" in cleared_milestones:
        artifact.plan_completed_at = artifact.initial_plan_completed_at


def reopen_anes_a_step(
    session: Session,
    *,
    task: Task,
    admin: User,
    payload: AnesAStepReopenRequest,
) -> AnesAStepReopenResult:
    try:
        reason = str(normalize_required_reason(payload.reason))
    except ValueError as exc:
        raise DomainBadRequestError("Reason is required.") from exc
    with task_work_artifact_lock(session, task=task):
        context = _load_context(session, task=task)
        blocking_reasons = _blocking_reasons(
            session,
            context=context,
            expected_task_work_artifact_id=payload.expected_task_work_artifact_id,
            expected_draft_version=payload.expected_draft_version,
        )
        if blocking_reasons:
            raise DomainConflictError(" ".join(blocking_reasons))
        artifact = context.artifact
        latest_draft = context.latest_draft
        if artifact is None or latest_draft is None:
            raise DomainInvariantError("Eligible Anes-A step reopen is missing work state.")
        from_step = _normalize_task_step(artifact.task_step)
        if from_step is None:
            raise DomainInvariantError("Eligible Anes-A step reopen is missing current step.")
        target_step = (
            payload.target_step
            if isinstance(payload.target_step, TaskStep)
            else TaskStep(str(payload.target_step))
        )
        spec = _target_spec(
            current_step=from_step,
            target_step=target_step,
            subset_selected=context.case.subset_selected,
        )
        next_draft_version = _next_draft_version(session, artifact=artifact)
        if next_draft_version != artifact.draft_version + 1:
            raise DomainConflictError("Draft version has changed; refresh and try again.")
        new_draft = _copy_draft(
            session,
            draft=latest_draft,
            artifact=artifact,
            next_draft_version=next_draft_version,
        )
        now = study_now(session)
        _clear_artifact_completion_state(artifact, cleared_milestones=spec.cleared_milestones)
        previous_draft_version = artifact.draft_version
        artifact.task_step = target_step
        artifact.draft_version = next_draft_version
        artifact.updated_at = now
        task.status = TaskStatus.TASK_IN_PROGRESS
        task.current_work_artifact_id = artifact.id
        task.updated_at = now
        context.case.updated_at = now
        session.add(artifact)
        session.add(task)
        session.add(context.case)
        log_task_event(
            session,
            task_id=task.id,
            task_work_artifact_id=artifact.id,
            event_type=TaskEventType.TASK_REOPENED,
            actor_user_id=admin.id,
            payload={
                "source": "admin_task_workspace_step_reopen",
                "reason": reason,
                "from_step": from_step.value,
                "target_step": target_step.value,
                "case_id": str(context.case.id),
                "task_id": str(task.id),
                "task_work_artifact_id": str(artifact.id),
                "previous_draft_version": previous_draft_version,
                "new_draft_version": next_draft_version,
                "new_draft_id": str(new_draft.id),
                "cleared_milestones": list(spec.cleared_milestones),
            },
            occurred_at=now,
        )
    case_id, task_id = _display_ids(session, case=context.case, task=task)
    return AnesAStepReopenResult(
        case=context.case,
        task=task,
        case_id=case_id,
        task_id=task_id,
        task_work_artifact_id=artifact.id,
        from_step=from_step,
        target_step=target_step,
        previous_draft_version=previous_draft_version,
        new_draft_version=next_draft_version,
        new_draft_id=new_draft.id,
        cleared_milestones=list(spec.cleared_milestones),
    )


__all__ = [
    "AnesAStepReopenResult",
    "preview_anes_a_step_reopen",
    "reopen_anes_a_step",
]
