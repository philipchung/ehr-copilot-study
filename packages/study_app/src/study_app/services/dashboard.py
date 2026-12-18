"""Admin dashboard aggregation helpers."""

from __future__ import annotations

from statistics import median
from typing import Any

from sqlalchemy import func
from sqlmodel import Session, select
from study_app.config import Settings
from study_app.models import (
    AdminNotification,
    AssignmentDecision,
    Case,
    CaseStatus,
    ExportRun,
    ExportRunStatus,
    StudyBlock,
    SystemEvent,
    SystemEventType,
    Task,
    TaskFinal,
    TaskStatus,
    TaskWorkArtifact,
    User,
)
from study_app.schemas_admin import (
    AdminDashboardAssignmentPreviewStatus,
    AdminDashboardFutureAutoCreatedIntakeDefault,
    AdminDashboardIntakeAuditSummary,
    AdminDashboardPhaseFocus,
    AdminDashboardSummary,
)
from study_app.services.admin.blocks import build_block_readiness
from study_app.services.admin_workspace_focus import (
    build_admin_dashboard_case_buckets,
    resolve_assignment_preview_block,
    resolve_phase_1_focus_block,
    resolve_phase_2_focus_block,
)
from study_app.services.block_planner import build_block_summaries
from study_app.services.blocks import build_anes_a_intake_status
from study_app.services.notifications import unread_notification_count
from study_app.services.runtime_settings import effective_runtime_settings, load_runtime_settings
from study_app.services.task_work_artifact_read_policy import (
    task_work_artifact_completion_datetime_expression,
    task_work_artifact_terminal_completion_predicate,
)
from study_app.sqltypes import sql_attr


def _study_role_value(role: object) -> str:
    raw_role = role.value if hasattr(role, "value") else role
    return str(raw_role)


def _export_run_status_value(status: object) -> str:
    raw_status = status.value if hasattr(status, "value") else status
    return str(raw_status)


def _scalar_value(value: Any) -> Any:
    try:
        return value[0]
    except (TypeError, KeyError, IndexError):
        return value


def _scalar_count(session: Session, statement) -> int:
    value = _scalar_value(session.exec(statement).one())
    return int(value) if value is not None else 0


def _latest_block_intake_audit(
    session: Session,
    *,
    block: StudyBlock | None,
) -> AdminDashboardIntakeAuditSummary | None:
    if block is None:
        return None
    event = session.exec(
        select(SystemEvent)
        .where(
            sql_attr(SystemEvent.block_id) == block.id,
            sql_attr(SystemEvent.event_type).in_(
                (
                    SystemEventType.BLOCK_INTAKE_OPENED,
                    SystemEventType.BLOCK_INTAKE_CLOSED,
                )
            ),
        )
        .order_by(sql_attr(SystemEvent.occurred_at).desc())
    ).first()
    if event is None:
        return None
    actor = session.get(User, event.actor_user_id) if event.actor_user_id is not None else None
    payload = event.payload_json or {}
    return AdminDashboardIntakeAuditSummary(
        event_type=str(event.event_type),
        occurred_at=event.occurred_at,
        actor_user_id=event.actor_user_id,
        actor_display_name=actor.display_name if actor is not None else None,
        source=str(payload.get("source")) if payload.get("source") is not None else None,
        reason=str(payload.get("reason")) if payload.get("reason") is not None else None,
    )


def _future_auto_created_block_intake_default(
    session: Session,
) -> AdminDashboardFutureAutoCreatedIntakeDefault:
    runtime = effective_runtime_settings(
        load_runtime_settings(session),
        settings=Settings(),
    )
    return AdminDashboardFutureAutoCreatedIntakeDefault(
        intake_enabled=runtime.future_auto_created_blocks_intake_enabled
    )


