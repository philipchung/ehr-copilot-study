"""Visualization bundle for hyperparameter-search final confirmation artifacts."""

from __future__ import annotations

import csv
import html
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PLOT_ROOT_NAME = "visualizations"
PLOT_BUNDLE_NAME = "hyperparameter_search_analysis"

SUBSET_TERMS = ("x", "y", "z")
PLANNER_TERMS = ("a", "b", "c", "d")
ALL_TERMS = SUBSET_TERMS + PLANNER_TERMS
SCATTER_METRICS = {
    "worst_planner_load_deviation_max": "Worst load max",
    "worst_planner_reciprocal_dyad_penalty_max": "Worst reciprocal dyad max",
    "avg_planner_directed_dyad_repeat_count": "Avg directed dyad repeats",
    "worst_subset_anes_a_rater_l1_deviation": "Worst Anes-A L1",
    "worst_subset_specialty_l1_deviation": "Worst specialty L1",
    "avg_abs_target_subset_fraction_gap": "Avg abs target gap",
}
REGRET_COLUMNS = [
    ("lexicographic_regret_subset_specialty_l1", "Subset\nL1"),
    ("lexicographic_regret_subset_specialty_max_abs", "Subset\nmax"),
    ("lexicographic_regret_subset_anes_a_rater_l1", "Anes-A\nL1"),
    ("lexicographic_regret_planner_load_max", "Load\nmax"),
    ("lexicographic_regret_directed_dyad", "Directed\ndyad"),
    ("lexicographic_regret_reciprocal_dyad_max", "Reciprocal\ndyad"),
    ("lexicographic_regret_abs_target_subset_fraction_gap", "Target\ngap"),
    ("composite_regret_worst_case", "Composite\nworst"),
    ("composite_regret_average", "Composite\navg"),
]
PLANNER_COLORS = {
    "a": "#2563eb",
    "b": "#dc2626",
    "c": "#8b5cf6",
    "d": "#059669",
}
CONTEXT_COLOR = "#cbd5e1"
FRONTIER_COLOR = "#1d4ed8"
SELECTED_COLOR = "#b91c1c"
ALIAS_COLOR = "#d97706"
TEXT_COLOR = "#0f172a"
GRID_COLOR = "#e2e8f0"
AXIS_COLOR = "#475569"
NEIGHBOR_BETTER = "#16a34a"
NEIGHBOR_WORSE = "#ea580c"
NEIGHBOR_MIXED = "#0284c7"


@dataclass(frozen=True)
class MetricCI:
    point: float
    lower: float
    upper: float
    environment_key: str


@dataclass(frozen=True)
class CandidateRecord:
    rank: int
    setting_key: str
    status: str
    selected: bool
    decoded_weights: dict[str, float]
    aggregated: dict[str, float]
    lexicographic_regret: dict[str, float]
    composite_regret_worst_case: float
    composite_regret_average: float
    alias_group: str
    alias_group_size: int
    difficult_environment_ci_widths: dict[str, float]
    metric_cis: dict[str, MetricCI]

    @property
    def label(self) -> str:
        suffix = "*" if self.selected else ""
        return f"#{self.rank}{suffix}"


@dataclass(frozen=True)
class ContextRecord:
    setting_key: str
    stage_label: str
    aggregated: dict[str, float]


@dataclass(frozen=True)
class NeighborRecord:
    setting_key: str
    change_label: str
    aggregated: dict[str, float]
    composite_regret: float


@dataclass(frozen=True)
class PlotBundle:
    output_dir: Path
    index: Path
    manifest: Path
    files: dict[str, Path]


class Scale:
    def __init__(self, domain_min: float, domain_max: float, range_min: float, range_max: float):
        if math.isclose(domain_min, domain_max):
            pad = max(abs(domain_min) * 0.05, 1.0)
            domain_min -= pad
            domain_max += pad
        self.domain_min = domain_min
        self.domain_max = domain_max
        self.range_min = range_min
        self.range_max = range_max

    def __call__(self, value: float) -> float:
        fraction = (value - self.domain_min) / (self.domain_max - self.domain_min)
        return self.range_min + fraction * (self.range_max - self.range_min)


