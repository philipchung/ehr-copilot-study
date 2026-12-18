from __future__ import annotations

from simulation._runtime_fingerprint import (
    runtime_fingerprint_payload,
    sobol_runtime_fingerprint_payload,
    trajectory_runtime_fingerprint_payload,
)
from study_app.models import CaseStatus
from study_app.specialties import SURGICAL_SPECIALTY_VALUES


def _paths(payload: dict[str, object]) -> set[str]:
    return {
        str(entry["path"])
        for entry in payload["provenance_files"]  # type: ignore[index]
    }


def test_shared_cache_runtime_fingerprint_tracks_only_cache_semantics() -> None:
    payload = runtime_fingerprint_payload()

    assert payload["package_versions"] == {}
    assert _paths(payload) == {
        "packages/simulation/src/simulation/anes_matching.py",
        "packages/simulation/src/simulation/hyperparameter_search.py",
        "packages/study_app/src/study_app/services/block_planner_engine.py",
        "packages/study_app/src/study_app/services/public_ids.py",
    }


def test_sobol_runtime_fingerprint_tracks_numeric_stack_only() -> None:
    payload = sobol_runtime_fingerprint_payload()

    assert set(payload["package_versions"]) == {"numpy", "scipy"}
    assert _paths(payload) == {
        "packages/simulation/src/simulation/hyperparameter_search.py",
    }


def test_trajectory_runtime_fingerprint_tracks_only_trajectory_semantics() -> None:
    payload = trajectory_runtime_fingerprint_payload()

    assert payload["package_versions"] == {}
    assert _paths(payload) == {
        "packages/simulation/src/simulation/anes_matching.py",
    }
    assert payload["extra"] == {
        "specialty_values": list(SURGICAL_SPECIALTY_VALUES),
        "case_status_values": {
            name: member.value for name, member in CaseStatus.__members__.items()
        },
    }
