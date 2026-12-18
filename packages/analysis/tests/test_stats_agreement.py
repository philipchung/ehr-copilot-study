"""Tests for weighted Cohen's kappa, the off-scale sentinel, and Fleiss' kappa.

Every fixture here is a synthetic, hand-constructed literal. None of it comes
from study data.
"""

from __future__ import annotations

import numpy as np
import pytest
from analysis.stats_agreement import (
    fleiss_kappa,
    ratings_to_counts,
    weight_matrix,
    weighted_cohen_kappa,
)
from sklearn.metrics import cohen_kappa_score


def test_weighted_cohen_kappa_unweighted_matches_hand_computed_value() -> None:
    # 6 pairs, labels [True, False]. Confusion matrix (rows=left, cols=right):
    #   [[2, 1],   True/True=2, True/False=1
    #    [1, 2]]   False/True=1, False/False=2
    # observed agreement = 4/6; p(True) = 3/6 each rater, p(False) = 3/6 each
    # expected agreement = 0.5*0.5 + 0.5*0.5 = 0.5
    # kappa = (4/6 - 0.5) / (1 - 0.5) = (0.6667 - 0.5) / 0.5 = 1/3
    left = [True, True, True, False, False, False]
    right = [True, True, False, False, False, True]
    labels = [True, False]

    result = weighted_cohen_kappa(left, right, labels, weights=None)

    assert np.isclose(result, 1 / 3)
    assert np.isclose(
        result, cohen_kappa_score(left, right, labels=labels, weights=None), atol=1e-10
    )


def test_weighted_cohen_kappa_linear_matches_hand_computed_value() -> None:
    # left=[1,2,3,1], right=[1,2,3,3], labels=[1,2,3].
    # Confusion matrix (index 0=1, 1=2, 2=3), counts/4:
    #   proportions = [[0.25, 0, 0.25], [0, 0.25, 0], [0, 0, 0.25]]
    # row marginals = [0.5, 0.25, 0.25]; col marginals = [0.25, 0.25, 0.5]
    # expected = outer(row, col) = [[.125,.125,.25],[.0625,.0625,.125],[.0625,.0625,.125]]
    # linear weights (|i-j|/2) = [[0,.5,1],[.5,0,.5],[1,.5,0]]
    # denominator = sum(w*expected) = .0625+.25+.03125+.0625+.03125 = 0.5
    # numerator = sum(w*proportions) = w[0,2]*0.25 = 1*0.25 = 0.25
    # kappa = 1 - 0.25/0.5 = 0.5
    left = [1, 2, 3, 1]
    right = [1, 2, 3, 3]
    labels = [1, 2, 3]

    result = weighted_cohen_kappa(left, right, labels, weights="linear")

    assert np.isclose(result, 0.5)
    assert np.isclose(
        result, cohen_kappa_score(left, right, labels=labels, weights="linear"), atol=1e-10
    )


def test_weighted_cohen_kappa_quadratic_matches_hand_computed_value() -> None:
    # Same data as the linear case. Quadratic weights (|i-j|^2/4):
    #   [[0,.25,1],[.25,0,.25],[1,.25,0]]
    # denominator = sum(w*expected) = .03125+.25+.015625+.03125+.0625+.015625 = 0.40625
    # numerator = sum(w*proportions) = w[0,2]*0.25 = 1*0.25 = 0.25
    # kappa = 1 - 0.25/0.40625 = 1 - 8/13 = 5/13
    left = [1, 2, 3, 1]
    right = [1, 2, 3, 3]
    labels = [1, 2, 3]

    result = weighted_cohen_kappa(left, right, labels, weights="quadratic")

    assert np.isclose(result, 5 / 13)
    assert np.isclose(
        result, cohen_kappa_score(left, right, labels=labels, weights="quadratic"), atol=1e-10
    )


def test_weighted_cohen_kappa_undefined_when_expected_disagreement_is_zero() -> None:
    # Both raters always pick the same single label: expected disagreement is 0.
    left = right = [1, 1, 1]

    result = weighted_cohen_kappa(left, right, labels=[1], weights=None)

    assert np.isnan(result)


def test_sentinel_weight_matrix_requires_sentinel_last() -> None:
    with pytest.raises(ValueError, match="must be the last entry"):
        weight_matrix([1, "NA", 2], weights=None, sentinel_label="NA")


def test_sentinel_weight_matrix_carries_maximum_penalty() -> None:
    # sklearn cannot express an off-scale category, so this matrix -- the one
    # thing that encodes the non-response convention -- is asserted directly.
    labels = [1, 2, 3, 4, "NA"]
    n_ordinal = len(labels) - 1

    for weights in (None, "linear", "quadratic"):
        matrix = weight_matrix(labels, weights, sentinel_label="NA")
        plain = weight_matrix(labels[:n_ordinal], weights)

        assert matrix.shape == (5, 5)
        # sentinel column and row: every real label pays the maximum penalty
        assert np.all(matrix[:n_ordinal, n_ordinal] == 1.0)
        assert np.all(matrix[n_ordinal, :n_ordinal] == 1.0)
        # sentinel paired with itself: agreement, not disagreement
        assert matrix[n_ordinal, n_ordinal] == 0.0
        # the ordinal block among the real labels is unperturbed by the sentinel
        assert np.array_equal(matrix[:n_ordinal, :n_ordinal], plain)
        # and it is scaled so its own maximum is 1.0
        assert matrix[:n_ordinal, :n_ordinal].max() == 1.0


