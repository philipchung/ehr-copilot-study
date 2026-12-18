"""Shared assignment-planning eligibility and counter helpers."""

from __future__ import annotations

from collections import Counter
from uuid import UUID

from sqlalchemy import func
from sqlmodel import Session, select
from study_app.auth.policies import has_user_role
from study_app.db import stable_advisory_lock_key
from study_app.models import (
    AssignmentDecision,
    AssignmentOwnershipEndReason,
    Case,
    StudyRole,
    User,
    UserRole,
    UserRoleEligibility,
)
from study_app.sqltypes import sql_attr

ASSIGNMENT_ROLE_LOCK_NAMESPACE = "assignment-role-lock"
PLANNER_COUNTABLE_OWNERSHIP_END_REASONS = frozenset(
    {
        AssignmentOwnershipEndReason.SUBMITTED,
        AssignmentOwnershipEndReason.LOCKED,
    }
)


def _role_lock_key(block_id: UUID, role: StudyRole) -> int:
    return stable_advisory_lock_key(ASSIGNMENT_ROLE_LOCK_NAMESPACE, block_id, role.value)


def _eligible_users(
    session: Session, _role: StudyRole, *, excluded_user_ids: set[UUID]
) -> list[User]:
    eligibility_rows = session.exec(select(UserRoleEligibility)).all()
    ids: list[UUID] = []
    for row in eligibility_rows:
        if row.active_secondary_review_pool:
            ids.append(row.user_id)
    if not ids:
        return []
    users = list(
        session.exec(
            select(User).where(
                sql_attr(User.id).in_(ids),
                sql_attr(User.is_active).is_(True),
            )
        ).all()
    )
    return [
        user
        for user in users
        if user.id not in excluded_user_ids and has_user_role(session, user.id, UserRole.RATER)
    ]


def assignment_counts_toward_planner_exposure(assignment: AssignmentDecision) -> bool:
    if assignment.ownership_ended_at is None:
        return True
    try:
        end_reason = AssignmentOwnershipEndReason(str(assignment.ownership_end_reason))
    except (TypeError, ValueError):
        return False
    return end_reason in PLANNER_COUNTABLE_OWNERSHIP_END_REASONS


def planner_assignment_ledger_updated_at(session: Session):
    return session.exec(select(func.max(AssignmentDecision.updated_at))).one()


def planner_countable_assignment_count(session: Session) -> int:
    return sum(
        1
        for row in session.exec(select(AssignmentDecision)).all()
        if assignment_counts_toward_planner_exposure(row)
    )


def _planner_assignment_rows(session: Session, role: StudyRole) -> list[AssignmentDecision]:
    return [
        row
        for row in session.exec(
            select(AssignmentDecision).where(AssignmentDecision.role == role)
        ).all()
        if StudyRole(str(row.role)) == role
        if assignment_counts_toward_planner_exposure(row)
    ]


def _planner_workload_counts(session: Session, role: StudyRole) -> Counter[UUID]:
    counts: Counter[UUID] = Counter()
    for row in _planner_assignment_rows(session, role):
        counts[row.assigned_user_id] += 1
    return counts


def _planner_dyad_counts(session: Session, role: StudyRole) -> Counter[tuple[UUID, UUID]]:
    counts: Counter[tuple[UUID, UUID]] = Counter()
    for row in _planner_assignment_rows(session, role):
        case = session.get(Case, row.case_id)
        if case is None:
            continue
        counts[(case.anes_a_user_id, row.assigned_user_id)] += 1
    return counts


def _planner_specialty_counts(session: Session, role: StudyRole) -> Counter[tuple[UUID, str]]:
    counts: Counter[tuple[UUID, str]] = Counter()
    for row in _planner_assignment_rows(session, role):
        case = session.get(Case, row.case_id)
        if case is None:
            continue
        counts[(row.assigned_user_id, case.surgical_specialty)] += 1
    return counts
