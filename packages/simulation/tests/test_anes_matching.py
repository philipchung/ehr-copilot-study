from __future__ import annotations

import csv
import json
import multiprocessing as mp
import pickle
import time
from collections import Counter
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from random import Random
from uuid import uuid4

import pytest
import simulation._cache_utils as cu
import simulation.anes_matching as am
from simulation.anes_matching import (
    _IN_MEMORY_TRAJECTORY_CACHE,
    TRAJECTORY_CACHE_SCHEMA_VERSION,
    TRAJECTORY_SEED_POLICY_VERSION,
    SimulationConfig,
    SimulationSubsetSelectionState,
    SyntheticCase,
    SyntheticRater,
    _build_scenario_run_trajectory,
    _generate_raters,
    _sample_dirichlet_weights,
    _sample_specialty_for_rater,
    _simulate_scenario_run,
    _template_specialty_weights,
    config_for_study_weeks,
    default_scenarios,
    run_anes_matching_study,
    scenarios_for_study_weeks,
)
from study_app.models import CaseStatus
from study_app.services.selection import compute_subset_decision
from study_app.specialties import SURGICAL_SPECIALTY_VALUES


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _balanced_for_config(config: SimulationConfig):
    return replace(
        default_scenarios()["balanced"],
        name=f"balanced_{config.block_count}wk_custom",
        preset_weeks=config.block_count,
        rater_frontload_start_block=1,
        rater_frontload_end_block=max(1, min(config.block_count, 1)),
        specialty_frontload_peak_end_block=max(0, min(config.block_count - 1, 1)),
        specialty_frontload_decay_end_block=config.block_count,
    )


def _trajectory_cache_worker(
    *,
    trajectory_cache_dir: str,
    barrier,
    config: SimulationConfig,
    scenario_name: str,
    weeks: int,
    seed: int,
    count_path: str,
) -> None:
    am._IN_MEMORY_TRAJECTORY_CACHE.clear()
    original = am._build_scenario_run_trajectory

    def wrapped_build(*args, **kwargs):
        Path(count_path).parent.mkdir(parents=True, exist_ok=True)
        with Path(count_path).open("a", encoding="utf-8") as handle:
            handle.write("build\n")
        time.sleep(0.2)
        return original(*args, **kwargs)

    am._build_scenario_run_trajectory = wrapped_build
    scenario = am.scenarios_for_study_weeks(weeks=weeks)[scenario_name]
    barrier.wait()
    am._load_or_build_scenario_run_trajectory(
        scenario=scenario,
        seed=seed,
        config=config,
        trajectory_cache_dir=Path(trajectory_cache_dir),
    )


def test_generate_raters_respects_generalist_and_specialist_mix() -> None:
    config = SimulationConfig(rater_count=20, block_count=4)

    raters = _generate_raters(rng=Random(17), config=config)

    counts = Counter(rater.profile for rater in raters)
    assert counts == {
        "generalist": 10,
        "stable_specialist": 5,
        "rotating_specialist": 5,
    }


def test_study_week_presets_define_4wk_6wk_and_8wk_runs() -> None:
    config_4wk = config_for_study_weeks(weeks=4)
    config_6wk = config_for_study_weeks(weeks=6)
    config_8wk = config_for_study_weeks(weeks=8)
    scenarios_4wk = scenarios_for_study_weeks(weeks=4)
    scenarios_6wk = scenarios_for_study_weeks(weeks=6)
    scenarios_8wk = scenarios_for_study_weeks(weeks=8)

    assert config_4wk.block_count == 4
    assert config_4wk.rater_count == 30
    assert config_4wk.component_1_goal_cases == 250
    assert config_4wk.component_4_goal_cases == 60
    assert config_4wk.on_service_probability == pytest.approx(1.0)

    assert config_6wk.block_count == 6
    assert config_6wk.rater_count == 30
    assert config_6wk.component_1_goal_cases == 250
    assert config_6wk.component_4_goal_cases == 60
    assert config_6wk.on_service_probability == pytest.approx(0.61)

    assert config_8wk.block_count == 8
    assert config_8wk.rater_count == 30
    assert config_8wk.component_1_goal_cases == 250
    assert config_8wk.component_4_goal_cases == 60
    assert config_8wk.on_service_probability == pytest.approx(0.46)

    with pytest.raises(ValueError, match="Unsupported study duration: 5 weeks"):
        config_for_study_weeks(weeks=5)
    with pytest.raises(ValueError, match="Unsupported study duration: 5 weeks"):
        scenarios_for_study_weeks(weeks=5)

    assert set(scenarios_4wk) == {
        "balanced",
        "rater_frontload",
        "specialty_frontload",
        "correlated_skew",
        "dropout_only",
        "onboard_only",
        "dropout_plus_onboarding",
    }
    assert set(scenarios_6wk) == {
        "balanced",
        "rater_frontload",
        "specialty_frontload",
        "correlated_skew",
        "dropout_only",
        "onboard_only",
        "dropout_plus_onboarding",
    }
    assert set(scenarios_8wk) == {
        "balanced",
        "rater_frontload",
        "specialty_frontload",
        "correlated_skew",
        "dropout_only",
        "onboard_only",
        "dropout_plus_onboarding",
    }
    assert scenarios_4wk["balanced"].name == "balanced_4wk"
    assert scenarios_6wk["rater_frontload"].name == "rater_frontload_6wk"
    assert scenarios_8wk["dropout_plus_onboarding"].name == "dropout_plus_onboarding_8wk"


