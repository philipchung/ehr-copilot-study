"""Safe secondary workflow lifecycle repair executor."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlmodel import Session, select
from study_app.domain_errors import DomainConflictError, DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    AssignmentOwnershipEndReason,
    StudyRole,
    SystemEventType,
    Task,
    TaskEventType,
    TaskWorkArtifact,
)
from study_app.services.events import log_system_event, log_task_event
from study_app.services.study_clock import now as study_now
from study_app.services.task_ownership import task_ownership_lock
from study_app.sqltypes import sql_attr

from .keys import SecondaryRoleSlotKey
from .query_summary import refresh_secondary_workflow_query_summary_for_keys
from .resolver import resolve_slot

SAFE_SLOT_REPAIR_ACTION_KINDS = frozenset(
    {
        "restore_task_assignment_pointer",
        "restore_task_artifact_pointer",
        "restore_artifact_assignment_pointer",
        "supersede_duplicate_active_assignments",
    }
)


@dataclass(frozen=True, slots=True)
class AppliedSlotRepairSummary:
    key: SecondaryRoleSlotKey
    task_id: UUID
    applied_action_count: int
    applied_action_kinds: tuple[str, ...]
    superseded_assignment_ids: tuple[UUID, ...]
    refreshed_keys: tuple[SecondaryRoleSlotKey, ...]


def apply_safe_slot_repairs_for_key(
    session: Session,
    key: SecondaryRoleSlotKey,
    *,
    actor: Any | None = None,
    reason: str | None = None,
) -> AppliedSlotRepairSummary:
    planner = _load_repair_planner()
    plan = planner.build_slot_repair_plan(session, key)
    return apply_safe_slot_repair_plan(session, plan, actor=actor, reason=reason)


def apply_safe_slot_repair_plan(
    session: Session,
    plan: Any,
    *,
    actor: Any | None = None,
    reason: str | None = None,
) -> AppliedSlotRepairSummary:
    _require_safe_automatic_plan(plan)
    key = _coerce_key(_require_attr(plan, "key"))
    task = _task_for_key(session, key)
    if task is None:
        raise DomainConflictError("Cannot repair a secondary workflow slot without a task.")

    planner = _load_repair_planner()
    actor_user_id = _actor_user_id(actor)
    with task_ownership_lock(session, task=task):
        session.refresh(task)
        locked_plan = planner.build_slot_repair_plan(session, key)
        _require_safe_automatic_plan(locked_plan)
        locked_task = _task_for_key(session, key)
        if locked_task is None or locked_task.id != task.id:
            raise DomainConflictError("Secondary workflow slot changed before repair.")

        applied_actions: list[Any] = []
        superseded_assignment_ids: list[UUID] = []
        repaired_at = study_now(session)
        for action in _plan_actions(locked_plan):
            kind = _action_kind(action)
            if kind not in SAFE_SLOT_REPAIR_ACTION_KINDS:
                raise DomainConflictError(f"Unsupported safe repair action: {kind}")
            result = _apply_action(
                session,
                task=locked_task,
                action=action,
                repaired_at=repaired_at,
            )
            if result.applied:
                applied_actions.append(action)
                superseded_assignment_ids.extend(result.superseded_assignment_ids)

        session.flush()
        remaining_source_issues = _remaining_source_issues(session, key)
        unresolved_repaired_issues = sorted(
            set(_covered_source_issues_for_actions(applied_actions)).intersection(
                remaining_source_issues
            )
        )
        if unresolved_repaired_issues:
            raise DomainConflictError(
                "Repair did not clear targeted lifecycle findings: "
                + ", ".join(unresolved_repaired_issues)
            )
        refresh_secondary_workflow_query_summary_for_keys(session, (key,))
        if applied_actions:
            payload = _audit_payload(
                locked_plan,
                applied_actions,
                actor_user_id=actor_user_id,
                reason=reason,
                superseded_assignment_ids=tuple(superseded_assignment_ids),
                remaining_source_issues=remaining_source_issues,
            )
            log_task_event(
                session,
                task_id=locked_task.id,
                event_type=TaskEventType.INTEGRITY_REPAIR_APPLIED,
                actor_user_id=actor_user_id,
                payload=payload,
            )
            log_system_event(
                session,
                event_type=SystemEventType.INTEGRITY_REPAIR_APPLIED,
                actor_user_id=actor_user_id,
                case_id=locked_task.case_id,
                task_id=locked_task.id,
                payload=payload,
            )
            session.flush()

        return AppliedSlotRepairSummary(
            key=key,
            task_id=locked_task.id,
            applied_action_count=len(applied_actions),
            applied_action_kinds=tuple(_action_kind(action) for action in applied_actions),
            superseded_assignment_ids=tuple(superseded_assignment_ids),
            refreshed_keys=(key,),
        )


@dataclass(frozen=True, slots=True)
class _ActionApplyResult:
    applied: bool
    superseded_assignment_ids: tuple[UUID, ...] = ()


def _load_repair_planner() -> Any:
    try:
        from . import repair_planner
    except ImportError as exc:
        raise DomainConflictError("Secondary workflow repair planner is unavailable.") from exc
    return repair_planner


def _require_safe_automatic_plan(plan: Any) -> None:
    if getattr(plan, "requires_confirmation", False):
        raise DomainConflictError("Repair plan requires confirmation and cannot be auto-applied.")
    if not getattr(plan, "safe_to_apply_automatically", False):
        raise DomainConflictError("Repair plan is not safe to apply automatically.")


def _coerce_key(value: Any) -> SecondaryRoleSlotKey:
    if isinstance(value, SecondaryRoleSlotKey):
        return value
    return SecondaryRoleSlotKey(case_id=value.case_id, role=value.role)


def _task_for_key(session: Session, key: SecondaryRoleSlotKey) -> Task | None:
    role = key.role if isinstance(key.role, StudyRole) else StudyRole(str(key.role))
    return session.exec(
        select(Task).where(
            Task.case_id == key.case_id,
            Task.role == role,
        )
    ).first()


def _plan_actions(plan: Any) -> tuple[Any, ...]:
    return tuple(getattr(plan, "actions", ()) or ())


def _action_kind(action: Any) -> str:
    kind = getattr(action, "kind", None)
    if kind is None:
        raise DomainInvariantError("Repair action is missing kind.")
    return str(kind)


def _action_entity_ids(action: Any) -> Mapping[str, Any]:
    return dict(getattr(action, "entity_ids", None) or {})


def _action_context(action: Any) -> Mapping[str, Any]:
    return dict(getattr(action, "context", None) or {})


def _require_attr(value: Any, name: str) -> Any:
    attr = getattr(value, name, None)
    if attr is None:
        raise DomainInvariantError(f"Repair plan is missing {name}.")
    return attr


def _apply_action(
    session: Session,
    *,
    task: Task,
    action: Any,
    repaired_at,
) -> _ActionApplyResult:
    kind = _action_kind(action)
    if kind == "restore_task_assignment_pointer":
        assignment = _assignment_for_action(session, action, task=task)
        if task.current_assignment_decision_id == assignment.id:
            return _ActionApplyResult(applied=False)
        task.current_assignment_decision_id = assignment.id
        task.updated_at = repaired_at
        session.add(task)
        return _ActionApplyResult(applied=True)
    if kind == "restore_task_artifact_pointer":
        artifact = _artifact_for_action(session, action, task=task)
        if task.current_work_artifact_id == artifact.id:
            return _ActionApplyResult(applied=False)
        task.current_work_artifact_id = artifact.id
        task.updated_at = repaired_at
        session.add(task)
        return _ActionApplyResult(applied=True)
    if kind == "restore_artifact_assignment_pointer":
        artifact = _artifact_for_action(session, action, task=task)
        assignment = _assignment_for_action(session, action, task=task)
        if assignment.task_work_artifact_id != artifact.id:
            raise DomainConflictError("Repair action assignment does not belong to artifact.")
        if artifact.current_assignment_id == assignment.id:
            return _ActionApplyResult(applied=False)
        artifact.current_assignment_id = assignment.id
        artifact.updated_at = repaired_at
        session.add(artifact)
        return _ActionApplyResult(applied=True)
    if kind == "supersede_duplicate_active_assignments":
        return _supersede_duplicate_active_assignments(
            session,
            task=task,
            action=action,
            repaired_at=repaired_at,
        )
    raise DomainConflictError(f"Unsupported repair action: {kind}")


def _assignment_for_action(
    session: Session,
    action: Any,
    *,
    task: Task,
) -> AssignmentDecision:
    assignment_id = _uuid_from_action(
        action,
        "assignment_id",
        "current_assignment_id",
        "target_assignment_id",
    )
    assignment = session.get(AssignmentDecision, assignment_id)
    if assignment is None:
        raise DomainConflictError("Repair action assignment is missing.")
    _validate_assignment_scope(task, assignment, require_active=True)
    return assignment


def _artifact_for_action(
    session: Session,
    action: Any,
    *,
    task: Task,
) -> TaskWorkArtifact:
    artifact_id = _uuid_from_action(
        action,
        "artifact_id",
        "task_work_artifact_id",
        "target_artifact_id",
    )
    artifact = session.get(TaskWorkArtifact, artifact_id)
    if artifact is None:
        raise DomainConflictError("Repair action artifact is missing.")
    _validate_artifact_scope(task, artifact)
    return artifact


def _supersede_duplicate_active_assignments(
    session: Session,
    *,
    task: Task,
    action: Any,
    repaired_at,
) -> _ActionApplyResult:
    active_assignments = tuple(
        session.exec(
            select(AssignmentDecision).where(
                AssignmentDecision.case_id == task.case_id,
                AssignmentDecision.role == task.role,
                sql_attr(AssignmentDecision.ownership_ended_at).is_(None),
            )
        ).all()
    )
    if len(active_assignments) <= 1:
        return _ActionApplyResult(applied=False)

    keep_assignment_id = _optional_uuid_from_action(
        action,
        "keep_assignment_id",
        "current_assignment_id",
        "assignment_id",
    )
    if keep_assignment_id is None and task.current_assignment_decision_id is not None:
        keep_assignment_id = task.current_assignment_decision_id
    active_by_id = {assignment.id: assignment for assignment in active_assignments}
    if keep_assignment_id not in active_by_id:
        raise DomainConflictError("Duplicate assignment repair keep target is no longer active.")

    explicit_supersede_ids = _optional_uuid_tuple_from_action(
        action,
        "supersede_assignment_ids",
        "superseded_assignment_ids",
        "duplicate_assignment_ids",
        "assignment_ids",
    )
    if explicit_supersede_ids:
        supersede_ids = tuple(
            assignment_id
            for assignment_id in explicit_supersede_ids
            if assignment_id != keep_assignment_id
        )
    else:
        supersede_ids = tuple(
            assignment.id
            for assignment in active_assignments
            if assignment.id != keep_assignment_id
        )

    superseded: list[UUID] = []
    for assignment_id in supersede_ids:
        assignment = active_by_id.get(assignment_id)
        if assignment is None:
            raise DomainConflictError("Duplicate assignment repair target is missing.")
        _validate_assignment_scope(task, assignment, require_active=True)
        assignment.ownership_ended_at = repaired_at
        assignment.ownership_end_reason = AssignmentOwnershipEndReason.SUPERSEDED
        assignment.updated_at = repaired_at
        session.add(assignment)
        superseded.append(assignment.id)
    return _ActionApplyResult(applied=bool(superseded), superseded_assignment_ids=tuple(superseded))


def _validate_assignment_scope(
    task: Task,
    assignment: AssignmentDecision,
    *,
    require_active: bool,
    allow_cross_task: bool = False,
) -> None:
    if assignment.case_id != task.case_id or StudyRole(str(assignment.role)) != StudyRole(
        str(task.role)
    ):
        raise DomainConflictError("Repair action assignment is outside the slot.")
    if not allow_cross_task and assignment.task_id != task.id:
        raise DomainConflictError("Repair action assignment is outside the task.")
    if require_active and assignment.ownership_ended_at is not None:
        raise DomainConflictError("Repair action assignment is not active.")


def _validate_artifact_scope(task: Task, artifact: TaskWorkArtifact) -> None:
    if (
        artifact.task_id != task.id
        or artifact.case_id != task.case_id
        or StudyRole(str(artifact.role)) != StudyRole(str(task.role))
    ):
        raise DomainConflictError("Repair action artifact is outside the task.")


def _uuid_from_action(action: Any, *names: str) -> UUID:
    value = _optional_uuid_from_action(action, *names)
    if value is None:
        raise DomainInvariantError(f"Repair action is missing one of: {', '.join(names)}.")
    return value


def _optional_uuid_from_action(action: Any, *names: str) -> UUID | None:
    values = (_action_entity_ids(action), _action_context(action))
    for name in names:
        attr_value = getattr(action, name, None)
        if attr_value is not None:
            return attr_value if isinstance(attr_value, UUID) else UUID(str(attr_value))
        for mapping in values:
            value = mapping.get(name)
            if value is None:
                continue
            if isinstance(value, UUID):
                return value
            return UUID(str(value))
    return None


def _optional_uuid_tuple_from_action(action: Any, *names: str) -> tuple[UUID, ...]:
    values = (_action_entity_ids(action), _action_context(action))
    for name in names:
        attr_value = getattr(action, name, None)
        if attr_value is not None:
            if isinstance(attr_value, (str, UUID)):
                return (attr_value if isinstance(attr_value, UUID) else UUID(str(attr_value)),)
            return tuple(item if isinstance(item, UUID) else UUID(str(item)) for item in attr_value)
        for mapping in values:
            value = mapping.get(name)
            if value is None:
                continue
            if isinstance(value, (str, UUID)):
                return (value if isinstance(value, UUID) else UUID(str(value)),)
            return tuple(item if isinstance(item, UUID) else UUID(str(item)) for item in value)
    return ()


def _actor_user_id(actor: Any | None) -> UUID | None:
    if actor is None:
        return None
    if isinstance(actor, UUID):
        return actor
    actor_id = getattr(actor, "id", None)
    if actor_id is None:
        return UUID(str(actor))
    return actor_id if isinstance(actor_id, UUID) else UUID(str(actor_id))


def _audit_payload(
    plan: Any,
    applied_actions: Iterable[Any],
    *,
    actor_user_id: UUID | None,
    reason: str | None,
    superseded_assignment_ids: tuple[UUID, ...],
    remaining_source_issues: tuple[str, ...],
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "action_kinds": [_action_kind(action) for action in applied_actions],
        "actions": [
            {
                "kind": _action_kind(action),
                "entity_ids": _json_safe(_action_entity_ids(action)),
                "context": _json_safe(_action_context(action)),
                "targets": _action_targets(action),
            }
            for action in applied_actions
        ],
        "source_issues": _source_issues(plan),
        "remaining_source_issues": list(remaining_source_issues),
        "findings": [_finding_payload(finding) for finding in getattr(plan, "findings", ())],
        "superseded_assignment_ids": [str(value) for value in superseded_assignment_ids],
    }
    if actor_user_id is not None:
        payload["actor_user_id"] = str(actor_user_id)
    if reason:
        payload["reason"] = reason
    return payload


def _source_issues(plan: Any) -> list[str]:
    issues: list[str] = []
    for finding in getattr(plan, "findings", ()):
        source_issue = dict(getattr(finding, "context", {}) or {}).get("source_issue")
        if source_issue is not None and str(source_issue) not in issues:
            issues.append(str(source_issue))
    return issues


def _source_issues_for_actions(actions: Iterable[Any]) -> tuple[str, ...]:
    issues: list[str] = []
    for action in actions:
        finding = getattr(action, "finding", None)
        source_issue = dict(getattr(finding, "context", {}) or {}).get("source_issue")
        if source_issue is not None and str(source_issue) not in issues:
            issues.append(str(source_issue))
    return tuple(issues)


def _covered_source_issues_for_actions(actions: Iterable[Any]) -> tuple[str, ...]:
    issues = list(_source_issues_for_actions(actions))
    for action in actions:
        if _action_kind(action) == "supersede_duplicate_active_assignments":
            for source_issue in _DUPLICATE_ASSIGNMENT_COVERED_SOURCE_ISSUES:
                if source_issue not in issues:
                    issues.append(source_issue)
    return tuple(issues)


_DUPLICATE_ASSIGNMENT_COVERED_SOURCE_ISSUES = frozenset(
    {
        "duplicate_active_assignments_by_task",
        "duplicate_active_assignments_by_case_role",
        "current_assignment_mismatch",
    }
)


def _remaining_source_issues(session: Session, key: SecondaryRoleSlotKey) -> tuple[str, ...]:
    return tuple(
        str(finding.context.get("source_issue"))
        for finding in resolve_slot(session, key).findings
        if finding.context.get("source_issue") is not None
    )


def _finding_payload(finding: Any) -> dict[str, Any]:
    return {
        "code": str(getattr(finding, "code", "")),
        "category": str(getattr(finding, "category", "")),
        "severity": str(getattr(finding, "severity", "")),
        "owner": str(getattr(finding, "owner", "")),
        "repairability": str(getattr(finding, "repairability", "")),
        "entity_ids": _json_safe(dict(getattr(finding, "entity_ids", {}) or {})),
        "context": _json_safe(dict(getattr(finding, "context", {}) or {})),
    }


def _action_targets(action: Any) -> dict[str, Any]:
    target_names = (
        "task_id",
        "target_assignment_id",
        "target_artifact_id",
        "artifact_id",
        "keep_assignment_id",
        "supersede_assignment_ids",
    )
    return _json_safe(
        {
            name: getattr(action, name)
            for name in target_names
            if getattr(action, name, None) not in (None, ())
        }
    )


def _json_safe(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, tuple | list | set | frozenset):
        return [_json_safe(item) for item in value]
    return value
