"""Task-restriction key helpers for secondary workflow roles."""

from __future__ import annotations

from study_app.domain_errors import DomainBadRequestError
from study_app.models import StudyRole

RESTRICTION_TASK_KEY_TO_ROLE: dict[str, StudyRole] = {
    "anes_b_evaluation": StudyRole.B,
    "anes_c_evaluation": StudyRole.C,
    "anes_d_evaluation": StudyRole.D,
}
RESTRICTION_ROLE_TO_TASK_KEY: dict[StudyRole, str] = {
    role: task_key for task_key, role in RESTRICTION_TASK_KEY_TO_ROLE.items()
}


def restriction_task_key_for_role(role: StudyRole | str) -> str:
    normalized_role = role if isinstance(role, StudyRole) else StudyRole(str(role))
    try:
        return RESTRICTION_ROLE_TO_TASK_KEY[normalized_role]
    except KeyError as exc:
        raise DomainBadRequestError("Unsupported task restriction role.") from exc


def restriction_role_for_task_key(task_key: str) -> StudyRole:
    role = RESTRICTION_TASK_KEY_TO_ROLE.get(task_key)
    if role is None:
        raise DomainBadRequestError("Unsupported task restriction task_key.")
    return role
