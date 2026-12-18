"""One pair of section counts per case, including zero on either axis."""

from collections import Counter

import pandas as pd


def panels(study):
    frames = {}
    for letter, field, label in [
        ("a", "harm_severity", "severity"),
        ("b", "operational_consequence", "operational"),
    ]:
        pairs = Counter()
        for items in study.responses("reviewer_1").values():
            n = Counter(r["response"] for r in items if (r[field] or 0) >= 1)
            pairs[n["Helpful"], n["Harmful"]] += 1
        frames["ED_Fig_5_bubbles_" + letter] = pd.DataFrame(
            [
                dict(filter=label + "_ge_1", helpful=a, harmful=b, cases=n)
                for (a, b), n in pairs.most_common()
            ]
        )
    return frames