def build_admin_dashboard(session: Session) -> AdminDashboardSummary:
    case_buckets = build_admin_dashboard_case_buckets(session)
    overview = {
        "total_cases": _scalar_count(
            session,
            select(func.count()).select_from(Case),
        ),
        "subset_selected_cases": _scalar_count(
            session,
            select(func.count()).select_from(Case).where(sql_attr(Case.subset_selected).is_(True)),
        ),
        "completed_cases": _scalar_count(
            session,
            select(func.count())
            .select_from(Case)
            .where(sql_attr(Case.status) == CaseStatus.CASE_COMPLETE),
        ),
        "open_tasks": _scalar_count(
            session,
            select(func.count())
            .select_from(Task)
            .where(
                sql_attr(Task.status).notin_((TaskStatus.TASK_LOCKED, TaskStatus.TASK_SUPERSEDED))
            ),
        ),
        "overdue_warnings": _scalar_count(
            session,
            select(func.count())
            .select_from(Task)
            .where(sql_attr(Task.status) == TaskStatus.TASK_OVERDUE_WARNING),
        ),
        "overdue_escalations": _scalar_count(
            session,
            select(func.count())
            .select_from(Task)
            .where(sql_attr(Task.status) == TaskStatus.TASK_OVERDUE_ESCALATED),
        ),
        **case_buckets,
        "unread_notifications": unread_notification_count(session),
    }

    operations = {
        "tracked_blocks": _scalar_count(
            session,
            select(func.count()).select_from(StudyBlock),
        ),
        "published_assignments": _scalar_count(
            session,
            select(func.count())
            .select_from(AssignmentDecision)
            .where(sql_attr(AssignmentDecision.published_at).is_not(None)),
        ),
        "released_assignments": _scalar_count(
            session,
            select(func.count())
            .select_from(AssignmentDecision)
            .where(sql_attr(AssignmentDecision.released_at).is_not(None)),
        ),
        "correction_count": _scalar_count(
            session,
            select(func.count())
            .select_from(TaskFinal)
            .where(sql_attr(TaskFinal.lock_reason) == "admin_correction"),
        ),
        "active_notifications": _scalar_count(
            session,
            select(func.count())
            .select_from(AdminNotification)
            .where(sql_attr(AdminNotification.dismissed_at).is_(None)),
        ),
    }

    completion_by_role = {
        _study_role_value(role): int(count)
        for role, count in session.exec(
            select(sql_attr(TaskWorkArtifact.role), func.count())
            .where(
                task_work_artifact_terminal_completion_predicate(),
            )
            .group_by(sql_attr(TaskWorkArtifact.role))
        ).all()
    }
    completion_by_specialty = {
        str(specialty): int(count)
        for specialty, count in session.exec(
            select(sql_attr(Case.surgical_specialty), func.count())
            .where(
                sql_attr(Case.status).in_((CaseStatus.CASE_PHASE_1_READY, CaseStatus.CASE_COMPLETE))
            )
            .group_by(sql_attr(Case.surgical_specialty))
        ).all()
    }
    completion_by_rater = {
        str(user_id): int(count)
        for user_id, count in session.exec(
            select(sql_attr(TaskWorkArtifact.owner_user_id), func.count())
            .where(
                sql_attr(TaskWorkArtifact.owner_user_id).is_not(None),
                task_work_artifact_terminal_completion_predicate(),
                sql_attr(TaskWorkArtifact.started_at).is_not(None),
            )
            .group_by(sql_attr(TaskWorkArtifact.owner_user_id))
        ).all()
    }
    turnaround_days: list[float] = []
    completion_at = task_work_artifact_completion_datetime_expression()
    for started_at, completed_at in session.exec(
        select(sql_attr(TaskWorkArtifact.started_at), completion_at).where(
            sql_attr(TaskWorkArtifact.owner_user_id).is_not(None),
            task_work_artifact_terminal_completion_predicate(),
            sql_attr(TaskWorkArtifact.started_at).is_not(None),
        )
    ).all():
        if started_at is None or completed_at is None:
            continue
        turnaround_days.append((completed_at - started_at).total_seconds() / 86400)

    explicit_blank_sections = 0
    total_sections = 0
    parser_fallback_cases = 0
    submitted_finals = 0
    for form_json, _lock_reason in session.exec(
        select(sql_attr(TaskFinal.form_json), sql_attr(TaskFinal.lock_reason))
    ).all():
        submitted_finals += 1
        chat_payload = (
            form_json.get("chat_ehr_chart_review", {}) if isinstance(form_json, dict) else {}
        )
        if isinstance(chat_payload, dict):
            raw_text = str(chat_payload.get("raw_text", ""))
            sections = chat_payload.get("sections", [])
            if isinstance(sections, list):
                missing_values = 0
                for section in sections:
                    if not isinstance(section, dict):
                        continue
                    entry = section.get("entry", {})
                    if isinstance(entry, dict):
                        total_sections += 1
                        if bool(entry.get("explicit_blank")):
                            explicit_blank_sections += 1
                        if not str(entry.get("value", "")).strip():
                            missing_values += 1
                if raw_text and missing_values:
                    parser_fallback_cases += 1

    export_status_counts = {
        _export_run_status_value(status): int(count)
        for status, count in session.exec(
            select(sql_attr(ExportRun.status), func.count()).group_by(sql_attr(ExportRun.status))
        ).all()
    }
    latest_created = _scalar_value(
        session.exec(
            select(func.max(sql_attr(ExportRun.created_at))).where(
                sql_attr(ExportRun.status) == ExportRunStatus.CREATED
            )
        ).one()
    )
    export_health = {
        "latest_created": latest_created,
        "failed_runs": export_status_counts.get(ExportRunStatus.FAILED.value, 0),
        "skipped_runs": export_status_counts.get(ExportRunStatus.SKIPPED.value, 0),
        "created_runs": export_status_counts.get(ExportRunStatus.CREATED.value, 0),
    }
    phase_1_focus_block = resolve_phase_1_focus_block(session)
    assignment_preview_block = resolve_assignment_preview_block(session)
    phase_2_focus_block = resolve_phase_2_focus_block(session)
    preview_readiness = (
        build_block_readiness(session, block=assignment_preview_block)
        if assignment_preview_block
        else None
    )
    focus_block_summaries = (
        {preview_readiness.block.id: preview_readiness.block} if preview_readiness else {}
    )
    focus_block_summary_ids = set(focus_block_summaries)
    focus_blocks_to_summarize = []
    for block in (phase_1_focus_block, assignment_preview_block, phase_2_focus_block):
        if block is None or block.id in focus_block_summary_ids:
            continue
        focus_block_summary_ids.add(block.id)
        focus_blocks_to_summarize.append(block)
    if focus_blocks_to_summarize:
        focus_block_summaries.update(
            {
                summary.id: summary
                for summary in build_block_summaries(session, blocks=focus_blocks_to_summarize)
            }
        )
    current_phase_1_block_summary = (
        focus_block_summaries.get(phase_1_focus_block.id) if phase_1_focus_block else None
    )
    assignment_preview_block_summary = (
        focus_block_summaries.get(assignment_preview_block.id) if assignment_preview_block else None
    )
    phase_2_focus_block_summary = (
        focus_block_summaries.get(phase_2_focus_block.id) if phase_2_focus_block else None
    )

    return AdminDashboardSummary(
        anes_a_intake=build_anes_a_intake_status(session),
        overview=overview,
        operations=operations,
        completion={
            "by_role": completion_by_role,
            "by_specialty": completion_by_specialty,
            "by_rater": completion_by_rater,
            "median_turnaround_days": median(turnaround_days) if turnaround_days else None,
        },
        data_quality={
            "explicit_blank_rate": (
                explicit_blank_sections / total_sections if total_sections else 0.0
            ),
            "parser_fallback_cases": parser_fallback_cases,
            "submitted_finals": submitted_finals,
        },
        export_health=export_health,
        phase_focus=AdminDashboardPhaseFocus(
            current_phase_1_block=current_phase_1_block_summary,
            assignment_preview_block=assignment_preview_block_summary,
            phase_2_focus_block=phase_2_focus_block_summary,
            current_phase_1_intake_audit=_latest_block_intake_audit(
                session,
                block=phase_1_focus_block,
            ),
            assignment_preview_status=(
                AdminDashboardAssignmentPreviewStatus(
                    generated_at=preview_readiness.summary.preview_generated_at,
                    is_stale=preview_readiness.summary.preview_is_stale,
                    ready_count=preview_readiness.summary.preview_ready_count,
                    blocked_count=preview_readiness.summary.preview_blocked_count,
                )
                if preview_readiness
                else None
            ),
            future_auto_created_block_intake_default=_future_auto_created_block_intake_default(
                session
            ),
        ),
    )
