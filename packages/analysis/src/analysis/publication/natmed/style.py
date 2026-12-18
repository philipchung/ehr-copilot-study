"""Physical layout, typography and colour for the Nature Medicine edition."""

from string import ascii_lowercase

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap, to_rgb
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

BLUE, RED, MISS = "#0072B2", "#D55E00", "#44AA99"
COLORS = {"Helpful": BLUE, "Harmful": RED, "Near Miss": MISS}
PLANS = ["No Impact", "Confirmed Plan", "Refined Plan", "Changed Plan"]
PLAN_COLORS = ["#ededed", "#aaaeb2", "#C9ACEE", "#542788"]
MM = 25.4
MAPS = {
    k: LinearSegmentedColormap.from_list(k, ["white", v, np.array(to_rgb(v)) * 0.56], N=256)
    for k, v in {**COLORS, "Other plans": "#737373"}.items()
}


MAPS["Changed or Refined Plan"] = LinearSegmentedColormap.from_list(
    "altered", ["white", *PLAN_COLORS[2:]], N=256
)


def theme():
    plt.rcdefaults()
    plt.rcParams.update(
        {
            "font.family": "Arial",
            "font.size": 6,
            "axes.labelsize": 6.5,
            "axes.titlesize": 7,
            "xtick.labelsize": 6,
            "ytick.labelsize": 6,
            "legend.fontsize": 6,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "axes.spines.right": False,
            "axes.spines.top": False,
            "lines.linewidth": 0.65,
            "lines.markeredgewidth": 0.5,
            "patch.linewidth": 0.5,
            "axes.linewidth": 0.55,
            "axes.grid": False,
            "legend.frameon": False,
            "xtick.major.size": 2.2,
            "ytick.major.size": 2.2,
            "xtick.major.width": 0.5,
            "ytick.major.width": 0.5,
            "xtick.major.pad": 2,
            "ytick.major.pad": 2,
            "mathtext.fontset": "custom",
            "mathtext.rm": "Arial",
            "mathtext.it": "Arial:italic",
            "mathtext.bf": "Arial:bold",
            "mathtext.cal": "Arial",
            "mathtext.sf": "Arial",
            "mathtext.tt": "Arial",
        }
    )


def page(height, width=180):
    theme()
    return plt.figure(figsize=(width / MM, height / MM), dpi=120)


def axis(fig, x, y, w, h):
    width, height = fig.get_size_inches() * MM
    return fig.add_axes((x / width, 1 - (y + h) / height, w / width, h / height))


def text(fig, x, y, s, size=6, **kw):
    width, height = fig.get_size_inches() * MM
    return fig.text(x / width, 1 - y / height, s, fontsize=size, va="center", **kw)


def panel(fig, i, x, y, title):
    text(fig, x, y, ascii_lowercase[i], 8, weight="bold")
    text(fig, x + 5, y, title, 7)


def key(fig, x, y, labels, colors, markers=None, cols=None, size=6):
    w, h = fig.get_size_inches() * MM
    handles = [
        Patch(facecolor=c, label=label)
        if markers is None
        else Line2D([], [], marker=markers[i], ls="none", ms=4, color=c, label=label)
        for i, (label, c) in enumerate(zip(labels, colors, strict=True))
    ]
    fig.legend(
        handles=handles,
        loc="center",
        bbox_to_anchor=(x / w, 1 - y / h),
        ncol=cols or len(labels),
        fontsize=size,
        handlelength=1.35,
        handletextpad=0.4,
        columnspacing=1.3,
        borderpad=0,
    )


def point(ax, x, y, lo, hi, color, marker="o", vertical=False, ms=3.6):
    center = y if vertical else x
    delta = [[max(0, center - lo)], [max(0, hi - center)]]
    ax.errorbar(
        x,
        y,
        **{"yerr" if vertical else "xerr": delta},
        fmt=marker,
        ms=ms,
        color=color,
        ecolor="black",
        mew=0.55,
        capsize=1.8,
        elinewidth=0.6,
        zorder=3,
        clip_on=False,
    )


def contrast_text(c):
    rgb = np.array(c[:3])
    luminance = np.dot(
        np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4),
        [0.2126, 0.7152, 0.0722],
    )
    return "white" if luminance < 0.179 else "black"


def cell(ax, x, y, fraction, s, size=6, *, family, margin=False):
    if family in ("Changed Plan", "Refined Plan"):
        family = "Changed or Refined Plan"
    c = MAPS.get(family, MAPS["Other plans"])(0.0 if margin else float(np.clip(fraction, 0, 1)))
    ax.add_patch(plt.Rectangle((x - 0.5, y - 0.5), 1, 1, facecolor=c, edgecolor="white", lw=0.5))
    ax.text(
        x,
        y,
        s,
        ha="center",
        va="center",
        fontsize=size,
        color=contrast_text(c),
    )


def plain(v):
    return f"{v:.1f}".replace("-", "−")


LABELS = [["None", "Mild", "Moderate", "Severe", "Death"], ["None", "Management", "Case flow"]]


def butterfly(fig, x, y, index, data, colors, option, height=44):
    # One scale in both panels. A reserves a column for Near Miss counts.
    nested = option == "A"
    width = 55 if nested else 69
    a = axis(fig, x + 16, y, width, height)
    labels = [f"{s} ({j})" for j, s in enumerate(LABELS[index])]
    if nested:
        text(fig, x + 88, y - 2.5, "Near Miss, n (%)", 5.4, ha="right", weight="bold")
    # Pairs are centre offset and thickness as fractions of one grade row.
    geometry = {
        "A": [(0, 0.62), (0, 0.62), (0, 0.25)],
        "B": [(-0.145, 0.48), (-0.145, 0.48), (0.29, 0.21)],
        "C": [(0, 0.68), (-0.17, 0.34), (0.17, 0.34)],
        "D": [(0, 0.32), (-0.21, 0.32), (0.21, 0.32)],
    }[option]
    for j, group in enumerate(["Harmful", "Helpful", "Near Miss"]):
        for k, n in enumerate(data.loc[data.group == group, "count"]):
            sign = -1 if j == 0 else 1
            offset, size = geometry[j]
            center = k + offset
            a.barh(center, sign * n, height=size, color=colors[j], edgecolor="none")
            label = f"{n} ({100 * n / 229:.1f}%)" if n else "0"
            if nested and j == 2:
                a.text(
                    72 / width,
                    k,
                    label,
                    transform=a.get_yaxis_transform(),
                    ha="right",
                    va="center",
                    fontsize=5.3,
                )
            else:
                a.text(
                    sign * (n + 3),
                    center,
                    label,
                    ha="right" if j == 0 else "left",
                    va="center",
                    fontsize=5.3,
                )
    a.set_xlim(-90, 168)
    a.set_ylim(len(labels) - 0.5, -0.5)
    a.axvline(0, lw=0.5, c="k")
    a.set_yticks(range(len(labels)), labels, fontsize=5.3)
    ticks = [-50, 0, 50, 100, 150]
    a.set_xticks(ticks, [abs(t) for t in ticks], fontsize=5.4)
    a.set_xlabel("Cases (n)", fontsize=6)
