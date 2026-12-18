"""Unauthenticated readiness endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from time import perf_counter

from fastapi import APIRouter, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session

from study_app.schemas_health import (
    DatabaseReadinessCheck,
    ReadinessChecks,
    ReadinessResponse,
    ReadinessStatus,
    WorkflowWritesReadinessCheck,
)

router = APIRouter(prefix="/health", tags=["health"])

DATABASE_TIMEOUT_MS = 250
DATABASE_DEGRADED_LATENCY_MS = 100


def _database_statement_timeout(session: Session) -> None:
    if session.get_bind().dialect.name == "postgresql":
        session.connection().exec_driver_sql(f"SET LOCAL statement_timeout = {DATABASE_TIMEOUT_MS}")


def _database_read_only(session: Session) -> bool:
    dialect_name = session.get_bind().dialect.name
    if dialect_name == "postgresql":
        result = session.connection().execute(text("SHOW transaction_read_only")).scalar_one()
        return str(result).lower() == "on"
    if dialect_name == "sqlite":
        result = session.connection().execute(text("PRAGMA query_only")).scalar_one()
        return str(result) == "1"
    return False


def _measure_database(session: Session) -> tuple[DatabaseReadinessCheck, bool]:
    started_at = perf_counter()
    try:
        with session.begin():
            _database_statement_timeout(session)
            session.connection().execute(text("SELECT 1")).scalar_one()
            read_only = _database_read_only(session)
    except SQLAlchemyError:
        latency_ms = round((perf_counter() - started_at) * 1000, 2)
        return (
            DatabaseReadinessCheck(
                status=ReadinessStatus.UNAVAILABLE,
                latency_ms=latency_ms,
            ),
            False,
        )

    latency_ms = round((perf_counter() - started_at) * 1000, 2)
    status = (
        ReadinessStatus.DEGRADED
        if latency_ms > DATABASE_DEGRADED_LATENCY_MS
        else ReadinessStatus.OK
    )
    return DatabaseReadinessCheck(status=status, latency_ms=latency_ms), not read_only


def _collect_readiness(session: Session) -> ReadinessResponse:
    database, workflow_writes_available = _measure_database(session)
    if database.status == ReadinessStatus.UNAVAILABLE:
        workflow_writes = WorkflowWritesReadinessCheck(status=ReadinessStatus.UNAVAILABLE)
    elif not workflow_writes_available:
        workflow_writes = WorkflowWritesReadinessCheck(status=ReadinessStatus.UNAVAILABLE)
    else:
        workflow_writes = WorkflowWritesReadinessCheck(status=ReadinessStatus.OK)

    statuses = {database.status, workflow_writes.status}
    if ReadinessStatus.UNAVAILABLE in statuses:
        overall_status = ReadinessStatus.UNAVAILABLE
    elif ReadinessStatus.DEGRADED in statuses:
        overall_status = ReadinessStatus.DEGRADED
    else:
        overall_status = ReadinessStatus.OK

    return ReadinessResponse(
        status=overall_status,
        checked_at=datetime.now(UTC),
        checks=ReadinessChecks(database=database),
        workflow_writes=workflow_writes,
    )


@router.get(
    "/readiness",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse, "description": "Readiness unavailable."}},
)
def readiness(request: Request) -> ReadinessResponse | JSONResponse:
    session_factory = request.app.state.session_factory
    with session_factory() as session:
        session.info["settings"] = request.app.state.settings
        payload = _collect_readiness(session)

    status_code = 503 if payload.status == ReadinessStatus.UNAVAILABLE else 200
    if status_code == 200:
        return payload
    return JSONResponse(
        status_code=status_code,
        content=jsonable_encoder(payload.model_dump(mode="json")),
    )
