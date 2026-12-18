"""Persisted query summary helpers for secondary workflow lifecycle slots."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID

from sqlalchemy import and_, delete, event, false, func, literal, or_, union_all
from sqlalchemy import select as sa_select
from sqlmodel import Session, select
from study_app.db import advisory_lock, stable_advisory_lock_key
from study_app.models import (
    AdminTaskActionStatus,
    AssignmentDecision,
    Case,
    ReviewerAssignmentConcern,
    SecondaryWorkflowQuerySummary,
    StudyRole,
    SystemEvent,
    SystemEventType,
    Task,
    TaskWorkArtifact,
)
from study_app.services.study_clock import now as study_now
from study_app.sqltypes import sql_attr

from .keys import SECONDARY_ROLES, SecondaryRoleSlotKey
from .query_projection import (
    SecondaryRoleSlotQueryProjection,
    normalize_admin_action_filter,
)
from .query_provider import (
    SecondaryWorkflowQueryProjectionBatch,
    resolve_admin_query_projections_for_keys,
)

SUMMARY_SCHEMA_VERSION = 1
REPAIR_TASK_ID_CHUNK_SIZE = 500
_REFRESH_IN_PROGRESS_SESSION_KEY = "secondary_workflow_query_summary_refresh_in_progress"
_INVALIDATE_TASK_IDS_SESSION_KEY = "secondary_workflow_query_summary_invalidate_task_ids"
_INVALIDATE_KEYS_SESSION_KEY = "secondary_workflow_query_summary_invalidate_keys"
_SUMMARY_REFRESH_LOCK_KEY = stable_advisory_lock_key("secondary_workflow_query_summary_refresh")


@dataclass(frozen=True, slots=True)
class SecondaryWorkflowCaseActionRollup:
    needs_reassignment_case_ids: object
    assignment_concern_escalated_case_ids: object
    task_protocol_deviation_case_ids: object
    case_level_protocol_deviation_case_ids: object
    protocol_deviation_case_ids: object
    lifecycle_issue_case_ids: object
    action_required_case_ids: object


@dataclass(frozen=True, slots=True)
class SecondaryWorkflowTaskActionRollup:
    needs_reassignment_task_ids: object
    assignment_concern_escalated_task_ids: object
    protocol_deviation_task_ids: object
    lifecycle_issue_task_ids: object
    action_required_task_ids: object


def task_admin_action_status_from_query_summary(
    summary: SecondaryWorkflowQuerySummary | None,
) -> AdminTaskActionStatus:
    if summary is None:
        return AdminTaskActionStatus.NONE
    if summary.public_admin_action_status == AdminTaskActionStatus.NEEDS_REASSIGNMENT.value:
        return AdminTaskActionStatus.NEEDS_REASSIGNMENT
    if (
        summary.public_admin_action_status
        == AdminTaskActionStatus.ASSIGNMENT_CONCERN_ESCALATED.value
    ):
        return AdminTaskActionStatus.ASSIGNMENT_CONCERN_ESCALATED
    if summary.public_admin_action_status == AdminTaskActionStatus.PROTOCOL_DEVIATION.value:
        return AdminTaskActionStatus.PROTOCOL_DEVIATION
    return AdminTaskActionStatus.NONE


def task_needs_admin_action_from_query_summary(
    summary: SecondaryWorkflowQuerySummary | None,
) -> bool:
    if summary is None:
        return False
    return bool(
        summary.has_visible_needs_reassignment
        or summary.has_visible_assignment_concern_escalated
        or summary.has_visible_protocol_deviation
    )


def refresh_secondary_workflow_query_summary_for_keys(
    session: Session,
    keys: Iterable[SecondaryRoleSlotKey],
    *,
    include_protocol_deviations: bool = True,
) -> SecondaryWorkflowQueryProjectionBatch:
    deduped_keys: list[SecondaryRoleSlotKey] = []
    seen_keys: set[SecondaryRoleSlotKey] = set()
    for key in keys:
        if key.role not in SECONDARY_ROLES or key in seen_keys:
            continue
        seen_keys.add(key)
        deduped_keys.append(key)
    requested_keys = tuple(deduped_keys)
    if not requested_keys:
        return SecondaryWorkflowQueryProjectionBatch(
            slots={},
            case_level_protocol_case_ids=frozenset(),
        )

    with advisory_lock(session, _SUMMARY_REFRESH_LOCK_KEY):
        return _with_summary_refresh_in_progress(
            session,
            lambda: _refresh_secondary_workflow_query_summary_for_keys(
                session,
                requested_keys,
                include_protocol_deviations=include_protocol_deviations,
            ),
        )


def _refresh_secondary_workflow_query_summary_for_keys(
    session: Session,
    requested_keys: tuple[SecondaryRoleSlotKey, ...],
    *,
    include_protocol_deviations: bool,
) -> SecondaryWorkflowQueryProjectionBatch:
    _delete_summary_rows_for_keys(session, requested_keys)
    batch = resolve_admin_query_projections_for_keys(
        session,
        requested_keys,
        include_protocol_deviations=include_protocol_deviations,
    )
    persisted_task_ids = tuple(
        projection.task_uuid
        for projection in batch.slots.values()
        if projection.task_uuid is not None
    )
    source_updated_at = _max_source_timestamp_for_task_ids(session, persisted_task_ids)
    refreshed_at = max(
        timestamp for timestamp in (study_now(session), source_updated_at) if timestamp is not None
    )
    for key in requested_keys:
        projection = batch.slots.get(key)
        if projection is None or not _should_persist_summary_row(projection):
            continue
        session.add(_summary_row_from_projection(projection, refreshed_at=refreshed_at))
    session.flush()
    return batch


def refresh_secondary_workflow_query_summary_for_cases(
    session: Session,
    case_ids: Iterable[UUID],
    *,
    roles: Iterable[StudyRole] = SECONDARY_ROLES,
    include_protocol_deviations: bool = True,
) -> SecondaryWorkflowQueryProjectionBatch:
    requested_roles = tuple(role for role in roles if role in SECONDARY_ROLES)
    requested_case_ids = tuple(case_ids)
    return refresh_secondary_workflow_query_summary_for_keys(
        session,
        (
            SecondaryRoleSlotKey(case_id=case_id, role=role)
            for case_id in requested_case_ids
            for role in requested_roles
        ),
        include_protocol_deviations=include_protocol_deviations,
    )


def refresh_secondary_workflow_query_summary_for_tasks(
    session: Session,
    task_ids: Iterable[UUID],
    *,
    include_protocol_deviations: bool = True,
) -> SecondaryWorkflowQueryProjectionBatch:
    requested_task_ids = tuple(task_ids)
    if not requested_task_ids:
        return SecondaryWorkflowQueryProjectionBatch(
            slots={},
            case_level_protocol_case_ids=frozenset(),
        )
    _delete_summary_rows_for_task_ids(session, requested_task_ids)
    task_keys = tuple(
        SecondaryRoleSlotKey(case_id=case_id, role=StudyRole(str(role)))
        for case_id, role in session.exec(
            select(Task.case_id, Task.role).where(
                sql_attr(Task.id).in_(requested_task_ids),
                sql_attr(Task.role).in_(SECONDARY_ROLES),
            )
        ).all()
    )
    return refresh_secondary_workflow_query_summary_for_keys(
        session,
        task_keys,
        include_protocol_deviations=include_protocol_deviations,
    )


def repair_secondary_workflow_query_summary_for_tasks_if_needed(
    session: Session,
    task_ids: Iterable[UUID],
    *,
    limit: int,
    include_protocol_deviations: bool = True,
) -> tuple[UUID, ...]:
    if limit <= 0:
        return ()

    requested_task_ids: list[UUID] = []
    seen_task_ids: set[UUID] = set()
    for task_id in task_ids:
        if task_id in seen_task_ids:
            continue
        seen_task_ids.add(task_id)
        requested_task_ids.append(task_id)
    if not requested_task_ids:
        return ()

    current_task_ids = {
        task_id
        for task_id in session.exec(
            select(SecondaryWorkflowQuerySummary.task_uuid).where(
                *_fresh_summary_predicates_for_task_id(
                    task_id_column=sql_attr(SecondaryWorkflowQuerySummary.task_uuid),
                    refreshed_at_column=sql_attr(SecondaryWorkflowQuerySummary.refreshed_at),
                ),
                sql_attr(SecondaryWorkflowQuerySummary.task_uuid).in_(requested_task_ids),
            )
        ).all()
        if task_id is not None
    }
    repair_task_ids = tuple(
        task_id for task_id in requested_task_ids if task_id not in current_task_ids
    )[:limit]
    if not repair_task_ids:
        return ()
    refresh_secondary_workflow_query_summary_for_tasks(
        session,
        repair_task_ids,
        include_protocol_deviations=include_protocol_deviations,
    )
    return repair_task_ids


def repair_secondary_workflow_query_summary_for_task_id_statement_if_needed(
    session: Session,
    task_id_statement,
    *,
    limit: int | None = None,
    include_protocol_deviations: bool = True,
    chunk_size: int = REPAIR_TASK_ID_CHUNK_SIZE,
) -> tuple[UUID, ...]:
    if limit is not None and limit <= 0:
        return ()
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")

    repaired_task_ids: list[UUID] = []
    remaining_limit = limit
    while remaining_limit is None or remaining_limit > 0:
        batch_limit = chunk_size if remaining_limit is None else min(chunk_size, remaining_limit)
        candidate_task_ids = _stale_or_missing_task_ids_from_statement(
            session,
            task_id_statement,
            limit=batch_limit,
        )
        if not candidate_task_ids:
            break
        repaired_batch = repair_secondary_workflow_query_summary_for_tasks_if_needed(
            session,
            candidate_task_ids,
            limit=len(candidate_task_ids),
            include_protocol_deviations=include_protocol_deviations,
        )
        if not repaired_batch:
            break
        repaired_task_ids.extend(repaired_batch)
        if remaining_limit is not None:
            remaining_limit -= len(repaired_batch)
    return tuple(repaired_task_ids)


def rebuild_secondary_workflow_query_summary(
    session: Session,
    *,
    case_ids: Iterable[UUID] | None = None,
    chunk_size: int = 500,
) -> int:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")

    if case_ids is None:
        session.exec(delete(SecondaryWorkflowQuerySummary))
        key_rows = tuple(
            session.exec(
                select(Task.case_id, Task.role)
                .where(sql_attr(Task.role).in_(SECONDARY_ROLES))
                .distinct()
                .order_by(sql_attr(Task.case_id), sql_attr(Task.role))
            ).all()
        )
    else:
        requested_case_ids = tuple(case_ids)
        if requested_case_ids:
            session.exec(
                delete(SecondaryWorkflowQuerySummary).where(
                    sql_attr(SecondaryWorkflowQuerySummary.case_id).in_(requested_case_ids)
                )
            )
        key_rows = tuple(
            (case_id, role) for case_id in requested_case_ids for role in SECONDARY_ROLES
        )
    keys = tuple(
        SecondaryRoleSlotKey(case_id=case_id, role=StudyRole(str(role)))
        for case_id, role in key_rows
    )
    attempted_key_count = 0
    for offset in range(0, len(keys), chunk_size):
        batch_keys = keys[offset : offset + chunk_size]
        refresh_secondary_workflow_query_summary_for_keys(session, batch_keys)
        attempted_key_count += len(batch_keys)
    return attempted_key_count


def select_secondary_workflow_query_summary(
    *,
    case_ids: Iterable[UUID] | None = None,
    task_ids: Iterable[UUID] | None = None,
    roles: Iterable[StudyRole] = SECONDARY_ROLES,
    public_admin_action_statuses: Iterable[str] | None = None,
):
    statement = select(SecondaryWorkflowQuerySummary).where(
        *_current_summary_predicates(),
        sql_attr(SecondaryWorkflowQuerySummary.role).in_(
            tuple(role for role in roles if role in SECONDARY_ROLES)
        ),
    )
    if case_ids is not None:
        requested_case_ids = tuple(case_ids)
        if not requested_case_ids:
            return statement.where(False)
        statement = statement.where(
            sql_attr(SecondaryWorkflowQuerySummary.case_id).in_(requested_case_ids)
        )
    if task_ids is not None:
        requested_task_ids = tuple(task_ids)
        if not requested_task_ids:
            return statement.where(False)
        statement = statement.where(
            sql_attr(SecondaryWorkflowQuerySummary.task_uuid).in_(requested_task_ids)
        )
    if public_admin_action_statuses is not None:
        requested_statuses = tuple(public_admin_action_statuses)
        if not requested_statuses:
            return statement.where(False)
        statement = statement.where(
            sql_attr(SecondaryWorkflowQuerySummary.public_admin_action_status).in_(
                requested_statuses
            )
        )
    return statement


def roll_up_secondary_workflow_case_actions(
    *,
    include_case_level_protocol_deviations: bool = True,
    include_lifecycle_issue: bool = False,
) -> SecondaryWorkflowCaseActionRollup:
    """Build case-action rollups from already-current summary rows.

    Broad readers should call a repair helper for their candidate task scope before using
    this raw rollup helper. This function intentionally stays SQL-only and never invokes
    the canonical lifecycle resolver.
    """
    needs_reassignment_case_ids = _summary_case_ids_subquery(
        "needs_reassignment_case_ids",
        sql_attr(SecondaryWorkflowQuerySummary.has_visible_needs_reassignment).is_(True),
    )
    assignment_concern_escalated_case_ids = _summary_case_ids_subquery(
        "assignment_concern_escalated_case_ids",
        sql_attr(SecondaryWorkflowQuerySummary.has_visible_assignment_concern_escalated).is_(True),
    )
    task_protocol_deviation_case_ids = _summary_case_ids_subquery(
        "task_protocol_deviation_case_ids",
        sql_attr(SecondaryWorkflowQuerySummary.has_visible_protocol_deviation).is_(True),
    )
    case_level_protocol_deviation_case_ids = (
        _case_level_protocol_case_ids_subquery()
        if include_case_level_protocol_deviations
        else _empty_case_ids_subquery("case_level_protocol_deviation_case_ids")
    )
    protocol_deviation_case_ids = _distinct_case_ids_subquery(
        "protocol_deviation_case_ids",
        _case_id_select(task_protocol_deviation_case_ids),
        *(
            (_case_id_select(case_level_protocol_deviation_case_ids),)
            if include_case_level_protocol_deviations
            else ()
        ),
    )
    lifecycle_issue_case_ids = (
        _summary_case_ids_subquery(
            "lifecycle_issue_case_ids",
            sql_attr(SecondaryWorkflowQuerySummary.has_visible_lifecycle_issue).is_(True),
        )
        if include_lifecycle_issue
        else _empty_case_ids_subquery("lifecycle_issue_case_ids")
    )
    action_required_case_ids = _distinct_case_ids_subquery(
        "action_required_case_ids",
        _case_id_select(needs_reassignment_case_ids),
        _case_id_select(assignment_concern_escalated_case_ids),
        _case_id_select(protocol_deviation_case_ids),
        _case_id_select(lifecycle_issue_case_ids),
    )
    return SecondaryWorkflowCaseActionRollup(
        needs_reassignment_case_ids=needs_reassignment_case_ids,
        assignment_concern_escalated_case_ids=assignment_concern_escalated_case_ids,
        task_protocol_deviation_case_ids=task_protocol_deviation_case_ids,
        case_level_protocol_deviation_case_ids=case_level_protocol_deviation_case_ids,
        protocol_deviation_case_ids=protocol_deviation_case_ids,
        lifecycle_issue_case_ids=lifecycle_issue_case_ids,
        action_required_case_ids=action_required_case_ids,
    )


def roll_up_secondary_workflow_task_actions(
    *,
    roles: Iterable[StudyRole] = SECONDARY_ROLES,
    include_lifecycle_issue: bool = False,
) -> SecondaryWorkflowTaskActionRollup:
    """Build task-action rollups from already-current summary rows.

    Broad readers should repair their candidate task scope first, then use this raw
    rollup helper for SQL filtering/counting.
    """
    role_values = tuple(role for role in roles if role in SECONDARY_ROLES)
    needs_reassignment_task_ids = _summary_task_ids_subquery(
        "needs_reassignment_task_ids",
        sql_attr(SecondaryWorkflowQuerySummary.has_visible_needs_reassignment).is_(True),
        role_values=role_values,
    )
    assignment_concern_escalated_task_ids = _summary_task_ids_subquery(
        "assignment_concern_escalated_task_ids",
        sql_attr(SecondaryWorkflowQuerySummary.has_visible_assignment_concern_escalated).is_(True),
        role_values=role_values,
    )
    protocol_deviation_task_ids = _summary_task_ids_subquery(
        "protocol_deviation_task_ids",
        sql_attr(SecondaryWorkflowQuerySummary.has_visible_protocol_deviation).is_(True),
        role_values=role_values,
    )
    lifecycle_issue_task_ids = (
        _summary_task_ids_subquery(
            "lifecycle_issue_task_ids",
            sql_attr(SecondaryWorkflowQuerySummary.has_visible_lifecycle_issue).is_(True),
            role_values=role_values,
        )
        if include_lifecycle_issue
        else _empty_task_ids_subquery("lifecycle_issue_task_ids")
    )
    action_required_task_ids = _distinct_task_ids_subquery(
        "action_required_task_ids",
        _task_id_select(needs_reassignment_task_ids),
        _task_id_select(assignment_concern_escalated_task_ids),
        _task_id_select(protocol_deviation_task_ids),
        _task_id_select(lifecycle_issue_task_ids),
    )
    return SecondaryWorkflowTaskActionRollup(
        needs_reassignment_task_ids=needs_reassignment_task_ids,
        assignment_concern_escalated_task_ids=assignment_concern_escalated_task_ids,
        protocol_deviation_task_ids=protocol_deviation_task_ids,
        lifecycle_issue_task_ids=lifecycle_issue_task_ids,
        action_required_task_ids=action_required_task_ids,
    )


def case_ids_for_secondary_workflow_admin_action_subquery(
    admin_action: str | None,
    *,
    include_lifecycle_issue: bool = False,
) -> object:
    admin_action = normalize_admin_action_filter(admin_action)
    rollup = roll_up_secondary_workflow_case_actions(
        include_lifecycle_issue=include_lifecycle_issue
    )
    if admin_action in {None, "", "all"}:
        return _all_case_ids_subquery()
    if admin_action == "needs_reassignment":
        return rollup.needs_reassignment_case_ids
    if admin_action == "assignment_concern_escalated":
        return rollup.assignment_concern_escalated_case_ids
    if admin_action == "protocol_deviation":
        return rollup.protocol_deviation_case_ids
    if admin_action == "lifecycle_issue" and include_lifecycle_issue:
        return rollup.lifecycle_issue_case_ids
    if admin_action == "action_required":
        return rollup.action_required_case_ids
    if admin_action == "multiple":
        return _multiple_public_action_case_ids_subquery(
            include_lifecycle_issue=include_lifecycle_issue
        )
    if admin_action in {"none", "no_action"}:
        return _no_action_case_ids_subquery(rollup)
    return _empty_case_ids_subquery("matched_case_ids")


def task_ids_for_secondary_workflow_admin_action_subquery(
    admin_action: str | None,
    *,
    roles: Iterable[StudyRole] = SECONDARY_ROLES,
    include_lifecycle_issue: bool = False,
) -> object:
    admin_action = normalize_admin_action_filter(admin_action)
    role_values = tuple(role for role in roles if role in SECONDARY_ROLES)
    rollup = roll_up_secondary_workflow_task_actions(
        roles=role_values,
        include_lifecycle_issue=include_lifecycle_issue,
    )
    if admin_action in {None, "", "all"}:
        return _all_task_ids_subquery(role_values=role_values)
    if admin_action == "needs_reassignment":
        return rollup.needs_reassignment_task_ids
    if admin_action == "assignment_concern_escalated":
        return rollup.assignment_concern_escalated_task_ids
    if admin_action == "protocol_deviation":
        return rollup.protocol_deviation_task_ids
    if admin_action == "lifecycle_issue" and include_lifecycle_issue:
        return rollup.lifecycle_issue_task_ids
    if admin_action == "action_required":
        return rollup.action_required_task_ids
    if admin_action == "multiple":
        return _multiple_public_action_task_ids_subquery(
            role_values=role_values,
            include_lifecycle_issue=include_lifecycle_issue,
        )
    if admin_action in {"none", "no_action"}:
        return _no_action_task_ids_subquery(rollup, role_values=role_values)
    return _empty_task_ids_subquery("matched_task_ids")


def _delete_summary_rows_for_keys(
    session: Session,
    keys: tuple[SecondaryRoleSlotKey, ...],
) -> None:
    predicates = [
        and_(
            sql_attr(SecondaryWorkflowQuerySummary.case_id) == key.case_id,
            sql_attr(SecondaryWorkflowQuerySummary.role) == key.role,
        )
        for key in keys
    ]
    if not predicates:
        return
    session.exec(delete(SecondaryWorkflowQuerySummary).where(or_(*predicates)))
    session.flush()


def _delete_summary_rows_for_task_ids(session: Session, task_ids: tuple[UUID, ...]) -> None:
    if not task_ids:
        return
    session.exec(
        delete(SecondaryWorkflowQuerySummary).where(
            sql_attr(SecondaryWorkflowQuerySummary.task_uuid).in_(task_ids)
        )
    )
    session.flush()


def _delete_summary_rows_for_task_ids_without_flush(
    session: Session,
    task_ids: Iterable[UUID],
) -> None:
    requested_task_ids = tuple({task_id for task_id in task_ids if task_id is not None})
    if not requested_task_ids:
        return
    session.exec(
        delete(SecondaryWorkflowQuerySummary).where(
            sql_attr(SecondaryWorkflowQuerySummary.task_uuid).in_(requested_task_ids)
        )
    )


def _delete_summary_rows_for_keys_without_flush(
    session: Session,
    keys: Iterable[SecondaryRoleSlotKey],
) -> None:
    predicates = [
        and_(
            sql_attr(SecondaryWorkflowQuerySummary.case_id) == key.case_id,
            sql_attr(SecondaryWorkflowQuerySummary.role) == key.role,
        )
        for key in set(keys)
    ]
    if not predicates:
        return
    session.exec(delete(SecondaryWorkflowQuerySummary).where(or_(*predicates)))


def _should_persist_summary_row(projection: SecondaryRoleSlotQueryProjection) -> bool:
    return projection.task_uuid is not None or projection.has_internal_lifecycle_finding


def _current_summary_predicates():
    return (
        sql_attr(SecondaryWorkflowQuerySummary.summary_schema_version) == SUMMARY_SCHEMA_VERSION,
        sql_attr(SecondaryWorkflowQuerySummary.refreshed_at).is_not(None),
    )


def _stale_or_missing_task_ids_from_statement(
    session: Session,
    task_id_statement,
    *,
    limit: int,
) -> tuple[UUID, ...]:
    candidate_task_ids = task_id_statement.subquery("swqs_repair_candidate_task_ids")
    task_id_column = next(iter(candidate_task_ids.c))
    statement = (
        sa_select(sql_attr(task_id_column).label("task_id"))
        .where(
            sql_attr(task_id_column).is_not(None),
            task_missing_current_secondary_workflow_query_summary(sql_attr(task_id_column)),
        )
        .distinct()
        .limit(limit)
    )
    return _scalar_values(session.exec(statement).all())


def _source_changed_since(task_id_column, refreshed_at_column):
    source_task = cast(Any, Task).__table__.alias("swqs_source_task")
    assignment = cast(Any, AssignmentDecision).__table__.alias("swqs_source_assignment")
    artifact = cast(Any, TaskWorkArtifact).__table__.alias("swqs_source_artifact")
    concern = cast(Any, ReviewerAssignmentConcern).__table__.alias("swqs_source_concern")
    event = cast(Any, SystemEvent).__table__.alias("swqs_source_event")
    return or_(
        sa_select(literal(1))
        .select_from(source_task)
        .where(
            source_task.c.id == task_id_column,
            source_task.c.updated_at > refreshed_at_column,
        )
        .exists(),
        sa_select(literal(1))
        .select_from(
            source_task.join(
                assignment,
                and_(
                    assignment.c.case_id == source_task.c.case_id,
                    assignment.c.role == source_task.c.role,
                ),
            )
        )
        .where(
            source_task.c.id == task_id_column,
            assignment.c.updated_at > refreshed_at_column,
        )
        .exists(),
        sa_select(literal(1))
        .select_from(source_task.join(artifact, artifact.c.task_id == source_task.c.id))
        .where(
            source_task.c.id == task_id_column,
            artifact.c.updated_at > refreshed_at_column,
        )
        .exists(),
        sa_select(literal(1))
        .select_from(source_task.join(concern, concern.c.task_id == source_task.c.id))
        .where(
            source_task.c.id == task_id_column,
            concern.c.updated_at > refreshed_at_column,
        )
        .exists(),
        sa_select(literal(1))
        .select_from(source_task.join(event, event.c.task_id == source_task.c.id))
        .where(
            source_task.c.id == task_id_column,
            event.c.event_type == SystemEventType.PROTOCOL_DEVIATION_RECORDED.value,
            event.c.occurred_at > refreshed_at_column,
        )
        .exists(),
    )


def _max_source_timestamp_for_task_ids(
    session: Session,
    task_ids: Iterable[UUID],
):
    requested_task_ids = tuple(task_ids)
    if not requested_task_ids:
        return None
    source_task = cast(Any, Task).__table__.alias("swqs_max_source_task")
    assignment = cast(Any, AssignmentDecision).__table__.alias("swqs_max_source_assignment")
    artifact = cast(Any, TaskWorkArtifact).__table__.alias("swqs_max_source_artifact")
    concern = cast(Any, ReviewerAssignmentConcern).__table__.alias("swqs_max_source_concern")
    event = cast(Any, SystemEvent).__table__.alias("swqs_max_source_event")
    statements = (
        sa_select(source_task.c.updated_at.label("source_updated_at")).where(
            source_task.c.id.in_(requested_task_ids)
        ),
        sa_select(assignment.c.updated_at.label("source_updated_at"))
        .select_from(
            source_task.join(
                assignment,
                and_(
                    assignment.c.case_id == source_task.c.case_id,
                    assignment.c.role == source_task.c.role,
                ),
            )
        )
        .where(source_task.c.id.in_(requested_task_ids)),
        sa_select(artifact.c.updated_at.label("source_updated_at"))
        .select_from(source_task.join(artifact, artifact.c.task_id == source_task.c.id))
        .where(source_task.c.id.in_(requested_task_ids)),
        sa_select(concern.c.updated_at.label("source_updated_at"))
        .select_from(source_task.join(concern, concern.c.task_id == source_task.c.id))
        .where(source_task.c.id.in_(requested_task_ids)),
        sa_select(event.c.occurred_at.label("source_updated_at"))
        .select_from(source_task.join(event, event.c.task_id == source_task.c.id))
        .where(
            source_task.c.id.in_(requested_task_ids),
            event.c.event_type == SystemEventType.PROTOCOL_DEVIATION_RECORDED.value,
        ),
    )
    source_times = union_all(*statements).subquery("swqs_max_source_times")
    return _one_scalar(session.exec(sa_select(func.max(source_times.c.source_updated_at))).one())


def _fresh_summary_predicates_for_task_id(*, task_id_column, refreshed_at_column):
    return (
        *_current_summary_predicates(),
        ~_source_changed_since(task_id_column, refreshed_at_column),
    )


def task_missing_current_secondary_workflow_query_summary(task_id_column):
    return (
        ~sa_select(sql_attr(SecondaryWorkflowQuerySummary.task_uuid))
        .where(
            *_fresh_summary_predicates_for_task_id(
                task_id_column=sql_attr(SecondaryWorkflowQuerySummary.task_uuid),
                refreshed_at_column=sql_attr(SecondaryWorkflowQuerySummary.refreshed_at),
            ),
            sql_attr(SecondaryWorkflowQuerySummary.task_uuid) == task_id_column,
        )
        .exists()
    )


def _with_summary_refresh_in_progress(session: Session, callback):
    current_depth = int(session.info.get(_REFRESH_IN_PROGRESS_SESSION_KEY, 0))
    session.info[_REFRESH_IN_PROGRESS_SESSION_KEY] = current_depth + 1
    try:
        return callback()
    finally:
        if current_depth:
            session.info[_REFRESH_IN_PROGRESS_SESSION_KEY] = current_depth
        else:
            session.info.pop(_REFRESH_IN_PROGRESS_SESSION_KEY, None)


def _summary_refresh_in_progress(session) -> bool:
    return bool(session.info.get(_REFRESH_IN_PROGRESS_SESSION_KEY))


def _queue_summary_invalidation_for_task_ids(session, task_ids: Iterable[UUID | None]) -> None:
    queued = session.info.setdefault(_INVALIDATE_TASK_IDS_SESSION_KEY, set())
    queued.update(task_id for task_id in task_ids if task_id is not None)


def _queue_summary_invalidation_for_keys(
    session,
    keys: Iterable[SecondaryRoleSlotKey | None],
) -> None:
    queued = session.info.setdefault(_INVALIDATE_KEYS_SESSION_KEY, set())
    queued.update(key for key in keys if key is not None)


def _task_key_from_object(value) -> SecondaryRoleSlotKey | None:
    case_id = getattr(value, "case_id", None)
    role = getattr(value, "role", None)
    if case_id is None or role not in SECONDARY_ROLES:
        return None
    return SecondaryRoleSlotKey(case_id=case_id, role=role)


def _collect_summary_invalidations_before_flush(session, flush_context, instances) -> None:
    del flush_context, instances

    task_ids: set[UUID] = set()
    keys: set[SecondaryRoleSlotKey] = set()
    for value in tuple(session.new) + tuple(session.dirty) + tuple(session.deleted):
        if isinstance(value, Task):
            task_ids.add(value.id)
            key = _task_key_from_object(value)
            if key is not None:
                keys.add(key)
        elif isinstance(value, AssignmentDecision):
            if value.task_id is not None:
                task_ids.add(value.task_id)
            key = _task_key_from_object(value)
            if key is not None:
                keys.add(key)
        elif isinstance(value, TaskWorkArtifact):
            task_ids.add(value.task_id)
        elif isinstance(value, ReviewerAssignmentConcern):
            task_ids.add(value.task_id)
        elif (
            isinstance(value, SystemEvent)
            and value.event_type == SystemEventType.PROTOCOL_DEVIATION_RECORDED
            and value.task_id is not None
        ):
            task_ids.add(value.task_id)

    if task_ids:
        _queue_summary_invalidation_for_task_ids(session, task_ids)
    if keys:
        _queue_summary_invalidation_for_keys(session, keys)


def _apply_summary_invalidations_after_flush(session, flush_context) -> None:
    del flush_context
    task_ids = session.info.pop(_INVALIDATE_TASK_IDS_SESSION_KEY, set())
    keys = session.info.pop(_INVALIDATE_KEYS_SESSION_KEY, set())
    _delete_summary_rows_for_task_ids_without_flush(session, task_ids)
    _delete_summary_rows_for_keys_without_flush(session, keys)


event.listen(Session, "before_flush", _collect_summary_invalidations_before_flush)
event.listen(Session, "after_flush_postexec", _apply_summary_invalidations_after_flush)


def _scalar_values(rows) -> tuple:
    values = []
    for row in rows:
        try:
            values.append(row[0])
        except (TypeError, KeyError, IndexError):
            values.append(row)
    return tuple(values)


def _one_scalar(row):
    try:
        return row[0]
    except (TypeError, KeyError, IndexError):
        return row


def _summary_row_from_projection(
    projection: SecondaryRoleSlotQueryProjection,
    *,
    refreshed_at,
) -> SecondaryWorkflowQuerySummary:
    return SecondaryWorkflowQuerySummary(
        case_id=projection.case_id,
        role=projection.role,
        task_uuid=projection.task_uuid,
        visible_finding_status=projection.visible_finding_status,
        visible_primary_finding_code=_enum_value(projection.visible_primary_finding_code),
        visible_finding_categories=[
            _enum_value(category) for category in projection.visible_finding_categories
        ],
        public_admin_action_status=projection.public_admin_action_status,
        public_lifecycle_issue_status=projection.public_lifecycle_issue_status,
        has_visible_lifecycle_finding=projection.has_visible_lifecycle_finding,
        has_visible_lifecycle_action=projection.has_visible_lifecycle_action,
        has_visible_needs_reassignment=projection.has_visible_needs_reassignment,
        has_visible_assignment_concern_escalated=(
            projection.has_visible_assignment_concern_escalated
        ),
        has_visible_protocol_deviation=projection.has_visible_protocol_deviation,
        has_visible_blocking_integrity=projection.has_visible_blocking_integrity,
        has_visible_lifecycle_issue=projection.has_visible_lifecycle_issue,
        internal_finding_status=projection.internal_finding_status,
        internal_primary_finding_code=_enum_value(projection.internal_primary_finding_code),
        internal_finding_categories=[
            _enum_value(category) for category in projection.internal_finding_categories
        ],
        internal_admin_action_status=projection.internal_admin_action_status,
        internal_lifecycle_issue_status=projection.internal_lifecycle_issue_status,
        has_internal_lifecycle_finding=projection.has_internal_lifecycle_finding,
        has_internal_lifecycle_action=projection.has_internal_lifecycle_action,
        has_internal_needs_reassignment=projection.has_internal_needs_reassignment,
        has_internal_assignment_concern_escalated=(
            projection.has_internal_assignment_concern_escalated
        ),
        has_internal_protocol_deviation=projection.has_internal_protocol_deviation,
        has_internal_blocking_integrity=projection.has_internal_blocking_integrity,
        has_internal_pending_reviewer_concern=projection.has_internal_pending_reviewer_concern,
        has_internal_lifecycle_issue=projection.has_internal_lifecycle_issue,
        visible_admin_action_sort_priority=projection.visible_admin_action_sort_priority,
        refreshed_at=refreshed_at,
        summary_schema_version=SUMMARY_SCHEMA_VERSION,
    )


def _summary_case_ids_subquery(name: str, *predicates):
    return (
        sa_select(sql_attr(SecondaryWorkflowQuerySummary.case_id).label("case_id"))
        .where(*_current_summary_predicates(), *predicates)
        .distinct()
        .subquery(name)
    )


def _summary_task_ids_subquery(name: str, *predicates, role_values: tuple[StudyRole, ...]):
    statement = sa_select(sql_attr(SecondaryWorkflowQuerySummary.task_uuid).label("task_id")).where(
        *_current_summary_predicates(),
        sql_attr(SecondaryWorkflowQuerySummary.task_uuid).is_not(None),
        sql_attr(SecondaryWorkflowQuerySummary.role).in_(role_values),
        *predicates,
    )
    return statement.distinct().subquery(name)


def _distinct_case_ids_subquery(name: str, *statements):
    unioned = union_all(*statements).subquery(f"{name}_union")
    return (
        sa_select(sql_attr(unioned.c.case_id).label("case_id"))
        .where(sql_attr(unioned.c.case_id).is_not(None))
        .distinct()
        .subquery(name)
    )


def _distinct_task_ids_subquery(name: str, *statements):
    unioned = union_all(*statements).subquery(f"{name}_union")
    return (
        sa_select(sql_attr(unioned.c.task_id).label("task_id"))
        .where(sql_attr(unioned.c.task_id).is_not(None))
        .distinct()
        .subquery(name)
    )


def _case_level_protocol_case_ids_subquery():
    return (
        sa_select(sql_attr(SystemEvent.case_id).label("case_id"))
        .where(
            sql_attr(SystemEvent.event_type) == SystemEventType.PROTOCOL_DEVIATION_RECORDED,
            sql_attr(SystemEvent.case_id).is_not(None),
            sql_attr(SystemEvent.task_id).is_(None),
        )
        .distinct()
        .subquery("case_level_protocol_deviation_case_ids")
    )


def _multiple_public_action_case_ids_subquery(*, include_lifecycle_issue: bool):
    summary = SecondaryWorkflowQuerySummary
    task_protocol_case_ids = _summary_case_ids_subquery(
        "multiple_task_protocol_deviation_case_ids",
        sql_attr(summary.has_visible_protocol_deviation).is_(True),
    )
    case_level_protocol_case_ids = _case_level_protocol_case_ids_subquery()
    protocol_case_ids = _distinct_case_ids_subquery(
        "multiple_protocol_deviation_case_ids",
        _case_id_select(task_protocol_case_ids),
        _case_id_select(case_level_protocol_case_ids),
    )
    category_selects = [
        sa_select(
            sql_attr(summary.case_id).label("case_id"),
            literal("needs_reassignment").label("category"),
        ).where(
            *_current_summary_predicates(),
            sql_attr(summary.has_visible_needs_reassignment).is_(True),
        ),
        sa_select(
            sql_attr(summary.case_id).label("case_id"),
            literal("assignment_concern_escalated").label("category"),
        ).where(
            *_current_summary_predicates(),
            sql_attr(summary.has_visible_assignment_concern_escalated).is_(True),
        ),
        sa_select(
            sql_attr(protocol_case_ids.c.case_id).label("case_id"),
            literal("protocol_deviation").label("category"),
        ),
    ]
    if include_lifecycle_issue:
        category_selects.append(
            sa_select(
                sql_attr(summary.case_id).label("case_id"),
                literal("lifecycle_issue").label("category"),
            ).where(
                *_current_summary_predicates(),
                sql_attr(summary.has_visible_lifecycle_issue).is_(True),
            )
        )
    category_rows = union_all(*category_selects).subquery("public_action_category_rows")
    return (
        sa_select(sql_attr(category_rows.c.case_id).label("case_id"))
        .group_by(sql_attr(category_rows.c.case_id))
        .having(func.count(func.distinct(sql_attr(category_rows.c.category))) > 1)
        .subquery("multiple_public_action_case_ids")
    )


def _multiple_public_action_task_ids_subquery(
    *,
    role_values: tuple[StudyRole, ...],
    include_lifecycle_issue: bool,
):
    summary = SecondaryWorkflowQuerySummary
    base_predicates = (
        *_current_summary_predicates(),
        sql_attr(summary.task_uuid).is_not(None),
        sql_attr(summary.role).in_(role_values),
    )
    category_selects = [
        sa_select(
            sql_attr(summary.task_uuid).label("task_id"),
            literal("needs_reassignment").label("category"),
        ).where(
            *base_predicates,
            sql_attr(summary.has_visible_needs_reassignment).is_(True),
        ),
        sa_select(
            sql_attr(summary.task_uuid).label("task_id"),
            literal("assignment_concern_escalated").label("category"),
        ).where(
            *base_predicates,
            sql_attr(summary.has_visible_assignment_concern_escalated).is_(True),
        ),
        sa_select(
            sql_attr(summary.task_uuid).label("task_id"),
            literal("protocol_deviation").label("category"),
        ).where(
            *base_predicates,
            sql_attr(summary.has_visible_protocol_deviation).is_(True),
        ),
    ]
    if include_lifecycle_issue:
        category_selects.append(
            sa_select(
                sql_attr(summary.task_uuid).label("task_id"),
                literal("lifecycle_issue").label("category"),
            ).where(
                *base_predicates,
                sql_attr(summary.has_visible_lifecycle_issue).is_(True),
            )
        )
    category_rows = union_all(*category_selects).subquery("public_task_action_category_rows")
    return (
        sa_select(sql_attr(category_rows.c.task_id).label("task_id"))
        .group_by(sql_attr(category_rows.c.task_id))
        .having(func.count(func.distinct(sql_attr(category_rows.c.category))) > 1)
        .subquery("multiple_public_action_task_ids")
    )


def _all_case_ids_subquery():
    return sa_select(sql_attr(Case.id).label("case_id")).subquery("all_case_ids")


def _all_task_ids_subquery(*, role_values: tuple[StudyRole, ...]):
    return (
        sa_select(sql_attr(Task.id).label("task_id"))
        .where(sql_attr(Task.role).in_(role_values))
        .subquery("all_task_ids")
    )


def _no_action_case_ids_subquery(rollup: SecondaryWorkflowCaseActionRollup):
    action_case_ids = rollup.action_required_case_ids
    return (
        sa_select(sql_attr(Case.id).label("case_id"))
        .where(
            ~sql_attr(Case.id).in_(_case_id_select(action_case_ids)),
            ~_case_has_secondary_task_missing_current_summary(),
        )
        .subquery("no_action_case_ids")
    )


def _no_action_task_ids_subquery(
    rollup: SecondaryWorkflowTaskActionRollup,
    *,
    role_values: tuple[StudyRole, ...],
):
    action_task_ids = rollup.action_required_task_ids
    return (
        sa_select(sql_attr(Task.id).label("task_id"))
        .join(
            SecondaryWorkflowQuerySummary,
            sql_attr(SecondaryWorkflowQuerySummary.task_uuid) == sql_attr(Task.id),
        )
        .where(
            *_current_summary_predicates(),
            sql_attr(Task.role).in_(role_values),
            ~sql_attr(Task.id).in_(_task_id_select(action_task_ids)),
        )
        .distinct()
        .subquery("no_action_task_ids")
    )


def _case_has_secondary_task_missing_current_summary():
    current_summary_exists = (
        sa_select(sql_attr(SecondaryWorkflowQuerySummary.task_uuid))
        .where(
            *_current_summary_predicates(),
            sql_attr(SecondaryWorkflowQuerySummary.task_uuid) == sql_attr(Task.id),
        )
        .exists()
    )
    return (
        sa_select(sql_attr(Task.id))
        .where(
            sql_attr(Task.case_id) == sql_attr(Case.id),
            sql_attr(Task.role).in_(SECONDARY_ROLES),
            ~current_summary_exists,
        )
        .exists()
    )


def _empty_case_ids_subquery(name: str):
    return (
        sa_select(sql_attr(SecondaryWorkflowQuerySummary.case_id).label("case_id"))
        .where(false())
        .subquery(name)
    )


def _empty_task_ids_subquery(name: str):
    return (
        sa_select(sql_attr(SecondaryWorkflowQuerySummary.task_uuid).label("task_id"))
        .where(false())
        .subquery(name)
    )


def _case_id_select(subquery):
    return sa_select(sql_attr(subquery.c.case_id))


def _task_id_select(subquery):
    return sa_select(sql_attr(subquery.c.task_id))


def _enum_value(value):
    return getattr(value, "value", value)
