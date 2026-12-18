"""Task restriction read helpers used by secondary workflow lifecycle surfaces."""

from __future__ import annotations

from uuid import UUID

from sqlmodel import Session, select
from study_app.models import TaskAssignmentRestriction, TaskRestrictionStatus
from study_app.sqltypes import sql_attr


def active_task_restriction_map(
    session: Session,
    *,
    case_ids: set[UUID],
) -> dict[tuple[UUID, str], list[TaskAssignmentRestriction]]:
    if not case_ids:
        return {}
    restrictions = list(
        session.exec(
            select(TaskAssignmentRestriction).where(
                sql_attr(TaskAssignmentRestriction.case_id).in_(case_ids),
                sql_attr(TaskAssignmentRestriction.status) == TaskRestrictionStatus.ACTIVE,
            )
        ).all()
    )
    grouped: dict[tuple[UUID, str], list[TaskAssignmentRestriction]] = {}
    for restriction in restrictions:
        grouped.setdefault((restriction.case_id, restriction.task_key), []).append(restriction)
    return dict(grouped)


__all__ = ["active_task_restriction_map"]
