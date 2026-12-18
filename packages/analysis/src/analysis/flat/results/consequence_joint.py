"""Case maxima for severity and operational consequence."""

from collections import Counter

import pandas as pd

from .common import ALTERED, UTILITY, imported, maxima


def panels(study):
    cases = study.responses("reviewer_1")
    n = len(cases)
    frames = {}
    for letter, label in zip("cdef", (*UTILITY, ALTERED), strict=True):
        counts = Counter(maxima(rows, label) for rows in cases.values())
        frames["Figure_3_" + letter] = imported(
            [
                dict(
                    group=label,
                    severity=s,
                    operational=o,
                    count=counts[s, o],
                    denominator=n,
                    percent=counts[s, o] / n * 100,
                )
                for s in range(5)
                for o in range(3)
            ]
        )
    data = pd.concat(list(frames.values())[:3])
    for letter, field in [("a", "severity"), ("b", "operational")]:
        d = data.groupby(["group", field], as_index=False)["count"].sum()
        frames["Figure_3_" + letter] = d.assign(percentage=d["count"] / n * 100, denominator=n)
    return frames
