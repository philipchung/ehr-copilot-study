"""Paired planning times. Recalculate membership before using the stored flags."""

from collections import Counter

import numpy as np
import pandas as pd

from .. import stats
from ..schema import require
from .claims import rnd
from .common import imported, pct

GROUPS = [
    ("overall", "All retained cases", "all", None),
    ("sufficiency", "AI summary sufficient", "sufficient", False),
    ("sufficiency", "Additional manual review needed", "additional_review", True),
]


def analyze(pairs):
    seconds = {
        r["case_id"]: round(60 * r["manual_minutes"]) - round(60 * r["ai_minutes"]) for r in pairs
    }
    retained = stats.retained_cases(seconds)
    require(
        len(seconds) == len(pairs)
        and retained == {r["case_id"] for r in pairs if r["timing_pair_retained"]},
        "Timing selection changed",
    )
    # Subtract at full precision. Only the exported summary and ranked pairs
    # passed through the legacy pandas parser.
    data = pd.DataFrame(
        [{k: r[k] for k in ("manual_minutes", "ai_minutes", "additional_review")} for r in pairs]
    )
    data["difference_minutes"] = data.manual_minutes - data.ai_minutes
    kept = data[[r["case_id"] in retained for r in pairs]]
    require(0 < kept.additional_review.sum() < len(kept), "Need both timing subgroups")
    summary = []
    for contrast, group, level, extra in GROUPS:
        d = kept if extra is None else kept[kept.additional_review == extra]
        summary.append(
            dict(
                contrast=contrast,
                group=group,
                level=level,
                n=len(d),
                manual_median_minutes=d.manual_minutes.median(),
                ai_median_minutes=d.ai_minutes.median(),
                **stats.signed_rank(d.difference_minutes),
            )
        )
    plot_pairs = imported(kept)
    ranked = plot_pairs.sort_values("difference_minutes", ascending=False).reset_index(drop=True)
    ranked.insert(0, "rank", range(1, len(ranked) + 1))
    reasons = Counter(
        code
        for r in pairs
        if r["case_id"] in retained and r["reasons"]
        for code in r["reasons"].split("|")
    )
    frames = {
        "Figure_5_a": imported(summary),
        "Figure_5_b": ranked[
            ["rank", "manual_minutes", "ai_minutes", "difference_minutes", "additional_review"]
        ],
    }
    return frames, dict(
        plot_pairs=plot_pairs,
        fences=np.array(stats.tukey_fences(seconds.values())) / 60,
        all_pairs=stats.signed_rank(s / 60 for s in seconds.values()),
        reasons=reasons,
    )


def claims(frames, details):
    def estimate(row):
        return [
            rnd(row["hl_saved_minutes"]),
            95,
            rnd(row["ci_low_minutes"]),
            rnd(row["ci_high_minutes"]),
        ]

    def typical(col):
        return [rnd(x) for x in np.percentile(col, [50, 25, 75])]

    paired = frames["Figure_5_b"]
    overall, sufficient, extra = frames["Figure_5_a"].to_dict("records")
    n = len(paired)
    eligible = frames["ED_Fig_1_case_flow_b"].iloc[0].selected_retained
    reduction = round(100 * overall["hl_saved_minutes"] / paired.manual_minutes.median())
    shift = estimate(overall)
    results = {
        "M paragraph 45 number 1": [
            reduction,
            n,
            *typical(paired.manual_minutes),
            *typical(paired.ai_minutes),
            shift[0],
            reduction,
            *shift[1:],
            *pct(int((paired.difference_minutes > 0).sum()), n),
        ],
        "M paragraph 45 number 17": [
            sufficient["n"],
            *estimate(sufficient),
            *pct(extra["n"], n),
            *estimate(extra),
        ],
        "M paragraph 45 number 30": [eligible, *estimate(details["all_pairs"])],
        "M paragraph 54 number 1": [reduction],
        "M paragraph 189 number 5": [
            *shift,
            95,
            n,
            *estimate(sufficient),
            sufficient["n"],
            *estimate(extra),
            extra["n"],
        ],
        "M paragraph 193 number 20": [*map(rnd, details["fences"]), eligible, n],
        "S paragraph 183 number 1": [extra["n"], n],
    }
    codes = (
        "clinical_data_detail",
        "prior_anesthetic_airway",
        "content_clarification",
        "procedure_indication",
        "case_logistics",
        "risk_classification",
        "temporal_currency",
    )
    for i, code in enumerate(codes, 2):
        hits = details["reasons"][code]
        results[f"Supplementary Table 5 block 8 row {i}"] = [hits, n, pct(hits, n)[1]]
    return results
