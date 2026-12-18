from __future__ import annotations

import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import combinations, permutations, product
from uuid import UUID, uuid4

import pytest
from study_app.models import CaseStatus, StudyRole
from study_app.services.block_planner_engine import (
    ASSIGNMENT_DIRECTED_DYAD_WEIGHT,
    ASSIGNMENT_LOAD_WEIGHT,
    ASSIGNMENT_RECIPROCAL_DYAD_WEIGHT,
    ASSIGNMENT_SPECIALTY_WEIGHT,
    DEFAULT_PLANNER_SCORING_WEIGHTS,
    PlannerPreparedCase,
    PlannerScoringWeights,
    choose_planned_assignments,
    choose_planned_assignments_with_trace,
)
from study_app.services.selection import (
    DEFAULT_SUBSET_SELECTION_WEIGHTS,
    SubsetSelectionWeights,
    compute_subset_decision,
)
from study_app.specialties import SURGICAL_SPECIALTY_VALUES

from study_app import study_algorithm_defaults as algorithm_defaults


@dataclass(frozen=True)
class SelectionStubCase:
    id: UUID
    anes_a_user_id: UUID
    surgical_specialty: str


@dataclass(frozen=True)
class PlannerStubCase:
    id: UUID
    public_id_root: int
    anes_a_user_id: UUID
    surgical_specialty: str
    subset_selected: bool | None
    procedure_date: date
    index_accrued_at: datetime
    updated_at: datetime
    status: CaseStatus


@dataclass(frozen=True)
class PlannerStubUser:
    id: UUID
    username: str


def _selection_case(rater_id: UUID, specialty: str) -> SelectionStubCase:
    return SelectionStubCase(
        id=uuid4(),
        anes_a_user_id=rater_id,
        surgical_specialty=specialty,
    )


def test_algorithm_weight_defaults_match_canonical_constants() -> None:
    assert SubsetSelectionWeights() == DEFAULT_SUBSET_SELECTION_WEIGHTS
    assert DEFAULT_SUBSET_SELECTION_WEIGHTS == SubsetSelectionWeights(
        target_fraction_weight=algorithm_defaults.SUBSET_TARGET_FRACTION_WEIGHT,
        specialty_balance_weight=algorithm_defaults.SUBSET_SPECIALTY_BALANCE_WEIGHT,
        anes_a_proportionality_weight=(algorithm_defaults.SUBSET_ANES_A_PROPORTIONALITY_WEIGHT),
    )

    assert PlannerScoringWeights() == DEFAULT_PLANNER_SCORING_WEIGHTS
    assert DEFAULT_PLANNER_SCORING_WEIGHTS == PlannerScoringWeights(
        load_balance_weight=algorithm_defaults.ASSIGNMENT_LOAD_WEIGHT,
        directed_dyad_weight=algorithm_defaults.ASSIGNMENT_DIRECTED_DYAD_WEIGHT,
        reciprocal_dyad_weight=algorithm_defaults.ASSIGNMENT_RECIPROCAL_DYAD_WEIGHT,
        specialty_exposure_weight=algorithm_defaults.ASSIGNMENT_SPECIALTY_EXPOSURE_WEIGHT,
    )

    assert ASSIGNMENT_LOAD_WEIGHT == algorithm_defaults.ASSIGNMENT_LOAD_WEIGHT
    assert ASSIGNMENT_DIRECTED_DYAD_WEIGHT == algorithm_defaults.ASSIGNMENT_DIRECTED_DYAD_WEIGHT
    assert ASSIGNMENT_RECIPROCAL_DYAD_WEIGHT == algorithm_defaults.ASSIGNMENT_RECIPROCAL_DYAD_WEIGHT
    assert ASSIGNMENT_SPECIALTY_WEIGHT == algorithm_defaults.ASSIGNMENT_SPECIALTY_EXPOSURE_WEIGHT


def test_production_hyperparameter_defaults_are_pinned_to_literal_setting() -> None:
    assert (
        algorithm_defaults.PRODUCTION_HYPERPARAMETER_SETTING_KEY
        == "x1--3_y1-0_z0-0_a1--5_b1-6_c1-0_d1-3"
    )
    assert algorithm_defaults.SUBSET_TARGET_FRACTION_WEIGHT == pytest.approx(0.2612038749637415)
    assert algorithm_defaults.SUBSET_SPECIALTY_BALANCE_WEIGHT == pytest.approx(0.7387961250362586)
    assert algorithm_defaults.SUBSET_ANES_A_PROPORTIONALITY_WEIGHT == pytest.approx(0.0)
    assert algorithm_defaults.ASSIGNMENT_LOAD_WEIGHT == pytest.approx(0.014725005751381429)
    assert algorithm_defaults.ASSIGNMENT_DIRECTED_DYAD_WEIGHT == pytest.approx(0.666377690868014)
    assert algorithm_defaults.ASSIGNMENT_RECIPROCAL_DYAD_WEIGHT == pytest.approx(
        0.08329721135850177
    )
    assert algorithm_defaults.ASSIGNMENT_SPECIALTY_EXPOSURE_WEIGHT == pytest.approx(
        0.23560009202210283
    )


