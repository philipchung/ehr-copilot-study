"""Admin workspace block focus and dashboard bucket helpers."""

from __future__ import annotations

from datetime import UTC, timedelta

from sqlalchemy import desc, func
from sqlmodel import Session, select
from study_app.models import (
    BlockStatus,
    Case,
    CaseStatus,
    StudyBlock,
    StudyRole,
    Task,
    TaskStatus,
)
from study_app.services.admin.case_action_summary import admin_case_action_bucket_counts
from study_app.services.blocks import resolve_current_intake_context_block
from study_app.services.study_clock import now as study_now
from study_app.sqltypes import sql_attr


def _coerce_utc(value):
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _scalar_count(session: Session, statement) -> int:
    value = session.exec(statement).one()
    try:
        scalar = value[0]
    except (TypeError, KeyError, IndexError):
        scalar = value
    return int(scalar) if scalar is not None else 0


def build_admin_dashboard_case_buckets(session: Session) -> dict[str, int]:
    phase_2_active_cases = _scalar_count(
        session,
        select(func.count())
        .select_from(Case)
        .where(sql_attr(Case.status) == CaseStatus.CASE_PHASE_2_ACTIVE),
    )
    return {
        "phase_2_active_cases": phase_2_active_cases,
        **admin_case_action_bucket_counts(session),
    }


def resolve_phase_1_focus_block(session: Session) -> StudyBlock | None:
    intake_context_block = resolve_current_intake_context_block(session)
    if (
        intake_context_block is not None
        and intake_context_block.phase == BlockStatus.PHASE_1_ACTIVE
    ):
        return intake_context_block
    blocks = list(
        session.exec(
            select(StudyBlock)
            .where(StudyBlock.phase == BlockStatus.PHASE_1_ACTIVE)
            .order_by(desc(sql_attr(StudyBlock.start_at)))
        ).all()
    )
    if not blocks:
        return None
    now = study_now(session)
    for block in blocks:
        close_at = _coerce_utc(block.end_at) + timedelta(minutes=block.close_grace_minutes)
        start_at = _coerce_utc(block.start_at)
        if start_at <= now < close_at:
            return block
    return blocks[0]


def resolve_assignment_preview_block(session: Session) -> StudyBlock | None:
    phase_2_queue_block = session.exec(
        select(StudyBlock)
        .where(StudyBlock.phase == BlockStatus.PHASE_2_QUEUE)
        .order_by(desc(sql_attr(StudyBlock.start_at)))
    ).first()
    if phase_2_queue_block is not None:
        return phase_2_queue_block
    return resolve_phase_1_focus_block(session)


def resolve_phase_2_focus_block(session: Session) -> StudyBlock | None:
    phase_2_active_blocks = list(
        session.exec(
            select(StudyBlock)
            .where(StudyBlock.phase == BlockStatus.PHASE_2_ACTIVE)
            .order_by(desc(sql_attr(StudyBlock.start_at)))
        ).all()
    )
    if not phase_2_active_blocks:
        return None
    incomplete_statuses = {
        TaskStatus.TASK_ASSIGNED,
        TaskStatus.TASK_IN_PROGRESS,
        TaskStatus.TASK_OVERDUE_WARNING,
        TaskStatus.TASK_OVERDUE_ESCALATED,
        TaskStatus.TASK_NEEDS_REASSIGNMENT,
    }
    for block in phase_2_active_blocks:
        has_incomplete = session.exec(
            select(Task.id)
            .join(Case, sql_attr(Task.case_id) == sql_attr(Case.id))
            .where(
                sql_attr(Case.block_id) == block.id,
                sql_attr(Task.role).in_((StudyRole.B, StudyRole.C, StudyRole.D)),
                sql_attr(Task.status).in_(incomplete_statuses),
            )
            .limit(1)
        ).first()
        if has_incomplete is not None:
            return block
    return phase_2_active_blocks[0]
