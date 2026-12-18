# %%
from __future__ import annotations

import csv
import html
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict, cast

from utils.workspace_paths import anes_matching_run_root

DisplayFactory = Callable[[str], object]
DisplayFn = Callable[[object], None]

try:
    from IPython.display import HTML as _notebook_html
    from IPython.display import SVG as _notebook_svg
    from IPython.display import display as _notebook_display

    HTML_FACTORY: DisplayFactory | None = _notebook_html
    SVG_FACTORY: DisplayFactory | None = _notebook_svg
    DISPLAY: DisplayFn = _notebook_display
except ImportError:  # pragma: no cover - notebook convenience fallback
    HTML_FACTORY = None
    SVG_FACTORY = None

    def DISPLAY(value: object) -> None:
        print(value)


RUN_ROOT = anes_matching_run_root()
DEFAULT_METRICS = [
    "target_subset_fraction_gap",
    "subset_specialty_l1_deviation",
    "subset_anes_a_rater_l1_deviation",
    "cumulative_cases_missing_b",
    "cumulative_subset_cases_missing_cd",
    "planner_open_role_count_total",
    "planner_freshness_violation_count_total",
    "current_subset_cases_with_full_cd_assignments",
    "current_subset_cases_with_partial_assignments",
    "planner_four_distinct_rater_violations",
    "planner_objective_total",
]


class ManifestScenario(TypedDict):
    name: str


class RunManifest(TypedDict):
    generated_at_utc: str
    base_seed: int
    repetitions: int
    write_traces: bool
    git_sha: str | None
    config: dict[str, object]
    scenarios: list[ManifestScenario]


class ScenarioSummaryRow(TypedDict):
    scenario: str
    metric: str
    block_index: int
    mean: float
    mean_ci_lower: float
    mean_ci_upper: float
    simulation_interval_lower: float
    simulation_interval_upper: float
    repetition_count: int


@dataclass(frozen=True)
class MetricSpec:
    label: str
    direction: str
    ideal: str
    interpretation: str


