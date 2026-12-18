# %% [markdown]
# # Hyperparameter Search Interactive Analysis
#
# This file is intended to be opened in VS Code as a Python notebook via the
# `# %%` cell markers.
#
# It loads completed hyperparameter-search artifacts and provides interactive,
# updateable plotting helpers for:
#
# - decoded subset-weight ternary layout
# - planner-weight composition and projections
# - frontier tradeoff panels
# - frontier error bars using worst-cell bootstrap 95% CIs
# - regret heatmaps
# - selected-setting neighborhood exploration
# - environment-level drilldowns for a selected candidate and metric
#
# The notebook is designed around the run artifacts already emitted by
# `preop-sim anes-matching-hyperparameter-search`.

# %%
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from utils.workspace_paths import anes_matching_run_root

try:
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
except ImportError as exc:  # pragma: no cover - notebook-only dependency guard
    raise ImportError(
        "matplotlib is required for this notebook. "
        "Install it in the environment you use on your laptop."
    ) from exc

try:
    import pandas as pd
except ImportError as exc:  # pragma: no cover - notebook-only dependency guard
    raise ImportError(
        "pandas is required for this notebook. "
        "Install it in the environment you use on your laptop."
    ) from exc

widgets: Any = None
display: Any = None
HAS_WIDGETS = False

try:
    import ipywidgets as _widgets
    from IPython.display import display as _display

    widgets = _widgets
    display = _display
    HAS_WIDGETS = True
except ImportError:  # pragma: no cover - notebook-only dependency guard
    pass

plt.style.use("seaborn-v0_8-whitegrid")
pd.set_option("display.max_columns", 200)
pd.set_option("display.width", 200)

RUN_ROOT = anes_matching_run_root()
DEFAULT_RUN_DIR = RUN_ROOT / "hyperparameter-search" / "run"
SUBSET_TERMS = ("x", "y", "z")
PLANNER_TERMS = ("a", "b", "c", "d")
ALL_TERMS = SUBSET_TERMS + PLANNER_TERMS
RANKED_REGRET_COLUMNS = [
    "lexicographic_regret_subset_specialty_l1",
    "lexicographic_regret_subset_specialty_max_abs",
    "lexicographic_regret_subset_anes_a_rater_l1",
    "lexicographic_regret_planner_load_max",
    "lexicographic_regret_directed_dyad",
    "lexicographic_regret_reciprocal_dyad_max",
    "lexicographic_regret_abs_target_subset_fraction_gap",
    "composite_regret_worst_case",
    "composite_regret_average",
]
AGGREGATED_COLUMNS = [
    "worst_subset_specialty_l1_deviation",
    "worst_subset_specialty_max_abs_deviation",
    "worst_subset_anes_a_rater_l1_deviation",
    "worst_planner_load_deviation_max",
    "avg_planner_directed_dyad_repeat_count",
    "worst_planner_reciprocal_dyad_penalty_max",
    "avg_abs_target_subset_fraction_gap",
    "avg_planner_load_deviation_total",
]
METRIC_LABELS = {
    "worst_subset_specialty_l1_deviation": "Worst specialty L1",
    "worst_subset_specialty_max_abs_deviation": "Worst specialty max abs",
    "worst_subset_anes_a_rater_l1_deviation": "Worst Anes-A L1",
    "worst_planner_load_deviation_max": "Worst load max",
    "avg_planner_directed_dyad_repeat_count": "Avg directed dyad repeats",
    "worst_planner_reciprocal_dyad_penalty_max": "Worst reciprocal dyad max",
    "avg_abs_target_subset_fraction_gap": "Avg abs target gap",
    "avg_planner_load_deviation_total": "Avg total load deviation",
}
ENVIRONMENT_TO_METRIC_KEY = {
    "worst_subset_specialty_l1_deviation": "subset_specialty_l1_deviation",
    "worst_subset_specialty_max_abs_deviation": "subset_specialty_max_abs_deviation",
    "worst_subset_anes_a_rater_l1_deviation": "subset_anes_a_rater_l1_deviation",
    "worst_planner_load_deviation_max": "planner_load_deviation_max",
    "avg_planner_directed_dyad_repeat_count": "planner_directed_dyad_repeat_count",
    "worst_planner_reciprocal_dyad_penalty_max": "planner_reciprocal_dyad_penalty_max",
    "avg_abs_target_subset_fraction_gap": "target_subset_fraction_gap",
    "avg_planner_load_deviation_total": "planner_load_deviation_total",
}
PLANNER_COLORS = {
    "a": "#2563eb",
    "b": "#dc2626",
    "c": "#7c3aed",
    "d": "#059669",
}
SELECTION_COLORS = {
    "context": "#cbd5e1",
    "candidate": "#1d4ed8",
    "selected": "#b91c1c",
    "alias": "#d97706",
}


