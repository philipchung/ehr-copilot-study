"""Paired utility and grade agreement. Preserve whole cases in every bootstrap."""

from .. import stats
from ..schema import ROLES
from .common import ALTERED, ANY_PLAN, PLANS, UTILITY, matches


def interval(e, digits):
    return [round(float(v), digits) for v in (e.value, e.low, e.high) if v is not None]


def _summary(blocks, levels, *, binary=False, graded=False):
    estimates = stats.agreement(
        blocks, levels, binary=binary, weighting="linear" if graded else "unweighted"
    )
    row = [sum(map(len, blocks.values()))]
    if graded:
        row.append(sum(bool(x) for x in blocks.values()))
    for metric in ("positive", "negative") if binary else ("exact",):
        row.extend(interval(estimates[metric], 1))
    return row + interval(estimates["kappa"], 2)


def _codes(items, kind):
    if kind == "sections":
        return [["Helpful", "Not Helpful", "Harmful"].index(r["response"]) for r in items[:15]]
    if kind == "plans":
        return [PLANS.index(items[-1]["response"])]
    if kind == "any":
        return [int(any(matches(r, "Helpful") for r in items))]
    if kind in UTILITY[:2]:
        return [int(matches(r, kind)) for r in items[:15]]
    return [int(any(matches(r, kind) for r in items))]


def tables(study):
    a, b, c = [study.responses(role) for role in ROLES[:3]]
    nominal, binary, grades = {}, {}, {}
    for i, (left, right) in enumerate([(b, c), (a, b), (a, c)]):
        for j, kind in enumerate(["sections", "plans", *UTILITY, ALTERED, "any"]):
            blocks = {
                case: list(zip(_codes(left[case], kind), _codes(right[case], kind), strict=True))
                for case in a
            }
            if j < 2:
                nominal[4 + 4 * j + i] = _summary(study.case_blocks(blocks), 3 + j)
            else:
                binary[4 + 4 * (j - 2) + i] = _summary(study.case_blocks(blocks), 2, binary=True)
        for offset, field, n in [(0, "harm_severity", 5), (21, "operational_consequence", 3)]:
            for j, label in enumerate([*UTILITY, ANY_PLAN, ALTERED]):
                blocks = {
                    case: [
                        (x[field], y[field])
                        for x, y in zip(left[case], right[case], strict=True)
                        if matches(x, label) and matches(y, label)
                    ]
                    for case in a
                }
                grades[4 + offset + 4 * j + i] = _summary(study.case_blocks(blocks), n, graded=True)

    def harmful(items):
        return int(any(matches(x, "Harmful") for x in items))

    diffs = [
        interval(
            stats.reviewer_difference(
                study.case_blocks({k: harmful(a[k]) - harmful(other[k]) for k in a})
            ),
            1,
        )
        for other in (b, c)
    ]
    return nominal, binary, grades, diffs