METRIC_SPECS = {
    "target_subset_fraction_gap": MetricSpec(
        label="Subset fraction gap",
        direction="zero",
        ideal="0",
        interpretation=(
            "Difference between realized selected-case fraction and the target "
            "component_4/component_1 fraction. Negative means under-selecting; "
            "positive means over-selecting."
        ),
    ),
    "subset_specialty_l1_deviation": MetricSpec(
        label="Subset specialty L1 deviation",
        direction="lower",
        ideal="0",
        interpretation=(
            "Total absolute deviation from an equal specialty mix within the selected subset."
        ),
    ),
    "subset_specialty_max_abs_deviation": MetricSpec(
        label="Subset specialty max deviation",
        direction="lower",
        ideal="0",
        interpretation="Worst single-specialty deviation from the equal-mix target.",
    ),
    "subset_anes_a_rater_l1_deviation": MetricSpec(
        label="Subset Anes-A rater L1 deviation",
        direction="lower",
        ideal="0",
        interpretation=(
            "Total absolute deviation between selected-case counts by Anes-A rater and "
            "that rater's share of the accrued case pool."
        ),
    ),
    "subset_anes_a_rater_max_abs_deviation": MetricSpec(
        label="Subset Anes-A rater max deviation",
        direction="lower",
        ideal="0",
        interpretation="Worst single-rater deviation from the accrual-proportional target.",
    ),
    "subset_tie_count_block": MetricSpec(
        label="Subset ties in block",
        direction="lower",
        ideal="0",
        interpretation=(
            "How often subset selection saw ties inside the block. Lower means the policy "
            "had fewer ambiguous choices."
        ),
    ),
    "subset_tie_count_cumulative": MetricSpec(
        label="Subset ties cumulative",
        direction="lower",
        ideal="0",
        interpretation="Cumulative subset-selection tie count through the block.",
    ),
    "subset_forced_select_count_block": MetricSpec(
        label="Forced selects in block",
        direction="lower",
        ideal="0",
        interpretation=(
            "Cases that had to be selected because too few opportunities remained to hit "
            "the target fraction."
        ),
    ),
    "subset_forced_select_count_cumulative": MetricSpec(
        label="Forced selects cumulative",
        direction="lower",
        ideal="0",
        interpretation="Cumulative forced subset-selection count through the block.",
    ),
    "planner_unassigned_role_count_total": MetricSpec(
        label="Unassigned roles",
        direction="lower",
        ideal="0",
        interpretation=(
            "Roles that the planner failed to assign in the current block. This excludes "
            "roles that were intentionally deferred."
        ),
    ),
    "planner_open_role_count_total": MetricSpec(
        label="Open roles",
        direction="lower",
        ideal="0 by final block",
        interpretation=(
            "Roles still open after the current planning pass, including both true "
            "unassigned work and intentionally deferred work."
        ),
    ),
    "planner_deferred_role_count_total": MetricSpec(
        label="Deferred roles",
        direction="lower",
        ideal="0 by final block",
        interpretation=(
            "Roles deliberately pushed forward to a later block. Some intermediate deferment "
            "can be expected under carry-forward pressure, but the final block should go to 0."
        ),
    ),
    "planner_four_distinct_rater_violations": MetricSpec(
        label="Four-distinct-rater violations",
        direction="lower",
        ideal="0",
        interpretation=("Subset cases that failed the distinct-rater requirement across A/B/C/D."),
    ),
    "planner_freshness_violation_count_total": MetricSpec(
        label="Freshness violations",
        direction="lower",
        ideal="0",
        interpretation=(
            "Assigned downstream reviewers who were in the excluded caregiver set "
            "(Anes-A or another prior caregiver on the case)."
        ),
    ),
    "planner_load_deviation_total": MetricSpec(
        label="Planner load deviation",
        direction="lower",
        ideal="0",
        interpretation="Total deviation from per-role workload balance targets.",
    ),
    "planner_directed_dyad_penalty_total": MetricSpec(
        label="Directed dyad penalty",
        direction="lower",
        ideal="0",
        interpretation=(
            "Penalty for repeatedly pairing the same Anes-A reviewer with the same downstream "
            "reviewer in the same role."
        ),
    ),
    "planner_directed_dyad_repeat_count": MetricSpec(
        label="Directed dyad repeats",
        direction="lower",
        ideal="0",
        interpretation="Count of role assignments where the directed dyad penalty exceeded 1.",
    ),
    "planner_reciprocal_dyad_penalty_total": MetricSpec(
        label="Reciprocal dyad penalty",
        direction="lower",
        ideal="0",
        interpretation="Penalty for asymmetry in back-and-forth pairing counts between raters.",
    ),
    "planner_specialty_deviation_total": MetricSpec(
        label="Planner specialty deviation",
        direction="lower",
        ideal="0",
        interpretation="Total deviation from specialty-balancing targets for B/C/D assignment.",
    ),
    "planner_objective_total": MetricSpec(
        label="Planner objective",
        direction="lower",
        ideal="lower is better; no absolute target",
        interpretation=(
            "Weighted composite planner score. It combines load deviation (x4), directed "
            "dyad penalty (x2), reciprocal dyad penalty (x1), and specialty deviation (x1). "
            "Use it for relative comparisons across scenarios or code revisions, not as a "
            "standalone pass/fail threshold."
        ),
    ),
    "current_cases_missing_b": MetricSpec(
        label="Current cases missing B",
        direction="lower",
        ideal="0",
        interpretation="Planning-set cases that still lack Anes-B after the current pass.",
    ),
    "cumulative_cases_missing_b": MetricSpec(
        label="Cumulative cases missing B",
        direction="lower",
        ideal="0 by final block",
        interpretation=(
            "Finalized cases accrued so far that still do not have an Anes-B assignment."
        ),
    ),
    "current_subset_cases_missing_b": MetricSpec(
        label="Current subset cases missing B",
        direction="lower",
        ideal="0",
        interpretation="Subset-selected planning-set cases that still lack Anes-B.",
    ),
    "current_subset_cases_missing_cd": MetricSpec(
        label="Current subset cases missing C/D",
        direction="lower",
        ideal="0 by final block",
        interpretation=(
            "Subset-selected planning-set cases that do not yet have the coupled C/D pair."
        ),
    ),
    "cumulative_subset_cases_missing_cd": MetricSpec(
        label="Cumulative subset cases missing C/D",
        direction="lower",
        ideal="0 by final block",
        interpretation=(
            "Subset-selected cases accrued so far that do not yet have both C and D assigned."
        ),
    ),
    "current_subset_cases_with_assignments": MetricSpec(
        label="Subset cases with any assignments",
        direction="higher",
        ideal="higher",
        interpretation=(
            "Subset cases in the current planning set that have at least one downstream "
            "assignment. In the protocol-aligned workflow this often means B only, with "
            "C/D still pending."
        ),
    ),
    "current_subset_cases_with_full_assignments": MetricSpec(
        label="Subset cases with full B/C/D",
        direction="higher",
        ideal="higher",
        interpretation=(
            "Subset cases in the current planning set that have all required B/C/D "
            "assignments completed."
        ),
    ),
    "current_subset_cases_with_full_cd_assignments": MetricSpec(
        label="Subset cases with full C/D",
        direction="higher",
        ideal="higher",
        interpretation=(
            "Subset cases in the current planning set that have the coupled C/D pair completed."
        ),
    ),
    "current_subset_cases_with_partial_assignments": MetricSpec(
        label="Subset cases with illegal partial C/D",
        direction="lower",
        ideal="0",
        interpretation=(
            "Subset cases in an invalid downstream state, such as C-only, D-only, or "
            "C/D assigned without B. This should remain zero."
        ),
    ),
    "current_subset_cases_failed_full_assignment": MetricSpec(
        label="Subset cases failing full assignment",
        direction="lower",
        ideal="0",
        interpretation=(
            "Subset cases in the current planning set that did not receive full B/C/D "
            "assignment by the current planning pass."
        ),
    ),
    "current_subset_cases_deferred": MetricSpec(
        label="Subset cases deferred",
        direction="lower",
        ideal="0 by final block",
        interpretation=(
            "Subset cases whose full B/C/D assignment remained deferred to a later block."
        ),
    ),
    "current_subset_cases_deferred_cd": MetricSpec(
        label="Subset cases with deferred C/D",
        direction="lower",
        ideal="0 by final block",
        interpretation=(
            "Subset cases in the current planning set whose coupled C/D pair remains deferred."
        ),
    ),
}


