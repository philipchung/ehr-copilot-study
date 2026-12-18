"""Block planner draft, recompute, and publish helpers."""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlmodel import Session
from study_app.config import Settings
from study_app.db import advisory_lock
from study_app.domain_errors import (
    DomainConflictError,
    DomainInvariantError,
    DomainNotFoundError,
)
from study_app.models import (
    BlockPlanningAcceptedVersion,
    BlockPlanningDraft,
    BlockPreviewSnapshot,
    Case,
    StudyBlock,
    StudyRole,
    SystemEventType,
)
from study_app.schemas_admin import (
    AssignmentPreviewAcceptRequest,
    AssignmentPreviewPublishResponse,
    AssignmentPreviewRecomputeRequest,
    AssignmentPreviewResetRequest,
    AssignmentPreviewResponse,
)
from study_app.schemas_operations import (
    BlockSummary,
)
from study_app.services.admin.case_action_summary import (
    BlockAdminActionSummary,
    repaired_block_case_action_summaries,
    repaired_block_case_action_summary,
)
from study_app.services.block_capabilities import resolve_block_view_capabilities
from study_app.services.block_planner_candidates import _compute_suggested_plan
from study_app.services.block_planner_context import (
    _load_block_context,
)
from study_app.services.block_planner_engine import (
    planner_scoring_weights_from_settings,
    planner_scoring_weights_json,
)
from study_app.services.block_planner_fingerprint import (
    planner_environment_fingerprint,
    planner_restriction_exclusions_json,
)
from study_app.services.block_planner_publish import (
    assignment_plan_publish_lifecycle_blocker_detail,
)
from study_app.services.block_planner_publish import (
    publish_accepted_version_result as _publish_accepted_version_result,
)
from study_app.services.block_planner_shared import (
    _normalize_planned_assignments_json,
    _normalize_planner_inputs_json,
    _planner_inputs_exclusions_json,
    _planner_inputs_from_restriction_exclusions_json,
    _stored_restriction_exclusions_json,
    block_planner_mutation_lock_key,
)
from study_app.services.block_planner_state import (
    BlockPlannerState,
    accepted_version_has_current_scoring_weights,
    accepted_version_is_stale,
    build_draft_summary_from_plan,
    build_planner_response_from_plan,
    build_publish_preview_for_response,
    working_draft_review_token,
)
from study_app.services.block_planner_validation import (
    format_planner_invariant_accept_error,
    validate_planned_assignments_invariants,
)
from study_app.services.block_planner_versions import (
    _block_live_accepted_version_from_versions,
    _draft_planner_inputs_current,
    _ensure_current_planner_draft,
    _preview_current_for_draft,
    _selected_accepted_version_from_versions,
    get_block_planning_accepted_versions,
    get_block_planning_accepted_versions_by_block_id,
    get_block_planning_draft,
    get_existing_block_planning_accepted_versions,
    get_selected_block_planning_accepted_version,
)
from study_app.services.blocks import (
    ensure_current_block_preview,
    get_block_preview,
    get_block_preview_snapshot,
    get_block_previews_by_block_id,
    planning_semantic_source_updated_at,
    planning_source_updated_at,
    refresh_block_phase_by_id,
)
from study_app.services.events import log_system_event
from study_app.services.planner_publish_plan import PlannerPublishLiveVersion
from study_app.services.study_clock import now as study_now
from study_app.services.task_restrictions import active_task_restriction_map


class _UseCurrentPreviewMetadata:
    pass


_USE_CURRENT_PREVIEW_METADATA = _UseCurrentPreviewMetadata()

_STALE_PLANNER_STATE_MESSAGE = (
    "Assignment planner state is stale. Recompute assignments before continuing."
)
_STALE_ACCEPTED_VERSION_MESSAGE = (
    "Selected accepted assignment version is stale. Recompute assignments before continuing."
)
_STALE_PREVIEW_MESSAGE = "Assignment preview is stale. Recompute assignments before continuing."


@dataclass(frozen=True)
class BlockPlannerPublishResult:
    response: AssignmentPreviewPublishResponse
    affected_block_ids: tuple[UUID, ...]


def _settings_from_session(session: Session) -> Settings:
    settings = session.info.get("settings")
    return settings if isinstance(settings, Settings) else Settings()


def _locked_block(session: Session, *, block_id: UUID) -> StudyBlock:
    flush = getattr(session, "flush", None)
    if flush is not None:
        flush()
    session.expire_all()
    locked_block = session.get(StudyBlock, block_id)
    if locked_block is None:
        raise DomainNotFoundError("Study block not found.")
    return locked_block


def _planner_scoring_weights_json_from_session(session: Session) -> dict[str, float]:
    return planner_scoring_weights_json(
        planner_scoring_weights_from_settings(_settings_from_session(session))
    )


def build_block_summary(
    session: Session,
    *,
    block: StudyBlock,
    include_admin_action_counts: bool = True,
    ensure_accepted_versions: bool = True,
) -> BlockSummary:
    preview = get_block_preview(session, block=block)
    accepted_versions = (
        get_block_planning_accepted_versions(session, block=block)
        if ensure_accepted_versions
        else get_existing_block_planning_accepted_versions(session, block=block)
    )
    live_version = _block_live_accepted_version_from_versions(accepted_versions)
    return _build_block_summary_from_state(
        session,
        block=block,
        preview=preview,
        accepted_versions=accepted_versions,
        live_version=live_version,
        include_admin_action_counts=include_admin_action_counts,
    )


