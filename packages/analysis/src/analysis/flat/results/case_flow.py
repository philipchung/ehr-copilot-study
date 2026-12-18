"""Cohort selection and analysis denominators."""

import pandas as pd

from ..schema import QUESTIONS


def panels(study):
    cases = study.cases()
    selected = sum(r["in_subset"] for r in cases)
    included = study.cases(analyzed_only=True)
    subset = sum(r["in_subset"] for r in included)
    other = len(included) - subset
    pairs = len(study.timing_pairs(retained_only=True))
    sections = len(QUESTIONS) - 2
    a = dict(
        accrued=len(cases),
        selected=selected,
        not_selected=len(cases) - selected,
        validity_excluded=len(cases) - len(included),
        selected_excluded=selected - subset,
        nonselected_excluded=len(cases) - selected - other,
        included=len(included),
        selected_retained=subset,
        nonselected_retained=other,
    )
    b = dict(
        included=len(included),
        selected_retained=subset,
        nonselected_retained=other,
        primary_section_responses=len(included) * sections,
        matched_sections_per_role=subset * sections,
        timing_outliers=subset - pairs,
        timing_retained=pairs,
    )
    return {"ED_Fig_1_case_flow_a": pd.DataFrame([a]), "ED_Fig_1_case_flow_b": pd.DataFrame([b])}


def claims(study, frames, reduction):
    a = frames["ED_Fig_1_case_flow_a"].iloc[0]
    b = frames["ED_Fig_1_case_flow_b"].iloc[0]
    helpful = len({r["case_id"] for r in study.ratings("reviewer_1") if r["response"] == "Helpful"})
    return {
        "M paragraph 193 number 2": [
            a.selected,
            a.accrued,
            1,
            a.validity_excluded,
            a.selected_excluded,
            a.nonselected_excluded,
            1,
            a.included,
            a.selected_retained,
            a.nonselected_retained,
            b.primary_section_responses,
            len(QUESTIONS) - 2,
            b.selected_retained,
            b.matched_sections_per_role,
        ],
        "M paragraph 22 number 1": [
            a.included,
            round(10 * helpful / a.included),
            10,
            b.timing_retained,
            reduction,
        ],
    }
