"""Unit tests for `analysis.stats_tests`.

Every estimator gets one test against a hand-computed or published value, with the
arithmetic shown in a comment so a reviewer can check it independently, plus a
cross-check against scipy where scipy computes the same quantity directly.

The paired-data examples use the "extra hours of sleep" dataset (Cushny, A.R. &
Peebles, A.R. (1905), "The action of optical isomers II: Hyoscines", Journal of
Physiology, 32, 501-510) -- ten patients, two soporific drugs. It is R's built-in
`sleep` dataset and Hollander & Wolfe's illustrative example for the Wilcoxon
signed-rank test (*Nonparametric Statistical Methods*, Example 3.1). All values
below are hand-transcribed literals from that century-old, public-domain dataset;
nothing here comes from this repository's own study data.
"""

from __future__ import annotations

import numpy as np
import pytest
from analysis.stats_tests import (
    hodges_lehmann_paired,
    mann_whitney_u,
    paired_t_test,
    spearman_correlation,
    welch_t_test,
    wilcoxon_signed_rank,
)
from scipy import stats as scipy_stats

# Cushny & Peebles (1905); ID 5's two drugs produced the same extra-sleep value,
# so extra2 - extra1 is exactly zero for that one patient.
_EXTRA1 = np.array([0.7, -1.6, -0.2, -1.2, -0.1, 3.4, 3.7, 0.8, 0.0, 2.0])
_EXTRA2 = np.array([1.9, 0.8, 1.1, 0.1, -0.1, 4.4, 5.5, 1.6, 4.6, 3.4])


def test_wilcoxon_signed_rank_sleep_dataset_matches_exact_theory() -> None:
    """extra2 - extra1 = [1.2, 2.4, 1.3, 1.3, 0.0, 1.0, 1.8, 0.8, 4.6, 1.4].

    With the default `zero_method="wilcox"`, patient 5's exact-zero difference is
    dropped, leaving n=9 differences, all positive. For n signed differences that
    all share one sign, every one of the 2**n equally likely sign assignments is
    at least as extreme as the observed one only if it, too, is unanimous, so the
    exact two-sided p-value has the closed form 2 * (1/2)**9 = 2/512 = 1/256.
    """
    result = wilcoxon_signed_rank(_EXTRA2, _EXTRA1)
    expected = scipy_stats.wilcoxon(_EXTRA2, _EXTRA1)

    assert result.n == 9
    assert result.statistic == pytest.approx(float(expected.statistic))
    assert result.pvalue == pytest.approx(float(expected.pvalue))
    assert result.pvalue == pytest.approx(1 / 256)


def test_wilcoxon_signed_rank_all_zero_difference_matches_scipy_degenerate_result() -> None:
    """Under `zero_method="wilcox"`, an all-zero difference drops every pair,
    leaving nothing to rank. This wrapper does not special-case that: it passes
    through whatever scipy itself returns for the degenerate case, which in the
    pinned scipy 1.17.1 is `statistic=0.0, pvalue=1.0` (with a `RuntimeWarning`
    from the normal-approximation branch dividing by a zero standard error).
    """
    x = np.array([5.0, 5.0, 5.0, 5.0])
    y = np.array([5.0, 5.0, 5.0, 5.0])

    with pytest.warns(RuntimeWarning):
        result = wilcoxon_signed_rank(x, y)

    assert result.n == 0
    assert result.statistic == pytest.approx(0.0)
    assert result.pvalue == pytest.approx(1.0)


def test_wilcoxon_signed_rank_ties_match_scipy_average_rank_convention() -> None:
    """x - y = [2, 2, -1, 3]: the first two pairs tie on |difference| = 2, so
    scipy assigns both the average of the ranks they would otherwise split. This
    wrapper is a thin pass-through, so it must reproduce scipy's tied statistic
    and p-value exactly rather than re-deriving ranks itself.
    """
    x = np.array([10.0, 12.0, 9.0, 14.0])
    y = np.array([8.0, 10.0, 10.0, 11.0])

    result = wilcoxon_signed_rank(x, y)
    expected = scipy_stats.wilcoxon(x, y)

    assert result.n == 4
    assert result.statistic == pytest.approx(float(expected.statistic))
    assert result.pvalue == pytest.approx(float(expected.pvalue))