def build_block_summaries(
    session: Session,
    *,
    blocks: list[StudyBlock],
    include_admin_action_counts: bool = True,
    ensure_accepted_versions: bool = True,
) -> list[BlockSummary]:
    previews_by_block_id = get_block_previews_by_block_id(session, blocks=blocks)
    accepted_versions_by_block_id = get_block_planning_accepted_versions_by_block_id(
        session,
        blocks=blocks,
        ensure_initialized=ensure_accepted_versions,
    )
    live_admin_action_summaries = (
        repaired_block_case_action_summaries(session, blocks=blocks)
        if include_admin_action_counts
        else {}
    )
    summaries: list[BlockSummary] = []
    for block in blocks:
        preview = previews_by_block_id.get(block.id)
        accepted_versions = accepted_versions_by_block_id.get(block.id, [])
        live_version = _block_live_accepted_version_from_versions(accepted_versions)
        summaries.append(
            _build_block_summary_from_state(
                session,
                block=block,
                preview=preview,
                accepted_versions=accepted_versions,
                live_version=live_version,
                include_admin_action_counts=include_admin_action_counts,
                live_admin_action_summary=live_admin_action_summaries.get(block.id),
            )
        )
    return summaries


def _planner_inputs_for_cases(
    session: Session,
    *,
    block: StudyBlock,
    cases: list[Case],
) -> dict[str, object]:
    restriction_exclusions_json = planner_restriction_exclusions_json(session, cases=cases)
    planner_inputs = _planner_inputs_from_restriction_exclusions_json(
        restriction_exclusions_json=restriction_exclusions_json,
    )
    scoring_weights_json = _planner_scoring_weights_json_from_session(session)
    planner_inputs["scoring_weights"] = scoring_weights_json
    planner_inputs["planner_fingerprint"] = planner_environment_fingerprint(
        session,
        block=block,
        cases=cases,
        source_updated_at=planning_semantic_source_updated_at(session, block=block),
        scoring_weights_json=scoring_weights_json,
        restriction_exclusions_json=restriction_exclusions_json,
    )
    return planner_inputs


def _restored_planner_inputs_for_current_restrictions(
    session: Session,
    *,
    block: StudyBlock,
    cases: list[Case],
    source_planner_inputs_json: dict | None,
) -> dict[str, object]:
    planner_inputs = _planner_inputs_for_cases(session, block=block, cases=cases)
    source_planner_inputs = _normalize_planner_inputs_json(source_planner_inputs_json)
    planner_inputs["scoring_weights"] = source_planner_inputs.get("scoring_weights", {})
    planner_inputs["planner_fingerprint"] = source_planner_inputs.get("planner_fingerprint", {})
    return planner_inputs


def _stored_planner_exclusions_json(
    *,
    draft_or_version: BlockPlanningDraft | BlockPlanningAcceptedVersion,
) -> dict[str, dict[str, list[str]]]:
    return _stored_restriction_exclusions_json(draft_or_version.planner_inputs_json)


def _build_block_summary_from_state(
    session: Session,
    *,
    block: StudyBlock,
    preview,
    accepted_versions: list[BlockPlanningAcceptedVersion],
    live_version: BlockPlanningAcceptedVersion | None,
    include_admin_action_counts: bool = True,
    live_admin_action_summary: BlockAdminActionSummary | None = None,
) -> BlockSummary:
    latest_accepted_version = accepted_versions[-1] if accepted_versions else None
    if include_admin_action_counts and live_admin_action_summary is None:
        live_admin_action_summary = repaired_block_case_action_summary(session, block=block)
    live_admin_action_counts = (
        live_admin_action_summary.counts if live_admin_action_summary is not None else None
    )
    live_admin_intervention_count = (
        live_admin_action_summary.intervention_count if live_admin_action_summary is not None else 0
    )
    view_capabilities = resolve_block_view_capabilities(
        block,
        has_published_live_version=bool(
            live_version is not None and live_version.published_at is not None
        ),
    )
    return BlockSummary(
        id=block.id,
        block_id=block.block_id,
        display_label=block.display_label,
        start_at=block.start_at,
        end_at=block.end_at,
        intake_enabled=block.intake_enabled,
        close_grace_minutes=block.close_grace_minutes,
        phase=block.phase,
        preview_generated_at=preview.generated_at if preview else None,
        preview_is_stale=preview.is_stale if preview else False,
        preview_finalized_case_count=preview.finalized_case_count if preview else 0,
        preview_unassignable_count=len(preview.unassignable_cases) if preview else 0,
        preview_warning_count=len(preview.warnings) if preview else 0,
        preview_source_block_updated_at=preview.source_block_updated_at if preview else None,
        accepted_version_count=len(accepted_versions),
        latest_accepted_at=latest_accepted_version.accepted_at if latest_accepted_version else None,
        live_version_published_at=live_version.published_at if live_version else None,
        has_unpublished_accepted_version=bool(
            latest_accepted_version is not None
            and (
                live_version is None
                or latest_accepted_version.id != live_version.id
                or latest_accepted_version.published_at is None
            )
        ),
        live_view_available=view_capabilities.live_view_available,
        draft_view_available=view_capabilities.draft_view_available,
        default_view_mode=view_capabilities.default_view_mode,
        live_admin_intervention_count=live_admin_intervention_count,
        **(
            {"live_admin_action_counts": live_admin_action_counts}
            if live_admin_action_counts is not None
            else {}
        ),
    )


