"""Reviewer 1 section distributions, with totals for the extended heatmaps."""

from ..schema import QUESTIONS
from .common import grades, imported


def panels(study):
    cases = study.responses("reviewer_1")
    frames = {}
    for label, letter, extended in [("Helpful", "e", "a"), ("Harmful", "f", "b")]:
        items = [r for rows in cases.values() for r in rows if r["response"] == label]
        rows = []
        for section in QUESTIONS[:15] + ["All sections"]:
            all_sections = section == "All sections"
            selected = items if all_sections else [r for r in items if r["question"] == section]
            counts = grades(selected)
            mild = len(selected) - counts["severity_0"]
            rows.append(
                dict(
                    section=section,
                    label=label,
                    cohort_cases=len(cases),
                    label_count=len(selected),
                    label_percent_cases=None if all_sections else 100 * len(selected) / len(cases),
                    **counts,
                    severity_ge_1=mild,
                    severity_ge_2=mild - counts["severity_1"],
                )
            )
        full = imported(rows)
        frames["Figure_2_" + letter] = full.iloc[:-1].copy()
        frames["ED_Fig_4_section_grades_" + extended] = full
    return frames
