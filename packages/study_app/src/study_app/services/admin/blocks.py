"""Admin block services."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from study_app.config import Settings
from study_app.domain_errors import DomainBadRequestError, DomainConflictError
from study_app.models import (
    BlockStatus,
    Case,
    CaseStatus,
    StudyBlock,
    StudyRole,
    SystemEvent,
    SystemEventType,
    Task,
    User,
    utcnow,
)
from study_app.schemas_admin import (
    BlockIntakeAuditEntry,
    BlockIntakeAuditHistoryResponse,
    BlockReadinessCaseRow,
    BlockReadinessResponse,
    BlockReadinessSummary,
)
from study_app.schemas_operations import (
    AnesAIntakeControlResponse,
    AnesAIntakeControlUpdateRequest,
    BlockCreateOrUpdateRequest,
    BlockSummary,
)
from study_app.schemas_shared import normalize_required_reason
from study_app.services.block_planner import build_block_summary
from study_app.services.blocks import (
    INTAKE_ENABLED_OVERLAP_MESSAGE,
    build_anes_a_intake_status,
    is_intake_enabled_overlap_integrity_error,
    log_block_intake_state_event,
    validate_intake_enabled_block_window,
)
from study_app.services.events import log_system_event
from study_app.services.intake_lifecycle_lock import intake_lifecycle_lock
from study_app.services.public_ids import case_identity_fields
from study_app.services.runtime_settings import get_or_create_runtime_settings_for_update
from study_app.services.study_clock import now as study_now
from study_app.services.task_work_artifact_read_policy import (
    load_preserved_task_work_artifacts_for_tasks,
    select_current_or_latest_preserved_work_artifact,
    task_work_artifact_has_terminal_completion,
)
from study_app.sqltypes import sql_attr

BLOCK_WINDOW_UNIQUE_INDEX_NAME = "ux_study_blocks_start_end"
BLOCK_WINDOW_DUPLICATE_MESSAGE = "A different block already uses this start_at/end_at window."


def _is_block_window_unique_integrity_error(exc: IntegrityError) -> bool:
    message = str(exc.orig).lower()
    return BLOCK_WINDOW_UNIQUE_INDEX_NAME in message or (
        "study_blocks" in message and "start_at" in message and "end_at" in message
    )


def _case_blocking_reason(case: Case, *, block: StudyBlock) -> str | None:
    if case.status == CaseStatus.CASE_VOID:
        return "Case is voided."
    return "Awaiting Anes-A completion before the Phase 1 block cutoff."


def _current_intake_context_block_for_update(
    session: Session,
    *,
    now: datetime,
) -> StudyBlock | None:
    blocks = list(
        session.exec(
            select(StudyBlock)
            .where(
                sql_attr(StudyBlock.start_at) <= now,
                sql_attr(StudyBlock.end_at) > now,
            )
            .order_by(
                sql_attr(StudyBlock.start_at).desc(),
                sql_attr(StudyBlock.id).desc(),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    enabled_blocks = [block for block in blocks if block.intake_enabled]
    if len(enabled_blocks) > 1:
        raise DomainConflictError(INTAKE_ENABLED_OVERLAP_MESSAGE)
    return blocks[0] if blocks else None


def build_block_readiness(
    session: Session,
    *,
    block: StudyBlock,
) -> BlockReadinessResponse:
    cases = list(
        session.exec(
            select(Case)
            .where(Case.block_id == block.id)
            .order_by(sql_attr(Case.procedure_date), sql_attr(Case.public_id_root))
        ).all()
    )
    rows: list[BlockReadinessCaseRow] = []
    summary = BlockReadinessSummary(
        total_cases=len(cases),
    )
    a_tasks = (
        {
            task.case_id: task
            for task in session.exec(
                select(Task).where(
                    sql_attr(Task.case_id).in_([case.id for case in cases]),
                    Task.role == StudyRole.A,
                )
            ).all()
        }
        if cases
        else {}
    )
    a_artifacts_by_task_id = load_preserved_task_work_artifacts_for_tasks(
        session,
        tasks=list(a_tasks.values()),
    )
    for case in cases:
        a_task = a_tasks.get(case.id)
        identity = case_identity_fields(session, case=case)
        preview_ready = task_work_artifact_has_terminal_completion(
            select_current_or_latest_preserved_work_artifact(a_task, a_artifacts_by_task_id)
        )
        anes_a_workflow_ready = preview_ready
        anes_a_evaluation_ready = bool(case.subset_selected is True and preview_ready)
        blocking_reason = None if preview_ready else _case_blocking_reason(case, block=block)
        if anes_a_workflow_ready:
            summary.anes_a_workflow_complete_count += 1
        if case.subset_selected is not None:
            summary.subset_decided_count += 1
        if anes_a_evaluation_ready:
            summary.anes_a_evaluation_complete_count += 1
        if preview_ready:
            summary.preview_ready_count += 1
        else:
            summary.preview_blocked_count += 1
        rows.append(
            BlockReadinessCaseRow(
                case_id=identity["case_id"],
                case_uuid=case.id,
                case_display_name=identity["case_display_name"],
                procedure_date=case.procedure_date,
                surgical_specialty=case.surgical_specialty,
                procedure_name=case.procedure_name,
                case_status=case.status,
                subset_selected=case.subset_selected,
                anes_a_workflow_ready=anes_a_workflow_ready,
                anes_a_evaluation_ready=anes_a_evaluation_ready,
                preview_ready=preview_ready,
                blocking_reason=blocking_reason,
            )
        )
    block_summary = build_block_summary(session, block=block)
    summary.preview_generated_at = block_summary.preview_generated_at
    summary.preview_is_stale = block_summary.preview_is_stale
    return BlockReadinessResponse(
        block=block_summary,
        summary=summary,
        case_rows=rows,
    )


def upsert_block(
    session: Session,
    *,
    payload: BlockCreateOrUpdateRequest,
) -> BlockSummary:
    with intake_lifecycle_lock(session):
        return _upsert_block_locked(session, payload=payload)


def _upsert_block_locked(
    session: Session,
    *,
    payload: BlockCreateOrUpdateRequest,
) -> BlockSummary:
    if payload.end_at <= payload.start_at:
        raise DomainBadRequestError("Block end_at must be after start_at.")
    now = study_now(session)
    block = session.exec(select(StudyBlock).where(StudyBlock.block_id == payload.block_id)).first()
    duplicate_window_statement = select(StudyBlock).where(
        StudyBlock.start_at == payload.start_at,
        StudyBlock.end_at == payload.end_at,
    )
    if block is not None:
        duplicate_window_statement = duplicate_window_statement.where(StudyBlock.id != block.id)
    duplicate_window = session.exec(duplicate_window_statement).first()
    if duplicate_window is not None:
        raise DomainBadRequestError(BLOCK_WINDOW_DUPLICATE_MESSAGE)
    created_block = block is None
    if created_block:
        effective_intake_enabled = False
    else:
        assert block is not None
        effective_intake_enabled = block.intake_enabled
    if effective_intake_enabled:
        validate_intake_enabled_block_window(
            session,
            start_at=payload.start_at,
            end_at=payload.end_at,
            exclude_block_id=block.id if block is not None else None,
        )
    if block is None:
        block = StudyBlock(
            created_at=now,
            updated_at=now,
            block_id=payload.block_id,
            display_label=payload.display_label,
            start_at=payload.start_at,
            end_at=payload.end_at,
            intake_enabled=effective_intake_enabled,
            close_grace_minutes=payload.close_grace_minutes,
        )
    try:
        with session.begin_nested():
            if not created_block:
                block.updated_at = now
            block.display_label = payload.display_label
            block.start_at = payload.start_at
            block.end_at = payload.end_at
            block.intake_enabled = effective_intake_enabled
            block.close_grace_minutes = payload.close_grace_minutes
            session.add(block)
            session.flush()
    except IntegrityError as exc:
        if is_intake_enabled_overlap_integrity_error(exc):
            raise DomainConflictError(INTAKE_ENABLED_OVERLAP_MESSAGE) from exc
        if _is_block_window_unique_integrity_error(exc):
            raise DomainBadRequestError(BLOCK_WINDOW_DUPLICATE_MESSAGE) from exc
        raise
    if created_block:
        log_block_intake_state_event(
            session,
            block=block,
            intake_enabled=block.intake_enabled,
            actor_user_id=None,
            source="block_created",
            reason=None,
            occurred_at=now,
        )
    session.refresh(block)
    return build_block_summary(session, block=block)


def set_anes_a_intake_control(
    session: Session,
    *,
    payload: AnesAIntakeControlUpdateRequest,
    actor: User,
    settings: Settings,
) -> AnesAIntakeControlResponse:
    with intake_lifecycle_lock(session):
        return _set_anes_a_intake_control_locked(
            session,
            payload=payload,
            actor=actor,
            settings=settings,
        )


def _set_anes_a_intake_control_locked(
    session: Session,
    *,
    payload: AnesAIntakeControlUpdateRequest,
    actor: User,
    settings: Settings,
) -> AnesAIntakeControlResponse:
    from study_app.services.study_goals import anes_a_accrual_snapshot

    runtime = get_or_create_runtime_settings_for_update(session)
    normalized_reason = str(normalize_required_reason(payload.reason))
    now = study_now(session, settings=settings)
    current_block = _current_intake_context_block_for_update(session, now=now)
    mutable_current_block = (
        current_block
        if current_block is not None and current_block.phase == BlockStatus.PHASE_1_ACTIVE
        else None
    )

    if payload.intake_enabled:
        progress = anes_a_accrual_snapshot(session, settings=settings)
        if progress.completed_count >= progress.goal_count:
            raise DomainConflictError(
                "Anes-A intake cannot be resumed while the completed case count "
                f"({progress.completed_count}) is at or above the current goal "
                f"({progress.goal_count}). Increase the goal first."
            )
        if (
            runtime.anes_a_goal_pause_goal_cases is not None
            and progress.goal_count <= runtime.anes_a_goal_pause_goal_cases
        ):
            raise DomainConflictError(
                "Anes-A intake cannot be resumed until the goal is increased above the "
                f"paused goal of {runtime.anes_a_goal_pause_goal_cases} cases."
            )

    runtime_intake_changed = (
        runtime.future_auto_created_blocks_intake_enabled != payload.intake_enabled
    )
    runtime_goal_pause_changed = bool(
        payload.intake_enabled and runtime.anes_a_goal_pause_goal_cases is not None
    )
    runtime_changed = runtime_intake_changed or runtime_goal_pause_changed
    block_changed = (
        mutable_current_block is not None
        and mutable_current_block.intake_enabled != payload.intake_enabled
    )

    if payload.intake_enabled and block_changed:
        assert mutable_current_block is not None
        validate_intake_enabled_block_window(
            session,
            start_at=mutable_current_block.start_at,
            end_at=mutable_current_block.end_at,
            exclude_block_id=mutable_current_block.id,
        )

    try:
        with session.begin_nested():
            if runtime_changed:
                runtime.future_auto_created_blocks_intake_enabled = payload.intake_enabled
                if payload.intake_enabled:
                    runtime.anes_a_goal_pause_goal_cases = None
                runtime.updated_at = utcnow()
                runtime.updated_by_user_id = actor.id
                session.add(runtime)
                log_system_event(
                    session,
                    event_type=SystemEventType.RUNTIME_SETTINGS_UPDATED,
                    actor_user_id=actor.id,
                    payload={
                        "reason": normalized_reason,
                        "source": "study_wide_admin_action",
                        "updated_fields": [
                            field_name
                            for field_name, changed in (
                                (
                                    "future_auto_created_blocks_intake_enabled",
                                    runtime_intake_changed,
                                ),
                                ("anes_a_goal_pause_goal_cases", runtime_goal_pause_changed),
                            )
                            if changed
                        ],
                        "future_auto_created_blocks_intake_enabled": payload.intake_enabled,
                        "anes_a_goal_pause_goal_cases": runtime.anes_a_goal_pause_goal_cases,
                    },
                    occurred_at=runtime.updated_at,
                )
            if block_changed:
                assert mutable_current_block is not None
                mutable_current_block.intake_enabled = payload.intake_enabled
                mutable_current_block.updated_at = now
                session.add(mutable_current_block)
                log_block_intake_state_event(
                    session,
                    block=mutable_current_block,
                    intake_enabled=payload.intake_enabled,
                    actor_user_id=actor.id,
                    source="study_wide_admin_action",
                    reason=normalized_reason,
                    occurred_at=now,
                )
            session.flush()
    except IntegrityError as exc:
        if is_intake_enabled_overlap_integrity_error(exc):
            raise DomainConflictError(INTAKE_ENABLED_OVERLAP_MESSAGE) from exc
        raise

    if current_block is not None:
        session.refresh(current_block)
    session.refresh(runtime)
    return AnesAIntakeControlResponse(
        intake_enabled=payload.intake_enabled,
        current_block=(
            build_block_summary(session, block=current_block) if current_block is not None else None
        ),
        anes_a_intake=build_anes_a_intake_status(session, now=now, settings=settings),
        future_auto_created_blocks_intake_enabled=(
            runtime.future_auto_created_blocks_intake_enabled
        ),
        runtime_updated_at=runtime.updated_at,
    )


def build_block_intake_history(
    session: Session,
    *,
    block: StudyBlock,
    limit: int = 20,
) -> BlockIntakeAuditHistoryResponse:
    events = list(
        session.exec(
            select(SystemEvent)
            .where(sql_attr(SystemEvent.block_id) == block.id)
            .where(
                sql_attr(SystemEvent.event_type).in_(
                    (
                        SystemEventType.BLOCK_INTAKE_OPENED,
                        SystemEventType.BLOCK_INTAKE_CLOSED,
                    )
                )
            )
            .order_by(sql_attr(SystemEvent.occurred_at).desc())
            .limit(limit)
        ).all()
    )
    actor_ids = {event.actor_user_id for event in events if event.actor_user_id is not None}
    users = {
        user.id: user
        for user in (
            session.exec(select(User).where(sql_attr(User.id).in_(actor_ids))).all()
            if actor_ids
            else []
        )
    }
    actor_display_names = {user_id: user.display_name for user_id, user in users.items()}
    return BlockIntakeAuditHistoryResponse(
        block=build_block_summary(session, block=block),
        items=[
            BlockIntakeAuditEntry(
                id=event.id,
                occurred_at=event.occurred_at,
                event_type=str(event.event_type),
                intake_enabled=bool((event.payload_json or {}).get("intake_enabled")),
                source=(event.payload_json or {}).get("source"),
                reason=(event.payload_json or {}).get("reason"),
                actor_user_id=event.actor_user_id,
                actor_display_name=actor_display_names.get(event.actor_user_id),
            )
            for event in events
        ],
    )
