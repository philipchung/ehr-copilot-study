"""Workspace CLI entrypoints for simulation tasks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any, Literal, cast

import typer

from . import (
    HyperparameterSearchConfig,
    config_for_study_weeks,
    export_hyperparameter_search_diagnostics,
    export_hyperparameter_search_reports,
    generate_hyperparameter_search_visualizations,
    run_anes_matching_study,
    run_hyperparameter_search,
    scenarios_for_study_weeks,
)

app = typer.Typer(add_completion=False, no_args_is_help=True)

HYPERPARAMETER_SAMPLE_COUNT_HELP = (
    "Initial Sobol sample count. Default 1024; larger runs can reuse a smaller "
    "same-seed Sobol prefix parent when the generated settings match exactly."
)
HYPERPARAMETER_FRONTIER_GROWTH_HELP = (
    "Stop refinement early when frontier growth falls below this fraction "
    "and the regret improvements also satisfy their thresholds."
)
HYPERPARAMETER_LEXICOGRAPHIC_HELP = (
    "Stop refinement early when best lexicographic regret improves by less "
    "than this fraction and the other thresholds are also met."
)
HYPERPARAMETER_COMPOSITE_HELP = (
    "Stop refinement early when best composite regret improves by less "
    "than this fraction and the other thresholds are also met."
)
HYPERPARAMETER_MAX_WORKERS_HELP = (
    "Process workers for environment alignment and setting evaluation. "
    "Defaults to detected CPU cores."
)
HYPERPARAMETER_PARENT_RUN_HELP = (
    "Prior run directory to treat as the Sobol-prefix parent when expanding a "
    "smaller run to a larger one with the same seed and exact prefix settings."
)
HYPERPARAMETER_SHARED_CACHE_HELP = "Shared cache directory. Defaults alongside the run output."
HYPERPARAMETER_EXECUTION_BACKEND_HELP = (
    "Execution backend: auto resolves to serial for interactive "
    "or single-worker runs, else process."
)
HYPERPARAMETER_OUTPUT_DIR_HELP = (
    "Output directory. Defaults under .local/simulation/hyperparameter-search."
)


@app.callback()
def callback() -> None:
    """Workspace CLI entrypoints."""


def _path_outputs(outputs: dict[str, Any]) -> dict[str, str]:
    return {label: str(path) for label, path in outputs.items() if isinstance(path, Path)}


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@app.command("anes-matching")
def anes_matching(
    study_weeks: Annotated[
        int,
        typer.Option(help="Study duration in weeks/blocks. Supported: 4, 6, or 8."),
    ] = 6,
    scenario: Annotated[
        list[str] | None,
        typer.Option(
            "--scenario",
            help="Repeat to select one or more scenarios. Defaults to all scenarios.",
        ),
    ] = None,
    reps: Annotated[int, typer.Option(help="Number of repetitions per scenario.")] = 100,
    base_seed: Annotated[int, typer.Option(help="Base RNG seed for the study.")] = 42,
    output_dir: Annotated[
        Path | None,
        typer.Option(help="Output directory. Defaults under .local/simulation."),
    ] = None,
    write_traces: Annotated[
        bool,
        typer.Option(
            "--write-traces/--no-write-traces",
            help="Write per-decision and per-block traces.",
        ),
    ] = True,
    validation_mode: Annotated[
        str,
        typer.Option(help="Run validation mode: none, record_only, or strict."),
    ] = "strict",
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit a machine-readable JSON summary."),
    ] = False,
    verbose: Annotated[
        bool,
        typer.Option("--verbose/--quiet", help="Include extra artifact paths in stdout."),
    ] = False,
) -> None:
    if validation_mode not in {"none", "record_only", "strict"}:
        raise typer.BadParameter("validation_mode must be one of: none, record_only, strict")
    scenario_map = scenarios_for_study_weeks(weeks=study_weeks)
    if scenario:
        resolved_scenarios = [scenario_map[name] for name in scenario]
    else:
        resolved_scenarios = list(scenario_map.values())
    resolved_config = config_for_study_weeks(weeks=study_weeks)
    outputs = run_anes_matching_study(
        scenarios=resolved_scenarios,
        reps=reps,
        base_seed=base_seed,
        output_dir=output_dir,
        write_traces=write_traces,
        config=resolved_config,
        validation_mode=cast(Literal["none", "record_only", "strict"], validation_mode),
    )
    resolved_output_root = outputs["manifest"].parent
    path_outputs = _path_outputs(outputs)
    run_status = _load_json(outputs["run_status"]) if "run_status" in outputs else {}
    if json_output:
        typer.echo(
            json.dumps(
                {
                    "output_dir": str(resolved_output_root),
                    "manifest": path_outputs.get("manifest"),
                    "run_status": run_status,
                    "scenario_acceptance": path_outputs.get("scenario_acceptance"),
                    "scenario_summary": path_outputs.get("scenario_summary"),
                    "paths": path_outputs if verbose else None,
                },
                sort_keys=True,
            )
        )
        return
    typer.echo(f"Anes matching study complete. Outputs written under {resolved_output_root}.")
    typer.echo(
        f"Validation: {run_status.get('validation_mode', validation_mode)}; "
        f"passed={run_status.get('passed', validation_mode == 'none')}"
    )
    if "scenario_acceptance" in path_outputs:
        typer.echo(f"Acceptance summary: {path_outputs['scenario_acceptance']}")
    if verbose:
        for label, path in sorted(path_outputs.items()):
            typer.echo(f"- {label}: {path}")


@app.command("anes-matching-hyperparameter-search")
def anes_matching_hyperparameter_search(
    sample_count: Annotated[
        int,
        typer.Option(help=HYPERPARAMETER_SAMPLE_COUNT_HELP),
    ] = 1024,
    initial_reps: Annotated[
        int,
        typer.Option(
            help="Per-environment repetitions for the initial Sobol and refinement passes."
        ),
    ] = 10,
    environment_alignment_reps: Annotated[
        int,
        typer.Option(help="Per-family repetitions for environment alignment."),
    ] = 10,
    final_reps: Annotated[
        int,
        typer.Option(help="Per-environment repetitions for final shortlist confirmation."),
    ] = 100,
    shortlist_size: Annotated[
        int,
        typer.Option(
            help="Number of frontier settings to carry into the final confirmation stage."
        ),
    ] = 10,
    max_refinement_rounds: Annotated[
        int,
        typer.Option(
            help=(
                "Maximum one-step local refinement rounds in latent "
                "gate/bucket space around the current Pareto frontier."
            )
        ),
    ] = 12,
    frontier_growth_stop_threshold: Annotated[
        float,
        typer.Option(help=HYPERPARAMETER_FRONTIER_GROWTH_HELP),
    ] = 0.05,
    lexicographic_improvement_stop_threshold: Annotated[
        float,
        typer.Option(help=HYPERPARAMETER_LEXICOGRAPHIC_HELP),
    ] = 0.02,
    composite_improvement_stop_threshold: Annotated[
        float,
        typer.Option(help=HYPERPARAMETER_COMPOSITE_HELP),
    ] = 0.02,
    max_workers: Annotated[
        int | None,
        typer.Option(help=HYPERPARAMETER_MAX_WORKERS_HELP),
    ] = None,
    base_seed: Annotated[
        int, typer.Option(help="Base RNG seed for Sobol generation and search evaluation.")
    ] = 42,
    parent_run_dir: Annotated[
        Path | None,
        typer.Option(help=HYPERPARAMETER_PARENT_RUN_HELP),
    ] = None,
    shared_cache_dir: Annotated[
        Path | None,
        typer.Option(help=HYPERPARAMETER_SHARED_CACHE_HELP),
    ] = None,
    execution_backend: Annotated[
        str,
        typer.Option(help=HYPERPARAMETER_EXECUTION_BACKEND_HELP),
    ] = "auto",
    output_dir: Annotated[
        Path | None,
        typer.Option(help=HYPERPARAMETER_OUTPUT_DIR_HELP),
    ] = None,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit a machine-readable JSON summary."),
    ] = False,
    verbose: Annotated[
        bool,
        typer.Option("--verbose/--quiet", help="Include extra artifact paths in stdout."),
    ] = False,
) -> None:
    config = HyperparameterSearchConfig(
        sample_count=sample_count,
        initial_reps=initial_reps,
        environment_alignment_reps=environment_alignment_reps,
        final_reps=final_reps,
        shortlist_size=shortlist_size,
        max_refinement_rounds=max_refinement_rounds,
        frontier_growth_stop_threshold=frontier_growth_stop_threshold,
        lexicographic_improvement_stop_threshold=lexicographic_improvement_stop_threshold,
        composite_improvement_stop_threshold=composite_improvement_stop_threshold,
        max_workers=max_workers,
        base_seed=base_seed,
        parent_run_dir=str(parent_run_dir) if parent_run_dir else None,
        shared_cache_dir=str(shared_cache_dir) if shared_cache_dir else None,
        execution_backend=execution_backend,
    )
    outputs = run_hyperparameter_search(output_dir=output_dir, config=config)
    resolved_output_root = outputs["manifest"].parent
    path_outputs = _path_outputs(outputs)
    manifest = _load_json(outputs["manifest"])
    summary = _load_json(outputs["search_summary"])
    if json_output:
        typer.echo(
            json.dumps(
                {
                    "output_dir": str(resolved_output_root),
                    "manifest": path_outputs.get("manifest"),
                    "search_summary": path_outputs.get("search_summary"),
                    "shared_cache_dir": summary.get("shared_cache_dir"),
                    "requested_backend": summary.get("requested_backend"),
                    "resolved_backend": summary.get("resolved_backend"),
                    "selected_setting_key": (summary.get("selected_setting") or {}).get(
                        "setting_key"
                    ),
                    "expected_prefix_setting_count": summary.get("expected_prefix_setting_count"),
                    "shared_setting_cache_hits": summary.get("shared_setting_cache_hits"),
                    "fresh_setting_evaluations": summary.get("fresh_setting_evaluations"),
                    "paths": path_outputs if verbose else None,
                },
                sort_keys=True,
            )
        )
        return
    typer.echo(
        "Anes matching hyperparameter search complete. "
        f"Outputs written under {resolved_output_root}."
    )
    typer.echo(
        f"Backend: {summary.get('resolved_backend', manifest['execution']['resolved_backend'])}; "
        f"selected={((summary.get('selected_setting') or {}).get('setting_key'))}"
    )
    typer.echo(f"Shared cache: {summary.get('shared_cache_dir')}")
    if verbose:
        for label, path in sorted(path_outputs.items()):
            typer.echo(f"- {label}: {path}")


@app.command("anes-matching-hyperparameter-search-export-reports")
def anes_matching_hyperparameter_search_export_reports(
    run_dir: Annotated[
        Path,
        typer.Option(help="Completed hyperparameter-search run directory."),
    ],
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit a machine-readable JSON summary."),
    ] = False,
    verbose: Annotated[
        bool,
        typer.Option("--verbose/--quiet", help="Include extra artifact paths in stdout."),
    ] = False,
) -> None:
    outputs = export_hyperparameter_search_reports(run_dir=run_dir)
    outputs.update(export_hyperparameter_search_diagnostics(run_dir=run_dir))
    path_outputs = _path_outputs(outputs)
    if json_output:
        typer.echo(
            json.dumps(
                {
                    "run_dir": str(run_dir),
                    "reports_dir": str(run_dir / "reports"),
                    "paths": path_outputs if verbose else None,
                },
                sort_keys=True,
            )
        )
        return
    typer.echo(f"Hyperparameter search reports written under {run_dir / 'reports'}.")
    if verbose:
        for label, path in sorted(path_outputs.items()):
            typer.echo(f"- {label}: {path}")


@app.command("anes-matching-hyperparameter-search-visualize")
def anes_matching_hyperparameter_search_visualize(
    run_dir: Annotated[
        Path,
        typer.Option(help="Completed hyperparameter-search run directory."),
    ],
    output_dir: Annotated[
        Path | None,
        typer.Option(
            help="Visualization bundle directory. Defaults under <run_dir>/visualizations/."
        ),
    ] = None,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit a machine-readable JSON summary."),
    ] = False,
    verbose: Annotated[
        bool,
        typer.Option("--verbose/--quiet", help="Include per-plot artifact paths in stdout."),
    ] = False,
) -> None:
    bundle = generate_hyperparameter_search_visualizations(run_dir=run_dir, output_dir=output_dir)
    if json_output:
        typer.echo(
            json.dumps(
                {
                    "run_dir": str(run_dir),
                    "output_dir": str(bundle.output_dir),
                    "index": str(bundle.index),
                    "manifest": str(bundle.manifest),
                    "paths": {label: str(path) for label, path in sorted(bundle.files.items())}
                    if verbose
                    else None,
                },
                sort_keys=True,
            )
        )
        return
    typer.echo(f"Hyperparameter search visualizations written under {bundle.output_dir}.")
    typer.echo(f"Index: {bundle.index}")
    if verbose:
        for label, path in sorted(bundle.files.items()):
            typer.echo(f"- {label}: {path}")


def main() -> None:
    app()


__all__ = ["app", "main"]


if __name__ == "__main__":
    main()
