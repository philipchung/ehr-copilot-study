"""Plan alteration contrasts with joint clinician resampling."""

from collections import defaultdict

from ..stats import plan_association
from .common import PLANS, imported, maxima


def panels(study):
    rows = []
    cases = study.responses("reviewer_1")
    for label in ["Near Miss", "Helpful", "Harmful"]:
        slug = label.lower().replace(" ", "_")
        first = (
            ("Any Near Miss information", "near_miss_positive")
            if label == "Near Miss"
            else (f"Any {label} section", "any_" + slug)
        )
        thresholds = [
            (*first, 0, 0),
            ("Severity ≥1", slug + "_severity_ge_1", 0, 1),
            ("Severity ≥2", slug + "_severity_ge_2", 0, 2),
            ("Consequence ≥1", slug + "_operational_ge_1", 1, 1),
        ]
        for criterion, key, axis, cutoff in thresholds:
            totals = defaultdict(lambda: [0, 0, 0, 0])
            for items in cases.values():
                offset = 0 if maxima(items, label)[axis] >= cutoff else 2
                a = totals[items[0]["clinician_id"]]
                a[offset] += items[-1]["response"] in PLANS[:2]
                a[offset + 1] += 1
            present, absent, diff = plan_association(study.clinician_blocks(totals))
            row = dict(family=label, criterion=criterion, exposure=key, outcome="altered_plan")
            for prefix, i, e in [("present", 0, present), ("absent", 2, absent)]:
                row.update(
                    {
                        prefix + "_" + k: v
                        for k, v in dict(
                            events=sum(x[i] for x in totals.values()),
                            n=sum(x[i + 1] for x in totals.values()),
                            rate=e.value,
                            ci_low=e.low,
                            ci_high=e.high,
                            clinicians=sum(x[i + 1] > 0 for x in totals.values()),
                            event_clinicians=sum(x[i] > 0 for x in totals.values()),
                            valid_bootstraps=e.valid,
                        ).items()
                    }
                )
            row.update(
                difference=diff.value,
                ci_low=diff.low,
                ci_high=diff.high,
                zero_event_stratum=min(row["present_events"], row["absent_events"]) == 0,
            )
            rows.append(row)
    return {"Figure_4_c": imported(rows)}
