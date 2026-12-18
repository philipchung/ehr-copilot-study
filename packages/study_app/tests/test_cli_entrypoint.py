from __future__ import annotations

import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest


def _console_script() -> Path:
    return Path(sysconfig.get_path("scripts")) / "study-app"


def test_console_script_spawn_bootstrap_skips_application_imports() -> None:
    # multiprocessing replays the console script as __mp_main__ before Uvicorn
    # can start its heartbeat thread. Application imports must wait until then.
    script = """
import runpy
import sys

runpy.run_path(sys.argv[1], run_name="__mp_main__")
assert "study_app.cli" not in sys.modules, "CLI imported during worker bootstrap"
assert "study_app.app" not in sys.modules, "Application imported during worker bootstrap"
"""
    completed = subprocess.run(
        [sys.executable, "-c", script, str(_console_script())],
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize("entrypoint", ["console", "module"])
def test_entrypoint_preserves_api_command(entrypoint: str) -> None:
    arguments = [str(_console_script())] if entrypoint == "console" else ["-m", "study_app"]
    completed = subprocess.run(
        [sys.executable, *arguments, "run-api", "--help"],
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert completed.returncode == 0, completed.stderr
    assert "--api-only" in completed.stdout
    assert "--host" in completed.stdout
    assert "--port" in completed.stdout
