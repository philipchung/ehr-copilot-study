"""Finding visibility helpers for lifecycle projections."""

from __future__ import annotations

from .enums import SecondaryWorkflowFindingOwner, SecondaryWorkflowFindingSeverity
from .facts import SecondaryRoleSlotFacts
from .findings import SecondaryRoleSlotFinding
from .release_policy import LifecycleActorRole

PROJECTION_ACTOR_ROLES = frozenset(("admin", "reviewer", "system"))


def visible_findings_for_context(
    facts: SecondaryRoleSlotFacts,
    *,
    actor_role: LifecycleActorRole,
    actor_user_id,
    include_diagnostics: bool = False,
    findings: tuple[SecondaryRoleSlotFinding, ...] | None = None,
) -> tuple[SecondaryRoleSlotFinding, ...]:
    finding_set = facts.findings if findings is None else findings
    if actor_role not in PROJECTION_ACTOR_ROLES:
        return non_actor_specific_findings(finding_set)
    if actor_role == "system" or (actor_role == "admin" and include_diagnostics):
        return finding_set

    visible: list[SecondaryRoleSlotFinding] = []
    for finding in finding_set:
        if finding.severity == SecondaryWorkflowFindingSeverity.BLOCKED:
            visible.append(finding)
        elif finding.owner == SecondaryWorkflowFindingOwner.SYSTEM:
            visible.append(finding)
        elif finding.owner == SecondaryWorkflowFindingOwner.NONE:
            visible.append(finding)
        elif actor_role == "admin" and finding.owner == SecondaryWorkflowFindingOwner.ADMIN:
            visible.append(finding)
        elif (
            actor_role == "reviewer"
            and finding.owner == SecondaryWorkflowFindingOwner.REVIEWER
            and actor_user_id == facts.assignee_user_id
        ):
            visible.append(finding)
    return tuple(visible)


def non_actor_specific_findings(
    findings: tuple[SecondaryRoleSlotFinding, ...],
) -> tuple[SecondaryRoleSlotFinding, ...]:
    return tuple(
        finding
        for finding in findings
        if finding.severity == SecondaryWorkflowFindingSeverity.BLOCKED
        or finding.owner
        in {
            SecondaryWorkflowFindingOwner.SYSTEM,
            SecondaryWorkflowFindingOwner.NONE,
        }
    )
