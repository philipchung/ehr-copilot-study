"""Build synthetic examples from the protocol shape and invented distributions only."""

import argparse
import csv
import json
import random
from itertools import product
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .results import simulation
from .schema import ARROW, COLUMNS, QUESTIONS, ROLES, retained_cases, validate

SEED = 42


def choices(field):
    return COLUMNS[field]["values"]


def rating(rng, assignment, j, risk):
    kind = 0 if j <= 15 else j - 15
    # 15% Helpful, 20% Harmful on selected sections, 55% Near Miss and equiprobable plan labels.
    answers = choices("response")
    response = rng.choices(
        [answers[:3], answers[3:5], answers[5:]][kind],
        weights=[[15, 85 - risk, risk], [55, 45], [1] * 4][kind],
    )[0]
    row = dict(
        assignment,
        question_order=j,
        question=QUESTIONS[j - 1],
        question_type=choices("question_type")[kind],
        response=response,
    )
    if response not in ("No", "Not Helpful", "No Impact"):
        row.update(harm_severity=rng.randrange(4), operational_consequence=rng.randrange(3))
    if response == "Harmful" and row["rater_role"] == "reviewer_1":
        error = row["error_type"] = rng.choice(choices("error_type"))
        if error == "Omission":
            row.update(
                omission_domain=rng.choice(choices("omission_domain")),
                lookback_attributed=rng.random() < 0.5,
            )
        elif error == "Presentation or interpretation concern":
            row.update(excessive_or_irrelevant_detail=rng.random() < 0.5)
        elif error == "Incorrect or unsupported content":
            row.update(assessment_disagreement=rng.random() < 0.5)
            if not row["assessment_disagreement"]:
                row["error_subtype"] = "Fabricated content"
    return row


def cohort(rng):
    people = []
    for i in range(1, 30):
        level = rng.choice(choices("clinician_training_level"))
        attending = level == "Attending"
        people.append(
            dict(
                clinician_id=f"R{i:02}",
                clinician_training_level=level,
                clinician_board_certified=attending and rng.random() < 0.8,
                clinician_fellowship=(rng.random() < 0.5 if attending else None),
                clinician_years_experience=float(
                    rng.randint(1, 30) if attending else rng.randint(1, 4)
                ),
            )
        )
    ids = [f"C{i:03}" for i in range(1, 253)]
    rng.shuffle(ids)
    # The protocol fixes the first 60 as the subset here, with two exclusions.
    excluded = set(ids[:2] + ids[-21:])
    differences = {c: rng.randint(-300, 600) for c in ids[2:60]}
    for c in ids[2:6]:
        differences[c] = rng.randint(1500, 1800)
    kept = retained_cases(differences)
    rows = []
    for i, c in enumerate(ids):
        valid = c not in excluded
        sub = i < 60
        asa = rng.choice(choices("asa_class_clinician")[:4])
        case = dict.fromkeys(COLUMNS)
        case.update(
            {
                k: rng.choice(choices(k))
                for k in [
                    "specialty_category",
                    "sex",
                    "race",
                    "ethnicity",
                    "case_classification",
                    "rater_service",
                ]
            }
        )
        case.update(
            case_id=c,
            analyzed=valid,
            in_subset=sub,
            age_years=rng.uniform(20, 90),
            exclusion_reason=None if valid else choices("exclusion_reason")[0],
            asa_class_clinician=asa,
            asa_class_ai=rng.choice([asa, None, *choices("asa_class_ai")[:4]]),
            lookback_window=rng.choice(choices("lookback_window")[:3]),
            ai_output_error=rng.choice(choices("ai_output_error")) if rng.random() < 0.05 else None,
            timing_pair_retained=c in kept if sub and valid else None,
        )
        risk = [20 if rng.random() < 0.25 else 0 for _ in QUESTIONS]
        ai = rng.randint(480, 1200)
        for role, person in zip(ROLES, rng.sample(people, 4), strict=True):
            if not sub and role not in ROLES[:2]:
                continue
            row = dict(case, **person, rater_role=role)
            if sub and role == ROLES[0]:
                row["planning_minutes"] = (ai + differences.get(c, 0)) / 60
            if role == ROLES[3]:
                row.update(planning_minutes=ai / 60, additional_manual_review=rng.random() < 0.5)
                if c in kept and row["additional_manual_review"]:
                    row["additional_manual_review_reason"] = rng.choice(
                        choices("additional_manual_review_reason")
                    )
            if valid and role != ROLES[3] and (sub or role == ROLES[1]):
                rows.extend(rating(rng, row, j, risk[j - 1]) for j in range(1, 18))
            else:
                rows.append(row)
    return rows, dict(accrual=ids, roster=[p["clinician_id"] for p in people])


