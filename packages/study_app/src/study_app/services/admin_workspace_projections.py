"""Projection helpers shared by the admin workspace service."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import cast
from uuid import UUID

from sqlmodel import Session, select
from study_app.models import (
    AdminTaskActionStatus,
    AssignmentDecision,
    AssignmentQueueItem,
    AssignmentQueueStatus,
    Case,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    SecondaryWorkflowQuerySummary,
    StudyBlock,
    StudyRole,
    Task,
    TaskAssignmentExposureOverrideStatus,
    User,
)
from study_app.schemas_admin import (
    AdminCaseRow,
    AdminCaseTaskCellSummary,
    AdminTaskRestrictionSummary,
    AdminTaskWorkspaceTaskRow,
    AssignmentPreviewCandidateUser,
    AssignmentPreviewResponse,
    AssignmentPreviewTaskRow,
)
from study_app.schemas_admin_workspace import (
    AdminAssignmentPlan,
    AdminTaskAssignmentExposureOverrideSummary,
    AdminWorkspaceAdditionalRestrictionBlockedEvaluator,
    AdminWorkspaceCaseLifecycleActionBucket,
    AdminWorkspaceCaseLifecyclePublicActionStatus,
    AdminWorkspaceCaseLifecycleSummary,
    AdminWorkspaceCaseListItem,
    AdminWorkspaceContextMetadata,
    AdminWorkspaceDetailCaseItem,
    AdminWorkspaceDetailTaskCard,
    AdminWorkspaceExposureActionAvailability,
    AdminWorkspaceExposureBlockedEvaluator,
    AdminWorkspaceMode,
    AdminWorkspacePreviewSource,
    AdminWorkspacePriorReviewWorkExposureEvidence,
    AdminWorkspaceTaskCard,
    AdminWorkspaceTaskDetail,
    AdminWorkspaceTaskListItem,
    AdminWorkspaceTaskState,
    SecondaryWorkflowFinding,
    SecondaryWorkflowFindingSummary,
    SecondaryWorkflowLifecyclePayload,
    SecondaryWorkflowReleaseAction,
    SecondaryWorkflowRestrictionEffects,
)
from study_app.schemas_auth import ActiveRaterOption
from study_app.services.admin.shared import (
    ROLE_SEQUENCE,
    admin_action_label,
    enum_value,
    role_label,
)
from study_app.services.assignment_exposure import (
    active_case_participant_user_ids,
    case_assignment_exposure_excluded_user_ids,
    get_active_rater_options,
)
from study_app.services.block_planner_candidates import (
    _build_candidate_users,
    _current_assignee_user_id,
)
from study_app.services.block_planner_shared import (
    TASK_KEY_TO_ROLE,
    TASK_LABELS,
    WORKSTREAM_KEY_BY_TASK_KEY,
    _assignee_display_name,
    _informational_a_status,
    _task_cell_status,
    _user_display_map,
    case_role_slot,
    mutable_task_keys_for_case,
)
from study_app.services.public_ids import (
    require_case_public_root,
    task_identity_fields,
    workstream_public_id_from_root,
)
from study_app.services.reviewer_assignment_concern_queries import (
    assignment_concern_matches_current_task_ownership,
)
from study_app.services.secondary_workflow_lifecycle import (
    ProjectionContext as SecondaryWorkflowProjectionContext,
)
from study_app.services.secondary_workflow_lifecycle import (
    SecondaryRoleSlotFacts,
    SecondaryRoleSlotFinding,
    SecondaryRoleSlotKey,
    SecondaryRoleSlotProjection,
    SecondaryWorkflowFindingCategory,
    SecondaryWorkflowFindingCode,
    release_context_for_admin_surface,
    release_surface_includes_restriction_effects,
    summarize_findings,
)
from study_app.services.secondary_workflow_lifecycle import (
    SecondaryWorkflowRestrictionEffects as LifecycleRestrictionEffects,
)
from study_app.services.secondary_workflow_lifecycle import (
    project_slot as project_secondary_workflow_slot,
)
from study_app.services.secondary_workflow_lifecycle import (
    resolve_slots as resolve_secondary_workflow_slots,
)
from study_app.services.secondary_workflow_lifecycle.protocol_deviation_adapter import (
    protocol_deviation_findings_for_facts,
)
from study_app.services.secondary_workflow_lifecycle.release_policy import LifecycleSurface
from study_app.services.task_assignment_exposure_overrides import (
    active_task_assignment_exposure_override_map,
    build_task_assignment_exposure_override_summaries,
)
from study_app.services.task_ownership import (
    current_task_work_artifact,
    task_ownership_segments,
    task_ownership_time_seconds,
    task_work_artifact_summary,
)
from study_app.services.task_restrictions import (
    active_task_restriction_map,
    build_task_restriction_summaries,
)
from study_app.services.task_state_helpers import (
    current_work_artifact_for_task_read,
    task_is_locked_or_submitted,
    task_stage_for_task_read,
    task_step_for_task_read,
)
from study_app.services.task_work_evidence import (
    COMPLETED_EXPOSURE_OVERRIDE_DISABLED_REASON,
    PriorReviewWorkExposureEvidence,
    exposure_evidence_is_override_actionable,
    prior_review_work_exposed_user_ids,
    prior_review_work_exposure_evidence,
)
from study_app.sqltypes import sql_attr

CASE_TASK_ATTR = {
    StudyRole.A: "anes_a_workflow",
    StudyRole.B: "anes_b_evaluation",
    StudyRole.C: "anes_c_evaluation",
    StudyRole.D: "anes_d_evaluation",
}

TASK_DETAIL_ORDER = tuple(TASK_LABELS)
TASK_DETAIL_ROLE = {
    "anes_a_workflow": StudyRole.A,
    "anes_a_evaluation": StudyRole.A,
    **TASK_KEY_TO_ROLE,
}


def _coerce_assignment_concern_status(
    value: ReviewerAssignmentConcernStatus | str | None,
) -> ReviewerAssignmentConcernStatus | None:
    if value is None or isinstance(value, ReviewerAssignmentConcernStatus):
        return value
    return ReviewerAssignmentConcernStatus(enum_value(value))


def _task_detail_default_workstream_id(case: Case, *, task_key: str) -> str:
    return workstream_public_id_from_root(
        require_case_public_root(case),
        key=WORKSTREAM_KEY_BY_TASK_KEY[task_key],
    )


def _task_state(
    session: Session,
    *,
    task: Task | None,
    task_id: str | None,
    task_uuid: UUID | None,
    workstream_id: str | None,
    workflow_step_id: str | None,
    assignee_user_id: UUID | None,
    assignee_display_name: str | None,
    status: str | None,
    task_stage: str | None = None,
    candidate_count: int = 0,
    unassignable: bool = False,
    informational_only: bool = False,
) -> AdminWorkspaceTaskState:
    artifact = current_work_artifact_for_task_read(session, task=task) if task is not None else None
    task_step = (
        task_step_for_task_read(session, task=task, artifact=artifact) if task is not None else None
    )
    work_kind = (
        artifact.work_kind.value
        if artifact is not None and hasattr(artifact.work_kind, "value")
        else str(artifact.work_kind)
        if artifact is not None
        else "standard"
    )
    return AdminWorkspaceTaskState(
        task_id=task_id,
        task_uuid=task_uuid,
        workstream_id=workstream_id,
        workflow_step_id=workflow_step_id,
        assignee_user_id=assignee_user_id,
        assignee_display_name=assignee_display_name,
        status=status,
        task_stage=task_stage
        or (
            task_stage_for_task_read(task_status=status, task_step=task_step)
            if task_step is not None
            else None
        ),
        task_step=task_step,
        work_kind=work_kind,
        correction_request_id=artifact.correction_request_id if artifact is not None else None,
        due_at=task.due_at if task is not None else None,
        opened_at=artifact.opened_at if artifact is not None else None,
        started_at=artifact.started_at if artifact is not None else None,
        submitted_at=artifact.submitted_at if artifact is not None else None,
        locked_at=artifact.locked_at if artifact is not None else None,
        current_work_artifact_id=task.current_work_artifact_id if task is not None else None,
        current_assignment_decision_id=(
            task.current_assignment_decision_id if task is not None else None
        ),
        ownership_time_seconds=(
            task_ownership_time_seconds(session, task=task) if task is not None else 0
        ),
        candidate_count=candidate_count,
        unassignable=unassignable,
        informational_only=informational_only,
    )


def _preview_or_live_task_identity(
    session: Session,
    *,
    case: Case,
    task_key: str,
    task: Task | None,
    preview_row: AssignmentPreviewTaskRow | None,
) -> tuple[str | None, UUID | None, str, str | None]:
    if preview_row is not None:
        return (
            preview_row.task_id,
            preview_row.task_uuid,
            preview_row.workstream_id
            or _task_detail_default_workstream_id(case, task_key=task_key),
            preview_row.workflow_step_id,
        )
    if task is None:
        return (
            None,
            None,
            _task_detail_default_workstream_id(case, task_key=task_key),
            None,
        )
    identity = task_identity_fields(session, case=case, task=task)
    return (
        identity["task_id"],
        task.id,
        identity["workstream_id"],
        identity["workflow_step_id"],
    )


def _active_live_assignment_by_role(
    session: Session,
    *,
    case: Case,
) -> dict[str, AssignmentDecision]:
    assignments = list(
        session.exec(
            select(AssignmentDecision).where(
                sql_attr(AssignmentDecision.case_id) == case.id,
                sql_attr(AssignmentDecision.ownership_ended_at).is_(None),
            )
        ).all()
    )
    return {
        (
            assignment.role.value if hasattr(assignment.role, "value") else str(assignment.role)
        ): assignment
        for assignment in assignments
    }


def _active_live_tasks_by_role(
    session: Session,
    *,
    case: Case,
) -> dict[str, Task]:
    tasks = list(
        session.exec(
            select(Task).where(
                sql_attr(Task.case_id) == case.id,
            )
        ).all()
    )
    return {
        (task.role.value if hasattr(task.role, "value") else str(task.role)): task for task in tasks
    }


def _active_queue_by_case_role(
    session: Session,
    *,
    case: Case,
) -> dict[tuple[UUID, str], AssignmentQueueItem]:
    queue_items = list(
        session.exec(
            select(AssignmentQueueItem)
            .where(
                sql_attr(AssignmentQueueItem.case_id) == case.id,
                sql_attr(AssignmentQueueItem.status) == AssignmentQueueStatus.OPEN,
            )
            .order_by(sql_attr(AssignmentQueueItem.opened_at).desc())
        ).all()
    )
    latest_by_case_role: dict[tuple[UUID, str], AssignmentQueueItem] = {}
    for item in queue_items:
        key = (item.case_id, enum_value(item.role))
        if key in latest_by_case_role:
            continue
        latest_by_case_role[key] = item
    return latest_by_case_role


def _active_concern_by_task_id(
    session: Session,
    *,
    case: Case,
) -> dict[UUID, ReviewerAssignmentConcernStatus]:
    concerns = list(
        session.exec(
            select(ReviewerAssignmentConcern).where(
                sql_attr(ReviewerAssignmentConcern.case_id) == case.id,
                sql_attr(ReviewerAssignmentConcern.status).in_(
                    [
                        ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
                        ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
                    ]
                ),
            )
        ).all()
    )
    tasks_by_id = {
        task.id: task for task in session.exec(select(Task).where(Task.case_id == case.id)).all()
    }
    concern_by_task_id: dict[UUID, ReviewerAssignmentConcernStatus] = {}
    for concern in concerns:
        task = tasks_by_id.get(concern.task_id)
        if task is None or not assignment_concern_matches_current_task_ownership(
            concern,
            task=task,
        ):
            continue
        status = _coerce_assignment_concern_status(concern.status)
        if status is None:
            continue
        concern_by_task_id[concern.task_id] = status
    return concern_by_task_id


def build_additional_restriction_blocked_evaluators(
    session: Session,
    *,
    case: Case,
) -> list[AdminWorkspaceAdditionalRestrictionBlockedEvaluator]:
    """Return manual/additional B/C/D restriction-blocked evaluators for admin case detail."""
    excluded_user_ids = {case.anes_a_user_id} | active_case_participant_user_ids(
        session,
        case_id=case.id,
    )
    restriction_map = active_task_restriction_map(session, case_ids={case.id})
    restrictions = [
        restriction
        for (_case_id, task_key), task_restrictions in restriction_map.items()
        if TASK_DETAIL_ROLE.get(task_key) in {StudyRole.B, StudyRole.C, StudyRole.D}
        for restriction in task_restrictions
        if restriction.restricted_user_id not in excluded_user_ids
    ]
    summaries = build_task_restriction_summaries(session, restrictions=restrictions)
    grouped_summaries: dict[UUID, list[AdminTaskRestrictionSummary]] = {}
    for summary in summaries:
        grouped_summaries.setdefault(summary.restricted_user_id, []).append(summary)

    grouped: list[AdminWorkspaceAdditionalRestrictionBlockedEvaluator] = []
    for restricted_user_id, user_summaries in grouped_summaries.items():
        first_summary = user_summaries[0]
        roles = sorted(
            {
                summary.role
                if isinstance(summary.role, StudyRole)
                else StudyRole(str(summary.role))
                for summary in user_summaries
            },
            key=lambda role: role.value,
        )
        task_keys = sorted({summary.task_key for summary in user_summaries})
        grouped.append(
            AdminWorkspaceAdditionalRestrictionBlockedEvaluator(
                restricted_user_id=restricted_user_id,
                restricted_display_name=first_summary.restricted_display_name,
                restricted_username=first_summary.restricted_username,
                roles=roles,
                task_keys=task_keys,
                restrictions=sorted(
                    user_summaries,
                    key=lambda summary: (summary.task_key, summary.created_at, str(summary.id)),
                ),
                restriction_count=len(user_summaries),
            )
        )
    return sorted(
        grouped,
        key=lambda exclusion: (
            (exclusion.restricted_display_name or exclusion.restricted_username or "").lower(),
            str(exclusion.restricted_user_id),
        ),
    )


def _exposure_evidence_schema(
    evidence: PriorReviewWorkExposureEvidence,
) -> AdminWorkspacePriorReviewWorkExposureEvidence:
    return AdminWorkspacePriorReviewWorkExposureEvidence(
        exposed_user_id=evidence.exposed_user_id,
        role=evidence.role,
        task_key=evidence.task_key,
        source=evidence.source,
        assignment_decision_id=evidence.assignment_decision_id,
        task_id=evidence.task_id,
        task_work_artifact_id=evidence.task_work_artifact_id,
        task_work_artifact_status=evidence.task_work_artifact_status,
        task_step=evidence.task_step,
        started_at=evidence.started_at,
        submitted_at=evidence.submitted_at,
        locked_at=evidence.locked_at,
        updated_at=evidence.updated_at,
        work_state=evidence.work_state,
        work_state_label=evidence.work_state_label,
    )


def build_exposure_blocked_evaluators(
    session: Session,
    *,
    case: Case,
) -> list[AdminWorkspaceExposureBlockedEvaluator]:
    """Return prior-review-work exposure evidence grouped by blocked evaluator."""

    patient_care_blocked_ids = {case.anes_a_user_id} | active_case_participant_user_ids(
        session,
        case_id=case.id,
    )
    evidence_rows = [
        row
        for row in prior_review_work_exposure_evidence(session, case=case)
        if row.exposed_user_id not in patient_care_blocked_ids
    ]
    if not evidence_rows:
        return []

    active_override_map = active_task_assignment_exposure_override_map(
        session,
        case_ids={case.id},
    )
    active_overrides = [
        override
        for overrides in active_override_map.values()
        for override in overrides
        if override.status
        in {
            TaskAssignmentExposureOverrideStatus.ACTIVE,
            TaskAssignmentExposureOverrideStatus.APPLIED,
        }
    ]
    override_summaries = build_task_assignment_exposure_override_summaries(
        session,
        overrides=active_overrides,
    )
    override_summaries_by_user_id: dict[UUID, list[AdminTaskAssignmentExposureOverrideSummary]] = {}
    for summary in override_summaries:
        override_summaries_by_user_id.setdefault(summary.evaluator_user_id, []).append(summary)

    grouped_evidence: dict[UUID, list[PriorReviewWorkExposureEvidence]] = {}
    for evidence in evidence_rows:
        grouped_evidence.setdefault(evidence.exposed_user_id, []).append(evidence)

    user_by_id = _user_display_map(session, set(grouped_evidence))
    case_mutable_task_keys = set(mutable_task_keys_for_case(case))
    grouped: list[AdminWorkspaceExposureBlockedEvaluator] = []
    for evaluator_user_id, user_evidence in grouped_evidence.items():
        user = user_by_id.get(evaluator_user_id)
        active_user_overrides = sorted(
            override_summaries_by_user_id.get(evaluator_user_id, []),
            key=lambda override: (override.task_key, override.created_at, str(override.id)),
        )
        display_task_keys = sorted(
            {
                evidence.task_key
                for evidence in user_evidence
                if evidence.task_key in case_mutable_task_keys
            }
        )
        actionable_evidence = [
            evidence
            for evidence in user_evidence
            if exposure_evidence_is_override_actionable(evidence)
            and evidence.task_key in case_mutable_task_keys
        ]
        target_task_keys = sorted({evidence.task_key for evidence in actionable_evidence})
        has_completed_locked_evidence = any(
            evidence.work_state == "completed_locked" for evidence in user_evidence
        )
        target_roles = sorted(
            {
                TASK_KEY_TO_ROLE[task_key]
                for task_key in display_task_keys
                if task_key in TASK_KEY_TO_ROLE
            },
            key=lambda role: role.value,
        )
        first_target_task_key = target_task_keys[0] if target_task_keys else None
        first_target_role = (
            TASK_KEY_TO_ROLE[first_target_task_key]
            if first_target_task_key in TASK_KEY_TO_ROLE
            else None
        )
        reinstate_evidence = next(
            (
                evidence
                for evidence in actionable_evidence
                if evidence.assignment_decision_id is not None
                and evidence.task_work_artifact_id is not None
                and evidence.task_key in target_task_keys
            ),
            None,
        )
        reinstate_role = (
            TASK_KEY_TO_ROLE[reinstate_evidence.task_key]
            if reinstate_evidence is not None and reinstate_evidence.task_key in TASK_KEY_TO_ROLE
            else None
        )
        grouped.append(
            AdminWorkspaceExposureBlockedEvaluator(
                evaluator_user_id=evaluator_user_id,
                evaluator_display_name=user.display_name if user is not None else None,
                evaluator_username=user.username if user is not None else None,
                roles=target_roles,
                task_keys=display_task_keys,
                evidence=[_exposure_evidence_schema(evidence) for evidence in user_evidence],
                evidence_count=len(user_evidence),
                active_overrides=active_user_overrides,
                active_override_count=len(active_user_overrides),
                fresh_assignment_action=AdminWorkspaceExposureActionAvailability(
                    available=bool(target_task_keys),
                    disabled_reason=(
                        None
                        if target_task_keys
                        else COMPLETED_EXPOSURE_OVERRIDE_DISABLED_REASON
                        if has_completed_locked_evidence and not actionable_evidence
                        else "No mutable B/C/D tasks are available for this case."
                    ),
                    role=first_target_role,
                    task_key=first_target_task_key,
                ),
                reinstate_prior_work_action=AdminWorkspaceExposureActionAvailability(
                    available=reinstate_evidence is not None,
                    disabled_reason=(
                        None
                        if reinstate_evidence is not None
                        else COMPLETED_EXPOSURE_OVERRIDE_DISABLED_REASON
                        if has_completed_locked_evidence and not actionable_evidence
                        else "No preserved prior assignment work is available to reinstate."
                    ),
                    role=reinstate_role,
                    task_key=reinstate_evidence.task_key if reinstate_evidence else None,
                    task_id=reinstate_evidence.task_id if reinstate_evidence else None,
                    preserved_work_artifact_id=(
                        reinstate_evidence.task_work_artifact_id if reinstate_evidence else None
                    ),
                ),
            )
        )
    return sorted(
        grouped,
        key=lambda exclusion: (
            (exclusion.evaluator_display_name or exclusion.evaluator_username or "").lower(),
            str(exclusion.evaluator_user_id),
        ),
    )


def build_admin_task_details(
    session: Session,
    *,
    case: Case,
    case_item: AdminWorkspaceDetailCaseItem,
    context: AdminWorkspaceContextMetadata,
    preview_rows: list[AssignmentPreviewTaskRow] | None = None,
    task_keys: set[str] | None = None,
) -> list[AdminWorkspaceTaskDetail]:
    preview_rows_by_task_key = {row.task_key: row for row in (preview_rows or [])}
    tasks_by_role = _active_live_tasks_by_role(session, case=case)
    requested_task_keys = set(task_keys) if task_keys is not None else set(TASK_DETAIL_ORDER)
    requested_roles = {
        TASK_DETAIL_ROLE[task_key]
        for task_key in requested_task_keys
        if task_key in TASK_DETAIL_ROLE
    }
    requested_secondary_roles = {
        role for role in requested_roles if role in {StudyRole.B, StudyRole.C, StudyRole.D}
    }
    live_lifecycle_by_role = (
        _secondary_lifecycle_payloads_for_case(
            session,
            case=case,
            roles=requested_secondary_roles,
            include_restriction_effects=False,
        )
        if requested_secondary_roles
        else {}
    )
    active_assignments_by_role = _active_live_assignment_by_role(session, case=case)
    queue_by_case_role = _active_queue_by_case_role(session, case=case)
    concern_by_task_id = _active_concern_by_task_id(session, case=case)
    restriction_map = active_task_restriction_map(session, case_ids={case.id})
    restriction_summaries_by_task_key = {
        task_key: build_task_restriction_summaries(session, restrictions=restrictions)
        for (_case_id, task_key), restrictions in restriction_map.items()
    }
    restriction_user_ids_by_task_key = {
        task_key: {restriction.restricted_user_id for restriction in restrictions}
        for (_case_id, task_key), restrictions in restriction_map.items()
    }
    exposure_override_map = active_task_assignment_exposure_override_map(
        session,
        case_ids={case.id},
    )
    exposure_override_summaries_by_task_key: dict[
        str, list[AdminTaskAssignmentExposureOverrideSummary]
    ] = {}
    for (_case_id, task_key), overrides in exposure_override_map.items():
        exposure_override_summaries_by_task_key[task_key] = (
            build_task_assignment_exposure_override_summaries(
                session,
                overrides=overrides,
            )
        )
    user_ids: set[UUID] = {case.anes_a_user_id}
    for task in tasks_by_role.values():
        if task.assignee_user_id is not None:
            user_ids.add(task.assignee_user_id)
    for assignment in active_assignments_by_role.values():
        user_ids.add(assignment.assigned_user_id)
    for preview_row in preview_rows_by_task_key.values():
        if preview_row.current_assignee_user_id is not None:
            user_ids.add(preview_row.current_assignee_user_id)
        if preview_row.planned_assignee_user_id is not None:
            user_ids.add(preview_row.planned_assignee_user_id)
    user_by_id = _user_display_map(session, user_ids)
    blocked_by_reviewer_exposure = case_assignment_exposure_excluded_user_ids(session, case=case)
    prior_review_exposure_user_ids = prior_review_work_exposed_user_ids(session, case=case)

    a_task = tasks_by_role.get(StudyRole.A.value)
    workflow_assignee_id = (
        a_task.assignee_user_id
        if a_task and a_task.assignee_user_id is not None
        else case.anes_a_user_id
    )
    a_eval_assignee_id = workflow_assignee_id if case.subset_selected else None
    detail_rows: list[AdminWorkspaceTaskDetail] = []

    for task_key in TASK_DETAIL_ORDER:
        if task_key not in requested_task_keys:
            continue
        role = TASK_DETAIL_ROLE[task_key]
        preview_row = preview_rows_by_task_key.get(task_key)
        task = a_task if role == StudyRole.A else tasks_by_role.get(role.value)
        task_id, task_uuid, workstream_id, workflow_step_id = _preview_or_live_task_identity(
            session,
            case=case,
            task_key=task_key,
            task=task,
            preview_row=preview_row,
        )
        if task_key == "anes_a_workflow":
            immutable = True
            informational_only = True
            current_user_id = workflow_assignee_id
            current_status = _informational_a_status(
                case,
                a_task,
                workflow_segment="workflow",
            )
            planned_user_id = (
                preview_row.planned_assignee_user_id
                if preview_row is not None
                else workflow_assignee_id
            )
            planned_status = preview_row.status if preview_row is not None else current_status
            candidate_users: list[AssignmentPreviewCandidateUser] = []
            active_restrictions = []
            restriction_blocked_user_ids: list[UUID] = []
            exposure_blocked_user_ids: list[UUID] = []
            active_exposure_overrides: list[AdminTaskAssignmentExposureOverrideSummary] = []
            assignment_attention_state = "clear"
            active_assignment_concern_status = None
            has_protocol_deviation = False
            in_admin_queue = False
            queue_reason = None
            queue_entered_at = None
        elif task_key == "anes_a_evaluation":
            immutable = True
            informational_only = True
            current_user_id = a_eval_assignee_id
            current_status = _informational_a_status(
                case,
                a_task,
                workflow_segment="evaluation",
            )
            planned_user_id = (
                preview_row.planned_assignee_user_id
                if preview_row is not None
                else a_eval_assignee_id
            )
            planned_status = preview_row.status if preview_row is not None else current_status
            candidate_users = []
            active_restrictions = []
            restriction_blocked_user_ids = []
            exposure_blocked_user_ids = []
            active_exposure_overrides = []
            assignment_attention_state = "clear"
            active_assignment_concern_status = None
            has_protocol_deviation = False
            in_admin_queue = False
            queue_reason = None
            queue_entered_at = None
        else:
            applicable = case_role_slot(case, role).applicable
            immutable = (
                preview_row.immutable
                if preview_row is not None
                else (not applicable or task_is_locked_or_submitted(task))
            )
            informational_only = (
                preview_row.informational_only if preview_row is not None else False
            )
            current_user_id = _current_assignee_user_id(
                task=task,
                active_assignment=active_assignments_by_role.get(role.value),
            )
            current_status = _task_cell_status(
                applicable=applicable,
                task=task,
                planned_assignee_id=current_user_id if applicable else None,
            )
            planned_user_id = (
                preview_row.planned_assignee_user_id if preview_row is not None else current_user_id
            )
            planned_status = preview_row.status if preview_row is not None else current_status
            active_restrictions = (
                preview_row.active_restrictions
                if preview_row is not None
                else restriction_summaries_by_task_key.get(task_key, [])
            )
            restriction_blocked_user_ids = (
                list(preview_row.restriction_blocked_user_ids)
                if preview_row is not None
                else sorted(restriction_user_ids_by_task_key.get(task_key, set()), key=str)
            )
            exposure_blocked_user_ids = sorted(prior_review_exposure_user_ids, key=str)
            active_exposure_overrides = exposure_override_summaries_by_task_key.get(task_key, [])
            if preview_row is not None:
                candidate_users = list(preview_row.candidate_users)
            elif immutable:
                candidate_users = []
            else:
                _ordered_users, candidate_users = _build_candidate_users(
                    session,
                    role=role,
                    current_user_id=current_user_id,
                    hard_excluded_ids=blocked_by_reviewer_exposure,
                    explicit_exclusions=set(),
                    restriction_exclusions=restriction_user_ids_by_task_key.get(task_key, set()),
                )
            active_assignment_concern_status = (
                _coerce_assignment_concern_status(concern_by_task_id.get(task.id))
                if task is not None
                else None
            )
            has_protocol_deviation = _lifecycle_payload_has_protocol_deviation(
                live_lifecycle_by_role.get(role)
            )
            if has_protocol_deviation:
                assignment_attention_state = "protocol_deviation"
            elif active_assignment_concern_status is not None:
                assignment_attention_state = enum_value(active_assignment_concern_status)
            else:
                assignment_attention_state = "clear"
            queue_item = queue_by_case_role.get((case.id, role.value))
            in_admin_queue = queue_item is not None
            queue_reason = queue_item.reason if queue_item is not None else None
            queue_entered_at = queue_item.opened_at if queue_item is not None else None

        current = _task_state(
            session,
            task=task,
            task_id=task_id,
            task_uuid=task_uuid,
            workstream_id=workstream_id,
            workflow_step_id=workflow_step_id,
            assignee_user_id=current_user_id,
            assignee_display_name=_assignee_display_name(user_by_id, current_user_id),
            status=current_status,
            informational_only=informational_only,
        )
        planned = _task_state(
            session,
            task=task,
            task_id=task_id,
            task_uuid=task_uuid,
            workstream_id=workstream_id,
            workflow_step_id=workflow_step_id,
            assignee_user_id=planned_user_id,
            assignee_display_name=_assignee_display_name(user_by_id, planned_user_id),
            status=planned_status,
            task_stage=preview_row.task_stage if preview_row is not None else None,
            candidate_count=len(candidate_users),
            unassignable=(
                bool(preview_row.is_unassignable)
                if preview_row is not None
                else (
                    not informational_only
                    and not immutable
                    and planned_status != "not_applicable"
                    and planned_user_id is None
                )
            ),
            informational_only=informational_only,
        )
        current_work_artifact = None
        ownership_segments = []
        ownership_time_seconds = 0
        if task is not None:
            artifact = current_task_work_artifact(session, task=task)
            artifact_owner = (
                user_by_id.get(artifact.owner_user_id)
                if artifact is not None and artifact.owner_user_id in user_by_id
                else session.get(User, artifact.owner_user_id)
                if artifact is not None
                else None
            )
            current_work_artifact = (
                task_work_artifact_summary(session, artifact=artifact, owner=artifact_owner)
                if artifact is not None
                else None
            )
            ownership_segments = task_ownership_segments(session, task=task)
            ownership_time_seconds = task_ownership_time_seconds(session, task=task)
        live_lifecycle = live_lifecycle_by_role.get(role)
        detail_rows.append(
            AdminWorkspaceTaskDetail(
                context=context,
                case=case_item,
                task_key=task_key,
                label=preview_row.label if preview_row is not None else TASK_LABELS[task_key],
                role=(
                    preview_row.role
                    if preview_row is not None and preview_row.role is not None
                    else role
                ),
                current=current,
                planned=planned,
                current_work_artifact=current_work_artifact,
                ownership_segments=ownership_segments,
                ownership_time_seconds=ownership_time_seconds,
                candidate_users=candidate_users,
                active_restrictions=active_restrictions,
                active_restriction_count=len(active_restrictions),
                restriction_blocked_user_ids=cast(list[UUID], restriction_blocked_user_ids),
                exposure_blocked_user_ids=cast(list[UUID], exposure_blocked_user_ids),
                active_exposure_overrides=active_exposure_overrides,
                active_exposure_override_count=len(active_exposure_overrides),
                assignment_attention_state=assignment_attention_state,
                active_assignment_concern_status=active_assignment_concern_status,
                has_protocol_deviation=has_protocol_deviation,
                in_admin_queue=in_admin_queue,
                queue_reason=queue_reason,
                queue_entered_at=queue_entered_at,
                immutable=immutable,
                informational_only=informational_only,
                lifecycle=live_lifecycle if context.mode == "live" else None,
                live_lifecycle=live_lifecycle if context.mode == "preview" else None,
            )
        )

    return detail_rows


def _secondary_lifecycle_payloads_for_case(
    session: Session,
    *,
    case: Case,
    roles: set[StudyRole] | None = None,
    include_restriction_effects: bool = False,
) -> dict[StudyRole, SecondaryWorkflowLifecyclePayload]:
    requested_roles = tuple(roles) if roles is not None else (StudyRole.B, StudyRole.C, StudyRole.D)
    keys = tuple(SecondaryRoleSlotKey(case_id=case.id, role=role) for role in requested_roles)
    return {
        key.role: payload
        for key, payload in secondary_lifecycle_payloads_for_keys(
            session,
            keys=keys,
            surface="detail",
            include_restriction_effects=include_restriction_effects,
        ).items()
    }


def secondary_lifecycle_payloads_for_keys(
    session: Session,
    *,
    keys: Iterable[SecondaryRoleSlotKey],
    surface: LifecycleSurface = "detail",
    include_restriction_effects: bool = False,
) -> dict[SecondaryRoleSlotKey, SecondaryWorkflowLifecyclePayload]:
    requested_keys = tuple(
        key for key in keys if key.role in {StudyRole.B, StudyRole.C, StudyRole.D}
    )
    if not requested_keys:
        return {}
    facts_by_key = resolve_secondary_workflow_slots(session, requested_keys)
    projection_context = SecondaryWorkflowProjectionContext(
        actor_user_id=None,
        actor_role="admin",
        surface=surface,
    )
    restriction_effects_by_key = (
        _admin_generic_restriction_effects_by_key(session, facts_by_key=facts_by_key)
        if include_restriction_effects and release_surface_includes_restriction_effects(surface)
        else {}
    )
    protocol_adapter = protocol_deviation_findings_for_facts(session, facts_by_key=facts_by_key)
    return {
        key: _secondary_lifecycle_payload_with_adapter_findings(
            _secondary_lifecycle_payload_from_projection(
                project_secondary_workflow_slot(
                    facts,
                    context=projection_context,
                    release_context=release_context_for_admin_surface(
                        projection_context,
                        include_restriction_effects=include_restriction_effects,
                        restriction_effects=restriction_effects_by_key.get(key),
                    ),
                )
            ),
            adapter_findings=protocol_adapter.findings_by_key.get(key, ()),
        )
        for key, facts in facts_by_key.items()
    }


def _secondary_lifecycle_payload_with_adapter_findings(
    payload: SecondaryWorkflowLifecyclePayload,
    *,
    adapter_findings: tuple[SecondaryRoleSlotFinding, ...],
) -> SecondaryWorkflowLifecyclePayload:
    if not adapter_findings:
        return payload
    payload_findings = tuple(_schema_finding_to_lifecycle(finding) for finding in payload.findings)
    existing_codes = {finding.code for finding in payload_findings}
    findings_to_append = tuple(
        finding for finding in adapter_findings if finding.code not in existing_codes
    )
    if not findings_to_append:
        return payload
    canonical_findings = (*payload_findings, *findings_to_append)
    summary = summarize_findings(canonical_findings)
    return SecondaryWorkflowLifecyclePayload(
        release_action=payload.release_action,
        findings=[
            *payload.findings,
            *(_lifecycle_finding_to_schema(finding) for finding in findings_to_append),
        ],
        finding_summary=SecondaryWorkflowFindingSummary(
            status=summary.status,
            primary_code=summary.primary_code,
            categories=list(summary.categories),
        ),
    )


def _lifecycle_payload_has_protocol_deviation(
    payload: SecondaryWorkflowLifecyclePayload | None,
) -> bool:
    return bool(
        payload is not None
        and any(
            finding.code == SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED
            for finding in payload.findings
        )
    )


def _schema_finding_to_lifecycle(
    finding: SecondaryWorkflowFinding,
) -> SecondaryRoleSlotFinding:
    return SecondaryRoleSlotFinding(
        code=finding.code,
        category=finding.category,
        severity=finding.severity,
        owner=finding.owner,
        repairability=finding.repairability,
        entity_ids=dict(finding.entity_ids),
        context=dict(finding.context),
    )


def _lifecycle_finding_to_schema(
    finding: SecondaryRoleSlotFinding,
) -> SecondaryWorkflowFinding:
    return SecondaryWorkflowFinding(
        code=finding.code,
        category=finding.category,
        severity=finding.severity,
        owner=finding.owner,
        repairability=finding.repairability,
        entity_ids=dict(finding.entity_ids),
        context=dict(finding.context),
    )


def _admin_generic_restriction_effects_by_key(
    session: Session,
    *,
    facts_by_key: dict[SecondaryRoleSlotKey, SecondaryRoleSlotFacts],
) -> dict[SecondaryRoleSlotKey, LifecycleRestrictionEffects]:
    case_ids = {key.case_id for key in facts_by_key}
    restriction_map = active_task_restriction_map(session, case_ids=case_ids)
    effects_by_key: dict[SecondaryRoleSlotKey, LifecycleRestrictionEffects] = {}
    for key, facts in facts_by_key.items():
        assignee_user_id = facts.assignee_user_id
        if key.role not in {StudyRole.B, StudyRole.C, StudyRole.D} or assignee_user_id is None:
            continue
        task_key = CASE_TASK_ATTR[key.role]
        existing = any(
            restriction.restricted_user_id == assignee_user_id
            for restriction in restriction_map.get((key.case_id, task_key), [])
        )
        effects_by_key[key] = LifecycleRestrictionEffects(
            will_ensure_restrictions=True,
            ensure_count=1,
            create_new_count=0 if existing else 1,
            reuse_existing_count=1 if existing else 0,
            restricted_user_ids=(assignee_user_id,),
        )
    return effects_by_key


def _secondary_lifecycle_payload_from_projection(
    projection: SecondaryRoleSlotProjection,
) -> SecondaryWorkflowLifecyclePayload:
    action = projection.release_action
    restriction_effects = action.restriction_effects
    return SecondaryWorkflowLifecyclePayload(
        release_action=SecondaryWorkflowReleaseAction(
            kind=action.kind,
            task_id=action.task_id,
            task_uuid=action.task_uuid,
            role=action.role,
            assignment_decision_id=action.assignment_decision_id,
            task_work_artifact_id=action.task_work_artifact_id,
            assignee_user_id=action.assignee_user_id,
            authority_key=action.authority_key,
            reason_code=action.reason_code,
            reason=action.reason,
            restriction_effects=(
                SecondaryWorkflowRestrictionEffects(
                    will_ensure_restrictions=restriction_effects.will_ensure_restrictions,
                    ensure_count=restriction_effects.ensure_count,
                    create_new_count=restriction_effects.create_new_count,
                    reuse_existing_count=restriction_effects.reuse_existing_count,
                    restricted_user_ids=list(restriction_effects.restricted_user_ids),
                )
                if restriction_effects is not None
                else None
            ),
        ),
        findings=[
            SecondaryWorkflowFinding(
                code=finding.code,
                category=finding.category,
                severity=finding.severity,
                owner=finding.owner,
                repairability=finding.repairability,
                entity_ids=dict(finding.entity_ids),
                context=dict(finding.context),
            )
            for finding in projection.findings
        ],
        finding_summary=SecondaryWorkflowFindingSummary(
            status=projection.finding_summary.status,
            primary_code=projection.finding_summary.primary_code,
            categories=list(projection.finding_summary.categories),
        ),
    )


def _context_metadata(
    *,
    mode: AdminWorkspaceMode,
    block_id: UUID | None = None,
    accepted_version_id: UUID | None = None,
    plan_selection: str | None = None,
) -> AdminWorkspaceContextMetadata:
    preview_source: AdminWorkspacePreviewSource | None = None
    if mode == "preview":
        preview_source = cast(
            AdminWorkspacePreviewSource,
            plan_selection
            if plan_selection is not None
            else "accepted_version"
            if accepted_version_id is not None
            else "working_draft",
        )
    return AdminWorkspaceContextMetadata(
        mode=mode,
        workspace="planner" if mode == "preview" else "browse",
        block_id=block_id,
        accepted_version_id=accepted_version_id,
        plan_selection=preview_source,
        preview_source=preview_source,
    )


def _task_state_from_case_cell(
    cell: AdminCaseTaskCellSummary,
    *,
    planned: bool,
) -> AdminWorkspaceTaskState | None:
    if planned:
        if not (
            cell.draft_present
            or cell.draft_status is not None
            or cell.draft_task_stage is not None
            or cell.draft_assignee_user_id is not None
            or cell.draft_candidate_count > 0
            or cell.draft_unassignable
        ):
            return None
        return AdminWorkspaceTaskState(
            task_id=cell.task_id,
            task_uuid=cell.task_uuid,
            assignee_user_id=cell.draft_assignee_user_id,
            assignee_display_name=cell.draft_assignee_display_name,
            status=cell.draft_status,
            task_stage=cell.draft_task_stage
            or (
                task_stage_for_task_read(
                    task_status=cell.draft_status,
                    task_step=None,
                )
                if cell.draft_status in {"assigned", "task_assigned"}
                else None
            ),
            candidate_count=cell.draft_candidate_count,
            unassignable=cell.draft_unassignable,
        )
    if not (
        cell.task_id is not None
        or cell.task_uuid is not None
        or cell.assignee_user_id is not None
        or cell.assignee_display_name is not None
        or cell.status is not None
        or cell.task_stage is not None
        or cell.task_step is not None
        or cell.due_at is not None
        or cell.submitted_at is not None
        or cell.locked_at is not None
    ):
        return None
    return AdminWorkspaceTaskState(
        task_id=cell.task_id,
        task_uuid=cell.task_uuid,
        assignee_user_id=cell.assignee_user_id,
        assignee_display_name=cell.assignee_display_name,
        status=cell.status,
        task_stage=cell.task_stage
        or (
            task_stage_for_task_read(task_status=cell.status, task_step=cell.task_step)
            if cell.task_step is not None
            else None
        ),
        task_step=cell.task_step,
        work_kind=cell.work_kind,
        correction_request_id=cell.correction_request_id,
        due_at=cell.due_at,
        submitted_at=cell.submitted_at,
        locked_at=cell.locked_at,
    )


def _task_card_from_case_row(
    session: Session,
    row: AdminCaseRow,
    *,
    role: StudyRole,
) -> AdminWorkspaceTaskCard:
    cell: AdminCaseTaskCellSummary = getattr(row, CASE_TASK_ATTR[role])
    return AdminWorkspaceTaskCard(
        role=role,
        current=_task_state_from_case_cell(cell, planned=False),
        planned=_task_state_from_case_cell(cell, planned=True),
    )


def _detail_task_card_from_case_row(
    row: AdminCaseRow,
    *,
    role: StudyRole,
) -> AdminWorkspaceDetailTaskCard:
    cell: AdminCaseTaskCellSummary = getattr(row, CASE_TASK_ATTR[role])
    return AdminWorkspaceDetailTaskCard(
        role=role,
        current=_task_state_from_case_cell(cell, planned=False),
        planned=_task_state_from_case_cell(cell, planned=True),
    )


PUBLIC_CASE_LIFECYCLE_ACTION_FLAGS: tuple[tuple[str, AdminTaskActionStatus], ...] = (
    ("has_visible_needs_reassignment", AdminTaskActionStatus.NEEDS_REASSIGNMENT),
    (
        "has_visible_assignment_concern_escalated",
        AdminTaskActionStatus.ASSIGNMENT_CONCERN_ESCALATED,
    ),
    ("has_visible_protocol_deviation", AdminTaskActionStatus.PROTOCOL_DEVIATION),
)


def case_lifecycle_summaries_by_case_id(
    rows: Iterable[AdminCaseRow],
    *,
    summaries_by_case_role: Mapping[tuple[UUID, str], SecondaryWorkflowQuerySummary],
    case_level_protocol_case_ids: set[UUID],
) -> dict[UUID, AdminWorkspaceCaseLifecycleSummary]:
    materialized_rows = list(rows)
    case_ids = {row.case_uuid for row in materialized_rows}
    summaries_by_case_id: dict[UUID, list[SecondaryWorkflowQuerySummary]] = {
        case_id: [] for case_id in case_ids
    }
    for (case_id, _role), summary in summaries_by_case_role.items():
        if case_id in summaries_by_case_id:
            summaries_by_case_id[case_id].append(summary)
    return {
        case_id: _case_lifecycle_summary_from_summaries(
            summaries,
            has_case_level_protocol_deviation=case_id in case_level_protocol_case_ids,
        )
        for case_id, summaries in summaries_by_case_id.items()
    }


def _case_lifecycle_summary_from_summaries(
    summaries: list[SecondaryWorkflowQuerySummary],
    *,
    has_case_level_protocol_deviation: bool,
) -> AdminWorkspaceCaseLifecycleSummary:
    action_status, action_bucket, visible_reasons = _case_lifecycle_public_action_display(
        summaries,
        has_case_level_protocol_deviation=has_case_level_protocol_deviation,
    )

    finding_status = _case_lifecycle_finding_status(
        summaries,
        has_case_level_protocol_deviation=has_case_level_protocol_deviation,
    )
    categories = _case_lifecycle_finding_categories(
        summaries,
        has_case_level_protocol_deviation=has_case_level_protocol_deviation,
    )
    primary_code = _case_lifecycle_primary_finding_code(
        summaries,
        has_case_level_protocol_deviation=has_case_level_protocol_deviation,
    )
    has_visible_lifecycle_issue = any(summary.has_visible_lifecycle_issue for summary in summaries)
    return AdminWorkspaceCaseLifecycleSummary(
        public_action_status=action_status,
        public_action_bucket=action_bucket,
        visible_reasons=visible_reasons,
        finding_summary=SecondaryWorkflowFindingSummary(
            status=finding_status,
            primary_code=primary_code,
            categories=categories,
        ),
        public_lifecycle_issue_status=("visible" if has_visible_lifecycle_issue else "none"),
        has_visible_lifecycle_finding=(
            has_case_level_protocol_deviation
            or any(summary.has_visible_lifecycle_finding for summary in summaries)
        ),
        has_visible_lifecycle_action=(
            has_case_level_protocol_deviation
            or any(summary.has_visible_lifecycle_action for summary in summaries)
        ),
        has_visible_needs_reassignment=any(
            summary.has_visible_needs_reassignment for summary in summaries
        ),
        has_visible_assignment_concern_escalated=any(
            summary.has_visible_assignment_concern_escalated for summary in summaries
        ),
        has_visible_protocol_deviation=(
            has_case_level_protocol_deviation
            or any(summary.has_visible_protocol_deviation for summary in summaries)
        ),
        has_visible_blocking_integrity=any(
            summary.has_visible_blocking_integrity for summary in summaries
        ),
        has_visible_lifecycle_issue=has_visible_lifecycle_issue,
    )


def _case_lifecycle_public_action_display(
    summaries: list[SecondaryWorkflowQuerySummary],
    *,
    has_case_level_protocol_deviation: bool,
) -> tuple[
    AdminWorkspaceCaseLifecyclePublicActionStatus,
    AdminWorkspaceCaseLifecycleActionBucket,
    list[str],
]:
    actions: list[tuple[StudyRole | None, AdminTaskActionStatus]] = []
    for role in ROLE_SEQUENCE:
        for summary in summaries:
            if enum_value(summary.role) != role.value:
                continue
            for flag_name, action_status in PUBLIC_CASE_LIFECYCLE_ACTION_FLAGS:
                if getattr(summary, flag_name, False):
                    actions.append((role, action_status))
    if has_case_level_protocol_deviation:
        actions.append((None, AdminTaskActionStatus.PROTOCOL_DEVIATION))
    if not actions:
        return "none", "no_action", []

    visible_reasons = [
        f"{role_label(role)}: {admin_action_label(status)}"
        if role is not None
        else "Case: Protocol deviation"
        for role, status in actions
    ]
    unique_statuses = {status for _role, status in actions}
    action_status = cast(
        AdminWorkspaceCaseLifecyclePublicActionStatus,
        enum_value(next(iter(unique_statuses))) if len(unique_statuses) == 1 else "multiple",
    )
    action_bucket: AdminWorkspaceCaseLifecycleActionBucket = (
        "multiple" if action_status == "multiple" else "action_required"
    )
    return action_status, action_bucket, visible_reasons


def _case_lifecycle_finding_status(
    summaries: list[SecondaryWorkflowQuerySummary],
    *,
    has_case_level_protocol_deviation: bool,
):
    if any(summary.visible_finding_status == "blocked" for summary in summaries):
        return "blocked"
    if has_case_level_protocol_deviation or any(
        summary.visible_finding_status == "action_required" for summary in summaries
    ):
        return "action_required"
    return "none"


def _case_lifecycle_finding_categories(
    summaries: list[SecondaryWorkflowQuerySummary],
    *,
    has_case_level_protocol_deviation: bool,
) -> list[SecondaryWorkflowFindingCategory]:
    categories: list[SecondaryWorkflowFindingCategory] = []
    seen: set[SecondaryWorkflowFindingCategory] = set()
    for summary in summaries:
        for raw_category in summary.visible_finding_categories:
            category = SecondaryWorkflowFindingCategory(str(raw_category))
            if category not in seen:
                categories.append(category)
                seen.add(category)
    if has_case_level_protocol_deviation:
        protocol_category = SecondaryWorkflowFindingCategory.PROTOCOL
        if protocol_category not in seen:
            categories.append(protocol_category)
    return categories


def _case_lifecycle_primary_finding_code(
    summaries: list[SecondaryWorkflowQuerySummary],
    *,
    has_case_level_protocol_deviation: bool,
) -> SecondaryWorkflowFindingCode | None:
    for role in ROLE_SEQUENCE:
        for summary in summaries:
            if enum_value(summary.role) == role.value and summary.visible_primary_finding_code:
                return SecondaryWorkflowFindingCode(str(summary.visible_primary_finding_code))
    if has_case_level_protocol_deviation:
        return SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED
    return None


def _case_item_from_row(
    session: Session,
    row: AdminCaseRow,
    *,
    lifecycle_summary: AdminWorkspaceCaseLifecycleSummary,
) -> AdminWorkspaceCaseListItem:
    return AdminWorkspaceCaseListItem(
        case_id=row.case_id,
        case_uuid=row.case_uuid,
        case_display_name=row.case_display_name,
        block_id=row.block_id,
        block_label=row.block_label,
        block_phase=row.block_phase,
        assignment_block_id=row.assignment_block_id,
        assignment_block_label=row.assignment_block_label,
        accrual_block_id=row.accrual_block_id,
        accrual_block_label=row.accrual_block_label,
        index_accrued_at=row.index_accrued_at,
        is_carry_forward=row.is_carry_forward,
        patient_mrn=row.patient_mrn,
        patient_age_years_at_accrual=row.patient_age_years_at_accrual,
        procedure_date=row.procedure_date,
        surgical_specialty=row.surgical_specialty,
        procedure_name=row.procedure_name,
        case_status=row.case_status,
        subset_selected=row.subset_selected,
        subset_locked_at=row.subset_locked_at,
        lifecycle_summary=lifecycle_summary,
        owner_user_id=row.anes_a_user_id,
        owner_display_name=row.anes_a_display_name,
        task_cards=[
            _task_card_from_case_row(
                session,
                row,
                role=role,
            )
            for role in ROLE_SEQUENCE
        ],
    )


def _detail_case_item_from_row(
    session: Session,
    row: AdminCaseRow,
    *,
    lifecycle_summary: AdminWorkspaceCaseLifecycleSummary,
) -> AdminWorkspaceDetailCaseItem:
    return AdminWorkspaceDetailCaseItem(
        case_id=row.case_id,
        case_uuid=row.case_uuid,
        case_display_name=row.case_display_name,
        block_id=row.block_id,
        block_label=row.block_label,
        block_phase=row.block_phase,
        assignment_block_id=row.assignment_block_id,
        assignment_block_label=row.assignment_block_label,
        accrual_block_id=row.accrual_block_id,
        accrual_block_label=row.accrual_block_label,
        index_accrued_at=row.index_accrued_at,
        is_carry_forward=row.is_carry_forward,
        patient_mrn=row.patient_mrn,
        patient_age_years_at_accrual=row.patient_age_years_at_accrual,
        procedure_date=row.procedure_date,
        surgical_specialty=row.surgical_specialty,
        procedure_name=row.procedure_name,
        case_status=row.case_status,
        subset_selected=row.subset_selected,
        subset_locked_at=row.subset_locked_at,
        lifecycle_summary=lifecycle_summary,
        owner_user_id=row.anes_a_user_id,
        owner_display_name=row.anes_a_display_name,
        task_cards=[
            _detail_task_card_from_case_row(
                row,
                role=role,
            )
            for role in ROLE_SEQUENCE
        ],
    )


def _case_item_with_selected_assignment_block(
    case_item: AdminWorkspaceCaseListItem | AdminWorkspaceDetailCaseItem,
    *,
    block: StudyBlock,
) -> AdminWorkspaceCaseListItem | AdminWorkspaceDetailCaseItem:
    return case_item.model_copy(
        update={
            "block_id": block.id,
            "block_label": block.display_label,
            "block_phase": block.phase,
            "assignment_block_id": block.id,
            "assignment_block_label": block.display_label,
            "is_carry_forward": bool(
                case_item.accrual_block_id is not None and case_item.accrual_block_id != block.id
            ),
        }
    )


def _task_state_from_live_row(row: AdminTaskWorkspaceTaskRow) -> AdminWorkspaceTaskState:
    return AdminWorkspaceTaskState(
        task_id=row.task_id,
        task_uuid=row.task_uuid,
        workstream_id=row.workstream_id,
        workflow_step_id=row.workflow_step_id,
        assignee_user_id=row.assignee_user_id,
        assignee_display_name=row.assignee_display_name,
        status=row.status,
        task_stage=row.task_stage,
        task_step=row.task_step,
        due_at=row.due_at,
        opened_at=row.opened_at,
        started_at=row.started_at,
        submitted_at=row.submitted_at,
        locked_at=row.locked_at,
    )


def _task_state_from_preview_row(
    row: AssignmentPreviewTaskRow,
    *,
    planned: bool,
) -> AdminWorkspaceTaskState | None:
    assignee_user_id = row.planned_assignee_user_id if planned else row.current_assignee_user_id
    assignee_display_name = (
        row.planned_assignee_display_name if planned else row.current_assignee_display_name
    )
    if not planned and not (
        row.task_id is not None
        or row.task_uuid is not None
        or assignee_user_id is not None
        or assignee_display_name is not None
        or row.status is not None
        or row.task_stage is not None
        or row.task_step is not None
        or row.due_at is not None
        or row.submitted_at is not None
        or row.locked_at is not None
    ):
        return None
    if planned and not (
        assignee_user_id is not None
        or assignee_display_name is not None
        or row.status is not None
        or row.candidate_count > 0
        or row.is_unassignable
        or row.informational_only
    ):
        return None
    return AdminWorkspaceTaskState(
        task_id=row.task_id,
        task_uuid=row.task_uuid,
        workstream_id=row.workstream_id,
        workflow_step_id=row.workflow_step_id,
        assignee_user_id=assignee_user_id,
        assignee_display_name=assignee_display_name,
        status=row.status,
        task_stage=row.task_stage
        or (
            task_stage_for_task_read(task_status=row.status, task_step=row.task_step)
            if row.task_step is not None
            else None
        ),
        task_step=row.task_step,
        due_at=row.due_at,
        submitted_at=row.submitted_at,
        locked_at=row.locked_at,
        candidate_count=row.candidate_count if planned else 0,
        unassignable=row.is_unassignable if planned else False,
        informational_only=row.informational_only if planned else False,
    )


def _task_list_item_from_live_row(row: AdminTaskWorkspaceTaskRow) -> AdminWorkspaceTaskListItem:
    return AdminWorkspaceTaskListItem(
        case_id=row.case_id,
        case_uuid=row.case_uuid,
        case_display_name=row.case_display_name,
        block_id=row.block_id,
        block_label=row.block_label,
        assignment_block_id=row.assignment_block_id,
        assignment_block_label=row.assignment_block_label,
        accrual_block_id=row.accrual_block_id,
        accrual_block_label=row.accrual_block_label,
        index_accrued_at=row.index_accrued_at,
        is_carry_forward=row.is_carry_forward,
        subset_selected=row.subset_selected,
        case_status=row.case_status,
        role=row.role,
        current=_task_state_from_live_row(row),
        participant_count=row.participant_count,
        assignment_attention_state=row.assignment_attention_state,
        active_assignment_concern_status=row.active_assignment_concern_status,
        in_admin_queue=row.in_admin_queue,
        queue_reason=row.queue_reason,
        queue_entered_at=row.queue_entered_at,
        has_protocol_deviation=row.has_protocol_deviation,
        lifecycle=row.lifecycle,
    )


def _draft_task_rows_by_case_role(
    planner: AssignmentPreviewResponse | None,
) -> dict[tuple[UUID, str], object]:
    if planner is None:
        return {}
    return {
        (row.case_uuid, enum_value(row.role)): row
        for row in planner.task_rows
        if row.role in {StudyRole.B, StudyRole.C, StudyRole.D}
    }


def _assignment_plan_from_response(
    *,
    block: StudyBlock,
    response: AssignmentPreviewResponse,
    accepted_version_id: UUID | None,
    plan_selection: str | None = None,
) -> AdminAssignmentPlan:
    preview_source = cast(
        AdminWorkspacePreviewSource,
        plan_selection
        if plan_selection is not None
        else "accepted_version"
        if accepted_version_id is not None
        else "working_draft",
    )
    return AdminAssignmentPlan(
        context=AdminWorkspaceContextMetadata(
            mode="preview",
            workspace="planner",
            block_id=block.id,
            accepted_version_id=accepted_version_id,
            plan_selection=preview_source,
            preview_source=preview_source,
        ),
        block=response.block,
        preview=response.preview,
        working_draft=response.draft,
        accepted_versions=response.accepted_versions,
        selected_accepted_version=response.selected_accepted_version,
        live_version=response.live_version,
        publish_preview=response.publish_preview,
        task_rows=response.task_rows,
        initialized=True,
    )


def _available_participant_raters(
    session: Session,
    *,
    case: Case,
) -> list[ActiveRaterOption]:
    active_ids = active_case_participant_user_ids(session, case_id=case.id)
    return [option for option in get_active_rater_options(session) if option.id not in active_ids]