def test_wilcoxon_signed_rank_drops_pairs_with_missing_values() -> None:
    """Only rows 0 and 1 are complete; both give a difference of +1, so n=2 and
    no zero difference is dropped on top of the missing-value drop.
    """
    x = np.array([1.0, 2.0, np.nan, 4.0])
    y = np.array([0.0, 1.0, 5.0, np.nan])

    result = wilcoxon_signed_rank(x, y)

    assert result.n == 2


def test_hodges_lehmann_point_estimate_hand_computed_small_n() -> None:
    """diff = [1, 3, 5, 9]. All C(4+1, 2) = 10 Walsh averages (i <= j):
    (1+1)/2=1, (1+3)/2=2, (1+5)/2=3, (3+3)/2=3, (3+5)/2=4, (1+9)/2=5,
    (5+5)/2=5, (3+9)/2=6, (5+9)/2=7, (9+9)/2=9.
    Sorted: 1, 2, 3, 3, 4, 5, 5, 6, 7, 9 (10 values). The median of an even count
    is the mean of the 5th and 6th order statistics: (4 + 5) / 2 = 4.5.

    n=4 is also too small for the 95% distribution-free interval to be
    estimable: K = floor(4*5/4 - 1.959964*sqrt(4*5*9/24)) = floor(5 - 5.367) =
    floor(-0.367) = -1, a negative index, so both bounds come back `nan`.
    """
    diff = np.array([1.0, 3.0, 5.0, 9.0])

    result = hodges_lehmann_paired(diff)

    assert result.n == 4
    assert result.estimate == pytest.approx(4.5)
    assert np.isnan(result.ci_low)
    assert np.isnan(result.ci_high)


def test_hodges_lehmann_paired_ci_sleep_dataset() -> None:
    """Same sleep data as the Wilcoxon tests above -- Hollander & Wolfe's
    published Example 3.1, now used for its point estimate and interval (their
    Examples 3.3-3.4). Unlike the Wilcoxon test, the Hodges-Lehmann estimator
    does not drop patient 5's exact-zero difference: all n=10 differences enter
    the n(n+1)/2 = 55 Walsh averages.

    K = floor(10*11/4 - 1.959964*sqrt(10*11*21/24))
      = floor(27.5 - 1.959964*sqrt(96.25))
      = floor(27.5 - 1.959964*9.8107)
      = floor(27.5 - 19.227)
      = floor(8.273) = 8,
    giving the 9th-smallest and 9th-largest (0-indexed 8 and 55-8-1=46) of the
    sorted Walsh averages as the 95% bounds. Direct enumeration of the 55 Walsh
    averages gives point estimate 1.30 and interval (0.90, 2.70).
    """
    result = hodges_lehmann_paired(_EXTRA2, _EXTRA1)

    assert result.n == 10
    assert result.estimate == pytest.approx(1.30)
    assert result.ci_low == pytest.approx(0.90)
    assert result.ci_high == pytest.approx(2.70)


def test_hodges_lehmann_paired_empty_input_returns_nan() -> None:
    """No data at all: every field comes back `nan`/0, matching `analysis.stats`'s
    convention for degenerate inputs (`bootstrap_estimate`, `cluster_bootstrap_estimate`).
    """
    result = hodges_lehmann_paired(np.array([]))

    assert result.n == 0
    assert np.isnan(result.estimate)
    assert np.isnan(result.ci_low)
    assert np.isnan(result.ci_high)


def test_mann_whitney_u_hand_computed_perfect_separation() -> None:
    """x = [1, 2, 3], y = [4, 5, 6]: every x-value is less than every y-value.
    Rank sum for x (combined ranks 1..6) is 1+2+3=6; U_x = R_x - n_x(n_x+1)/2 =
    6 - 3*4/2 = 0, the minimum possible U and the value scipy reports for the
    first sample. The exact two-sided p-value for this most extreme arrangement
    of 3-vs-3 is 2 / C(6,3) = 2/20 = 0.1.
    """
    x = np.array([1.0, 2.0, 3.0])
    y = np.array([4.0, 5.0, 6.0])

    result = mann_whitney_u(x, y)

    assert result.n == 6
    assert result.statistic == pytest.approx(0.0)
    assert result.pvalue == pytest.approx(0.1)


