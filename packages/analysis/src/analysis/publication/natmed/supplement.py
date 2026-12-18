"""Extended Data source panels and separate proposals for author review."""

import re

import numpy as np
import pandas as pd
from matplotlib.collections import PathCollection
from matplotlib.colors import to_hex
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.text import Text

from .. import allocation, asa_agreement, cohort_flow, environments
from .style import BLUE, MM, RED, contrast_text, theme


def restyle(fig, h):
    fig.set_size_inches(180 / MM, h / MM)
    for ax in fig.axes:
        ax.grid(False, which="both")
        ax.tick_params(labelsize=6, width=0.5, length=2.2)
        for spine in ax.spines.values():
            spine.set_linewidth(0.55)
    theme()
    colors = {"#356a91": BLUE, "#b44b4b": RED}
    for artist in fig.findobj(lambda a: isinstance(a, (Patch, PathCollection))):
        face = artist.get_facecolor()
        if isinstance(artist, PathCollection):
            if len(face) != 1:
                continue
            face = face[0]
        if to_hex(face) in colors:
            artist.set_facecolor(colors[to_hex(face)])
    for line in fig.findobj(Line2D):
        if to_hex(line.get_color()) in colors:
            line.set_color(colors[to_hex(line.get_color())])
        line.set_linewidth(min(1, line.get_linewidth()))
    for t in fig.findobj(Text):
        s = t.get_text()
        t.set_fontsize(min(7, max(5.6, t.get_fontsize() * 0.74)))
        if t.get_color() != "white":
            t.set_color("black")
        s = (
            s.replace(" vs ", " versus ")
            .replace(" vs\n", " versus\n")
            .replace("n=", "n = ")
            .replace(", %", " (%)")
            .replace("Row %", "Row share (%)")
            .replace("3435", "3,435")
        )
        s = re.sub(r"\bvs\b", "versus", s).replace("–", " to ")
        s = re.sub(r"(?<![.\d])(\d+)%", r"\1.0%", s)
        t.set_text(re.sub(r"(?<=\d)\u2009(?=\d{3})", ",", s))
    return fig


def flow(inputs):
    theme()
    frames = inputs.panel_set("ED_Fig_1_case_flow", "ab")
    counts = frames["a"].iloc[0].to_dict() | frames["b"].iloc[0].to_dict()
    fig = restyle(
        cohort_flow.draw_data(counts, counts["selected_retained"], synthetic=inputs.synthetic), 158
    )
    ax = fig.axes[0]
    for t in list(ax.texts):
        if t.get_text().startswith(("A  ", "B  ")):
            x, y = t.get_position()
            t.set_x(x + 0.2)
            ax.text(x, y, t.get_text()[0].lower(), fontsize=8, weight="bold", va="center")
            t.set_text(t.get_text()[3:])
            t.set_weight("normal")
    return fig, frames


def headers(fig):
    for t in list(fig.texts):
        title = t.get_text()
        if re.match(r"^[A-F]  ", title):
            x, y = t.get_position()
            fig.text(x, y, title[0].lower(), fontsize=8, weight="bold", va="bottom")
            t.set_x(x + 0.027)
            t.set_fontsize(7)
            t.set_weight("normal")
            t.set_text(" ".join(title[3:].split()))


def heatmap_contrast(ax):
    (image,) = ax.images
    colors = image.to_rgba(image.get_array())
    for label in ax.texts:
        x, y = label.get_position()
        label.set_color(contrast_text(colors[int(y), int(x)]))


def simulation(inputs):
    theme()
    fig = restyle(environments.draw_data(inputs.simulation), 167)
    headers(fig)
    heatmap_contrast(fig.axes[0])
    for t in list(fig.texts):
        if t.get_text() == "Simulation environment grid":
            t.set_text("Mean cases accrued by simulation environment")
        if t.get_text().startswith(("36 families", "7 scenarios")):
            t.remove()
    for t in fig.axes[2].texts:
        if t.get_weight() != "bold":
            t.set_text(t.get_text().replace("\n", " "))
            t.set_fontsize(6)
    fig.axes[3].spines["left"].set_visible(True)
    for j, legend in enumerate(fig.legends):
        legend.set_bbox_to_anchor((0.026 if j == 0 else 0.55, 0.012))
        for t in legend.get_texts():
            t.set_fontsize(5.6)
    d = inputs.simulation
    a = pd.DataFrame(d["panel_a"]["cells"]).drop(columns="skew")
    b = pd.DataFrame(d["panel_b"]["scenario_rows"], columns=["scenario", "name", "description"])
    c = pd.DataFrame(
        d["panel_c"]["profile_fractions_percent"],
        columns=["low_percent", "standard_percent", "high_percent"],
    )
    c.insert(0, "profile", [1, 2])
    c["volume_multipliers"] = "0.5, 1, 1.5"
    extra = d["panel_d"]
    return fig, dict(
        a=a, b=b, c=c, d=pd.DataFrame({k: v for k, v in extra.items() if isinstance(v, list)})
    )