def latest_run_dir(run_root: Path = RUN_ROOT) -> Path:
    candidates = sorted(path for path in run_root.iterdir() if path.is_dir())
    if not candidates:
        raise FileNotFoundError(f"No simulation runs found under {run_root}")
    return candidates[-1]


def load_manifest(run_dir: Path) -> RunManifest:
    payload = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    return cast(RunManifest, payload)


def _require_text(row: dict[str, str | None], key: str) -> str:
    value = row.get(key)
    if value is None:
        raise KeyError(f"Missing required CSV column: {key}")
    return value


def _parse_summary_row(row: dict[str, str | None]) -> ScenarioSummaryRow:
    return ScenarioSummaryRow(
        scenario=_require_text(row, "scenario"),
        metric=_require_text(row, "metric"),
        block_index=int(_require_text(row, "block_index")),
        mean=float(_require_text(row, "mean")),
        mean_ci_lower=float(_require_text(row, "mean_ci_lower")),
        mean_ci_upper=float(_require_text(row, "mean_ci_upper")),
        simulation_interval_lower=float(_require_text(row, "simulation_interval_lower")),
        simulation_interval_upper=float(_require_text(row, "simulation_interval_upper")),
        repetition_count=int(float(_require_text(row, "repetition_count"))),
    )


def load_scenario_summary(run_dir: Path) -> list[ScenarioSummaryRow]:
    path = run_dir / "scenario_summary.csv"
    with path.open(newline="", encoding="utf-8") as handle:
        return [_parse_summary_row(row) for row in csv.DictReader(handle)]


def metric_spec(metric: str) -> MetricSpec:
    return METRIC_SPECS.get(
        metric,
        MetricSpec(
            label=metric,
            direction="lower",
            ideal="lower",
            interpretation="No notebook annotation available for this metric.",
        ),
    )


