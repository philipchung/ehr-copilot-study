from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Sequence
from typing import Any

import numpy as np
import pandas as pd

from .stats_types import Estimate, Ratings


def bootstrap_estimate(
    frame: pd.DataFrame,
    estimator: Callable[[pd.DataFrame], float],
    *,
    n_bootstrap: int,
    random_seed: int,
) -> Estimate:
    n = len(frame)
    if n == 0:
        return Estimate(np.nan, np.nan, np.nan, 0)
    point = _safe_estimator(estimator, frame)
    if n == 1 or n_bootstrap <= 0:
        return Estimate(point, np.nan, np.nan, n)

    rng = np.random.default_rng(random_seed)
    values = []
    for _ in range(n_bootstrap):
        sample_positions = rng.integers(0, n, size=n)
        sample = frame.iloc[sample_positions]
        value = _safe_estimator(estimator, sample)
        if not np.isnan(value):
            values.append(value)
    if not values:
        return Estimate(point, np.nan, np.nan, n)
    low, high = np.nanpercentile(values, [2.5, 97.5])
    return Estimate(point, float(low), float(high), n)


def bootstrap_mean(
    values: Iterable[object],
    *,
    n_bootstrap: int,
    random_seed: int,
    transform: Callable[[Any], Any] | None = None,
) -> Estimate:
    array = _numeric_array(values)
    n = len(array)
    if n == 0:
        return Estimate(np.nan, np.nan, np.nan, 0)
    transform = transform or (lambda value: value)
    point = float(transform(np.mean(array)))
    if n == 1 or n_bootstrap <= 0:
        return Estimate(point, np.nan, np.nan, n)

    rng = np.random.default_rng(random_seed)
    sample_positions = rng.integers(0, n, size=(n_bootstrap, n))
    replicate_means = array[sample_positions].mean(axis=1)
    replicate_values = transform(replicate_means)
    low, high = np.nanpercentile(replicate_values, [2.5, 97.5])
    return Estimate(point, float(low), float(high), n)


def bootstrap_cluster_mean(
    frame: pd.DataFrame,
    *,
    cluster_col: str,
    value_col: str,
    n_bootstrap: int,
    random_seed: int,
    transform: Callable[[Any], Any] | None = None,
) -> Estimate:
    if frame.empty:
        return Estimate(np.nan, np.nan, np.nan, 0)
    transform = transform or (lambda value: value)
    grouped = frame.dropna(subset=[cluster_col, value_col]).groupby(cluster_col)[value_col]
    group_sums = grouped.sum().to_numpy(dtype=float)
    group_counts = grouped.count().to_numpy(dtype=float)
    n_clusters = len(group_sums)
    if n_clusters == 0:
        return Estimate(np.nan, np.nan, np.nan, 0)

    point = float(transform(group_sums.sum() / group_counts.sum()))
    if n_clusters == 1 or n_bootstrap <= 0:
        return Estimate(point, np.nan, np.nan, n_clusters)

    rng = np.random.default_rng(random_seed)
    sample_positions = rng.integers(0, n_clusters, size=(n_bootstrap, n_clusters))
    replicate_means = group_sums[sample_positions].sum(axis=1) / group_counts[sample_positions].sum(
        axis=1
    )
    replicate_values = transform(replicate_means)
    low, high = np.nanpercentile(replicate_values, [2.5, 97.5])
    return Estimate(point, float(low), float(high), n_clusters)


def cluster_bootstrap_estimate(
    frame: pd.DataFrame,
    *,
    cluster_col: str,
    estimator: Callable[[pd.DataFrame], float],
    n_bootstrap: int,
    random_seed: int,
) -> Estimate:
    if frame.empty:
        return Estimate(np.nan, np.nan, np.nan, 0)
    clusters = pd.Index(frame[cluster_col].dropna().unique())
    n_clusters = len(clusters)
    if n_clusters == 0:
        return Estimate(np.nan, np.nan, np.nan, 0)
    point = _safe_estimator(estimator, frame)
    if n_clusters == 1 or n_bootstrap <= 0:
        return Estimate(point, np.nan, np.nan, n_clusters)

    grouped = {cluster: group for cluster, group in frame.groupby(cluster_col, dropna=False)}
    rng = np.random.default_rng(random_seed)
    values = []
    for _ in range(n_bootstrap):
        sampled_clusters = rng.choice(clusters.to_numpy(), size=n_clusters, replace=True)
        sample = pd.concat([grouped[cluster] for cluster in sampled_clusters], ignore_index=True)
        value = _safe_estimator(estimator, sample)
        if not np.isnan(value):
            values.append(value)
    if not values:
        return Estimate(point, np.nan, np.nan, n_clusters)
    low, high = np.nanpercentile(values, [2.5, 97.5])
    return Estimate(point, float(low), float(high), n_clusters)


