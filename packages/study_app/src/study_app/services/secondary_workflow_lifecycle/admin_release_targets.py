"""Admin release command target construction for secondary workflow slots."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, cast
from uuid import UUID

from sqlmodel import Session
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    StudyRole,
    Task,
)
from study_app.schemas_admin import ReleaseCommandTarget, ReleasePreviewTarget
from study_app.services.admin.shared import coerce_study_role

from .command_authority import release_restriction_effects_for_assignee
from .enums import (
    SecondaryWorkflowReleaseKind,
    SecondaryWorkflowReleaseReasonCode,
)
from .facts import SecondaryRoleSlotFacts
from .keys import SECONDARY_ROLES, SecondaryRoleSlotKey
from .projection import (
    ProjectionContext,
    project_slot,
    release_context_for_admin_surface,
)
from .release_policy import (
    RELEASE_AND_BLOCK_CONFLICT_PREVIEW_ADMIN_RELEASE_CONTRACT,
    AdminReleaseCommandContract,
    SecondaryWorkflowReleaseAction,
)
from .release_policy import (
    SecondaryWorkflowRestrictionEffects as LifecycleRestrictionEffects,
)
from .resolver import resolve_slot, resolve_slots
from .task_restriction_keys import restriction_task_key_for_role
from .task_restriction_queries import active_task_restriction_map


@dataclass(frozen=True)
class AdminReleaseCommandTarget:
    task: Task
    facts: SecondaryRoleSlotFacts
    release_action: SecondaryWorkflowReleaseAction


def _admin_restriction_effects_for_facts(
    session: Session,
    *,
    facts: SecondaryRoleSlotFacts,
    restriction_map=None,
) -> LifecycleRestrictionEffects | None:
    if facts.role not in SECONDARY_ROLES or facts.assignee_user_id is None:
        return None
    task_key = restriction_task_key_for_role(facts.role)
    restrictions_by_case_role = (
        restriction_map
        if restriction_map is not None
        else active_task_restriction_map(session, case_ids={facts.case_id})
    )
    existing_user_ids = {
        restriction.restricted_user_id
        for restriction in restrictions_by_case_role.get((facts.case_id, task_key), [])
    }
    return release_restriction_effects_for_assignee(
        facts,
        existing_restricted_user_ids=existing_user_ids,
    )


def release_command_target_from_action(
    action: SecondaryWorkflowReleaseAction,
) -> ReleaseCommandTarget:
    if (
        action.task_id is None
        or action.task_uuid is None
        or action.assignment_decision_id is None
        or action.task_work_artifact_id is None
        or action.assignee_user_id is None
        or action.authority_key is None
    ):
        raise DomainConflictError("This task release target is no longer authoritative.")
    return ReleaseCommandTarget(
        task_id=action.task_id,
        task_uuid=action.task_uuid,
        role=cast(Literal[StudyRole.B, StudyRole.C, StudyRole.D], action.role),
        assignment_decision_id=action.assignment_decision_id,
        task_work_artifact_id=action.task_work_artifact_id,
        assignee_user_id=action.assignee_user_id,
        authority_key=action.authority_key,
    )


def validate_release_target_matches_action(
    *,
    target: ReleasePreviewTarget,
    action: SecondaryWorkflowReleaseAction,
    require_authority_key: bool,
) -> None:
    if (
        target.task_id != action.task_id
        or target.task_uuid != action.task_uuid
        or coerce_study_role(target.role) != action.role
        or target.assignment_decision_id != action.assignment_decision_id
        or target.task_work_artifact_id != action.task_work_artifact_id
        or target.assignee_user_id != action.assignee_user_id
    ):
        raise DomainConflictError("This task release target is no longer authoritative.")
    authority_key = getattr(target, "authority_key", None)
    if require_authority_key and (
        authority_key is None
        or action.authority_key is None
        or authority_key != action.authority_key
    ):
        raise DomainConflictError("This task release target is no longer authoritative.")


def admin_release_command_target(
    session: Session,
    *,
    task: Task,
    contract: AdminReleaseCommandContract,
    expected_target: ReleasePreviewTarget | None = None,
) -> AdminReleaseCommandTarget:
    role = coerce_study_role(task.role)
    if role not in SECONDARY_ROLES:
        raise DomainConflictError("Admin generic release supports only Anes-B/C/D tasks.")
    key = SecondaryRoleSlotKey(case_id=task.case_id, role=role)
    facts = resolve_slot(session, key)
    return admin_release_command_target_for_facts(
        session,
        task=task,
        facts=facts,
        role=role,
        contract=contract,
        expected_target=expected_target,
    )


def release_and_block_conflict_command_target(
    session: Session,
    *,
    task: Task,
    restricted_user_id: UUID,
    contract: AdminReleaseCommandContract = (
        RELEASE_AND_BLOCK_CONFLICT_PREVIEW_ADMIN_RELEASE_CONTRACT
    ),
) -> ReleaseCommandTarget | None:
    command_target = admin_release_command_target(
        session,
        task=task,
        contract=contract,
    )
    if command_target.release_action.assignee_user_id != restricted_user_id:
        return None
    return release_command_target_from_action(command_target.release_action)


def admin_release_command_target_for_facts(
    session: Session,
    *,
    task: Task,
    facts: SecondaryRoleSlotFacts,
    role: StudyRole,
    contract: AdminReleaseCommandContract,
    restriction_map=None,
    expected_target: ReleasePreviewTarget | None = None,
) -> AdminReleaseCommandTarget:
    projection_context = ProjectionContext(
        actor_user_id=None,
        actor_role="admin",
        surface=contract.surface,
    )
    restriction_effects = (
        _admin_restriction_effects_for_facts(
            session,
            facts=facts,
            restriction_map=restriction_map,
        )
        if contract.include_restriction_effects
        else None
    )
    projection = project_slot(
        facts,
        context=projection_context,
        release_context=release_context_for_admin_surface(
            projection_context,
            include_restriction_effects=contract.include_restriction_effects,
            restriction_effects=restriction_effects,
        ),
    )
    action = projection.release_action
    if action.kind != SecondaryWorkflowReleaseKind.ENABLED:
        if action.reason_code == SecondaryWorkflowReleaseReasonCode.ASSIGNMENT_CONCERN_ACTIVE:
            raise DomainConflictError(
                "Resolve the active assignment concern before releasing this task."
            )
        raise DomainConflictError("This task is not currently eligible for generic release.")
    if (
        action.task_uuid is None
        or action.task_uuid != task.id
        or action.task_id is None
        or action.task_id != facts.public_task_id
        or action.role != role
        or action.role not in SECONDARY_ROLES
        or action.assignment_decision_id is None
        or action.assignment_decision_id != facts.current_assignment_id
        or action.task_work_artifact_id is None
        or action.task_work_artifact_id != facts.current_artifact_id
        or action.assignee_user_id is None
        or action.assignee_user_id != facts.assignee_user_id
    ):
        raise DomainConflictError("This task release target is no longer authoritative.")
    if contract.require_restriction_ensure and (
        action.restriction_effects is None
        or not action.restriction_effects.will_ensure_restrictions
        or action.restriction_effects.ensure_count < 1
    ):
        raise DomainConflictError("This task release cannot ensure assignment restrictions.")
    if expected_target is not None:
        validate_release_target_matches_action(
            target=expected_target,
            action=action,
            require_authority_key=contract.require_authority_key,
        )
    return AdminReleaseCommandTarget(
        task=task,
        facts=facts,
        release_action=action,
    )


def admin_release_command_targets(
    session: Session,
    *,
    tasks: list[Task],
    contract: AdminReleaseCommandContract,
    expected_targets_by_task_id: dict[UUID, ReleasePreviewTarget] | None = None,
) -> list[AdminReleaseCommandTarget]:
    keys_by_task_id: dict[UUID, SecondaryRoleSlotKey] = {}
    roles_by_task_id: dict[UUID, StudyRole] = {}
    for task in tasks:
        role = coerce_study_role(task.role)
        if role not in SECONDARY_ROLES:
            raise DomainConflictError("Admin generic release supports only Anes-B/C/D tasks.")
        key = SecondaryRoleSlotKey(case_id=task.case_id, role=role)
        keys_by_task_id[task.id] = key
        roles_by_task_id[task.id] = role
    facts_by_key = resolve_slots(session, tuple(keys_by_task_id.values()))
    restriction_map = (
        active_task_restriction_map(
            session,
            case_ids={key.case_id for key in keys_by_task_id.values()},
        )
        if contract.include_restriction_effects
        else None
    )
    return [
        admin_release_command_target_for_facts(
            session,
            task=task,
            facts=facts_by_key[keys_by_task_id[task.id]],
            role=roles_by_task_id[task.id],
            contract=contract,
            restriction_map=restriction_map,
            expected_target=(
                expected_targets_by_task_id.get(task.id)
                if expected_targets_by_task_id is not None
                else None
            ),
        )
        for task in tasks
    ]
