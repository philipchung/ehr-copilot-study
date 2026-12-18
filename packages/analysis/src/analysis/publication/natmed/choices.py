"""Archived comparison sheets use the original reference colours."""

from math import atan2, cos, degrees, exp, hypot, radians, sin, sqrt

import numpy as np
from matplotlib.colors import to_rgb

from .style import BLUE, PLAN_COLORS, RED, axis, butterfly, key, page, panel, text
from .vision import MATRICES, simulate

PINK = "#CC79A7"
OPTIONS = [PINK, "#44AA99", "#882255", "#AA3377"]


def lab(rgb):
    """Convert sRGB to CIELAB with a D65 white point."""
    v = np.array(rgb, dtype=float)
    linear = np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    xyz = (
        np.array(
            [
                [0.4124564, 0.3575761, 0.1804375],
                [0.2126729, 0.7151522, 0.072175],
                [0.0193339, 0.119192, 0.9503041],
            ]
        )
        @ linear
    )
    t = xyz / [0.95047, 1, 1.08883]
    x, y, z = np.where(t > (6 / 29) ** 3, np.cbrt(t), t * (29 / 6) ** 2 / 3 + 4 / 29)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def delta_e(first, second):
    """CIEDE2000 with unit parametric factors (Sharma, Wu and Dalal, 2005)."""
    l1, a1, b1 = first
    l2, a2, b2 = second

    def factor(c):
        return sqrt(c**7 / (c**7 + 25**7))

    g = 0.5 * (1 - factor((hypot(a1, b1) + hypot(a2, b2)) / 2))
    a1 *= 1 + g
    a2 *= 1 + g
    c1, c2 = hypot(a1, b1), hypot(a2, b2)
    h1, h2 = degrees(atan2(b1, a1)) % 360, degrees(atan2(b2, a2)) % 360
    dh = h2 - h1
    h = (h1 + h2) / 2
    if c1 * c2 == 0:
        dh = 0
        h = h1 + h2
    elif abs(dh) > 180:
        dh += -360 if dh > 0 else 360
        h += 180 if h < 180 else -180
    c = (c1 + c2) / 2
    t = (
        1
        - 0.17 * cos(radians(h - 30))
        + 0.24 * cos(radians(2 * h))
        + 0.32 * cos(radians(3 * h + 6))
        - 0.20 * cos(radians(4 * h - 63))
    )
    u = ((l1 + l2) / 2 - 50) ** 2
    dl = (l2 - l1) / (1 + 0.015 * u / sqrt(20 + u))
    dc = (c2 - c1) / (1 + 0.045 * c)
    hue = 2 * sqrt(c1 * c2) * sin(radians(dh / 2)) / (1 + 0.015 * c * t)
    rotation = -2 * factor(c) * sin(radians(60 * exp(-(((h - 275) / 25) ** 2))))
    return sqrt(dl**2 + dc**2 + hue**2 + rotation * dc * hue)


def palette(colour, matrix=None):
    rgb = np.array([to_rgb(c) for c in [RED, BLUE, colour, "#77BFDC", "#005682"]])
    return rgb if matrix is None else simulate(rgb * 255, matrix) / 255


def distances(colour):
    rows = []
    for matrix in MATRICES.values():
        colors = list(map(lab, palette(colour, matrix)))
        rows.append([delta_e(colors[2], colors[j]) for j in [1, 0, 3, 4]])
    return np.min(rows, axis=0)


def layouts(grade):
    fig = page(158)
    for i, option in enumerate(["A", "B"]):
        y = 4 + 78 * i
        text(
            fig,
            2,
            y,
            ["Option A   Centred bar with separate counts", "Option B   Separate bars"][i],
            7,
            weight="bold",
        )
        key(fig, 90, y + 6, ["Harmful", "Helpful", "Near Miss"], [RED, BLUE, PINK])
        for j, title in enumerate(["Harm severity", "Operational consequence"]):
            panel(fig, j, 2 + 90 * j, y + 12, title)
            butterfly(fig, 90 * j, y + 18, j, grade["ab"[j]], [RED, BLUE, PINK], option)
    return fig


