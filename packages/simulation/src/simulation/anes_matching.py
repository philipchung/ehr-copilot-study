"""Pure simulation study helpers for Anes-B/C/D matching validation."""

from __future__ import annotations

import copy
import csv
import hashlib
import json
import math
import pickle
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from random import Random
from tempfile import NamedTemporaryFile
from typing import Any, Literal, cast
from uuid import UUID

from study_app.models import CaseStatus, StudyRole
from study_app.services.block_planner_engine import (
    PlannedAssignmentTrace,
    PlannerPreparedCase,
    PlannerScoringWeights,
    choose_planned_assignments_with_trace,
)
from study_app.services.public_ids import case_public_id_from_root
from study_app.services.selection import (
    DEFAULT_SUBSET_SELECTION_WEIGHTS,
    SubsetSelectionWeights,
)
from study_app.specialties import SURGICAL_SPECIALTY_VALUES

from ._cache_utils import cache_lock as _cache_lock
from ._runtime_fingerprint import trajectory_runtime_fingerprint_payload

try:
    from utils.workspace_paths import anes_matching_run_root
except ModuleNotFoundError:
    import sys

    _fallback_utils_src = Path(__file__).resolve().parents[3] / "utils" / "src"
    if str(_fallback_utils_src) not in sys.path:
        sys.path.insert(0, str(_fallback_utils_src))
    from utils.workspace_paths import anes_matching_run_root

ROLES = (StudyRole.B, StudyRole.C, StudyRole.D)
DEFAULT_OUTPUT_ROOT = anes_matching_run_root()
SUPPORTED_STUDY_WEEKS = (4, 6, 8)
SCENARIO_REGISTRY_VERSION = "v2"
TRAJECTORY_CACHE_SCHEMA_VERSION = "v4"
TRAJECTORY_SEED_POLICY_VERSION = "trajectory-evaluation-split-v1"
PRESET_VERSION = "v1"
FINAL_BLOCK_REQUIRED_ZERO_METRICS = (
    "planner_unassigned_role_count_total",
    "planner_open_role_count_total",
    "planner_freshness_violation_count_total",
    "planner_four_distinct_rater_violations",
)
FINAL_BLOCK_REQUIRED_ZERO_OBSERVED_MAX_METRICS = (
    "cumulative_cases_missing_b",
    "cumulative_subset_cases_missing_cd",
)
REPORTABLE_SCENARIO_METRICS = (
    "cumulative_finalized_cases",
    "cumulative_selected_cases",
    "block_selected_cases",
    "target_subset_fraction_gap",
    "subset_specialty_l1_deviation",
    "subset_specialty_max_abs_deviation",
    "subset_anes_a_rater_l1_deviation",
    "subset_anes_a_rater_max_abs_deviation",
    "subset_tie_count_block",
    "subset_tie_count_cumulative",
    "subset_forced_select_count_block",
    "subset_forced_select_count_cumulative",
    "planner_assigned_role_count_total",
    "planner_assigned_role_count_b",
    "planner_assigned_role_count_c",
    "planner_assigned_role_count_d",
    "planner_unassigned_role_count_total",
    "planner_unassigned_role_count_b",
    "planner_unassigned_role_count_c",
    "planner_unassigned_role_count_d",
    "planner_open_role_count_total",
    "planner_open_role_count_b",
    "planner_open_role_count_c",
    "planner_open_role_count_d",
    "planner_load_deviation_total",
    "planner_load_deviation_max",
    "planner_directed_dyad_penalty_total",
    "planner_directed_dyad_repeat_count",
    "planner_reciprocal_dyad_penalty_total",
    "planner_reciprocal_dyad_penalty_max",
    "planner_specialty_deviation_total",
    "planner_specialty_deviation_max",
    "planner_four_distinct_rater_violations",
    "planner_freshness_violation_count_total",
    "planner_objective_total",
    "planner_deferred_role_count_total",
    "planner_deferred_role_count_b",
    "planner_deferred_role_count_c",
    "planner_deferred_role_count_d",
    "current_cases_missing_b",
    "cumulative_cases_missing_b",
    "current_subset_cases_total",
    "current_subset_cases_missing_b",
    "current_subset_cases_missing_cd",
    "cumulative_subset_cases_missing_cd",
    "current_subset_cases_with_assignments",
    "current_subset_cases_with_full_assignments",
    "current_subset_cases_with_full_cd_assignments",
    "current_subset_cases_with_partial_assignments",
    "current_subset_cases_without_assignments",
    "current_subset_cases_failed_full_assignment",
    "current_subset_cases_deferred",
    "current_subset_cases_deferred_cd",
)


@dataclass(frozen=True)
class RunAcceptancePolicy:
    target_finalized_cases: int
    target_selected_cases: int
    finalized_tolerance_cases: int
    selected_tolerance_cases: int
    required_zero_final_block_metrics: tuple[str, ...]
    required_zero_final_block_observed_max_metrics: tuple[str, ...]


@dataclass(frozen=True)
class ScenarioCalibration:
    config_overrides: dict[str, int | float]


@dataclass(frozen=True)
class StudyPreset:
    weeks: int
    version: str
    config: SimulationConfig
    acceptance_policy: RunAcceptancePolicy
    scenarios: dict[str, ScenarioDefinition]
    calibrations: dict[str, ScenarioCalibration]


@dataclass(frozen=True)
class ScenarioAcceptanceResult:
    scenario_kind: str
    scenario_name: str
    final_block: int
    mean_finalized_cases: float
    mean_selected_cases: float
    finalized_cases_pass: bool
    selected_cases_pass: bool
    zero_metric_pass: bool
    passed: bool


@dataclass(frozen=True)
class SimulationConfig:
    rater_count: int = 30
    block_count: int = 6
    max_a_cases_per_block_per_rater: int = 4
    component_1_goal_cases: int = 250
    component_4_goal_cases: int = 60
    start_date: date = date(2026, 1, 5)
    on_service_probability: float = 0.61
    off_service_grace_probability: float = 0.15
    specialist_preference_share: float = 0.75
    generalist_fraction: float = 0.50
    stable_specialist_fraction: float = 0.25
    rotating_specialist_fraction: float = 0.25
    low_volume_fraction: float = 0.30
    typical_volume_fraction: float = 0.55
    prolific_volume_fraction: float = 0.15
    low_volume_multiplier: float = 0.50
    typical_volume_multiplier: float = 1.00
    prolific_volume_multiplier: float = 1.50
    specialty_dirichlet_concentration: float = 60.0
    bootstrap_resamples: int = 2000
    rotation_window_blocks: int = 2
    rotating_specialist_window_options: tuple[int, ...] = (2, 4)
    carry_forward_fraction: float = 0.35
    rater_frontload_fraction: float = 0.33
    rater_frontload_multiplier: float = 1.75
    rater_frontload_start_block: int = 1
    rater_frontload_end_block: int = 2
    specialty_frontload_weight: float = 4.0
    specialty_frontload_decay_weight: float = 2.0
    specialty_frontload_peak_end_block: int = 2
    specialty_frontload_decay_end_block: int = 3
    additional_prior_caregiver_case_fraction: float = 0.20
    additional_prior_caregiver_max: int = 2

    def __post_init__(self) -> None:
        positive_fields = {
            "rater_count": self.rater_count,
            "block_count": self.block_count,
            "max_a_cases_per_block_per_rater": self.max_a_cases_per_block_per_rater,
            "component_1_goal_cases": self.component_1_goal_cases,
            "component_4_goal_cases": self.component_4_goal_cases,
            "bootstrap_resamples": self.bootstrap_resamples,
            "additional_prior_caregiver_max": self.additional_prior_caregiver_max,
        }
        for field_name, value in positive_fields.items():
            if int(value) <= 0:
                raise ValueError(f"{field_name} must be positive.")
        bounded_fields = {
            "on_service_probability": self.on_service_probability,
            "off_service_grace_probability": self.off_service_grace_probability,
            "specialist_preference_share": self.specialist_preference_share,
            "generalist_fraction": self.generalist_fraction,
            "stable_specialist_fraction": self.stable_specialist_fraction,
            "rotating_specialist_fraction": self.rotating_specialist_fraction,
            "low_volume_fraction": self.low_volume_fraction,
            "typical_volume_fraction": self.typical_volume_fraction,
            "prolific_volume_fraction": self.prolific_volume_fraction,
            "carry_forward_fraction": self.carry_forward_fraction,
            "rater_frontload_fraction": self.rater_frontload_fraction,
            "additional_prior_caregiver_case_fraction": (
                self.additional_prior_caregiver_case_fraction
            ),
        }
        for field_name, value in bounded_fields.items():
            if not 0.0 <= float(value) <= 1.0:
                raise ValueError(f"{field_name} must be between 0 and 1.")
        if not math.isclose(
            self.generalist_fraction
            + self.stable_specialist_fraction
            + self.rotating_specialist_fraction,
            1.0,
            rel_tol=1e-9,
            abs_tol=1e-9,
        ):
            raise ValueError("Rater profile fractions must sum to 1.0.")
        if not math.isclose(
            self.low_volume_fraction + self.typical_volume_fraction + self.prolific_volume_fraction,
            1.0,
            rel_tol=1e-9,
            abs_tol=1e-9,
        ):
            raise ValueError("Volume profile fractions must sum to 1.0.")
        if int(self.rotation_window_blocks) <= 0:
            raise ValueError("rotation_window_blocks must be positive.")
        if not any(int(window) > 0 for window in self.rotating_specialist_window_options):
            raise ValueError("rotating_specialist_window_options must include a positive window.")
        if self.component_4_goal_cases > self.component_1_goal_cases:
            raise ValueError("component_4_goal_cases cannot exceed component_1_goal_cases.")
        if self.additional_prior_caregiver_max < 1:
            raise ValueError("additional_prior_caregiver_max must be positive.")


@dataclass(frozen=True)
class ScenarioDefinition:
    kind: str
    name: str
    description: str
    preset_weeks: int
    specialty_mode: str = "uniform"
    order_permuted: bool = False
    rater_frontload: bool = False
    correlated_skew: bool = False
    carry_forward_pressure: bool = False
    turnover_mode: str = "none"
    turnover_fraction: float = 0.0
    onboarding_fraction: float = 0.0
    onboarding_a_only_share: float = 0.70
    turnon_delay_weeks_options: tuple[int, ...] = ()
    dropout_delay_weeks_options: tuple[int, ...] = ()
    rater_frontload_fraction: float | None = None
    rater_frontload_multiplier: float | None = None
    rater_frontload_start_block: int | None = None
    rater_frontload_end_block: int | None = None
    specialty_frontload_peak_end_block: int | None = None
    specialty_frontload_decay_end_block: int | None = None

    def validate_against(self, *, config: SimulationConfig) -> None:
        if self.preset_weeks != config.block_count:
            raise ValueError(
                f"Scenario {self.kind} is defined for {self.preset_weeks} weeks, "
                f"not {config.block_count}."
            )
        if self.order_permuted:
            raise ValueError("order_permuted scenarios are not supported in this release.")
        if not 0.0 <= self.turnover_fraction <= 1.0:
            raise ValueError("turnover_fraction must be between 0 and 1.")
        if not 0.0 <= self.onboarding_fraction <= 1.0:
            raise ValueError("onboarding_fraction must be between 0 and 1.")
        if not 0.0 <= self.onboarding_a_only_share <= 1.0:
            raise ValueError("onboarding_a_only_share must be between 0 and 1.")
        if self.turnover_mode in {"onboard_only", "dropout_plus_onboarding"} and (
            not self.turnon_delay_weeks_options
        ):
            raise ValueError(
                f"Scenario {self.kind} requires turnon_delay_weeks_options for onboarding."
            )
        if self.turnover_mode in {"dropout_only", "dropout_plus_onboarding"} and (
            not self.dropout_delay_weeks_options
        ):
            raise ValueError(
                f"Scenario {self.kind} requires dropout_delay_weeks_options for dropout."
            )
        start_block = (
            self.rater_frontload_start_block
            if self.rater_frontload_start_block is not None
            else config.rater_frontload_start_block
        )
        end_block = (
            self.rater_frontload_end_block
            if self.rater_frontload_end_block is not None
            else config.rater_frontload_end_block
        )
        if start_block < 1 or end_block < start_block or end_block > config.block_count:
            raise ValueError(f"Scenario {self.kind} has invalid rater frontload bounds.")
        peak_end = (
            self.specialty_frontload_peak_end_block
            if self.specialty_frontload_peak_end_block is not None
            else config.specialty_frontload_peak_end_block
        )
        decay_end = (
            self.specialty_frontload_decay_end_block
            if self.specialty_frontload_decay_end_block is not None
            else config.specialty_frontload_decay_end_block
        )
        if peak_end < 0 or decay_end < peak_end or decay_end > config.block_count:
            raise ValueError(f"Scenario {self.kind} has invalid specialty frontload bounds.")


