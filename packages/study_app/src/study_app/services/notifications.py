"""Admin notification helpers."""

from __future__ import annotations

from collections.abc import Iterable
from urllib.parse import urlencode
from uuid import UUID

from sqlalchemy import case, desc
from sqlmodel import Session, select
from study_app.models import (
    AdminNotification,
    Case,
    NotificationSeverity,
    StudyBlock,
    Task,
    utcnow,
)
from study_app.services.public_ids import (
    case_public_id,
    require_case_public_root,
    resolve_case_by_public_id,
    resolve_task_by_public_id,
    task_public_id,
)
from study_app.sqltypes import sql_attr


def _severity_rank_expression():
    return case(
        (sql_attr(AdminNotification.severity) == NotificationSeverity.CRITICAL.value, 0),
        (sql_attr(AdminNotification.severity) == NotificationSeverity.WARNING.value, 1),
        else_=2,
    )


def _admin_cases_query_path(params: dict[str, str | None]) -> str:
    query = urlencode({key: value for key, value in params.items() if value not in {None, ""}})
    return f"/admin/cases?{query}" if query else "/admin/cases"


def _admin_cases_action_params(
    *,
    admin_queue: str | None,
    block_id: UUID | str | None,
    case_id: UUID | str | None,
    mode: str | None,
    role: str | None,
    task_id: UUID | str | None,
    view: str,
) -> dict[str, str | None]:
    workspace = "planner" if mode == "preview" else "browse"
    canonical_mode = "preview" if workspace == "planner" else "live"
    requested_view = view if view in {"cases", "matrix", "rater", "task"} else "task"
    task_view = requested_view if requested_view in {"matrix", "rater", "task"} else "task"
    if workspace == "planner":
        canonical_view = task_view
    elif admin_queue is not None or task_id is not None:
        canonical_view = task_view
    else:
        canonical_view = requested_view
    block_scope = "block" if block_id is not None else "all"
    normalized_admin_queue = admin_queue if admin_queue in {"yes", "no"} else None
    normalized_role = role if role in {"A", "B", "C", "D"} else None
    canonical_admin_queue = (
        normalized_admin_queue
        if workspace == "browse" and canonical_view in {"matrix", "rater", "task"}
        else None
    )
    return {
        "workspace": workspace,
        "view": canonical_view,
        "mode": canonical_mode,
        "block_scope": block_scope,
        "block_id": str(block_id) if block_id is not None else None,
        "focus_case_id": str(case_id) if case_id is not None else None,
        "focus_task_id": str(task_id) if task_id is not None else None,
        "focus_role": normalized_role,
        "admin_queue": canonical_admin_queue,
        "plan_selection": "working_draft" if workspace == "planner" else None,
    }


def build_admin_cases_action_path(
    session: Session,
    *,
    block_id: UUID | str | None = None,
    case_id: UUID | str | None = None,
    task_id: UUID | str | None = None,
    role: str | None = None,
    mode: str | None = None,
    view: str = "task",
    admin_queue: str | None = None,
) -> str:
    task: Task | None = None
    case: Case | None = None
    block: StudyBlock | None = None

    def _coerce_uuid(value: UUID | str | None) -> UUID | None:
        if value is None:
            return None
        if isinstance(value, UUID):
            return value
        try:
            return UUID(str(value))
        except ValueError:
            return None

    if task_id is not None:
        task = resolve_task_by_public_id(session, str(task_id))
        if task is None:
            task = session.get(Task, _coerce_uuid(task_id))
        if task is not None:
            case = session.get(Case, task.case_id)
            if case is not None:
                case_id = case_id or case_public_id(case)
                task_id = task_public_id(task, case_root=require_case_public_root(case))
                role = role or str(task.role)

    if case_id is not None:
        case = resolve_case_by_public_id(session, str(case_id))
        if case is None:
            case = session.get(Case, _coerce_uuid(case_id))
        if case is not None:
            block_id = block_id or case.block_id
            case_id = case_public_id(case)

    if block_id is not None and mode is None:
        block = session.get(StudyBlock, _coerce_uuid(block_id))
        if block is not None and mode is None:
            mode = (
                "live"
                if str(block.phase) in {"phase_1_active", "phase_2_active", "complete"}
                else "preview"
            )

    return _admin_cases_query_path(
        _admin_cases_action_params(
            admin_queue=admin_queue,
            block_id=block_id,
            case_id=case_id,
            mode=mode,
            role=role,
            task_id=task_id,
            view=view,
        )
    )


def create_notification(
    session: Session,
    *,
    severity: NotificationSeverity,
    category: str,
    fingerprint: str | None = None,
    title: str,
    message: str,
    action_path: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    created_by_user_id: UUID | None = None,
) -> AdminNotification:
    now = utcnow()
    if fingerprint:
        existing = session.exec(
            select(AdminNotification)
            .where(
                AdminNotification.fingerprint == fingerprint,
                sql_attr(AdminNotification.dismissed_at).is_(None),
            )
            .order_by(desc(sql_attr(AdminNotification.last_occurred_at)))
        ).first()
        if existing is not None:
            existing.severity = severity
            existing.category = category
            existing.title = title
            existing.message = message
            existing.action_path = action_path
            existing.entity_type = entity_type
            existing.entity_id = entity_id
            existing.created_by_user_id = created_by_user_id
            existing.read_at = None
            existing.last_occurred_at = now
            existing.occurrence_count += 1
            existing.updated_at = now
            session.add(existing)
            return existing
    notification = AdminNotification(
        severity=severity,
        category=category,
        fingerprint=fingerprint,
        title=title,
        message=message,
        action_path=action_path,
        entity_type=entity_type,
        entity_id=entity_id,
        created_by_user_id=created_by_user_id,
        occurrence_count=1,
        last_occurred_at=now,
    )
    session.add(notification)
    return notification


def list_active_notifications(
    session: Session,
    *,
    include_read: bool = True,
    limit: int = 50,
) -> list[AdminNotification]:
    statement = (
        select(AdminNotification)
        .where(sql_attr(AdminNotification.dismissed_at).is_(None))
        .order_by(
            _severity_rank_expression(),
            sql_attr(AdminNotification.last_occurred_at).desc(),
            sql_attr(AdminNotification.created_at).desc(),
        )
        .limit(limit)
    )
    if not include_read:
        statement = statement.where(sql_attr(AdminNotification.read_at).is_(None))
    return list(session.exec(statement).all())


def unread_notification_count(session: Session) -> int:
    return len(list_active_notifications(session, include_read=False, limit=500))


def mark_notifications_read(
    session: Session,
    notifications: Iterable[AdminNotification],
) -> None:
    now = utcnow()
    for notification in notifications:
        if notification.read_at is None:
            notification.read_at = now
            session.add(notification)


def mark_notification_read(session: Session, notification: AdminNotification) -> None:
    mark_notifications_read(session, [notification])


def dismiss_notifications(
    session: Session,
    notifications: Iterable[AdminNotification],
) -> None:
    now = utcnow()
    for notification in notifications:
        notification.dismissed_at = now
        if notification.read_at is None:
            notification.read_at = notification.dismissed_at
        notification.updated_at = now
        session.add(notification)


def dismiss_notification(session: Session, notification: AdminNotification) -> None:
    dismiss_notifications(session, [notification])
