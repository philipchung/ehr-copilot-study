from __future__ import annotations

import json
import subprocess
import sys
import time
from dataclasses import asdict, replace

import pytest
import simulation._cache_utils as cu
import simulation.anes_matching as am
from simulation._runtime_fingerprint import runtime_fingerprint
from simulation.hyperparameter_search import (
    CACHE_SCHEMA_VERSION,
    CODE_VERSION,
    DEFAULT_LOGRATIO_TAU,
    ENVIRONMENT_ALIGNMENT_SEED_POLICY_VERSION,
    GRID_VERSION,
    SETTING_EVALUATION_SEED_POLICY_VERSION,
    ContributionSkew,
    EnvironmentAlignment,
    EnvironmentCell,
    EnvironmentFamily,
    EnvironmentGridSpec,
    ExecutionBackend,
    HyperparameterSearchConfig,
    HyperparameterSetting,
    _alignment_loss,
    _build_report_markdown,
    _compute_environment_alignment,
    _compute_execution_fingerprint,
    _compute_setting_record,
    _default_search_output_dir,
    _environment_alignment_cache_key,
    _environment_alignment_fingerprint,
    _environment_alignment_semantic_fingerprint,
    _evaluate_setting_worker,
    _expected_environment_keys,
    _is_key_difficult_environment,
    _load_shared_environment_alignment,
    _load_shared_setting_evaluation,
    _read_or_compute_shared_environment_alignment,
    _read_or_compute_shared_setting_evaluation,
    _recompute_frontier_and_regret,
    _regret_maps,
    _report_row,
    _resolve_max_workers,
    _setting_evaluation_cache_key,
    _setting_evaluation_semantic_fingerprint,
    _shared_cache_path,
    _stage_execution_policy,
    _stage_fingerprint,
    _validate_parent_run_prefix,
    _wait_for_process_pool_results,
    align_environment_families,
    build_search_plan,
    build_setting_record,
    evaluate_settings,
    generate_neighbor_settings,
    pareto_frontier,
    resolve_execution_config,
    run_hyperparameter_search,
    sobol_integer_settings,
    sobol_sampled_settings,
)


def _scenario_key(*, kind: str, weeks: int) -> str:
    del weeks
    return kind


def _environment(
    *,
    family: EnvironmentFamily,
    scenario: str,
    suffix: str,
    specialty_l1: float,
    specialty_max: float,
    rater_l1: float,
    load_max: float,
    dyad_repeats: float,
    reciprocal_dyad_max: float = 0.0,
    target_gap: float = 0.0,
) -> dict[str, object]:
    metric_template = {
        "sd": 0.0,
        "se": 0.0,
        "mean_ci_lower": 0.0,
        "mean_ci_upper": 0.0,
        "simulation_interval_lower": 0.0,
        "simulation_interval_upper": 0.0,
        "repetition_count": 10,
        "ci_width": 0.0,
        "observed_max": 0.0,
    }
    return {
        "environment_key": EnvironmentCell(family=family, scenario_key=scenario).key(),
        "raters": family.raters,
        "weeks": family.weeks,
        "specialty_concentration": family.specialty_concentration,
        "contribution_skew": family.contribution_skew.key(),
        "scenario_kind": scenario,
        "scenario": scenario,
        "subset_specialty_l1_deviation": {**metric_template, "mean": specialty_l1},
        "subset_specialty_max_abs_deviation": {**metric_template, "mean": specialty_max},
        "subset_anes_a_rater_l1_deviation": {**metric_template, "mean": rater_l1},
        "planner_load_deviation_max": {**metric_template, "mean": load_max},
        "planner_directed_dyad_repeat_count": {**metric_template, "mean": dyad_repeats},
        "planner_reciprocal_dyad_penalty_max": {**metric_template, "mean": reciprocal_dyad_max},
        "target_subset_fraction_gap": {**metric_template, "mean": target_gap},
        "planner_specialty_deviation_max": {**metric_template, "mean": 0.0},
        "planner_load_deviation_total": {**metric_template, "mean": 0.0},
        "cumulative_cases_missing_b": {**metric_template, "mean": 0.0, "observed_max": 0.0},
        "cumulative_subset_cases_missing_cd": {**metric_template, "mean": 0.0, "observed_max": 0.0},
        "planner_freshness_violation_count_total": {
            **metric_template,
            "mean": 0.0,
            "observed_max": 0.0,
        },
        "current_subset_cases_with_partial_assignments": {
            **metric_template,
            "mean": 0.0,
            "observed_max": 0.0,
        },
        "planner_open_role_count_total": {**metric_template, "mean": 0.0, "observed_max": 0.0},
        "planner_unassigned_role_count_total": {
            **metric_template,
            "mean": 0.0,
            "observed_max": 0.0,
        },
    }


def _setting(
    *,
    x: tuple[int, int] = (1, 0),
    y: tuple[int, int] = (1, 0),
    z: tuple[int, int] = (1, 0),
    a: tuple[int, int] = (1, 0),
    b: tuple[int, int] = (1, 0),
    c: tuple[int, int] = (1, 0),
    d: tuple[int, int] = (1, 0),
) -> HyperparameterSetting:
    return HyperparameterSetting(
        x_active=x[0],
        x_bucket=x[1],
        y_active=y[0],
        y_bucket=y[1],
        z_active=z[0],
        z_bucket=z[1],
        a_active=a[0],
        a_bucket=a[1],
        b_active=b[0],
        b_bucket=b[1],
        c_active=c[0],
        c_bucket=c[1],
        d_active=d[0],
        d_bucket=d[1],
    ).canonicalized()


def test_key_difficult_environment_accepts_scenario_kind_without_legacy_scenario() -> None:
    family = EnvironmentFamily(30, 4, 0.8, ContributionSkew(40, 40, 20))
    environment = _environment(
        family=family,
        scenario="dropout_only",
        suffix="difficult",
        specialty_l1=1.0,
        specialty_max=0.2,
        rater_l1=2.0,
        load_max=1.0,
        dyad_repeats=0.0,
    )
    environment.pop("scenario")

    assert _is_key_difficult_environment(environment)

    environment["scenario_kind"] = "balanced"
    assert not _is_key_difficult_environment(environment)


def _valid_record(
    *, setting: HyperparameterSetting, family: EnvironmentFamily
) -> dict[str, object]:
    return build_setting_record(
        setting=setting,
        environments=[
            _environment(
                family=family,
                scenario=_scenario_key(kind="balanced", weeks=family.weeks),
                suffix="valid",
                specialty_l1=1.0,
                specialty_max=0.2,
                rater_l1=2.0,
                load_max=1.0,
                dyad_repeats=0.0,
                reciprocal_dyad_max=0.0,
                target_gap=0.0,
            )
        ],
    )


def _setting_cache_payload(
    *,
    cache_key: str,
    semantic_fingerprint: str,
    record: dict[str, object] | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "schema_version": CACHE_SCHEMA_VERSION,
        "code_version": CODE_VERSION,
        "cache_key": cache_key,
        "semantic_fingerprint": semantic_fingerprint,
        "runtime_fingerprint": runtime_fingerprint(),
        "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
    }
    if record is not None:
        payload["record"] = record
    return payload


def _environment_alignment_cache_payload(
    *,
    cache_key: str,
    semantic_fingerprint: str,
    alignment: dict[str, object] | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "schema_version": CACHE_SCHEMA_VERSION,
        "code_version": CODE_VERSION,
        "cache_key": cache_key,
        "semantic_fingerprint": semantic_fingerprint,
        "runtime_fingerprint": runtime_fingerprint(),
        "seed_policy_version": ENVIRONMENT_ALIGNMENT_SEED_POLICY_VERSION,
    }
    if alignment is not None:
        payload["environment_alignment"] = alignment
    return payload


def _scored_record(
    *, setting: HyperparameterSetting, family: EnvironmentFamily
) -> dict[str, object]:
    record = _valid_record(setting=setting, family=family)
    record["is_pareto_frontier"] = True
    record["lexicographic_regret"] = {
        "subset_specialty_l1_deviation": 0.1,
        "subset_specialty_max_abs_deviation": 0.2,
        "subset_anes_a_rater_l1_deviation": 0.3,
        "planner_load_deviation_max": 0.4,
        "planner_directed_dyad_repeat_count": 0.5,
        "planner_reciprocal_dyad_penalty_max": 0.6,
        "target_subset_fraction_gap": 0.7,
    }
    record["composite_regret"] = {"worst_case": 0.25, "average": 0.15}
    return record


def _alignment(*, family: EnvironmentFamily) -> EnvironmentAlignment:
    return EnvironmentAlignment(
        family=family,
        on_service_probability=0.8,
        volume_scale=1.0,
        mean_finalized_cases=250.0,
        mean_selected_cases=60.0,
        alignment_loss=0.0,
    )


def _tiny_search_config(**overrides: object) -> HyperparameterSearchConfig:
    base = HyperparameterSearchConfig(
        sample_count=4,
        initial_reps=1,
        environment_alignment_reps=1,
        final_reps=1,
        shortlist_size=1,
        max_refinement_rounds=1,
        max_workers=1,
        scenarios=("balanced",),
        raters=(25,),
        study_weeks=(4,),
        specialty_concentration_levels=(0.35,),
        contribution_skews=(ContributionSkew(25, 60, 15),),
    )
    return replace(base, **overrides)