def test_specialist_case_generation_prefers_preferred_specialties() -> None:
    preferred = tuple(SURGICAL_SPECIALTY_VALUES[:2])
    rater = SyntheticRater(
        id=uuid4(),
        username="specialist",
        profile="stable_specialist",
        volume_profile="typical",
        volume_multiplier=1.0,
        preferred_specialties=preferred,
        preferred_specialties_by_block=(preferred,),
    )
    config = SimulationConfig(block_count=1, specialist_preference_share=0.75)
    block_weights = {
        specialty: 1 / len(SURGICAL_SPECIALTY_VALUES)
        for specialty in SURGICAL_SPECIALTY_VALUES
    }

    counts = Counter(
        _sample_specialty_for_rater(
            rng=Random(100 + index),
            rater=rater,
            block_index=0,
            block_weights=block_weights,
            config=config,
        )
        for index in range(400)
    )

    preferred_share = sum(counts[specialty] for specialty in preferred) / 400
    assert preferred_share > 0.60


def test_dirichlet_jitter_changes_mix_but_preserves_support() -> None:
    template = _template_specialty_weights(
        scenario=default_scenarios()["balanced"],
        block_index=0,
        config=SimulationConfig(),
        frontloaded_specialties=(),
    )

    first = _sample_dirichlet_weights(
        rng=Random(17),
        template=template,
        concentration=60.0,
    )
    second = _sample_dirichlet_weights(
        rng=Random(18),
        template=template,
        concentration=60.0,
    )

    assert set(first) == set(template)
    assert set(second) == set(template)
    assert sum(first.values()) == pytest.approx(1.0)
    assert sum(second.values()) == pytest.approx(1.0)
    assert any(abs(first[key] - second[key]) > 1e-6 for key in template)


def test_run_anes_matching_study_writes_expected_outputs(tmp_path: Path) -> None:
    config = SimulationConfig(
        rater_count=6,
        block_count=2,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=25,
    )
    balanced = _balanced_for_config(config)

    outputs = run_anes_matching_study(
        scenarios=[balanced],
        reps=2,
        base_seed=17,
        output_dir=tmp_path,
        write_traces=True,
        config=config,
    )

    manifest = json.loads(outputs["manifest"].read_text(encoding="utf-8"))
    run_summary_rows = _read_csv_rows(outputs["run_summary"])
    decision_trace_rows = _read_csv_rows(outputs["decision_trace"])
    block_trace_rows = _read_csv_rows(outputs["block_trace"])
    scenario_summary_rows = _read_csv_rows(outputs["scenario_summary"])

    assert manifest["repetitions"] == 2
    assert manifest["scenarios"][0]["kind"] == "balanced"
    assert manifest["scenarios"][0]["name"] == balanced.name
    assert manifest["trajectory_cache_schema_version"] == TRAJECTORY_CACHE_SCHEMA_VERSION
    assert manifest["trajectory_seed_policy_version"] == TRAJECTORY_SEED_POLICY_VERSION
    assert manifest["split_trajectory_and_evaluation_randomness"] is True
    assert len(run_summary_rows) == 4
    assert decision_trace_rows
    assert len(block_trace_rows) == 4
    assert scenario_summary_rows
    assert "optimality_panel" not in outputs


def test_simulation_config_rejects_invalid_fraction_sum() -> None:
    with pytest.raises(ValueError, match="must sum to 1.0"):
        SimulationConfig(generalist_fraction=0.6, stable_specialist_fraction=0.3)