# %% [markdown]
# ## Configure The Run
#
# Change `RUN_DIR` if you want to analyze a different completed search run.

# %%
RUN_DIR = DEFAULT_RUN_DIR
_ = RUN_DIR


# %% [markdown]
# ## Loaders
#
# These helpers turn the run artifacts into pandas dataframes so you can slice
# and re-plot them quickly in later cells.


# %%
def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _composite_worst_case(payload: Any) -> float:
    if isinstance(payload, dict):
        return float(payload["worst_case"])
    return float(payload)


def _decoded_alias_group(row: pd.Series) -> str:
    parts = [f"{term}={float(row[f'decoded_{term}_weight']):.6f}" for term in ALL_TERMS]
    return "|".join(parts)


def _stage_label(stage_name: str) -> str:
    if stage_name == "initial":
        return "Initial"
    if stage_name == "final_confirmation":
        return "Final"
    match = re.fullmatch(r"refinement_round_(\d+)", stage_name)
    if match:
        return f"R{int(match.group(1))}"
    return stage_name


def _stage_directory_name(frontier_filename: str) -> str:
    if frontier_filename == "initial_frontier.json":
        return "initial"
    if frontier_filename == "final_confirmation_frontier.json":
        return "final_confirmation"
    match = re.fullmatch(r"(refinement_round_\d+)_frontier\.json", frontier_filename)
    if match is None:
        raise ValueError(f"Unsupported frontier file: {frontier_filename}")
    return match.group(1)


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


def _sample_frontier_setting_keys(path: Path, *, limit: int = 32) -> list[str]:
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


def _groups_nonempty(setting: dict[str, dict[str, int]]) -> bool:
    subset_active = any(setting[term]["active"] == 1 for term in SUBSET_TERMS)
    planner_active = any(setting[term]["active"] == 1 for term in PLANNER_TERMS)
    return subset_active and planner_active


def _one_step_neighbors(setting: dict[str, dict[str, int]]) -> list[tuple[str, str]]:
    neighbors: list[tuple[str, str]] = []
    for term in ALL_TERMS:
        updated = {key: value.copy() for key, value in setting.items()}
        current = updated[term]
        if current["active"] == 1:
            current["active"] = 0
            current["bucket"] = 0
            if _groups_nonempty(updated):
                neighbors.append((_encode_setting_key(updated), f"{term.upper()} off"))
        else:
            current["active"] = 1
            current["bucket"] = 0
            if _groups_nonempty(updated):
                neighbors.append((_encode_setting_key(updated), f"{term.upper()} on"))
        if setting[term]["active"] == 1:
            for delta in (-1, 1):
                next_bucket = setting[term]["bucket"] + delta
                if -6 <= next_bucket <= 6:
                    updated = {key: value.copy() for key, value in setting.items()}
                    updated[term]["bucket"] = next_bucket
                    neighbors.append(
                        (
                            _encode_setting_key(updated),
                            f"{term.upper()} {'+' if delta > 0 else '-'}1",
                        )
                    )
    return neighbors