def test_mann_whitney_u_ties_use_average_rank() -> None:
    """x = [1, 2, 2, 3], y = [2, 2, 4, 5]. Combined sorted values are
    1, 2, 2, 2, 2, 3, 4, 5 (positions 1-8); the four 2's share the average of
    positions 2-5, rank 3.5. Rank sum for x = 1 + 3.5 + 3.5 + 6 = 14;
    U_x = 14 - 4*5/2 = 4.
    """
    x = np.array([1.0, 2.0, 2.0, 3.0])
    y = np.array([2.0, 2.0, 4.0, 5.0])

    result = mann_whitney_u(x, y)
    expected = scipy_stats.mannwhitneyu(x, y, alternative="two-sided")

    assert result.statistic == pytest.approx(4.0)
    assert result.statistic == pytest.approx(float(expected.statistic))
    assert result.pvalue == pytest.approx(float(expected.pvalue))


def test_spearman_correlation_hand_computed_no_ties() -> None:
    """x = [1,2,3,4,5] (already its own rank), y = [5,3,4,1,2] (a permutation of
    1..5, also its own rank). Rank differences d = [1-5, 2-3, 3-4, 4-1, 5-2] =
    [-4, -1, -1, 3, 3]; sum(d**2) = 16+1+1+9+9 = 36. With no ties, the exact
    formula applies: rho = 1 - 6*sum(d**2) / (n*(n**2-1)) = 1 - 216/120 = -0.8.
    """
    x = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    y = np.array([5.0, 3.0, 4.0, 1.0, 2.0])

    result = spearman_correlation(x, y)
    expected = scipy_stats.spearmanr(x, y)

    assert result.n == 5
    assert result.statistic == pytest.approx(-0.8)
    assert result.statistic == pytest.approx(float(expected.statistic))
    assert result.pvalue == pytest.approx(float(expected.pvalue))


def test_spearman_correlation_drops_missing_pairs() -> None:
    x = np.array([1.0, 2.0, np.nan, 4.0, 5.0])
    y = np.array([5.0, 3.0, 4.0, 1.0, 2.0])

    result = spearman_correlation(x, y)

    assert result.n == 4


def test_paired_t_test_sleep_dataset_matches_scipy() -> None:
    """Mean difference = (1.2+2.4+1.3+1.3+0.0+1.0+1.8+0.8+4.6+1.4) / 10 =
    15.8 / 10 = 1.58, the textbook mean for this dataset's paired t-test
    (t(9) = 4.06, p = 0.0028).
    """
    result = paired_t_test(_EXTRA2, _EXTRA1)
    expected = scipy_stats.ttest_rel(_EXTRA2, _EXTRA1)

    assert result.n == 10
    assert np.mean(_EXTRA2 - _EXTRA1) == pytest.approx(1.58)
    assert result.statistic == pytest.approx(4.0621, abs=1e-3)
    assert result.statistic == pytest.approx(float(expected.statistic))
    assert result.pvalue == pytest.approx(float(expected.pvalue))


def test_welch_t_test_hand_computed_unequal_variance() -> None:
    """a = [10, 12, 14]: mean 12, sample variance ((10-12)**2+0+(14-12)**2)/2 = 4.
    b = [20, 22, 24, 26]: mean 23, sample variance
    ((20-23)**2+(22-23)**2+(24-23)**2+(26-23)**2)/3 = (9+1+1+9)/3 = 20/3.
    Welch t = (12-23) / sqrt(4/3 + (20/3)/4) = -11 / sqrt(1.3333+1.6667) =
    -11 / sqrt(3.0).
    """
    a = np.array([10.0, 12.0, 14.0])
    b = np.array([20.0, 22.0, 24.0, 26.0])

    result = welch_t_test(a, b)
    expected = scipy_stats.ttest_ind(a, b, equal_var=False)

    assert result.n == 7
    assert result.statistic == pytest.approx(-11 / np.sqrt(3.0), rel=1e-6)
    assert result.statistic == pytest.approx(float(expected.statistic))
    assert result.pvalue == pytest.approx(float(expected.pvalue))
