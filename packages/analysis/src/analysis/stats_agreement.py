"""Inter-rater agreement statistics: weighted Cohen's kappa and Fleiss' kappa.

This module adds the kappa variants the manuscript's primary statistics need
that `stats.py` does not provide: linear- and quadratic-weighted Cohen's
kappa over an explicit ordinal scale, an off-scale sentinel weighting for a
non-response category, and Fleiss' kappa for three or more raters.

The weighted-kappa implementation and the sentinel convention port the
semantics of `compute_asa_agreement_literature.py` from `analysis_refined`
(the ChatEHR-vs-chart-review ASA-PS reliability analysis). Every weighted
kappa without a sentinel is cross-checked against
`sklearn.metrics.cohen_kappa_score` in the test suite; the sentinel variants
cannot be cross-checked that way, because sklearn derives weights from label
position and has no concept of an off-scale category, so their weight matrix
is asserted directly instead.
"""

from __future__ import annotations

from collections.abc import Hashable, Sequence

import numpy as np

from .stats_types import Ratings


def weight_matrix(
    labels: Sequence[Hashable],
    weights: str | None = None,
    sentinel_label: Hashable | None = None,
) -> np.ndarray:
    """Build the disagreement-weight matrix for weighted Cohen's kappa.

    `labels` fixes the ordinal scale, in order. `weights` selects `None`
    (unweighted: every disagreement costs 1), `"linear"` (`|i-j|`, scaled by
    the maximum), or `"quadratic"` (`(i-j)**2`, scaled by the maximum). Each
    weighting is returned already scaled so its maximum entry is 1.0.

    `sentinel_label`, when given, marks an off-scale category — for example,
    "the system gave no answer" — that is not a point on the ordinal scale.
    It must be the last entry in `labels`, so the ordinal distances among the
    real labels are computed on a contiguous block that the sentinel's
    presence does not perturb. Every pair that touches the sentinel gets the
    maximum penalty, 1.0, in every weighting scheme, except the sentinel
    paired with itself, which is 0.0 (agreement with itself).

    Without a sentinel label, an off-scale category would sort at some
    ordinal position and be scored as a fixed number of steps from its
    neighbors — an arbitrary and usually far too lenient penalty that also
    depends on where the category happens to sort.
    """
    labels = list(labels)
    if sentinel_label is not None and labels[-1] != sentinel_label:
        raise ValueError("sentinel_label must be the last entry in `labels`")

    n_ordinal = len(labels) - 1 if sentinel_label is not None else len(labels)
    index = np.arange(n_ordinal)
    distance = np.abs(index[:, None] - index[None, :])
    if weights is None:
        ordinal_block = (distance > 0).astype(float)
    elif weights == "linear":
        ordinal_block = distance / distance.max()
    elif weights == "quadratic":
        ordinal_block = (distance.astype(float) ** 2) / (distance.max() ** 2)
    else:
        raise ValueError(f"weights must be None, 'linear', or 'quadratic'; got {weights!r}")

    if sentinel_label is None:
        return ordinal_block

    full = np.ones((len(labels), len(labels)))
    full[:n_ordinal, :n_ordinal] = ordinal_block
    full[n_ordinal, n_ordinal] = 0.0
    return full


def weighted_cohen_kappa(
    left: Ratings,
    right: Ratings,
    labels: Sequence[Hashable],
    weights: str | None = None,
    sentinel_label: Hashable | None = None,
) -> float:
    """Cohen's kappa between two raters over an explicit, ordered category set.

    `labels` fixes both the category set scored and its order; kappa depends
    on this choice, so the caller states it rather than it being inferred
    from the data. `weights` and `sentinel_label` have the same meaning as in
    `weight_matrix`. Returns `nan` when the expected disagreement is zero
    (kappa is undefined), which can happen on a degenerate bootstrap
    resample.
    """
    # dtype=object preserves each label's native type (e.g. int alongside the
    # string sentinel); a plain np.asarray would upcast a mixed-type sequence
    # to a common dtype and silently break the lookup against `labels`.
    left_array, right_array = np.asarray(left, dtype=object), np.asarray(right, dtype=object)
    if left_array.shape != right_array.shape:
        raise ValueError("left and right must have the same length")
    n = len(left_array)
    if n == 0:
        return np.nan

    position = {label: index for index, label in enumerate(labels)}
    n_labels = len(labels)
    observed = np.zeros((n_labels, n_labels))
    for a, b in zip(left_array, right_array, strict=True):
        observed[position[a], position[b]] += 1
    proportions = observed / n
    row_marginal = proportions.sum(axis=1)
    col_marginal = proportions.sum(axis=0)
    expected = np.outer(row_marginal, col_marginal)

    weights_used = weight_matrix(labels, weights, sentinel_label)
    denominator = (weights_used * expected).sum()
    if denominator == 0:
        return np.nan
    return float(1.0 - (weights_used * proportions).sum() / denominator)


def ratings_to_counts(
    ratings: Sequence[Ratings] | np.ndarray,
    labels: Sequence[Hashable] | None = None,
) -> np.ndarray:
    """Convert raw item-by-rater ratings into a Fleiss'-kappa counts table.

    `ratings` holds one row per item and one column per rater; each cell is
    the category that rater assigned to that item. Returns an
    `(n_items, n_labels)` array of counts, columns ordered as `labels` (or as
    the sorted set of observed labels, when `labels` is not given).
    """
    rows = [list(row) for row in ratings]
    if labels is None:
        labels = sorted({value for row in rows for value in row}, key=str)
    labels = list(labels)
    position = {label: index for index, label in enumerate(labels)}
    counts = np.zeros((len(rows), len(labels)), dtype=float)
    for row_index, row in enumerate(rows):
        for value in row:
            counts[row_index, position[value]] += 1
    return counts


def fleiss_kappa(table: np.ndarray) -> float:
    """Fleiss' kappa for three or more raters over a fixed category set.

    `table` holds one row per item and one column per category; each cell
    counts how many raters assigned that category to that item (build it
    with `ratings_to_counts` from raw per-rater labels, if needed). Every row
    must sum to the same number of raters. Returns `nan` when the raters
    agree completely at the observed base rates (the denominator is zero),
    which is degenerate rather than perfect agreement.

    Reference: Fleiss, J.L. (1971). "Measuring nominal scale agreement among
    many raters." Psychological Bulletin, 76(5), 378-382.
    """
    counts = np.asarray(table, dtype=float)
    n_items, _n_categories = counts.shape
    raters_per_item = counts.sum(axis=1)
    n_raters = raters_per_item.max()
    if not np.allclose(raters_per_item, n_raters):
        raise ValueError("every item must be rated by the same number of raters")

    category_share = counts.sum(axis=0) / (n_items * n_raters)
    item_agreement = (np.square(counts).sum(axis=1) - n_raters) / (n_raters * (n_raters - 1))
    mean_agreement = item_agreement.mean()
    expected_agreement = np.square(category_share).sum()

    denominator = 1 - expected_agreement
    if np.isclose(denominator, 0):
        return np.nan
    return float((mean_agreement - expected_agreement) / denominator)