def test_algorithm_defaults_import_does_not_eagerly_import_app_stack() -> None:
    script = (
        "import sys;"
        "import study_app.study_algorithm_defaults;"
        "print('study_app.app' in sys.modules, 'fastapi' in sys.modules)"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        check=True,
        capture_output=True,
        text=True,
    )

    assert result.stdout.strip() == "False False"


def _simulate_subset_sequence(
    cases: list[SelectionStubCase],
    *,
    component_1_goal_cases: int,
    component_4_goal_cases: int,
    total_study_specialties: int,
) -> tuple[UUID, ...]:
    finalized: list[SelectionStubCase] = []
    selected_ids: set[UUID] = set()
    for case in cases:
        selected, _snapshot = compute_subset_decision(
            decision_cohort_cases=finalized,
            selected_case_ids=selected_ids,
            candidate_case=case,
            component_1_goal_cases=component_1_goal_cases,
            component_4_goal_cases=component_4_goal_cases,
            total_study_specialties=total_study_specialties,
            tie_breaker=lambda: False,
        )
        finalized.append(case)
        if selected:
            selected_ids.add(case.id)
    return tuple(sorted(selected_ids, key=str))


def _find_tie_state() -> tuple[
    list[SelectionStubCase],
    set[UUID],
    SelectionStubCase,
    int,
    int,
]:
    specialties = tuple(SURGICAL_SPECIALTY_VALUES[:2])
    rater_ids = (uuid4(), uuid4())
    attr_options = list(product(rater_ids, specialties))
    total_study_specialties = len(specialties)
    for component_1_goal_cases in range(2, 8):
        for component_4_goal_cases in range(1, component_1_goal_cases):
            for prior_count in range(0, 4):
                for prior_attrs in product(attr_options, repeat=prior_count):
                    prior_cases = [
                        _selection_case(rater_id, specialty) for rater_id, specialty in prior_attrs
                    ]
                    for selected_positions in range(1 << prior_count):
                        selected_case_ids = {
                            prior_cases[index].id
                            for index in range(prior_count)
                            if selected_positions & (1 << index)
                        }
                        if len(selected_case_ids) >= component_4_goal_cases:
                            continue
                        for candidate_attr in attr_options:
                            candidate = _selection_case(*candidate_attr)
                            selected, snapshot = compute_subset_decision(
                                decision_cohort_cases=prior_cases,
                                selected_case_ids=selected_case_ids,
                                candidate_case=candidate,
                                component_1_goal_cases=component_1_goal_cases,
                                component_4_goal_cases=component_4_goal_cases,
                                total_study_specialties=total_study_specialties,
                                tie_breaker=lambda: True,
                                weights=SubsetSelectionWeights(
                                    target_fraction_weight=0.0,
                                    specialty_balance_weight=1.0,
                                    anes_a_proportionality_weight=0.0,
                                ),
                            )
                            if (
                                snapshot["tie_occurred"]
                                and not snapshot["force_select_to_meet_quota"]
                                and selected
                            ):
                                return (
                                    prior_cases,
                                    selected_case_ids,
                                    candidate,
                                    component_1_goal_cases,
                                    component_4_goal_cases,
                                )
    raise AssertionError("Expected to find a tie state for subset selection")


def _find_order_sensitive_sequence() -> tuple[
    list[SelectionStubCase],
    tuple[int, ...],
    tuple[int, ...],
    int,
    int,
]:
    specialties = tuple(SURGICAL_SPECIALTY_VALUES[:2])
    rater_ids = (uuid4(), uuid4())
    attr_options = [(rater_id, specialty) for rater_id in rater_ids for specialty in specialties]
    total_study_specialties = len(specialties)
    for component_1_goal_cases in range(2, 8):
        for component_4_goal_cases in range(1, component_1_goal_cases):
            for case_count in (3, 4):
                for attr_combo in combinations(attr_options, case_count):
                    cases = [
                        _selection_case(rater_id, specialty) for rater_id, specialty in attr_combo
                    ]
                    for order_a, order_b in combinations(permutations(range(case_count)), 2):
                        selected_a = _simulate_subset_sequence(
                            [cases[index] for index in order_a],
                            component_1_goal_cases=component_1_goal_cases,
                            component_4_goal_cases=component_4_goal_cases,
                            total_study_specialties=total_study_specialties,
                        )
                        selected_b = _simulate_subset_sequence(
                            [cases[index] for index in order_b],
                            component_1_goal_cases=component_1_goal_cases,
                            component_4_goal_cases=component_4_goal_cases,
                            total_study_specialties=total_study_specialties,
                        )
                        if selected_a != selected_b:
                            return (
                                cases,
                                tuple(order_a),
                                tuple(order_b),
                                component_1_goal_cases,
                                component_4_goal_cases,
                            )
    raise AssertionError("Expected to find an order-sensitive subset-selection sequence")


