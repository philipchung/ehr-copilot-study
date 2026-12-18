from __future__ import annotations

import math

import numpy as np
import pandas as pd
from analysis.stats_resampling import (
    N_BOOT,
    SEED,
    clinician_bootstrap_estimate,
    cluster_bootstrap_estimate,
    cluster_groups,
)


def _mean(sample: pd.DataFrame) -> float:
    return sample["value"].mean()


def test_documented_defaults() -> None:
    # These are the manuscript's fixed convention, not tunable defaults, so pin them
    # as literals rather than deriving them.
    assert N_BOOT == 5000
    assert SEED == 20260604


def test_cluster_groups_orders_by_sorted_key_not_appearance_order() -> None:
    frame = pd.DataFrame({"clinician": ["C", "A", "B", "A"], "value": [1, 2, 3, 4]})

    groups = cluster_groups(frame, "clinician")

    # Sorted key order is A, B, C, regardless of first-appearance order (C, A, B, A).
    assert [group.tolist() for group in groups] == [[1, 3], [2], [0]]


def test_cluster_groups_drops_null_cluster_keys() -> None:
    frame = pd.DataFrame({"clinician": ["A", None, "B", np.nan], "value": [1, 2, 3, 4]})

    groups = cluster_groups(frame, "clinician")

    assert [group.tolist() for group in groups] == [[0], [2]]


def test_hand_verified_small_bootstrap_example() -> None:
    # Two clinicians: A has cases valued 10 and 20; B has one case valued 100.
    # Point estimate: mean(10, 20, 100) = 130 / 3 = 43.333...
    #
    # Cluster order is sorted by key, so slot 0 = A (positions 0, 1), slot 1 = B (position 2).
    # np.random.default_rng(12345).integers(0, 2, size=2), called four times, draws (verified
    # by direct inspection of the RNG stream) the cluster-index pairs:
    #   replicate 0: [1, 0] -> rows [B, A, A] = [100, 10, 20] -> mean 130/3 = 43.333...
    #   replicate 1: [1, 0] -> same draw                       -> mean 43.333...
    #   replicate 2: [0, 1] -> rows [A, A, B] = [10, 20, 100]  -> mean 43.333...
    #   replicate 3: [1, 1] -> rows [B, B]    = [100, 100]     -> mean 100.0
    # (Replicate 3 draws cluster B twice, so B's single row is concatenated in twice: this is
    # the "a cluster can appear more than once" case, matching the ported reference exactly.)
    #
    # Sorted replicate values: [43.333..., 43.333..., 43.333..., 100.0]. numpy's default
    # linear-interpolation percentile over 4 points (fractional rank = p/100 * (n-1)):
    #   2.5th pct  -> rank 0.075, between v0 and v1 (both 43.333...)          -> 43.333...
    #   97.5th pct -> rank 2.925, 0.925 of the way from v2 (43.333...) to v3 (100.0)
    #                 = 43.333... + 0.925 * (100.0 - 43.333...) = 95.75
    frame = pd.DataFrame({"clinician": ["A", "A", "B"], "value": [10.0, 20.0, 100.0]})

    result = cluster_bootstrap_estimate(
        frame,
        cluster_col="clinician",
        estimator=_mean,
        n_bootstrap=4,
        random_seed=12345,
    )

    assert result.n == 2
    assert math.isclose(result.estimate, 130 / 3)
    assert math.isclose(result.ci_low, 130 / 3)
    assert math.isclose(result.ci_high, 95.75)


def test_deterministic_across_repeated_calls() -> None:
    frame = pd.DataFrame(
        {
            "clinician": ["A", "A", "B", "B", "C", "C"],
            "value": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
        }
    )

    first = clinician_bootstrap_estimate(
        frame, clinician_col="clinician", estimator=_mean, n_bootstrap=200, random_seed=SEED
    )
    second = clinician_bootstrap_estimate(
        frame, clinician_col="clinician", estimator=_mean, n_bootstrap=200, random_seed=SEED
    )

    assert first == second


