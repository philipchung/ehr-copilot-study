from __future__ import annotations

from pathlib import Path

from utils.workspace_paths import anes_matching_run_root


def test_anes_matching_run_root_defaults_to_workspace_simulation_root(monkeypatch) -> None:
    monkeypatch.delenv("EHR_COPILOT_STUDY_ANES_MATCHING_RUN_ROOT", raising=False)

    assert anes_matching_run_root() == Path.cwd() / ".local" / "simulation"
