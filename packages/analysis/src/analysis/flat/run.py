"""Compute v5 clinical results from one validated table and explicit side inputs."""

import argparse
import csv
import json
from pathlib import Path

from ..publication.inputs import FigureInputs
from .access import Study
from .results import (
    allocation,
    asa_agreement,
    case_flow,
    claims,
    panels,
    simulation,
    timing,
    utility_strata,
)
from .schema import require

LITERATURE = Path(__file__).resolve().parents[3] / "inputs/asa_literature.csv"


DEFAULTS = (
    Path(__file__).resolve().parents[4] / "study_app/src/study_app/study_algorithm_defaults.py"
)


def calculate(table, side, *, synthetic=False):
    study = Study.load(table, study=not synthetic, side=side, synthetic=synthetic)
    with (side / "enrollment_summary.csv").open() as src:
        (summary,) = csv.DictReader(src)
    enrollment = {k: int(v) for k, v in summary.items()}
    with LITERATURE.open() as src:
        literature = list(csv.DictReader(src))
    order = json.loads((side / "asa_order_private.json").read_bytes())
    cases = study.cases(analyzed_only=True)
    asa, values = asa_agreement.analyze(cases, order, literature)
    times, details = timing.analyze(study.timing_pairs())
    strata = utility_strata.estimates(study)
    frames = panels(study, strata=strata) | times | asa | case_flow.panels(study)
    ledger = claims.ledger(study, frames, enrollment)
    ledger.update(timing.claims(frames, details))
    ledger.update(case_flow.claims(study, frames, ledger["M paragraph 54 number 1"][0]))
    ledger.update(asa_agreement.claims(asa["Supp_asa_agreement_a"], values))
    require(len(ledger) == 194 and len(frames) == 35, "Incomplete clinical results")
    search = json.loads((side / "simulation_search.json").read_bytes())
    labels = json.loads((side / "simulation_table_labels.json").read_bytes())
    defaults = side / "synthetic_defaults.txt" if synthetic else DEFAULTS
    tables, search_values = simulation.tables(search, defaults.read_text(), labels)
    replay = allocation.replay(
        study, json.loads((side / "allocation_replay_private.json").read_bytes())
    )
    ledger.update(search_values)
    ledger.update(allocation.claims(replay))
    require(len(ledger) == 216, "Incomplete simulation and allocation results")
    inputs = FigureInputs(
        frames, strata, details["plot_pairs"], simulation.environments(search), replay, synthetic
    )
    return inputs, ledger, tables


def run(table, out, side=None, slide_pdf=None, *, synthetic=False):
    out.mkdir(parents=True, exist_ok=False)
    inputs, ledger, tables = calculate(table, side or table.parent.parent, synthetic=synthetic)
    if synthetic:
        (out / "README.md").write_text("Synthetic examples only. These are not study results.\n")
    with (out / "tables_and_text.csv").open("x", newline="") as dst:
        writer = csv.writer(dst)
        writer.writerow(["location", "values"])
        for key, values in ledger.items():
            writer.writerow([key, json.dumps(values, default=lambda v: v.item(), allow_nan=False)])
    for number, rows in tables.items():
        with (out / f"Supplementary_Table_{number}.csv").open("x", newline="") as dst:
            csv.writer(dst).writerows(rows)
    from ..publication.natmed.__main__ import build

    build(inputs, out / "figures", slide_pdf)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--side-inputs", type=Path)
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--slide-pdf", type=Path)
    args = parser.parse_args()
    run(args.table, args.out, args.side_inputs, args.slide_pdf, synthetic=args.synthetic)


if __name__ == "__main__":
    main()