def test_deterministic_regardless_of_row_construction_order() -> None:
    """Same clusters and rows, assembled in two different orders, must resample identically.

    This is the guard against groupby/dict/set iteration-order dependence: an implementation
    that assigns a cluster's bootstrap "slot" by first-appearance order (rather than by
    `sorted()` on the cluster key) would map RNG draw 0 to a different clinician in each of
    these two frames, silently changing the resulting interval.
    """
    records = [
        {"clinician": "C", "value": 1.0},
        {"clinician": "A", "value": 2.0},
        {"clinician": "B", "value": 3.0},
        {"clinician": "A", "value": 4.0},
        {"clinician": "C", "value": 5.0},
        {"clinician": "B", "value": 6.0},
    ]
    frame_in_order = pd.DataFrame(records)

    # Reassemble the same rows via a per-clinician grouping built in first-seen order
    # (C, A, B) and then concatenated in a different order (B, C, A).
    by_clinician: dict[str, list[dict[str, object]]] = {}
    for record in records:
        by_clinician.setdefault(str(record["clinician"]), []).append(record)
    frame_reordered = pd.DataFrame([row for key in ("B", "C", "A") for row in by_clinician[key]])

    first = cluster_bootstrap_estimate(
        frame_in_order, cluster_col="clinician", estimator=_mean, n_bootstrap=300, random_seed=SEED
    )
    second = cluster_bootstrap_estimate(
        frame_reordered,
        cluster_col="clinician",
        estimator=_mean,
        n_bootstrap=300,
        random_seed=SEED,
    )

    assert first == second


def test_clinician_clustering_gives_wider_interval_than_case_level() -> None:
    """Regression guard for the silent-narrowing risk (plan section 4).

    Six clinicians, three rating 0 and three rating 100 with no within-clinician noise, so the
    clinician explains all of the variance. Case-level resampling draws from 120 near-
    interchangeable rows and looks stable; clinician-level resampling draws from only 6
    clusters and swings widely. A port that quietly resampled cases instead of clinicians
    would produce a materially narrower interval while still looking plausible.
    """
    rows = []
    case_id = 0
    for index in range(1, 7):
        clinician = f"C{index}"
        value = 0.0 if index <= 3 else 100.0
        for _ in range(20):
            rows.append({"clinician": clinician, "case_id": case_id, "value": value})
            case_id += 1
    frame = pd.DataFrame(rows)

    clinician_result = cluster_bootstrap_estimate(
        frame, cluster_col="clinician", estimator=_mean, n_bootstrap=2000, random_seed=SEED
    )
    case_result = cluster_bootstrap_estimate(
        frame, cluster_col="case_id", estimator=_mean, n_bootstrap=2000, random_seed=SEED
    )

    assert clinician_result.estimate == case_result.estimate == 50.0
    clinician_width = clinician_result.ci_high - clinician_result.ci_low
    case_width = case_result.ci_high - case_result.ci_low
    assert clinician_width > 2 * case_width


def test_clinician_bootstrap_estimate_is_the_documented_default_wrapper() -> None:
    frame = pd.DataFrame(
        {
            "clinician": ["A", "A", "B", "B", "C", "C"],
            "value": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
        }
    )

    via_wrapper = clinician_bootstrap_estimate(
        frame, clinician_col="clinician", estimator=_mean, n_bootstrap=100, random_seed=7
    )
    via_engine = cluster_bootstrap_estimate(
        frame, cluster_col="clinician", estimator=_mean, n_bootstrap=100, random_seed=7
    )

    assert via_wrapper == via_engine


def test_empty_frame_returns_all_nan_estimate() -> None:
    frame = pd.DataFrame({"clinician": pd.Series(dtype=object), "value": pd.Series(dtype=float)})

    result = cluster_bootstrap_estimate(frame, cluster_col="clinician", estimator=_mean)

    assert math.isnan(result.estimate)
    assert math.isnan(result.ci_low)
    assert math.isnan(result.ci_high)
    assert result.n == 0


def test_single_cluster_has_point_estimate_but_no_interval() -> None:
    frame = pd.DataFrame({"clinician": ["A", "A", "A"], "value": [1.0, 2.0, 3.0]})

    result = cluster_bootstrap_estimate(
        frame, cluster_col="clinician", estimator=_mean, n_bootstrap=100, random_seed=SEED
    )

    assert result.n == 1
    assert result.estimate == 2.0
    assert math.isnan(result.ci_low)
    assert math.isnan(result.ci_high)


def test_cluster_with_a_single_row_is_resampled_normally() -> None:
    # B contributes exactly one row. It must still participate like any other cluster: it can
    # be omitted from a resample, drawn once, or drawn more than once.
    frame = pd.DataFrame(
        {
            "clinician": ["A", "A", "A", "B"],
            "value": [1.0, 2.0, 3.0, 100.0],
        }
    )

    result = cluster_bootstrap_estimate(
        frame, cluster_col="clinician", estimator=_mean, n_bootstrap=500, random_seed=SEED
    )

    assert result.n == 2
    assert math.isclose(result.estimate, frame["value"].mean())
    assert not math.isnan(result.ci_low)
    assert not math.isnan(result.ci_high)
    assert result.ci_low <= result.estimate <= result.ci_high