def test_compute_subset_decision_uses_catalog_specialty_count() -> None:
    candidate = _selection_case(uuid4(), SURGICAL_SPECIALTY_VALUES[0])

    _selected, snapshot = compute_subset_decision(
        decision_cohort_cases=[],
        selected_case_ids=set(),
        candidate_case=candidate,
        component_1_goal_cases=250,
        component_4_goal_cases=60,
    )

    assert snapshot["total_study_specialties"] == len(SURGICAL_SPECIALTY_VALUES)


def test_compute_subset_decision_tie_breaker_is_injectable() -> None:
    prior_cases, selected_case_ids, candidate, component_1_goal_cases, component_4_goal_cases = (
        _find_tie_state()
    )

    selected_true, snapshot_true = compute_subset_decision(
        decision_cohort_cases=prior_cases,
        selected_case_ids=selected_case_ids,
        candidate_case=candidate,
        component_1_goal_cases=component_1_goal_cases,
        component_4_goal_cases=component_4_goal_cases,
        total_study_specialties=2,
        tie_breaker=lambda: True,
        weights=SubsetSelectionWeights(
            target_fraction_weight=0.0,
            specialty_balance_weight=1.0,
            anes_a_proportionality_weight=0.0,
        ),
    )
    selected_false, snapshot_false = compute_subset_decision(
        decision_cohort_cases=prior_cases,
        selected_case_ids=selected_case_ids,
        candidate_case=candidate,
        component_1_goal_cases=component_1_goal_cases,
        component_4_goal_cases=component_4_goal_cases,
        total_study_specialties=2,
        tie_breaker=lambda: False,
        weights=SubsetSelectionWeights(
            target_fraction_weight=0.0,
            specialty_balance_weight=1.0,
            anes_a_proportionality_weight=0.0,
        ),
    )

    assert snapshot_true["tie_occurred"] is True
    assert snapshot_false["tie_occurred"] is True
    assert selected_true is True
    assert snapshot_true["tie_break_result"] is True
    assert selected_false is False
    assert snapshot_false["tie_break_result"] is False


def test_compute_subset_decision_forces_select_when_quota_requires_candidate() -> None:
    prior_case = _selection_case(uuid4(), SURGICAL_SPECIALTY_VALUES[0])
    candidate = _selection_case(uuid4(), SURGICAL_SPECIALTY_VALUES[1])

    selected, snapshot = compute_subset_decision(
        decision_cohort_cases=[prior_case],
        selected_case_ids={prior_case.id},
        candidate_case=candidate,
        component_1_goal_cases=2,
        component_4_goal_cases=2,
    )

    assert snapshot["force_select_to_meet_quota"] is True
    assert snapshot["expected_remaining_decisions_including_candidate"] == 1
    assert snapshot["remaining_subset_slots"] == 1
    assert selected is True


def test_compute_subset_decision_is_order_sensitive_but_reproducible() -> None:
    cases, order_a, order_b, component_1_goal_cases, component_4_goal_cases = (
        _find_order_sensitive_sequence()
    )

    selected_a = _simulate_subset_sequence(
        [cases[index] for index in order_a],
        component_1_goal_cases=component_1_goal_cases,
        component_4_goal_cases=component_4_goal_cases,
        total_study_specialties=2,
    )
    selected_b = _simulate_subset_sequence(
        [cases[index] for index in order_b],
        component_1_goal_cases=component_1_goal_cases,
        component_4_goal_cases=component_4_goal_cases,
        total_study_specialties=2,
    )

    assert selected_a != selected_b
    assert (
        _simulate_subset_sequence(
            [cases[index] for index in order_a],
            component_1_goal_cases=component_1_goal_cases,
            component_4_goal_cases=component_4_goal_cases,
            total_study_specialties=2,
        )
        == selected_a
    )