@dataclass(frozen=True)
class SyntheticUser:
    id: UUID
    username: str
    display_name: str | None = None


@dataclass(frozen=True)
class SyntheticRater:
    id: UUID
    username: str
    profile: str
    volume_profile: str
    volume_multiplier: float
    preferred_specialties: tuple[str, ...]
    preferred_specialties_by_block: tuple[tuple[str, ...], ...]
    specialty_preference_share: float = 0.75
    rotation_window_blocks: int | None = None
    full_study_active_from_block: int = 1
    anes_a_active_from_block: int = 1
    active_through_block: int | None = None


@dataclass
class SyntheticCase:
    id: UUID
    public_id_root: int
    block_id: UUID | None
    accrual_block_id: UUID | None
    anes_a_user_id: UUID
    surgical_specialty: str
    subset_selected: bool | None
    procedure_date: date
    index_accrued_at: datetime
    updated_at: datetime
    status: CaseStatus
    label: str
    prior_caregiver_user_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class PendingCarryForward:
    case: SyntheticCase
    fixed_assignments: dict[StudyRole, UUID]
    unresolved_roles: tuple[StudyRole, ...]


@dataclass(frozen=True)
class ScenarioRunTrajectory:
    block_ids: tuple[UUID, ...]
    raters: tuple[SyntheticRater, ...]
    cases_by_block: tuple[tuple[SyntheticCase, ...], ...]

    def instantiate(
        self,
    ) -> tuple[list[UUID], list[SyntheticRater], dict[int, list[SyntheticCase]]]:
        return (
            list(self.block_ids),
            list(self.raters),
            {
                block_index: copy.deepcopy(list(block_cases))
                for block_index, block_cases in enumerate(self.cases_by_block)
            },
        )


@dataclass(frozen=True)
class _TrajectoryMemoryCacheEntry:
    runtime_fingerprint: dict[str, Any]
    trajectory: ScenarioRunTrajectory


_IN_MEMORY_TRAJECTORY_CACHE: dict[str, _TrajectoryMemoryCacheEntry] = {}


@dataclass
class SimulationSubsetSelectionState:
    finalized_case_count: int = 0
    selected_case_count: int = 0
    accrual_by_rater: Counter[UUID] = field(default_factory=Counter)
    selected_by_rater: Counter[UUID] = field(default_factory=Counter)
    selected_by_specialty: Counter[str] = field(default_factory=Counter)

    def decide_for_candidate(
        self,
        *,
        candidate_case: SyntheticCase,
        component_1_goal_cases: int,
        component_4_goal_cases: int,
        total_study_specialties: int,
        tie_breaker,
        weights: SubsetSelectionWeights | None,
        include_snapshot: bool,
    ) -> tuple[bool, dict[str, Any] | None, bool, bool]:
        resolved_weights = weights or DEFAULT_SUBSET_SELECTION_WEIGHTS
        prior_decided_count = self.finalized_case_count
        prior_selected_count = self.selected_case_count
        n = prior_decided_count + 1
        m = prior_selected_count
        component_1_goal = max(component_1_goal_cases, 1)
        component_4_goal = max(component_4_goal_cases, 1)
        total_specialties = max(total_study_specialties, 1)
        target_fraction = component_4_goal / component_1_goal
        target_m = target_fraction * n
        specialty_pi = 1 / total_specialties
        target_specialty = target_m * specialty_pi
        next_accrual_count = self.accrual_by_rater[candidate_case.anes_a_user_id] + 1
        rater_fraction = next_accrual_count / max(n, 1)
        target_rater = target_m * rater_fraction

        specialty_count = self.selected_by_specialty[candidate_case.surgical_specialty]
        rater_count = self.selected_by_rater[candidate_case.anes_a_user_id]
        l_select = (
            resolved_weights.target_fraction_weight * abs((m + 1) - target_m)
            + resolved_weights.specialty_balance_weight
            * abs((specialty_count + 1) - target_specialty)
            + resolved_weights.anes_a_proportionality_weight * abs((rater_count + 1) - target_rater)
        )
        l_skip = (
            resolved_weights.target_fraction_weight * abs(m - target_m)
            + resolved_weights.specialty_balance_weight * abs(specialty_count - target_specialty)
            + resolved_weights.anes_a_proportionality_weight * abs(rater_count - target_rater)
        )
        decision_index = prior_decided_count + 1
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
        if prior_selected_count >= component_4_goal:
            selected = False
        elif force_select_to_meet_quota:
            selected = True
        elif l_select < l_skip:
            selected = True
        elif l_select > l_skip:
            selected = False
        else:
            tie_break_result = bool(tie_breaker())
            selected = tie_break_result

        self.finalized_case_count = n
        self.accrual_by_rater[candidate_case.anes_a_user_id] += 1
        if selected:
            self.selected_case_count += 1
            self.selected_by_specialty[candidate_case.surgical_specialty] += 1
            self.selected_by_rater[candidate_case.anes_a_user_id] += 1

        snapshot = None
        if include_snapshot:
            snapshot = {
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
                    "anes_a_proportionality_weight": (
                        resolved_weights.anes_a_proportionality_weight
                    ),
                },
            }
        return selected, snapshot, tie_occurred, force_select_to_meet_quota


def _scenario_name(*, kind: str, weeks: int) -> str:
    return f"{kind}_{weeks}wk"


def _study_description(*, weeks: int) -> str:
    return (
        f"{weeks}-week baseline calibrated to the 250/60 study target with realistic "
        "contributor skew and 2-week/4-week specialty rotations."
    )


def _delay_weeks_options(*, weeks: int) -> tuple[int, ...]:
    if weeks == 4:
        return (2,)
    if weeks in {6, 8}:
        return (2, 4)
    raise ValueError(f"Unsupported study duration: {weeks} weeks")


def _study_scenarios_for_weeks(*, weeks: int) -> dict[str, ScenarioDefinition]:
    if weeks not in SUPPORTED_STUDY_WEEKS:
        raise ValueError(f"Unsupported study duration: {weeks} weeks")
    specialty_frontload_decay_end_block = 4 if weeks == 8 else 3
    delay_options = _delay_weeks_options(weeks=weeks)
    return {
        "balanced": ScenarioDefinition(
            kind="balanced",
            name=_scenario_name(kind="balanced", weeks=weeks),
            description=_study_description(weeks=weeks),
            preset_weeks=weeks,
        ),
        "rater_frontload": ScenarioDefinition(
            kind="rater_frontload",
            name=_scenario_name(kind="rater_frontload", weeks=weeks),
            description=(
                f"{weeks}-week study where a larger subset of Anes-A raters contributes "
                "substantially more early index cases in weeks 1-2."
            ),
            preset_weeks=weeks,
            rater_frontload=True,
            rater_frontload_fraction=0.25,
            rater_frontload_multiplier=1.80,
            rater_frontload_start_block=1,
            rater_frontload_end_block=2,
        ),
        "specialty_frontload": ScenarioDefinition(
            kind="specialty_frontload",
            name=_scenario_name(kind="specialty_frontload", weeks=weeks),
            description=(
                f"{weeks}-week study where two specialties are intentionally frontloaded "
                "into the early accrual window before decaying toward the broader mix."
            ),
            preset_weeks=weeks,
            specialty_mode="frontload",
            specialty_frontload_peak_end_block=2,
            specialty_frontload_decay_end_block=specialty_frontload_decay_end_block,
        ),
        "correlated_skew": ScenarioDefinition(
            kind="correlated_skew",
            name=_scenario_name(kind="correlated_skew", weeks=weeks),
            description=(
                f"{weeks}-week study where high-volume contributors are also more "
                "specialty-concentrated, reinforcing contribution skew and specialty concentration."
            ),
            preset_weeks=weeks,
            correlated_skew=True,
        ),
        "dropout_only": ScenarioDefinition(
            kind="dropout_only",
            name=_scenario_name(kind="dropout_only", weeks=weeks),
            description=(
                f"{weeks}-week study with contributor dropout during the active study window "
                "without replacement."
            ),
            preset_weeks=weeks,
            turnover_mode="dropout_only",
            turnover_fraction=0.15,
            dropout_delay_weeks_options=delay_options,
        ),
        "onboard_only": ScenarioDefinition(
            kind="onboard_only",
            name=_scenario_name(kind="onboard_only", weeks=weeks),
            description=(
                f"{weeks}-week study with delayed contributor activation or delayed full-study "
                "joining during the active study window."
            ),
            preset_weeks=weeks,
            turnover_mode="onboard_only",
            onboarding_fraction=0.20,
            onboarding_a_only_share=0.70,
            turnon_delay_weeks_options=delay_options,
        ),
        "dropout_plus_onboarding": ScenarioDefinition(
            kind="dropout_plus_onboarding",
            name=_scenario_name(kind="dropout_plus_onboarding", weeks=weeks),
            description=(
                f"{weeks}-week study with concurrent contributor dropout and delayed "
                "activation/onboarding."
            ),
            preset_weeks=weeks,
            turnover_mode="dropout_plus_onboarding",
            turnover_fraction=0.15,
            onboarding_fraction=0.15,
            onboarding_a_only_share=0.70,
            turnon_delay_weeks_options=delay_options,
            dropout_delay_weeks_options=delay_options,
        ),
    }


def default_scenarios() -> dict[str, ScenarioDefinition]:
    return study_preset_for_weeks(weeks=6).scenarios


def scenarios_for_study_weeks(*, weeks: int) -> dict[str, ScenarioDefinition]:
    return study_preset_for_weeks(weeks=weeks).scenarios


def _base_config_for_weeks(*, weeks: int, rater_count: int = 30) -> SimulationConfig:
    if weeks == 6:
        return SimulationConfig(rater_count=rater_count, block_count=6)
    if weeks == 8:
        return SimulationConfig(
            rater_count=rater_count,
            block_count=8,
            on_service_probability=0.46,
            off_service_grace_probability=0.15,
            rotation_window_blocks=2,
            rotating_specialist_window_options=(2, 4),
            rater_frontload_start_block=1,
            rater_frontload_end_block=2,
            specialty_frontload_peak_end_block=2,
            specialty_frontload_decay_end_block=4,
        )
    if weeks == 4:
        return SimulationConfig(
            rater_count=rater_count,
            block_count=4,
            on_service_probability=1.00,
            off_service_grace_probability=0.15,
            rotation_window_blocks=2,
            rotating_specialist_window_options=(2, 4),
            rater_frontload_start_block=1,
            rater_frontload_end_block=2,
            specialty_frontload_peak_end_block=2,
            specialty_frontload_decay_end_block=3,
        )
    raise ValueError(f"Unsupported study duration: {weeks} weeks")


def _base_config_for_study_weeks(*, weeks: int, rater_count: int = 30) -> SimulationConfig:
    return _base_config_for_weeks(weeks=weeks, rater_count=rater_count)