def _write_parent_run(
    *,
    run_dir,
    config: HyperparameterSearchConfig,
    sample_count: int,
    sampled_settings,
) -> None:
    plan = build_search_plan(config=replace(config, sample_count=sample_count), output_dir=run_dir)
    manifest = {
        "sobol": {
            "sample_count": sample_count,
            "seed": config.base_seed,
            "sequence_mode": "scrambled_sequential",
        },
        "expansion_compatibility_fingerprint": plan.expansion_compatibility_fingerprint,
        "run_spec_fingerprint": plan.run_spec_fingerprint,
        "shared_cache_dir": str(run_dir / "_cache"),
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (run_dir / "initial_settings.json").write_text(
        json.dumps(
            {
                "count": sample_count,
                "settings": [
                    {
                        "sobol_index": sampled.sobol_index,
                        "seed": sampled.seed,
                        "setting": asdict(sampled.setting),
                        "decoded_weights": sampled.setting.report_payload(tau=config.logratio_tau),
                    }
                    for sampled in sampled_settings[:sample_count]
                ],
            }
        ),
        encoding="utf-8",
    )


def test_sobol_integer_settings_is_deterministic_and_bounded() -> None:
    first = sobol_integer_settings(sample_count=32, seed=42)
    second = sobol_integer_settings(sample_count=32, seed=42)

    assert first == second
    assert first
    assert len({setting.as_tuple() for setting in first}) == len(first)
    assert all(setting.is_valid() for setting in first)
    assert all(
        getattr(setting, f"{term}_bucket") == 0
        for setting in first
        for term in ("x", "y", "z", "a", "b", "c", "d")
        if getattr(setting, f"{term}_active") == 0
    )
    assert all(
        -6 <= getattr(setting, f"{term}_bucket") <= 6
        for setting in first
        for term in ("x", "y", "z", "a", "b", "c", "d")
    )
    assert all(
        pytest.approx(1.0)
        == (
            setting.report_payload()["decoded_x_weight"]
            + setting.report_payload()["decoded_y_weight"]
            + setting.report_payload()["decoded_z_weight"]
        )
        for setting in first
    )
    assert all(
        pytest.approx(1.0)
        == (
            setting.report_payload()["decoded_a_weight"]
            + setting.report_payload()["decoded_b_weight"]
            + setting.report_payload()["decoded_c_weight"]
            + setting.report_payload()["decoded_d_weight"]
        )
        for setting in first
    )


def test_hyperparameter_search_defaults_match_deterministic_plan() -> None:
    config = HyperparameterSearchConfig()

    assert config.sample_count == 1024
    assert config.base_seed == 42
    assert config.max_refinement_rounds == 12
    assert config.frontier_growth_stop_threshold == 0.05
    assert config.lexicographic_improvement_stop_threshold == 0.02
    assert config.composite_improvement_stop_threshold == 0.02
    assert config.max_workers is None
    assert config.study_weeks == (4, 6, 8)
    assert config.specialty_concentration_levels == (0.4, 0.8)
    assert config.scenarios == (
        "balanced",
        "rater_frontload",
        "specialty_frontload",
        "correlated_skew",
        "dropout_only",
        "onboard_only",
        "dropout_plus_onboarding",
    )


def test_resolve_max_workers_treats_non_positive_values_as_auto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "simulation.hyperparameter_search._detect_default_worker_count",
        lambda: 7,
    )

    assert _resolve_max_workers(None) == 7
    assert _resolve_max_workers(0) == 7
    assert _resolve_max_workers(-3) == 7
    assert _resolve_max_workers(4) == 4


def test_environment_grid_spec_reports_36_families_and_252_cells() -> None:
    config = HyperparameterSearchConfig()
    grid = EnvironmentGridSpec(
        raters=config.raters,
        study_weeks=config.study_weeks,
        scenario_kinds=config.scenarios,
        specialty_concentration_levels=config.specialty_concentration_levels,
        contribution_skews=config.contribution_skews,
        grid_version=GRID_VERSION,
    )

    assert grid.family_count == 36
    assert grid.cell_count == 252


def test_run_spec_fingerprint_excludes_worker_count(tmp_path) -> None:
    first = build_search_plan(
        config=_tiny_search_config(max_workers=1), output_dir=tmp_path / "first"
    )
    second = build_search_plan(
        config=_tiny_search_config(max_workers=8), output_dir=tmp_path / "second"
    )

    assert first.run_spec_fingerprint == second.run_spec_fingerprint


def test_execution_fingerprint_changes_with_backend_or_workers(tmp_path) -> None:
    auto_execution = resolve_execution_config(
        config=_tiny_search_config(max_workers=1, execution_backend="auto"),
        output_dir=tmp_path / "auto",
    )
    process_execution = resolve_execution_config(
        config=_tiny_search_config(max_workers=2, execution_backend="process"),
        output_dir=tmp_path / "process",
    )

    assert _compute_execution_fingerprint(
        execution=auto_execution
    ) != _compute_execution_fingerprint(execution=process_execution)


def test_default_search_output_dir_is_unique_for_back_to_back_calls() -> None:
    first = _default_search_output_dir()
    second = _default_search_output_dir()

    assert first != second


def test_sobol_1024_is_prefix_of_2048_for_same_seed() -> None:
    first = sobol_sampled_settings(sample_count=1024, seed=42)
    second = sobol_sampled_settings(sample_count=2048, seed=42)

    assert len(first) == 1024
    assert len(second) == 2048
    assert [sample.setting.as_tuple() for sample in first] == [
        sample.setting.as_tuple() for sample in second[: len(first)]
    ]
    assert [sample.sobol_index for sample in first] == [
        sample.sobol_index for sample in second[: len(first)]
    ]


def test_validate_parent_run_prefix_rejects_mismatched_environment_grid(tmp_path) -> None:
    parent_dir = tmp_path / "parent"
    parent_dir.mkdir()
    current_config = _tiny_search_config(sample_count=8)
    parent_config = _tiny_search_config(sample_count=4, raters=(30,))
    current_settings = sobol_sampled_settings(
        sample_count=8, seed=current_config.base_seed, config=current_config
    )
    _write_parent_run(
        run_dir=parent_dir,
        config=parent_config,
        sample_count=4,
        sampled_settings=current_settings,
    )

    with pytest.raises(ValueError, match="expansion-compatible"):
        _validate_parent_run_prefix(
            parent_run_dir=parent_dir,
            plan=build_search_plan(config=current_config, output_dir=tmp_path / "current"),
            initial_settings=current_settings,
        )


def test_validate_parent_run_prefix_accepts_exact_prefix_expansion(tmp_path) -> None:
    parent_dir = tmp_path / "parent"
    parent_dir.mkdir()
    current_config = _tiny_search_config(sample_count=8)
    current_settings = sobol_sampled_settings(
        sample_count=8, seed=current_config.base_seed, config=current_config
    )
    _write_parent_run(
        run_dir=parent_dir,
        config=current_config,
        sample_count=4,
        sampled_settings=current_settings,
    )

    _validate_parent_run_prefix(
        parent_run_dir=parent_dir,
        plan=build_search_plan(config=current_config, output_dir=tmp_path / "current"),
        initial_settings=current_settings,
    )


def test_validate_parent_run_prefix_rejects_parent_count_mismatch(tmp_path) -> None:
    parent_dir = tmp_path / "parent"
    parent_dir.mkdir()
    current_config = _tiny_search_config(sample_count=8)
    current_settings = sobol_sampled_settings(
        sample_count=8, seed=current_config.base_seed, config=current_config
    )
    _write_parent_run(
        run_dir=parent_dir,
        config=current_config,
        sample_count=4,
        sampled_settings=current_settings,
    )
    parent_initial_path = parent_dir / "initial_settings.json"
    parent_initial = json.loads(parent_initial_path.read_text(encoding="utf-8"))
    parent_initial["count"] = 3
    parent_initial_path.write_text(json.dumps(parent_initial), encoding="utf-8")

    with pytest.raises(ValueError, match="count does not match"):
        _validate_parent_run_prefix(
            parent_run_dir=parent_dir,
            plan=build_search_plan(config=current_config, output_dir=tmp_path / "current"),
            initial_settings=current_settings,
        )


def test_generate_neighbor_settings_returns_unique_plus_minus_one_moves() -> None:
    setting = _setting()

    neighbors = generate_neighbor_settings(
        frontier_settings=[setting],
        known_settings={setting.as_tuple()},
    )

    assert len(neighbors) == 21
    assert all(neighbor.is_valid() for neighbor in neighbors)
    assert all(
        sum(abs(a - b) for a, b in zip(setting.as_tuple(), neighbor.as_tuple(), strict=True)) == 1
        for neighbor in neighbors
    )


def test_pareto_frontier_filters_dominated_records() -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    strong = build_setting_record(
        setting=_setting(
            x=(1, -1),
            y=(1, 3),
            z=(1, 0),
            a=(1, 2),
            b=(1, 1),
            c=(0, 0),
            d=(1, -2),
        ),
        environments=[
            _environment(
                family=family,
                scenario=_scenario_key(kind="balanced", weeks=6),
                suffix="strong",
                specialty_l1=4.0,
                specialty_max=0.7,
                rater_l1=20.0,
                load_max=2.0,
                dyad_repeats=1.0,
            )
        ],
    )
    weak = build_setting_record(
        setting=_setting(
            x=(1, 0),
            y=(1, 0),
            z=(1, 0),
            a=(1, 0),
            b=(1, 0),
            c=(1, 0),
            d=(1, 0),
        ),
        environments=[
            _environment(
                family=family,
                scenario=_scenario_key(kind="balanced", weeks=6),
                suffix="weak",
                specialty_l1=5.0,
                specialty_max=0.8,
                rater_l1=22.0,
                load_max=3.0,
                dyad_repeats=2.0,
            )
        ],
    )

    frontier = pareto_frontier(records=[strong, weak])

    assert [record["setting_key"] for record in frontier] == [strong["setting_key"]]


def test_alignment_loss_penalizes_both_finalized_and_selected_targets() -> None:
    aligned = _alignment_loss(
        mean_finalized_cases=250.0,
        mean_selected_cases=60.0,
        target_finalized_cases=250,
        target_selected_cases=60,
    )
    misaligned = _alignment_loss(
        mean_finalized_cases=240.0,
        mean_selected_cases=54.0,
        target_finalized_cases=250,
        target_selected_cases=60,
    )

    assert aligned == 0.0
    assert misaligned == pytest.approx((10 / 250) + (6 / 60))


def test_build_report_markdown_does_not_claim_selected_setting_has_lowest_composite_regret(
    tmp_path,
) -> None:
    report = _build_report_markdown(
        run_dir=tmp_path,
        manifest={
            "config": {
                "frontier_growth_stop_threshold": 0.05,
                "lexicographic_improvement_stop_threshold": 0.02,
                "composite_improvement_stop_threshold": 0.02,
            }
        },
        summary={"evaluated_settings_count": 2},
        final_confirmation={"frontier_count": 2},
        round_summaries=[],
        rows=[
            {
                "setting_key": "selected",
                "selected": True,
                "status": "confirmed",
                "composite_regret_worst_case": 0.8,
            },
            {
                "setting_key": "other",
                "selected": False,
                "status": "confirmed",
                "composite_regret_worst_case": 0.2,
            },
        ],
    )

    assert "lowest worst-case composite regret" not in report
    assert "secondary sanity check" in report
    assert "`0.800000`" in report


def test_regret_maps_use_reciprocal_dyad_max_and_absolute_target_gap() -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    left = build_setting_record(
        setting=_setting(y=(1, 2), b=(1, 1), d=(1, 0)),
        environments=[
            _environment(
                family=family,
                scenario=_scenario_key(kind="balanced", weeks=6),
                suffix="comparison",
                specialty_l1=4.0,
                specialty_max=0.7,
                rater_l1=18.0,
                load_max=2.0,
                dyad_repeats=0.5,
                reciprocal_dyad_max=3.0,
                target_gap=-0.02,
            )
        ],
    )
    right = build_setting_record(
        setting=_setting(y=(1, 3), b=(1, 2), d=(1, 0)),
        environments=[
            _environment(
                family=family,
                scenario=_scenario_key(kind="balanced", weeks=6),
                suffix="comparison",
                specialty_l1=4.0,
                specialty_max=0.7,
                rater_l1=18.0,
                load_max=2.0,
                dyad_repeats=0.5,
                reciprocal_dyad_max=1.0,
                target_gap=0.01,
            )
        ],
    )

    regrets = _regret_maps(records=[left, right])

    assert (
        regrets[left["setting_key"]]["lexicographic"]["planner_reciprocal_dyad_penalty_max"] == 1.0
    )
    assert (
        regrets[right["setting_key"]]["lexicographic"]["planner_reciprocal_dyad_penalty_max"] == 0.0
    )
    assert regrets[left["setting_key"]]["lexicographic"]["target_subset_fraction_gap"] == 1.0
    assert regrets[right["setting_key"]]["lexicographic"]["target_subset_fraction_gap"] == 0.0


