"""Accepted-version and draft lifecycle helpers for the block planner."""

from __future__ import annotations

from uuid import UUID

from sqlmodel import Session, select
from study_app.config import Settings
from study_app.db import advisory_lock
from study_app.domain_errors import DomainNotFoundError
from study_app.models import (
    BlockPlanningAcceptedVersion,
    BlockPlanningDraft,
    BlockPreviewSnapshot,
    BlockStatus,
    StudyBlock,
)
from study_app.services.block_planner_candidates import (
    _compute_suggested_plan,
    _current_assignee_user_id,
)
from study_app.services.block_planner_context import _load_block_context
from study_app.services.block_planner_engine import (
    planner_scoring_weights_from_settings,
    planner_scoring_weights_json,
)
from study_app.services.block_planner_fingerprint import (
    planner_environment_fingerprint,
    planner_restriction_exclusions_json,
)
from study_app.services.block_planner_shared import (
    _normalize_planner_inputs_json,
    _planner_inputs_exclusions_json,
    _planner_inputs_from_restriction_exclusions_json,
    block_planner_mutation_lock_key,
    case_role_slots,
)
from study_app.services.blocks import (
    get_block_preview_snapshot,
    planning_semantic_source_updated_at,
    planning_source_updated_at,
)
from study_app.services.study_clock import now as study_now
from study_app.sqltypes import sql_attr


def _settings_from_session(session: Session) -> Settings:
    settings = session.info.get("settings")
    return settings if isinstance(settings, Settings) else Settings()


def _planner_scoring_weights_json_from_session(session: Session) -> dict[str, float]:
    return planner_scoring_weights_json(
        planner_scoring_weights_from_settings(_settings_from_session(session))
    )


def _draft_planner_inputs_current(
    session: Session,
    *,
    block: StudyBlock,
    draft: BlockPlanningDraft,
    context,
    planner_source_updated_at,
) -> bool:
    planner_inputs = _normalize_planner_inputs_json(draft.planner_inputs_json)
    scoring_weights_json = _planner_scoring_weights_json_from_session(session)
    restriction_exclusions_json = planner_restriction_exclusions_json(
        session,
        cases=context.cases,
    )
    current_fingerprint = planner_environment_fingerprint(
        session,
        block=block,
        cases=context.cases,
        source_updated_at=planner_source_updated_at,
        scoring_weights_json=scoring_weights_json,
        restriction_exclusions_json=restriction_exclusions_json,
    )
    return planner_inputs.get("scoring_weights") == scoring_weights_json and planner_inputs.get(
        "planner_fingerprint", {}
    ).get("hash") == current_fingerprint.get("hash")


def _preview_current_for_draft(
    draft: BlockPlanningDraft | None,
    snapshot: BlockPreviewSnapshot | None,
    source_updated_at,
) -> bool:
    if draft is None:
        return snapshot is None
    if snapshot is None:
        return (
            draft.source_preview_snapshot_id is None
            and draft.source_block_updated_at == source_updated_at
        )
    return (
        draft.source_preview_snapshot_id == snapshot.id
        and draft.source_preview_generated_at == snapshot.generated_at
        and draft.source_block_updated_at == source_updated_at
    )


def _current_live_plan_for_block(
    session: Session,
    *,
    block: StudyBlock,
) -> dict[str, dict[str, str | None]]:
    context = _load_block_context(session, block=block)
    planned_assignments_json: dict[str, dict[str, str | None]] = {}
    for case in context.cases:
        case_plan = planned_assignments_json.setdefault(str(case.id), {})
        for slot in case_role_slots(case):
            task_key = slot.task_key
            role = slot.role
            task = context.tasks_by_case_role.get((case.id, role.value))
            current_user_id = _current_assignee_user_id(
                task=task,
                active_assignment=context.active_assignments.get((case.id, role.value)),
            )
            case_plan[task_key] = str(current_user_id) if current_user_id is not None else None
    return planned_assignments_json


def get_block_planning_draft(session: Session, *, block: StudyBlock) -> BlockPlanningDraft | None:
    return session.exec(
        select(BlockPlanningDraft).where(BlockPlanningDraft.block_id == block.id)
    ).first()


def _list_block_planning_accepted_versions(
    session: Session,
    *,
    block: StudyBlock,
) -> list[BlockPlanningAcceptedVersion]:
    return list(
        session.exec(
            select(BlockPlanningAcceptedVersion)
            .where(BlockPlanningAcceptedVersion.block_id == block.id)
            .order_by(
                sql_attr(BlockPlanningAcceptedVersion.version_number),
                sql_attr(BlockPlanningAcceptedVersion.accepted_at),
            )
        ).all()
    )