def _group_metric_rows(
    rows: list[ScenarioSummaryRow],
    metric: str,
) -> dict[str, list[ScenarioSummaryRow]]:
    grouped: dict[str, list[ScenarioSummaryRow]] = {}
    for row in rows:
        if row["metric"] != metric:
            continue
        grouped.setdefault(row["scenario"], []).append(row)
    for scenario_rows in grouped.values():
        scenario_rows.sort(key=lambda row: row["block_index"])
    return grouped


def _final_block_rows(
    rows: list[ScenarioSummaryRow],
    metric: str,
) -> list[ScenarioSummaryRow]:
    metric_rows = [row for row in rows if row["metric"] == metric]
    if not metric_rows:
        return []
    final_block = max(row["block_index"] for row in metric_rows)
    return [row for row in metric_rows if row["block_index"] == final_block]


def _score_for_ranking(metric: str, mean: float) -> float:
    spec = metric_spec(metric)
    if spec.direction == "higher":
        return -mean
    if spec.direction == "zero":
        return abs(mean)
    return mean


def print_metric_guide(metrics: list[str] = DEFAULT_METRICS) -> None:
    for metric in metrics:
        spec = metric_spec(metric)
        print(metric)
        print(f"  label: {spec.label}")
        print(f"  desired: {spec.ideal}")
        print(f"  meaning: {spec.interpretation}")
        print()


def print_run_overview(run_dir: Path, manifest: RunManifest) -> None:
    scenario_names = [item["name"] for item in manifest["scenarios"]]
    print(f"run_dir: {run_dir}")
    print(f"repetitions: {manifest['repetitions']}")
    print(f"base_seed: {manifest['base_seed']}")
    print(f"scenarios: {', '.join(scenario_names)}")
    print()
    print("How to read scenario_summary.csv")
    print("  mean: average value across repetitions for that scenario and block")
    print("  mean_ci_lower/upper: bootstrap 95% CI for the mean")
    print("  simulation_interval_lower/upper: empirical 2.5th to 97.5th percentile across runs")
    print("  repetition_count: number of repetitions contributing to the summary row")
    print()
    print("Ignore these rows for interpretation: repetition, seed, block_index")


def final_block_scorecard_html(
    rows: list[ScenarioSummaryRow],
    metrics: list[str] = DEFAULT_METRICS,
) -> str:
    scenarios = sorted({row["scenario"] for row in rows})
    final_rows_by_metric = {metric: _final_block_rows(rows, metric) for metric in metrics}
    final_by_scenario_metric = {
        (row["scenario"], metric): row
        for metric, metric_rows in final_rows_by_metric.items()
        for row in metric_rows
    }

    parts = [
        "<table>",
        "<thead><tr><th>Scenario</th>",
    ]
    for metric in metrics:
        spec = metric_spec(metric)
        parts.append(
            f'<th title="{html.escape(spec.interpretation)}">'
            f"{html.escape(spec.label)}<br><small>{html.escape(spec.ideal)}</small></th>"
        )
    parts.append("</tr></thead><tbody>")

    ranking_inputs = {
        metric: [_score_for_ranking(metric, row["mean"]) for row in final_rows_by_metric[metric]]
        for metric in metrics
    }
    rank_bounds = {
        metric: (min(values) if values else 0.0, max(values) if values else 0.0)
        for metric, values in ranking_inputs.items()
    }

    for scenario in scenarios:
        parts.append(f"<tr><th>{html.escape(scenario)}</th>")
        for metric in metrics:
            row = final_by_scenario_metric.get((scenario, metric))
            if row is None:
                parts.append("<td></td>")
                continue
            mean = row["mean"]
            rank_score = _score_for_ranking(metric, mean)
            lo, hi = rank_bounds[metric]
            normalized = 0.0 if hi == lo else (rank_score - lo) / (hi - lo)
            hue = 120 - int(120 * normalized)
            background = f"hsl({hue} 65% 88%)"
            title = (
                f"mean={mean:.3f}, "
                f"mean_ci=({row['mean_ci_lower']:.3f}, {row['mean_ci_upper']:.3f}), "
                "sim_interval="
                f"({row['simulation_interval_lower']:.3f}, "
                f"{row['simulation_interval_upper']:.3f})"
            )
            parts.append(
                f'<td title="{html.escape(title)}" '
                f'style="background:{background}; text-align:right; padding:6px 8px;">'
                f"{mean:.3f}</td>"
            )
        parts.append("</tr>")
    parts.append("</tbody></table>")
    return "".join(parts)