def load_candidates(run_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    search_summary = _read_json(run_dir / "search_summary.json")
    selected_setting_key = str((search_summary.get("selected_setting") or {}).get("setting_key"))
    df = pd.read_csv(run_dir / "reports" / "final_confirmation_candidates.csv")
    df["selected"] = df["setting_key"] == selected_setting_key
    df["alias_group"] = df.apply(_decoded_alias_group, axis=1)
    alias_sizes = df.groupby("alias_group")["setting_key"].transform("size")
    df["alias_group_size"] = alias_sizes

    env_rows: list[dict[str, Any]] = []
    load_total_values: list[float] = []
    difficult_width_rows: list[dict[str, Any]] = []

    for setting_key in df["setting_key"]:
        summary = _read_json(run_dir / "final_confirmation" / setting_key / "setting_summary.json")
        load_total_values.append(float(summary["aggregated"]["avg_planner_load_deviation_total"]))
        for metric_name, width in summary["aggregated"]["difficult_environment_ci_widths"].items():
            difficult_width_rows.append(
                {
                    "setting_key": setting_key,
                    "metric_name": metric_name,
                    "ci_width": float(width),
                }
            )
        for environment in summary["environments"]:
            base_row = {
                "setting_key": setting_key,
                "environment_key": environment["environment_key"],
                "raters": environment["raters"],
                "weeks": environment["weeks"],
                "scenario": environment["scenario"],
                "scenario_kind": environment["scenario_kind"],
                "specialty_concentration": environment["specialty_concentration"],
                "contribution_skew": environment["contribution_skew"],
            }
            for env_metric in ENVIRONMENT_TO_METRIC_KEY.values():
                payload = environment[env_metric]
                env_rows.append(
                    {
                        **base_row,
                        "metric_name": env_metric,
                        "mean": float(payload["mean"]),
                        "mean_ci_lower": float(payload["mean_ci_lower"]),
                        "mean_ci_upper": float(payload["mean_ci_upper"]),
                        "ci_width": float(payload["ci_width"]),
                        "sd": float(payload["sd"]),
                        "se": float(payload["se"]),
                    }
                )

    df["avg_planner_load_deviation_total"] = load_total_values
    for term in ALL_TERMS:
        df[f"{term}_active"] = df[f"{term}_active"].astype(bool)
    numeric_columns = [
        column
        for column in df.columns
        if column.startswith("decoded_")
        or column.startswith("aggregated_")
        or column.startswith("lexicographic_")
        or column in {"composite_regret_worst_case", "composite_regret_average"}
    ]
    df[numeric_columns] = df[numeric_columns].apply(pd.to_numeric)
    df = df.rename(
        columns={
            "aggregated_worst_subset_specialty_l1": "worst_subset_specialty_l1_deviation",
            "aggregated_worst_subset_specialty_max_abs": "worst_subset_specialty_max_abs_deviation",
            "aggregated_worst_subset_anes_a_rater_l1": "worst_subset_anes_a_rater_l1_deviation",
            "aggregated_worst_planner_load_max": "worst_planner_load_deviation_max",
            "aggregated_avg_directed_dyad_repeat_count": "avg_planner_directed_dyad_repeat_count",
            "aggregated_worst_planner_reciprocal_dyad_max": (
                "worst_planner_reciprocal_dyad_penalty_max"
            ),
            "aggregated_avg_abs_target_subset_fraction_gap": "avg_abs_target_subset_fraction_gap",
        }
    )
    df = df.sort_values("rank").reset_index(drop=True)
    env_df = pd.DataFrame(env_rows)
    difficult_df = pd.DataFrame(difficult_width_rows)
    return df, env_df, difficult_df


def load_frontier_context(run_dir: Path, candidates_df: pd.DataFrame) -> pd.DataFrame:
    candidate_keys = set(candidates_df["setting_key"])
    rows: list[dict[str, Any]] = []
    for frontier_path in sorted(run_dir.glob("*_frontier.json")):
        stage_name = (
            _stage_directory_name(frontier_path.name)
            if frontier_path.name != "initial_frontier.json"
            else "initial"
        )
        stage_dir = run_dir / stage_name
        stage_label = _stage_label(stage_name)
        sampled_keys = _sample_frontier_setting_keys(frontier_path, limit=32)
        for setting_key in sampled_keys:
            if setting_key in candidate_keys:
                continue
            summary_path = stage_dir / setting_key / "setting_summary.json"
            if not summary_path.exists():
                continue
            summary = _read_json(summary_path)
            rows.append(
                {
                    "setting_key": setting_key,
                    "stage_label": stage_label,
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
                }
            )
    return pd.DataFrame(rows)


def load_selected_neighborhood(
    run_dir: Path, selected_setting_key: str
) -> tuple[pd.Series, pd.DataFrame]:
    stages = _available_setting_stages(run_dir)
    selected_summary = None
    selected_stage = None
    for stage in reversed(stages):
        if stage == "final_confirmation":
            continue
        summary_path = run_dir / stage / selected_setting_key / "setting_summary.json"
        if summary_path.exists():
            selected_summary = _read_json(summary_path)
            selected_stage = stage
            break
    if selected_summary is None or selected_stage is None:
        raise FileNotFoundError("Unable to locate a pre-final selected setting summary.")

    selected_row = pd.Series(
        {
            "setting_key": selected_setting_key,
            "stage_label": _stage_label(selected_stage),
            "worst_planner_load_deviation_max": float(
                selected_summary["aggregated"]["worst_planner_load_deviation_max"]
            ),
            "worst_planner_reciprocal_dyad_penalty_max": float(
                selected_summary["aggregated"]["worst_planner_reciprocal_dyad_penalty_max"]
            ),
            "avg_planner_directed_dyad_repeat_count": float(
                selected_summary["aggregated"]["avg_planner_directed_dyad_repeat_count"]
            ),
            "composite_regret_worst_case": _composite_worst_case(
                selected_summary["composite_regret"]
            ),
        }
    )

    selected_setting = _parse_setting_key(selected_setting_key)
    rows: list[dict[str, Any]] = []
    for neighbor_key, change_label in _one_step_neighbors(selected_setting):
        neighbor_summary = None
        for stage in reversed(stages):
            if stage == "final_confirmation":
                continue
            summary_path = run_dir / stage / neighbor_key / "setting_summary.json"
            if summary_path.exists():
                neighbor_summary = _read_json(summary_path)
                break
        if neighbor_summary is None:
            continue
        rows.append(
            {
                "setting_key": neighbor_key,
                "change_label": change_label,
                "worst_planner_load_deviation_max": float(
                    neighbor_summary["aggregated"]["worst_planner_load_deviation_max"]
                ),
                "worst_planner_reciprocal_dyad_penalty_max": float(
                    neighbor_summary["aggregated"]["worst_planner_reciprocal_dyad_penalty_max"]
                ),
                "avg_planner_directed_dyad_repeat_count": float(
                    neighbor_summary["aggregated"]["avg_planner_directed_dyad_repeat_count"]
                ),
                "composite_regret_worst_case": _composite_worst_case(
                    neighbor_summary["composite_regret"]
                ),
            }
        )
    neighbors_df = pd.DataFrame(rows).sort_values("change_label").reset_index(drop=True)
    return selected_row, neighbors_df


def load_run_context(run_dir: Path) -> dict[str, Any]:
    candidates_df, environments_df, difficult_df = load_candidates(run_dir)
    context_df = load_frontier_context(run_dir, candidates_df)
    selected_key = str(candidates_df.loc[candidates_df["selected"], "setting_key"].iloc[0])
    neighborhood_selected, neighborhood_df = load_selected_neighborhood(run_dir, selected_key)
    return {
        "run_dir": run_dir,
        "search_summary": _read_json(run_dir / "search_summary.json"),
        "candidates": candidates_df,
        "environments": environments_df,
        "difficult_widths": difficult_df,
        "context": context_df,
        "selected_neighbor_base": neighborhood_selected,
        "neighbors": neighborhood_df,
    }


# %% [markdown]
# ## Load The Run

# %%
ctx = load_run_context(RUN_DIR)
candidates = ctx["candidates"]
environments = ctx["environments"]
context_points = ctx["context"]
neighbors = ctx["neighbors"]
selected_neighbor_base = ctx["selected_neighbor_base"]

print(f"run_dir: {ctx['run_dir']}")
print(f"selected: {ctx['search_summary']['selected_setting']['setting_key']}")
print(f"confirmed candidates: {len(candidates)}")
print(f"context points: {len(context_points)}")
print(f"neighbor points: {len(neighbors)}")


# %% [markdown]
# ## Candidate Table
#
# Start here when you want to inspect the decoded weights and confirmed metrics.

# %%
candidate_view = candidates[
    [
        "rank",
        "setting_key",
        "selected",
        "status",
        "alias_group_size",
        "decoded_x_weight",
        "decoded_y_weight",
        "decoded_z_weight",
        "decoded_a_weight",
        "decoded_b_weight",
        "decoded_c_weight",
        "decoded_d_weight",
        "worst_subset_specialty_l1_deviation",
        "worst_subset_specialty_max_abs_deviation",
        "worst_subset_anes_a_rater_l1_deviation",
        "worst_planner_load_deviation_max",
        "avg_planner_directed_dyad_repeat_count",
        "worst_planner_reciprocal_dyad_penalty_max",
        "avg_abs_target_subset_fraction_gap",
        "composite_regret_worst_case",
    ]
]
_ = candidate_view


# %% [markdown]
# ## Plot Helpers
#
# These functions are intentionally parameterized so you can re-run them with
# different metrics, subset selections, or figure sizes.


# %%
def _ternary_xy(x_weight: float, y_weight: float, z_weight: float) -> tuple[float, float]:
    left = (0.0, 0.0)
    right = (1.0, 0.0)
    top = (0.5, math.sqrt(3.0) / 2.0)
    total = x_weight + y_weight + z_weight
    if math.isclose(total, 0.0):
        return (0.5, math.sqrt(3.0) / 6.0)
    x = (x_weight * left[0] + y_weight * right[0] + z_weight * top[0]) / total
    y = (x_weight * left[1] + y_weight * right[1] + z_weight * top[1]) / total
    return x, y


def plot_subset_ternary(candidates_df: pd.DataFrame, *, annotate: bool = True) -> None:
    fig, ax = plt.subplots(figsize=(9, 7))
    vertices = [(0.0, 0.0), (1.0, 0.0), (0.5, math.sqrt(3.0) / 2.0), (0.0, 0.0)]
    xs, ys = zip(*vertices, strict=False)
    ax.plot(xs, ys, color="black", linewidth=1.2)
    for frac in (0.25, 0.5, 0.75):
        a = _ternary_xy(frac, 1 - frac, 0.0)
        b = _ternary_xy(frac, 0.0, 1 - frac)
        c = _ternary_xy(0.0, frac, 1 - frac)
        ax.plot([a[0], b[0]], [a[1], b[1]], color="#dbeafe", linewidth=1, linestyle="--")
        ax.plot([a[0], c[0]], [a[1], c[1]], color="#dbeafe", linewidth=1, linestyle="--")
        ax.plot([b[0], c[0]], [b[1], c[1]], color="#dbeafe", linewidth=1, linestyle="--")

    for _, row in candidates_df.iterrows():
        x, y = _ternary_xy(
            float(row["decoded_x_weight"]),
            float(row["decoded_y_weight"]),
            float(row["decoded_z_weight"]),
        )
        color = SELECTION_COLORS["selected"] if row["selected"] else SELECTION_COLORS["candidate"]
        edge = SELECTION_COLORS["alias"] if int(row["alias_group_size"]) > 1 else "white"
        ax.scatter(
            x,
            y,
            s=180,
            color=color,
            edgecolor=edge,
            linewidth=2.0,
            zorder=3,
        )
        ax.text(
            x,
            y,
            f"#{int(row['rank'])}",
            color="white",
            ha="center",
            va="center",
            fontsize=9,
            fontweight="bold",
        )
        if annotate:
            ax.text(x + 0.02, y + 0.01, row["setting_key"], fontsize=9)

    ax.text(-0.04, -0.05, "X\nTarget fraction", ha="right", va="top", fontsize=11)
    ax.text(1.04, -0.05, "Y\nSpecialty balance", ha="left", va="top", fontsize=11)
    ax.text(
        0.5,
        math.sqrt(3.0) / 2.0 + 0.06,
        "Z\nAnes-A proportionality",
        ha="center",
        va="bottom",
        fontsize=11,
    )
    ax.set_title("Decoded subset weights")
    ax.set_aspect("equal")
    ax.axis("off")
    plt.show()


def plot_planner_stacked_bars(candidates_df: pd.DataFrame) -> None:
    ordered = candidates_df.sort_values("rank")
    labels = [f"#{rank}" for rank in ordered["rank"]]
    fig, ax = plt.subplots(figsize=(12, 6))
    left = pd.Series([0.0] * len(ordered))
    for term in PLANNER_TERMS:
        values = ordered[f"decoded_{term}_weight"]
        ax.barh(labels, values, left=left, color=PLANNER_COLORS[term], label=term.upper())
        left += values
    for y_index, (_, row) in enumerate(ordered.iterrows()):
        if row["selected"]:
            ax.text(
                1.02,
                y_index,
                "selected",
                va="center",
                fontsize=10,
                color=SELECTION_COLORS["selected"],
            )
    ax.set_xlim(0, 1.15)
    ax.set_xlabel("Decoded planner weight")
    ax.set_ylabel("Confirmed frontier rank")
    ax.set_title("Planner composition by candidate")
    ax.legend(title="Planner term", loc="upper right")
    plt.show()


def plot_planner_parallel(candidates_df: pd.DataFrame) -> None:
    ordered = candidates_df.sort_values("rank")
    fig, ax = plt.subplots(figsize=(10, 5))
    x_positions = list(range(len(PLANNER_TERMS)))
    for _, row in ordered.iterrows():
        values = [float(row[f"decoded_{term}_weight"]) for term in PLANNER_TERMS]
        color = SELECTION_COLORS["selected"] if row["selected"] else SELECTION_COLORS["candidate"]
        linewidth = 3.0 if row["selected"] else 1.8
        ax.plot(x_positions, values, color=color, linewidth=linewidth, alpha=0.9)
        ax.scatter(x_positions, values, color=color, s=50)
        ax.text(x_positions[-1] + 0.05, values[-1], f"#{int(row['rank'])}", va="center", fontsize=9)
    ax.set_xticks(x_positions, [term.upper() for term in PLANNER_TERMS])
    ax.set_ylim(0, 1)
    ax.set_ylabel("Decoded planner weight")
    ax.set_title("Planner weight parallel coordinates")
    plt.show()


def plot_planner_projections(candidates_df: pd.DataFrame) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(12, 5), sharex=False, sharey=False)
    projections = [
        ("decoded_b_weight", "decoded_d_weight", "B directed dyad", "D specialty exposure"),
        ("decoded_a_weight", "decoded_c_weight", "A load balance", "C reciprocal dyad"),
    ]
    for ax, (x_col, y_col, x_label, y_label) in zip(axes, projections, strict=True):
        for _, row in candidates_df.iterrows():
            color = (
                SELECTION_COLORS["selected"] if row["selected"] else SELECTION_COLORS["candidate"]
            )
            ax.scatter(row[x_col], row[y_col], s=140, color=color, edgecolor="white", linewidth=1.0)
            ax.text(
                row[x_col],
                row[y_col],
                f"#{int(row['rank'])}",
                color="white",
                ha="center",
                va="center",
                fontsize=9,
                fontweight="bold",
            )
        ax.set_xlabel(x_label)
        ax.set_ylabel(y_label)
        ax.set_xlim(-0.02, 1.02)
        ax.set_ylim(-0.02, 1.02)
        ax.set_title(f"{x_label} vs {y_label}")
    fig.tight_layout()
    plt.show()


