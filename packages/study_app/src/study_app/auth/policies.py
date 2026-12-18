"""Shared authz helpers for route-level entity access."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import desc
from sqlmodel import Session, select
from study_app.auth.session_service import AuthContext, load_user_roles
from study_app.models import Case, StudyRole, Task, UserRole
from study_app.services.public_ids import (
    resolve_case_by_public_id,
    resolve_task_by_public_id,
)
from study_app.sqltypes import sql_attr


def require_any_role(context: AuthContext, *roles: UserRole) -> AuthContext:
    if not any(role in context.roles for role in roles):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return context


def has_role(context: AuthContext, role: UserRole) -> bool:
    return role in context.roles


def has_user_role(session: Session, user_id: UUID, role: UserRole) -> bool:
    return role in load_user_roles(session, user_id)


def get_case_or_404(session: Session, public_case_id: str) -> Case:
    case = resolve_case_by_public_id(session, public_case_id)
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")
    return case


def get_task_or_404(session: Session, public_task_id: str) -> Task:
    task = resolve_task_by_public_id(session, public_task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return task


def get_case_for_write_or_404(
    session: Session,
    public_case_id: str,
    *,
    context: AuthContext,
) -> Case:
    case = resolve_case_by_public_id(session, public_case_id)
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")
    if has_role(context, UserRole.ADMIN) or case.anes_a_user_id == context.user.id:
        return case
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")


def get_case_for_read_or_404(
    session: Session,
    public_case_id: str,
    *,
    context: AuthContext,
) -> Case:
    case = resolve_case_by_public_id(session, public_case_id)
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")
    if can_access_case(session, case_id=case.id, context=context):
        return case
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")


def get_case_for_participant_management_or_404(
    session: Session,
    public_case_id: str,
    *,
    context: AuthContext,
) -> Case:
    case = resolve_case_by_public_id(session, public_case_id)
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")
    if has_role(context, UserRole.ADMIN) or case.anes_a_user_id == context.user.id:
        return case
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found")


def get_task_for_write_or_404(
    session: Session,
    public_task_id: str,
    *,
    context: AuthContext,
) -> Task:
    task = resolve_task_by_public_id(session, public_task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if has_role(context, UserRole.ADMIN) or task.assignee_user_id == context.user.id:
        return task
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")


def get_task_for_read_or_404(
    session: Session,
    public_task_id: str,
    *,
    context: AuthContext,
) -> Task:
    task = resolve_task_by_public_id(session, public_task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if has_role(context, UserRole.ADMIN) or task.assignee_user_id == context.user.id:
        return task
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")


def ensure_task_access(context: AuthContext, *, task: Task) -> Task:
    if task.assignee_user_id != context.user.id and not has_role(context, UserRole.ADMIN):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return task


def can_access_case(session: Session, *, case_id: UUID, context: AuthContext) -> bool:
    if has_role(context, UserRole.ADMIN):
        return True
    if session.exec(
        select(Case).where(Case.id == case_id, Case.anes_a_user_id == context.user.id)
    ).first():
        return True
    return (
        session.exec(
            select(Task).where(Task.case_id == case_id, Task.assignee_user_id == context.user.id)
        ).first()
        is not None
    )


def ensure_case_access(session: Session, *, case: Case, context: AuthContext) -> Case:
    if not can_access_case(session, case_id=case.id, context=context):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return case


def ensure_case_participant_management(context: AuthContext, *, case: Case) -> Case:
    if not (has_role(context, UserRole.ADMIN) or case.anes_a_user_id == context.user.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return case


def viewer_case_role(
    session: Session,
    *,
    case: Case,
    context: AuthContext,
) -> StudyRole | None:
    if case.anes_a_user_id == context.user.id:
        return StudyRole.A
    assignment = session.exec(
        select(Task)
        .where(Task.case_id == case.id, Task.assignee_user_id == context.user.id)
        .order_by(desc(sql_attr(Task.updated_at)))
    ).first()
    if assignment is None:
        return None
    return StudyRole(str(assignment.role))