def search_inputs(rng):
    # Preserve the protocol grid and search stages. Invent all diagnostics and weights.
    skews = [
        dict(low_fraction=a, typical_fraction=b, prolific_fraction=c)
        for a, b, c in [(20, 60, 20), (40, 40, 20)]
    ]
    grid: dict = dict(
        raters=[20, 30, 40],
        study_weeks=[5, 10, 15],
        specialty_concentration_levels=[0.4, 0.8],
        contribution_skews=skews,
        scenario_kinds=list(simulation.SCENARIOS),
        volume_multipliers=dict(low=0.5, typical=1, prolific=1.5),
        family_count=36,
        cell_count=252,
    )
    alignments = [
        dict(
            family=dict(raters=n, weeks=w, specialty_concentration=c, contribution_skew=s),
            on_service_probability=rng.uniform(0.1, 0.8),
            volume_scale=rng.uniform(0.5, 2),
            mean_finalized_cases=rng.uniform(200, 300),
            mean_selected_cases=rng.uniform(40, 60),
            alignment_loss=rng.random(),
        )
        for n, w, c, s in product(
            grid["raters"], grid["study_weeks"], grid["specialty_concentration_levels"], skews
        )
    ]
    stages = [
        dict(
            evaluated=100,
            size=10,
            new=10 if i == 0 else 5,
            retained=0 if i == 0 else 5,
            changes=[rng.random() for _ in range(3)] if i else [],
        )
        for i in range(7)
    ]
    final = [
        dict(
            key=f"synthetic{i}",
            weights={k: round(rng.random(), 2) for k in simulation.WEIGHTS},
            regret=0.1,
            worst=i + 1,
        )
        for i in range(2)
    ]
    objectives = simulation.protocol_objectives()
    search = dict(
        grid=grid,
        alignments=alignments,
        selected=final[0],
        final=final,
        objectives=objectives,
        stages=stages,
        refinements=6,
        evaluated=700,
        frontier=2,
    )
    labels = {
        "7": [
            ["Synthetic weights"],
            ["Subset"],
            *[[k + ": example"] for k in "xyz"],
            ["Allocation"],
            *[[k + ": example"] for k in "abcd"],
        ],
        "8": [
            ["Synthetic criteria"],
            *[[k] for group in objectives.values() for k in group],
            ["End"],
        ],
        "9": [["Synthetic stages"], *[[str(i)] for i in range(7)], ["Final"]],
    }
    return search, labels


def generate(out):
    rng = random.Random(SEED)
    rows, replay = cohort(rng)
    validate(rows)
    search, labels = search_inputs(rng)
    folder = out / "study_table"
    out.mkdir(parents=True, exist_ok=False)
    folder.mkdir()
    table = pa.Table.from_pylist(rows, schema=ARROW).replace_schema_metadata(
        {b"synthetic": b"true"}
    )
    pq.write_table(table, folder / "study_table.parquet")
    with (folder / "study_table.csv").open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(COLUMNS))
        writer.writeheader()
        writer.writerows(rows)
    (folder / "study_table.schema.json").write_bytes(
        Path(__file__).with_name("study_table.schema.json").read_bytes()
    )
    (out / "enrollment_summary.csv").write_text(
        "enrolled,contributed,noncontributing,accrual_weeks\n40,29,11,20\n"
    )
    for name, value in {
        "asa_order_private": replay["accrual"][2:-21],
        "allocation_replay_private": replay,
        "simulation_search": search,
        "simulation_table_labels": labels,
    }.items():
        (out / (name + ".json")).write_text(json.dumps(value, sort_keys=True))
    weights = search["selected"]["weights"]
    defaults = [f"{name} = {weights[k]}" for k, name in simulation.WEIGHTS.items()]
    defaults.append("PRODUCTION_HYPERPARAMETER_SETTING_KEY = 'synthetic0'")
    (out / "synthetic_defaults.txt").write_text("\n".join(defaults))
    (out / "README.md").write_text("Synthetic data only. These examples are not study results.\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    generate(parser.parse_args().out)