def _planner_state(
    session: Session,
    *,
    block: StudyBlock,
    preview_snapshot: BlockPreviewSnapshot | None,
    selected_accepted_version_id: UUID | None,
    select_latest_accepted_version: bool = True,
    ensure_accepted_versions: bool,
    context,
) -> BlockPlannerState:
    accepted_versions = (
        get_block_planning_accepted_versions(session, block=block)
        if ensure_accepted_versions
        else get_existing_block_planning_accepted_versions(session, block=block)
    )
    live_version = _block_live_accepted_version_from_versions(accepted_versions)
    selected_accepted_version = (
        _selected_accepted_version_from_versions(
            accepted_versions,
            accepted_version_id=selected_accepted_version_id,
        )
        if selected_accepted_version_id is not None or select_latest_accepted_version
        else None
    )
    preview = get_block_preview(session, block=block)
    source_updated_at = planning_source_updated_at(session, block=block)
    semantic_source_updated_at = planning_semantic_source_updated_at(session, block=block)
    scoring_weights_json = _planner_scoring_weights_json_from_session(session)
    planner_fingerprint = planner_environment_fingerprint(
        session,
        block=block,
        cases=context.cases,
        source_updated_at=semantic_source_updated_at,
        scoring_weights_json=scoring_weights_json,
        restriction_exclusions_json=planner_restriction_exclusions_json(
            session,
            cases=context.cases,
        ),
    )
    return BlockPlannerState(
        block=block,
        block_summary=_build_block_summary_from_state(
            session,
            block=block,
            preview=preview,
            accepted_versions=accepted_versions,
            live_version=live_version,
        ),
        preview=preview,
        preview_snapshot=preview_snapshot,
        context=context,
        accepted_versions=accepted_versions,
        live_version=live_version,
        selected_accepted_version=selected_accepted_version,
        source_updated_at=source_updated_at,
        planner_fingerprint=planner_fingerprint,
    )


def _planner_response_from_state(
    session: Session,
    *,
    block: StudyBlock,
    draft: BlockPlanningDraft,
    preview_snapshot: BlockPreviewSnapshot | None,
    context,
    selected_accepted_version_id: UUID | None = None,
    select_latest_accepted_version: bool = True,
    ensure_accepted_versions: bool = True,
) -> AssignmentPreviewResponse:
    state = _planner_state(
        session,
        block=block,
        preview_snapshot=preview_snapshot,
        selected_accepted_version_id=selected_accepted_version_id,
        select_latest_accepted_version=select_latest_accepted_version,
        ensure_accepted_versions=ensure_accepted_versions,
        context=context,
    )
    response = build_planner_response_from_plan(
        session,
        state=state,
        draft=draft,
        plan_exclusions_json=_stored_planner_exclusions_json(draft_or_version=draft),
        plan_assignments_json=draft.planned_assignments_json,
    )
    response.publish_preview = build_publish_preview_for_response(
        session,
        state=state,
        response=response,
    )
    return response


def _current_restriction_exclusions_json(
    session: Session,
    *,
    cases: list[Case],
) -> dict[str, dict[str, list[str]]]:
    return planner_restriction_exclusions_json(session, cases=cases)


def _validate_planned_assignments_do_not_include_active_restricted_users(
    session: Session,
    *,
    cases: list[Case],
    planned_assignments_json: dict[str, dict[str, str | None]],
) -> None:
    restriction_map = active_task_restriction_map(
        session,
        case_ids={case.id for case in cases},
    )
    violations: list[tuple[str, str, str]] = []
    for case_id, task_map in planned_assignments_json.items():
        try:
            case_uuid = UUID(case_id)
        except ValueError:
            continue
        for task_key, planned_user_id in task_map.items():
            if planned_user_id is None:
                continue
            restricted_user_ids = {
                str(restriction.restricted_user_id)
                for restriction in restriction_map.get((case_uuid, task_key), [])
            }
            if planned_user_id in restricted_user_ids:
                violations.append((case_id, task_key, planned_user_id))
    if violations:
        formatted = ", ".join(
            f"{case_id}/{task_key}/{user_id}" for case_id, task_key, user_id in violations
        )
        raise DomainConflictError(
            "Planned assignments include active task-restricted users: " + formatted
        )


def _persist_working_draft_state(
    session: Session,
    *,
    block: StudyBlock,
    draft: BlockPlanningDraft,
    preview_snapshot: BlockPreviewSnapshot | None,
    actor_user_id: UUID | None,
    generated_at,
    base_accepted_version_id: UUID | None,
    exclusions_json: dict[str, dict[str, list[str]]],
    planner_inputs_json: dict[str, object] | None,
    planned_assignments_json: dict[str, dict[str, str | None]],
    source_preview_snapshot_id: UUID | None | _UseCurrentPreviewMetadata = (
        _USE_CURRENT_PREVIEW_METADATA
    ),
    source_preview_generated_at: datetime | None | _UseCurrentPreviewMetadata = (
        _USE_CURRENT_PREVIEW_METADATA
    ),
    source_block_updated_at: datetime | None | _UseCurrentPreviewMetadata = (
        _USE_CURRENT_PREVIEW_METADATA
    ),
) -> None:
    draft.base_accepted_version_id = base_accepted_version_id
    if isinstance(source_preview_snapshot_id, _UseCurrentPreviewMetadata):
        draft.source_preview_snapshot_id = (
            preview_snapshot.id if preview_snapshot is not None else None
        )
    else:
        draft.source_preview_snapshot_id = source_preview_snapshot_id
    if isinstance(source_preview_generated_at, _UseCurrentPreviewMetadata):
        draft.source_preview_generated_at = (
            preview_snapshot.generated_at if preview_snapshot is not None else None
        )
    else:
        draft.source_preview_generated_at = source_preview_generated_at
    if isinstance(source_block_updated_at, _UseCurrentPreviewMetadata):
        draft.source_block_updated_at = planning_source_updated_at(session, block=block)
    else:
        draft.source_block_updated_at = source_block_updated_at
    draft.exclusions_json = exclusions_json
    draft.planner_inputs_json = _normalize_planner_inputs_json(planner_inputs_json)
    draft.planned_assignments_json = planned_assignments_json
    draft.generated_at = generated_at
    draft.generated_by_user_id = actor_user_id
    draft.updated_at = generated_at
    session.add(draft)
    session.flush()