def default_acceptance_policy_for_weeks(*, weeks: int) -> RunAcceptancePolicy:
    if weeks not in SUPPORTED_STUDY_WEEKS:
        raise ValueError(f"Unsupported study duration: {weeks} weeks")
    return RunAcceptancePolicy(
        target_finalized_cases=250,
        target_selected_cases=60,
        finalized_tolerance_cases=25,
        selected_tolerance_cases=8,
        required_zero_final_block_metrics=FINAL_BLOCK_REQUIRED_ZERO_METRICS,
        required_zero_final_block_observed_max_metrics=FINAL_BLOCK_REQUIRED_ZERO_OBSERVED_MAX_METRICS,
    )


def _preset_calibrations_for_weeks(*, weeks: int) -> dict[str, ScenarioCalibration]:
    return {
        scenario_kind: ScenarioCalibration(config_overrides={})
        for scenario_kind in _study_scenarios_for_weeks(weeks=weeks)
    }


def study_preset_for_weeks(*, weeks: int) -> StudyPreset:
    return StudyPreset(
        weeks=weeks,
        version=PRESET_VERSION,
        config=_base_config_for_weeks(weeks=weeks),
        acceptance_policy=default_acceptance_policy_for_weeks(weeks=weeks),
        scenarios=_study_scenarios_for_weeks(weeks=weeks),
        calibrations=_preset_calibrations_for_weeks(weeks=weeks),
    )


def config_for_study_weeks(
    *,
    weeks: int,
    rater_count: int = 30,
    specialist_preference_share: float | None = None,
    low_volume_fraction: float | None = None,
    typical_volume_fraction: float | None = None,
    prolific_volume_fraction: float | None = None,
) -> SimulationConfig:
    config = _base_config_for_weeks(weeks=weeks, rater_count=rater_count)

    overrides: dict[str, Any] = {}
    if specialist_preference_share is not None:
        overrides["specialist_preference_share"] = specialist_preference_share
    if low_volume_fraction is not None:
        overrides["low_volume_fraction"] = low_volume_fraction
    if typical_volume_fraction is not None:
        overrides["typical_volume_fraction"] = typical_volume_fraction
    if prolific_volume_fraction is not None:
        overrides["prolific_volume_fraction"] = prolific_volume_fraction
    return config if not overrides else replace(config, **overrides)


def _resolve_scenarios(
    scenarios: Iterable[str | ScenarioDefinition] | None,
    *,
    block_count: int,
) -> list[ScenarioDefinition]:
    supported_block_count = block_count in SUPPORTED_STUDY_WEEKS
    scenario_map = scenarios_for_study_weeks(weeks=block_count) if supported_block_count else None
    if scenarios is None:
        if supported_block_count:
            return list(scenarios_for_study_weeks(weeks=block_count).values())
        raise ValueError(
            "Implicit scenario resolution requires a supported study duration. "
            f"Got {block_count} blocks; supported durations are {SUPPORTED_STUDY_WEEKS}."
        )

    resolved: list[ScenarioDefinition] = []
    seen_kinds: set[str] = set()
    for item in scenarios:
        if isinstance(item, ScenarioDefinition):
            scenario = item
        else:
            if scenario_map is None:
                raise ValueError(
                    "String scenario resolution requires a supported study duration. "
                    f"Got {block_count} blocks; supported durations are {SUPPORTED_STUDY_WEEKS}. "
                    "Pass explicit ScenarioDefinition objects for custom block counts."
                )
            scenario = scenario_map.get(item)
        if scenario is None:
            raise ValueError(f"Unknown scenario: {item}")
        if scenario.kind in seen_kinds:
            raise ValueError(f"Duplicate scenario kind: {scenario.kind}")
        resolved.append(scenario)
        seen_kinds.add(scenario.kind)
    return resolved


def _validate_simulation_inputs(
    *,
    config: SimulationConfig,
    scenarios: Iterable[ScenarioDefinition],
) -> None:
    resolved_scenarios = list(scenarios)
    if not resolved_scenarios:
        raise ValueError("At least one scenario is required.")
    for scenario in resolved_scenarios:
        scenario.validate_against(config=config)


def _reportable_scenario_metrics() -> tuple[str, ...]:
    return REPORTABLE_SCENARIO_METRICS


def run_anes_matching_study(
    *,
    scenarios: Iterable[str | ScenarioDefinition] | None = None,
    reps: int = 100,
    base_seed: int = 42,
    output_dir: Path | None = None,
    write_traces: bool = True,
    config: SimulationConfig | None = None,
    subset_selection_weights: SubsetSelectionWeights | None = None,
    planner_scoring_weights: PlannerScoringWeights | None = None,
    summary_mode: str = "full_artifacts",
    compute_bootstrap_cis: bool = True,
    compute_trace_rows: bool | None = None,
    trajectory_cache_dir: Path | None = None,
    acceptance_policy: RunAcceptancePolicy | None = None,
    validation_mode: Literal["none", "record_only", "strict"] = "none",
) -> dict[str, Any]:
    resolved_config = config or SimulationConfig()
    resolved_scenarios = _resolve_scenarios(scenarios, block_count=resolved_config.block_count)
    _validate_simulation_inputs(config=resolved_config, scenarios=resolved_scenarios)
    if summary_mode not in {"full_artifacts", "search_fast_path"}:
        raise ValueError(f"Unsupported summary mode: {summary_mode}")
    if validation_mode not in {"none", "record_only", "strict"}:
        raise ValueError(f"Unsupported validation mode: {validation_mode}")
    resolved_compute_trace_rows = write_traces if compute_trace_rows is None else compute_trace_rows
    write_summary_artifacts = summary_mode == "full_artifacts"
    resolved_acceptance_policy = acceptance_policy
    preset: StudyPreset | None = None
    if resolved_config.block_count in SUPPORTED_STUDY_WEEKS:
        preset = study_preset_for_weeks(weeks=resolved_config.block_count)
        if resolved_acceptance_policy is None and validation_mode != "none":
            resolved_acceptance_policy = preset.acceptance_policy
    resolved_output_dir: Path | None = None
    manifest_path: Path | None = None
    if write_summary_artifacts:
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        resolved_output_dir = output_dir or (DEFAULT_OUTPUT_ROOT / timestamp)
        resolved_output_dir.mkdir(parents=True, exist_ok=True)
        manifest = {
            "generated_at_utc": datetime.now(UTC).isoformat(),
            "base_seed": base_seed,
            "repetitions": reps,
            "write_traces": write_traces,
            "summary_mode": summary_mode,
            "compute_bootstrap_cis": compute_bootstrap_cis,
            "compute_trace_rows": resolved_compute_trace_rows,
            "trajectory_cache_dir": str(trajectory_cache_dir)
            if trajectory_cache_dir is not None
            else None,
            "trajectory_cache_schema_version": TRAJECTORY_CACHE_SCHEMA_VERSION,
            "trajectory_seed_policy_version": TRAJECTORY_SEED_POLICY_VERSION,
            "split_trajectory_and_evaluation_randomness": True,
            "git_sha": _git_sha(),
            "config": asdict(resolved_config),
            "preset_version": preset.version if preset is not None else None,
            "preset_weeks": preset.weeks if preset is not None else None,
            "validation_mode": validation_mode,
            "acceptance_policy": (
                asdict(resolved_acceptance_policy)
                if resolved_acceptance_policy is not None
                else None
            ),
            "reportable_metrics": list(_reportable_scenario_metrics()),
            "scenario_identity_mode": "canonical",
            "scenarios": [asdict(scenario) for scenario in resolved_scenarios],
        }
        manifest_path = resolved_output_dir / "manifest.json"
        _write_json(manifest_path, manifest)

    run_summary_rows: list[dict[str, Any]] = []
    decision_trace_rows: list[dict[str, Any]] = []
    block_trace_rows: list[dict[str, Any]] = []

    for scenario in resolved_scenarios:
        for repetition in range(reps):
            scenario_config = resolved_config
            if preset is not None:
                scenario_calibration = preset.calibrations.get(scenario.kind)
                if scenario_calibration and scenario_calibration.config_overrides:
                    scenario_config = replace(
                        resolved_config,
                        **scenario_calibration.config_overrides,
                    )
            trajectory_seed = _derive_seed(base_seed, "trajectory", scenario.kind, repetition)
            evaluation_seed = _derive_seed(base_seed, "evaluation", scenario.kind, repetition)
            result = _simulate_scenario_run(
                scenario=scenario,
                repetition=repetition,
                trajectory_seed=trajectory_seed,
                evaluation_seed=evaluation_seed,
                config=scenario_config,
                subset_selection_weights=subset_selection_weights,
                planner_scoring_weights=planner_scoring_weights,
                compute_trace_rows=resolved_compute_trace_rows,
                trajectory_cache_dir=trajectory_cache_dir,
            )
            run_summary_rows.extend(result["run_summary"])
            if resolved_compute_trace_rows and write_traces:
                decision_trace_rows.extend(result["decision_trace"])
                block_trace_rows.extend(result["block_trace"])
    scenario_summary_rows = _scenario_summary_rows(
        run_summary_rows=run_summary_rows,
        bootstrap_resamples=resolved_config.bootstrap_resamples,
        seed=_derive_seed(base_seed, "scenario_summary"),
        compute_bootstrap_cis=compute_bootstrap_cis,
    )
    scenario_acceptance_rows = (
        _final_block_acceptance_rows(
            run_summary_rows=run_summary_rows,
            acceptance_policy=resolved_acceptance_policy,
        )
        if resolved_acceptance_policy is not None
        else []
    )
    run_status_payload = _evaluate_run_acceptance(
        acceptance_rows=scenario_acceptance_rows,
        validation_mode=validation_mode,
    )
    outputs: dict[str, Any] = {
        "summary_mode": summary_mode,
        "compute_bootstrap_cis": compute_bootstrap_cis,
        "compute_trace_rows": resolved_compute_trace_rows,
        "run_summary_rows": run_summary_rows,
        "scenario_summary_rows": scenario_summary_rows,
        "scenario_acceptance_rows": scenario_acceptance_rows,
        "run_status_payload": run_status_payload,
    }
    if write_summary_artifacts and resolved_output_dir is not None and manifest_path is not None:
        run_summary_path = resolved_output_dir / "run_summary.csv"
        scenario_summary_path = resolved_output_dir / "scenario_summary.csv"
        scenario_acceptance_path = resolved_output_dir / "scenario_acceptance.csv"
        run_status_path = resolved_output_dir / "run_status.json"
        _write_csv(run_summary_path, run_summary_rows)
        _write_csv(scenario_summary_path, scenario_summary_rows)
        _write_csv(scenario_acceptance_path, scenario_acceptance_rows)
        _write_json(run_status_path, run_status_payload)
        outputs["manifest"] = manifest_path
        outputs["run_summary"] = run_summary_path
        outputs["scenario_summary"] = scenario_summary_path
        outputs["scenario_acceptance"] = scenario_acceptance_path
        outputs["run_status"] = run_status_path
        if resolved_compute_trace_rows and write_traces:
            decision_trace_path = resolved_output_dir / "decision_trace.csv"
            block_trace_path = resolved_output_dir / "block_trace.csv"
            _write_csv(decision_trace_path, decision_trace_rows)
            _write_csv(block_trace_path, block_trace_rows)
            outputs["decision_trace"] = decision_trace_path
            outputs["block_trace"] = block_trace_path
    if validation_mode == "strict" and not bool(run_status_payload["passed"]):
        raise ValueError(
            "Run acceptance failed for scenarios: "
            + ", ".join(run_status_payload["failed_scenarios"])
        )
    return outputs


