"""Finding models and helpers for secondary workflow lifecycle."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from .enums import (
    SecondaryWorkflowFindingCategory,
    SecondaryWorkflowFindingCode,
    SecondaryWorkflowFindingOwner,
    SecondaryWorkflowFindingRepairability,
    SecondaryWorkflowFindingSeverity,
)

FindingContextValue = str | int | UUID | None
FindingSummaryStatus = Literal["none", "action_required", "blocked"]


@dataclass(frozen=True, slots=True)
class SecondaryRoleSlotFinding:
    code: SecondaryWorkflowFindingCode
    category: SecondaryWorkflowFindingCategory
    severity: SecondaryWorkflowFindingSeverity
    owner: SecondaryWorkflowFindingOwner
    repairability: SecondaryWorkflowFindingRepairability = (
        SecondaryWorkflowFindingRepairability.NOT_REPAIRABLE
    )
    entity_ids: Mapping[str, UUID] = field(default_factory=dict)
    context: Mapping[str, FindingContextValue] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SecondaryRoleSlotFindingSummary:
    status: FindingSummaryStatus
    primary_code: SecondaryWorkflowFindingCode | None
    categories: tuple[SecondaryWorkflowFindingCategory, ...]


_FINDING_PRIORITY: dict[
    tuple[SecondaryWorkflowFindingSeverity, SecondaryWorkflowFindingCategory], int
] = {
    (
        SecondaryWorkflowFindingSeverity.BLOCKED,
        SecondaryWorkflowFindingCategory.INTEGRITY,
    ): 0,
    (
        SecondaryWorkflowFindingSeverity.BLOCKED,
        SecondaryWorkflowFindingCategory.CONCERN,
    ): 1,
    (
        SecondaryWorkflowFindingSeverity.BLOCKED,
        SecondaryWorkflowFindingCategory.REASSIGNMENT,
    ): 2,
    (
        SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
        SecondaryWorkflowFindingCategory.CONCERN,
    ): 3,
    (
        SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
        SecondaryWorkflowFindingCategory.REASSIGNMENT,
    ): 4,
    (
        SecondaryWorkflowFindingSeverity.ACTION_REQUIRED,
        SecondaryWorkflowFindingCategory.PROTOCOL,
    ): 5,
    (
        SecondaryWorkflowFindingSeverity.INFO,
        SecondaryWorkflowFindingCategory.PROTOCOL,
    ): 6,
}


def summarize_findings(
    findings: tuple[SecondaryRoleSlotFinding, ...],
) -> SecondaryRoleSlotFindingSummary:
    status: FindingSummaryStatus = "none"
    if any(finding.severity == SecondaryWorkflowFindingSeverity.BLOCKED for finding in findings):
        status = "blocked"
    elif any(
        finding.severity == SecondaryWorkflowFindingSeverity.ACTION_REQUIRED for finding in findings
    ):
        status = "action_required"

    primary = min(
        findings,
        key=lambda finding: _FINDING_PRIORITY.get((finding.severity, finding.category), 100),
        default=None,
    )
    categories = tuple(dict.fromkeys(finding.category for finding in findings))
    return SecondaryRoleSlotFindingSummary(
        status=status,
        primary_code=primary.code if primary is not None else None,
        categories=categories,
    )


_ISSUE_MAPPING: dict[
    str,
    tuple[
        SecondaryWorkflowFindingCode,
        SecondaryWorkflowFindingRepairability,
    ],
] = {
    "assigned_task_missing_current_assignment_pointer": (
        SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "assigned_task_missing_current_artifact_pointer": (
        SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "unassigned_task_has_current_assignment": (
        SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "unassigned_task_has_current_artifact": (
        SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "task_current_assignment_missing": (
        SecondaryWorkflowFindingCode.ASSIGNMENT_MISSING,
        SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
    ),
    "task_current_assignment_ended": (
        SecondaryWorkflowFindingCode.ACTIVE_ASSIGNMENT_NOT_CURRENT,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "active_assignment_ended": (
        SecondaryWorkflowFindingCode.ACTIVE_ASSIGNMENT_NOT_CURRENT,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "assigned_task_missing_active_assignment": (
        SecondaryWorkflowFindingCode.ASSIGNMENT_MISSING,
        SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
    ),
    "unassigned_task_has_active_assignment": (
        SecondaryWorkflowFindingCode.ACTIVE_ASSIGNMENT_NOT_CURRENT,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "active_assignment_on_released_task": (
        SecondaryWorkflowFindingCode.ACTIVE_ASSIGNMENT_NOT_CURRENT,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "released_task_has_assignee": (
        SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "duplicate_active_assignments_by_task": (
        SecondaryWorkflowFindingCode.DUPLICATE_ACTIVE_ASSIGNMENT,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "duplicate_active_assignments_by_case_role": (
        SecondaryWorkflowFindingCode.DUPLICATE_ACTIVE_ASSIGNMENT,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "current_assignment_mismatch": (
        SecondaryWorkflowFindingCode.ACTIVE_ASSIGNMENT_NOT_CURRENT,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "active_assignment_not_current": (
        SecondaryWorkflowFindingCode.ACTIVE_ASSIGNMENT_NOT_CURRENT,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "active_assignment_assignee_mismatch": (
        SecondaryWorkflowFindingCode.ACTIVE_ASSIGNMENT_ASSIGNEE_MISMATCH,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "active_assignment_case_mismatch": (
        SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
        SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
    ),
    "active_assignment_role_mismatch": (
        SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
        SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
    ),
    "active_assignment_task_mismatch": (
        SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
        SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
    ),
    "active_assignment_invalid_role": (
        SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
        SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
    ),
    "current_artifact_missing": (
        SecondaryWorkflowFindingCode.ARTIFACT_MISSING,
        SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
    ),
    "current_artifact_pointer_mismatch": (
        SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "current_artifact_assignment_missing": (
        SecondaryWorkflowFindingCode.ARTIFACT_ASSIGNMENT_MISMATCH,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "current_artifact_assignment_mismatch": (
        SecondaryWorkflowFindingCode.ARTIFACT_ASSIGNMENT_MISMATCH,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "active_assignment_artifact_mismatch": (
        SecondaryWorkflowFindingCode.ARTIFACT_ASSIGNMENT_MISMATCH,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "current_artifact_owner_mismatch": (
        SecondaryWorkflowFindingCode.CURRENT_ARTIFACT_OWNER_MISMATCH,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "current_artifact_status_mismatch": (
        SecondaryWorkflowFindingCode.ARTIFACT_STATUS_MISMATCH,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "task_terminal_timestamp_status_mismatch": (
        SecondaryWorkflowFindingCode.ARTIFACT_STATUS_MISMATCH,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
    "current_artifact_case_mismatch": (
        SecondaryWorkflowFindingCode.ARTIFACT_ASSIGNMENT_MISMATCH,
        SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
    ),
    "current_artifact_role_mismatch": (
        SecondaryWorkflowFindingCode.ARTIFACT_ASSIGNMENT_MISMATCH,
        SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
    ),
    "current_artifact_task_mismatch": (
        SecondaryWorkflowFindingCode.ARTIFACT_ASSIGNMENT_MISMATCH,
        SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
    ),
    "current_artifact_invalid_role": (
        SecondaryWorkflowFindingCode.ARTIFACT_ASSIGNMENT_MISMATCH,
        SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
    ),
    "task_invalid_status": (
        SecondaryWorkflowFindingCode.TASK_STATUS_INVALID,
        SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
    ),
    "stale_concern_ownership": (
        SecondaryWorkflowFindingCode.STALE_CONCERN_OWNERSHIP,
        SecondaryWorkflowFindingRepairability.AUTO_REPAIRABLE,
    ),
    "active_concern_reviewer_mismatch": (
        SecondaryWorkflowFindingCode.STALE_CONCERN_OWNERSHIP,
        SecondaryWorkflowFindingRepairability.AUTO_REPAIRABLE,
    ),
    "active_concern_on_released_task": (
        SecondaryWorkflowFindingCode.STALE_CONCERN_OWNERSHIP,
        SecondaryWorkflowFindingRepairability.AUTO_REPAIRABLE,
    ),
    "released_concern_task_still_assigned_to_reviewer": (
        SecondaryWorkflowFindingCode.STALE_CONCERN_OWNERSHIP,
        SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE,
    ),
}


def map_ownership_issue_to_finding(
    source_issue: str,
    *,
    entity_ids: Mapping[str, UUID],
    context: Mapping[str, FindingContextValue] | None = None,
) -> SecondaryRoleSlotFinding:
    code, repairability = _ISSUE_MAPPING.get(
        source_issue,
        (
            SecondaryWorkflowFindingCode.OWNERSHIP_POINTER_MISMATCH,
            SecondaryWorkflowFindingRepairability.MANUAL_ONLY,
        ),
    )
    return SecondaryRoleSlotFinding(
        code=code,
        category=SecondaryWorkflowFindingCategory.INTEGRITY,
        severity=SecondaryWorkflowFindingSeverity.BLOCKED,
        owner=SecondaryWorkflowFindingOwner.SYSTEM,
        repairability=repairability,
        entity_ids=dict(entity_ids),
        context={"source_issue": source_issue, **dict(context or {})},
    )