def _require_current_preview_snapshot_for_planner_mutation(
    session: Session,
    *,
    block: StudyBlock,
) -> BlockPreviewSnapshot | None:
    preview = get_block_preview(session, block=block)
    if preview is None:
        raise DomainConflictError("Assignment preview must be initialized for this block.")
    if preview.is_stale:
        raise DomainConflictError(_STALE_PREVIEW_MESSAGE)
    return get_block_preview_snapshot(session, block=block)


def _require_existing_current_planner_draft(
    session: Session,
    *,
    block: StudyBlock,
    context,
    preview_snapshot: BlockPreviewSnapshot | None,
    stale_message: str = _STALE_PLANNER_STATE_MESSAGE,
) -> BlockPlanningDraft:
    draft = get_block_planning_draft(session, block=block)
    if draft is None:
        raise DomainConflictError("Assignment preview must be initialized for this block.")
    source_updated_at = planning_source_updated_at(session, block=block)
    semantic_source_updated_at = planning_semantic_source_updated_at(session, block=block)
    if not _preview_current_for_draft(
        draft, preview_snapshot, source_updated_at
    ) or not _draft_planner_inputs_current(
        session,
        block=block,
        draft=draft,
        context=context,
        planner_source_updated_at=semantic_source_updated_at,
    ):
        raise DomainConflictError(stale_message)
    return draft


def _raise_if_accepted_version_stale(
    state: BlockPlannerState,
    *,
    accepted_version: BlockPlanningAcceptedVersion,
) -> None:
    if accepted_version_is_stale(state, accepted_version=accepted_version):
        raise DomainConflictError(_STALE_ACCEPTED_VERSION_MESSAGE)


def get_block_planner(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None = None,
    selected_accepted_version_id: UUID | None = None,
) -> AssignmentPreviewResponse:
    block_id = block.id
    with advisory_lock(session, block_planner_mutation_lock_key(block_id)):
        locked_block = _locked_block(session, block_id=block_id)
        return _get_block_planner_unlocked(
            session,
            block=locked_block,
            actor_user_id=actor_user_id,
            selected_accepted_version_id=selected_accepted_version_id,
        )


def _get_block_planner_unlocked(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None = None,
    selected_accepted_version_id: UUID | None = None,
) -> AssignmentPreviewResponse:
    ensure_current_block_preview(session, block=block, actor_user_id=actor_user_id)
    context = _load_block_context(session, block=block)
    draft, preview_snapshot = _ensure_current_planner_draft(
        session,
        block=block,
        actor_user_id=actor_user_id,
        context=context,
    )
    return _planner_response_from_state(
        session,
        block=block,
        draft=draft,
        preview_snapshot=preview_snapshot,
        context=context,
        selected_accepted_version_id=selected_accepted_version_id,
    )


def get_existing_block_planner(
    session: Session,
    *,
    block: StudyBlock,
    selected_accepted_version_id: UUID | None = None,
    select_latest_accepted_version: bool = True,
) -> AssignmentPreviewResponse:
    preview_snapshot = get_block_preview_snapshot(session, block=block)
    draft = get_block_planning_draft(session, block=block)
    if preview_snapshot is None or draft is None:
        raise DomainConflictError("Assignment preview must be initialized for this block.")
    context = _load_block_context(session, block=block)
    state = _planner_state(
        session,
        block=block,
        preview_snapshot=preview_snapshot,
        selected_accepted_version_id=selected_accepted_version_id,
        select_latest_accepted_version=select_latest_accepted_version,
        ensure_accepted_versions=False,
        context=context,
    )
    selected_accepted_version = state.selected_accepted_version
    if selected_accepted_version is not None:
        response = build_planner_response_from_plan(
            session,
            state=state,
            draft=draft,
            draft_summary=build_draft_summary_from_plan(
                session,
                state=state,
                draft=draft,
                base_accepted_version_id=draft.base_accepted_version_id,
                exclusions_json=_stored_planner_exclusions_json(draft_or_version=draft),
                planned_assignments_json=draft.planned_assignments_json,
                generated_at=draft.generated_at,
                generated_by_user_id=draft.generated_by_user_id,
                source_preview_snapshot_id=draft.source_preview_snapshot_id,
                source_preview_generated_at=draft.source_preview_generated_at,
                source_block_updated_at=draft.source_block_updated_at,
                planner_inputs_json=draft.planner_inputs_json,
            ),
            plan_exclusions_json=_stored_planner_exclusions_json(
                draft_or_version=selected_accepted_version
            ),
            plan_assignments_json=selected_accepted_version.planned_assignments_json,
        )
    else:
        response = build_planner_response_from_plan(
            session,
            state=state,
            draft=draft,
            plan_exclusions_json=_stored_planner_exclusions_json(draft_or_version=draft),
            plan_assignments_json=draft.planned_assignments_json,
        )
    response.publish_preview = build_publish_preview_for_response(
        session,
        state=state,
        response=response,
    )
    return response


