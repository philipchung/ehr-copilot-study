"""Grade distributions, separating responses from distinct cases."""

import pandas as pd

from ..schema import ROLES
from .common import ALTERED, ANY_PLAN, PLANS, UTILITY, grades, matches


def panels(study):
    frames = {}
    for role, letter in zip(ROLES[:3], "abc", strict=True):
        cases = study.responses(role)
        rows = []
        for label in (*UTILITY, *PLANS, ALTERED, ANY_PLAN):
            selected = [r for items in cases.values() for r in items if matches(r, label)]
            applicable = sum(r["harm_severity"] is not None for r in selected)
            rows.append(
                dict(
                    role=letter.upper(),
                    group=label,
                    response_unit="section" if label in UTILITY[:2] else "case",
                    cohort_cases=len(cases),
                    label_responses=len(selected),
                    label_cases=len({r["case_id"] for r in selected}),
                    grade_applicable_responses=applicable,
                    **grades(selected),
                    grade_not_applicable_responses=len(selected) - applicable,
                )
            )
        frames["ED_Fig_3_grades_" + letter] = pd.DataFrame(rows)
    return frames
