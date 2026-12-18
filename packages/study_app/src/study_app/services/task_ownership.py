"""Task work artifact and ownership ledger helpers."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import desc
from sqlmodel import Session, select
from study_app.db import advisory_lock, stable_advisory_lock_key
from study_app.domain_errors import DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    AssignmentOwnershipEndReason,
    Case,
    StudyRole,
    Task,
    TaskStatus,
    TaskStep,
    TaskTimerState,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TaskWorkEditLease,
    TaskWorkKind,
    User,
)
from study_app.schemas_workflow import (
    AssignmentSummary,
    TaskOwnershipSegmentSummary,
    TaskTimerSnapshot,
    TaskWorkArtifactSummary,
    TaskWorkArtifactTimingEvidenceSummary,
)
from study_app.services.public_ids import TaskIdentityFields, task_identity_fields
from study_app.services.source_anes_a_final import stamp_source_anes_a_final_if_enabled
from study_app.services.study_clock import now as study_now
from study_app.services.study_clock import real_now_utc
from study_app.services.task_timing_evidence import (
    analysis_timing_command_for_task,
    task_work_artifact_timing_evidence_status,
)
from study_app.services.task_work_artifact_read_policy import (
    PRESERVED_TASK_WORK_ARTIFACT_STATUSES,
)
from study_app.services.task_work_artifact_status import (
    RESUMABLE_ARTIFACT_STATUSES,
    coerce_task_work_artifact_status,
    task_work_artifact_status_matches_task,
)
from study_app.services.task_work_evidence import (
    artifact_has_started_work as _canonical_artifact_has_started_work,
)
from study_app.sqltypes import sql_attr

TASK_WORK_ARTIFACT_LOCK_NAMESPACE = "task-work-artifact"


def task_work_artifact_lock_key(task_id: UUID) -> int:
    return stable_advisory_lock_key(TASK_WORK_ARTIFACT_LOCK_NAMESPACE, task_id)


@contextmanager
def task_work_artifact_lock(session: Session, *, task: Task) -> Iterator[None]:
    """Serialize task work-artifact ownership mutations for one task."""

    if not hasattr(session, "get_bind"):
        yield
        return
    with advisory_lock(session, task_work_artifact_lock_key(task.id)):
        yield


@contextmanager
def task_ownership_lock(session: Session, *, task: Task) -> Iterator[None]:
    """Serialize task ownership ledger and pointer mutations for one task."""

    with task_work_artifact_lock(session, task=task):
        yield


def coerce_assignment_ownership_end_reason(
    reason: AssignmentOwnershipEndReason | str | None,
) -> AssignmentOwnershipEndReason | None:
    if reason is None:
        return None
    return (
        reason
        if isinstance(reason, AssignmentOwnershipEndReason)
        else AssignmentOwnershipEndReason(str(reason))
    )


def _require_assignment_ownership_end_reason(
    end_reason: AssignmentOwnershipEndReason,
) -> AssignmentOwnershipEndReason:
    if not isinstance(end_reason, AssignmentOwnershipEndReason):
        raise TypeError("Task ownership close requires AssignmentOwnershipEndReason.")
    return end_reason


def _expire_task_work_edit_leases(
    session: Session,
    *,
    task_id: UUID,
    task_work_artifact_id: UUID | None = None,
    occurred_at: datetime,
) -> None:
    if not hasattr(session, "exec"):
        return
    statement = select(TaskWorkEditLease).where(TaskWorkEditLease.task_id == task_id)
    if task_work_artifact_id is not None:
        statement = statement.where(
            TaskWorkEditLease.task_work_artifact_id == task_work_artifact_id
        )
    if hasattr(statement, "with_for_update"):
        statement = statement.with_for_update()
    leases = list(session.exec(statement).all())
    operational_now = real_now_utc()
    for lease in leases:
        if _coerce_utc(lease.expires_at) > operational_now:
            lease.expires_at = operational_now
        lease.renewed_at = operational_now
        lease.updated_at = operational_now
        session.add(lease)


def _coerce_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _artifact_identity_fields(session: Session, *, task: Task) -> TaskIdentityFields:
    from study_app.models import Case

    case = session.get(Case, task.case_id)
    if case is None:
        raise ValueError("Task artifact is missing its case context.")
    return task_identity_fields(session, case=case, task=task)


def _artifact_status_matches_task(task: Task, artifact: TaskWorkArtifact) -> bool:
    return task_work_artifact_status_matches_task(
        task_status=task.status,
        artifact_status=artifact.status,
    )


def _artifact_matches_task_owner_scope(
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    owner_user_id: UUID | None,
) -> bool:
    if artifact.task_id != task.id:
        return False
    if artifact.case_id != task.case_id:
        return False
    if str(artifact.role) != str(task.role):
        return False
    if owner_user_id is not None and artifact.owner_user_id != owner_user_id:
        return False
    return _artifact_status_matches_task(task, artifact)


def _validate_task_work_artifact_scope(
    *,
    task: Task,
    artifact: TaskWorkArtifact,
    owner_user_id: UUID | None,
    validate_current_status: bool = True,
) -> None:
    if artifact.task_id != task.id:
        raise DomainInvariantError("Task work artifact does not belong to this task.")
    if artifact.case_id != task.case_id:
        raise DomainInvariantError("Task work artifact does not match task case.")
    if str(artifact.role) != str(task.role):
        raise DomainInvariantError("Task work artifact does not match task role.")
    if owner_user_id is not None and artifact.owner_user_id != owner_user_id:
        raise DomainInvariantError("Task work artifact does not match task owner.")
    if validate_current_status and not _artifact_status_matches_task(task, artifact):
        raise DomainInvariantError("Task work artifact status does not match task state.")


def task_work_artifact_summary(
    session: Session,
    *,
    artifact: TaskWorkArtifact,
    owner: User | None = None,
) -> TaskWorkArtifactSummary:
    task = session.get(Task, artifact.task_id)
    if task is None:
        raise ValueError("Task work artifact is missing its task.")
    identity = _artifact_identity_fields(session, task=task)
    timing_evidence_status = task_work_artifact_timing_evidence_status(
        session,
        task=task,
        artifact=artifact,
        actor=owner,
        command_type=analysis_timing_command_for_task(task),
    )
    artifact_work_kind = getattr(artifact, "work_kind", TaskWorkKind.STANDARD)
    work_kind = (
        artifact_work_kind.value
        if hasattr(artifact_work_kind, "value")
        else str(artifact_work_kind)
    )
    return TaskWorkArtifactSummary(
        id=artifact.id,
        task_id=identity["task_id"],
        task_uuid=task.id,
        owner_user_id=artifact.owner_user_id,
        owner_display_name=owner.display_name if owner else None,
        work_kind=work_kind,
        correction_request_id=getattr(artifact, "correction_request_id", None),
        status=coerce_task_work_artifact_status(artifact.status),
        current_assignment_id=artifact.current_assignment_id,
        created_by_assignment_id=artifact.created_by_assignment_id,
        resumed_from_artifact_id=artifact.resumed_from_artifact_id,
        task_step=artifact.task_step,
        timer_state=artifact.timer_state,
        timing_evidence=TaskWorkArtifactTimingEvidenceSummary(
            contract=timing_evidence_status.contract,
            status=timing_evidence_status.status.value,
            requirement=timing_evidence_status.requirement.value,
            has_client_authored_task_started=(
                timing_evidence_status.has_client_authored_task_started
            ),
            source=timing_evidence_status.source.value,
            reason_code=timing_evidence_status.reason_code,
            assigned_at=timing_evidence_status.assigned_at,
            reason=timing_evidence_status.reason,
            legacy_timing_export_run_id=timing_evidence_status.legacy_timing_export_run_id,
            legacy_timing_exported_at=timing_evidence_status.legacy_timing_exported_at,
            legacy_timing_accepted_at=timing_evidence_status.legacy_timing_accepted_at,
            legacy_timing_accepted_by_user_id=(
                timing_evidence_status.legacy_timing_accepted_by_user_id
            ),
            legacy_timing_acceptance_source=(
                timing_evidence_status.legacy_timing_acceptance_source
            ),
            legacy_timing_acceptance_reason=(
                timing_evidence_status.legacy_timing_acceptance_reason
            ),
        ),
        draft_version=artifact.draft_version,
        final_version=artifact.final_version,
        opened_at=artifact.opened_at,
        elapsed_timer_anchor_at=artifact.elapsed_timer_anchor_at,
        started_at=artifact.started_at,
        plan_completed_at=artifact.plan_completed_at,
        manual_chart_review_completed_at=artifact.manual_chart_review_completed_at,
        initial_plan_completed_at=artifact.initial_plan_completed_at,
        chat_ehr_chart_review_completed_at=artifact.chat_ehr_chart_review_completed_at,
        updated_plan_completed_at=artifact.updated_plan_completed_at,
        questionnaire_started_at=artifact.questionnaire_started_at,
        submitted_at=artifact.submitted_at,
        locked_at=artifact.locked_at,
        raw_elapsed_seconds=artifact.raw_elapsed_seconds,
        system_active_seconds=artifact.system_active_seconds,
        self_reported_inactive_seconds=artifact.self_reported_inactive_seconds,
        adjusted_active_seconds=artifact.adjusted_active_seconds,
        milestone_timings_json=artifact.milestone_timings_json,
        initial_plan_raw_elapsed_seconds=artifact.initial_plan_raw_elapsed_seconds,
        initial_plan_active_seconds=artifact.initial_plan_active_seconds,
        plan_completion_raw_elapsed_seconds=artifact.plan_completion_raw_elapsed_seconds,
        plan_completion_active_seconds=artifact.plan_completion_active_seconds,
        last_resumed_at=artifact.last_resumed_at,
        last_released_at=artifact.last_released_at,
    )


def _ownership_segment_from_assignment(
    session: Session,
    *,
    assignment: AssignmentDecision,
) -> TaskOwnershipSegmentSummary:
    task = session.get(Task, assignment.task_id)
    owner = session.get(User, assignment.assigned_user_id)
    task_identity = None
    if task is not None:
        task_identity = _artifact_identity_fields(session, task=task)
    return TaskOwnershipSegmentSummary(
        assignment_decision_id=assignment.id,
        task_id=task_identity["task_id"] if task_identity else None,
        task_uuid=task.id if task else None,
        task_work_artifact_id=assignment.task_work_artifact_id,
        owner_user_id=assignment.assigned_user_id,
        owner_display_name=owner.display_name if owner else None,
        started_at=assignment.decided_at,
        ended_at=assignment.ownership_ended_at,
        end_reason=coerce_assignment_ownership_end_reason(assignment.ownership_end_reason),
        released_at=assignment.released_at,
        published_at=assignment.published_at,
    )


def task_ownership_segments(
    session: Session,
    *,
    task: Task,
) -> list[TaskOwnershipSegmentSummary]:
    assignments = list(
        session.exec(
            select(AssignmentDecision)
            .where(AssignmentDecision.task_id == task.id)
            .order_by(desc(sql_attr(AssignmentDecision.decided_at)))
        ).all()
    )
    return [
        _ownership_segment_from_assignment(session, assignment=assignment)
        for assignment in assignments
    ]


def task_ownership_time_seconds(
    session: Session,
    *,
    task: Task,
    now: datetime | None = None,
) -> int:
    current_time = now or study_now(session)
    total = 0
    for segment in task_ownership_segments(session, task=task):
        ended_at = segment.ended_at or current_time
        total += max(int((ended_at - segment.started_at).total_seconds()), 0)
    return total


def current_task_work_artifact(
    session: Session,
    *,
    task: Task,
) -> TaskWorkArtifact | None:
    if not hasattr(session, "no_autoflush"):
        return None
    with session.no_autoflush:
        owner_user_id = task.assignee_user_id
        if task.current_work_artifact_id is not None:
            artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
            if artifact is None:
                raise DomainInvariantError("Task current work artifact is missing.")
            if _artifact_matches_task_owner_scope(
                task=task, artifact=artifact, owner_user_id=owner_user_id
            ):
                return artifact
            raise DomainInvariantError("Task current work artifact pointer is inconsistent.")
        if owner_user_id is None:
            return None
        raise DomainInvariantError("Assigned task is missing its current work artifact pointer.")


def require_current_task_work_artifact(
    session: Session,
    *,
    task: Task,
) -> TaskWorkArtifact:
    artifact = current_task_work_artifact(session, task=task)
    if artifact is None:
        raise DomainInvariantError("Task current work artifact is missing.")
    return artifact


def _artifact_has_started_work(artifact: TaskWorkArtifact) -> bool:
    return _canonical_artifact_has_started_work(artifact)


def task_has_started_or_preserved_work(
    session: Session | None,
    *,
    task: Task | None,
) -> bool:
    """Return true when started work lives on preserved artifacts."""

    if task is None or session is None or not hasattr(session, "exec"):
        return False
    artifacts = session.exec(
        select(TaskWorkArtifact).where(
            TaskWorkArtifact.task_id == task.id,
            sql_attr(TaskWorkArtifact.status).in_(PRESERVED_TASK_WORK_ARTIFACT_STATUSES),
        )
    ).all()
    return any(_canonical_artifact_has_started_work(artifact) for artifact in artifacts)


def _artifact_status_for_ownership_end(
    end_reason: AssignmentOwnershipEndReason,
) -> TaskWorkArtifactStatus:
    if end_reason == AssignmentOwnershipEndReason.SUBMITTED:
        return TaskWorkArtifactStatus.SUBMITTED
    if end_reason == AssignmentOwnershipEndReason.LOCKED:
        return TaskWorkArtifactStatus.LOCKED
    if end_reason == AssignmentOwnershipEndReason.SUPERSEDED:
        return TaskWorkArtifactStatus.SUPERSEDED
    if end_reason == AssignmentOwnershipEndReason.VOIDED:
        return TaskWorkArtifactStatus.ABANDONED
    return TaskWorkArtifactStatus.RELEASED


def _task_case_attribution_block_id(session: Session, *, task: Task) -> UUID:
    case = session.get(Case, task.case_id)
    if case is None:
        raise DomainInvariantError("Task work attribution requires a task case.")
    role = StudyRole(str(task.role))
    block_id = (case.accrual_block_id or case.block_id) if role == StudyRole.A else case.block_id
    if block_id is None:
        raise DomainInvariantError("Task work attribution requires a case block.")
    return block_id


def resolve_task_work_attribution_block_id(
    session: Session,
    *,
    task: Task,
    assignment: AssignmentDecision | None = None,
    artifact: TaskWorkArtifact | None = None,
    attribution_block_id: UUID | None = None,
) -> UUID:
    if attribution_block_id is not None:
        return attribution_block_id
    if assignment is not None and assignment.assignment_block_id is not None:
        return assignment.assignment_block_id
    if artifact is not None and artifact.attribution_block_id is not None:
        return artifact.attribution_block_id
    return _task_case_attribution_block_id(session, task=task)


def _artifact_attribution_matches_target(
    *,
    artifact: TaskWorkArtifact,
    target_attribution_block_id: UUID,
) -> bool:
    return artifact.attribution_block_id == target_attribution_block_id


def _should_replace_empty_released_artifact_for_attribution(
    *,
    artifact: TaskWorkArtifact,
    target_attribution_block_id: UUID,
) -> bool:
    return (
        artifact.status == TaskWorkArtifactStatus.RELEASED
        and not _canonical_artifact_has_started_work(artifact)
        and not _artifact_attribution_matches_target(
            artifact=artifact,
            target_attribution_block_id=target_attribution_block_id,
        )
    )


def _replacement_target_attribution_block_id(
    session: Session,
    *,
    task: Task,
    assignment: AssignmentDecision | None = None,
    attribution_block_id: UUID | None = None,
) -> UUID | None:
    if attribution_block_id is not None:
        return attribution_block_id
    if assignment is not None and assignment.assignment_block_id is not None:
        return assignment.assignment_block_id
    case = session.get(Case, task.case_id)
    if case is None:
        raise DomainInvariantError("Task work attribution requires a task case.")
    role = StudyRole(str(task.role))
    block_id = (case.accrual_block_id or case.block_id) if role == StudyRole.A else case.block_id
    return block_id


def ensure_task_work_artifact(
    session: Session,
    *,
    task: Task,
    owner_user_id: UUID,
    assignment: AssignmentDecision | None = None,
    attribution_block_id: UUID | None = None,
    resume_existing_artifact: bool = True,
) -> TaskWorkArtifact:
    with task_work_artifact_lock(session, task=task):
        return _ensure_task_work_artifact(
            session,
            task=task,
            owner_user_id=owner_user_id,
            assignment=assignment,
            attribution_block_id=attribution_block_id,
            resume_existing_artifact=resume_existing_artifact,
        )


def _ensure_task_work_artifact(
    session: Session,
    *,
    task: Task,
    owner_user_id: UUID,
    assignment: AssignmentDecision | None = None,
    attribution_block_id: UUID | None = None,
    resume_existing_artifact: bool = True,
) -> TaskWorkArtifact:
    existing = None
    no_autoflush = session.no_autoflush if hasattr(session, "no_autoflush") else nullcontext()
    with no_autoflush:
        now = study_now(session)
        target_attribution_block_id = _replacement_target_attribution_block_id(
            session,
            task=task,
            assignment=assignment,
            attribution_block_id=attribution_block_id,
        )
        if task.current_work_artifact_id is not None:
            pointer_artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
            if pointer_artifact is not None:
                if pointer_artifact.task_id != task.id:
                    raise DomainInvariantError("Task work artifact does not belong to this task.")
                if pointer_artifact.case_id != task.case_id:
                    raise DomainInvariantError("Task work artifact does not match task case.")
                if str(pointer_artifact.role) != str(task.role):
                    raise DomainInvariantError("Task work artifact does not match task role.")
                if _artifact_matches_task_owner_scope(
                    task=task,
                    artifact=pointer_artifact,
                    owner_user_id=owner_user_id,
                ):
                    existing = pointer_artifact
                else:
                    raise DomainInvariantError(
                        "Task current work artifact pointer is inconsistent."
                    )
            else:
                raise DomainInvariantError("Task current work artifact is missing.")
        if existing is None and resume_existing_artifact:
            existing = session.exec(
                select(TaskWorkArtifact)
                .where(
                    TaskWorkArtifact.task_id == task.id,
                    TaskWorkArtifact.case_id == task.case_id,
                    TaskWorkArtifact.role == task.role,
                    TaskWorkArtifact.owner_user_id == owner_user_id,
                    sql_attr(TaskWorkArtifact.status).in_(RESUMABLE_ARTIFACT_STATUSES),
                )
                .order_by(
                    desc(sql_attr(TaskWorkArtifact.last_released_at)),
                    desc(sql_attr(TaskWorkArtifact.updated_at)),
                    desc(sql_attr(TaskWorkArtifact.created_at)),
                )
            ).first()
            if existing is not None:
                _validate_task_work_artifact_scope(
                    task=task,
                    artifact=existing,
                    owner_user_id=owner_user_id,
                    validate_current_status=False,
                )
        if (
            existing is not None
            and target_attribution_block_id is not None
            and _should_replace_empty_released_artifact_for_attribution(
                artifact=existing,
                target_attribution_block_id=target_attribution_block_id,
            )
        ):
            existing.status = TaskWorkArtifactStatus.SUPERSEDED
            existing.current_assignment_id = None
            existing.updated_at = now
            session.add(existing)
            session.flush([existing])
            if task.current_work_artifact_id == existing.id:
                task.current_work_artifact_id = None
            existing = None
        resolved_attribution_block_id = resolve_task_work_attribution_block_id(
            session,
            task=task,
            assignment=assignment,
            artifact=existing,
            attribution_block_id=attribution_block_id,
        )
    if assignment is not None and assignment.assignment_block_id is None:
        assignment.assignment_block_id = resolved_attribution_block_id
    if existing is not None:
        _validate_task_work_artifact_scope(
            task=task,
            artifact=existing,
            owner_user_id=owner_user_id,
            validate_current_status=False,
        )
        existing.status = TaskWorkArtifactStatus.ACTIVE
        existing.current_assignment_id = (
            assignment.id if assignment is not None else existing.current_assignment_id
        )
        if existing.attribution_block_id is None:
            existing.attribution_block_id = resolved_attribution_block_id
        _validate_task_work_artifact_scope(
            task=task,
            artifact=existing,
            owner_user_id=owner_user_id,
        )
        existing.last_resumed_at = now
        if assignment is not None and existing.created_by_assignment_id is None:
            existing.created_by_assignment_id = assignment.id
        task.current_work_artifact_id = existing.id
        task.current_assignment_decision_id = (
            assignment.id if assignment is not None else task.current_assignment_decision_id
        )
        task.updated_at = now
        existing.updated_at = now
        session.add(task)
        session.add(existing)
        session.flush([task, existing])
        return existing

    artifact = TaskWorkArtifact(
        task_id=task.id,
        case_id=task.case_id,
        role=task.role,
        owner_user_id=owner_user_id,
        status=TaskWorkArtifactStatus.ACTIVE,
        current_assignment_id=assignment.id if assignment is not None else None,
        attribution_block_id=resolved_attribution_block_id,
        created_by_assignment_id=assignment.id if assignment is not None else None,
        resumed_from_artifact_id=task.current_work_artifact_id,
        task_step=TaskStep.TASK_STARTED,
        timer_state=TaskTimerState.NOT_STARTED,
        opened_at=None,
        elapsed_timer_anchor_at=None,
        started_at=None,
        plan_completed_at=None,
        manual_chart_review_completed_at=None,
        initial_plan_completed_at=None,
        chat_ehr_chart_review_completed_at=None,
        updated_plan_completed_at=None,
        questionnaire_started_at=None,
        submitted_at=None,
        locked_at=None,
        draft_version=0,
        final_version=0,
        raw_elapsed_seconds=0,
        system_active_seconds=0,
        self_reported_inactive_seconds=0,
        adjusted_active_seconds=0,
        milestone_timings_json={},
        initial_plan_raw_elapsed_seconds=0,
        initial_plan_active_seconds=0,
        plan_completion_raw_elapsed_seconds=0,
        plan_completion_active_seconds=0,
        last_resumed_at=now,
    )
    artifact.updated_at = now
    session.add(artifact)
    session.flush([artifact])
    task.current_work_artifact_id = artifact.id
    task.current_assignment_decision_id = assignment.id if assignment is not None else None
    task.updated_at = now
    session.add(task)
    session.flush([task])
    return artifact


def close_task_work_artifact_for_ownership_end(
    session: Session,
    *,
    task: Task,
    end_reason: AssignmentOwnershipEndReason,
    timer_snapshot: TaskTimerSnapshot | None,
    occurred_at: datetime,
    actor_user_id: UUID | None,
) -> TaskWorkArtifact | None:
    _ = actor_user_id
    _ = timer_snapshot
    end_reason = _require_assignment_ownership_end_reason(end_reason)
    artifact = current_task_work_artifact(session, task=task)
    if artifact is not None:
        _expire_task_work_edit_leases(
            session,
            task_id=task.id,
            task_work_artifact_id=artifact.id,
            occurred_at=occurred_at,
        )
        artifact.timer_state = TaskTimerState.PAUSED
        artifact.status = _artifact_status_for_ownership_end(end_reason)
        artifact.current_assignment_id = None
        artifact.last_released_at = occurred_at
        artifact.updated_at = occurred_at
        task.current_work_artifact_id = artifact.id
        task.updated_at = occurred_at
        session.add(task)
        session.add(artifact)
    return artifact


def close_task_work_artifact_for_release(
    session: Session,
    *,
    task: Task,
    end_reason: AssignmentOwnershipEndReason,
    timer_snapshot: TaskTimerSnapshot | None,
    occurred_at: datetime,
    actor_user_id: UUID | None,
) -> TaskWorkArtifact | None:
    return close_task_work_artifact_for_ownership_end(
        session,
        task=task,
        end_reason=end_reason,
        timer_snapshot=timer_snapshot,
        occurred_at=occurred_at,
        actor_user_id=actor_user_id,
    )


def close_assignment_work_artifact_for_ownership_end(
    session: Session,
    *,
    task: Task | None,
    assignment: AssignmentDecision,
    end_reason: AssignmentOwnershipEndReason,
    timer_snapshot: TaskTimerSnapshot | None,
    occurred_at: datetime,
    actor_user_id: UUID | None,
) -> TaskWorkArtifact | None:
    _ = timer_snapshot
    assignment_artifact_id = getattr(assignment, "task_work_artifact_id", None)
    if assignment.task_id is None:
        raise DomainInvariantError("Assignment is missing its task.")
    if assignment_artifact_id is None:
        raise DomainInvariantError("Assignment is missing its work artifact.")
    if task is not None and task.id != assignment.task_id:
        raise DomainInvariantError("Assignment does not match the supplied task.")
    if (
        task is not None
        and assignment_artifact_id is not None
        and task.current_work_artifact_id == assignment_artifact_id
    ):
        artifact = close_task_work_artifact_for_ownership_end(
            session,
            task=task,
            end_reason=end_reason,
            timer_snapshot=timer_snapshot,
            occurred_at=occurred_at,
            actor_user_id=actor_user_id,
        )
        if artifact is not None:
            _supersede_active_reviewer_assignment_concerns_for_ownership_end(
                session,
                task=task,
                assignment=assignment,
                artifact=artifact,
                occurred_at=occurred_at,
                actor_user_id=actor_user_id,
            )
        return artifact
    artifact = session.get(TaskWorkArtifact, assignment_artifact_id)
    if artifact is None:
        raise DomainInvariantError("Assignment work artifact is missing.")
    if artifact.task_id != assignment.task_id:
        raise DomainInvariantError("Assignment work artifact does not match assignment task.")
    if task is not None and artifact.task_id != task.id:
        raise DomainInvariantError("Assignment work artifact does not match supplied task.")
    if artifact.case_id != assignment.case_id:
        raise DomainInvariantError("Assignment work artifact does not match assignment case.")
    if str(artifact.role) != str(assignment.role):
        raise DomainInvariantError("Assignment work artifact does not match assignment role.")
    if artifact.owner_user_id != assignment.assigned_user_id:
        raise DomainInvariantError("Assignment work artifact does not match assignment owner.")
    _supersede_active_reviewer_assignment_concerns_for_ownership_end(
        session,
        task=task,
        assignment=assignment,
        artifact=artifact,
        occurred_at=occurred_at,
        actor_user_id=actor_user_id,
    )
    _expire_task_work_edit_leases(
        session,
        task_id=artifact.task_id,
        task_work_artifact_id=artifact.id,
        occurred_at=occurred_at,
    )
    artifact.timer_state = TaskTimerState.PAUSED
    artifact.status = _artifact_status_for_ownership_end(end_reason)
    artifact.current_assignment_id = None
    artifact.last_released_at = occurred_at
    artifact.updated_at = occurred_at
    session.add(artifact)
    return artifact


def _supersede_active_reviewer_assignment_concerns_for_ownership_end(
    session: Session,
    *,
    task: Task | None,
    assignment: AssignmentDecision,
    artifact: TaskWorkArtifact,
    occurred_at: datetime,
    actor_user_id: UUID | None,
) -> None:
    from study_app.models import Case
    from study_app.services.reviewer_assignment_concern_transitions import (
        supersede_active_reviewer_assignment_concerns_for_ownership,
    )

    resolved_task = task
    if resolved_task is None:
        resolved_task = session.get(Task, assignment.task_id)
    case = session.get(Case, assignment.case_id)
    supersede_active_reviewer_assignment_concerns_for_ownership(
        session,
        task=resolved_task,
        case=case,
        assignment_decision_id=assignment.id,
        task_work_artifact_id=artifact.id,
        superseded_at=occurred_at,
        actor_user_id=actor_user_id,
        reason="Task ownership ended before the assignment concern was resolved.",
    )


def end_assignment_ownership(
    session: Session,
    *,
    assignment: AssignmentDecision,
    end_reason: AssignmentOwnershipEndReason,
    occurred_at: datetime,
    override_reason: str | None = None,
) -> AssignmentDecision:
    assignment.released_at = (
        occurred_at if end_reason == AssignmentOwnershipEndReason.RELEASED else None
    )
    assignment.ownership_ended_at = occurred_at
    assignment.ownership_end_reason = end_reason
    if override_reason is not None:
        assignment.override_reason = override_reason
    assignment.updated_at = occurred_at
    session.add(assignment)
    return assignment


def prepare_task_for_ownership_queue(
    session: Session,
    *,
    task: Task,
    occurred_at: datetime,
) -> Task:
    _assert_no_active_assignment_pointer_for_queue(session, task=task)
    _close_detached_active_assignments_for_queue(
        session,
        task=task,
        occurred_at=occurred_at,
    )
    _close_detached_active_artifacts_for_queue(
        session,
        task=task,
        occurred_at=occurred_at,
    )
    _expire_task_work_edit_leases(
        session,
        task_id=task.id,
        task_work_artifact_id=None,
        occurred_at=occurred_at,
    )
    task.current_work_artifact_id = None
    task.current_assignment_decision_id = None
    task.status = TaskStatus.TASK_NEEDS_REASSIGNMENT
    task.assignee_user_id = None
    task.due_at = None
    task.updated_at = occurred_at
    session.add(task)
    return task


def _close_detached_active_assignments_for_queue(
    session: Session,
    *,
    task: Task,
    occurred_at: datetime,
) -> None:
    if StudyRole(str(task.role)) == StudyRole.A or not hasattr(session, "exec"):
        return
    assignments = list(
        session.exec(
            select(AssignmentDecision).where(
                AssignmentDecision.task_id == task.id,
                AssignmentDecision.case_id == task.case_id,
                AssignmentDecision.role == task.role,
                sql_attr(AssignmentDecision.ownership_ended_at).is_(None),
            )
        ).all()
    )
    for assignment in assignments:
        artifact = session.get(TaskWorkArtifact, assignment.task_work_artifact_id)
        if artifact is not None and artifact.task_id == task.id:
            _supersede_active_reviewer_assignment_concerns_for_ownership_end(
                session,
                task=task,
                assignment=assignment,
                artifact=artifact,
                occurred_at=occurred_at,
                actor_user_id=task.assignee_user_id,
            )
        end_assignment_ownership(
            session,
            assignment=assignment,
            end_reason=AssignmentOwnershipEndReason.RELEASED,
            occurred_at=occurred_at,
        )


def _close_detached_active_artifacts_for_queue(
    session: Session,
    *,
    task: Task,
    occurred_at: datetime,
) -> None:
    if not hasattr(session, "exec"):
        return
    artifacts = list(
        session.exec(
            select(TaskWorkArtifact).where(
                TaskWorkArtifact.task_id == task.id,
                TaskWorkArtifact.case_id == task.case_id,
                TaskWorkArtifact.role == task.role,
                TaskWorkArtifact.status == TaskWorkArtifactStatus.ACTIVE,
            )
        ).all()
    )
    for artifact in artifacts:
        _expire_task_work_edit_leases(
            session,
            task_id=task.id,
            task_work_artifact_id=artifact.id,
            occurred_at=occurred_at,
        )
        artifact.timer_state = TaskTimerState.PAUSED
        artifact.status = TaskWorkArtifactStatus.RELEASED
        artifact.current_assignment_id = None
        artifact.last_released_at = occurred_at
        artifact.updated_at = occurred_at
        session.add(artifact)


def _assert_no_active_assignment_pointer_for_queue(session: Session, *, task: Task) -> None:
    if StudyRole(str(task.role)) == StudyRole.A:
        return
    assignment_id = task.current_assignment_decision_id
    if assignment_id is None or not hasattr(session, "get"):
        return
    assignment = session.get(AssignmentDecision, assignment_id)
    if assignment is None:
        return
    if assignment.ownership_ended_at is None and assignment.released_at is None:
        raise DomainInvariantError("Task ownership must be closed before queue pointer clearing.")


def ensure_task_for_ownership_queue(
    session: Session,
    *,
    task: Task | None,
    case_id: UUID,
    role: StudyRole,
    occurred_at: datetime,
) -> Task:
    if task is None:
        task = Task(
            case_id=case_id,
            role=role,
            created_at=occurred_at,
            updated_at=occurred_at,
        )
    prepared = prepare_task_for_ownership_queue(
        session,
        task=task,
        occurred_at=occurred_at,
    )
    return stamp_source_anes_a_final_if_enabled(session, task=prepared)


def release_task_ownership_for_queue(
    session: Session,
    *,
    task: Task,
    assignment: AssignmentDecision,
    reason: str,
    timer_snapshot: TaskTimerSnapshot | None,
    occurred_at: datetime,
    actor_user_id: UUID | None,
) -> AssignmentDecision:
    with task_work_artifact_lock(session, task=task):
        close_assignment_work_artifact_for_ownership_end(
            session,
            task=task,
            assignment=assignment,
            end_reason=AssignmentOwnershipEndReason.RELEASED,
            timer_snapshot=timer_snapshot,
            occurred_at=occurred_at,
            actor_user_id=actor_user_id,
        )
        end_assignment_ownership(
            session,
            assignment=assignment,
            end_reason=AssignmentOwnershipEndReason.RELEASED,
            occurred_at=occurred_at,
            override_reason=reason,
        )
        prepare_task_for_ownership_queue(session, task=task, occurred_at=occurred_at)
    return assignment


def supersede_task_ownership(
    session: Session,
    *,
    task: Task | None,
    assignment: AssignmentDecision,
    reason: str,
    occurred_at: datetime,
    actor_user_id: UUID | None = None,
) -> AssignmentDecision:
    if task is not None:
        with task_work_artifact_lock(session, task=task):
            close_assignment_work_artifact_for_ownership_end(
                session,
                task=task,
                assignment=assignment,
                end_reason=AssignmentOwnershipEndReason.SUPERSEDED,
                timer_snapshot=None,
                occurred_at=occurred_at,
                actor_user_id=actor_user_id,
            )
            return end_assignment_ownership(
                session,
                assignment=assignment,
                end_reason=AssignmentOwnershipEndReason.SUPERSEDED,
                occurred_at=occurred_at,
                override_reason=reason,
            )
    close_assignment_work_artifact_for_ownership_end(
        session,
        task=None,
        assignment=assignment,
        end_reason=AssignmentOwnershipEndReason.SUPERSEDED,
        timer_snapshot=None,
        occurred_at=occurred_at,
        actor_user_id=actor_user_id,
    )
    return end_assignment_ownership(
        session,
        assignment=assignment,
        end_reason=AssignmentOwnershipEndReason.SUPERSEDED,
        occurred_at=occurred_at,
        override_reason=reason,
    )


def open_task_ownership(
    session: Session,
    *,
    task: Task,
    owner_user_id: UUID,
    assignment: AssignmentDecision | None = None,
    assignment_factory: Callable[[UUID], AssignmentDecision] | None = None,
    attribution_block_id: UUID | None = None,
    due_at: datetime | None,
    occurred_at: datetime,
    ensure_artifact=ensure_task_work_artifact,
    resume_existing_artifact: bool = True,
) -> TaskWorkArtifact:
    if assignment is None and assignment_factory is None:
        raise DomainInvariantError("Opening task ownership requires an assignment.")
    with task_work_artifact_lock(session, task=task):
        _expire_task_work_edit_leases(
            session,
            task_id=task.id,
            task_work_artifact_id=None,
            occurred_at=occurred_at,
        )
        task.assignee_user_id = owner_user_id
        task.status = TaskStatus.TASK_ASSIGNED
        task.due_at = due_at
        task.updated_at = occurred_at
        session.add(task)
        artifact = ensure_artifact(
            session,
            task=task,
            owner_user_id=owner_user_id,
            assignment=None,
            attribution_block_id=attribution_block_id,
            resume_existing_artifact=resume_existing_artifact,
        )
        if assignment is None:
            if assignment_factory is None:
                raise DomainInvariantError("Opening task ownership requires an assignment.")
            assignment = assignment_factory(artifact.id)
        resolved_attribution_block_id = resolve_task_work_attribution_block_id(
            session,
            task=task,
            assignment=assignment,
            artifact=artifact,
            attribution_block_id=attribution_block_id,
        )
        if assignment.assignment_block_id is None:
            assignment.assignment_block_id = resolved_attribution_block_id
        if artifact.attribution_block_id is None:
            artifact.attribution_block_id = assignment.assignment_block_id
        if assignment.assignment_block_id is None:
            raise DomainInvariantError("Task assignment attribution requires a block.")
        if artifact.attribution_block_id is None:
            raise DomainInvariantError("Task work attribution requires a block.")
        assignment.task_id = task.id
        assignment.task_work_artifact_id = artifact.id
        assignment.updated_at = occurred_at
        session.add(assignment)
        session.flush([assignment])
        artifact.current_assignment_id = assignment.id
        if artifact.created_by_assignment_id is None:
            artifact.created_by_assignment_id = assignment.id
        artifact.updated_at = occurred_at
        session.add(artifact)
        task.current_work_artifact_id = artifact.id
        task.current_assignment_decision_id = assignment.id
        task.updated_at = occurred_at
        session.add(task)
        session.flush([task, artifact, assignment])
        return artifact


def close_task_ownership(
    session: Session,
    *,
    task: Task,
    end_reason: AssignmentOwnershipEndReason,
    timer_snapshot: TaskTimerSnapshot | None,
    occurred_at: datetime,
    actor_user_id: UUID | None,
) -> None:
    end_reason = _require_assignment_ownership_end_reason(end_reason)
    with task_work_artifact_lock(session, task=task):
        assignment = _current_assignment_for_ownership_close(session, task=task)
        artifact = close_task_work_artifact_for_ownership_end(
            session,
            task=task,
            end_reason=end_reason,
            timer_snapshot=timer_snapshot,
            occurred_at=occurred_at,
            actor_user_id=actor_user_id,
        )
        if assignment is not None:
            if artifact is None:
                raise DomainInvariantError("Task current work artifact is missing.")
            if assignment.task_work_artifact_id != artifact.id:
                raise DomainInvariantError(
                    "Task current assignment does not point to this artifact."
                )
            if assignment.ownership_ended_at is None:
                _supersede_active_reviewer_assignment_concerns_for_ownership_end(
                    session,
                    task=task,
                    assignment=assignment,
                    artifact=artifact,
                    occurred_at=occurred_at,
                    actor_user_id=actor_user_id,
                )
            end_assignment_ownership(
                session,
                assignment=assignment,
                end_reason=end_reason,
                occurred_at=occurred_at,
            )
        if end_reason in {
            AssignmentOwnershipEndReason.SUBMITTED,
            AssignmentOwnershipEndReason.LOCKED,
        }:
            task.status = TaskStatus.TASK_LOCKED
            task.current_assignment_decision_id = None
        task.updated_at = occurred_at
        session.add(task)
        flush_entities: list[object] = [task]
        if artifact is not None:
            flush_entities.append(artifact)
        if assignment is not None:
            flush_entities.append(assignment)
        session.flush(flush_entities)


def _current_assignment_for_ownership_close(
    session: Session,
    *,
    task: Task,
) -> AssignmentDecision | None:
    if StudyRole(str(task.role)) == StudyRole.A:
        if task.current_assignment_decision_id is not None:
            raise DomainInvariantError("Primary task ownership must not point to an assignment.")
        return None
    if task.current_assignment_decision_id is None:
        raise DomainInvariantError("Task current assignment pointer is missing.")
    assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
    if assignment is None:
        raise DomainInvariantError("Task current assignment is missing.")
    if assignment.ownership_ended_at is not None or assignment.released_at is not None:
        raise DomainInvariantError("Task current assignment has already ended.")
    if assignment.task_id != task.id:
        raise DomainInvariantError("Task current assignment does not point to this task.")
    if assignment.case_id != task.case_id:
        raise DomainInvariantError("Task current assignment does not match task case.")
    if StudyRole(str(assignment.role)) != StudyRole(str(task.role)):
        raise DomainInvariantError("Task current assignment does not match task role.")
    if assignment.assigned_user_id != task.assignee_user_id:
        raise DomainInvariantError("Task current assignment does not match task assignee.")
    if task.current_work_artifact_id is None:
        raise DomainInvariantError("Task current work artifact pointer is missing.")
    if assignment.task_work_artifact_id != task.current_work_artifact_id:
        raise DomainInvariantError("Task current assignment does not point to current artifact.")
    return assignment


def build_assignment_summary(
    session: Session,
    *,
    assignment: AssignmentDecision,
) -> AssignmentSummary:
    from study_app.services.workflow_common import build_assignment_summary as _build

    return _build(session, assignment=assignment)