def test_setting_evaluation_cache_key_changes_with_logratio_tau() -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    alignment = EnvironmentAlignment(
        family=family,
        on_service_probability=0.61,
        volume_scale=1.0,
        mean_finalized_cases=250.0,
        mean_selected_cases=60.0,
        alignment_loss=0.0,
    )
    execution_policy = _stage_execution_policy(stage_name="initial")
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))

    low_tau_key = _setting_evaluation_cache_key(
        setting=setting,
        environment_alignments=[alignment],
        scenarios=("balanced",),
        reps=3,
        iteration_seed=42,
        execution_policy=execution_policy,
        logratio_tau=DEFAULT_LOGRATIO_TAU,
    )
    high_tau_key = _setting_evaluation_cache_key(
        setting=setting,
        environment_alignments=[alignment],
        scenarios=("balanced",),
        reps=3,
        iteration_seed=42,
        execution_policy=execution_policy,
        logratio_tau=DEFAULT_LOGRATIO_TAU * 2,
    )

    assert low_tau_key != high_tau_key


def test_shared_setting_evaluation_ignores_mismatched_semantic_fingerprint(tmp_path) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    cache_key = "setting-cache"
    shared_cache_dir = tmp_path / "shared_cache"
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": "stale-fingerprint",
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "record": {"setting_key": "stale"},
            }
        ),
        encoding="utf-8",
    )
    expected_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )
    compute_calls = 0

    def compute_fn():
        nonlocal compute_calls
        compute_calls += 1
        return _valid_record(setting=setting, family=family)

    result = _read_or_compute_shared_setting_evaluation(
        shared_cache_dir=shared_cache_dir,
        cache_key=cache_key,
        compute_fn=compute_fn,
        semantic_fingerprint=expected_fingerprint,
    )

    assert compute_calls == 1
    assert result["setting_key"] == setting.key()
    assert (
        _load_shared_setting_evaluation(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=expected_fingerprint,
        )["setting_key"]
        == setting.key()
    )


def test_shared_setting_evaluation_ignores_mismatched_runtime_fingerprint(tmp_path) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    cache_key = "setting-cache"
    shared_cache_dir = tmp_path / "shared_cache"
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": _setting_evaluation_semantic_fingerprint(
                    logratio_tau=DEFAULT_LOGRATIO_TAU
                ),
                "runtime_fingerprint": "stale-runtime",
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "record": {"setting_key": "stale"},
            }
        ),
        encoding="utf-8",
    )

    result = _read_or_compute_shared_setting_evaluation(
        shared_cache_dir=shared_cache_dir,
        cache_key=cache_key,
        compute_fn=lambda: _valid_record(setting=setting, family=family),
        semantic_fingerprint=_setting_evaluation_semantic_fingerprint(
            logratio_tau=DEFAULT_LOGRATIO_TAU
        ),
    )

    assert result["setting_key"] == setting.key()
    assert json.loads(cache_path.read_text(encoding="utf-8"))["runtime_fingerprint"] == (
        runtime_fingerprint()
    )


def test_shared_setting_evaluation_ignores_structurally_invalid_record(tmp_path) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    cache_key = "setting-cache"
    shared_cache_dir = tmp_path / "shared_cache"
    expected_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )
    invalid_record = _valid_record(setting=setting, family=family)
    invalid_record["environments"][0].pop("planner_reciprocal_dyad_penalty_max")
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": expected_fingerprint,
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "record": invalid_record,
            }
        ),
        encoding="utf-8",
    )
    compute_calls = 0

    def compute_fn():
        nonlocal compute_calls
        compute_calls += 1
        return _valid_record(setting=setting, family=family)

    result = _read_or_compute_shared_setting_evaluation(
        shared_cache_dir=shared_cache_dir,
        cache_key=cache_key,
        compute_fn=compute_fn,
        semantic_fingerprint=expected_fingerprint,
    )

    assert compute_calls == 1
    assert result["setting_key"] == setting.key()
    assert (
        _load_shared_setting_evaluation(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=expected_fingerprint,
        )["setting_key"]
        == setting.key()
    )


def test_shared_setting_evaluation_ignores_empty_environment_record(tmp_path) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    cache_key = "setting-cache"
    shared_cache_dir = tmp_path / "shared_cache"
    expected_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )
    invalid_record = _valid_record(setting=setting, family=family)
    invalid_record["environments"] = []
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": expected_fingerprint,
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "record": invalid_record,
            }
        ),
        encoding="utf-8",
    )

    result = _read_or_compute_shared_setting_evaluation(
        shared_cache_dir=shared_cache_dir,
        cache_key=cache_key,
        compute_fn=lambda: _valid_record(setting=setting, family=family),
        semantic_fingerprint=expected_fingerprint,
        expected_setting_key=setting.key(),
    )

    assert result["setting_key"] == setting.key()
    assert (
        _load_shared_setting_evaluation(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=expected_fingerprint,
            expected_setting_key=setting.key(),
        )["setting_key"]
        == setting.key()
    )


def test_shared_setting_evaluation_ignores_missing_record_envelope(tmp_path) -> None:
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    cache_key = "setting-cache"
    shared_cache_dir = tmp_path / "shared_cache"
    expected_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": expected_fingerprint,
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
            }
        ),
        encoding="utf-8",
    )

    assert (
        _load_shared_setting_evaluation(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=expected_fingerprint,
            expected_setting_key=setting.key(),
        )
        is None
    )


def test_shared_setting_evaluation_ignores_missing_aggregated_record(tmp_path) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    cache_key = "setting-cache"
    shared_cache_dir = tmp_path / "shared_cache"
    expected_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )
    invalid_record = _valid_record(setting=setting, family=family)
    invalid_record.pop("aggregated")
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": expected_fingerprint,
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "record": invalid_record,
            }
        ),
        encoding="utf-8",
    )

    result = _read_or_compute_shared_setting_evaluation(
        shared_cache_dir=shared_cache_dir,
        cache_key=cache_key,
        compute_fn=lambda: _valid_record(setting=setting, family=family),
        semantic_fingerprint=expected_fingerprint,
        expected_setting_key=setting.key(),
    )

    assert result["setting_key"] == setting.key()


def test_shared_setting_evaluation_ignores_missing_setting_record(tmp_path) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    cache_key = "setting-cache"
    shared_cache_dir = tmp_path / "shared_cache"
    expected_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )
    invalid_record = _valid_record(setting=setting, family=family)
    invalid_record.pop("setting")
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": expected_fingerprint,
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "record": invalid_record,
            }
        ),
        encoding="utf-8",
    )

    assert (
        _load_shared_setting_evaluation(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=expected_fingerprint,
            expected_setting_key=setting.key(),
        )
        is None
    )


def test_shared_setting_evaluation_ignores_missing_primary_objective_metric(tmp_path) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    cache_key = "setting-cache"
    shared_cache_dir = tmp_path / "shared_cache"
    expected_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )
    invalid_record = _valid_record(setting=setting, family=family)
    invalid_record["aggregated"].pop("worst_planner_load_deviation_max")
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": expected_fingerprint,
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "record": invalid_record,
            }
        ),
        encoding="utf-8",
    )

    assert (
        _load_shared_setting_evaluation(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=expected_fingerprint,
            expected_setting_key=setting.key(),
        )
        is None
    )


def test_shared_setting_evaluation_ignores_non_bool_is_feasible(tmp_path) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    cache_key = "setting-cache"
    shared_cache_dir = tmp_path / "shared_cache"
    expected_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )
    invalid_record = _valid_record(setting=setting, family=family)
    invalid_record["is_feasible"] = "yes"
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": expected_fingerprint,
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "record": invalid_record,
            }
        ),
        encoding="utf-8",
    )

    assert (
        _load_shared_setting_evaluation(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=expected_fingerprint,
            expected_setting_key=setting.key(),
        )
        is None
    )


def test_shared_setting_evaluation_recovers_from_dead_same_host_lock(tmp_path) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    cache_key = "setting-cache"
    shared_cache_dir = tmp_path / "shared_cache"
    expected_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    lock_path = cache_path.with_suffix(".lock")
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

    result = _read_or_compute_shared_setting_evaluation(
        shared_cache_dir=shared_cache_dir,
        cache_key=cache_key,
        compute_fn=lambda: _valid_record(setting=setting, family=family),
        semantic_fingerprint=expected_fingerprint,
        expected_setting_key=setting.key(),
        expected_environment_keys=_expected_environment_keys(
            environment_alignments=[alignment],
            scenarios=("balanced",),
        ),
    )

    assert result["setting_key"] == setting.key()
    assert cache_path.exists()
    assert not lock_path.exists()


def test_shared_setting_evaluation_ignores_mismatched_setting_identity(tmp_path) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    wrong_setting = _setting(y=(1, 3), b=(1, 0), d=(1, 1))
    cache_key = "setting-cache"
    shared_cache_dir = tmp_path / "shared_cache"
    expected_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )
    invalid_record = _valid_record(setting=setting, family=family)
    invalid_record["setting"] = asdict(wrong_setting)
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": expected_fingerprint,
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "record": invalid_record,
            }
        ),
        encoding="utf-8",
    )

    assert (
        _load_shared_setting_evaluation(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=expected_fingerprint,
            expected_setting_key=setting.key(),
            expected_environment_keys=_expected_environment_keys(
                environment_alignments=[alignment],
                scenarios=("balanced",),
            ),
        )
        is None
    )


def test_shared_setting_evaluation_ignores_wrong_environment_key_set(tmp_path) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    cache_key = "setting-cache"
    shared_cache_dir = tmp_path / "shared_cache"
    expected_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )
    invalid_record = _valid_record(setting=setting, family=family)
    invalid_record["environments"][0]["environment_key"] = "wrong-environment"
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": expected_fingerprint,
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "record": invalid_record,
            }
        ),
        encoding="utf-8",
    )

    assert (
        _load_shared_setting_evaluation(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=expected_fingerprint,
            expected_setting_key=setting.key(),
            expected_environment_keys=_expected_environment_keys(
                environment_alignments=[alignment],
                scenarios=("balanced",),
            ),
        )
        is None
    )


def test_shared_setting_evaluation_ignores_semantically_incorrect_aggregated_metrics(
    tmp_path,
) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    cache_key = "setting-cache"
    shared_cache_dir = tmp_path / "shared_cache"
    expected_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )
    invalid_record = _valid_record(setting=setting, family=family)
    invalid_record["aggregated"]["worst_subset_specialty_l1_deviation"] = 999.0
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": expected_fingerprint,
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "record": invalid_record,
            }
        ),
        encoding="utf-8",
    )

    assert (
        _load_shared_setting_evaluation(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=expected_fingerprint,
            expected_setting_key=setting.key(),
            expected_environment_keys=_expected_environment_keys(
                environment_alignments=[alignment],
                scenarios=("balanced",),
            ),
        )
        is None
    )


