"""Admin task-workspace and planner routes."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlmodel import Session

from study_app.auth.deps import require_role
from study_app.auth.policies import get_case_or_404, get_task_or_404
from study_app.config import Settings
from study_app.dependencies import get_app_settings, get_session
from study_app.models import (
    Case,
    StudyRole,
    TaskAssignmentExposureOverrideMode,
    TaskAssignmentExposureOverrideStatus,
    TaskRestrictionStatus,
    User,
    UserRole,
)
from study_app.routes._helpers import (
    PublicCaseIdPath,
    PublicTaskIdPath,
    reject_legacy_planner_query_params,
    run_domain_action,
)
from study_app.schemas_admin import (
    BulkReleasePreviewRequest,
    BulkReleaseRequest,
    RaterCorrectionMutationResponse,
    RaterCorrectionOpenRequest,
    ReleasePreviewRequest,
    ReleaseTaskRequest,
)
from study_app.schemas_admin_workspace import (
    AdminTaskAssignmentExposureOverrideListResponse,
    AdminTaskRestrictionListResponse,
    AdminTaskRestrictionMutationResponse,
    AdminTaskRestrictionResolveRequest,
    AdminTaskScopedRestrictionCreateRequest,
    AdminWorkspaceBulkReleasePreviewEnvelope,
    AdminWorkspaceCaseMutationResponse,
    AdminWorkspaceExposureBlockedEvaluatorListResponse,
    AdminWorkspaceExposureOverrideCaseActionRequest,
    AdminWorkspaceRequiredContextQuery,
    AdminWorkspaceRestrictionMutationContextQuery,
    AdminWorkspaceTaskDetail,
    AdminWorkspaceTaskListQuery,
    AdminWorkspaceTaskListResponse,
    AdminWorkspaceTaskMutationResponse,
    AdminWorkspaceTaskPreviewEnvelope,
    AnesAStepReopenMutationResponse,
    AnesAStepReopenPreviewRequest,
    AnesAStepReopenPreviewResponse,
    AnesAStepReopenRequest,
    GenericErrorResponse,
    TaskRestrictionConflictResponse,
)
from study_app.schemas_workflow import (
    CaseParticipantAddRequest,
    CaseParticipantRemoveRequest,
    ReviewerAssignmentConcernAdminOverridePendingRequest,
    ReviewerAssignmentConcernAdminResolveRequest,
)
from study_app.services.admin.task_workspace.commands import (
    add_case_participant_task_workspace_command,
    create_case_exposure_override_command,
    create_task_restriction_command,
    remove_case_participant_task_workspace_command,
    resolve_task_restriction_command,
)
from study_app.services.admin.task_workspace.detail import build_live_task_detail
from study_app.services.admin.task_workspace.live import (
    build_refresh_hint,
    build_task_list,
    task_mutation_response,
)
from study_app.services.admin_workspace_projections import build_exposure_blocked_evaluators
from study_app.services.anes_a_step_reopen import (
    preview_anes_a_step_reopen,
    reopen_anes_a_step,
)
from study_app.services.rater_corrections import (
    cancel_rater_correction,
    open_rater_correction,
)
from study_app.services.task_assignment_exposure_overrides import (
    build_task_assignment_exposure_override_summaries,
    list_task_assignment_exposure_overrides,
)
from study_app.services.task_restrictions import (
    build_task_restriction_summaries,
    list_task_restrictions,
)
from study_app.services.transitions.admin_release import (
    bulk_release_tasks,
    preview_bulk_release,
    preview_release,
    release_task_for_reassignment,
)
from study_app.services.transitions.reviewer_assignment_eligibility import (
    admin_override_pending_task_assignment_concern,
    admin_resolve_task_assignment_concern,
)

router = APIRouter(prefix="/admin/task-workspace", tags=["admin_task_workspace"])

GENERIC_CONFLICT_RESPONSE = {
    "model": GenericErrorResponse,
    "description": "Conflict",
}
TASK_RESTRICTION_CREATE_CONFLICT_RESPONSE = {
    "model": GenericErrorResponse | TaskRestrictionConflictResponse,
    "description": "Restriction conflict",
}


@router.get("/live/tasks", response_model=AdminWorkspaceTaskListResponse)
def admin_workspace_tasks(
    request: Request,
    query: Annotated[AdminWorkspaceTaskListQuery, Depends()],
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceTaskListResponse:
    if "status" in request.query_params:
        raise HTTPException(
            status_code=422,
            detail="status is not supported for live task search; use live_task_status",
        )
    if "adminQueue" in request.query_params:
        raise HTTPException(
            status_code=422,
            detail="adminQueue is not supported for live task search; use admin_queue",
        )
    return run_domain_action(session, lambda: build_task_list(session, query=query), commit=True)


def _require_explicit_context_mode(request: Request) -> None:
    if "mode" not in request.query_params:
        raise HTTPException(
            status_code=422,
            detail="mode query parameter is required; use mode=live or mode=preview",
        )


def _restriction_mutation_context_query(
    request: Request,
    query: Annotated[AdminWorkspaceRestrictionMutationContextQuery, Depends()],
    accepted_version_id: Annotated[UUID | None, Query(include_in_schema=False)] = None,
) -> AdminWorkspaceRequiredContextQuery:
    reject_legacy_planner_query_params(request.query_params.keys())
    if not query.working_draft:
        raise HTTPException(
            status_code=422,
            detail="working_draft=true is required for restriction mutations",
        )
    return AdminWorkspaceRequiredContextQuery(
        mode="preview",
        block_id=query.block_id,
        accepted_version_id=accepted_version_id,
        working_draft=query.working_draft,
        working_draft_id=query.working_draft_id,
        working_draft_token=query.working_draft_token,
    )


@router.get(
    "/live/tasks/{task_id}/detail",
    response_model=AdminWorkspaceTaskDetail,
    summary="Mutable evaluator task detail",
    description=(
        "Returns shared admin task detail for mutable evaluator tasks only (Anes-B/C/D live tasks)."
    ),
)
def admin_workspace_task_detail(
    task_id: PublicTaskIdPath,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceTaskDetail:
    task = get_task_or_404(session, task_id)
    return run_domain_action(
        session,
        lambda: build_live_task_detail(session, task=task),
        commit=True,
    )


@router.post(
    "/live/tasks/{task_id}/anes-a-step-reopen/preview",
    response_model=AnesAStepReopenPreviewResponse,
    responses={409: GENERIC_CONFLICT_RESPONSE},
)
def admin_workspace_preview_anes_a_step_reopen(
    task_id: PublicTaskIdPath,
    payload: AnesAStepReopenPreviewRequest,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AnesAStepReopenPreviewResponse:
    task = get_task_or_404(session, task_id)
    return run_domain_action(
        session,
        lambda: preview_anes_a_step_reopen(
            session,
            task=task,
            expected_task_work_artifact_id=payload.expected_task_work_artifact_id,
            expected_draft_version=payload.expected_draft_version,
        ),
        commit=True,
    )


@router.post(
    "/live/tasks/{task_id}/anes-a-step-reopen",
    response_model=AnesAStepReopenMutationResponse,
    responses={409: GENERIC_CONFLICT_RESPONSE},
)
def admin_workspace_reopen_anes_a_step(
    task_id: PublicTaskIdPath,
    payload: AnesAStepReopenRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AnesAStepReopenMutationResponse:
    task = get_task_or_404(session, task_id)
    result = run_domain_action(
        session,
        lambda: reopen_anes_a_step(
            session,
            task=task,
            admin=admin,
            payload=payload,
        ),
        commit=True,
    )
    return AnesAStepReopenMutationResponse(
        status="reopened",
        case_id=result.case_id,
        case_uuid=result.case.id,
        task_id=result.task_id,
        task_uuid=result.task.id,
        task_work_artifact_id=result.task_work_artifact_id,
        from_step=result.from_step,
        target_step=result.target_step,
        previous_draft_version=result.previous_draft_version,
        new_draft_version=result.new_draft_version,
        new_draft_id=result.new_draft_id,
        cleared_milestones=result.cleared_milestones,
        refresh_hint=build_refresh_hint(
            session,
            cases=(result.case,),
            tasks=(result.task,),
            invalidate_planner=False,
        ),
    )


@router.get("/restrictions", response_model=AdminTaskRestrictionListResponse)
def admin_workspace_task_restrictions(
    case_uuid: UUID | None = None,
    task_key: str | None = None,
    role: StudyRole | None = None,
    status: TaskRestrictionStatus | None = TaskRestrictionStatus.ACTIVE,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminTaskRestrictionListResponse:
    restrictions = list_task_restrictions(
        session,
        case_uuid=case_uuid,
        task_key=task_key,
        role=role,
        status=status,
    )
    return AdminTaskRestrictionListResponse(
        restrictions=build_task_restriction_summaries(session, restrictions=restrictions)
    )


@router.get(
    "/exposure-overrides",
    response_model=AdminTaskAssignmentExposureOverrideListResponse,
)
def admin_workspace_task_assignment_exposure_overrides(
    case_uuid: UUID | None = None,
    task_key: str | None = None,
    role: StudyRole | None = None,
    evaluator_user_id: UUID | None = None,
    status: TaskAssignmentExposureOverrideStatus | None = (
        TaskAssignmentExposureOverrideStatus.ACTIVE
    ),
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminTaskAssignmentExposureOverrideListResponse:
    overrides = list_task_assignment_exposure_overrides(
        session,
        case_uuid=case_uuid,
        task_key=task_key,
        role=role,
        evaluator_user_id=evaluator_user_id,
        status=status,
    )
    return AdminTaskAssignmentExposureOverrideListResponse(
        exposure_overrides=build_task_assignment_exposure_override_summaries(
            session,
            overrides=overrides,
        )
    )


@router.get(
    "/cases/{case_id}/exposure-blocked-evaluators",
    response_model=AdminWorkspaceExposureBlockedEvaluatorListResponse,
)
def admin_task_workspace_case_exposure_blocked_evaluators(
    case_id: PublicCaseIdPath,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceExposureBlockedEvaluatorListResponse:
    case = get_case_or_404(session, case_id)
    return AdminWorkspaceExposureBlockedEvaluatorListResponse(
        exposure_blocked_evaluators=build_exposure_blocked_evaluators(session, case=case)
    )


@router.post(
    "/cases/{case_id}/exposure-blocks/{evaluator_user_id}/fresh-assignment",
    response_model=AdminWorkspaceCaseMutationResponse,
    responses={409: GENERIC_CONFLICT_RESPONSE},
)
def admin_task_workspace_case_exposure_fresh_assignment(
    request: Request,
    case_id: PublicCaseIdPath,
    evaluator_user_id: UUID,
    payload: AdminWorkspaceExposureOverrideCaseActionRequest,
    query: Annotated[
        AdminWorkspaceRequiredContextQuery,
        Depends(_restriction_mutation_context_query),
    ],
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceCaseMutationResponse:
    _require_explicit_context_mode(request)
    case = get_case_or_404(session, case_id)
    return run_domain_action(
        session,
        lambda: create_case_exposure_override_command(
            session,
            case=case,
            evaluator_user_id=evaluator_user_id,
            payload=payload,
            actor=admin,
            context=query,
            mode=TaskAssignmentExposureOverrideMode.FRESH_ASSIGNMENT,
        ),
        commit=True,
    )


@router.post(
    "/cases/{case_id}/exposure-blocks/{evaluator_user_id}/reinstate-prior-work",
    response_model=AdminWorkspaceCaseMutationResponse,
    responses={409: GENERIC_CONFLICT_RESPONSE},
)
def admin_task_workspace_case_exposure_reinstate_prior_work(
    request: Request,
    case_id: PublicCaseIdPath,
    evaluator_user_id: UUID,
    payload: AdminWorkspaceExposureOverrideCaseActionRequest,
    query: Annotated[
        AdminWorkspaceRequiredContextQuery,
        Depends(_restriction_mutation_context_query),
    ],
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceCaseMutationResponse:
    _require_explicit_context_mode(request)
    case = get_case_or_404(session, case_id)
    return run_domain_action(
        session,
        lambda: create_case_exposure_override_command(
            session,
            case=case,
            evaluator_user_id=evaluator_user_id,
            payload=payload,
            actor=admin,
            context=query,
            mode=TaskAssignmentExposureOverrideMode.REINSTATE_PRIOR_ASSIGNMENT,
        ),
        commit=True,
    )


@router.post(
    "/live/tasks/{task_id}/restrictions",
    response_model=AdminTaskRestrictionMutationResponse,
    responses={409: TASK_RESTRICTION_CREATE_CONFLICT_RESPONSE},
)
def admin_workspace_create_task_restriction(
    request: Request,
    task_id: PublicTaskIdPath,
    payload: AdminTaskScopedRestrictionCreateRequest,
    query: Annotated[
        AdminWorkspaceRequiredContextQuery,
        Depends(_restriction_mutation_context_query),
    ],
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminTaskRestrictionMutationResponse | JSONResponse:
    _require_explicit_context_mode(request)
    task = get_task_or_404(session, task_id)
    case = session.get(Case, task.case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    result = run_domain_action(
        session,
        lambda: create_task_restriction_command(
            session,
            task=task,
            case=case,
            payload=payload,
            actor=admin,
            context=query,
        ),
        commit=True,
    )
    if result.conflict_preview is not None:
        return JSONResponse(
            status_code=409,
            content={
                "detail": result.conflict_preview.detail,
                "conflict_preview": result.conflict_preview.model_dump(mode="json"),
            },
        )
    if result.restriction_response is None:
        raise RuntimeError("Task restriction command returned no result.")
    return result.restriction_response


@router.post(
    "/live/tasks/{task_id}/restrictions/{restriction_id}/resolve",
    response_model=AdminTaskRestrictionMutationResponse,
    responses={409: GENERIC_CONFLICT_RESPONSE},
)
def admin_workspace_resolve_task_restriction(
    request: Request,
    task_id: PublicTaskIdPath,
    restriction_id: UUID,
    payload: AdminTaskRestrictionResolveRequest,
    query: Annotated[
        AdminWorkspaceRequiredContextQuery,
        Depends(_restriction_mutation_context_query),
    ],
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminTaskRestrictionMutationResponse:
    _require_explicit_context_mode(request)
    task = get_task_or_404(session, task_id)
    return run_domain_action(
        session,
        lambda: resolve_task_restriction_command(
            session,
            task=task,
            payload=payload,
            restriction_id=restriction_id,
            actor_user_id=admin.id,
            context=query,
        ),
        commit=True,
    )


@router.post(
    "/live/tasks/{task_id}/release/preview",
    response_model=AdminWorkspaceTaskPreviewEnvelope,
)
def admin_workspace_release_preview(
    task_id: PublicTaskIdPath,
    payload: ReleasePreviewRequest,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceTaskPreviewEnvelope:
    result = run_domain_action(
        session,
        lambda: preview_release(
            session,
            target=payload.target,
            path_task_id=task_id,
        ),
    )
    return AdminWorkspaceTaskPreviewEnvelope(preview=result.preview)


@router.post(
    "/live/tasks/release/preview",
    response_model=AdminWorkspaceBulkReleasePreviewEnvelope,
)
def admin_workspace_bulk_release_preview(
    payload: BulkReleasePreviewRequest,
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceBulkReleasePreviewEnvelope:
    result = run_domain_action(
        session,
        lambda: preview_bulk_release(
            session,
            targets=payload.targets,
        ),
    )
    return AdminWorkspaceBulkReleasePreviewEnvelope(preview=result.preview)


@router.post(
    "/live/tasks/{task_id}/release",
    response_model=AdminWorkspaceTaskMutationResponse,
)
def admin_workspace_release_task(
    task_id: PublicTaskIdPath,
    payload: ReleaseTaskRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceTaskMutationResponse:
    result = run_domain_action(
        session,
        lambda: release_task_for_reassignment(
            session,
            target=payload.target,
            actor=admin,
            reason=payload.reason,
            path_task_id=task_id,
            timer_snapshot=payload.timer_snapshot,
        ),
        commit=True,
    )
    return task_mutation_response(
        status="released",
        affected_task_count=result.affected_task_count,
        refresh_hint=build_refresh_hint(
            session,
            cases=result.affected_cases,
            tasks=result.affected_tasks,
        ),
    )


@router.post(
    "/live/tasks/{task_id}/rater-correction",
    response_model=RaterCorrectionMutationResponse,
    responses={409: GENERIC_CONFLICT_RESPONSE},
)
def admin_workspace_open_rater_correction(
    task_id: PublicTaskIdPath,
    payload: RaterCorrectionOpenRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> RaterCorrectionMutationResponse:
    if not settings.rater_correction_open_enabled:
        raise HTTPException(status_code=404, detail="Rater correction is not enabled.")
    task = get_task_or_404(session, task_id)
    return run_domain_action(
        session,
        lambda: open_rater_correction(
            session,
            task=task,
            admin=admin,
            payload=payload,
        ),
        commit=True,
    )


@router.post(
    "/live/tasks/{task_id}/rater-correction/cancel",
    response_model=RaterCorrectionMutationResponse,
    responses={409: GENERIC_CONFLICT_RESPONSE},
)
def admin_workspace_cancel_rater_correction(
    task_id: PublicTaskIdPath,
    payload: RaterCorrectionOpenRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> RaterCorrectionMutationResponse:
    task = get_task_or_404(session, task_id)
    return run_domain_action(
        session,
        lambda: cancel_rater_correction(
            session,
            task=task,
            admin=admin,
            reason=str(payload.reason),
        ),
        commit=True,
    )


@router.post(
    "/cases/{case_id}/participants",
    response_model=AdminWorkspaceCaseMutationResponse,
    responses={409: GENERIC_CONFLICT_RESPONSE},
)
def admin_task_workspace_add_case_participant(
    request: Request,
    case_id: PublicCaseIdPath,
    payload: CaseParticipantAddRequest,
    query: Annotated[AdminWorkspaceRequiredContextQuery, Depends()],
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceCaseMutationResponse:
    _require_explicit_context_mode(request)
    case = get_case_or_404(session, case_id)
    participant_user = session.get(User, payload.user_id)
    if participant_user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return run_domain_action(
        session,
        lambda: add_case_participant_task_workspace_command(
            session,
            case=case,
            participant_user=participant_user,
            actor=admin,
            context=query,
        ),
        commit=True,
    )


@router.post(
    "/cases/{case_id}/participants/{participant_user_id}/remove",
    response_model=AdminWorkspaceCaseMutationResponse,
    responses={409: GENERIC_CONFLICT_RESPONSE},
)
def admin_task_workspace_remove_case_participant(
    request: Request,
    case_id: PublicCaseIdPath,
    participant_user_id: UUID,
    payload: CaseParticipantRemoveRequest,
    query: Annotated[AdminWorkspaceRequiredContextQuery, Depends()],
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceCaseMutationResponse:
    _require_explicit_context_mode(request)
    case = get_case_or_404(session, case_id)
    return run_domain_action(
        session,
        lambda: remove_case_participant_task_workspace_command(
            session,
            case=case,
            participant_user_id=participant_user_id,
            actor=admin,
            reason=payload.reason,
            context=query,
        ),
        commit=True,
    )


@router.post("/live/tasks/release", response_model=AdminWorkspaceTaskMutationResponse)
def admin_workspace_bulk_release(
    payload: BulkReleaseRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceTaskMutationResponse:
    result = run_domain_action(
        session,
        lambda: bulk_release_tasks(
            session,
            targets=payload.targets,
            actor=admin,
            reason=payload.reason,
        ),
        commit=True,
    )
    return task_mutation_response(
        status="released",
        affected_task_count=result.affected_task_count,
        refresh_hint=build_refresh_hint(
            session,
            cases=result.affected_cases,
            tasks=result.affected_tasks,
        ),
    )


@router.post(
    "/live/tasks/{task_id}/assignment-concerns/current/override-pending",
    response_model=AdminWorkspaceTaskMutationResponse,
)
def admin_workspace_reviewer_assignment_concern_pending_override(
    task_id: PublicTaskIdPath,
    payload: ReviewerAssignmentConcernAdminOverridePendingRequest | None = None,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceTaskMutationResponse:
    task = get_task_or_404(session, task_id)
    case = session.get(Case, task.case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    run_domain_action(
        session,
        lambda: admin_override_pending_task_assignment_concern(
            session,
            task=task,
            actor=admin,
            reason=payload.reason if payload is not None else None,
        ),
        commit=True,
    )
    return task_mutation_response(
        status="escalated",
        affected_task_count=1,
        refresh_hint=build_refresh_hint(session, cases=[case], tasks=[task]),
    )


@router.post(
    "/live/tasks/{task_id}/assignment-concerns/current/resolve",
    response_model=AdminWorkspaceTaskMutationResponse,
)
def admin_workspace_reviewer_assignment_concern_resolution(
    task_id: PublicTaskIdPath,
    payload: ReviewerAssignmentConcernAdminResolveRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> AdminWorkspaceTaskMutationResponse:
    task = get_task_or_404(session, task_id)
    case = session.get(Case, task.case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Case not found")
    run_domain_action(
        session,
        lambda: admin_resolve_task_assignment_concern(
            session,
            task=task,
            actor=admin,
            decision=str(payload.decision),
            reason=payload.reason,
            timer_snapshot=payload.timer_snapshot,
        ),
        commit=True,
    )
    return task_mutation_response(
        status="resolved",
        affected_task_count=1,
        refresh_hint=build_refresh_hint(session, cases=[case], tasks=[task]),
    )
