from __future__ import annotations

import os
from pathlib import Path

WORKSPACE_ROOT_ENV = "EHR_COPILOT_STUDY_ROOT"
ANES_MATCHING_RUN_ROOT_ENV = "EHR_COPILOT_STUDY_ANES_MATCHING_RUN_ROOT"
WORKSPACE_MARKERS = ("uv.lock", ".git")


def _resolve_env_path(raw_path: str) -> Path:
    return Path(raw_path).expanduser().resolve()


def workspace_root() -> Path:
    override = os.environ.get(WORKSPACE_ROOT_ENV)
    if override:
        return _resolve_env_path(override)

    current = Path(__file__).resolve()
    for parent in current.parents:
        if any((parent / marker).exists() for marker in WORKSPACE_MARKERS):
            return parent

    raise FileNotFoundError(
        "Could not determine workspace root from installed package location. "
        f"Set {WORKSPACE_ROOT_ENV} to override."
    )


def anes_matching_run_root() -> Path:
    override = os.environ.get(ANES_MATCHING_RUN_ROOT_ENV)
    if override:
        return _resolve_env_path(override)

    return workspace_root() / ".local" / "simulation"


__all__ = [
    "ANES_MATCHING_RUN_ROOT_ENV",
    "WORKSPACE_ROOT_ENV",
    "anes_matching_run_root",
    "workspace_root",
]
