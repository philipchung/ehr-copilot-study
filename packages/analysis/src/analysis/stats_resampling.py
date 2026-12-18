"""Clustered bootstrap resampling for rater-level confidence intervals.

RATIONALE. Several manuscript endpoints are rates or means computed from cases rated by one
of a small pool of clinicians. The estimand of interest generalizes to other clinicians, not
only to these specific cases, so the clinician -- not the case -- is the exchangeable sampling
unit: a clinician's cases share that clinician's own rating tendencies and are not independent
observations. Resampling cases directly treats correlated observations as independent
information and produces an anticonservative (too narrow) interval. The clinician-clustered
bootstrap instead draws clinicians with replacement, taking each drawn clinician's entire
caseload, which preserves the within-clinician correlation. This module makes that convention
the documented default while keeping case-level (or any other unit) clustering available as an
explicit, opt-in choice through the same engine.

DETERMINISM. A cluster bootstrap is deterministic given (seed, n_bootstrap, cluster ordering).
`cluster_groups` fixes the ordering by the cluster key's own sort order rather than by
dict, set, or `groupby` iteration order, all of which can depend on insertion order or hash
randomization. Two frames holding the same rows in a different construction order therefore
resample identically.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd

from .stats_types import Estimate

N_BOOT = 5000
SEED = 20260604


def cluster_groups(frame: pd.DataFrame, cluster_col: str) -> list[np.ndarray]:
    """Return one positional row-index array per cluster, ordered by sorted cluster key.

    Positions are integer offsets into `frame` (0..len(frame)-1), not row labels, so a caller
    can select rows with `frame.iloc[positions]` regardless of the frame's index. The cluster
    order comes from `sorted()` on the distinct cluster keys, never from dict, set, or
    `groupby` iteration order, so the grouping is identical no matter how the caller assembled
    the frame or in what order its rows appear. Rows with a null cluster key are dropped: a
    null key does not identify a resampling unit.
    """
    keys = frame[cluster_col].to_numpy()
    is_valid = ~pd.isna(keys)
    distinct_keys = sorted({key for key in keys[is_valid].tolist()})
    key_to_slot = {key: slot for slot, key in enumerate(distinct_keys)}
    slots: list[list[int]] = [[] for _ in distinct_keys]
    for position, (valid, key) in enumerate(zip(is_valid, keys, strict=True)):
        if valid:
            slots[key_to_slot[key]].append(position)
    return [np.asarray(slot, dtype=np.intp) for slot in slots]


def cluster_bootstrap_estimate(
    frame: pd.DataFrame,
    *,
    cluster_col: str,
    estimator: Callable[[pd.DataFrame], float],
    n_bootstrap: int = N_BOOT,
    random_seed: int = SEED,
) -> Estimate:
    """Percentile bootstrap CI resampling whole clusters of `cluster_col` with replacement.

    Each replicate draws `n_clusters` cluster indices with replacement (a cluster can be
    drawn more than once, in which case its rows appear once per draw), concatenates their
    rows, and applies `estimator` to the resulting frame. The interval is the [2.5, 97.5]
    percentile of the replicate values, matching the manuscript's cluster-bootstrap
    convention (see `_shared/scripts/cluster_boot.py` in the analysis archive this module
    ports from).

    Pass `cluster_col="case_uuid"` for case-level resampling; pass a clinician identifier
    column for the manuscript's documented default (see `clinician_bootstrap_estimate`).

    A replicate on which `estimator` raises `ValueError`, `ZeroDivisionError`, or
    `FloatingPointError` (for example, a degenerate resample with no positive cases) records
    NaN for that replicate. Those NaNs are ignored by the percentile computation unless every
    replicate is NaN, in which case both bounds are NaN.
    """
    if frame.empty:
        return Estimate(np.nan, np.nan, np.nan, 0)
    groups = cluster_groups(frame, cluster_col)
    n_clusters = len(groups)
    if n_clusters == 0:
        return Estimate(np.nan, np.nan, np.nan, 0)
    point = _safe_estimate(estimator, frame)
    if n_clusters == 1 or n_bootstrap <= 0:
        return Estimate(point, np.nan, np.nan, n_clusters)

    rng = np.random.default_rng(random_seed)
    replicate_values = np.empty(n_bootstrap)
    for i in range(n_bootstrap):
        drawn_clusters = rng.integers(0, n_clusters, size=n_clusters)
        positions = np.concatenate([groups[slot] for slot in drawn_clusters])
        replicate_values[i] = _safe_estimate(estimator, frame.iloc[positions])

    if np.isnan(replicate_values).all():
        return Estimate(point, np.nan, np.nan, n_clusters)
    low, high = np.nanpercentile(replicate_values, [2.5, 97.5])
    return Estimate(point, float(low), float(high), n_clusters)


def clinician_bootstrap_estimate(
    frame: pd.DataFrame,
    *,
    clinician_col: str,
    estimator: Callable[[pd.DataFrame], float],
    n_bootstrap: int = N_BOOT,
    random_seed: int = SEED,
) -> Estimate:
    """The manuscript's default interval estimator: cluster on the rating clinician.

    This is a thin, documented-default wrapper around `cluster_bootstrap_estimate`. Use it
    for every rater-level interval -- any estimate computed from cases rated by one of a
    pool of clinicians. Case-level resampling remains available by calling
    `cluster_bootstrap_estimate` directly with `cluster_col` set to a case identifier, but it
    understates uncertainty whenever the clinician explains a meaningful share of the
    variance and must not be substituted silently.
    """
    return cluster_bootstrap_estimate(
        frame,
        cluster_col=clinician_col,
        estimator=estimator,
        n_bootstrap=n_bootstrap,
        random_seed=random_seed,
    )


def _safe_estimate(estimator: Callable[[pd.DataFrame], float], frame: pd.DataFrame) -> float:
    try:
        return float(estimator(frame))
    except (FloatingPointError, ZeroDivisionError, ValueError):
        return np.nan