def test_simulation_config_rejects_zero_rotation_windows() -> None:
    with pytest.raises(ValueError, match="must be positive"):
        SimulationConfig(rotation_window_blocks=0)


def test_scenario_definition_rejects_turnover_without_delay_options() -> None:
    scenario = replace(
        scenarios_for_study_weeks(weeks=4)["balanced"],
        turnover_mode="dropout_only",
        turnover_fraction=0.1,
        dropout_delay_weeks_options=(),
    )
    with pytest.raises(ValueError, match="dropout_delay_weeks_options"):
        scenario.validate_against(config=config_for_study_weeks(weeks=4))


def test_resolve_scenarios_rejects_mismatched_preset_weeks(tmp_path: Path) -> None:
    config = replace(config_for_study_weeks(weeks=6), rater_count=6, bootstrap_resamples=10)

    with pytest.raises(ValueError, match="defined for 8 weeks"):
        run_anes_matching_study(
            scenarios=[scenarios_for_study_weeks(weeks=8)["balanced"]],
            reps=1,
            base_seed=17,
            output_dir=tmp_path,
            write_traces=False,
            config=config,
        )


def test_run_anes_matching_study_strict_mode_fails_under_target_final_block(tmp_path: Path) -> None:
    config = replace(
        config_for_study_weeks(weeks=4),
        rater_count=4,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=10,
    )

    with pytest.raises(ValueError, match="Run acceptance failed"):
        run_anes_matching_study(
            scenarios=[scenarios_for_study_weeks(weeks=4)["balanced"]],
            reps=1,
            base_seed=17,
            output_dir=tmp_path,
            write_traces=False,
            config=config,
            validation_mode="strict",
        )


def test_run_anes_matching_study_writes_run_status_and_acceptance_artifacts(tmp_path: Path) -> None:
    config = replace(
        config_for_study_weeks(weeks=4),
        rater_count=6,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=10,
    )
    outputs = run_anes_matching_study(
        scenarios=[scenarios_for_study_weeks(weeks=4)["balanced"]],
        reps=2,
        base_seed=17,
        output_dir=tmp_path,
        write_traces=False,
        config=config,
        validation_mode="record_only",
    )

    manifest = json.loads(outputs["manifest"].read_text(encoding="utf-8"))
    run_status = json.loads(outputs["run_status"].read_text(encoding="utf-8"))
    acceptance_rows = _read_csv_rows(outputs["scenario_acceptance"])

    assert manifest["validation_mode"] == "record_only"
    assert manifest["scenario_identity_mode"] == "canonical"
    assert manifest["acceptance_policy"]["target_finalized_cases"] == 250
    assert manifest["reportable_metrics"]
    assert "scenario_acceptance" in outputs
    assert "run_status" in outputs
    assert run_status["validation_mode"] == "record_only"
    assert isinstance(run_status["acceptance_summary"], dict)
    assert acceptance_rows


def test_scenario_summary_rows_excludes_seed_repetition_block_index(tmp_path: Path) -> None:
    config = replace(
        config_for_study_weeks(weeks=4),
        rater_count=6,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=10,
    )
    outputs = run_anes_matching_study(
        scenarios=[scenarios_for_study_weeks(weeks=4)["balanced"]],
        reps=2,
        base_seed=17,
        output_dir=tmp_path,
        write_traces=False,
        config=config,
        validation_mode="record_only",
    )

    metrics = {row["metric"] for row in _read_csv_rows(outputs["scenario_summary"])}
    assert "seed" not in metrics
    assert "repetition" not in metrics
    assert "block_index" not in metrics


def test_order_permuted_is_rejected_by_validation(tmp_path: Path) -> None:
    config = replace(config_for_study_weeks(weeks=4), rater_count=6, bootstrap_resamples=10)
    scenario = replace(scenarios_for_study_weeks(weeks=4)["balanced"], order_permuted=True)

    with pytest.raises(ValueError, match="order_permuted"):
        run_anes_matching_study(
            scenarios=[scenario],
            reps=1,
            base_seed=17,
            output_dir=tmp_path,
            write_traces=False,
            config=config,
        )


