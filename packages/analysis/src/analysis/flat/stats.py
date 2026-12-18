"""Unrounded estimates. All observations in each resampled unit move together."""

import math
from dataclasses import dataclass
from itertools import combinations_with_replacement
from statistics import median

import numpy as np
from scipy.stats import wilcoxon

from ..stats_agreement import weight_matrix
from . import seeds


@dataclass(frozen=True)
class Estimate:
    value: float
    low: float | None
    high: float | None
    valid: int


def _estimate(value, draws):
    valid = draws[np.isfinite(draws)]
    if not len(valid):
        return Estimate(float(value), None, None, 0)
    lower, upper = np.percentile(valid, [2.5, 97.5])
    return Estimate(float(value), float(lower), float(upper), len(valid))


def _indices(design, n):
    if n < 1:
        raise ValueError("No sampling units")
    return design.rng().integers(n, size=(design.draws, n))


def _ordered(data, order=None):
    ids = sorted(data) if order is None else list(order)
    if not ids or len(ids) != len(data) or set(ids) != set(data):
        raise ValueError("Expected each sampling unit once")
    return [data[i] for i in ids]


def utility(totals, *, scale=1):
    """Map each clinician to (sum of responses, case count) within one stratum."""
    arr = np.asarray(_ordered(totals))
    if arr.shape != (len(totals), 2) or not np.isfinite(arr).all() or np.any(arr[:, 1] <= 0):
        raise ValueError("Expected one positive denominator per clinician")
    draws = arr[_indices(seeds.UTILITY, len(arr))].sum(axis=1)
    return _estimate(scale * arr[:, 0].sum() / arr[:, 1].sum(), scale * draws[:, 0] / draws[:, 1])


def plan_association(totals):
    """Map clinicians to present events, present n, absent events, absent n."""
    arr = np.asarray(_ordered(totals))
    n = len(arr)
    if (
        arr.shape != (n, 4)
        or not np.isfinite(arr).all()
        or np.any(arr < 0)
        or np.any(arr[:, ::2] > arr[:, 1::2])
        or np.any(arr[:, 1::2].sum(axis=0) == 0)
    ):
        raise ValueError("Invalid exposure totals or empty comparison group")
    weights = seeds.PLAN.rng().multinomial(n, [1 / n] * n, size=seeds.PLAN.draws)
    draws = np.vstack([arr.sum(axis=0), weights @ arr])
    with np.errstate(invalid="ignore"):
        a, b = (draws[:, ::2] / draws[:, 1::2]).T
    return tuple(_estimate(x[0], x[1:]) for x in (a, b, a - b))


def reviewer_difference(differences):
    """Map each paired case to the difference in its two indicators."""
    x = np.asarray(_ordered(differences))
    if x.ndim != 1 or not np.isin(x, [-1, 0, 1]).all():
        raise ValueError("Expected paired indicator differences")
    x = x * 100
    return _estimate(x.mean(), x[_indices(seeds.REVIEWER, len(x))].mean(axis=1))


def agreement(blocks, levels, *, binary=False, weighting="unweighted", asa_order=None):
    """Each case maps to a list of zero-based paired codes, including empty lists.

    For ASA use the supplied permutation and a seventh AI-only missing class.
    That class receives maximum disagreement for kappa. Other analyses
    use ordinal distances between the specified levels.
    """
    asa = asa_order is not None
    if levels < 2 or (binary and levels != 2) or (asa and levels != 7):
        raise ValueError("Invalid agreement levels")
    cases = _ordered(blocks, asa_order)
    cells = np.zeros((len(cases), levels, levels), dtype=np.int64)
    for i, pairs in enumerate(cases):
        for a, b in pairs:
            if not (0 <= a < levels - int(asa) and 0 <= b < levels):
                raise ValueError("Invalid agreement code")
            cells[i, a, b] += 1
    n = int(cells.sum())
    table = cells.sum(axis=0, keepdims=True)
    if n >= 10:
        draw = _indices(seeds.ASA if asa else seeds.AGREEMENT, len(cases))
        weights = np.array([np.bincount(x, minlength=len(cases)) for x in draw])
        sampled = (weights @ cells.reshape(len(cases), -1)).reshape(-1, levels, levels)
        table = np.concatenate([table, sampled])
    gap = np.abs(np.arange(levels)[:, None] - np.arange(levels))
    if weighting not in ("unweighted", "linear", "quadratic"):
        raise ValueError("Unknown weighting")
    if asa:
        penalty = weight_matrix(
            range(levels), None if weighting == "unweighted" else weighting, sentinel_label=6
        )
    else:
        dist = gap / (levels - 1)
        penalty = {"unweighted": (gap > 0).astype(float), "linear": dist, "quadratic": dist**2}[
            weighting
        ]
    size = table.sum(axis=(1, 2))
    with np.errstate(invalid="ignore", divide="ignore"):
        # The published ASA analysis forms marginals from proportions. Changing
        # the operation order changes the last digits of exported intervals.
        observed = table / size[:, None, None] if asa else table
        expected = observed.sum(2)[:, :, None] * observed.sum(1)[:, None, :]
        if not asa:
            expected = expected / size[:, None, None]
        values = {
            "exact": table[:, gap == 0].sum(axis=1) * 100 / size,
            "kappa": 1 - (observed * penalty).sum((1, 2)) / (expected * penalty).sum((1, 2)),
        }
        if binary:
            off = table[:, 0, 1] + table[:, 1, 0]
            for k, label in enumerate(("negative", "positive")):
                same = 2 * table[:, k, k]
                values[label] = 100 * same / (same + off)
        if asa:
            values["within_one"] = (
                table[:, (gap <= 1) & (np.arange(levels) != 6)].sum(axis=1) * 100 / size
            )
    return {label: _estimate(v[0], v[1:]) for label, v in values.items()}


def tukey_fences(values):
    q1, q3 = np.percentile(list(values), [25, 75])
    width = 1.5 * (q3 - q1)
    return float(q1 - width), float(q3 + width)


def retained_cases(differences):
    low, high = tukey_fences(differences.values())
    return {c for c, d in differences.items() if low <= d <= high}


def signed_rank(differences):
    """Hodges–Lehmann shift and normal-approximation signed-rank limits for v5."""
    x = list(differences)
    n = len(x)
    if not n or not np.isfinite(x).all():
        raise ValueError("Expected finite paired differences")
    walsh = sorted((a + b) / 2 for a, b in combinations_with_replacement(x, 2))
    k = max(
        0, math.floor(n * (n + 1) / 4 - 1.95996398454 * math.sqrt(n * (n + 1) * (2 * n + 1) / 24))
    )
    test = wilcoxon(x)
    return dict(
        hl_saved_minutes=median(walsh),
        ci_low_minutes=walsh[k],
        ci_high_minutes=walsh[-k - 1],
        paired_wilcoxon_p=float(test.pvalue),
        paired_wilcoxon_statistic=float(test.statistic),
    )
