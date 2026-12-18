"""One validated entry point. Each projection keeps only fields valid at its level."""

from pathlib import Path

import pyarrow.parquet as pq

from . import ordering
from .schema import ARROW, COLUMNS, ROLES, require, validate


def _project(row, levels):
    return {name: row[name] for name, spec in COLUMNS.items() if spec["level"] in levels}


class Study:
    def __init__(self, rows, *, study=False, order=None):
        self._rows = [dict(r) for r in rows]
        self._counts = validate(self._rows, study=study)["counts"]
        cases = {r["case_id"] for r in self._rows}
        clinicians = {r["clinician_id"] for r in self._rows}
        if order is None:
            require(not study, "Study requires private order")
            order = dict(case_order=sorted(cases), clinician_order=sorted(clinicians))
        self._cases_rank, self._clinicians_rank = ordering.ranks(order, cases, clinicians)
        self._rows.sort(
            key=lambda r: (
                self._cases_rank[r["case_id"]],
                r["rater_role"],
                r["question_order"] or 0,
            )
        )
        self._cases = {}
        self._assignments = {}
        for r in self._rows:
            c = r["case_id"]
            self._cases[c] = r
            self._assignments[c, r["rater_role"]] = r

    @classmethod
    def load(cls, path: Path, *, study=False, side=None, synthetic=False):
        with path.open("rb") as src:
            table = pq.ParquetFile(src).read()
        require(table.schema.equals(ARROW), "Unexpected study schema")
        metadata = table.schema.metadata or {}
        require(
            not (study and synthetic) and (metadata.get(b"synthetic") == b"true") == synthetic,
            "Synthetic mode mismatch",
        )
        expected = metadata.get(ordering.DIGEST)
        order = None
        if study or expected is not None:
            require(expected is not None, "Study table lacks a private order checksum")
            order = ordering.read_order((side or path.parent.parent) / ordering.FILENAME, expected)
        return cls(table.to_pylist(), study=study, order=order)

    def case_blocks(self, values):
        return {self._cases_rank[k]: v for k, v in values.items()}

    def clinician_blocks(self, values):
        return {self._clinicians_rank[k]: v for k, v in values.items()}

    def cases(self, *, analyzed_only=False):
        result = [
            _project(r, {"case"})
            for r in self._cases.values()
            if not analyzed_only or r["analyzed"]
        ]
        require(len(result) == (229 if analyzed_only else 252), "Case count")
        return result

    def assignments(self):
        result = [
            _project(r, {"case", "assignment", "clinician"}) for r in self._assignments.values()
        ]
        require(len(result) == 624, "Assignment count")
        return result

    def reviews(self):
        result = [
            _project(r, {"case", "assignment", "clinician"})
            for r in self._assignments.values()
            if r["question"] is not None
        ]
        require(len(result) == 345, "Review count")
        return result

    def ratings(self, role=None):
        expected = {None: 345, ROLES[0]: 58, ROLES[1]: 229, ROLES[2]: 58, ROLES[3]: 0}
        require(role in expected, "Unknown role")
        result = [
            r.copy()
            for r in self._rows
            if r["question"] is not None and (role is None or r["rater_role"] == role)
        ]
        require(len(result) == 17 * expected[role], "Rating count")
        return result

    def harmful_ratings(self):
        result = [r for r in self.ratings("reviewer_1") if r["response"] == "Harmful"]
        require(len(result) == self._counts["errors"], "Harmful count")
        return result

    def timing_pairs(self, *, retained_only=False):
        result = []
        for r in self.cases(analyzed_only=True):
            if not r["in_subset"] or (retained_only and not r["timing_pair_retained"]):
                continue
            c = r["case_id"]
            manual = self._assignments[c, "case_clinician"]
            ai = self._assignments[c, "ai_review_clinician"]
            result.append(
                dict(
                    r,
                    manual_minutes=manual["planning_minutes"],
                    ai_minutes=ai["planning_minutes"],
                    additional_review=ai["additional_manual_review"],
                    reasons=ai["additional_manual_review_reason"],
                    manual_clinician=manual["clinician_id"],
                    ai_clinician=ai["clinician_id"],
                )
            )
        require(
            len(result) == (self._counts["timing_retained"] if retained_only else 58),
            "Timing pair count",
        )
        return result

    def responses(self, role):
        """Group validated questions by case in questionnaire order."""
        groups = {}
        for r in self.ratings(role):
            groups.setdefault(r["case_id"], []).append(r)
        return groups

    def clinicians(self):
        result = {}
        for r in self.assignments():
            result[r["clinician_id"]] = dict(
                clinician_id=r["clinician_id"], **_project(r, {"clinician"})
            )
        require(len(result) == 29, "Clinician count")
        return list(result.values())
