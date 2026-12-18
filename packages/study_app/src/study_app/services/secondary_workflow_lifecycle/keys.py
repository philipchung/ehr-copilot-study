"""Identity keys for secondary workflow lifecycle resolution."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from study_app.models import StudyRole

SECONDARY_ROLES = frozenset({StudyRole.B, StudyRole.C, StudyRole.D})


@dataclass(frozen=True, slots=True)
class SecondaryRoleSlotKey:
    case_id: UUID
    role: StudyRole

    def __post_init__(self) -> None:
        normalized = self.role if isinstance(self.role, StudyRole) else StudyRole(str(self.role))
        object.__setattr__(self, "role", normalized)
