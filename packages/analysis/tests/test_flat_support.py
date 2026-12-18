"""Small synthetic examples for the Step 6 replay."""

import numpy as np
import pytest
from analysis.flat import seeds
from analysis.flat.results import allocation, simulation


def test_joint_bound_preserves_authors_and_prevents_self_review():
    authors = np.array([0, 1, 0, 2, 3, 0, 2])
    reviewers = allocation._optimum(authors, 4)
    assert (authors != reviewers).all()
    assert len(set(zip(authors, reviewers, strict=True))) == len(authors)
    assert sorted(np.bincount(reviewers)) == [1, 2, 2, 2]
    with pytest.raises(ValueError, match="infeasible"):
        allocation._optimum(np.array([0, 0, 0, 0]), 4)


def test_random_stream_and_observed_groups(monkeypatch):
    monkeypatch.setattr(seeds, "SUBSET_DRAWS", 20)
    monkeypatch.setattr(seeds, "ASSIGNMENT_DRAWS", 10)
    authors = np.array([0, 1, 2, 3] * 2)
    selected = np.arange(8) < 4

    def replay():
        rng = seeds.ALLOCATION.rng()
        a = allocation._selection(np.array([0, 0, 0, 1, 0, 1, 1, 1]), selected, 2, rng)
        b = allocation._assignments(authors, (authors + 1) % 4, 4, rng)
        return a, b

    a, b = replay()
    assert (a, b) == replay()
    assert a[1]["imbalance_percent"]["mean"] == 25
    assert a[3]["specialty_counts"]["mean"] == [2, 2]
    assert b[1]["repeated_pairs"]["mean"] == 4
    assert b[0]["maximum_per_pair"]["mean"] == 1
    with pytest.raises(ValueError, match="Self review"):
        allocation._assignments(authors, authors, 4, seeds.ALLOCATION.rng())


def test_reject_bad_order_and_criteria():
    class Fake:
        def cases(self):
            return [{"case_id": "x"}, {"case_id": "y"}]

        def clinicians(self):
            return [{"clinician_id": "r"}]

    with pytest.raises(ValueError, match="accrual"):
        allocation.replay(Fake(), dict(accrual=["x", "x"], roster=["r"]))
    with pytest.raises(ValueError, match="roster"):
        allocation.replay(Fake(), dict(accrual=["x", "y"], roster=["bad"]))
    with pytest.raises(ValueError, match="criteria"):
        simulation.criteria({"minimax_regret": []})
