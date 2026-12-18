from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
import simulation._cache_utils as cu


def _write_lock(path: Path, *, host: str, pid: int, owner_token: str = "owner") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "host": host,
                "pid": pid,
                "owner_token": owner_token,
                "created_at": time.time(),
            }
        ),
        encoding="utf-8",
    )


def test_dead_same_host_lock_is_reclaimed_immediately(tmp_path: Path) -> None:
    lock_path = tmp_path / "cache.lock"
    _write_lock(lock_path, host=cu._current_host_id(), pid=999999)

    assert cu._clear_stale_lock(lock_path) is True
    assert not lock_path.exists()


def test_foreign_host_lock_is_not_immediately_reclaimed(tmp_path: Path) -> None:
    lock_path = tmp_path / "cache.lock"
    _write_lock(lock_path, host="foreign-host", pid=999999)

    assert cu._clear_stale_lock(lock_path) is False
    assert lock_path.exists()


def test_fresh_malformed_lock_is_not_immediately_reclaimed(tmp_path: Path) -> None:
    lock_path = tmp_path / "cache.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text("not-json", encoding="utf-8")

    assert cu._clear_stale_lock(lock_path) is False
    assert lock_path.exists()


def test_old_malformed_lock_is_reclaimed(tmp_path: Path) -> None:
    lock_path = tmp_path / "cache.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text("not-json", encoding="utf-8")
    stale_time = time.time() - cu.LOCK_MINIMUM_RECLAIM_AGE_SECONDS - 1
    lock_path.touch()
    lock_path.chmod(0o644)
    import os

    os.utime(lock_path, (stale_time, stale_time))

    assert cu._clear_stale_lock(lock_path) is True
    assert not lock_path.exists()


def test_live_owner_lock_is_not_reclaimed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lock_path = tmp_path / "cache.lock"
    _write_lock(lock_path, host=cu._current_host_id(), pid=1234)
    monkeypatch.setattr(cu, "_is_process_alive", lambda pid: True)

    assert cu._clear_stale_lock(lock_path) is False
    assert lock_path.exists()


def test_cache_lock_only_unlinks_its_own_owner_token(tmp_path: Path) -> None:
    lock_path = tmp_path / "cache.lock"
    lock = cu.cache_lock(lock_path)
    lock.__enter__()
    replacement = {
        "host": cu._current_host_id(),
        "pid": 111111,
        "owner_token": "replacement-owner",
        "created_at": time.time(),
    }
    lock_path.write_text(json.dumps(replacement), encoding="utf-8")

    lock.__exit__(None, None, None)

    assert json.loads(lock_path.read_text(encoding="utf-8"))["owner_token"] == "replacement-owner"
