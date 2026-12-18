"""Workflow draft helpers."""

from __future__ import annotations

from sqlalchemy import desc, func
from sqlmodel import Session, select
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    StudyRole,
    Task,
    TaskDraft,
    TaskStep,
    TaskWorkArtifact,
)
from study_app.schemas_shared import (
    DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD,
    DEFAULT_EFFICIENCY_QUESTIONNAIRE,
    DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD,
    DEFAULT_UTILITY_QUESTIONNAIRE,
)
from study_app.schemas_workflow import (
    DraftSaveRequest,
)
from study_app.services.assignment_exposure import ensure_no_pending_assignment_concern
from study_app.services.study_clock import now as study_now
from study_app.services.task_work_context import (
    TaskWorkContext,
    TaskWorkReadContext,
    resolve_task_work_read_context,
)
from study_app.services.workflow_common import ensure_secondary_reviewer_attested
from study_app.services.workflow_payloads import (
    normalize_workflow_owned_write_payload,
)
from study_app.sqltypes import sql_attr


def draft_for_task(
    session: Session,
    task: Task,
    *,
    read_context: TaskWorkReadContext | None = None,
) -> TaskDraft | None:
    context = resolve_task_work_read_context(session, task=task, read_context=read_context)
    if context is None:
        return None
    return session.exec(
        select(TaskDraft)
        .where(TaskDraft.task_work_artifact_id == context.artifact.id)
        .order_by(desc(sql_attr(TaskDraft.draft_version)))
    ).first()


def _latest_draft_version_for_artifact(session: Session, *, artifact_id) -> int:
    latest = session.exec(
        select(func.max(sql_attr(TaskDraft.draft_version))).where(
            TaskDraft.task_work_artifact_id == artifact_id
        )
    ).one()
    return int(latest or 0)


def _next_draft_version_for_artifact(session: Session, *, artifact: TaskWorkArtifact) -> int:
    return (
        max(
            artifact.draft_version,
            _latest_draft_version_for_artifact(session, artifact_id=artifact.id),
            0,
        )
        + 1
    )


def _align_draft_counter_to_history(
    session: Session,
    *,
    work: TaskWorkContext,
) -> None:
    latest_draft_version = _latest_draft_version_for_artifact(
        session,
        artifact_id=work.artifact.id,
    )
    if work.artifact.draft_version == latest_draft_version:
        return
    now = study_now(session)
    work.artifact.draft_version = latest_draft_version
    work.artifact.updated_at = now
    session.add(work.artifact)
    work.project(session, occurred_at=now)


def ensure_task_draft(
    session: Session,
    *,
    work: TaskWorkContext,
) -> TaskDraft:
    task = work.task
    artifact = work.artifact
    actor_id = work.actor_id or artifact.owner_user_id
    existing = session.exec(
        select(TaskDraft)
        .where(TaskDraft.task_work_artifact_id == artifact.id)
        .order_by(desc(sql_attr(TaskDraft.draft_version)))
    ).first()
    if existing is not None:
        if artifact.draft_version != existing.draft_version:
            _align_draft_counter_to_history(session, work=work)
        return existing
    _align_draft_counter_to_history(session, work=work)
    now = study_now(session)
    next_draft_version = _next_draft_version_for_artifact(session, artifact=artifact)
    if task.role == StudyRole.A:
        form_json = {
            "manual_chart_review": DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD.model_dump(),
            "chat_ehr_chart_review": DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD.model_dump(),
        }
        questionnaire_json: dict[str, object] = {}
    elif task.role == StudyRole.D:
        form_json = {}
        questionnaire_json = DEFAULT_EFFICIENCY_QUESTIONNAIRE.model_dump()
    else:
        form_json = {}
        questionnaire_json = DEFAULT_UTILITY_QUESTIONNAIRE.model_dump()
    draft = TaskDraft(
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        created_at=now,
        updated_at=now,
        draft_version=next_draft_version,
        base_final_version=artifact.final_version,
        plan_text="",
        form_json=form_json,
        questionnaire_json=questionnaire_json,
        last_autosaved_at=now,
        editor_user_id=actor_id,
    )
    artifact.draft_version = next_draft_version
    artifact.updated_at = now
    session.add(artifact)
    session.add(draft)
    work.project(session, occurred_at=now)
    return draft


def update_draft_plan(
    session: Session,
    *,
    work: TaskWorkContext,
    plan_text: str,
    snapshot_key: str | None = None,
) -> None:
    now = study_now(session)
    task = work.task
    artifact = work.artifact
    actor_id = work.actor_id or artifact.owner_user_id
    draft = ensure_task_draft(session, work=work)
    repaired_form_json, repaired_questionnaire_json = repaired_task_draft_payload(
        work=work,
        draft=draft,
    )
    normalized_form_json, normalized_questionnaire_json = _normalize_draft_payload(
        task=task,
        form_json={
            **repaired_form_json,
            **({snapshot_key: plan_text} if snapshot_key else {}),
        },
        questionnaire_json=repaired_questionnaire_json,
        artifact=artifact,
    )
    draft.plan_text = plan_text
    draft.form_json = normalized_form_json
    draft.questionnaire_json = normalized_questionnaire_json
    draft.last_autosaved_at = now
    draft.updated_at = now
    draft.editor_user_id = actor_id
    session.add(draft)
    work.project(session, occurred_at=now)


