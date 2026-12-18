"""Automatic runtime and provenance fingerprints for cache safety."""

from __future__ import annotations

import hashlib
import json
import sys
from functools import cache
from importlib import metadata
from pathlib import Path
from platform import python_implementation, python_version
from typing import Any

from study_app.models import CaseStatus
from study_app.specialties import SURGICAL_SPECIALTY_VALUES

SIMULATION_RUNTIME_FINGERPRINT_VERSION = "simulation-v2"
SOBOL_RUNTIME_FINGERPRINT_VERSION = "sobol-v1"
TRAJECTORY_RUNTIME_FINGERPRINT_VERSION = "trajectory-v2"

_SIMULATION_PROVENANCE_PATHS = (
    "packages/simulation/src/simulation/anes_matching.py",
    "packages/simulation/src/simulation/hyperparameter_search.py",
    "packages/study_app/src/study_app/services/block_planner_engine.py",
    "packages/study_app/src/study_app/services/public_ids.py",
)
_SOBOL_PROVENANCE_PATHS = (
    "packages/simulation/src/simulation/hyperparameter_search.py",
)
_TRAJECTORY_PROVENANCE_PATHS = (
    "packages/simulation/src/simulation/anes_matching.py",
)
_SOBOL_PACKAGE_NAMES = ("numpy", "scipy")


def _hash_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _fingerprint(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return _hash_bytes(encoded)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _python_runtime_payload() -> dict[str, str | None]:
    return {
        "implementation": python_implementation(),
        "version": python_version(),
        "cache_tag": getattr(sys.implementation, "cache_tag", None),
    }


def _provenance_files(relative_paths: tuple[str, ...]) -> list[dict[str, str | None]]:
    root = _repo_root()
    files: list[dict[str, str | None]] = []
    for relative_path in relative_paths:
        absolute_path = root / relative_path
        file_hash = (
            _hash_bytes(absolute_path.read_bytes()) if absolute_path.exists() else None
        )
        files.append({"path": relative_path, "sha256": file_hash})
    return files


def _package_versions(package_names: tuple[str, ...]) -> dict[str, str | None]:
    versions: dict[str, str | None] = {}
    for package_name in package_names:
        try:
            versions[package_name] = metadata.version(package_name)
        except metadata.PackageNotFoundError:
            versions[package_name] = None
    return versions


def _payload(
    *,
    version: str,
    provenance_paths: tuple[str, ...],
    package_names: tuple[str, ...] = (),
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = {
        "version": version,
        "python_runtime": _python_runtime_payload(),
        "provenance_files": _provenance_files(provenance_paths),
        "package_versions": _package_versions(package_names),
    }
    if extra is not None:
        payload["extra"] = extra
    return payload


@cache
def runtime_fingerprint_payload() -> dict[str, Any]:
    return _payload(
        version=SIMULATION_RUNTIME_FINGERPRINT_VERSION,
        provenance_paths=_SIMULATION_PROVENANCE_PATHS,
    )


@cache
def runtime_fingerprint() -> str:
    return _fingerprint(runtime_fingerprint_payload())


@cache
def sobol_runtime_fingerprint_payload() -> dict[str, Any]:
    return _payload(
        version=SOBOL_RUNTIME_FINGERPRINT_VERSION,
        provenance_paths=_SOBOL_PROVENANCE_PATHS,
        package_names=_SOBOL_PACKAGE_NAMES,
    )


@cache
def sobol_runtime_fingerprint() -> str:
    return _fingerprint(sobol_runtime_fingerprint_payload())


@cache
def trajectory_runtime_fingerprint_payload() -> dict[str, Any]:
    return _payload(
        version=TRAJECTORY_RUNTIME_FINGERPRINT_VERSION,
        provenance_paths=_TRAJECTORY_PROVENANCE_PATHS,
        extra={
            "specialty_values": list(SURGICAL_SPECIALTY_VALUES),
            "case_status_values": {
                name: member.value for name, member in CaseStatus.__members__.items()
            },
        },
    )


@cache
def trajectory_runtime_fingerprint() -> str:
    return _fingerprint(trajectory_runtime_fingerprint_payload())
