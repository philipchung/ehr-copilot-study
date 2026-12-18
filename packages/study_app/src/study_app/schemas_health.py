"""Health and readiness API schemas."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import Field

from study_app.schemas_shared import APIModel


class ReadinessStatus(StrEnum):
    OK = "ok"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


class DatabaseReadinessCheck(APIModel):
    status: ReadinessStatus
    latency_ms: float = Field(ge=0)


class WorkflowWritesReadinessCheck(APIModel):
    status: ReadinessStatus


class ReadinessChecks(APIModel):
    database: DatabaseReadinessCheck


class ReadinessResponse(APIModel):
    status: ReadinessStatus
    checked_at: datetime
    checks: ReadinessChecks
    workflow_writes: WorkflowWritesReadinessCheck


__all__ = [
    "DatabaseReadinessCheck",
    "ReadinessChecks",
    "ReadinessResponse",
    "ReadinessStatus",
    "WorkflowWritesReadinessCheck",
]