def display_final_block_scorecard(
    rows: list[ScenarioSummaryRow],
    metrics: list[str] = DEFAULT_METRICS,
) -> None:
    html_table = final_block_scorecard_html(rows, metrics)
    if HTML_FACTORY is not None:
        DISPLAY(HTML_FACTORY(html_table))
        return
    print(html_table)


def _svg_line(
    *,
    css_class: str | None = None,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    stroke: str | None = None,
    stroke_width: float | None = None,
) -> str:
    attributes = [
        f"x1='{x1:.1f}'",
        f"y1='{y1:.1f}'",
        f"x2='{x2:.1f}'",
        f"y2='{y2:.1f}'",
    ]
    if css_class is not None:
        attributes.append(f"class='{css_class}'")
    if stroke is not None:
        attributes.append(f"stroke='{stroke}'")
    if stroke_width is not None:
        attributes.append(f"stroke-width='{stroke_width}'")
    return f"<line {' '.join(attributes)} />"


def _svg_text(
    *,
    x: float,
    y: float,
    text: str,
    font_size: int,
    text_anchor: str | None = None,
    font_weight: str | None = None,
) -> str:
    attributes = [f"x='{x:.1f}'", f"y='{y:.1f}'", f"font-size='{font_size}'"]
    if text_anchor is not None:
        attributes.append(f"text-anchor='{text_anchor}'")
    if font_weight is not None:
        attributes.append(f"font-weight='{font_weight}'")
    return f"<text {' '.join(attributes)}>{html.escape(text)}</text>"


