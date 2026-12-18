"""Four main figures. Panel data are exported directly from the plotting inputs."""

import numpy as np
import pandas as pd

from ...flat.seeds import JITTER
from .style import (
    BLUE,
    COLORS,
    MISS,
    PLAN_COLORS,
    PLANS,
    RED,
    axis,
    butterfly,
    cell,
    key,
    page,
    panel,
    plain,
    point,
    text,
)

N = 229
ERRORS = [
    "Omission",
    "Presentation or\ninterpretation concern",
    "Incorrect or\nunsupported content",
    "Other",
    "No AI defect identified",
]


def section_data(inputs, family):
    return inputs.panels[{"Helpful": "Figure_2_e", "Harmful": "Figure_2_f"}[family]]


def utility(inputs):
    fig = page(190)
    s = {}
    rows = inputs.strata
    overall = rows[rows.stratification == "overall"].set_index("metric")
    for i, (metrics, labs, lim, x, w, unit) in enumerate(
        [
            (
                ["any_helpful", "any_harmful", "near_miss_positive"],
                ["Any Helpful section", "Any Harmful section", "Near Miss"],
                100,
                27,
                42,
                "Cases (%)",
            ),
            (
                ["helpful_section_count", "harmful_section_count"],
                ["Helpful", "Harmful"],
                6,
                113,
                53,
                "Mean sections per case",
            ),
        ]
    ):
        panel(fig, i, 2 + 90 * i, 3.5, ["Cases with each response", "Mean sections per case"][i])
        a = axis(fig, x, 10, w, 26)
        d = overall.loc[metrics].reset_index()
        s["ab"[i]] = d
        for j, r in enumerate(d.itertuples()):
            a.barh(j, r.estimate, color=[BLUE, RED, MISS][j], height=0.48)
            a.errorbar(
                r.estimate,
                j,
                xerr=[[r.estimate - r.ci_low], [r.ci_high - r.estimate]],
                fmt="none",
                color="k",
                capsize=2,
            )
            lab = (
                f"{r.count_or_total_sections}/229\n({r.estimate:.1f}%)"
                if i == 0
                else f"{r.estimate:.{1 if r.estimate >= 1 else 2}f}"
            )
            a.text(r.ci_high + 1.7 * lim / w, j, lab, va="center")
        a.set(xlim=(0, lim), ylim=(len(d) - 0.5, -0.5), xlabel=unit)
        a.set_yticks(range(len(labs)), labs)
        a.set_xticks([0, 25, 50, 75, 100] if i == 0 else [0, 2, 4, 6])
    panel(fig, 2, 2, 51, "Mean sections by ASA physical status class")
    d = rows[
        (rows.stratification == "clinician_asa_class")
        & (rows.metric.isin(["helpful_section_count", "harmful_section_count"]))
    ]
    s["c"] = d
    for j, metric in enumerate(["helpful_section_count", "harmful_section_count"]):
        a = axis(fig, 16, 56 + 25 * j, 68, 20)
        q = d[d.metric == metric]
        for k, r in enumerate(q.itertuples()):
            point(a, k, r.estimate, r.ci_low, r.ci_high, [BLUE, RED][j], "os"[j], True, ms=2.7)
            a.text(k + 0.12, r.estimate, f"{r.estimate:.{1 + j}f}", va="center", fontsize=5.8)
        a.set(
            ylim=(0, max([8, 1][j], q.ci_high.max() * 1.1) if inputs.synthetic else [8, 1][j]),
            xlim=(-0.4, 3.6),
        )
        a.set_ylabel(f"Mean {['Helpful', 'Harmful'][j]}\nsections per case", fontsize=6)
        a.set_yticks([0, 4, 8] if j == 0 else [0, 0.5, 1])
        a.set_xticks(
            range(4), [f"{r.stratum}\n(n = {r.n_cases})" for r in q.itertuples()] if j else []
        )
    panel(fig, 3, 92, 51, "Error types among Harmful ratings")
    d = s["d"] = inputs.panels["Figure_2_d"]
    a = axis(fig, 123, 62, 47, 39)
    a.barh(range(5), d.cases, color="#f6c7a8", height=0.6)
    a.barh(range(5), d.moderate_or_severe_cases, color=RED, height=0.6)
    for j, r in enumerate(d.itertuples()):
        a.text(r.cases + 0.8, j, f"{r.cases} ({r.moderate_or_severe_cases})", va="center")
    key(fig, 140, 58, ["Severity ≥2", "Severity 0 or 1 only"], [RED, "#f6c7a8"])
    a.set_yticks(range(5), ERRORS, fontsize=5.6)
    a.set(
        xlim=(0, max(34, d.cases.max() + 10) if inputs.synthetic else 34),
        ylim=(4.55, -0.55),
        xlabel="Cases (n)",
    )
    for i, family in enumerate(["Helpful", "Harmful"]):
        x = i * 90
        panel(fig, 4 + i, x + 2, 117, f"{family} information by section")
        d = section_data(inputs, family)
        s["ef"[i]] = d
        a = axis(fig, x + 34, 130, 34, 49)
        c = COLORS[family]
        dark = ["#003C60", "#803800"][i]
        a.hlines(
            range(15),
            d.severity_ge_2 / N * 100,
            d.label_count / N * 100,
            colors="#999999",
            linewidth=0.5,
            zorder=1,
        )
        a.set_yticks(range(15), d.section, fontsize=5.7)
        a.set(
            xlim=(0, [30, 15][i] if inputs.synthetic else [70, 6][i]),
            ylim=(14.65, -0.65),
            xlabel="Cases (%)",
        )
        if not inputs.synthetic:
            a.set_xticks([[0, 20, 40, 60], [0, 2, 4, 6]][i])
        for j, col in enumerate(["label_count", "severity_ge_1", "severity_ge_2"]):
            a.scatter(
                d[col] / N * 100,
                range(15),
                s=[14, 8, 6][j],
                marker="oos"[j],
                edgecolor=c if j < 2 else dark,
                facecolor=["white", c, dark][j],
                linewidth=0.6,
                clip_on=False,
                zorder=3 + j,
            )
            pos = 1.1 + j * 0.21
            a.text(
                pos,
                -1.35,
                ["All", "≥1", "≥2"][j],
                transform=a.get_yaxis_transform(),
                ha="center",
                fontsize=5.7,
            )
            for k, num in enumerate(d[col]):
                a.text(
                    pos,
                    k,
                    str(num),
                    transform=a.get_yaxis_transform(),
                    ha="center",
                    va="center",
                    fontsize=5.5,
                )
        text(fig, x + 78.5, 122.5, "Cases (n)", 5.7, ha="center")
        key(
            fig,
            x + 33,
            123,
            ["All", "Severity ≥1", "Severity ≥2"],
            ["#444444"] * 3,
            ["o", "o", "s"],
            size=5.6,
        )
        fig.legends[-1].legend_handles[0].set_markerfacecolor("white")
    return fig, s


