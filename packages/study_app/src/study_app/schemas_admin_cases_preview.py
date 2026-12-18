"""Preview admin case route contracts."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from study_app.models import (
    AdminCaseActionStatus,
    BlockStatus,
    CaseStatus,
    StudyRole,
    TaskStatus,
)
from study_app.schemas_admin_workspace import (
    AdminWorkspaceCaseSortKey,
    AdminWorkspacePreviewSource,
    AdminWorkspaceSortDirection,
    AdminWorkspaceSubsetState,
    AdminWorkspaceWorkflowProgress,
)


class AdminPreviewCasesContextQuery(BaseModel):
    accepted_version_id: UUID | None = None
    plan_selection: AdminWorkspacePreviewSource | None = None


class AdminPreviewCaseListQuery(AdminPreviewCasesContextQuery):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=50)
    case_id: str | None = None
    search: str | None = None
    block_phase: BlockStatus | None = None
    admin_action: (
        AdminCaseActionStatus | Literal["action_required", "no_action", "multiple"] | None
    ) = None
    subset_state: AdminWorkspaceSubsetState | None = None
    case_status: CaseStatus | None = None
    specialty: str | None = None
    a_status: TaskStatus | Literal["unassigned", "not_applicable"] | None = None
    b_status: TaskStatus | Literal["unassigned", "not_applicable"] | None = None
    c_status: TaskStatus | Literal["unassigned", "not_applicable"] | None = None
    d_status: TaskStatus | Literal["unassigned", "not_applicable"] | None = None
    a_assignee: UUID | Literal["unassigned"] | None = None
    b_assignee: UUID | Literal["unassigned"] | None = None
    c_assignee: UUID | Literal["unassigned"] | None = None
    d_assignee: UUID | Literal["unassigned"] | None = None
    sort_key: AdminWorkspaceCaseSortKey = "procedure_date"
    sort_direction: AdminWorkspaceSortDirection = "desc"
    workflow_role: StudyRole | None = None
    workflow_progress: AdminWorkspaceWorkflowProgress | None = None


__all__ = [
    "AdminPreviewCaseListQuery",
    "AdminPreviewCasesContextQuery",
]
