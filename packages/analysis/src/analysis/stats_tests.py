"""Hypothesis tests and rank-based estimators for the manuscript's timing analyses.

This module adds the tests `stats.py` does not provide: the Wilcoxon signed-rank
test, the Hodges-Lehmann pseudomedian with its distribution-free confidence
interval, Mann-Whitney U, Spearman correlation, and paired/Welch t-tests. The
Wilcoxon-plus-Hodges-Lehmann pair is the manuscript's primary timing analysis --
Wilcoxon signed-rank as the test, Hodges-Lehmann as the paired point estimate and
interval that belongs with it, matching the convention that a rank test's location
estimate should carry a rank-based interval rather than a bootstrap one.

Ports the semantics of `05_component4_efficiency/scripts/plot_fig_5.1_time_to_plan.py`,
`compute_safety_efficiency.py`, and the Hodges-Lehmann confidence-interval block in
`_shared/scripts/compute_table_data.py` (`c4_hl_ci`) from the `analysis_refined` tree.
Every scipy default that affects a published p-value -- `zero_method="wilcox"`
(drop exact-zero paired differences before ranking), `correction=False` (no
continuity correction), `alternative="two-sided"` -- is named explicitly here
rather than left implicit, since the manuscript's numbers depend on them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats

from .stats_types import Estimate


@dataclass(frozen=True)
class TestResult:
    """A hypothesis-test statistic and its p-value.

    `n` is the effective sample size the test actually used. For
    `wilcoxon_signed_rank` with the default `zero_method="wilcox"`, this excludes
    pairs with an exact-zero difference, since those pairs carry no rank
    information; every other test in this module counts every retained
    observation.
    """

    statistic: float
    pvalue: float
    n: int

    def as_dict(self) -> dict[str, float | int]:
        return {"statistic": self.statistic, "pvalue": self.pvalue, "n": self.n}


def wilcoxon_signed_rank(
    x: Sequence[float] | np.ndarray,
    y: Sequence[float] | np.ndarray | None = None,
    *,
    zero_method: str = "wilcox",
    correction: bool = False,
    alternative: str = "two-sided",
) -> TestResult:
    """Run the paired Wilcoxon signed-rank test.

    `x` holds the paired differences directly when `y` is `None`; otherwise the
    test runs on `x - y`, pair by pair, after dropping any pair where either side
    is missing. The keyword defaults match the manuscript's own analysis
    (`plot_fig_5.1_time_to_plan.py`, `compute_table_data.py`): drop exact-zero
    differences before ranking, apply no continuity correction, and test two-sided.
    Ties in `abs(difference)` share the average rank, scipy's own convention.

    Does not special-case an all-zero difference under `zero_method="wilcox"`:
    with nothing left to rank, scipy itself returns a degenerate result (in the
    pinned scipy 1.17.1, `statistic=0.0, pvalue=1.0` with a `RuntimeWarning`) and
    this wrapper passes it through unchanged rather than silently reinterpreting it.
    """
    diff = _clean_array(x) if y is None else _paired_diff(x, y)
    result = stats.wilcoxon(
        diff, zero_method=zero_method, correction=correction, alternative=alternative
    )
    n = int(np.count_nonzero(diff != 0)) if zero_method == "wilcox" else len(diff)
    return TestResult(statistic=float(result.statistic), pvalue=float(result.pvalue), n=n)


def hodges_lehmann_paired(
    x: Sequence[float] | np.ndarray,
    y: Sequence[float] | np.ndarray | None = None,
    *,
    confidence: float = 0.95,
) -> Estimate:
    """Return the Hodges-Lehmann pseudomedian of a paired difference and its CI.

    The point estimate is the median of the Walsh averages -- `(d_i + d_j) / 2` for
    every `i <= j`, including each difference paired with itself -- the location
    estimator associated with the Wilcoxon signed-rank test (Hodges & Lehmann,
    1963). Unlike `wilcoxon_signed_rank`, this does not drop zero differences:
    every retained pair, including an exact tie, is a legitimate Walsh average.

    The confidence interval is distribution-free, not a bootstrap: it takes the
    `K`-th smallest and `K`-th largest order statistics of the sorted Walsh
    averages, where `K` comes from the normal approximation to the null
    distribution of the Wilcoxon signed-rank statistic (Hollander & Wolfe,
    *Nonparametric Statistical Methods*, ch. 3). This ports the exact procedure
    behind `c4_hl_ci` in `compute_table_data.py` -- the manuscript's primary
    timing interval (4.78 min, 95% CI 2.26-7.90).

    Returns `nan` bounds when `n` is too small for `K` to land inside the sorted
    Walsh averages -- the interval is not estimable at the requested confidence.
    """
    diff = _clean_array(x) if y is None else _paired_diff(x, y)
    n = len(diff)
    if n == 0:
        return Estimate(np.nan, np.nan, np.nan, 0)

    walsh_sorted = np.sort(np.add.outer(diff, diff)[np.triu_indices(n)] / 2.0)
    point = float(np.median(walsh_sorted))
    if n < 2:
        return Estimate(point, np.nan, np.nan, n)

    z = stats.norm.ppf(1 - (1 - confidence) / 2)
    m = len(walsh_sorted)
    k = int(np.floor(n * (n + 1) / 4 - z * np.sqrt(n * (n + 1) * (2 * n + 1) / 24)))
    lo_index, hi_index = k, m - k - 1
    if k < 0 or lo_index > hi_index or hi_index >= m:
        return Estimate(point, np.nan, np.nan, n)
    return Estimate(point, float(walsh_sorted[lo_index]), float(walsh_sorted[hi_index]), n)


def mann_whitney_u(
    x: Sequence[float] | np.ndarray,
    y: Sequence[float] | np.ndarray,
    *,
    alternative: str = "two-sided",
    method: str = "auto",
) -> TestResult:
    """Run the Mann-Whitney U test for two independent samples.

    Drops missing values from each sample independently -- unlike the paired
    tests, there is no pairing to preserve across `x` and `y`. `method="auto"`
    (scipy's default) uses the exact null distribution when there are no ties and
    both samples are small, and falls back to the normal approximation otherwise;
    any tie always forces the normal approximation, scipy's own rule.
    """
    x_arr, y_arr = _clean_array(x), _clean_array(y)
    result = stats.mannwhitneyu(x_arr, y_arr, alternative=alternative, method=method)
    return TestResult(
        statistic=float(result.statistic), pvalue=float(result.pvalue), n=len(x_arr) + len(y_arr)
    )


def spearman_correlation(
    x: Sequence[float] | np.ndarray,
    y: Sequence[float] | np.ndarray,
) -> TestResult:
    """Return the Spearman rank correlation between two paired variables.

    Drops any pair where either value is missing before ranking. `statistic`
    holds the correlation coefficient `rho`, not a test statistic in the usual
    sense -- named `statistic` for symmetry with the other `TestResult`s here.
    """
    x_arr, y_arr = _paired_arrays(x, y)
    result = stats.spearmanr(x_arr, y_arr)
    return TestResult(statistic=float(result.statistic), pvalue=float(result.pvalue), n=len(x_arr))


def paired_t_test(
    x: Sequence[float] | np.ndarray,
    y: Sequence[float] | np.ndarray,
) -> TestResult:
    """Run the paired-sample t-test on `x - y`.

    Reported alongside the Wilcoxon signed-rank test as a corroborating
    parametric value; it is never the manuscript's primary timing estimate.
    """
    x_arr, y_arr = _paired_arrays(x, y)
    result = stats.ttest_rel(x_arr, y_arr)
    return TestResult(statistic=float(result.statistic), pvalue=float(result.pvalue), n=len(x_arr))


def welch_t_test(
    x: Sequence[float] | np.ndarray,
    y: Sequence[float] | np.ndarray,
) -> TestResult:
    """Run Welch's t-test for two independent samples with unequal variances.

    Always sets `equal_var=False` -- the manuscript never assumes the two arms
    share a variance.
    """
    x_arr, y_arr = _clean_array(x), _clean_array(y)
    result = stats.ttest_ind(x_arr, y_arr, equal_var=False)
    return TestResult(
        statistic=float(result.statistic), pvalue=float(result.pvalue), n=len(x_arr) + len(y_arr)
    )


def _paired_arrays(
    x: Sequence[float] | np.ndarray, y: Sequence[float] | np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Align two sequences by position and drop any pair where either is missing."""
    frame = pd.DataFrame(
        {"x": np.asarray(x, dtype=float), "y": np.asarray(y, dtype=float)}
    ).dropna()
    return frame["x"].to_numpy(), frame["y"].to_numpy()


def _paired_diff(x: Sequence[float] | np.ndarray, y: Sequence[float] | np.ndarray) -> np.ndarray:
    """Return `x - y`, pair by pair, after dropping pairs with a missing value."""
    x_arr, y_arr = _paired_arrays(x, y)
    return x_arr - y_arr


def _clean_array(values: Sequence[float] | np.ndarray) -> np.ndarray:
    """Drop missing entries from a single sequence."""
    array = np.asarray(values, dtype=float)
    return array[~np.isnan(array)]
