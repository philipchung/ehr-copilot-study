"""Typing helpers for SQLAlchemy/SQLModel expressions.

SQLModel class attributes are runtime SQLAlchemy descriptors, but static type
checkers often see them as the underlying Python field type. These helpers keep
the call sites explicit without scattering broad type ignores across queries.
"""

from __future__ import annotations

from typing import Any, cast


def sql_attr(value: object) -> Any:
    return cast(Any, value)
