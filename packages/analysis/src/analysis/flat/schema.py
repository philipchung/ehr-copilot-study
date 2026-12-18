"""Shared validation for real and synthetic study tables. Never echo field values."""

import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow as pa

from .stats import retained_cases

SPEC = json.loads(Path(__file__).with_name("study_table.schema.json").read_text())
COLUMNS = SPEC["columns"]
TYPES = {
    "bool": pa.bool_(),
    "int": pa.int32(),
    "float": pa.float64(),
    "string": pa.string(),
    "codes": pa.string(),
}
ARROW = pa.schema([pa.field(k, TYPES[v["type"]], v["nullable"]) for k, v in COLUMNS.items()])
ROLES = COLUMNS["rater_role"]["values"]
QUESTIONS = COLUMNS["question"]["values"]
BLOCK = re.compile(r"@|\d{7,}|\d{1,4}[-/]\d{1,2}[-/]\d{1,4}|\b(?:mrn|dob|username|email)\b", re.I)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def field_ok(value, spec):
    if value is None:
        return spec["nullable"]
    kind = spec["type"]
    if kind in ("string", "codes"):
        if not isinstance(value, str) or BLOCK.search(value):
            return False
        if "pattern" in spec:
            return re.fullmatch(spec["pattern"], value) is not None
        parts = value.split("|") if kind == "codes" else [value]
        return parts == sorted(set(parts)) and set(parts) <= set(spec["values"])
    if kind == "bool":
        return type(value) is bool
    return (
        type(value) is (int if kind == "int" else float)
        and math.isfinite(value)
        and spec["minimum"] <= value <= spec.get("maximum", math.inf)
    )


def check_rating(r):
    order = r["question_order"]
    if order is None:
        require(
            all(r[k] is None for k, v in COLUMNS.items() if v["level"] == "question"),
            "Nonempty question on unreviewed assignment",
        )
        return
    kind = 0 if order <= 15 else order - 15
    allowed = COLUMNS["response"]["values"]
    response = r["response"]
    require(
        r["question"] == QUESTIONS[order - 1]
        and r["question_type"] == ["section", "near_miss", "plan_impact"][kind]
        and response in [allowed[:3], allowed[3:5], allowed[5:]][kind],
        "Invalid question or response",
    )
    graded = response not in {"No", "No Impact", "Not Helpful"}
    for k in ("harm_severity", "operational_consequence"):
        require((r[k] is not None) == graded, "Grade applicability")
    error = r["error_type"]
    require(
        (error is not None) == (r["rater_role"] == "reviewer_1" and response == "Harmful"),
        "Error category applicability",
    )
    incorrect = error == "Incorrect or unsupported content"
    require(
        (incorrect or r["error_subtype"] is None)
        and (error == "Omission" or r["omission_domain"] is None),
        "Invalid category detail",
    )
    for k, applies in [
        ("lookback_attributed", error == "Omission"),
        ("assessment_disagreement", incorrect),
        ("excessive_or_irrelevant_detail", error == "Presentation or interpretation concern"),
    ]:
        require((r[k] is not None) == applies, "Incorrect classification flag")


