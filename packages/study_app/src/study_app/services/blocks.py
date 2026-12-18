"""Block preview and lifecycle helpers."""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from study_app.config import Settings
from study_app.constants import DEFAULT_BLOCK_CLOSE_GRACE_MINUTES
from study_app.db import advisory_lock
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    AssignmentDecision,
    BlockPreviewSnapshot,
    BlockStatus,
    Case,
    CaseEventType,
    CaseParticipant,
    CaseStatus,
    NotificationSeverity,
    StudyBlock,
    StudyRole,
    SystemEventType,
    Task,
    User,
)
from study_app.schemas_admin import (
    BlockPreviewCandidateUser,
    BlockPreviewCaseRow,
    BlockPreviewPredictedAssignmentRow,
    BlockPreviewResponse,
    BlockPreviewUnassignableCaseRow,
)
from study_app.schemas_workflow import AnesAIntakeBlockSummary, AnesAIntakeStatus
from study_app.services.assignment_exposure import case_assignment_exposure_excluded_user_ids
from study_app.services.assignments import _eligible_users
from study_app.services.block_planner_shared import case_role_slots
from study_app.services.block_timing import (
    next_study_block_window,
    study_block_window,
    study_timezone,
)
from study_app.services.events import log_case_event, log_system_event
from study_app.services.intake_lifecycle_lock import intake_lifecycle_lock
from study_app.services.notifications import (
    build_admin_cases_action_path,
    create_notification,
)
from study_app.services.public_ids import case_display_name, case_public_id
from study_app.services.runtime_settings import (
    effective_runtime_settings,
    get_or_create_runtime_settings_for_update,
    load_runtime_settings,
)
from study_app.services.study_clock import now as study_now
from study_app.services.study_clock import settings_for_session
from study_app.services.task_state_helpers import task_is_locked_or_submitted
from study_app.services.workflow_common import sync_case_state
from study_app.sqltypes import sql_attr

INTAKE_ENABLED_OVERLAP_CONSTRAINT_NAME = "ex_study_blocks_intake_enabled_no_overlap"
INTAKE_ENABLED_OVERLAP_MESSAGE = (
    "Intake-enabled blocks may not overlap other intake-enabled blocks."
)


def _role_value(role: StudyRole | str) -> str:
    return role.value if isinstance(role, StudyRole) else str(role)


def _block_preview_lock_key(block_id: UUID) -> int:
    return block_id.int % (2**63 - 1)


def is_intake_enabled_overlap_integrity_error(exc: IntegrityError) -> bool:
    message = str(exc.orig).lower()
    return INTAKE_ENABLED_OVERLAP_CONSTRAINT_NAME in message or (
        "exclusion constraint" in message and "study_blocks" in message and "intake" in message
    )


def raise_intake_enabled_overlap_conflict() -> None:
    raise DomainConflictError(INTAKE_ENABLED_OVERLAP_MESSAGE)


def _build_preview_case_row(
    session: Session,
    case: Case,
    *,
    anes_a_display_names: dict[str, str],
) -> BlockPreviewCaseRow:
    anes_a_user_id = str(case.anes_a_user_id)
    return BlockPreviewCaseRow(
        case_id=case_public_id(case),
        case_display_name=case_display_name(session, case=case),
        status=case.status if isinstance(case.status, CaseStatus) else CaseStatus(str(case.status)),
        subset_selected=case.subset_selected,
        surgical_specialty=case.surgical_specialty,
        anes_a_user_id=anes_a_user_id,
        anes_a_display_name=anes_a_display_names.get(anes_a_user_id),
    )


def _preview_generated_by_display_name(
    session: Session,
    *,
    generated_by_user_id: UUID | None,
) -> str | None:
    if generated_by_user_id is None:
        return None
    user = session.get(User, generated_by_user_id)
    return user.display_name if user is not None else None


def _coerce_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _study_timezone(settings: Settings | None) -> ZoneInfo:
    return study_timezone(settings or Settings())


def _block_phase_value(phase: BlockStatus | str) -> str:
    return phase.value if isinstance(phase, BlockStatus) else str(phase)


def _intake_status_block_summary(block: StudyBlock) -> AnesAIntakeBlockSummary:
    return AnesAIntakeBlockSummary(
        id=block.id,
        block_id=block.block_id,
        display_label=block.display_label,
        start_at=block.start_at,
        end_at=block.end_at,
        phase=block.phase,
        intake_enabled=block.intake_enabled,
    )


def log_block_intake_state_event(
    session: Session,
    *,
    block: StudyBlock,
    intake_enabled: bool,
    actor_user_id: UUID | None,
    source: str,
    reason: str | None,
    occurred_at: datetime,
) -> None:
    log_system_event(
        session,
        event_type=(
            SystemEventType.BLOCK_INTAKE_OPENED
            if intake_enabled
            else SystemEventType.BLOCK_INTAKE_CLOSED
        ),
        actor_user_id=actor_user_id,
        block_id=block.id,
        payload={
            "block_id": block.block_id,
            "display_label": block.display_label,
            "source": source,
            "reason": reason,
            "intake_enabled": intake_enabled,
        },
        occurred_at=occurred_at,
    )


def _current_covering_blocks(
    session: Session,
    *,
    now: datetime,
    for_update: bool = False,
) -> list[StudyBlock]:
    statement = (
        select(StudyBlock)
        .where(
            sql_attr(StudyBlock.start_at) <= now,
            sql_attr(StudyBlock.end_at) > now,
        )
        .order_by(
            sql_attr(StudyBlock.start_at).desc(),
            sql_attr(StudyBlock.id).desc(),
        )
    )
    if for_update:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return list(session.exec(statement).all())


