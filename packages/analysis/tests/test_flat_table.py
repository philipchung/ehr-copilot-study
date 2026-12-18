"""Synthetic tests only. No private files or data-dependent fixtures."""

import pytest
from analysis.flat.schema import COLUMNS, check_rating, field_ok, retained_cases


def test_grade_applicability():
    row = dict.fromkeys(COLUMNS)
    row.update(question_order=16, question_type="near_miss", question="Near Miss", response="No")
    check_rating(row)
    row.update(harm_severity=0, operational_consequence=0)
    with pytest.raises(ValueError):
        check_rating(row)
    row.update(response="Yes")
    check_rating(row)
    with pytest.raises(ValueError):
        check_rating(dict(row, error_type="Other"))


def test_fences_and_codes():
    assert retained_cases(dict(enumerate([0, 1, 2, 3, 100]))) == {0, 1, 2, 3}
    for val in ["example@invalid.test", "12345678", "2026-01-01", "R01", "C001 text"]:
        assert not field_ok(val, COLUMNS["case_id"])
    assert field_ok("C001", COLUMNS["case_id"])
    assert not field_ok(91.0, COLUMNS["age_years"])
    assert not field_ok(float("nan"), COLUMNS["planning_minutes"])
    assert not field_ok(True, COLUMNS["question_order"])
    assert field_ok(
        "case_logistics|clinical_data_detail", COLUMNS["additional_manual_review_reason"]
    )
