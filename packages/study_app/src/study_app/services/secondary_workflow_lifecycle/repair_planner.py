"""Read-only repair planning for secondary workflow lifecycle slots."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID

from sqlmodel import Session, select
from study_app.models import (
    AssignmentDecision,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    StudyRole,
    Task,
    TaskStatus,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
)
from study_app.sqltypes import sql_attr

from .enums import (
    SecondaryWorkflowFindingCategory,
    SecondaryWorkflowFindingCode,
    SecondaryWorkflowFindingRepairability,
    SecondaryWorkflowFindingSeverity,
)
from .facts import SecondaryRoleSlotFacts
from .findings import FindingContextValue, SecondaryRoleSlotFinding
from .keys import SecondaryRoleSlotKey
from .resolver import resolve_slot


class SlotRepairActionKind(StrEnum):
    RESTORE_TASK_ASSIGNMENT_POINTER = "restore_task_assignment_pointer"
    RESTORE_TASK_ARTIFACT_POINTER = "restore_task_artifact_pointer"
    RESTORE_ARTIFACT_ASSIGNMENT_POINTER = "restore_artifact_assignment_pointer"
    SUPERSEDE_DUPLICATE_ACTIVE_ASSIGNMENTS = "supersede_duplicate_active_assignments"


class SlotRepairSafety(StrEnum):
    AUTO_REPAIRABLE = SecondaryWorkflowFindingRepairability.AUTO_REPAIRABLE.value
    OPERATOR_CONFIRMABLE = SecondaryWorkflowFindingRepairability.OPERATOR_CONFIRMABLE.value
    MANUAL_ONLY = SecondaryWorkflowFindingRepairability.MANUAL_ONLY.value


RepairContextValue = FindingContextValue | bool | tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class SlotRepairAction:
    kind: SlotRepairActionKind
    safety: SlotRepairSafety
    finding: SecondaryRoleSlotFinding
    entity_ids: Mapping[str, UUID] = field(default_factory=dict)
    context: Mapping[str, RepairContextValue] = field(default_factory=dict)
    reason: str = ""
    details: str = ""
    task_id: UUID | None = None
    target_assignment_id: UUID | None = None
    target_artifact_id: UUID | None = None
    artifact_id: UUID | None = None
    keep_assignment_id: UUID | None = None
    supersede_assignment_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True, slots=True)
class SlotRepairPlan:
    key: SecondaryRoleSlotKey
    findings: tuple[SecondaryRoleSlotFinding, ...]
    actions: tuple[SlotRepairAction, ...]
    safe_to_apply_automatically: bool
    requires_confirmation: bool


@dataclass(frozen=True, slots=True)
class _SlotRepairEvidence:
    task: Task | None
    active_assignments_by_task: tuple[AssignmentDecision, ...]
    active_assignments_by_case_role: tuple[AssignmentDecision, ...]
    pointer_assignment: AssignmentDecision | None
    artifacts_by_id: Mapping[UUID, TaskWorkArtifact]
    open_concerns: tuple[ReviewerAssignmentConcern, ...]


_OPEN_CONCERN_STATUSES = (
    ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
    ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
)
_FINAL_TASK_STATUSES = {
    TaskStatus.TASK_LOCKED,
    TaskStatus.TASK_SUPERSEDED,
}
_FINAL_ARTIFACT_STATUSES = {
    TaskWorkArtifactStatus.SUBMITTED,
    TaskWorkArtifactStatus.LOCKED,
    TaskWorkArtifactStatus.ABANDONED,
    TaskWorkArtifactStatus.SUPERSEDED,
}
_CROSS_SLOT_SOURCE_ISSUES = {
    "active_assignment_case_mismatch",
    "active_assignment_role_mismatch",
    "active_assignment_task_mismatch",
    "active_assignment_invalid_role",
    "current_artifact_case_mismatch",
    "current_artifact_role_mismatch",
    "current_artifact_task_mismatch",
    "current_artifact_invalid_role",
}
_MISSING_ROW_SOURCE_ISSUES = {
    "task_current_assignment_missing",
    "assigned_task_missing_active_assignment",
    "current_artifact_missing",
}


def build_slot_repair_plan(session: Session, key: SecondaryRoleSlotKey) -> SlotRepairPlan:
    facts = resolve_slot(session, key)
    return build_slot_repair_plan_for_facts(session, facts)


def build_slot_repair_plan_for_facts(
    session: Session,
    facts: SecondaryRoleSlotFacts,
) -> SlotRepairPlan:
    key = SecondaryRoleSlotKey(case_id=facts.case_id, role=facts.role)
    evidence = _load_evidence(session, facts)
    actions_by_source_issue = {
        str(finding.context.get("source_issue") or ""): _actions_for_finding(
            finding,
            key=key,
            evidence=evidence,
            findings=facts.findings,
        )
        for finding in facts.findings
    }
    actions = tuple(action for planned in actions_by_source_issue.values() for action in planned)
    has_unplanned_blocking_finding = any(
        _requires_repair_action(finding)
        and not actions_by_source_issue.get(str(finding.context.get("source_issue") or ""))
        and not _finding_is_covered_by_actions(finding, actions)
        for finding in facts.findings
    )
    return SlotRepairPlan(
        key=key,
        findings=facts.findings,
        actions=actions,
        safe_to_apply_automatically=(
            bool(actions)
            and not has_unplanned_blocking_finding
            and all(action.safety == SlotRepairSafety.AUTO_REPAIRABLE for action in actions)
        ),
        requires_confirmation=any(
            action.safety == SlotRepairSafety.OPERATOR_CONFIRMABLE for action in actions
        )
        or has_unplanned_blocking_finding,
    )


def _load_evidence(session: Session, facts: SecondaryRoleSlotFacts) -> _SlotRepairEvidence:
    task = _load_task(session, facts)
    if task is None:
        return _SlotRepairEvidence(
            task=None,
            active_assignments_by_task=(),
            active_assignments_by_case_role=(),
            pointer_assignment=None,
            artifacts_by_id={},
            open_concerns=(),
        )

    active_assignments_by_task = tuple(
        session.exec(
            select(AssignmentDecision)
            .where(
                sql_attr(AssignmentDecision.task_id) == task.id,
                sql_attr(AssignmentDecision.ownership_ended_at).is_(None),
            )
            .order_by(
                sql_attr(AssignmentDecision.decided_at).desc(),
                sql_attr(AssignmentDecision.id).desc(),
            )
        ).all()
    )
    active_assignments_by_case_role = tuple(
        session.exec(
            select(AssignmentDecision)
            .where(
                sql_attr(AssignmentDecision.case_id) == task.case_id,
                sql_attr(AssignmentDecision.role) == StudyRole(str(task.role)),
                sql_attr(AssignmentDecision.ownership_ended_at).is_(None),
            )
            .order_by(
                sql_attr(AssignmentDecision.decided_at).desc(),
                sql_attr(AssignmentDecision.id).desc(),
            )
        ).all()
    )
    pointer_assignment = (
        session.get(AssignmentDecision, task.current_assignment_decision_id)
        if task.current_assignment_decision_id is not None
        else None
    )
    artifact_ids = {
        assignment.task_work_artifact_id
        for assignment in (
            active_assignments_by_task
            + active_assignments_by_case_role
            + ((pointer_assignment,) if pointer_assignment is not None else ())
        )
    }
    if task.current_work_artifact_id is not None:
        artifact_ids.add(task.current_work_artifact_id)
    artifacts_by_id = {
        artifact.id: artifact
        for artifact in session.exec(
            select(TaskWorkArtifact).where(sql_attr(TaskWorkArtifact.id).in_(artifact_ids))
        ).all()
    }
    open_concerns = tuple(
        session.exec(
            select(ReviewerAssignmentConcern)
            .where(
                sql_attr(ReviewerAssignmentConcern.task_id) == task.id,
                sql_attr(ReviewerAssignmentConcern.status).in_(_OPEN_CONCERN_STATUSES),
            )
            .order_by(
                sql_attr(ReviewerAssignmentConcern.opened_at).desc(),
                sql_attr(ReviewerAssignmentConcern.id).desc(),
            )
        ).all()
    )
    return _SlotRepairEvidence(
        task=task,
        active_assignments_by_task=active_assignments_by_task,
        active_assignments_by_case_role=active_assignments_by_case_role,
        pointer_assignment=pointer_assignment,
        artifacts_by_id=artifacts_by_id,
        open_concerns=open_concerns,
    )


def _load_task(session: Session, facts: SecondaryRoleSlotFacts) -> Task | None:
    if facts.task_uuid is not None:
        return session.get(Task, facts.task_uuid)
    return session.exec(
        select(Task).where(
            sql_attr(Task.case_id) == facts.case_id,
            sql_attr(Task.role) == facts.role,
        )
    ).first()


def _actions_for_finding(
    finding: SecondaryRoleSlotFinding,
    *,
    key: SecondaryRoleSlotKey,
    evidence: _SlotRepairEvidence,
    findings: Sequence[SecondaryRoleSlotFinding],
) -> tuple[SlotRepairAction, ...]:
    source_issue = str(finding.context.get("source_issue") or "")
    if source_issue == "assigned_task_missing_current_assignment_pointer":
        return (_restore_task_assignment_pointer_action(finding, key=key, evidence=evidence),)
    if source_issue == "assigned_task_missing_current_artifact_pointer":
        return (_restore_task_artifact_pointer_action(finding, key=key, evidence=evidence),)
    if source_issue == "current_artifact_assignment_missing":
        return (_restore_artifact_assignment_pointer_action(finding, key=key, evidence=evidence),)
    if finding.code == SecondaryWorkflowFindingCode.DUPLICATE_ACTIVE_ASSIGNMENT:
        return (
            _supersede_duplicate_active_assignments_action(
                finding,
                key=key,
                evidence=evidence,
                findings=findings,
            ),
        )
    return ()


def _requires_repair_action(finding: SecondaryRoleSlotFinding) -> bool:
    return (
        finding.category == SecondaryWorkflowFindingCategory.INTEGRITY
        and finding.severity == SecondaryWorkflowFindingSeverity.BLOCKED
    )


def _finding_is_covered_by_actions(
    finding: SecondaryRoleSlotFinding,
    actions: tuple[SlotRepairAction, ...],
) -> bool:
    source_issue = str(finding.context.get("source_issue") or "")
    if source_issue != "current_assignment_mismatch":
        return False
    return any(
        action.kind == SlotRepairActionKind.SUPERSEDE_DUPLICATE_ACTIVE_ASSIGNMENTS
        and action.safety == SlotRepairSafety.AUTO_REPAIRABLE
        for action in actions
    )


def _restore_task_assignment_pointer_action(
    finding: SecondaryRoleSlotFinding,
    *,
    key: SecondaryRoleSlotKey,
    evidence: _SlotRepairEvidence,
) -> SlotRepairAction:
    task = evidence.task
    if task is None:
        return _manual_action(
            SlotRepairActionKind.RESTORE_TASK_ASSIGNMENT_POINTER,
            finding,
            "Task row is missing; no assignment pointer target can be inferred.",
        )
    active_assignments = _unique_assignments(
        evidence.active_assignments_by_task + evidence.active_assignments_by_case_role
    )
    candidates = _coherent_active_assignments(evidence, key=key, task=task)
    if len(active_assignments) != 1:
        safety, reason = (
            SlotRepairSafety.OPERATOR_CONFIRMABLE if candidates else SlotRepairSafety.MANUAL_ONLY,
            "Task assignment pointer target is ambiguous.",
        )
    else:
        safety, reason = _single_target_safety(
            task,
            evidence,
            candidates,
            auto_reason="Exactly one coherent active assignment can restore the task pointer.",
            ambiguous_reason="Task assignment pointer target is ambiguous.",
        )
    target = candidates[0] if len(candidates) == 1 else None
    return SlotRepairAction(
        kind=SlotRepairActionKind.RESTORE_TASK_ASSIGNMENT_POINTER,
        safety=safety,
        finding=finding,
        entity_ids=dict(finding.entity_ids),
        context=_base_context(evidence, candidate_assignment_ids=_ids(candidates)),
        reason=reason,
        details="Set task.current_assignment_decision_id to the target assignment.",
        task_id=task.id,
        target_assignment_id=target.id if target is not None else None,
    )


def _restore_task_artifact_pointer_action(
    finding: SecondaryRoleSlotFinding,
    *,
    key: SecondaryRoleSlotKey,
    evidence: _SlotRepairEvidence,
) -> SlotRepairAction:
    task = evidence.task
    assignment = _current_pointer_assignment(evidence, key=key)
    artifact = (
        evidence.artifacts_by_id.get(assignment.task_work_artifact_id)
        if assignment is not None
        else None
    )
    if task is None or assignment is None or artifact is None:
        return _manual_action(
            SlotRepairActionKind.RESTORE_TASK_ARTIFACT_POINTER,
            finding,
            "Current assignment or its artifact row is missing.",
        )
    is_coherent = _assignment_matches_slot(assignment, key=key, task=task) and _artifact_matches(
        artifact,
        key=key,
        task=task,
        assignment=assignment,
    )
    safety = _pointer_safety(task, evidence, artifact=artifact, is_coherent=is_coherent)
    return SlotRepairAction(
        kind=SlotRepairActionKind.RESTORE_TASK_ARTIFACT_POINTER,
        safety=safety,
        finding=finding,
        entity_ids=dict(finding.entity_ids),
        context=_base_context(
            evidence,
            candidate_assignment_ids=(assignment.id,),
            candidate_artifact_ids=(artifact.id,),
        ),
        reason=(
            "Current assignment points to one matching artifact."
            if safety == SlotRepairSafety.AUTO_REPAIRABLE
            else "Task artifact pointer repair needs confirmation."
        ),
        details="Set task.current_work_artifact_id to the assignment artifact.",
        task_id=task.id,
        target_assignment_id=assignment.id,
        target_artifact_id=artifact.id,
    )


def _restore_artifact_assignment_pointer_action(
    finding: SecondaryRoleSlotFinding,
    *,
    key: SecondaryRoleSlotKey,
    evidence: _SlotRepairEvidence,
) -> SlotRepairAction:
    task = evidence.task
    assignment = _current_pointer_assignment(evidence, key=key)
    artifact = (
        evidence.artifacts_by_id.get(task.current_work_artifact_id)
        if task is not None and task.current_work_artifact_id is not None
        else None
    )
    if task is None or assignment is None or artifact is None:
        return _manual_action(
            SlotRepairActionKind.RESTORE_ARTIFACT_ASSIGNMENT_POINTER,
            finding,
            "Task, current assignment, or current artifact row is missing.",
        )
    task_and_assignment_agree = (
        task.current_work_artifact_id == assignment.task_work_artifact_id == artifact.id
    )
    is_coherent = (
        task_and_assignment_agree
        and _assignment_matches_slot(assignment, key=key, task=task)
        and _artifact_matches(artifact, key=key, task=task, assignment=assignment)
    )
    safety = _pointer_safety(task, evidence, artifact=artifact, is_coherent=is_coherent)
    return SlotRepairAction(
        kind=SlotRepairActionKind.RESTORE_ARTIFACT_ASSIGNMENT_POINTER,
        safety=safety,
        finding=finding,
        entity_ids=dict(finding.entity_ids),
        context=_base_context(
            evidence,
            candidate_assignment_ids=(assignment.id,),
            candidate_artifact_ids=(artifact.id,),
        )
        | {"task_and_assignment_agree_on_artifact": task_and_assignment_agree},
        reason=(
            "Task and current assignment agree on the artifact."
            if safety == SlotRepairSafety.AUTO_REPAIRABLE
            else "Artifact assignment pointer repair needs confirmation."
        ),
        details="Set artifact.current_assignment_id to the current assignment.",
        task_id=task.id,
        artifact_id=artifact.id,
        target_assignment_id=assignment.id,
    )


def _supersede_duplicate_active_assignments_action(
    finding: SecondaryRoleSlotFinding,
    *,
    key: SecondaryRoleSlotKey,
    evidence: _SlotRepairEvidence,
    findings: Sequence[SecondaryRoleSlotFinding],
) -> SlotRepairAction:
    task = evidence.task
    if task is None:
        return _manual_action(
            SlotRepairActionKind.SUPERSEDE_DUPLICATE_ACTIVE_ASSIGNMENTS,
            finding,
            "Task row is missing; duplicate ownership cannot be planned safely.",
        )
    duplicates = _unique_assignments(
        evidence.active_assignments_by_task + evidence.active_assignments_by_case_role
    )
    coherent_candidates = _coherent_active_assignments(evidence, key=key, task=task)
    keep = _current_pointer_assignment(evidence, key=key)
    keep_is_coherent = keep is not None and keep.id in {
        assignment.id for assignment in coherent_candidates
    }
    has_missing_pointer_row = (
        task.current_assignment_decision_id is not None and evidence.pointer_assignment is None
    )
    has_incoherent_duplicate = len(coherent_candidates) != len(duplicates)
    has_final_ambiguity = _has_final_ambiguity(task, evidence)
    has_cross_slot_or_missing_row_finding = any(
        _has_cross_slot_or_missing_row_finding(row) for row in findings
    )
    can_auto = (
        len(duplicates) > 1
        and keep_is_coherent
        and keep is not None
        and keep.id in {assignment.id for assignment in duplicates}
        and not has_final_ambiguity
        and not has_incoherent_duplicate
        and not has_missing_pointer_row
        and not has_cross_slot_or_missing_row_finding
    )
    safety = _duplicate_active_assignment_safety(
        can_auto=can_auto,
        coherent_candidates=coherent_candidates,
        has_cross_slot_or_missing_row=(
            has_cross_slot_or_missing_row_finding
            or has_incoherent_duplicate
            or has_missing_pointer_row
        ),
    )
    selected_keep = keep if safety != SlotRepairSafety.MANUAL_ONLY and keep_is_coherent else None
    supersede_ids = (
        tuple(assignment.id for assignment in duplicates if assignment.id != selected_keep.id)
        if selected_keep is not None
        else ()
    )
    return SlotRepairAction(
        kind=SlotRepairActionKind.SUPERSEDE_DUPLICATE_ACTIVE_ASSIGNMENTS,
        safety=safety,
        finding=finding,
        entity_ids=dict(finding.entity_ids),
        context=_base_context(evidence, candidate_assignment_ids=_ids(coherent_candidates))
        | {"duplicate_assignment_ids": _ids(duplicates)},
        reason=(
            "Task current assignment pointer identifies the duplicate row to keep."
            if can_auto
            else (
                "Duplicate active assignments require an operator-selected keep row."
                if safety == SlotRepairSafety.OPERATOR_CONFIRMABLE
                else "Duplicate active assignment rows are not coherent enough to repair safely."
            )
        ),
        details=(
            "End duplicate active assignment rows while keeping "
            "task.current_assignment_decision_id."
        ),
        task_id=task.id,
        keep_assignment_id=selected_keep.id if selected_keep is not None else None,
        supersede_assignment_ids=supersede_ids,
    )


def _duplicate_active_assignment_safety(
    *,
    can_auto: bool,
    coherent_candidates: Sequence[AssignmentDecision],
    has_cross_slot_or_missing_row: bool,
) -> SlotRepairSafety:
    if can_auto:
        return SlotRepairSafety.AUTO_REPAIRABLE
    if has_cross_slot_or_missing_row:
        return SlotRepairSafety.MANUAL_ONLY
    if coherent_candidates:
        return SlotRepairSafety.OPERATOR_CONFIRMABLE
    return SlotRepairSafety.MANUAL_ONLY


def _single_target_safety(
    task: Task,
    evidence: _SlotRepairEvidence,
    candidates: Sequence[AssignmentDecision],
    *,
    auto_reason: str,
    ambiguous_reason: str,
) -> tuple[SlotRepairSafety, str]:
    if len(candidates) != 1:
        return (
            SlotRepairSafety.OPERATOR_CONFIRMABLE if candidates else SlotRepairSafety.MANUAL_ONLY,
            ambiguous_reason,
        )
    if _has_final_ambiguity(task, evidence):
        return (
            SlotRepairSafety.OPERATOR_CONFIRMABLE,
            "Task, artifact, or concern state makes automatic pointer repair ambiguous.",
        )
    return SlotRepairSafety.AUTO_REPAIRABLE, auto_reason


def _pointer_safety(
    task: Task,
    evidence: _SlotRepairEvidence,
    *,
    artifact: TaskWorkArtifact,
    is_coherent: bool,
) -> SlotRepairSafety:
    if not is_coherent:
        return SlotRepairSafety.MANUAL_ONLY
    if _has_final_ambiguity(task, evidence, artifact=artifact):
        return SlotRepairSafety.OPERATOR_CONFIRMABLE
    return SlotRepairSafety.AUTO_REPAIRABLE


def _current_pointer_assignment(
    evidence: _SlotRepairEvidence,
    *,
    key: SecondaryRoleSlotKey,
) -> AssignmentDecision | None:
    assignment = evidence.pointer_assignment
    if assignment is None or assignment.ownership_ended_at is not None:
        return None
    if assignment.case_id != key.case_id:
        return None
    try:
        if StudyRole(str(assignment.role)) != key.role:
            return None
    except ValueError:
        return None
    return assignment


def _coherent_active_assignments(
    evidence: _SlotRepairEvidence,
    *,
    key: SecondaryRoleSlotKey,
    task: Task,
) -> tuple[AssignmentDecision, ...]:
    return tuple(
        assignment
        for assignment in _unique_assignments(
            evidence.active_assignments_by_task + evidence.active_assignments_by_case_role
        )
        if _assignment_matches_slot(assignment, key=key, task=task)
        and (artifact := evidence.artifacts_by_id.get(assignment.task_work_artifact_id)) is not None
        and _artifact_matches(artifact, key=key, task=task, assignment=assignment)
    )


def _unique_assignments(
    assignments: Sequence[AssignmentDecision],
) -> tuple[AssignmentDecision, ...]:
    return tuple({assignment.id: assignment for assignment in assignments}.values())


def _assignment_matches_slot(
    assignment: AssignmentDecision,
    *,
    key: SecondaryRoleSlotKey,
    task: Task,
) -> bool:
    if assignment.ownership_ended_at is not None:
        return False
    if assignment.case_id != key.case_id or assignment.task_id != task.id:
        return False
    try:
        if StudyRole(str(assignment.role)) != key.role:
            return False
    except ValueError:
        return False
    return task.assignee_user_id is None or assignment.assigned_user_id == task.assignee_user_id


def _artifact_matches(
    artifact: TaskWorkArtifact,
    *,
    key: SecondaryRoleSlotKey,
    task: Task,
    assignment: AssignmentDecision,
) -> bool:
    if artifact.id != assignment.task_work_artifact_id:
        return False
    if artifact.task_id != task.id or artifact.case_id != key.case_id:
        return False
    try:
        if StudyRole(str(artifact.role)) != key.role:
            return False
    except ValueError:
        return False
    return artifact.owner_user_id == assignment.assigned_user_id


def _has_final_ambiguity(
    task: Task,
    evidence: _SlotRepairEvidence,
    *,
    artifact: TaskWorkArtifact | None = None,
) -> bool:
    try:
        if TaskStatus(str(task.status)) in _FINAL_TASK_STATUSES:
            return True
    except ValueError:
        return True
    artifacts = (artifact,) if artifact is not None else tuple(evidence.artifacts_by_id.values())
    if any(_artifact_is_final(row) for row in artifacts):
        return True
    return bool(evidence.open_concerns)


def _artifact_is_final(artifact: TaskWorkArtifact) -> bool:
    try:
        return TaskWorkArtifactStatus(str(artifact.status)) in _FINAL_ARTIFACT_STATUSES
    except ValueError:
        return True


def _has_cross_slot_or_missing_row_finding(finding: SecondaryRoleSlotFinding) -> bool:
    source_issue = str(finding.context.get("source_issue") or "")
    return source_issue in _CROSS_SLOT_SOURCE_ISSUES or source_issue in _MISSING_ROW_SOURCE_ISSUES


def _manual_action(
    kind: SlotRepairActionKind,
    finding: SecondaryRoleSlotFinding,
    reason: str,
) -> SlotRepairAction:
    return SlotRepairAction(
        kind=kind,
        safety=SlotRepairSafety.MANUAL_ONLY,
        finding=finding,
        entity_ids=dict(finding.entity_ids),
        context=dict(finding.context),
        reason=reason,
    )


def _base_context(
    evidence: _SlotRepairEvidence,
    *,
    candidate_assignment_ids: tuple[UUID, ...] = (),
    candidate_artifact_ids: tuple[UUID, ...] = (),
) -> dict[str, RepairContextValue]:
    return {
        "active_assignment_ids_by_task": _ids(evidence.active_assignments_by_task),
        "active_assignment_ids_by_case_role": _ids(evidence.active_assignments_by_case_role),
        "candidate_assignment_ids": candidate_assignment_ids,
        "candidate_artifact_ids": candidate_artifact_ids,
        "open_concern_ids": _ids(evidence.open_concerns),
    }


def _ids(rows: Sequence[object]) -> tuple[UUID, ...]:
    row_ids: list[UUID] = []
    for row in rows:
        row_id = getattr(row, "id", None)
        if isinstance(row_id, UUID):
            row_ids.append(row_id)
    return tuple(row_ids)
