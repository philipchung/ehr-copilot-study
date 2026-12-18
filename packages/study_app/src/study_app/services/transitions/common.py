"""Shared helpers for workflow transition modules."""

from __future__ import annotations

from sqlmodel import Session
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    Task,
    TaskEventType,
    TaskFinal,
    TaskStatus,
    TaskStep,
    TaskTimerState,
    TaskWorkArtifact,
)
from study_app.schemas_workflow import TaskTimerSnapshot
from study_app.services.events import log_task_event
from study_app.services.study_clock import now as study_now
from study_app.services.task_timer_events import (
    record_artifact_timing_event,
)
from study_app.services.task_work_context import TaskWorkContext
from study_app.services.workflow_drafts import ensure_task_draft, repaired_task_draft_payload
from study_app.services.workflow_payloads import normalize_workflow_owned_write_payload


def record_milestone_snapshot(
    work_item: TaskWorkArtifact,
    *,
    milestone_key: str,
    occurred_at,
    snapshot: TaskTimerSnapshot | None,
) -> None:
    if snapshot is None:
        return
    next_milestones = dict(work_item.milestone_timings_json or {})
    next_milestones[milestone_key] = {
        "occurred_at": occurred_at.isoformat(),
        "raw_elapsed_seconds": snapshot.raw_elapsed_seconds,
        "system_active_seconds": snapshot.system_active_seconds,
    }
    work_item.milestone_timings_json = next_milestones


def auto_finalize_non_subset_task(
    session: Session,
    *,
    work: TaskWorkContext,
    timer_snapshot: TaskTimerSnapshot | None = None,
) -> TaskFinal:
    task = work.task
    artifact = work.artifact
    actor = work.actor
    if actor is None:
        raise PermissionError("Only the assignee may complete this task.")
    draft = ensure_task_draft(session, work=work)
    draft_form_json, draft_questionnaire_json = repaired_task_draft_payload(
        work=work,
        draft=draft,
    )
    plan_text = draft.plan_text.strip()
    if not plan_text:
        raise DomainConflictError(
            "Initial anesthetic plan is required before completing a non-subset Anes-A case."
        )
    normalized_payload = normalize_workflow_owned_write_payload(
        role=task.role,
        task_step=artifact.task_step,
        form_json=draft_form_json,
        questionnaire_json=draft_questionnaire_json,
    )
    blocking_messages = normalized_payload.blocking_messages()
    if blocking_messages:
        raise DomainConflictError(" ".join(blocking_messages))
    now = study_now(session)
    backfilled_questionnaire_started = artifact.questionnaire_started_at is None
    artifact.questionnaire_started_at = artifact.questionnaire_started_at or now
    record_milestone_snapshot(
        artifact,
        milestone_key="questionnaire_started",
        occurred_at=artifact.questionnaire_started_at,
        snapshot=timer_snapshot,
    )
    if backfilled_questionnaire_started:
        artifact.timer_state = TaskTimerState.RUNNING
        record_artifact_timing_event(
            session,
            task_id=task.id,
            work_item=artifact,
            event_type=TaskEventType.QUESTIONNAIRE_STARTED,
            actor_user_id=actor.id,
            payload={"metadata": {"reason": "workflow_submit_backfill"}},
            occurred_at=artifact.questionnaire_started_at,
        )
    artifact.submitted_at = now
    artifact.locked_at = now
    record_milestone_snapshot(
        artifact,
        milestone_key="submitted",
        occurred_at=artifact.submitted_at,
        snapshot=timer_snapshot,
    )
    record_milestone_snapshot(
        artifact,
        milestone_key="task_locked",
        occurred_at=artifact.locked_at,
        snapshot=timer_snapshot,
    )
    artifact.task_step = TaskStep.SUBMITTED
    artifact.final_version += 1
    artifact.updated_at = now
    closeout_snapshot = work.close_for_submission(
        session,
        timer_snapshot=timer_snapshot,
        occurred_at=now,
    )
    work.project(
        session,
        task_status=TaskStatus.TASK_LOCKED,
        clear_current_assignment=True,
        occurred_at=now,
    )
    session.add(task)
    record_artifact_timing_event(
        session,
        task_id=task.id,
        work_item=artifact,
        event_type=TaskEventType.TASK_PAUSED,
        actor_user_id=actor.id,
        payload={
            "raw_elapsed_seconds": closeout_snapshot.raw_elapsed_seconds,
            "system_active_seconds": closeout_snapshot.system_active_seconds,
            "metadata": {"reason": "workflow_submitted"},
        },
        occurred_at=now,
    )
    final = create_canonical_task_final(
        task=task,
        artifact=artifact,
        actor_user_id=actor.id,
        plan_text=plan_text,
        form_json=normalized_payload.normalized.form_json,
        questionnaire_json=normalized_payload.normalized.questionnaire_json,
        submitted_at=now,
        lock_reason="non_subset_auto_complete",
        updated_at=now,
    )
    session.add(final)
    log_task_event(
        session,
        task_id=task.id,
        event_type=TaskEventType.QUESTIONNAIRE_SUBMITTED,
        actor_user_id=actor.id,
        payload={"auto_completed": True},
        task_work_artifact_id=artifact.id,
        occurred_at=now,
    )
    record_artifact_timing_event(
        session,
        task_id=task.id,
        work_item=artifact,
        event_type=TaskEventType.TASK_LOCKED,
        actor_user_id=actor.id,
        payload={"auto_completed": True},
        occurred_at=now,
    )
    return final


def create_canonical_task_final(
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    actor_user_id,
    plan_text: str,
    form_json: dict[str, object],
    questionnaire_json: dict[str, object],
    submitted_at,
    updated_at,
    lock_reason: str = "submitted",
    supersedes_final_id=None,
) -> TaskFinal:
    if artifact.task_id != task.id:
        raise DomainConflictError("Task final artifact must belong to the task.")
    return TaskFinal(
        created_at=updated_at,
        updated_at=updated_at,
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        final_version=artifact.final_version,
        supersedes_final_id=supersedes_final_id,
        submitted_by_user_id=actor_user_id,
        plan_text=plan_text,
        form_json=form_json,
        questionnaire_json=questionnaire_json,
        submitted_at=submitted_at,
        lock_reason=lock_reason,
    )
