"""Request-scoped planner state and response assembly helpers."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlmodel import Session
from study_app.models import (
    BlockPlanningAcceptedVersion,
    BlockPlanningDraft,
    BlockPreviewSnapshot,
    StudyBlock,
    User,
)
from study_app.schemas_admin import (
    AssignmentPreviewDraftSummary,
    AssignmentPreviewResponse,
    BlockPlanningAcceptedVersionSummary,
    BlockPreviewResponse,
    TaskWorkspacePublishPreview,
)
from study_app.schemas_operations import BlockSummary
from study_app.services.block_planner_candidates import _compute_suggested_plan
from study_app.services.block_planner_context import BlockPlannerContext
from study_app.services.block_planner_preview import _build_planner_task_rows
from study_app.services.block_planner_publish import _build_publish_preview
from study_app.services.block_planner_shared import (
    _normalize_exclusions_json,
    _normalize_planned_assignments_json,
    _normalize_planner_inputs_json,
    _response_exclusions_json,
    _stored_restriction_exclusions_json,
)


@dataclass(frozen=True)
class BlockPlannerState:
    block: StudyBlock
    block_summary: BlockSummary
    preview: BlockPreviewResponse | None
    preview_snapshot: BlockPreviewSnapshot | None
    context: BlockPlannerContext
    accepted_versions: list[BlockPlanningAcceptedVersion]
    live_version: BlockPlanningAcceptedVersion | None
    selected_accepted_version: BlockPlanningAcceptedVersion | None
    source_updated_at: datetime
    planner_fingerprint: dict[str, Any]


def _json_default(value: Any) -> str:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def working_draft_review_token(
    *,
    draft: BlockPlanningDraft,
    base_accepted_version_id: UUID | None,
    source_preview_snapshot_id: UUID | None,
    source_preview_generated_at: datetime | None,
    source_block_updated_at: datetime | None,
    generated_at: datetime,
    generated_by_user_id: UUID | None,
    exclusions_json: dict[str, dict[str, list[str]]],
    planner_inputs_json: dict[str, Any] | None,
    planned_assignments_json: dict[str, dict[str, str | None]],
) -> str:
    payload = {
        "version": 1,
        "draft_id": draft.id,
        "block_id": draft.block_id,
        "base_accepted_version_id": base_accepted_version_id,
        "source_preview_snapshot_id": source_preview_snapshot_id,
        "source_preview_generated_at": source_preview_generated_at,
        "source_block_updated_at": source_block_updated_at,
        "generated_at": generated_at,
        "generated_by_user_id": generated_by_user_id,
        "exclusions_json": _normalize_exclusions_json(exclusions_json),
        "planner_inputs_json": _normalize_planner_inputs_json(planner_inputs_json),
        "planned_assignments_json": _normalize_planned_assignments_json(planned_assignments_json),
    }
    updated_at = getattr(draft, "updated_at", None)
    if updated_at is not None:
        payload["updated_at"] = updated_at
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=_json_default)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def accepted_version_is_stale(
    state: BlockPlannerState,
    *,
    accepted_version: BlockPlanningAcceptedVersion,
) -> bool:
    planner_inputs = _normalize_planner_inputs_json(accepted_version.planner_inputs_json)
    return planner_inputs.get("planner_fingerprint", {}).get(
        "hash"
    ) != state.planner_fingerprint.get("hash")


def accepted_version_has_current_scoring_weights(
    state: BlockPlannerState,
    *,
    accepted_version: BlockPlanningAcceptedVersion,
) -> bool:
    planner_inputs = _normalize_planner_inputs_json(accepted_version.planner_inputs_json)
    current_scoring_weights = state.planner_fingerprint.get("payload", {}).get(
        "scoring_weights", {}
    )
    return planner_inputs.get("scoring_weights") == current_scoring_weights


def build_accepted_version_summary(
    session: Session,
    *,
    state: BlockPlannerState,
    accepted_version: BlockPlanningAcceptedVersion,
) -> BlockPlanningAcceptedVersionSummary:
    accepted_by = (
        session.get(User, accepted_version.accepted_by_user_id)
        if accepted_version.accepted_by_user_id
        else None
    )
    published_by = (
        session.get(User, accepted_version.published_by_user_id)
        if accepted_version.published_by_user_id
        else None
    )
    return BlockPlanningAcceptedVersionSummary(
        id=accepted_version.id,
        block_id=accepted_version.block_id,
        version_number=accepted_version.version_number,
        base_accepted_version_id=accepted_version.base_accepted_version_id,
        source_preview_snapshot_id=accepted_version.source_preview_snapshot_id,
        source_preview_generated_at=accepted_version.source_preview_generated_at,
        source_block_updated_at=accepted_version.source_block_updated_at,
        exclusions_json=_response_exclusions_json(
            _stored_restriction_exclusions_json(accepted_version.planner_inputs_json)
        ),
        planner_inputs_json=_normalize_planner_inputs_json(accepted_version.planner_inputs_json),
        planned_assignments_json=_normalize_planned_assignments_json(
            accepted_version.planned_assignments_json
        ),
        accepted_at=accepted_version.accepted_at,
        accepted_by_user_id=accepted_version.accepted_by_user_id,
        accepted_by_display_name=accepted_by.display_name if accepted_by else None,
        published_at=accepted_version.published_at,
        published_by_user_id=accepted_version.published_by_user_id,
        published_by_display_name=published_by.display_name if published_by else None,
        is_live=accepted_version.id == (state.live_version.id if state.live_version else None),
        is_stale=accepted_version_is_stale(state, accepted_version=accepted_version),
        has_current_scoring_weights=accepted_version_has_current_scoring_weights(
            state,
            accepted_version=accepted_version,
        ),
    )


def build_draft_summary_from_plan(
    session: Session,
    *,
    state: BlockPlannerState,
    draft: BlockPlanningDraft,
    base_accepted_version_id: UUID | None,
    exclusions_json: dict[str, dict[str, list[str]]],
    planned_assignments_json: dict[str, dict[str, str | None]],
    generated_at: datetime | None = None,
    generated_by_user_id: UUID | None = None,
    source_preview_snapshot_id: UUID | None = None,
    source_preview_generated_at: datetime | None = None,
    source_block_updated_at: datetime | None = None,
    planner_inputs_json: dict[str, Any] | None = None,
) -> AssignmentPreviewDraftSummary:
    generated_by = session.get(User, generated_by_user_id) if generated_by_user_id else None
    effective_source_block_updated_at = (
        source_block_updated_at if source_block_updated_at is not None else state.source_updated_at
    )
    effective_snapshot_id = (
        source_preview_snapshot_id
        if source_preview_snapshot_id is not None
        else state.preview_snapshot.id
        if state.preview_snapshot
        else None
    )
    effective_snapshot_generated_at = (
        source_preview_generated_at
        if source_preview_generated_at is not None
        else state.preview_snapshot.generated_at
        if state.preview_snapshot
        else None
    )
    return AssignmentPreviewDraftSummary(
        id=draft.id,
        block_id=draft.block_id,
        review_token=working_draft_review_token(
            draft=draft,
            base_accepted_version_id=base_accepted_version_id,
            source_preview_snapshot_id=effective_snapshot_id,
            source_preview_generated_at=effective_snapshot_generated_at,
            source_block_updated_at=effective_source_block_updated_at,
            generated_at=generated_at or draft.generated_at,
            generated_by_user_id=generated_by_user_id,
            exclusions_json=exclusions_json,
            planner_inputs_json=planner_inputs_json,
            planned_assignments_json=planned_assignments_json,
        ),
        base_accepted_version_id=base_accepted_version_id,
        source_preview_snapshot_id=effective_snapshot_id,
        source_preview_generated_at=effective_snapshot_generated_at,
        source_block_updated_at=effective_source_block_updated_at,
        generated_at=generated_at or draft.generated_at,
        generated_by_user_id=generated_by_user_id,
        generated_by_display_name=generated_by.display_name if generated_by else None,
        is_current_with_preview=(
            effective_snapshot_id == (state.preview_snapshot.id if state.preview_snapshot else None)
            and effective_snapshot_generated_at
            == (state.preview_snapshot.generated_at if state.preview_snapshot else None)
            and effective_source_block_updated_at == state.source_updated_at
            and _normalize_planner_inputs_json(planner_inputs_json)
            .get("planner_fingerprint", {})
            .get("hash")
            == state.planner_fingerprint.get("hash")
        ),
        exclusions_json=_response_exclusions_json(exclusions_json),
        planner_inputs_json=_normalize_planner_inputs_json(planner_inputs_json),
        planned_assignments_json=_normalize_planned_assignments_json(planned_assignments_json),
    )


def build_planner_response_from_plan(
    session: Session,
    *,
    state: BlockPlannerState,
    draft: BlockPlanningDraft,
    plan_exclusions_json: dict[str, dict[str, list[str]]],
    plan_assignments_json: dict[str, dict[str, str | None]],
    draft_summary: AssignmentPreviewDraftSummary | None = None,
) -> AssignmentPreviewResponse:
    exclusions_json = _normalize_exclusions_json(plan_exclusions_json)
    stored_plan = _normalize_planned_assignments_json(plan_assignments_json)
    suggested_plan, candidate_map = _compute_suggested_plan(
        session,
        block_cases=state.context.cases,
        tasks_by_case_role=state.context.tasks_by_case_role,
        assignments_by_case_role=state.context.assignments_by_case_role,
        active_assignments=state.context.active_assignments,
        exclusions_json=exclusions_json,
    )
    effective_plan = stored_plan or suggested_plan
    return AssignmentPreviewResponse(
        block=state.block_summary,
        preview=state.preview,
        draft=(
            draft_summary
            if draft_summary is not None
            else build_draft_summary_from_plan(
                session,
                state=state,
                draft=draft,
                base_accepted_version_id=draft.base_accepted_version_id,
                exclusions_json=exclusions_json,
                planned_assignments_json=effective_plan,
                generated_at=draft.generated_at,
                generated_by_user_id=draft.generated_by_user_id,
                source_preview_snapshot_id=draft.source_preview_snapshot_id,
                source_preview_generated_at=draft.source_preview_generated_at,
                source_block_updated_at=draft.source_block_updated_at,
                planner_inputs_json=draft.planner_inputs_json,
            )
        ),
        accepted_versions=[
            build_accepted_version_summary(
                session,
                state=state,
                accepted_version=version,
            )
            for version in state.accepted_versions
        ],
        selected_accepted_version=(
            build_accepted_version_summary(
                session,
                state=state,
                accepted_version=state.selected_accepted_version,
            )
            if state.selected_accepted_version is not None
            else None
        ),
        live_version=(
            build_accepted_version_summary(
                session,
                state=state,
                accepted_version=state.live_version,
            )
            if state.live_version is not None
            else None
        ),
        task_rows=_build_planner_task_rows(
            session=session,
            context=state.context,
            exclusions_json=exclusions_json,
            planned_assignments_json=effective_plan,
            candidate_map=candidate_map,
        ),
    )


def build_publish_preview_for_response(
    session: Session,
    *,
    state: BlockPlannerState,
    response: AssignmentPreviewResponse,
) -> TaskWorkspacePublishPreview | None:
    if state.selected_accepted_version is None:
        return None
    return _build_publish_preview(
        session,
        block=state.block,
        accepted_version=state.selected_accepted_version,
        response=response,
        context=state.context,
        accepted_version_is_stale=accepted_version_is_stale(
            state,
            accepted_version=state.selected_accepted_version,
        ),
        accepted_version_has_current_scoring_weights=accepted_version_has_current_scoring_weights(
            state,
            accepted_version=state.selected_accepted_version,
        ),
    )