def test_same_seed_produces_identical_run_summary_and_acceptance_rows(tmp_path: Path) -> None:
    config = replace(
        config_for_study_weeks(weeks=4),
        rater_count=6,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=10,
    )
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"

    first = run_anes_matching_study(
        scenarios=[scenarios_for_study_weeks(weeks=4)["balanced"]],
        reps=2,
        base_seed=17,
        output_dir=first_dir,
        write_traces=False,
        config=config,
        validation_mode="record_only",
    )
    second = run_anes_matching_study(
        scenarios=[scenarios_for_study_weeks(weeks=4)["balanced"]],
        reps=2,
        base_seed=17,
        output_dir=second_dir,
        write_traces=False,
        config=config,
        validation_mode="record_only",
    )

    assert first["run_summary"].read_text(encoding="utf-8") == second["run_summary"].read_text(
        encoding="utf-8"
    )
    assert first["scenario_acceptance"].read_text(
        encoding="utf-8"
    ) == second["scenario_acceptance"].read_text(encoding="utf-8")


def test_run_anes_matching_study_resolves_string_scenarios_by_kind(tmp_path: Path) -> None:
    config = replace(
        config_for_study_weeks(weeks=8),
        rater_count=6,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=25,
    )

    outputs = run_anes_matching_study(
        scenarios=["balanced", "specialty_frontload"],
        reps=1,
        base_seed=23,
        output_dir=tmp_path,
        write_traces=False,
        config=config,
    )

    manifest = json.loads(outputs["manifest"].read_text(encoding="utf-8"))

    assert {scenario["kind"] for scenario in manifest["scenarios"]} == {
        "balanced",
        "specialty_frontload",
    }


def test_run_anes_matching_study_rejects_implicit_scenarios_for_custom_block_counts() -> None:
    config = SimulationConfig(block_count=2)

    with pytest.raises(
        ValueError,
        match="Implicit scenario resolution requires a supported study duration",
    ):
        run_anes_matching_study(
            scenarios=None,
            reps=1,
            base_seed=23,
            output_dir=None,
            write_traces=False,
            config=config,
            summary_mode="search_fast_path",
            compute_bootstrap_cis=False,
            compute_trace_rows=False,
        )


def test_run_anes_matching_study_rejects_string_scenarios_for_custom_block_counts() -> None:
    config = SimulationConfig(block_count=2)

    with pytest.raises(
        ValueError,
        match="String scenario resolution requires a supported study duration",
    ):
        run_anes_matching_study(
            scenarios=["balanced"],
            reps=1,
            base_seed=23,
            output_dir=None,
            write_traces=False,
            config=config,
            summary_mode="search_fast_path",
            compute_bootstrap_cis=False,
            compute_trace_rows=False,
        )


def test_run_anes_matching_study_defaults_to_configured_week_scenarios(tmp_path: Path) -> None:
    config = replace(
        config_for_study_weeks(weeks=8),
        rater_count=6,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=25,
    )

    outputs = run_anes_matching_study(
        scenarios=None,
        reps=1,
        base_seed=29,
        output_dir=tmp_path,
        write_traces=False,
        config=config,
    )

    manifest = json.loads(outputs["manifest"].read_text(encoding="utf-8"))

    assert {scenario["kind"] for scenario in manifest["scenarios"]} == {
        "balanced",
        "rater_frontload",
        "specialty_frontload",
        "correlated_skew",
        "dropout_only",
        "onboard_only",
        "dropout_plus_onboarding",
    }


def test_search_fast_path_returns_in_memory_summaries_without_artifacts(tmp_path: Path) -> None:
    config = SimulationConfig(
        rater_count=6,
        block_count=2,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=25,
    )
    balanced = _balanced_for_config(config)

    outputs = run_anes_matching_study(
        scenarios=[balanced],
        reps=2,
        base_seed=31,
        output_dir=tmp_path,
        write_traces=False,
        config=config,
        summary_mode="search_fast_path",
        compute_bootstrap_cis=False,
        compute_trace_rows=False,
    )

    assert outputs["summary_mode"] == "search_fast_path"
    assert outputs["compute_bootstrap_cis"] is False
    assert outputs["run_summary_rows"]
    assert outputs["scenario_summary_rows"]
    assert "manifest" not in outputs
    assert "run_summary" not in outputs
    assert outputs["scenario_summary_rows"][0]["mean_ci_lower"] is None
    assert outputs["scenario_summary_rows"][0]["sd"] >= 0.0
    assert outputs["scenario_summary_rows"][0]["se"] >= 0.0


def test_search_fast_path_matches_full_artifact_means(tmp_path: Path) -> None:
    config = SimulationConfig(
        rater_count=6,
        block_count=2,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=25,
    )
    balanced = _balanced_for_config(config)

    full_outputs = run_anes_matching_study(
        scenarios=[balanced],
        reps=2,
        base_seed=37,
        output_dir=tmp_path / "full",
        write_traces=False,
        config=config,
        compute_bootstrap_cis=False,
    )
    fast_outputs = run_anes_matching_study(
        scenarios=[balanced],
        reps=2,
        base_seed=37,
        output_dir=tmp_path / "fast",
        write_traces=False,
        config=config,
        summary_mode="search_fast_path",
        compute_bootstrap_cis=False,
        compute_trace_rows=False,
    )

    assert full_outputs["run_summary_rows"] == fast_outputs["run_summary_rows"]
    assert full_outputs["scenario_summary_rows"] == fast_outputs["scenario_summary_rows"]


