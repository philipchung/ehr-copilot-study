"""Run the whole analysis on freshly generated synthetic data and check the outputs."""

import csv
import hashlib
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def guard(event, args):
    if (
        event not in {"open", "os.listdir", "os.scandir"}
        or not args
        or not isinstance(args[0], (str, bytes))
    ):
        return
    path = Path(os.fsdecode(args[0])).resolve()
    if path.is_relative_to(PRIVATE):
        raise PermissionError("Synthetic smoke test accessed local private storage")


PRIVATE = Path(__file__).resolve().parents[3] / ".local"


def check(folder):
    from analysis.flat.mock import generate
    from analysis.flat.run import run

    example = folder / "synthetic"
    out = folder / "results"
    generate(example)
    run(example / "study_table/study_table.parquet", out, synthetic=True)
    figures = out / "figures"
    manifest = json.loads((figures / "figure_manifest.json").read_text())
    assert manifest["edition"] == "synthetic" and len(manifest["figures"]) == 15
    for entry in manifest["figures"].values():
        base = figures / entry["stem"]
        assert base.with_suffix(".png").stat().st_size > 0
        if entry.get("panels"):
            assert base.with_suffix(".pdf").stat().st_size > 0
    assert len(list((figures / "source_data").glob("*.csv"))) == 45
    for name, value in manifest["sha256"].items():
        assert hashlib.sha256((figures / name).read_bytes()).hexdigest() == value
    with (out / "tables_and_text.csv").open() as f:
        assert len(list(csv.DictReader(f))) == 216
    for i in (7, 8, 9):
        assert (out / f"Supplementary_Table_{i}.csv").read_text().startswith("Synthetic")
    print("Synthetic run passed for 216 groups, 15 figures and 45 panels.")


if __name__ == "__main__":
    sys.addaudithook(guard)
    with TemporaryDirectory() as tmp:
        check(Path(tmp))