def _simulate_scenario_run(
    *,
    scenario: ScenarioDefinition,
    repetition: int,
    trajectory_seed: int,
    evaluation_seed: int,
    config: SimulationConfig,
    subset_selection_weights: SubsetSelectionWeights | None,
    planner_scoring_weights: PlannerScoringWeights | None,
    compute_trace_rows: bool,
    trajectory_cache_dir: Path | None,
) -> dict[str, list[dict[str, Any]]]:
    block_ids, raters, cases_by_block = _instantiate_scenario_run_trajectory(
        scenario=scenario,
        seed=trajectory_seed,
        config=config,
        trajectory_cache_dir=trajectory_cache_dir,
    )
    subset_rng = Random(_derive_seed(evaluation_seed, "subset"))
    carry_forward_rng = Random(_derive_seed(evaluation_seed, "carry-forward"))

    finalized_cases: list[SyntheticCase] = []
    selected_case_ids: set[UUID] = set()
    decision_trace_rows: list[dict[str, Any]] = []
    block_trace_rows: list[dict[str, Any]] = []
    run_summary_rows: list[dict[str, Any]] = []
    subset_state = SimulationSubsetSelectionState()
    pending_carry_forward: dict[int, list[PendingCarryForward]] = defaultdict(list)
    all_assigned_by_case: dict[UUID, dict[StudyRole, UUID]] = defaultdict(dict)

    global_workload_counts = {role: Counter() for role in ROLES}
    global_dyad_counts = {role: Counter() for role in ROLES}
    global_specialty_counts = {role: Counter() for role in ROLES}
    cumulative_tie_count = 0
    cumulative_forced_count = 0

    for block_index in range(config.block_count):
        block_number = block_index + 1
        block_cases = cases_by_block[block_index]
        block_cases.sort(key=lambda row: (row.index_accrued_at, row.label))
        reviewer_users = [
            SyntheticUser(id=rater.id, username=rater.username, display_name=rater.username.title())
            for rater in _active_reviewer_raters(raters=raters, block_number=block_number)
        ]
        block_tie_count = 0
        block_forced_count = 0
        for case in block_cases:
            decision, snapshot, tie_occurred, force_select_to_meet_quota = (
                subset_state.decide_for_candidate(
                    candidate_case=case,
                    component_1_goal_cases=config.component_1_goal_cases,
                    component_4_goal_cases=config.component_4_goal_cases,
                    total_study_specialties=max(len(SURGICAL_SPECIALTY_VALUES), 1),
                    tie_breaker=_seeded_tie_breaker(subset_rng),
                    weights=subset_selection_weights,
                    include_snapshot=compute_trace_rows,
                )
            )
            case.subset_selected = decision
            case.status = (
                CaseStatus.CASE_PHASE_1_ACTIVE if decision else CaseStatus.CASE_PHASE_1_READY
            )
            finalized_cases.append(case)
            if decision:
                selected_case_ids.add(case.id)
            block_tie_count += int(tie_occurred)
            block_forced_count += int(force_select_to_meet_quota)
            if compute_trace_rows and snapshot is not None:
                decision_trace_rows.append(
                    {
                        "scenario": scenario.name,
                        "scenario_kind": scenario.kind,
                        "repetition": repetition,
                        "trajectory_seed": trajectory_seed,
                        "evaluation_seed": evaluation_seed,
                        "block_index": block_index + 1,
                        "case_id": case_public_id_from_root(case.public_id_root),
                        "case_uuid": str(case.id),
                        "case_label": case.label,
                        "anes_a_user_id": str(case.anes_a_user_id),
                        "surgical_specialty": case.surgical_specialty,
                        "selected": decision,
                        **snapshot,
                    }
                )

        cumulative_tie_count += block_tie_count
        cumulative_forced_count += block_forced_count

        carry_forward_entries = pending_carry_forward.pop(block_index, [])
        current_planning_cases = _build_block_planning_cases(
            block_cases=block_cases,
            carry_forward_entries=carry_forward_entries,
            reviewer_users=reviewer_users,
            block_index=block_index,
            block_ids=block_ids,
            scenario=scenario,
            rng=carry_forward_rng,
            all_assigned_by_case=all_assigned_by_case,
            config=config,
        )

        planning_cases = [entry["prepared_case"] for entry in current_planning_cases]
        open_queue_role_counts = Counter()
        open_queue_specialty_counts = Counter()
        for planning_entry in current_planning_cases:
            prepared = planning_entry["prepared_case"]
            for role in prepared.unresolved_roles:
                open_queue_role_counts[role] += 1
                open_queue_specialty_counts[(role, prepared.case.surgical_specialty)] += 1

        specialty_keys = sorted(
            {entry["prepared_case"].case.surgical_specialty for entry in current_planning_cases}
        )
        active_pool_ids = {role: {user.id for user in reviewer_users} for role in ROLES}
        planning_workload_counts = {role: global_workload_counts[role].copy() for role in ROLES}
        planning_dyad_counts = {role: global_dyad_counts[role].copy() for role in ROLES}
        planning_specialty_counts = {role: global_specialty_counts[role].copy() for role in ROLES}
        role_targets = {
            role: (
                (
                    sum(
                        planning_workload_counts[role][user_id] for user_id in active_pool_ids[role]
                    )
                    + open_queue_role_counts[role]
                )
                / max(len(active_pool_ids[role]), 1)
            )
            for role in ROLES
        }
        specialty_targets = {
            (role, specialty): (
                (
                    sum(
                        planning_specialty_counts[role][(user_id, specialty)]
                        for user_id in active_pool_ids[role]
                    )
                    + open_queue_specialty_counts[(role, specialty)]
                )
                / max(len(active_pool_ids[role]), 1)
            )
            for role in ROLES
            for specialty in specialty_keys
        }

        chosen_assignments, trace = choose_planned_assignments_with_trace(
            planning_cases=planning_cases,
            workload_counts=planning_workload_counts,
            dyad_counts=planning_dyad_counts,
            specialty_counts=planning_specialty_counts,
            role_targets=role_targets,
            specialty_targets=specialty_targets,
            scoring_weights=planner_scoring_weights,
        )
        global_workload_counts = planning_workload_counts
        global_dyad_counts = planning_dyad_counts
        global_specialty_counts = planning_specialty_counts

        deferred_role_counts = Counter()
        for planning_entry in current_planning_cases:
            prepared = planning_entry["prepared_case"]
            deferred_roles = tuple(planning_entry["deferred_roles"])
            chosen_for_case = chosen_assignments.get(prepared.case.id, {})
            all_assigned_by_case[prepared.case.id].update(chosen_for_case)

            missing_roles = [
                role for role in prepared.unresolved_roles if role not in chosen_for_case
            ]
            future_roles = tuple(dict.fromkeys([*deferred_roles, *missing_roles]))
            for role in deferred_roles:
                deferred_role_counts[role] += 1

            if future_roles and block_index + 1 < config.block_count:
                fixed_assignments = {
                    **prepared.fixed_assignments,
                    **{
                        role: user_id
                        for role, user_id in chosen_for_case.items()
                        if role not in future_roles
                    },
                }
                carry_case = planning_entry["carry_case"]
                carry_case.block_id = block_ids[block_index + 1]
                carry_case.updated_at = datetime.combine(
                    config.start_date + timedelta(days=(block_index + 1) * 7),
                    time(0, 0),
                    tzinfo=UTC,
                )
                pending_carry_forward[block_index + 1].append(
                    PendingCarryForward(
                        case=carry_case,
                        fixed_assignments=fixed_assignments,
                        unresolved_roles=future_roles,
                    )
                )

        block_metrics = _block_metric_row(
            scenario=scenario,
            repetition=repetition,
            seed=evaluation_seed,
            block_index=block_index,
            config=config,
            raters=raters,
            new_block_cases=block_cases,
            finalized_cases=finalized_cases,
            selected_case_ids=selected_case_ids,
            block_tie_count=block_tie_count,
            block_forced_count=block_forced_count,
            cumulative_tie_count=cumulative_tie_count,
            cumulative_forced_count=cumulative_forced_count,
            current_planning_cases=current_planning_cases,
            chosen_assignments=chosen_assignments,
            trace=trace,
            deferred_role_counts=deferred_role_counts,
            all_assigned_by_case=all_assigned_by_case,
        )
        run_summary_rows.append(block_metrics)
        if compute_trace_rows:
            block_trace_rows.append(
                {
                    **block_metrics,
                    "planning_case_count": len(current_planning_cases),
                    "carry_forward_case_count": sum(
                        int(entry["is_carry_forward"]) for entry in current_planning_cases
                    ),
                    "trace_case_count": len(trace.case_traces),
                    "specialty_targets_json": json.dumps(
                        {
                            f"{role.value}:{specialty}": round(target, 6)
                            for (role, specialty), target in specialty_targets.items()
                        },
                        sort_keys=True,
                    ),
                    "role_targets_json": json.dumps(
                        {role.value: round(target, 6) for role, target in role_targets.items()},
                        sort_keys=True,
                    ),
                }
            )

    return {
        "run_summary": run_summary_rows,
        "decision_trace": decision_trace_rows,
        "block_trace": block_trace_rows,
    }


def _assign_correlated_volume_profiles(
    *,
    propensity_order: list[int],
    volume_counts: list[int],
) -> list[str]:
    assignments = ["typical"] * len(propensity_order)
    low_count, typical_count, prolific_count = volume_counts
    ordered_low = propensity_order[:low_count]
    ordered_prolific = propensity_order[len(propensity_order) - prolific_count :]
    ordered_typical = propensity_order[low_count : low_count + typical_count]
    for index in ordered_low:
        assignments[index] = "low"
    for index in ordered_typical:
        assignments[index] = "typical"
    for index in ordered_prolific:
        assignments[index] = "prolific"
    return assignments


def _correlated_specialty_preference_share(*, base_share: float, rank_fraction: float) -> float:
    amplitude = min(base_share - 0.05, 0.95 - base_share, 0.30)
    if amplitude <= 0:
        return base_share
    centered = (2.0 * rank_fraction) - 1.0
    return min(0.95, max(0.05, base_share + (amplitude * centered)))


def _apply_turnover_to_raters(
    *,
    rng: Random,
    raters: list[SyntheticRater],
    scenario: ScenarioDefinition,
    config: SimulationConfig,
) -> list[SyntheticRater]:
    if scenario.turnover_mode == "none":
        return raters

    updated = list(raters)
    onboarding_count = min(
        len(updated),
        max(0, int(round(len(updated) * scenario.onboarding_fraction))),
    )
    dropout_count = min(
        len(updated),
        max(0, int(round(len(updated) * scenario.turnover_fraction))),
    )
    available_indices = list(range(len(updated)))
    dropout_indices: list[int] = []
    if dropout_count > 0:
        dropout_indices = rng.sample(available_indices, k=dropout_count)
    remaining_indices = [index for index in available_indices if index not in set(dropout_indices)]
    onboarding_indices: list[int] = []
    if onboarding_count > 0:
        onboarding_indices = cast(
            list[int],
            rng.sample(remaining_indices, k=min(onboarding_count, len(remaining_indices))),
        )

    delay_blocks = tuple(delay + 1 for delay in scenario.turnon_delay_weeks_options)
    dropout_active_through = tuple(delay for delay in scenario.dropout_delay_weeks_options)

    a_only_count = min(
        len(onboarding_indices),
        max(0, int(round(len(onboarding_indices) * scenario.onboarding_a_only_share))),
    )
    a_only_indices = set(rng.sample(onboarding_indices, k=a_only_count) if a_only_count > 0 else [])

    for index in onboarding_indices:
        if not delay_blocks:
            raise ValueError(
                f"Scenario {scenario.kind} has onboarding enabled without delay blocks."
            )
        turnon_block = rng.choice(delay_blocks)
        rater = updated[index]
        if index in a_only_indices:
            updated[index] = replace(
                rater,
                full_study_active_from_block=1,
                anes_a_active_from_block=min(turnon_block, config.block_count),
            )
        else:
            updated[index] = replace(
                rater,
                full_study_active_from_block=min(turnon_block, config.block_count),
                anes_a_active_from_block=min(turnon_block, config.block_count),
            )

    for index in dropout_indices:
        if not dropout_active_through:
            raise ValueError(
                f"Scenario {scenario.kind} has dropout enabled without dropout delays."
            )
        active_through_block = rng.choice(dropout_active_through)
        rater = updated[index]
        updated[index] = replace(
            rater,
            active_through_block=min(active_through_block, config.block_count),
        )
    return updated


