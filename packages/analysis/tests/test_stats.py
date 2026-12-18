from __future__ import annotations

import math

import pandas as pd
from analysis.stats import (
    bootstrap_estimate,
    cohen_kappa,
    gwet_ac1,
    icc_two_way_random_absolute,
    negative_agreement,
    percent_agreement,
    positive_agreement,
    wilson_ci,
)


def test_percent_agreement_and_kappa_perfect_agreement() -> None:
    left = ["Helpful", "Harmful", "Not Helpful"]
    right = ["Helpful", "Harmful", "Not Helpful"]

    assert percent_agreement(left, right) == 1.0
    assert cohen_kappa(left, right) == 1.0
    assert gwet_ac1(left, right) == 1.0


def test_cohen_kappa_known_binary_example() -> None:
    left = [True, True, True, False, False, False]
    right = [True, True, False, False, False, True]

    assert math.isclose(percent_agreement(left, right), 4 / 6)
    assert math.isclose(cohen_kappa(left, right), 1 / 3)


def test_positive_and_negative_agreement_separate_sparse_categories() -> None:
    left = [True, True, False, False, False, False]
    right = [True, False, True, False, False, False]

    assert math.isclose(positive_agreement(left, right), 0.5)
    assert math.isclose(negative_agreement(left, right), 0.75)


def test_icc_two_way_random_absolute_perfect_agreement() -> None:
    values = pd.DataFrame({"rater_b": [1, 2, 3, 4], "rater_c": [1, 2, 3, 4]})

    assert math.isclose(icc_two_way_random_absolute(values), 1.0)


def test_bootstrap_estimate_returns_point_and_ci() -> None:
    frame = pd.DataFrame({"value": [1, 2, 3, 4]})

    estimate = bootstrap_estimate(
        frame,
        lambda sample: sample["value"].mean(),
        n_bootstrap=100,
        random_seed=42,
    )

    assert estimate.n == 4
    assert estimate.estimate == 2.5
    assert estimate.ci_low < estimate.estimate < estimate.ci_high


def test_wilson_ci_bounds_are_probabilities() -> None:
    low, high = wilson_ci(successes=0, total=2)

    assert 0 <= low <= high <= 1