def wilson_ci(successes: int, total: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if total <= 0:
        return (np.nan, np.nan)
    proportion = successes / total
    denominator = 1 + z**2 / total
    center = (proportion + z**2 / (2 * total)) / denominator
    half_width = (
        z * np.sqrt((proportion * (1 - proportion) + z**2 / (4 * total)) / total) / denominator
    )
    return (float(center - half_width), float(center + half_width))


def percent_agreement(left: Sequence[object], right: Sequence[object]) -> float:
    a, b = _aligned_arrays(left, right)
    if len(a) == 0:
        return np.nan
    return float(np.mean(a == b))


def positive_agreement(left: Sequence[object], right: Sequence[object]) -> float:
    """Return agreement specific to the positive/True category."""

    a, b = _aligned_arrays(left, right)
    if len(a) == 0:
        return np.nan
    a = a.astype(bool)
    b = b.astype(bool)
    both_positive = int(np.sum(a & b))
    discordant = int(np.sum(a ^ b))
    denominator = 2 * both_positive + discordant
    if denominator == 0:
        return np.nan
    return float(2 * both_positive / denominator)


def negative_agreement(left: Sequence[object], right: Sequence[object]) -> float:
    """Return agreement specific to the negative/False category."""

    a, b = _aligned_arrays(left, right)
    if len(a) == 0:
        return np.nan
    a = a.astype(bool)
    b = b.astype(bool)
    both_negative = int(np.sum(~a & ~b))
    discordant = int(np.sum(a ^ b))
    denominator = 2 * both_negative + discordant
    if denominator == 0:
        return np.nan
    return float(2 * both_negative / denominator)


def cohen_kappa(left: Ratings, right: Ratings) -> float:
    a, b = _aligned_arrays(left, right)
    if len(a) == 0:
        return np.nan
    labels = sorted(set(a).union(set(b)), key=str)
    observed = np.mean(a == b)
    expected = 0.0
    for label in labels:
        expected += np.mean(a == label) * np.mean(b == label)
    if np.isclose(1 - expected, 0):
        return np.nan
    return float((observed - expected) / (1 - expected))


def gwet_ac1(left: Sequence[object], right: Sequence[object]) -> float:
    a, b = _aligned_arrays(left, right)
    if len(a) == 0:
        return np.nan
    labels = sorted(set(a).union(set(b)), key=str)
    q = len(labels)
    if q <= 1:
        return np.nan
    observed = np.mean(a == b)
    expected = 0.0
    for label in labels:
        pooled = (np.mean(a == label) + np.mean(b == label)) / 2
        expected += pooled * (1 - pooled)
    expected = expected / (q - 1)
    if np.isclose(1 - expected, 0):
        return np.nan
    return float((observed - expected) / (1 - expected))


def icc_two_way_random_absolute(values: pd.DataFrame) -> float:
    matrix = values.to_numpy(dtype=float)
    matrix = matrix[~np.isnan(matrix).any(axis=1)]
    n, k = matrix.shape if matrix.ndim == 2 else (0, 0)
    if n < 2 or k < 2:
        return np.nan

    grand_mean = np.mean(matrix)
    row_means = np.mean(matrix, axis=1)
    col_means = np.mean(matrix, axis=0)

    ss_rows = k * np.sum((row_means - grand_mean) ** 2)
    ss_cols = n * np.sum((col_means - grand_mean) ** 2)
    ss_total = np.sum((matrix - grand_mean) ** 2)
    ss_error = ss_total - ss_rows - ss_cols

    ms_rows = ss_rows / (n - 1)
    ms_cols = ss_cols / (k - 1)
    ms_error = ss_error / ((n - 1) * (k - 1))
    denominator = ms_rows + (k - 1) * ms_error + k * (ms_cols - ms_error) / n
    if np.isclose(denominator, 0):
        return np.nan
    return float((ms_rows - ms_error) / denominator)


def as_percentage(value: Any) -> Any:
    result = np.asarray(value) * 100
    if result.ndim == 0:
        return float(result) if not np.isnan(result) else np.nan
    return result


def _safe_estimator(estimator: Callable[[pd.DataFrame], float], frame: pd.DataFrame) -> float:
    try:
        return float(estimator(frame))
    except (FloatingPointError, ZeroDivisionError, ValueError):
        return np.nan


def _aligned_arrays(left: Ratings, right: Ratings) -> tuple[np.ndarray, np.ndarray]:
    frame = pd.DataFrame({"left": list(left), "right": list(right)}).dropna()
    return frame["left"].to_numpy(), frame["right"].to_numpy()


def metric_row(
    *,
    component: str,
    metric: str,
    estimate: Estimate,
    unit: str,
    denominator: str,
    notes: str = "",
) -> dict[str, float | int | str]:
    return {
        "component": component,
        "metric": metric,
        "estimate": estimate.estimate,
        "ci_low": estimate.ci_low,
        "ci_high": estimate.ci_high,
        "n": estimate.n,
        "unit": unit,
        "denominator": denominator,
        "notes": notes,
    }


def count_labels(values: Sequence[Hashable]) -> dict[Hashable, int]:
    return pd.Series(list(values), dtype="object").dropna().value_counts().to_dict()


def _numeric_array(values: Iterable[object]) -> np.ndarray:
    series = pd.Series(list(values), dtype="object").dropna()
    if series.empty:
        return np.array([], dtype=float)
    return series.astype(float).to_numpy()


# --- Re-exports of the estimators added for the manuscript reproduction ------------------
#
# The estimators live in sibling modules so that three of them could be written and
# reviewed independently. They are re-exported here so existing callers keep importing
# from one place.
#
# `stats_resampling.cluster_bootstrap_estimate` is deliberately NOT re-exported. It has
# the same name and signature as the function above but does not draw the same resamples:
# it orders clusters with `sorted()` and draws with `rng.integers`, where the function
# above takes them in first-seen order and draws with `rng.choice`. The same seed
# therefore gives different intervals. Shadowing the older one would silently change
# every published interval that already uses it. Import the new engine from
# `analysis.stats_resampling` by its module path when you want it.

from .stats_agreement import (  # noqa: E402
    fleiss_kappa,
    ratings_to_counts,
    weight_matrix,
    weighted_cohen_kappa,
)
from .stats_resampling import (  # noqa: E402
    N_BOOT,
    SEED,
    clinician_bootstrap_estimate,
    cluster_groups,
)
from .stats_tests import (  # noqa: E402
    TestResult,
    hodges_lehmann_paired,
    mann_whitney_u,
    paired_t_test,
    spearman_correlation,
    welch_t_test,
    wilcoxon_signed_rank,
)

__all__ = [
    "N_BOOT",
    "SEED",
    "Estimate",
    "TestResult",
    "as_percentage",
    "bootstrap_cluster_mean",
    "bootstrap_estimate",
    "bootstrap_mean",
    "clinician_bootstrap_estimate",
    "cluster_bootstrap_estimate",
    "cluster_groups",
    "cohen_kappa",
    "count_labels",
    "fleiss_kappa",
    "gwet_ac1",
    "hodges_lehmann_paired",
    "icc_two_way_random_absolute",
    "mann_whitney_u",
    "metric_row",
    "negative_agreement",
    "paired_t_test",
    "percent_agreement",
    "positive_agreement",
    "ratings_to_counts",
    "spearman_correlation",
    "weight_matrix",
    "weighted_cohen_kappa",
    "welch_t_test",
    "wilcoxon_signed_rank",
    "wilson_ci",
]
