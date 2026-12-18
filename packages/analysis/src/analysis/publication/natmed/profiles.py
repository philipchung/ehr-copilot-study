"""Clinical profiles and grade distributions, including combined Extended Data panels."""

import numpy as np
import pandas as pd
from matplotlib.cm import ScalarMappable
from matplotlib.colors import Normalize

from .main import section_data
from .style import BLUE, MAPS, MISS, RED, axis, cell, key, page, panel, point, text


def profiles(inputs, mode):
    allrows = inputs.strata
    combined = mode == "combined"
    short = mode == "reduced"
    fig = page({"combined": 194, "specialty": 139, "asa": 104, "reduced": 80}[mode])
    sheets = {}
    metrics = [
        "helpful_section_count",
        "harmful_section_count",
        "any_helpful",
        "any_harmful",
        "near_miss_positive",
    ]
    titles = [
        "Mean Helpful sections per case",
        "Mean Harmful sections per case",
        "Cases with ≥1 Helpful section",
        "Cases with ≥1 Harmful section",
        "Cases with Near Miss",
    ]
    for by_asa in [False, True] if combined else [mode != "specialty"]:
        reduced = by_asa and (combined or short)
        source = allrows[
            allrows.stratification == ("clinician_asa_class" if by_asa else "surgical_specialty")
        ]
        for j, m in enumerate([2, 3, 4] if reduced else range(4)):
            k = len(sheets)
            d = source[source.metric == metrics[m]].copy()
            if not by_asa:
                d = d.sort_values("n_cases", ascending=False, kind="stable")
                d["stratum"] = (
                    d.stratum.str.replace(" & ", " and ")
                    .map(lambda v: v[:1] + v[1:].lower())
                    .str.replace("nora", "NORA")
                )
            ref = allrows[(allrows.stratification == "overall") & (allrows.metric == metrics[m])]
            assert (
                d.n_cases.sum() == 229
                and d.count_or_total_sections.sum() == ref.count_or_total_sections.iloc[0]
            )
            sheets[chr(97 + k)] = pd.concat([d, ref])
            c = [BLUE, RED, BLUE, RED, MISS][m]
            if reduced:
                top = 133 if combined else 4
                x = 3 + j * 59
                panel(fig, k, x, top, titles[m])
                a = axis(fig, x + 15, top + 7, 39, 41)
                a.set_xticks(
                    range(4),
                    [f"{r.stratum}\nn = {r.n_cases}" for r in d.itertuples()],
                    fontsize=5.6,
                )
                a.set(xlim=(-0.45, 3.45), ylim=(0, 104), ylabel="Cases (%)", xlabel="ASA class")
                a.axhline(ref.estimate.iloc[0], c="#555555", ls="--")
                for t, r in enumerate(d.itertuples()):
                    point(a, t, r.estimate, r.ci_low, r.ci_high, c, "osos^"[m], True)
                continue
            h = 32 if by_asa else 48
            top = 4 + (j // 2) * (h + 17)
            x = 2 if j % 2 == 0 else 113
            panel(fig, k, x, top, titles[m])
            a = axis(fig, 48 + (j % 2) * 66, top + 6, 59, h)
            a.set_yticks(range(len(d)))
            if j % 2 == 0:
                a.set_yticklabels(
                    [
                        f"{'ASA class ' if by_asa else ''}{r.stratum}\n"
                        f"n = {r.n_cases} cases; {r.n_clinicians} raters"
                        for r in d.itertuples()
                    ],
                    fontsize=5.6,
                )
            else:
                a.set_yticklabels([])
            end = 102 if m >= 2 else max(8 if m == 0 else 1.3, d.ci_high.max() * 1.05)
            a.set(
                xlim=(0, end),
                ylim=(len(d) - 0.5, -0.5),
                xlabel="Cases (%)" if m >= 2 else "Sections per case (n)",
            )
            for t, r in enumerate(d.itertuples()):
                point(a, r.estimate, t, r.ci_low, r.ci_high, c, "os"[m % 2])
            a.axvline(ref.estimate.iloc[0], c="#555555", ls="--")
            v = ref.estimate.iloc[0]
            text(
                fig,
                106 + 66 * (j % 2),
                top,
                f"All cases, {v:.{2 if v < 1 else 1}f}" + ("%" if m >= 2 else ""),
                5.6,
                ha="right",
            )
    return fig, sheets


def grade_map(inputs, *, roles):
    fig = page(205 if roles else 222)
    data = {}
    if roles:
        source = pd.concat(inputs.panel_set("ED_Fig_3_grades", "abc").values())
    fields = [f"severity_{i}" for i in range(5)] + [f"operational_{i}" for i in range(3)]
    for k in range(3 if roles else 2):
        top = 5 + k * 63
        if roles:
            d = source[source.role == "ABC"[k]].copy()
            panel(
                fig,
                k,
                3,
                top,
                [
                    "Case clinician, 58 subset cases",
                    "Reviewer 1, 229 cases",
                    "Reviewer 2, 58 subset cases",
                ][k],
            )
            names = d.group.replace(
                {"Any planning contribution": "Changed, Refined or Confirmed Plan"}
            ).tolist()
            names[:3] = ["Helpful (sections)", "Harmful (sections)", "Near Miss (cases)"]
            counts = d.label_responses.tolist()
        else:
            family = ["Helpful", "Harmful"][k]
            limit = [120, 10][k]
            if inputs.synthetic:
                limit = [120, 40][k]
            top = 4 + 107 * k
            panel(fig, k, 3, top, family + " sections")
            text(fig, 88, top, "Ratings (n)", 6, ha="right")
            bar = axis(fig, 93, top - 1.6, 82, 1.9)
            scale = fig.colorbar(
                ScalarMappable(norm=Normalize(0, limit), cmap=MAPS[family]),
                cax=bar,
                orientation="horizontal",
                ticks=range(0, limit + 1, limit // (6 if k == 0 else 5)),
            )
            scale.solids.set_rasterized(False)
            bar.tick_params(labelsize=5.5, length=1.4, pad=1)
            d = section_data(inputs, family)
            names = d.section.tolist() + ["All sections"]
            counts = d.label_count.tolist() + [d.label_count.sum()]
            d = pd.concat(
                [
                    d,
                    pd.DataFrame(
                        [
                            dict(
                                section="All sections",
                                label=family,
                                cohort_cases=229,
                                label_count=counts[-1],
                                **d[[*fields, "severity_ge_1", "severity_ge_2"]].sum().to_dict(),
                            )
                        ]
                    ),
                ]
            )
        data[chr(97 + k)] = d
        a = axis(fig, 62, top + (13 if roles else 17), 114, 44 if roles else 82)
        a.set(xlim=(-0.5, 7.5), ylim=(len(d) - 0.5, -0.5))
        a.axis("off")
        for x, h in [(1.95 if roles else 2, "Harm severity"), (6, "Operational consequence")]:
            a.text(
                x, -0.5 - 9 / 4.89 if roles else -2.32, h, ha="center", weight="bold", fontsize=6.5
            )
        for j, h in enumerate(
            [
                "None\n(0)",
                "Mild\n(1)",
                "Moderate\n(2)",
                "Severe\n(3)",
                "Death\n(4)",
                "None\n(0)",
                "Management\nchange (1)",
                "Case flow\n(2)",
            ]
        ):
            a.text(j, -0.68 if roles else -0.70, h, ha="center", va="bottom", fontsize=5.5)
        for x, h, align in [
            (-4.55, "Response (plans counted by case)" if roles else "Chart section", "left"),
            (-0.7, "n", "right"),
        ]:
            a.text(x, -0.75, h, ha=align, va="bottom", weight="bold")
        for y, (_, r) in enumerate(d.iterrows()):
            name = names[y]
            a.text(
                -4.55, y, name, va="center", weight="bold" if name == "All sections" else "normal"
            )
            a.text(-0.7, y, f"{counts[y]:,}", va="center", ha="right")
            den = counts[y] if name != "No Impact" else 0
            assert r[fields[:5]].sum() == r[fields[5:]].sum() == den
            for j, field in enumerate(fields):
                val = int(r[field])
                total = name == "All sections"
                if not roles and not total:
                    assert 0 <= val <= limit
                cell(
                    a,
                    j,
                    y,
                    val / (den if roles else limit) if den else 0,
                    f"{val:,}" if den else "–",
                    family=r.group if roles else family,
                    margin=total,
                )
            if (roles and y in [2, 3, 7]) or name == "All sections":
                a.plot([-4.55, 7.5], [y - 0.5, y - 0.5], c="#777777", clip_on=False, lw=0.4)
        a.axvline(4.5, lw=0.7, c="black")
    if roles:
        for j, label in enumerate(MAPS):
            x = 6 + j * 35
            text(fig, x + 14, 191, label, 5.6, ha="center")
            bar = axis(fig, x, 194, 28, 2)
            scale = fig.colorbar(
                ScalarMappable(norm=Normalize(0, 100), cmap=MAPS[label]),
                cax=bar,
                orientation="horizontal",
                ticks=[0, 50, 100],
            )
            scale.solids.set_rasterized(False)
        text(fig, 90, 202, "Row share within each scale (%)", 6, ha="center")
    return fig, data


def bubbles(inputs):
    fig = page(84)
    text(fig, 32, 79, "Bubble area and label: cases (n)", 6)
    key(
        fig,
        113,
        79,
        ["More Helpful", "Equal counts", "More Harmful"],
        [BLUE, "#666666", RED],
        ["o"] * 3,
    )
    d = pd.concat(inputs.panel_set("ED_Fig_5_bubbles", "ab").values())
    data = {}
    for j, (f, title) in enumerate(
        [("severity_ge_1", "Harm severity ≥1"), ("operational_ge_1", "Operational consequence ≥1")]
    ):
        panel(fig, j, 2 + 90 * j, 4, title)
        a = axis(fig, 13 + 90 * j, 11, 73, 53)
        r = d[d["filter"] == f]
        assert r.cases.sum() == 229
        data["ab"[j]] = r
        a.plot([0, 4.5], [0, 4.5], ls="--", c="#777777", zorder=0.5)
        a.scatter(
            r.helpful,
            r.harmful,
            s=r.cases * 1.6,
            c=np.where(
                r.helpful > r.harmful, BLUE, np.where(r.harmful > r.helpful, RED, "#666666")
            ),
        )
        for row in r.itertuples():
            a.annotate(
                str(row.cases),
                (row.helpful, row.harmful),
                xytext=(-4, 9)
                if row.cases > 50
                else (-2 if row.helpful == row.harmful else 0, 6.6),
                textcoords="offset points",
                ha="center",
                fontsize=5.5,
            )
        a.set(
            xlim=(-0.65, 12.65),
            ylim=(-0.5, 4.6),
            xlabel="Helpful sections (n)",
            ylabel="Harmful sections (n)",
        )
        a.set_yticks(range(5))
    return fig, data