def colours(overall, grade):
    fig = page(337, 279)
    for j, title in enumerate(["Normal vision", "Deuteranopia", "Protanopia"]):
        text(fig, 46.5 + 93 * j, 4, title, 7, weight="bold", ha="center")
    for i, colour in enumerate(OPTIONS):
        y = 10 + i * 81
        text(fig, 2, y, colour + ("  (current)" if not i else ""), 7, weight="bold")
        for j, matrix in enumerate([None, *MATRICES.values()]):
            x = 1 + 93 * j
            colors = palette(colour, matrix)
            a = axis(fig, x + 25, y + 4, 47, 15)
            for k, r in enumerate(overall.itertuples()):
                a.barh(k, r.estimate, height=0.48, color=colors[[1, 0, 2][k]])
                a.errorbar(
                    r.estimate,
                    k,
                    xerr=[[r.estimate - r.ci_low], [r.ci_high - r.estimate]],
                    color="k",
                    fmt="none",
                    capsize=1.5,
                )
                a.text(
                    r.ci_high + 3,
                    k,
                    f"{r.count_or_total_sections}/229 ({r.estimate:.1f}%)",
                    va="center",
                    fontsize=5.2,
                )
            a.set(ylim=(2.5, -0.5), xlim=(0, 100))
            a.set_yticks(
                range(3), ["Any Helpful section", "Any Harmful section", "Near Miss"], fontsize=5.4
            )
            a.set_xticks([0, 25, 50, 75, 100], [0, 25, 50, 75, 100], fontsize=5.3)
            a.set_xlabel("Cases (%)", fontsize=5.5)
            key(fig, x + 44, y + 30, ["Harmful", "Helpful", "Near Miss"], colors[:3], size=5.5)
            butterfly(fig, x, y + 36, 0, grade["a"], colors, "A", height=29)
        values = distances(colour)
        text(
            fig,
            139.5,
            y + 77,
            "Minimum CIEDE2000 across both simulations     "
            + "      ".join(
                f"{name}  {v:.1f}"
                for name, v in zip(
                    ["Helpful", "Harmful", "Refined Plan", "Changed Plan"], values, strict=True
                )
            ),
            6.5,
            ha="center",
        )
    return fig


def paired_layouts(grade, miss=PINK):
    fig = page(158)
    colors = [RED, BLUE, miss]
    for i, option in enumerate("CD"):
        y = 4 + 78 * i
        title = [
            "Option C   Two half-height bars share the full row",
            "Option D   Equal-height bars with a gap",
        ][i]
        text(fig, 2, y, title, 7, weight="bold")
        key(fig, 90, y + 6, ["Harmful", "Helpful", "Near Miss"], colors)
        for j, label in enumerate(["Harm severity", "Operational consequence"]):
            panel(fig, j, 2 + 90 * j, y + 12, label)
            butterfly(fig, 90 * j, y + 18, j, grade["ab"[j]], colors, option)
    return fig


COMBINATIONS = [
    ("Pink Near Miss with teal plans", PINK, "#87D4C5", "#006B62"),
    ("Teal Near Miss with pink and wine plans", "#44AA99", "#EBA6C9", "#882255"),
    ("Teal Near Miss with current blue plans", "#44AA99", "#77BFDC", "#005682"),
    ("Teal Near Miss with lavender and purple plans", "#44AA99", "#C9ACEE", "#542788"),
]


def compare_plans(grade, plan, matrix=None):
    from .style import PLANS

    fig = page(247, 201)
    for i, (name, miss, refined, changed) in enumerate(COMBINATIONS):
        rgb = np.array([to_rgb(c) for c in [RED, BLUE, miss, *PLAN_COLORS[:2], refined, changed]])
        if matrix is not None:
            rgb = simulate(rgb * 255, matrix) / 255
        y = 4 + 61 * i
        text(fig, 2, y, f"{i + 1}    {name}", 7, weight="bold")
        text(
            fig,
            198,
            y,
            f"Near Miss  {miss}      Refined Plan  {refined}      Changed Plan  {changed}",
            6,
            ha="right",
        )
        key(fig, 46, y + 7, ["Harmful", "Helpful", "Near Miss"], rgb[:3], size=5.8)
        key(fig, 147, y + 7, PLANS, rgb[3:], size=5.8)
        butterfly(fig, 1, y + 12, 0, grade, rgb[:3], "D", height=36)
        a = axis(fig, 126, y + 12, 71, 36)
        for k, row in enumerate(plan[PLANS].to_numpy()):
            left = 0
            for j, n in enumerate(row):
                w = n * 100 / row.sum()
                if n:
                    a.barh(k, w, left=left, height=0.6, color=rgb[3 + j], edgecolor="white", lw=0.4)
                    a.text(
                        left + w / 2,
                        k,
                        str(n),
                        ha="center",
                        va="center",
                        fontsize=6,
                        color="white" if j == 3 else "black",
                    )
                left += w
        a.set_yticks(range(3), plan["Near Miss"], fontsize=5.6)
        a.set(xlim=(0, 100), ylim=(2.5, -0.5), xlabel="Cases (%)")
    return fig
