"""Synthetic checks of the sampling units and the v5 table projections."""

from collections import Counter

import pytest
from analysis.flat import seeds, stats
from analysis.flat.access import Study
from analysis.flat.schema import COLUMNS, QUESTIONS, ROLES


def cohort():
    # Shape-only fixture. All answers are negative, all timing pairs tie.
    for i in range(252):
        valid = i < 229
        sub = i < 58 or i in (229, 230)
        for j, role in enumerate(ROLES if sub else ROLES[:2]):
            base = dict.fromkeys(COLUMNS)
            base.update(
                case_id=f"C{i + 1:03}",
                rater_role=role,
                clinician_id=f"R{(i + j) % 29 + 1:02}",
                analyzed=valid,
                in_subset=sub,
                age_years=30.0,
                clinician_years_experience=2.0,
                clinician_board_certified=False,
                clinician_training_level="Resident",
                exclusion_reason=None if valid else COLUMNS["exclusion_reason"]["values"][0],
                timing_pair_retained=True if valid and sub else None,
                planning_minutes=1.0 if sub and j in (0, 3) else None,
                additional_manual_review=False if j == 3 else None,
            )
            for k, spec in COLUMNS.items():
                if base[k] is None and not spec["nullable"] and "values" in spec:
                    base[k] = spec["values"][0]
            if valid and (j == 1 or (sub and j in (0, 2))):
                for n, q in enumerate(QUESTIONS):
                    kind = max(0, n - 14)
                    yield dict(
                        base,
                        question=q,
                        question_order=n + 1,
                        question_type=["section", "near_miss", "plan_impact"][kind],
                        response=["Not Helpful", "No", "No Impact"][kind],
                    )
            else:
                yield base


def test_projection_levels():
    study = Study(cohort())
    assert len(study.cases()) == 252
    assert len(study.cases(analyzed_only=True)) == 229
    assert len(study.assignments()) == 624
    assert len(study.reviews()) == 345
    assert len(study.ratings()) == 5865
    assert len(study.timing_pairs()) == len(study.timing_pairs(retained_only=True)) == 58
    assert len(study.ratings("reviewer_1")) == 229 * 17
    assert not study.ratings("ai_review_clinician")
    assert not study.harmful_ratings()
    assert "question" not in study.assignments()[0]
    assert "clinician_id" not in study.cases()[0]
    assert Counter(Counter(r["case_id"] for r in study.ratings()).values()) == {51: 58, 17: 171}
    study.cases()[0]["age_years"] = 5
    assert study.cases()[0]["age_years"] == 30
    with pytest.raises(ValueError, match="Unknown role"):
        study.ratings("unknown")


def test_whole_cases_and_small_samples():
    blocks = {i: [(0, 0), (1, 0)] for i in range(5)}
    out = stats.agreement(blocks, 2, binary=True)
    assert out["exact"] == stats.Estimate(50.0, 50.0, 50.0, seeds.BOOTSTRAPS)
    assert out["positive"].value == 0
    assert out["negative"].value == pytest.approx(200 / 3)
    blocks.pop(1)
    assert stats.agreement(blocks, 2)["exact"].low is None
    assert stats.agreement({0: []}, 2)["kappa"].valid == 0


def test_asa_missing_is_not_close_to_class_six():
    blocks = {1: [(5, 6)], 2: [(0, 0)]}
    out = stats.agreement(blocks, 7, asa_order=[1, 2])
    assert out["exact"].value == out["within_one"].value == 50
    with pytest.raises(ValueError, match="once"):
        stats.agreement(blocks, 7, asa_order=[1, 1])


def test_sampling_and_zero_denominators():
    counts = {"b": (3, 3), "a": (0, 1)}
    result = stats.utility(counts)
    assert result.value == 0.75
    assert result == stats.utility(dict(reversed(list(counts.items()))))
    a, b, diff = stats.plan_association({0: (1, 1, 0, 0), 1: (0, 0, 0, 1)})
    assert diff.value == diff.low == diff.high == 1.0
    assert 0 < diff.valid < min(a.valid, b.valid) < seeds.BOOTSTRAPS
    assert stats.reviewer_difference({0: 1, 1: 0}).value == 50
    with pytest.raises(ValueError):
        stats.plan_association({0: (0, 0, 0, 1)})


def test_timing():
    assert stats.tukey_fences([0, 1, 2, 3, 4]) == (-2, 6)
    assert stats.retained_cases(dict(enumerate([-2, 1, 2, 3, 6]))) == set(range(5))
    assert stats.signed_rank(range(1, 11))["hl_saved_minutes"] == 5.5
    with pytest.raises(ValueError):
        stats.signed_rank([])


