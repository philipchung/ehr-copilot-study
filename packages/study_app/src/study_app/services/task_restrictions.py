"""Task assignment restriction helpers."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from study_app.domain_errors import DomainBadRequestError, DomainConflictError, DomainNotFoundError
from study_app.models import (
    Case,
    StudyRole,
    Task,
    TaskAssignmentRestriction,
    TaskRestrictionReasonCode,
    TaskRestrictionSource,
    TaskRestrictionStatus,
    User,
)
from study_app.schemas_admin import AdminTaskRestrictionSummary
from study_app.schemas_admin_workspace import TaskRestrictionConflictPreview
from study_app.services.block_planner_shared import (
    _user_display_map,
    mutable_task_keys_for_case,
)
from study_app.services.public_ids import (
    case_identity_fields,
    resolve_case_by_public_id,
    task_identity_fields,
)
from study_app.services.secondary_workflow_lifecycle import (
    SecondaryRoleSlotKey,
    resolve_slot,
)
from study_app.services.secondary_workflow_lifecycle.admin_release_targets import (
    release_and_block_conflict_command_target,
)
from study_app.services.secondary_workflow_lifecycle.task_restriction_keys import (
    RESTRICTION_TASK_KEY_TO_ROLE,
    restriction_task_key_for_role,
)
from study_app.services.secondary_workflow_lifecycle.task_restriction_keys import (
    restriction_role_for_task_key as _restriction_role_for_task_key,
)
from study_app.services.secondary_workflow_lifecycle.task_restriction_queries import (
    active_task_restriction_map,
)
from study_app.services.study_clock import now as study_now
from study_app.sqltypes import sql_attr


def normalize_restriction_task_key(
    *,
    task_key: str | None = None,
    role: StudyRole | str | None = None,
) -> str:
    if task_key:
        normalized = str(task_key)
        if normalized not in RESTRICTION_TASK_KEY_TO_ROLE:
            raise DomainBadRequestError("Unsupported task restriction task_key.")
        return normalized
    if role is None:
        raise DomainBadRequestError("Task restriction task_key or role is required.")
    return restriction_task_key_for_role(role)


def restriction_role_for_task_key(task_key: str) -> StudyRole:
    return _restriction_role_for_task_key(task_key)


def list_task_restrictions(
    session: Session,
    *,
    case_uuid: UUID | None = None,
    task_key: str | None = None,
    role: StudyRole | str | None = None,
    status: TaskRestrictionStatus | None = None,
) -> list[TaskAssignmentRestriction]:
    statement = select(TaskAssignmentRestriction)
    if case_uuid is not None:
        statement = statement.where(sql_attr(TaskAssignmentRestriction.case_id) == case_uuid)
    normalized_task_key = (
        normalize_restriction_task_key(task_key=task_key, role=role)
        if (task_key is not None or role is not None)
        else None
    )
    if normalized_task_key is not None:
        statement = statement.where(
            sql_attr(TaskAssignmentRestriction.task_key) == normalized_task_key
        )
    if status is not None:
        statement = statement.where(sql_attr(TaskAssignmentRestriction.status) == status)
    return list(
        session.exec(
            statement.order_by(sql_attr(TaskAssignmentRestriction.created_at).desc())
        ).all()
    )


def active_task_restriction_user_ids(
    session: Session,
    *,
    case: Case,
    task_key: str,
) -> set[UUID]:
    restrictions = list_task_restrictions(
        session,
        case_uuid=case.id,
        task_key=task_key,
        status=TaskRestrictionStatus.ACTIVE,
    )
    return {restriction.restricted_user_id for restriction in restrictions}


def build_task_restriction_summaries(
    session: Session,
    *,
    restrictions: list[TaskAssignmentRestriction],
) -> list[AdminTaskRestrictionSummary]:
    if not restrictions:
        return []
    user_ids = {
        user_id
        for user_id in {
            *(restriction.restricted_user_id for restriction in restrictions),
            *(
                restriction.created_by_user_id
                for restriction in restrictions
                if restriction.created_by_user_id is not None
            ),
            *(
                restriction.resolved_by_user_id
                for restriction in restrictions
                if restriction.resolved_by_user_id is not None
            ),
        }
        if user_id is not None
    }
    user_by_id = _user_display_map(session, user_ids)
    summaries: list[AdminTaskRestrictionSummary] = []
    for restriction in restrictions:
        restricted_user = user_by_id.get(restriction.restricted_user_id)
        created_by = (
            user_by_id.get(restriction.created_by_user_id)
            if restriction.created_by_user_id
            else None
        )
        resolved_by = (
            user_by_id.get(restriction.resolved_by_user_id)
            if restriction.resolved_by_user_id
            else None
        )
        summaries.append(
            AdminTaskRestrictionSummary(
                id=restriction.id,
                case_uuid=restriction.case_id,
                block_id=restriction.block_id,
                role=restriction.role,
                task_key=restriction.task_key,
                restricted_user_id=restriction.restricted_user_id,
                restricted_display_name=restricted_user.display_name if restricted_user else None,
                restricted_username=restricted_user.username if restricted_user else None,
                status=restriction.status,
                source=restriction.source,
                reason_code=restriction.reason_code,
                reason_note=restriction.reason_note,
                created_by_user_id=restriction.created_by_user_id,
                created_by_display_name=created_by.display_name if created_by else None,
                created_at=restriction.created_at,
                resolved_by_user_id=restriction.resolved_by_user_id,
                resolved_by_display_name=resolved_by.display_name if resolved_by else None,
                resolved_at=restriction.resolved_at,
                resolution_note=restriction.resolution_note,
            )
        )
    return summaries


def restriction_conflict_preview(
    session: Session,
    *,
    case: Case,
    task_key: str | None = None,
    role: StudyRole | str | None = None,
    restricted_user_id: UUID,
) -> TaskRestrictionConflictPreview | None:
    normalized_task_key = normalize_restriction_task_key(task_key=task_key, role=role)
    normalized_role = restriction_role_for_task_key(normalized_task_key)
    task = session.exec(
        select(Task).where(
            sql_attr(Task.case_id) == case.id,
            sql_attr(Task.role) == normalized_role,
        )
    ).first()
    if task is None:
        return None

    facts = resolve_slot(
        session,
        SecondaryRoleSlotKey(case_id=case.id, role=normalized_role),
    )
    if facts.assignee_user_id != restricted_user_id:
        return None
    case_identity = case_identity_fields(session, case=case)
    task_identity = task_identity_fields(session, case=case, task=task)
    restricted_user = session.get(User, restricted_user_id)
    restricted_display_name = restricted_user.display_name if restricted_user is not None else None
    release_target = None
    try:
        release_target = release_and_block_conflict_command_target(
            session,
            task=task,
            restricted_user_id=restricted_user_id,
        )
    except DomainConflictError:
        release_target = None
    release_and_block_available = release_target is not None
    return TaskRestrictionConflictPreview(
        case_uuid=case.id,
        case_id=case_identity["case_id"],
        task_key=normalized_task_key,
        task_uuid=task.id,
        task_id=task_identity["task_id"],
        restricted_user_id=restricted_user_id,
        restricted_display_name=restricted_display_name,
        current_assignee_user_id=facts.assignee_user_id,
        current_assignee_display_name=restricted_display_name,
        current_assignment_decision_id=facts.current_assignment_id,
        release_target=release_target,
        choices=(
            ["block_only", "release_and_block", "cancel"]
            if release_and_block_available
            else ["block_only", "cancel"]
        ),
        detail=(
            f"{restricted_display_name or 'This rater'} is currently assigned to the live task. "
            "Choose whether to block only future recomputes or release the live task and "
            "block this evaluator."
        ),
    )


def create_task_restriction(
    session: Session,
    *,
    case: Case,
    task_key: str | None = None,
    role: StudyRole | str | None = None,
    restricted_user_id: UUID,
    actor_user_id: UUID | None,
    source: TaskRestrictionSource,
    reason_note: str,
    reason_code: TaskRestrictionReasonCode = TaskRestrictionReasonCode.OTHER,
) -> TaskAssignmentRestriction:
    normalized_task_key = normalize_restriction_task_key(task_key=task_key, role=role)
    normalized_role = restriction_role_for_task_key(normalized_task_key)
    has_existing_task = (
        session.exec(
            select(Task.id).where(
                sql_attr(Task.case_id) == case.id,
                sql_attr(Task.role) == normalized_role,
            )
        ).first()
        is not None
    )
    if normalized_task_key not in mutable_task_keys_for_case(case) and not has_existing_task:
        raise DomainConflictError("Task restriction is not applicable for this case.")
    restricted_user = session.get(User, restricted_user_id)
    if restricted_user is None:
        raise DomainNotFoundError("Restricted user not found.")
    existing = session.exec(
        select(TaskAssignmentRestriction).where(
            sql_attr(TaskAssignmentRestriction.case_id) == case.id,
            sql_attr(TaskAssignmentRestriction.task_key) == normalized_task_key,
            sql_attr(TaskAssignmentRestriction.restricted_user_id) == restricted_user_id,
            sql_attr(TaskAssignmentRestriction.status) == TaskRestrictionStatus.ACTIVE,
        )
    ).first()
    if existing is not None:
        return existing
    restriction = TaskAssignmentRestriction(
        case_id=case.id,
        block_id=case.block_id,
        role=normalized_role,
        task_key=normalized_task_key,
        restricted_user_id=restricted_user.id,
        status=TaskRestrictionStatus.ACTIVE,
        source=source,
        reason_code=reason_code,
        reason_note=reason_note,
        created_by_user_id=actor_user_id,
    )
    try:
        with session.begin_nested():
            session.add(restriction)
            session.flush()
    except IntegrityError:
        existing = session.exec(
            select(TaskAssignmentRestriction).where(
                sql_attr(TaskAssignmentRestriction.case_id) == case.id,
                sql_attr(TaskAssignmentRestriction.task_key) == normalized_task_key,
                sql_attr(TaskAssignmentRestriction.restricted_user_id) == restricted_user_id,
                sql_attr(TaskAssignmentRestriction.status) == TaskRestrictionStatus.ACTIVE,
            )
        ).first()
        if existing is None:
            raise
        return existing
    return restriction


def resolve_task_restriction(
    session: Session,
    *,
    restriction_id: UUID,
    actor_user_id: UUID | None,
    resolution_note: str = "",
) -> TaskAssignmentRestriction:
    restriction = session.get(TaskAssignmentRestriction, restriction_id)
    if restriction is None:
        raise DomainNotFoundError("Task restriction not found.")
    if restriction.status != TaskRestrictionStatus.ACTIVE:
        raise DomainConflictError("Only active task restrictions may be resolved.")
    restriction.status = TaskRestrictionStatus.RESOLVED
    restriction.resolved_by_user_id = actor_user_id
    restriction.resolved_at = study_now(session)
    restriction.resolution_note = resolution_note
    restriction.updated_at = restriction.resolved_at
    session.add(restriction)
    session.flush()
    return restriction


def resolve_case_by_uuid_or_public_id(session: Session, *, case_identifier: UUID | str) -> Case:
    if isinstance(case_identifier, UUID):
        case = session.get(Case, case_identifier)
    else:
        try:
            case = session.get(Case, UUID(str(case_identifier)))
        except ValueError:
            case = resolve_case_by_public_id(session, str(case_identifier))
    if case is None:
        raise DomainNotFoundError("Case not found.")
    return case


__all__ = [
    "active_task_restriction_map",
    "active_task_restriction_user_ids",
    "build_task_restriction_summaries",
    "create_task_restriction",
    "list_task_restrictions",
    "normalize_restriction_task_key",
    "restriction_conflict_preview",
    "resolve_case_by_uuid_or_public_id",
    "resolve_task_restriction",
    "restriction_role_for_task_key",
    "restriction_task_key_for_role",
]