def generate_hyperparameter_search_visualizations(
    *, run_dir: Path, output_dir: Path | None = None
) -> PlotBundle:
    if not run_dir.exists():
        raise FileNotFoundError(f"Run directory does not exist: {run_dir}")
    reports_dir = run_dir / "reports"
    candidates_csv = reports_dir / "final_confirmation_candidates.csv"
    search_summary_path = run_dir / "search_summary.json"
    if not candidates_csv.exists() or not search_summary_path.exists():
        raise FileNotFoundError(
            "Expected final confirmation artifacts are missing. "
            f"Need {candidates_csv} and {search_summary_path}."
        )

    resolved_output_dir = output_dir or (run_dir / PLOT_ROOT_NAME / PLOT_BUNDLE_NAME)
    resolved_output_dir.mkdir(parents=True, exist_ok=True)
    analyses_dirs = {
        "subset_selection": resolved_output_dir / "subset_selection",
        "planner_composition": resolved_output_dir / "planner_composition",
        "frontier_tradeoffs": resolved_output_dir / "frontier_tradeoffs",
        "regret_analysis": resolved_output_dir / "regret_analysis",
        "neighborhood_analysis": resolved_output_dir / "neighborhood_analysis",
    }
    for path in analyses_dirs.values():
        path.mkdir(parents=True, exist_ok=True)

    search_summary = _read_json(search_summary_path)
    selected_setting_key = str((search_summary.get("selected_setting") or {}).get("setting_key"))
    candidates = _load_final_candidates(run_dir=run_dir, selected_setting_key=selected_setting_key)
    context_records = _load_frontier_history(run_dir=run_dir, candidates=candidates)
    neighbor_records, selected_preconfirmation = _load_neighborhood_context(
        run_dir=run_dir,
        selected_setting_key=selected_setting_key,
    )

    files: dict[str, Path] = {}

    subset_plot = analyses_dirs["subset_selection"] / "decoded_subset_ternary.svg"
    subset_plot.write_text(_plot_subset_ternary(candidates), encoding="utf-8")
    files["subset_ternary"] = subset_plot

    planner_bar = analyses_dirs["planner_composition"] / "planner_weights_stacked.svg"
    planner_bar.write_text(_plot_planner_stacked_bars(candidates), encoding="utf-8")
    files["planner_stacked_bars"] = planner_bar

    planner_parallel = analyses_dirs["planner_composition"] / "planner_weights_parallel.svg"
    planner_parallel.write_text(_plot_planner_parallel_coordinates(candidates), encoding="utf-8")
    files["planner_parallel_coordinates"] = planner_parallel

    planner_projection = analyses_dirs["planner_composition"] / "planner_weight_projections.svg"
    planner_projection.write_text(_plot_planner_weight_projections(candidates), encoding="utf-8")
    files["planner_weight_projections"] = planner_projection

    frontier_panels = analyses_dirs["frontier_tradeoffs"] / "frontier_tradeoff_panels.svg"
    frontier_panels.write_text(
        _plot_frontier_tradeoff_panels(candidates, context_records),
        encoding="utf-8",
    )
    files["frontier_tradeoff_panels"] = frontier_panels

    frontier_ci = analyses_dirs["frontier_tradeoffs"] / "load_vs_reciprocal_with_ci.svg"
    frontier_ci.write_text(_plot_frontier_error_bars(candidates), encoding="utf-8")
    files["frontier_error_bars"] = frontier_ci

    regret_heatmap = analyses_dirs["regret_analysis"] / "confirmed_frontier_regret_heatmap.svg"
    regret_heatmap.write_text(_plot_regret_heatmap(candidates), encoding="utf-8")
    files["regret_heatmap"] = regret_heatmap

    neighborhood = analyses_dirs["neighborhood_analysis"] / "selected_neighborhood.svg"
    neighborhood.write_text(
        _plot_selected_neighborhood(selected_preconfirmation, neighbor_records),
        encoding="utf-8",
    )
    files["selected_neighborhood"] = neighborhood

    notes = _build_notes(
        run_dir=run_dir,
        selected_setting_key=selected_setting_key,
        context_records=context_records,
        neighbor_records=neighbor_records,
    )
    readme = resolved_output_dir / "README.md"
    readme.write_text(notes, encoding="utf-8")
    files["readme"] = readme

    index = resolved_output_dir / "index.html"
    index.write_text(
        _build_index_html(
            run_dir=run_dir,
            selected_setting_key=selected_setting_key,
            output_dir=resolved_output_dir,
            files=files,
        ),
        encoding="utf-8",
    )

    manifest = resolved_output_dir / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "run_dir": str(run_dir),
                "selected_setting_key": selected_setting_key,
                "plot_bundle": str(index),
                "plots": {name: str(path) for name, path in sorted(files.items())},
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    return PlotBundle(output_dir=resolved_output_dir, index=index, manifest=manifest, files=files)


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_final_candidates(*, run_dir: Path, selected_setting_key: str) -> list[CandidateRecord]:
    rows_path = run_dir / "reports" / "final_confirmation_candidates.csv"
    raw_rows = list(csv.DictReader(rows_path.open(encoding="utf-8", newline="")))
    alias_counts: dict[str, int] = {}
    alias_keys: dict[str, str] = {}
    for row in raw_rows:
        alias_group = _decoded_alias_group(row)
        alias_keys[row["setting_key"]] = alias_group
        alias_counts[alias_group] = alias_counts.get(alias_group, 0) + 1

    candidates: list[CandidateRecord] = []
    for row in raw_rows:
        setting_key = row["setting_key"]
        summary = _read_json(run_dir / "final_confirmation" / setting_key / "setting_summary.json")
        candidates.append(
            CandidateRecord(
                rank=int(row["rank"]),
                setting_key=setting_key,
                status=row["status"],
                selected=setting_key == selected_setting_key,
                decoded_weights={term: float(row[f"decoded_{term}_weight"]) for term in ALL_TERMS},
                aggregated={
                    "worst_subset_specialty_l1_deviation": float(
                        row["aggregated_worst_subset_specialty_l1"]
                    ),
                    "worst_subset_specialty_max_abs_deviation": float(
                        row["aggregated_worst_subset_specialty_max_abs"]
                    ),
                    "worst_subset_anes_a_rater_l1_deviation": float(
                        row["aggregated_worst_subset_anes_a_rater_l1"]
                    ),
                    "worst_planner_load_deviation_max": float(
                        row["aggregated_worst_planner_load_max"]
                    ),
                    "avg_planner_directed_dyad_repeat_count": float(
                        row["aggregated_avg_directed_dyad_repeat_count"]
                    ),
                    "worst_planner_reciprocal_dyad_penalty_max": float(
                        row["aggregated_worst_planner_reciprocal_dyad_max"]
                    ),
                    "avg_abs_target_subset_fraction_gap": float(
                        row["aggregated_avg_abs_target_subset_fraction_gap"]
                    ),
                    "avg_planner_load_deviation_total": float(
                        summary["aggregated"]["avg_planner_load_deviation_total"]
                    ),
                },
                lexicographic_regret={
                    column: float(row[column])
                    for column, _ in REGRET_COLUMNS
                    if column.startswith("lexicographic_")
                },
                composite_regret_worst_case=float(row["composite_regret_worst_case"]),
                composite_regret_average=float(row["composite_regret_average"]),
                alias_group=alias_keys[setting_key],
                alias_group_size=alias_counts[alias_keys[setting_key]],
                difficult_environment_ci_widths={
                    key: float(value)
                    for key, value in summary["aggregated"][
                        "difficult_environment_ci_widths"
                    ].items()
                },
                metric_cis={
                    metric: _worst_metric_ci(summary["environments"], metric)
                    for metric in (
                        "subset_specialty_l1_deviation",
                        "subset_specialty_max_abs_deviation",
                        "subset_anes_a_rater_l1_deviation",
                        "planner_load_deviation_max",
                        "planner_directed_dyad_repeat_count",
                        "planner_reciprocal_dyad_penalty_max",
                        "target_subset_fraction_gap",
                    )
                },
            )
        )
    return sorted(candidates, key=lambda candidate: candidate.rank)


def _decoded_alias_group(row: dict[str, str]) -> str:
    parts = [f"{term}={float(row[f'decoded_{term}_weight']):.6f}" for term in ALL_TERMS]
    return "|".join(parts)


def _worst_metric_ci(environments: list[dict[str, Any]], metric: str) -> MetricCI:
    if metric == "target_subset_fraction_gap":
        best = max(environments, key=lambda row: abs(float(row[metric]["mean"])))
    else:
        best = max(environments, key=lambda row: float(row[metric]["mean"]))
    metric_payload = best[metric]
    return MetricCI(
        point=float(metric_payload["mean"]),
        lower=float(metric_payload["mean_ci_lower"]),
        upper=float(metric_payload["mean_ci_upper"]),
        environment_key=str(best["environment_key"]),
    )


def _load_frontier_history(
    *, run_dir: Path, candidates: list[CandidateRecord]
) -> list[ContextRecord]:
    candidate_keys = {candidate.setting_key for candidate in candidates}
    seen: dict[str, ContextRecord] = {}
    frontier_paths = sorted(run_dir.glob("*_frontier.json"))
    frontier_paths = sorted(frontier_paths, key=_stage_sort_key)
    for path in frontier_paths:
        stage_label = _stage_label(path.name)
        if stage_label == "Final":
            continue
        stage_dir = run_dir / _stage_directory_name(path.name)
        frontier_keys = _sample_frontier_setting_keys(path, limit=32)
        for setting_key in frontier_keys:
            if setting_key in candidate_keys:
                continue
            summary_path = stage_dir / setting_key / "setting_summary.json"
            if not summary_path.exists():
                continue
            summary = _read_json(summary_path)
            seen[setting_key] = ContextRecord(
                setting_key=setting_key,
                stage_label=stage_label,
                aggregated={
                    "worst_subset_specialty_l1_deviation": float(
                        summary["aggregated"]["worst_subset_specialty_l1_deviation"]
                    ),
                    "worst_subset_anes_a_rater_l1_deviation": float(
                        summary["aggregated"]["worst_subset_anes_a_rater_l1_deviation"]
                    ),
                    "worst_planner_load_deviation_max": float(
                        summary["aggregated"]["worst_planner_load_deviation_max"]
                    ),
                    "avg_planner_directed_dyad_repeat_count": float(
                        summary["aggregated"]["avg_planner_directed_dyad_repeat_count"]
                    ),
                    "worst_planner_reciprocal_dyad_penalty_max": float(
                        summary["aggregated"]["worst_planner_reciprocal_dyad_penalty_max"]
                    ),
                    "avg_abs_target_subset_fraction_gap": float(
                        summary["aggregated"]["avg_abs_target_subset_fraction_gap"]
                    ),
                },
            )
    return sorted(seen.values(), key=lambda record: record.setting_key)


