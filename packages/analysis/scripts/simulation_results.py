"""Rebuild the simulation tables and the simulation environments figure.

Reads the published weight search summary in `simulation_results/`. These inputs
are simulated settings and scores only, so this needs no study data.
"""

import argparse
import csv
import json
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
RESULTS = ROOT / "simulation_results"
DEFAULTS = ROOT / "packages/study_app/src/study_app/study_algorithm_defaults.py"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=False)

    from analysis.flat.results import simulation
    from analysis.publication.natmed import supplement
    from analysis.publication.natmed.__main__ import source_data

    search = json.loads((RESULTS / "simulation_search.json").read_bytes())
    labels = json.loads((RESULTS / "simulation_table_labels.json").read_bytes())
    tables, _ = simulation.tables(search, DEFAULTS.read_text(), labels)
    for number, rows in tables.items():
        with (out / f"Supplementary_Table_{number}.csv").open("x", newline="") as dst:
            csv.writer(dst).writerows(rows)
    inputs = SimpleNamespace(simulation=simulation.environments(search))
    fig, panels = supplement.simulation(inputs)
    name = "Supp_simulation_environments"
    source_data(out / name, panels)
    fig.savefig(out / f"{name}.pdf", dpi=300, metadata={"CreationDate": None})
    fig.savefig(out / f"{name}.png", dpi=450)


if __name__ == "__main__":
    main()
