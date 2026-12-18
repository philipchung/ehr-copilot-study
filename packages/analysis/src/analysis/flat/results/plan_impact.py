"""Case-level plan outcomes, including the three Near Miss strata."""

from collections import Counter

import pandas as pd

from .common import PLANS, imported


def panels(study):
    cases = study.responses("reviewer_1")
    counts = Counter()
    strata = [Counter() for _ in range(3)]
    for items in cases.values():
        near, plan = items[-2:]
        i = 0 if near["response"] == "No" else 1 + int(near["harm_severity"] >= 2)
        counts[plan["response"]] += 1
        strata[i][plan["response"]] += 1
    names = ["No Near Miss", "Near Miss, severity 0 or 1", "Near Miss, severity ≥2"]
    return {
        "Figure_4_a": imported(
            [
                dict(
                    plan=p,
                    count=counts[p],
                    denominator=len(cases),
                    percent=counts[p] / len(cases) * 100,
                )
                for p in PLANS
            ]
        ),
        "Figure_4_b": pd.DataFrame(
            [
                {"Near Miss": name, **{p: r[p] for p in reversed(PLANS)}}
                for name, r in zip(names, strata, strict=True)
            ]
        ),
    }