def metric_svg(
    rows: list[ScenarioSummaryRow],
    metric: str,
    *,
    width: int = 860,
    height: int = 320,
) -> str:
    grouped = _group_metric_rows(rows, metric)
    if not grouped:
        return f"<svg xmlns='http://www.w3.org/2000/svg' width='{width}' height='{height}'></svg>"

    spec = metric_spec(metric)
    all_rows = [row for scenario_rows in grouped.values() for row in scenario_rows]
    x_values = [row["block_index"] for row in all_rows]
    y_values = [row["mean"] for row in all_rows]
    y_min = min(y_values)
    y_max = max(y_values)
    if y_min == y_max:
        pad = max(abs(y_min) * 0.1, 1.0)
        y_min -= pad
        y_max += pad

    left = 64
    right = 180
    top = 28
    bottom = 42
    plot_width = width - left - right
    plot_height = height - top - bottom
    min_block = min(x_values)
    max_block = max(x_values)
    colors = ["#2563eb", "#dc2626", "#059669", "#d97706", "#7c3aed", "#0891b2"]

    def x_pos(block_index: int) -> float:
        if max_block == min_block:
            return left + (plot_width / 2)
        return left + ((block_index - min_block) / (max_block - min_block)) * plot_width

    def y_pos(value: float) -> float:
        return top + (1 - ((value - y_min) / (y_max - y_min))) * plot_height

    subtitle = f"{spec.ideal} | {spec.interpretation}"
    parts = [
        f"<svg xmlns='http://www.w3.org/2000/svg' width='{width}' height='{height}'>",
        "<style>",
        (
            "text { font-family: ui-sans-serif, -apple-system, BlinkMacSystemFont, "
            "sans-serif; fill: #111827; }"
        ),
        ".axis { stroke: #9ca3af; stroke-width: 1; }",
        ".grid { stroke: #e5e7eb; stroke-width: 1; }",
        ".series { fill: none; stroke-width: 2.5; }",
        "</style>",
        _svg_text(x=left, y=18, text=spec.label, font_size=15, font_weight="700"),
        _svg_text(x=left, y=34, text=subtitle, font_size=11),
    ]

    for step in range(5):
        value = y_min + (y_max - y_min) * (step / 4)
        y = y_pos(value)
        parts.append(
            _svg_line(
                css_class="grid",
                x1=left,
                y1=y,
                x2=left + plot_width,
                y2=y,
            )
        )
        parts.append(
            _svg_text(
                x=left - 8,
                y=y + 4,
                text=f"{value:.2f}",
                font_size=11,
                text_anchor="end",
            )
        )

    for block in range(min_block, max_block + 1):
        x = x_pos(block)
        parts.append(
            _svg_line(
                css_class="grid",
                x1=x,
                y1=top,
                x2=x,
                y2=top + plot_height,
            )
        )
        parts.append(
            _svg_text(
                x=x,
                y=top + plot_height + 18,
                text=str(block),
                font_size=11,
                text_anchor="middle",
            )
        )

    parts.append(
        _svg_line(
            css_class="axis",
            x1=left,
            y1=top + plot_height,
            x2=left + plot_width,
            y2=top + plot_height,
        )
    )
    parts.append(
        _svg_line(
            css_class="axis",
            x1=left,
            y1=top,
            x2=left,
            y2=top + plot_height,
        )
    )

    legend_x = left + plot_width + 18
    legend_y = top + 12
    for index, (scenario, scenario_rows) in enumerate(sorted(grouped.items())):
        color = colors[index % len(colors)]
        points = " ".join(
            f"{x_pos(row['block_index']):.1f},{y_pos(row['mean']):.1f}" for row in scenario_rows
        )
        parts.append(f"<polyline class='series' stroke='{color}' points='{points}' />")
        for row in scenario_rows:
            cx = x_pos(row["block_index"])
            cy = y_pos(row["mean"])
            parts.append(f"<circle cx='{cx:.1f}' cy='{cy:.1f}' r='3' fill='{color}' />")
        legend_row_y = legend_y + index * 20
        parts.append(
            _svg_line(
                x1=legend_x,
                y1=legend_row_y,
                x2=legend_x + 18,
                y2=legend_row_y,
                stroke=color,
                stroke_width=3,
            )
        )
        parts.append(
            _svg_text(
                x=legend_x + 24,
                y=legend_row_y + 4,
                text=scenario,
                font_size=12,
            )
        )

    parts.append("</svg>")
    return "".join(parts)


def display_metric_chart(rows: list[ScenarioSummaryRow], metric: str) -> None:
    svg = metric_svg(rows, metric)
    if SVG_FACTORY is not None:
        DISPLAY(SVG_FACTORY(svg))
        return
    print(svg)


def print_final_block_table(
    rows: list[ScenarioSummaryRow],
    metrics: list[str] = DEFAULT_METRICS,
) -> None:
    for metric in metrics:
        spec = metric_spec(metric)
        metric_rows = sorted(_final_block_rows(rows, metric), key=lambda row: row["scenario"])
        print(metric)
        print(f"  desired: {spec.ideal}")
        for row in metric_rows:
            print(
                "  "
                f"{row['scenario']}: mean={row['mean']:.3f}, "
                f"mean_ci=({row['mean_ci_lower']:.3f}, {row['mean_ci_upper']:.3f}), "
                "sim_interval="
                f"({row['simulation_interval_lower']:.3f}, "
                f"{row['simulation_interval_upper']:.3f})"
            )
        print()


def load_analysis_context(
    *,
    run_dir: Path | None = None,
    run_id: str | None = None,
) -> tuple[Path, RunManifest, list[ScenarioSummaryRow]]:
    if run_dir is None and run_id is None:
        raise ValueError(
            "Pass run_dir or run_id explicitly; latest-run auto selection is disabled."
        )
    resolved_run_dir = run_dir or (RUN_ROOT / str(run_id))
    if resolved_run_dir is None:
        raise ValueError("Unable to resolve run directory.")
    manifest = load_manifest(resolved_run_dir)
    rows = load_scenario_summary(resolved_run_dir)
    return resolved_run_dir, manifest, rows
