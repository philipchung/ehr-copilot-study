"""Subset selection service."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from math import fabs
from random import SystemRandom
from typing import Any, Protocol
from uuid import UUID

from sqlmodel import Session, select
from study_app.config import Settings
from study_app.db import advisory_lock
from study_app.domain_errors import DomainInvariantError
from study_app.models import Case, CaseStatus, SubsetDecision
from study_app.services.runtime_settings import get_or_create_runtime_settings
from study_app.services.study_clock import now as study_now
from study_app.specialties import SURGICAL_SPECIALTY_VALUES
from study_app.sqltypes import sql_attr
from study_app.study_algorithm_defaults import (
    SUBSET_ANES_A_PROPORTIONALITY_WEIGHT,
    SUBSET_SPECIALTY_BALANCE_WEIGHT,
    SUBSET_TARGET_FRACTION_WEIGHT,
)

SUBSET_LOCK_KEY = 17_031_001
_TIE_BREAKER = SystemRandom()


class _SubsetCaseLike(Protocol):
    id: UUID
    anes_a_user_id: UUID
    surgical_specialty: str


@dataclass(frozen=True)
class SubsetSelectionWeights:
    target_fraction_weight: float = SUBSET_TARGET_FRACTION_WEIGHT
    specialty_balance_weight: float = SUBSET_SPECIALTY_BALANCE_WEIGHT
    anes_a_proportionality_weight: float = SUBSET_ANES_A_PROPORTIONALITY_WEIGHT


DEFAULT_SUBSET_SELECTION_WEIGHTS = SubsetSelectionWeights()


@dataclass(frozen=True)
class SubsetDecisionReconciliationResult:
    existing_decisions: int = 0
    already_consistent_cases: int = 0
    repaired_cases: int = 0
    created_decisions: int = 0
    skipped_missing_cache_cases: int = 0


def subset_selection_weights_from_settings(settings: Settings) -> SubsetSelectionWeights:
    return SubsetSelectionWeights(
        target_fraction_weight=settings.subset_selection_target_fraction_weight,
        specialty_balance_weight=settings.subset_selection_specialty_balance_weight,
        anes_a_proportionality_weight=settings.subset_selection_anes_a_proportionality_weight,
    )


def _default_total_study_specialties() -> int:
    return max(len(SURGICAL_SPECIALTY_VALUES), 1)


def _default_subset_tie_breaker() -> bool:
    return bool(_TIE_BREAKER.choice([True, False]))


def compute_subset_decision(
    *,
    decision_cohort_cases: Sequence[_SubsetCaseLike],
    selected_case_ids: set[UUID],
    candidate_case: _SubsetCaseLike,
    component_1_goal_cases: int,
    component_4_goal_cases: int,
    total_study_specialties: int | None = None,
    tie_breaker: Callable[[], bool] | None = None,
    weights: SubsetSelectionWeights | None = None,
) -> tuple[bool, dict[str, Any]]:
    resolved_weights = weights or DEFAULT_SUBSET_SELECTION_WEIGHTS
    selected_case_ids = {case_id for case_id in selected_case_ids if case_id != candidate_case.id}
    candidate_in_cohort = False
    cohort_cases: list[_SubsetCaseLike] = []
    seen_case_ids: set[UUID] = set()
    for row in decision_cohort_cases:
        if row.id in seen_case_ids:
            continue
        seen_case_ids.add(row.id)
        cohort_cases.append(row)
        if row.id == candidate_case.id:
            candidate_in_cohort = True
    if not candidate_in_cohort:
        cohort_cases.append(candidate_case)

    n = len(cohort_cases)
    prior_decided_count = len([row for row in cohort_cases if row.id != candidate_case.id])

    selected_cases = [row for row in cohort_cases if row.id in selected_case_ids]
    m = len(selected_cases)

    specialty_selected = Counter()
    rater_selected = Counter()
    accrual_by_rater = Counter()

    for row in cohort_cases:
        accrual_by_rater[row.anes_a_user_id] += 1
    for selected_case in selected_cases:
        specialty_selected[selected_case.surgical_specialty] += 1
        rater_selected[selected_case.anes_a_user_id] += 1

    component_1_goal = max(component_1_goal_cases, 1)
    component_4_goal = max(component_4_goal_cases, 1)
    total_specialties = max(total_study_specialties or _default_total_study_specialties(), 1)
    target_fraction = component_4_goal / component_1_goal
    target_m = target_fraction * n
    specialty_pi = 1 / total_specialties
    target_specialty = target_m * specialty_pi
    rater_fraction = accrual_by_rater[candidate_case.anes_a_user_id] / max(n, 1)
    target_rater = target_m * rater_fraction

    specialty_count = specialty_selected[candidate_case.surgical_specialty]
    rater_count = rater_selected[candidate_case.anes_a_user_id]

    l_select = (
        resolved_weights.target_fraction_weight * fabs((m + 1) - target_m)
        + resolved_weights.specialty_balance_weight * fabs((specialty_count + 1) - target_specialty)
        + resolved_weights.anes_a_proportionality_weight * fabs((rater_count + 1) - target_rater)
    )
    l_skip = (
        resolved_weights.target_fraction_weight * fabs(m - target_m)
        + resolved_weights.specialty_balance_weight * fabs(specialty_count - target_specialty)
        + resolved_weights.anes_a_proportionality_weight * fabs(rater_count - target_rater)
    )
    decision_index = prior_decided_count + 1
    prior_selected_count = m
    remaining_subset_slots = max(component_4_goal - prior_selected_count, 0)
    expected_remaining_decisions_including_candidate = max(
        component_1_goal - prior_decided_count,
        1,
    )
    tie_occurred = l_select == l_skip
    tie_break_result: bool | None = None
    force_select_to_meet_quota = (
        remaining_subset_slots > 0
        and remaining_subset_slots >= expected_remaining_decisions_including_candidate
    )
    resolved_tie_breaker = tie_breaker or _default_subset_tie_breaker
    if prior_selected_count >= component_4_goal:
        selected = False
    elif force_select_to_meet_quota:
        selected = True
    elif l_select < l_skip:
        selected = True
    elif l_select > l_skip:
        selected = False
    else:
        tie_break_result = bool(resolved_tie_breaker())
        selected = tie_break_result

    return selected, {
        "n": n,
        "m": m,
        "component_1_goal_cases": component_1_goal,
        "component_4_goal_cases": component_4_goal,
        "target_fraction": target_fraction,
        "target_m": target_m,
        "specialty": candidate_case.surgical_specialty,
        "specialty_target_fraction": specialty_pi,
        "total_study_specialties": total_specialties,
        "target_specialty": target_specialty,
        "target_rater": target_rater,
        "l_select": l_select,
        "l_skip": l_skip,
        "tie_occurred": tie_occurred,
        "tie_break_result": tie_break_result,
        "prior_decided_count": prior_decided_count,
        "prior_selected_count": prior_selected_count,
        "decision_index": decision_index,
        "expected_remaining_decisions_including_candidate": (
            expected_remaining_decisions_including_candidate
        ),
        "remaining_subset_slots": remaining_subset_slots,
        "force_select_to_meet_quota": force_select_to_meet_quota,
        "weights": {
            "target_fraction_weight": resolved_weights.target_fraction_weight,
            "specialty_balance_weight": resolved_weights.specialty_balance_weight,
            "anes_a_proportionality_weight": resolved_weights.anes_a_proportionality_weight,
        },
    }


def reconcile_case_subset_decision(
    session: Session,
    *,
    case: Case,
    decision: SubsetDecision,
    updated_at: datetime,
) -> None:
    if case.subset_selected == decision.selected and case.subset_locked_at == decision.decided_at:
        return
    case.subset_selected = decision.selected
    case.subset_locked_at = decision.decided_at
    case.updated_at = updated_at
    session.add(case)


def reconcile_all_case_subset_decisions(
    session: Session,
    *,
    updated_at: datetime,
    create_missing_decisions_from_case_cache: bool = True,
) -> SubsetDecisionReconciliationResult:
    existing_decisions = list(
        session.exec(
            select(SubsetDecision).order_by(
                sql_attr(SubsetDecision.decided_at),
                sql_attr(SubsetDecision.created_at),
                sql_attr(SubsetDecision.id),
            )
        ).all()
    )
    case_ids_with_decisions = {decision.case_id for decision in existing_decisions}
    cases_by_id = (
        {
            case.id: case
            for case in session.exec(
                select(Case).where(sql_attr(Case.id).in_(case_ids_with_decisions))
            ).all()
        }
        if case_ids_with_decisions
        else {}
    )

    already_consistent_cases = 0
    repaired_cases = 0
    for decision in existing_decisions:
        case = cases_by_id.get(decision.case_id)
        if case is None:
            continue
        was_consistent = (
            case.subset_selected == decision.selected
            and case.subset_locked_at == decision.decided_at
        )
        reconcile_case_subset_decision(
            session,
            case=case,
            decision=decision,
            updated_at=updated_at,
        )
        if was_consistent:
            already_consistent_cases += 1
        else:
            repaired_cases += 1

    created_decisions = 0
    skipped_missing_cache_cases = 0
    if create_missing_decisions_from_case_cache:
        cache_only_cases = list(
            session.exec(select(Case).where(~sql_attr(Case.id).in_(case_ids_with_decisions))).all()
        )
        for case in cache_only_cases:
            if case.subset_selected is None and case.subset_locked_at is None:
                continue
            if case.subset_selected is None or case.subset_locked_at is None:
                skipped_missing_cache_cases += 1
                continue
            decision = SubsetDecision(
                created_at=case.subset_locked_at,
                updated_at=updated_at,
                case_id=case.id,
                selected=case.subset_selected,
                algorithm_snapshot_json={
                    "source": "case_cache_backfill",
                    "backfilled_at": updated_at.isoformat(),
                },
                decided_by_user_id=None,
                decided_at=case.subset_locked_at,
            )
            session.add(decision)
            reconcile_case_subset_decision(
                session,
                case=case,
                decision=decision,
                updated_at=updated_at,
            )
            created_decisions += 1

    return SubsetDecisionReconciliationResult(
        existing_decisions=len(existing_decisions),
        already_consistent_cases=already_consistent_cases,
        repaired_cases=repaired_cases,
        created_decisions=created_decisions,
        skipped_missing_cache_cases=skipped_missing_cache_cases,
    )


def decide_subset_for_case(
    session: Session,
    *,
    settings: Settings,
    case_id: UUID,
    actor_user_id: UUID | None = None,
    create_if_missing: bool = True,
) -> SubsetDecision:
    with advisory_lock(session, SUBSET_LOCK_KEY):
        now = study_now(session, settings=settings)
        runtime = get_or_create_runtime_settings(session, settings=settings)
        case = session.get(Case, case_id)
        if case is None:
            raise DomainInvariantError(f"Case {case_id} is missing for subset selection.")
        existing = session.exec(
            select(SubsetDecision).where(SubsetDecision.case_id == case_id)
        ).first()
        if existing is not None:
            reconcile_case_subset_decision(
                session,
                case=case,
                decision=existing,
                updated_at=now,
            )
            return existing
        if not create_if_missing or case.subset_locked_at is not None:
            raise DomainInvariantError("Subset decision is missing for this case.")

        prior_decisions = list(
            session.exec(
                select(SubsetDecision)
                .where(SubsetDecision.case_id != case_id)
                .order_by(
                    sql_attr(SubsetDecision.decided_at),
                    sql_attr(SubsetDecision.created_at),
                    sql_attr(SubsetDecision.id),
                )
            ).all()
        )
        prior_case_ids = [decision.case_id for decision in prior_decisions]
        prior_cases_by_id = (
            {
                prior_case.id: prior_case
                for prior_case in session.exec(
                    select(Case).where(sql_attr(Case.id).in_(prior_case_ids))
                ).all()
            }
            if prior_case_ids
            else {}
        )
        decision_cohort_cases: list[Case] = []
        selected_case_ids = {decision.case_id for decision in prior_decisions if decision.selected}
        for decision in prior_decisions:
            prior_case = prior_cases_by_id.get(decision.case_id)
            if prior_case is None:
                raise DomainInvariantError(
                    f"Case {decision.case_id} is missing for subset decision."
                )
            reconcile_case_subset_decision(
                session,
                case=prior_case,
                decision=decision,
                updated_at=now,
            )
            decision_cohort_cases.append(prior_case)

        selected, snapshot = compute_subset_decision(
            decision_cohort_cases=decision_cohort_cases,
            selected_case_ids=selected_case_ids,
            candidate_case=case,
            component_1_goal_cases=runtime.component_1_goal_cases,
            component_4_goal_cases=runtime.component_4_goal_cases,
            total_study_specialties=_default_total_study_specialties(),
            tie_breaker=_default_subset_tie_breaker,
            weights=subset_selection_weights_from_settings(settings),
        )

        decision = SubsetDecision(
            created_at=now,
            updated_at=now,
            case_id=case.id,
            selected=selected,
            algorithm_snapshot_json=snapshot,
            decided_by_user_id=actor_user_id,
            decided_at=now,
        )
        session.add(decision)
        case.subset_selected = selected
        case.subset_locked_at = decision.decided_at
        case.status = CaseStatus.CASE_PHASE_1_ACTIVE if selected else CaseStatus.CASE_PHASE_1_READY
        case.updated_at = now
        session.add(case)
        return decision
