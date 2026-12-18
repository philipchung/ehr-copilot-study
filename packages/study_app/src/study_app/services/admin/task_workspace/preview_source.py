"""Planner preview source selection helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlmodel import Session
from study_app.domain_errors import DomainConflictError
from study_app.models import StudyBlock
from study_app.schemas_admin import AssignmentPreviewResponse
from study_app.services.block_planner import get_block_planner, get_existing_block_planner

PreviewPlanSelection = Literal["working_draft", "latest_saved", "accepted_version"]

_VALID_PREVIEW_PLAN_SELECTIONS = {"working_draft", "latest_saved", "accepted_version"}


@dataclass(frozen=True)
class ResolvedPreviewPlanSource:
    response: AssignmentPreviewResponse
    plan_selection: PreviewPlanSelection
    accepted_version_id: UUID | None


def _normalize_preview_plan_selection(
    *,
    plan_selection: str | None,
    accepted_version_id: UUID | None,
) -> PreviewPlanSelection:
    if plan_selection is not None and plan_selection not in _VALID_PREVIEW_PLAN_SELECTIONS:
        raise DomainConflictError("Unsupported planner preview source.")
    if plan_selection == "accepted_version" and accepted_version_id is None:
        raise DomainConflictError(
            "accepted_version_id is required when plan_selection=accepted_version."
        )
    if plan_selection in {"working_draft", "latest_saved"} and accepted_version_id is not None:
        raise DomainConflictError(
            "accepted_version_id is only valid when plan_selection=accepted_version."
        )
    if plan_selection is None and accepted_version_id is not None:
        raise DomainConflictError(
            "plan_selection=accepted_version is required with accepted_version_id."
        )
    if plan_selection == "latest_saved":
        return "latest_saved"
    if plan_selection == "accepted_version":
        return "accepted_version"
    return "working_draft"


def resolve_preview_plan_source(
    session: Session,
    *,
    block: StudyBlock,
    accepted_version_id: UUID | None = None,
    plan_selection: str | None = None,
) -> ResolvedPreviewPlanSource:
    resolved_selection = _normalize_preview_plan_selection(
        plan_selection=plan_selection,
        accepted_version_id=accepted_version_id,
    )
    if resolved_selection == "working_draft":
        response = get_existing_block_planner(
            session,
            block=block,
            select_latest_accepted_version=False,
        )
        return ResolvedPreviewPlanSource(
            response=response,
            plan_selection=resolved_selection,
            accepted_version_id=None,
        )

    get_block_planner(
        session,
        block=block,
        selected_accepted_version_id=(
            accepted_version_id if resolved_selection == "accepted_version" else None
        ),
    )
    response = get_existing_block_planner(
        session,
        block=block,
        selected_accepted_version_id=(
            accepted_version_id if resolved_selection == "accepted_version" else None
        ),
        select_latest_accepted_version=True,
    )
    if resolved_selection == "latest_saved":
        if response.selected_accepted_version is None:
            raise DomainConflictError("No accepted assignment version exists for this block.")
        return ResolvedPreviewPlanSource(
            response=response,
            plan_selection=resolved_selection,
            accepted_version_id=response.selected_accepted_version.id,
        )
    if resolved_selection == "accepted_version":
        if response.selected_accepted_version is None:
            raise DomainConflictError("Accepted assignment version not found for this block.")
        return ResolvedPreviewPlanSource(
            response=response,
            plan_selection=resolved_selection,
            accepted_version_id=accepted_version_id,
        )


__all__ = [
    "PreviewPlanSelection",
    "ResolvedPreviewPlanSource",
    "resolve_preview_plan_source",
]