def consequences(inputs):
    fig = page(205)
    src = pd.concat(inputs.panel_set("Figure_3", "cdef").values())
    s = {}
    key(fig, 90, 11, ["Harmful", "Helpful", "Near Miss"], [RED, BLUE, MISS])
    for i, (field, title) in enumerate(
        [("severity", "Harm severity"), ("operational", "Operational consequence")]
    ):
        x = 90 * i
        panel(fig, i, 2 + x, 4, title)
        d = src[src.group.isin(COLORS)].groupby(["group", field], as_index=False)["count"].sum()
        s["ab"[i]] = d.assign(percentage=d["count"] / 229 * 100, denominator=N)
        butterfly(fig, x, 16, i, d, [RED, BLUE, MISS], "D", height=44)
    for i, (family, total) in enumerate(
        zip(
            ["Helpful", "Harmful", "Near Miss", "Changed or Refined Plan"],
            [208, 57, 74, 74],
            strict=True,
        )
    ):
        x = 90 * (i % 2)
        y = 71 + 67 * (i // 2)
        panel(fig, 2 + i, x + 2, y, family)
        a = axis(fig, x + 24, y + 9, 61, 44)
        data = src[src.group == family]
        s["cdef"[i]] = data
        m = data.pivot(index="severity", columns="operational", values="count").to_numpy()
        assert m.shape == (5, 3)
        if not inputs.synthetic:
            assert m.sum() == total
        m = np.vstack([m, m.sum(0)])
        m = np.column_stack([m, m.sum(1)])
        for r, c in np.ndindex(m.shape):
            n = m[r, c]
            cell(
                a,
                c,
                r,
                n / (N * 0.25) if r < 5 and c < 3 else 0,
                f"{n}\n({100 * n / N:.1f}%)",
                family=family,
                margin=r == 5 or c == 3,
            )
        a.set(
            xlim=(-0.5, 3.5),
            ylim=(5.5, -0.5),
            ylabel="Harm severity",
            xlabel="Operational consequence",
        )
        a.set_yticks(
            range(6), ["None (0)", "Mild (1)", "Moderate (2)", "Severe (3)", "Death (4)", "Total"]
        )
        a.set_xticks(range(4), ["None\n(0)", "Management\n(1)", "Case flow\n(2)", "Total"])
        a.axhline(4.5, lw=0.4, c="k")
        a.axvline(2.5, lw=0.4, c="k")
        text(
            fig, x + 24, y + 5, "Potential consequences " + ("caused" if i == 1 else "averted"), 5.8
        )
    return fig, s


def plan(inputs):
    fig = page(152)
    impact = inputs.panels["Figure_4_a"]
    panel(fig, 0, 2, 4, "Reported Plan Impact")
    a = axis(fig, 24, 17, 43, 34)
    for j, r in enumerate(impact.itertuples()):
        a.barh(j, r.percent, height=0.57, color=PLAN_COLORS[PLANS.index(r.plan)])
        a.text(r.percent + 1, j, f"{r.count} ({r.percent:.1f}%)", va="center")
    a.set_yticks(range(4), impact.plan)
    a.set(xlim=(0, 42), ylim=(3.5, -0.5), xlabel="Cases (%)")
    panel(fig, 1, 89, 4, "Plan Impact by Near Miss severity")
    key(fig, 133, 11, PLANS, PLAN_COLORS, cols=4, size=5.3)
    table = inputs.panels["Figure_4_b"].set_index("Near Miss")[PLANS]
    assert table.sum().tolist() == impact.set_index("plan").loc[PLANS, "count"].tolist()
    if not inputs.synthetic:
        assert table.values.tolist() == [[74, 55, 26, 0], [7, 12, 14, 4], [3, 4, 23, 7]]
    b = axis(fig, 117, 18, 60, 33)
    for j, row in enumerate(table.to_numpy()):
        left = 0
        for n, col in zip(row, PLAN_COLORS, strict=True):
            pct = 100 * n / row.sum()
            b.barh(j, pct, left=left, color=col, height=0.62)
            if n:
                b.text(
                    left + pct / 2,
                    j,
                    str(n),
                    ha="center",
                    va="center",
                    color="white" if col == PLAN_COLORS[-1] else "black",
                )
            left += pct
    labels = ["No Near Miss", "Near Miss, severity 0 or 1", "Near Miss, severity ≥2"]
    b.set_yticks(
        range(3),
        [f"{label}\n(n = {n})" for label, n in zip(labels, table.sum(axis=1), strict=True)],
        fontsize=5.7,
    )
    b.set(xlim=(0, 100), ylim=(2.5, -0.5), xlabel="Cases (%)")
    table.index = labels
    panel(fig, 2, 2, 66, "Changed or Refined Plan by utility criterion")
    forest = inputs.panels["Figure_4_c"]
    ax = axis(fig, 99, 77, 44, 64)
    ax.axvline(0, ls=":", c="k")
    shift = -30 if inputs.synthetic else 0
    ax.set(
        xlim=(-20 + shift, 80 + shift), ylim=(14.6, -0.55), xlabel="Difference (percentage points)"
    )
    ax.set_yticks([])
    ax.spines.left.set_visible(False)
    for x, h in [
        (3, "Criterion"),
        (58, "Criterion met\nn/N (%)"),
        (84, "Other cases\nn/N (%)"),
        (161, "Difference (95% CI)"),
    ]:
        text(fig, x, 73, h, 6, ha="left" if x == 3 else "center", weight="bold")
    groups = []
    for i, fam in enumerate(["Near Miss", "Helpful", "Harmful"]):
        d = forest[forest.family == fam].copy()
        d["criterion"] = [
            "Any Near Miss information" if i == 0 else f"Any {fam} section",
            "Severity ≥1",
            "Severity ≥2",
            "Consequence ≥1",
        ]
        groups.append(d)
        ax.text(-238 + shift, 5 * i, fam, weight="bold", va="center")
        for j, r in enumerate(d.itertuples()):
            y = i * 5 + j + 1
            assert (
                r.present_n + r.absent_n == 229
                and r.present_events + r.absent_events == impact.iloc[:2]["count"].sum()
            )
            ax.text(-232 + shift, y, r.criterion, va="center")
            for x, p in [(58, "present"), (84, "absent")]:
                ax.text(
                    -20 + shift + (x - 99) * 100 / 44,
                    y,
                    f"{getattr(r, p + '_events')}/{getattr(r, p + '_n')} "
                    f"({100 * getattr(r, p + '_rate'):.1f})",
                    va="center",
                    ha="center",
                )
            point(ax, 100 * r.difference, y, 100 * r.ci_low, 100 * r.ci_high, COLORS[fam], "^os"[i])
            ax.text(
                121 + shift,
                y,
                f"{plain(r.difference * 100)} ({plain(100 * r.ci_low)} to "
                f"{plain(100 * r.ci_high)})",
                ha="center",
                va="center",
            )
    return fig, {
        "a": impact,
        "b": table.rename_axis("Near Miss").reset_index(),
        "c": pd.concat(groups),
    }


def p_label(ax, x, y, value, right=False):
    if value >= 0.001:
        ax.text(x, y, r"$P$ = " + f"{value:.2f}", ha="center")
        return
    mantissa, exp = f"{value:.1e}".split("e")
    label = ax.text(
        x,
        y,
        r"$P$ = " + mantissa + " × 10",
        ha="right" if right else "center",
        transform=ax.transAxes if right else ax.transData,
    )
    ax.annotate(
        str(int(exp)).replace("-", "−"), (1, 0.54), xycoords=label, fontsize=5, va="baseline"
    )


def time_plot(inputs):
    fig = page(147)
    d = inputs.timing_pairs
    q = inputs.panels["Figure_5_a"]
    if not inputs.synthetic:
        assert len(d) == 50 and d.additional_review.sum() == 9
    panel(fig, 0, 2, 4, "Time to a clinical plan by review method")
    key(
        fig,
        93,
        11,
        ["Manual review (case clinician)", "AI chart review (AI-review clinician)"],
        ["#62676b", BLUE],
        ["o", "s"],
    )
    a = axis(fig, 15, 16, 161, 46)
    rng = JITTER.rng()
    for i, g in enumerate([d, d[~d.additional_review], d[d.additional_review]]):
        p = q.iloc[i].paired_wilcoxon_p
        top = 0
        for j, (field, color) in enumerate(
            zip(["manual_minutes", "ai_minutes"], ["#62676b", BLUE], strict=True)
        ):
            x = i * 3 + j
            vals = g[field]
            top = max(top, max(vals))
            a.boxplot(
                vals,
                positions=[x],
                widths=0.55,
                showfliers=False,
                medianprops={"color": "black"},
                boxprops={"color": color},
            )
            a.scatter(
                x + rng.uniform(-0.16, 0.16, len(vals)),
                vals,
                c=color,
                marker="os"[j],
                s=5,
                alpha=0.65,
            )
        x = i * 3
        a.plot([x, x, x + 1, x + 1], [top + 1, top + 2, top + 2, top + 1], c="k")
        p_label(a, x + 0.5, top + 2.7, p)
    a.set_xticks(
        [0.5, 3.5, 6.5],
        [
            f"All cases\n(n = {len(d)})",
            f"AI chart review sufficient\n(n = {(~d.additional_review).sum()})",
            f"Additional review needed\n(n = {d.additional_review.sum()})",
        ],
    )
    a.set(xlim=(-0.7, 7.7), ylim=(0, 47), ylabel="Time (min)")
    additional = "#4D4D4D"
    panel(fig, 1, 2, 78, "Paired differences in planning time")
    key(
        fig,
        93,
        85,
        ["AI chart review sufficient", "Additional review needed"],
        [BLUE, additional],
    )
    b = axis(fig, 15, 91, 161, 44)
    ordered = d.sort_values("difference_minutes", ascending=False)
    b.bar(
        range(1, len(d) + 1),
        ordered.difference_minutes,
        color=np.where(ordered.additional_review, additional, BLUE),
        width=0.85,
    )
    r = q.iloc[0]
    b.axhline(0, c="black")
    b.axhline(r.hl_saved_minutes, c="black", ls="--")
    b.text(
        0.99,
        0.95,
        f"Estimated reduction {r.hl_saved_minutes:.1f} min "
        f"(95% CI, {r.ci_low_minutes:.1f} to {r.ci_high_minutes:.1f})",
        ha="right",
        va="top",
        transform=b.transAxes,
    )
    p_label(b, 0.97, 0.78, r.paired_wilcoxon_p, right=True)
    b.set(
        xlim=(0, len(d) + 1),
        xlabel="Paired cases ordered by time difference",
        ylabel="Manual − AI time (min)",
    )
    b.set_xticks([1, *range(10, len(d) + 1, 10)])
    return fig, inputs.panel_set("Figure_5", "ab")
