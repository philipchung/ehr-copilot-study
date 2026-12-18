"""Filter-oriented projection contract for secondary workflow lifecycle slots.

This module defines the internal row shape broad admin query surfaces should
eventually produce from SQL or a materialized lifecycle summary. For now it is a
contract and parity target derived from canonical slot facts plus explicit
adapter findings; full lifecycle projections are accepted only as parity inputs.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from study_app.models import StudyRole

from .enums import (
    SecondaryWorkflowFindingCategory,
    SecondaryWorkflowFindingCode,
    SecondaryWorkflowFindingSeverity,
)
from .facts import SecondaryRoleSlotFacts
from .finding_visibility import visible_findings_for_context
from .findings import (
    FindingSummaryStatus,
    SecondaryRoleSlotFinding,
    summarize_findings,
)
from .projection import ProjectionContext, SecondaryRoleSlotProjection

SecondaryWorkflowPublicAdminActionStatus = Literal[
    "none",
    "needs_reassignment",
    "assignment_concern_escalated",
    "protocol_deviation",
]
SecondaryWorkflowInternalAdminActionStatus = Literal[
    "none",
    "needs_reassignment",
    "assignment_concern_escalated",
    "protocol_deviation",
    "lifecycle_issue",
]
PublicLifecycleIssueVisibilityStatus = Literal["none", "visible"]
InternalLifecycleIssueVisibilityStatus = Literal["none", "visible", "hidden"]


_PRIMARY_CODE_TO_ADMIN_ACTION: dict[
    SecondaryWorkflowFindingCode,
    SecondaryWorkflowInternalAdminActionStatus,
] = {
    SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT: "needs_reassignment",
    SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_ESCALATED: ("assignment_concern_escalated"),
    SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED: "protocol_deviation",
}
QUERY_PROJECTION_MATERIALIZED_FIELDS = (
    "case_id",
    "role",
    "task_uuid",
    "visible_finding_status",
    "visible_primary_finding_code",
    "visible_finding_categories",
    "public_admin_action_status",
    "public_lifecycle_issue_status",
    "has_visible_lifecycle_finding",
    "has_visible_lifecycle_action",
    "has_visible_needs_reassignment",
    "has_visible_assignment_concern_escalated",
    "has_visible_protocol_deviation",
    "has_visible_blocking_integrity",
    "has_visible_lifecycle_issue",
    "internal_finding_status",
    "internal_primary_finding_code",
    "internal_finding_categories",
    "internal_admin_action_status",
    "internal_lifecycle_issue_status",
    "has_internal_lifecycle_finding",
    "has_internal_lifecycle_action",
    "has_internal_needs_reassignment",
    "has_internal_assignment_concern_escalated",
    "has_internal_protocol_deviation",
    "has_internal_blocking_integrity",
    "has_internal_pending_reviewer_concern",
    "has_internal_lifecycle_issue",
    "visible_admin_action_sort_priority",
)
_ADMIN_ACTION_SORT_PRIORITY: dict[SecondaryWorkflowInternalAdminActionStatus, int] = {
    "lifecycle_issue": 0,
    "needs_reassignment": 1,
    "assignment_concern_escalated": 2,
    "protocol_deviation": 3,
    "none": 100,
}


@dataclass(frozen=True, slots=True)
class SecondaryRoleSlotQueryProjection:
    case_id: UUID
    role: StudyRole
    task_uuid: UUID | None
    visible_finding_status: FindingSummaryStatus
    visible_primary_finding_code: SecondaryWorkflowFindingCode | None
    visible_finding_categories: tuple[SecondaryWorkflowFindingCategory, ...]
    public_admin_action_status: SecondaryWorkflowPublicAdminActionStatus
    public_lifecycle_issue_status: PublicLifecycleIssueVisibilityStatus
    has_visible_lifecycle_finding: bool
    has_visible_lifecycle_action: bool
    has_visible_needs_reassignment: bool
    has_visible_assignment_concern_escalated: bool
    has_visible_protocol_deviation: bool
    has_visible_blocking_integrity: bool
    has_visible_lifecycle_issue: bool
    internal_finding_status: FindingSummaryStatus
    internal_primary_finding_code: SecondaryWorkflowFindingCode | None
    internal_finding_categories: tuple[SecondaryWorkflowFindingCategory, ...]
    internal_admin_action_status: SecondaryWorkflowInternalAdminActionStatus
    internal_lifecycle_issue_status: InternalLifecycleIssueVisibilityStatus
    has_internal_lifecycle_finding: bool
    has_internal_lifecycle_action: bool
    has_internal_needs_reassignment: bool
    has_internal_assignment_concern_escalated: bool
    has_internal_protocol_deviation: bool
    has_internal_blocking_integrity: bool
    has_internal_pending_reviewer_concern: bool
    has_internal_lifecycle_issue: bool
    visible_admin_action_sort_priority: int


def query_projection_from_slot_projection(
    projection: SecondaryRoleSlotProjection,
    *,
    context: ProjectionContext,
    adapter_findings: Iterable[SecondaryRoleSlotFinding] = (),
) -> SecondaryRoleSlotQueryProjection:
    return query_projection_from_facts(
        projection.facts,
        context=context,
        adapter_findings=adapter_findings,
    )


def query_projection_from_facts(
    facts: SecondaryRoleSlotFacts,
    *,
    context: ProjectionContext,
    adapter_findings: Iterable[SecondaryRoleSlotFinding] = (),
) -> SecondaryRoleSlotQueryProjection:
    _validate_admin_query_projection_context(context)
    adapter_finding_tuple = tuple(adapter_findings)
    all_finding_tuple = (*facts.findings, *adapter_finding_tuple)
    visible_findings = visible_findings_for_context(
        facts,
        actor_role=context.actor_role,
        actor_user_id=context.actor_user_id,
        include_diagnostics=False,
        findings=all_finding_tuple,
    )
    return _query_projection_from_findings(
        facts,
        visible_findings=visible_findings,
        all_findings=all_finding_tuple,
    )


def query_projection_matches_slot_admin_action(
    projection: SecondaryRoleSlotQueryProjection,
    admin_action: str | None,
) -> bool:
    admin_action = normalize_admin_action_filter(admin_action)
    if admin_action in {None, "", "all"}:
        return True
    has_public_action = (
        projection.has_visible_needs_reassignment
        or projection.has_visible_assignment_concern_escalated
        or projection.has_visible_protocol_deviation
    )
    if admin_action in {"none", "no_action"}:
        return not has_public_action
    if admin_action == "action_required":
        return has_public_action
    if admin_action == "needs_reassignment":
        return projection.has_visible_needs_reassignment
    if admin_action == "assignment_concern_escalated":
        return projection.has_visible_assignment_concern_escalated
    if admin_action == "protocol_deviation":
        return projection.has_visible_protocol_deviation
    if admin_action == "lifecycle_issue":
        return projection.has_visible_lifecycle_issue
    return False


def query_case_matches_admin_action(
    slot_projections: Iterable[SecondaryRoleSlotQueryProjection],
    admin_action: str | None,
    *,
    has_case_level_protocol_deviation: bool = False,
) -> bool:
    admin_action = normalize_admin_action_filter(admin_action)
    slots = tuple(slot_projections)
    if admin_action in {None, "", "all"}:
        return True
    has_reassignment = any(slot.has_visible_needs_reassignment for slot in slots)
    has_escalated = any(slot.has_visible_assignment_concern_escalated for slot in slots)
    has_protocol = has_case_level_protocol_deviation or any(
        slot.has_visible_protocol_deviation for slot in slots
    )
    has_lifecycle_issue = any(slot.has_visible_lifecycle_issue for slot in slots)
    has_public_action = has_reassignment or has_escalated or has_protocol
    if admin_action in {"none", "no_action"}:
        return not has_public_action
    if admin_action == "action_required":
        return has_public_action
    if admin_action == "needs_reassignment":
        return has_reassignment
    if admin_action == "assignment_concern_escalated":
        return has_escalated
    if admin_action == "protocol_deviation":
        return has_protocol
    if admin_action == "lifecycle_issue":
        return has_lifecycle_issue
    if admin_action == "multiple":
        return (
            sum(
                (
                    has_reassignment,
                    has_escalated,
                    has_protocol,
                )
            )
            > 1
        )
    return False


def normalize_admin_action_filter(admin_action: str | None) -> str | None:
    if admin_action == "none":
        return "no_action"
    return admin_action


def _query_projection_from_findings(
    facts: SecondaryRoleSlotFacts,
    *,
    visible_findings: Iterable[SecondaryRoleSlotFinding],
    all_findings: Iterable[SecondaryRoleSlotFinding],
) -> SecondaryRoleSlotQueryProjection:
    visible_finding_tuple = tuple(visible_findings)
    all_finding_tuple = tuple(all_findings)
    visible_finding_summary = summarize_findings(visible_finding_tuple)
    internal_finding_summary = summarize_findings(all_finding_tuple)
    internal_admin_action_status = _admin_action_status_from_primary_code(
        internal_finding_summary.status,
        internal_finding_summary.primary_code,
    )
    visible_admin_action_status = _admin_action_status_from_primary_code(
        visible_finding_summary.status,
        visible_finding_summary.primary_code,
    )
    public_admin_action_status = _public_admin_action_status(visible_admin_action_status)
    visible_finding_codes = {finding.code for finding in visible_finding_tuple}
    internal_finding_codes = {finding.code for finding in all_finding_tuple}
    has_visible_blocking_integrity = any(
        finding.severity == SecondaryWorkflowFindingSeverity.BLOCKED
        and finding.category == SecondaryWorkflowFindingCategory.INTEGRITY
        for finding in visible_finding_tuple
    )
    has_internal_blocking_integrity = any(
        finding.severity == SecondaryWorkflowFindingSeverity.BLOCKED
        and finding.category == SecondaryWorkflowFindingCategory.INTEGRITY
        for finding in all_finding_tuple
    )
    has_visible_lifecycle_issue = visible_admin_action_status == "lifecycle_issue"
    has_internal_lifecycle_issue = internal_admin_action_status == "lifecycle_issue"
    return SecondaryRoleSlotQueryProjection(
        case_id=facts.case_id,
        role=facts.role,
        task_uuid=facts.task_uuid,
        visible_finding_status=visible_finding_summary.status,
        visible_primary_finding_code=visible_finding_summary.primary_code,
        visible_finding_categories=visible_finding_summary.categories,
        internal_finding_status=internal_finding_summary.status,
        internal_primary_finding_code=internal_finding_summary.primary_code,
        internal_finding_categories=internal_finding_summary.categories,
        public_admin_action_status=public_admin_action_status,
        internal_admin_action_status=internal_admin_action_status,
        public_lifecycle_issue_status=("visible" if has_visible_lifecycle_issue else "none"),
        internal_lifecycle_issue_status=_internal_lifecycle_issue_status(
            has_visible_lifecycle_issue=has_visible_lifecycle_issue,
            has_internal_lifecycle_issue=has_internal_lifecycle_issue,
        ),
        has_visible_lifecycle_finding=bool(visible_finding_tuple),
        has_visible_lifecycle_action=visible_finding_summary.status != "none",
        has_internal_lifecycle_finding=bool(all_finding_tuple),
        has_internal_lifecycle_action=internal_finding_summary.status != "none",
        has_visible_needs_reassignment=(
            SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT in visible_finding_codes
        ),
        has_visible_assignment_concern_escalated=(
            SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_ESCALATED in visible_finding_codes
        ),
        has_visible_protocol_deviation=(
            SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED in visible_finding_codes
        ),
        has_visible_blocking_integrity=has_visible_blocking_integrity,
        has_visible_lifecycle_issue=has_visible_lifecycle_issue,
        has_internal_needs_reassignment=(
            SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT in internal_finding_codes
        ),
        has_internal_assignment_concern_escalated=(
            SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_ESCALATED in internal_finding_codes
        ),
        has_internal_protocol_deviation=(
            SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED in internal_finding_codes
        ),
        has_internal_blocking_integrity=has_internal_blocking_integrity,
        has_internal_pending_reviewer_concern=(
            SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_PENDING in internal_finding_codes
        ),
        has_internal_lifecycle_issue=has_internal_lifecycle_issue,
        visible_admin_action_sort_priority=_ADMIN_ACTION_SORT_PRIORITY[visible_admin_action_status],
    )


def query_projections_from_slot_projections(
    projections: dict[object, SecondaryRoleSlotProjection],
) -> dict[object, SecondaryRoleSlotQueryProjection]:
    return {
        key: query_projection_from_slot_projection(
            projection,
            context=ProjectionContext(
                actor_user_id=None,
                actor_role="admin",
                surface="live_row",
            ),
        )
        for key, projection in projections.items()
    }


def _validate_admin_query_projection_context(context: ProjectionContext) -> None:
    if context.actor_role != "admin" or context.actor_user_id is not None:
        raise ValueError("Secondary workflow query projection is admin-query/public-bucket only")
    if context.include_diagnostics:
        raise ValueError("Secondary workflow query projection does not accept diagnostic contexts")


def _admin_action_status_from_primary_code(
    finding_status: FindingSummaryStatus,
    primary_code: SecondaryWorkflowFindingCode | None,
) -> SecondaryWorkflowInternalAdminActionStatus:
    if finding_status == "none":
        return "none"
    if primary_code is None:
        return "lifecycle_issue"
    return _PRIMARY_CODE_TO_ADMIN_ACTION.get(primary_code, "lifecycle_issue")


def _public_admin_action_status(
    status: SecondaryWorkflowInternalAdminActionStatus,
) -> SecondaryWorkflowPublicAdminActionStatus:
    if status == "lifecycle_issue":
        return "none"
    return status


def _internal_lifecycle_issue_status(
    *,
    has_visible_lifecycle_issue: bool,
    has_internal_lifecycle_issue: bool,
) -> InternalLifecycleIssueVisibilityStatus:
    if has_visible_lifecycle_issue:
        return "visible"
    if has_internal_lifecycle_issue:
        return "hidden"
    return "none"
