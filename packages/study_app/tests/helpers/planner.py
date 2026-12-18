from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlmodel import select
from study_app.models import (
    BlockPlanningDraft,
    BlockPreviewSnapshot,
    StudyBlock,
)
from study_app.services.block_planner import _planner_inputs_for_cases
from study_app.services.block_planner_context import _get_block_cases
from study_app.services.block_planner_shared import _planner_inputs_exclusions_json
from study_app.services.blocks import planning_source_updated_at
from study_app.services.study_clock import now as study_now

from .blocks import _close_block


def _generate_assignment_preview(client, block_id: UUID):
    response = client.put(f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft")
    assert response.status_code == 200, response.text
    return response


def _get_assignment_preview_snapshot(
    client,
    block_id: UUID,
    *,
    accepted_version_id: UUID | None = None,
):
    query = (
        f"?accepted_version_id={accepted_version_id}&plan_selection=accepted_version"
        if accepted_version_id is not None
        else ""
    )
    response = client.get(f"/api/admin/task-workspace/preview/blocks/{block_id}{query}")
    assert response.status_code == 200, response.text
    return response


def _assignment_plan_payload(response) -> dict[str, Any]:
    payload = response.json()
    if "assignment_plan" in payload:
        return payload["assignment_plan"]
    return payload


def _save_assignment_preview_version(
    client,
    block_id: UUID,
    preview_payload: dict[str, Any],
):
    app = getattr(client, "app", None)
    planned_assignments = preview_payload["working_draft"].get("planned_assignments_json")
    if app is not None and planned_assignments is not None:
        with app.state.session_factory() as session:
            draft = session.exec(
                select(BlockPlanningDraft).where(BlockPlanningDraft.block_id == block_id)
            ).first()
            block = session.get(StudyBlock, block_id)
            assert block is not None
            preview_snapshot = session.exec(
                select(BlockPreviewSnapshot).where(BlockPreviewSnapshot.block_id == block_id)
            ).first()
            source_block_updated_at = planning_source_updated_at(session, block=block)
            source_preview_snapshot_id = (
                preview_snapshot.id if preview_snapshot is not None else None
            )
            source_preview_generated_at = (
                preview_snapshot.generated_at if preview_snapshot is not None else None
            )
            if draft is not None and (
                draft.planned_assignments_json != planned_assignments
                or draft.source_block_updated_at != source_block_updated_at
                or draft.source_preview_snapshot_id != source_preview_snapshot_id
                or draft.source_preview_generated_at != source_preview_generated_at
            ):
                now = study_now(session)
                planner_inputs_json = _planner_inputs_for_cases(
                    session,
                    block=block,
                    cases=_get_block_cases(session, block_id=block.id),
                )
                draft.source_preview_snapshot_id = source_preview_snapshot_id
                draft.source_preview_generated_at = source_preview_generated_at
                draft.source_block_updated_at = source_block_updated_at
                draft.exclusions_json = _planner_inputs_exclusions_json(planner_inputs_json)
                draft.planner_inputs_json = planner_inputs_json
                draft.planned_assignments_json = planned_assignments
                draft.generated_at = now
                draft.updated_at = now
                if preview_snapshot is not None:
                    preview_snapshot.source_block_updated_at = source_block_updated_at
                    session.add(preview_snapshot)
                session.add(draft)
                session.commit()
                preview_payload = _assignment_plan_payload(
                    _get_assignment_preview_snapshot(client, block_id)
                )
    working_draft = preview_payload["working_draft"]
    response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions",
        json={
            "reviewed_working_draft_id": working_draft["id"],
            "reviewed_working_draft_token": working_draft["review_token"],
        },
    )
    assert response.status_code == 200, response.text
    return response


def _working_draft_context_query(block_id: UUID, working_draft: dict[str, Any]) -> str:
    return (
        f"mode=preview&block_id={block_id}&working_draft=true"
        f"&working_draft_id={working_draft['id']}"
        f"&working_draft_token={working_draft['review_token']}"
    )


def _publish_assignment_preview_version(
    client,
    block_id: UUID,
    *,
    accepted_version_id: UUID | str,
    confirmed_force_release_confirmation_keys: list[str] | None = None,
):
    if confirmed_force_release_confirmation_keys is None:
        accepted_plan = _assignment_plan_payload(
            _get_assignment_preview_snapshot(
                client,
                block_id,
                accepted_version_id=UUID(str(accepted_version_id)),
            )
        )
        confirmed_force_release_confirmation_keys = (
            accepted_plan.get("publish_preview") or {}
        ).get(
            "force_release_required_confirmation_keys",
            [],
        )
    response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/versions/{accepted_version_id}/publish",
        json={
            "confirmed_force_release_confirmation_keys": (
                confirmed_force_release_confirmation_keys
            ),
        },
    )
    assert response.status_code == 200, response.text
    return response


def _publish_assignment_preview(
    client,
    block_id: UUID,
    *,
    preview_payload: dict[str, Any] | None = None,
):
    if preview_payload is None:
        preview_payload = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    accept_response = _save_assignment_preview_version(client, block_id, preview_payload)
    accepted_plan = _assignment_plan_payload(accept_response)
    accepted_version_id = accepted_plan["selected_accepted_version"]["id"]
    force_release_required_confirmation_keys = (
        (accepted_plan.get("publish_preview") or {}).get("force_release_required_confirmation_keys")
        or (preview_payload.get("publish_preview") or {}).get(
            "force_release_required_confirmation_keys"
        )
        or []
    )
    return _publish_assignment_preview_version(
        client,
        block_id,
        accepted_version_id=accepted_version_id,
        confirmed_force_release_confirmation_keys=force_release_required_confirmation_keys,
    )


def _publish_assignments_for_block(client, block_id: UUID) -> None:
    preview_payload = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    _close_block(client, block_id)
    _publish_assignment_preview(client, block_id, preview_payload=preview_payload)


def _workspace_case_task_card(case_item: dict[str, Any], role: str) -> dict[str, Any]:
    return next(card for card in case_item["task_cards"] if card["role"] == role)


__all__ = [name for name in globals() if not name.startswith("__")]