def test_ratings_pipeline_without_external_sources(monkeypatch):
    import builtins
    import io

    from analysis.flat.results import claims, panels

    rows = list(cohort())
    for row in rows:
        case = int(row["case_id"][1:])
        q = row["question_order"]
        if q is None:
            continue
        if q in (1, 2) and case % 2 == 0:
            row.update(
                response="Helpful",
                harm_severity=2 if q == 1 else 0,
                operational_consequence=0 if q == 1 else 1,
            )
        if q in (3, 4) and case % 3 == 0:
            row.update(response="Harmful", harm_severity=2, operational_consequence=1)
            if row["rater_role"] == "reviewer_1":
                row.update(error_type="Omission", lookback_attributed=False)
        if q == 16 and case % 4:
            row.update(response="Yes", harm_severity=case % 4, operational_consequence=1)
        if q == 17 and case % 5:
            row.update(response="Refined Plan", harm_severity=1, operational_consequence=0)
    study = Study(reversed(rows))

    def block_file(*args, **kwargs):
        raise AssertionError("Result computation tried to access a file")

    with monkeypatch.context() as guard:
        guard.setattr(builtins, "open", block_file)
        guard.setattr(io, "open", block_file)
        frames = panels(study)
        values = claims.ledger(
            study, frames, dict(enrolled=30, contributed=29, noncontributing=1, accrual_weeks=3)
        )
    assert len(frames) == 29
    assert len(values) == 175
    joint = frames["Figure_3_c"]
    assert joint.loc[(joint.severity == 2) & (joint.operational == 1), "count"].item() == 114
    assert frames["Figure_2_d"].iloc[0][["cases", "ratings"]].tolist() == [76, 152]
    assert frames["Figure_4_b"].iloc[:, 1:].sum(axis=1).tolist() == [57, 58, 114]
    assert frames["ED_Fig_5_bubbles_a"].cases.sum() == 229
    assert values["ED Table 4 block 5 row 11"][::2] == [19] * 5
    assert values["ED Table 1 block 1 row 4"] == [1]


def test_case_flow_reconciles_both_exclusion_paths():
    from analysis.flat.results import case_flow

    frames = case_flow.panels(Study(cohort()))
    a = frames["ED_Fig_1_case_flow_a"].iloc[0]
    b = frames["ED_Fig_1_case_flow_b"].iloc[0]
    assert (a.selected_excluded, a.nonselected_excluded) == (2, 21)
    assert b.primary_section_responses == 15 * a.included
    assert b.matched_sections_per_role == 15 * a.selected_retained
    assert b.timing_retained == 58 and b.timing_outliers == 0


def test_timing_recalculates_fences_and_keeps_reasons_with_pairs():
    from analysis.flat.results import timing

    rows = [
        dict(
            case_id=i,
            manual_minutes=m,
            ai_minutes=4,
            additional_review=i < 2,
            reasons="clinical_data_detail|case_logistics" if i == 0 else None,
            timing_pair_retained=i != 6,
        )
        for i, m in enumerate([1, 2, 5, 6, 7, 8, 100])
    ]
    frames, details = timing.analyze(rows)
    assert list(frames["Figure_5_a"].n) == [6, 4, 2]
    ranked = frames["Figure_5_b"]
    assert list(ranked.difference_minutes) == [4, 3, 2, 1, -2, -3]
    assert list(ranked.additional_review) == [False] * 4 + [True] * 2
    assert details["reasons"] == {"clinical_data_detail": 1, "case_logistics": 1}
    rows[-1]["timing_pair_retained"] = True
    with pytest.raises(ValueError, match="Timing selection"):
        timing.analyze(rows)


def test_asa_complete_case_excludes_missing_from_denominator():
    from analysis.flat.results import asa_agreement as asa

    cases = [
        dict(case_id=i, asa_class_clinician=ref, asa_class_ai=ai)
        for i, (ref, ai) in enumerate([("I", "I"), ("IV", None), ("III", "IV")])
    ]
    frames, primary = asa.analyze(cases, [2, 1, 0], [])
    scored = asa.estimates(cases, [2, 1, 0], complete_case=True)
    assert primary["Linear"]["exact"].value == pytest.approx(100 / 3)
    assert scored["Linear"]["exact"].value == 50
    assert frames["Supp_asa_agreement_a"]["No ASA"].sum() == 1
    with pytest.raises(ValueError, match="external studies"):
        asa.analyze(cases, [2, 1, 0], [{"reference_id": "current"}])