def benchmark(inputs):
    theme()
    fig = restyle(allocation.draw_data(inputs.allocation), 216)
    ax = fig.axes[0]
    ax.set_position([0.32, 0.65, 0.64, 0.30])
    ax.set_ylim(7.6, -0.6)
    for j, points in enumerate(ax.collections):
        y = np.arange(len(ax.get_yticks())) + (j - 1.5) * 0.24
        points.set_offsets(np.column_stack((points.get_offsets()[:, 0], y)))
        points.set_sizes([11])
        points.set_linewidth(0.5)
        points.set_edgecolor("face")
    # Only random draws have intervals. Match their vertical positions to the squares.
    for line, y in zip(ax.lines, ax.collections[2].get_offsets()[:, 1], strict=True):
        line.set_ydata([y, y])
    fig.legends[0].set_bbox_to_anchor((0.32, 0.608))
    # Align the top heading with panels b and d without moving the specialty labels.
    left = next(t.get_position()[0] for t in fig.texts if t.get_text().startswith("B  "))
    next(t for t in fig.texts if t.get_text().startswith("A  ")).set_x(left)
    headers(fig)
    for a in fig.axes:
        a.set_xlabel(
            a.get_xlabel()
            .replace("Cases selected", "Cases selected (n)")
            .replace("Cases from mean", "Cases from mean (n)")
            .replace("Pairs used >1 time", "Pairs used >1 time (n)")
            .replace("Assignments per pair", "Assignments per pair (n)")
        )
    d = inputs.allocation
    sel = d["selection_rows"]
    assign = d["assignment_rows"]
    a = pd.DataFrame(
        [
            {
                "specialty": name,
                "family": row["family"],
                **{k: v[j] if v else None for k, v in row["specialty_counts"].items()},
            }
            for row in sel
            for j, name in enumerate(allocation.SHORT_SPECIALTIES)
        ]
    )

    def metric(rows, k):
        return pd.DataFrame([dict(family=r["family"], metric=k, **r[k]) for r in rows])

    return fig, dict(
        a=a,
        b=metric(sel, "imbalance_percent"),
        c=pd.DataFrame(sel)[["family", "selected_cases", "completion_percent"]],
        d=metric(assign, "workload_deviation"),
        e=metric(assign, "repeated_pairs"),
        f=metric(assign, "maximum_per_pair"),
    )


def agreement(inputs):
    theme()
    frames = inputs.panel_set("Supp_asa_agreement", "ab")
    matrix = frames["a"].iloc[:, 1:].to_numpy()
    # Wrap the original labels before the Nature style pass expands "vs".
    rows = frames["b"].astype(object).where(frames["b"].notna(), None).to_dict("records")
    for row in rows:
        for col in ("label", "comparator"):
            row[col] = row[col].replace(" versus ", " vs ")
    fig, bounds = asa_agreement.draw_data(matrix, rows)
    # Preserve the original forest's export bounds, including the key below the axes.
    factor = 8.6 / bounds.height
    for a in fig.axes:
        x, y, w, h = a.get_position().bounds
        a.set_position([x, 1 - (1 - y) * factor, w, h * factor])
    for t in fig.texts:
        t.set_y(1 - (1 - t.get_position()[1]) * factor)
    for leg in fig.legends:
        x, y = leg.get_bbox_to_anchor().transformed(fig.transFigure.inverted()).p0
        leg.set_bbox_to_anchor((x, 1 - (1 - y) * factor))
    restyle(fig, 222)
    heatmap_contrast(fig.axes[0])
    for t in fig.texts:
        if t.get_text() in ["A", "B"]:
            t.set_text(t.get_text().lower())
            t.set_fontsize(8)
            t.set_weight("bold")
        else:
            t.set_weight("normal")
            t.set_fontsize(7)
    for t in fig.findobj(Text):
        if t.get_text() == "This study":
            t.set_weight("bold")
        if t.get_text() == "Cases":
            t.set_text("Cases (n)")
        t.set_text(
            t.get_text()
            .replace(" vs.", " versus")
            .replace("95.0% CI", "95% CI")
            .replace("2851", "2,851")
            .replace("10 864", "10,864")
            .replace("1357", "1,357")
        )
    a = fig.axes[0]
    a.spines["left"].set_visible(True)
    a.spines["bottom"].set_visible(True)
    a.tick_params(which="minor", length=0)
    a.set_yticks(
        range(4),
        [
            f"{label} (n = {n})"
            for label, n in zip(["I", "II", "III", "IV"], matrix.sum(axis=1), strict=True)
        ],
    )
    for tick in fig.axes[-1].get_xticklabels():
        tick.set_color("black")
    return fig, frames