def _active_reviewer_raters(
    *, raters: list[SyntheticRater], block_number: int
) -> list[SyntheticRater]:
    return [
        rater
        for rater in raters
        if rater.full_study_active_from_block <= block_number
        and (rater.active_through_block is None or block_number <= rater.active_through_block)
    ]


def _active_anes_a_raters(
    *, raters: list[SyntheticRater], block_number: int
) -> list[SyntheticRater]:
    return [
        rater
        for rater in _active_reviewer_raters(raters=raters, block_number=block_number)
        if rater.anes_a_active_from_block <= block_number
    ]


def _generate_raters(
    *,
    rng: Random,
    config: SimulationConfig,
    scenario: ScenarioDefinition | None = None,
) -> list[SyntheticRater]:
    specialty_values = tuple(SURGICAL_SPECIALTY_VALUES)
    resolved_scenario = scenario or ScenarioDefinition(
        kind="balanced",
        name=_scenario_name(kind="balanced", weeks=config.block_count),
        description=_study_description(weeks=config.block_count),
        preset_weeks=config.block_count,
    )
    counts = _largest_remainder_counts(
        total=config.rater_count,
        proportions=[
            config.generalist_fraction,
            config.stable_specialist_fraction,
            config.rotating_specialist_fraction,
        ],
    )
    profiles = (
        ["generalist"] * counts[0]
        + ["stable_specialist"] * counts[1]
        + ["rotating_specialist"] * counts[2]
    )
    rng.shuffle(profiles)
    volume_counts = _largest_remainder_counts(
        total=config.rater_count,
        proportions=[
            config.low_volume_fraction,
            config.typical_volume_fraction,
            config.prolific_volume_fraction,
        ],
    )
    volume_profiles = (
        ["low"] * volume_counts[0]
        + ["typical"] * volume_counts[1]
        + ["prolific"] * volume_counts[2]
    )
    volume_multiplier_by_profile = {
        "low": config.low_volume_multiplier,
        "typical": config.typical_volume_multiplier,
        "prolific": config.prolific_volume_multiplier,
    }
    latent_propensities = [rng.random() for _ in range(config.rater_count)]
    propensity_order = sorted(
        range(config.rater_count), key=lambda index: latent_propensities[index]
    )
    if resolved_scenario.correlated_skew:
        volume_profiles = _assign_correlated_volume_profiles(
            propensity_order=propensity_order,
            volume_counts=volume_counts,
        )
    else:
        rng.shuffle(volume_profiles)

    raters: list[SyntheticRater] = []
    rotation_window_options = _rotation_window_options(config)
    ranks = {index: rank for rank, index in enumerate(propensity_order)}
    max_rank = max(len(propensity_order) - 1, 1)
    for index, (profile, volume_profile) in enumerate(
        zip(profiles, volume_profiles, strict=True),
        start=1,
    ):
        rater_id = _seeded_uuid(rng)
        username = f"sim-rater-{index:02d}"
        preferred_count = 0 if profile == "generalist" else (1 if rng.random() < 0.5 else 2)
        preferred = (
            tuple(sorted(rng.sample(specialty_values, k=preferred_count)))
            if preferred_count
            else tuple()
        )
        rotation_window = (
            rng.choice(rotation_window_options) if profile == "rotating_specialist" else None
        )
        rank_fraction = ranks[index - 1] / max_rank
        specialty_preference_share = (
            _correlated_specialty_preference_share(
                base_share=config.specialist_preference_share,
                rank_fraction=rank_fraction,
            )
            if resolved_scenario.correlated_skew and profile != "generalist"
            else config.specialist_preference_share
        )
        by_block: list[tuple[str, ...]] = []
        for block_index in range(config.block_count):
            if profile == "rotating_specialist":
                if rotation_window is None or block_index % rotation_window == 0:
                    preferred_count = 1 if rng.random() < 0.5 else 2
                    preferred = tuple(sorted(rng.sample(specialty_values, k=preferred_count)))
                by_block.append(preferred)
            else:
                by_block.append(preferred)
        raters.append(
            SyntheticRater(
                id=rater_id,
                username=username,
                profile=profile,
                volume_profile=volume_profile,
                volume_multiplier=volume_multiplier_by_profile[volume_profile],
                preferred_specialties=(
                    preferred if profile != "rotating_specialist" else by_block[0]
                ),
                preferred_specialties_by_block=tuple(by_block),
                specialty_preference_share=specialty_preference_share,
                rotation_window_blocks=rotation_window,
            )
        )
    raters.sort(key=lambda rater: rater.username)
    return _apply_turnover_to_raters(
        rng=rng,
        raters=raters,
        scenario=resolved_scenario,
        config=config,
    )


def _generate_cases_for_scenario(
    *,
    rng: Random,
    scenario: ScenarioDefinition,
    raters: list[SyntheticRater],
    block_ids: list[UUID],
    config: SimulationConfig,
) -> dict[int, list[SyntheticCase]]:
    frontload_fraction = _scenario_rater_frontload_fraction(scenario=scenario, config=config)
    frontloaded_rater_ids = (
        {
            rater.id
            for rater in rng.sample(
                raters,
                k=max(1, int(round(len(raters) * frontload_fraction))),
            )
        }
        if scenario.rater_frontload and frontload_fraction > 0
        else set()
    )
    frontloaded_specialties = (
        tuple(sorted(rng.sample(tuple(SURGICAL_SPECIALTY_VALUES), k=2)))
        if scenario.specialty_mode == "frontload"
        else tuple()
    )

    block_case_counts: list[int] = []
    cases_by_block: dict[int, list[SyntheticCase]] = {}
    case_root = 1
    for block_index in range(config.block_count):
        block_number = block_index + 1
        template = _template_specialty_weights(
            scenario=scenario,
            block_index=block_index,
            config=config,
            frontloaded_specialties=frontloaded_specialties,
        )
        block_weights = _sample_dirichlet_weights(
            rng=rng,
            template=template,
            concentration=config.specialty_dirichlet_concentration,
        )
        block_start = datetime.combine(
            config.start_date + timedelta(days=block_index * 7),
            time(0, 0),
            tzinfo=UTC,
        )
        block_cases: list[SyntheticCase] = []
        for rater in _active_anes_a_raters(raters=raters, block_number=block_number):
            baseline_multiplier = rater.volume_multiplier
            multiplier = (
                baseline_multiplier
                * _scenario_rater_frontload_multiplier(scenario=scenario, config=config)
                if (
                    scenario.rater_frontload
                    and _is_block_in_window(
                        block_number=block_number,
                        start_block=_scenario_rater_frontload_start_block(
                            scenario=scenario,
                            config=config,
                        ),
                        end_block=_scenario_rater_frontload_end_block(
                            scenario=scenario,
                            config=config,
                            block_count=config.block_count,
                        ),
                    )
                    and rater.id in frontloaded_rater_ids
                )
                else baseline_multiplier
            )
            case_count = _sample_case_count(
                rng=rng,
                config=config,
                multiplier=multiplier,
            )
            for _ in range(case_count):
                case_time = block_start + timedelta(
                    days=rng.randrange(7),
                    hours=rng.randrange(24),
                    minutes=rng.randrange(60),
                )
                specialty = _sample_specialty_for_rater(
                    rng=rng,
                    rater=rater,
                    block_index=block_index,
                    block_weights=block_weights,
                    config=config,
                )
                block_cases.append(
                    SyntheticCase(
                        id=_seeded_uuid(rng),
                        public_id_root=case_root,
                        block_id=block_ids[block_index],
                        accrual_block_id=block_ids[block_index],
                        anes_a_user_id=rater.id,
                        surgical_specialty=specialty,
                        subset_selected=None,
                        procedure_date=(case_time + timedelta(hours=6)).date(),
                        index_accrued_at=case_time,
                        updated_at=case_time,
                        status=CaseStatus.CASE_PHASE_1_ACTIVE,
                        label=f"{scenario.name}-b{block_index + 1}-case-{case_root:04d}",
                        prior_caregiver_user_ids=_sample_additional_prior_caregiver_ids(
                            rng=rng,
                            raters=raters,
                            anes_a_user_id=rater.id,
                            config=config,
                        ),
                    )
                )
                case_root += 1
        block_cases.sort(key=lambda row: (row.index_accrued_at, row.label))
        block_case_counts.append(len(block_cases))
        cases_by_block[block_index] = block_cases

    if scenario.order_permuted:
        all_cases = [case for block_cases in cases_by_block.values() for case in block_cases]
        rng.shuffle(all_cases)
        remapped: dict[int, list[SyntheticCase]] = {}
        start = 0
        for block_index, count in enumerate(block_case_counts):
            reassigned = all_cases[start : start + count]
            start += count
            block_start = datetime.combine(
                config.start_date + timedelta(days=block_index * 7),
                time(0, 0),
                tzinfo=UTC,
            )
            remapped_cases: list[SyntheticCase] = []
            for order, case in enumerate(reassigned, start=1):
                case.block_id = block_ids[block_index]
                case.accrual_block_id = block_ids[block_index]
                case.index_accrued_at = block_start + timedelta(hours=order)
                case.updated_at = case.index_accrued_at
                case.procedure_date = (case.index_accrued_at + timedelta(hours=6)).date()
                remapped_cases.append(case)
            remapped[block_index] = remapped_cases
        return remapped

    return cases_by_block