def recompute_block_planner(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    payload: AssignmentPreviewRecomputeRequest,
) -> AssignmentPreviewResponse:
    block_id = block.id
    with advisory_lock(session, block_planner_mutation_lock_key(block_id)):
        locked_block = _locked_block(session, block_id=block_id)
        return _recompute_block_planner_unlocked(
            session,
            block=locked_block,
            actor_user_id=actor_user_id,
            payload=payload,
        )


def _recompute_block_planner_unlocked(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    payload: AssignmentPreviewRecomputeRequest,
) -> AssignmentPreviewResponse:
    ensure_current_block_preview(session, block=block, actor_user_id=actor_user_id)
    now = study_now(session)
    context = _load_block_context(session, block=block)
    draft, preview_snapshot = _ensure_current_planner_draft(
        session,
        block=block,
        actor_user_id=actor_user_id,
        context=context,
    )
    del payload
    exclusions_json = _current_restriction_exclusions_json(session, cases=context.cases)
    planner_inputs_json = _planner_inputs_for_cases(
        session,
        block=block,
        cases=context.cases,
    )
    planned_assignments_json, _candidate_map = _compute_suggested_plan(
        session,
        block_cases=context.cases,
        tasks_by_case_role=context.tasks_by_case_role,
        assignments_by_case_role=context.assignments_by_case_role,
        active_assignments=context.active_assignments,
        exclusions_json=exclusions_json,
    )
    _persist_working_draft_state(
        session,
        block=block,
        draft=draft,
        preview_snapshot=preview_snapshot,
        actor_user_id=actor_user_id,
        generated_at=now,
        base_accepted_version_id=draft.base_accepted_version_id,
        exclusions_json=exclusions_json,
        planner_inputs_json=planner_inputs_json,
        planned_assignments_json=planned_assignments_json,
    )
    state = _planner_state(
        session,
        block=block,
        preview_snapshot=preview_snapshot,
        selected_accepted_version_id=draft.base_accepted_version_id,
        select_latest_accepted_version=True,
        ensure_accepted_versions=True,
        context=context,
    )
    response = build_planner_response_from_plan(
        session,
        state=state,
        draft=draft,
        plan_exclusions_json=exclusions_json,
        plan_assignments_json=planned_assignments_json,
    )
    response.publish_preview = build_publish_preview_for_response(
        session,
        state=state,
        response=response,
    )
    return response


def reset_block_planner(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    payload: AssignmentPreviewResetRequest | None = None,
) -> AssignmentPreviewResponse:
    block_id = block.id
    with advisory_lock(session, block_planner_mutation_lock_key(block_id)):
        locked_block = _locked_block(session, block_id=block_id)
        return _reset_block_planner_unlocked(
            session,
            block=locked_block,
            actor_user_id=actor_user_id,
            payload=payload,
        )


def _reset_block_planner_unlocked(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    payload: AssignmentPreviewResetRequest | None = None,
) -> AssignmentPreviewResponse:
    preview_snapshot = _require_current_preview_snapshot_for_planner_mutation(
        session,
        block=block,
    )
    now = study_now(session)
    selected_accepted_version = get_selected_block_planning_accepted_version(
        session,
        block=block,
        accepted_version_id=(payload.accepted_version_id if payload else None),
    )
    if selected_accepted_version is None:
        return _recompute_block_planner_unlocked(
            session,
            block=block,
            actor_user_id=actor_user_id,
            payload=AssignmentPreviewRecomputeRequest(),
        )
    context = _load_block_context(session, block=block)
    draft = _require_existing_current_planner_draft(
        session,
        block=block,
        context=context,
        preview_snapshot=preview_snapshot,
    )
    state = _planner_state(
        session,
        block=block,
        preview_snapshot=preview_snapshot,
        selected_accepted_version_id=selected_accepted_version.id,
        select_latest_accepted_version=True,
        ensure_accepted_versions=True,
        context=context,
    )
    if accepted_version_is_stale(state, accepted_version=selected_accepted_version):
        if payload is None or payload.accepted_version_id is None:
            return _recompute_block_planner_unlocked(
                session,
                block=block,
                actor_user_id=actor_user_id,
                payload=AssignmentPreviewRecomputeRequest(),
            )
        raise DomainConflictError(_STALE_ACCEPTED_VERSION_MESSAGE)
    exclusions_json = _current_restriction_exclusions_json(session, cases=context.cases)
    planner_inputs_json = _restored_planner_inputs_for_current_restrictions(
        session,
        block=block,
        cases=context.cases,
        source_planner_inputs_json=selected_accepted_version.planner_inputs_json,
    )
    selected_assignments = _normalize_planned_assignments_json(
        selected_accepted_version.planned_assignments_json
    )
    _validate_planned_assignments_do_not_include_active_restricted_users(
        session,
        cases=context.cases,
        planned_assignments_json=selected_assignments,
    )
    _persist_working_draft_state(
        session,
        block=block,
        draft=draft,
        preview_snapshot=preview_snapshot,
        actor_user_id=actor_user_id,
        generated_at=now,
        base_accepted_version_id=selected_accepted_version.id,
        exclusions_json=exclusions_json,
        planner_inputs_json=planner_inputs_json,
        planned_assignments_json=selected_assignments,
        source_preview_snapshot_id=selected_accepted_version.source_preview_snapshot_id,
        source_preview_generated_at=selected_accepted_version.source_preview_generated_at,
        source_block_updated_at=selected_accepted_version.source_block_updated_at,
    )
    response = build_planner_response_from_plan(
        session,
        state=state,
        draft=draft,
        plan_exclusions_json=exclusions_json,
        plan_assignments_json=selected_assignments,
    )
    response.publish_preview = build_publish_preview_for_response(
        session,
        state=state,
        response=response,
    )
    return response


