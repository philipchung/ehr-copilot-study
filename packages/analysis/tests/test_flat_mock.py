"""Check public fixtures without any study files."""

import json

import pyarrow.parquet as pq
import pytest
from analysis.flat import mock
from analysis.flat.access import Study
from analysis.flat.schema import ARROW, validate


def test_mock_is_repeatable_and_separate(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    mock.generate(first)
    mock.generate(second)
    for path in first.rglob("*"):
        if path.is_file():
            assert path.read_bytes() == (second / path.relative_to(first)).read_bytes()
    table = first / "study_table/study_table.parquet"
    data = pq.read_table(table)
    assert data.schema.equals(ARROW)
    counts = validate(data.to_pylist())["counts"]
    assert (counts["cases"], counts["selected"], counts["excluded"], counts["rows"]) == (
        252,
        60,
        23,
        6144,
    )
    study = Study.load(table, synthetic=True)
    assert len(study.reviews()) == 345
    assert set(json.loads((first / "asa_order_private.json").read_text())) == {
        r["case_id"] for r in study.cases(analyzed_only=True)
    }
    with pytest.raises(ValueError, match="Synthetic mode mismatch"):
        Study.load(table, study=True)
    with pytest.raises(FileExistsError):
        mock.generate(first)
    other = tmp_path / "unmarked.parquet"
    pq.write_table(data.replace_schema_metadata(None), other)
    with pytest.raises(ValueError, match="Synthetic mode mismatch"):
        Study.load(other, synthetic=True)