def test_compute_subset_decision_accepts_explicit_weights() -> None:
    candidate = _selection_case(uuid4(), SURGICAL_SPECIALTY_VALUES[0])

    _selected, snapshot = compute_subset_decision(
        decision_cohort_cases=[],
        selected_case_ids=set(),
        candidate_case=candidate,
        component_1_goal_cases=2,
        component_4_goal_cases=1,
        total_study_specialties=2,
        tie_breaker=lambda: False,
        weights=SubsetSelectionWeights(
            target_fraction_weight=10.0,
            specialty_balance_weight=0.0,
            anes_a_proportionality_weight=0.0,
        ),
    )

    assert snapshot["l_select"] == pytest.approx(5.0)
    assert snapshot["l_skip"] == pytest.approx(5.0)
    assert snapshot["weights"] == {
        "target_fraction_weight": 10.0,
        "specialty_balance_weight": 0.0,
        "anes_a_proportionality_weight": 0.0,
    }


def test_compute_subset_decision_is_invariant_to_common_weight_scaling() -> None:
    candidate = _selection_case(uuid4(), SURGICAL_SPECIALTY_VALUES[0])
    finalized_cases = [
        _selection_case(uuid4(), SURGICAL_SPECIALTY_VALUES[0]),
        _selection_case(uuid4(), SURGICAL_SPECIALTY_VALUES[1]),
    ]
    selected_case_ids = {finalized_cases[0].id}

    selected_a, snapshot_a = compute_subset_decision(
        decision_cohort_cases=finalized_cases,
        selected_case_ids=selected_case_ids,
        candidate_case=candidate,
        component_1_goal_cases=4,
        component_4_goal_cases=2,
        total_study_specialties=2,
        tie_breaker=lambda: False,
        weights=SubsetSelectionWeights(
            target_fraction_weight=0.1,
            specialty_balance_weight=0.6,
            anes_a_proportionality_weight=0.3,
        ),
    )
    selected_b, snapshot_b = compute_subset_decision(
        decision_cohort_cases=finalized_cases,
        selected_case_ids=selected_case_ids,
        candidate_case=candidate,
        component_1_goal_cases=4,
        component_4_goal_cases=2,
        total_study_specialties=2,
        tie_breaker=lambda: False,
        weights=SubsetSelectionWeights(
            target_fraction_weight=1.0,
            specialty_balance_weight=6.0,
            anes_a_proportionality_weight=3.0,
        ),
    )

    assert selected_a == selected_b
    assert snapshot_b["l_select"] == pytest.approx(snapshot_a["l_select"] * 10)
    assert snapshot_b["l_skip"] == pytest.approx(snapshot_a["l_skip"] * 10)


