"""Separate author categories from analyst-defined omission domains."""

import pandas as pd

from ..schema import COLUMNS
from .common import pct


def classify(study):
    rows = study.harmful_ratings()
    all_cases = len(study.cases(analyzed_only=True))

    def cases(items):
        return len({r["case_id"] for r in items})

    def serious(items):
        return cases([r for r in items if r["harm_severity"] >= 2])

    def values(items, denominator):
        numbers = [
            cases(items),
            serious(items),
            cases([r for r in items if r["operational_consequence"] >= 1]),
        ]
        return pct(len(items), denominator) + [x for n in numbers for x in pct(n, all_cases)]

    panel = []
    table = {}
    for i, category in enumerate(COLUMNS["error_type"]["values"], 3):
        selected = [r for r in rows if r["error_type"] == category]
        table[i] = values(selected, len(rows))
        panel.append(
            dict(
                category=category,
                cases=cases(selected),
                moderate_or_severe_cases=serious(selected),
                ratings=len(selected),
                **{
                    f"severity_{k}": sum(r["harm_severity"] == k for r in selected)
                    for k in range(4)
                },
                note=(
                    "Cases may occur in multiple categories. "
                    "Dark segments count cases with severity ≥2 within the category."
                ),
            )
        )
    table[8] = values(rows, len(rows))
    omissions = [r for r in rows if r["error_type"] == "Omission"]
    for i, domain in enumerate(COLUMNS["omission_domain"]["values"], 10):
        table[i] = values(
            [r for r in omissions if domain in (r["omission_domain"] or "").split("|")],
            len(omissions),
        )
    table[18] = values(omissions, len(omissions))
    return pd.DataFrame(panel), table


def narrative(study):
    """Separate rating counts from cases in the additional error examples."""
    rows = study.harmful_ratings()
    omissions = [r for r in rows if r["error_type"] == "Omission"]
    serious = [r for r in omissions if r["harm_severity"] >= 2]
    window = [r for r in omissions if r["lookback_attributed"]]
    fabricated = [r for r in rows if r["error_subtype"] == "Fabricated content"]
    return {
        "serious_omissions": len(serious),
        "serious_ratings": sum(r["harm_severity"] >= 2 for r in rows),
        "operational_omissions": sum(r["operational_consequence"] >= 1 for r in omissions),
        "operational_ratings": sum(r["operational_consequence"] >= 1 for r in rows),
        "lookback_ratings": len(window),
        "lookback_cases": len({r["case_id"] for r in window}),
        "serious_without_window_attribution": sum(not r["lookback_attributed"] for r in serious),
        "assessment_disagreement": sum(bool(r["assessment_disagreement"]) for r in rows),
        "fabricated_ratings": len(fabricated),
        "fabricated_cases": len({r["case_id"] for r in fabricated}),
        "whole_output_errors": sum(
            bool(r["ai_output_error"]) for r in study.cases(analyzed_only=True)
        ),
    }
