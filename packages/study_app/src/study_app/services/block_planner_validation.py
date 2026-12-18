"""Assignment plan validation helpers."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from study_app.models import StudyRole
from study_app.services.block_planner_context import BlockPlannerContext
from study_app.services.block_planner_shared import (
    TASK_KEY_TO_ROLE,
    _as_uuid,
    is_task_key_applicable,
)
from study_app.services.public_ids import case_public_id

PLANNER_INVALID_CODE = "planner_assignment_plan_invalid"
PLANNER_NON_APPLICABLE_CODE = "planner_non_applicable_assignment"
PLANNER_ANES_A_CONFLICT_CODE = "planner_anes_a_reviewer_conflict"
PLANNER_DUPLICATE_REVIEWER_CODE = "planner_duplicate_case_reviewer"
PLANNER_DUPLICATE_ACTIVE_ASSIGNMENT_CODE = "planner_duplicate_active_assignment"
PLANNER_INVARIANT_BLOCKER_CODES = {
    PLANNER_INVALID_CODE,
    PLANNER_NON_APPLICABLE_CODE,
    PLANNER_ANES_A_CONFLICT_CODE,
    PLANNER_DUPLICATE_REVIEWER_CODE,
    PLANNER_DUPLICATE_ACTIVE_ASSIGNMENT_CODE,
}


_VIOLATION_TITLES = {
    PLANNER_INVALID_CODE: "Assignment plan is invalid",
    PLANNER_NON_APPLICABLE_CODE: "Assignment targets a non-applicable evaluator role",
    PLANNER_ANES_A_CONFLICT_CODE: "Anes-A reviewer selected for evaluator role",
    PLANNER_DUPLICATE_REVIEWER_CODE: "Duplicate evaluator on the same case",
    PLANNER_DUPLICATE_ACTIVE_ASSIGNMENT_CODE: "Duplicate active task ownership",
}
_VIOLATION_DETAILS = {
    PLANNER_INVALID_CODE: (
        "Selected accepted version contains invalid planner data. Recompute assignments "
        "before publishing."
    ),
    PLANNER_NON_APPLICABLE_CODE: (
        "One or more planned assignments target evaluator roles that are not applicable "
        "to the case. Recompute assignments before publishing."
    ),
    PLANNER_ANES_A_CONFLICT_CODE: (
        "One or more planned evaluator assignments use the case's Anes-A reviewer. "
        "Recompute assignments before publishing."
    ),
    PLANNER_DUPLICATE_REVIEWER_CODE: (
        "One or more cases assign the same reviewer to multiple evaluator roles. "
        "Recompute assignments before publishing."
    ),
    PLANNER_DUPLICATE_ACTIVE_ASSIGNMENT_CODE: (
        "One or more evaluator tasks has multiple active assignment records. "
        "Repair task ownership before publishing."
    ),
}


@dataclass(frozen=True)
class PlannerInvariantViolation:
    code: str
    title: str
    detail: str
    case_id: str | None
    case_uuid: UUID | None
    task_key: str | None
    role: StudyRole | None
    planned_user_id: UUID | None = None
    related_task_keys: tuple[str, ...] = ()


def _violation(
    *,
    code: str,
    case_id: str | None,
    case_uuid: UUID | None,
    task_key: str | None,
    role: StudyRole | None,
    planned_user_id: UUID | None = None,
    related_task_keys: tuple[str, ...] = (),
) -> PlannerInvariantViolation:
    return PlannerInvariantViolation(
        code=code,
        title=_VIOLATION_TITLES[code],
        detail=_VIOLATION_DETAILS[code],
        case_id=case_id,
        case_uuid=case_uuid,
        task_key=task_key,
        role=role,
        planned_user_id=planned_user_id,
        related_task_keys=related_task_keys,
    )


def validate_planned_assignments_invariants(
    *,
    context: BlockPlannerContext,
    planned_assignments_json: dict[str, Any] | None,
) -> list[PlannerInvariantViolation]:
    violations: list[PlannerInvariantViolation] = []
    cases_by_key = {str(case.id): case for case in context.cases}
    cases_by_id = {case.id: case for case in context.cases}

    for case_id, role_value in context.duplicate_active_assignment_keys:
        case = cases_by_id.get(case_id)
        role = StudyRole(str(role_value))
        violations.append(
            _violation(
                code=PLANNER_DUPLICATE_ACTIVE_ASSIGNMENT_CODE,
                case_id=case_public_id(case) if case is not None else None,
                case_uuid=case_id,
                task_key=None,
                role=role,
            )
        )
    task_by_id = {
        task.id: task
        for task in context.tasks_by_case_role.values()
        if getattr(task, "id", None) is not None
    }
    for task_id in context.duplicate_active_assignment_task_ids:
        task = task_by_id.get(task_id)
        case = cases_by_id.get(task.case_id) if task is not None else None
        role = StudyRole(str(task.role)) if task is not None else None
        violations.append(
            _violation(
                code=PLANNER_DUPLICATE_ACTIVE_ASSIGNMENT_CODE,
                case_id=case_public_id(case) if case is not None else None,
                case_uuid=task.case_id if task is not None else None,
                task_key=None,
                role=role,
            )
        )

    for case_key, task_map in (planned_assignments_json or {}).items():
        case = cases_by_key.get(str(case_key))
        if case is None:
            violations.append(
                _violation(
                    code=PLANNER_INVALID_CODE,
                    case_id=None,
                    case_uuid=None,
                    task_key=None,
                    role=None,
                )
            )
            continue
        if not isinstance(task_map, dict):
            violations.append(
                _violation(
                    code=PLANNER_INVALID_CODE,
                    case_id=case_public_id(case),
                    case_uuid=case.id,
                    task_key=None,
                    role=None,
                )
            )
            continue

        planned_by_user: dict[UUID, list[tuple[str, StudyRole]]] = defaultdict(list)
        for task_key, raw_user_id in task_map.items():
            role = TASK_KEY_TO_ROLE.get(str(task_key))
            if role is None:
                violations.append(
                    _violation(
                        code=PLANNER_INVALID_CODE,
                        case_id=case_public_id(case),
                        case_uuid=case.id,
                        task_key=str(task_key),
                        role=None,
                    )
                )
                continue

            planned_user_id = _as_uuid(raw_user_id)
            if raw_user_id is not None and planned_user_id is None:
                violations.append(
                    _violation(
                        code=PLANNER_INVALID_CODE,
                        case_id=case_public_id(case),
                        case_uuid=case.id,
                        task_key=str(task_key),
                        role=role,
                    )
                )
                continue
            if planned_user_id is None:
                continue

            if not is_task_key_applicable(case, str(task_key)):
                violations.append(
                    _violation(
                        code=PLANNER_NON_APPLICABLE_CODE,
                        case_id=case_public_id(case),
                        case_uuid=case.id,
                        task_key=str(task_key),
                        role=role,
                        planned_user_id=planned_user_id,
                    )
                )
                continue
            anes_a_user_id = getattr(case, "anes_a_user_id", None)
            if anes_a_user_id is not None and planned_user_id == anes_a_user_id:
                violations.append(
                    _violation(
                        code=PLANNER_ANES_A_CONFLICT_CODE,
                        case_id=case_public_id(case),
                        case_uuid=case.id,
                        task_key=str(task_key),
                        role=role,
                        planned_user_id=planned_user_id,
                    )
                )
            planned_by_user[planned_user_id].append((str(task_key), role))

        for planned_user_id, role_entries in planned_by_user.items():
            if len(role_entries) <= 1:
                continue
            related_task_keys = tuple(task_key for task_key, _role in role_entries)
            for task_key, role in role_entries:
                violations.append(
                    _violation(
                        code=PLANNER_DUPLICATE_REVIEWER_CODE,
                        case_id=case_public_id(case),
                        case_uuid=case.id,
                        task_key=task_key,
                        role=role,
                        planned_user_id=planned_user_id,
                        related_task_keys=related_task_keys,
                    )
                )
    return violations


def format_planner_invariant_accept_error(
    violations: Sequence[PlannerInvariantViolation],
) -> str:
    titles: list[str] = []
    seen: set[str] = set()
    for violation in violations:
        if violation.title in seen:
            continue
        seen.add(violation.title)
        titles.append(violation.title)
    joined_titles = "; ".join(titles) if titles else "Assignment plan is invalid"
    return (
        "Assignment plan violates planner invariants: "
        f"{joined_titles}. Recompute assignments before accepting."
    )