def test_choose_planned_assignments_with_trace_matches_public_api_and_decomposes_scores() -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    anes_a_user_id = uuid4()
    fixed_secondary_user_id = uuid4()
    candidate_b = PlannerStubUser(id=uuid4(), username="b-candidate")
    candidate_d = PlannerStubUser(id=uuid4(), username="d-candidate")
    prepared_case = PlannerPreparedCase(
        case=PlannerStubCase(
            id=case_id,
            public_id_root=103,
            anes_a_user_id=anes_a_user_id,
            surgical_specialty=SURGICAL_SPECIALTY_VALUES[0],
            subset_selected=True,
            procedure_date=anchor.date(),
            index_accrued_at=anchor,
            updated_at=anchor,
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
        ),
        fixed_assignments={StudyRole.C: fixed_secondary_user_id},
        role_candidates={
            StudyRole.B: [
                PlannerStubUser(id=anes_a_user_id, username="anes-a"),
                candidate_b,
            ],
            StudyRole.D: [
                PlannerStubUser(id=fixed_secondary_user_id, username="fixed-secondary"),
                candidate_d,
            ],
        },
        unresolved_roles=[StudyRole.B, StudyRole.D],
        carry_forward_sort_at=anchor,
        case_sort_id="00010300",
    )

    chosen_only = choose_planned_assignments(
        planning_cases=[prepared_case],
        workload_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        dyad_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        role_targets={role: 0.0 for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_targets={
            (role, SURGICAL_SPECIALTY_VALUES[0]): 0.0
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
    )
    chosen_with_trace, trace = choose_planned_assignments_with_trace(
        planning_cases=[prepared_case],
        workload_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        dyad_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        role_targets={role: 0.0 for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_targets={
            (role, SURGICAL_SPECIALTY_VALUES[0]): 0.0
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
    )

    assert chosen_with_trace == chosen_only
    case_trace = trace.case_traces[case_id]
    assert case_trace.total_score == pytest.approx(
        sum(role_trace.score for role_trace in case_trace.role_traces.values())
    )
    assert trace.total_score == pytest.approx(case_trace.total_score)
    assert trace.total_score == pytest.approx(
        ASSIGNMENT_LOAD_WEIGHT * trace.load_deviation_total
        + ASSIGNMENT_DIRECTED_DYAD_WEIGHT * trace.directed_dyad_penalty_total
        + ASSIGNMENT_RECIPROCAL_DYAD_WEIGHT * trace.reciprocal_dyad_penalty_total
        + ASSIGNMENT_SPECIALTY_WEIGHT * trace.specialty_deviation_total
    )


def test_choose_planned_assignments_trace_totals_ignore_unselected_candidate_groups() -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    selected_candidate = PlannerStubUser(id=uuid4(), username="a-selected")
    unselected_candidate = PlannerStubUser(id=uuid4(), username="z-unselected")

    _chosen, trace = choose_planned_assignments_with_trace(
        planning_cases=[
            PlannerPreparedCase(
                case=PlannerStubCase(
                    id=case_id,
                    public_id_root=104,
                    anes_a_user_id=uuid4(),
                    surgical_specialty=SURGICAL_SPECIALTY_VALUES[0],
                    subset_selected=False,
                    procedure_date=anchor.date(),
                    index_accrued_at=anchor,
                    updated_at=anchor,
                    status=CaseStatus.CASE_PHASE_1_ACTIVE,
                ),
                fixed_assignments={},
                role_candidates={
                    StudyRole.B: [selected_candidate, unselected_candidate],
                    StudyRole.C: [],
                    StudyRole.D: [],
                },
                unresolved_roles=[StudyRole.B],
                carry_forward_sort_at=anchor,
                case_sort_id="00010400",
            )
        ],
        workload_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        dyad_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        role_targets={StudyRole.B: 1.0, StudyRole.C: 0.0, StudyRole.D: 0.0},
        specialty_targets={
            (role, SURGICAL_SPECIALTY_VALUES[0]): 0.0
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
        scoring_weights=PlannerScoringWeights(
            load_balance_weight=1.0,
            directed_dyad_weight=0.0,
            reciprocal_dyad_weight=0.0,
            specialty_exposure_weight=0.0,
        ),
    )

    case_trace = trace.case_traces[case_id]
    assert trace.total_score == pytest.approx(
        sum(role_trace.score for role_trace in case_trace.role_traces.values())
    )
    assert trace.load_deviation_total == pytest.approx(0.0)
    assert trace.load_deviation_max == pytest.approx(1.0)


def test_choose_planned_assignments_accepts_explicit_scoring_weights() -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    candidate_b = PlannerStubUser(id=uuid4(), username="b-candidate")

    chosen, trace = choose_planned_assignments_with_trace(
        planning_cases=[
            PlannerPreparedCase(
                case=PlannerStubCase(
                    id=case_id,
                    public_id_root=104,
                    anes_a_user_id=uuid4(),
                    surgical_specialty=SURGICAL_SPECIALTY_VALUES[0],
                    subset_selected=False,
                    procedure_date=anchor.date(),
                    index_accrued_at=anchor,
                    updated_at=anchor,
                    status=CaseStatus.CASE_PHASE_1_ACTIVE,
                ),
                fixed_assignments={},
                role_candidates={StudyRole.B: [candidate_b], StudyRole.C: [], StudyRole.D: []},
                unresolved_roles=[StudyRole.B],
                carry_forward_sort_at=anchor,
                case_sort_id="00010400",
            )
        ],
        workload_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        dyad_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        role_targets={role: 0.0 for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_targets={
            (role, SURGICAL_SPECIALTY_VALUES[0]): 0.0
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
        scoring_weights=PlannerScoringWeights(
            load_balance_weight=2.0,
            directed_dyad_weight=0.0,
            reciprocal_dyad_weight=0.0,
            specialty_exposure_weight=0.0,
        ),
    )

    assert chosen[case_id] == {StudyRole.B: candidate_b.id}
    assert trace.total_score == pytest.approx(2.0)


def test_choose_planned_assignments_is_invariant_to_common_weight_scaling() -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    candidate_b = PlannerStubUser(id=uuid4(), username="b-candidate")
    chosen_a, trace_a = choose_planned_assignments_with_trace(
        planning_cases=[
            PlannerPreparedCase(
                case=PlannerStubCase(
                    id=case_id,
                    public_id_root=105,
                    anes_a_user_id=uuid4(),
                    surgical_specialty=SURGICAL_SPECIALTY_VALUES[0],
                    subset_selected=False,
                    procedure_date=anchor.date(),
                    index_accrued_at=anchor,
                    updated_at=anchor,
                    status=CaseStatus.CASE_PHASE_1_ACTIVE,
                ),
                fixed_assignments={},
                role_candidates={StudyRole.B: [candidate_b], StudyRole.C: [], StudyRole.D: []},
                unresolved_roles=[StudyRole.B],
                carry_forward_sort_at=anchor,
                case_sort_id="00010500",
            )
        ],
        workload_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        dyad_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        role_targets={role: 0.0 for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_targets={
            (role, SURGICAL_SPECIALTY_VALUES[0]): 0.0
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
        scoring_weights=PlannerScoringWeights(
            load_balance_weight=0.2,
            directed_dyad_weight=0.5,
            reciprocal_dyad_weight=0.0,
            specialty_exposure_weight=0.3,
        ),
    )
    chosen_b, trace_b = choose_planned_assignments_with_trace(
        planning_cases=[
            PlannerPreparedCase(
                case=PlannerStubCase(
                    id=case_id,
                    public_id_root=105,
                    anes_a_user_id=uuid4(),
                    surgical_specialty=SURGICAL_SPECIALTY_VALUES[0],
                    subset_selected=False,
                    procedure_date=anchor.date(),
                    index_accrued_at=anchor,
                    updated_at=anchor,
                    status=CaseStatus.CASE_PHASE_1_ACTIVE,
                ),
                fixed_assignments={},
                role_candidates={StudyRole.B: [candidate_b], StudyRole.C: [], StudyRole.D: []},
                unresolved_roles=[StudyRole.B],
                carry_forward_sort_at=anchor,
                case_sort_id="00010500",
            )
        ],
        workload_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        dyad_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        role_targets={role: 0.0 for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_targets={
            (role, SURGICAL_SPECIALTY_VALUES[0]): 0.0
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
        scoring_weights=PlannerScoringWeights(
            load_balance_weight=2.0,
            directed_dyad_weight=5.0,
            reciprocal_dyad_weight=0.0,
            specialty_exposure_weight=3.0,
        ),
    )

    assert chosen_a == chosen_b
    assert trace_b.total_score == pytest.approx(trace_a.total_score * 10)


def test_choose_planned_assignments_assigns_bcd_jointly_for_subset_case_when_feasible() -> None:
    anchor = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    anes_a_user_id = uuid4()
    candidate_b = PlannerStubUser(id=uuid4(), username="b-candidate")
    candidate_c = PlannerStubUser(id=uuid4(), username="c-candidate")
    candidate_d = PlannerStubUser(id=uuid4(), username="d-candidate")
    prepared_case = PlannerPreparedCase(
        case=PlannerStubCase(
            id=case_id,
            public_id_root=201,
            anes_a_user_id=anes_a_user_id,
            surgical_specialty=SURGICAL_SPECIALTY_VALUES[0],
            subset_selected=True,
            procedure_date=anchor.date(),
            index_accrued_at=anchor,
            updated_at=anchor,
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
        ),
        fixed_assignments={},
        role_candidates={
            StudyRole.B: [candidate_b],
            StudyRole.C: [candidate_c],
            StudyRole.D: [candidate_d],
        },
        unresolved_roles=[StudyRole.B, StudyRole.C, StudyRole.D],
        carry_forward_sort_at=anchor,
        case_sort_id="00020100",
    )

    chosen = choose_planned_assignments(
        planning_cases=[prepared_case],
        workload_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        dyad_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        role_targets={role: 0.0 for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_targets={
            (role, SURGICAL_SPECIALTY_VALUES[0]): 0.0
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
    )

    assert chosen[case_id] == {
        StudyRole.B: candidate_b.id,
        StudyRole.C: candidate_c.id,
        StudyRole.D: candidate_d.id,
    }


def test_choose_planned_assignments_defers_coupled_mutable_cd_when_pair_is_infeasible() -> None:
    anchor = datetime(2030, 3, 17, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    anes_a_user_id = uuid4()
    candidate_b = PlannerStubUser(id=uuid4(), username="b-candidate")
    shared_candidate = PlannerStubUser(id=uuid4(), username="shared-cd")
    prepared_case = PlannerPreparedCase(
        case=PlannerStubCase(
            id=case_id,
            public_id_root=202,
            anes_a_user_id=anes_a_user_id,
            surgical_specialty=SURGICAL_SPECIALTY_VALUES[0],
            subset_selected=True,
            procedure_date=anchor.date(),
            index_accrued_at=anchor,
            updated_at=anchor,
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
        ),
        fixed_assignments={},
        role_candidates={
            StudyRole.B: [candidate_b],
            StudyRole.C: [shared_candidate],
            StudyRole.D: [shared_candidate],
        },
        unresolved_roles=[StudyRole.B, StudyRole.C, StudyRole.D],
        carry_forward_sort_at=anchor,
        case_sort_id="00020200",
    )

    chosen = choose_planned_assignments(
        planning_cases=[prepared_case],
        workload_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        dyad_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        role_targets={role: 0.0 for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_targets={
            (role, SURGICAL_SPECIALTY_VALUES[0]): 0.0
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
    )

    assert chosen[case_id] == {StudyRole.B: candidate_b.id}


def test_choose_planned_assignments_does_not_assign_cd_without_b() -> None:
    anchor = datetime(2030, 3, 18, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    prepared_case = PlannerPreparedCase(
        case=PlannerStubCase(
            id=case_id,
            public_id_root=203,
            anes_a_user_id=uuid4(),
            surgical_specialty=SURGICAL_SPECIALTY_VALUES[0],
            subset_selected=True,
            procedure_date=anchor.date(),
            index_accrued_at=anchor,
            updated_at=anchor,
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
        ),
        fixed_assignments={},
        role_candidates={
            StudyRole.B: [],
            StudyRole.C: [PlannerStubUser(id=uuid4(), username="c-candidate")],
            StudyRole.D: [PlannerStubUser(id=uuid4(), username="d-candidate")],
        },
        unresolved_roles=[StudyRole.B, StudyRole.C, StudyRole.D],
        carry_forward_sort_at=anchor,
        case_sort_id="00020300",
    )

    chosen = choose_planned_assignments(
        planning_cases=[prepared_case],
        workload_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        dyad_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        role_targets={role: 0.0 for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_targets={
            (role, SURGICAL_SPECIALTY_VALUES[0]): 0.0
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
    )

    assert chosen[case_id] == {}


def test_choose_planned_assignments_avoids_locally_good_b_that_blocks_full_subset_tuple() -> None:
    anchor = datetime(2030, 3, 19, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    anes_a_user_id = uuid4()
    locally_good_b = PlannerStubUser(id=uuid4(), username="a-locally-good-b")
    completing_b = PlannerStubUser(id=uuid4(), username="z-completing-b")
    candidate_d = PlannerStubUser(id=uuid4(), username="d-candidate")
    prepared_case = PlannerPreparedCase(
        case=PlannerStubCase(
            id=case_id,
            public_id_root=204,
            anes_a_user_id=anes_a_user_id,
            surgical_specialty=SURGICAL_SPECIALTY_VALUES[0],
            subset_selected=True,
            procedure_date=anchor.date(),
            index_accrued_at=anchor,
            updated_at=anchor,
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
        ),
        fixed_assignments={},
        role_candidates={
            StudyRole.B: [locally_good_b, completing_b],
            StudyRole.C: [locally_good_b],
            StudyRole.D: [candidate_d],
        },
        unresolved_roles=[StudyRole.B, StudyRole.C, StudyRole.D],
        carry_forward_sort_at=anchor,
        case_sort_id="00020400",
    )
    workload_counts = {role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)}
    workload_counts[StudyRole.B][completing_b.id] = 10

    chosen = choose_planned_assignments(
        planning_cases=[prepared_case],
        workload_counts=workload_counts,
        dyad_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        role_targets={role: 0.0 for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_targets={
            (role, SURGICAL_SPECIALTY_VALUES[0]): 0.0
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
        scoring_weights=PlannerScoringWeights(
            load_balance_weight=1.0,
            directed_dyad_weight=0.0,
            reciprocal_dyad_weight=0.0,
            specialty_exposure_weight=0.0,
        ),
    )

    assert chosen[case_id] == {
        StudyRole.B: completing_b.id,
        StudyRole.C: locally_good_b.id,
        StudyRole.D: candidate_d.id,
    }


def test_choose_planned_assignments_is_deterministic_across_repeated_runs() -> None:
    anchor = datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    candidate_b_1 = PlannerStubUser(id=uuid4(), username="b-alpha")
    candidate_b_2 = PlannerStubUser(id=uuid4(), username="b-beta")
    candidate_c = PlannerStubUser(id=uuid4(), username="c-alpha")
    candidate_d = PlannerStubUser(id=uuid4(), username="d-alpha")
    prepared_case = PlannerPreparedCase(
        case=PlannerStubCase(
            id=case_id,
            public_id_root=205,
            anes_a_user_id=uuid4(),
            surgical_specialty=SURGICAL_SPECIALTY_VALUES[0],
            subset_selected=True,
            procedure_date=anchor.date(),
            index_accrued_at=anchor,
            updated_at=anchor,
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
        ),
        fixed_assignments={},
        role_candidates={
            StudyRole.B: [candidate_b_2, candidate_b_1],
            StudyRole.C: [candidate_c],
            StudyRole.D: [candidate_d],
        },
        unresolved_roles=[StudyRole.B, StudyRole.C, StudyRole.D],
        carry_forward_sort_at=anchor,
        case_sort_id="00020500",
    )

    results = []
    for _index in range(5):
        chosen = choose_planned_assignments(
            planning_cases=[prepared_case],
            workload_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
            dyad_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
            specialty_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
            role_targets={role: 0.0 for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
            specialty_targets={
                (role, SURGICAL_SPECIALTY_VALUES[0]): 0.0
                for role in (StudyRole.B, StudyRole.C, StudyRole.D)
            },
        )
        results.append(chosen)

    assert results == [results[0]] * len(results)


def test_choose_planned_assignments_mutates_input_counters_for_chosen_assignments() -> None:
    anchor = datetime(2030, 3, 21, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    anes_a_user_id = uuid4()
    candidate_b = PlannerStubUser(id=uuid4(), username="b-candidate")
    candidate_c = PlannerStubUser(id=uuid4(), username="c-candidate")
    candidate_d = PlannerStubUser(id=uuid4(), username="d-candidate")
    prepared_case = PlannerPreparedCase(
        case=PlannerStubCase(
            id=case_id,
            public_id_root=206,
            anes_a_user_id=anes_a_user_id,
            surgical_specialty=SURGICAL_SPECIALTY_VALUES[0],
            subset_selected=True,
            procedure_date=anchor.date(),
            index_accrued_at=anchor,
            updated_at=anchor,
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
        ),
        fixed_assignments={},
        role_candidates={
            StudyRole.B: [candidate_b],
            StudyRole.C: [candidate_c],
            StudyRole.D: [candidate_d],
        },
        unresolved_roles=[StudyRole.B, StudyRole.C, StudyRole.D],
        carry_forward_sort_at=anchor,
        case_sort_id="00020600",
    )
    workload_counts = {role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)}
    dyad_counts = {role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)}
    specialty_counts = {role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)}

    chosen = choose_planned_assignments(
        planning_cases=[prepared_case],
        workload_counts=workload_counts,
        dyad_counts=dyad_counts,
        specialty_counts=specialty_counts,
        role_targets={role: 0.0 for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_targets={
            (role, SURGICAL_SPECIALTY_VALUES[0]): 0.0
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
    )

    expected = {
        StudyRole.B: candidate_b.id,
        StudyRole.C: candidate_c.id,
        StudyRole.D: candidate_d.id,
    }
    assert chosen[case_id] == expected
    for role, user_id in expected.items():
        assert workload_counts[role][user_id] == 1
        assert dyad_counts[role][(anes_a_user_id, user_id)] == 1
        assert specialty_counts[role][(user_id, SURGICAL_SPECIALTY_VALUES[0])] == 1


def test_choose_planned_assignments_trace_reports_global_max_deviation() -> None:
    anchor = datetime(2030, 3, 22, 12, 0, tzinfo=UTC)
    shared_reviewer = PlannerStubUser(id=uuid4(), username="shared-b")
    cases = [
        PlannerPreparedCase(
            case=PlannerStubCase(
                id=uuid4(),
                public_id_root=300 + index,
                anes_a_user_id=uuid4(),
                surgical_specialty=SURGICAL_SPECIALTY_VALUES[0],
                subset_selected=False,
                procedure_date=anchor.date(),
                index_accrued_at=anchor,
                updated_at=anchor,
                status=CaseStatus.CASE_PHASE_2_ACTIVE,
            ),
            fixed_assignments={},
            role_candidates={StudyRole.B: [shared_reviewer], StudyRole.C: [], StudyRole.D: []},
            unresolved_roles=[StudyRole.B],
            carry_forward_sort_at=anchor,
            case_sort_id=f"00030{index}00",
        )
        for index in range(2)
    ]

    chosen, trace = choose_planned_assignments_with_trace(
        planning_cases=cases,
        workload_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        dyad_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        role_targets={role: 0.0 for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_targets={
            (role, SURGICAL_SPECIALTY_VALUES[0]): 0.0
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
        scoring_weights=PlannerScoringWeights(
            load_balance_weight=1.0,
            directed_dyad_weight=0.0,
            reciprocal_dyad_weight=0.0,
            specialty_exposure_weight=0.0,
        ),
    )

    assert all(mapping == {StudyRole.B: shared_reviewer.id} for mapping in chosen.values())
    assert trace.load_deviation_total == pytest.approx(2.0)
    assert trace.load_deviation_max == pytest.approx(2.0)
