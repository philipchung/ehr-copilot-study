"""Case-weighted estimates with clinical reviewer resampling within each stratum."""

from collections import Counter, defaultdict

from .. import seeds, stats
from .common import imported

METRICS = {
    "helpful_section_count": "Mean Helpful sections per case",
    "harmful_section_count": "Mean Harmful sections per case",
    "any_helpful": "Cases with a Helpful section",
    "any_harmful": "Cases with a Harmful section",
    "near_miss_positive": "Near Miss",
}


def estimates(study):
    groups = defaultdict(list)
    for items in study.responses("reviewer_1").values():
        case = items[0]
        n = Counter(r["response"] for r in items)
        values = dict(
            zip(
                METRICS,
                [
                    n["Helpful"],
                    n["Harmful"],
                    int(n["Helpful"] > 0),
                    int(n["Harmful"] > 0),
                    n["Yes"],
                ],
                strict=True,
            )
        )
        for key in [
            ("overall", "All cases"),
            ("surgical_specialty", case["specialty_category"]),
            ("clinician_asa_class", case["asa_class_clinician"]),
        ]:
            groups[key].append((case["clinician_id"], values))
    rows = []
    for (by, name), cases in sorted(groups.items()):
        for metric, label in METRICS.items():
            totals = defaultdict(lambda: [0, 0])
            for clinician, values in cases:
                totals[clinician][0] += values[metric]
                totals[clinician][1] += 1
            e = stats.utility(study.clinician_blocks(totals))
            count = metric.endswith("_count")
            scale = 1 if count else 100
            rows.append(
                dict(
                    stratification=by,
                    stratum=name,
                    metric=metric,
                    metric_label=label,
                    unit="sections_per_case" if count else "percent_cases",
                    n_cases=len(cases),
                    n_clinicians=len(totals),
                    count_or_total_sections=sum(x[0] for x in totals.values()),
                    estimate=e.value * scale,
                    ci_low=e.low * scale,
                    ci_high=e.high * scale,
                    bootstrap_replicates=seeds.UTILITY.draws,
                    bootstrap_seed=seeds.UTILITY.seed,
                    constant_outcome_in_stratum=len({v[metric] for _, v in cases}) == 1,
                )
            )
    return imported(rows)


def panels(study, *, strata=None):
    import pandas as pd

    rows = estimates(study) if strata is None else strata
    overall = rows[rows.stratification == "overall"].set_index("metric")
    asa = rows[rows.stratification == "clinician_asa_class"]
    specialty = (
        rows[rows.stratification == "surgical_specialty"]
        .sort_values("n_cases", ascending=False, kind="stable")
        .copy()
    )
    specialty["stratum"] = specialty.stratum.map(
        lambda s: s.replace(" & ", " and ").capitalize().replace("nora", "NORA")
    )
    metrics = list(METRICS)
    frames = {
        "Figure_2_a": overall.loc[metrics[2:]].reset_index(),
        "Figure_2_b": overall.loc[metrics[:2]].reset_index(),
        "Figure_2_c": asa[asa.metric.isin(metrics[:2])],
    }
    for letter, m in zip("abcdefg", metrics[:4] + metrics[2:], strict=True):
        data = specialty if letter in "abcd" else asa
        frames["ED_Fig_2_specialty_asa_" + letter] = pd.concat(
            [data[data.metric == m], overall.loc[[m]].reset_index()], ignore_index=True
        )
    return frames
