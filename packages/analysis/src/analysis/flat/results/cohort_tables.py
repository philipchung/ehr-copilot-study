"""Table 1 estimates in the four display populations."""

from collections import Counter

import numpy as np

from ..schema import COLUMNS
from .common import pct


def cohort(study):
    rows = study.cases()
    groups = [
        study.cases(analyzed_only=True),
        [r for r in rows if not r["analyzed"]],
        [r for r in rows if r["in_subset"] and r["analyzed"]],
        [r for r in rows if r["timing_pair_retained"]],
    ]
    table = {
        3: [
            round(float(q))
            for g in groups
            for q in np.percentile([r["age_years"] for r in g], [50, 25, 75])
        ]
    }
    for start, field in [
        (5, "sex"),
        (8, "race"),
        (16, "ethnicity"),
        (20, "case_classification"),
        (23, "rater_service"),
        (26, "asa_class_clinician"),
        (33, "specialty_category"),
    ]:
        counters = [Counter(r[field] for r in g) for g in groups]
        for i, label in enumerate(COLUMNS[field]["values"], start):
            table[i] = [v for c in counters for v in pct(c[label], c.total())]
    return table