def test_sentinel_unweighted_kappa_matches_sklearn_treating_sentinel_as_nominal() -> None:
    # Unweighted kappa treats every category as nominal and every disagreement
    # as equal -- exactly the sentinel's maximum-penalty convention -- so this
    # is the one sentinel case sklearn actually can reproduce. The sentinel is
    # an int (0) rather than a string here because sklearn's cohen_kappa_score
    # rejects a label list that mixes strings and numbers.
    left = [1, 2, 3, 4, 1, 2]
    right = [1, 2, 3, 0, 1, 3]
    labels = [1, 2, 3, 4, 0]

    result = weighted_cohen_kappa(left, right, labels, weights=None, sentinel_label=0)

    assert np.isclose(
        result, cohen_kappa_score(left, right, labels=labels, weights=None), atol=1e-10
    )


def test_sentinel_penalizes_non_response_more_than_an_adjacent_class_miss() -> None:
    # A non-response must cost strictly more than an adjacent-class disagreement
    # under linear weighting -- otherwise declining to answer would be cheaper
    # than a small, defensible miss.
    reference = [1, 2, 3, 3, 1, 2]
    labels = [1, 2, 3, "NA"]

    non_response = weighted_cohen_kappa(
        reference, [1, 2, 3, "NA", 1, 2], labels, weights="linear", sentinel_label="NA"
    )
    adjacent_miss = weighted_cohen_kappa(
        reference, [1, 2, 3, 2, 1, 2], labels, weights="linear", sentinel_label="NA"
    )

    assert non_response < adjacent_miss


def test_ratings_to_counts_tallies_each_item_row() -> None:
    ratings = [
        ["H", "H", "H"],
        ["N", "N", "N"],
        ["H", "H", "N"],
    ]

    counts = ratings_to_counts(ratings, labels=["N", "H"])

    assert np.array_equal(counts, np.array([[0, 3], [3, 0], [1, 2]]))


def test_fleiss_kappa_matches_published_worked_example() -> None:
    # Fleiss, J.L. (1971). "Measuring nominal scale agreement among many
    # raters." Psychological Bulletin, 76(5), 378-382, Table 1: 10 patients,
    # 14 psychiatrists, 5 diagnostic categories. The paper reports P-bar =
    # 0.378, P-bar-e = 0.213, kappa = 0.210 (values reproduced here to 3 dp;
    # this test checks the full-precision value computed from the table).
    table = np.array(
        [
            [0, 0, 0, 0, 14],
            [0, 2, 6, 4, 2],
            [0, 0, 3, 5, 6],
            [0, 3, 9, 2, 0],
            [2, 2, 8, 1, 1],
            [7, 7, 0, 0, 0],
            [3, 2, 6, 3, 0],
            [2, 5, 3, 2, 2],
            [6, 5, 2, 1, 0],
            [0, 2, 2, 3, 7],
        ]
    )

    result = fleiss_kappa(table)

    assert np.isclose(result, 0.20993070442195522)
    assert np.isclose(result, 0.210, atol=5e-4)


def test_fleiss_kappa_three_rater_binary_agreement_hand_computed() -> None:
    # 5 items, 3 raters, categories [Not Harmful, Harmful]:
    #   item1: H,H,H -> counts [0,3]      item4: H,N,N -> counts [2,1]
    #   item2: N,N,N -> counts [3,0]      item5: H,N,H -> counts [1,2]
    #   item3: H,H,N -> counts [1,2]
    # p_N = 7/15, p_H = 8/15
    # per-item agreement P_i = (sum(n^2) - 3) / (3*2):
    #   item1: (9-3)/6=1        item4: (5-3)/6=1/3
    #   item2: (9-3)/6=1        item5: (5-3)/6=1/3
    #   item3: (5-3)/6=1/3
    # P-bar = (1+1+1/3+1/3+1/3)/5 = 3/5
    # P-bar-e = (7/15)^2 + (8/15)^2 = 113/225
    # kappa = (3/5 - 113/225) / (1 - 113/225) = 11/56
    ratings = [
        ["H", "H", "H"],
        ["N", "N", "N"],
        ["H", "H", "N"],
        ["H", "N", "N"],
        ["H", "N", "H"],
    ]

    table = ratings_to_counts(ratings, labels=["N", "H"])
    result = fleiss_kappa(table)

    assert np.isclose(result, 11 / 56)


def test_fleiss_kappa_undefined_when_expected_agreement_is_total() -> None:
    # A single category observed everywhere: expected agreement is already 1,
    # so kappa's denominator is zero and the statistic is undefined.
    table = np.array([[3, 0], [3, 0], [3, 0]], dtype=float)

    result = fleiss_kappa(table)

    assert np.isnan(result)


def test_fleiss_kappa_rejects_unequal_raters_per_item() -> None:
    table = np.array([[2, 1], [1, 1]], dtype=float)

    with pytest.raises(ValueError, match="same number of raters"):
        fleiss_kappa(table)