def test_search_fast_path_trajectory_cache_matches_uncached_outputs(tmp_path: Path) -> None:
    config = SimulationConfig(
        rater_count=6,
        block_count=2,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=25,
    )
    balanced = _balanced_for_config(config)
    trajectory_cache_dir = tmp_path / "trajectory_cache"

    uncached_outputs = run_anes_matching_study(
        scenarios=[balanced],
        reps=2,
        base_seed=41,
        output_dir=tmp_path / "uncached",
        write_traces=False,
        config=config,
        summary_mode="search_fast_path",
        compute_bootstrap_cis=False,
        compute_trace_rows=False,
    )
    cached_outputs = run_anes_matching_study(
        scenarios=[balanced],
        reps=2,
        base_seed=41,
        output_dir=tmp_path / "cached",
        write_traces=False,
        config=config,
        summary_mode="search_fast_path",
        compute_bootstrap_cis=False,
        compute_trace_rows=False,
        trajectory_cache_dir=trajectory_cache_dir,
    )

    assert trajectory_cache_dir.exists()
    assert list(trajectory_cache_dir.glob("*.pkl"))
    assert uncached_outputs["run_summary_rows"] == cached_outputs["run_summary_rows"]
    assert uncached_outputs["scenario_summary_rows"] == cached_outputs["scenario_summary_rows"]


def test_simulate_scenario_run_reuses_trajectory_cache_across_evaluation_seeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = SimulationConfig(
        rater_count=6,
        block_count=2,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=25,
    )
    scenario = _balanced_for_config(config)
    trajectory_cache_dir = tmp_path / "trajectory_cache"
    _IN_MEMORY_TRAJECTORY_CACHE.clear()
    build_calls = 0
    original = _build_scenario_run_trajectory

    def wrapped_build(*args, **kwargs):
        nonlocal build_calls
        build_calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr("simulation.anes_matching._build_scenario_run_trajectory", wrapped_build)

    first = _simulate_scenario_run(
        scenario=scenario,
        repetition=0,
        trajectory_seed=101,
        evaluation_seed=201,
        config=config,
        subset_selection_weights=None,
        planner_scoring_weights=None,
        compute_trace_rows=False,
        trajectory_cache_dir=trajectory_cache_dir,
    )
    second = _simulate_scenario_run(
        scenario=scenario,
        repetition=0,
        trajectory_seed=101,
        evaluation_seed=202,
        config=config,
        subset_selection_weights=None,
        planner_scoring_weights=None,
        compute_trace_rows=False,
        trajectory_cache_dir=trajectory_cache_dir,
    )

    assert build_calls == 1
    assert len(list(trajectory_cache_dir.glob("*.pkl"))) == 1
    assert first["run_summary"][0]["seed"] == 201
    assert second["run_summary"][0]["seed"] == 202
    cache_path = next(trajectory_cache_dir.glob("*.pkl"))
    with cache_path.open("rb") as handle:
        payload = pickle.load(handle)
    assert payload["schema_version"] == TRAJECTORY_CACHE_SCHEMA_VERSION
    assert payload["seed_policy_version"] == TRAJECTORY_SEED_POLICY_VERSION
    assert payload["runtime_fingerprint"] == am._trajectory_cache_runtime_fingerprint()
    assert payload["trajectory"] == _IN_MEMORY_TRAJECTORY_CACHE[payload["cache_key"]].trajectory


