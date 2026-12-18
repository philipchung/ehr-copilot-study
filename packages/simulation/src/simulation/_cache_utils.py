"""Cache-lock helpers for same-host local process pools.

These lock files are designed for one machine coordinating concurrent local
workers that share a filesystem. They are intentionally conservative for
foreign-host payloads and should not be treated as a distributed locking
mechanism for cross-host shared caches.
"""

from __future__ import annotations

import json
import os
import socket
import time
from pathlib import Path
from uuid import uuid4

LOCK_WAIT_SECONDS = 0.25
LOCK_TIMEOUT_SECONDS = 1800.0
LOCK_MINIMUM_RECLAIM_AGE_SECONDS = 2.0


def _current_host_id() -> str:
    return socket.gethostname()


def _lock_payload(*, owner_token: str) -> bytes:
    return json.dumps(
        {
            "host": _current_host_id(),
            "pid": os.getpid(),
            "owner_token": owner_token,
            "created_at": time.time(),
        }
    ).encode("utf-8")


def _read_lock_payload(path: Path) -> dict[str, object] | None:
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if isinstance(payload, dict):
        return payload
    return None


def _payload_pid(payload: dict[str, object] | None) -> int | None:
    if payload is None:
        return None
    pid = payload.get("pid")
    return int(pid) if isinstance(pid, int) or isinstance(pid, str) and str(pid).isdigit() else None


def _is_process_alive(pid: int | None) -> bool:
    if pid is None or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True
    return True


def _clear_stale_lock(path: Path) -> bool:
    payload = _read_lock_payload(path)
    try:
        age_seconds = time.time() - path.stat().st_mtime
    except FileNotFoundError:
        return False
    if payload is not None and payload.get("host") == _current_host_id():
        if _is_process_alive(_payload_pid(payload)):
            return False
    else:
        if age_seconds < LOCK_MINIMUM_RECLAIM_AGE_SECONDS:
            return False
        if payload is not None:
            return False
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True


def _lock_owner_token(path: Path) -> str | None:
    try:
        payload = _read_lock_payload(path)
    except OSError:
        return None
    if payload is None:
        return None
    token = payload.get("owner_token")
    return token if isinstance(token, str) else None


class cache_lock:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.fd: int | None = None
        self.owner_token = uuid4().hex

    def __enter__(self):
        deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
        self.path.parent.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(self.fd, _lock_payload(owner_token=self.owner_token))
                os.fsync(self.fd)
                return self
            except FileExistsError as err:
                # Same-host dead owners are reclaimed quickly. Foreign-host lock
                # payloads are intentionally left to the normal timeout path,
                # because this lock model is for local process pools rather
                # than distributed cache coordination.
                if _clear_stale_lock(self.path):
                    continue
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out waiting for cache lock: {self.path}") from err
                time.sleep(LOCK_WAIT_SECONDS)

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.fd is not None:
            os.close(self.fd)
        try:
            if _lock_owner_token(self.path) == self.owner_token:
                self.path.unlink()
        except FileNotFoundError:
            pass


__all__ = ["cache_lock"]