def test_shared_setting_evaluation_ignores_semantically_incorrect_feasibility(tmp_path) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    cache_key = "setting-cache"
    shared_cache_dir = tmp_path / "shared_cache"
    expected_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )
    invalid_record = _valid_record(setting=setting, family=family)
    invalid_record["environments"][0]["cumulative_cases_missing_b"]["observed_max"] = 1.0
    invalid_record["hard_failures"] = {}
    invalid_record["is_feasible"] = True
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": expected_fingerprint,
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "record": invalid_record,
            }
        ),
        encoding="utf-8",
    )

    assert (
        _load_shared_setting_evaluation(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=expected_fingerprint,
            expected_setting_key=setting.key(),
            expected_environment_keys=_expected_environment_keys(
                environment_alignments=[alignment],
                scenarios=("balanced",),
            ),
        )
        is None
    )


def test_compute_setting_record_reuses_trajectory_cache_across_settings(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = EnvironmentAlignment(
        family=family,
        on_service_probability=1.0,
        volume_scale=1.0,
        mean_finalized_cases=250.0,
        mean_selected_cases=60.0,
        alignment_loss=0.0,
    )
    shared_cache_dir = tmp_path / "shared_cache"
    shared_cache_dir.mkdir(parents=True, exist_ok=True)
    am._IN_MEMORY_TRAJECTORY_CACHE.clear()
    build_calls = 0
    original_build = am._build_scenario_run_trajectory

    def wrapped_build(*args, **kwargs):
        nonlocal build_calls
        build_calls += 1
        return original_build(*args, **kwargs)

    monkeypatch.setattr(am, "_build_scenario_run_trajectory", wrapped_build)

    common_kwargs = {
        "environment_alignments": [alignment],
        "reps": 1,
        "iteration_seed": 123,
        "scenarios": ("balanced",),
        "tau": DEFAULT_LOGRATIO_TAU,
        "execution_policy": _stage_execution_policy(stage_name="initial"),
        "shared_cache_dir": shared_cache_dir,
    }
    _compute_setting_record(setting=_setting(y=(1, 2), b=(1, 1), d=(1, 0)), **common_kwargs)
    first_cache_files = list((shared_cache_dir / "scenario_trajectories").glob("*.pkl"))

    _compute_setting_record(setting=_setting(y=(1, 3), b=(1, 2), d=(1, -1)), **common_kwargs)

    assert build_calls == 1
    assert first_cache_files
    assert list((shared_cache_dir / "scenario_trajectories").glob("*.pkl")) == first_cache_files


def test_environment_alignment_is_stable_across_family_enumeration_orders(tmp_path) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    config = HyperparameterSearchConfig(
        raters=(25, 30),
        study_weeks=(4,),
        specialty_concentration_levels=(0.4,),
        contribution_skews=(ContributionSkew(25, 60, 15),),
        environment_alignment_reps=1,
        base_seed=42,
    )
    reordered = replace(config, raters=(30, 25))
    execution_policy = _stage_execution_policy(stage_name="environment_alignment")

    first = _compute_environment_alignment(
        family=family,
        shared_cache_dir=tmp_path / "first",
        config=config,
        execution_policy=execution_policy,
    )
    second = _compute_environment_alignment(
        family=family,
        shared_cache_dir=tmp_path / "second",
        config=reordered,
        execution_policy=execution_policy,
    )

    assert asdict(first) == asdict(second)


def test_environment_alignment_can_scale_volume_downward(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    config = HyperparameterSearchConfig(
        raters=(30,),
        study_weeks=(6,),
        specialty_concentration_levels=(0.4,),
        contribution_skews=(ContributionSkew(25, 60, 15),),
        environment_alignment_reps=1,
        base_seed=42,
    )
    execution_policy = _stage_execution_policy(stage_name="environment_alignment")

    def fake_probe_summary(**kwargs):
        prob = kwargs["on_service_probability"]
        scale = kwargs["volume_scale"]
        loss = round((prob - 0.61) ** 2 + (scale - 0.8) ** 2, 6)
        return {
            "mean_finalized_cases": 258.0 + 40.0 * (prob - 0.61) + 30.0 * (scale - 0.8),
            "mean_selected_cases": 63.0 + 20.0 * (prob - 0.61) + 10.0 * (scale - 0.8),
            "alignment_loss": loss,
        }

    monkeypatch.setattr(
        "simulation.hyperparameter_search._environment_alignment_probe_summary",
        fake_probe_summary,
    )

    alignment = _compute_environment_alignment(
        family=family,
        shared_cache_dir=tmp_path,
        config=config,
        execution_policy=execution_policy,
    )

    assert alignment.volume_scale < 1.0


def test_environment_alignment_reoptimizes_probability_after_scale_change(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    config = HyperparameterSearchConfig(
        raters=(30,),
        study_weeks=(6,),
        specialty_concentration_levels=(0.4,),
        contribution_skews=(ContributionSkew(25, 60, 15),),
        environment_alignment_reps=1,
        base_seed=42,
    )
    execution_policy = _stage_execution_policy(stage_name="environment_alignment")

    def fake_probe_summary(**kwargs):
        prob = kwargs["on_service_probability"]
        scale = kwargs["volume_scale"]
        loss = round(
            (0.04 + (prob - 0.61) ** 2)
            if scale >= 1.0
            else ((prob - 0.8) ** 2 + (scale - 0.9) ** 2),
            6,
        )
        return {
            "mean_finalized_cases": 258.0
            + 60.0 * (prob - (0.61 if scale >= 1.0 else 0.8))
            + 30.0 * (scale - 0.9),
            "mean_selected_cases": 63.0
            + 30.0 * (prob - (0.61 if scale >= 1.0 else 0.8))
            + 15.0 * (scale - 0.9),
            "alignment_loss": loss,
        }

    monkeypatch.setattr(
        "simulation.hyperparameter_search._environment_alignment_probe_summary",
        fake_probe_summary,
    )

    alignment = _compute_environment_alignment(
        family=family,
        shared_cache_dir=tmp_path,
        config=config,
        execution_policy=execution_policy,
    )

    assert alignment.volume_scale == pytest.approx(0.9)
    assert alignment.on_service_probability > 0.7
    assert alignment.alignment_loss < 0.001


def test_environment_alignment_fingerprint_changes_with_search_policy_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = HyperparameterSearchConfig()

    baseline = _environment_alignment_semantic_fingerprint(config)
    monkeypatch.setattr(
        "simulation.hyperparameter_search.ENVIRONMENT_ALIGNMENT_SEARCH_POLICY_VERSION",
        "coordinate-descent-v2",
    )

    assert _environment_alignment_semantic_fingerprint(config) != baseline


def test_evaluate_settings_ignores_invalid_local_stage_summary(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = EnvironmentAlignment(
        family=family,
        on_service_probability=0.8,
        volume_scale=1.0,
        mean_finalized_cases=250.0,
        mean_selected_cases=60.0,
        alignment_loss=0.0,
    )
    config = HyperparameterSearchConfig(
        sample_count=4,
        shortlist_size=1,
        max_refinement_rounds=1,
        max_workers=1,
        scenarios=("balanced",),
    )
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    execution_policy = _stage_execution_policy(stage_name="initial")
    semantic_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=config.logratio_tau
    )
    stage_fingerprint = _stage_fingerprint(
        stage_name="initial",
        reps=1,
        iteration_seed=42,
        scenarios=config.scenarios,
        environment_alignments=[alignment],
        execution_policy=execution_policy,
        semantic_fingerprint=semantic_fingerprint,
    )
    summary_path = tmp_path / "initial" / setting.key() / "setting_summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    invalid_payload = _valid_record(setting=setting, family=family)
    invalid_payload["stage_fingerprint"] = stage_fingerprint
    invalid_payload["environments"][0].pop("planner_reciprocal_dyad_penalty_max")
    summary_path.write_text(json.dumps(invalid_payload), encoding="utf-8")
    shared_record = _valid_record(setting=setting, family=family)

    def fake_load_shared_setting_evaluation(**kwargs):
        del kwargs
        return shared_record

    monkeypatch.setattr(
        "simulation.hyperparameter_search._load_shared_setting_evaluation",
        fake_load_shared_setting_evaluation,
    )

    records = evaluate_settings(
        stage_name="initial",
        settings=[setting],
        environment_alignments=[alignment],
        output_dir=tmp_path,
        shared_cache_dir=tmp_path / "_cache",
        reps=1,
        iteration_seed=42,
        config=config,
    )
    progress = json.loads(
        (tmp_path / "initial" / "stage_progress.json").read_text(encoding="utf-8")
    )

    assert len(records) == 1
    assert progress["local_stage_cache_hits"] == 0
    assert progress["shared_cache_hits"] == 1


def test_evaluate_settings_ignores_non_mapping_local_stage_summary(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    config = HyperparameterSearchConfig(
        sample_count=4,
        shortlist_size=1,
        max_refinement_rounds=1,
        max_workers=1,
        scenarios=("balanced",),
    )
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    summary_path = tmp_path / "initial" / setting.key() / "setting_summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps([]), encoding="utf-8")
    shared_record = _valid_record(setting=setting, family=family)

    monkeypatch.setattr(
        "simulation.hyperparameter_search._load_shared_setting_evaluation",
        lambda **kwargs: shared_record,
    )

    records = evaluate_settings(
        stage_name="initial",
        settings=[setting],
        environment_alignments=[alignment],
        output_dir=tmp_path,
        shared_cache_dir=tmp_path / "_cache",
        reps=1,
        iteration_seed=42,
        config=config,
    )
    progress = json.loads(
        (tmp_path / "initial" / "stage_progress.json").read_text(encoding="utf-8")
    )

    assert len(records) == 1
    assert progress["local_stage_cache_hits"] == 0
    assert progress["shared_cache_hits"] == 1


def test_evaluate_settings_ignores_wrong_setting_local_stage_summary(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    config = HyperparameterSearchConfig(
        sample_count=4,
        shortlist_size=1,
        max_refinement_rounds=1,
        max_workers=1,
        scenarios=("balanced",),
    )
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    other_setting = _setting(y=(1, 3), b=(1, 0), d=(1, 1))
    execution_policy = _stage_execution_policy(stage_name="initial")
    semantic_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=config.logratio_tau
    )
    stage_fingerprint = _stage_fingerprint(
        stage_name="initial",
        reps=1,
        iteration_seed=42,
        scenarios=config.scenarios,
        environment_alignments=[alignment],
        execution_policy=execution_policy,
        semantic_fingerprint=semantic_fingerprint,
    )
    summary_path = tmp_path / "initial" / setting.key() / "setting_summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    wrong_payload = _valid_record(setting=other_setting, family=family)
    wrong_payload["stage_fingerprint"] = stage_fingerprint
    summary_path.write_text(json.dumps(wrong_payload), encoding="utf-8")
    shared_record = _valid_record(setting=setting, family=family)

    monkeypatch.setattr(
        "simulation.hyperparameter_search._load_shared_setting_evaluation",
        lambda **kwargs: shared_record,
    )

    records = evaluate_settings(
        stage_name="initial",
        settings=[setting],
        environment_alignments=[alignment],
        output_dir=tmp_path,
        shared_cache_dir=tmp_path / "_cache",
        reps=1,
        iteration_seed=42,
        config=config,
    )
    progress = json.loads(
        (tmp_path / "initial" / "stage_progress.json").read_text(encoding="utf-8")
    )

    assert len(records) == 1
    assert progress["local_stage_cache_hits"] == 0
    assert progress["shared_cache_hits"] == 1


def test_evaluate_settings_ignores_local_stage_summary_missing_aggregated(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    config = HyperparameterSearchConfig(
        sample_count=4,
        shortlist_size=1,
        max_refinement_rounds=1,
        max_workers=1,
        scenarios=("balanced",),
    )
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    execution_policy = _stage_execution_policy(stage_name="initial")
    semantic_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=config.logratio_tau
    )
    stage_fingerprint = _stage_fingerprint(
        stage_name="initial",
        reps=1,
        iteration_seed=42,
        scenarios=config.scenarios,
        environment_alignments=[alignment],
        execution_policy=execution_policy,
        semantic_fingerprint=semantic_fingerprint,
    )
    summary_path = tmp_path / "initial" / setting.key() / "setting_summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    invalid_payload = _valid_record(setting=setting, family=family)
    invalid_payload["stage_fingerprint"] = stage_fingerprint
    invalid_payload.pop("aggregated")
    summary_path.write_text(json.dumps(invalid_payload), encoding="utf-8")
    shared_record = _valid_record(setting=setting, family=family)

    monkeypatch.setattr(
        "simulation.hyperparameter_search._load_shared_setting_evaluation",
        lambda **kwargs: shared_record,
    )

    records = evaluate_settings(
        stage_name="initial",
        settings=[setting],
        environment_alignments=[alignment],
        output_dir=tmp_path,
        shared_cache_dir=tmp_path / "_cache",
        reps=1,
        iteration_seed=42,
        config=config,
    )
    progress = json.loads(
        (tmp_path / "initial" / "stage_progress.json").read_text(encoding="utf-8")
    )

    assert len(records) == 1
    assert progress["local_stage_cache_hits"] == 0
    assert progress["shared_cache_hits"] == 1


def test_evaluate_settings_ignores_local_stage_summary_with_wrong_environment_set(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    config = HyperparameterSearchConfig(
        sample_count=4,
        shortlist_size=1,
        max_refinement_rounds=1,
        max_workers=1,
        scenarios=("balanced",),
    )
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    execution_policy = _stage_execution_policy(stage_name="initial")
    semantic_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=config.logratio_tau
    )
    stage_fingerprint = _stage_fingerprint(
        stage_name="initial",
        reps=1,
        iteration_seed=42,
        scenarios=config.scenarios,
        environment_alignments=[alignment],
        execution_policy=execution_policy,
        semantic_fingerprint=semantic_fingerprint,
    )
    summary_path = tmp_path / "initial" / setting.key() / "setting_summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    invalid_payload = _valid_record(setting=setting, family=family)
    invalid_payload["stage_fingerprint"] = stage_fingerprint
    invalid_payload["environments"][0]["environment_key"] = "wrong-environment"
    summary_path.write_text(json.dumps(invalid_payload), encoding="utf-8")
    shared_record = _valid_record(setting=setting, family=family)

    monkeypatch.setattr(
        "simulation.hyperparameter_search._load_shared_setting_evaluation",
        lambda **kwargs: shared_record,
    )

    records = evaluate_settings(
        stage_name="initial",
        settings=[setting],
        environment_alignments=[alignment],
        output_dir=tmp_path,
        shared_cache_dir=tmp_path / "_cache",
        reps=1,
        iteration_seed=42,
        config=config,
    )
    progress = json.loads(
        (tmp_path / "initial" / "stage_progress.json").read_text(encoding="utf-8")
    )

    assert len(records) == 1
    assert progress["local_stage_cache_hits"] == 0
    assert progress["shared_cache_hits"] == 1


def test_evaluate_settings_ignores_runtime_mismatched_local_stage_artifacts(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    config = HyperparameterSearchConfig(
        sample_count=4,
        shortlist_size=1,
        max_refinement_rounds=1,
        max_workers=1,
        scenarios=("balanced",),
    )
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    execution_policy = _stage_execution_policy(stage_name="initial")
    semantic_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=config.logratio_tau
    )
    stage_fingerprint = _stage_fingerprint(
        stage_name="initial",
        reps=1,
        iteration_seed=42,
        scenarios=config.scenarios,
        environment_alignments=[alignment],
        execution_policy=execution_policy,
        semantic_fingerprint=semantic_fingerprint,
    )
    stage_dir = tmp_path / "initial"
    stage_dir.mkdir(parents=True, exist_ok=True)
    (stage_dir / "stage_manifest.json").write_text(
        json.dumps(
            {
                "fingerprint": stage_fingerprint,
                "runtime_fingerprint": "stale-runtime",
                "stage_name": "initial",
                "reps": 1,
                "iteration_seed": 42,
                "scenarios": list(config.scenarios),
                "execution_policy": asdict(execution_policy),
                "environment_alignment_fingerprint": "stale",
                "setting_evaluation_semantic_fingerprint": semantic_fingerprint,
            }
        ),
        encoding="utf-8",
    )
    summary_path = stage_dir / setting.key() / "setting_summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    stale_payload = _valid_record(setting=setting, family=family)
    stale_payload["stage_fingerprint"] = stage_fingerprint
    stale_payload["runtime_fingerprint"] = "stale-runtime"
    summary_path.write_text(json.dumps(stale_payload), encoding="utf-8")
    shared_record = _valid_record(setting=setting, family=family)

    monkeypatch.setattr(
        "simulation.hyperparameter_search._load_shared_setting_evaluation",
        lambda **kwargs: shared_record,
    )

    records = evaluate_settings(
        stage_name="initial",
        settings=[setting],
        environment_alignments=[alignment],
        output_dir=tmp_path,
        shared_cache_dir=tmp_path / "_cache",
        reps=1,
        iteration_seed=42,
        config=config,
    )
    progress = json.loads((stage_dir / "stage_progress.json").read_text(encoding="utf-8"))
    refreshed_manifest = json.loads((stage_dir / "stage_manifest.json").read_text(encoding="utf-8"))
    refreshed_summary = json.loads(summary_path.read_text(encoding="utf-8"))

    assert len(records) == 1
    assert progress["local_stage_cache_hits"] == 0
    assert progress["shared_cache_hits"] == 1
    assert refreshed_manifest["runtime_fingerprint"] == runtime_fingerprint()
    assert refreshed_summary["runtime_fingerprint"] == runtime_fingerprint()


def test_wait_for_process_pool_results_terminates_workers_on_keyboard_interrupt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeFuture:
        def result(self) -> None:
            raise KeyboardInterrupt

    class FakeProcess:
        def __init__(self, *, exits_after_terminate: bool) -> None:
            self.pid = 1234
            self.exitcode: int | None = None
            self.exits_after_terminate = exits_after_terminate
            self.terminate_calls = 0
            self.kill_calls = 0
            self.join_timeouts: list[float] = []

        def terminate(self) -> None:
            self.terminate_calls += 1
            if self.exits_after_terminate:
                self.exitcode = -15

        def join(self, timeout: float | None = None) -> None:
            self.join_timeouts.append(0.0 if timeout is None else float(timeout))

        def kill(self) -> None:
            self.kill_calls += 1
            self.exitcode = -9

    class FakeExecutor:
        def __init__(self, processes: list[FakeProcess]) -> None:
            self._processes = {index: process for index, process in enumerate(processes)}
            self.shutdown_calls: list[dict[str, object]] = []

        def shutdown(self, *, wait: bool, cancel_futures: bool = False) -> None:
            self.shutdown_calls.append(
                {
                    "wait": wait,
                    "cancel_futures": cancel_futures,
                }
            )

    future = FakeFuture()
    cooperative = FakeProcess(exits_after_terminate=True)
    stubborn = FakeProcess(exits_after_terminate=False)
    executor = FakeExecutor([cooperative, stubborn])

    monkeypatch.setattr(
        "simulation.hyperparameter_search.as_completed", lambda futures: list(futures)
    )
    monkeypatch.setattr(
        "simulation.hyperparameter_search.tqdm",
        lambda iterable, **kwargs: iterable,
    )

    with pytest.raises(KeyboardInterrupt):
        _wait_for_process_pool_results(
            executor=executor,
            futures={future: "setting-key"},
            desc="initial",
            unit="setting",
        )

    assert executor.shutdown_calls == [{"wait": False, "cancel_futures": True}]
    assert cooperative.terminate_calls == 1
    assert cooperative.kill_calls == 0
    assert stubborn.terminate_calls == 1
    assert stubborn.kill_calls == 1


def test_load_shared_setting_evaluation_uses_record_checksum_fast_path(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    cache_key = _setting_evaluation_cache_key(
        setting=setting,
        environment_alignments=[alignment],
        scenarios=("balanced",),
        reps=1,
        iteration_seed=42,
        execution_policy=_stage_execution_policy(stage_name="initial"),
        logratio_tau=DEFAULT_LOGRATIO_TAU,
    )
    semantic_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )
    record = _valid_record(setting=setting, family=family)
    cache_path = _shared_cache_path(
        shared_cache_dir=tmp_path / "_cache",
        kind="setting_evaluation",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": semantic_fingerprint,
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": SETTING_EVALUATION_SEED_POLICY_VERSION,
                "record": record,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "simulation.hyperparameter_search._derived_setting_record_fields",
        lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("slow validation path should be skipped")
        ),
    )

    loaded = _load_shared_setting_evaluation(
        shared_cache_dir=tmp_path / "_cache",
        cache_key=cache_key,
        semantic_fingerprint=semantic_fingerprint,
        expected_setting_key=setting.key(),
        logratio_tau=DEFAULT_LOGRATIO_TAU,
        expected_environment_keys=_expected_environment_keys(
            environment_alignments=[alignment],
            scenarios=("balanced",),
        ),
    )

    assert loaded == record


def test_fresh_compute_result_raises_before_any_cache_or_summary_write(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = EnvironmentAlignment(
        family=family,
        on_service_probability=0.8,
        volume_scale=1.0,
        mean_finalized_cases=250.0,
        mean_selected_cases=60.0,
        alignment_loss=0.0,
    )
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    execution_policy = _stage_execution_policy(stage_name="initial")
    cache_key = _setting_evaluation_cache_key(
        setting=setting,
        environment_alignments=[alignment],
        scenarios=("balanced",),
        reps=1,
        iteration_seed=42,
        execution_policy=execution_policy,
        logratio_tau=DEFAULT_LOGRATIO_TAU,
    )
    semantic_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )

    def fake_compute_setting_record(**kwargs):
        del kwargs
        invalid = _valid_record(setting=setting, family=family)
        invalid["environments"][0].pop("planner_reciprocal_dyad_penalty_max")
        return invalid

    monkeypatch.setattr(
        "simulation.hyperparameter_search._compute_setting_record",
        fake_compute_setting_record,
    )

    with pytest.raises(ValueError, match="planner_reciprocal_dyad_penalty_max"):
        _evaluate_setting_worker(
            stage_dir=tmp_path / "initial",
            setting=setting,
            environment_alignments=[alignment],
            shared_cache_dir=tmp_path / "_cache",
            cache_key=cache_key,
            reps=1,
            iteration_seed=42,
            scenarios=("balanced",),
            stage_fingerprint="stage-fingerprint",
            semantic_fingerprint=semantic_fingerprint,
            config=HyperparameterSearchConfig(max_workers=1, scenarios=("balanced",)),
            execution_policy=execution_policy,
            expected_environment_keys=_expected_environment_keys(
                environment_alignments=[alignment],
                scenarios=("balanced",),
            ),
        )

    assert not list((tmp_path / "_cache").rglob("*.json"))
    assert not (tmp_path / "initial" / setting.key() / "setting_summary.json").exists()


def test_fresh_compute_result_missing_aggregated_raises_before_any_cache_or_summary_write(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    execution_policy = _stage_execution_policy(stage_name="initial")
    cache_key = _setting_evaluation_cache_key(
        setting=setting,
        environment_alignments=[alignment],
        scenarios=("balanced",),
        reps=1,
        iteration_seed=42,
        execution_policy=execution_policy,
        logratio_tau=DEFAULT_LOGRATIO_TAU,
    )
    semantic_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )

    def fake_compute_setting_record(**kwargs):
        del kwargs
        invalid = _valid_record(setting=setting, family=family)
        invalid.pop("aggregated")
        return invalid

    monkeypatch.setattr(
        "simulation.hyperparameter_search._compute_setting_record",
        fake_compute_setting_record,
    )

    with pytest.raises(ValueError, match="aggregated"):
        _evaluate_setting_worker(
            stage_dir=tmp_path / "initial",
            setting=setting,
            environment_alignments=[alignment],
            shared_cache_dir=tmp_path / "_cache",
            cache_key=cache_key,
            reps=1,
            iteration_seed=42,
            scenarios=("balanced",),
            stage_fingerprint="stage-fingerprint",
            semantic_fingerprint=semantic_fingerprint,
            config=HyperparameterSearchConfig(max_workers=1, scenarios=("balanced",)),
            execution_policy=execution_policy,
            expected_environment_keys=_expected_environment_keys(
                environment_alignments=[alignment],
                scenarios=("balanced",),
            ),
        )

    assert not list((tmp_path / "_cache").rglob("*.json"))
    assert not (tmp_path / "initial" / setting.key() / "setting_summary.json").exists()


def test_fresh_compute_result_with_semantically_wrong_aggregated_raises_before_write(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    execution_policy = _stage_execution_policy(stage_name="initial")
    cache_key = _setting_evaluation_cache_key(
        setting=setting,
        environment_alignments=[alignment],
        scenarios=("balanced",),
        reps=1,
        iteration_seed=42,
        execution_policy=execution_policy,
        logratio_tau=DEFAULT_LOGRATIO_TAU,
    )
    semantic_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )

    def fake_compute_setting_record(**kwargs):
        del kwargs
        invalid = _valid_record(setting=setting, family=family)
        invalid["aggregated"]["worst_subset_specialty_l1_deviation"] = 999.0
        return invalid

    monkeypatch.setattr(
        "simulation.hyperparameter_search._compute_setting_record",
        fake_compute_setting_record,
    )

    with pytest.raises(ValueError, match="aggregated"):
        _evaluate_setting_worker(
            stage_dir=tmp_path / "initial",
            setting=setting,
            environment_alignments=[alignment],
            shared_cache_dir=tmp_path / "_cache",
            cache_key=cache_key,
            reps=1,
            iteration_seed=42,
            scenarios=("balanced",),
            stage_fingerprint="stage-fingerprint",
            semantic_fingerprint=semantic_fingerprint,
            config=HyperparameterSearchConfig(max_workers=1, scenarios=("balanced",)),
            execution_policy=execution_policy,
            expected_environment_keys=_expected_environment_keys(
                environment_alignments=[alignment],
                scenarios=("balanced",),
            ),
        )

    assert not list((tmp_path / "_cache").rglob("*.json"))
    assert not (tmp_path / "initial" / setting.key() / "setting_summary.json").exists()


def test_fresh_compute_result_with_semantically_wrong_feasibility_raises_before_write(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    setting = _setting(y=(1, 2), b=(1, 1), d=(1, -1))
    execution_policy = _stage_execution_policy(stage_name="initial")
    cache_key = _setting_evaluation_cache_key(
        setting=setting,
        environment_alignments=[alignment],
        scenarios=("balanced",),
        reps=1,
        iteration_seed=42,
        execution_policy=execution_policy,
        logratio_tau=DEFAULT_LOGRATIO_TAU,
    )
    semantic_fingerprint = _setting_evaluation_semantic_fingerprint(
        logratio_tau=DEFAULT_LOGRATIO_TAU
    )

    def fake_compute_setting_record(**kwargs):
        del kwargs
        invalid = _valid_record(setting=setting, family=family)
        invalid["environments"][0]["cumulative_cases_missing_b"]["observed_max"] = 1.0
        invalid["hard_failures"] = {}
        invalid["is_feasible"] = True
        return invalid

    monkeypatch.setattr(
        "simulation.hyperparameter_search._compute_setting_record",
        fake_compute_setting_record,
    )

    with pytest.raises(ValueError, match="hard_failures"):
        _evaluate_setting_worker(
            stage_dir=tmp_path / "initial",
            setting=setting,
            environment_alignments=[alignment],
            shared_cache_dir=tmp_path / "_cache",
            cache_key=cache_key,
            reps=1,
            iteration_seed=42,
            scenarios=("balanced",),
            stage_fingerprint="stage-fingerprint",
            semantic_fingerprint=semantic_fingerprint,
            config=HyperparameterSearchConfig(max_workers=1, scenarios=("balanced",)),
            execution_policy=execution_policy,
            expected_environment_keys=_expected_environment_keys(
                environment_alignments=[alignment],
                scenarios=("balanced",),
            ),
        )

    assert not list((tmp_path / "_cache").rglob("*.json"))
    assert not (tmp_path / "initial" / setting.key() / "setting_summary.json").exists()


def test_regret_maps_raise_clear_value_error_for_malformed_record() -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    record = _valid_record(setting=_setting(y=(1, 2), b=(1, 1), d=(1, 0)), family=family)
    record["environments"][0].pop("planner_reciprocal_dyad_penalty_max")

    with pytest.raises(ValueError, match="planner_reciprocal_dyad_penalty_max"):
        _regret_maps(records=[record])


def test_report_row_raises_clear_value_error_for_malformed_scored_record() -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    record = _scored_record(setting=_setting(y=(1, 2), b=(1, 1), d=(1, 0)), family=family)
    record.pop("lexicographic_regret")

    with pytest.raises(ValueError, match="lexicographic_regret"):
        _report_row(
            rank=1,
            record=record,
            post_records=[],
            selected_setting_key=None,
        )


def test_recompute_frontier_and_regret_validates_core_record_before_write(tmp_path) -> None:
    family = EnvironmentFamily(30, 6, 0.4, ContributionSkew(25, 60, 15))
    record = _valid_record(setting=_setting(y=(1, 2), b=(1, 1), d=(1, 0)), family=family)
    record.pop("aggregated")

    with pytest.raises(ValueError, match="aggregated"):
        _recompute_frontier_and_regret(
            records=[record],
            output_dir=tmp_path,
            stage_name="initial",
        )


def test_align_environment_families_ignores_non_mapping_local_manifest(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    config = HyperparameterSearchConfig(
        raters=(25,),
        study_weeks=(4,),
        specialty_concentration_levels=(0.4,),
        contribution_skews=(ContributionSkew(25, 60, 15),),
        environment_alignment_reps=1,
        max_workers=1,
    )
    alignment_path = tmp_path / "environment_alignment.json"
    alignment_path.write_text(json.dumps([]), encoding="utf-8")
    expected = _alignment(family=family)

    monkeypatch.setattr(
        "simulation.hyperparameter_search._load_shared_environment_alignment",
        lambda **kwargs: expected,
    )

    alignments = align_environment_families(
        output_dir=tmp_path,
        shared_cache_dir=tmp_path / "_cache",
        config=config,
    )

    assert [asdict(row) for row in alignments] == [asdict(expected)]
    assert json.loads(alignment_path.read_text(encoding="utf-8"))["alignments"]


def test_align_environment_families_ignores_wrong_family_set_local_manifest(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    wrong_family = EnvironmentFamily(30, 4, 0.4, ContributionSkew(25, 60, 15))
    config = HyperparameterSearchConfig(
        raters=(25,),
        study_weeks=(4,),
        specialty_concentration_levels=(0.4,),
        contribution_skews=(ContributionSkew(25, 60, 15),),
        environment_alignment_reps=1,
        max_workers=1,
    )
    alignment_path = tmp_path / "environment_alignment.json"
    alignment_path.write_text(
        json.dumps(
            {
                "fingerprint": "invalid",
                "alignments": [asdict(_alignment(family=wrong_family))],
            }
        ),
        encoding="utf-8",
    )
    expected = _alignment(family=family)

    monkeypatch.setattr(
        "simulation.hyperparameter_search._environment_alignment_fingerprint",
        lambda config: "invalid",
    )
    monkeypatch.setattr(
        "simulation.hyperparameter_search._load_shared_environment_alignment",
        lambda **kwargs: expected,
    )

    alignments = align_environment_families(
        output_dir=tmp_path,
        shared_cache_dir=tmp_path / "_cache",
        config=config,
    )

    assert [asdict(row) for row in alignments] == [asdict(expected)]


def test_align_environment_families_ignores_runtime_mismatched_local_manifest(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    config = HyperparameterSearchConfig(
        raters=(25,),
        study_weeks=(4,),
        specialty_concentration_levels=(0.4,),
        contribution_skews=(ContributionSkew(25, 60, 15),),
        environment_alignment_reps=1,
        max_workers=1,
    )
    alignment_path = tmp_path / "environment_alignment.json"
    alignment_path.write_text(
        json.dumps(
            {
                "fingerprint": _environment_alignment_fingerprint(config),
                "runtime_fingerprint": "stale-runtime",
                "alignments": [asdict(_alignment(family=family))],
            }
        ),
        encoding="utf-8",
    )
    expected = _alignment(family=family)

    monkeypatch.setattr(
        "simulation.hyperparameter_search._load_shared_environment_alignment",
        lambda **kwargs: expected,
    )

    alignments = align_environment_families(
        output_dir=tmp_path,
        shared_cache_dir=tmp_path / "_cache",
        config=config,
    )
    refreshed = json.loads(alignment_path.read_text(encoding="utf-8"))

    assert [asdict(row) for row in alignments] == [asdict(expected)]
    assert refreshed["runtime_fingerprint"] == runtime_fingerprint()
    assert refreshed["shared_cache_hits"] == 1


def test_shared_environment_alignment_ignores_missing_payload(tmp_path) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    config = HyperparameterSearchConfig(
        raters=(25,),
        study_weeks=(4,),
        specialty_concentration_levels=(0.4,),
        contribution_skews=(ContributionSkew(25, 60, 15),),
        environment_alignment_reps=1,
        max_workers=1,
    )
    cache_key = _environment_alignment_cache_key(family=family, config=config)
    semantic_fingerprint = _environment_alignment_semantic_fingerprint(config)
    shared_cache_dir = tmp_path / "shared_cache"
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="environment_alignment",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": semantic_fingerprint,
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": ENVIRONMENT_ALIGNMENT_SEED_POLICY_VERSION,
            }
        ),
        encoding="utf-8",
    )

    assert (
        _load_shared_environment_alignment(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=semantic_fingerprint,
            expected_family_key=family.key(),
        )
        is None
    )


def test_shared_environment_alignment_ignores_mismatched_runtime_fingerprint(tmp_path) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    config = HyperparameterSearchConfig(
        raters=(25,),
        study_weeks=(4,),
        specialty_concentration_levels=(0.4,),
        contribution_skews=(ContributionSkew(25, 60, 15),),
        environment_alignment_reps=1,
        max_workers=1,
    )
    cache_key = _environment_alignment_cache_key(family=family, config=config)
    semantic_fingerprint = _environment_alignment_semantic_fingerprint(config)
    shared_cache_dir = tmp_path / "shared_cache"
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="environment_alignment",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": semantic_fingerprint,
                "runtime_fingerprint": "stale-runtime",
                "seed_policy_version": ENVIRONMENT_ALIGNMENT_SEED_POLICY_VERSION,
                "environment_alignment": asdict(_alignment(family=family)),
            }
        ),
        encoding="utf-8",
    )

    alignment = _read_or_compute_shared_environment_alignment(
        shared_cache_dir=shared_cache_dir,
        cache_key=cache_key,
        semantic_fingerprint=semantic_fingerprint,
        expected_family_key=family.key(),
        compute_fn=lambda: _alignment(family=family),
    )

    assert asdict(alignment) == asdict(_alignment(family=family))
    assert json.loads(cache_path.read_text(encoding="utf-8"))["runtime_fingerprint"] == (
        runtime_fingerprint()
    )


def test_shared_environment_alignment_ignores_wrong_family_identity(tmp_path) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    wrong_family = EnvironmentFamily(30, 4, 0.4, ContributionSkew(25, 60, 15))
    config = HyperparameterSearchConfig(
        raters=(25,),
        study_weeks=(4,),
        specialty_concentration_levels=(0.4,),
        contribution_skews=(ContributionSkew(25, 60, 15),),
        environment_alignment_reps=1,
        max_workers=1,
    )
    cache_key = _environment_alignment_cache_key(family=family, config=config)
    semantic_fingerprint = _environment_alignment_semantic_fingerprint(config)
    shared_cache_dir = tmp_path / "shared_cache"
    cache_path = _shared_cache_path(
        shared_cache_dir=shared_cache_dir,
        kind="environment_alignment",
        cache_key=cache_key,
    )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "schema_version": CACHE_SCHEMA_VERSION,
                "code_version": CODE_VERSION,
                "cache_key": cache_key,
                "semantic_fingerprint": semantic_fingerprint,
                "runtime_fingerprint": runtime_fingerprint(),
                "seed_policy_version": ENVIRONMENT_ALIGNMENT_SEED_POLICY_VERSION,
                "environment_alignment": asdict(_alignment(family=wrong_family)),
            }
        ),
        encoding="utf-8",
    )

    assert (
        _load_shared_environment_alignment(
            shared_cache_dir=shared_cache_dir,
            cache_key=cache_key,
            semantic_fingerprint=semantic_fingerprint,
            expected_family_key=family.key(),
        )
        is None
    )


