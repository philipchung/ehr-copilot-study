"""ASA results with an explicit distinction between missing and scored responses."""

import pandas as pd

from .. import stats
from ..schema import require
from .claims import rnd
from .common import imported, pct

CLASSES = ("I", "II", "III", "IV", "V", "VI", None)
WEIGHTS = ("Linear", "Quadratic", "Unweighted")


def estimates(cases, order, *, complete_case=False):
    blocks = {
        r["case_id"]: [(CLASSES.index(r["asa_class_clinician"]), CLASSES.index(r["asa_class_ai"]))]
        for r in cases
    }
    if complete_case:
        # Keep the original ordering among scored cases. The seventh column
        # is then empty and contributes no marginal mass or disagreement.
        blocks = {c: b for c, b in blocks.items() if b[0][1] != 6}
        order = [c for c in order if c in blocks]
    return {w: stats.agreement(blocks, 7, weighting=w.lower(), asa_order=order) for w in WEIGHTS}


def analyze(cases, order, literature):
    require(
        all(r["reference_id"] != "current" for r in literature), "Expected external studies only"
    )
    require(
        all(r["weighting"] in (*WEIGHTS, "Not specified") for r in literature),
        "Unknown literature weighting",
    )
    values = estimates(cases, order)
    counts = pd.crosstab(
        pd.Series([r["asa_class_clinician"] for r in cases]),
        pd.Series([r["asa_class_ai"] or "No ASA" for r in cases]),
    )
    counts = (
        counts.reindex(columns=[*CLASSES[:-1], "No ASA"], fill_value=0)
        .rename_axis("Reference ASA class")
        .reset_index()
    )
    rows = []
    for w in (*WEIGHTS, "Not specified"):
        if w in values:
            k = values[w]["kappa"]
            rows.append(
                dict(
                    label="This study",
                    n=len(cases),
                    weighting=w,
                    kappa=k.value,
                    lower=k.low,
                    upper=k.high,
                    interval_kind="95% CI",
                    reference_id="current",
                    comparator="current",
                    plotted=True,
                )
            )
        rows.extend(r for r in literature if r["weighting"] == w)
    studies = imported(rows)
    for col in ("label", "comparator"):
        studies[col] = studies[col].str.replace(" vs ", " versus ")
    return {"Supp_asa_agreement_a": counts, "Supp_asa_agreement_b": studies}, values


def claims(counts, values):
    n = exact = close = higher = lower = 0
    for row in counts.to_dict("records"):
        i = CLASSES.index(row["Reference ASA class"])
        n += row["No ASA"]
        for j, label in enumerate(CLASSES[:-1]):
            count = row[label]
            n += count
            exact += count * (j == i)
            close += count * (abs(i - j) <= 1)
            higher += count * (j > i)
            lower += count * (j < i)
    summary = [n]
    for hits, metric in [(exact, "exact"), (close, "within_one")]:
        interval = values["Linear"][metric]
        summary.extend([*pct(hits, n), 95, rnd(interval.low), rnd(interval.high)])
    k = values["Linear"]["kappa"]
    return {
        "M paragraph 43 number 8": [exact, n, pct(exact, n)[1], *pct(close, n)],
        "S paragraph 160 number 4": [*summary, *pct(higher, n), *pct(lower, n)],
        "S paragraph 160 number 23": [rnd(k.value, 2), 95, rnd(k.low, 2), rnd(k.high, 2)],
    }