def _trajectory_cache_key(
    *, scenario: ScenarioDefinition, seed: int, config: SimulationConfig
) -> str:
    payload = {
        "schema_version": TRAJECTORY_CACHE_SCHEMA_VERSION,
        "scenario": asdict(scenario),
        "seed": seed,
        "config": asdict(config),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def _trajectory_cache_path(*, trajectory_cache_dir: Path, cache_key: str) -> Path:
    return trajectory_cache_dir / f"{cache_key}.pkl"


def _trajectory_cache_lock_path(*, trajectory_path: Path) -> Path:
    return trajectory_path.with_name(f"{trajectory_path.name}.lock")


@lru_cache(maxsize=1)
def _trajectory_cache_runtime_fingerprint() -> dict[str, Any]:
    return trajectory_runtime_fingerprint_payload()


class _InvalidTrajectoryCache(ValueError):
    """Raised when a cached trajectory cannot be safely reused."""


def _trajectory_cache_payload(
    *, cache_key: str, trajectory: ScenarioRunTrajectory
) -> dict[str, Any]:
    return {
        "schema_version": TRAJECTORY_CACHE_SCHEMA_VERSION,
        "seed_policy_version": TRAJECTORY_SEED_POLICY_VERSION,
        "cache_key": cache_key,
        "runtime_fingerprint": _trajectory_cache_runtime_fingerprint(),
        "trajectory": trajectory,
    }


def _trajectory_memory_cache_entry(
    *, runtime_fingerprint: dict[str, Any], trajectory: ScenarioRunTrajectory
) -> _TrajectoryMemoryCacheEntry:
    return _TrajectoryMemoryCacheEntry(
        runtime_fingerprint=copy.deepcopy(runtime_fingerprint),
        trajectory=trajectory,
    )


def _load_cached_in_memory_trajectory(
    *, cache_key: str, runtime_fingerprint: dict[str, Any]
) -> ScenarioRunTrajectory | None:
    cached = _IN_MEMORY_TRAJECTORY_CACHE.get(cache_key)
    if cached is None:
        return None
    if cached.runtime_fingerprint != runtime_fingerprint:
        _IN_MEMORY_TRAJECTORY_CACHE.pop(cache_key, None)
        return None
    return cached.trajectory


def _store_cached_in_memory_trajectory(
    *, cache_key: str, runtime_fingerprint: dict[str, Any], trajectory: ScenarioRunTrajectory
) -> None:
    _IN_MEMORY_TRAJECTORY_CACHE[cache_key] = _trajectory_memory_cache_entry(
        runtime_fingerprint=runtime_fingerprint,
        trajectory=trajectory,
    )


def _validate_trajectory_cache_payload(*, payload: Any, cache_key: str) -> ScenarioRunTrajectory:
    if not isinstance(payload, dict):
        raise _InvalidTrajectoryCache("trajectory cache payload must be a mapping")
    if payload.get("schema_version") != TRAJECTORY_CACHE_SCHEMA_VERSION:
        raise _InvalidTrajectoryCache("trajectory cache schema version mismatch")
    if payload.get("seed_policy_version") != TRAJECTORY_SEED_POLICY_VERSION:
        raise _InvalidTrajectoryCache("trajectory seed policy version mismatch")
    if payload.get("cache_key") != cache_key:
        raise _InvalidTrajectoryCache("trajectory cache key mismatch")
    if payload.get("runtime_fingerprint") != _trajectory_cache_runtime_fingerprint():
        raise _InvalidTrajectoryCache("trajectory cache runtime fingerprint mismatch")
    trajectory = payload.get("trajectory")
    if not isinstance(trajectory, ScenarioRunTrajectory):
        raise _InvalidTrajectoryCache("trajectory cache payload is missing a trajectory")
    return trajectory


def _write_pickle_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("wb", delete=False, dir=path.parent) as handle:
        pickle.dump(payload, handle, protocol=pickle.HIGHEST_PROTOCOL)
        temp_path = Path(handle.name)
    temp_path.replace(path)


def _load_pickle_trajectory(*, path: Path, cache_key: str) -> ScenarioRunTrajectory:
    with path.open("rb") as handle:
        try:
            payload = pickle.load(handle)
        except (AttributeError, ImportError, ModuleNotFoundError) as exc:
            raise _InvalidTrajectoryCache(
                "trajectory cache could not be unpickled with the current runtime"
            ) from exc
    return _validate_trajectory_cache_payload(payload=payload, cache_key=cache_key)


def _build_scenario_run_trajectory(
    *,
    scenario: ScenarioDefinition,
    seed: int,
    config: SimulationConfig,
) -> ScenarioRunTrajectory:
    rng = Random(seed)
    block_ids = tuple(_seeded_uuid(rng) for _ in range(config.block_count))
    raters = tuple(_generate_raters(rng=rng, config=config, scenario=scenario))
    cases_by_block = _generate_cases_for_scenario(
        rng=rng,
        scenario=scenario,
        raters=list(raters),
        block_ids=list(block_ids),
        config=config,
    )
    return ScenarioRunTrajectory(
        block_ids=block_ids,
        raters=raters,
        cases_by_block=tuple(
            tuple(cases_by_block[block_index]) for block_index in range(config.block_count)
        ),
    )


def _load_or_build_scenario_run_trajectory(
    *,
    scenario: ScenarioDefinition,
    seed: int,
    config: SimulationConfig,
    trajectory_cache_dir: Path | None,
) -> ScenarioRunTrajectory:
    cache_key = _trajectory_cache_key(scenario=scenario, seed=seed, config=config)
    runtime_fingerprint = _trajectory_cache_runtime_fingerprint()
    trajectory_path: Path | None = None
    lock_path: Path | None = None
    if trajectory_cache_dir is not None:
        trajectory_path = _trajectory_cache_path(
            trajectory_cache_dir=trajectory_cache_dir,
            cache_key=cache_key,
        )
        lock_path = _trajectory_cache_lock_path(trajectory_path=trajectory_path)
    cached = _load_cached_in_memory_trajectory(
        cache_key=cache_key,
        runtime_fingerprint=runtime_fingerprint,
    )
    if cached is not None:
        if trajectory_path is not None and not trajectory_path.exists():
            assert lock_path is not None
            with _cache_lock(lock_path):
                if not trajectory_path.exists():
                    _write_pickle_atomic(
                        trajectory_path,
                        _trajectory_cache_payload(cache_key=cache_key, trajectory=cached),
                    )
        return cached

    if trajectory_path is not None:
        if trajectory_path.exists():
            try:
                cached = _load_pickle_trajectory(path=trajectory_path, cache_key=cache_key)
            except (OSError, EOFError, pickle.PickleError, _InvalidTrajectoryCache):
                cached = None
            else:
                _store_cached_in_memory_trajectory(
                    cache_key=cache_key,
                    runtime_fingerprint=runtime_fingerprint,
                    trajectory=cached,
                )
                return cached
        assert lock_path is not None
        with _cache_lock(lock_path):
            cached = _load_cached_in_memory_trajectory(
                cache_key=cache_key,
                runtime_fingerprint=runtime_fingerprint,
            )
            if cached is not None:
                if not trajectory_path.exists():
                    _write_pickle_atomic(
                        trajectory_path,
                        _trajectory_cache_payload(cache_key=cache_key, trajectory=cached),
                    )
                return cached
            if trajectory_path.exists():
                try:
                    cached = _load_pickle_trajectory(path=trajectory_path, cache_key=cache_key)
                except (OSError, EOFError, pickle.PickleError, _InvalidTrajectoryCache):
                    trajectory_path.unlink(missing_ok=True)
                else:
                    _store_cached_in_memory_trajectory(
                        cache_key=cache_key,
                        runtime_fingerprint=runtime_fingerprint,
                        trajectory=cached,
                    )
                    return cached
            built = _build_scenario_run_trajectory(
                scenario=scenario,
                seed=seed,
                config=config,
            )
            _store_cached_in_memory_trajectory(
                cache_key=cache_key,
                runtime_fingerprint=runtime_fingerprint,
                trajectory=built,
            )
            _write_pickle_atomic(
                trajectory_path,
                _trajectory_cache_payload(cache_key=cache_key, trajectory=built),
            )
            return built

    built = _build_scenario_run_trajectory(
        scenario=scenario,
        seed=seed,
        config=config,
    )
    _store_cached_in_memory_trajectory(
        cache_key=cache_key,
        runtime_fingerprint=runtime_fingerprint,
        trajectory=built,
    )
    return built


def _instantiate_scenario_run_trajectory(
    *,
    scenario: ScenarioDefinition,
    seed: int,
    config: SimulationConfig,
    trajectory_cache_dir: Path | None,
) -> tuple[list[UUID], list[SyntheticRater], dict[int, list[SyntheticCase]]]:
    trajectory = _load_or_build_scenario_run_trajectory(
        scenario=scenario,
        seed=seed,
        config=config,
        trajectory_cache_dir=trajectory_cache_dir,
    )
    return trajectory.instantiate()


def _build_block_planning_cases(
    *,
    block_cases: list[SyntheticCase],
    carry_forward_entries: list[PendingCarryForward],
    reviewer_users: list[SyntheticUser],
    block_index: int,
    block_ids: list[UUID],
    scenario: ScenarioDefinition,
    rng: Random,
    all_assigned_by_case: dict[UUID, dict[StudyRole, UUID]],
    config: SimulationConfig,
) -> list[dict[str, Any]]:
    planning_entries: list[dict[str, Any]] = []
    for entry in carry_forward_entries:
        entry.case.block_id = block_ids[block_index]
        planning_entries.append(
            {
                "prepared_case": _prepared_case_for(
                    case=entry.case,
                    fixed_assignments=entry.fixed_assignments,
                    unresolved_roles=list(entry.unresolved_roles),
                    reviewer_users=reviewer_users,
                ),
                "deferred_roles": (),
                "carry_case": entry.case,
                "is_carry_forward": True,
            }
        )

    carry_forward_selected_ids: set[UUID] = set()
    if scenario.carry_forward_pressure and block_index + 1 < len(block_ids):
        selected_subset_cases = [case for case in block_cases if case.subset_selected]
        carry_count = min(
            len(selected_subset_cases),
            int(round(len(selected_subset_cases) * config.carry_forward_fraction)),
        )
        if selected_subset_cases and carry_count == 0:
            carry_count = 1
        if carry_count > 0:
            carry_forward_selected_ids = {
                case.id for case in rng.sample(selected_subset_cases, k=carry_count)
            }

    for case in block_cases:
        fixed_assignments = dict(all_assigned_by_case.get(case.id, {}))
        deferred_roles: tuple[StudyRole, ...] = tuple()
        unresolved_roles: list[StudyRole]
        if case.subset_selected:
            unresolved_roles = [StudyRole.B, StudyRole.C, StudyRole.D]
            if case.id in carry_forward_selected_ids:
                unresolved_roles = [StudyRole.B]
                deferred_roles = (StudyRole.C, StudyRole.D)
        else:
            unresolved_roles = [StudyRole.B]
        planning_entries.append(
            {
                "prepared_case": _prepared_case_for(
                    case=case,
                    fixed_assignments=fixed_assignments,
                    unresolved_roles=unresolved_roles,
                    reviewer_users=reviewer_users,
                ),
                "deferred_roles": deferred_roles,
                "carry_case": case,
                "is_carry_forward": False,
            }
        )
    return planning_entries


def _prepared_case_for(
    *,
    case: SyntheticCase,
    fixed_assignments: dict[StudyRole, UUID],
    unresolved_roles: list[StudyRole],
    reviewer_users: list[SyntheticUser],
) -> PlannerPreparedCase[SyntheticCase, SyntheticUser]:
    excluded_user_ids = {case.anes_a_user_id, *case.prior_caregiver_user_ids}
    role_candidates = {
        role: [user for user in reviewer_users if user.id not in excluded_user_ids]
        for role in unresolved_roles
    }
    return PlannerPreparedCase(
        case=case,
        fixed_assignments=fixed_assignments,
        role_candidates=role_candidates,
        unresolved_roles=unresolved_roles,
        carry_forward_sort_at=case.index_accrued_at,
        case_sort_id=case_public_id_from_root(case.public_id_root),
    )


def _block_metric_row(
    *,
    scenario: ScenarioDefinition,
    repetition: int,
    seed: int,
    block_index: int,
    config: SimulationConfig,
    raters: list[SyntheticRater],
    new_block_cases: list[SyntheticCase],
    finalized_cases: list[SyntheticCase],
    selected_case_ids: set[UUID],
    block_tie_count: int,
    block_forced_count: int,
    cumulative_tie_count: int,
    cumulative_forced_count: int,
    current_planning_cases: list[dict[str, Any]],
    chosen_assignments: dict[UUID, dict[StudyRole, UUID]],
    trace: PlannedAssignmentTrace,
    deferred_role_counts: Counter[StudyRole],
    all_assigned_by_case: dict[UUID, dict[StudyRole, UUID]],
) -> dict[str, Any]:
    selected_cases = [case for case in finalized_cases if case.id in selected_case_ids]
    selected_by_specialty = Counter(case.surgical_specialty for case in selected_cases)
    selected_by_rater = Counter(case.anes_a_user_id for case in selected_cases)
    accrual_by_rater = Counter(case.anes_a_user_id for case in finalized_cases)
    total_specialties = max(len(SURGICAL_SPECIALTY_VALUES), 1)
    target_fraction = config.component_4_goal_cases / max(config.component_1_goal_cases, 1)
    cumulative_selected = len(selected_cases)
    cumulative_finalized = len(finalized_cases)
    target_specialty_count = cumulative_selected / total_specialties
    specialty_abs_deviations = [
        abs(selected_by_specialty[specialty] - target_specialty_count)
        for specialty in SURGICAL_SPECIALTY_VALUES
    ]
    rater_abs_deviations = [
        abs(
            selected_by_rater[rater.id]
            - cumulative_selected * (accrual_by_rater[rater.id] / max(cumulative_finalized, 1))
        )
        for rater in raters
    ]

    assigned_counts = Counter()
    unassigned_counts = Counter()
    open_role_counts = Counter()
    four_distinct_rater_violations = 0
    freshness_violation_count = 0
    max_load_deviation = trace.load_deviation_max
    max_reciprocal_penalty = trace.reciprocal_dyad_penalty_max
    max_specialty_deviation = trace.specialty_deviation_max
    directed_repeat_count = 0
    for planning_entry in current_planning_cases:
        prepared = planning_entry["prepared_case"]
        deferred_roles = tuple(planning_entry["deferred_roles"])
        assigned_now = chosen_assignments.get(prepared.case.id, {})
        assigned_counts.update(assigned_now.keys())
        remaining_roles = [role for role in prepared.unresolved_roles if role not in assigned_now]
        unassigned_counts.update(remaining_roles)
        open_role_counts.update(remaining_roles)
        open_role_counts.update(deferred_roles)

        all_case_assignments = all_assigned_by_case.get(prepared.case.id, {})
        assigned_user_ids = list(all_case_assignments.values())
        distinct_with_index = {
            prepared.case.anes_a_user_id,
            *assigned_user_ids,
        }
        if prepared.case.subset_selected and len(distinct_with_index) != 1 + len(assigned_user_ids):
            four_distinct_rater_violations += 1
        excluded_user_ids = {
            prepared.case.anes_a_user_id,
            *prepared.case.prior_caregiver_user_ids,
        }
        freshness_violation_count += sum(
            int(user_id in excluded_user_ids) for user_id in assigned_user_ids
        )
        case_trace = trace.case_traces.get(prepared.case.id)
        if case_trace is None:
            continue
        for role_trace in case_trace.role_traces.values():
            max_load_deviation = max(max_load_deviation, role_trace.load_deviation)
            max_reciprocal_penalty = max(
                max_reciprocal_penalty,
                role_trace.reciprocal_dyad_penalty,
            )
            max_specialty_deviation = max(
                max_specialty_deviation,
                role_trace.specialty_deviation,
            )
            directed_repeat_count += int(role_trace.directed_dyad_penalty > 1.0)

    block_selected_cases = sum(int(case.id in selected_case_ids) for case in new_block_cases)
    cumulative_cases_missing_b = sum(
        int(StudyRole.B not in all_assigned_by_case.get(case.id, {})) for case in finalized_cases
    )
    cumulative_subset_cases_missing_cd = sum(
        int(
            not {
                StudyRole.C,
                StudyRole.D,
            }.issubset(all_assigned_by_case.get(case.id, {}))
        )
        for case in selected_cases
    )
    subset_cases_in_planning = [
        entry["prepared_case"].case
        for entry in current_planning_cases
        if entry["prepared_case"].case.subset_selected
    ]
    current_cases_missing_b = 0
    subset_cases_with_any_assignments = 0
    subset_cases_with_full_assignments = 0
    subset_cases_with_full_cd_assignments = 0
    subset_cases_with_partial_assignments = 0
    subset_cases_without_assignments = 0
    subset_cases_missing_cd = 0
    subset_cases_deferred = 0
    current_subset_cases_missing_b = 0
    current_subset_cases_deferred_cd = 0
    for planning_entry in current_planning_cases:
        prepared = planning_entry["prepared_case"]
        assigned_roles = set(all_assigned_by_case.get(prepared.case.id, {}))
        if StudyRole.B not in assigned_roles:
            current_cases_missing_b += 1
            if prepared.case.subset_selected:
                current_subset_cases_missing_b += 1
    for case in subset_cases_in_planning:
        assigned_roles = set(all_assigned_by_case.get(case.id, {}))
        has_b = StudyRole.B in assigned_roles
        has_c = StudyRole.C in assigned_roles
        has_d = StudyRole.D in assigned_roles
        if not assigned_roles:
            subset_cases_without_assignments += 1
        else:
            subset_cases_with_any_assignments += 1
        if has_b and has_c and has_d:
            subset_cases_with_full_assignments += 1
        if has_c and has_d:
            subset_cases_with_full_cd_assignments += 1
        else:
            subset_cases_missing_cd += 1
        if (has_c and not has_d) or (has_d and not has_c) or ((has_c or has_d) and not has_b):
            subset_cases_with_partial_assignments += 1
        if not (has_b and has_c and has_d):
            subset_cases_deferred += 1
    for planning_entry in current_planning_cases:
        prepared = planning_entry["prepared_case"]
        if not prepared.case.subset_selected:
            continue
        assigned_roles = set(all_assigned_by_case.get(prepared.case.id, {}))
        if not {StudyRole.C, StudyRole.D}.issubset(assigned_roles):
            current_subset_cases_deferred_cd += 1

    return {
        "scenario": scenario.name,
        "scenario_kind": scenario.kind,
        "repetition": repetition,
        "seed": seed,
        "block_index": block_index + 1,
        "cumulative_finalized_cases": cumulative_finalized,
        "cumulative_selected_cases": cumulative_selected,
        "block_selected_cases": block_selected_cases,
        "target_subset_fraction_gap": (
            (cumulative_selected / max(cumulative_finalized, 1)) - target_fraction
        ),
        "subset_specialty_l1_deviation": sum(specialty_abs_deviations),
        "subset_specialty_max_abs_deviation": max(specialty_abs_deviations, default=0.0),
        "subset_anes_a_rater_l1_deviation": sum(rater_abs_deviations),
        "subset_anes_a_rater_max_abs_deviation": max(rater_abs_deviations, default=0.0),
        "subset_tie_count_block": block_tie_count,
        "subset_tie_count_cumulative": cumulative_tie_count,
        "subset_forced_select_count_block": block_forced_count,
        "subset_forced_select_count_cumulative": cumulative_forced_count,
        "planner_assigned_role_count_total": sum(assigned_counts.values()),
        "planner_assigned_role_count_b": assigned_counts[StudyRole.B],
        "planner_assigned_role_count_c": assigned_counts[StudyRole.C],
        "planner_assigned_role_count_d": assigned_counts[StudyRole.D],
        "planner_unassigned_role_count_total": sum(unassigned_counts.values()),
        "planner_unassigned_role_count_b": unassigned_counts[StudyRole.B],
        "planner_unassigned_role_count_c": unassigned_counts[StudyRole.C],
        "planner_unassigned_role_count_d": unassigned_counts[StudyRole.D],
        "planner_open_role_count_total": sum(open_role_counts.values()),
        "planner_open_role_count_b": open_role_counts[StudyRole.B],
        "planner_open_role_count_c": open_role_counts[StudyRole.C],
        "planner_open_role_count_d": open_role_counts[StudyRole.D],
        "planner_load_deviation_total": trace.load_deviation_total,
        "planner_load_deviation_max": max_load_deviation,
        "planner_directed_dyad_penalty_total": trace.directed_dyad_penalty_total,
        "planner_directed_dyad_repeat_count": directed_repeat_count,
        "planner_reciprocal_dyad_penalty_total": trace.reciprocal_dyad_penalty_total,
        "planner_reciprocal_dyad_penalty_max": max_reciprocal_penalty,
        "planner_specialty_deviation_total": trace.specialty_deviation_total,
        "planner_specialty_deviation_max": max_specialty_deviation,
        "planner_four_distinct_rater_violations": four_distinct_rater_violations,
        "planner_freshness_violation_count_total": freshness_violation_count,
        "planner_objective_total": trace.total_score,
        "planner_deferred_role_count_total": sum(deferred_role_counts.values()),
        "planner_deferred_role_count_b": deferred_role_counts[StudyRole.B],
        "planner_deferred_role_count_c": deferred_role_counts[StudyRole.C],
        "planner_deferred_role_count_d": deferred_role_counts[StudyRole.D],
        "current_cases_missing_b": current_cases_missing_b,
        "cumulative_cases_missing_b": cumulative_cases_missing_b,
        "current_subset_cases_total": len(subset_cases_in_planning),
        "current_subset_cases_missing_b": current_subset_cases_missing_b,
        "current_subset_cases_missing_cd": subset_cases_missing_cd,
        "cumulative_subset_cases_missing_cd": cumulative_subset_cases_missing_cd,
        "current_subset_cases_with_assignments": subset_cases_with_any_assignments,
        "current_subset_cases_with_full_assignments": subset_cases_with_full_assignments,
        "current_subset_cases_with_full_cd_assignments": subset_cases_with_full_cd_assignments,
        "current_subset_cases_with_partial_assignments": subset_cases_with_partial_assignments,
        "current_subset_cases_without_assignments": subset_cases_without_assignments,
        "current_subset_cases_failed_full_assignment": (
            len(subset_cases_in_planning) - subset_cases_with_full_assignments
        ),
        "current_subset_cases_deferred": subset_cases_deferred,
        "current_subset_cases_deferred_cd": current_subset_cases_deferred_cd,
    }


def _scenario_summary_rows(
    *,
    run_summary_rows: list[dict[str, Any]],
    bootstrap_resamples: int,
    seed: int,
    compute_bootstrap_cis: bool,
) -> list[dict[str, Any]]:
    if not run_summary_rows:
        return []
    numeric_metrics = list(_reportable_scenario_metrics())
    grouped: dict[tuple[str, str, int], list[dict[str, Any]]] = defaultdict(list)
    for row in run_summary_rows:
        grouped[(str(row["scenario_kind"]), str(row["scenario"]), int(row["block_index"]))].append(
            row
        )

    rng = Random(seed)
    summary_rows: list[dict[str, Any]] = []
    for (scenario_kind, scenario, block_index), rows in sorted(grouped.items()):
        for metric in numeric_metrics:
            values = [float(row[metric]) for row in rows]
            bootstrap_means = (
                _bootstrap_means(
                    rng=rng,
                    values=values,
                    resamples=bootstrap_resamples,
                )
                if compute_bootstrap_cis
                else []
            )
            sample_sd = _sample_sd(values)
            summary_rows.append(
                {
                    "scenario": scenario,
                    "scenario_kind": scenario_kind,
                    "block_index": block_index,
                    "metric": metric,
                    "mean": _mean(values),
                    "sd": sample_sd,
                    "se": (sample_sd / math.sqrt(len(values))) if values else 0.0,
                    "mean_ci_lower": (
                        _percentile(bootstrap_means, 0.025) if compute_bootstrap_cis else None
                    ),
                    "mean_ci_upper": (
                        _percentile(bootstrap_means, 0.975) if compute_bootstrap_cis else None
                    ),
                    "simulation_interval_lower": _percentile(values, 0.025),
                    "simulation_interval_upper": _percentile(values, 0.975),
                    "repetition_count": len(values),
                    "bootstrap_cis_computed": compute_bootstrap_cis,
                }
            )
    return summary_rows


def _final_block_acceptance_rows(
    *,
    run_summary_rows: list[dict[str, Any]],
    acceptance_policy: RunAcceptancePolicy,
) -> list[dict[str, Any]]:
    if not run_summary_rows:
        return []
    final_block = max(int(row["block_index"]) for row in run_summary_rows)
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in run_summary_rows:
        if int(row["block_index"]) != final_block:
            continue
        grouped[(str(row["scenario_kind"]), str(row["scenario"]))].append(row)

    results: list[dict[str, Any]] = []
    for (scenario_kind, scenario_name), rows in sorted(grouped.items()):
        mean_finalized_cases = _mean([float(row["cumulative_finalized_cases"]) for row in rows])
        mean_selected_cases = _mean([float(row["cumulative_selected_cases"]) for row in rows])
        finalized_cases_pass = (
            abs(mean_finalized_cases - acceptance_policy.target_finalized_cases)
            <= acceptance_policy.finalized_tolerance_cases
        )
        selected_cases_pass = (
            abs(mean_selected_cases - acceptance_policy.target_selected_cases)
            <= acceptance_policy.selected_tolerance_cases
        )
        metric_passes = [
            math.isclose(
                _mean([float(row[metric]) for row in rows]),
                0.0,
                abs_tol=1e-9,
            )
            for metric in acceptance_policy.required_zero_final_block_metrics
        ]
        observed_max_passes = [
            math.isclose(
                max(float(row[metric]) for row in rows),
                0.0,
                abs_tol=1e-9,
            )
            for metric in acceptance_policy.required_zero_final_block_observed_max_metrics
        ]
        zero_metric_pass = all(metric_passes) and all(observed_max_passes)
        result = ScenarioAcceptanceResult(
            scenario_kind=scenario_kind,
            scenario_name=scenario_name,
            final_block=final_block,
            mean_finalized_cases=mean_finalized_cases,
            mean_selected_cases=mean_selected_cases,
            finalized_cases_pass=finalized_cases_pass,
            selected_cases_pass=selected_cases_pass,
            zero_metric_pass=zero_metric_pass,
            passed=finalized_cases_pass and selected_cases_pass and zero_metric_pass,
        )
        results.append(
            {
                "scenario": result.scenario_name,
                "scenario_kind": result.scenario_kind,
                "final_block": result.final_block,
                "mean_finalized_cases": result.mean_finalized_cases,
                "mean_selected_cases": result.mean_selected_cases,
                "finalized_cases_pass": result.finalized_cases_pass,
                "selected_cases_pass": result.selected_cases_pass,
                "zero_metric_pass": result.zero_metric_pass,
                "passed": result.passed,
            }
        )
    return results


def _evaluate_run_acceptance(
    *,
    acceptance_rows: list[dict[str, Any]],
    validation_mode: Literal["none", "record_only", "strict"],
) -> dict[str, Any]:
    failed_scenarios = [
        str(row["scenario_kind"]) for row in acceptance_rows if not bool(row["passed"])
    ]
    passed = not failed_scenarios
    return {
        "passed": passed,
        "validation_mode": validation_mode,
        "failed_scenarios": failed_scenarios,
        "acceptance_summary": {
            "scenario_count": len(acceptance_rows),
            "passed_count": sum(1 for row in acceptance_rows if bool(row["passed"])),
            "rows": acceptance_rows,
        },
        "generated_at_utc": datetime.now(UTC).isoformat(),
    }


def _derive_seed(base_seed: int, *parts: Any) -> int:
    payload = json.dumps([base_seed, *parts], sort_keys=True, default=str).encode("utf-8")
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big") % (2**31)


def _template_specialty_weights(
    *,
    scenario: ScenarioDefinition,
    block_index: int,
    config: SimulationConfig,
    frontloaded_specialties: tuple[str, ...],
) -> dict[str, float]:
    weights = {specialty: 1.0 for specialty in SURGICAL_SPECIALTY_VALUES}
    if scenario.specialty_mode != "frontload":
        return weights
    multiplier = 1.0
    block_number = block_index + 1
    peak_end_block = _scenario_specialty_frontload_peak_end_block(
        scenario=scenario,
        config=config,
        block_count=config.block_count,
    )
    decay_end_block = _scenario_specialty_frontload_decay_end_block(
        scenario=scenario,
        config=config,
        block_count=config.block_count,
    )
    if block_number <= peak_end_block:
        multiplier = config.specialty_frontload_weight
    elif block_number <= decay_end_block:
        multiplier = config.specialty_frontload_decay_weight
    for specialty in frontloaded_specialties:
        weights[specialty] = multiplier
    return weights


def _sample_dirichlet_weights(
    *,
    rng: Random,
    template: dict[str, float],
    concentration: float,
) -> dict[str, float]:
    draws = {
        key: rng.gammavariate(max(weight * concentration, 1e-6), 1.0)
        for key, weight in template.items()
    }
    total = sum(draws.values())
    if total <= 0:
        uniform = 1 / max(len(draws), 1)
        return {key: uniform for key in draws}
    return {key: value / total for key, value in draws.items()}


def _sample_case_count(
    *,
    rng: Random,
    config: SimulationConfig,
    multiplier: float,
) -> int:
    base_count = 0
    if rng.random() < min(config.on_service_probability * min(multiplier, 1.25), 1.0):
        base_count = 1 + rng.randrange(config.max_a_cases_per_block_per_rater)
    elif rng.random() < config.off_service_grace_probability:
        base_count = 1
    return min(config.max_a_cases_per_block_per_rater, max(0, int(round(base_count * multiplier))))


def _sample_additional_prior_caregiver_ids(
    *,
    rng: Random,
    raters: list[SyntheticRater],
    anes_a_user_id: UUID,
    config: SimulationConfig,
) -> tuple[UUID, ...]:
    if (
        config.additional_prior_caregiver_case_fraction <= 0
        or config.additional_prior_caregiver_max <= 0
        or rng.random() >= config.additional_prior_caregiver_case_fraction
    ):
        return tuple()
    eligible_user_ids = [rater.id for rater in raters if rater.id != anes_a_user_id]
    if not eligible_user_ids:
        return tuple()
    additional_count = min(
        len(eligible_user_ids),
        1 + rng.randrange(config.additional_prior_caregiver_max),
    )
    selected_user_ids = cast(
        list[UUID],
        rng.sample(eligible_user_ids, k=additional_count),
    )
    return cast(tuple[UUID, ...], tuple(sorted(selected_user_ids, key=str)))


def _sample_specialty_for_rater(
    *,
    rng: Random,
    rater: SyntheticRater,
    block_index: int,
    block_weights: dict[str, float],
    config: SimulationConfig,
) -> str:
    preferred = rater.preferred_specialties_by_block[block_index]
    if not preferred:
        return _weighted_choice(rng, block_weights)
    preferred_set = set(preferred)
    weights: dict[str, float] = {}
    remaining = [
        specialty for specialty in SURGICAL_SPECIALTY_VALUES if specialty not in preferred_set
    ]
    preferred_share = rater.specialty_preference_share
    remaining_share = max(1.0 - preferred_share, 0.0)
    preferred_weight = preferred_share / max(len(preferred), 1)
    remaining_denominator = sum(block_weights[specialty] for specialty in remaining)
    for specialty in preferred:
        weights[specialty] = preferred_weight
    for specialty in remaining:
        if remaining_denominator > 0:
            weights[specialty] = remaining_share * (
                block_weights[specialty] / remaining_denominator
            )
        else:
            weights[specialty] = remaining_share / max(len(remaining), 1)
    return _weighted_choice(rng, weights)


def _rotation_window_options(config: SimulationConfig) -> tuple[int, ...]:
    raw_options = tuple(
        window for window in config.rotating_specialist_window_options if int(window) > 0
    )
    if raw_options:
        return tuple(int(window) for window in raw_options)
    if int(config.rotation_window_blocks) <= 0:
        raise ValueError("rotation_window_blocks must be positive.")
    return (int(config.rotation_window_blocks),)


def _scenario_rater_frontload_fraction(
    *,
    scenario: ScenarioDefinition,
    config: SimulationConfig,
) -> float:
    return (
        scenario.rater_frontload_fraction
        if scenario.rater_frontload_fraction is not None
        else config.rater_frontload_fraction
    )


def _scenario_rater_frontload_multiplier(
    *,
    scenario: ScenarioDefinition,
    config: SimulationConfig,
) -> float:
    return (
        scenario.rater_frontload_multiplier
        if scenario.rater_frontload_multiplier is not None
        else config.rater_frontload_multiplier
    )


def _scenario_rater_frontload_start_block(
    *,
    scenario: ScenarioDefinition,
    config: SimulationConfig,
) -> int:
    return (
        scenario.rater_frontload_start_block
        if scenario.rater_frontload_start_block is not None
        else config.rater_frontload_start_block
    )


def _scenario_rater_frontload_end_block(
    *,
    scenario: ScenarioDefinition,
    config: SimulationConfig,
    block_count: int,
) -> int:
    end_block = (
        scenario.rater_frontload_end_block
        if scenario.rater_frontload_end_block is not None
        else config.rater_frontload_end_block
    )
    return min(max(end_block, 0), block_count)


def _scenario_specialty_frontload_peak_end_block(
    *,
    scenario: ScenarioDefinition,
    config: SimulationConfig,
    block_count: int,
) -> int:
    peak_end = (
        scenario.specialty_frontload_peak_end_block
        if scenario.specialty_frontload_peak_end_block is not None
        else config.specialty_frontload_peak_end_block
    )
    return min(max(peak_end, 0), block_count)


def _scenario_specialty_frontload_decay_end_block(
    *,
    scenario: ScenarioDefinition,
    config: SimulationConfig,
    block_count: int,
) -> int:
    decay_end = (
        scenario.specialty_frontload_decay_end_block
        if scenario.specialty_frontload_decay_end_block is not None
        else config.specialty_frontload_decay_end_block
    )
    return min(max(decay_end, 0), block_count)


def _is_block_in_window(
    *,
    block_number: int,
    start_block: int,
    end_block: int,
) -> bool:
    return start_block <= block_number <= end_block


def _seeded_tie_breaker(rng: Random):
    return lambda: bool(rng.getrandbits(1))


def _seeded_uuid(rng: Random) -> UUID:
    return UUID(int=rng.getrandbits(128), version=4)


def _weighted_choice(rng: Random, weights: dict[str, float]) -> str:
    cutoff = rng.random()
    running = 0.0
    last_key = next(iter(weights))
    total = sum(weights.values())
    if total <= 0:
        return last_key
    for key, weight in weights.items():
        running += weight / total
        last_key = key
        if cutoff <= running:
            return key
    return last_key


def _largest_remainder_counts(*, total: int, proportions: list[float]) -> list[int]:
    if total < 0:
        raise ValueError("total must be non-negative.")
    if any(float(proportion) < 0 for proportion in proportions):
        raise ValueError("proportions must be non-negative.")
    if not math.isclose(sum(proportions), 1.0, rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError("proportions must sum to 1.0.")
    raw = [total * proportion for proportion in proportions]
    counts = [int(value) for value in raw]
    remainder = total - sum(counts)
    ranked = sorted(
        range(len(raw)),
        key=lambda index: (raw[index] - counts[index], -index),
        reverse=True,
    )
    for index in ranked[:remainder]:
        counts[index] += 1
    return counts


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=_json_default) + "\n",
        encoding="utf-8",
    )


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fieldnames: list[str] = []
    for row in rows:
        for key in row:
            if key not in fieldnames:
                fieldnames.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _git_sha() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        )
    except Exception:
        return None
    return result.stdout.strip() or None