def test_fresh_environment_alignment_raises_before_cache_write(tmp_path) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    wrong_family = EnvironmentFamily(30, 4, 0.4, ContributionSkew(25, 60, 15))
    config = HyperparameterSearchConfig(
        raters=(25,),
        study_weeks=(4,),
        specialty_concentration_levels=(0.4,),
        contribution_skews=(ContributionSkew(25, 60, 15),),
        environment_alignment_reps=1,
        max_workers=1,
    )
    cache_key = _environment_alignment_cache_key(family=family, config=config)
    semantic_fingerprint = _environment_alignment_semantic_fingerprint(config)

    with pytest.raises(ValueError, match=family.key()):
        _read_or_compute_shared_environment_alignment(
            shared_cache_dir=tmp_path / "_cache",
            cache_key=cache_key,
            semantic_fingerprint=semantic_fingerprint,
            expected_family_key=family.key(),
            compute_fn=lambda: _alignment(family=wrong_family),
        )

    assert not list((tmp_path / "_cache").rglob("*.json"))


def test_report_payload_zeroes_inactive_weights_and_normalizes_groups() -> None:
    setting = _setting(x=(0, 4), y=(1, 1), z=(1, -1), a=(1, 0), b=(0, -3), c=(1, 2), d=(1, -2))

    payload = setting.report_payload()

    assert payload["x_bucket"] == 0
    assert payload["decoded_x_weight"] == 0.0
    assert payload["decoded_b_weight"] == 0.0
    assert payload["decoded_y_weight"] + payload["decoded_z_weight"] == pytest.approx(1.0)
    assert (
        payload["decoded_a_weight"] + payload["decoded_c_weight"] + payload["decoded_d_weight"]
    ) == pytest.approx(1.0)


