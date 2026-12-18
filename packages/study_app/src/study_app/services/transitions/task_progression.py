"""Task start, activity, plan-completion, and submit transitions."""

from __future__ import annotations

import logging
from typing import Literal

from sqlmodel import Session, select
from study_app.domain_errors import (
    DomainConflictError,
    DomainNotFoundError,
    TimingEvidenceMissingError,
)
from study_app.models import (
    Case,
    CaseStatus,
    StudyRole,
    Task,
    TaskEventType,
    TaskFinal,
    TaskStatus,
    TaskStep,
    TaskTimerState,
    User,
)
from study_app.schemas_workflow import (
    TaskActivityRequest,
    TaskEditLeaseIdentity,
    TaskSubmitRequest,
    TaskTimerSnapshot,
)
from study_app.services.assignment_exposure import ensure_no_pending_assignment_concern
from study_app.services.events import log_task_event
from study_app.services.intake_lifecycle_lock import intake_lifecycle_lock
from study_app.services.secondary_workflow_lifecycle import (
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.services.study_clock import now as study_now
from study_app.services.study_clock import real_now_utc
from study_app.services.task_edit_leases import (
    require_admitted_task_work_context,
    require_lease_validated_task_work_context,
)
from study_app.services.task_timer_events import (
    TimerEventIngestionMode,
    durable_task_started_exists,
    ingest_task_timer_event,
    recompute_adjusted_active_seconds,
    record_artifact_timing_event,
)
from study_app.services.task_timer_idempotency import task_timer_event_already_recorded
from study_app.services.task_work_context import TaskWorkContext
from study_app.services.transitions.common import (
    create_canonical_task_final,
    record_milestone_snapshot,
)
from study_app.services.workflow_common import (
    ensure_secondary_reviewer_attested,
    sync_case_state,
)
from study_app.services.workflow_drafts import (
    ensure_task_draft,
    update_draft_plan,
    validate_expected_base_final_version,
    validate_expected_draft_version,
)
from study_app.services.workflow_payloads import (
    normalize_workflow_owned_write_payload,
    validate_workflow_completion_payload,
)

logger = logging.getLogger(__name__)

LeaseValidationMode = Literal["live", "admitted"]


def _require_task_work_context_for_lease(
    session: Session,
    *,
    task: Task,
    actor: User,
    identity: TaskEditLeaseIdentity,
    permission_message: str,
    locked_message: str,
    lease_validation_mode: LeaseValidationMode,
) -> TaskWorkContext:
    if lease_validation_mode == "admitted":
        return require_admitted_task_work_context(
            session,
            task=task,
            actor=actor,
            identity=identity,
            permission_message=permission_message,
            locked_message=locked_message,
        )
    return require_lease_validated_task_work_context(
        session,
        task=task,
        actor=actor,
        identity=identity,
        permission_message=permission_message,
        locked_message=locked_message,
    )


def _task_status_for_engagement(task: Task) -> TaskStatus | None:
    return (
        TaskStatus.TASK_IN_PROGRESS
        if TaskStatus(str(task.status)) == TaskStatus.TASK_ASSIGNED
        else None
    )


def _mark_task_engaged(
    session: Session,
    *,
    work: TaskWorkContext,
    now,
) -> tuple[bool, bool]:
    task = work.task
    artifact = work.artifact
    opened_now = False
    started_now = False
    if artifact.opened_at is None:
        artifact.opened_at = now
        opened_now = True
        log_task_event(
            session,
            task_id=task.id,
            event_type=TaskEventType.TASK_OPENED,
            actor_user_id=work.actor_id,
            task_work_artifact_id=artifact.id,
            occurred_at=now,
        )
    if artifact.elapsed_timer_anchor_at is None:
        artifact.elapsed_timer_anchor_at = real_now_utc()
    if artifact.started_at is None:
        artifact.started_at = now
        started_now = True
    artifact.timer_state = TaskTimerState.RUNNING
    if task.role != StudyRole.A and artifact.task_step == TaskStep.TASK_STARTED:
        artifact.task_step = TaskStep.PLAN
    artifact.updated_at = now
    return opened_now, started_now


def apply_task_timer_engagement(
    session: Session,
    *,
    work: TaskWorkContext,
    event_type: TaskEventType,
    now,
    ensure_draft: bool = False,
) -> tuple[bool, bool]:
    if event_type not in {TaskEventType.TASK_STARTED, TaskEventType.TASK_RESUMED}:
        return False, False
    opened_now, started_now = _mark_task_engaged(session, work=work, now=now)
    if ensure_draft:
        ensure_task_draft(session, work=work)
    return opened_now, started_now


def project_task_timer_engagement(
    session: Session,
    *,
    work: TaskWorkContext,
    event_type: TaskEventType,
    now,
    ensure_draft: bool = False,
) -> tuple[bool, bool]:
    opened_now, started_now = apply_task_timer_engagement(
        session,
        work=work,
        event_type=event_type,
        now=now,
        ensure_draft=ensure_draft,
    )
    if event_type not in {TaskEventType.TASK_STARTED, TaskEventType.TASK_RESUMED}:
        return opened_now, started_now
    work.project(
        session,
        task_status=_task_status_for_engagement(work.task),
        occurred_at=now,
    )
    return opened_now, started_now


def record_task_activity(
    session: Session,
    *,
    task: Task,
    actor: User,
    activity: TaskActivityRequest,
) -> Task:
    if task.assignee_user_id != actor.id:
        raise PermissionError("Only the assignee may record task activity.")
    if _task_activity_already_recorded(session, task=task, actor=actor, activity=activity):
        return task
    if task.status == TaskStatus.TASK_LOCKED:
        raise DomainConflictError("Completed tasks may not record activity.")
    now = study_now(session)
    server_received_at = real_now_utc()
    work = require_lease_validated_task_work_context(
        session,
        task=task,
        actor=actor,
        identity=activity.lease_identity,
        permission_message="Only the assignee may record task activity.",
        locked_message="Completed tasks may not be edited.",
    )
    if activity.task_work_artifact_id != work.artifact.id:
        raise DomainConflictError("Task activity does not match the active work artifact.")
    with work.mutation(session, require_active=True):
        artifact = work.artifact
        actor_had_started_before_event = durable_task_started_exists(
            session,
            task_id=task.id,
            artifact_id=artifact.id,
            actor_user_id=actor.id,
        )
        should_log_event = True
        if activity.event_type == TaskEventType.TASK_STARTED:
            if actor_had_started_before_event:
                should_log_event = False
            else:
                if artifact.started_at is None:
                    apply_task_timer_engagement(
                        session,
                        work=work,
                        event_type=activity.event_type,
                        now=now,
                        ensure_draft=True,
                    )
        elif activity.event_type == TaskEventType.TASK_RESUMED:
            apply_task_timer_engagement(
                session,
                work=work,
                event_type=activity.event_type,
                now=now,
                ensure_draft=True,
            )
        elif activity.event_type == TaskEventType.QUESTIONNAIRE_STARTED:
            if artifact.questionnaire_started_at is None:
                artifact.questionnaire_started_at = now
                artifact.timer_state = TaskTimerState.RUNNING
                record_milestone_snapshot(
                    artifact,
                    milestone_key="questionnaire_started",
                    occurred_at=artifact.questionnaire_started_at,
                    snapshot=TaskTimerSnapshot(
                        raw_elapsed_seconds=activity.raw_elapsed_seconds,
                        system_active_seconds=activity.system_active_seconds,
                    ),
                )
            else:
                should_log_event = False
        elif activity.event_type == TaskEventType.TASK_PAUSED:
            artifact.timer_state = TaskTimerState.PAUSED
        artifact.updated_at = now
        task_status = None
        if activity.event_type in {TaskEventType.TASK_STARTED, TaskEventType.TASK_RESUMED}:
            task_status = _task_status_for_engagement(task)
        work.project(session, task_status=task_status, occurred_at=now)
        if should_log_event:
            ingest_task_timer_event(
                session,
                mode=TimerEventIngestionMode.ACTIVE_ACTIVITY,
                task_id=task.id,
                work_item=artifact,
                actor_user_id=actor.id,
                event=activity,
                logger=logger,
                log_message="Task activity timer idempotency collision",
                server_received_at=server_received_at,
                has_started=actor_had_started_before_event,
                occurred_at=now,
            )
    return task


def _task_activity_already_recorded(
    session: Session,
    *,
    task: Task,
    actor: User,
    activity: TaskActivityRequest,
) -> bool:
    return task_timer_event_already_recorded(
        session,
        task_id=task.id,
        actor_user_id=actor.id,
        event=activity,
        logger=logger,
        log_message="Task activity timer idempotency collision",
        actor_scoped=True,
    )


def complete_task_plan(
    session: Session,
    *,
    task: Task,
    actor: User,
    plan_text: str,
    lease_identity: TaskEditLeaseIdentity,
    expected_base_final_version: int,
    expected_draft_version: int | None = None,
    timer_snapshot: TaskTimerSnapshot | None = None,
    allow_implicit_start: bool = True,
    lease_validation_mode: LeaseValidationMode = "live",
) -> None:
    now = study_now(session)
    if task.role == StudyRole.A:
        raise DomainConflictError("Use Anes-A-specific endpoints for Anes-A plan completion.")
    work = _require_task_work_context_for_lease(
        session,
        task=task,
        actor=actor,
        identity=lease_identity,
        permission_message="Only the assignee may complete the plan step.",
        locked_message="Completed tasks may not be edited.",
        lease_validation_mode=lease_validation_mode,
    )
    work.require_edit_lease_identity(lease_identity)
    artifact = work.artifact
    validate_expected_draft_version(
        work=work,
        expected_draft_version=expected_draft_version,
    )
    validate_expected_base_final_version(
        work=work,
        expected_base_final_version=expected_base_final_version,
    )
    ensure_secondary_reviewer_attested(session, task=task)
    ensure_no_pending_assignment_concern(session, task=task)
    if not plan_text.strip():
        raise DomainConflictError("Written anesthetic plan is required.")
    with work.mutation(session, require_active=True):
        if artifact.task_step not in {TaskStep.PLAN, TaskStep.TASK_STARTED}:
            raise DomainConflictError("Task plan can only be completed from the plan step.")
        if not allow_implicit_start and artifact.started_at is None:
            raise TimingEvidenceMissingError(
                "Durable timing evidence is required for this workflow command."
            )
        _opened_now, started_now = _mark_task_engaged(session, work=work, now=now)
        if started_now:
            record_artifact_timing_event(
                session,
                task_id=task.id,
                work_item=artifact,
                event_type=TaskEventType.TASK_STARTED,
                actor_user_id=actor.id,
                occurred_at=now,
            )
        update_draft_plan(
            session,
            work=work,
            plan_text=plan_text,
        )
        artifact.plan_completed_at = now
        # Snapshot values are exported as client corroboration. Canonical timing
        # is updated below by recording and replaying the PLAN_COMPLETED event.
        record_milestone_snapshot(
            artifact,
            milestone_key="plan_completed",
            occurred_at=artifact.plan_completed_at,
            snapshot=timer_snapshot,
        )
        artifact.task_step = (
            TaskStep.EFFICIENCY_QUESTIONNAIRE
            if task.role == StudyRole.D
            else TaskStep.UTILITY_QUESTIONNAIRE
        )
        artifact.timer_state = TaskTimerState.PAUSED
        artifact.updated_at = now
        work.project(
            session,
            task_status=_task_status_for_engagement(task),
            occurred_at=now,
        )
        record_artifact_timing_event(
            session,
            task_id=task.id,
            work_item=artifact,
            event_type=TaskEventType.PLAN_COMPLETED,
            actor_user_id=actor.id,
            payload={"phase": "task_plan"},
            occurred_at=now,
        )


def submit_task(
    session: Session,
    *,
    task: Task,
    actor: User,
    payload: TaskSubmitRequest,
) -> TaskFinal:
    if task.role == StudyRole.A:
        with intake_lifecycle_lock(session):
            task_id = getattr(task, "id", None)
            if task_id is not None:
                locked_task = session.exec(
                    select(Task)
                    .where(Task.id == task_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                ).first()
                if locked_task is None:
                    raise DomainNotFoundError("Task not found.")
                task = locked_task
            return _submit_task(
                session,
                task=task,
                actor=actor,
                payload=payload,
            )
    return _submit_task(
        session,
        task=task,
        actor=actor,
        payload=payload,
    )


def submit_task_from_terminal_command(
    session: Session,
    *,
    task: Task,
    actor: User,
    lease_identity: TaskEditLeaseIdentity,
    expected_base_final_version: int,
    plan_text: str,
    form_json: dict[str, object],
    questionnaire_json: dict[str, object],
    self_reported_inactive_seconds: int = 0,
    timer_snapshot: TaskTimerSnapshot | None = None,
    lease_validation_mode: LeaseValidationMode = "live",
) -> TaskFinal:
    payload = TaskSubmitRequest(
        lease_identity=lease_identity,
        draft_version=0,
        base_final_version=expected_base_final_version,
        plan_text=plan_text,
        form_json=form_json,
        questionnaire_json=questionnaire_json,
        self_reported_inactive_seconds=self_reported_inactive_seconds,
        timer_snapshot=timer_snapshot,
    )
    if task.role == StudyRole.A:
        with intake_lifecycle_lock(session):
            task_id = getattr(task, "id", None)
            if task_id is not None:
                locked_task = session.exec(
                    select(Task)
                    .where(Task.id == task_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                ).first()
                if locked_task is None:
                    raise DomainNotFoundError("Task not found.")
                task = locked_task
            return _submit_task_impl(
                session,
                task=task,
                actor=actor,
                payload=payload,
                validate_draft_version=False,
                lease_validation_mode=lease_validation_mode,
            )
    return _submit_task_impl(
        session,
        task=task,
        actor=actor,
        payload=payload,
        validate_draft_version=False,
        lease_validation_mode=lease_validation_mode,
    )


def _submit_task(
    session: Session,
    *,
    task: Task,
    actor: User,
    payload: TaskSubmitRequest,
) -> TaskFinal:
    return _submit_task_impl(
        session,
        task=task,
        actor=actor,
        payload=payload,
        validate_draft_version=True,
        lease_validation_mode="live",
    )


def _submit_task_impl(
    session: Session,
    *,
    task: Task,
    actor: User,
    payload: TaskSubmitRequest,
    validate_draft_version: bool,
    lease_validation_mode: LeaseValidationMode,
) -> TaskFinal:
    now = study_now(session)
    work = _require_task_work_context_for_lease(
        session,
        task=task,
        actor=actor,
        identity=payload.lease_identity,
        permission_message="Only the assignee may submit this task.",
        locked_message="Completed tasks may not be submitted again.",
        lease_validation_mode=lease_validation_mode,
    )
    work.require_edit_lease_identity(payload.lease_identity)
    artifact = work.artifact
    if task.role != StudyRole.A:
        ensure_secondary_reviewer_attested(session, task=task)
        ensure_no_pending_assignment_concern(session, task=task)
    if validate_draft_version and payload.draft_version != artifact.draft_version:
        raise DomainConflictError("Draft version conflict.")
    if payload.base_final_version != artifact.final_version:
        raise DomainConflictError("Base final version conflict.")
    if not payload.plan_text.strip():
        raise DomainConflictError("Written anesthetic plan is required.")
    if task.role == StudyRole.A and artifact.task_step != TaskStep.UTILITY_QUESTIONNAIRE:
        raise DomainConflictError("Anes-A can only submit from the utility questionnaire step.")
    if task.role == StudyRole.D and artifact.task_step != TaskStep.EFFICIENCY_QUESTIONNAIRE:
        raise DomainConflictError("Anes-D can only submit from the efficiency questionnaire step.")
    if (
        task.role in {StudyRole.B, StudyRole.C}
        and artifact.task_step != TaskStep.UTILITY_QUESTIONNAIRE
    ):
        raise DomainConflictError("Utility questionnaire step must be complete before submit.")
    write_result = normalize_workflow_owned_write_payload(
        role=task.role,
        task_step=artifact.task_step,
        form_json=payload.form_json,
        questionnaire_json=payload.questionnaire_json,
    )
    blocking_messages = write_result.blocking_messages()
    if blocking_messages:
        raise DomainConflictError(" ".join(blocking_messages))
    completion_result = validate_workflow_completion_payload(
        role=task.role,
        task_step=artifact.task_step,
        questionnaire_json=write_result.normalized.questionnaire_json,
    )
    if not completion_result.is_valid:
        raise DomainConflictError(" ".join(completion_result.messages()))

    with work.mutation(session, require_active=True):
        backfilled_questionnaire_started = artifact.questionnaire_started_at is None
        artifact.questionnaire_started_at = artifact.questionnaire_started_at or now
        # Terminal snapshots remain diagnostics unless represented by durable
        # timing events that task_timer_events can replay.
        record_milestone_snapshot(
            artifact,
            milestone_key="questionnaire_started",
            occurred_at=artifact.questionnaire_started_at,
            snapshot=payload.timer_snapshot,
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
            snapshot=payload.timer_snapshot,
        )
        record_milestone_snapshot(
            artifact,
            milestone_key="task_locked",
            occurred_at=artifact.locked_at,
            snapshot=payload.timer_snapshot,
        )
        artifact.task_step = TaskStep.SUBMITTED
        artifact.final_version += 1
        artifact.self_reported_inactive_seconds = payload.self_reported_inactive_seconds
        recompute_adjusted_active_seconds(artifact)
        artifact.updated_at = now
        closeout_snapshot = work.close_for_submission(
            session,
            timer_snapshot=payload.timer_snapshot,
            occurred_at=now,
        )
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
            plan_text=payload.plan_text,
            form_json=write_result.normalized.form_json,
            questionnaire_json=write_result.normalized.questionnaire_json,
            submitted_at=now,
            updated_at=now,
        )
        session.add(final)
        log_task_event(
            session,
            task_id=task.id,
            event_type=TaskEventType.QUESTIONNAIRE_SUBMITTED,
            actor_user_id=actor.id,
            task_work_artifact_id=artifact.id,
            occurred_at=now,
        )
        record_artifact_timing_event(
            session,
            task_id=task.id,
            work_item=artifact,
            event_type=TaskEventType.TASK_LOCKED,
            actor_user_id=actor.id,
            occurred_at=now,
        )

        case = session.exec(
            select(Case)
            .where(Case.id == task.case_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).first()
        if case is not None and task.role == StudyRole.A and case.subset_selected:
            case.status = CaseStatus.CASE_PHASE_1_READY
            case.updated_at = now
            session.add(case)
        if case is not None:
            sync_case_state(session, case=case)
        if task.role in {StudyRole.B, StudyRole.C, StudyRole.D}:
            refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))
        return final