def test_trajectory_cache_rebuilds_when_runtime_fingerprint_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = SimulationConfig(
        rater_count=6,
        block_count=2,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=25,
    )
    scenario = _balanced_for_config(config)
    trajectory_cache_dir = tmp_path / "trajectory_cache"
    cache_key = am._trajectory_cache_key(scenario=scenario, seed=101, config=config)
    trajectory_path = am._trajectory_cache_path(
        trajectory_cache_dir=trajectory_cache_dir,
        cache_key=cache_key,
    )
    trajectory_path.parent.mkdir(parents=True, exist_ok=True)
    stale_trajectory = _build_scenario_run_trajectory(
        scenario=scenario,
        seed=101,
        config=config,
    )
    am._write_pickle_atomic(
        trajectory_path,
        {
            "schema_version": TRAJECTORY_CACHE_SCHEMA_VERSION,
            "seed_policy_version": TRAJECTORY_SEED_POLICY_VERSION,
            "cache_key": cache_key,
            "runtime_fingerprint": {"python_version": "0.0.0-stale"},
            "trajectory": stale_trajectory,
        },
    )
    _IN_MEMORY_TRAJECTORY_CACHE.clear()
    build_calls = 0
    original = _build_scenario_run_trajectory

    def wrapped_build(*args, **kwargs):
        nonlocal build_calls
        build_calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr("simulation.anes_matching._build_scenario_run_trajectory", wrapped_build)

    rebuilt = am._load_or_build_scenario_run_trajectory(
        scenario=scenario,
        seed=101,
        config=config,
        trajectory_cache_dir=trajectory_cache_dir,
    )

    assert build_calls == 1
    with trajectory_path.open("rb") as handle:
        payload = pickle.load(handle)
    assert payload["runtime_fingerprint"] == am._trajectory_cache_runtime_fingerprint()
    assert payload["trajectory"] == rebuilt


@pytest.mark.parametrize(
    ("error_type", "message"),
    [
        (ImportError, "stale import"),
        (ModuleNotFoundError, "stale module"),
        (AttributeError, "stale attribute"),
    ],
)
def test_trajectory_cache_rebuilds_when_pickle_load_fails_before_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error_type: type[Exception],
    message: str,
) -> None:
    config = SimulationConfig(
        rater_count=6,
        block_count=2,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=25,
    )
    scenario = _balanced_for_config(config)
    trajectory_cache_dir = tmp_path / "trajectory_cache"
    cache_key = am._trajectory_cache_key(scenario=scenario, seed=101, config=config)
    trajectory_path = am._trajectory_cache_path(
        trajectory_cache_dir=trajectory_cache_dir,
        cache_key=cache_key,
    )
    trajectory_path.parent.mkdir(parents=True, exist_ok=True)
    trajectory_path.write_bytes(b"stale-pickle")
    _IN_MEMORY_TRAJECTORY_CACHE.clear()
    build_calls = 0
    original_build = am._build_scenario_run_trajectory
    original_pickle_load = pickle.load

    def wrapped_build(*args, **kwargs):
        nonlocal build_calls
        build_calls += 1
        return original_build(*args, **kwargs)

    def stale_pickle_load(handle, *args, **kwargs):
        if Path(handle.name) == trajectory_path:
            raise error_type(message)
        return original_pickle_load(handle, *args, **kwargs)

    monkeypatch.setattr("simulation.anes_matching._build_scenario_run_trajectory", wrapped_build)
    monkeypatch.setattr(am.pickle, "load", stale_pickle_load)

    rebuilt = am._load_or_build_scenario_run_trajectory(
        scenario=scenario,
        seed=101,
        config=config,
        trajectory_cache_dir=trajectory_cache_dir,
    )

    assert build_calls == 1
    payload = pickle.loads(trajectory_path.read_bytes())
    assert payload["runtime_fingerprint"] == am._trajectory_cache_runtime_fingerprint()
    assert payload["trajectory"] == rebuilt


def test_trajectory_cache_rewrites_validated_payload_from_warm_memory_cache(
    tmp_path: Path,
) -> None:
    config = SimulationConfig(
        rater_count=6,
        block_count=2,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=25,
    )
    scenario = _balanced_for_config(config)
    trajectory_cache_dir = tmp_path / "trajectory_cache"
    cache_key = am._trajectory_cache_key(scenario=scenario, seed=101, config=config)
    trajectory_path = am._trajectory_cache_path(
        trajectory_cache_dir=trajectory_cache_dir,
        cache_key=cache_key,
    )
    _IN_MEMORY_TRAJECTORY_CACHE.clear()

    first = am._load_or_build_scenario_run_trajectory(
        scenario=scenario,
        seed=101,
        config=config,
        trajectory_cache_dir=trajectory_cache_dir,
    )
    trajectory_path.unlink()

    second = am._load_or_build_scenario_run_trajectory(
        scenario=scenario,
        seed=101,
        config=config,
        trajectory_cache_dir=trajectory_cache_dir,
    )

    assert first == second
    with trajectory_path.open("rb") as handle:
        payload = pickle.load(handle)
    assert payload["runtime_fingerprint"] == am._trajectory_cache_runtime_fingerprint()
    assert payload["trajectory"] == second


