"""Robust hyperparameter search helpers for anes matching simulations."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import suppress
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from functools import partial
from pathlib import Path
from statistics import mean
from tempfile import NamedTemporaryFile
from typing import Any
from uuid import uuid4

from scipy.stats import qmc
from study_app.services.block_planner_engine import (
    DEFAULT_PLANNER_SCORING_WEIGHTS,
    PlannerScoringWeights,
)
from study_app.services.selection import (
    DEFAULT_SUBSET_SELECTION_WEIGHTS,
    SubsetSelectionWeights,
)
from study_app.specialties import SURGICAL_SPECIALTY_VALUES
from tqdm.auto import tqdm

from . import anes_matching as am
from ._cache_utils import cache_lock as _cache_lock
from ._runtime_fingerprint import (
    runtime_fingerprint,
    runtime_fingerprint_payload,
    sobol_runtime_fingerprint,
    sobol_runtime_fingerprint_payload,
)

SEARCH_OUTPUT_DIRNAME = "hyperparameter-search"
SHARED_CACHE_DIRNAME = "_cache"
CACHE_SCHEMA_VERSION = "v7"
CODE_VERSION = "hybrid-grid-v3-rater-window-v1"
GRID_VERSION = 3
SETTING_EVALUATION_SEED_POLICY_VERSION = "shared-trajectory-across-settings-v1"
ENVIRONMENT_ALIGNMENT_SEED_POLICY_VERSION = "stable-family-seeds-v1"
ENVIRONMENT_ALIGNMENT_SEARCH_POLICY_VERSION = "coordinate-descent-v1"
ALIGNMENT_LOSS_VERSION = "finalized-selected-loss-v1"
SOBOL_SEQUENCE_MODE = "scrambled_sequential"
DEFAULT_PRIMARY_OBJECTIVES = (
    "worst_subset_specialty_l1_deviation",
    "worst_subset_specialty_max_abs_deviation",
    "worst_planner_load_deviation_max",
    "avg_planner_directed_dyad_repeat_count",
)
BLOCKER_METRICS = (
    "cumulative_cases_missing_b",
    "cumulative_subset_cases_missing_cd",
    "planner_freshness_violation_count_total",
    "current_subset_cases_with_partial_assignments",
    "planner_open_role_count_total",
    "planner_unassigned_role_count_total",
)
PRIMARY_ENVIRONMENT_METRICS = (
    "subset_specialty_l1_deviation",
    "subset_specialty_max_abs_deviation",
    "subset_anes_a_rater_l1_deviation",
    "planner_load_deviation_max",
    "planner_directed_dyad_repeat_count",
    "planner_reciprocal_dyad_penalty_max",
    "target_subset_fraction_gap",
)
SECONDARY_ENVIRONMENT_METRICS = (
    "planner_specialty_deviation_max",
    "planner_load_deviation_total",
)
AGGREGATED_METRIC_NAMES = (
    BLOCKER_METRICS + PRIMARY_ENVIRONMENT_METRICS + SECONDARY_ENVIRONMENT_METRICS
)
CORE_AGGREGATED_RECORD_METRICS = DEFAULT_PRIMARY_OBJECTIVES + (
    "worst_subset_anes_a_rater_l1_deviation",
    "worst_planner_reciprocal_dyad_penalty_max",
    "avg_abs_target_subset_fraction_gap",
)
ENVIRONMENT_ALIGNMENT_SCALE_CANDIDATES = tuple(round(0.5 + 0.1 * index, 1) for index in range(11))
KEY_DIFFICULT_ENVIRONMENT_RATER_COUNT = 30
HYPERPARAMETER_TERM_ORDER = ("x", "y", "z", "a", "b", "c", "d")
SUBSET_TERMS = ("x", "y", "z")
PLANNER_TERMS = ("a", "b", "c", "d")
DEFAULT_LOGRATIO_TAU = math.log(2) / 2
LATENT_FIELDS = tuple(
    field_name
    for term in HYPERPARAMETER_TERM_ORDER
    for field_name in (f"{term}_active", f"{term}_bucket")
)


@dataclass(frozen=True)
class HyperparameterSetting:
    x_active: int
    x_bucket: int
    y_active: int
    y_bucket: int
    z_active: int
    z_bucket: int
    a_active: int
    a_bucket: int
    b_active: int
    b_bucket: int
    c_active: int
    c_bucket: int
    d_active: int
    d_bucket: int

    def as_tuple(self) -> tuple[int, ...]:
        return tuple(int(getattr(self, field_name)) for field_name in LATENT_FIELDS)

    def canonicalized(self) -> HyperparameterSetting:
        payload: dict[str, int] = {}
        for term in HYPERPARAMETER_TERM_ORDER:
            active_value = 1 if int(getattr(self, f"{term}_active")) else 0
            bucket_value = int(getattr(self, f"{term}_bucket")) if active_value else 0
            payload[f"{term}_active"] = active_value
            payload[f"{term}_bucket"] = bucket_value
        return HyperparameterSetting(**payload)

    def is_valid(self) -> bool:
        canonical = self.canonicalized()
        return bool(canonical.active_term_count(group="subset")) and bool(
            canonical.active_term_count(group="planner")
        )

    def active_term_count(self, *, group: str | None = None) -> int:
        terms = (
            HYPERPARAMETER_TERM_ORDER
            if group is None
            else SUBSET_TERMS
            if group == "subset"
            else PLANNER_TERMS
        )
        return sum(int(getattr(self, f"{term}_active")) for term in terms)

    def bucket_norm_squared(self) -> int:
        return sum(
            int(getattr(self, f"{term}_bucket")) ** 2
            for term in HYPERPARAMETER_TERM_ORDER
            if int(getattr(self, f"{term}_active"))
        )

    def decoded_weights(self, *, tau: float = DEFAULT_LOGRATIO_TAU) -> dict[str, float]:
        canonical = self.canonicalized()
        weights: dict[str, float] = {}
        for terms in (SUBSET_TERMS, PLANNER_TERMS):
            scores = {
                term: math.exp(tau * int(getattr(canonical, f"{term}_bucket")))
                for term in terms
                if int(getattr(canonical, f"{term}_active"))
            }
            denominator = sum(scores.values())
            for term in terms:
                weights[term] = scores.get(term, 0.0) / denominator if denominator else 0.0
        return weights

    def subset_weights(self, *, tau: float = DEFAULT_LOGRATIO_TAU) -> SubsetSelectionWeights:
        weights = self.decoded_weights(tau=tau)
        return SubsetSelectionWeights(
            target_fraction_weight=weights["x"],
            specialty_balance_weight=weights["y"],
            anes_a_proportionality_weight=weights["z"],
        )

    def planner_weights(self, *, tau: float = DEFAULT_LOGRATIO_TAU) -> PlannerScoringWeights:
        weights = self.decoded_weights(tau=tau)
        return PlannerScoringWeights(
            load_balance_weight=weights["a"],
            directed_dyad_weight=weights["b"],
            reciprocal_dyad_weight=weights["c"],
            specialty_exposure_weight=weights["d"],
        )

    def key(self) -> str:
        canonical = self.canonicalized()
        parts = []
        for term in HYPERPARAMETER_TERM_ORDER:
            parts.append(
                f"{term}{getattr(canonical, f'{term}_active')}-"
                f"{getattr(canonical, f'{term}_bucket')}"
            )
        return "_".join(parts)

    def report_payload(self, *, tau: float = DEFAULT_LOGRATIO_TAU) -> dict[str, float | int]:
        canonical = self.canonicalized()
        decoded = canonical.decoded_weights(tau=tau)
        payload: dict[str, float | int] = {}
        for term in HYPERPARAMETER_TERM_ORDER:
            payload[f"{term}_active"] = int(getattr(canonical, f"{term}_active"))
            payload[f"{term}_bucket"] = int(getattr(canonical, f"{term}_bucket"))
            payload[f"decoded_{term}_weight"] = float(decoded[term])
        payload["active_term_count"] = canonical.active_term_count()
        payload["bucket_norm_squared"] = canonical.bucket_norm_squared()
        return payload


@dataclass(frozen=True)
class SampledSetting:
    sobol_index: int
    seed: int
    setting: HyperparameterSetting


@dataclass(frozen=True)
class SobolSamplingResult:
    sampled_settings: list[SampledSetting]
    raw_draws_consumed: int
    invalid_mask_rejections: int
    canonical_duplicate_rejections: int


@dataclass(frozen=True)
class StageExecutionPolicy:
    summary_mode: str
    compute_bootstrap_cis: bool
    compute_trace_rows: bool


@dataclass(frozen=True)
class ContributionSkew:
    low_fraction: int
    typical_fraction: int
    prolific_fraction: int

    def normalized(self) -> tuple[float, float, float]:
        total = max(self.low_fraction + self.typical_fraction + self.prolific_fraction, 1)
        return (
            self.low_fraction / total,
            self.typical_fraction / total,
            self.prolific_fraction / total,
        )

    def key(self) -> str:
        return f"{self.low_fraction}-{self.typical_fraction}-{self.prolific_fraction}"


@dataclass(frozen=True)
class EnvironmentFamily:
    raters: int
    weeks: int
    specialty_concentration: float
    contribution_skew: ContributionSkew

    def key(self) -> str:
        return (
            f"R{self.raters}_W{self.weeks}_"
            f"C{self.specialty_concentration:.2f}_"
            f"S{self.contribution_skew.key()}"
        )


@dataclass(frozen=True)
class EnvironmentCell:
    family: EnvironmentFamily
    scenario_key: str

    def key(self) -> str:
        return f"{self.family.key()}__{self.scenario_key}"


@dataclass(frozen=True)
class EnvironmentAlignment:
    family: EnvironmentFamily
    on_service_probability: float
    volume_scale: float
    mean_finalized_cases: float
    mean_selected_cases: float
    alignment_loss: float

    def key(self) -> str:
        return self.family.key()


@dataclass(frozen=True)
class EnvironmentGridSpec:
    raters: tuple[int, ...]
    study_weeks: tuple[int, ...]
    scenario_kinds: tuple[str, ...]
    specialty_concentration_levels: tuple[float, ...]
    contribution_skews: tuple[ContributionSkew, ...]
    grid_version: int = GRID_VERSION

    @property
    def family_count(self) -> int:
        return (
            len(self.raters)
            * len(self.study_weeks)
            * len(self.specialty_concentration_levels)
            * len(self.contribution_skews)
        )

    @property
    def cell_count(self) -> int:
        return self.family_count * len(self.scenario_kinds)


@dataclass(frozen=True)
class HyperparameterSearchConfig:
    sample_count: int = 1024
    initial_reps: int = 10
    environment_alignment_reps: int = 10
    final_reps: int = 100
    shortlist_size: int = 10
    max_refinement_rounds: int = 12
    frontier_growth_stop_threshold: float = 0.05
    lexicographic_improvement_stop_threshold: float = 0.02
    composite_improvement_stop_threshold: float = 0.02
    max_workers: int | None = None
    base_seed: int = 42
    target_finalized_cases: int = 250
    target_selected_cases: int = 60
    parent_run_dir: str | None = None
    shared_cache_dir: str | None = None
    execution_backend: str = "auto"
    raters: tuple[int, ...] = (30, 35, 40)
    study_weeks: tuple[int, ...] = (4, 6, 8)
    scenarios: tuple[str, ...] = (
        "balanced",
        "rater_frontload",
        "specialty_frontload",
        "correlated_skew",
        "dropout_only",
        "onboard_only",
        "dropout_plus_onboarding",
    )
    specialty_concentration_levels: tuple[float, float] = (0.4, 0.8)
    contribution_skews: tuple[ContributionSkew, ContributionSkew] = (
        ContributionSkew(25, 60, 15),
        ContributionSkew(40, 40, 20),
    )
    parameterization_kind: str = "logratio_mask_v1"
    logratio_bucket_min: int = -6
    logratio_bucket_max: int = 6
    logratio_tau: float = DEFAULT_LOGRATIO_TAU
    gate_threshold: float = 0.5


class ExecutionBackend(StrEnum):
    AUTO = "auto"
    PROCESS = "process"
    SERIAL = "serial"


@dataclass(frozen=True)
class SearchPlan:
    config: HyperparameterSearchConfig
    grid_spec: EnvironmentGridSpec
    stage_policy: dict[str, StageExecutionPolicy]
    shared_cache_dir: Path
    output_dir: Path
    run_spec_fingerprint: str
    expansion_compatibility_fingerprint: str


@dataclass(frozen=True)
class ExecutionConfig:
    requested_backend: ExecutionBackend
    resolved_backend: ExecutionBackend
    requested_max_workers: int | None
    resolved_max_workers: int
    shared_cache_dir: Path
    output_dir: Path


def _stage_execution_policy(*, stage_name: str) -> StageExecutionPolicy:
    return StageExecutionPolicy(
        summary_mode="search_fast_path",
        compute_bootstrap_cis=(stage_name == "final_confirmation"),
        compute_trace_rows=False,
    )


def _environment_grid_spec(config: HyperparameterSearchConfig) -> EnvironmentGridSpec:
    return EnvironmentGridSpec(
        raters=config.raters,
        study_weeks=config.study_weeks,
        scenario_kinds=config.scenarios,
        specialty_concentration_levels=config.specialty_concentration_levels,
        contribution_skews=config.contribution_skews,
    )


def build_search_plan(
    *,
    config: HyperparameterSearchConfig,
    output_dir: Path | None = None,
) -> SearchPlan:
    resolved_output_dir = output_dir or _default_search_output_dir()
    resolved_shared_cache_dir = (
        Path(config.shared_cache_dir)
        if config.shared_cache_dir is not None
        else _default_shared_cache_dir(resolved_output_dir)
    )
    plan = SearchPlan(
        config=config,
        grid_spec=_environment_grid_spec(config),
        stage_policy={
            "environment_alignment": _stage_execution_policy(stage_name="environment_alignment"),
            "initial": _stage_execution_policy(stage_name="initial"),
            "refinement": _stage_execution_policy(stage_name="refinement_round_1"),
            "final_confirmation": _stage_execution_policy(stage_name="final_confirmation"),
        },
        shared_cache_dir=resolved_shared_cache_dir,
        output_dir=resolved_output_dir,
        run_spec_fingerprint="",
        expansion_compatibility_fingerprint="",
    )
    return replace(
        plan,
        run_spec_fingerprint=_compute_run_spec_fingerprint(plan=plan),
        expansion_compatibility_fingerprint=_compute_expansion_compatibility_fingerprint(plan=plan),
    )


def resolve_execution_config(
    *,
    config: HyperparameterSearchConfig,
    output_dir: Path,
    parent_run_dir: Path | None = None,
) -> ExecutionConfig:
    resolved_shared_cache_dir = _resolve_shared_cache_dir(
        configured_shared_cache_dir=config.shared_cache_dir,
        output_dir=output_dir,
        parent_run_dir=parent_run_dir,
    )
    requested_backend = ExecutionBackend(config.execution_backend)
    resolved_max_workers = _resolve_max_workers(config.max_workers)
    return ExecutionConfig(
        requested_backend=requested_backend,
        resolved_backend=_resolve_backend(
            requested_backend=requested_backend,
            resolved_max_workers=resolved_max_workers,
        ),
        requested_max_workers=config.max_workers,
        resolved_max_workers=resolved_max_workers,
        shared_cache_dir=resolved_shared_cache_dir,
        output_dir=output_dir,
    )


def _resolve_shared_cache_dir(
    *,
    configured_shared_cache_dir: str | None,
    output_dir: Path,
    parent_run_dir: Path | None,
) -> Path:
    if configured_shared_cache_dir is not None:
        return Path(configured_shared_cache_dir)
    if parent_run_dir is not None:
        parent_manifest_path = parent_run_dir / "manifest.json"
        if parent_manifest_path.exists():
            parent_manifest = _read_required_json_object(
                parent_manifest_path,
                description="parent run manifest",
            )
            inherited = parent_manifest.get("shared_cache_dir")
            if inherited:
                return Path(str(inherited))
    return _default_shared_cache_dir(output_dir)


def _is_interactive_main() -> bool:
    main_module = sys.modules.get("__main__")
    main_file = getattr(main_module, "__file__", None)
    if not main_file:
        return True
    return str(main_file) in {"<stdin>", "-c"}


def _resolve_backend(
    *,
    requested_backend: ExecutionBackend,
    resolved_max_workers: int,
) -> ExecutionBackend:
    if requested_backend is ExecutionBackend.AUTO:
        if resolved_max_workers <= 1 or _is_interactive_main():
            return ExecutionBackend.SERIAL
        return ExecutionBackend.PROCESS
    return requested_backend


def _compute_run_spec_fingerprint(*, plan: SearchPlan) -> str:
    return _fingerprint(
        {
            "config": {
                key: value
                for key, value in _jsonify(asdict(plan.config)).items()
                if key
                not in {"max_workers", "execution_backend", "shared_cache_dir", "parent_run_dir"}
            },
            "sobol": {
                "sample_count": plan.config.sample_count,
                "seed": plan.config.base_seed,
                "sequence_mode": SOBOL_SEQUENCE_MODE,
                "dimensions": len(HYPERPARAMETER_TERM_ORDER) * 2,
            },
            "search_space": {
                "parameterization_kind": plan.config.parameterization_kind,
                "gate_threshold": plan.config.gate_threshold,
                "bucket_bounds": {
                    "min": plan.config.logratio_bucket_min,
                    "max": plan.config.logratio_bucket_max,
                },
                "logratio_tau": plan.config.logratio_tau,
                "terms": list(HYPERPARAMETER_TERM_ORDER),
                "groups": {
                    "subset": list(SUBSET_TERMS),
                    "planner": list(PLANNER_TERMS),
                },
            },
            "seed_plan": {
                "base_seed": plan.config.base_seed,
                "initial_iteration_seed": _iteration_seed(plan.config.base_seed, 0),
                "refinement_seed_rule": "base_seed + round_index",
                "final_confirmation_seed_rule": "base_seed + executed_refinement_rounds + 1",
                "setting_evaluation_seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "environment_alignment_seed_policy_version": (
                    ENVIRONMENT_ALIGNMENT_SEED_POLICY_VERSION
                ),
                "trajectory_seed_policy_version": am.TRAJECTORY_SEED_POLICY_VERSION,
                "split_trajectory_and_evaluation_randomness": True,
            },
            "environment_grid": {
                "grid_version": plan.grid_spec.grid_version,
                "raters": plan.grid_spec.raters,
                "study_weeks": plan.grid_spec.study_weeks,
                "scenario_kinds": plan.grid_spec.scenario_kinds,
                "specialty_concentration_levels": plan.grid_spec.specialty_concentration_levels,
                "contribution_skews": [asdict(skew) for skew in plan.grid_spec.contribution_skews],
                "family_count": plan.grid_spec.family_count,
                "cell_count": plan.grid_spec.cell_count,
                "volume_multipliers": {
                    "low": am.SimulationConfig.low_volume_multiplier,
                    "typical": am.SimulationConfig.typical_volume_multiplier,
                    "prolific": am.SimulationConfig.prolific_volume_multiplier,
                },
            },
            "stage_policy": {name: asdict(policy) for name, policy in plan.stage_policy.items()},
            "objectives": {
                "primary_pareto": list(DEFAULT_PRIMARY_OBJECTIVES),
                "minimax_regret": list(PRIMARY_ENVIRONMENT_METRICS),
                "blockers": list(BLOCKER_METRICS),
            },
            "cache_semantics": {
                "setting_evaluation": _setting_evaluation_semantic_fingerprint(
                    logratio_tau=plan.config.logratio_tau,
                    grid_version=plan.grid_spec.grid_version,
                    scenario_registry_version=am.SCENARIO_REGISTRY_VERSION,
                ),
                "environment_alignment": _environment_alignment_semantic_fingerprint(plan.config),
            },
            "schema_version": CACHE_SCHEMA_VERSION,
            "code_version": CODE_VERSION,
        }
    )


def _compute_expansion_compatibility_fingerprint(*, plan: SearchPlan) -> str:
    return _fingerprint(
        {
            "sobol": {
                "seed": plan.config.base_seed,
                "sequence_mode": SOBOL_SEQUENCE_MODE,
                "dimensions": len(HYPERPARAMETER_TERM_ORDER) * 2,
            },
            "search_space": {
                "parameterization_kind": plan.config.parameterization_kind,
                "gate_threshold": plan.config.gate_threshold,
                "bucket_bounds": {
                    "min": plan.config.logratio_bucket_min,
                    "max": plan.config.logratio_bucket_max,
                },
                "logratio_tau": plan.config.logratio_tau,
                "terms": list(HYPERPARAMETER_TERM_ORDER),
                "groups": {
                    "subset": list(SUBSET_TERMS),
                    "planner": list(PLANNER_TERMS),
                },
            },
            "environment_grid": {
                "grid_version": plan.grid_spec.grid_version,
                "raters": plan.grid_spec.raters,
                "study_weeks": plan.grid_spec.study_weeks,
                "scenario_kinds": plan.grid_spec.scenario_kinds,
                "specialty_concentration_levels": plan.grid_spec.specialty_concentration_levels,
                "contribution_skews": [asdict(skew) for skew in plan.grid_spec.contribution_skews],
            },
            "targets": {
                "target_finalized_cases": plan.config.target_finalized_cases,
                "target_selected_cases": plan.config.target_selected_cases,
            },
            "stage_policy": {name: asdict(policy) for name, policy in plan.stage_policy.items()},
            "objectives": {
                "primary_pareto": list(DEFAULT_PRIMARY_OBJECTIVES),
                "minimax_regret": list(PRIMARY_ENVIRONMENT_METRICS),
                "blockers": list(BLOCKER_METRICS),
            },
            "cache_semantics": {
                "setting_evaluation": _setting_evaluation_semantic_fingerprint(
                    logratio_tau=plan.config.logratio_tau,
                    grid_version=plan.grid_spec.grid_version,
                    scenario_registry_version=am.SCENARIO_REGISTRY_VERSION,
                ),
                "environment_alignment": _environment_alignment_semantic_fingerprint(plan.config),
            },
            "schema_version": CACHE_SCHEMA_VERSION,
            "code_version": CODE_VERSION,
        }
    )


def _compute_execution_fingerprint(*, execution: ExecutionConfig) -> str:
    return _fingerprint(
        {
            "requested_backend": execution.requested_backend.value,
            "resolved_backend": execution.resolved_backend.value,
            "requested_max_workers": execution.requested_max_workers,
            "resolved_max_workers": execution.resolved_max_workers,
            "shared_cache_dir": str(execution.shared_cache_dir),
            "output_dir": str(execution.output_dir),
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "runtime_fingerprint": runtime_fingerprint(),
        }
    )


def run_hyperparameter_search(
    *,
    output_dir: Path | None = None,
    config: HyperparameterSearchConfig | None = None,
) -> dict[str, Path]:
    resolved_input_config = config or HyperparameterSearchConfig()
    plan = build_search_plan(config=resolved_input_config, output_dir=output_dir)
    plan.output_dir.mkdir(parents=True, exist_ok=True)
    execution = resolve_execution_config(
        config=resolved_input_config,
        output_dir=plan.output_dir,
        parent_run_dir=Path(resolved_input_config.parent_run_dir)
        if resolved_input_config.parent_run_dir
        else None,
    )
    execution.shared_cache_dir.mkdir(parents=True, exist_ok=True)
    resolved_config = replace(
        resolved_input_config,
        max_workers=execution.resolved_max_workers,
        shared_cache_dir=str(execution.shared_cache_dir),
        execution_backend=execution.resolved_backend.value,
    )

    sampling_result = _sobol_sampling_result(
        sample_count=resolved_config.sample_count,
        seed=resolved_config.base_seed,
        config=resolved_config,
    )
    initial_settings = sampling_result.sampled_settings
    resolved_plan = replace(plan, config=resolved_config)
    if resolved_config.parent_run_dir:
        _validate_parent_run_prefix(
            parent_run_dir=Path(resolved_config.parent_run_dir),
            plan=resolved_plan,
            initial_settings=initial_settings,
        )
    run_manifest = _build_run_manifest(
        plan=resolved_plan,
        execution=execution,
        initial_settings=initial_settings,
        sampling_result=sampling_result,
    )
    manifest_path = plan.output_dir / "manifest.json"
    if manifest_path.exists():
        existing_manifest = _read_required_json_object(
            manifest_path,
            description="run manifest",
        )
        if existing_manifest.get("run_spec_fingerprint") != run_manifest["run_spec_fingerprint"]:
            raise ValueError(
                "Existing run manifest does not match the current search "
                "configuration. Use a fresh output directory."
            )
        run_manifest["run_id"] = str(existing_manifest.get("run_id", run_manifest["run_id"]))
        run_manifest["generated_at_utc"] = str(
            existing_manifest.get("generated_at_utc", run_manifest["generated_at_utc"])
        )
    _write_json_atomic(manifest_path, run_manifest)

    _write_json_atomic(
        plan.output_dir / "initial_settings.json",
        {
            "count": len(initial_settings),
            "seed": resolved_config.base_seed,
            "sobol_sequence_mode": SOBOL_SEQUENCE_MODE,
            "parameterization_kind": resolved_config.parameterization_kind,
            "raw_draws_consumed": sampling_result.raw_draws_consumed,
            "invalid_mask_rejections": sampling_result.invalid_mask_rejections,
            "canonical_duplicate_rejections": sampling_result.canonical_duplicate_rejections,
            "settings": [
                {
                    "sobol_index": sampled.sobol_index,
                    "seed": sampled.seed,
                    "setting": asdict(sampled.setting.canonicalized()),
                    "decoded_weights": sampled.setting.report_payload(
                        tau=resolved_config.logratio_tau
                    ),
                }
                for sampled in initial_settings
            ],
        },
    )

    environment_alignments = align_environment_families(
        output_dir=plan.output_dir,
        shared_cache_dir=execution.shared_cache_dir,
        config=resolved_config,
        execution=execution,
    )
    evaluated: dict[tuple[int, ...], dict[str, Any]] = {}

    initial_records = evaluate_settings(
        stage_name="initial",
        settings=[sampled.setting for sampled in initial_settings],
        environment_alignments=environment_alignments,
        output_dir=plan.output_dir,
        shared_cache_dir=execution.shared_cache_dir,
        reps=resolved_config.initial_reps,
        iteration_seed=_iteration_seed(resolved_config.base_seed, 0),
        config=resolved_config,
        execution=execution,
    )
    for record in initial_records:
        evaluated[_setting_from_dict(record["setting"]).as_tuple()] = record
    _recompute_frontier_and_regret(
        records=list(evaluated.values()), output_dir=plan.output_dir, stage_name="initial"
    )

    previous_frontier_keys = {
        _setting_from_dict(record["setting"]).as_tuple()
        for record in evaluated.values()
        if record.get("is_pareto_frontier")
    }
    previous_best_lex = _best_lexicographic_regret(list(evaluated.values()))
    previous_best_composite = _best_composite_regret(list(evaluated.values()))
    executed_refinement_rounds = 0

    for round_index in range(1, resolved_config.max_refinement_rounds + 1):
        frontier_settings = [
            _setting_from_dict(record["setting"])
            for record in evaluated.values()
            if record.get("is_pareto_frontier")
        ]
        neighbor_settings = generate_neighbor_settings(
            frontier_settings=frontier_settings,
            known_settings=set(evaluated),
            config=resolved_config,
        )
        if not neighbor_settings:
            break
        round_records = evaluate_settings(
            stage_name=f"refinement_round_{round_index}",
            settings=neighbor_settings,
            environment_alignments=environment_alignments,
            output_dir=plan.output_dir,
            shared_cache_dir=execution.shared_cache_dir,
            reps=resolved_config.initial_reps,
            iteration_seed=_iteration_seed(resolved_config.base_seed, round_index),
            config=resolved_config,
            execution=execution,
        )
        for record in round_records:
            evaluated[_setting_from_dict(record["setting"]).as_tuple()] = record
        _recompute_frontier_and_regret(
            records=list(evaluated.values()),
            output_dir=plan.output_dir,
            stage_name=f"refinement_round_{round_index}",
        )
        executed_refinement_rounds = round_index

        current_frontier_keys = {
            _setting_from_dict(record["setting"]).as_tuple()
            for record in evaluated.values()
            if record.get("is_pareto_frontier")
        }
        frontier_growth = len(current_frontier_keys - previous_frontier_keys) / max(
            len(previous_frontier_keys), 1
        )
        current_best_lex = _best_lexicographic_regret(list(evaluated.values()))
        current_best_composite = _best_composite_regret(list(evaluated.values()))
        lex_improvement = _lexicographic_relative_improvement(previous_best_lex, current_best_lex)
        composite_improvement = _relative_improvement(
            previous_best_composite, current_best_composite
        )
        round_summary = {
            "round_index": round_index,
            "iteration_seed": _iteration_seed(resolved_config.base_seed, round_index),
            "new_neighbors_evaluated": len(round_records),
            "frontier_growth": frontier_growth,
            "best_lexicographic_regret": current_best_lex,
            "best_composite_regret": current_best_composite,
            "lexicographic_relative_improvement": lex_improvement,
            "composite_relative_improvement": composite_improvement,
            "stopped": (
                frontier_growth < resolved_config.frontier_growth_stop_threshold
                and lex_improvement < resolved_config.lexicographic_improvement_stop_threshold
                and composite_improvement < resolved_config.composite_improvement_stop_threshold
            ),
        }
        _write_json_atomic(
            plan.output_dir / f"refinement_round_{round_index}_summary.json", round_summary
        )
        previous_frontier_keys = current_frontier_keys
        previous_best_lex = current_best_lex
        previous_best_composite = current_best_composite
        if round_summary["stopped"]:
            break

    shortlisted_records = shortlist_frontier_settings(
        records=list(evaluated.values()),
        shortlist_size=resolved_config.shortlist_size,
    )
    _write_json_atomic(
        plan.output_dir / "shortlist.json",
        {"count": len(shortlisted_records), "settings": shortlisted_records},
    )

    final_iteration_index = executed_refinement_rounds + 1
    final_records = evaluate_settings(
        stage_name="final_confirmation",
        settings=[_setting_from_dict(record["setting"]) for record in shortlisted_records],
        environment_alignments=environment_alignments,
        output_dir=plan.output_dir,
        shared_cache_dir=execution.shared_cache_dir,
        reps=resolved_config.final_reps,
        iteration_seed=_iteration_seed(resolved_config.base_seed, final_iteration_index),
        config=resolved_config,
        execution=execution,
    )
    _recompute_frontier_and_regret(
        records=final_records,
        output_dir=plan.output_dir,
        stage_name="final_confirmation",
    )
    final_shortlist = shortlist_frontier_settings(
        records=final_records,
        shortlist_size=min(resolved_config.shortlist_size, len(final_records)),
    )
    selected = final_shortlist[0] if final_shortlist else None
    environment_alignment_manifest = _read_required_json_object(
        plan.output_dir / "environment_alignment.json",
        description="environment alignment manifest",
    )
    stage_progress_payloads = [
        _read_required_json_object(
            plan.output_dir / stage_name / "stage_progress.json",
            description=f"{stage_name} stage progress",
        )
        for stage_name in (
            "initial",
            *[f"refinement_round_{index}" for index in range(1, executed_refinement_rounds + 1)],
            "final_confirmation",
        )
    ]
    parent_initial_count = 0
    if resolved_config.parent_run_dir:
        parent_initial_payload = _read_required_json_object(
            Path(resolved_config.parent_run_dir) / "initial_settings.json",
            description="parent initial settings",
        )
        parent_initial_count = int(parent_initial_payload.get("count", 0))
    summary = {
        "environment_alignments": [asdict(row) for row in environment_alignments],
        "initial_settings_count": len(initial_settings),
        "evaluated_settings_count": len(evaluated),
        "executed_refinement_rounds": executed_refinement_rounds,
        "final_iteration_seed": _iteration_seed(resolved_config.base_seed, final_iteration_index),
        "shortlist": final_shortlist,
        "selected_setting": selected,
        "shared_cache_dir": str(execution.shared_cache_dir),
        "requested_backend": execution.requested_backend.value,
        "resolved_backend": execution.resolved_backend.value,
        "expected_prefix_setting_count": min(parent_initial_count, len(initial_settings)),
        "local_stage_cache_hits": sum(
            int(payload.get("local_stage_cache_hits", 0)) for payload in stage_progress_payloads
        ),
        "shared_setting_cache_hits": sum(
            int(payload.get("shared_cache_hits", 0)) for payload in stage_progress_payloads
        ),
        "shared_environment_alignment_cache_hits": int(
            environment_alignment_manifest.get("shared_cache_hits", 0)
        ),
        "fresh_setting_evaluations": sum(
            int(payload.get("fresh_evaluations", 0)) for payload in stage_progress_payloads
        ),
        "fresh_environment_alignments": int(
            environment_alignment_manifest.get("fresh_evaluations", 0)
        ),
    }
    _write_json_atomic(plan.output_dir / "search_summary.json", summary)

    report_outputs = export_hyperparameter_search_reports(run_dir=plan.output_dir)
    diagnostic_outputs = export_hyperparameter_search_diagnostics(run_dir=plan.output_dir)

    return {
        "manifest": manifest_path,
        "environment_alignment": plan.output_dir / "environment_alignment.json",
        "initial_settings": plan.output_dir / "initial_settings.json",
        "shortlist": plan.output_dir / "shortlist.json",
        "search_summary": plan.output_dir / "search_summary.json",
        **report_outputs,
        **diagnostic_outputs,
    }


def export_hyperparameter_search_reports(*, run_dir: Path) -> dict[str, Path]:
    resolved_run_dir = run_dir.resolve()
    manifest = json.loads((resolved_run_dir / "manifest.json").read_text(encoding="utf-8"))
    summary = json.loads((resolved_run_dir / "search_summary.json").read_text(encoding="utf-8"))
    pre_confirmation_shortlist = json.loads(
        (resolved_run_dir / "shortlist.json").read_text(encoding="utf-8")
    )["settings"]
    final_confirmation = json.loads(
        (resolved_run_dir / "final_confirmation_frontier.json").read_text(encoding="utf-8")
    )
    round_summaries = []
    for round_index in range(1, int(summary["executed_refinement_rounds"]) + 1):
        round_path = resolved_run_dir / f"refinement_round_{round_index}_summary.json"
        if round_path.exists():
            round_summaries.append(json.loads(round_path.read_text(encoding="utf-8")))

    post_records = final_confirmation["records"]
    post_by_key = {record["setting_key"]: record for record in post_records}
    ranked_keys = [record["setting_key"] for record in summary["shortlist"]]
    dropped_keys = [
        record["setting_key"]
        for record in pre_confirmation_shortlist
        if not post_by_key[record["setting_key"]]["is_pareto_frontier"]
    ]
    ranked_keys.extend(
        sorted(
            dropped_keys, key=lambda key: float(post_by_key[key]["composite_regret"]["worst_case"])
        )
    )
    ranked_records = [
        _report_row(
            rank=index,
            record=post_by_key[setting_key],
            post_records=post_records,
            selected_setting_key=summary["selected_setting"]["setting_key"]
            if summary.get("selected_setting")
            else None,
        )
        for index, setting_key in enumerate(ranked_keys, start=1)
    ]

    reports_dir = resolved_run_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    csv_path = reports_dir / "final_confirmation_candidates.csv"
    markdown_table_path = reports_dir / "final_confirmation_candidates.md"
    report_path = reports_dir / "final_confirmation_report.md"

    _write_report_csv(csv_path=csv_path, rows=ranked_records)
    markdown_table_path.write_text(_build_report_table(rows=ranked_records), encoding="utf-8")
    report_path.write_text(
        _build_report_markdown(
            run_dir=resolved_run_dir,
            manifest=manifest,
            summary=summary,
            final_confirmation=final_confirmation,
            round_summaries=round_summaries,
            rows=ranked_records,
        ),
        encoding="utf-8",
    )
    return {
        "csv": csv_path,
        "markdown_table": markdown_table_path,
        "markdown_report": report_path,
    }


def export_hyperparameter_search_diagnostics(*, run_dir: Path) -> dict[str, Path]:
    resolved_run_dir = run_dir.resolve()
    manifest = json.loads((resolved_run_dir / "manifest.json").read_text(encoding="utf-8"))
    summary = json.loads((resolved_run_dir / "search_summary.json").read_text(encoding="utf-8"))
    shortlist = json.loads((resolved_run_dir / "shortlist.json").read_text(encoding="utf-8"))[
        "settings"
    ]
    final_confirmation = json.loads(
        (resolved_run_dir / "final_confirmation_frontier.json").read_text(encoding="utf-8")
    )
    selected_setting = summary.get("selected_setting")
    final_records = final_confirmation["records"]
    selected_record = None
    if selected_setting is not None:
        selected_record = next(
            (
                record
                for record in final_records
                if record["setting_key"] == selected_setting["setting_key"]
            ),
            None,
        )
    executed_rounds = int(summary.get("executed_refinement_rounds", 0))
    preconfirmation_stage = (
        f"refinement_round_{executed_rounds}" if executed_rounds > 0 else "initial"
    )
    preconfirmation_records = json.loads(
        (resolved_run_dir / f"{preconfirmation_stage}_frontier.json").read_text(encoding="utf-8")
    )["records"]
    diagnostics_dir = resolved_run_dir / "diagnostics"
    diagnostics_dir.mkdir(parents=True, exist_ok=True)

    manuscript_payload = {
        "selected_setting_key": selected_record["setting_key"] if selected_record else None,
        "selected_decoded_weights": selected_record.get("decoded_weights")
        if selected_record
        else None,
        "selected_active_terms": _active_terms_summary(selected_record) if selected_record else [],
        "selected_dropped_terms": _dropped_terms_summary(selected_record)
        if selected_record
        else [],
        "selected_worst_environments": (
            _worst_environment_summary(selected_record) if selected_record else {}
        ),
        "finalists": [
            {
                "setting_key": record["setting_key"],
                "decoded_weights": record.get("decoded_weights"),
                "active_terms": _active_terms_summary(record),
                "dropped_terms": _dropped_terms_summary(record),
                "lexicographic_regret": record.get("lexicographic_regret"),
                "composite_regret": record.get("composite_regret"),
                "difficult_environment_ci_widths": record["aggregated"].get(
                    "difficult_environment_ci_widths", {}
                ),
            }
            for record in shortlist_frontier_settings(
                records=final_records,
                shortlist_size=min(len(final_records), max(len(summary.get("shortlist", [])), 1)),
            )
        ],
    }

    manuscript_path = diagnostics_dir / "manuscript_diagnostics.json"
    manuscript_md_path = diagnostics_dir / "manuscript_diagnostics.md"
    _write_json_atomic(manuscript_path, manuscript_payload)
    manuscript_md_path.write_text(
        _build_manuscript_diagnostics_markdown(manuscript_payload),
        encoding="utf-8",
    )

    engineering_payload = {
        "sobol_sampling": {
            "accepted_settings": manifest["sobol"]["sample_count"],
            "raw_draws_consumed": manifest["sobol"].get("raw_draws_consumed"),
            "invalid_mask_rejections": manifest["sobol"].get("invalid_mask_rejections"),
            "canonical_duplicate_rejections": manifest["sobol"].get(
                "canonical_duplicate_rejections"
            ),
        },
        "round_diagnostics": _round_diagnostics(
            run_dir=resolved_run_dir,
            executed_refinement_rounds=executed_rounds,
        ),
        "stage_runtime_summary": _stage_runtime_summary(
            run_dir=resolved_run_dir,
            executed_refinement_rounds=executed_rounds,
        ),
        "active_frequency": {
            "all_evaluated": _active_frequency(preconfirmation_records),
            "feasible": _active_frequency(
                [record for record in preconfirmation_records if record.get("is_feasible")]
            ),
            "frontier": _active_frequency(
                [record for record in preconfirmation_records if record.get("is_pareto_frontier")]
            ),
            "shortlist": _active_frequency(shortlist),
            "final_confirmation": _active_frequency(final_records),
        },
        "bucket_histograms": {
            "frontier": _bucket_histograms(
                [record for record in preconfirmation_records if record.get("is_pareto_frontier")]
            ),
            "shortlist": _bucket_histograms(shortlist),
            "final_confirmation": _bucket_histograms(final_records),
        },
        "boundary_hit_rates": {
            "frontier": _boundary_hit_rates(
                [record for record in preconfirmation_records if record.get("is_pareto_frontier")],
                manifest=manifest,
            ),
            "shortlist": _boundary_hit_rates(shortlist, manifest=manifest),
            "final_confirmation": _boundary_hit_rates(final_records, manifest=manifest),
        },
        "mask_diversity": {
            "frontier": _mask_diversity(
                [record for record in preconfirmation_records if record.get("is_pareto_frontier")]
            ),
            "shortlist": _mask_diversity(shortlist),
            "final_confirmation": _mask_diversity(final_records),
        },
        "shortlist_sdse_summary": _shortlist_sdse_summary(shortlist),
    }
    engineering_path = diagnostics_dir / "engineering_diagnostics.json"
    engineering_md_path = diagnostics_dir / "engineering_diagnostics.md"
    _write_json_atomic(engineering_path, engineering_payload)
    engineering_md_path.write_text(
        _build_engineering_diagnostics_markdown(engineering_payload),
        encoding="utf-8",
    )
    return {
        "manuscript_diagnostics_json": manuscript_path,
        "manuscript_diagnostics_md": manuscript_md_path,
        "engineering_diagnostics_json": engineering_path,
        "engineering_diagnostics_md": engineering_md_path,
    }


def _active_terms_summary(record: dict[str, Any] | None) -> list[str]:
    if not record:
        return []
    setting = record.get("setting", {})
    return [
        term for term in HYPERPARAMETER_TERM_ORDER if int(setting.get(f"{term}_active", 0)) == 1
    ]


def _dropped_terms_summary(record: dict[str, Any] | None) -> list[str]:
    if not record:
        return []
    setting = record.get("setting", {})
    return [
        term for term in HYPERPARAMETER_TERM_ORDER if int(setting.get(f"{term}_active", 0)) == 0
    ]


def _worst_environment_summary(record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    summary: dict[str, dict[str, Any]] = {}
    for metric in PRIMARY_ENVIRONMENT_METRICS:
        worst_environment = max(
            record["environments"],
            key=lambda environment: float(environment[metric]["mean"]),
        )
        summary[metric] = {
            "environment_key": worst_environment["environment_key"],
            "scenario": worst_environment["scenario"],
            "mean": float(worst_environment[metric]["mean"]),
            "sd": float(worst_environment[metric].get("sd", 0.0)),
            "se": float(worst_environment[metric].get("se", 0.0)),
            "ci_width": worst_environment[metric].get("ci_width"),
        }
    return summary


def _round_diagnostics(*, run_dir: Path, executed_refinement_rounds: int) -> list[dict[str, Any]]:
    stage_names = [
        "initial",
        *[f"refinement_round_{index}" for index in range(1, executed_refinement_rounds + 1)],
    ]
    diagnostics: list[dict[str, Any]] = []
    previous_frontier: set[str] = set()
    for stage_name in stage_names:
        frontier_path = run_dir / f"{stage_name}_frontier.json"
        if not frontier_path.exists():
            continue
        payload = json.loads(frontier_path.read_text(encoding="utf-8"))
        current_frontier = set(payload["frontier_setting_keys"])
        diagnostics.append(
            {
                "stage_name": stage_name,
                "frontier_count": len(current_frontier),
                "retained_from_previous": len(current_frontier & previous_frontier),
                "new_frontier_members": len(current_frontier - previous_frontier),
                "frontier_churn": (
                    len(current_frontier - previous_frontier) / max(len(previous_frontier), 1)
                    if previous_frontier
                    else 1.0
                ),
                "round_summary": (
                    json.loads((run_dir / f"{stage_name}_summary.json").read_text(encoding="utf-8"))
                    if stage_name.startswith("refinement_round_")
                    and (run_dir / f"{stage_name}_summary.json").exists()
                    else None
                ),
            }
        )
        previous_frontier = current_frontier
    return diagnostics


def _stage_runtime_summary(*, run_dir: Path, executed_refinement_rounds: int) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    alignment_path = run_dir / "environment_alignment.json"
    if alignment_path.exists():
        payload = json.loads(alignment_path.read_text(encoding="utf-8"))
        summary["environment_alignment"] = {
            "runtime_seconds": payload.get("runtime_seconds"),
            "shared_cache_hits": payload.get("shared_cache_hits"),
            "fresh_evaluations": payload.get("fresh_evaluations"),
        }
    stage_names = [
        "initial",
        *[f"refinement_round_{index}" for index in range(1, executed_refinement_rounds + 1)],
        "final_confirmation",
    ]
    for stage_name in stage_names:
        progress_path = run_dir / stage_name / "stage_progress.json"
        if not progress_path.exists():
            continue
        payload = json.loads(progress_path.read_text(encoding="utf-8"))
        summary[stage_name] = {
            "runtime_seconds": payload.get("runtime_seconds"),
            "local_stage_cache_hits": payload.get("local_stage_cache_hits"),
            "shared_cache_hits": payload.get("shared_cache_hits"),
            "fresh_evaluations": payload.get("fresh_evaluations"),
        }
    return summary


def _active_frequency(records: list[dict[str, Any]]) -> dict[str, float]:
    if not records:
        return {term: 0.0 for term in HYPERPARAMETER_TERM_ORDER}
    return {
        term: sum(int(record["setting"][f"{term}_active"]) for record in records) / len(records)
        for term in HYPERPARAMETER_TERM_ORDER
    }


def _bucket_histograms(records: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    histograms: dict[str, dict[str, int]] = {term: {} for term in HYPERPARAMETER_TERM_ORDER}
    for record in records:
        for term in HYPERPARAMETER_TERM_ORDER:
            bucket = str(record["setting"][f"{term}_bucket"])
            histograms[term][bucket] = histograms[term].get(bucket, 0) + 1
    return histograms


def _boundary_hit_rates(
    records: list[dict[str, Any]], *, manifest: dict[str, Any]
) -> dict[str, float]:
    bucket_min = int(manifest["search_space"]["bucket_bounds"]["min"])
    bucket_max = int(manifest["search_space"]["bucket_bounds"]["max"])
    if not records:
        return {f"{term}_min": 0.0 for term in HYPERPARAMETER_TERM_ORDER} | {
            f"{term}_max": 0.0 for term in HYPERPARAMETER_TERM_ORDER
        }
    rates: dict[str, float] = {}
    for term in HYPERPARAMETER_TERM_ORDER:
        rates[f"{term}_min"] = sum(
            int(record["setting"][f"{term}_bucket"] == bucket_min) for record in records
        ) / len(records)
        rates[f"{term}_max"] = sum(
            int(record["setting"][f"{term}_bucket"] == bucket_max) for record in records
        ) / len(records)
    return rates


def _mask_diversity(records: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records:
        mask = "".join(
            term
            for term in HYPERPARAMETER_TERM_ORDER
            if int(record["setting"][f"{term}_active"]) == 1
        )
        counts[mask or "none"] = counts.get(mask or "none", 0) + 1
    return dict(sorted(counts.items()))


def _shortlist_sdse_summary(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for record in records:
        environments = record.get("environments", [])
        difficult = [
            environment
            for environment in environments
            if _is_key_difficult_environment(environment)
        ]
        summaries.append(
            {
                "setting_key": record["setting_key"],
                "max_difficult_sd": {
                    metric: max(
                        (float(environment[metric].get("sd", 0.0)) for environment in difficult),
                        default=0.0,
                    )
                    for metric in PRIMARY_ENVIRONMENT_METRICS
                },
                "max_difficult_se": {
                    metric: max(
                        (float(environment[metric].get("se", 0.0)) for environment in difficult),
                        default=0.0,
                    )
                    for metric in PRIMARY_ENVIRONMENT_METRICS
                },
            }
        )
    return summaries


def _build_manuscript_diagnostics_markdown(payload: dict[str, Any]) -> str:
    finalist_lines = [
        (
            f"- `{record['setting_key']}` active={','.join(record['active_terms']) or 'none'}; "
            f"dropped={','.join(record['dropped_terms']) or 'none'}"
        )
        for record in payload["finalists"]
    ]
    worst_lines = [
        f"- `{metric}`: `{details['environment_key']}` mean={details['mean']:.4f}"
        for metric, details in payload.get("selected_worst_environments", {}).items()
    ]
    return "\n".join(
        [
            "# Manuscript Diagnostics",
            "",
            f"Selected setting: `{payload.get('selected_setting_key')}`",
            "",
            "## Active vs Dropped Terms",
            f"- active: {', '.join(payload.get('selected_active_terms', [])) or 'none'}",
            f"- dropped: {', '.join(payload.get('selected_dropped_terms', [])) or 'none'}",
            "",
            "## Finalists",
            *finalist_lines,
            "",
            "## Worst Environments For Selected Setting",
            *worst_lines,
            "",
        ]
    )


def _build_engineering_diagnostics_markdown(payload: dict[str, Any]) -> str:
    round_lines = [
        (
            f"- `{row['stage_name']}` frontier={row['frontier_count']} "
            f"new={row['new_frontier_members']} retained={row['retained_from_previous']}"
        )
        for row in payload["round_diagnostics"]
    ]
    return "\n".join(
        [
            "# Engineering Diagnostics",
            "",
            "## Sobol Sampling",
            f"- accepted={payload['sobol_sampling']['accepted_settings']}",
            f"- raw_draws_consumed={payload['sobol_sampling']['raw_draws_consumed']}",
            f"- invalid_mask_rejections={payload['sobol_sampling']['invalid_mask_rejections']}",
            (
                "- canonical_duplicate_rejections="
                f"{payload['sobol_sampling']['canonical_duplicate_rejections']}"
            ),
            "",
            "## Frontier Dynamics",
            *round_lines,
            "",
            "## Stage Runtime Summary",
            *[
                f"- `{stage}`: {details}"
                for stage, details in payload["stage_runtime_summary"].items()
            ],
            "",
        ]
    )


def _read_json_object(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _read_required_json_object(path: Path, *, description: str) -> dict[str, Any]:
    payload = _read_json_object(path)
    if payload is None:
        raise ValueError(f"Existing {description} is unreadable or malformed: {path}")
    return payload


def _resolve_max_workers(max_workers: int | None) -> int:
    if max_workers is None or max_workers <= 0:
        return _detect_default_worker_count()
    return max_workers


def _shutdown_process_pool_immediately(
    executor: ProcessPoolExecutor, *, terminate_timeout_seconds: float = 1.0
) -> None:
    # ProcessPoolExecutor has no public "stop running workers now" API on Python 3.11,
    # so fall back to terminating the child processes directly after canceling queued work.
    processes = tuple(getattr(executor, "_processes", {}).values())
    executor.shutdown(wait=False, cancel_futures=True)
    live_processes = [
        process
        for process in processes
        if getattr(process, "pid", None) is not None and getattr(process, "exitcode", None) is None
    ]
    for process in live_processes:
        with suppress(Exception):
            process.terminate()
    deadline = time.monotonic() + terminate_timeout_seconds
    for process in live_processes:
        with suppress(Exception):
            process.join(timeout=max(deadline - time.monotonic(), 0.0))
    for process in live_processes:
        if getattr(process, "exitcode", None) is not None:
            continue
        with suppress(Exception):
            process.kill()
        with suppress(Exception):
            process.join(timeout=0.1)


def _wait_for_process_pool_results(
    *,
    executor: ProcessPoolExecutor,
    futures: dict[Any, str],
    desc: str,
    unit: str,
) -> list[Any]:
    try:
        return [
            future.result()
            for future in tqdm(
                as_completed(futures),
                total=len(futures),
                desc=desc,
                unit=unit,
            )
        ]
    except KeyboardInterrupt:
        _shutdown_process_pool_immediately(executor)
        raise


def _map_environment_families(
    *,
    families: list[EnvironmentFamily],
    execution: ExecutionConfig,
    worker_fn,
) -> list[EnvironmentAlignment]:
    if execution.resolved_backend is ExecutionBackend.SERIAL:
        return [
            worker_fn(family)
            for family in tqdm(
                families, total=len(families), desc="environment alignment", unit="family"
            )
        ]
    executor = ProcessPoolExecutor(max_workers=execution.resolved_max_workers)
    interrupted = False
    try:
        futures = {executor.submit(worker_fn, family): family.key() for family in families}
        return _wait_for_process_pool_results(
            executor=executor,
            futures=futures,
            desc="environment alignment",
            unit="family",
        )
    except KeyboardInterrupt:
        interrupted = True
        raise
    finally:
        executor.shutdown(wait=not interrupted, cancel_futures=interrupted)


def _map_settings(
    *,
    pending: list[tuple[int, HyperparameterSetting, str]],
    execution: ExecutionConfig,
    worker_fn,
    desc: str,
) -> list[dict[str, Any]]:
    if execution.resolved_backend is ExecutionBackend.SERIAL:
        return [
            worker_fn(item) for item in tqdm(pending, total=len(pending), desc=desc, unit="setting")
        ]
    executor = ProcessPoolExecutor(max_workers=execution.resolved_max_workers)
    interrupted = False
    try:
        futures = {executor.submit(worker_fn, item): item[1].key() for item in pending}
        return _wait_for_process_pool_results(
            executor=executor,
            futures=futures,
            desc=desc,
            unit="setting",
        )
    except KeyboardInterrupt:
        interrupted = True
        raise
    finally:
        executor.shutdown(wait=not interrupted, cancel_futures=interrupted)


def _load_local_setting_summary(
    *,
    summary_path: Path,
    expected_stage_fingerprint: str,
    expected_setting_key: str,
    expected_runtime_fingerprint: str,
    logratio_tau: float = DEFAULT_LOGRATIO_TAU,
    expected_environment_keys: set[str] | None = None,
    source: str,
) -> dict[str, Any] | None:
    payload = _read_json_object(summary_path)
    if payload is None:
        return None
    if payload.get("stage_fingerprint") != expected_stage_fingerprint:
        return None
    if payload.get("setting_key") != expected_setting_key:
        return None
    if payload.get("runtime_fingerprint") != expected_runtime_fingerprint:
        return None
    try:
        _validate_cached_setting_record(
            record=payload,
            source=source,
            logratio_tau=logratio_tau,
            expected_environment_keys=expected_environment_keys,
        )
    except ValueError:
        return None
    return payload


def align_environment_families(
    *,
    output_dir: Path,
    shared_cache_dir: Path,
    config: HyperparameterSearchConfig,
    execution: ExecutionConfig | None = None,
) -> list[EnvironmentAlignment]:
    execution_policy = _stage_execution_policy(stage_name="environment_alignment")
    alignment_path = output_dir / "environment_alignment.json"
    alignment_fingerprint = _environment_alignment_fingerprint(config)
    current_runtime_fingerprint = runtime_fingerprint()
    families = build_environment_families(config=config)
    expected_family_keys = {family.key() for family in families}
    if alignment_path.exists():
        payload = _read_json_object(alignment_path)
        if payload is not None and payload.get("fingerprint") not in {None, alignment_fingerprint}:
            raise ValueError(
                "Existing environment alignment manifest does not match the "
                "current configuration. Use a fresh output directory."
            )
        if (
            payload is not None
            and payload.get("fingerprint") == alignment_fingerprint
            and payload.get("runtime_fingerprint") == current_runtime_fingerprint
        ):
            try:
                return _validate_environment_alignment_manifest(
                    payload=payload,
                    source="local environment alignment manifest",
                    expected_family_keys=expected_family_keys,
                )
            except ValueError:
                pass

    completed: dict[str, EnvironmentAlignment] = {}
    semantic_fingerprint = _environment_alignment_semantic_fingerprint(config)
    pending: list[EnvironmentFamily] = []
    local_stage_start = time.perf_counter()
    shared_cache_hits = 0
    resolved_execution = execution or ExecutionConfig(
        requested_backend=ExecutionBackend(config.execution_backend),
        resolved_backend=_resolve_backend(
            requested_backend=ExecutionBackend(config.execution_backend),
            resolved_max_workers=_resolve_max_workers(config.max_workers),
        ),
        requested_max_workers=config.max_workers,
        resolved_max_workers=_resolve_max_workers(config.max_workers),
        shared_cache_dir=shared_cache_dir,
        output_dir=output_dir,
    )
    for family in families:
        cache_key = _environment_alignment_cache_key(family=family, config=config)
        cached = _load_shared_environment_alignment(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=semantic_fingerprint,
            expected_family_key=family.key(),
        )
        if cached is not None:
            completed[family.key()] = cached
            shared_cache_hits += 1
        else:
            pending.append(family)

    if pending:
        alignments = _map_environment_families(
            families=pending,
            execution=resolved_execution,
            worker_fn=partial(
                _align_environment_family_worker_from_family,
                shared_cache_dir=shared_cache_dir,
                config=config,
                execution_policy=execution_policy,
            ),
        )
        for alignment in alignments:
            completed[alignment.key()] = alignment

    alignments = [completed[family.key()] for family in families]
    _write_json_atomic(
        alignment_path,
        {
            "fingerprint": alignment_fingerprint,
            "runtime_fingerprint": current_runtime_fingerprint,
            "execution_policy": asdict(execution_policy),
            "environment_alignment_semantic_fingerprint": semantic_fingerprint,
            "shared_cache_hits": shared_cache_hits,
            "fresh_evaluations": len(pending),
            "runtime_seconds": time.perf_counter() - local_stage_start,
            "alignments": [asdict(row) for row in alignments],
        },
    )
    return alignments


def build_environment_families(*, config: HyperparameterSearchConfig) -> list[EnvironmentFamily]:
    grid_spec = _environment_grid_spec(config)
    families: list[EnvironmentFamily] = []
    for raters in grid_spec.raters:
        for weeks in grid_spec.study_weeks:
            for specialty_concentration in grid_spec.specialty_concentration_levels:
                for contribution_skew in grid_spec.contribution_skews:
                    families.append(
                        EnvironmentFamily(
                            raters=raters,
                            weeks=weeks,
                            specialty_concentration=specialty_concentration,
                            contribution_skew=contribution_skew,
                        )
                    )
    return families


def sobol_integer_settings(
    *,
    sample_count: int,
    seed: int,
    config: HyperparameterSearchConfig | None = None,
) -> list[HyperparameterSetting]:
    return [
        sampled.setting
        for sampled in sobol_sampled_settings(sample_count=sample_count, seed=seed, config=config)
    ]


def sobol_sampled_settings(
    *,
    sample_count: int,
    seed: int,
    config: HyperparameterSearchConfig | None = None,
) -> list[SampledSetting]:
    return _sobol_sampling_result(
        sample_count=sample_count,
        seed=seed,
        config=config,
    ).sampled_settings


def _sobol_sampling_result(
    *,
    sample_count: int,
    seed: int,
    config: HyperparameterSearchConfig | None = None,
) -> SobolSamplingResult:
    resolved_config = config or HyperparameterSearchConfig()
    sampler = qmc.Sobol(d=len(HYPERPARAMETER_TERM_ORDER) * 2, scramble=True, seed=seed)
    sampled_settings: list[SampledSetting] = []
    seen: set[tuple[int, ...]] = set()
    sobol_index = 0
    invalid_mask_rejections = 0
    canonical_duplicate_rejections = 0
    while len(sampled_settings) < sample_count:
        point = sampler.random(1)[0]
        setting = _latent_setting_from_point(point=point, config=resolved_config)
        sobol_index += 1
        if not setting.is_valid():
            invalid_mask_rejections += 1
            continue
        values = setting.as_tuple()
        if values in seen:
            canonical_duplicate_rejections += 1
            continue
        seen.add(values)
        sampled_settings.append(
            SampledSetting(
                sobol_index=sobol_index - 1,
                seed=seed,
                setting=setting,
            )
        )
    return SobolSamplingResult(
        sampled_settings=sampled_settings,
        raw_draws_consumed=sobol_index,
        invalid_mask_rejections=invalid_mask_rejections,
        canonical_duplicate_rejections=canonical_duplicate_rejections,
    )


def _latent_setting_from_point(
    *, point: Any, config: HyperparameterSearchConfig
) -> HyperparameterSetting:
    payload: dict[str, int] = {}
    for index, term in enumerate(HYPERPARAMETER_TERM_ORDER):
        gate_value = float(point[index * 2])
        bucket_value = float(point[index * 2 + 1])
        active = 1 if gate_value >= config.gate_threshold else 0
        payload[f"{term}_active"] = active
        payload[f"{term}_bucket"] = (
            _latent_bucket_from_quantile(
                value=bucket_value,
                bucket_min=config.logratio_bucket_min,
                bucket_max=config.logratio_bucket_max,
            )
            if active
            else 0
        )
    return HyperparameterSetting(**payload).canonicalized()


def _latent_bucket_from_quantile(*, value: float, bucket_min: int, bucket_max: int) -> int:
    bucket_count = (bucket_max - bucket_min) + 1
    raw_index = min(bucket_count - 1, int(value * bucket_count))
    return raw_index + bucket_min


def evaluate_settings(
    *,
    stage_name: str,
    settings: list[HyperparameterSetting],
    environment_alignments: list[EnvironmentAlignment],
    output_dir: Path,
    shared_cache_dir: Path,
    reps: int,
    iteration_seed: int,
    config: HyperparameterSearchConfig,
    execution: ExecutionConfig | None = None,
) -> list[dict[str, Any]]:
    execution_policy = _stage_execution_policy(stage_name=stage_name)
    stage_dir = output_dir / stage_name
    stage_dir.mkdir(parents=True, exist_ok=True)
    current_runtime_fingerprint = runtime_fingerprint()
    semantic_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=config.logratio_tau
    )
    stage_fingerprint = _stage_fingerprint(
        stage_name=stage_name,
        reps=reps,
        iteration_seed=iteration_seed,
        scenarios=config.scenarios,
        environment_alignments=environment_alignments,
        execution_policy=execution_policy,
        semantic_fingerprint=semantic_fingerprint,
    )
    stage_manifest_path = stage_dir / "stage_manifest.json"
    stage_start = time.perf_counter()
    if stage_manifest_path.exists():
        existing_manifest = _read_required_json_object(
            stage_manifest_path,
            description=f"stage manifest for {stage_name}",
        )
        if existing_manifest.get("fingerprint") != stage_fingerprint:
            raise ValueError(
                f"Existing stage cache for {stage_name} does not match the "
                "current configuration. Use a fresh output directory."
            )
    if (
        not stage_manifest_path.exists()
        or existing_manifest.get("runtime_fingerprint") != current_runtime_fingerprint
    ):
        _write_json_atomic(
            stage_manifest_path,
            {
                "fingerprint": stage_fingerprint,
                "runtime_fingerprint": current_runtime_fingerprint,
                "stage_name": stage_name,
                "reps": reps,
                "iteration_seed": iteration_seed,
                "scenarios": list(config.scenarios),
                "execution_policy": asdict(execution_policy),
                "environment_alignment_fingerprint": _environment_alignments_fingerprint(
                    environment_alignments
                ),
                "setting_evaluation_semantic_fingerprint": semantic_fingerprint,
            },
        )

    completed: dict[tuple[int, ...], dict[str, Any]] = {}
    pending: list[tuple[int, HyperparameterSetting, str]] = []
    local_stage_cache_hits = 0
    shared_cache_hits = 0
    resolved_execution = execution or ExecutionConfig(
        requested_backend=ExecutionBackend(config.execution_backend),
        resolved_backend=_resolve_backend(
            requested_backend=ExecutionBackend(config.execution_backend),
            resolved_max_workers=_resolve_max_workers(config.max_workers),
        ),
        requested_max_workers=config.max_workers,
        resolved_max_workers=_resolve_max_workers(config.max_workers),
        shared_cache_dir=shared_cache_dir,
        output_dir=output_dir,
    )
    expected_environment_keys = _expected_environment_keys(
        environment_alignments=environment_alignments,
        scenarios=config.scenarios,
    )
    for setting_index, setting in enumerate(settings, start=1):
        summary_path = stage_dir / setting.key() / "setting_summary.json"
        payload = _load_local_setting_summary(
            summary_path=summary_path,
            expected_stage_fingerprint=stage_fingerprint,
            expected_setting_key=setting.key(),
            expected_runtime_fingerprint=current_runtime_fingerprint,
            logratio_tau=config.logratio_tau,
            expected_environment_keys=expected_environment_keys,
            source="local stage summary",
        )
        if payload is not None:
            completed[setting.as_tuple()] = payload
            local_stage_cache_hits += 1
            continue
        cache_key = _setting_evaluation_cache_key(
            setting=setting,
            environment_alignments=environment_alignments,
            scenarios=config.scenarios,
            reps=reps,
            iteration_seed=iteration_seed,
            execution_policy=execution_policy,
            logratio_tau=config.logratio_tau,
        )
        cached = _load_shared_setting_evaluation(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=semantic_fingerprint,
            expected_setting_key=setting.key(),
            logratio_tau=config.logratio_tau,
            expected_environment_keys=expected_environment_keys,
        )
        if cached is not None:
            cached_record = dict(cached)
            cached_record["stage_fingerprint"] = stage_fingerprint
            cached_record["runtime_fingerprint"] = current_runtime_fingerprint
            _write_json_atomic(summary_path, cached_record)
            completed[setting.as_tuple()] = cached_record
            shared_cache_hits += 1
            continue
        pending.append((setting_index, setting, cache_key))

    if pending:
        records = _map_settings(
            pending=pending,
            execution=resolved_execution,
            worker_fn=partial(
                _evaluate_setting_worker_from_pending,
                stage_dir=stage_dir,
                environment_alignments=environment_alignments,
                shared_cache_dir=shared_cache_dir,
                reps=reps,
                iteration_seed=iteration_seed,
                scenarios=config.scenarios,
                stage_fingerprint=stage_fingerprint,
                semantic_fingerprint=semantic_fingerprint,
                config=config,
                execution_policy=execution_policy,
                expected_environment_keys=expected_environment_keys,
            ),
            desc=stage_name.replace("_", " "),
        )
        for record in records:
            completed[_setting_from_dict(record["setting"]).as_tuple()] = record

    ordered_records = [
        completed[setting.as_tuple()] for setting in settings if setting.as_tuple() in completed
    ]
    _write_json_atomic(
        stage_dir / "stage_progress.json",
        {
            "fingerprint": stage_fingerprint,
            "completed_setting_keys": [record["setting_key"] for record in ordered_records],
            "completed_count": len(ordered_records),
            "local_stage_cache_hits": local_stage_cache_hits,
            "shared_cache_hits": shared_cache_hits,
            "fresh_evaluations": len(pending),
            "execution_policy": asdict(execution_policy),
            "runtime_seconds": time.perf_counter() - stage_start,
        },
    )
    return ordered_records


def build_setting_record(
    *,
    setting: HyperparameterSetting,
    environments: list[dict[str, Any]],
    tau: float = DEFAULT_LOGRATIO_TAU,
    bootstrap_cis_computed: bool = True,
) -> dict[str, Any]:
    canonical_setting = setting.canonicalized()
    derived_fields = _derived_setting_record_fields(
        setting=canonical_setting,
        environments=environments,
        tau=tau,
        bootstrap_cis_computed=bootstrap_cis_computed,
    )
    record = {
        "setting": asdict(canonical_setting),
        "environments": environments,
        "is_pareto_frontier": False,
        "lexicographic_regret": None,
        "composite_regret": None,
        **derived_fields,
    }
    record["record_checksum"] = _setting_record_checksum(record)
    return record


def _setting_record_checksum(record: dict[str, Any]) -> str:
    return _fingerprint(
        {
            "setting": record.get("setting"),
            "setting_key": record.get("setting_key"),
            "decoded_weights": record.get("decoded_weights"),
            "aggregated": record.get("aggregated"),
            "hard_failures": record.get("hard_failures"),
            "is_feasible": record.get("is_feasible"),
            "bootstrap_cis_computed": record.get("bootstrap_cis_computed"),
            "environments": record.get("environments"),
        }
    )


def _derived_setting_record_fields(
    *,
    setting: HyperparameterSetting,
    environments: list[dict[str, Any]],
    tau: float,
    bootstrap_cis_computed: bool,
) -> dict[str, Any]:
    metrics_by_name: dict[str, list[float]] = {name: [] for name in AGGREGATED_METRIC_NAMES}
    blocker_maxima = {name: 0.0 for name in BLOCKER_METRICS}
    difficult_ci_widths = {metric: [] for metric in PRIMARY_ENVIRONMENT_METRICS}
    difficult_sd = {metric: [] for metric in PRIMARY_ENVIRONMENT_METRICS}
    difficult_se = {metric: [] for metric in PRIMARY_ENVIRONMENT_METRICS}
    for environment in environments:
        for metric in AGGREGATED_METRIC_NAMES:
            metrics_by_name[metric].append(float(environment[metric]["mean"]))
        for metric in BLOCKER_METRICS:
            blocker_maxima[metric] = max(
                blocker_maxima[metric], float(environment[metric]["observed_max"])
            )
        if _is_key_difficult_environment(environment):
            for metric in PRIMARY_ENVIRONMENT_METRICS:
                if environment[metric].get("ci_width") is not None:
                    difficult_ci_widths[metric].append(float(environment[metric]["ci_width"]))
                difficult_sd[metric].append(float(environment[metric].get("sd", 0.0)))
                difficult_se[metric].append(float(environment[metric].get("se", 0.0)))

    aggregated = {
        "worst_subset_specialty_l1_deviation": max(
            metrics_by_name["subset_specialty_l1_deviation"], default=0.0
        ),
        "worst_subset_specialty_max_abs_deviation": max(
            metrics_by_name["subset_specialty_max_abs_deviation"], default=0.0
        ),
        "worst_subset_anes_a_rater_l1_deviation": max(
            metrics_by_name["subset_anes_a_rater_l1_deviation"], default=0.0
        ),
        "worst_planner_load_deviation_max": max(
            metrics_by_name["planner_load_deviation_max"], default=0.0
        ),
        "avg_planner_directed_dyad_repeat_count": mean(
            metrics_by_name["planner_directed_dyad_repeat_count"]
        )
        if metrics_by_name["planner_directed_dyad_repeat_count"]
        else 0.0,
        "worst_planner_reciprocal_dyad_penalty_max": max(
            metrics_by_name["planner_reciprocal_dyad_penalty_max"], default=0.0
        ),
        "avg_abs_target_subset_fraction_gap": mean(
            abs(value) for value in metrics_by_name["target_subset_fraction_gap"]
        )
        if metrics_by_name["target_subset_fraction_gap"]
        else 0.0,
        "worst_planner_specialty_deviation_max": max(
            metrics_by_name["planner_specialty_deviation_max"], default=0.0
        ),
        "avg_planner_load_deviation_total": mean(metrics_by_name["planner_load_deviation_total"])
        if metrics_by_name["planner_load_deviation_total"]
        else 0.0,
        "variability": {
            metric: {"sd": _population_sd(values), "iqr": _iqr(values)}
            for metric, values in metrics_by_name.items()
            if metric in PRIMARY_ENVIRONMENT_METRICS + SECONDARY_ENVIRONMENT_METRICS
        },
        "difficult_environment_ci_widths": {
            metric: (max(widths) if widths else None)
            for metric, widths in difficult_ci_widths.items()
        },
        "difficult_environment_sd": {
            metric: max(widths, default=0.0) for metric, widths in difficult_sd.items()
        },
        "difficult_environment_se": {
            metric: max(widths, default=0.0) for metric, widths in difficult_se.items()
        },
    }
    hard_failures = {
        metric: blocker_maxima[metric] for metric in BLOCKER_METRICS if blocker_maxima[metric] > 0
    }
    return {
        "decoded_weights": setting.report_payload(tau=tau),
        "setting_key": setting.key(),
        "aggregated": aggregated,
        "hard_failures": hard_failures,
        "is_feasible": not hard_failures,
        "bootstrap_cis_computed": bootstrap_cis_computed,
    }


def _validate_setting_record_environment(
    *, environment: Any, source: str, setting_key: str | None = None, index: int | None = None
) -> None:
    if not isinstance(environment, dict):
        raise ValueError(
            f"Invalid setting record from {source}: environment #{index or 0} is not a mapping."
        )
    environment_key = environment.get("environment_key")
    if not environment_key:
        raise ValueError(
            f"Invalid setting record from {source}: missing environment_key"
            f"{f' for setting {setting_key}' if setting_key else ''}."
        )
    for field_name in (
        "raters",
        "weeks",
        "specialty_concentration",
        "contribution_skew",
        "scenario_kind",
        "scenario",
    ):
        if field_name not in environment:
            raise ValueError(
                f"Invalid setting record from {source}: environment {environment_key} "
                f"for setting {setting_key or '<unknown>'} is missing {field_name}."
            )
    for metric in AGGREGATED_METRIC_NAMES:
        metric_payload = environment.get(metric)
        if not isinstance(metric_payload, dict):
            raise ValueError(
                f"Invalid setting record from {source}: environment {environment_key} "
                f"for setting {setting_key or '<unknown>'} is missing metric payload {metric}."
            )
        if "mean" not in metric_payload:
            raise ValueError(
                f"Invalid setting record from {source}: environment {environment_key} "
                f"for setting {setting_key or '<unknown>'} is missing {metric}.mean."
            )
        try:
            float(metric_payload["mean"])
        except (TypeError, ValueError) as err:
            raise ValueError(
                f"Invalid setting record from {source}: environment {environment_key} "
                f"for setting {setting_key or '<unknown>'} has non-numeric {metric}.mean."
            ) from err
        if metric in PRIMARY_ENVIRONMENT_METRICS:
            for field_name in ("sd", "se"):
                if field_name not in metric_payload:
                    raise ValueError(
                        f"Invalid setting record from {source}: environment {environment_key} "
                        "for setting "
                        f"{setting_key or '<unknown>'} is missing "
                        f"{metric}.{field_name}."
                    )
                try:
                    float(metric_payload[field_name])
                except (TypeError, ValueError) as err:
                    raise ValueError(
                        f"Invalid setting record from {source}: environment {environment_key} "
                        "for setting "
                        f"{setting_key or '<unknown>'} has non-numeric "
                        f"{metric}.{field_name}."
                    ) from err
        if metric in BLOCKER_METRICS:
            if "observed_max" not in metric_payload:
                raise ValueError(
                    f"Invalid setting record from {source}: environment {environment_key} "
                    "for setting "
                    f"{setting_key or '<unknown>'} is missing "
                    f"{metric}.observed_max."
                )
            try:
                float(metric_payload["observed_max"])
            except (TypeError, ValueError) as err:
                raise ValueError(
                    f"Invalid setting record from {source}: environment {environment_key} "
                    "for setting "
                    f"{setting_key or '<unknown>'} has non-numeric "
                    f"{metric}.observed_max."
                ) from err


def _validate_setting_record_core(*, record: Any, source: str) -> None:
    if not isinstance(record, dict):
        raise ValueError(f"Invalid setting record from {source}: record is not a mapping.")
    setting_key = record.get("setting_key")
    if not isinstance(setting_key, str) or not setting_key:
        raise ValueError(f"Invalid setting record from {source}: setting_key is missing.")
    setting_payload = record.get("setting")
    if not isinstance(setting_payload, dict):
        raise ValueError(f"Invalid setting record from {source}: setting payload is missing.")
    try:
        _setting_from_dict(setting_payload)
    except (TypeError, ValueError, KeyError) as err:
        raise ValueError(
            f"Invalid setting record from {source}: setting payload is malformed."
        ) from err
    environments = record.get("environments")
    if not isinstance(environments, list) or not environments:
        raise ValueError(f"Invalid setting record from {source}: environments is missing or empty.")
    for index, environment in enumerate(environments, start=1):
        _validate_setting_record_environment(
            environment=environment,
            source=source,
            setting_key=setting_key,
            index=index,
        )
    aggregated = record.get("aggregated")
    if not isinstance(aggregated, dict):
        raise ValueError(f"Invalid setting record from {source}: aggregated payload is missing.")
    for metric in CORE_AGGREGATED_RECORD_METRICS:
        if metric not in aggregated:
            raise ValueError(
                f"Invalid setting record from {source}: aggregated metric {metric} is missing."
            )
        try:
            float(aggregated[metric])
        except (TypeError, ValueError) as err:
            raise ValueError(
                f"Invalid setting record from {source}: aggregated metric {metric} is non-numeric."
            ) from err
    if not isinstance(record.get("is_feasible"), bool):
        raise ValueError(f"Invalid setting record from {source}: is_feasible must be a bool.")


def _expected_environment_keys(
    *, environment_alignments: list[EnvironmentAlignment], scenarios: tuple[str, ...]
) -> set[str]:
    return {
        EnvironmentCell(family=alignment.family, scenario_key=scenario_kind).key()
        for alignment in environment_alignments
        for scenario_kind in scenarios
    }


def _numeric_equal(left: Any, right: Any, *, tol: float = 1e-9) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return left == right
    try:
        return math.isclose(float(left), float(right), rel_tol=tol, abs_tol=tol)
    except (TypeError, ValueError):
        return left == right


def _payloads_equal(left: Any, right: Any) -> bool:
    if isinstance(left, dict) and isinstance(right, dict):
        return set(left) == set(right) and all(
            _payloads_equal(left[key], right[key]) for key in left
        )
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            _payloads_equal(left_item, right_item)
            for left_item, right_item in zip(left, right, strict=False)
        )
    return _numeric_equal(left, right)


def _validate_cached_setting_record(
    *,
    record: Any,
    source: str,
    logratio_tau: float,
    expected_environment_keys: set[str] | None,
) -> None:
    _validate_setting_record_core(record=record, source=source)
    canonical_setting = _setting_from_dict(record["setting"]).canonicalized()
    if record["setting_key"] != canonical_setting.key():
        raise ValueError(
            f"Invalid setting record from {source}: setting_key does not match setting payload."
        )
    environment_keys = [
        str(environment["environment_key"]) for environment in record["environments"]
    ]
    if len(set(environment_keys)) != len(environment_keys):
        raise ValueError(f"Invalid setting record from {source}: duplicate environment_key values.")
    if expected_environment_keys is not None and set(environment_keys) != expected_environment_keys:
        raise ValueError(
            f"Invalid setting record from {source}: environment key set does not match stage."
        )
    checksum_mismatch = False
    checksum = record.get("record_checksum")
    if checksum is not None:
        if not isinstance(checksum, str) or not checksum:
            raise ValueError(
                f"Invalid setting record from {source}: record_checksum must be a non-empty string."
            )
        checksum_mismatch = checksum != _setting_record_checksum(record)
        if not checksum_mismatch:
            return
    expected_record = {
        "setting": asdict(canonical_setting),
        **_derived_setting_record_fields(
            setting=canonical_setting,
            environments=record["environments"],
            tau=logratio_tau,
            bootstrap_cis_computed=bool(record.get("bootstrap_cis_computed", False)),
        ),
    }
    for field_name in (
        "setting",
        "setting_key",
        "decoded_weights",
        "aggregated",
        "hard_failures",
        "is_feasible",
        "bootstrap_cis_computed",
    ):
        if not _payloads_equal(record.get(field_name), expected_record[field_name]):
            raise ValueError(
                "Invalid setting record from "
                f"{source}: {field_name} does not match canonical derivation."
            )
    if checksum_mismatch:
        raise ValueError(
            f"Invalid setting record from {source}: record_checksum does not match payload."
        )


def _validate_scored_setting_record(
    *, record: Any, source: str, allow_unscored: bool = False
) -> None:
    _validate_setting_record_core(record=record, source=source)
    if not isinstance(record.get("is_pareto_frontier"), bool):
        raise ValueError(
            f"Invalid scored setting record from {source}: is_pareto_frontier must be a bool."
        )
    lexicographic = record.get("lexicographic_regret")
    composite = record.get("composite_regret")
    if lexicographic is None or composite is None:
        if allow_unscored:
            return
        missing = []
        if lexicographic is None:
            missing.append("lexicographic_regret")
        if composite is None:
            missing.append("composite_regret")
        raise ValueError(
            f"Invalid scored setting record from {source}: missing {', '.join(missing)}."
        )
    if not isinstance(lexicographic, dict):
        raise ValueError(
            f"Invalid scored setting record from {source}: lexicographic_regret is not a mapping."
        )
    for metric in PRIMARY_ENVIRONMENT_METRICS:
        if metric not in lexicographic:
            raise ValueError(
                "Invalid scored setting record from "
                f"{source}: lexicographic_regret is missing {metric}."
            )
        try:
            float(lexicographic[metric])
        except (TypeError, ValueError) as err:
            raise ValueError(
                "Invalid scored setting record from "
                f"{source}: lexicographic_regret {metric} is non-numeric."
            ) from err
    if not isinstance(composite, dict):
        raise ValueError(
            f"Invalid scored setting record from {source}: composite_regret is not a mapping."
        )
    for metric in ("worst_case", "average"):
        if metric not in composite:
            raise ValueError(
                "Invalid scored setting record from "
                f"{source}: composite_regret is missing {metric}."
            )
        try:
            float(composite[metric])
        except (TypeError, ValueError) as err:
            raise ValueError(
                "Invalid scored setting record from "
                f"{source}: composite_regret {metric} is non-numeric."
            ) from err


def _validate_environment_alignment_payload(
    *, payload: Any, source: str, expected_family_key: str | None = None
) -> EnvironmentAlignment:
    if not isinstance(payload, dict):
        raise ValueError(f"Invalid environment alignment from {source}: payload is not a mapping.")
    try:
        alignment = _environment_alignment_from_json(payload)
    except (KeyError, TypeError, ValueError) as err:
        raise ValueError(
            f"Invalid environment alignment from {source}: payload is malformed."
        ) from err
    if expected_family_key is not None and alignment.family.key() != expected_family_key:
        raise ValueError(
            f"Invalid environment alignment from {source}: expected family "
            f"{expected_family_key}, got {alignment.family.key()}."
        )
    return alignment


def _validate_environment_alignment_manifest(
    *, payload: Any, source: str, expected_family_keys: set[str]
) -> list[EnvironmentAlignment]:
    if not isinstance(payload, dict):
        raise ValueError(f"Invalid environment alignment manifest from {source}: not a mapping.")
    rows = payload.get("alignments")
    if not isinstance(rows, list):
        raise ValueError(
            "Invalid environment alignment manifest from "
            f"{source}: alignments is missing or not a list."
        )
    alignments = [
        _validate_environment_alignment_payload(
            payload=row,
            source=f"{source} row #{index}",
        )
        for index, row in enumerate(rows, start=1)
    ]
    if {alignment.family.key() for alignment in alignments} != expected_family_keys:
        raise ValueError(
            f"Invalid environment alignment manifest from {source}: family set mismatch."
        )
    return alignments


def generate_neighbor_settings(
    *,
    frontier_settings: list[HyperparameterSetting],
    known_settings: set[tuple[int, ...]],
    config: HyperparameterSearchConfig | None = None,
) -> list[HyperparameterSetting]:
    resolved_config = config or HyperparameterSearchConfig()
    neighbors: list[HyperparameterSetting] = []
    seen = set(known_settings)
    for setting in frontier_settings:
        canonical = setting.canonicalized()
        for term in HYPERPARAMETER_TERM_ORDER:
            gate_payload = asdict(canonical)
            gate_field = f"{term}_active"
            bucket_field = f"{term}_bucket"
            if int(gate_payload[gate_field]) == 1:
                gate_payload[gate_field] = 0
                gate_payload[bucket_field] = 0
            else:
                gate_payload[gate_field] = 1
                gate_payload[bucket_field] = 0
            gate_neighbor = HyperparameterSetting(**gate_payload).canonicalized()
            gate_tuple = gate_neighbor.as_tuple()
            if (
                gate_neighbor.is_valid()
                and gate_tuple not in seen
                and gate_tuple != canonical.as_tuple()
            ):
                seen.add(gate_tuple)
                neighbors.append(gate_neighbor)

            if int(getattr(canonical, gate_field)) != 1:
                continue
            for delta in (-1, 1):
                bucket_payload = asdict(canonical)
                bucket_payload[bucket_field] = min(
                    resolved_config.logratio_bucket_max,
                    max(
                        resolved_config.logratio_bucket_min,
                        int(bucket_payload[bucket_field]) + delta,
                    ),
                )
                bucket_neighbor = HyperparameterSetting(**bucket_payload).canonicalized()
                bucket_tuple = bucket_neighbor.as_tuple()
                if bucket_tuple in seen or bucket_tuple == canonical.as_tuple():
                    continue
                seen.add(bucket_tuple)
                neighbors.append(bucket_neighbor)
    return neighbors


def shortlist_frontier_settings(
    *, records: list[dict[str, Any]], shortlist_size: int
) -> list[dict[str, Any]]:
    frontier = [
        record
        for record in records
        if record.get("is_pareto_frontier") and record.get("is_feasible")
    ]
    ranked = sorted(
        frontier,
        key=lambda record: (
            tuple(record["lexicographic_regret"][metric] for metric in PRIMARY_ENVIRONMENT_METRICS),
            record["composite_regret"]["worst_case"],
            _setting_from_dict(record["setting"]).active_term_count(),
            _setting_from_dict(record["setting"]).bucket_norm_squared(),
            record["setting_key"],
        ),
    )
    return ranked[:shortlist_size]


def _recompute_frontier_and_regret(
    *, records: list[dict[str, Any]], output_dir: Path, stage_name: str
) -> None:
    for record in records:
        _validate_setting_record_core(record=record, source="stage recomputation input")
    feasible = [record for record in records if record.get("is_feasible")]
    frontier_keys = {record["setting_key"] for record in pareto_frontier(records=feasible)}
    regret_maps = _regret_maps(records=feasible)
    stage_dir = output_dir / stage_name
    for record in records:
        record["is_pareto_frontier"] = record["setting_key"] in frontier_keys
        record.setdefault("runtime_fingerprint", runtime_fingerprint())
        if record.get("setting_key") in regret_maps:
            record["lexicographic_regret"] = regret_maps[record["setting_key"]]["lexicographic"]
            record["composite_regret"] = regret_maps[record["setting_key"]]["composite"]
        _validate_scored_setting_record(
            record=record,
            source="stage recomputation output",
            allow_unscored=not bool(record.get("is_feasible")),
        )
        _write_json_atomic(stage_dir / record["setting_key"] / "setting_summary.json", record)
    _write_json_atomic(
        output_dir / f"{stage_name}_frontier.json",
        {
            "frontier_setting_keys": sorted(frontier_keys),
            "frontier_count": len(frontier_keys),
            "records": records,
        },
    )


def pareto_frontier(*, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    frontier: list[dict[str, Any]] = []
    for candidate in records:
        candidate_values = _primary_objective_tuple(candidate)
        dominated = False
        for other in records:
            if other is candidate:
                continue
            other_values = _primary_objective_tuple(other)
            if _dominates(other_values, candidate_values):
                dominated = True
                break
        if not dominated:
            frontier.append(candidate)
    return frontier


def _dominates(lhs: tuple[float, ...], rhs: tuple[float, ...]) -> bool:
    return all(left <= right for left, right in zip(lhs, rhs, strict=True)) and any(
        left < right for left, right in zip(lhs, rhs, strict=True)
    )


def _primary_objective_tuple(record: dict[str, Any]) -> tuple[float, ...]:
    aggregated = record["aggregated"]
    return tuple(float(aggregated[name]) for name in DEFAULT_PRIMARY_OBJECTIVES)


def _environment_metric_value(*, environment: dict[str, Any], metric: str) -> float:
    try:
        value = float(environment[metric]["mean"])
    except (KeyError, TypeError, ValueError) as err:
        environment_key = environment.get("environment_key", "<unknown>")
        raise ValueError(
            "Invalid in-memory setting record during regret computation: "
            f"environment {environment_key} is missing a valid {metric}.mean."
        ) from err
    if metric == "target_subset_fraction_gap":
        return abs(value)
    return value


def _regret_maps(*, records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    if not records:
        return {}
    values_by_environment: dict[str, dict[str, list[float]]] = {}
    for record in records:
        for environment in record["environments"]:
            env_key = environment["environment_key"]
            bucket = values_by_environment.setdefault(
                env_key, {metric: [] for metric in PRIMARY_ENVIRONMENT_METRICS}
            )
            for metric in PRIMARY_ENVIRONMENT_METRICS:
                bucket[metric].append(
                    _environment_metric_value(environment=environment, metric=metric)
                )

    results: dict[str, dict[str, Any]] = {}
    for record in records:
        env_regrets: list[dict[str, float]] = []
        for environment in record["environments"]:
            env_key = environment["environment_key"]
            metric_regrets: dict[str, float] = {}
            for metric in PRIMARY_ENVIRONMENT_METRICS:
                values = values_by_environment[env_key][metric]
                best = min(values)
                worst = max(values)
                denominator = worst - best
                if denominator <= 0:
                    metric_regrets[metric] = 0.0
                else:
                    metric_regrets[metric] = (
                        _environment_metric_value(environment=environment, metric=metric) - best
                    ) / denominator
            env_regrets.append(metric_regrets)
        lexicographic = {
            metric: max(env_regret[metric] for env_regret in env_regrets)
            for metric in PRIMARY_ENVIRONMENT_METRICS
        }
        composite_values = [mean(env_regret.values()) for env_regret in env_regrets]
        results[record["setting_key"]] = {
            "lexicographic": lexicographic,
            "composite": {
                "worst_case": max(composite_values, default=0.0),
                "average": mean(composite_values) if composite_values else 0.0,
            },
        }
    return results


def _best_lexicographic_regret(records: list[dict[str, Any]]) -> dict[str, float]:
    feasible = [
        record
        for record in records
        if record.get("is_feasible") and record.get("lexicographic_regret")
    ]
    if not feasible:
        return {metric: float("inf") for metric in PRIMARY_ENVIRONMENT_METRICS}
    best = min(
        feasible,
        key=lambda record: tuple(
            record["lexicographic_regret"][metric] for metric in PRIMARY_ENVIRONMENT_METRICS
        ),
    )
    return dict(best["lexicographic_regret"])


def _best_composite_regret(records: list[dict[str, Any]]) -> float:
    feasible = [
        record for record in records if record.get("is_feasible") and record.get("composite_regret")
    ]
    if not feasible:
        return float("inf")
    return min(float(record["composite_regret"]["worst_case"]) for record in feasible)


def _lexicographic_relative_improvement(
    previous: dict[str, float], current: dict[str, float]
) -> float:
    for metric in PRIMARY_ENVIRONMENT_METRICS:
        prev_value = previous.get(metric, float("inf"))
        curr_value = current.get(metric, float("inf"))
        if curr_value < prev_value:
            return _relative_improvement(prev_value, curr_value)
        if curr_value > prev_value:
            return 0.0
    return 0.0


def _relative_improvement(previous: float, current: float) -> float:
    if previous in {0.0, float("inf")}:
        return 0.0
    return max(previous - current, 0.0) / previous


def _evaluate_setting_worker(
    *,
    stage_dir: Path,
    setting: HyperparameterSetting,
    environment_alignments: list[EnvironmentAlignment],
    shared_cache_dir: Path,
    cache_key: str,
    reps: int,
    iteration_seed: int,
    scenarios: tuple[str, ...],
    stage_fingerprint: str,
    semantic_fingerprint: str,
    config: HyperparameterSearchConfig,
    execution_policy: StageExecutionPolicy,
    expected_environment_keys: set[str],
) -> dict[str, Any]:
    summary_path = stage_dir / setting.key() / "setting_summary.json"
    payload = _load_local_setting_summary(
        summary_path=summary_path,
        expected_stage_fingerprint=stage_fingerprint,
        expected_setting_key=setting.key(),
        expected_runtime_fingerprint=runtime_fingerprint(),
        logratio_tau=config.logratio_tau,
        expected_environment_keys=expected_environment_keys,
        source="local worker stage summary",
    )
    if payload is not None:
        return payload

    record = _read_or_compute_shared_setting_evaluation(
        shared_cache_dir=shared_cache_dir,
        cache_key=cache_key,
        compute_fn=lambda: _compute_setting_record(
            setting=setting,
            environment_alignments=environment_alignments,
            reps=reps,
            iteration_seed=iteration_seed,
            scenarios=scenarios,
            tau=config.logratio_tau,
            execution_policy=execution_policy,
            shared_cache_dir=shared_cache_dir,
        ),
        semantic_fingerprint=semantic_fingerprint,
        expected_setting_key=setting.key(),
        logratio_tau=config.logratio_tau,
        expected_environment_keys=expected_environment_keys,
    )
    local_record = dict(record)
    local_record["stage_fingerprint"] = stage_fingerprint
    local_record["runtime_fingerprint"] = runtime_fingerprint()
    _validate_cached_setting_record(
        record=local_record,
        source="fresh local stage summary",
        logratio_tau=config.logratio_tau,
        expected_environment_keys=expected_environment_keys,
    )
    _write_json_atomic(summary_path, local_record)
    return local_record


def _evaluate_setting_worker_from_pending(
    pending_item: tuple[int, HyperparameterSetting, str],
    *,
    stage_dir: Path,
    environment_alignments: list[EnvironmentAlignment],
    shared_cache_dir: Path,
    reps: int,
    iteration_seed: int,
    scenarios: tuple[str, ...],
    stage_fingerprint: str,
    semantic_fingerprint: str,
    config: HyperparameterSearchConfig,
    execution_policy: StageExecutionPolicy,
    expected_environment_keys: set[str],
) -> dict[str, Any]:
    _, setting, cache_key = pending_item
    return _evaluate_setting_worker(
        stage_dir=stage_dir,
        setting=setting,
        environment_alignments=environment_alignments,
        shared_cache_dir=shared_cache_dir,
        cache_key=cache_key,
        reps=reps,
        iteration_seed=iteration_seed,
        scenarios=scenarios,
        stage_fingerprint=stage_fingerprint,
        semantic_fingerprint=semantic_fingerprint,
        config=config,
        execution_policy=execution_policy,
        expected_environment_keys=expected_environment_keys,
    )


def _compute_setting_record(
    *,
    setting: HyperparameterSetting,
    environment_alignments: list[EnvironmentAlignment],
    reps: int,
    iteration_seed: int,
    scenarios: tuple[str, ...],
    tau: float,
    execution_policy: StageExecutionPolicy,
    shared_cache_dir: Path | None = None,
) -> dict[str, Any]:
    environments: list[dict[str, Any]] = []
    for environment_alignment in environment_alignments:
        family_config = _config_from_environment_alignment(environment_alignment)
        scenario_map = am.scenarios_for_study_weeks(weeks=environment_alignment.family.weeks)
        scenario_definitions = [scenario_map[scenario_kind] for scenario_kind in scenarios]
        evaluation_seed = _derive_seed(
            iteration_seed,
            "setting-evaluation-shared-trajectory",
            environment_alignment.family.key(),
            reps,
        )
        outputs = am.run_anes_matching_study(
            scenarios=scenario_definitions,
            reps=reps,
            base_seed=evaluation_seed,
            output_dir=None,
            write_traces=False,
            config=family_config,
            subset_selection_weights=setting.subset_weights(tau=tau),
            planner_scoring_weights=setting.planner_weights(tau=tau),
            summary_mode=execution_policy.summary_mode,
            compute_bootstrap_cis=execution_policy.compute_bootstrap_cis,
            compute_trace_rows=execution_policy.compute_trace_rows,
            trajectory_cache_dir=(
                shared_cache_dir / "scenario_trajectories" if shared_cache_dir is not None else None
            ),
            validation_mode="record_only",
        )
        environments.extend(
            _environment_metrics_from_rows(
                family=environment_alignment.family,
                run_summary_rows=outputs["run_summary_rows"],
                scenario_summary_rows=outputs["scenario_summary_rows"],
            )
        )
    return build_setting_record(
        setting=setting,
        environments=environments,
        tau=tau,
        bootstrap_cis_computed=execution_policy.compute_bootstrap_cis,
    )


def _environment_metrics_from_rows(
    *,
    family: EnvironmentFamily,
    run_summary_rows: list[dict[str, Any]],
    scenario_summary_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    final_block = family.weeks
    blocker_observed_max: dict[tuple[str, str], float] = {}
    for row in run_summary_rows:
        if int(row["block_index"]) != final_block:
            continue
        for metric in BLOCKER_METRICS:
            blocker_observed_max[(str(row["scenario_kind"]), metric)] = max(
                blocker_observed_max.get((str(row["scenario_kind"]), metric), 0.0),
                float(row[metric]),
            )

    grouped: dict[str, dict[str, Any]] = {}
    for row in scenario_summary_rows:
        if int(row["block_index"]) != final_block:
            continue
        scenario_name = str(row["scenario"])
        scenario_kind = str(row["scenario_kind"])
        entry = grouped.setdefault(
            scenario_kind,
            {
                "environment_key": None,
                "raters": family.raters,
                "weeks": family.weeks,
                "specialty_concentration": family.specialty_concentration,
                "contribution_skew": family.contribution_skew.key(),
                "scenario_kind": scenario_kind,
                "scenario": scenario_name,
            },
        )
        metric = str(row["metric"])
        if metric not in AGGREGATED_METRIC_NAMES:
            continue
        mean_ci_lower = row.get("mean_ci_lower")
        mean_ci_upper = row.get("mean_ci_upper")
        ci_width = (
            float(mean_ci_upper) - float(mean_ci_lower)
            if mean_ci_lower is not None and mean_ci_upper is not None
            else None
        )
        entry[metric] = {
            "mean": float(row["mean"]),
            "sd": float(row.get("sd", 0.0)),
            "se": float(row.get("se", 0.0)),
            "mean_ci_lower": float(mean_ci_lower) if mean_ci_lower is not None else None,
            "mean_ci_upper": float(mean_ci_upper) if mean_ci_upper is not None else None,
            "simulation_interval_lower": float(row["simulation_interval_lower"]),
            "simulation_interval_upper": float(row["simulation_interval_upper"]),
            "repetition_count": int(row["repetition_count"]),
            "ci_width": ci_width,
            "bootstrap_cis_computed": bool(row.get("bootstrap_cis_computed", False)),
            "observed_max": blocker_observed_max.get((scenario_kind, metric), 0.0),
        }
    results: list[dict[str, Any]] = []
    for scenario_kind, entry in grouped.items():
        entry["environment_key"] = EnvironmentCell(family=family, scenario_key=scenario_kind).key()
        results.append(entry)
    return results


def _align_environment_family_worker(
    *,
    family: EnvironmentFamily,
    shared_cache_dir: Path,
    config: HyperparameterSearchConfig,
    execution_policy: StageExecutionPolicy,
) -> EnvironmentAlignment:
    cache_key = _environment_alignment_cache_key(family=family, config=config)
    semantic_fingerprint = _environment_alignment_semantic_fingerprint(config)
    return _read_or_compute_shared_environment_alignment(
        shared_cache_dir=shared_cache_dir,
        cache_key=cache_key,
        semantic_fingerprint=semantic_fingerprint,
        expected_family_key=family.key(),
        compute_fn=lambda: _compute_environment_alignment(
            family=family,
            shared_cache_dir=shared_cache_dir,
            config=config,
            execution_policy=execution_policy,
        ),
    )


def _align_environment_family_worker_from_family(
    family: EnvironmentFamily,
    *,
    shared_cache_dir: Path,
    config: HyperparameterSearchConfig,
    execution_policy: StageExecutionPolicy,
) -> EnvironmentAlignment:
    return _align_environment_family_worker(
        family=family,
        shared_cache_dir=shared_cache_dir,
        config=config,
        execution_policy=execution_policy,
    )


def _compute_environment_alignment(
    *,
    family: EnvironmentFamily,
    shared_cache_dir: Path | None,
    config: HyperparameterSearchConfig,
    execution_policy: StageExecutionPolicy,
) -> EnvironmentAlignment:
    iteration_seed = _iteration_seed(config.base_seed, 0)
    best_prob, best_summary = _search_on_service_probability(
        family=family,
        volume_scale=1.0,
        iteration_seed=iteration_seed,
        config=config,
        execution_policy=execution_policy,
        shared_cache_dir=shared_cache_dir,
    )
    best_pair = (best_prob, 1.0, best_summary)
    if not _environment_alignment_within_targets(
        mean_finalized_cases=best_pair[2]["mean_finalized_cases"],
        mean_selected_cases=best_pair[2]["mean_selected_cases"],
        target_finalized_cases=config.target_finalized_cases,
        target_selected_cases=config.target_selected_cases,
    ):
        best_scale, scale_summary = _search_volume_scale(
            family=family,
            on_service_probability=best_prob,
            iteration_seed=iteration_seed,
            config=config,
            execution_policy=execution_policy,
            shared_cache_dir=shared_cache_dir,
        )
        if scale_summary["alignment_loss"] < best_pair[2]["alignment_loss"]:
            best_pair = (best_prob, best_scale, scale_summary)
        reoptimized_prob, reoptimized_summary = _search_on_service_probability(
            family=family,
            volume_scale=best_scale,
            iteration_seed=iteration_seed,
            config=config,
            execution_policy=execution_policy,
            shared_cache_dir=shared_cache_dir,
        )
        if reoptimized_summary["alignment_loss"] < best_pair[2]["alignment_loss"]:
            best_pair = (reoptimized_prob, best_scale, reoptimized_summary)

    return EnvironmentAlignment(
        family=family,
        on_service_probability=best_pair[0],
        volume_scale=best_pair[1],
        mean_finalized_cases=best_pair[2]["mean_finalized_cases"],
        mean_selected_cases=best_pair[2]["mean_selected_cases"],
        alignment_loss=best_pair[2]["alignment_loss"],
    )


def _search_on_service_probability(
    *,
    family: EnvironmentFamily,
    volume_scale: float,
    iteration_seed: int,
    config: HyperparameterSearchConfig,
    execution_policy: StageExecutionPolicy,
    shared_cache_dir: Path | None,
) -> tuple[float, dict[str, float]]:
    initial_prob = _initial_on_service_probability(weeks=family.weeks, raters=family.raters)
    probes = sorted(
        {
            round(max(0.25, initial_prob - 0.20), 4),
            round(initial_prob, 4),
            round(min(1.0, initial_prob + 0.20), 4),
        }
    )
    measured: dict[float, dict[str, float]] = {}
    for probe_index, prob in enumerate(probes, start=1):
        measured[prob] = _environment_alignment_probe_summary(
            family=family,
            on_service_probability=prob,
            volume_scale=volume_scale,
            reps=config.environment_alignment_reps,
            seed=_derive_seed(
                iteration_seed,
                "environment-alignment-stable-family",
                family.key(),
                "probe",
                probe_index,
                prob,
                volume_scale,
            ),
            target_finalized_cases=config.target_finalized_cases,
            target_selected_cases=config.target_selected_cases,
            execution_policy=execution_policy,
            shared_cache_dir=shared_cache_dir,
        )
    best_prob = min(measured, key=lambda value: measured[value]["alignment_loss"])
    for refine_index in range(4):
        ordered = sorted(measured)
        below = [
            value
            for value in ordered
            if measured[value]["mean_finalized_cases"] <= config.target_finalized_cases
        ]
        above = [
            value
            for value in ordered
            if measured[value]["mean_finalized_cases"] >= config.target_finalized_cases
        ]
        if below and above and below[-1] != above[0]:
            midpoint = round((below[-1] + above[0]) / 2, 4)
        else:
            step = 0.05 / (refine_index + 1)
            midpoint = round(
                max(0.25, best_prob - step)
                if measured[best_prob]["mean_finalized_cases"] > config.target_finalized_cases
                else min(1.0, best_prob + step),
                4,
            )
        measured[midpoint] = _environment_alignment_probe_summary(
            family=family,
            on_service_probability=midpoint,
            volume_scale=volume_scale,
            reps=config.environment_alignment_reps,
            seed=_derive_seed(
                iteration_seed,
                "environment-alignment-stable-family",
                family.key(),
                "refine",
                refine_index,
                midpoint,
                volume_scale,
            ),
            target_finalized_cases=config.target_finalized_cases,
            target_selected_cases=config.target_selected_cases,
            execution_policy=execution_policy,
            shared_cache_dir=shared_cache_dir,
        )
        best_prob = min(measured, key=lambda value: measured[value]["alignment_loss"])
    return best_prob, measured[best_prob]


def _search_volume_scale(
    *,
    family: EnvironmentFamily,
    on_service_probability: float,
    iteration_seed: int,
    config: HyperparameterSearchConfig,
    execution_policy: StageExecutionPolicy,
    shared_cache_dir: Path | None,
) -> tuple[float, dict[str, float]]:
    measured: dict[float, dict[str, float]] = {}
    for scale_index, scale in enumerate(ENVIRONMENT_ALIGNMENT_SCALE_CANDIDATES, start=1):
        measured[scale] = _environment_alignment_probe_summary(
            family=family,
            on_service_probability=on_service_probability,
            volume_scale=scale,
            reps=config.environment_alignment_reps,
            seed=_derive_seed(
                iteration_seed,
                "environment-alignment-stable-family",
                family.key(),
                "scale",
                scale_index,
                on_service_probability,
                scale,
            ),
            target_finalized_cases=config.target_finalized_cases,
            target_selected_cases=config.target_selected_cases,
            execution_policy=execution_policy,
            shared_cache_dir=shared_cache_dir,
        )
    best_scale = min(measured, key=lambda value: measured[value]["alignment_loss"])
    return best_scale, measured[best_scale]


def _environment_alignment_probe_summary(
    *,
    family: EnvironmentFamily,
    on_service_probability: float,
    volume_scale: float,
    reps: int,
    seed: int,
    target_finalized_cases: int,
    target_selected_cases: int,
    execution_policy: StageExecutionPolicy,
    shared_cache_dir: Path | None = None,
) -> dict[str, float]:
    scenario_kind = "balanced"
    config = _config_from_family(
        family=family,
        on_service_probability=on_service_probability,
        volume_scale=volume_scale,
    )
    outputs = am.run_anes_matching_study(
        scenarios=[am.scenarios_for_study_weeks(weeks=family.weeks)[scenario_kind]],
        reps=reps,
        base_seed=seed,
        output_dir=None,
        write_traces=False,
        config=config,
        summary_mode=execution_policy.summary_mode,
        compute_bootstrap_cis=execution_policy.compute_bootstrap_cis,
        compute_trace_rows=execution_policy.compute_trace_rows,
        trajectory_cache_dir=(
            shared_cache_dir / "scenario_trajectories" if shared_cache_dir is not None else None
        ),
        validation_mode="record_only",
    )
    mean_finalized_cases, mean_selected_cases = _environment_alignment_means(
        run_summary_rows=outputs["run_summary_rows"],
        scenario_kind=scenario_kind,
        final_block=family.weeks,
    )
    return {
        "mean_finalized_cases": mean_finalized_cases,
        "mean_selected_cases": mean_selected_cases,
        "alignment_loss": _alignment_loss(
            mean_finalized_cases=mean_finalized_cases,
            mean_selected_cases=mean_selected_cases,
            target_finalized_cases=target_finalized_cases,
            target_selected_cases=target_selected_cases,
        ),
    }


def _environment_alignment_means(
    *, run_summary_rows: list[dict[str, Any]], scenario_kind: str, final_block: int
) -> tuple[float, float]:
    finalized_values: list[float] = []
    selected_values: list[float] = []
    for row in run_summary_rows:
        if str(row["scenario_kind"]) != scenario_kind or int(row["block_index"]) != final_block:
            continue
        finalized_values.append(float(row["cumulative_finalized_cases"]))
        selected_values.append(float(row["cumulative_selected_cases"]))
    return (
        mean(finalized_values) if finalized_values else 0.0,
        mean(selected_values) if selected_values else 0.0,
    )


def _alignment_loss(
    *,
    mean_finalized_cases: float,
    mean_selected_cases: float,
    target_finalized_cases: int,
    target_selected_cases: int,
) -> float:
    finalized_loss = abs(mean_finalized_cases - target_finalized_cases) / max(
        target_finalized_cases, 1
    )
    selected_loss = abs(mean_selected_cases - target_selected_cases) / max(target_selected_cases, 1)
    return finalized_loss + selected_loss


def _environment_alignment_within_targets(
    *,
    mean_finalized_cases: float,
    mean_selected_cases: float,
    target_finalized_cases: int,
    target_selected_cases: int,
) -> bool:
    return (
        abs(mean_finalized_cases - target_finalized_cases) <= 5
        and abs(mean_selected_cases - target_selected_cases) <= 2
    )


def _config_from_environment_alignment(
    environment_alignment: EnvironmentAlignment,
) -> am.SimulationConfig:
    low_fraction, typical_fraction, prolific_fraction = (
        environment_alignment.family.contribution_skew.normalized()
    )
    base = am.config_for_study_weeks(
        weeks=environment_alignment.family.weeks,
        rater_count=environment_alignment.family.raters,
        specialist_preference_share=environment_alignment.family.specialty_concentration,
        low_volume_fraction=low_fraction,
        typical_volume_fraction=typical_fraction,
        prolific_volume_fraction=prolific_fraction,
    )
    return replace(
        base,
        on_service_probability=environment_alignment.on_service_probability,
        low_volume_multiplier=base.low_volume_multiplier * environment_alignment.volume_scale,
        typical_volume_multiplier=base.typical_volume_multiplier
        * environment_alignment.volume_scale,
        prolific_volume_multiplier=base.prolific_volume_multiplier
        * environment_alignment.volume_scale,
    )


def _config_from_family(
    *,
    family: EnvironmentFamily,
    on_service_probability: float,
    volume_scale: float,
) -> am.SimulationConfig:
    low_fraction, typical_fraction, prolific_fraction = family.contribution_skew.normalized()
    base = am.config_for_study_weeks(
        weeks=family.weeks,
        rater_count=family.raters,
        specialist_preference_share=family.specialty_concentration,
        low_volume_fraction=low_fraction,
        typical_volume_fraction=typical_fraction,
        prolific_volume_fraction=prolific_fraction,
    )
    return replace(
        base,
        on_service_probability=on_service_probability,
        low_volume_multiplier=base.low_volume_multiplier * volume_scale,
        typical_volume_multiplier=base.typical_volume_multiplier * volume_scale,
        prolific_volume_multiplier=base.prolific_volume_multiplier * volume_scale,
    )


def _initial_on_service_probability(*, weeks: int, raters: int) -> float:
    baseline = {4: 1.0, 6: 0.61, 8: 0.46}[weeks]
    return min(1.0, max(0.25, baseline * (30 / raters)))


def _is_key_difficult_environment(environment: dict[str, Any]) -> bool:
    scenario_kind = environment.get("scenario_kind") or environment.get("scenario")
    return (
        int(environment["raters"]) == KEY_DIFFICULT_ENVIRONMENT_RATER_COUNT
        and int(environment["weeks"]) in {4, 6, 8}
        and float(environment["specialty_concentration"]) >= 0.8
        and environment["contribution_skew"] == "40-40-20"
        and scenario_kind != "balanced"
    )


def _build_run_manifest(
    *,
    plan: SearchPlan,
    execution: ExecutionConfig,
    initial_settings: list[SampledSetting],
    sampling_result: SobolSamplingResult,
) -> dict[str, Any]:
    config = plan.config
    grid_spec = plan.grid_spec
    run_id = plan.output_dir.name or uuid4().hex
    manifest_payload = {
        "run_id": run_id,
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "schema_version": CACHE_SCHEMA_VERSION,
        "code_version": CODE_VERSION,
        "runtime_fingerprint": runtime_fingerprint(),
        "runtime_fingerprint_payload": runtime_fingerprint_payload(),
        "sobol_runtime_fingerprint": sobol_runtime_fingerprint(),
        "sobol_runtime_fingerprint_payload": sobol_runtime_fingerprint_payload(),
        "git_sha": _git_sha(),
        "config": _jsonify(asdict(config)),
        "sobol": {
            "sample_count": config.sample_count,
            "seed": config.base_seed,
            "sequence_mode": SOBOL_SEQUENCE_MODE,
            "dimensions": len(HYPERPARAMETER_TERM_ORDER) * 2,
            "raw_draws_consumed": sampling_result.raw_draws_consumed,
            "invalid_mask_rejections": sampling_result.invalid_mask_rejections,
            "canonical_duplicate_rejections": sampling_result.canonical_duplicate_rejections,
            "runtime_fingerprint": sobol_runtime_fingerprint(),
        },
        "stage_policy": {
            "environment_alignment": asdict(
                _stage_execution_policy(stage_name="environment_alignment")
            ),
            "initial": asdict(_stage_execution_policy(stage_name="initial")),
            "refinement": asdict(_stage_execution_policy(stage_name="refinement_round_1")),
            "final_confirmation": asdict(_stage_execution_policy(stage_name="final_confirmation")),
        },
        "seed_plan": {
            "base_seed": config.base_seed,
            "initial_iteration_seed": _iteration_seed(config.base_seed, 0),
            "refinement_seed_rule": "base_seed + round_index",
            "final_confirmation_seed_rule": "base_seed + executed_refinement_rounds + 1",
            "setting_evaluation_seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
            "environment_alignment_seed_policy_version": ENVIRONMENT_ALIGNMENT_SEED_POLICY_VERSION,
            "trajectory_seed_policy_version": am.TRAJECTORY_SEED_POLICY_VERSION,
            "split_trajectory_and_evaluation_randomness": True,
        },
        "search_space": {
            "parameterization_kind": config.parameterization_kind,
            "gate_threshold": config.gate_threshold,
            "bucket_bounds": {
                "min": config.logratio_bucket_min,
                "max": config.logratio_bucket_max,
            },
            "logratio_tau": config.logratio_tau,
            "terms": list(HYPERPARAMETER_TERM_ORDER),
            "groups": {
                "subset": list(SUBSET_TERMS),
                "planner": list(PLANNER_TERMS),
            },
        },
        "shared_cache_dir": str(execution.shared_cache_dir),
        "parent_run_dir": config.parent_run_dir,
        "environment_grid": {
            "grid_version": grid_spec.grid_version,
            "raters": grid_spec.raters,
            "study_weeks": grid_spec.study_weeks,
            "scenario_kinds": grid_spec.scenario_kinds,
            "specialty_concentration_levels": grid_spec.specialty_concentration_levels,
            "contribution_skews": [asdict(skew) for skew in grid_spec.contribution_skews],
            "family_count": grid_spec.family_count,
            "cell_count": grid_spec.cell_count,
            "volume_multipliers": {
                "low": am.SimulationConfig.low_volume_multiplier,
                "typical": am.SimulationConfig.typical_volume_multiplier,
                "prolific": am.SimulationConfig.prolific_volume_multiplier,
            },
        },
        "objectives": {
            "primary_pareto": list(DEFAULT_PRIMARY_OBJECTIVES),
            "minimax_regret": list(PRIMARY_ENVIRONMENT_METRICS),
            "blockers": list(BLOCKER_METRICS),
        },
        "cache_semantics": {
            "setting_evaluation": _setting_evaluation_semantic_fingerprint(
                logratio_tau=config.logratio_tau,
                grid_version=grid_spec.grid_version,
                scenario_registry_version=am.SCENARIO_REGISTRY_VERSION,
            ),
            "environment_alignment": _environment_alignment_semantic_fingerprint(config),
        },
        "execution": {
            "requested_backend": execution.requested_backend.value,
            "resolved_backend": execution.resolved_backend.value,
            "requested_max_workers": execution.requested_max_workers,
            "resolved_max_workers": execution.resolved_max_workers,
            "platform": platform.platform(),
            "python_version": platform.python_version(),
        },
        "sobol_settings": [
            {
                "sobol_index": sampled.sobol_index,
                "seed": sampled.seed,
                "setting": asdict(sampled.setting.canonicalized()),
                "decoded_weights": sampled.setting.report_payload(tau=config.logratio_tau),
            }
            for sampled in initial_settings
        ],
        "run_spec_fingerprint": plan.run_spec_fingerprint,
        "expansion_compatibility_fingerprint": plan.expansion_compatibility_fingerprint,
        "execution_fingerprint": _compute_execution_fingerprint(execution=execution),
    }
    if config.parent_run_dir:
        parent_manifest_path = Path(config.parent_run_dir) / "manifest.json"
        if parent_manifest_path.exists():
            parent_manifest = _read_required_json_object(
                parent_manifest_path,
                description="parent run manifest",
            )
            manifest_payload["parent_run_spec_fingerprint"] = parent_manifest.get(
                "run_spec_fingerprint"
            )
    return manifest_payload


def _validate_parent_run_prefix(
    *,
    parent_run_dir: Path,
    plan: SearchPlan,
    initial_settings: list[SampledSetting],
) -> None:
    parent_manifest_path = parent_run_dir / "manifest.json"
    parent_initial_path = parent_run_dir / "initial_settings.json"
    if not parent_manifest_path.exists() or not parent_initial_path.exists():
        raise ValueError("Parent run directory is missing manifest or initial_settings artifacts.")

    parent_manifest = _read_required_json_object(
        parent_manifest_path,
        description="parent run manifest",
    )
    parent_initial = _read_required_json_object(
        parent_initial_path,
        description="parent initial settings",
    )
    if (
        parent_manifest.get("expansion_compatibility_fingerprint")
        != plan.expansion_compatibility_fingerprint
    ):
        raise ValueError("Parent run is not expansion-compatible with the current run.")
    if int(parent_manifest["sobol"]["sample_count"]) >= int(plan.config.sample_count):
        raise ValueError(
            "Parent run must contain a smaller Sobol sample count than the current run."
        )
    if parent_manifest["sobol"]["seed"] != plan.config.base_seed:
        raise ValueError("Parent run Sobol seed does not match the current run.")
    if parent_manifest["sobol"]["sequence_mode"] != SOBOL_SEQUENCE_MODE:
        raise ValueError("Parent run Sobol sequence mode does not match the current run.")
    parent_settings = parent_initial["settings"]
    if not isinstance(parent_settings, list):
        raise ValueError("Parent run initial settings payload is malformed.")
    parent_initial_count = int(parent_initial.get("count", len(parent_settings)))
    if parent_initial_count != len(parent_settings):
        raise ValueError(
            "Parent run initial settings count does not match the stored setting list."
        )
    if int(parent_manifest["sobol"]["sample_count"]) != parent_initial_count:
        raise ValueError("Parent run manifest Sobol sample count does not match initial settings.")
    current_prefix = [
        {
            "sobol_index": sampled.sobol_index,
            "seed": sampled.seed,
            "setting": asdict(sampled.setting),
            "decoded_weights": sampled.setting.report_payload(tau=plan.config.logratio_tau),
        }
        for sampled in initial_settings[: len(parent_settings)]
    ]
    if parent_settings != current_prefix:
        raise ValueError("Parent run initial Sobol settings are not a prefix of the current run.")


def _read_or_compute_shared_environment_alignment(
    *,
    shared_cache_dir: Path,
    cache_key: str,
    compute_fn,
    semantic_fingerprint: str,
    expected_family_key: str,
) -> EnvironmentAlignment:
    current_runtime_fingerprint = runtime_fingerprint()
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir, kind="environment_alignment", cache_key=cache_key
    )
    cached = _load_shared_environment_alignment(
        shared_cache_dir=shared_cache_dir,
        cache_key=cache_key,
        semantic_fingerprint=semantic_fingerprint,
        expected_family_key=expected_family_key,
        runtime_fingerprint_value=current_runtime_fingerprint,
    )
    if cached is not None:
        return cached

    with _cache_lock(cache_path.with_suffix(".lock")):
        cached = _load_shared_environment_alignment(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=semantic_fingerprint,
            expected_family_key=expected_family_key,
            runtime_fingerprint_value=current_runtime_fingerprint,
        )
        if cached is not None:
            return cached
        alignment = compute_fn()
        if not isinstance(alignment, EnvironmentAlignment):
            raise ValueError(
                "Invalid fresh environment alignment: result is not an EnvironmentAlignment."
            )
        if alignment.family.key() != expected_family_key:
            raise ValueError(
                "Invalid fresh environment alignment: expected family "
                f"{expected_family_key}, got {alignment.family.key()}."
            )
        _write_json_atomic(
            cache_path,
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": semantic_fingerprint,
                "runtime_fingerprint": current_runtime_fingerprint,
                "seed_policy_version": ENVIRONMENT_ALIGNMENT_SEED_POLICY_VERSION,
                "created_at_utc": datetime.now(UTC).isoformat(),
                "environment_alignment": asdict(alignment),
            },
        )
        return alignment


def _load_shared_environment_alignment(
    *,
    shared_cache_dir: Path,
    cache_key: str,
    semantic_fingerprint: str,
    expected_family_key: str,
    runtime_fingerprint_value: str | None = None,
) -> EnvironmentAlignment | None:
    current_runtime_fingerprint = runtime_fingerprint_value or runtime_fingerprint()
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir, kind="environment_alignment", cache_key=cache_key
    )
    payload = _read_json_object(cache_path)
    if payload is None:
        return None
    if (
        payload.get("schema_version") != CACHE_SCHEMA_VERSION
        or payload.get("code_version") != CODE_VERSION
        or payload.get("seed_policy_version") != ENVIRONMENT_ALIGNMENT_SEED_POLICY_VERSION
        or payload.get("semantic_fingerprint") != semantic_fingerprint
        or payload.get("runtime_fingerprint") != current_runtime_fingerprint
        or payload.get("cache_key") != cache_key
    ):
        return None
    alignment_payload = payload.get("environment_alignment")
    try:
        return _validate_environment_alignment_payload(
            payload=alignment_payload,
            source="shared environment alignment cache",
            expected_family_key=expected_family_key,
        )
    except ValueError:
        return None


def _read_or_compute_shared_setting_evaluation(
    *,
    shared_cache_dir: Path,
    cache_key: str,
    compute_fn,
    semantic_fingerprint: str,
    expected_setting_key: str | None = None,
    logratio_tau: float = DEFAULT_LOGRATIO_TAU,
    expected_environment_keys: set[str] | None = None,
) -> dict[str, Any]:
    current_runtime_fingerprint = runtime_fingerprint()
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir, kind="setting_evaluation", cache_key=cache_key
    )
    cached = _load_shared_setting_evaluation(
        shared_cache_dir=shared_cache_dir,
        cache_key=cache_key,
        semantic_fingerprint=semantic_fingerprint,
        expected_setting_key=expected_setting_key,
        logratio_tau=logratio_tau,
        expected_environment_keys=expected_environment_keys,
        runtime_fingerprint_value=current_runtime_fingerprint,
    )
    if cached is not None:
        return cached

    with _cache_lock(cache_path.with_suffix(".lock")):
        cached = _load_shared_setting_evaluation(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=semantic_fingerprint,
            expected_setting_key=expected_setting_key,
            logratio_tau=logratio_tau,
            expected_environment_keys=expected_environment_keys,
            runtime_fingerprint_value=current_runtime_fingerprint,
        )
        if cached is not None:
            return cached
        record = compute_fn()
        if not isinstance(record, dict):
            raise ValueError("Invalid fresh shared setting evaluation: record is not a mapping.")
        if expected_setting_key is not None and record.get("setting_key") != expected_setting_key:
            raise ValueError(
                "Invalid fresh shared setting evaluation: expected setting "
                f"{expected_setting_key}, got {record.get('setting_key')}."
            )
        _validate_cached_setting_record(
            record=record,
            source="fresh shared setting evaluation",
            logratio_tau=logratio_tau,
            expected_environment_keys=expected_environment_keys,
        )
        cached_record = dict(record)
        cached_record["cache_key"] = cache_key
        _write_json_atomic(
            cache_path,
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": semantic_fingerprint,
                "runtime_fingerprint": current_runtime_fingerprint,
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "created_at_utc": datetime.now(UTC).isoformat(),
                "record": cached_record,
            },
        )
        return cached_record


def _load_shared_setting_evaluation(
    *,
    shared_cache_dir: Path,
    cache_key: str,
    semantic_fingerprint: str,
    expected_setting_key: str | None = None,
    logratio_tau: float = DEFAULT_LOGRATIO_TAU,
    expected_environment_keys: set[str] | None = None,
    runtime_fingerprint_value: str | None = None,
) -> dict[str, Any] | None:
    current_runtime_fingerprint = runtime_fingerprint_value or runtime_fingerprint()
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir, kind="setting_evaluation", cache_key=cache_key
    )
    payload = _read_json_object(cache_path)
    if payload is None:
        return None
    if (
        payload.get("schema_version") != CACHE_SCHEMA_VERSION
        or payload.get("code_version") != CODE_VERSION
        or payload.get("seed_policy_version") != SETTING_EVALUATION_SEED_POLICY_VERSION
        or payload.get("semantic_fingerprint") != semantic_fingerprint
        or payload.get("runtime_fingerprint") != current_runtime_fingerprint
        or payload.get("cache_key") != cache_key
    ):
        return None
    record = payload.get("record")
    if not isinstance(record, dict):
        return None
    if expected_setting_key is not None and record.get("setting_key") != expected_setting_key:
        return None
    try:
        _validate_cached_setting_record(
            record=record,
            source="shared setting evaluation cache",
            logratio_tau=logratio_tau,
            expected_environment_keys=expected_environment_keys,
        )
    except ValueError:
        return None
    return record


def _shared_cache_path(*, shared_cache_dir: Path, kind: str, cache_key: str) -> Path:
    return shared_cache_dir / CACHE_SCHEMA_VERSION / kind / f"{cache_key}.json"


def _setting_evaluation_semantic_fingerprint(
    *,
    logratio_tau: float,
    grid_version: int = GRID_VERSION,
    scenario_registry_version: str = am.SCENARIO_REGISTRY_VERSION,
) -> str:
    return _fingerprint(
        {
            "logratio_tau": logratio_tau,
            "primary_pareto": list(DEFAULT_PRIMARY_OBJECTIVES),
            "minimax_regret": list(PRIMARY_ENVIRONMENT_METRICS),
            "secondary_metrics": list(SECONDARY_ENVIRONMENT_METRICS),
            "blockers": list(BLOCKER_METRICS),
            "metric_transforms": {
                "target_subset_fraction_gap": "absolute_in_regret_and_summary",
            },
            "grid_version": grid_version,
            "scenario_registry_version": scenario_registry_version,
            "specialty_catalog": list(SURGICAL_SPECIALTY_VALUES),
            "setting_evaluation_seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
            "trajectory_seed_policy_version": am.TRAJECTORY_SEED_POLICY_VERSION,
            "code_version": CODE_VERSION,
        }
    )


def _environment_alignment_semantic_fingerprint(config: HyperparameterSearchConfig) -> str:
    grid_spec = _environment_grid_spec(config)
    return _fingerprint(
        {
            "target_finalized_cases": config.target_finalized_cases,
            "target_selected_cases": config.target_selected_cases,
            "environment_alignment_reps": config.environment_alignment_reps,
            "alignment_loss_version": ALIGNMENT_LOSS_VERSION,
            "environment_alignment_search_policy_version": (
                ENVIRONMENT_ALIGNMENT_SEARCH_POLICY_VERSION
            ),
            "grid_version": grid_spec.grid_version,
            "scenario_registry_version": am.SCENARIO_REGISTRY_VERSION,
            "specialty_catalog": list(SURGICAL_SPECIALTY_VALUES),
            "default_subset_selection_weights": asdict(DEFAULT_SUBSET_SELECTION_WEIGHTS),
            "default_planner_scoring_weights": asdict(DEFAULT_PLANNER_SCORING_WEIGHTS),
            "environment_alignment_seed_policy_version": ENVIRONMENT_ALIGNMENT_SEED_POLICY_VERSION,
            "trajectory_seed_policy_version": am.TRAJECTORY_SEED_POLICY_VERSION,
            "split_trajectory_and_evaluation_randomness": True,
            "code_version": CODE_VERSION,
        }
    )


def _environment_alignment_cache_key(
    *, family: EnvironmentFamily, config: HyperparameterSearchConfig
) -> str:
    return _fingerprint(
        {
            "kind": "environment_alignment",
            "family": asdict(family),
            "target_finalized_cases": config.target_finalized_cases,
            "target_selected_cases": config.target_selected_cases,
            "environment_alignment_reps": config.environment_alignment_reps,
            "seed_policy": {
                "base_seed": config.base_seed,
                "iteration_seed": _iteration_seed(config.base_seed, 0),
                "version": ENVIRONMENT_ALIGNMENT_SEED_POLICY_VERSION,
            },
            "semantic_fingerprint": _environment_alignment_semantic_fingerprint(config),
            "schema_version": CACHE_SCHEMA_VERSION,
            "code_version": CODE_VERSION,
        }
    )


def _setting_evaluation_cache_key(
    *,
    setting: HyperparameterSetting,
    environment_alignments: list[EnvironmentAlignment],
    scenarios: tuple[str, ...],
    reps: int,
    iteration_seed: int,
    execution_policy: StageExecutionPolicy,
    logratio_tau: float,
) -> str:
    return _fingerprint(
        {
            "kind": "setting_evaluation",
            "setting": asdict(setting),
            "environment_alignments_fingerprint": _environment_alignments_fingerprint(
                environment_alignments
            ),
            "scenarios": list(scenarios),
            "reps": reps,
            "iteration_seed": iteration_seed,
            "execution_policy": asdict(execution_policy),
            "logratio_tau": logratio_tau,
            "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
            "semantic_fingerprint": _setting_evaluation_semantic_fingerprint(
                logratio_tau=logratio_tau
            ),
            "schema_version": CACHE_SCHEMA_VERSION,
            "code_version": CODE_VERSION,
        }
    )


def _environment_alignments_fingerprint(environment_alignments: list[EnvironmentAlignment]) -> str:
    return _fingerprint([asdict(alignment) for alignment in environment_alignments])


def _environment_alignment_fingerprint(config: HyperparameterSearchConfig) -> str:
    grid_spec = _environment_grid_spec(config)
    return _fingerprint(
        {
            "grid_version": grid_spec.grid_version,
            "raters": grid_spec.raters,
            "study_weeks": grid_spec.study_weeks,
            "scenario_kinds": grid_spec.scenario_kinds,
            "specialty_concentration_levels": grid_spec.specialty_concentration_levels,
            "contribution_skews": [asdict(skew) for skew in grid_spec.contribution_skews],
            "environment_alignment_reps": config.environment_alignment_reps,
            "target_finalized_cases": config.target_finalized_cases,
            "target_selected_cases": config.target_selected_cases,
            "base_seed": config.base_seed,
            "semantic_fingerprint": _environment_alignment_semantic_fingerprint(config),
            "schema_version": CACHE_SCHEMA_VERSION,
            "code_version": CODE_VERSION,
        }
    )


def _stage_fingerprint(
    *,
    stage_name: str,
    reps: int,
    iteration_seed: int,
    scenarios: tuple[str, ...],
    environment_alignments: list[EnvironmentAlignment],
    execution_policy: StageExecutionPolicy,
    semantic_fingerprint: str,
) -> str:
    return _fingerprint(
        {
            "stage_name": stage_name,
            "reps": reps,
            "iteration_seed": iteration_seed,
            "scenarios": list(scenarios),
            "environment_alignments": [asdict(alignment) for alignment in environment_alignments],
            "execution_policy": asdict(execution_policy),
            "semantic_fingerprint": semantic_fingerprint,
            "schema_version": CACHE_SCHEMA_VERSION,
            "code_version": CODE_VERSION,
        }
    )


def _iteration_seed(base_seed: int, iteration_index: int) -> int:
    return base_seed + iteration_index


def _derive_seed(base_seed: int, *parts: Any) -> int:
    payload = _fingerprint([base_seed, *parts])
    return int(payload[:8], 16)


def _environment_alignment_from_json(payload: dict[str, Any]) -> EnvironmentAlignment:
    return EnvironmentAlignment(
        family=EnvironmentFamily(
            raters=payload["family"]["raters"],
            weeks=payload["family"]["weeks"],
            specialty_concentration=payload["family"]["specialty_concentration"],
            contribution_skew=ContributionSkew(**payload["family"]["contribution_skew"]),
        ),
        on_service_probability=payload["on_service_probability"],
        volume_scale=payload["volume_scale"],
        mean_finalized_cases=payload["mean_finalized_cases"],
        mean_selected_cases=payload["mean_selected_cases"],
        alignment_loss=payload["alignment_loss"],
    )


def _setting_from_dict(payload: dict[str, Any]) -> HyperparameterSetting:
    return HyperparameterSetting(**{key: int(value) for key, value in payload.items()})


def _detect_default_worker_count() -> int:
    physical = _detect_physical_core_count()
    logical = os.cpu_count() or 1
    return max(physical or logical, 1)


def _detect_physical_core_count() -> int | None:
    try:
        if platform.system() == "Darwin":
            output = subprocess.check_output(["sysctl", "-n", "hw.physicalcpu"], text=True).strip()
            return int(output)
        if platform.system() == "Linux":
            cpuinfo_path = Path("/proc/cpuinfo")
            if cpuinfo_path.exists():
                physical_pairs: set[tuple[str, str]] = set()
                physical_id = None
                core_id = None
                for line in cpuinfo_path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        if physical_id is not None and core_id is not None:
                            physical_pairs.add((physical_id, core_id))
                        physical_id = None
                        core_id = None
                        continue
                    if line.startswith("physical id"):
                        physical_id = line.split(":", 1)[1].strip()
                    if line.startswith("core id"):
                        core_id = line.split(":", 1)[1].strip()
                if physical_id is not None and core_id is not None:
                    physical_pairs.add((physical_id, core_id))
                if physical_pairs:
                    return len(physical_pairs)
    except Exception:
        return None
    return None


def _default_search_output_dir() -> Path:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    return am.DEFAULT_OUTPUT_ROOT / SEARCH_OUTPUT_DIRNAME / timestamp


def _default_shared_cache_dir(output_dir: Path) -> Path:
    return output_dir.parent / SHARED_CACHE_DIRNAME


def _fingerprint(payload: Any) -> str:
    encoded = json.dumps(_jsonify(payload), sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _git_sha() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            cwd=Path(__file__).resolve().parents[3],
        )
        return result.stdout.strip() or None
    except Exception:
        return None


def _population_sd(values: list[float]) -> float:
    if len(values) <= 1:
        return 0.0
    center = mean(values)
    return (sum((value - center) ** 2 for value in values) / len(values)) ** 0.5


def _iqr(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return _percentile(ordered, 0.75) - _percentile(ordered, 0.25)


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    index = fraction * (len(values) - 1)
    lower = int(index)
    upper = min(lower + 1, len(values) - 1)
    weight = index - lower
    return values[lower] * (1 - weight) + values[upper] * weight


def _jsonify(payload: Any) -> Any:
    if isinstance(payload, tuple):
        return [_jsonify(item) for item in payload]
    if isinstance(payload, list):
        return [_jsonify(item) for item in payload]
    if isinstance(payload, dict):
        return {key: _jsonify(value) for key, value in payload.items()}
    if isinstance(payload, Path):
        return str(payload)
    return payload


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", delete=False, dir=path.parent, encoding="utf-8") as handle:
        handle.write(json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n")
        temp_path = Path(handle.name)
    temp_path.replace(path)


def _report_row(
    *,
    rank: int,
    record: dict[str, Any],
    post_records: list[dict[str, Any]],
    selected_setting_key: str | None,
) -> dict[str, Any]:
    _validate_scored_setting_record(record=record, source="report row")
    aggregated = record["aggregated"]
    lexicographic = record["lexicographic_regret"]
    composite = record["composite_regret"]
    status = "confirmed_frontier" if record["is_pareto_frontier"] else "dropped_after_confirmation"
    primary_metric_names = [
        "worst_subset_specialty_l1_deviation",
        "worst_subset_specialty_max_abs_deviation",
        "worst_planner_load_deviation_max",
        "avg_planner_directed_dyad_repeat_count",
    ]
    candidate_values = tuple(float(aggregated[name]) for name in primary_metric_names)
    dominators: list[str] = []
    for other in post_records:
        _validate_scored_setting_record(record=other, source="report row comparison")
        if other["setting_key"] == record["setting_key"]:
            continue
        other_aggregated = other["aggregated"]
        other_values = tuple(float(other_aggregated[name]) for name in primary_metric_names)
        if _dominates(other_values, candidate_values):
            dominators.append(other["setting_key"])
    setting = record["setting"]
    decoded_weights = record.get("decoded_weights") or _setting_from_dict(setting).report_payload(
        tau=DEFAULT_LOGRATIO_TAU
    )
    return {
        "rank": rank,
        "setting_key": record["setting_key"],
        "status": status,
        "selected": record["setting_key"] == selected_setting_key,
        "setting": setting,
        "decoded_weights": decoded_weights,
        "frontier": bool(record["is_pareto_frontier"]),
        "composite_regret_worst_case": float(composite["worst_case"]),
        "composite_regret_average": float(composite["average"]),
        "lexicographic_regret_subset_specialty_l1": float(
            lexicographic["subset_specialty_l1_deviation"]
        ),
        "lexicographic_regret_subset_specialty_max_abs": float(
            lexicographic["subset_specialty_max_abs_deviation"]
        ),
        "lexicographic_regret_subset_anes_a_rater_l1": float(
            lexicographic["subset_anes_a_rater_l1_deviation"]
        ),
        "lexicographic_regret_planner_load_max": float(lexicographic["planner_load_deviation_max"]),
        "lexicographic_regret_directed_dyad": float(
            lexicographic["planner_directed_dyad_repeat_count"]
        ),
        "lexicographic_regret_reciprocal_dyad_max": float(
            lexicographic["planner_reciprocal_dyad_penalty_max"]
        ),
        "lexicographic_regret_abs_target_subset_fraction_gap": float(
            lexicographic["target_subset_fraction_gap"]
        ),
        "aggregated_worst_subset_specialty_l1": float(
            aggregated["worst_subset_specialty_l1_deviation"]
        ),
        "aggregated_worst_subset_specialty_max_abs": float(
            aggregated["worst_subset_specialty_max_abs_deviation"]
        ),
        "aggregated_worst_subset_anes_a_rater_l1": float(
            aggregated["worst_subset_anes_a_rater_l1_deviation"]
        ),
        "aggregated_worst_planner_load_max": float(aggregated["worst_planner_load_deviation_max"]),
        "aggregated_avg_directed_dyad_repeat_count": float(
            aggregated["avg_planner_directed_dyad_repeat_count"]
        ),
        "aggregated_worst_planner_reciprocal_dyad_max": float(
            aggregated["worst_planner_reciprocal_dyad_penalty_max"]
        ),
        "aggregated_avg_abs_target_subset_fraction_gap": float(
            aggregated["avg_abs_target_subset_fraction_gap"]
        ),
        "dominators_after_100_rep_confirmation": dominators,
    }


def _write_report_csv(*, csv_path: Path, rows: list[dict[str, Any]]) -> None:
    fieldnames = [
        "rank",
        "setting_key",
        "status",
        *[f"{term}_active" for term in HYPERPARAMETER_TERM_ORDER],
        *[f"{term}_bucket" for term in HYPERPARAMETER_TERM_ORDER],
        *[f"decoded_{term}_weight" for term in HYPERPARAMETER_TERM_ORDER],
        "frontier",
        "composite_regret_worst_case",
        "composite_regret_average",
        "lexicographic_regret_subset_specialty_l1",
        "lexicographic_regret_subset_specialty_max_abs",
        "lexicographic_regret_subset_anes_a_rater_l1",
        "lexicographic_regret_planner_load_max",
        "lexicographic_regret_directed_dyad",
        "lexicographic_regret_reciprocal_dyad_max",
        "lexicographic_regret_abs_target_subset_fraction_gap",
        "aggregated_worst_subset_specialty_l1",
        "aggregated_worst_subset_specialty_max_abs",
        "aggregated_worst_subset_anes_a_rater_l1",
        "aggregated_worst_planner_load_max",
        "aggregated_avg_directed_dyad_repeat_count",
        "aggregated_worst_planner_reciprocal_dyad_max",
        "aggregated_avg_abs_target_subset_fraction_gap",
        "dominators_after_100_rep_confirmation",
    ]
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            decoded_weights = row["decoded_weights"]
            writer.writerow(
                {
                    "rank": row["rank"],
                    "setting_key": row["setting_key"],
                    "status": row["status"],
                    **{
                        f"{term}_active": decoded_weights[f"{term}_active"]
                        for term in HYPERPARAMETER_TERM_ORDER
                    },
                    **{
                        f"{term}_bucket": decoded_weights[f"{term}_bucket"]
                        for term in HYPERPARAMETER_TERM_ORDER
                    },
                    **{
                        f"decoded_{term}_weight": f"{decoded_weights[f'decoded_{term}_weight']:.6f}"
                        for term in HYPERPARAMETER_TERM_ORDER
                    },
                    "frontier": row["frontier"],
                    "composite_regret_worst_case": f"{row['composite_regret_worst_case']:.6f}",
                    "composite_regret_average": f"{row['composite_regret_average']:.6f}",
                    "lexicographic_regret_subset_specialty_l1": (
                        f"{row['lexicographic_regret_subset_specialty_l1']:.6f}"
                    ),
                    "lexicographic_regret_subset_specialty_max_abs": (
                        f"{row['lexicographic_regret_subset_specialty_max_abs']:.6f}"
                    ),
                    "lexicographic_regret_subset_anes_a_rater_l1": (
                        f"{row['lexicographic_regret_subset_anes_a_rater_l1']:.6f}"
                    ),
                    "lexicographic_regret_planner_load_max": (
                        f"{row['lexicographic_regret_planner_load_max']:.6f}"
                    ),
                    "lexicographic_regret_directed_dyad": (
                        f"{row['lexicographic_regret_directed_dyad']:.6f}"
                    ),
                    "lexicographic_regret_reciprocal_dyad_max": (
                        f"{row['lexicographic_regret_reciprocal_dyad_max']:.6f}"
                    ),
                    "lexicographic_regret_abs_target_subset_fraction_gap": (
                        f"{row['lexicographic_regret_abs_target_subset_fraction_gap']:.6f}"
                    ),
                    "aggregated_worst_subset_specialty_l1": (
                        f"{row['aggregated_worst_subset_specialty_l1']:.3f}"
                    ),
                    "aggregated_worst_subset_specialty_max_abs": (
                        f"{row['aggregated_worst_subset_specialty_max_abs']:.3f}"
                    ),
                    "aggregated_worst_subset_anes_a_rater_l1": (
                        f"{row['aggregated_worst_subset_anes_a_rater_l1']:.3f}"
                    ),
                    "aggregated_worst_planner_load_max": (
                        f"{row['aggregated_worst_planner_load_max']:.3f}"
                    ),
                    "aggregated_avg_directed_dyad_repeat_count": (
                        f"{row['aggregated_avg_directed_dyad_repeat_count']:.3f}"
                    ),
                    "aggregated_worst_planner_reciprocal_dyad_max": (
                        f"{row['aggregated_worst_planner_reciprocal_dyad_max']:.3f}"
                    ),
                    "aggregated_avg_abs_target_subset_fraction_gap": (
                        f"{row['aggregated_avg_abs_target_subset_fraction_gap']:.4f}"
                    ),
                    "dominators_after_100_rep_confirmation": ";".join(
                        row["dominators_after_100_rep_confirmation"]
                    ),
                }
            )


def _build_report_table(*, rows: list[dict[str, Any]]) -> str:
    lines = [
        "# Final Confirmation Candidates",
        "",
        "These are the candidates that entered the 100-rep final confirmation stage.",
        "",
        "| Rank | Setting | Decoded weights | Status | Composite regret worst-case | "
        "Composite regret average | Worst specialty L1 | "
        "Worst specialty max abs | Worst Anes-A L1 | "
        "Worst planner load max | Avg directed dyad repeats | "
        "Worst reciprocal dyad max | Avg abs target gap |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in rows:
        selected_suffix = ", selected" if row["selected"] else ""
        decoded_weights = row["decoded_weights"]
        weight_summary = ", ".join(
            f"{term}={decoded_weights[f'decoded_{term}_weight']:.2f}"
            for term in HYPERPARAMETER_TERM_ORDER
        )
        lines.append(
            f"| {row['rank']} | `{row['setting_key']}` | {weight_summary} | "
            f"{row['status'].replace('_', ' ')}{selected_suffix} | "
            f"{row['composite_regret_worst_case']:.6f} | {row['composite_regret_average']:.6f} | "
            f"{row['aggregated_worst_subset_specialty_l1']:.3f} | "
            f"{row['aggregated_worst_subset_specialty_max_abs']:.3f} | "
            f"{row['aggregated_worst_subset_anes_a_rater_l1']:.3f} | "
            f"{row['aggregated_worst_planner_load_max']:.3f} | "
            f"{row['aggregated_avg_directed_dyad_repeat_count']:.3f} | "
            f"{row['aggregated_worst_planner_reciprocal_dyad_max']:.3f} | "
            f"{row['aggregated_avg_abs_target_subset_fraction_gap']:.4f} |"
        )
    return "\n".join(lines) + "\n"


def _build_report_markdown(
    *,
    run_dir: Path,
    manifest: dict[str, Any],
    summary: dict[str, Any],
    final_confirmation: dict[str, Any],
    round_summaries: list[dict[str, Any]],
    rows: list[dict[str, Any]],
) -> str:
    selected = next((row for row in rows if row["selected"]), None)
    dropped = [row for row in rows if row["status"] == "dropped_after_confirmation"]
    round_growth_lines = [
        (
            f"- round {round_summary['round_index']}: "
            f"frontier_growth={round_summary['frontier_growth']:.4f}, "
            "lexicographic_relative_improvement="
            f"{round_summary['lexicographic_relative_improvement']:.4f}, "
            "composite_relative_improvement="
            f"{round_summary['composite_relative_improvement']:.4f}, "
            f"stopped={round_summary['stopped']}"
        )
        for round_summary in round_summaries
    ]
    composite_lines = [
        f"- `{row['setting_key']}`: {row['composite_regret_worst_case']:.6f}" for row in rows
    ]
    dropped_lines = []
    for row in dropped:
        dominators = row["dominators_after_100_rep_confirmation"]
        if dominators:
            formatted_dominators = ", ".join(f"`{key}`" for key in dominators)
            dropped_lines.append(
                f"- `{row['setting_key']}` was dominated after confirmation by "
                f"{formatted_dominators}."
            )
        else:
            dropped_lines.append(f"- `{row['setting_key']}` dropped after confirmation.")
    config = manifest["config"]
    executive_summary = (
        f"The search completed with `{summary['evaluated_settings_count']}` evaluated settings and "
        f"`{final_confirmation['frontier_count']}` confirmed frontier members "
        "in the 100-rep final confirmation stage. "
        f"The selected production candidate is `{selected['setting_key']}`."
        if selected
        else (
            f"The search completed with `{summary['evaluated_settings_count']}` evaluated settings."
        )
    )
    return (
        "\n".join(
            [
                "# Hyperparameter Search Final Confirmation Report",
                "",
                f"Run directory: `{run_dir}`",
                "",
                "## Executive summary",
                "",
                executive_summary,
                "",
                "## Selection rationale",
                "",
                "The implemented ranking rule is:",
                "",
                "1. keep feasible Pareto-frontier settings",
                "2. rank by worst-case lexicographic regret",
                "3. use worst-case composite regret as a secondary sanity check",
                (
                    "4. prefer fewer active terms, then smaller active-bucket norm, "
                    "then stable lexical order"
                ),
                "",
                "Lexicographic regret priority order:",
                "",
                "1. subset specialty L1 deviation",
                "2. subset specialty max absolute deviation",
                "3. Anes-A proportionality L1 deviation",
                "4. planner load max deviation",
                "5. directed dyad repeat count",
                "6. reciprocal dyad penalty max",
                "7. absolute target subset-fraction gap",
                "",
                (
                    f"`{selected['setting_key']}` wins because it remains on "
                    "the confirmed frontier, has the best lexicographic regret "
                    "ordering among the confirmed settings, and has "
                    "worst-case composite regret "
                    f"`{selected['composite_regret_worst_case']:.6f}`, which "
                    "the implemented ranking uses as a secondary sanity check."
                )
                if selected
                else "",
                "",
                "## Dropped after confirmation",
                "",
                "These settings were in the low-fidelity shortlist but were "
                "no longer Pareto-nondominated after the 100-rep rerun.",
                "",
                *dropped_lines,
                "",
                "## Composite regret values",
                "",
                *composite_lines,
                "",
                "## Refinement diagnostics",
                "",
                *round_growth_lines,
                "",
                "The search stops early only if all three are true:",
                "",
                f"- frontier growth `< {config['frontier_growth_stop_threshold']:.2f}`",
                "- lexicographic relative improvement `< "
                f"{config['lexicographic_improvement_stop_threshold']:.2f}`",
                "- composite relative improvement `< "
                f"{config['composite_improvement_stop_threshold']:.2f}`",
            ]
        ).strip()
        + "\n"
    )


__all__ = [
    "ContributionSkew",
    "DEFAULT_PRIMARY_OBJECTIVES",
    "ExecutionBackend",
    "ExecutionConfig",
    "EnvironmentAlignment",
    "EnvironmentCell",
    "EnvironmentFamily",
    "EnvironmentGridSpec",
    "GRID_VERSION",
    "HyperparameterSearchConfig",
    "HyperparameterSetting",
    "SEARCH_OUTPUT_DIRNAME",
    "SearchPlan",
    "align_environment_families",
    "build_search_plan",
    "build_environment_families",
    "build_setting_record",
    "export_hyperparameter_search_diagnostics",
    "export_hyperparameter_search_reports",
    "generate_neighbor_settings",
    "pareto_frontier",
    "resolve_execution_config",
    "run_hyperparameter_search",
    "shortlist_frontier_settings",
    "sobol_integer_settings",
    "sobol_sampled_settings",
    "_alignment_loss",
]
