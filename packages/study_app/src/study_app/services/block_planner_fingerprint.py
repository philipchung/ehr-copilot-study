"""Planner input fingerprint helpers."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from sqlmodel import Session
from study_app.models import Case, StudyBlock, StudyRole
from study_app.services.assignments import (
    _eligible_users,
    planner_assignment_ledger_updated_at,
    planner_countable_assignment_count,
)
from study_app.services.block_planner_shared import (
    TASK_KEY_TO_ROLE,
    _coerce_utc,
    _normalize_exclusions_json,
    case_role_slots,
)
from study_app.services.planner_exclusions import active_prior_review_exposure_override_user_ids
from study_app.services.task_restrictions import active_task_restriction_map

PLANNER_ALGORITHM = "hybrid-block-v1"


def _datetime_json(value: datetime | None) -> str | None:
    return _coerce_utc(value).isoformat() if value is not None else None


def planner_restriction_exclusions_json(
    session: Session,
    *,
    cases: list[Case],
) -> dict[str, dict[str, list[str]]]:
    restriction_map = active_task_restriction_map(
        session,
        case_ids={case.id for case in cases},
    )
    exclusions: dict[str, dict[str, list[str]]] = {}
    for (case_id, task_key), restrictions in restriction_map.items():
        case_bucket = exclusions.setdefault(str(case_id), {})
        case_bucket[task_key] = sorted(
            {str(restriction.restricted_user_id) for restriction in restrictions}
        )
    return exclusions


def planner_prior_review_exposure_overrides_json(
    session: Session,
    *,
    cases: list[Case],
) -> dict[str, dict[str, list[str]]]:
    overrides: dict[str, dict[str, list[str]]] = {}
    for case in cases:
        for slot in case_role_slots(case):
            user_ids = active_prior_review_exposure_override_user_ids(
                session,
                case=case,
                task_key=slot.task_key,
            )
            if not user_ids:
                continue
            case_bucket = overrides.setdefault(str(case.id), {})
            case_bucket[slot.task_key] = sorted(str(user_id) for user_id in user_ids)
    return overrides


def planner_environment_fingerprint(
    session: Session,
    *,
    block: StudyBlock,
    cases: list[Case],
    source_updated_at: datetime,
    scoring_weights_json: dict[str, float],
    restriction_exclusions_json: dict[str, dict[str, list[str]]] | None = None,
) -> dict[str, Any]:
    normalized_restrictions = _normalize_exclusions_json(
        restriction_exclusions_json
        if restriction_exclusions_json is not None
        else planner_restriction_exclusions_json(session, cases=cases)
    )
    normalized_prior_review_overrides = _normalize_exclusions_json(
        planner_prior_review_exposure_overrides_json(session, cases=cases)
    )
    active_secondary_pool = {
        role.value: sorted(
            (
                {"id": str(user.id), "username": user.username}
                for user in _eligible_users(session, role, excluded_user_ids=set())
            ),
            key=lambda user_payload: (user_payload["username"], user_payload["id"]),
        )
        for role in TASK_KEY_TO_ROLE.values()
    }
    ledger_updated_at = planner_assignment_ledger_updated_at(session)
    payload: dict[str, Any] = {
        "version": 4,
        "planner_algorithm": PLANNER_ALGORITHM,
        "block_id": str(block.id),
        "source_updated_at": _datetime_json(source_updated_at),
        "scoring_weights": scoring_weights_json,
        "active_secondary_pool": active_secondary_pool,
        "restriction_exclusions": normalized_restrictions,
        "prior_review_exposure_overrides": normalized_prior_review_overrides,
        "assignment_ledger_updated_at": _datetime_json(ledger_updated_at),
        "planner_countable_assignment_count": planner_countable_assignment_count(session),
        "planner_roles": sorted(role.value for role in (StudyRole.B, StudyRole.C, StudyRole.D)),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return {
        "version": 4,
        "hash": hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
        "payload": payload,
    }