def plot_tradeoff_panels(
    candidates_df: pd.DataFrame,
    context_df: pd.DataFrame,
    *,
    annotate_ranks: bool = True,
) -> None:
    panels = [
        ("worst_planner_load_deviation_max", "worst_planner_reciprocal_dyad_penalty_max"),
        ("worst_planner_load_deviation_max", "avg_planner_directed_dyad_repeat_count"),
        ("worst_subset_anes_a_rater_l1_deviation", "worst_subset_specialty_l1_deviation"),
        ("avg_abs_target_subset_fraction_gap", "worst_subset_specialty_l1_deviation"),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(14, 10))
    for ax, (x_metric, y_metric) in zip(axes.flatten(), panels, strict=True):
        if not context_df.empty:
            ax.scatter(
                context_df[x_metric],
                context_df[y_metric],
                s=22,
                color=SELECTION_COLORS["context"],
                alpha=0.8,
                label="sampled frontier context",
            )
        for _, row in candidates_df.iterrows():
            color = (
                SELECTION_COLORS["selected"] if row["selected"] else SELECTION_COLORS["candidate"]
            )
            ax.scatter(
                row[x_metric], row[y_metric], s=150, color=color, edgecolor="white", linewidth=1.0
            )
            if annotate_ranks:
                ax.text(
                    row[x_metric],
                    row[y_metric],
                    f"#{int(row['rank'])}",
                    color="white",
                    ha="center",
                    va="center",
                    fontsize=9,
                    fontweight="bold",
                )
        ax.set_xlabel(METRIC_LABELS[x_metric])
        ax.set_ylabel(METRIC_LABELS[y_metric])
        ax.set_title(f"{METRIC_LABELS[y_metric]} vs {METRIC_LABELS[x_metric]}")
    handles = [
        Line2D(
            [0],
            [0],
            marker="o",
            color="w",
            markerfacecolor=SELECTION_COLORS["context"],
            markersize=8,
            label="sampled frontier context",
        ),
        Line2D(
            [0],
            [0],
            marker="o",
            color="w",
            markerfacecolor=SELECTION_COLORS["candidate"],
            markersize=10,
            label="confirmed candidate",
        ),
        Line2D(
            [0],
            [0],
            marker="o",
            color="w",
            markerfacecolor=SELECTION_COLORS["selected"],
            markersize=10,
            label="selected",
        ),
    ]
    fig.legend(handles=handles, loc="upper center", ncol=3, frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    plt.show()


def plot_load_vs_reciprocal_errorbars(
    candidates_df: pd.DataFrame, environments_df: pd.DataFrame
) -> None:
    fig, ax = plt.subplots(figsize=(10, 7))
    for _, row in candidates_df.iterrows():
        setting_envs = environments_df[environments_df["setting_key"] == row["setting_key"]]
        load_env = (
            setting_envs[setting_envs["metric_name"] == "planner_load_deviation_max"]
            .sort_values("mean", ascending=False)
            .iloc[0]
        )
        reciprocal_env = (
            setting_envs[setting_envs["metric_name"] == "planner_reciprocal_dyad_penalty_max"]
            .sort_values("mean", ascending=False)
            .iloc[0]
        )
        x = row["worst_planner_load_deviation_max"]
        y = row["worst_planner_reciprocal_dyad_penalty_max"]
        xerr = [[x - load_env["mean_ci_lower"]], [load_env["mean_ci_upper"] - x]]
        yerr = [[y - reciprocal_env["mean_ci_lower"]], [reciprocal_env["mean_ci_upper"] - y]]
        color = SELECTION_COLORS["selected"] if row["selected"] else SELECTION_COLORS["candidate"]
        ax.errorbar(
            x, y, xerr=xerr, yerr=yerr, fmt="o", markersize=10, color=color, ecolor=color, capsize=4
        )
        ax.text(x + 0.04, y + 0.02, f"#{int(row['rank'])}", fontsize=10)
    ax.set_xlabel(METRIC_LABELS["worst_planner_load_deviation_max"])
    ax.set_ylabel(METRIC_LABELS["worst_planner_reciprocal_dyad_penalty_max"])
    ax.set_title("Worst load max vs worst reciprocal dyad max with worst-cell 95% CIs")
    plt.show()


def plot_regret_heatmap(candidates_df: pd.DataFrame) -> None:
    ordered = candidates_df.sort_values("rank")
    matrix = ordered[RANKED_REGRET_COLUMNS].to_numpy()
    fig, ax = plt.subplots(figsize=(11, 6))
    image = ax.imshow(matrix, cmap="Blues", aspect="auto")
    ax.set_xticks(range(len(RANKED_REGRET_COLUMNS)))
    ax.set_xticklabels(
        [
            "Subset\nL1",
            "Subset\nmax",
            "Anes-A\nL1",
            "Load\nmax",
            "Directed\ndyad",
            "Reciprocal\ndyad",
            "Target\ngap",
            "Composite\nworst",
            "Composite\navg",
        ]
    )
    ax.set_yticks(range(len(ordered)))
    ax.set_yticklabels([f"#{int(rank)}" for rank in ordered["rank"]])
    ax.set_title("Confirmed frontier regret heatmap")
    for i in range(matrix.shape[0]):
        for j in range(matrix.shape[1]):
            color = "white" if matrix[i, j] > matrix.max() * 0.55 else "black"
            ax.text(j, i, f"{matrix[i, j]:.3f}", ha="center", va="center", fontsize=8, color=color)
    fig.colorbar(image, ax=ax, fraction=0.025, pad=0.02)
    plt.show()


def plot_selected_neighborhood(selected_row: pd.Series, neighbors_df: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(10, 7))
    sx = selected_row["worst_planner_load_deviation_max"]
    sy = selected_row["worst_planner_reciprocal_dyad_penalty_max"]
    base = selected_row["composite_regret_worst_case"]
    ax.scatter(
        sx,
        sy,
        s=220,
        color=SELECTION_COLORS["selected"],
        edgecolor="white",
        linewidth=1.0,
        zorder=3,
    )
    ax.text(sx, sy, "S", color="white", ha="center", va="center", fontweight="bold")
    for _, row in neighbors_df.iterrows():
        nx = row["worst_planner_load_deviation_max"]
        ny = row["worst_planner_reciprocal_dyad_penalty_max"]
        delta = row["composite_regret_worst_case"] - base
        if delta <= -0.015:
            color = "#16a34a"
        elif delta >= 0.015:
            color = "#ea580c"
        else:
            color = "#0284c7"
        ax.plot([sx, nx], [sy, ny], color=color, linewidth=2.0, alpha=0.8)
        ax.scatter(nx, ny, s=110, color=color, edgecolor="white", linewidth=1.0)
        ax.text(nx + 0.04, ny + 0.02, row["change_label"], fontsize=9)
    ax.set_xlabel(METRIC_LABELS["worst_planner_load_deviation_max"])
    ax.set_ylabel(METRIC_LABELS["worst_planner_reciprocal_dyad_penalty_max"])
    ax.set_title("Evaluated one-step neighborhood around the selected setting")
    plt.show()


def plot_environment_metric(
    environments_df: pd.DataFrame,
    *,
    setting_key: str,
    metric_name: str,
    top_n: int = 20,
) -> None:
    env_metric = ENVIRONMENT_TO_METRIC_KEY[metric_name]
    subset = environments_df[
        (environments_df["setting_key"] == setting_key)
        & (environments_df["metric_name"] == env_metric)
    ].copy()
    if metric_name == "avg_abs_target_subset_fraction_gap":
        subset["sort_value"] = subset["mean"].abs()
    else:
        subset["sort_value"] = subset["mean"]
    subset = subset.sort_values("sort_value", ascending=False).head(top_n)
    fig, ax = plt.subplots(figsize=(12, max(4, top_n * 0.35)))
    ax.barh(subset["environment_key"], subset["mean"], color="#1d4ed8")
    ax.errorbar(
        subset["mean"],
        subset["environment_key"],
        xerr=[
            subset["mean"] - subset["mean_ci_lower"],
            subset["mean_ci_upper"] - subset["mean"],
        ],
        fmt="none",
        ecolor="#0f172a",
        capsize=3,
    )
    ax.invert_yaxis()
    ax.set_xlabel(METRIC_LABELS[metric_name])
    ax.set_title(f"{METRIC_LABELS[metric_name]} by environment for {setting_key}")
    plt.show()


# %% [markdown]
# ## Default Plot Pass
#
# Re-run any of these cells after changing filter expressions or function args.

# %%
plot_subset_ternary(candidates)

# %%
plot_planner_stacked_bars(candidates)

# %%
plot_planner_parallel(candidates)

# %%
plot_planner_projections(candidates)

# %%
plot_tradeoff_panels(candidates, context_points)

# %%
plot_load_vs_reciprocal_errorbars(candidates, environments)

# %%
plot_regret_heatmap(candidates)

# %%
plot_selected_neighborhood(selected_neighbor_base, neighbors)


# %% [markdown]
# ## Environment Drilldown
#
# Pick one candidate and one metric, then inspect the most difficult
# environments for that pair.

# %%
SETTING_KEY = str(candidates.loc[candidates["selected"], "setting_key"].iloc[0])
METRIC_NAME = "worst_planner_reciprocal_dyad_penalty_max"
TOP_N = 20

plot_environment_metric(
    environments,
    setting_key=SETTING_KEY,
    metric_name=METRIC_NAME,
    top_n=TOP_N,
)


# %% [markdown]
# ## Quick Filters
#
# Examples you can modify when exploring alternatives.

# %%
dyad_focused = candidates.sort_values(
    ["worst_planner_reciprocal_dyad_penalty_max", "avg_planner_directed_dyad_repeat_count"]
)[
    [
        "rank",
        "setting_key",
        "selected",
        "decoded_a_weight",
        "decoded_b_weight",
        "decoded_c_weight",
        "decoded_d_weight",
        "worst_planner_load_deviation_max",
        "avg_planner_directed_dyad_repeat_count",
        "worst_planner_reciprocal_dyad_penalty_max",
        "composite_regret_worst_case",
    ]
]
_ = dyad_focused


# %%
balanced_candidates = candidates[
    (candidates["worst_planner_reciprocal_dyad_penalty_max"] <= 1.8)
    & (candidates["worst_planner_load_deviation_max"] <= 4.6)
].sort_values("composite_regret_worst_case")
balanced_candidates[
    [
        "rank",
        "setting_key",
        "selected",
        "decoded_a_weight",
        "decoded_b_weight",
        "decoded_c_weight",
        "decoded_d_weight",
        "worst_planner_load_deviation_max",
        "avg_planner_directed_dyad_repeat_count",
        "worst_planner_reciprocal_dyad_penalty_max",
        "composite_regret_worst_case",
    ]
]


# %% [markdown]
# ## Optional Widgets
#
# If `ipywidgets` is available, this cell gives you dropdowns for quick
# environment-level drilldowns.

# %%
if HAS_WIDGETS:
    assert widgets is not None
    assert display is not None
    setting_dropdown = widgets.Dropdown(
        options=list(candidates["setting_key"]),
        value=SETTING_KEY,
        description="Setting",
        layout=widgets.Layout(width="90%"),
    )
    metric_dropdown = widgets.Dropdown(
        options=list(ENVIRONMENT_TO_METRIC_KEY.keys()),
        value=METRIC_NAME,
        description="Metric",
        layout=widgets.Layout(width="90%"),
    )
    top_n_slider = widgets.IntSlider(
        value=20,
        min=5,
        max=40,
        step=1,
        description="Top N",
        continuous_update=False,
    )

    def _interactive_environment_plot(setting_key: str, metric_name: str, top_n: int) -> None:
        plot_environment_metric(
            environments,
            setting_key=setting_key,
            metric_name=metric_name,
            top_n=top_n,
        )

    display(
        widgets.interactive_output(
            _interactive_environment_plot,
            {
                "setting_key": setting_dropdown,
                "metric_name": metric_dropdown,
                "top_n": top_n_slider,
            },
        )
    )
    display(widgets.VBox([setting_dropdown, metric_dropdown, top_n_slider]))
else:
    print("ipywidgets is not installed in this environment. The notebook still works without it.")
