"""Workflow task-context assembly."""

from __future__ import annotations

from sqlalchemy import desc
from sqlmodel import Session, select
from study_app.config import Settings
from study_app.domain_errors import DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    Case,
    CaseArtifact,
    ReviewerEligibilityStatus,
    StudyRole,
    Task,
    TaskFinal,
    TaskStatus,
    User,
)
from study_app.schemas_workflow import (
    TaskContextResponse,
    TaskWorkflowMetadata,
)
from study_app.services.assignment_exposure import (
    active_assignment_concern_for_task,
    build_assignment_concern_summary,
)
from study_app.services.source_anes_a_final import (
    SOURCE_STATUS_LEGACY_FALLBACK,
    resolve_source_anes_a_final_for_task,
)
from study_app.services.task_ownership import (
    task_ownership_segments,
    task_ownership_time_seconds,
)
from study_app.services.task_work_context import current_task_work_read_context
from study_app.services.workflow_common import (
    build_assignment_summary,
    build_current_work_artifact_summary,
    build_task_draft_summary,
    build_task_final_summary,
    build_task_summary,
    get_active_assignment_for_task,
    get_case_artifact_summary,
    get_case_summary,
    reviewer_eligibility_blocks_editing,
)
from study_app.services.workflow_drafts import draft_for_task
from study_app.services.workflow_validation import (
    questionnaire_kind_for_role,
    source_panels_for_role,
    workflow_steps_for_task,
)
from study_app.sqltypes import sql_attr


def get_task_context(
    session: Session,
    *,
    task: Task,
    viewer: User,
    is_admin: bool,
    settings: Settings | None = None,
) -> TaskContextResponse:
    if task.assignee_user_id != viewer.id and not is_admin:
        raise PermissionError("Only the assignee or an admin may access this task.")
    active_assignment = get_active_assignment_for_task(session, task=task)
    active_assignment_concern = active_assignment_concern_for_task(
        session,
        task_id=task.id,
        task=task,
    )
    reviewer_eligibility_blocked = reviewer_eligibility_blocks_editing(task, active_assignment)
    reviewer_eligibility_status = (
        active_assignment.reviewer_eligibility_status
        if active_assignment is not None and task.role != StudyRole.A
        else None
    )
    reviewer_attestation_required = (
        task.assignee_user_id == viewer.id
        and task.role != StudyRole.A
        and active_assignment is not None
        and reviewer_eligibility_status == ReviewerEligibilityStatus.PENDING
        and active_assignment_concern is None
        and task.status != TaskStatus.TASK_LOCKED
    )
    current_work = current_task_work_read_context(session, task=task)
    current_artifact = current_work.artifact if current_work is not None else None
    draft = draft_for_task(session, task, read_context=current_work)
    latest_final = (
        session.exec(
            select(TaskFinal)
            .where(TaskFinal.task_work_artifact_id == current_artifact.id)
            .order_by(desc(sql_attr(TaskFinal.final_version)))
        ).first()
        if current_artifact is not None
        else None
    )
    final_history = session.exec(
        select(TaskFinal)
        .where(TaskFinal.task_id == task.id)
        .order_by(
            desc(sql_attr(TaskFinal.submitted_at)),
            desc(sql_attr(TaskFinal.created_at)),
            desc(sql_attr(TaskFinal.final_version)),
            desc(sql_attr(TaskFinal.id)),
        )
    ).all()
    assignment_history = session.exec(
        select(AssignmentDecision)
        .where(
            AssignmentDecision.task_id == task.id,
        )
        .order_by(desc(sql_attr(AssignmentDecision.decided_at)))
    ).all()
    case = session.get(Case, task.case_id)
    artifact = session.exec(
        select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
    ).first()
    if case is None or artifact is None:
        raise DomainInvariantError("Task context is missing its case artifact.")
    ownership_segments = task_ownership_segments(session, task=task)
    ownership_time = task_ownership_time_seconds(session, task=task)
    can_edit = (
        task.assignee_user_id == viewer.id
        and task.status != TaskStatus.TASK_LOCKED
        and active_assignment_concern is None
        and not reviewer_eligibility_blocked
    )
    workflow = TaskWorkflowMetadata(
        is_admin_view=is_admin and task.assignee_user_id != viewer.id,
        is_assignee=task.assignee_user_id == viewer.id,
        can_edit=can_edit,
        reviewer_attestation_required=reviewer_attestation_required,
        reviewer_eligibility_status=reviewer_eligibility_status,
        questionnaire_kind=questionnaire_kind_for_role(task.role),
        source_panels=source_panels_for_role(task.role),
        steps=workflow_steps_for_task(
            task,
            case=case,
            can_edit=can_edit,
            task_step=current_artifact.task_step if current_artifact is not None else None,
            work_kind=current_artifact.work_kind if current_artifact is not None else None,
        ),
    )
    assignment_concern_summary = (
        build_assignment_concern_summary(session, concern=active_assignment_concern)
        if active_assignment_concern is not None
        else None
    )
    case_artifact_summary = get_case_artifact_summary(
        session,
        case=case,
        artifact=artifact,
        viewer_role=task.role,
        is_admin=is_admin,
    )
    source_anes_a_final_id = None
    source_anes_a_submitted_at = None
    source_anes_a_resolution_status = None
    if settings is not None and settings.frozen_source_resolution_enabled:
        source_resolution = resolve_source_anes_a_final_for_task(
            session,
            task=task,
            fallback_case_artifact=artifact,
            is_admin=is_admin,
        )
        source_anes_a_final_id = source_resolution.source_final_id
        source_anes_a_submitted_at = source_resolution.source_submitted_at
        source_anes_a_resolution_status = source_resolution.status
        if (
            source_resolution.case_artifact is not None
            and source_resolution.status != SOURCE_STATUS_LEGACY_FALLBACK
        ):
            case_artifact_summary = source_resolution.case_artifact
    return TaskContextResponse(
        task=build_task_summary(session, task=task),
        case=get_case_summary(session, case=case),
        case_artifact=case_artifact_summary,
        current_work_artifact=build_current_work_artifact_summary(
            session,
            task=task,
            read_context=current_work,
        ),
        ownership_segments=ownership_segments,
        ownership_time_seconds=ownership_time,
        draft=(
            build_task_draft_summary(
                session,
                task=task,
                draft=draft,
                read_context=current_work,
            )
            if draft
            else None
        ),
        latest_final=(
            build_task_final_summary(session, task=task, final=latest_final)
            if latest_final
            else None
        ),
        final_history=[
            build_task_final_summary(session, task=task, final=final) for final in final_history
        ],
        assignment_history=[
            build_assignment_summary(session, assignment=assignment)
            for assignment in assignment_history
        ],
        workflow=workflow,
        assignment_concern=assignment_concern_summary,
        source_anes_a_final_id=source_anes_a_final_id,
        source_anes_a_submitted_at=source_anes_a_submitted_at,
        source_anes_a_resolution_status=source_anes_a_resolution_status,
    )
