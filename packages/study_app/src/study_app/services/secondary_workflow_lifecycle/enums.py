"""Enums for the secondary workflow lifecycle core."""

from __future__ import annotations

from enum import StrEnum


class OwnershipState(StrEnum):
    NO_TASK = "no_task"
    UNASSIGNED = "unassigned"
    ASSIGNED = "assigned"


class WorkState(StrEnum):
    NOT_STARTED = "not_started"
    ACTIVE = "active"
    TERMINAL = "terminal"
    UNKNOWN = "unknown"


class ConcernState(StrEnum):
    NONE = "none"
    PENDING_REVIEWER_RESPONSE = "pending_reviewer_response"
    ESCALATED_TO_ADMIN = "escalated_to_admin"


class SecondaryWorkflowFindingCategory(StrEnum):
    INTEGRITY = "integrity"
    CONCERN = "concern"
    REASSIGNMENT = "reassignment"
    PROTOCOL = "protocol"


class SecondaryWorkflowFindingSeverity(StrEnum):
    INFO = "info"
    ACTION_REQUIRED = "action_required"
    BLOCKED = "blocked"


class SecondaryWorkflowFindingOwner(StrEnum):
    REVIEWER = "reviewer"
    ADMIN = "admin"
    SYSTEM = "system"
    NONE = "none"


class SecondaryWorkflowFindingRepairability(StrEnum):
    NOT_REPAIRABLE = "not_repairable"
    AUTO_REPAIRABLE = "auto_repairable"
    OPERATOR_CONFIRMABLE = "operator_confirmable"
    MANUAL_ONLY = "manual_only"


class SecondaryWorkflowFindingCode(StrEnum):
    NEEDS_REASSIGNMENT = "needs_reassignment"
    ASSIGNMENT_CONCERN_PENDING = "assignment_concern_pending"
    ASSIGNMENT_CONCERN_ESCALATED = "assignment_concern_escalated"
    PROTOCOL_DEVIATION_RECORDED = "protocol_deviation_recorded"
    OWNERSHIP_POINTER_MISMATCH = "ownership_pointer_mismatch"
    ASSIGNMENT_MISSING = "assignment_missing"
    ARTIFACT_MISSING = "artifact_missing"
    ARTIFACT_ASSIGNMENT_MISMATCH = "artifact_assignment_mismatch"
    ARTIFACT_STATUS_MISMATCH = "artifact_status_mismatch"
    STALE_CONCERN_OWNERSHIP = "stale_concern_ownership"
    DUPLICATE_ACTIVE_CONCERN = "duplicate_active_concern"
    DUPLICATE_ACTIVE_ASSIGNMENT = "duplicate_active_assignment"
    ACTIVE_ASSIGNMENT_NOT_CURRENT = "active_assignment_not_current"
    ACTIVE_ASSIGNMENT_ASSIGNEE_MISMATCH = "active_assignment_assignee_mismatch"
    CURRENT_ARTIFACT_OWNER_MISMATCH = "current_artifact_owner_mismatch"
    TASK_STATUS_INVALID = "task_status_invalid"


class SecondaryWorkflowReleaseKind(StrEnum):
    ENABLED = "enabled"
    DISABLED = "disabled"
    NO_TARGET = "no_target"
    NOT_APPLICABLE = "not_applicable"


class SecondaryWorkflowReleaseReasonCode(StrEnum):
    UNSUPPORTED_ROLE = "unsupported_role"
    TASK_MISSING = "task_missing"
    TASK_TERMINAL = "task_terminal"
    TASK_NOT_ASSIGNED = "task_not_assigned"
    OWNERSHIP_INCONSISTENT = "ownership_inconsistent"
    PERMISSION_DENIED = "permission_denied"
    ASSIGNMENT_CONCERN_ACTIVE = "assignment_concern_active"
    ASSIGNMENT_CONCERN_REQUIRED = "assignment_concern_required"
    BAD_REQUEST = "bad_request"
    CONFLICT = "conflict"
