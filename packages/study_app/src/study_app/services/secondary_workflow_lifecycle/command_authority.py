"""Command authority helpers for secondary workflow lifecycle actions."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from uuid import UUID

from study_app.models import StudyRole

from .facts import SecondaryRoleSlotFacts
from .keys import SECONDARY_ROLES


@dataclass(frozen=True, slots=True)
class SecondaryWorkflowRestrictionEffects:
    will_ensure_restrictions: bool
    ensure_count: int
    create_new_count: int
    reuse_existing_count: int
    restricted_user_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class _SecondaryWorkflowReleaseCommandAuthority:
    task_id: str
    task_uuid: UUID
    role: StudyRole
    assignment_decision_id: UUID
    task_work_artifact_id: UUID
    assignee_user_id: UUID
    authority_key: str


def release_restriction_effects_for_assignee(
    facts: SecondaryRoleSlotFacts,
    *,
    existing_restricted_user_ids: set[UUID],
) -> SecondaryWorkflowRestrictionEffects | None:
    if facts.role not in SECONDARY_ROLES or facts.assignee_user_id is None:
        return None
    already_restricted = facts.assignee_user_id in existing_restricted_user_ids
    return SecondaryWorkflowRestrictionEffects(
        will_ensure_restrictions=True,
        ensure_count=1,
        create_new_count=0 if already_restricted else 1,
        reuse_existing_count=1 if already_restricted else 0,
        restricted_user_ids=(facts.assignee_user_id,),
    )


def _release_command_authority_for_facts(
    facts: SecondaryRoleSlotFacts,
    *,
    restriction_effects: SecondaryWorkflowRestrictionEffects | None = None,
) -> _SecondaryWorkflowReleaseCommandAuthority | None:
    if (
        facts.public_task_id is None
        or facts.task_uuid is None
        or facts.current_assignment_id is None
        or facts.current_artifact_id is None
        or facts.assignee_user_id is None
    ):
        return None
    authority_key = _release_command_authority_key(
        task_id=facts.public_task_id,
        task_uuid=facts.task_uuid,
        role=facts.role,
        assignment_decision_id=facts.current_assignment_id,
        task_work_artifact_id=facts.current_artifact_id,
        assignee_user_id=facts.assignee_user_id,
        restriction_effects=restriction_effects,
    )
    return _SecondaryWorkflowReleaseCommandAuthority(
        task_id=facts.public_task_id,
        task_uuid=facts.task_uuid,
        role=facts.role,
        assignment_decision_id=facts.current_assignment_id,
        task_work_artifact_id=facts.current_artifact_id,
        assignee_user_id=facts.assignee_user_id,
        authority_key=authority_key,
    )


def _release_command_authority_key(
    *,
    task_id: str,
    task_uuid: UUID,
    role: StudyRole,
    assignment_decision_id: UUID,
    task_work_artifact_id: UUID,
    assignee_user_id: UUID,
    restriction_effects: SecondaryWorkflowRestrictionEffects | None,
) -> str:
    payload = {
        "version": 1,
        "task_id": task_id,
        "task_uuid": str(task_uuid),
        "role": role.value,
        "assignment_decision_id": str(assignment_decision_id),
        "task_work_artifact_id": str(task_work_artifact_id),
        "assignee_user_id": str(assignee_user_id),
        "restriction_effects": _restriction_effects_shape(restriction_effects),
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return f"secondary-release:v1:{digest}"


def _restriction_effects_shape(
    effects: SecondaryWorkflowRestrictionEffects | None,
) -> dict[str, object] | None:
    if effects is None:
        return None
    return {
        "will_ensure_restrictions": effects.will_ensure_restrictions,
        "ensure_count": effects.ensure_count,
        "create_new_count": effects.create_new_count,
        "reuse_existing_count": effects.reuse_existing_count,
        "restricted_user_ids": sorted(str(user_id) for user_id in effects.restricted_user_ids),
    }


__all__ = [
    "SecondaryWorkflowRestrictionEffects",
    "release_restriction_effects_for_assignee",
]