def _normalize_draft_payload(
    *,
    task: Task,
    form_json: dict[str, object],
    questionnaire_json: dict[str, object],
    artifact: TaskWorkArtifact | None = None,
    task_step: TaskStep | str | None = None,
) -> tuple[dict[str, object], dict[str, object]]:
    current_step = (
        task_step
        if task_step is not None
        else artifact.task_step
        if artifact is not None
        else TaskStep.TASK_STARTED
    )
    result = normalize_workflow_owned_write_payload(
        role=task.role,
        task_step=current_step,
        form_json=form_json,
        questionnaire_json=questionnaire_json,
    )
    blocking_messages = result.blocking_messages()
    if blocking_messages:
        raise DomainConflictError(" ".join(blocking_messages))
    return result.normalized.form_json, result.normalized.questionnaire_json


def repaired_task_draft_payload(
    *,
    work: TaskWorkContext,
    draft: TaskDraft,
) -> tuple[dict[str, object], dict[str, object]]:
    task = work.task
    artifact = work.artifact
    result = normalize_workflow_owned_write_payload(
        role=task.role,
        task_step=artifact.task_step,
        form_json=dict(draft.form_json) if isinstance(draft.form_json, dict) else {},
        questionnaire_json=(
            dict(draft.questionnaire_json) if isinstance(draft.questionnaire_json, dict) else {}
        ),
    )
    return result.normalized.form_json, result.normalized.questionnaire_json


def _is_rater_correction_artifact(artifact: TaskWorkArtifact) -> bool:
    return getattr(artifact, "work_kind", None) == "rater_correction"


def replace_task_draft(
    session: Session,
    *,
    work: TaskWorkContext,
    plan_text: str,
    form_json: dict[str, object],
    questionnaire_json: dict[str, object],
) -> TaskDraft:
    now = study_now(session)
    task = work.task
    artifact = work.artifact
    actor_id = work.actor_id or artifact.owner_user_id
    ensure_task_draft(session, work=work)
    next_draft_version = _next_draft_version_for_artifact(session, artifact=artifact)
    normalized_form_json, normalized_questionnaire_json = _normalize_draft_payload(
        task=task,
        form_json=form_json,
        questionnaire_json=questionnaire_json,
        artifact=artifact,
    )
    draft = TaskDraft(
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        created_at=now,
        updated_at=now,
        draft_version=next_draft_version,
        base_final_version=artifact.final_version,
        plan_text=plan_text,
        form_json=normalized_form_json,
        questionnaire_json=normalized_questionnaire_json,
        last_autosaved_at=now,
        editor_user_id=actor_id,
    )
    artifact.draft_version = next_draft_version
    artifact.updated_at = now
    session.add(artifact)
    session.add(draft)
    work.project(session, occurred_at=now)
    return draft


def save_task_draft(
    session: Session,
    *,
    work: TaskWorkContext,
    payload: DraftSaveRequest,
) -> TaskDraft:
    task = work.task
    artifact = work.artifact
    actor = work.actor
    if actor is None:
        raise PermissionError("Only the assignee may update this draft.")
    if task.assignee_user_id != actor.id:
        raise PermissionError("Only the assignee may update this draft.")
    work.require_edit_lease_identity(payload.lease_identity)
    from study_app.models import TaskStatus

    if task.role != StudyRole.A and not _is_rater_correction_artifact(artifact):
        ensure_secondary_reviewer_attested(session, task=task)
        ensure_no_pending_assignment_concern(session, task=task)
    if task.status == TaskStatus.TASK_LOCKED:
        raise DomainConflictError("Completed tasks may not be edited.")
    _align_draft_counter_to_history(session, work=work)
    if payload.draft_version != artifact.draft_version:
        raise DomainConflictError("Draft version conflict.")
    if payload.base_final_version != artifact.final_version:
        raise DomainConflictError("Base final version conflict.")
    normalized_form_json, normalized_questionnaire_json = _normalize_draft_payload(
        task=task,
        form_json=payload.form_json,
        questionnaire_json=payload.questionnaire_json,
        artifact=artifact,
    )
    next_draft_version = _next_draft_version_for_artifact(session, artifact=artifact)
    now = study_now(session)
    draft = TaskDraft(
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        created_at=now,
        updated_at=now,
        draft_version=next_draft_version,
        base_final_version=payload.base_final_version,
        plan_text=payload.plan_text,
        form_json=normalized_form_json,
        questionnaire_json=normalized_questionnaire_json,
        last_autosaved_at=now,
        editor_user_id=actor.id,
    )
    artifact.draft_version = next_draft_version
    artifact.updated_at = now
    session.add(artifact)
    session.add(draft)
    work.project(session, occurred_at=now)
    return draft


def validate_expected_draft_version(
    *,
    work: TaskWorkContext,
    expected_draft_version: int | None,
) -> None:
    if expected_draft_version is None:
        return
    if expected_draft_version != work.artifact.draft_version:
        raise DomainConflictError("Draft version conflict.")


def validate_expected_base_final_version(
    *,
    work: TaskWorkContext,
    expected_base_final_version: int,
) -> None:
    if expected_base_final_version is None:
        raise DomainConflictError("Base final version conflict.")
    if expected_base_final_version != work.artifact.final_version:
        raise DomainConflictError("Base final version conflict.")