def _json_default(value: Any) -> str:
    if isinstance(value, (datetime, date, Path, UUID)):
        return str(value)
    raise TypeError(f"Object of type {value.__class__.__name__} is not JSON serializable")


def _bootstrap_means(*, rng: Random, values: list[float], resamples: int) -> list[float]:
    if not values:
        return [0.0]
    draws: list[float] = []
    for _ in range(max(resamples, 1)):
        sample = [values[rng.randrange(len(values))] for _ in range(len(values))]
        draws.append(_mean(sample))
    draws.sort()
    return draws


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    index = fraction * (len(ordered) - 1)
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    weight = index - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _mean(values: list[float]) -> float:
    return sum(values) / max(len(values), 1)


def _sample_sd(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean_value = _mean(values)
    return math.sqrt(sum((value - mean_value) ** 2 for value in values) / (len(values) - 1))


__all__ = [
    "DEFAULT_OUTPUT_ROOT",
    "RunAcceptancePolicy",
    "ScenarioDefinition",
    "ScenarioCalibration",
    "ScenarioAcceptanceResult",
    "SimulationConfig",
    "StudyPreset",
    "SyntheticCase",
    "SyntheticRater",
    "SyntheticUser",
    "config_for_study_weeks",
    "default_acceptance_policy_for_weeks",
    "default_scenarios",
    "scenarios_for_study_weeks",
    "run_anes_matching_study",
    "study_preset_for_weeks",
]
