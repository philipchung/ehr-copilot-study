"""Case participant eligibility and upsert helpers."""

from __future__ import annotations

from uuid import UUID

from sqlmodel import Session, select
from study_app.auth.policies import has_user_role
from study_app.models import (
    Case,
    CaseEventType,
    CaseParticipant,
    SystemEventType,
    User,
    UserRole,
    UserRoleLink,
)
from study_app.services.events import log_case_event, log_system_event
from study_app.services.study_clock import now as study_now
from study_app.sqltypes import sql_attr


class MissingCaseParticipantUsersError(ValueError):
    def __init__(self, missing_user_ids: tuple[UUID, ...]) -> None:
        self.missing_user_ids = missing_user_ids
        detail = "Case participant users not found: " + ", ".join(
            str(user_id) for user_id in missing_user_ids
        )
        super().__init__(detail)


class IneligibleCaseParticipantUsersError(ValueError):
    def __init__(self, user_ids: tuple[UUID, ...]) -> None:
        self.user_ids = user_ids
        detail = (
            "Only active study raters may be added as anesthetists on case. Invalid user IDs: "
            + ", ".join(str(user_id) for user_id in user_ids)
        )
        super().__init__(detail)


def _active_participant_statement(case_id: UUID):
    return select(CaseParticipant).where(
        CaseParticipant.case_id == case_id,
        sql_attr(CaseParticipant.removed_at).is_(None),
    )


def list_active_case_participants(session: Session, *, case_id: UUID) -> list[CaseParticipant]:
    return list(session.exec(_active_participant_statement(case_id)).all())


def active_case_participant_user_ids(session: Session, *, case_id: UUID) -> set[UUID]:
    return {row.user_id for row in list_active_case_participants(session, case_id=case_id)}


def _normalized_case_participant_user_ids(
    *,
    participant_user_ids: list[UUID] | None,
    actor_user_id: UUID | None,
) -> list[UUID]:
    ordered_ids: list[UUID] = []
    seen_ids: set[UUID] = set()
    for candidate in participant_user_ids or []:
        if actor_user_id is not None and candidate == actor_user_id:
            continue
        if candidate in seen_ids:
            continue
        seen_ids.add(candidate)
        ordered_ids.append(candidate)
    return ordered_ids


def _ensure_case_participant_users_eligible(
    session: Session,
    *,
    users_by_id: dict[UUID, User],
    ordered_user_ids: list[UUID],
) -> list[User]:
    missing_user_ids = [user_id for user_id in ordered_user_ids if user_id not in users_by_id]
    if missing_user_ids:
        raise MissingCaseParticipantUsersError(tuple(missing_user_ids))
    if not ordered_user_ids:
        return []
    rater_user_ids = {
        user_id
        for user_id in session.exec(
            select(UserRoleLink.user_id).where(
                sql_attr(UserRoleLink.user_id).in_(ordered_user_ids),
                UserRoleLink.role == UserRole.RATER,
            )
        ).all()
    }
    ineligible_user_ids = [
        user_id
        for user_id in ordered_user_ids
        if users_by_id[user_id].is_active is False or user_id not in rater_user_ids
    ]
    if ineligible_user_ids:
        raise IneligibleCaseParticipantUsersError(tuple(ineligible_user_ids))
    return [users_by_id[user_id] for user_id in ordered_user_ids]


def resolve_case_participant_users(
    session: Session,
    *,
    participant_user_ids: list[UUID] | None,
    actor_user_id: UUID | None,
) -> list[User]:
    ordered_user_ids = _normalized_case_participant_user_ids(
        participant_user_ids=participant_user_ids,
        actor_user_id=actor_user_id,
    )
    if not ordered_user_ids:
        return []
    users_by_id = {
        user.id: user
        for user in session.exec(select(User).where(sql_attr(User.id).in_(ordered_user_ids))).all()
    }
    return _ensure_case_participant_users_eligible(
        session,
        users_by_id=users_by_id,
        ordered_user_ids=ordered_user_ids,
    )


def ensure_case_participant_user_eligible(session: Session, *, participant_user: User) -> None:
    if participant_user.is_active is False or not has_user_role(
        session,
        participant_user.id,
        UserRole.RATER,
    ):
        raise IneligibleCaseParticipantUsersError((participant_user.id,))


def upsert_case_participant_record(
    session: Session,
    *,
    case: Case,
    participant_user: User,
    actor: User,
) -> tuple[CaseParticipant, bool]:
    ensure_case_participant_user_eligible(session, participant_user=participant_user)
    existing = session.exec(
        select(CaseParticipant).where(
            CaseParticipant.case_id == case.id,
            CaseParticipant.user_id == participant_user.id,
        )
    ).first()
    now = study_now(session)
    created_or_reactivated = False
    if existing is None:
        existing = CaseParticipant(
            created_at=now,
            updated_at=now,
            case_id=case.id,
            user_id=participant_user.id,
            added_by_user_id=actor.id,
            added_at=now,
        )
        created_or_reactivated = True
    elif existing.removed_at is not None:
        existing.removed_at = None
        existing.removed_by_user_id = None
        existing.removal_reason = None
        existing.added_by_user_id = actor.id
        existing.added_at = now
        existing.updated_at = now
        created_or_reactivated = True
    else:
        return existing, False
    session.add(existing)
    log_case_event(
        session,
        case_id=case.id,
        event_type=CaseEventType.PARTICIPANT_ADDED,
        actor_user_id=actor.id,
        payload={"participant_user_id": str(participant_user.id)},
        occurred_at=now,
    )
    log_system_event(
        session,
        event_type=SystemEventType.CASE_PARTICIPANT_UPDATED,
        actor_user_id=actor.id,
        case_id=case.id,
        block_id=case.block_id,
        payload={"action": "added", "participant_user_id": str(participant_user.id)},
        occurred_at=now,
    )
    case.updated_at = now
    session.add(case)
    return existing, created_or_reactivated
