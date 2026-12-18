"""Shared helpers for block planner internal modules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from sqlmodel import Session, select
from study_app.db import stable_advisory_lock_key
from study_app.models import Case, StudyRole, Task, User
from study_app.services.secondary_workflow_lifecycle.task_restriction_keys import (
    RESTRICTION_ROLE_TO_TASK_KEY,
    RESTRICTION_TASK_KEY_TO_ROLE,
)
from study_app.services.task_state_helpers import (
    task_has_started_questionnaire_work,
    task_is_locked_or_submitted,
)
from study_app.sqltypes import sql_attr

TASK_KEY_TO_ROLE: dict[str, StudyRole] = RESTRICTION_TASK_KEY_TO_ROLE
ROLE_TO_TASK_KEY: dict[StudyRole, str] = RESTRICTION_ROLE_TO_TASK_KEY
PLANNER_EVALUATOR_ROLES = (StudyRole.B, StudyRole.C, StudyRole.D)
TASK_WORKSPACE_ROLES = (StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D)
LIVE_TASK_WORKSPACE_ROLES = (StudyRole.B, StudyRole.C, StudyRole.D)
SUBSET_ONLY_EVALUATOR_ROLES = frozenset({StudyRole.C, StudyRole.D})
BLOCK_PLANNER_MUTATION_LOCK_NAMESPACE = "block-planner-mutation"
PLANNER_SCORING_WEIGHT_KEYS = (
    "load_balance_weight",
    "directed_dyad_weight",
    "reciprocal_dyad_weight",
    "specialty_exposure_weight",
)
TASK_LABELS = {
    "anes_a_workflow": "Anes-A Workflow",
    "anes_a_evaluation": "Anes-A Evaluation",
    "anes_b_evaluation": "Anes-B Evaluation",
    "anes_c_evaluation": "Anes-C Evaluation",
    "anes_d_evaluation": "Anes-D Evaluation",
}
MUTABLE_TASK_KEYS = tuple(TASK_KEY_TO_ROLE.keys())
WORKSTREAM_KEY_BY_TASK_KEY = {
    "anes_a_workflow": "anes_a_workflow",
    "anes_a_evaluation": "anes_a_eval",
    "anes_b_evaluation": "anes_b_eval",
    "anes_c_evaluation": "anes_c_eval",
    "anes_d_evaluation": "anes_d_eval",
}


@dataclass(frozen=True)
class CaseRoleSlot:
    role: StudyRole
    task_key: str
    applicable: bool
    mutable: bool = True
    requires_unique_reviewer: bool = True


def task_key_for_role(role: StudyRole) -> str:
    return ROLE_TO_TASK_KEY[role]


def block_planner_mutation_lock_key(block_id: UUID) -> int:
    return stable_advisory_lock_key(BLOCK_PLANNER_MUTATION_LOCK_NAMESPACE, block_id)


def case_role_slot(case: Case, role: StudyRole) -> CaseRoleSlot:
    return CaseRoleSlot(
        role=role,
        task_key=task_key_for_role(role),
        applicable=role not in SUBSET_ONLY_EVALUATOR_ROLES or case.subset_selected is True,
    )


def case_role_slots(
    case: Case,
    *,
    include_inapplicable: bool = False,
) -> tuple[CaseRoleSlot, ...]:
    slots = tuple(case_role_slot(case, role) for role in PLANNER_EVALUATOR_ROLES)
    if include_inapplicable:
        return slots
    return tuple(slot for slot in slots if slot.applicable)


def mutable_task_keys_for_case(case: Case) -> list[str]:
    return [slot.task_key for slot in case_role_slots(case)]


def is_task_key_applicable(case: Case, task_key: str) -> bool:
    role = TASK_KEY_TO_ROLE.get(task_key)
    return bool(role is not None and case_role_slot(case, role).applicable)


def _as_uuid(value: Any) -> UUID | None:
    if value in (None, "", False):
        return None
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None


def _coerce_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _user_display_map(session: Session, user_ids: set[UUID]) -> dict[UUID, User]:
    if not user_ids:
        return {}
    return {
        user.id: user
        for user in session.exec(select(User).where(sql_attr(User.id).in_(user_ids))).all()
    }


def _assignee_display_name(user_by_id: dict[UUID, User], user_id: UUID | None) -> str | None:
    if user_id is None:
        return None
    user = user_by_id.get(user_id)
    return (user.display_name or user.username) if user is not None else str(user_id)


def _task_cell_status(
    *,
    applicable: bool,
    task: Task | None,
    planned_assignee_id: UUID | None,
) -> str:
    if not applicable:
        return "not_applicable"
    if task_is_locked_or_submitted(task):
        return "locked"
    if planned_assignee_id is not None:
        return "assigned"
    return "unassigned"


def _informational_a_status(
    case: Case,
    task: Task | None,
    *,
    workflow_segment: Literal["workflow", "evaluation"],
) -> str:
    if workflow_segment == "evaluation" and not case.subset_selected:
        return "not_applicable"
    if task is None:
        return "unassigned"
    if workflow_segment == "workflow":
        if task_has_started_questionnaire_work(task) or task_is_locked_or_submitted(task):
            return "locked"
        return "assigned" if task.assignee_user_id else "unassigned"
    if task_is_locked_or_submitted(task):
        return "locked"
    return "assigned" if task.assignee_user_id else "unassigned"


def _normalize_exclusions_json(
    exclusions: dict[str, dict[str, list[UUID]]] | dict[str, Any] | None,
) -> dict[str, dict[str, list[str]]]:
    normalized: dict[str, dict[str, list[str]]] = {}
    for case_id, task_map in (exclusions or {}).items():
        if not isinstance(task_map, dict):
            continue
        case_bucket: dict[str, list[str]] = {}
        for task_key, user_ids in task_map.items():
            if task_key not in MUTABLE_TASK_KEYS or not isinstance(user_ids, list):
                continue
            case_bucket[task_key] = sorted(
                {
                    str(candidate)
                    for candidate in (_as_uuid(user_id) for user_id in user_ids)
                    if candidate is not None
                }
            )
        if case_bucket:
            normalized[str(case_id)] = case_bucket
    return normalized


def _response_exclusions_json(
    exclusions: dict[str, dict[str, list[UUID]]] | dict[str, Any] | None,
) -> dict[str, dict[str, list[UUID]]]:
    normalized: dict[str, dict[str, list[UUID]]] = {}
    for case_id, task_map in (exclusions or {}).items():
        if not isinstance(task_map, dict):
            continue
        case_bucket: dict[str, list[UUID]] = {}
        for task_key, user_ids in task_map.items():
            if task_key not in MUTABLE_TASK_KEYS or not isinstance(user_ids, list):
                continue
            candidates = [
                candidate
                for candidate in (_as_uuid(user_id) for user_id in user_ids)
                if candidate is not None
            ]
            candidates.sort(key=lambda candidate: str(candidate))
            case_bucket[task_key] = candidates
        if case_bucket:
            normalized[str(case_id)] = case_bucket
    return normalized


def _normalize_planned_assignments_json(
    planned_assignments: dict[str, Any] | None,
) -> dict[str, dict[str, str | None]]:
    normalized: dict[str, dict[str, str | None]] = {}
    for case_id, task_map in (planned_assignments or {}).items():
        if not isinstance(task_map, dict):
            continue
        case_bucket: dict[str, str | None] = {}
        for task_key, user_id in task_map.items():
            if task_key not in MUTABLE_TASK_KEYS:
                continue
            case_bucket[task_key] = str(_as_uuid(user_id)) if _as_uuid(user_id) else None
        if case_bucket:
            normalized[str(case_id)] = case_bucket
    return normalized


def _empty_planner_inputs_json() -> dict[str, Any]:
    return {
        "version": 1,
        "restriction_exclusions": {},
        "manual_holds": {},
        "scoring_weights": {},
        "planner_fingerprint": {},
    }


def _normalize_planner_scoring_weights_json(
    scoring_weights: dict[str, Any] | None,
) -> dict[str, float]:
    if not isinstance(scoring_weights, dict):
        return {}
    normalized: dict[str, float] = {}
    for key in PLANNER_SCORING_WEIGHT_KEYS:
        value = scoring_weights.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)) and value >= 0:
            normalized[key] = float(value)
    return normalized


def _normalize_planner_inputs_json(
    planner_inputs: dict[str, Any] | None,
) -> dict[str, Any]:
    normalized = _empty_planner_inputs_json()
    if not isinstance(planner_inputs, dict):
        return normalized
    version = planner_inputs.get("version", 1)
    normalized["version"] = version if isinstance(version, int) and version > 0 else 1
    normalized["restriction_exclusions"] = _normalize_exclusions_json(
        planner_inputs.get("restriction_exclusions")
    )
    manual_holds = planner_inputs.get("manual_holds")
    normalized["manual_holds"] = manual_holds if isinstance(manual_holds, dict) else {}
    normalized["scoring_weights"] = _normalize_planner_scoring_weights_json(
        planner_inputs.get("scoring_weights")
    )
    planner_fingerprint = planner_inputs.get("planner_fingerprint")
    normalized["planner_fingerprint"] = (
        planner_fingerprint if isinstance(planner_fingerprint, dict) else {}
    )
    return normalized


def _planner_inputs_exclusions_json(
    planner_inputs: dict[str, Any] | None,
) -> dict[str, dict[str, list[str]]]:
    normalized_inputs = _normalize_planner_inputs_json(planner_inputs)
    return _normalize_exclusions_json(normalized_inputs.get("restriction_exclusions"))


def _planner_inputs_from_restriction_exclusions_json(
    *,
    restriction_exclusions_json: dict[str, dict[str, list[UUID]]] | dict[str, Any] | None,
) -> dict[str, Any]:
    restriction_exclusions = _normalize_exclusions_json(restriction_exclusions_json)
    planner_inputs = _empty_planner_inputs_json()
    planner_inputs["restriction_exclusions"] = restriction_exclusions
    return planner_inputs


def _stored_restriction_exclusions_json(
    planner_inputs_json: dict[str, Any] | None,
) -> dict[str, dict[str, list[str]]]:
    normalized_inputs = _normalize_planner_inputs_json(planner_inputs_json)
    return _normalize_exclusions_json(normalized_inputs.get("restriction_exclusions"))