def resolve_current_intake_block(
    session: Session,
    *,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> StudyBlock | None:
    effective_now = now or study_now(session, settings=settings)
    block = resolve_current_intake_context_block(
        session,
        now=effective_now,
        settings=settings,
    )
    return block if block is not None and block.intake_enabled else None


def resolve_current_intake_context_block(
    session: Session,
    *,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> StudyBlock | None:
    effective_now = now or study_now(session, settings=settings)
    blocks = _current_covering_blocks(session, now=effective_now)
    enabled_blocks = [block for block in blocks if block.intake_enabled]
    if len(enabled_blocks) > 1:
        raise_intake_enabled_overlap_conflict()
    return blocks[0] if blocks else None


def resolve_current_intake_context_block_for_update(
    session: Session,
    *,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> StudyBlock | None:
    effective_now = now or study_now(session, settings=settings)
    blocks = _current_covering_blocks(session, now=effective_now, for_update=True)
    enabled_blocks = [block for block in blocks if block.intake_enabled]
    if len(enabled_blocks) > 1:
        raise_intake_enabled_overlap_conflict()
    return blocks[0] if blocks else None


def build_anes_a_intake_status(
    session: Session,
    *,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> AnesAIntakeStatus:
    from study_app.services.study_goals import anes_a_accrual_snapshot

    resolved_settings = settings_for_session(session, settings=settings)
    block = resolve_current_intake_context_block(session, now=now, settings=resolved_settings)
    runtime = effective_runtime_settings(
        load_runtime_settings(session),
        settings=resolved_settings,
    )
    progress = anes_a_accrual_snapshot(session, settings=resolved_settings)
    completed_count = progress.completed_count
    goal_count = progress.goal_count
    goal_reached = completed_count >= goal_count
    goal_pause = runtime.anes_a_goal_pause_goal_cases
    resume_allowed = completed_count < goal_count and (
        goal_pause is None or goal_count > goal_pause
    )

    if goal_reached:
        reason = "goal_reached"
        message = (
            f"The Anes-A accrual goal has been reached ({completed_count} of {goal_count} "
            "cases completed). New case creation is paused; existing cases may still be completed."
        )
    elif goal_pause is not None:
        reason = "awaiting_admin_resume"
        if goal_count <= goal_pause:
            message = (
                f"Anes-A intake paused when the accrual goal was {goal_pause} cases. Increase "
                "the goal above that value before intake can be resumed."
            )
        else:
            message = (
                f"The Anes-A accrual goal was previously reached. The current goal is "
                f"{goal_count} cases and {completed_count} are complete; an admin must resume "
                "intake before new cases can be created."
            )
    elif block is None:
        reason = "no_current_block"
        message = "Anes-A intake is closed because there is no current intake block."
    elif not block.intake_enabled:
        reason = "admin_paused"
        message = "Anes-A intake is paused by a study administrator."
    else:
        reason = "open"
        message = "Anes-A intake is open."

    return AnesAIntakeStatus(
        is_open=bool(
            block is not None and block.intake_enabled and not goal_reached and goal_pause is None
        ),
        current_block=_intake_status_block_summary(block) if block is not None else None,
        reason=reason,
        completed_case_count=completed_count,
        goal_case_count=goal_count,
        goal_pause_goal_case_count=goal_pause,
        resume_allowed=resume_allowed,
        message=message,
    )


def validate_intake_enabled_block_window(
    session: Session,
    *,
    start_at: datetime,
    end_at: datetime,
    exclude_block_id: UUID | None = None,
) -> None:
    statement = select(StudyBlock).where(
        sql_attr(StudyBlock.intake_enabled).is_(True),
        sql_attr(StudyBlock.start_at) < end_at,
        sql_attr(StudyBlock.end_at) > start_at,
    )
    if exclude_block_id is not None:
        statement = statement.where(sql_attr(StudyBlock.id) != exclude_block_id)
    overlapping_block = session.exec(
        statement.order_by(sql_attr(StudyBlock.start_at).desc())
    ).first()
    if overlapping_block is not None:
        raise_intake_enabled_overlap_conflict()


def _applicable_roles_for_case(case: Case) -> tuple[StudyRole, ...]:
    return (
        (StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D)
        if case.subset_selected
        else (StudyRole.A, StudyRole.B)
    )


def _case_tasks_by_role(session: Session, *, case_ids: list[UUID]) -> dict[tuple[UUID, str], Task]:
    if not case_ids:
        return {}
    tasks = list(session.exec(select(Task).where(sql_attr(Task.case_id).in_(case_ids))).all())
    return {
        (
            task.case_id,
            task.role.value if isinstance(task.role, StudyRole) else str(task.role),
        ): task
        for task in tasks
    }


def _case_is_phase_2_ready(
    case: Case,
    *,
    tasks_by_case_role: dict[tuple[UUID, str], Task],
) -> bool:
    if case.status == CaseStatus.CASE_VOID:
        return False
    return task_is_locked_or_submitted(tasks_by_case_role.get((case.id, StudyRole.A.value)))


def _case_is_complete(
    case: Case,
    *,
    tasks_by_case_role: dict[tuple[UUID, str], Task],
) -> bool:
    if case.status == CaseStatus.CASE_VOID:
        return True
    return all(
        task_is_locked_or_submitted(tasks_by_case_role.get((case.id, role.value)))
        for role in _applicable_roles_for_case(case)
    )


def _cases_in_assignment_block(session: Session, *, block: StudyBlock) -> list[Case]:
    return list(
        session.exec(
            select(Case)
            .where(Case.block_id == block.id)
            .order_by(sql_attr(Case.procedure_date), sql_attr(Case.public_id_root))
        ).all()
    )


def _partition_phase_1_transition_cases(
    session: Session,
    *,
    block: StudyBlock,
) -> tuple[list[Case], list[Case], list[Case]]:
    cases = _cases_in_assignment_block(session, block=block)
    tasks_by_case_role = _case_tasks_by_role(session, case_ids=[case.id for case in cases])
    phase_2_ready: list[Case] = []
    needs_rollover: list[Case] = []
    void_cases: list[Case] = []
    for case in cases:
        if case.status == CaseStatus.CASE_VOID:
            void_cases.append(case)
            continue
        if _case_is_phase_2_ready(case, tasks_by_case_role=tasks_by_case_role):
            phase_2_ready.append(case)
            continue
        needs_rollover.append(case)
    return phase_2_ready, needs_rollover, void_cases


def planning_source_updated_at(session: Session, *, block: StudyBlock) -> datetime:
    case_updated_at = session.exec(
        select(func.max(Case.updated_at)).where(Case.block_id == block.id)
    ).one()
    task_updated_at = session.exec(
        select(func.max(Task.updated_at))
        .join(Case, Task.case_id == Case.id)
        .where(Case.block_id == block.id)
    ).one()
    assignment_updated_at = session.exec(
        select(func.max(AssignmentDecision.updated_at))
        .join(Case, AssignmentDecision.case_id == Case.id)
        .where(Case.block_id == block.id)
    ).one()
    participant_updated_at = session.exec(
        select(func.max(CaseParticipant.updated_at))
        .join(Case, CaseParticipant.case_id == Case.id)
        .where(Case.block_id == block.id)
    ).one()
    candidates = [
        _coerce_utc(block.updated_at),
        *(
            _coerce_utc(value)
            for value in (
                case_updated_at,
                task_updated_at,
                assignment_updated_at,
                participant_updated_at,
            )
            if value is not None
        ),
    ]
    return max(candidates)


def planning_source_updated_at_by_block_id(
    session: Session,
    *,
    blocks: list[StudyBlock],
) -> dict[UUID, datetime]:
    if not blocks:
        return {}
    block_ids = [block.id for block in blocks]
    case_updated_at_by_block_id = {
        block_id: updated_at
        for block_id, updated_at in session.exec(
            select(sql_attr(Case.block_id), func.max(sql_attr(Case.updated_at)))
            .where(sql_attr(Case.block_id).in_(block_ids))
            .group_by(sql_attr(Case.block_id))
        ).all()
    }
    task_updated_at_by_block_id = {
        block_id: updated_at
        for block_id, updated_at in session.exec(
            select(sql_attr(Case.block_id), func.max(sql_attr(Task.updated_at)))
            .join(Case, sql_attr(Task.case_id) == sql_attr(Case.id))
            .where(sql_attr(Case.block_id).in_(block_ids))
            .group_by(sql_attr(Case.block_id))
        ).all()
    }
    assignment_updated_at_by_block_id = {
        block_id: updated_at
        for block_id, updated_at in session.exec(
            select(sql_attr(Case.block_id), func.max(sql_attr(AssignmentDecision.updated_at)))
            .join(Case, sql_attr(AssignmentDecision.case_id) == sql_attr(Case.id))
            .where(sql_attr(Case.block_id).in_(block_ids))
            .group_by(sql_attr(Case.block_id))
        ).all()
    }
    participant_updated_at_by_block_id = {
        block_id: updated_at
        for block_id, updated_at in session.exec(
            select(sql_attr(Case.block_id), func.max(sql_attr(CaseParticipant.updated_at)))
            .join(Case, sql_attr(CaseParticipant.case_id) == sql_attr(Case.id))
            .where(sql_attr(Case.block_id).in_(block_ids))
            .group_by(sql_attr(Case.block_id))
        ).all()
    }
    source_updated_at_by_block_id: dict[UUID, datetime] = {}
    for block in blocks:
        candidates = [
            _coerce_utc(block.updated_at),
            *(
                _coerce_utc(value)
                for value in (
                    case_updated_at_by_block_id.get(block.id),
                    task_updated_at_by_block_id.get(block.id),
                    assignment_updated_at_by_block_id.get(block.id),
                    participant_updated_at_by_block_id.get(block.id),
                )
                if value is not None
            ),
        ]
        source_updated_at_by_block_id[block.id] = max(candidates)
    return source_updated_at_by_block_id


def planning_semantic_source_updated_at(session: Session, *, block: StudyBlock) -> datetime:
    case_updated_at = session.exec(
        select(func.max(Case.updated_at)).where(Case.block_id == block.id)
    ).one()
    task_updated_at = session.exec(
        select(func.max(Task.updated_at))
        .join(Case, Task.case_id == Case.id)
        .where(Case.block_id == block.id)
    ).one()
    assignment_updated_at = session.exec(
        select(func.max(AssignmentDecision.updated_at))
        .join(Case, AssignmentDecision.case_id == Case.id)
        .where(Case.block_id == block.id)
    ).one()
    participant_updated_at = session.exec(
        select(func.max(CaseParticipant.updated_at))
        .join(Case, CaseParticipant.case_id == Case.id)
        .where(Case.block_id == block.id)
    ).one()
    candidates = [
        _coerce_utc(value)
        for value in (
            case_updated_at,
            task_updated_at,
            assignment_updated_at,
            participant_updated_at,
        )
        if value is not None
    ]
    return max(candidates) if candidates else _coerce_utc(block.created_at)


def _snapshot_to_response(
    session: Session,
    *,
    block: StudyBlock,
    snapshot: BlockPreviewSnapshot,
) -> BlockPreviewResponse:
    payload = BlockPreviewResponse.model_validate(snapshot.payload_json)
    source_updated_at = planning_source_updated_at(session, block=block)
    return payload.model_copy(
        update={
            "generated_at": snapshot.generated_at,
            "generated_by_user_id": snapshot.generated_by_user_id,
            "generated_by_display_name": _preview_generated_by_display_name(
                session, generated_by_user_id=snapshot.generated_by_user_id
            ),
            "source_block_updated_at": snapshot.source_block_updated_at,
            "is_stale": source_updated_at > _coerce_utc(snapshot.source_block_updated_at),
        }
    )


def get_block_preview_snapshot(
    session: Session,
    *,
    block: StudyBlock,
) -> BlockPreviewSnapshot | None:
    return session.exec(
        select(BlockPreviewSnapshot).where(BlockPreviewSnapshot.block_id == block.id)
    ).first()


def get_block_preview_snapshots_by_block_id(
    session: Session,
    *,
    blocks: list[StudyBlock],
) -> dict[UUID, BlockPreviewSnapshot]:
    if not blocks:
        return {}
    block_ids = [block.id for block in blocks]
    return {
        snapshot.block_id: snapshot
        for snapshot in session.exec(
            select(BlockPreviewSnapshot).where(
                sql_attr(BlockPreviewSnapshot.block_id).in_(block_ids)
            )
        ).all()
    }


def get_block_preview(
    session: Session,
    *,
    block: StudyBlock,
) -> BlockPreviewResponse | None:
    snapshot = get_block_preview_snapshot(session, block=block)
    if snapshot is None:
        return None
    return _snapshot_to_response(session, block=block, snapshot=snapshot)


def get_block_previews_by_block_id(
    session: Session,
    *,
    blocks: list[StudyBlock],
) -> dict[UUID, BlockPreviewResponse]:
    if not blocks:
        return {}
    snapshots_by_block_id = get_block_preview_snapshots_by_block_id(session, blocks=blocks)
    if not snapshots_by_block_id:
        return {}
    source_updated_at_by_block_id = planning_source_updated_at_by_block_id(
        session,
        blocks=blocks,
    )
    generated_by_user_ids = {
        snapshot.generated_by_user_id
        for snapshot in snapshots_by_block_id.values()
        if snapshot.generated_by_user_id is not None
    }
    generated_by_display_names = {
        user.id: user.display_name
        for user in (
            session.exec(select(User).where(sql_attr(User.id).in_(generated_by_user_ids))).all()
            if generated_by_user_ids
            else []
        )
    }
    previews_by_block_id: dict[UUID, BlockPreviewResponse] = {}
    for block in blocks:
        snapshot = snapshots_by_block_id.get(block.id)
        if snapshot is None:
            continue
        payload = BlockPreviewResponse.model_validate(snapshot.payload_json)
        source_updated_at = source_updated_at_by_block_id[block.id]
        previews_by_block_id[block.id] = payload.model_copy(
            update={
                "generated_at": snapshot.generated_at,
                "generated_by_user_id": snapshot.generated_by_user_id,
                "generated_by_display_name": (
                    generated_by_display_names.get(snapshot.generated_by_user_id)
                    if snapshot.generated_by_user_id is not None
                    else None
                ),
                "source_block_updated_at": snapshot.source_block_updated_at,
                "is_stale": source_updated_at > _coerce_utc(snapshot.source_block_updated_at),
            }
        )
    return previews_by_block_id


def block_preview_payload(session: Session, *, block: StudyBlock) -> BlockPreviewResponse:
    cases = session.exec(select(Case).where(Case.block_id == block.id)).all()
    tasks_by_case_role = _case_tasks_by_role(session, case_ids=[case.id for case in cases])
    finalized_cases = [
        case
        for case in cases
        if _case_is_phase_2_ready(case, tasks_by_case_role=tasks_by_case_role)
    ]
    anes_a_ids = {case.anes_a_user_id for case in cases}
    anes_a_display_names = {
        str(user.id): user.display_name
        for user in (
            session.exec(select(User).where(sql_attr(User.id).in_(anes_a_ids))).all()
            if anes_a_ids
            else []
        )
    }
    subset_by_specialty = Counter(
        case.surgical_specialty for case in finalized_cases if case.subset_selected
    )
    subset_by_anes_a = Counter(
        anes_a_display_names.get(str(case.anes_a_user_id), str(case.anes_a_user_id))
        for case in finalized_cases
        if case.subset_selected
    )
    existing_assignments = session.exec(
        select(AssignmentDecision).where(sql_attr(AssignmentDecision.published_at).is_not(None))
    ).all()
    warnings = []
    if not finalized_cases:
        warnings.append("No finalized Anes-A cases are eligible for block close.")
    predicted_assignments: list[BlockPreviewPredictedAssignmentRow] = []
    unassignable_cases: list[BlockPreviewUnassignableCaseRow] = []
    for case in finalized_cases:
        excluded_ids = case_assignment_exposure_excluded_user_ids(session, case=case)
        needed_roles = [slot.role for slot in case_role_slots(case)]
        role_candidates: dict[str, list[BlockPreviewCandidateUser]] = {}
        unassignable_roles: list[str] = []
        for role in needed_roles:
            active_assignment = next(
                (
                    assignment
                    for assignment in existing_assignments
                    if assignment.case_id == case.id
                    and assignment.role == role
                    and assignment.ownership_ended_at is None
                ),
                None,
            )
            if active_assignment is not None:
                continue
            candidates = _eligible_users(session, role, excluded_user_ids=excluded_ids)
            role_candidates[role.value] = [
                BlockPreviewCandidateUser(
                    user_id=str(user.id),
                    username=user.username,
                    display_name=user.display_name,
                )
                for user in candidates
            ]
            if not candidates:
                unassignable_roles.append(role.value)
        predicted_assignments.append(
            BlockPreviewPredictedAssignmentRow(
                case_id=case_public_id(case),
                case_display_name=case_display_name(session, case=case),
                subset_selected=case.subset_selected,
                surgical_specialty=case.surgical_specialty,
                already_assigned_roles=[
                    _role_value(assignment.role)
                    for assignment in existing_assignments
                    if assignment.case_id == case.id and assignment.ownership_ended_at is None
                ],
                candidate_map=role_candidates,
            )
        )
        if unassignable_roles:
            unassignable_cases.append(
                BlockPreviewUnassignableCaseRow(
                    case_id=case_public_id(case),
                    case_display_name=case_display_name(session, case=case),
                    subset_selected=case.subset_selected,
                    surgical_specialty=case.surgical_specialty,
                    unassignable_roles=unassignable_roles,
                )
            )
    return BlockPreviewResponse(
        block_id=block.block_id,
        generated_at=None,
        generated_by_user_id=None,
        generated_by_display_name=None,
        source_block_updated_at=None,
        is_stale=False,
        finalized_case_count=len(finalized_cases),
        subset_by_specialty=dict(subset_by_specialty),
        subset_by_anes_a=dict(subset_by_anes_a),
        warnings=warnings,
        finalized_cases=[
            _build_preview_case_row(
                session,
                case,
                anes_a_display_names=anes_a_display_names,
            )
            for case in finalized_cases
        ],
        unassignable_cases=unassignable_cases,
        predicted_assignments=predicted_assignments,
    )


def _persist_block_preview_snapshot(
    session: Session,
    *,
    block: StudyBlock,
    payload: BlockPreviewResponse,
    actor_user_id: UUID | None,
    settings: Settings | None = None,
) -> BlockPreviewResponse:
    with advisory_lock(session, _block_preview_lock_key(block.id)):
        now = study_now(session, settings=settings)
        source_updated_at = planning_source_updated_at(session, block=block)
        snapshot = get_block_preview_snapshot(session, block=block)
        if snapshot is None:
            snapshot = BlockPreviewSnapshot(
                block_id=block.id,
                payload_json={},
                generated_at=now,
                generated_by_user_id=actor_user_id,
                source_block_updated_at=source_updated_at,
            )
        snapshot.payload_json = payload.model_dump(mode="json")
        snapshot.generated_at = now
        snapshot.generated_by_user_id = actor_user_id
        snapshot.source_block_updated_at = source_updated_at
        snapshot.updated_at = now
        session.add(snapshot)
        session.flush()
        return _snapshot_to_response(session, block=block, snapshot=snapshot)


def generate_block_preview(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    settings: Settings | None = None,
) -> BlockPreviewResponse:
    payload = block_preview_payload(session, block=block)
    payload = _persist_block_preview_snapshot(
        session,
        block=block,
        payload=payload,
        actor_user_id=actor_user_id,
        settings=settings,
    )
    event_at = payload.generated_at or study_now(session, settings=settings)
    log_system_event(
        session,
        event_type=SystemEventType.BLOCK_PREVIEW_GENERATED,
        actor_user_id=actor_user_id,
        block_id=block.id,
        payload={"block_id": block.block_id},
        occurred_at=event_at,
    )
    if payload.warnings or payload.unassignable_cases:
        create_notification(
            session,
            severity=NotificationSeverity.WARNING,
            category="block_preview",
            fingerprint=f"block_preview:{block.id}",
            title=f"Block preview generated with warnings for {block.display_label}",
            message=(
                f"Preview for {block.display_label} has {len(payload.warnings)} warnings and "
                f"{len(payload.unassignable_cases)} unassignable cases."
            ),
            action_path=build_admin_cases_action_path(
                session,
                block_id=block.id,
                mode="preview",
            ),
            entity_type="block",
            entity_id=str(block.id),
            created_by_user_id=actor_user_id,
        )
    else:
        create_notification(
            session,
            severity=NotificationSeverity.INFO,
            category="block_preview",
            fingerprint=f"block_preview:{block.id}",
            title=f"Block preview ready for {block.display_label}",
            message="The block preview completed without assignment warnings.",
            action_path=build_admin_cases_action_path(
                session,
                block_id=block.id,
                mode="preview",
            ),
            entity_type="block",
            entity_id=str(block.id),
            created_by_user_id=actor_user_id,
        )
    return payload


def ensure_current_block_preview(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    settings: Settings | None = None,
) -> BlockPreviewResponse:
    preview = get_block_preview(session, block=block)
    if preview is None or preview.is_stale:
        return generate_block_preview(
            session,
            block=block,
            actor_user_id=actor_user_id,
            settings=settings,
        )
    return preview


def _block_close_at(block: StudyBlock) -> datetime:
    return _coerce_utc(block.end_at) + timedelta(minutes=block.close_grace_minutes)


def _parse_block_number(*values: str | None) -> int | None:
    patterns = (
        re.compile(r"^BLOCK-(\d+)$", re.IGNORECASE),
        re.compile(r"^Block (\d+)$", re.IGNORECASE),
    )
    for value in values:
        if not value:
            continue
        for pattern in patterns:
            match = pattern.match(value.strip())
            if match:
                return int(match.group(1))
    return None


def _next_block_number(session: Session) -> int:
    blocks = list(session.exec(select(StudyBlock)).all())
    parsed_numbers = [
        number
        for number in (_parse_block_number(block.block_id, block.display_label) for block in blocks)
        if number is not None
    ]
    if parsed_numbers:
        return max(parsed_numbers) + 1
    return len(blocks) + 1


def _default_next_block_id(block_number: int) -> str:
    return f"BLOCK-{block_number}"


def _default_next_block_label(block_number: int) -> str:
    return f"Block {block_number}"


def _find_block_by_window(
    session: Session,
    *,
    start_at: datetime,
    end_at: datetime,
) -> StudyBlock | None:
    return session.exec(
        select(StudyBlock).where(
            StudyBlock.start_at == start_at,
            StudyBlock.end_at == end_at,
        )
    ).first()


def _has_disabled_overlapping_block(
    session: Session,
    *,
    start_at: datetime,
    end_at: datetime,
    exclude_block_ids: set[UUID] | None = None,
) -> bool:
    query = select(StudyBlock.id).where(
        sql_attr(StudyBlock.intake_enabled).is_(False),
        sql_attr(StudyBlock.start_at) < end_at,
        sql_attr(StudyBlock.end_at) > start_at,
    )
    if exclude_block_ids:
        query = query.where(sql_attr(StudyBlock.id).not_in(exclude_block_ids))
    return session.exec(query).first() is not None


def _has_active_enabled_overlapping_block_after_closing_expired(
    session: Session,
    *,
    start_at: datetime,
    end_at: datetime,
    now: datetime,
) -> tuple[bool, set[UUID]]:
    overlapping_blocks = list(
        session.exec(
            select(StudyBlock).where(
                sql_attr(StudyBlock.intake_enabled).is_(True),
                sql_attr(StudyBlock.start_at) < end_at,
                sql_attr(StudyBlock.end_at) > start_at,
            )
        ).all()
    )
    active_overlap_remaining = False
    closed_expired_block_ids: set[UUID] = set()
    for block in overlapping_blocks:
        if now < _block_close_at(block):
            active_overlap_remaining = True
            continue
        block.intake_enabled = False
        block.updated_at = now
        closed_expired_block_ids.add(block.id)
        session.add(block)
        log_block_intake_state_event(
            session,
            block=block,
            intake_enabled=False,
            actor_user_id=None,
            source="phase_1_transition",
            reason="Phase 1 window elapsed and intake closed automatically.",
            occurred_at=now,
        )
    return active_overlap_remaining, closed_expired_block_ids


def _study_block_window(
    moment: datetime,
    *,
    settings: Settings,
) -> tuple[datetime, datetime]:
    return study_block_window(moment, settings=settings)


def _next_block_window(
    start_at: datetime,
    *,
    settings: Settings,
) -> tuple[datetime, datetime]:
    return next_study_block_window(start_at, settings=settings)


def _ensure_block_for_window(
    session: Session,
    *,
    start_at: datetime,
    end_at: datetime,
    now: datetime,
    settings: Settings | None = None,
) -> tuple[StudyBlock, int]:
    block = _find_block_by_window(session, start_at=start_at, end_at=end_at)
    if block is None:
        close_grace_minutes = DEFAULT_BLOCK_CLOSE_GRACE_MINUTES
        runtime = effective_runtime_settings(
            get_or_create_runtime_settings_for_update(session),
            settings=settings or Settings(),
        )
        next_block_number = _next_block_number(session)
        base_block_id = _default_next_block_id(next_block_number)
        suffix = 1
        while True:
            block_id = base_block_id if suffix == 1 else f"{base_block_id}-{suffix}"
            suffix += 1
            if (
                session.exec(select(StudyBlock.id).where(StudyBlock.block_id == block_id)).first()
                is not None
            ):
                continue
            phase = (
                BlockStatus.PHASE_1_ACTIVE
                if now < end_at + timedelta(minutes=close_grace_minutes)
                else BlockStatus.PHASE_2_QUEUE
            )
            active_enabled_overlap = False
            closed_expired_overlap_ids: set[UUID] = set()
            if (
                runtime.future_auto_created_blocks_intake_enabled
                and phase == BlockStatus.PHASE_1_ACTIVE
                and start_at <= now < end_at
            ):
                (
                    active_enabled_overlap,
                    closed_expired_overlap_ids,
                ) = _has_active_enabled_overlapping_block_after_closing_expired(
                    session,
                    start_at=start_at,
                    end_at=end_at,
                    now=now,
                )
            intake_enabled = (
                runtime.future_auto_created_blocks_intake_enabled
                and phase == BlockStatus.PHASE_1_ACTIVE
                and start_at <= now < end_at
                and not active_enabled_overlap
                and not _has_disabled_overlapping_block(
                    session,
                    start_at=start_at,
                    end_at=end_at,
                    exclude_block_ids=closed_expired_overlap_ids,
                )
            )
            block = StudyBlock(
                block_id=block_id,
                display_label=_default_next_block_label(next_block_number),
                start_at=start_at,
                end_at=end_at,
                intake_enabled=intake_enabled,
                close_grace_minutes=close_grace_minutes,
                phase=phase,
            )
            try:
                with session.begin_nested():
                    session.add(block)
                    session.flush()
            except IntegrityError as exc:
                existing = _find_block_by_window(session, start_at=start_at, end_at=end_at)
                if existing is not None:
                    return existing, 0
                if is_intake_enabled_overlap_integrity_error(exc):
                    raise_intake_enabled_overlap_conflict()
                continue
            break
        log_block_intake_state_event(
            session,
            block=block,
            intake_enabled=block.intake_enabled,
            actor_user_id=None,
            source="auto_created_default",
            reason="Applied the future auto-created block intake default.",
            occurred_at=now,
        )
        return block, 1
    return block, 0


def _ensure_blocks_through_current_block(
    session: Session,
    *,
    now: datetime,
    settings: Settings | None = None,
) -> int:
    resolved_settings = settings or Settings()
    current_covering_block = session.exec(
        select(StudyBlock)
        .where(
            sql_attr(StudyBlock.start_at) <= now,
            sql_attr(StudyBlock.end_at) > now,
        )
        .order_by(sql_attr(StudyBlock.start_at).desc())
    ).first()
    if current_covering_block is not None:
        if _block_phase_value(current_covering_block.phase) != BlockStatus.PHASE_1_ACTIVE.value:
            current_covering_block.phase = BlockStatus.PHASE_1_ACTIVE
            current_covering_block.updated_at = now
            session.add(current_covering_block)
        return 0
    current_start, current_end = _study_block_window(now, settings=resolved_settings)
    created = 0
    latest_block = session.exec(
        select(StudyBlock).order_by(sql_attr(StudyBlock.end_at).desc())
    ).first()
    if latest_block is None:
        _block, created = _ensure_block_for_window(
            session,
            start_at=current_start,
            end_at=current_end,
            now=now,
            settings=settings,
        )
        return created
    cursor_start = _coerce_utc(latest_block.start_at)
    cursor_end = _coerce_utc(latest_block.end_at)
    latest_canonical_start, latest_canonical_end = _study_block_window(
        cursor_start,
        settings=resolved_settings,
    )
    if cursor_start != latest_canonical_start or cursor_end != latest_canonical_end:
        _block, created = _ensure_block_for_window(
            session,
            start_at=current_start,
            end_at=current_end,
            now=now,
            settings=settings,
        )
        return created
    while cursor_start < current_start:
        cursor_start, cursor_end = _next_block_window(cursor_start, settings=resolved_settings)
        _block, delta = _ensure_block_for_window(
            session,
            start_at=cursor_start,
            end_at=cursor_end,
            now=now,
            settings=settings,
        )
        created += delta
    current_block = _find_block_by_window(session, start_at=current_start, end_at=current_end)
    if current_block is None:
        _block, delta = _ensure_block_for_window(
            session,
            start_at=current_start,
            end_at=current_end,
            now=now,
            settings=settings,
        )
        created += delta
    return created


def _refresh_block_completion_state(
    session: Session,
    *,
    block: StudyBlock,
    now: datetime,
) -> None:
    if _block_phase_value(block.phase) == BlockStatus.PHASE_1_ACTIVE.value:
        return
    cases = _cases_in_assignment_block(session, block=block)
    if not cases:
        block.phase = BlockStatus.COMPLETE
        block.updated_at = now
        session.add(block)
        return
    tasks_by_case_role = _case_tasks_by_role(session, case_ids=[case.id for case in cases])
    if all(_case_is_complete(case, tasks_by_case_role=tasks_by_case_role) for case in cases):
        block.phase = BlockStatus.COMPLETE
        block.updated_at = now
        session.add(block)


def refresh_block_phase_for_case(
    session: Session,
    *,
    case: Case,
    settings: Settings | None = None,
) -> None:
    if case.block_id is None:
        return
    block = session.get(StudyBlock, case.block_id)
    if block is None:
        return
    _refresh_block_completion_state(
        session,
        block=block,
        now=study_now(session, settings=settings),
    )


def refresh_block_phase_by_id(
    session: Session,
    *,
    block_id: UUID | None,
    settings: Settings | None = None,
) -> None:
    if block_id is None:
        return
    block = session.get(StudyBlock, block_id)
    if block is None:
        return
    _refresh_block_completion_state(
        session,
        block=block,
        now=study_now(session, settings=settings),
    )


def _transition_phase_1_block(
    session: Session,
    *,
    block: StudyBlock,
    now: datetime,
    actor_user_id: UUID | None,
    settings: Settings | None = None,
) -> int | None:
    resolved_settings = settings or Settings()
    locked_block = session.exec(
        select(StudyBlock)
        .where(StudyBlock.id == block.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if locked_block is None:
        return None
    block = locked_block
    if _block_phase_value(block.phase) != BlockStatus.PHASE_1_ACTIVE.value:
        return None
    if now < _block_close_at(block):
        return None
    transition_anchor = max(now, _block_close_at(block))
    previously_open = block.intake_enabled
    block.intake_enabled = False
    block.updated_at = now
    session.add(block)
    if previously_open:
        log_block_intake_state_event(
            session,
            block=block,
            intake_enabled=False,
            actor_user_id=actor_user_id,
            source="phase_1_transition",
            reason="Phase 1 window elapsed and intake closed automatically.",
            occurred_at=now,
        )
    next_start, next_end = _study_block_window(
        transition_anchor,
        settings=resolved_settings,
    )
    next_block = resolve_current_intake_context_block(
        session,
        now=transition_anchor,
        settings=resolved_settings,
    )
    if next_block is None:
        next_block, created = _ensure_block_for_window(
            session,
            start_at=next_start,
            end_at=next_end,
            now=now,
            settings=resolved_settings,
        )
    else:
        created = 0
    retained_ready, cases_to_roll, _void_cases = _partition_phase_1_transition_cases(
        session,
        block=block,
    )
    rolled_count = 0
    for case in cases_to_roll:
        previous_block_id = case.block_id
        case.block_id = next_block.id
        case.updated_at = now
        session.add(case)
        log_case_event(
            session,
            case_id=case.id,
            event_type=CaseEventType.CASE_ROLLED_TO_NEXT_BLOCK,
            actor_user_id=actor_user_id,
            payload={
                "from_block_id": str(previous_block_id),
                "from_block_label": block.display_label,
                "to_block_id": str(next_block.id),
                "to_block_label": next_block.display_label,
                "reason": "phase_1_window_elapsed_before_anes_a_lock",
            },
            occurred_at=now,
        )
        sync_case_state(session, case=case)
        rolled_count += 1
    block.phase = BlockStatus.PHASE_2_QUEUE if retained_ready else BlockStatus.COMPLETE
    block.updated_at = now
    session.add(block)
    if retained_ready:
        from study_app.services.block_planner import auto_publish_block_assignments

        auto_publish_block_assignments(
            session,
            block=block,
            actor_user_id=actor_user_id,
        )
    log_system_event(
        session,
        event_type=SystemEventType.BLOCK_CLOSE_APPROVED,
        actor_user_id=actor_user_id,
        block_id=block.id,
        payload={
            "block_id": block.block_id,
            "source": "phase_1_transition",
            "rolled_case_count": rolled_count,
            "retained_case_count": len(retained_ready),
            "next_block_id": next_block.block_id,
        },
        occurred_at=now,
    )
    return created


def advance_block_lifecycle(
    session: Session,
    *,
    actor_user_id: UUID | None = None,
    settings: Settings | None = None,
) -> dict[str, int]:
    with intake_lifecycle_lock(session):
        return _advance_block_lifecycle_locked(
            session,
            actor_user_id=actor_user_id,
            settings=settings,
        )


def _advance_block_lifecycle_locked(
    session: Session,
    *,
    actor_user_id: UUID | None = None,
    settings: Settings | None = None,
) -> dict[str, int]:
    resolved_settings = settings or Settings()
    now = study_now(session, settings=resolved_settings)
    created = _ensure_blocks_through_current_block(
        session,
        now=now,
        settings=resolved_settings,
    )
    blocks = list(session.exec(select(StudyBlock).order_by(sql_attr(StudyBlock.start_at))).all())
    transitioned = 0
    current_start, current_end = _study_block_window(now, settings=resolved_settings)
    for block in blocks:
        if (
            _coerce_utc(block.start_at) == current_start
            and _coerce_utc(block.end_at) == current_end
            and now < _coerce_utc(block.end_at)
        ):
            if _block_phase_value(block.phase) != BlockStatus.PHASE_1_ACTIVE.value:
                block.phase = BlockStatus.PHASE_1_ACTIVE
                block.updated_at = now
                session.add(block)

    due_phase_1_blocks = list(
        session.exec(
            select(StudyBlock)
            .where(StudyBlock.phase == BlockStatus.PHASE_1_ACTIVE)
            .order_by(sql_attr(StudyBlock.start_at))
        ).all()
    )
    for block in due_phase_1_blocks:
        if now < _block_close_at(block):
            continue
        transition_created = _transition_phase_1_block(
            session,
            block=block,
            now=now,
            actor_user_id=actor_user_id,
            settings=resolved_settings,
        )
        if transition_created is None:
            continue
        created += transition_created
        transitioned += 1

    for block in session.exec(select(StudyBlock)).all():
        _refresh_block_completion_state(session, block=block, now=now)
    return {"closed": transitioned, "created": created}


def ensure_block_preview_publishable(
    session: Session,
    *,
    block: StudyBlock,
    settings: Settings | None = None,
) -> BlockPreviewResponse:
    preview = ensure_current_block_preview(
        session,
        block=block,
        actor_user_id=None,
        settings=settings,
    )
    if block.phase not in {BlockStatus.PHASE_2_QUEUE, BlockStatus.PHASE_2_ACTIVE}:
        raise DomainConflictError("Only Phase 2 blocks may release Anes-B/C/D assignments.")
    if preview.is_stale:
        raise DomainConflictError("Regenerate the block preview after editing the block.")
    if preview.unassignable_cases:
        raise DomainConflictError("Resolve unassignable cases before publishing assignments.")
    return preview
