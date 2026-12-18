"""Shared coordination for Anes-A intake and block lifecycle mutations."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlmodel import Session
from study_app.db import advisory_lock, stable_advisory_lock_key

INTAKE_LIFECYCLE_LOCK_KEY = stable_advisory_lock_key("anes-a-intake-lifecycle", "global")


@contextmanager
def intake_lifecycle_lock(session: Session) -> Iterator[None]:
    """Serialize intake and lifecycle decisions, including absent current-block rows."""

    with advisory_lock(session, INTAKE_LIFECYCLE_LOCK_KEY):
        yield
