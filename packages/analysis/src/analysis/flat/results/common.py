"""Shared response definitions and v5 export conventions."""

from io import StringIO

import pandas as pd

from ..schema import COLUMNS

PLANS = COLUMNS["response"]["values"][5:]
ALTERED = "Changed or Refined Plan"
ANY_PLAN = "Any planning contribution"
UTILITY = ("Helpful", "Harmful", "Near Miss")


def group(row):
    if row["question_type"] == "near_miss":
        return "Near Miss" if row["response"] == "Yes" else None
    return row["response"]


def matches(row, label):
    if label == ALTERED:
        return row["response"] in PLANS[:2]
    if label == ANY_PLAN:
        return row["response"] in PLANS[:3]
    return group(row) == label


def maxima(items, label):
    """The two maxima may come from different sections of one review."""
    selected = [r for r in items if matches(r, label)]
    return tuple(
        max((r[k] for r in selected), default=-1)
        for k in ("harm_severity", "operational_consequence")
    )


def pct(n, d):
    return [n, round(100 * n / d, 1) if d else None]


def imported(rows):
    """Reproduce the single pandas CSV parse used before the v5 panel export."""
    return pd.read_csv(StringIO(pd.DataFrame(rows).to_csv(index=False)))


def grades(items):
    return {
        f"{label}_{i}": sum(r[field] == i for r in items)
        for field, label, n in [
            ("harm_severity", "severity", 5),
            ("operational_consequence", "operational", 3),
        ]
        for i in range(n)
    }
