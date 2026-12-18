"""Publish preview facade for accepted assignment plans."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlmodel import Session
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    BlockPlanningAcceptedVersion,
    BlockPlanningDraft,
    BlockStatus,
    StudyBlock,
    StudyRole,
)
from study_app.schemas_admin import (
    AssignmentPreviewPublishResponse,
    AssignmentPreviewResponse,
    TaskWorkspacePublishImpactRow,
    TaskWorkspacePublishIssue,
    TaskWorkspacePublishIssueRowRef,
    TaskWorkspacePublishPreview,
)
from study_app.services.block_planner_context import BlockPlannerContext
from study_app.services.block_planner_validation import (
    PLANNER_INVARIANT_BLOCKER_CODES,
    PlannerInvariantViolation,
    validate_planned_assignments_invariants,
)
from study_app.services.planner_publish_executor import (
    PlannerPublishExecutionResult,
    execute_planner_publish_plan,
)
from study_app.services.planner_publish_plan import (
    PlannerPublishDisplayRow,
    PlannerPublishLiveVersion,
    PlannerPublishPlan,
    PlannerPublishRowDecision,
    build_planner_publish_plan,
)
from study_app.services.public_ids import task_identity_fields

ASSIGNMENT_PLAN_PUBLISH_LIFECYCLE_BLOCKER_DETAIL = (
    "Assignment Plan publish is available only after Anes-A intake is closed."
)
ASSIGNMENT_PLAN_PUBLISH_PHASE_BLOCKER_DETAIL = (
    "Assignment Plan publish is available only for Phase 2 queue or active blocks."
)

_ASSIGNMENT_PLAN_PUBLISHABLE_PHASES = {
    BlockStatus.PHASE_2_QUEUE.value,
    BlockStatus.PHASE_2_ACTIVE.value,
}


@dataclass(frozen=True)
class AssignmentPlanPublishLifecycleBlocker:
    code: str
    title: str
    detail: str
    action_label: str | None = None


def assignment_plan_publish_lifecycle_blocker(
    block: StudyBlock,
) -> AssignmentPlanPublishLifecycleBlocker | None:
    phase = getattr(block, "phase", None)
    if phase is None:
        return None
    phase_value = phase.value if isinstance(phase, BlockStatus) else str(phase)
    if phase_value not in _ASSIGNMENT_PLAN_PUBLISHABLE_PHASES:
        return AssignmentPlanPublishLifecycleBlocker(
            code="assignment_publish_phase_not_ready",
            title="Block is not ready for assignment publish",
            detail=ASSIGNMENT_PLAN_PUBLISH_PHASE_BLOCKER_DETAIL,
        )
    if getattr(block, "intake_enabled", False):
        return AssignmentPlanPublishLifecycleBlocker(
            code="anes_a_intake_open",
            title="Anes-A intake is open",
            detail=ASSIGNMENT_PLAN_PUBLISH_LIFECYCLE_BLOCKER_DETAIL,
            action_label="Close Anes-A intake",
        )
    return None


def assignment_plan_publish_lifecycle_blocker_detail(block: StudyBlock) -> str | None:
    blocker = assignment_plan_publish_lifecycle_blocker(block)
    if blocker is None:
        return None
    return blocker.detail


def _publish_change_requires_force_release_confirmation(
    *,
    task,
    current_assignee_user_id: UUID | None,
    planned_assignee_user_id: UUID | None,
) -> bool:
    from study_app.services.planner_publish_plan import (
        _publish_change_requires_force_release_confirmation as _requires_confirmation,
    )

    return _requires_confirmation(
        task=task,
        current_assignee_user_id=current_assignee_user_id,
        planned_assignee_user_id=planned_assignee_user_id,
    )


def _publish_issue_row_ref_from_plan_row(
    row: PlannerPublishRowDecision,
) -> TaskWorkspacePublishIssueRowRef:
    return TaskWorkspacePublishIssueRowRef(
        case_id=row.subject.case_id,
        case_uuid=row.subject.case_uuid,
        role=row.subject.role,
        task_key=row.subject.task_key,
        task_id=row.task_state.task_id,
        task_uuid=row.task_state.task_uuid,
        current_assignment_decision_id=(
            row.task_state.active_assignment.id
            if row.task_state.active_assignment is not None
            else None
        ),
        force_release_confirmation_key=row.assignment.force_release_confirmation_key,
    )


def _force_release_required_task_ids_from_plan_row(
    row: PlannerPublishRowDecision,
) -> list[str]:
    if row.requires_confirmation and row.task_state.task_id is not None:
        return [row.task_state.task_id]
    return []


def _row_ref_key(row: TaskWorkspacePublishIssueRowRef) -> tuple[UUID, str]:
    return row.case_uuid, row.task_key


def _dedupe_issue_rows(
    rows: list[TaskWorkspacePublishIssueRowRef],
) -> list[TaskWorkspacePublishIssueRowRef]:
    deduped: list[TaskWorkspacePublishIssueRowRef] = []
    seen: set[tuple[UUID, str]] = set()
    for row in rows:
        key = _row_ref_key(row)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    return deduped


def _display_rows_from_preview_response(
    response: AssignmentPreviewResponse,
) -> dict[tuple[UUID, str], PlannerPublishDisplayRow]:
    display_rows: dict[tuple[UUID, str], PlannerPublishDisplayRow] = {}
    for row in response.task_rows:
        normalized_role = (
            row.role
            if isinstance(row.role, StudyRole)
            else StudyRole(str(row.role))
            if row.role
            else None
        )
        if normalized_role is None:
            continue
        display_rows[(row.case_uuid, normalized_role.value)] = PlannerPublishDisplayRow(
            case_id=row.case_id,
            case_display_name=row.case_display_name,
            current_assignee_display_name=row.current_assignee_display_name,
            planned_assignee_display_name=row.planned_assignee_display_name,
        )
    return display_rows


def _live_version_from_preview_response(
    response: AssignmentPreviewResponse,
) -> PlannerPublishLiveVersion | None:
    live_version = response.live_version
    if live_version is None:
        return None
    return PlannerPublishLiveVersion(
        id=live_version.id,
        version_number=live_version.version_number,
    )


def _build_publish_issue(
    *,
    code: str,
    severity: Literal["warning", "blocker"],
    title: str,
    detail: str,
    action_label: str | None = None,
    affected_rows: list[TaskWorkspacePublishIssueRowRef] | None = None,
    row_scoped: bool = False,
) -> TaskWorkspacePublishIssue:
    rows = affected_rows or []
    affected_case_ids = sorted({row.case_id for row in rows})
    affected_task_ids = sorted({row.task_id for row in rows if row.task_id is not None})
    affected_roles = sorted(
        {
            role if isinstance(role, StudyRole) else StudyRole(str(role))
            for role in (row.role for row in rows)
        },
        key=lambda role: role.value,
    )
    return TaskWorkspacePublishIssue(
        code=code,
        severity=severity,
        title=title,
        detail=detail,
        action_label=action_label,
        affected_case_ids=affected_case_ids,
        affected_task_ids=affected_task_ids,
        affected_roles=affected_roles,
        affected_rows=rows,
        row_scoped=row_scoped,
    )


def _publish_issue_rows_from_planner_violations(
    session: Session,
    *,
    violations: list[PlannerInvariantViolation],
    context: BlockPlannerContext,
) -> list[TaskWorkspacePublishIssueRowRef]:
    cases_by_id = {case.id: case for case in context.cases}
    rows: list[TaskWorkspacePublishIssueRowRef] = []
    for violation in violations:
        if (
            violation.case_uuid is None
            or violation.case_id is None
            or violation.task_key is None
            or violation.role is None
        ):
            continue
        case = cases_by_id.get(violation.case_uuid)
        if case is None:
            continue
        task = context.tasks_by_case_role.get((violation.case_uuid, violation.role.value))
        task_id: str | None = None
        task_uuid: UUID | None = None
        if task is not None:
            task_identity = task_identity_fields(session, case=case, task=task)
            task_id = task_identity["task_id"]
            task_uuid = task.id
        rows.append(
            TaskWorkspacePublishIssueRowRef(
                case_id=violation.case_id,
                case_uuid=violation.case_uuid,
                role=violation.role,
                task_key=violation.task_key,
                task_id=task_id,
                task_uuid=task_uuid,
            )
        )
    return _dedupe_issue_rows(rows)


def _append_planner_invariant_issues(
    session: Session,
    *,
    issues: list[TaskWorkspacePublishIssue],
    violations: list[PlannerInvariantViolation],
    context: BlockPlannerContext,
) -> None:
    if not violations:
        return
    for code in sorted({violation.code for violation in violations}):
        code_violations = [violation for violation in violations if violation.code == code]
        affected_rows = _publish_issue_rows_from_planner_violations(
            session,
            violations=code_violations,
            context=context,
        )
        exemplar = code_violations[0]
        issues.append(
            _build_publish_issue(
                code=code,
                severity="blocker",
                title=exemplar.title,
                detail=exemplar.detail,
                action_label="Show affected tasks" if affected_rows else "Recompute Assignments",
                affected_rows=affected_rows,
                row_scoped=bool(affected_rows),
            )
        )


def _build_publish_preview_from_plan(
    session: Session,
    *,
    block: StudyBlock,
    accepted_version: BlockPlanningAcceptedVersion,
    context: BlockPlannerContext,
    plan: PlannerPublishPlan,
) -> TaskWorkspacePublishPreview:
    impact_rows = [
        TaskWorkspacePublishImpactRow(
            case_id=row.subject.case_id,
            case_uuid=row.subject.case_uuid,
            case_display_name=row.subject.case_display_name,
            role=row.subject.role,
            task_key=row.subject.task_key,
            task_id=row.task_state.task_id,
            task_uuid=row.task_state.task_uuid,
            current_assignment_decision_id=(
                row.task_state.active_assignment.id
                if row.task_state.active_assignment is not None
                else None
            ),
            ownership_resolution_failed=row.task_state.ownership_resolution_failed,
            ownership_resolution_issue=row.task_state.ownership_resolution_issue,
            current_assignee_user_id=row.assignment.current_assignee_user_id,
            current_assignee_display_name=row.assignment.current_assignee_display_name,
            planned_assignee_user_id=row.assignment.planned_assignee_user_id,
            planned_assignee_display_name=row.assignment.planned_assignee_display_name,
            change_type=row.assignment.change_type,
            force_release_required=row.assignment.force_release_required,
            force_release_required_task_ids=_force_release_required_task_ids_from_plan_row(row),
            force_release_confirmation_key=row.assignment.force_release_confirmation_key,
            apply_policy=row.apply_policy,
            policy_reason_code=row.policy_reason_code,
            requires_confirmation=row.requires_confirmation,
            will_queue=row.will_queue,
            will_publish=row.will_publish,
        )
        for row in plan.impact_rows
    ]

    issues: list[TaskWorkspacePublishIssue] = []
    lifecycle_blocker = assignment_plan_publish_lifecycle_blocker(block)
    if lifecycle_blocker is not None:
        issues.append(
            _build_publish_issue(
                code=lifecycle_blocker.code,
                severity="blocker",
                title=lifecycle_blocker.title,
                detail=lifecycle_blocker.detail,
                action_label=lifecycle_blocker.action_label,
            )
        )
    if plan.accepted_version_is_stale:
        issues.append(
            _build_publish_issue(
                code="stale_accepted_version",
                severity="blocker",
                title="Accepted version is stale",
                detail=(
                    "Selected accepted version no longer matches the current planner inputs. "
                    "Recompute assignments before publishing."
                ),
                action_label="Recompute Assignments",
            )
        )
    if not plan.accepted_version_has_current_scoring_weights:
        issues.append(
            _build_publish_issue(
                code="stale_assignment_scoring_weights",
                severity="blocker",
                title="Accepted version uses old scoring weights",
                detail=(
                    "Selected accepted version was generated with assignment scoring "
                    "weights that differ from the current study settings. Recompute "
                    "assignments before publishing."
                ),
                action_label="Recompute Assignments",
            )
        )

    _append_planner_invariant_issues(
        session,
        issues=issues,
        violations=plan.planner_invariant_violations,
        context=context,
    )
    queue_action_rows = [
        row
        for row in plan.impact_rows
        if row.action.kind in {"queue_assignment", "release_to_queue"}
    ]

    reviewer_assignment_blocked_rows = [
        _publish_issue_row_ref_from_plan_row(row)
        for row in queue_action_rows
        if (
            row.constraints.reviewer_restriction_blocked
            or row.constraints.reviewer_exposure_blocked
        )
    ]
    if reviewer_assignment_blocked_rows:
        issues.append(
            _build_publish_issue(
                code="reviewer_exposure_invalid_reviewer_rows",
                severity="warning",
                title="Reviewer conflicts or restrictions detected",
                detail=(
                    "One or more planned evaluator assignments are now blocked by "
                    "reviewer exposure state or an active task restriction. Those rows will "
                    "remain in the admin queue until you recompute assignments."
                ),
                action_label="Show affected tasks",
                affected_rows=reviewer_assignment_blocked_rows,
                row_scoped=True,
            )
        )

    ineligible_reviewer_rows = [
        _publish_issue_row_ref_from_plan_row(row)
        for row in queue_action_rows
        if row.constraints.reviewer_ineligible
    ]
    if ineligible_reviewer_rows:
        issues.append(
            _build_publish_issue(
                code="ineligible_reviewer_rows",
                severity="warning",
                title="Planned reviewers are no longer eligible",
                detail=(
                    "One or more planned evaluator assignments target reviewers who are "
                    "inactive, no longer raters, or no longer in the active secondary "
                    "reviewer pool. Those rows will remain in the admin queue until you "
                    "recompute assignments."
                ),
                action_label="Show affected tasks",
                affected_rows=ineligible_reviewer_rows,
                row_scoped=True,
            )
        )

    unassignable_rows = [row for row in plan.impact_rows if row.constraints.is_unassignable]
    actionable_unassignable_rows = [
        row for row in unassignable_rows if row.action.kind != "noop_unchanged"
    ]
    if unassignable_rows:
        issues.append(
            _build_publish_issue(
                code="unassignable_evaluator_rows",
                severity="warning",
                title="Unassignable evaluator rows",
                detail=(
                    "Unassignable evaluator rows will remain in the admin queue until "
                    "you resolve blocking restrictions or add eligible evaluators, then "
                    "recompute assignments."
                ),
                action_label="Show affected tasks",
                affected_rows=[
                    _publish_issue_row_ref_from_plan_row(row) for row in unassignable_rows
                ],
                row_scoped=True,
            )
        )

    force_release_required_rows = [
        _publish_issue_row_ref_from_plan_row(row)
        for row in plan.impact_rows
        if row.requires_confirmation and row.task_state.task_id is not None
    ]
    if force_release_required_rows:
        issues.append(
            _build_publish_issue(
                code="force_release_confirmation_required",
                severity="warning",
                title="Started live tasks need confirmation",
                detail=(
                    "One or more selected task changes would replace a started live task, "
                    "including started tasks already marked Needs Assignment. Those rows "
                    "will remain in the admin queue unless you explicitly confirm force "
                    "release."
                ),
                action_label="Show affected tasks",
                affected_rows=force_release_required_rows,
                row_scoped=True,
            )
        )

    hard_blocked_rows = [
        _publish_issue_row_ref_from_plan_row(row)
        for row in plan.impact_rows
        if row.action.kind == "block_publish"
        and row.policy_reason_code == "task_locked_or_submitted"
    ]
    if hard_blocked_rows:
        issues.append(
            _build_publish_issue(
                code="locked_or_submitted_rows",
                severity="blocker",
                title="Completed or submitted tasks cannot be replaced",
                detail=(
                    "One or more selected task changes target live tasks that are already "
                    "completed or submitted. Those rows cannot be published from this snapshot."
                ),
                action_label="Show affected tasks",
                affected_rows=hard_blocked_rows,
                row_scoped=True,
            )
        )

    ownership_resolution_failed_rows = [
        _publish_issue_row_ref_from_plan_row(row)
        for row in plan.impact_rows
        if row.policy_reason_code == "ownership_resolution_failed"
    ]
    if ownership_resolution_failed_rows:
        issues.append(
            _build_publish_issue(
                code="ownership_resolution_failed",
                severity="blocker",
                title="Live task ownership changed",
                detail=(
                    "One or more live task ownership records could not be resolved "
                    "strictly. Recompute assignments before publishing."
                ),
                action_label="Show affected tasks",
                affected_rows=ownership_resolution_failed_rows,
                row_scoped=True,
            )
        )

    queued_rows = _dedupe_issue_rows(
        [_publish_issue_row_ref_from_plan_row(row) for row in plan.impact_rows if row.will_queue]
    )
    warnings = [issue.detail for issue in issues if issue.severity == "warning"]
    blockers = [issue.detail for issue in issues if issue.severity == "blocker"]
    global_blocker_codes = sorted(
        issue.code for issue in issues if issue.severity == "blocker" and not issue.row_scoped
    )
    has_planner_invariant_blockers = any(
        issue.severity == "blocker" and issue.code in PLANNER_INVARIANT_BLOCKER_CODES
        for issue in issues
    )
    blocker_count = sum(issue.severity == "blocker" for issue in issues)
    publishable_count = sum(row.apply_policy == "publish" for row in impact_rows)
    confirmation_required_count = sum(
        row.apply_policy == "publish_with_confirmation" for row in impact_rows
    )
    hard_blocked_count = sum(row.apply_policy == "blocked" for row in impact_rows)
    queued_without_confirmation_count = sum(row.apply_policy == "queue" for row in impact_rows)
    has_global_blockers = bool(global_blocker_codes)
    if blocker_count > 0 or has_global_blockers or has_planner_invariant_blockers:
        publish_gate_status = "blocked"
    elif confirmation_required_count > 0:
        publish_gate_status = "requires_confirmation"
    elif hard_blocked_count > 0:
        publish_gate_status = "blocked"
    elif queued_without_confirmation_count > 0:
        publish_gate_status = "partially_publishable"
    else:
        publish_gate_status = "ready"

    return TaskWorkspacePublishPreview(
        accepted_version_id=accepted_version.id,
        accepted_version_number=accepted_version.version_number,
        live_version_id=plan.live_version.id if plan.live_version else None,
        live_version_number=plan.live_version.version_number if plan.live_version else None,
        has_changes=any(row.change_type != "unchanged" for row in impact_rows),
        change_count=sum(row.change_type != "unchanged" for row in impact_rows),
        unchanged_count=sum(row.change_type == "unchanged" for row in impact_rows),
        assign_count=sum(row.change_type == "assign" for row in impact_rows),
        reassign_count=sum(row.change_type == "reassign" for row in impact_rows),
        release_count=sum(row.change_type == "release" for row in impact_rows),
        unassignable_count=len(actionable_unassignable_rows),
        queued_count=len(queued_rows),
        force_release_required_count=len(force_release_required_rows),
        publishable_count=publishable_count,
        confirmation_required_count=confirmation_required_count,
        hard_blocked_count=hard_blocked_count,
        queued_without_confirmation_count=queued_without_confirmation_count,
        publish_gate_status=publish_gate_status,
        has_global_blockers=has_global_blockers,
        global_blocker_count=len(global_blocker_codes),
        global_blocker_codes=global_blocker_codes,
        warning_count=sum(issue.severity == "warning" for issue in issues),
        blocker_count=blocker_count,
        issues=issues,
        warnings=warnings,
        blockers=blockers,
        force_release_required_task_ids=sorted(
            row.task_state.task_id
            for row in plan.impact_rows
            if row.requires_confirmation and row.task_state.task_id is not None
        ),
        force_release_required_confirmation_keys=sorted(
            key
            for row in plan.impact_rows
            if row.requires_confirmation
            for key in [row.assignment.force_release_confirmation_key]
            if key is not None
        ),
        impact_rows=impact_rows,
    )


def _build_publish_preview(
    session: Session,
    *,
    block: StudyBlock,
    accepted_version: BlockPlanningAcceptedVersion,
    response: AssignmentPreviewResponse,
    context: BlockPlannerContext,
    accepted_version_is_stale: bool,
    accepted_version_has_current_scoring_weights: bool = True,
) -> TaskWorkspacePublishPreview:
    plan = build_planner_publish_plan(
        session,
        block=block,
        accepted_version=accepted_version,
        context=context,
        display_rows=_display_rows_from_preview_response(response),
        live_version=_live_version_from_preview_response(response),
        accepted_version_is_stale=accepted_version_is_stale,
        accepted_version_has_current_scoring_weights=(accepted_version_has_current_scoring_weights),
    )
    return _build_publish_preview_from_plan(
        session,
        block=block,
        accepted_version=accepted_version,
        context=context,
        plan=plan,
    )


def publish_accepted_version_result(
    session: Session,
    *,
    block: StudyBlock,
    draft: BlockPlanningDraft,
    accepted_version: BlockPlanningAcceptedVersion,
    actor_user_id: UUID | None,
    confirmed_force_release_keys: list[str] | None = None,
    locked_preview_live_version: PlannerPublishLiveVersion | None,
    context: BlockPlannerContext,
    accepted_version_is_stale: bool = False,
    accepted_version_has_current_scoring_weights: bool = True,
) -> PlannerPublishExecutionResult:
    if validate_planned_assignments_invariants(
        context=context,
        planned_assignments_json=accepted_version.planned_assignments_json,
    ):
        raise DomainConflictError(
            "Selected assignment plan violates planner invariants. "
            "Recompute assignments before publishing."
        )
    current_plan = build_planner_publish_plan(
        session,
        block=block,
        accepted_version=accepted_version,
        context=context,
        live_version=locked_preview_live_version,
        accepted_version_is_stale=accepted_version_is_stale,
        accepted_version_has_current_scoring_weights=(accepted_version_has_current_scoring_weights),
    )
    if current_plan.planner_invariant_violations:
        raise DomainConflictError(
            "Selected assignment plan violates planner invariants. "
            "Recompute assignments before publishing."
        )
    current_publish_preview = _build_publish_preview_from_plan(
        session,
        block=block,
        accepted_version=accepted_version,
        context=context,
        plan=current_plan,
    )
    if current_publish_preview.blocker_count > 0:
        raise DomainConflictError("Selected assignment plan has blocking publish issues.")
    return execute_planner_publish_plan(
        session,
        block=block,
        draft=draft,
        accepted_version=accepted_version,
        actor_user_id=actor_user_id,
        confirmed_force_release_keys=confirmed_force_release_keys or [],
        context=context,
        plan=current_plan,
    )


def publish_accepted_version(
    session: Session,
    *,
    block: StudyBlock,
    draft: BlockPlanningDraft,
    accepted_version: BlockPlanningAcceptedVersion,
    actor_user_id: UUID | None,
    confirmed_force_release_keys: list[str] | None = None,
    locked_preview_live_version: PlannerPublishLiveVersion | None,
    context: BlockPlannerContext,
    accepted_version_is_stale: bool = False,
    accepted_version_has_current_scoring_weights: bool = True,
) -> AssignmentPreviewPublishResponse:
    return publish_accepted_version_result(
        session,
        block=block,
        draft=draft,
        accepted_version=accepted_version,
        actor_user_id=actor_user_id,
        confirmed_force_release_keys=confirmed_force_release_keys or [],
        locked_preview_live_version=locked_preview_live_version,
        context=context,
        accepted_version_is_stale=accepted_version_is_stale,
        accepted_version_has_current_scoring_weights=(accepted_version_has_current_scoring_weights),
    ).response
