"""Clinician characteristics and reviewer unions in the shared subset."""

from collections import Counter

import numpy as np

from ..schema import ROLES, require
from .common import PLANS, UTILITY, group, maxima, pct


def distribution(values):
    return np.percentile(list(values), [50, 25, 75, 0, 100]).tolist()


def roster(study, enrollment):
    people = study.clinicians()
    n = len(people)
    require(
        set(enrollment) == {"enrolled", "contributed", "noncontributing", "accrual_weeks"}
        and all(type(v) is int and v >= 0 for v in enrollment.values()),
        "Invalid enrollment schema",
    )
    enrolled = enrollment["enrolled"]
    require(
        n == enrollment["contributed"] and enrolled == n + enrollment["noncontributing"],
        "Enrollment and assignment counts differ",
    )
    assignments = study.assignments()
    table = {
        2: [enrolled],
        3: pct(n, enrolled),
        4: [enrolled - n],
        5: distribution(Counter(r["clinician_id"] for r in assignments).values()),
    }
    for i, role in enumerate(ROLES, 7):
        counts = Counter(r["clinician_id"] for r in assignments if r["rater_role"] == role)
        table[i] = distribution(counts[r["clinician_id"]] for r in people)
    levels = Counter((r["clinician_training_level"], r["clinician_fellowship"]) for r in people)
    for i, key in enumerate(
        [("Resident", None), ("Attending", False), ("Attending", True), ("CRNA", None)], 12
    ):
        table[i] = pct(levels[key], n)
    table[16] = pct(sum(r["clinician_board_certified"] for r in people), n)
    table[17] = distribution(r["clinician_years_experience"] for r in people)
    return table


def unions(study):
    reviews = [study.responses(role) for role in ROLES[:3]]
    subset = reviews[0].keys()
    n = len(subset)
    table = {}
    for i, label in enumerate(UTILITY):
        if i < 2:
            table[3 + i] = [
                round(sum(group(r) == label for c in subset for r in role[c]) / n, i + 1)
                for role in reviews
            ]
        for j, (axis, threshold) in enumerate([(0, 0), (0, 1), (0, 2), (1, 1)]):
            groups = [
                {c for c in subset if maxima(role[c], label)[axis] >= threshold} for role in reviews
            ]
            a, b, c = groups
            table[6 + 5 * i + j] = [x for s in (a, b, c, b | c, a | b | c) for x in pct(len(s), n)]
    for i in range(3):
        table[21 + i] = [
            v
            for role in reviews
            for v in pct(sum(role[c][-1]["response"] in PLANS[: i + 1] for c in subset), n)
        ]
    return table