def test_trajectory_cache_rebuilds_when_warm_memory_runtime_fingerprint_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = SimulationConfig(
        rater_count=6,
        block_count=2,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=25,
    )
    scenario = _balanced_for_config(config)
    trajectory_cache_dir = tmp_path / "trajectory_cache"
    cache_key = am._trajectory_cache_key(scenario=scenario, seed=101, config=config)
    trajectory_path = am._trajectory_cache_path(
        trajectory_cache_dir=trajectory_cache_dir,
        cache_key=cache_key,
    )
    _IN_MEMORY_TRAJECTORY_CACHE.clear()

    first = am._load_or_build_scenario_run_trajectory(
        scenario=scenario,
        seed=101,
        config=config,
        trajectory_cache_dir=trajectory_cache_dir,
    )
    trajectory_path.unlink()

    build_calls = 0
    original_build = am._build_scenario_run_trajectory

    def wrapped_build(*args, **kwargs):
        nonlocal build_calls
        build_calls += 1
        return original_build(*args, **kwargs)

    monkeypatch.setattr(
        "simulation.anes_matching._trajectory_cache_runtime_fingerprint",
        lambda: {"runtime": "drifted"},
    )
    monkeypatch.setattr("simulation.anes_matching._build_scenario_run_trajectory", wrapped_build)

    second = am._load_or_build_scenario_run_trajectory(
        scenario=scenario,
        seed=101,
        config=config,
        trajectory_cache_dir=trajectory_cache_dir,
    )

    assert first == second
    assert build_calls == 1
    payload = pickle.loads(trajectory_path.read_bytes())
    assert payload["runtime_fingerprint"] == {"runtime": "drifted"}
    assert payload["trajectory"] == second
    assert _IN_MEMORY_TRAJECTORY_CACHE[cache_key].runtime_fingerprint == {"runtime": "drifted"}


def test_trajectory_cache_deduplicates_builds_across_processes(tmp_path: Path) -> None:
    config = SimulationConfig(
        rater_count=6,
        block_count=2,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=25,
    )
    scenario_name = "balanced"
    trajectory_cache_dir = tmp_path / "trajectory_cache"
    count_path = tmp_path / "build_count.log"
    _IN_MEMORY_TRAJECTORY_CACHE.clear()
    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(2)
    processes = [
        ctx.Process(
            target=_trajectory_cache_worker,
            kwargs={
                "trajectory_cache_dir": str(trajectory_cache_dir),
                "barrier": barrier,
                "config": config,
                "scenario_name": scenario_name,
                "weeks": 6,
                "seed": 101,
                "count_path": str(count_path),
            },
        )
        for _ in range(2)
    ]

    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=10)

    assert all(process.exitcode == 0 for process in processes)
    assert count_path.read_text(encoding="utf-8").splitlines() == ["build"]
    assert len(list(trajectory_cache_dir.glob("*.pkl"))) == 1