def _next_accepted_version_number(session: Session, *, block: StudyBlock) -> int:
    versions = get_block_planning_accepted_versions(session, block=block)
    return (versions[-1].version_number if versions else 0) + 1


def accept_working_draft(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    payload: AssignmentPreviewAcceptRequest,
) -> AssignmentPreviewResponse:
    block_id = block.id
    with advisory_lock(session, block_planner_mutation_lock_key(block_id)):
        locked_block = _locked_block(session, block_id=block_id)
        return _accept_working_draft_unlocked(
            session,
            block=locked_block,
            actor_user_id=actor_user_id,
            payload=payload,
        )


def _accept_working_draft_unlocked(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    payload: AssignmentPreviewAcceptRequest,
) -> AssignmentPreviewResponse:
    preview_snapshot = _require_current_preview_snapshot_for_planner_mutation(
        session,
        block=block,
    )
    context = _load_block_context(session, block=block)
    draft = _require_existing_current_planner_draft(
        session,
        block=block,
        context=context,
        preview_snapshot=preview_snapshot,
        stale_message="Reviewed assignment draft is no longer current.",
    )
    now = study_now(session)
    if payload.reviewed_working_draft_id != draft.id:
        raise DomainConflictError("Reviewed assignment draft is no longer current.")
    normalized_exclusions = _stored_planner_exclusions_json(draft_or_version=draft)
    normalized_planned_assignments = _normalize_planned_assignments_json(
        draft.planned_assignments_json
    )
    expected_review_token = working_draft_review_token(
        draft=draft,
        base_accepted_version_id=draft.base_accepted_version_id,
        source_preview_snapshot_id=draft.source_preview_snapshot_id,
        source_preview_generated_at=draft.source_preview_generated_at,
        source_block_updated_at=draft.source_block_updated_at,
        generated_at=draft.generated_at,
        generated_by_user_id=draft.generated_by_user_id,
        exclusions_json=normalized_exclusions,
        planner_inputs_json=draft.planner_inputs_json,
        planned_assignments_json=normalized_planned_assignments,
    )
    if not hmac.compare_digest(
        payload.reviewed_working_draft_token,
        expected_review_token,
    ):
        raise DomainConflictError("Reviewed assignment draft is no longer current.")
    planner_invariant_violations = validate_planned_assignments_invariants(
        context=context,
        planned_assignments_json=normalized_planned_assignments,
    )
    if planner_invariant_violations:
        raise DomainConflictError(
            format_planner_invariant_accept_error(planner_invariant_violations)
        )
    _validate_planned_assignments_do_not_include_active_restricted_users(
        session,
        cases=context.cases,
        planned_assignments_json=normalized_planned_assignments,
    )
    planner_inputs_json = _normalize_planner_inputs_json(draft.planner_inputs_json)
    base_accepted_version_id = draft.base_accepted_version_id
    accepted_version = BlockPlanningAcceptedVersion(
        block_id=block.id,
        version_number=_next_accepted_version_number(session, block=block),
        base_accepted_version_id=base_accepted_version_id,
        source_preview_snapshot_id=draft.source_preview_snapshot_id,
        source_preview_generated_at=draft.source_preview_generated_at,
        source_block_updated_at=draft.source_block_updated_at,
        exclusions_json=normalized_exclusions,
        planner_inputs_json=planner_inputs_json,
        planned_assignments_json=normalized_planned_assignments,
        accepted_at=now,
        accepted_by_user_id=actor_user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(accepted_version)
    session.flush()
    draft.base_accepted_version_id = accepted_version.id
    draft.exclusions_json = normalized_exclusions
    draft.planner_inputs_json = planner_inputs_json
    draft.planned_assignments_json = normalized_planned_assignments
    draft.generated_at = now
    draft.generated_by_user_id = actor_user_id
    draft.updated_at = now
    session.add(draft)
    log_system_event(
        session,
        event_type=SystemEventType.ASSIGNMENT_VERSION_ACCEPTED,
        actor_user_id=actor_user_id,
        block_id=block.id,
        payload={
            "block_id": block.block_id,
            "accepted_version_id": str(accepted_version.id),
            "accepted_version_number": accepted_version.version_number,
            "planner_draft_id": str(draft.id),
        },
        occurred_at=now,
    )
    state = _planner_state(
        session,
        block=block,
        preview_snapshot=preview_snapshot,
        selected_accepted_version_id=accepted_version.id,
        select_latest_accepted_version=True,
        ensure_accepted_versions=True,
        context=context,
    )
    response = build_planner_response_from_plan(
        session,
        state=state,
        draft=draft,
        draft_summary=build_draft_summary_from_plan(
            session,
            state=state,
            draft=draft,
            base_accepted_version_id=accepted_version.id,
            exclusions_json=normalized_exclusions,
            planned_assignments_json=normalized_planned_assignments,
            generated_at=now,
            generated_by_user_id=actor_user_id,
            source_preview_snapshot_id=draft.source_preview_snapshot_id,
            source_preview_generated_at=draft.source_preview_generated_at,
            source_block_updated_at=draft.source_block_updated_at,
            planner_inputs_json=planner_inputs_json,
        ),
        plan_exclusions_json=normalized_exclusions,
        plan_assignments_json=normalized_planned_assignments,
    )
    response.publish_preview = build_publish_preview_for_response(
        session,
        state=state,
        response=response,
    )
    return response


def revert_accepted_version(
    session: Session,
    *,
    block: StudyBlock,
    accepted_version_id: UUID,
    actor_user_id: UUID | None,
) -> AssignmentPreviewResponse:
    block_id = block.id
    with advisory_lock(session, block_planner_mutation_lock_key(block_id)):
        locked_block = _locked_block(session, block_id=block_id)
        return _revert_accepted_version_unlocked(
            session,
            block=locked_block,
            accepted_version_id=accepted_version_id,
            actor_user_id=actor_user_id,
        )


def _revert_accepted_version_unlocked(
    session: Session,
    *,
    block: StudyBlock,
    accepted_version_id: UUID,
    actor_user_id: UUID | None,
) -> AssignmentPreviewResponse:
    preview_snapshot = _require_current_preview_snapshot_for_planner_mutation(
        session,
        block=block,
    )
    context = _load_block_context(session, block=block)
    target_version = get_selected_block_planning_accepted_version(
        session,
        block=block,
        accepted_version_id=accepted_version_id,
    )
    if target_version is None:
        raise DomainNotFoundError("Accepted assignment version not found for this block.")
    draft = _require_existing_current_planner_draft(
        session,
        block=block,
        context=context,
        preview_snapshot=preview_snapshot,
    )
    now = study_now(session)
    restored_exclusions = _current_restriction_exclusions_json(session, cases=context.cases)
    planner_inputs_json = _restored_planner_inputs_for_current_restrictions(
        session,
        block=block,
        cases=context.cases,
        source_planner_inputs_json=target_version.planner_inputs_json,
    )
    restored_assignments = _normalize_planned_assignments_json(
        target_version.planned_assignments_json
    )
    _validate_planned_assignments_do_not_include_active_restricted_users(
        session,
        cases=context.cases,
        planned_assignments_json=restored_assignments,
    )
    state = _planner_state(
        session,
        block=block,
        preview_snapshot=preview_snapshot,
        selected_accepted_version_id=target_version.id,
        select_latest_accepted_version=True,
        ensure_accepted_versions=True,
        context=context,
    )
    _raise_if_accepted_version_stale(state, accepted_version=target_version)
    _persist_working_draft_state(
        session,
        block=block,
        draft=draft,
        preview_snapshot=preview_snapshot,
        actor_user_id=actor_user_id,
        generated_at=now,
        base_accepted_version_id=target_version.id,
        exclusions_json=restored_exclusions,
        planner_inputs_json=planner_inputs_json,
        planned_assignments_json=restored_assignments,
        source_preview_snapshot_id=target_version.source_preview_snapshot_id,
        source_preview_generated_at=target_version.source_preview_generated_at,
        source_block_updated_at=target_version.source_block_updated_at,
    )
    response = build_planner_response_from_plan(
        session,
        state=state,
        draft=draft,
        plan_exclusions_json=restored_exclusions,
        plan_assignments_json=restored_assignments,
    )
    response.publish_preview = build_publish_preview_for_response(
        session,
        state=state,
        response=response,
    )
    return response


def refresh_working_draft_assignments(
    session: Session,
    *,
    case: Case,
    role: StudyRole | str,
    actor_user_id: UUID | None,
) -> None:
    if case.block_id is None:
        return
    normalized_role = role if isinstance(role, StudyRole) else StudyRole(str(role))
    if normalized_role not in {StudyRole.B, StudyRole.C, StudyRole.D}:
        return
    block = session.get(StudyBlock, case.block_id)
    if block is None:
        return

    with advisory_lock(session, block_planner_mutation_lock_key(block.id)):
        _refresh_working_draft_assignments_unlocked(
            session,
            block=block,
            actor_user_id=actor_user_id,
        )


def _refresh_working_draft_assignments_unlocked(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    return_response: bool = False,
) -> AssignmentPreviewResponse | None:
    context = _load_block_context(session, block=block)
    draft, preview_snapshot = _ensure_current_planner_draft(
        session,
        block=block,
        actor_user_id=actor_user_id,
        context=context,
    )
    now = study_now(session)
    planner_inputs_json = _planner_inputs_for_cases(
        session,
        block=block,
        cases=context.cases,
    )
    exclusions_json = _planner_inputs_exclusions_json(planner_inputs_json)

    planned_assignments_json, _candidate_map = _compute_suggested_plan(
        session,
        block_cases=context.cases,
        tasks_by_case_role=context.tasks_by_case_role,
        assignments_by_case_role=context.assignments_by_case_role,
        active_assignments=context.active_assignments,
        exclusions_json=exclusions_json,
    )
    draft.source_preview_snapshot_id = preview_snapshot.id if preview_snapshot else None
    draft.source_preview_generated_at = preview_snapshot.generated_at if preview_snapshot else None
    draft.source_block_updated_at = planning_source_updated_at(session, block=block)
    draft.exclusions_json = exclusions_json
    draft.planner_inputs_json = planner_inputs_json
    draft.planned_assignments_json = planned_assignments_json
    draft.generated_at = now
    draft.generated_by_user_id = actor_user_id
    draft.updated_at = now
    session.add(draft)
    session.flush()
    if not return_response:
        return None
    return _planner_response_from_state(
        session,
        block=block,
        draft=draft,
        preview_snapshot=preview_snapshot,
        context=context,
    )


def publish_accepted_version_result(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    accepted_version_id: UUID,
    confirmed_force_release_keys: list[str] | None = None,
) -> BlockPlannerPublishResult:
    block_id = block.id
    with advisory_lock(session, block_planner_mutation_lock_key(block_id)):
        locked_block = _locked_block(session, block_id=block_id)
        lifecycle_blocker_detail = assignment_plan_publish_lifecycle_blocker_detail(locked_block)
        if lifecycle_blocker_detail is not None:
            raise DomainConflictError(lifecycle_blocker_detail)
        return _publish_accepted_version_result_unlocked(
            session,
            block=locked_block,
            actor_user_id=actor_user_id,
            accepted_version_id=accepted_version_id,
            confirmed_force_release_keys=confirmed_force_release_keys or [],
        )


def _publish_accepted_version_result_unlocked(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    accepted_version_id: UUID,
    confirmed_force_release_keys: list[str] | None = None,
) -> BlockPlannerPublishResult:
    preview_snapshot = _require_current_preview_snapshot_for_planner_mutation(
        session,
        block=block,
    )
    context = _load_block_context(session, block=block)
    draft = _require_existing_current_planner_draft(
        session,
        block=block,
        context=context,
        preview_snapshot=preview_snapshot,
    )
    state = _planner_state(
        session,
        block=block,
        preview_snapshot=preview_snapshot,
        selected_accepted_version_id=accepted_version_id,
        select_latest_accepted_version=True,
        ensure_accepted_versions=True,
        context=context,
    )
    if state.selected_accepted_version is None:
        raise DomainInvariantError("Selected accepted assignment version is missing.")
    response = build_planner_response_from_plan(
        session,
        state=state,
        draft=draft,
        plan_exclusions_json=_stored_planner_exclusions_json(
            draft_or_version=state.selected_accepted_version
        ),
        plan_assignments_json=state.selected_accepted_version.planned_assignments_json,
    )
    publish_preview = build_publish_preview_for_response(
        session,
        state=state,
        response=response,
    )
    if publish_preview is None:
        raise DomainInvariantError("Selected accepted assignment version is missing.")
    locked_preview_live_version = (
        PlannerPublishLiveVersion(
            id=publish_preview.live_version_id,
            version_number=publish_preview.live_version_number,
        )
        if publish_preview.live_version_id is not None
        else None
    )
    selected_accepted_version = state.selected_accepted_version
    selected_accepted_version_is_stale = accepted_version_is_stale(
        state,
        accepted_version=selected_accepted_version,
    )
    if selected_accepted_version_is_stale:
        raise DomainConflictError(_STALE_ACCEPTED_VERSION_MESSAGE)
    publish_result = _publish_accepted_version_result(
        session,
        block=block,
        draft=draft,
        accepted_version=selected_accepted_version,
        actor_user_id=actor_user_id,
        confirmed_force_release_keys=confirmed_force_release_keys or [],
        locked_preview_live_version=locked_preview_live_version,
        context=context,
        accepted_version_is_stale=selected_accepted_version_is_stale,
        accepted_version_has_current_scoring_weights=(
            accepted_version_has_current_scoring_weights(
                state,
                accepted_version=selected_accepted_version,
            )
        ),
    )
    for affected_block_id in publish_result.affected_block_ids:
        refresh_block_phase_by_id(session, block_id=affected_block_id)
    return BlockPlannerPublishResult(
        response=publish_result.response,
        affected_block_ids=publish_result.affected_block_ids,
    )


def publish_accepted_version(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    accepted_version_id: UUID,
    confirmed_force_release_keys: list[str] | None = None,
) -> AssignmentPreviewPublishResponse:
    return publish_accepted_version_result(
        session,
        block=block,
        actor_user_id=actor_user_id,
        accepted_version_id=accepted_version_id,
        confirmed_force_release_keys=confirmed_force_release_keys or [],
    ).response


def auto_publish_block_assignments(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None = None,
) -> AssignmentPreviewPublishResponse | None:
    block_id = block.id
    with advisory_lock(session, block_planner_mutation_lock_key(block_id)):
        locked_block = _locked_block(session, block_id=block_id)
        preview_response = ensure_current_block_preview(
            session,
            block=locked_block,
            actor_user_id=actor_user_id,
        )
        if not preview_response.finalized_case_count:
            return None
        context = _load_block_context(session, block=locked_block)
        draft, _preview_snapshot = _ensure_current_planner_draft(
            session,
            block=locked_block,
            actor_user_id=actor_user_id,
            context=context,
        )
        reviewed_working_draft_token = working_draft_review_token(
            draft=draft,
            base_accepted_version_id=draft.base_accepted_version_id,
            source_preview_snapshot_id=draft.source_preview_snapshot_id,
            source_preview_generated_at=draft.source_preview_generated_at,
            source_block_updated_at=draft.source_block_updated_at,
            generated_at=draft.generated_at,
            generated_by_user_id=draft.generated_by_user_id,
            exclusions_json=_stored_planner_exclusions_json(draft_or_version=draft),
            planner_inputs_json=draft.planner_inputs_json,
            planned_assignments_json=_normalize_planned_assignments_json(
                draft.planned_assignments_json
            ),
        )
        accepted = _accept_working_draft_unlocked(
            session,
            block=locked_block,
            actor_user_id=actor_user_id,
            payload=AssignmentPreviewAcceptRequest(
                reviewed_working_draft_id=draft.id,
                reviewed_working_draft_token=reviewed_working_draft_token,
            ),
        )
        if accepted.selected_accepted_version is None:
            return None
        return _publish_accepted_version_result_unlocked(
            session,
            block=locked_block,
            actor_user_id=actor_user_id,
            accepted_version_id=accepted.selected_accepted_version.id,
            confirmed_force_release_keys=[],
        ).response
