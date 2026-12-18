"""Shared helpers for thin route adapters."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Annotated, Literal, TypeVar

from fastapi import HTTPException, Path
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from study_app.domain_errors import (
    DomainBadRequestError,
    DomainConflictError,
    DomainError,
    DomainForbiddenError,
    DomainInvariantError,
    DomainNotFoundError,
)

TReturn = TypeVar("TReturn")

PUBLIC_ID_PATTERN = r"^[0-9A-Fa-f]{8}$"
PublicCaseIdPath = Annotated[
    str,
    Path(min_length=8, max_length=8, pattern=PUBLIC_ID_PATTERN),
]
PublicTaskIdPath = Annotated[
    str,
    Path(min_length=8, max_length=8, pattern=PUBLIC_ID_PATTERN),
]
AdminTaskKeyPath = Annotated[
    Literal[
        "anes_a_workflow",
        "anes_a_evaluation",
        "anes_b_evaluation",
        "anes_c_evaluation",
        "anes_d_evaluation",
    ],
    Path(),
]


DRAFT_UNIQUE_CONSTRAINT = "uq_task_draft_artifact_version"
TASK_EDIT_LEASE_UNIQUE_CONSTRAINT = "uq_task_work_edit_leases_task_artifact"
LEGACY_PLANNER_QUERY_PARAM_NAMES = frozenset(
    {
        "planner_snapshot",
        "snapshot_selection",
    }
)
LEGACY_PLANNER_QUERY_PARAM_PREFIXES = ("AdminPlanner", "adminPlanner")


def reject_legacy_planner_query_params(query_param_names: Iterable[str]) -> None:
    legacy_names = sorted(
        {
            name
            for name in query_param_names
            if name in LEGACY_PLANNER_QUERY_PARAM_NAMES
            or name.startswith(LEGACY_PLANNER_QUERY_PARAM_PREFIXES)
        }
    )
    if legacy_names:
        raise HTTPException(
            status_code=422,
            detail=(
                "Unsupported legacy planner query parameter(s): "
                f"{', '.join(legacy_names)}. Use plan_selection and accepted_version_id."
            ),
        )


def _is_draft_unique_integrity_error(exc: IntegrityError) -> bool:
    message = str(exc.orig).lower()
    return DRAFT_UNIQUE_CONSTRAINT in message or (
        "task_drafts" in message
        and "task_work_artifact_id" in message
        and "draft_version" in message
    )


def _is_task_edit_lease_unique_integrity_error(exc: IntegrityError) -> bool:
    message = str(exc.orig).lower()
    return TASK_EDIT_LEASE_UNIQUE_CONSTRAINT in message or (
        "task_work_edit_leases" in message
        and "task_id" in message
        and "task_work_artifact_id" in message
    )


def _raise_integrity_error_http_exception(exc: IntegrityError) -> None:
    if _is_draft_unique_integrity_error(exc):
        raise HTTPException(status_code=409, detail="Draft version conflict.") from exc
    if _is_task_edit_lease_unique_integrity_error(exc):
        raise HTTPException(
            status_code=409,
            detail="Task edit lease changed concurrently. Retry acquiring the lease.",
        ) from exc
    raise exc


def raise_domain_http_error(exc: Exception) -> None:
    if isinstance(exc, DomainNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, (DomainForbiddenError, PermissionError)):
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if isinstance(exc, DomainBadRequestError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if isinstance(exc, DomainInvariantError):
        raise HTTPException(status_code=500, detail="Internal server error") from exc
    if isinstance(exc, DomainConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    raise exc


def run_domain_action(
    session: Session,
    action: Callable[[], TReturn],
    *,
    commit: bool = False,
    refresh: object | Iterable[object] | None = None,
) -> TReturn:
    try:
        result = action()
    except (DomainError, PermissionError) as exc:
        session.rollback()
        raise_domain_http_error(exc)
    except IntegrityError as exc:
        session.rollback()
        _raise_integrity_error_http_exception(exc)

    if commit:
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            _raise_integrity_error_http_exception(exc)
        if refresh is None:
            return result
        refresh_targets = refresh if isinstance(refresh, (list, tuple, set)) else [refresh]
        for target in refresh_targets:
            session.refresh(target)

    return result