def _list_block_planning_accepted_versions_by_block_id(
    session: Session,
    *,
    blocks: list[StudyBlock],
) -> dict[UUID, list[BlockPlanningAcceptedVersion]]:
    versions_by_block_id = {block.id: [] for block in blocks}
    if not blocks:
        return versions_by_block_id
    block_ids = [block.id for block in blocks]
    for version in session.exec(
        select(BlockPlanningAcceptedVersion)
        .where(sql_attr(BlockPlanningAcceptedVersion.block_id).in_(block_ids))
        .order_by(
            sql_attr(BlockPlanningAcceptedVersion.block_id),
            sql_attr(BlockPlanningAcceptedVersion.version_number),
            sql_attr(BlockPlanningAcceptedVersion.accepted_at),
        )
    ).all():
        versions_by_block_id.setdefault(version.block_id, []).append(version)
    return versions_by_block_id


def _initialize_accepted_versions_for_block(
    session: Session,
    *,
    block: StudyBlock,
) -> None:
    if block.phase not in {BlockStatus.PHASE_2_ACTIVE, BlockStatus.COMPLETE}:
        return
    now = study_now(session)
    preview_snapshot = get_block_preview_snapshot(session, block=block)
    context = _load_block_context(session, block=block)
    restriction_exclusions_json = planner_restriction_exclusions_json(
        session,
        cases=context.cases,
    )
    planner_inputs_json = _planner_inputs_from_restriction_exclusions_json(
        restriction_exclusions_json=restriction_exclusions_json,
    )
    scoring_weights_json = _planner_scoring_weights_json_from_session(session)
    source_updated_at = planning_source_updated_at(session, block=block)
    semantic_source_updated_at = planning_semantic_source_updated_at(session, block=block)
    planner_inputs_json["scoring_weights"] = scoring_weights_json
    planner_inputs_json["planner_fingerprint"] = planner_environment_fingerprint(
        session,
        block=block,
        cases=context.cases,
        source_updated_at=semantic_source_updated_at,
        scoring_weights_json=scoring_weights_json,
        restriction_exclusions_json=restriction_exclusions_json,
    )
    version = BlockPlanningAcceptedVersion(
        block_id=block.id,
        version_number=1,
        source_preview_snapshot_id=preview_snapshot.id if preview_snapshot else None,
        source_preview_generated_at=preview_snapshot.generated_at if preview_snapshot else None,
        source_block_updated_at=source_updated_at,
        exclusions_json=_planner_inputs_exclusions_json(planner_inputs_json),
        planner_inputs_json=planner_inputs_json,
        planned_assignments_json=_current_live_plan_for_block(session, block=block),
        accepted_at=now,
        accepted_by_user_id=None,
        published_at=now,
        published_by_user_id=None,
        created_at=now,
        updated_at=now,
    )
    session.add(version)
    session.flush()
    draft = get_block_planning_draft(session, block=block)
    if draft is not None and draft.base_accepted_version_id is None:
        draft.base_accepted_version_id = version.id
        draft.updated_at = now
        session.add(draft)
        session.flush()


def _ensure_accepted_versions_initialized(
    session: Session,
    *,
    block: StudyBlock,
) -> None:
    existing = session.exec(
        select(BlockPlanningAcceptedVersion.id).where(
            BlockPlanningAcceptedVersion.block_id == block.id
        )
    ).first()
    if existing is not None:
        return
    with advisory_lock(session, block_planner_mutation_lock_key(block.id)):
        existing = session.exec(
            select(BlockPlanningAcceptedVersion.id).where(
                BlockPlanningAcceptedVersion.block_id == block.id
            )
        ).first()
        if existing is not None:
            return
        _initialize_accepted_versions_for_block(session, block=block)


def get_block_planning_accepted_versions(
    session: Session,
    *,
    block: StudyBlock,
) -> list[BlockPlanningAcceptedVersion]:
    _ensure_accepted_versions_initialized(session, block=block)
    return _list_block_planning_accepted_versions(session, block=block)


def get_existing_block_planning_accepted_versions(
    session: Session,
    *,
    block: StudyBlock,
) -> list[BlockPlanningAcceptedVersion]:
    return _list_block_planning_accepted_versions(session, block=block)


def get_block_planning_accepted_versions_by_block_id(
    session: Session,
    *,
    blocks: list[StudyBlock],
    ensure_initialized: bool = True,
) -> dict[UUID, list[BlockPlanningAcceptedVersion]]:
    versions_by_block_id = _list_block_planning_accepted_versions_by_block_id(
        session,
        blocks=blocks,
    )
    if not ensure_initialized:
        return versions_by_block_id
    initialized = False
    initialized_block_ids: set[UUID] = set()
    for block in blocks:
        if block.id in initialized_block_ids:
            continue
        if versions_by_block_id.get(block.id):
            continue
        if block.phase not in {BlockStatus.PHASE_2_ACTIVE, BlockStatus.COMPLETE}:
            continue
        with advisory_lock(session, block_planner_mutation_lock_key(block.id)):
            existing_versions = _list_block_planning_accepted_versions(
                session,
                block=block,
            )
            if existing_versions:
                versions_by_block_id[block.id] = existing_versions
                continue
            _initialize_accepted_versions_for_block(session, block=block)
            initialized_block_ids.add(block.id)
            initialized = True
    if initialized:
        versions_by_block_id = _list_block_planning_accepted_versions_by_block_id(
            session,
            blocks=blocks,
        )
    return versions_by_block_id


