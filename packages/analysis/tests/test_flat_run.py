"""Isolation and output ownership checks without private study inputs."""

import pytest
from analysis.flat import run


def test_refuse_existing_output_before_reading_inputs(tmp_path):
    existing = tmp_path / "figures"
    existing.mkdir()
    marker = existing / "Figure_1.png"
    marker.write_bytes(b"original")
    with pytest.raises(FileExistsError):
        run.run(tmp_path / "unavailable.parquet", existing)
    assert marker.read_bytes() == b"original"
