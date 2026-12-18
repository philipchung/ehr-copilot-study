"""Executor for canonical planner publish decisions."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from inspect import signature
from typing import Any, cast
from uuid import UUID

from sqlmodel import Session, select
from study_app.db import advisory_lock
from study_app.domain_errors import DomainConflictError, DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    AssignmentQueueReason,
    BlockPlanningAcceptedVersion,
    BlockPlanningDraft,
    BlockStatus,
    NotificationSeverity,
    StudyBlock,
    StudyRole,
    SystemEventType,
    Task,
    TaskAssignmentExposureOverride,
    TaskAssignmentExposureOverrideMode,
    TaskAssignmentExposureOverrideSource,
    TaskAssignmentExposureOverrideStatus,
)
from study_app.schemas_admin import (
    AssignmentPreviewPublishResponse,
    TaskWorkspacePublishIssueRowRef,
)
from study_app.services.assignment_queue import (
    resolve_assignment_queue_items,
    upsert_assignment_queue_item,
)
from study_app.services.assignments import _role_lock_key
from study_app.services.block_planner_context import BlockPlannerContext
from study_app.services.block_planner_shared import PLANNER_EVALUATOR_ROLES
from study_app.services.events import log_system_event
from study_app.services.notifications import build_admin_cases_action_path, create_notification
from study_app.services.planner_publish_plan import (
    PlannerPublishPlan,
    PlannerPublishRowDecision,
)
from study_app.services.public_ids import case_public_id, task_identity_fields
from study_app.services.study_clock import now as study_now
from study_app.services.task_assignment_exposure_overrides import (
    active_prior_review_exposure_override,
)
from study_app.services.transitions.planner_publish_ownership import (
    latest_released_assignment,
    publish_planner_assignment_ownership,
    release_planner_assignment_to_queue,
)
from study_app.services.workflow_common import sync_case_state


@dataclass(frozen=True)
class PlannerPublishExecutionResult:
    response: AssignmentPreviewPublishResponse
    affected_block_ids: tuple[UUID, ...]


@dataclass
class _PlannerPublishOutcome:
    published_assignment: bool = False
    released_active_assignment: bool = False
    carried_case_into_publish_block: bool = False
    mutated_live_task_for_queue: bool = False

    def mark_published_assignment(self) -> None:
        self.published_assignment = True

    def mark_active_assignment_release(self) -> None:
        self.released_active_assignment = True

    def mark_case_carry_forward(self) -> None:
        self.carried_case_into_publish_block = True

    def mark_live_task_queue_mutation(self) -> None:
        self.mutated_live_task_for_queue = True

    def mark_queue_live_mutations(self, row: PlannerPublishRowDecision) -> None:
        if row.queue.release_active_assignment_for_queue and (
            row.task_state.active_assignment is not None
        ):
            self.mark_active_assignment_release()
        if row.queue.update_task_for_queue or row.task_state.task is None:
            self.mark_live_task_queue_mutation()

    @property
    def should_mark_live_version(self) -> bool:
        return (
            self.published_assignment
            or self.released_active_assignment
            or self.carried_case_into_publish_block
            or self.mutated_live_task_for_queue
        )


def _row_ref_key(row: TaskWorkspacePublishIssueRowRef) -> tuple[UUID, str]:
    return row.case_uuid, row.task_key


def _dedupe_issue_rows(
    rows: list[TaskWorkspacePublishIssueRowRef],
) -> list[TaskWorkspacePublishIssueRowRef]:
    deduped: list[TaskWorkspacePublishIssueRowRef] = []
    seen: set[tuple[UUID, str]] = set()
    for row in rows:
        key = _row_ref_key(row)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    return deduped


def _call_with_supported_kwargs(func, *args, **kwargs):
    try:
        accepted_parameters = signature(func).parameters
    except (TypeError, ValueError):
        return func(*args, **kwargs)
    if any(parameter.kind == parameter.VAR_KEYWORD for parameter in accepted_parameters.values()):
        return func(*args, **kwargs)
    return func(
        *args,
        **{key: value for key, value in kwargs.items() if key in accepted_parameters},
    )


def _mark_prior_review_exposure_override_applied(
    session: Session,
    *,
    row: PlannerPublishRowDecision,
    assignment: AssignmentDecision | None,
    actor_user_id: UUID | None,
    occurred_at,
) -> None:
    if not row.constraints.prior_review_exposure_override_applies:
        return
    if row.assignment.planned_assignee_user_id is None:
        return
    try:
        service = import_module("study_app.services.task_assignment_exposure_overrides")
    except (ImportError, ModuleNotFoundError):
        service = None
    marker = (
        getattr(service, "mark_prior_review_exposure_override_applied", None)
        if service is not None
        else None
    )
    if marker is not None:
        _call_with_supported_kwargs(
            marker,
            session,
            case=row.subject.case,
            task_key=row.subject.task_key,
            user_id=row.assignment.planned_assignee_user_id,
            assignment=assignment,
            assignment_decision=assignment,
            assignment_decision_id=assignment.id if assignment is not None else None,
            actor_user_id=actor_user_id,
            applied_at=occurred_at,
            occurred_at=occurred_at,
        )
        return
    bulk_marker = (
        getattr(service, "mark_prior_review_exposure_overrides_applied", None)
        if service is not None
        else None
    )
    if bulk_marker is not None:
        _call_with_supported_kwargs(
            bulk_marker,
            session,
            case=row.subject.case,
            task_key=row.subject.task_key,
            user_ids={row.assignment.planned_assignee_user_id},
            assignment=assignment,
            assignment_decision=assignment,
            assignment_decision_id=assignment.id if assignment is not None else None,
            actor_user_id=actor_user_id,
            applied_at=occurred_at,
            occurred_at=occurred_at,
        )
        return
    apply_marker = (
        getattr(service, "apply_task_assignment_exposure_override", None)
        if service is not None
        else None
    )
    if apply_marker is not None and hasattr(session, "exec"):
        override_ids = session.exec(
            select(TaskAssignmentExposureOverride.id).where(
                TaskAssignmentExposureOverride.case_id == row.subject.case.id,
                TaskAssignmentExposureOverride.task_key == row.subject.task_key,
                TaskAssignmentExposureOverride.evaluator_user_id
                == row.assignment.planned_assignee_user_id,
                TaskAssignmentExposureOverride.exposure_source
                == TaskAssignmentExposureOverrideSource.PRIOR_REVIEW_WORK,
                TaskAssignmentExposureOverride.status
                == TaskAssignmentExposureOverrideStatus.ACTIVE,
            )
        ).all()
        for override_id in override_ids:
            _call_with_supported_kwargs(
                apply_marker,
                session,
                override_id=override_id,
                actor_user_id=actor_user_id,
                target_assignment_decision_id=(assignment.id if assignment is not None else None),
            )
        return
    if not hasattr(session, "exec"):
        return
    overrides = session.exec(
        select(TaskAssignmentExposureOverride).where(
            TaskAssignmentExposureOverride.case_id == row.subject.case.id,
            TaskAssignmentExposureOverride.task_key == row.subject.task_key,
            TaskAssignmentExposureOverride.evaluator_user_id
            == row.assignment.planned_assignee_user_id,
            TaskAssignmentExposureOverride.exposure_source
            == TaskAssignmentExposureOverrideSource.PRIOR_REVIEW_WORK,
            TaskAssignmentExposureOverride.status == TaskAssignmentExposureOverrideStatus.ACTIVE,
        )
    ).all()
    for override in overrides:
        override.status = TaskAssignmentExposureOverrideStatus.APPLIED
        override.applied_by_user_id = actor_user_id
        override.applied_at = occurred_at
        override.updated_at = occurred_at
        if assignment is not None:
            override.target_assignment_decision_id = assignment.id
        session.add(override)
    if overrides:
        session.flush()


def _queue_assignment_row(
    session: Session,
    *,
    block: StudyBlock,
    accepted_version: BlockPlanningAcceptedVersion,
    case,
    role: StudyRole,
    task_key: str,
    task: Task | None,
    active_assignment: AssignmentDecision | None,
    reason: AssignmentQueueReason,
    now,
    metadata: dict[str, Any],
    release_active_assignment: bool = False,
    update_task_for_queue: bool = True,
) -> TaskWorkspacePublishIssueRowRef:
    task = release_planner_assignment_to_queue(
        session,
        task=task,
        case=case,
        role=role,
        active_assignment=active_assignment,
        reason=str(reason),
        occurred_at=now,
        release_active_assignment=release_active_assignment,
        update_task_for_queue=update_task_for_queue,
    )
    task_public_id = task_identity_fields(session, case=case, task=task)["task_id"]
    upsert_assignment_queue_item(
        session,
        case_id=case.id,
        block_id=block.id,
        role=role,
        task_id=task.id,
        reason=reason,
        source_assignment_decision_id=(
            active_assignment.id if active_assignment is not None else None
        ),
        source_snapshot_id=accepted_version.id,
        metadata={
            "accepted_version_id": str(accepted_version.id),
            "accepted_version_number": accepted_version.version_number,
            **metadata,
        },
    )
    return TaskWorkspacePublishIssueRowRef(
        case_id=case_public_id(case),
        case_uuid=case.id,
        role=role,
        task_key=task_key,
        task_id=task_public_id,
        task_uuid=task.id,
        current_assignment_decision_id=(
            active_assignment.id if active_assignment is not None else None
        ),
    )


def _queue_confirmation_required(
    session: Session,
    *,
    block: StudyBlock,
    accepted_version: BlockPlanningAcceptedVersion,
    row: PlannerPublishRowDecision,
) -> TaskWorkspacePublishIssueRowRef:
    if row.task_state.task is None or row.task_state.task_id is None:
        raise DomainInvariantError("Force-release queue rows require an existing task.")
    upsert_assignment_queue_item(
        session,
        case_id=row.subject.case.id,
        block_id=block.id,
        role=row.subject.role,
        task_id=row.task_state.task.id,
        reason=AssignmentQueueReason.STARTED_TASK_OVERRIDE_REQUIRED,
        source_assignment_decision_id=(
            row.task_state.active_assignment.id
            if row.task_state.active_assignment is not None
            else None
        ),
        source_snapshot_id=accepted_version.id,
        metadata={
            "accepted_version_id": str(accepted_version.id),
            "accepted_version_number": accepted_version.version_number,
        },
    )
    return TaskWorkspacePublishIssueRowRef(
        case_id=case_public_id(row.subject.case),
        case_uuid=row.subject.case.id,
        role=row.subject.role,
        task_key=row.subject.task_key,
        task_id=row.task_state.task_id,
        task_uuid=row.task_state.task.id,
        current_assignment_decision_id=(
            row.task_state.active_assignment.id
            if row.task_state.active_assignment is not None
            else None
        ),
        force_release_confirmation_key=row.assignment.force_release_confirmation_key,
    )


def _publish_assignment_row(
    session: Session,
    *,
    publish_block_id: UUID,
    accepted_version: BlockPlanningAcceptedVersion,
    actor_user_id: UUID | None,
    now,
    row: PlannerPublishRowDecision,
    role_value: str,
    context: BlockPlannerContext,
) -> AssignmentDecision:
    if row.assignment.planned_assignee_user_id is None:
        raise DomainInvariantError("Publish assignment actions require a planned reviewer.")
    previous_assignment = row.task_state.active_assignment or latest_released_assignment(
        context.assignments_by_case_role,
        case_id=row.subject.case.id,
        role_value=role_value,
    )
    exposure_override = (
        active_prior_review_exposure_override(
            session,
            case=row.subject.case,
            task_key=row.subject.task_key,
            evaluator_user_id=row.assignment.planned_assignee_user_id,
        )
        if row.constraints.prior_review_exposure_override_applies
        else None
    )
    resume_existing_artifact = (
        exposure_override is None
        or exposure_override.mode == TaskAssignmentExposureOverrideMode.REINSTATE_PRIOR_ASSIGNMENT
    )
    ownership_result = publish_planner_assignment_ownership(
        session,
        case=row.subject.case,
        role=row.subject.role,
        publish_block_id=publish_block_id,
        planned_user_id=row.assignment.planned_assignee_user_id,
        task=row.task_state.task,
        current_user_id=row.assignment.current_assignee_user_id,
        active_assignment=row.task_state.active_assignment,
        previous_assignment=previous_assignment,
        accepted_version_id=accepted_version.id,
        accepted_version_number=accepted_version.version_number,
        actor_user_id=actor_user_id,
        occurred_at=now,
        resume_existing_artifact=resume_existing_artifact,
    )
    resolve_assignment_queue_items(
        session,
        case_id=row.subject.case.id,
        role=row.subject.role,
        resolved_by_snapshot_id=accepted_version.id,
        metadata={"resolution": "published_assignment"},
    )
    return ownership_result.assignment


def execute_planner_publish_plan(
    session: Session,
    *,
    block: StudyBlock,
    draft: BlockPlanningDraft,
    accepted_version: BlockPlanningAcceptedVersion,
    actor_user_id: UUID | None,
    confirmed_force_release_keys: list[str],
    context: BlockPlannerContext,
    plan: PlannerPublishPlan,
) -> PlannerPublishExecutionResult:
    confirmed_force_release_keys_set = set(confirmed_force_release_keys)
    force_released_task_ids: set[str] = set()
    force_released_confirmation_keys: set[str] = set()
    published: list[AssignmentDecision] = []
    queued_rows: list[TaskWorkspacePublishIssueRowRef] = []
    now = study_now(session)
    outcome = _PlannerPublishOutcome()
    publish_block_id = block.id
    case_role_changes: dict[UUID, dict[str, dict[str, Any]]] = {
        case.id: {} for case in context.cases
    }
    original_case_block_ids: dict[UUID, UUID | None] = {
        case.id: case.block_id for case in context.cases
    }
    event_case_ids: set[UUID] = set()
    refresh_block_ids: set[UUID] = {publish_block_id}

    def accept_case_into_publish_block(case) -> bool:
        original_block_id = original_case_block_ids.get(case.id)
        if original_block_id == publish_block_id:
            return False
        if original_block_id is not None:
            refresh_block_ids.add(original_block_id)
        refresh_block_ids.add(publish_block_id)
        case.block_id = publish_block_id
        case.updated_at = now
        session.add(case)
        outcome.mark_case_carry_forward()
        return True

    for role in PLANNER_EVALUATOR_ROLES:
        role_value = role.value
        with advisory_lock(session, _role_lock_key(block.id, role)):
            role_rows = [row for row in plan.rows if row.subject.role == role]
            if not role_rows:
                continue
            for row in role_rows:
                case_role_changes[row.subject.case.id][role_value] = {
                    "status": row.assignment.change_type,
                    "from_user_id": (
                        str(row.assignment.current_assignee_user_id)
                        if row.assignment.current_assignee_user_id
                        else None
                    ),
                    "to_user_id": (
                        str(row.assignment.planned_assignee_user_id)
                        if row.assignment.planned_assignee_user_id
                        else None
                    ),
                }
                action = row.action
                if action.kind == "block_publish":
                    raise DomainConflictError(
                        "Selected assignment plan has blocking publish issues."
                    )
                if action.kind == "noop_unchanged":
                    continue
                if action.kind == "resolve_unchanged":
                    resolve_assignment_queue_items(
                        session,
                        case_id=row.subject.case.id,
                        role=row.subject.role,
                        resolved_by_snapshot_id=accepted_version.id,
                        metadata={"resolution": "unchanged_live_assignment"},
                    )
                    _mark_prior_review_exposure_override_applied(
                        session,
                        row=row,
                        assignment=row.task_state.active_assignment,
                        actor_user_id=actor_user_id,
                        occurred_at=now,
                    )
                    if accept_case_into_publish_block(row.subject.case):
                        event_case_ids.add(row.subject.case.id)
                    continue
                if action.kind == "confirmable_publish_assignment":
                    confirmation_key = row.assignment.force_release_confirmation_key
                    if confirmation_key is None:
                        raise DomainInvariantError(
                            "Confirmable planner publish rows require a confirmation key."
                        )
                    if confirmation_key not in confirmed_force_release_keys_set:
                        queued_rows.append(
                            _queue_confirmation_required(
                                session,
                                block=block,
                                accepted_version=accepted_version,
                                row=row,
                            )
                        )
                        if accept_case_into_publish_block(row.subject.case):
                            event_case_ids.add(row.subject.case.id)
                        continue
                    if row.task_state.task_id is not None:
                        force_released_task_ids.add(row.task_state.task_id)
                    if confirmation_key is not None:
                        force_released_confirmation_keys.add(confirmation_key)
                    assignment = _publish_assignment_row(
                        session,
                        publish_block_id=publish_block_id,
                        accepted_version=accepted_version,
                        actor_user_id=actor_user_id,
                        now=now,
                        row=row,
                        role_value=role_value,
                        context=context,
                    )
                    published.append(assignment)
                    _mark_prior_review_exposure_override_applied(
                        session,
                        row=row,
                        assignment=assignment,
                        actor_user_id=actor_user_id,
                        occurred_at=now,
                    )
                    outcome.mark_published_assignment()
                    accept_case_into_publish_block(row.subject.case)
                    event_case_ids.add(row.subject.case.id)
                    continue
                if action.kind == "release_to_queue":
                    queued_rows.append(
                        _queue_assignment_row(
                            session,
                            block=block,
                            accepted_version=accepted_version,
                            case=row.subject.case,
                            role=row.subject.role,
                            task_key=row.subject.task_key,
                            task=row.task_state.task,
                            active_assignment=row.task_state.active_assignment,
                            reason=(
                                row.queue.queue_reason
                                or AssignmentQueueReason.AUTO_PUBLISH_UNASSIGNED
                            ),
                            now=now,
                            metadata=row.queue.queue_metadata,
                            release_active_assignment=(
                                row.queue.release_active_assignment_for_queue
                            ),
                            update_task_for_queue=row.queue.update_task_for_queue,
                        )
                    )
                    outcome.mark_queue_live_mutations(row)
                    if accept_case_into_publish_block(row.subject.case):
                        event_case_ids.add(row.subject.case.id)
                    continue
                if action.kind == "queue_assignment":
                    if row.queue.queue_reason is None:
                        raise DomainInvariantError(
                            "Planner publish queue rows require a queue reason."
                        )
                    if action.requires_confirmation:
                        confirmation_key = row.assignment.force_release_confirmation_key
                        if confirmation_key is None:
                            raise DomainInvariantError(
                                "Confirmable planner queue rows require a confirmation key."
                            )
                        if confirmation_key not in confirmed_force_release_keys_set:
                            queued_rows.append(
                                _queue_confirmation_required(
                                    session,
                                    block=block,
                                    accepted_version=accepted_version,
                                    row=row,
                                )
                            )
                            if accept_case_into_publish_block(row.subject.case):
                                event_case_ids.add(row.subject.case.id)
                            continue
                        if row.task_state.task_id is not None:
                            force_released_task_ids.add(row.task_state.task_id)
                        force_released_confirmation_keys.add(confirmation_key)
                    queued_rows.append(
                        _queue_assignment_row(
                            session,
                            block=block,
                            accepted_version=accepted_version,
                            case=row.subject.case,
                            role=row.subject.role,
                            task_key=row.subject.task_key,
                            task=row.task_state.task,
                            active_assignment=row.task_state.active_assignment,
                            reason=row.queue.queue_reason,
                            now=now,
                            metadata=row.queue.queue_metadata,
                            release_active_assignment=(
                                row.queue.release_active_assignment_for_queue
                            ),
                            update_task_for_queue=row.queue.update_task_for_queue,
                        )
                    )
                    outcome.mark_queue_live_mutations(row)
                    if accept_case_into_publish_block(row.subject.case):
                        event_case_ids.add(row.subject.case.id)
                    continue
                if action.kind == "publish_assignment":
                    assignment = _publish_assignment_row(
                        session,
                        publish_block_id=publish_block_id,
                        accepted_version=accepted_version,
                        actor_user_id=actor_user_id,
                        now=now,
                        row=row,
                        role_value=role_value,
                        context=context,
                    )
                    published.append(assignment)
                    _mark_prior_review_exposure_override_applied(
                        session,
                        row=row,
                        assignment=assignment,
                        actor_user_id=actor_user_id,
                        occurred_at=now,
                    )
                    outcome.mark_published_assignment()
                    accept_case_into_publish_block(row.subject.case)
                    event_case_ids.add(row.subject.case.id)
                    continue
                raise DomainInvariantError(f"Unsupported planner publish action {action.kind!r}.")

    for case in context.cases:
        sync_case_state(session, case=case)

    plan_live_version_id = getattr(plan.live_version, "id", None)
    should_mark_live_version = (
        outcome.should_mark_live_version
        or accepted_version.published_at is None
        or plan_live_version_id != accepted_version.id
    )
    live_version_id = None
    if should_mark_live_version:
        accepted_version.published_at = now
        accepted_version.published_by_user_id = actor_user_id
        accepted_version.updated_at = now
        session.add(accepted_version)
        live_version_id = accepted_version.id

        draft.base_accepted_version_id = accepted_version.id
        draft.generated_at = now
        draft.generated_by_user_id = actor_user_id
        draft.updated_at = now
        session.add(draft)
    if block.phase == BlockStatus.PHASE_2_QUEUE and published:
        block.phase = BlockStatus.PHASE_2_ACTIVE
    if getattr(block, "intake_enabled", False):
        block.intake_enabled = False
    block.updated_at = now
    session.add(block)

    for case in context.cases:
        if case.id not in event_case_ids:
            continue
        role_changes = case_role_changes.get(case.id, {})
        source_block_id = original_case_block_ids.get(case.id)
        is_carry_forward = source_block_id is not None and source_block_id != block.id
        log_system_event(
            session,
            event_type=SystemEventType.ASSIGNMENTS_PUBLISHED,
            actor_user_id=actor_user_id,
            case_id=case.id,
            block_id=block.id,
            payload={
                "block_id": block.block_id,
                "accepted_version_id": str(accepted_version.id),
                "accepted_version_number": accepted_version.version_number,
                "role_changes": role_changes,
                "is_carry_forward": is_carry_forward,
                "source_block_id": str(source_block_id) if source_block_id is not None else None,
            },
            occurred_at=now,
        )

    queued_count = len(_dedupe_issue_rows(queued_rows))
    log_system_event(
        session,
        event_type=SystemEventType.ASSIGNMENTS_PUBLISHED,
        actor_user_id=actor_user_id,
        block_id=block.id,
        payload={
            "block_id": block.block_id,
            "assignment_count": len(published),
            "queued_count": queued_count,
            "accepted_version_id": str(accepted_version.id),
            "accepted_version_number": accepted_version.version_number,
            "planner_draft_id": str(draft.id),
        },
        occurred_at=now,
    )
    if queued_count:
        create_notification(
            session,
            severity=NotificationSeverity.WARNING,
            category="assignment_queue",
            fingerprint=f"assignment-queue-{block.id}-{accepted_version.id}",
            title=f"{queued_count} assignment(s) added to the admin queue",
            message=(
                f"Block {block.display_label} published {len(published)} assignment(s); "
                f"{queued_count} row(s) remain unassigned."
            ),
            action_path=build_admin_cases_action_path(
                session,
                block_id=block.id,
                mode="live",
                view="task",
                admin_queue="yes",
            ),
            entity_type="block",
            entity_id=str(block.id),
            created_by_user_id=actor_user_id,
        )
    return PlannerPublishExecutionResult(
        response=AssignmentPreviewPublishResponse(
            accepted_version_id=accepted_version.id,
            live_version_id=live_version_id,
            published_count=len(published),
            queued_count=queued_count,
            force_released_task_ids=sorted(force_released_task_ids),
            force_released_confirmation_keys=sorted(force_released_confirmation_keys),
        ),
        affected_block_ids=tuple(
            cast(UUID, block_id) for block_id in sorted(refresh_block_ids, key=str)
        ),
    )
