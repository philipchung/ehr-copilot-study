"""Projection helpers for secondary workflow lifecycle facts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast
from uuid import UUID

from .facts import SecondaryRoleSlotFacts
from .finding_visibility import visible_findings_for_context
from .findings import (
    SecondaryRoleSlotFinding,
    SecondaryRoleSlotFindingSummary,
    summarize_findings,
)
from .release_policy import (
    LifecycleActorRole,
    LifecycleSurface,
    ReleasePolicyContext,
    ReleasePolicyName,
    SecondaryWorkflowReleaseAction,
    SecondaryWorkflowRestrictionEffects,
    release_action_for_slot,
)


@dataclass(frozen=True, slots=True)
class ProjectionContext:
    actor_user_id: UUID | None
    actor_role: LifecycleActorRole
    surface: LifecycleSurface
    include_diagnostics: bool = False


_UNKNOWN_ACTOR_ROLE_RELEASE_POLICY = cast(
    ReleasePolicyName,
    "__unknown_projection_actor_role__",
)


@dataclass(frozen=True, slots=True)
class SecondaryRoleSlotProjection:
    facts: SecondaryRoleSlotFacts
    release_action: SecondaryWorkflowReleaseAction
    findings: tuple[SecondaryRoleSlotFinding, ...]
    finding_summary: SecondaryRoleSlotFindingSummary


def release_context_for_admin_surface(
    projection_context: ProjectionContext,
    *,
    include_restriction_effects: bool = False,
    restriction_effects: SecondaryWorkflowRestrictionEffects | None = None,
) -> ReleasePolicyContext:
    return ReleasePolicyContext(
        actor_user_id=projection_context.actor_user_id,
        actor_role=projection_context.actor_role,
        policy="admin_generic_release",
        surface=projection_context.surface,
        include_restriction_effects=include_restriction_effects,
        restriction_effects=restriction_effects,
    )


def release_context_for_reviewer_release(
    projection_context: ProjectionContext,
) -> ReleasePolicyContext:
    return ReleasePolicyContext(
        actor_user_id=projection_context.actor_user_id,
        actor_role=projection_context.actor_role,
        policy="reviewer_initiated_release",
        surface=projection_context.surface,
    )


def project_slot(
    facts: SecondaryRoleSlotFacts,
    *,
    context: ProjectionContext,
    release_context: ReleasePolicyContext | None = None,
    release_policy: ReleasePolicyName | None = None,
) -> SecondaryRoleSlotProjection:
    policy_context = _policy_context_for_projection(
        context,
        release_context=release_context,
        release_policy=release_policy,
    )
    findings = _projected_findings(facts, context)
    return SecondaryRoleSlotProjection(
        facts=facts,
        release_action=release_action_for_slot(facts, context=policy_context),
        findings=findings,
        finding_summary=summarize_findings(findings),
    )


def _default_release_policy(context: ProjectionContext) -> ReleasePolicyName:
    if context.actor_role == "reviewer":
        return "reviewer_initiated_release"
    if context.actor_role in {"admin", "system"}:
        return "admin_generic_release"
    return _UNKNOWN_ACTOR_ROLE_RELEASE_POLICY


def _policy_context_for_projection(
    context: ProjectionContext,
    *,
    release_context: ReleasePolicyContext | None,
    release_policy: ReleasePolicyName | None,
) -> ReleasePolicyContext:
    if release_context is None:
        return ReleasePolicyContext(
            actor_user_id=context.actor_user_id,
            actor_role=context.actor_role,
            policy=release_policy
            if release_policy is not None
            else _default_release_policy(context),
            surface=context.surface,
        )
    if release_policy is not None and release_context.policy != release_policy:
        return ReleasePolicyContext(
            actor_user_id=context.actor_user_id,
            actor_role=context.actor_role,
            policy=_UNKNOWN_ACTOR_ROLE_RELEASE_POLICY,
            surface=context.surface,
        )
    if (
        release_context.actor_user_id != context.actor_user_id
        or release_context.actor_role != context.actor_role
        or release_context.surface != context.surface
    ):
        return ReleasePolicyContext(
            actor_user_id=context.actor_user_id,
            actor_role=context.actor_role,
            policy=_UNKNOWN_ACTOR_ROLE_RELEASE_POLICY,
            surface=context.surface,
        )
    return release_context


def _projected_findings(
    facts: SecondaryRoleSlotFacts,
    context: ProjectionContext,
) -> tuple[SecondaryRoleSlotFinding, ...]:
    return visible_findings_for_context(
        facts,
        actor_role=context.actor_role,
        actor_user_id=context.actor_user_id,
        include_diagnostics=context.include_diagnostics,
    )