def _stage_directory_name(frontier_filename: str) -> str:
    if frontier_filename == "initial_frontier.json":
        return "initial"
    match = re.fullmatch(r"(refinement_round_\d+)_frontier\.json", frontier_filename)
    if match is None:
        raise ValueError(f"Unsupported frontier file: {frontier_filename}")
    return match.group(1)


def _sample_frontier_setting_keys(path: Path, *, limit: int) -> list[str]:
    prefix = _frontier_prefix_text(path)
    match = re.search(
        r'"frontier_setting_keys"\s*:\s*(\[[\s\S]*?\])\s*,\s*"records"\s*:',
        prefix,
    )
    if match is None:
        return []
    frontier_keys = json.loads(match.group(1))
    if len(frontier_keys) <= limit:
        return frontier_keys
    step = max(1, len(frontier_keys) // limit)
    sampled = frontier_keys[::step][:limit]
    if frontier_keys[-1] not in sampled:
        sampled[-1] = frontier_keys[-1]
    return sampled


def _frontier_prefix_text(path: Path) -> str:
    marker = '"records"'
    with path.open("r", encoding="utf-8") as handle:
        chunks: list[str] = []
        while True:
            chunk = handle.read(262144)
            if not chunk:
                break
            chunks.append(chunk)
            if marker in chunk or marker in "".join(chunks[-2:]):
                break
    return "".join(chunks)


def _load_neighborhood_context(
    *, run_dir: Path, selected_setting_key: str
) -> tuple[list[NeighborRecord], ContextRecord]:
    stages = _available_setting_stages(run_dir)
    selected_path = None
    selected_stage = ""
    for stage in reversed(stages):
        if stage == "final_confirmation":
            continue
        candidate_path = run_dir / stage / selected_setting_key / "setting_summary.json"
        if candidate_path.exists():
            selected_path = candidate_path
            selected_stage = stage
            break
    if selected_path is None:
        raise FileNotFoundError(
            "Unable to locate a pre-final selected setting summary for neighborhood analysis."
        )
    selected_summary = _read_json(selected_path)
    selected_record = ContextRecord(
        setting_key=selected_setting_key,
        stage_label=_stage_label(selected_stage),
        aggregated={
            "worst_planner_load_deviation_max": float(
                selected_summary["aggregated"]["worst_planner_load_deviation_max"]
            ),
            "worst_planner_reciprocal_dyad_penalty_max": float(
                selected_summary["aggregated"]["worst_planner_reciprocal_dyad_penalty_max"]
            ),
            "avg_planner_directed_dyad_repeat_count": float(
                selected_summary["aggregated"]["avg_planner_directed_dyad_repeat_count"]
            ),
            "composite_regret": _composite_worst_case(selected_summary["composite_regret"]),
        },
    )

    selected_setting = _parse_setting_key(selected_setting_key)
    neighbors: list[NeighborRecord] = []
    for neighbor_setting, change_label in _one_step_neighbors(selected_setting):
        neighbor_key = _encode_setting_key(neighbor_setting)
        found_path = None
        for stage in reversed(stages):
            if stage == "final_confirmation":
                continue
            candidate_path = run_dir / stage / neighbor_key / "setting_summary.json"
            if candidate_path.exists():
                found_path = candidate_path
                break
        if found_path is None:
            continue
        summary = _read_json(found_path)
        neighbors.append(
            NeighborRecord(
                setting_key=neighbor_key,
                change_label=change_label,
                aggregated={
                    "worst_planner_load_deviation_max": float(
                        summary["aggregated"]["worst_planner_load_deviation_max"]
                    ),
                    "worst_planner_reciprocal_dyad_penalty_max": float(
                        summary["aggregated"]["worst_planner_reciprocal_dyad_penalty_max"]
                    ),
                    "avg_planner_directed_dyad_repeat_count": float(
                        summary["aggregated"]["avg_planner_directed_dyad_repeat_count"]
                    ),
                },
                composite_regret=_composite_worst_case(summary["composite_regret"]),
            )
        )
    neighbors.sort(key=lambda neighbor: neighbor.change_label)
    return neighbors, selected_record


def _composite_worst_case(payload: Any) -> float:
    if isinstance(payload, dict):
        return float(payload["worst_case"])
    return float(payload)


def _available_setting_stages(run_dir: Path) -> list[str]:
    stages = ["initial"]
    stages.extend(
        sorted(
            path.name
            for path in run_dir.iterdir()
            if path.is_dir() and re.fullmatch(r"refinement_round_\d+", path.name)
        )
    )
    if (run_dir / "final_confirmation").is_dir():
        stages.append("final_confirmation")
    return stages


def _stage_sort_key(path: Path) -> tuple[int, int]:
    if path.name == "initial_frontier.json":
        return (0, 0)
    if path.name == "final_confirmation_frontier.json":
        return (2, 0)
    match = re.fullmatch(r"refinement_round_(\d+)_frontier\.json", path.name)
    if match:
        return (1, int(match.group(1)))
    return (3, 0)


def _stage_label(stage_name: str) -> str:
    if stage_name == "initial_frontier.json" or stage_name == "initial":
        return "Initial"
    if stage_name == "final_confirmation_frontier.json" or stage_name == "final_confirmation":
        return "Final"
    match = re.fullmatch(r"refinement_round_(\d+)(?:_frontier\.json)?", stage_name)
    if match:
        return f"R{int(match.group(1))}"
    return stage_name


def _parse_setting_key(setting_key: str) -> dict[str, dict[str, int]]:
    parsed: dict[str, dict[str, int]] = {}
    for token in setting_key.split("_"):
        match = re.fullmatch(r"([xyzabcd])([01])-(-?\d+)", token)
        if match is None:
            raise ValueError(f"Unexpected setting token: {token}")
        term, active, bucket = match.groups()
        parsed[term] = {"active": int(active), "bucket": int(bucket)}
    return parsed


def _encode_setting_key(setting: dict[str, dict[str, int]]) -> str:
    return "_".join(
        f"{term}{setting[term]['active']}-{setting[term]['bucket']}" for term in ALL_TERMS
    )


def _one_step_neighbors(
    setting: dict[str, dict[str, int]],
) -> list[tuple[dict[str, dict[str, int]], str]]:
    neighbors: list[tuple[dict[str, dict[str, int]], str]] = []
    for term in ALL_TERMS:
        updated = {key: value.copy() for key, value in setting.items()}
        current = updated[term]
        if current["active"] == 1:
            current["active"] = 0
            current["bucket"] = 0
            if _groups_nonempty(updated):
                neighbors.append((updated, f"{term.upper()} off"))
        else:
            current["active"] = 1
            current["bucket"] = 0
            if _groups_nonempty(updated):
                neighbors.append((updated, f"{term.upper()} on"))

        if setting[term]["active"] == 1:
            for delta in (-1, 1):
                bucket = setting[term]["bucket"] + delta
                if bucket < -6 or bucket > 6:
                    continue
                updated = {key: value.copy() for key, value in setting.items()}
                updated[term]["bucket"] = bucket
                label = f"{term.upper()} {'+' if delta > 0 else '-'}1"
                neighbors.append((updated, label))
    return neighbors


def _groups_nonempty(setting: dict[str, dict[str, int]]) -> bool:
    subset_active = any(setting[term]["active"] == 1 for term in SUBSET_TERMS)
    planner_active = any(setting[term]["active"] == 1 for term in PLANNER_TERMS)
    return subset_active and planner_active


def _svg_header(*, width: int, height: int) -> list[str]:
    return [
        (
            f"<svg xmlns='http://www.w3.org/2000/svg' width='{width}' "
            f"height='{height}' viewBox='0 0 {width} {height}'>"
        ),
        "<style>",
        (
            "text { font-family: ui-sans-serif, -apple-system, BlinkMacSystemFont, "
            "Segoe UI, sans-serif; fill: #0f172a; }"
        ),
        ".axis { stroke: #475569; stroke-width: 1.2; }",
        ".grid { stroke: #e2e8f0; stroke-width: 1; }",
        ".muted { fill: #475569; }",
        ".caption { fill: #475569; font-size: 12px; }",
        ".small { font-size: 11px; fill: #475569; }",
        "</style>",
    ]


def _svg_text(
    *,
    x: float,
    y: float,
    text: str,
    font_size: int = 12,
    anchor: str | None = None,
    weight: str | None = None,
    css_class: str | None = None,
    fill: str | None = None,
) -> str:
    attributes = [f"x='{x:.1f}'", f"y='{y:.1f}'", f"font-size='{font_size}'"]
    if anchor is not None:
        attributes.append(f"text-anchor='{anchor}'")
    if weight is not None:
        attributes.append(f"font-weight='{weight}'")
    if css_class is not None:
        attributes.append(f"class='{css_class}'")
    if fill is not None:
        attributes.append(f"fill='{fill}'")
    return f"<text {' '.join(attributes)}>{html.escape(text)}</text>"


def _svg_line(
    *,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    stroke: str = AXIS_COLOR,
    stroke_width: float = 1.0,
    dasharray: str | None = None,
) -> str:
    attributes = [
        f"x1='{x1:.1f}'",
        f"y1='{y1:.1f}'",
        f"x2='{x2:.1f}'",
        f"y2='{y2:.1f}'",
        f"stroke='{stroke}'",
        f"stroke-width='{stroke_width:.2f}'",
    ]
    if dasharray is not None:
        attributes.append(f"stroke-dasharray='{dasharray}'")
    return f"<line {' '.join(attributes)} />"


def _svg_rect(
    *,
    x: float,
    y: float,
    width: float,
    height: float,
    fill: str,
    stroke: str | None = None,
    stroke_width: float = 1.0,
    rx: float | None = None,
    opacity: float | None = None,
) -> str:
    attributes = [
        f"x='{x:.1f}'",
        f"y='{y:.1f}'",
        f"width='{width:.1f}'",
        f"height='{height:.1f}'",
        f"fill='{fill}'",
    ]
    if stroke is not None:
        attributes.append(f"stroke='{stroke}'")
        attributes.append(f"stroke-width='{stroke_width:.2f}'")
    if rx is not None:
        attributes.append(f"rx='{rx:.1f}'")
    if opacity is not None:
        attributes.append(f"opacity='{opacity:.3f}'")
    return f"<rect {' '.join(attributes)} />"


def _svg_circle(
    *,
    cx: float,
    cy: float,
    r: float,
    fill: str,
    stroke: str | None = None,
    stroke_width: float = 1.0,
    opacity: float | None = None,
) -> str:
    attributes = [f"cx='{cx:.1f}'", f"cy='{cy:.1f}'", f"r='{r:.1f}'", f"fill='{fill}'"]
    if stroke is not None:
        attributes.append(f"stroke='{stroke}'")
        attributes.append(f"stroke-width='{stroke_width:.2f}'")
    if opacity is not None:
        attributes.append(f"opacity='{opacity:.3f}'")
    return f"<circle {' '.join(attributes)} />"


def _svg_polyline(*, points: list[tuple[float, float]], stroke: str, stroke_width: float) -> str:
    payload = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    return (
        f"<polyline points='{payload}' fill='none' stroke='{stroke}' "
        f"stroke-width='{stroke_width:.2f}' />"
    )


def _svg_polygon(*, points: list[tuple[float, float]], fill: str, stroke: str) -> str:
    payload = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    return f"<polygon points='{payload}' fill='{fill}' stroke='{stroke}' stroke-width='1.2' />"


def _plot_subset_ternary(candidates: list[CandidateRecord]) -> str:
    width, height = 900, 620
    left = (150.0, 500.0)
    right = (750.0, 500.0)
    top = (450.0, 110.0)
    parts = _svg_header(width=width, height=height)
    parts.append(
        _svg_text(
            x=40, y=40, text="Subset Selection: decoded X/Y/Z weights", font_size=22, weight="700"
        )
    )
    parts.append(
        _svg_text(
            x=40,
            y=62,
            text=(
                "Confirmed frontier candidates plotted in decoded simplex coordinates. "
                "Alias-equivalent policies are ringed in amber."
            ),
            font_size=12,
            css_class="caption",
        )
    )
    parts.append(_svg_polygon(points=[left, right, top], fill="#f8fafc", stroke=GRID_COLOR))

    for fraction in (0.25, 0.5, 0.75):
        a = _ternary_point(fraction, 1 - fraction, 0.0, left, right, top)
        b = _ternary_point(fraction, 0.0, 1 - fraction, left, right, top)
        c = _ternary_point(0.0, fraction, 1 - fraction, left, right, top)
        parts.append(
            _svg_line(x1=a[0], y1=a[1], x2=b[0], y2=b[1], stroke=GRID_COLOR, dasharray="4 4")
        )
        parts.append(
            _svg_line(x1=a[0], y1=a[1], x2=c[0], y2=c[1], stroke=GRID_COLOR, dasharray="4 4")
        )
        parts.append(
            _svg_line(x1=b[0], y1=b[1], x2=c[0], y2=c[1], stroke=GRID_COLOR, dasharray="4 4")
        )

    parts.append(_svg_text(x=left[0] - 28, y=left[1] + 22, text="X", font_size=18, weight="700"))
    parts.append(_svg_text(x=right[0] + 28, y=right[1] + 22, text="Y", font_size=18, weight="700"))
    parts.append(
        _svg_text(x=top[0], y=top[1] - 22, text="Z", font_size=18, anchor="middle", weight="700")
    )
    parts.append(_svg_text(x=left[0] - 24, y=left[1] + 42, text="Target fraction", font_size=12))
    parts.append(
        _svg_text(x=right[0] + 24, y=right[1] + 42, text="Specialty balance", font_size=12)
    )
    parts.append(
        _svg_text(
            x=top[0], y=top[1] - 42, text="Anes-A proportionality", font_size=12, anchor="middle"
        )
    )

    alias_offsets: dict[str, int] = {}
    for candidate in candidates:
        alias_index = alias_offsets.get(candidate.alias_group, 0)
        alias_offsets[candidate.alias_group] = alias_index + 1
        cx, cy = _ternary_point(
            candidate.decoded_weights["x"],
            candidate.decoded_weights["y"],
            candidate.decoded_weights["z"],
            left,
            right,
            top,
        )
        if candidate.alias_group_size > 1:
            angle = alias_index * (2 * math.pi / candidate.alias_group_size)
            cx += math.cos(angle) * 10
            cy += math.sin(angle) * 10
        fill = SELECTED_COLOR if candidate.selected else FRONTIER_COLOR
        stroke = ALIAS_COLOR if candidate.alias_group_size > 1 else "#ffffff"
        stroke_width = 4 if candidate.alias_group_size > 1 else 2
        parts.append(
            _svg_circle(cx=cx, cy=cy, r=10, fill=fill, stroke=stroke, stroke_width=stroke_width)
        )
        parts.append(
            _svg_text(
                x=cx,
                y=cy + 4,
                text=candidate.label,
                font_size=10,
                anchor="middle",
                fill="#ffffff",
                weight="700",
            )
        )
        parts.append(
            _svg_text(
                x=cx + 14,
                y=cy - 8,
                text=f"{candidate.label} {candidate.setting_key}",
                font_size=11,
            )
        )
    parts.append("</svg>")
    return "".join(parts)


def _ternary_point(
    x_weight: float,
    y_weight: float,
    z_weight: float,
    left: tuple[float, float],
    right: tuple[float, float],
    top: tuple[float, float],
) -> tuple[float, float]:
    total = x_weight + y_weight + z_weight
    if math.isclose(total, 0.0):
        return ((left[0] + right[0] + top[0]) / 3, (left[1] + right[1] + top[1]) / 3)
    x = (x_weight * left[0] + y_weight * right[0] + z_weight * top[0]) / total
    y = (x_weight * left[1] + y_weight * right[1] + z_weight * top[1]) / total
    return x, y


def _plot_planner_stacked_bars(candidates: list[CandidateRecord]) -> str:
    width, height = 1000, 520
    left = 230
    top = 90
    row_height = 34
    plot_width = 620
    parts = _svg_header(width=width, height=height)
    parts.append(
        _svg_text(
            x=40,
            y=40,
            text="Planner Composition: decoded A/B/C/D weights",
            font_size=22,
            weight="700",
        )
    )
    parts.append(
        _svg_text(
            x=40,
            y=62,
            text="Rows are confirmed final candidates ordered by confirmation rank.",
            font_size=12,
            css_class="caption",
        )
    )

    for tick in range(6):
        x = left + plot_width * tick / 5
        parts.append(
            _svg_line(
                x1=x, y1=top - 8, x2=x, y2=top + row_height * len(candidates), stroke=GRID_COLOR
            )
        )
        parts.append(
            _svg_text(
                x=x,
                y=top + row_height * len(candidates) + 20,
                text=f"{tick * 0.2:.1f}",
                font_size=11,
                anchor="middle",
            )
        )

    for index, candidate in enumerate(candidates):
        y = top + index * row_height
        if candidate.selected:
            parts.append(
                _svg_rect(x=30, y=y - 20, width=930, height=row_height - 2, fill="#fef2f2", rx=6)
            )
        label = (
            f"{candidate.label} {candidate.setting_key}"
            if candidate.alias_group_size == 1
            else f"{candidate.label} {candidate.setting_key}  alias x{candidate.alias_group_size}"
        )
        parts.append(_svg_text(x=34, y=y, text=label, font_size=12))
        start = left
        for term in PLANNER_TERMS:
            segment_width = plot_width * candidate.decoded_weights[term]
            parts.append(
                _svg_rect(
                    x=start,
                    y=y - 14,
                    width=segment_width,
                    height=18,
                    fill=PLANNER_COLORS[term],
                    stroke="#ffffff",
                    stroke_width=1.0,
                )
            )
            if segment_width >= 42:
                parts.append(
                    _svg_text(
                        x=start + segment_width / 2,
                        y=y - 1,
                        text=f"{term.upper()} {candidate.decoded_weights[term]:.2f}",
                        font_size=10,
                        anchor="middle",
                        fill="#ffffff",
                        weight="700",
                    )
                )
            start += segment_width
    legend_y = 440
    legend_x = 40
    for index, term in enumerate(PLANNER_TERMS):
        x = legend_x + index * 220
        parts.append(
            _svg_rect(x=x, y=legend_y, width=18, height=18, fill=PLANNER_COLORS[term], rx=3)
        )
        parts.append(
            _svg_text(
                x=x + 26,
                y=legend_y + 14,
                text={
                    "a": "A load balance",
                    "b": "B directed dyad repeats",
                    "c": "C reciprocal dyad asymmetry",
                    "d": "D specialty exposure",
                }[term],
                font_size=12,
            )
        )
    parts.append("</svg>")
    return "".join(parts)


def _plot_planner_parallel_coordinates(candidates: list[CandidateRecord]) -> str:
    width, height = 1000, 480
    left = 120
    right = 80
    top = 90
    bottom = 70
    plot_width = width - left - right
    plot_height = height - top - bottom
    x_positions = {
        term: left + index * (plot_width / (len(PLANNER_TERMS) - 1))
        for index, term in enumerate(PLANNER_TERMS)
    }
    y_scale = Scale(0.0, 1.0, top + plot_height, top)
    parts = _svg_header(width=width, height=height)
    parts.append(
        _svg_text(
            x=40, y=40, text="Planner Composition: parallel coordinates", font_size=22, weight="700"
        )
    )
    parts.append(
        _svg_text(
            x=40,
            y=62,
            text="Each line is one confirmed final candidate across the decoded planner weights.",
            font_size=12,
            css_class="caption",
        )
    )
    for tick in range(6):
        value = tick * 0.2
        y = y_scale(value)
        parts.append(_svg_line(x1=left, y1=y, x2=left + plot_width, y2=y, stroke=GRID_COLOR))
        parts.append(
            _svg_text(x=left - 12, y=y + 4, text=f"{value:.1f}", font_size=11, anchor="end")
        )
    for term, x in x_positions.items():
        parts.append(_svg_line(x1=x, y1=top, x2=x, y2=top + plot_height, stroke=GRID_COLOR))
        parts.append(
            _svg_text(
                x=x,
                y=top + plot_height + 20,
                text=term.upper(),
                font_size=14,
                anchor="middle",
                weight="700",
            )
        )
    for candidate in candidates:
        color = SELECTED_COLOR if candidate.selected else FRONTIER_COLOR
        width_px = 3.5 if candidate.selected else 2.0
        points = [
            (x_positions[term], y_scale(candidate.decoded_weights[term])) for term in PLANNER_TERMS
        ]
        parts.append(_svg_polyline(points=points, stroke=color, stroke_width=width_px))
        for x, y in points:
            parts.append(
                _svg_circle(cx=x, cy=y, r=4.5, fill=color, stroke="#ffffff", stroke_width=1.0)
            )
        last_x, last_y = points[-1]
        parts.append(
            _svg_text(x=last_x + 10, y=last_y + 4, text=candidate.label, font_size=11, weight="700")
        )
    parts.append("</svg>")
    return "".join(parts)


def _plot_planner_weight_projections(candidates: list[CandidateRecord]) -> str:
    width, height = 980, 520
    parts = _svg_header(width=width, height=height)
    parts.append(
        _svg_text(
            x=40, y=40, text="Planner Composition: 2D projections", font_size=22, weight="700"
        )
    )
    parts.append(
        _svg_text(
            x=40,
            y=62,
            text=(
                "B vs D shows repeat-avoidance against specialty exposure. A vs C shows "
                "load balance against reciprocal fairness."
            ),
            font_size=12,
            css_class="caption",
        )
    )
    panels = [
        (60, 100, 380, 340, "b", "d", "B directed dyad weight", "D specialty-exposure weight"),
        (530, 100, 380, 340, "a", "c", "A load-balance weight", "C reciprocal-dyad weight"),
    ]
    for x0, y0, panel_width, panel_height, x_term, y_term, x_label, y_label in panels:
        x_scale = Scale(0.0, 1.0, x0 + 42, x0 + panel_width - 20)
        y_scale = Scale(0.0, 1.0, y0 + panel_height - 28, y0 + 10)
        parts.append(
            _svg_rect(
                x=x0,
                y=y0,
                width=panel_width,
                height=panel_height,
                fill="#ffffff",
                stroke=GRID_COLOR,
                rx=10,
            )
        )
        for tick in range(6):
            value = tick * 0.2
            x = x_scale(value)
            y = y_scale(value)
            parts.append(
                _svg_line(x1=x, y1=y0 + 10, x2=x, y2=y0 + panel_height - 28, stroke=GRID_COLOR)
            )
            parts.append(
                _svg_line(x1=x0 + 42, y1=y, x2=x0 + panel_width - 20, y2=y, stroke=GRID_COLOR)
            )
            parts.append(
                _svg_text(
                    x=x,
                    y=y0 + panel_height - 10,
                    text=f"{value:.1f}",
                    font_size=11,
                    anchor="middle",
                )
            )
            parts.append(
                _svg_text(x=x0 + 34, y=y + 4, text=f"{value:.1f}", font_size=11, anchor="end")
            )
        parts.append(
            _svg_text(
                x=x0 + panel_width / 2,
                y=y0 + 26,
                text=f"{x_term.upper()} vs {y_term.upper()}",
                font_size=16,
                anchor="middle",
                weight="700",
            )
        )
        parts.append(
            _svg_text(
                x=x0 + panel_width / 2,
                y=y0 + panel_height + 18,
                text=x_label,
                font_size=12,
                anchor="middle",
            )
        )
        parts.append(_svg_text(x=x0 + 12, y=y0 + panel_height / 2, text=y_label, font_size=12))
        for candidate in candidates:
            cx = x_scale(candidate.decoded_weights[x_term])
            cy = y_scale(candidate.decoded_weights[y_term])
            color = SELECTED_COLOR if candidate.selected else FRONTIER_COLOR
            parts.append(
                _svg_circle(cx=cx, cy=cy, r=7, fill=color, stroke="#ffffff", stroke_width=1.0)
            )
            parts.append(
                _svg_text(
                    x=cx,
                    y=cy + 4,
                    text=candidate.label,
                    font_size=10,
                    anchor="middle",
                    fill="#ffffff",
                    weight="700",
                )
            )
    parts.append("</svg>")
    return "".join(parts)


def _plot_frontier_tradeoff_panels(
    candidates: list[CandidateRecord], context_records: list[ContextRecord]
) -> str:
    width, height = 1100, 820
    parts = _svg_header(width=width, height=height)
    parts.append(_svg_text(x=40, y=40, text="Frontier tradeoffs", font_size=22, weight="700"))
    parts.append(
        _svg_text(
            x=40,
            y=62,
            text=(
                "Gray points are unique settings that appeared on an initial or "
                "refinement frontier snapshot. "
                "Colored points are final-confirmation candidates."
            ),
            font_size=12,
            css_class="caption",
        )
    )
    panels = [
        (
            50,
            100,
            470,
            300,
            "worst_planner_load_deviation_max",
            "worst_planner_reciprocal_dyad_penalty_max",
        ),
        (
            560,
            100,
            470,
            300,
            "worst_planner_load_deviation_max",
            "avg_planner_directed_dyad_repeat_count",
        ),
        (
            50,
            450,
            470,
            300,
            "worst_subset_anes_a_rater_l1_deviation",
            "worst_subset_specialty_l1_deviation",
        ),
        (
            560,
            450,
            470,
            300,
            "avg_abs_target_subset_fraction_gap",
            "worst_subset_specialty_l1_deviation",
        ),
    ]
    for x0, y0, panel_width, panel_height, x_metric, y_metric in panels:
        parts.extend(
            _scatter_panel(
                x0=x0,
                y0=y0,
                width=panel_width,
                height=panel_height,
                title=f"{SCATTER_METRICS[y_metric]} vs {SCATTER_METRICS[x_metric]}",
                x_label=SCATTER_METRICS[x_metric],
                y_label=SCATTER_METRICS[y_metric],
                context_points=[
                    (record.aggregated[x_metric], record.aggregated[y_metric])
                    for record in context_records
                ],
                candidates=candidates,
                candidate_x_metric=x_metric,
                candidate_y_metric=y_metric,
            )
        )
    parts.append("</svg>")
    return "".join(parts)


def _scatter_panel(
    *,
    x0: float,
    y0: float,
    width: float,
    height: float,
    title: str,
    x_label: str,
    y_label: str,
    context_points: list[tuple[float, float]],
    candidates: list[CandidateRecord],
    candidate_x_metric: str,
    candidate_y_metric: str,
) -> list[str]:
    left = x0 + 56
    right = x0 + width - 18
    top = y0 + 30
    bottom = y0 + height - 44
    x_values = [point[0] for point in context_points] + [
        candidate.aggregated[candidate_x_metric] for candidate in candidates
    ]
    y_values = [point[1] for point in context_points] + [
        candidate.aggregated[candidate_y_metric] for candidate in candidates
    ]
    x_scale = Scale(min(x_values), max(x_values), left, right)
    y_scale = Scale(min(y_values), max(y_values), bottom, top)
    parts = [
        _svg_rect(x=x0, y=y0, width=width, height=height, fill="#ffffff", stroke=GRID_COLOR, rx=10),
        _svg_text(
            x=x0 + width / 2, y=y0 + 22, text=title, font_size=15, anchor="middle", weight="700"
        ),
    ]
    for tick in range(5):
        fraction = tick / 4
        x_value = x_scale.domain_min + (x_scale.domain_max - x_scale.domain_min) * fraction
        y_value = y_scale.domain_min + (y_scale.domain_max - y_scale.domain_min) * fraction
        x = x_scale(x_value)
        y = y_scale(y_value)
        parts.append(_svg_line(x1=x, y1=top, x2=x, y2=bottom, stroke=GRID_COLOR))
        parts.append(_svg_line(x1=left, y1=y, x2=right, y2=y, stroke=GRID_COLOR))
        parts.append(
            _svg_text(x=x, y=bottom + 18, text=f"{x_value:.2f}", font_size=11, anchor="middle")
        )
        parts.append(
            _svg_text(x=left - 8, y=y + 4, text=f"{y_value:.2f}", font_size=11, anchor="end")
        )
    for x_value, y_value in context_points:
        parts.append(
            _svg_circle(
                cx=x_scale(x_value),
                cy=y_scale(y_value),
                r=3.5,
                fill=CONTEXT_COLOR,
                opacity=0.75,
            )
        )
    for candidate in candidates:
        cx = x_scale(candidate.aggregated[candidate_x_metric])
        cy = y_scale(candidate.aggregated[candidate_y_metric])
        fill = SELECTED_COLOR if candidate.selected else FRONTIER_COLOR
        parts.append(
            _svg_circle(cx=cx, cy=cy, r=7.5, fill=fill, stroke="#ffffff", stroke_width=1.0)
        )
        parts.append(
            _svg_text(
                x=cx,
                y=cy + 4,
                text=candidate.label,
                font_size=10,
                anchor="middle",
                fill="#ffffff",
                weight="700",
            )
        )
    parts.append(
        _svg_text(x=x0 + width / 2, y=y0 + height - 8, text=x_label, font_size=12, anchor="middle")
    )
    parts.append(_svg_text(x=x0 + 16, y=y0 + height / 2, text=y_label, font_size=12))
    return parts


def _plot_frontier_error_bars(candidates: list[CandidateRecord]) -> str:
    width, height = 980, 580
    x_metric = "planner_load_deviation_max"
    y_metric = "planner_reciprocal_dyad_penalty_max"
    x_values = [
        candidate.aggregated["worst_planner_load_deviation_max"] for candidate in candidates
    ]
    y_values = [
        candidate.aggregated["worst_planner_reciprocal_dyad_penalty_max"]
        for candidate in candidates
    ]
    x_scale = Scale(min(x_values), max(x_values), 100, 900)
    y_scale = Scale(min(y_values), max(y_values), 500, 100)
    parts = _svg_header(width=width, height=height)
    parts.append(
        _svg_text(
            x=40,
            y=40,
            text="Frontier uncertainty: worst load max vs worst reciprocal dyad max",
            font_size=22,
            weight="700",
        )
    )
    parts.append(
        _svg_text(
            x=40,
            y=62,
            text=(
                "Error bars use the worst-cell bootstrap 95% CI for each metric. "
                "The worst cell can differ by metric."
            ),
            font_size=12,
            css_class="caption",
        )
    )
    for tick in range(5):
        fraction = tick / 4
        x_value = x_scale.domain_min + (x_scale.domain_max - x_scale.domain_min) * fraction
        y_value = y_scale.domain_min + (y_scale.domain_max - y_scale.domain_min) * fraction
        x = x_scale(x_value)
        y = y_scale(y_value)
        parts.append(_svg_line(x1=x, y1=100, x2=x, y2=500, stroke=GRID_COLOR))
        parts.append(_svg_line(x1=100, y1=y, x2=900, y2=y, stroke=GRID_COLOR))
        parts.append(_svg_text(x=x, y=522, text=f"{x_value:.2f}", font_size=11, anchor="middle"))
        parts.append(_svg_text(x=88, y=y + 4, text=f"{y_value:.2f}", font_size=11, anchor="end"))
    parts.append(_svg_line(x1=100, y1=500, x2=900, y2=500, stroke=AXIS_COLOR, stroke_width=1.3))
    parts.append(_svg_line(x1=100, y1=100, x2=100, y2=500, stroke=AXIS_COLOR, stroke_width=1.3))
    parts.append(
        _svg_text(x=500, y=552, text="Worst planner load max", font_size=12, anchor="middle")
    )
    parts.append(_svg_text(x=18, y=290, text="Worst reciprocal dyad max", font_size=12))
    for candidate in candidates:
        x_ci = candidate.metric_cis[x_metric]
        y_ci = candidate.metric_cis[y_metric]
        cx = x_scale(candidate.aggregated["worst_planner_load_deviation_max"])
        cy = y_scale(candidate.aggregated["worst_planner_reciprocal_dyad_penalty_max"])
        fill = SELECTED_COLOR if candidate.selected else FRONTIER_COLOR
        parts.append(
            _svg_line(
                x1=x_scale(x_ci.lower),
                y1=cy,
                x2=x_scale(x_ci.upper),
                y2=cy,
                stroke=fill,
                stroke_width=2.0,
            )
        )
        parts.append(
            _svg_line(
                x1=cx,
                y1=y_scale(y_ci.lower),
                x2=cx,
                y2=y_scale(y_ci.upper),
                stroke=fill,
                stroke_width=2.0,
            )
        )
        parts.append(_svg_circle(cx=cx, cy=cy, r=8, fill=fill, stroke="#ffffff", stroke_width=1.0))
        parts.append(
            _svg_text(
                x=cx,
                y=cy + 4,
                text=candidate.label,
                font_size=10,
                anchor="middle",
                fill="#ffffff",
                weight="700",
            )
        )
        parts.append(
            _svg_text(
                x=cx + 14,
                y=cy - 8,
                text=(
                    f"{candidate.label} x:[{x_ci.lower:.2f}, {x_ci.upper:.2f}] "
                    f"y:[{y_ci.lower:.2f}, {y_ci.upper:.2f}]"
                ),
                font_size=11,
            )
        )
    parts.append("</svg>")
    return "".join(parts)


def _plot_regret_heatmap(candidates: list[CandidateRecord]) -> str:
    width = 1240
    row_height = 34
    height = 130 + row_height * len(candidates) + 40
    left = 260
    top = 90
    cell_width = 94
    parts = _svg_header(width=width, height=height)
    parts.append(
        _svg_text(
            x=40,
            y=40,
            text="Regret analysis: confirmed frontier heatmap",
            font_size=22,
            weight="700",
        )
    )
    parts.append(
        _svg_text(
            x=40,
            y=62,
            text=(
                "Values are the lexicographic and composite regret components used to "
                "rank the confirmed frontier."
            ),
            font_size=12,
            css_class="caption",
        )
    )

    for column_index, (_, label) in enumerate(REGRET_COLUMNS):
        x = left + column_index * cell_width
        for label_index, line in enumerate(label.split("\n")):
            parts.append(
                _svg_text(
                    x=x + cell_width / 2,
                    y=top - 26 + label_index * 12,
                    text=line,
                    font_size=11,
                    anchor="middle",
                    weight="700",
                )
            )

    regret_values = []
    for candidate in candidates:
        values = [
            candidate.lexicographic_regret.get(
                column,
                candidate.composite_regret_worst_case
                if column == "composite_regret_worst_case"
                else candidate.composite_regret_average,
            )
            for column, _ in REGRET_COLUMNS
        ]
        regret_values.extend(values)
    max_regret = max(regret_values) if regret_values else 1.0

    for row_index, candidate in enumerate(candidates):
        y = top + row_index * row_height
        if candidate.selected:
            parts.append(
                _svg_rect(x=20, y=y - 22, width=1180, height=row_height - 2, fill="#fef2f2", rx=6)
            )
        parts.append(
            _svg_text(x=28, y=y, text=f"{candidate.label} {candidate.setting_key}", font_size=12)
        )
        for column_index, (column, _) in enumerate(REGRET_COLUMNS):
            x = left + column_index * cell_width
            value = candidate.lexicographic_regret.get(
                column,
                candidate.composite_regret_worst_case
                if column == "composite_regret_worst_case"
                else candidate.composite_regret_average,
            )
            intensity = value / max_regret if max_regret > 0 else 0.0
            fill = _blend_color("#eff6ff", "#1d4ed8", intensity)
            parts.append(
                _svg_rect(
                    x=x,
                    y=y - 18,
                    width=cell_width - 2,
                    height=24,
                    fill=fill,
                    stroke="#ffffff",
                    stroke_width=1.0,
                )
            )
            text_fill = "#ffffff" if intensity > 0.55 else TEXT_COLOR
            parts.append(
                _svg_text(
                    x=x + (cell_width - 2) / 2,
                    y=y - 1,
                    text=f"{value:.3f}",
                    font_size=10,
                    anchor="middle",
                    fill=text_fill,
                    weight="700",
                )
            )
    parts.append("</svg>")
    return "".join(parts)


def _plot_selected_neighborhood(selected: ContextRecord, neighbors: list[NeighborRecord]) -> str:
    width, height = 1000, 620
    x_values = [selected.aggregated["worst_planner_load_deviation_max"]] + [
        neighbor.aggregated["worst_planner_load_deviation_max"] for neighbor in neighbors
    ]
    y_values = [selected.aggregated["worst_planner_reciprocal_dyad_penalty_max"]] + [
        neighbor.aggregated["worst_planner_reciprocal_dyad_penalty_max"] for neighbor in neighbors
    ]
    x_scale = Scale(min(x_values), max(x_values), 100, 920)
    y_scale = Scale(min(y_values), max(y_values), 530, 110)
    parts = _svg_header(width=width, height=height)
    parts.append(
        _svg_text(
            x=40,
            y=40,
            text="Selected neighborhood: one-step evaluated moves",
            font_size=22,
            weight="700",
        )
    )
    parts.append(
        _svg_text(
            x=40,
            y=62,
            text=(
                "Neighborhood uses the latest pre-final selected setting and any "
                "evaluated one-step neighbors "
                "present in the run. Arrow color tracks composite regret change."
            ),
            font_size=12,
            css_class="caption",
        )
    )
    for tick in range(5):
        fraction = tick / 4
        x_value = x_scale.domain_min + (x_scale.domain_max - x_scale.domain_min) * fraction
        y_value = y_scale.domain_min + (y_scale.domain_max - y_scale.domain_min) * fraction
        x = x_scale(x_value)
        y = y_scale(y_value)
        parts.append(_svg_line(x1=x, y1=110, x2=x, y2=530, stroke=GRID_COLOR))
        parts.append(_svg_line(x1=100, y1=y, x2=920, y2=y, stroke=GRID_COLOR))
        parts.append(_svg_text(x=x, y=552, text=f"{x_value:.2f}", font_size=11, anchor="middle"))
        parts.append(_svg_text(x=88, y=y + 4, text=f"{y_value:.2f}", font_size=11, anchor="end"))
    parts.append(
        _svg_text(x=500, y=594, text="Worst planner load max", font_size=12, anchor="middle")
    )
    parts.append(_svg_text(x=18, y=320, text="Worst reciprocal dyad max", font_size=12))
    selected_x = x_scale(selected.aggregated["worst_planner_load_deviation_max"])
    selected_y = y_scale(selected.aggregated["worst_planner_reciprocal_dyad_penalty_max"])
    selected_composite = selected.aggregated["composite_regret"]
    for neighbor in neighbors:
        neighbor_x = x_scale(neighbor.aggregated["worst_planner_load_deviation_max"])
        neighbor_y = y_scale(neighbor.aggregated["worst_planner_reciprocal_dyad_penalty_max"])
        color = _neighbor_color(base=selected_composite, candidate=neighbor.composite_regret)
        parts.append(
            _svg_line(
                x1=selected_x,
                y1=selected_y,
                x2=neighbor_x,
                y2=neighbor_y,
                stroke=color,
                stroke_width=2.0,
            )
        )
        parts.append(
            _svg_circle(
                cx=neighbor_x, cy=neighbor_y, r=6.5, fill=color, stroke="#ffffff", stroke_width=1.0
            )
        )
        parts.append(
            _svg_text(x=neighbor_x + 10, y=neighbor_y - 6, text=neighbor.change_label, font_size=11)
        )
    parts.append(
        _svg_circle(
            cx=selected_x,
            cy=selected_y,
            r=10,
            fill=SELECTED_COLOR,
            stroke="#ffffff",
            stroke_width=1.2,
        )
    )
    parts.append(
        _svg_text(
            x=selected_x,
            y=selected_y + 4,
            text="S",
            font_size=11,
            anchor="middle",
            fill="#ffffff",
            weight="700",
        )
    )
    parts.append(
        _svg_text(
            x=selected_x + 14,
            y=selected_y + 18,
            text=f"Selected pre-final ({selected.stage_label})",
            font_size=12,
            weight="700",
        )
    )

    legend_x = 660
    legend_y = 84
    legend_items = [
        (NEIGHBOR_BETTER, "Lower composite regret than selected"),
        (NEIGHBOR_MIXED, "Roughly comparable composite regret"),
        (NEIGHBOR_WORSE, "Higher composite regret than selected"),
    ]
    for index, (color, label) in enumerate(legend_items):
        y = legend_y + index * 20
        parts.append(
            _svg_line(x1=legend_x, y1=y, x2=legend_x + 20, y2=y, stroke=color, stroke_width=3.0)
        )
        parts.append(_svg_text(x=legend_x + 28, y=y + 4, text=label, font_size=11))
    parts.append("</svg>")
    return "".join(parts)


def _neighbor_color(*, base: float, candidate: float) -> str:
    delta = candidate - base
    if delta <= -0.015:
        return NEIGHBOR_BETTER
    if delta >= 0.015:
        return NEIGHBOR_WORSE
    return NEIGHBOR_MIXED


def _blend_color(start: str, end: str, fraction: float) -> str:
    fraction = max(0.0, min(1.0, fraction))
    start_rgb = tuple(int(start[index : index + 2], 16) for index in (1, 3, 5))
    end_rgb = tuple(int(end[index : index + 2], 16) for index in (1, 3, 5))
    mixed = tuple(
        round(start_value + (end_value - start_value) * fraction)
        for start_value, end_value in zip(start_rgb, end_rgb, strict=True)
    )
    return "#" + "".join(f"{value:02x}" for value in mixed)


def _build_notes(
    *,
    run_dir: Path,
    selected_setting_key: str,
    context_records: list[ContextRecord],
    neighbor_records: list[NeighborRecord],
) -> str:
    return (
        "\n".join(
            [
                "# Hyperparameter Search Visualization Bundle",
                "",
                f"- Run directory: `{run_dir}`",
                f"- Selected setting: `{selected_setting_key}`",
                f"- Frontier-history context points: `{len(context_records)}`",
                f"- Evaluated one-step neighbors found: `{len(neighbor_records)}`",
                "",
                "## Notes",
                "",
                "- Subset and planner plots use decoded weights, not raw buckets.",
                "- The frontier tradeoff panels use sampled keys from the saved frontier snapshots "
                "as gray context points.",
                "- Final highlighted candidates use 100-rep final-confirmation artifacts.",
                "- The neighborhood plot uses the latest pre-final selected setting so it stays on "
                "the same evaluation fidelity as its one-step neighbors.",
            ]
        )
        + "\n"
    )


def _build_index_html(
    *, run_dir: Path, selected_setting_key: str, output_dir: Path, files: dict[str, Path]
) -> str:
    sections = [
        ("Subset selection", ["subset_ternary"]),
        (
            "Planner composition",
            ["planner_stacked_bars", "planner_parallel_coordinates", "planner_weight_projections"],
        ),
        ("Frontier tradeoffs", ["frontier_tradeoff_panels", "frontier_error_bars"]),
        ("Regret analysis", ["regret_heatmap"]),
        ("Neighborhood analysis", ["selected_neighborhood"]),
    ]
    body = [
        "<!DOCTYPE html>",
        "<html lang='en'><head><meta charset='utf-8' />",
        "<title>Hyperparameter Search Analysis</title>",
        "<style>",
        (
            "body { font-family: ui-sans-serif, -apple-system, BlinkMacSystemFont, "
            "Segoe UI, sans-serif; margin: 32px; color: #0f172a; background: #f8fafc; }"
        ),
        "h1, h2 { margin-bottom: 8px; }",
        "p, li { line-height: 1.5; }",
        (
            ".card { background: white; border: 1px solid #e2e8f0; "
            "border-radius: 12px; padding: 16px; margin: 18px 0; }"
        ),
        (
            "img { width: 100%; max-width: 1100px; border: 1px solid #e2e8f0; "
            "border-radius: 12px; background: white; }"
        ),
        "code { background: #e2e8f0; padding: 1px 4px; border-radius: 4px; }",
        "</style></head><body>",
        "<h1>Hyperparameter Search Analysis</h1>",
        f"<p><strong>Run:</strong> <code>{html.escape(str(run_dir))}</code><br/>",
        f"<strong>Selected setting:</strong> <code>{html.escape(selected_setting_key)}</code></p>",
        (
            "<p>This bundle is generated directly from the final-confirmation artifacts and "
            "saved frontier snapshots under the run directory.</p>"
        ),
    ]
    for title, keys in sections:
        body.append(f"<div class='card'><h2>{html.escape(title)}</h2>")
        for key in keys:
            relative = files[key].relative_to(output_dir)
            body.append(
                f"<p><img src='{html.escape(str(relative))}' alt='{html.escape(key)}' /></p>"
            )
        body.append("</div>")
    if "readme" in files:
        relative = files["readme"].relative_to(output_dir)
        body.append(
            f"<p>Notes: <a href='{html.escape(str(relative))}'>"
            f"{html.escape(files['readme'].name)}</a></p>"
        )
    body.append("</body></html>")
    return "".join(body)
