"""Replay accrual and reviewer assignment using coded permutations only."""

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_flow

from .. import seeds
from ..schema import COLUMNS, ROLES, require
from .claims import rnd

FAMILIES = (
    "Best achievable (in hindsight)",
    "Study as conducted",
    "Random allocation",
    "Simple balanced rules",
)


def _summary(value, random=False):
    if not random:
        return dict(mean=np.asarray(value).tolist(), p025=None, p975=None)
    lo, hi = np.percentile(value, [2.5, 97.5], axis=0)
    return dict(mean=np.mean(value, axis=0).tolist(), p025=lo.tolist(), p975=hi.tolist())


def _selection(sequence, selected, k, rng):
    n = len(sequence)
    target = int(selected.sum())
    quotas = np.full(k, target // k)
    quotas[: target % k] += 1
    # Take each arrival while its specialty has a slot. Reaching every quota
    # also proves the integer lower bound is attainable in hindsight.
    filled = np.zeros(k, dtype=int)
    for specialty in sequence:
        if filled[specialty] < quotas[specialty]:
            filled[specialty] += 1
    require(np.array_equal(filled, quotas), "Specialty quotas infeasible")
    observed = np.bincount(sequence[selected], minlength=k)
    draws = np.array(
        [
            np.bincount(sequence[rng.choice(n, size=target, replace=False)], minlength=k)
            for _ in range(seeds.SUBSET_DRAWS)
        ]
    )
    result = []
    for family, counts in zip(FAMILIES, (quotas, observed, draws, filled), strict=True):
        imbalance = 50 * np.abs(counts / target - 1 / k).sum(axis=-1)
        result.append(
            dict(
                family=family,
                selected_cases=target,
                completion_percent=100.0,
                specialty_counts=_summary(counts, counts.ndim == 2),
                imbalance_percent=_summary(imbalance, counts.ndim == 2),
                integer_imbalance_floor_percent=100
                * (target % k)
                * (k - target % k)
                / (k * target),
            )
        )
    return result


def _optimum(authors, k):
    # One edge per allowed directed pair. The sink has exactly n slots:
    # floor(n/k) per reviewer and one shared pool for the remainder.
    n = len(authors)
    source, extra, sink = 2 * k, 2 * k + 1, 2 * k + 2
    network = np.zeros((sink + 1, sink + 1), dtype=int)
    network[source, :k] = np.bincount(authors, minlength=k)
    network[:k, k : 2 * k] = 1 - np.eye(k, dtype=int)
    network[k : 2 * k, sink] = n // k
    network[k : 2 * k, extra] = 1
    network[extra, sink] = n % k
    solution = maximum_flow(csr_matrix(network), source, sink)
    require(solution.flow_value == n, "Joint reviewer bounds infeasible")
    edges = solution.flow.toarray()[:k, k : 2 * k]
    reviewers = np.empty_like(authors)
    for i, row in enumerate(edges):
        reviewers[authors == i] = np.flatnonzero(row)
    return reviewers


def _assignments(authors, observed, k, rng):
    n = len(authors)

    def metrics(reviewers):
        require(np.all(reviewers != authors), "Self review")
        pairs = np.bincount(authors * k + reviewers, minlength=k * k)
        loads = np.bincount(reviewers, minlength=k)
        return np.max(np.abs(loads - n / k)), np.count_nonzero(pairs > 1), pairs.max()

    rotation = np.empty_like(authors)
    cursor = 0
    for i, author in enumerate(authors):
        if cursor == author:
            cursor = (cursor + 1) % k
        rotation[i] = cursor
        cursor = (cursor + 1) % k
    draws = []
    for _ in range(seeds.ASSIGNMENT_DRAWS):
        reviewers = rng.integers(0, k - 1, size=n)
        draws.append(metrics(reviewers + (reviewers >= authors)))
    groups = [
        metrics(_optimum(authors, k)),
        metrics(observed),
        np.array(draws).T,
        metrics(rotation),
    ]
    keys = ("workload_deviation", "repeated_pairs", "maximum_per_pair")
    return [
        dict(
            family=f,
            assigned_cases=n,
            reviewers=k,
            **{key: _summary(v, np.ndim(v) > 0) for key, v in zip(keys, group, strict=True)},
        )
        for f, group in zip(FAMILIES, groups, strict=True)
    ]


def replay(study, order):
    require(set(order) == {"accrual", "roster"}, "Invalid replay schema")
    cases = {r["case_id"]: r for r in study.cases()}
    ids = order["accrual"]
    roster = order["roster"]
    require(len(ids) == len(cases) and set(ids) == cases.keys(), "Invalid accrual order")
    people = {r["clinician_id"] for r in study.clinicians()}
    require(len(roster) == len(people) and set(roster) == people, "Invalid roster order")
    roles = {
        (r["case_id"], r["rater_role"]): roster.index(r["clinician_id"])
        for r in study.assignments()
    }
    authors, reviewers = [np.array([roles[c, role] for c in ids]) for role in ROLES[:2]]
    names = COLUMNS["specialty_category"]["values"]
    categories = np.array([names.index(cases[c]["specialty_category"]) for c in ids])
    selected = np.array([cases[c]["in_subset"] for c in ids])
    rng = seeds.ALLOCATION.rng()
    return dict(
        selection_rows=_selection(categories, selected, len(names), rng),
        assignment_rows=_assignments(authors, reviewers, len(roster), rng),
    )


def claims(data):
    best, study, random, _ = [r["imbalance_percent"] for r in data["selection_rows"]]
    gaps = [rnd(r["mean"]) for r in (study, best, random)]
    rows = data["assignment_rows"]
    work, pairs = [
        [rnd(r[key]["mean"]) for r in rows] for key in ("workload_deviation", "repeated_pairs")
    ]
    n = rows[1]["reviewers"]
    return {
        "S paragraph 58 number 2": [*gaps, 95, rnd(random["p025"]), rnd(random["p975"])],
        "S paragraph 58 number 8": [
            n,
            pairs[1],
            1,
            pairs[0],
            pairs[3],
            pairs[2],
            1,
            rnd(rows[1]["assigned_cases"] / n),
            work[1],
            work[0],
            work[3],
            work[2],
        ],
        "M paragraph 79 number 7": [*gaps, pairs[1], 1, pairs[2]],
    }