def validate(rows, *, study=False):
    """Validate structural invariants. Only private builds require the observed outcomes."""
    require(len(rows) == 6144 and not any(BLOCK.search(k) for k in COLUMNS), "Schema or row count")
    grouped = defaultdict(list)
    common = {level: {} for level in ("case", "assignment", "clinician")}
    keys = {level: [k for k, v in COLUMNS.items() if v["level"] == level] for level in common}
    rare = defaultdict(set)
    for r in rows:
        require(r.keys() == COLUMNS.keys(), "Unexpected column set")
        c, role = r["case_id"], r["rater_role"]
        for k, spec in COLUMNS.items():
            require(field_ok(r[k], spec), "Invalid field: " + k)
            if "values" in spec and r[k] is not None:
                for tag in r[k].split("|"):
                    rare[k, tag].add(c)
        check_rating(r)
        for level, key in [
            ("case", c),
            ("assignment", (c, role)),
            ("clinician", r["clinician_id"]),
        ]:
            values = tuple(r[k] for k in keys[level])
            require(common[level].setdefault(key, values) == values, "Inconsistent " + level)
        grouped[c, role].append(r)
    cases = common["case"]
    require(
        set(cases) == {f"C{i:03d}" for i in range(1, 253)}
        and set(common["clinician"]) == {f"R{i:02d}" for i in range(1, 30)},
        "Identifier coverage",
    )
    counts = Counter()
    diffs = {}
    for c in cases:
        require((c, ROLES[0]) in grouped, "Missing case clinician")
        case = grouped[c, ROLES[0]][0]
        valid, sub = case["analyzed"], case["in_subset"]
        require((case["exclusion_reason"] is None) == valid, "Exclusion status")
        roles = ROLES if sub else ROLES[:2]
        require(all((c, x) in grouped for x in roles), "Missing role")
        counts.update(dict(analyzed=int(valid), selected=int(sub), paired=int(valid and sub)))
        for role in roles:
            review = grouped[c, role]
            rated = valid and (role == ROLES[1] or (sub and role in (ROLES[0], ROLES[2])))
            require(
                Counter(r["question_order"] for r in review)
                == Counter(range(1, 18) if rated else [None]),
                "Missing or duplicate question",
            )
            counts["reviews"] += int(rated)
            r = review[0]
            require(
                (r["planning_minutes"] is not None) == (sub and role in (ROLES[0], ROLES[3])),
                "Timing availability",
            )
            require(
                (r["additional_manual_review"] is not None) == (role == ROLES[3]), "Review flag"
            )
            require(
                bool(r["additional_manual_review_reason"])
                == bool(r["additional_manual_review"] and r["timing_pair_retained"]),
                "Review reason",
            )
        if valid and sub:
            diffs[c] = round(
                60 * (case["planning_minutes"] - grouped[c, ROLES[3]][0]["planning_minutes"])
            )
    kept = retained_cases(diffs)
    for c in cases:
        require(
            grouped[c, ROLES[0]][0]["timing_pair_retained"] is (c in kept if c in diffs else None),
            "Tukey retention",
        )
    require(
        (len(grouped), counts["analyzed"], counts["selected"], counts["paired"], counts["reviews"])
        == (624, 229, 60, 58, 345),
        "Population mismatch",
    )
    primary = [r for r in rows if r["rater_role"] == ROLES[1] and r["question"]]
    totals = Counter(r["response"] for r in primary)
    counts.update(
        dict(
            cases=len(cases),
            excluded=len(cases) - counts["analyzed"],
            clinicians=len(common["clinician"]),
            rows=len(rows),
            assignments=len(grouped),
            ratings=counts["reviews"] * 17,
            assignment_only=len(grouped) - counts["reviews"],
            timing_retained=len(kept),
            sections=sum(r["question_type"] == "section" for r in primary),
            helpful=totals["Helpful"],
            harmful=totals["Harmful"],
            near_miss=totals["Yes"],
            plan_altered=totals["Changed Plan"] + totals["Refined Plan"],
            errors=sum(r["error_type"] is not None for r in primary),
        )
    )
    for label in ("Helpful", "Harmful"):
        counts[label.lower() + "_cases"] = len(
            {r["case_id"] for r in primary if r["response"] == label}
        )
    if study:
        require(
            Counter(r["error_type"] for r in primary if r["error_type"])
            == dict(zip(COLUMNS["error_type"]["values"], [42, 21, 12, 10, 4], strict=True)),
            "Category totals",
        )
        require(
            sum(r["error_subtype"] is not None for r in primary) == 2
            and sum(bool(r["lookback_attributed"]) for r in primary) == 13
            and sum(bool(r["assessment_disagreement"]) for r in primary) == 6
            and sum(bool(r["excessive_or_irrelevant_detail"]) for r in primary) == 14,
            "Classification flags",
        )
        expected = dict(
            sections=3435,
            helpful=1124,
            harmful=89,
            helpful_cases=208,
            harmful_cases=57,
            near_miss=74,
            plan_altered=74,
            errors=89,
            timing_retained=50,
        )
        require(all(counts[k] == v for k, v in expected.items()), "Study outcome mismatch")
    return {
        "counts": dict(counts),
        "small_categories": [[k, v, len(cs)] for (k, v), cs in sorted(rare.items()) if len(cs) < 5],
    }
