from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any, cast

from study_app.models import StudyRole

_FIXTURE_PATH = Path(__file__).resolve().parents[3] / "fixtures" / "study_sim.json"
_SECONDARY_ROLE_VALUES = {StudyRole.B.value, StudyRole.C.value, StudyRole.D.value}


def _require_string_map(value: object, *, field: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be an object.")
    result: dict[str, str] = {}
    mapping = cast("dict[object, object]", value)
    for key, item in mapping.items():
        if not isinstance(key, str) or key not in _SECONDARY_ROLE_VALUES:
            raise ValueError(f"{field} has unsupported role {key!r}.")
        if not isinstance(item, str) or not item:
            raise ValueError(f"{field}.{key} must be a non-empty string.")
        result[key] = item
    if set(result) != _SECONDARY_ROLE_VALUES:
        raise ValueError(f"{field} must include B, C, and D.")
    return result


def _require_string_array(value: object, *, field: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{field} must be a non-empty string array.")
    items = cast("list[object]", value)
    result_list: list[str] = []
    for item in items:
        if not isinstance(item, str) or not item:
            raise ValueError(f"{field} must be a non-empty string array.")
        result_list.append(item)
    result = tuple(result_list)
    if len(set(result)) != len(result):
        raise ValueError(f"{field} must not contain duplicate usernames.")
    return result


def _require_runtime_defaults(value: object) -> dict[str, int | bool]:
    if not isinstance(value, dict):
        raise ValueError("runtime_defaults must be an object.")

    mapping = cast("dict[str, object]", value)
    component_1_goal_cases = mapping.get("component_1_goal_cases")
    if (
        not isinstance(component_1_goal_cases, int)
        or isinstance(component_1_goal_cases, bool)
        or component_1_goal_cases < 1
    ):
        raise ValueError("runtime_defaults.component_1_goal_cases must be a positive integer.")

    component_4_goal_cases = mapping.get("component_4_goal_cases")
    if (
        not isinstance(component_4_goal_cases, int)
        or isinstance(component_4_goal_cases, bool)
        or component_4_goal_cases < 1
    ):
        raise ValueError("runtime_defaults.component_4_goal_cases must be a positive integer.")

    future_intake_enabled = mapping.get("future_auto_created_blocks_intake_enabled")
    if not isinstance(future_intake_enabled, bool):
        raise ValueError(
            "runtime_defaults.future_auto_created_blocks_intake_enabled must be a boolean."
        )

    return {
        "component_1_goal_cases": component_1_goal_cases,
        "component_4_goal_cases": component_4_goal_cases,
        "future_auto_created_blocks_intake_enabled": future_intake_enabled,
    }


def _validate_study_sim_fixture(data: object) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("study_sim fixture must be an object.")

    fixture = cast("dict[str, object]", data)
    primary_reviewers = _require_string_map(
        fixture.get("primary_reviewers_by_role"),
        field="primary_reviewers_by_role",
    )
    replacement_reviewers = _require_string_map(
        fixture.get("replacement_reviewers_by_role"),
        field="replacement_reviewers_by_role",
    )

    cohort_raters = _require_string_array(fixture.get("cohort_raters"), field="cohort_raters")
    active_secondary_review_pool = _require_string_array(
        fixture.get("active_secondary_review_pool"),
        field="active_secondary_review_pool",
    )
    runtime_defaults = _require_runtime_defaults(fixture.get("runtime_defaults"))

    block_plans = fixture.get("cohort_block_case_plans")
    if not isinstance(block_plans, dict):
        raise ValueError("cohort_block_case_plans must be an object.")
    block_plan_mapping = cast("dict[object, object]", block_plans)
    for block_number, plans in block_plan_mapping.items():
        if not isinstance(block_number, str) or not block_number.isdigit():
            raise ValueError("cohort_block_case_plans keys must be block number strings.")
        if not isinstance(plans, list) or not plans:
            raise ValueError(f"cohort_block_case_plans.{block_number} must be a non-empty array.")
        plan_items = cast("list[object]", plans)
        for index, plan in enumerate(plan_items):
            if not isinstance(plan, dict):
                raise ValueError(
                    f"cohort_block_case_plans.{block_number}[{index}] must be an object."
                )
            plan_mapping = cast("dict[str, object]", plan)
            for field in ("label", "creator_username", "mrn", "procedure_name"):
                if not isinstance(plan_mapping.get(field), str) or not plan_mapping[field]:
                    raise ValueError(
                        f"cohort_block_case_plans.{block_number}[{index}].{field} "
                        "must be a non-empty string."
                    )
            if not str(plan_mapping["mrn"]).startswith("DEMO"):
                raise ValueError("Use only DEMO record numbers in the study simulation.")
            _require_string_map(
                plan_mapping.get("reviewers_by_role"),
                field=f"cohort_block_case_plans.{block_number}[{index}].reviewers_by_role",
            )

    return {
        "primary_reviewers_by_role": primary_reviewers,
        "cohort_raters": cohort_raters,
        "active_secondary_review_pool": active_secondary_review_pool,
        "runtime_defaults": runtime_defaults,
        "replacement_reviewers_by_role": replacement_reviewers,
        "cohort_block_case_plans": block_plans,
    }


@cache
def load_study_sim_fixture() -> dict[str, Any]:
    with _FIXTURE_PATH.open(encoding="utf-8") as fixture_file:
        return _validate_study_sim_fixture(json.load(fixture_file))