def test_run_hyperparameter_search_smoke_writes_new_parameterization_artifacts(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = {
        "family": family,
        "on_service_probability": 0.8,
        "volume_scale": 1.0,
        "mean_finalized_cases": 250.0,
        "mean_selected_cases": 60.0,
        "alignment_loss": 0.0,
    }
    setting = _setting(y=(1, 2), b=(1, 2), d=(0, 1))

    def fake_align_environment_families(*, output_dir, shared_cache_dir, config, execution=None):
        del config, execution
        from simulation.hyperparameter_search import EnvironmentAlignment

        (output_dir / "environment_alignment.json").write_text(
            json.dumps(
                {
                    "shared_cache_hits": 0,
                    "fresh_evaluations": 1,
                    "runtime_seconds": 0.0,
                    "alignments": [
                        {
                            **alignment,
                            "family": asdict(family),
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        return [EnvironmentAlignment(**alignment)]

    def fake_evaluate_settings(
        *,
        stage_name,
        settings,
        environment_alignments,
        output_dir,
        shared_cache_dir,
        reps,
        iteration_seed,
        config,
        execution=None,
    ):
        del environment_alignments, shared_cache_dir, reps, iteration_seed, config, execution
        stage_dir = output_dir / stage_name
        stage_dir.mkdir(parents=True, exist_ok=True)
        records = [
            build_setting_record(
                setting=setting if candidate.is_valid() else candidate,
                environments=[
                    _environment(
                        family=family,
                        scenario=_scenario_key(kind="balanced", weeks=4),
                        suffix="smoke",
                        specialty_l1=1.0,
                        specialty_max=0.2,
                        rater_l1=2.0,
                        load_max=1.0,
                        dyad_repeats=0.0,
                    )
                ],
            )
            for candidate in settings[:1]
        ]
        (stage_dir / "stage_progress.json").write_text(
            json.dumps(
                {
                    "local_stage_cache_hits": 0,
                    "shared_cache_hits": 0,
                    "fresh_evaluations": len(records),
                    "runtime_seconds": 0.0,
                }
            ),
            encoding="utf-8",
        )
        return records

    monkeypatch.setattr(
        "simulation.hyperparameter_search.align_environment_families",
        fake_align_environment_families,
    )
    monkeypatch.setattr(
        "simulation.hyperparameter_search.evaluate_settings", fake_evaluate_settings
    )

    outputs = run_hyperparameter_search(
        output_dir=tmp_path,
        config=HyperparameterSearchConfig(
            sample_count=4, shortlist_size=1, max_refinement_rounds=1
        ),
    )

    manifest = outputs["manifest"].read_text(encoding="utf-8")
    summary = outputs["search_summary"].read_text(encoding="utf-8")

    assert '"parameterization_kind": "logratio_mask_v1"' in manifest
    assert '"bucket_bounds"' in manifest
    assert '"run_spec_fingerprint"' in manifest
    assert '"execution_fingerprint"' in manifest
    assert '"decoded_weights"' in summary
    assert '"x_active"' in summary
    assert outputs["engineering_diagnostics_json"].exists()
    assert outputs["manuscript_diagnostics_md"].exists()


def test_same_output_dir_resume_accepts_different_worker_count(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = EnvironmentAlignment(
        family=family,
        on_service_probability=0.8,
        volume_scale=1.0,
        mean_finalized_cases=250.0,
        mean_selected_cases=60.0,
        alignment_loss=0.0,
    )

    def fake_align_environment_families(*, output_dir, shared_cache_dir, config, execution=None):
        del shared_cache_dir, config, execution
        (output_dir / "environment_alignment.json").write_text(
            json.dumps(
                {"shared_cache_hits": 0, "fresh_evaluations": 0, "alignments": [asdict(alignment)]}
            ),
            encoding="utf-8",
        )
        return [alignment]

    def fake_evaluate_settings(
        *,
        stage_name,
        settings,
        environment_alignments,
        output_dir,
        shared_cache_dir,
        reps,
        iteration_seed,
        config,
        execution=None,
    ):
        del environment_alignments, shared_cache_dir, reps, iteration_seed, config, execution
        stage_dir = output_dir / stage_name
        stage_dir.mkdir(parents=True, exist_ok=True)
        records = [
            build_setting_record(
                setting=settings[0],
                environments=[
                    _environment(
                        family=family,
                        scenario=_scenario_key(kind="balanced", weeks=4),
                        suffix=stage_name,
                        specialty_l1=1.0,
                        specialty_max=0.2,
                        rater_l1=2.0,
                        load_max=1.0,
                        dyad_repeats=0.0,
                    )
                ],
            )
        ]
        (stage_dir / "stage_progress.json").write_text(
            json.dumps(
                {"local_stage_cache_hits": 0, "shared_cache_hits": 0, "fresh_evaluations": 1}
            ),
            encoding="utf-8",
        )
        return records

    monkeypatch.setattr(
        "simulation.hyperparameter_search.align_environment_families",
        fake_align_environment_families,
    )
    monkeypatch.setattr(
        "simulation.hyperparameter_search.evaluate_settings", fake_evaluate_settings
    )

    run_hyperparameter_search(output_dir=tmp_path, config=_tiny_search_config(max_workers=1))
    run_hyperparameter_search(output_dir=tmp_path, config=_tiny_search_config(max_workers=4))
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))

    assert manifest["execution"]["resolved_max_workers"] == 4


def test_run_hyperparameter_search_validates_parent_before_writing_manifest(tmp_path) -> None:
    parent_dir = tmp_path / "parent"
    parent_dir.mkdir()
    current_config = _tiny_search_config(sample_count=8)
    current_settings = sobol_sampled_settings(
        sample_count=8,
        seed=current_config.base_seed,
        config=current_config,
    )
    _write_parent_run(
        run_dir=parent_dir,
        config=current_config,
        sample_count=4,
        sampled_settings=current_settings,
    )
    parent_manifest_path = parent_dir / "manifest.json"
    parent_manifest = json.loads(parent_manifest_path.read_text(encoding="utf-8"))
    parent_manifest["sobol"]["seed"] = current_config.base_seed + 1
    parent_manifest_path.write_text(json.dumps(parent_manifest), encoding="utf-8")
    output_dir = tmp_path / "current"

    with pytest.raises(ValueError, match="Sobol seed does not match"):
        run_hyperparameter_search(
            output_dir=output_dir,
            config=replace(current_config, parent_run_dir=str(parent_dir)),
        )

    assert not (output_dir / "manifest.json").exists()


def test_run_hyperparameter_search_resume_refreshes_current_provenance_fields(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = EnvironmentAlignment(
        family=family,
        on_service_probability=0.8,
        volume_scale=1.0,
        mean_finalized_cases=250.0,
        mean_selected_cases=60.0,
        alignment_loss=0.0,
    )

    def fake_align_environment_families(*, output_dir, shared_cache_dir, config, execution=None):
        del shared_cache_dir, config, execution
        (output_dir / "environment_alignment.json").write_text(
            json.dumps(
                {
                    "runtime_fingerprint": runtime_fingerprint(),
                    "shared_cache_hits": 0,
                    "fresh_evaluations": 0,
                    "alignments": [asdict(alignment)],
                }
            ),
            encoding="utf-8",
        )
        return [alignment]

    def fake_evaluate_settings(
        *,
        stage_name,
        settings,
        environment_alignments,
        output_dir,
        shared_cache_dir,
        reps,
        iteration_seed,
        config,
        execution=None,
    ):
        del environment_alignments, shared_cache_dir, reps, iteration_seed, config, execution
        stage_dir = output_dir / stage_name
        stage_dir.mkdir(parents=True, exist_ok=True)
        records = [
            build_setting_record(
                setting=settings[0],
                environments=[
                    _environment(
                        family=family,
                        scenario=_scenario_key(kind="balanced", weeks=4),
                        suffix=stage_name,
                        specialty_l1=1.0,
                        specialty_max=0.2,
                        rater_l1=2.0,
                        load_max=1.0,
                        dyad_repeats=0.0,
                    )
                ],
            )
        ]
        (stage_dir / "stage_progress.json").write_text(
            json.dumps(
                {"local_stage_cache_hits": 0, "shared_cache_hits": 0, "fresh_evaluations": 1}
            ),
            encoding="utf-8",
        )
        return records

    monkeypatch.setattr(
        "simulation.hyperparameter_search.align_environment_families",
        fake_align_environment_families,
    )
    monkeypatch.setattr(
        "simulation.hyperparameter_search.evaluate_settings", fake_evaluate_settings
    )

    run_hyperparameter_search(output_dir=tmp_path, config=_tiny_search_config(max_workers=1))

    monkeypatch.setattr(
        "simulation.hyperparameter_search.runtime_fingerprint", lambda: "new-runtime"
    )
    monkeypatch.setattr(
        "simulation.hyperparameter_search.runtime_fingerprint_payload",
        lambda: {"profile": "new-runtime"},
    )
    monkeypatch.setattr(
        "simulation.hyperparameter_search.sobol_runtime_fingerprint",
        lambda: "new-sobol-runtime",
    )
    monkeypatch.setattr(
        "simulation.hyperparameter_search.sobol_runtime_fingerprint_payload",
        lambda: {"profile": "new-sobol-runtime"},
    )

    run_hyperparameter_search(output_dir=tmp_path, config=_tiny_search_config(max_workers=4))
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))

    assert manifest["runtime_fingerprint"] == "new-runtime"
    assert manifest["runtime_fingerprint_payload"] == {"profile": "new-runtime"}
    assert manifest["sobol_runtime_fingerprint"] == "new-sobol-runtime"
    assert manifest["sobol_runtime_fingerprint_payload"] == {"profile": "new-sobol-runtime"}
    assert manifest["execution"]["resolved_max_workers"] == 4


def test_auto_backend_resolves_to_serial_when_max_workers_is_one(tmp_path) -> None:
    execution = resolve_execution_config(
        config=_tiny_search_config(max_workers=1, execution_backend="auto"),
        output_dir=tmp_path,
    )

    assert execution.resolved_backend is ExecutionBackend.SERIAL


def test_parent_shared_cache_dir_is_inherited_when_omitted(tmp_path) -> None:
    parent_dir = tmp_path / "parent"
    parent_dir.mkdir()
    parent_cache = tmp_path / "shared-parent-cache"
    (parent_dir / "manifest.json").write_text(
        json.dumps({"shared_cache_dir": str(parent_cache)}),
        encoding="utf-8",
    )

    execution = resolve_execution_config(
        config=_tiny_search_config(shared_cache_dir=None),
        output_dir=tmp_path / "child",
        parent_run_dir=parent_dir,
    )

    assert execution.shared_cache_dir == parent_cache


def test_run_hyperparameter_search_expansion_reuses_parent_shared_cache(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = EnvironmentAlignment(
        family=family,
        on_service_probability=0.8,
        volume_scale=1.0,
        mean_finalized_cases=250.0,
        mean_selected_cases=60.0,
        alignment_loss=0.0,
    )

    def fake_align_environment_families(*, output_dir, shared_cache_dir, config, execution=None):
        del shared_cache_dir, config, execution
        (output_dir / "environment_alignment.json").write_text(
            json.dumps(
                {"shared_cache_hits": 0, "fresh_evaluations": 0, "alignments": [asdict(alignment)]}
            ),
            encoding="utf-8",
        )
        return [alignment]

    def fake_compute_setting_record(
        *,
        setting,
        environment_alignments,
        reps,
        iteration_seed,
        scenarios,
        tau,
        execution_policy,
        shared_cache_dir=None,
    ):
        del environment_alignments, reps, iteration_seed, shared_cache_dir
        return build_setting_record(
            setting=setting,
            environments=[
                _environment(
                    family=family,
                    scenario=_scenario_key(kind=scenarios[0], weeks=family.weeks),
                    suffix=execution_policy.summary_mode,
                    specialty_l1=1.0,
                    specialty_max=0.2,
                    rater_l1=2.0,
                    load_max=1.0,
                    dyad_repeats=0.0,
                )
            ],
            tau=tau,
            bootstrap_cis_computed=execution_policy.compute_bootstrap_cis,
        )

    monkeypatch.setattr(
        "simulation.hyperparameter_search.align_environment_families",
        fake_align_environment_families,
    )
    monkeypatch.setattr(
        "simulation.hyperparameter_search._compute_setting_record", fake_compute_setting_record
    )

    shared_cache_dir = tmp_path / "shared-cache"
    parent_run_dir = tmp_path / "parent-run"
    expansion_run_dir = tmp_path / "expansion-run"
    base_config = _tiny_search_config(
        shortlist_size=1,
        max_refinement_rounds=0,
        shared_cache_dir=str(shared_cache_dir),
    )

    run_hyperparameter_search(
        output_dir=parent_run_dir,
        config=replace(base_config, sample_count=4),
    )
    run_hyperparameter_search(
        output_dir=expansion_run_dir,
        config=replace(base_config, sample_count=8, parent_run_dir=str(parent_run_dir)),
    )

    initial_progress = json.loads(
        (expansion_run_dir / "initial" / "stage_progress.json").read_text(encoding="utf-8")
    )
    summary = json.loads((expansion_run_dir / "search_summary.json").read_text(encoding="utf-8"))

    assert summary["expected_prefix_setting_count"] == 4
    assert initial_progress["shared_cache_hits"] == 4
    assert initial_progress["fresh_evaluations"] == 4
    assert summary["shared_setting_cache_hits"] == 4
    assert summary["fresh_setting_evaluations"] == 5


def test_serial_backend_runs_from_python_c_subprocess(tmp_path) -> None:
    script = f"""
from pathlib import Path
from simulation.hyperparameter_search import (
    ContributionSkew,
    HyperparameterSearchConfig,
    run_hyperparameter_search,
)
run_hyperparameter_search(
    output_dir=Path({str(tmp_path / "subprocess-run")!r}),
    config=HyperparameterSearchConfig(
        sample_count=1,
        initial_reps=1,
        environment_alignment_reps=1,
        final_reps=1,
        shortlist_size=1,
        max_refinement_rounds=0,
        max_workers=1,
        execution_backend="auto",
        scenarios=("balanced",),
        raters=(25,),
        study_weeks=(4,),
        specialty_concentration_levels=(0.35,),
        contribution_skews=(ContributionSkew(25, 60, 15),),
    ),
)
print("ok")
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        check=True,
        capture_output=True,
        text=True,
    )

    assert "ok" in result.stdout


def test_run_hyperparameter_search_raises_clear_error_for_malformed_manifest(tmp_path) -> None:
    (tmp_path / "manifest.json").write_text("{not-json", encoding="utf-8")

    with pytest.raises(ValueError, match="run manifest"):
        run_hyperparameter_search(
            output_dir=tmp_path,
            config=HyperparameterSearchConfig(
                sample_count=4,
                shortlist_size=1,
                max_refinement_rounds=1,
                max_workers=1,
                scenarios=("balanced",),
                raters=(25,),
                study_weeks=(4,),
                specialty_concentration_levels=(0.35,),
                contribution_skews=(ContributionSkew(25, 60, 15),),
                environment_alignment_reps=1,
                initial_reps=1,
                final_reps=1,
            ),
        )


def test_evaluate_settings_raises_clear_error_for_malformed_stage_manifest(tmp_path) -> None:
    family = EnvironmentFamily(25, 4, 0.4, ContributionSkew(25, 60, 15))
    alignment = _alignment(family=family)
    config = HyperparameterSearchConfig(
        sample_count=4,
        shortlist_size=1,
        max_refinement_rounds=1,
        max_workers=1,
        scenarios=("balanced",),
    )
    stage_dir = tmp_path / "initial"
    stage_dir.mkdir(parents=True, exist_ok=True)
    (stage_dir / "stage_manifest.json").write_text("{not-json", encoding="utf-8")

    with pytest.raises(ValueError, match="stage manifest"):
        evaluate_settings(
            stage_name="initial",
            settings=[_setting(y=(1, 2), b=(1, 1), d=(1, -1))],
            environment_alignments=[alignment],
            output_dir=tmp_path,
            shared_cache_dir=tmp_path / "_cache",
            reps=1,
            iteration_seed=42,
            config=config,
        )