def test_trajectory_cache_recovers_from_stale_lock(tmp_path: Path) -> None:
    config = SimulationConfig(
        rater_count=6,
        block_count=2,
        max_a_cases_per_block_per_rater=1,
        bootstrap_resamples=25,
    )
    scenario = _balanced_for_config(config)
    trajectory_cache_dir = tmp_path / "trajectory_cache"
    cache_key = am._trajectory_cache_key(scenario=scenario, seed=101, config=config)
    trajectory_path = am._trajectory_cache_path(
        trajectory_cache_dir=trajectory_cache_dir,
        cache_key=cache_key,
    )
    lock_path = am._trajectory_cache_lock_path(trajectory_path=trajectory_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(
        json.dumps(
            {
                "host": cu._current_host_id(),
                "pid": 999999,
                "owner_token": "dead-owner",
                "created_at": time.time(),
            }
        ),
        encoding="utf-8",
    )
    _IN_MEMORY_TRAJECTORY_CACHE.clear()

    trajectory = am._load_or_build_scenario_run_trajectory(
        scenario=scenario,
        seed=101,
        config=config,
        trajectory_cache_dir=trajectory_cache_dir,
    )

    assert trajectory.block_ids
    assert trajectory_path.exists()
    assert not lock_path.exists()


def test_correlated_skew_increases_specialty_concentration_for_prolific_raters() -> None:
    config = SimulationConfig(rater_count=30, block_count=6)
    scenario = scenarios_for_study_weeks(weeks=6)["correlated_skew"]

    raters = _generate_raters(rng=Random(17), config=config, scenario=scenario)

    prolific = [
        rater.specialty_preference_share
        for rater in raters
        if rater.profile != "generalist" and rater.volume_profile == "prolific"
    ]
    low = [
        rater.specialty_preference_share
        for rater in raters
        if rater.profile != "generalist" and rater.volume_profile == "low"
    ]

    assert prolific
    assert low
    assert sum(prolific) / len(prolific) > sum(low) / len(low)


def test_onboard_only_assigns_both_a_only_and_full_study_delays() -> None:
    config = SimulationConfig(rater_count=30, block_count=8)
    scenario = scenarios_for_study_weeks(weeks=8)["onboard_only"]

    raters = _generate_raters(rng=Random(23), config=config, scenario=scenario)

    assert any(
        rater.full_study_active_from_block == 1 and rater.anes_a_active_from_block > 1
        for rater in raters
    )
    assert any(rater.full_study_active_from_block > 1 for rater in raters)


def test_dropout_only_removes_raters_after_cutoff_from_cases_and_reviewer_pool() -> None:
    config = SimulationConfig(rater_count=30, block_count=6)
    scenario = scenarios_for_study_weeks(weeks=6)["dropout_only"]
    trajectory = _build_scenario_run_trajectory(scenario=scenario, seed=31, config=config)
    _, raters, cases_by_block = trajectory.instantiate()
    dropped = [rater for rater in raters if rater.active_through_block is not None]

    assert dropped
    for rater in dropped:
        for block_number in range(rater.active_through_block + 1, config.block_count + 1):
            assert rater not in am._active_reviewer_raters(raters=raters, block_number=block_number)
            assert all(
                case.anes_a_user_id != rater.id for case in cases_by_block[block_number - 1]
            )


def test_dropout_plus_onboarding_uses_disjoint_turnover_subsets() -> None:
    config = SimulationConfig(rater_count=30, block_count=8)
    scenario = scenarios_for_study_weeks(weeks=8)["dropout_plus_onboarding"]

    raters = _generate_raters(rng=Random(29), config=config, scenario=scenario)
    dropout_ids = {rater.id for rater in raters if rater.active_through_block is not None}
    onboarding_ids = {
        rater.id
        for rater in raters
        if rater.full_study_active_from_block > 1 or rater.anes_a_active_from_block > 1
    }

    assert dropout_ids
    assert onboarding_ids
    assert dropout_ids.isdisjoint(onboarding_ids)


def test_simulation_subset_state_matches_kernel_logic() -> None:
    def tie_breaker() -> bool:
        return True

    state = SimulationSubsetSelectionState()
    cases = [
        SyntheticCase(
            id=uuid4(),
            public_id_root=index,
            block_id=None,
            accrual_block_id=None,
            anes_a_user_id=uuid4() if index < 3 else shared_rater_id,
            surgical_specialty=SURGICAL_SPECIALTY_VALUES[index % len(SURGICAL_SPECIALTY_VALUES)],
            subset_selected=None,
            procedure_date=date(2030, 3, index + 1),
            index_accrued_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
            status=CaseStatus.CASE_PHASE_1_ACTIVE,
            label=f"case-{index}",
            prior_caregiver_user_ids=tuple(),
        )
        for index, shared_rater_id in zip(
            range(1, 6),
            [uuid4(), uuid4(), uuid4(), uuid4(), uuid4()],
            strict=True,
        )
    ]
    finalized_cases: list[SyntheticCase] = []
    selected_case_ids: set = set()
    for case in cases:
        (
            state_selected,
            state_snapshot,
            tie_occurred,
            force_select_to_meet_quota,
        ) = state.decide_for_candidate(
            candidate_case=case,
            component_1_goal_cases=250,
            component_4_goal_cases=60,
            total_study_specialties=max(len(SURGICAL_SPECIALTY_VALUES), 1),
            tie_breaker=tie_breaker,
            weights=None,
            include_snapshot=True,
        )
        kernel_selected, kernel_snapshot = compute_subset_decision(
            decision_cohort_cases=finalized_cases,
            selected_case_ids=selected_case_ids,
            candidate_case=case,
            component_1_goal_cases=250,
            component_4_goal_cases=60,
            tie_breaker=tie_breaker,
        )
        assert state_selected == kernel_selected
        assert state_snapshot == kernel_snapshot
        assert tie_occurred == kernel_snapshot["tie_occurred"]
        assert force_select_to_meet_quota == kernel_snapshot["force_select_to_meet_quota"]
        finalized_cases.append(case)
        if kernel_selected:
            selected_case_ids.add(case.id)
