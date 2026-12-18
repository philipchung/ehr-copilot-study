"""Shared admin case-action query helpers."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, literal, union_all
from sqlalchemy import select as sa_select
from sqlmodel import Session
from study_app.models import Case, StudyBlock, Task
from study_app.schemas_operations import AdminTaskActionCounts
from study_app.services.secondary_workflow_lifecycle import (
    SECONDARY_ROLES,
    normalize_admin_action_filter,
)
from study_app.services.secondary_workflow_lifecycle.query_summary import (
    repair_secondary_workflow_query_summary_for_task_id_statement_if_needed,
    roll_up_secondary_workflow_case_actions,
    select_secondary_workflow_query_summary,
)
from study_app.sqltypes import sql_attr


@dataclass(frozen=True, slots=True)
class CaseActionSubqueries:
    needs_reassignment_case_ids: object
    assignment_concern_escalated_case_ids: object
    protocol_deviation_case_ids: object
    action_required_case_ids: object
    multiple_case_ids: object
    no_action_case_ids: object


@dataclass(frozen=True, slots=True)
class BlockAdminActionSummary:
    counts: AdminTaskActionCounts
    intervention_count: int


def case_action_subqueries() -> CaseActionSubqueries:
    """Build case-action subqueries from already-repaired query summaries."""
    rollup = roll_up_secondary_workflow_case_actions(include_lifecycle_issue=False)
    protocol_deviation_case_ids = _distinct_case_ids_subquery(
        "case_surface_protocol_deviation_case_ids",
        _case_id_select(rollup.task_protocol_deviation_case_ids),
        _case_id_select(rollup.case_level_protocol_deviation_case_ids),
    )
    action_required_case_ids = _distinct_case_ids_subquery(
        "case_surface_action_required_case_ids",
        _case_id_select(rollup.needs_reassignment_case_ids),
        _case_id_select(rollup.assignment_concern_escalated_case_ids),
        _case_id_select(protocol_deviation_case_ids),
    )
    return CaseActionSubqueries(
        needs_reassignment_case_ids=rollup.needs_reassignment_case_ids,
        assignment_concern_escalated_case_ids=rollup.assignment_concern_escalated_case_ids,
        protocol_deviation_case_ids=protocol_deviation_case_ids,
        action_required_case_ids=action_required_case_ids,
        multiple_case_ids=_multiple_case_ids_subquery(
            needs_reassignment_case_ids=rollup.needs_reassignment_case_ids,
            assignment_concern_escalated_case_ids=(rollup.assignment_concern_escalated_case_ids),
            protocol_deviation_case_ids=protocol_deviation_case_ids,
        ),
        no_action_case_ids=_no_action_case_ids_subquery(
            action_required_case_ids=action_required_case_ids,
        ),
    )


def _case_id_select(subquery):
    return sa_select(sql_attr(subquery.c.case_id))


def _distinct_case_ids_subquery(name: str, *statements):
    unioned = union_all(*statements).subquery(f"{name}_union")
    return (
        sa_select(sql_attr(unioned.c.case_id).label("case_id"))
        .where(sql_attr(unioned.c.case_id).is_not(None))
        .distinct()
        .subquery(name)
    )


def _current_summary_task_exists():
    current_summary = select_secondary_workflow_query_summary().subquery("current_summary")
    return (
        sa_select(sql_attr(current_summary.c.task_uuid))
        .where(
            sql_attr(current_summary.c.task_uuid) == sql_attr(Task.id),
        )
        .exists()
    )


def repair_all_case_action_query_summaries_if_needed(session: Session) -> tuple:
    return repair_secondary_workflow_query_summary_for_task_id_statement_if_needed(
        session,
        sa_select(sql_attr(Task.id))
        .where(
            sql_attr(Task.role).in_(SECONDARY_ROLES),
        )
        .distinct(),
    )


def repair_block_case_action_query_summaries_if_needed(
    session: Session,
    *,
    block: StudyBlock,
) -> tuple:
    return repair_block_case_action_query_summaries_for_blocks_if_needed(
        session,
        blocks=(block,),
    )


def repair_block_case_action_query_summaries_for_blocks_if_needed(
    session: Session,
    *,
    blocks: Iterable[StudyBlock],
) -> tuple:
    block_ids = tuple({block.id for block in blocks})
    if not block_ids:
        return ()
    return repair_secondary_workflow_query_summary_for_task_id_statement_if_needed(
        session,
        sa_select(sql_attr(Task.id))
        .join(Case, sql_attr(Case.id) == sql_attr(Task.case_id))
        .where(
            sql_attr(Case.block_id).in_(block_ids),
            sql_attr(Task.role).in_(SECONDARY_ROLES),
        )
        .distinct(),
    )


def repaired_case_action_subqueries(session: Session) -> CaseActionSubqueries:
    repair_all_case_action_query_summaries_if_needed(session)
    return case_action_subqueries()


def repaired_block_case_action_summary(
    session: Session,
    *,
    block: StudyBlock,
) -> BlockAdminActionSummary:
    return repaired_block_case_action_summaries(session, blocks=(block,)).get(
        block.id,
        _empty_block_admin_action_summary(),
    )


def repaired_block_case_action_summaries(
    session: Session,
    *,
    blocks: Iterable[StudyBlock],
) -> dict[UUID, BlockAdminActionSummary]:
    block_tuple = tuple(blocks)
    block_ids = tuple({block.id for block in block_tuple})
    if not block_ids:
        return {}
    repair_block_case_action_query_summaries_for_blocks_if_needed(session, blocks=block_tuple)
    action_subqueries = case_action_subqueries()
    counts_by_category = _block_case_action_counts_by_category(
        session,
        block_ids=block_ids,
        action_subqueries=action_subqueries,
    )
    return {
        block_id: BlockAdminActionSummary(
            counts=AdminTaskActionCounts(
                needs_reassignment=counts_by_category.get(
                    (block_id, "needs_reassignment"),
                    0,
                ),
                assignment_concern_escalated=counts_by_category.get(
                    (block_id, "assignment_concern_escalated"),
                    0,
                ),
                protocol_deviation=counts_by_category.get(
                    (block_id, "protocol_deviation"),
                    0,
                ),
            ),
            intervention_count=counts_by_category.get((block_id, "action_required"), 0),
        )
        for block_id in block_ids
    }


def _empty_block_admin_action_summary() -> BlockAdminActionSummary:
    return BlockAdminActionSummary(
        counts=AdminTaskActionCounts(),
        intervention_count=0,
    )


def _case_has_secondary_task_missing_current_summary():
    return (
        sa_select(sql_attr(Task.id))
        .where(
            sql_attr(Task.case_id) == sql_attr(Case.id),
            sql_attr(Task.role).in_(SECONDARY_ROLES),
            ~_current_summary_task_exists(),
        )
        .exists()
    )


def _no_action_case_ids_subquery(*, action_required_case_ids):
    return (
        sa_select(sql_attr(Case.id).label("case_id"))
        .where(
            ~sql_attr(Case.id).in_(_case_id_select(action_required_case_ids)),
            ~_case_has_secondary_task_missing_current_summary(),
        )
        .subquery("case_surface_no_action_case_ids")
    )


def _multiple_case_ids_subquery(
    *,
    needs_reassignment_case_ids,
    assignment_concern_escalated_case_ids,
    protocol_deviation_case_ids,
):
    category_rows = union_all(
        sa_select(
            sql_attr(needs_reassignment_case_ids.c.case_id).label("case_id"),
            literal("needs_reassignment").label("category"),
        ),
        sa_select(
            sql_attr(assignment_concern_escalated_case_ids.c.case_id).label("case_id"),
            literal("assignment_concern_escalated").label("category"),
        ),
        sa_select(
            sql_attr(protocol_deviation_case_ids.c.case_id).label("case_id"),
            literal("protocol_deviation").label("category"),
        ),
    ).subquery("case_surface_action_category_rows")
    return (
        sa_select(sql_attr(category_rows.c.case_id).label("case_id"))
        .group_by(sql_attr(category_rows.c.case_id))
        .having(func.count(func.distinct(sql_attr(category_rows.c.category))) > 1)
        .subquery("case_surface_multiple_case_ids")
    )


def apply_case_admin_action_filter(
    statement,
    *,
    case_id_column,
    admin_action: str | None,
    action_subqueries: CaseActionSubqueries,
):
    admin_action = normalize_admin_action_filter(admin_action)
    needs_reassignment_case_ids = action_subqueries.needs_reassignment_case_ids
    assignment_concern_escalated_case_ids = action_subqueries.assignment_concern_escalated_case_ids
    protocol_deviation_case_ids = action_subqueries.protocol_deviation_case_ids
    action_required_case_ids = action_subqueries.action_required_case_ids
    multiple_case_ids = action_subqueries.multiple_case_ids
    no_action_case_ids = action_subqueries.no_action_case_ids

    if admin_action == "needs_reassignment":
        return statement.where(case_id_column.in_(_case_id_select(needs_reassignment_case_ids)))
    if admin_action == "assignment_concern_escalated":
        return statement.where(
            case_id_column.in_(_case_id_select(assignment_concern_escalated_case_ids))
        )
    if admin_action == "protocol_deviation":
        return statement.where(case_id_column.in_(_case_id_select(protocol_deviation_case_ids)))
    if admin_action == "action_required":
        return statement.where(case_id_column.in_(_case_id_select(action_required_case_ids)))
    if admin_action == "multiple":
        return statement.where(case_id_column.in_(_case_id_select(multiple_case_ids)))
    if admin_action == "no_action":
        return statement.where(case_id_column.in_(_case_id_select(no_action_case_ids)))
    return statement


def _scalar_count(session: Session, statement) -> int:
    value = session.exec(statement).one()
    try:
        scalar = value[0]
    except (TypeError, KeyError, IndexError):
        scalar = value
    return int(scalar) if scalar is not None else 0


def _distinct_case_count(session: Session, subquery) -> int:
    return _scalar_count(
        session,
        sa_select(func.count(func.distinct(sql_attr(subquery.c.case_id)))).where(
            sql_attr(subquery.c.case_id).is_not(None)
        ),
    )


def _block_case_action_counts_by_category(
    session: Session,
    *,
    block_ids: tuple[UUID, ...],
    action_subqueries: CaseActionSubqueries,
) -> dict[tuple[UUID, str], int]:
    categorized_case_ids = union_all(
        _categorized_case_id_select(
            "needs_reassignment",
            action_subqueries.needs_reassignment_case_ids,
        ),
        _categorized_case_id_select(
            "assignment_concern_escalated",
            action_subqueries.assignment_concern_escalated_case_ids,
        ),
        _categorized_case_id_select(
            "protocol_deviation",
            action_subqueries.protocol_deviation_case_ids,
        ),
        _categorized_case_id_select(
            "action_required",
            action_subqueries.action_required_case_ids,
        ),
    ).subquery("block_admin_action_case_ids")
    rows = session.exec(
        sa_select(
            sql_attr(Case.block_id),
            sql_attr(categorized_case_ids.c.category),
            func.count(func.distinct(sql_attr(categorized_case_ids.c.case_id))),
        )
        .select_from(categorized_case_ids)
        .join(Case, sql_attr(Case.id) == sql_attr(categorized_case_ids.c.case_id))
        .where(
            sql_attr(categorized_case_ids.c.case_id).is_not(None),
            sql_attr(Case.block_id).in_(block_ids),
        )
        .group_by(sql_attr(Case.block_id), sql_attr(categorized_case_ids.c.category))
    ).all()
    return {
        (block_id, category): int(count or 0)
        for block_id, category, count in rows
        if block_id is not None and category is not None
    }


def _categorized_case_id_select(category: str, subquery):
    return (
        sa_select(
            literal(category).label("category"),
            sql_attr(subquery.c.case_id).label("case_id"),
        )
        .select_from(subquery)
        .where(sql_attr(subquery.c.case_id).is_not(None))
    )


def admin_case_action_bucket_counts(session: Session) -> dict[str, int]:
    action_subqueries = repaired_case_action_subqueries(session)
    needs_reassignment_case_ids = action_subqueries.needs_reassignment_case_ids
    assignment_concern_escalated_case_ids = action_subqueries.assignment_concern_escalated_case_ids
    protocol_deviation_case_ids = action_subqueries.protocol_deviation_case_ids
    needs_admin_action_case_ids = action_subqueries.action_required_case_ids

    return {
        "needs_reassignment_cases": _distinct_case_count(
            session,
            needs_reassignment_case_ids,
        ),
        "assignment_concern_escalated_cases": _distinct_case_count(
            session,
            assignment_concern_escalated_case_ids,
        ),
        "protocol_deviation_cases": _distinct_case_count(
            session,
            protocol_deviation_case_ids,
        ),
        "needs_admin_action_cases": _distinct_case_count(
            session,
            needs_admin_action_case_ids,
        ),
    }
