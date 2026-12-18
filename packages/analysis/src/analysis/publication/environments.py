"""Draw the simulation environments figure."""

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

BLUE = "#356A91"
GRAY = "#777777"
LIGHT = "#D9E3EB"
INK = "#252525"


def draw_data(data):
    grid = data["panel_a"]
    fractions = data["panel_c"]["profile_fractions_percent"]
    scenario_rows = data["panel_b"]["scenario_rows"]
    assert len(grid["cells"]) * len(scenario_rows) == 252
    plt.rcParams.update(
        {
            "font.family": "Arial",
            "font.size": 10,
            "axes.labelsize": 10,
            "axes.titlesize": 11,
            "xtick.labelsize": 9.5,
            "ytick.labelsize": 9.5,
            "svg.fonttype": "none",
            "pdf.fonttype": 42,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.linewidth": 0.7,
            "savefig.facecolor": "white",
        }
    )

    fig = plt.figure(figsize=(8, 7.6))

    def title(x, y, text):
        fig.text(x, y, text, fontsize=11.3, weight="bold", va="bottom", color=INK)

    title(0.035, 0.968, "A  Simulation environment grid")
    fig.text(0.035, 0.944, "36 families; cells show mean accrued cases", fontsize=9.6, color=INK)
    rows = sorted({(v["raters"], v["weeks"]) for v in grid["cells"]})
    columns = [(c, "/".join(map(str, s))) for c in [0.4, 0.8] for s in fractions]
    indexed = {
        (v["raters"], v["weeks"], v["concentration"], v["skew_label"]): v for v in grid["cells"]
    }
    probabilities = np.array(
        [[indexed[(r, w, c, s)]["on_service_probability"] for c, s in columns] for r, w in rows]
    )
    means = np.array(
        [[indexed[(r, w, c, s)]["mean_finalized_cases"] for c, s in columns] for r, w in rows]
    )
    ax = fig.add_axes([0.19, 0.508, 0.305, 0.402])
    cmap = LinearSegmentedColormap.from_list("clinical_blue", ["#F2F5F8", BLUE])
    image = ax.imshow(probabilities, vmin=0, vmax=1, cmap=cmap, aspect="auto")
    for i in range(9):
        for j in range(4):
            ax.text(
                j,
                i,
                f"{means[i, j]:.0f}",
                ha="center",
                va="center",
                fontsize=10,
                color="white" if probabilities[i, j] > 0.69 else INK,
            )
    ax.set_xticks(range(4), [f"{c:.1f}\nProfile {j % 2 + 1}" for j, (c, _) in enumerate(columns)])
    ax.set_yticks(range(9), [f"{r} clinicians, {w} wk" for r, w in rows], fontsize=9.2)
    ax.set_xlabel("Specialty concentration / contribution profile", fontsize=8.8, labelpad=5)
    ax.tick_params(length=0)
    for y in [2.5, 5.5]:
        ax.axhline(y, color="white", linewidth=2)
    ax.axvline(1.5, color="white", linewidth=2)
    colorbar = fig.colorbar(
        image, cax=fig.add_axes([0.19, 0.405, 0.305, 0.015]), orientation="horizontal"
    )
    colorbar.set_ticks([0, 0.25, 0.5, 0.75, 1], labels=["0", "25", "50", "75", "100"])
    colorbar.ax.tick_params(length=2, labelsize=9)
    colorbar.set_label("Daily probability of clinical service, %", fontsize=9.2, labelpad=3)

    title(0.555, 0.968, "B  Accrual and roster scenarios")
    fig.text(0.555, 0.944, "7 scenarios × 36 families = 252 environments", fontsize=9.1, color=INK)
    panel = fig.add_axes([0.555, 0.385, 0.43, 0.525])
    panel.axis("off")
    for i, (_, name, description) in enumerate(scenario_rows):
        y = 1 - i * 0.151
        panel.text(0, y, name, fontsize=10.1, weight="bold", va="top", color=INK)
        panel.text(
            0, y - 0.043, description, fontsize=9.7, va="top", color="#444444", linespacing=1.12
        )

    title(0.035, 0.305, "C  Clinician contribution profiles")
    ax = fig.add_axes([0.115, 0.105, 0.355, 0.16])
    left = np.zeros(2)
    bar_colors = [LIGHT, GRAY, BLUE]
    for j, color in enumerate(bar_colors):
        values = np.array([row[j] for row in fractions])
        ax.barh(
            [0, 1], values, left=left, height=0.53, color=color, edgecolor="white", linewidth=0.8
        )
        for i, value in enumerate(values):
            ax.text(
                left[i] + value / 2,
                i,
                f"{value}%",
                ha="center",
                va="center",
                fontsize=10.2,
                color=INK if j == 0 else "white",
            )
        left += values
    ax.set_yticks([0, 1], ["Profile 1", "Profile 2"], fontsize=9.8)
    ax.set_ylim(1.55, -0.55)
    ax.set_xlim(0, 100)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("Proportion of clinicians, %", labelpad=3)
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    ax.tick_params(axis="x", length=3)
    fig.legend(
        handles=[
            Patch(facecolor=color, label=label)
            for color, label in zip(
                bar_colors, ["Low (0.5×)", "Standard (1×)", "High (1.5×)"], strict=False
            )
        ],
        loc="lower left",
        bbox_to_anchor=(0.03, 0.008),
        ncol=3,
        frameon=False,
        fontsize=9.2,
        handlelength=1,
        columnspacing=0.8,
        handletextpad=0.35,
    )

    title(0.555, 0.305, "D  Specialty concentration")
    ax = fig.add_axes([0.645, 0.105, 0.33, 0.16])
    for i, concentration in enumerate([0.4, 0.8]):
        ends = [100 * concentration / 2, 100 * concentration]
        ax.plot(ends, [i, i], color=GRAY, linewidth=1.4, zorder=1)
        ax.scatter(ends[0], i, marker="s", color=GRAY, s=35, zorder=2)
        ax.scatter(ends[1], i, marker="o", color=BLUE, s=37, zorder=2)
        for value in ends:
            ax.annotate(
                f"{value:.0f}%",
                (value, i),
                xytext=(0, 8),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=9.8,
            )
    ax.set_yticks([0, 1], ["0.4", "0.8"])
    ax.set_ylabel("Concentration", fontsize=9.5, labelpad=2)
    ax.set_ylim(1.55, -0.55)
    ax.set_xlim(0, 100)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("Probability per preferred specialty, %", fontsize=9.5, labelpad=3)
    ax.tick_params(length=3)
    fig.legend(
        handles=[
            Line2D(
                [], [], linestyle="none", marker="s", color=GRAY, label="2 preferred specialties"
            ),
            Line2D([], [], linestyle="none", marker="o", color=BLUE, label="1 preferred specialty"),
        ],
        loc="lower left",
        bbox_to_anchor=(0.555, 0.003),
        ncol=1,
        frameon=False,
        fontsize=9.3,
        handlelength=1,
        handletextpad=0.35,
        labelspacing=0.25,
    )
    return fig
