"""Schemas for rater support diagnostics."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from study_app.schemas_shared import APIModel


class SyncIssueReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diagnostic_id: str | None = Field(default=None, min_length=1, max_length=128)
    case_id: str | None = Field(default=None, max_length=32)
    task_id: str | None = Field(default=None, max_length=32)
    task_work_artifact_id: UUID | None = None
    sync_status: str | None = Field(default=None, max_length=128)
    connectivity: dict[str, Any] = Field(default_factory=dict)
    pending_work: dict[str, Any] = Field(default_factory=dict)
    timer_queue: dict[str, Any] = Field(default_factory=dict)
    terminal_command_journal: dict[str, Any] = Field(default_factory=dict)
    edit_lease: dict[str, Any] = Field(default_factory=dict)
    browser: dict[str, Any] = Field(default_factory=dict)
    message: str | None = Field(default=None, max_length=1000)


class SyncIssueReportResponse(APIModel):
    diagnostic_id: str
    sent: bool = True


class LocalDiscardDiagnosticRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diagnostic_id: str | None = Field(default=None, min_length=1, max_length=128)
    case_id: str | None = Field(default=None, max_length=32)
    task_id: str | None = Field(default=None, max_length=32)
    task_work_artifact_id: UUID | None = None
    connectivity: dict[str, Any] = Field(default_factory=dict)
    pending_work: dict[str, Any] = Field(default_factory=dict)
    timer_queue: dict[str, Any] = Field(default_factory=dict)
    terminal_command_journal: dict[str, Any] = Field(default_factory=dict)
    edit_lease: dict[str, Any] = Field(default_factory=dict)
    browser: dict[str, Any] = Field(default_factory=dict)
    discarded_work: dict[str, Any] = Field(default_factory=dict)


class LocalDiscardDiagnosticResponse(APIModel):
    diagnostic_id: str
    recorded: bool = True


__all__ = [
    "LocalDiscardDiagnosticRequest",
    "LocalDiscardDiagnosticResponse",
    "SyncIssueReportRequest",
    "SyncIssueReportResponse",
]
