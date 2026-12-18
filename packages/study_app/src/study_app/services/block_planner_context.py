"""Context loading helpers for block planner orchestration."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import cast
from uuid import UUID

from sqlmodel import Session, select
from study_app.models import AssignmentDecision, Case, StudyBlock, StudyRole, Task, User
from study_app.services.admin.shared import enum_value
from study_app.services.block_planner_shared import (
    PLANNER_EVALUATOR_ROLES,
    _user_display_map,
    case_role_slots,
    mutable_task_keys_for_case,
)
from study_app.services.task_state_helpers import task_is_locked_or_submitted
from study_app.sqltypes import sql_attr


@dataclass(frozen=True)
class BlockPlannerContext:
    cases: list[Case]
    tasks_by_case_role: dict[tuple[UUID, str], Task]
    assignments_by_case_role: dict[tuple[UUID, str], list[AssignmentDecision]]
    active_assignments: dict[tuple[UUID, str], AssignmentDecision]
    user_by_id: dict[UUID, User]
    duplicate_active_assignment_keys: tuple[tuple[UUID, str], ...] = field(default_factory=tuple)
    duplicate_active_assignment_task_ids: tuple[UUID, ...] = field(default_factory=tuple)


def _get_block_cases(session: Session, *, block_id: UUID) -> list[Case]:
    return list(
        session.exec(
            select(Case)
            .where(Case.block_id == block_id)
            .order_by(sql_attr(Case.procedure_date), sql_attr(Case.public_id_root))
        ).all()
    )


def _case_allows_secondary_assignment(
    case: Case,
    *,
    tasks_by_case_role: dict[tuple[UUID, str], Task],
) -> bool:
    if task_is_locked_or_submitted(tasks_by_case_role.get((case.id, StudyRole.A.value))):
        return True
    return any(
        tasks_by_case_role.get((case.id, role.value)) is not None
        for role in PLANNER_EVALUATOR_ROLES
    )


def _case_has_open_secondary_roles(
    case: Case,
    *,
    tasks_by_case_role: dict[tuple[UUID, str], Task],
) -> bool:
    return any(
        not task_is_locked_or_submitted(tasks_by_case_role.get((case.id, slot.role.value)))
        for slot in case_role_slots(case)
    )


def _load_block_context(
    session: Session,
    *,
    block: StudyBlock,
) -> BlockPlannerContext:
    candidate_cases = list(
        session.exec(
            select(Case)
            .where(sql_attr(Case.block_id).is_not(None))
            .order_by(sql_attr(Case.procedure_date), sql_attr(Case.public_id_root))
        ).all()
    )
    candidate_case_ids = [case.id for case in candidate_cases]
    tasks = (
        list(session.exec(select(Task).where(sql_attr(Task.case_id).in_(candidate_case_ids))).all())
        if candidate_case_ids
        else []
    )
    assignments = (
        list(
            session.exec(
                select(AssignmentDecision).where(
                    sql_attr(AssignmentDecision.case_id).in_(candidate_case_ids)
                )
            ).all()
        )
        if candidate_case_ids
        else []
    )
    tasks_by_case_role = {(task.case_id, enum_value(task.role)): task for task in tasks}
    blocks_by_id = {row.id: row for row in session.exec(select(StudyBlock)).all()}
    focus_start_at = block.start_at
    cases = [
        case
        for case in candidate_cases
        if case.block_id == block.id
        or (
            case.block_id is not None
            and case.block_id in blocks_by_id
            and blocks_by_id[case.block_id].start_at < focus_start_at
            and _case_allows_secondary_assignment(case, tasks_by_case_role=tasks_by_case_role)
            and _case_has_open_secondary_roles(case, tasks_by_case_role=tasks_by_case_role)
        )
    ]
    case_ids = {case.id for case in cases}
    assignments_by_case_role: dict[tuple[UUID, str], list[AssignmentDecision]] = defaultdict(list)
    for assignment in assignments:
        if assignment.case_id not in case_ids:
            continue
        assignments_by_case_role[(assignment.case_id, enum_value(assignment.role))].append(
            assignment
        )
    active_assignment_rows: dict[tuple[UUID, str], list[AssignmentDecision]] = defaultdict(list)
    for assignment in assignments:
        if assignment.case_id not in case_ids or assignment.ownership_ended_at is not None:
            continue
        active_assignment_rows[(assignment.case_id, enum_value(assignment.role))].append(assignment)
    active_assignments = {
        key: sorted(rows, key=lambda row: row.decided_at, reverse=True)[0]
        for key, rows in active_assignment_rows.items()
    }
    duplicate_active_assignment_keys = tuple(
        sorted(
            (key for key, rows in active_assignment_rows.items() if len(rows) > 1),
            key=lambda key: (str(key[0]), key[1]),
        )
    )
    active_assignment_task_rows: dict[UUID, list[AssignmentDecision]] = defaultdict(list)
    for assignment in active_assignments.values():
        task_id = assignment.task_id
        if task_id is None:
            continue
        active_assignment_task_rows[cast(UUID, task_id)].append(assignment)
    duplicate_active_assignment_task_ids = cast(
        tuple[UUID, ...],
        tuple(
            sorted(
                (task_id for task_id, rows in active_assignment_task_rows.items() if len(rows) > 1),
                key=str,
            )
        ),
    )
    user_ids: set[UUID] = {case.anes_a_user_id for case in cases}
    for task in tasks:
        if task.case_id not in case_ids:
            continue
        if task.assignee_user_id:
            user_ids.add(task.assignee_user_id)
    for assignment in assignments:
        if assignment.case_id not in case_ids:
            continue
        user_ids.add(assignment.assigned_user_id)
    return BlockPlannerContext(
        cases=cases,
        tasks_by_case_role=tasks_by_case_role,
        assignments_by_case_role=assignments_by_case_role,
        active_assignments=active_assignments,
        user_by_id=_user_display_map(session, user_ids),
        duplicate_active_assignment_keys=duplicate_active_assignment_keys,
        duplicate_active_assignment_task_ids=duplicate_active_assignment_task_ids,
    )


def _mutable_task_keys_for_case(case: Case) -> list[str]:
    return mutable_task_keys_for_case(case)