def _block_live_accepted_version_from_versions(
    accepted_versions: list[BlockPlanningAcceptedVersion],
) -> BlockPlanningAcceptedVersion | None:
    published = [version for version in accepted_versions if version.published_at is not None]
    if not published:
        return None
    published.sort(key=lambda version: (version.published_at, version.version_number))
    return published[-1]


def get_block_live_accepted_version(
    session: Session,
    *,
    block: StudyBlock,
) -> BlockPlanningAcceptedVersion | None:
    return _block_live_accepted_version_from_versions(
        get_block_planning_accepted_versions(session, block=block)
    )


def get_existing_block_live_accepted_version(
    session: Session,
    *,
    block: StudyBlock,
) -> BlockPlanningAcceptedVersion | None:
    return _block_live_accepted_version_from_versions(
        get_existing_block_planning_accepted_versions(session, block=block)
    )


def _selected_accepted_version_from_versions(
    accepted_versions: list[BlockPlanningAcceptedVersion],
    *,
    accepted_version_id: UUID | None,
) -> BlockPlanningAcceptedVersion | None:
    if accepted_version_id is None:
        return accepted_versions[-1] if accepted_versions else None
    for version in accepted_versions:
        if version.id == accepted_version_id:
            return version
    raise DomainNotFoundError("Accepted assignment version not found for this block.")


def get_selected_block_planning_accepted_version(
    session: Session,
    *,
    block: StudyBlock,
    accepted_version_id: UUID | None,
) -> BlockPlanningAcceptedVersion | None:
    return _selected_accepted_version_from_versions(
        get_block_planning_accepted_versions(session, block=block),
        accepted_version_id=accepted_version_id,
    )


def _default_planner_draft(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    context,
) -> tuple[BlockPlanningDraft, BlockPreviewSnapshot | None]:
    now = study_now(session)
    preview_snapshot = get_block_preview_snapshot(session, block=block)
    selected_accepted_version = get_selected_block_planning_accepted_version(
        session,
        block=block,
        accepted_version_id=None,
    )
    restriction_exclusions_json = planner_restriction_exclusions_json(
        session,
        cases=context.cases,
    )
    planner_inputs_json = _planner_inputs_from_restriction_exclusions_json(
        restriction_exclusions_json=restriction_exclusions_json,
    )
    scoring_weights_json = _planner_scoring_weights_json_from_session(session)
    source_updated_at = planning_source_updated_at(session, block=block)
    semantic_source_updated_at = planning_semantic_source_updated_at(session, block=block)
    planner_inputs_json["scoring_weights"] = scoring_weights_json
    planner_inputs_json["planner_fingerprint"] = planner_environment_fingerprint(
        session,
        block=block,
        cases=context.cases,
        source_updated_at=semantic_source_updated_at,
        scoring_weights_json=scoring_weights_json,
        restriction_exclusions_json=restriction_exclusions_json,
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
    draft = get_block_planning_draft(session, block=block)
    if draft is None:
        draft = BlockPlanningDraft(block_id=block.id)
    draft.base_accepted_version_id = (
        selected_accepted_version.id if selected_accepted_version is not None else None
    )
    draft.source_preview_snapshot_id = preview_snapshot.id if preview_snapshot else None
    draft.source_preview_generated_at = preview_snapshot.generated_at if preview_snapshot else None
    draft.source_block_updated_at = source_updated_at
    draft.exclusions_json = exclusions_json
    draft.planner_inputs_json = planner_inputs_json
    draft.planned_assignments_json = planned_assignments_json
    draft.generated_at = now
    draft.generated_by_user_id = actor_user_id
    draft.updated_at = now
    session.add(draft)
    session.flush()
    return draft, preview_snapshot


def _ensure_current_planner_draft(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    context,
) -> tuple[BlockPlanningDraft, BlockPreviewSnapshot | None]:
    preview_snapshot = get_block_preview_snapshot(session, block=block)
    draft = get_block_planning_draft(session, block=block)
    source_updated_at = planning_source_updated_at(session, block=block)
    semantic_source_updated_at = planning_semantic_source_updated_at(session, block=block)
    if (
        draft is None
        or not _preview_current_for_draft(
            draft,
            preview_snapshot,
            source_updated_at,
        )
        or not _draft_planner_inputs_current(
            session,
            block=block,
            draft=draft,
            context=context,
            planner_source_updated_at=semantic_source_updated_at,
        )
    ):
        return _default_planner_draft(
            session,
            block=block,
            actor_user_id=actor_user_id,
            context=context,
        )
    if draft.base_accepted_version_id is None:
        selected_accepted_version = get_selected_block_planning_accepted_version(
            session,
            block=block,
            accepted_version_id=None,
        )
        if selected_accepted_version is not None:
            draft.base_accepted_version_id = selected_accepted_version.id
            session.add(draft)
            session.flush()
    return draft, preview_snapshot
