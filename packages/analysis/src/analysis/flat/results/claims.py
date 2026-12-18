"""Quantitative v5 text and table bindings, keyed to the accepted Word layout."""

from collections import Counter
from decimal import ROUND_HALF_UP, Decimal

from .. import seeds
from ..schema import COLUMNS, QUESTIONS
from . import agreement, cohort_tables, error_types, rater_tables
from .common import pct


def rnd(x, digits=1):
    return float(Decimal(str(x)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def _pair(n, total):
    return [n, total, pct(n, total)[1]]


def _bounds(row, digits=1, scale=1):
    return [95, rnd(row.ci_low * scale, digits), rnd(row.ci_high * scale, digits)]


def _contrast(row):
    return [
        *_pair(row.present_events, row.present_n),
        *_pair(row.absent_events, row.absent_n),
        rnd(100 * row.difference),
        *_bounds(row, scale=100),
    ]


def _clinical(study, frames, errors):
    cases = study.cases(analyzed_only=True)
    n = len(cases)
    helpful, harmful, near = frames["Figure_2_a"].itertuples(index=False)
    help_mean, harm_mean = frames["Figure_2_b"].itertuples(index=False)
    sections = len(QUESTIONS) - 2
    flags = study.harmful_ratings()

    def span(panel):
        frame = frames[panel]
        vals = frame.loc[frame.metric == "helpful_section_count", "estimate"]
        return [rnd(vals.min()), rnd(vals.max())]

    def grade(label, axis="severity", threshold=2, exact=False):
        data = frames["Figure_3_a" if axis == "severity" else "Figure_3_b"]
        match = data[axis] == threshold if exact else data[axis] >= threshold
        return int(data.loc[(data.group == label) & match, "count"].sum())

    def severity(label, threshold=2):
        return pct(grade(label, threshold=threshold), n)

    def consequence(label, k):
        return pct(grade(label, "operational", k, exact=True), n)

    bubbles = frames["ED_Fig_5_bubbles_a"]
    both = int(bubbles.loc[(bubbles.helpful > 0) & (bubbles.harmful > 0), "cases"].sum())
    denominator = grade("Harmful", threshold=1)
    plans = list(frames["Figure_4_a"]["count"])
    altered = sum(plans[:2])
    comparisons = frames["Figure_4_c"].set_index("exposure")
    return {
        (34, 3): [
            *_pair(helpful.count_or_total_sections, n),
            rnd(help_mean.estimate),
            sections,
            *_bounds(help_mean),
        ],
        (34, 12): span("Figure_2_c"),
        (34, 15): span("ED_Fig_2_specialty_asa_a"),
        (34, 18): [rnd(frames["Figure_2_e"].label_percent_cases.max())],
        (34, 22): pct(near.count_or_total_sections, n),
        (35, 4): severity("Helpful") + consequence("Helpful", 1) + consequence("Helpful", 2),
        (35, 13): severity("Near Miss") + consequence("Near Miss", 1),
        (37, 3): _pair(altered, n) + [v for count in plans for v in pct(count, n)],
        (38, 2): _contrast(comparisons.loc["near_miss_severity_ge_2"]),
        (38, 12): _contrast(comparisons.loc["helpful_severity_ge_2"]),
        (38, 22): _contrast(comparisons.loc["any_harmful"]),
        (40, 3): _pair(harmful.count_or_total_sections, n) + _bounds(harmful),
        (40, 10): [rnd(harm_mean.estimate, 2), *_bounds(harm_mean, 2), rnd(help_mean.estimate)],
        (40, 16): severity("Harmful")
        + severity("Harmful", 3)
        + consequence("Harmful", 1)
        + consequence("Harmful", 2),
        (40, 26): severity("Helpful") + [denominator, *pct(both, denominator)],
        (42, 1): [len(flags), *errors[3][:4]],
        (43, 1): [
            *errors[4][:2],
            sum(bool(r["excessive_or_irrelevant_detail"]) for r in flags),
            *errors[5][:2],
        ],
        (51, 6): [severity(x)[1] for x in ("Helpful", "Harmful")],
        (52, 1): [sum(r["error_subtype"] == "Fabricated content" for r in flags), len(flags)],
        (180, 2): [n, sections, len(flags)],
        (183, 4): [n, n, COLUMNS["harm_severity"]["maximum"]],
        (186, 2): [n, *_pair(altered, n), 95, seeds.PLAN.draws],
        (196, 2): [n, sections, 95, seeds.UTILITY.draws, n],
        (202, 2): [n, help_mean.count_or_total_sections, len(flags)],
        (205, 4): [n],
        (209, 3): [len(flags), errors[8][2], n, errors[8][2], len(flags), errors[3][0], n],
    }


def _roster(study, cohort, roster, enrollment):
    cases = study.cases()
    eligible = study.cases(analyzed_only=True)
    n = len(eligible)
    selected = [r for r in cases if r["in_subset"]]
    sizes = Counter(r["specialty_category"] for r in selected)
    subset = len(study.timing_pairs())
    nclin = roster[3][0]
    lookbacks = Counter(r["lookback_window"] for r in eligible)
    return {
        (32, 1): [roster[2][0], len(cases), enrollment["accrual_weeks"]],
        (32, 5): [
            nclin,
            roster[12][0],
            roster[13][0] + roster[14][0],
            roster[15][0],
            *roster[17][:3],
            len(cases) - n,
            n,
        ],
        (32, 15): [
            len(selected),
            subset,
            len(study.timing_pairs(retained_only=True)),
            *cohort[3][:3],
            *cohort[5][:2],
        ],
        (32, 24): cohort[20][:2] + pct(cohort[27][0] + cohort[28][0], n),
        (32, 29): [lookbacks["1 year"], 6, 1],
        (199, 1): [subset, 1, n, 2, subset],
        (207, 2): [nclin, nclin],
        (212, 1): [subset, 1, 2, 95, seeds.AGREEMENT.draws],
        (214, 1): [subset, 1, 2, subset],
    }, {
        (54, 1): [len(selected), len(cases), min(sizes.values()), max(sizes.values()), subset],
        (54, 7): [
            nclin,
            1,
            len(cases),
            roster[8][0],
            *roster[8][-2:],
            2,
            len(selected),
            roster[9][0],
            *roster[9][-2:],
        ],
        (59, 5): _pair(roster[8][-1], len(cases)),
    }


def _agreement(nominal, binary, union, diffs):
    first, second = diffs
    return {
        (47, 6): [binary[20][1], binary[4][1], nominal[4][4], 95, *nominal[4][5:]],
        (47, 14): [union[11][2], 2, union[11][4], union[11][2] + union[11][4] - union[11][6]],
        (48, 1): [
            union[11][3],
            1,
            union[11][-1],
            union[13][3],
            union[13][-1],
            union[8][3],
            union[8][-1],
        ],
        (48, 12): [first[0], 95, *first[1:]],
        (48, 18): [second[0], 95, *second[1:], nominal[5][4], nominal[6][4]],
    }


def ledger(study, frames, enrollment):
    cohort = cohort_tables.cohort(study)
    roster = rater_tables.roster(study, enrollment)
    unions = rater_tables.unions(study)
    _, errors = error_types.classify(study)
    nominal, binary, grades, diffs = agreement.tables(study)
    results = {}
    for i, (title, table) in enumerate(
        [
            ("Table 1", cohort),
            ("ED Table 1", roster),
            ("ED Table 2", errors),
            ("ED Table 3", nominal),
            ("ED Table 3", binary),
            ("ED Table 4", unions),
        ]
    ):
        results.update({f"{title} block {i} row {row}": values for row, values in table.items()})
    results.update({f"Supplementary Table 6 block 9 row {i}": v for i, v in grades.items()})
    main, supp = _roster(study, cohort, roster, enrollment)
    main.update(_clinical(study, frames, errors))
    main.update(_agreement(nominal, binary, unions, diffs))
    for book, claims in [("M", main), ("S", supp)]:
        for (paragraph, pos), values in claims.items():
            results[f"{book} paragraph {paragraph} number {pos}"] = values
    for i, field in enumerate(["harm_severity", "operational_consequence"], 1):
        grades = list(range(COLUMNS[field]["maximum"] + 1))
        results[f"ED Table 5 Grade range {i}"] = grades
        results[f"Supplementary Table {i}"] = grades
    return results
