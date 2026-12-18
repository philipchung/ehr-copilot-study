"""Draw the allocation performance figure."""

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D

FAMILIES = [
    "Best achievable (in hindsight)",
    "Study as conducted",
    "Random allocation",
    "Simple balanced rules",
]
COLORS = ["#252525", "#356A91", "#777777", "#B44B4B"]
MARKERS = ["D", "o", "s", "^"]
SHORT_SPECIALTIES = [
    "Cardiothoracic and vascular surgery",
    "Cutaneous and reconstructive surgery",
    "General surgery",
    "Head and neck surgery",
    "Neurosurgery",
    "Orthopedic surgery and podiatry",
    "Procedural services (NORA)",
    "Urologic and gynecologic surgery",
]


def draw_data(data):
    plt.rcParams.update(
        {
            "font.family": "Arial",
            "font.size": 9,
            "axes.labelsize": 9,
            "xtick.labelsize": 8.5,
            "ytick.labelsize": 9,
            "svg.fonttype": "none",
            "pdf.fonttype": 42,
            "axes.spines.top": False,
            "axes.spines.right": False,
        }
    )
    fig = plt.figure(figsize=(8, 8.5), facecolor="white")
    handles = [
        Line2D([], [], color=color, marker=marker, lw=0, ms=5, label=family)
        for family, color, marker in zip(FAMILIES, COLORS, MARKERS, strict=False)
    ]
    fig.legend(
        handles=[handles[i] for i in (0, 2, 1, 3)],
        frameon=False,
        fontsize=9,
        ncol=2,
        loc="upper left",
        bbox_to_anchor=(0.32, 0.625),
        borderaxespad=0,
        columnspacing=1.5,
        handletextpad=0.6,
    )

    def title(x: float, y: float, text: str) -> None:
        fig.text(x, y, text, fontweight="bold", fontsize=10, va="bottom")

    title(0.035, 0.969, "A  Specialty composition of selected cases")
    ax = fig.add_axes([0.32, 0.72, 0.64, 0.23])
    ax.axvspan(7, 8, color="#E5E8EB", zorder=0)
    for j, row in enumerate(data["selection_rows"]):
        y = np.arange(8) + (j - 1.5) * 0.15
        metric = row["specialty_counts"]
        if metric["p025"] is not None:
            for lo, hi, position in zip(metric["p025"], metric["p975"], y, strict=False):
                ax.plot([lo, hi], [position, position], color=COLORS[j], lw=0.9, zorder=2)
        ax.scatter(metric["mean"], y, s=21, color=COLORS[j], marker=MARKERS[j], zorder=3)
    ax.set_yticks(range(8), SHORT_SPECIALTIES)
    ax.set_ylim(7.65, -0.65)
    ax.set_xlim(-0.4, 20)
    ax.set_xticks([0, 5, 10, 15, 20])
    ax.set_xlabel("Cases selected\n(target: 7–8 per specialty)", fontsize=8.5)
    ax.tick_params(length=3, width=0.7)

    title(0.28, 0.543, "B  Specialty imbalance")
    title(0.68, 0.543, "C  Subset completion")
    row_labels = [family.replace(" (in hindsight)", "\n(in hindsight)") for family in FAMILIES]

    def label_rows(bottom: float, height: float) -> None:
        lab = fig.add_axes([0.035, bottom, 0.225, height])
        lab.set_ylim(3.55, -0.55)
        lab.axis("off")
        for i, label in enumerate(row_labels):
            lab.text(1, i, label, fontsize=9, ha="right", va="center", color=COLORS[i])

    def metric_axes(
        rect: list[float],
        rows: list[dict],
        key: str,
        limit: float,
        ticks: list[float],
        xlabel: str,
        decimals: int = 1,
    ) -> None:
        axis = fig.add_axes(rect)
        axis.set_ylim(3.55, -0.55)
        axis.set_xlim(-0.06 * limit, limit)
        axis.set_xticks(ticks)
        axis.set_yticks([])
        axis.set_xlabel(xlabel, fontsize=8.5)
        axis.tick_params(length=3, width=0.7)
        for i, row in enumerate(rows):
            metric = row[key]
            if metric["p025"] is not None:
                axis.plot([metric["p025"], metric["p975"]], [i, i], color=COLORS[i], lw=1.1)
            axis.scatter(metric["mean"], i, s=25, color=COLORS[i], marker=MARKERS[i], zorder=3)
            label = f"{metric['mean']:.{decimals}f}"
            if key in ("repeated_pairs", "maximum_per_pair") and i != 2:
                label = f"{metric['mean']:.0f}"
            axis.text(limit * 0.99, i, label, fontsize=8.5, ha="right", va="center")

    label_rows(0.375, 0.145)
    metric_axes(
        [0.28, 0.375, 0.29, 0.145],
        data["selection_rows"],
        "imbalance_percent",
        37,
        [0, 10, 20, 30],
        "Deviation from equal share, %\n(lower is better)",
    )
    axis = fig.add_axes([0.68, 0.375, 0.28, 0.145])
    axis.set_ylim(3.55, -0.55)
    axis.set_xlim(-1.5, 82)
    axis.set_xticks([0, 20, 40, 60])
    axis.set_yticks([])
    axis.set_xlabel("Cases selected\n(target: 60)", fontsize=8.5)
    axis.axvline(60, color="#BBBBBB", ls=":", lw=0.8)
    for i, row in enumerate(data["selection_rows"]):
        axis.scatter(row["selected_cases"], i, s=25, color=COLORS[i], marker=MARKERS[i], zorder=3)
        axis.text(81, i, f"{row['selected_cases']}/60", ha="right", va="center", fontsize=8.5)
    axis.tick_params(length=3, width=0.7)
    title(0.28, 0.246, "D  Workload\n    imbalance")
    title(0.525, 0.246, "E  Repeated\n    rater pairs")
    title(0.77, 0.246, "F  Maximum\n    per pair")
    label_rows(0.075, 0.147)
    metric_axes(
        [0.28, 0.075, 0.19, 0.147],
        data["assignment_rows"],
        "workload_deviation",
        14,
        [0, 5, 10],
        "Cases from mean\n(lower is better)",
    )
    metric_axes(
        [0.525, 0.075, 0.19, 0.147],
        data["assignment_rows"],
        "repeated_pairs",
        65,
        [0, 20, 40, 60],
        "Pairs used >1 time\n(lower is better; target: 0)",
    )
    metric_axes(
        [0.77, 0.075, 0.19, 0.147],
        data["assignment_rows"],
        "maximum_per_pair",
        7,
        [0, 2, 4, 6],
        "Assignments per pair\n(lower is better; target: 1)",
    )
    return fig
