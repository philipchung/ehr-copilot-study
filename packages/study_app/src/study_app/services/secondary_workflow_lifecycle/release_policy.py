"""Release policy for secondary workflow lifecycle projections."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from study_app.models import StudyRole

from .command_authority import (
    SecondaryWorkflowRestrictionEffects,
    _release_command_authority_for_facts,
)
from .enums import (
    ConcernState,
    OwnershipState,
    SecondaryWorkflowFindingSeverity,
    SecondaryWorkflowReleaseKind,
    SecondaryWorkflowReleaseReasonCode,
    WorkState,
)
from .keys import SECONDARY_ROLES

if TYPE_CHECKING:
    from .facts import SecondaryRoleSlotFacts

ReleasePolicyName = Literal["admin_generic_release", "reviewer_initiated_release"]
LifecycleActorRole = Literal["admin", "reviewer", "system"]
LifecycleSurface = Literal[
    "detail",
    "card",
    "live_row",
    "release_dialog",
    "bulk_preview",
    "release_and_block_conflict_preview",
]
AdminReleaseCommandSurface = Literal[
    "release_dialog",
    "bulk_preview",
    "release_and_block_conflict_preview",
]
RESTRICTION_EFFECT_SURFACES = frozenset(
    {"release_dialog", "bulk_preview", "release_and_block_conflict_preview"}
)
_RELEASE_POLICY_NAMES = frozenset(("admin_generic_release", "reviewer_initiated_release"))
_LIFECYCLE_SURFACES = frozenset(
    (
        "detail",
        "card",
        "live_row",
        "release_dialog",
        "bulk_preview",
        "release_and_block_conflict_preview",
    )
)
_POLICY_ACTOR_ROLES = {
    "admin_generic_release": frozenset(("admin", "system")),
    "reviewer_initiated_release": frozenset(("reviewer",)),
}


def release_surface_includes_restriction_effects(surface: LifecycleSurface | str) -> bool:
    return surface in RESTRICTION_EFFECT_SURFACES


@dataclass(frozen=True, slots=True)
class ReleasePolicyContext:
    actor_user_id: UUID | None
    actor_role: LifecycleActorRole
    policy: ReleasePolicyName
    surface: LifecycleSurface
    include_restriction_effects: bool = False
    restriction_effects: SecondaryWorkflowRestrictionEffects | None = None


@dataclass(frozen=True, slots=True)
class AdminReleaseCommandContract:
    surface: AdminReleaseCommandSurface
    include_restriction_effects: bool = True
    require_restriction_ensure: bool = True
    require_authority_key: bool = True


RELEASE_DIALOG_ADMIN_RELEASE_CONTRACT = AdminReleaseCommandContract(
    surface="release_dialog",
)
BULK_PREVIEW_ADMIN_RELEASE_CONTRACT = AdminReleaseCommandContract(
    surface="bulk_preview",
)
RELEASE_AND_BLOCK_CONFLICT_PREVIEW_ADMIN_RELEASE_CONTRACT = AdminReleaseCommandContract(
    surface="release_and_block_conflict_preview",
)


@dataclass(frozen=True, slots=True)
class SecondaryWorkflowReleaseAction:
    kind: SecondaryWorkflowReleaseKind
    task_id: str | None
    task_uuid: UUID | None
    role: StudyRole
    assignment_decision_id: UUID | None = None
    task_work_artifact_id: UUID | None = None
    assignee_user_id: UUID | None = None
    authority_key: str | None = None
    reason_code: SecondaryWorkflowReleaseReasonCode | None = None
    reason: str | None = None
    restriction_effects: SecondaryWorkflowRestrictionEffects | None = None


def _action(
    *,
    kind: SecondaryWorkflowReleaseKind,
    facts: SecondaryRoleSlotFacts,
    reason_code: SecondaryWorkflowReleaseReasonCode | None = None,
    restriction_effects: SecondaryWorkflowRestrictionEffects | None = None,
    include_task_target: bool = True,
) -> SecondaryWorkflowReleaseAction:
    has_complete_task_target = facts.public_task_id is not None and facts.task_uuid is not None
    expose_task_target = include_task_target and has_complete_task_target
    command_authority = (
        _release_command_authority_for_facts(facts, restriction_effects=restriction_effects)
        if expose_task_target and kind == SecondaryWorkflowReleaseKind.ENABLED
        else None
    )
    return SecondaryWorkflowReleaseAction(
        kind=kind,
        task_id=facts.public_task_id if expose_task_target else None,
        task_uuid=facts.task_uuid if expose_task_target else None,
        role=facts.role,
        assignment_decision_id=facts.current_assignment_id if expose_task_target else None,
        task_work_artifact_id=facts.current_artifact_id if expose_task_target else None,
        assignee_user_id=facts.assignee_user_id if expose_task_target else None,
        authority_key=command_authority.authority_key if command_authority else None,
        reason_code=reason_code,
        reason=None,
        restriction_effects=restriction_effects,
    )


def release_action_for_slot(
    facts: SecondaryRoleSlotFacts,
    *,
    context: ReleasePolicyContext,
) -> SecondaryWorkflowReleaseAction:
    if context.policy not in _RELEASE_POLICY_NAMES:
        return _action(
            kind=SecondaryWorkflowReleaseKind.DISABLED,
            facts=facts,
            reason_code=SecondaryWorkflowReleaseReasonCode.BAD_REQUEST,
        )
    if context.actor_role not in _POLICY_ACTOR_ROLES[context.policy]:
        return _action(
            kind=SecondaryWorkflowReleaseKind.DISABLED,
            facts=facts,
            reason_code=SecondaryWorkflowReleaseReasonCode.BAD_REQUEST,
        )
    if context.surface not in _LIFECYCLE_SURFACES:
        return _action(
            kind=SecondaryWorkflowReleaseKind.DISABLED,
            facts=facts,
            reason_code=SecondaryWorkflowReleaseReasonCode.BAD_REQUEST,
        )
    if facts.role not in SECONDARY_ROLES:
        return _action(
            kind=SecondaryWorkflowReleaseKind.NOT_APPLICABLE,
            facts=facts,
            reason_code=SecondaryWorkflowReleaseReasonCode.UNSUPPORTED_ROLE,
            include_task_target=False,
        )
    if facts.task_uuid is None:
        return _action(
            kind=SecondaryWorkflowReleaseKind.NO_TARGET,
            facts=facts,
            reason_code=SecondaryWorkflowReleaseReasonCode.TASK_MISSING,
        )
    if facts.public_task_id is None:
        return _action(
            kind=SecondaryWorkflowReleaseKind.DISABLED,
            facts=facts,
            reason_code=SecondaryWorkflowReleaseReasonCode.OWNERSHIP_INCONSISTENT,
        )
    if any(
        finding.severity == SecondaryWorkflowFindingSeverity.BLOCKED for finding in facts.findings
    ):
        return _action(
            kind=SecondaryWorkflowReleaseKind.DISABLED,
            facts=facts,
            reason_code=SecondaryWorkflowReleaseReasonCode.OWNERSHIP_INCONSISTENT,
        )
    if facts.work_state == WorkState.TERMINAL:
        return _action(
            kind=SecondaryWorkflowReleaseKind.DISABLED,
            facts=facts,
            reason_code=SecondaryWorkflowReleaseReasonCode.TASK_TERMINAL,
        )
    if facts.ownership_state == OwnershipState.UNASSIGNED:
        return _action(
            kind=SecondaryWorkflowReleaseKind.DISABLED,
            facts=facts,
            reason_code=SecondaryWorkflowReleaseReasonCode.TASK_NOT_ASSIGNED,
        )
    if context.policy == "admin_generic_release" and facts.concern_state != ConcernState.NONE:
        return _action(
            kind=SecondaryWorkflowReleaseKind.DISABLED,
            facts=facts,
            reason_code=SecondaryWorkflowReleaseReasonCode.ASSIGNMENT_CONCERN_ACTIVE,
        )
    if (
        context.policy == "reviewer_initiated_release"
        and facts.concern_state != ConcernState.PENDING_REVIEWER_RESPONSE
    ):
        return _action(
            kind=SecondaryWorkflowReleaseKind.DISABLED,
            facts=facts,
            reason_code=(
                SecondaryWorkflowReleaseReasonCode.ASSIGNMENT_CONCERN_REQUIRED
                if facts.concern_state == ConcernState.NONE
                else SecondaryWorkflowReleaseReasonCode.PERMISSION_DENIED
            ),
        )
    if context.policy == "reviewer_initiated_release" and context.actor_user_id is None:
        return _action(
            kind=SecondaryWorkflowReleaseKind.DISABLED,
            facts=facts,
            reason_code=SecondaryWorkflowReleaseReasonCode.PERMISSION_DENIED,
        )
    if (
        context.policy == "reviewer_initiated_release"
        and context.actor_user_id != facts.assignee_user_id
    ):
        return _action(
            kind=SecondaryWorkflowReleaseKind.DISABLED,
            facts=facts,
            reason_code=SecondaryWorkflowReleaseReasonCode.PERMISSION_DENIED,
        )
    return _action(
        kind=SecondaryWorkflowReleaseKind.ENABLED,
        facts=facts,
        restriction_effects=(
            context.restriction_effects
            if context.include_restriction_effects
            and release_surface_includes_restriction_effects(context.surface)
            else None
        ),
    )
