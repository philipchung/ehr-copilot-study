"""Scalar fact contracts for secondary workflow lifecycle."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from study_app.models import StudyRole

from .enums import ConcernState, OwnershipState, WorkState
from .findings import SecondaryRoleSlotFinding


@dataclass(frozen=True, slots=True)
class SecondaryRoleSlotFacts:
    case_id: UUID
    role: StudyRole
    task_uuid: UUID | None
    public_task_id: str | None
    assignee_user_id: UUID | None
    current_assignment_id: UUID | None
    current_artifact_id: UUID | None
    ownership_state: OwnershipState
    work_state: WorkState
    concern_state: ConcernState
    findings: tuple[SecondaryRoleSlotFinding, ...]
