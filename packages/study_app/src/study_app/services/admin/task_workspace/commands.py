"""Admin task-workspace command orchestration."""

from __future__ import annotations

import hmac
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from uuid import UUID

from sqlmodel import Session, select
from study_app.db import advisory_lock
from study_app.domain_errors import DomainConflictError, DomainNotFoundError
from study_app.models import (
    Case,
    StudyBlock,
    StudyRole,
    Task,
    TaskAssignmentExposureOverride,
    TaskAssignmentExposureOverrideMode,
    TaskAssignmentRestriction,
    TaskRestrictionSource,
    User,
)
from study_app.schemas_admin import (
    AssignmentPreviewAcceptRequest,
    AssignmentPreviewRecomputeRequest,
    AssignmentPreviewResetRequest,
)
from study_app.schemas_admin_cases_live import AdminLiveCasesContextQuery
from study_app.schemas_admin_cases_preview import AdminPreviewCasesContextQuery
from study_app.schemas_admin_workspace import (
    AdminAssignmentPlan,
    AdminAssignmentPlanMutationResponse,
    AdminAssignmentPlanPublishMutationResponse,
    AdminAssignmentPlanPublishRequest,
    AdminTaskAssignmentExposureOverrideCreateRequest,
    AdminTaskAssignmentExposureOverrideMutationResponse,
    AdminTaskAssignmentExposureOverrideResolveRequest,
    AdminTaskRestrictionMutationResponse,
    AdminTaskRestrictionResolveRequest,
    AdminTaskScopedRestrictionCreateRequest,
    AdminWorkspaceCaseMutationResponse,
    AdminWorkspaceContextQuery,
    AdminWorkspaceExposureOverrideCaseActionRequest,
    TaskRestrictionConflictPreview,
)
from study_app.services.admin.cases import build_admin_case_detail
from study_app.services.admin.task_workspace.live import build_refresh_hint
from study_app.services.admin.task_workspace.preview import (
    assignment_plan_from_response,
    assignment_plan_mutation_response,
    assignment_plan_publish_mutation_response,
)
from study_app.services.admin.task_workspace.preview import (
    build_case_detail as build_preview_case_detail,
)
from study_app.services.assignment_exposure import add_case_participant, remove_case_participant
from study_app.services.block_capabilities import block_supports_draft_view
from study_app.services.block_planner import (
    _refresh_working_draft_assignments_unlocked,
    accept_working_draft,
    get_existing_block_planner,
    publish_accepted_version_result,
    recompute_block_planner,
    reset_block_planner,
    revert_accepted_version,
)
from study_app.services.block_planner_shared import block_planner_mutation_lock_key
from study_app.services.public_ids import case_identity_fields
from study_app.services.task_assignment_exposure_overrides import (
    build_task_assignment_exposure_override_summaries,
    create_task_assignment_exposure_override,
    resolve_task_assignment_exposure_override,
)
from study_app.services.task_restrictions import (
    build_task_restriction_summaries,
    create_task_restriction,
    resolve_task_restriction,
    restriction_conflict_preview,
    restriction_role_for_task_key,
    restriction_task_key_for_role,
)
from study_app.services.task_work_evidence import (
    COMPLETED_EXPOSURE_OVERRIDE_DISABLED_REASON,
    exposure_evidence_is_override_actionable,
    prior_review_work_exposure_evidence,
)
from study_app.services.transitions.admin_release import (
    release_task_and_ensure_restriction_for_reassignment,
)


def _preview_block_detail() -> str:
    return (
        "Assignment preview is only available for Phase 1, Phase 2 Queue, "
        "and Phase 2 Active blocks."
    )


WORKING_DRAFT_PARTICIPANT_EDIT_MESSAGE = (
    "Case anesthetists can only be edited from the current Planner Studio working draft."
)
WORKING_DRAFT_RESTRICTION_EDIT_MESSAGE = (
    "Task restrictions can only be edited from the current Planner Studio working draft."
)


def require_preview_block(session: Session, block_id: UUID) -> StudyBlock:
    block = session.get(StudyBlock, block_id)
    if block is None:
        raise DomainNotFoundError("Block not found")
    if not block_supports_draft_view(block):
        raise DomainConflictError(_preview_block_detail())
    return block


def recompute_planner_working_draft_command(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    payload: AssignmentPreviewRecomputeRequest | None,
) -> AdminAssignmentPlanMutationResponse:
    response = recompute_block_planner(
        session,
        block=block,
        actor_user_id=actor_user_id,
        payload=payload or AssignmentPreviewRecomputeRequest(),
    )
    return assignment_plan_mutation_response(
        block=block,
        response=response,
        accepted_version_id=None,
    )


def reset_planner_working_draft_command(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    payload: AssignmentPreviewResetRequest | None,
) -> AdminAssignmentPlanMutationResponse:
    response = reset_block_planner(
        session,
        block=block,
        actor_user_id=actor_user_id,
        payload=payload,
    )
    return assignment_plan_mutation_response(
        block=block,
        response=response,
        accepted_version_id=payload.accepted_version_id if payload is not None else None,
    )


def save_planner_version_command(
    session: Session,
    *,
    block: StudyBlock,
    actor_user_id: UUID | None,
    payload: AssignmentPreviewAcceptRequest,
) -> AdminAssignmentPlanMutationResponse:
    response = accept_working_draft(
        session,
        block=block,
        actor_user_id=actor_user_id,
        payload=payload,
    )
    return assignment_plan_mutation_response(
        block=block,
        response=response,
        accepted_version_id=response.selected_accepted_version.id
        if response.selected_accepted_version is not None
        else None,
    )


def restore_planner_version_command(
    session: Session,
    *,
    block: StudyBlock,
    accepted_version_id: UUID,
    actor_user_id: UUID | None,
) -> AdminAssignmentPlanMutationResponse:
    response = revert_accepted_version(
        session,
        block=block,
        accepted_version_id=accepted_version_id,
        actor_user_id=actor_user_id,
    )
    return assignment_plan_mutation_response(
        block=block,
        response=response,
        accepted_version_id=response.selected_accepted_version.id
        if response.selected_accepted_version is not None
        else None,
    )


def publish_planner_version_command(
    session: Session,
    *,
    block: StudyBlock,
    accepted_version_id: UUID,
    actor_user_id: UUID | None,
    payload: AdminAssignmentPlanPublishRequest,
) -> AdminAssignmentPlanPublishMutationResponse:
    publish_result = publish_accepted_version_result(
        session,
        block=block,
        actor_user_id=actor_user_id,
        accepted_version_id=accepted_version_id,
        confirmed_force_release_keys=payload.confirmed_force_release_confirmation_keys,
    )
    snapshot = get_existing_block_planner(
        session,
        block=block,
        selected_accepted_version_id=accepted_version_id,
    )
    return assignment_plan_publish_mutation_response(
        block=block,
        publish=publish_result.response,
        snapshot=snapshot,
        affected_block_ids=publish_result.affected_block_ids,
    )


@dataclass(frozen=True)
class CreateTaskRestrictionCommandResult:
    restriction_response: AdminTaskRestrictionMutationResponse | None = None
    conflict_preview: TaskRestrictionConflictPreview | None = None


def _mutable_task_key(task: Task) -> str:
    task_role = task.role if isinstance(task.role, StudyRole) else StudyRole(str(task.role))
    if task_role not in {StudyRole.B, StudyRole.C, StudyRole.D}:
        raise DomainConflictError(
            "Task restrictions are only available for mutable evaluator tasks."
        )
    return restriction_task_key_for_role(task_role)


def _block_planner_lock_for_case(
    session: Session,
    case: Case,
) -> AbstractContextManager[None]:
    if case.block_id is None:
        return nullcontext()
    return advisory_lock(session, block_planner_mutation_lock_key(case.block_id))


def _participant_edit_lock(
    session: Session,
    *,
    case: Case,
    context: AdminWorkspaceContextQuery,
) -> AbstractContextManager[None]:
    if context.mode != "preview":
        return _block_planner_lock_for_case(session, case)
    if context.block_id is None:
        raise DomainConflictError("block_id is required when mode=preview")
    block = require_preview_block(session, context.block_id)
    return advisory_lock(session, block_planner_mutation_lock_key(block.id))


def _planner_mutation_lock(
    session: Session,
    *,
    case: Case,
    context: AdminWorkspaceContextQuery,
) -> AbstractContextManager[None]:
    if context.mode != "preview":
        return _block_planner_lock_for_case(session, case)
    if context.block_id is None:
        raise DomainConflictError("block_id is required when mode=preview")
    block = require_preview_block(session, context.block_id)
    return advisory_lock(session, block_planner_mutation_lock_key(block.id))


def _refresh_case_working_draft_unlocked(
    session: Session,
    *,
    case: Case,
    role: StudyRole | str,
    actor_user_id: UUID | None,
    block: StudyBlock | None = None,
) -> AdminAssignmentPlan | None:
    return_refreshed_plan = block is not None
    if block is None:
        if case.block_id is None:
            return None
        block = session.get(StudyBlock, case.block_id)
        if block is None:
            return None
    response = _refresh_working_draft_assignments_unlocked(
        session,
        block=block,
        actor_user_id=actor_user_id,
        return_response=return_refreshed_plan,
    )
    if not return_refreshed_plan:
        return None
    if response is None:
        raise RuntimeError("Working draft refresh did not return assignment plan state.")
    return assignment_plan_from_response(block=block, response=response)


def _case_tasks(session: Session, *, case: Case) -> list[Task]:
    return list(session.exec(select(Task).where(Task.case_id == case.id)).all())


def _ensure_working_draft_context_shape(
    context: AdminWorkspaceContextQuery,
    *,
    message: str,
) -> None:
    if context.mode != "preview":
        return
    if context.accepted_version_id is not None or not context.working_draft:
        raise DomainConflictError(message)


def _ensure_participant_edit_context_shape(context: AdminWorkspaceContextQuery) -> None:
    _ensure_working_draft_context_shape(
        context,
        message=WORKING_DRAFT_PARTICIPANT_EDIT_MESSAGE,
    )


def _ensure_current_working_draft_context(
    session: Session,
    *,
    case: Case,
    context: AdminWorkspaceContextQuery,
) -> StudyBlock | None:
    _ensure_participant_edit_context_shape(context)
    if context.mode != "preview":
        return None
    if context.block_id is None:
        raise DomainConflictError("block_id is required when mode=preview")
    if context.working_draft_id is None or not context.working_draft_token:
        raise DomainConflictError("Reviewed assignment draft is required.")
    block = require_preview_block(session, context.block_id)
    planner = get_existing_block_planner(
        session,
        block=block,
        selected_accepted_version_id=None,
    )
    identity = case_identity_fields(session, case=case)
    if not any(row.case_id == identity["case_id"] for row in planner.task_rows):
        raise DomainConflictError("Case is not visible in this preview block.")
    draft = planner.draft
    if (
        draft is None
        or not draft.is_current_with_preview
        or context.working_draft_id != draft.id
        or not hmac.compare_digest(context.working_draft_token, draft.review_token)
    ):
        raise DomainConflictError("Reviewed assignment draft is no longer current.")
    return block


def _ensure_current_restriction_context(
    session: Session,
    *,
    case: Case,
    context: AdminWorkspaceContextQuery,
) -> StudyBlock | None:
    if context.mode != "preview":
        raise DomainConflictError(WORKING_DRAFT_RESTRICTION_EDIT_MESSAGE)
    _ensure_working_draft_context_shape(
        context,
        message=WORKING_DRAFT_RESTRICTION_EDIT_MESSAGE,
    )
    return _ensure_current_working_draft_context(session, case=case, context=context)


def _preview_affected_block_ids(context: AdminWorkspaceContextQuery) -> list[UUID]:
    if context.mode == "preview" and context.block_id is not None:
        return [context.block_id]
    return []


def _case_mutation_response(
    session: Session,
    *,
    case: Case,
    context: AdminWorkspaceContextQuery,
    assignment_plan: AdminAssignmentPlan | None = None,
) -> AdminWorkspaceCaseMutationResponse:
    identity = case_identity_fields(session, case=case)
    if context.mode == "preview":
        _ensure_participant_edit_context_shape(context)
        if context.block_id is None:
            raise DomainConflictError("block_id is required when mode=preview")
        block = require_preview_block(session, context.block_id)
        case_detail = build_preview_case_detail(
            session,
            block=block,
            case_id=identity["case_id"],
            query=AdminPreviewCasesContextQuery(accepted_version_id=None),
        )
    else:
        case_detail = build_admin_case_detail(
            session,
            case_id=identity["case_id"],
            query=AdminLiveCasesContextQuery(block_id=context.block_id),
        )
    return AdminWorkspaceCaseMutationResponse(
        case_detail=case_detail,
        refresh_hint=build_refresh_hint(
            session,
            cases=[case],
            tasks=_case_tasks(session, case=case),
            affected_block_ids=(
                [context.block_id]
                if context.mode == "preview" and context.block_id is not None
                else []
            ),
            invalidate_case_lists=True,
            invalidate_task_lists=True,
            invalidate_planner=True,
        ),
        assignment_plan=assignment_plan,
    )


def add_case_participant_task_workspace_command(
    session: Session,
    *,
    case: Case,
    participant_user: User,
    actor: User,
    context: AdminWorkspaceContextQuery,
) -> AdminWorkspaceCaseMutationResponse:
    _ensure_participant_edit_context_shape(context)
    with _participant_edit_lock(session, case=case, context=context):
        preview_block = _ensure_current_working_draft_context(
            session,
            case=case,
            context=context,
        )
        add_case_participant(
            session,
            case=case,
            participant_user=participant_user,
            actor=actor,
        )
        assignment_plan = _refresh_case_working_draft_unlocked(
            session,
            case=case,
            role=StudyRole.B,
            actor_user_id=actor.id,
            block=preview_block,
        )
    return _case_mutation_response(
        session,
        case=case,
        context=context,
        assignment_plan=assignment_plan,
    )


def remove_case_participant_task_workspace_command(
    session: Session,
    *,
    case: Case,
    participant_user_id: UUID,
    actor: User,
    reason: str,
    context: AdminWorkspaceContextQuery,
) -> AdminWorkspaceCaseMutationResponse:
    _ensure_participant_edit_context_shape(context)
    with _participant_edit_lock(session, case=case, context=context):
        preview_block = _ensure_current_working_draft_context(
            session,
            case=case,
            context=context,
        )
        remove_case_participant(
            session,
            case=case,
            participant_user_id=participant_user_id,
            actor=actor,
            reason=reason,
        )
        assignment_plan = _refresh_case_working_draft_unlocked(
            session,
            case=case,
            role=StudyRole.B,
            actor_user_id=actor.id,
            block=preview_block,
        )
    return _case_mutation_response(
        session,
        case=case,
        context=context,
        assignment_plan=assignment_plan,
    )


def create_task_restriction_command(
    session: Session,
    *,
    task: Task,
    case: Case,
    payload: AdminTaskScopedRestrictionCreateRequest,
    actor: User,
    context: AdminWorkspaceContextQuery,
) -> CreateTaskRestrictionCommandResult:
    task_key = _mutable_task_key(task)
    affected_cases = [case]
    affected_tasks = [task]
    with _planner_mutation_lock(session, case=case, context=context):
        preview_block = _ensure_current_restriction_context(
            session,
            case=case,
            context=context,
        )
        conflict_preview = restriction_conflict_preview(
            session,
            case=case,
            task_key=task_key,
            restricted_user_id=payload.restricted_user_id,
        )
        if (
            payload.conflict_resolution == "release_and_block"
            and payload.release_target is not None
            and payload.release_target.assignee_user_id != payload.restricted_user_id
        ):
            raise DomainConflictError(
                "Restricted user must match the current task owner being released."
            )
        if conflict_preview is not None and payload.conflict_resolution not in {
            "block_only",
            "release_and_block",
        }:
            return CreateTaskRestrictionCommandResult(conflict_preview=conflict_preview)

        if conflict_preview is None and payload.conflict_resolution == "release_and_block":
            raise DomainConflictError(
                "Release-and-block conflict is no longer active; this task is not "
                "currently eligible for release-and-block."
            )

        if conflict_preview is not None and payload.conflict_resolution == "release_and_block":
            if payload.release_target is None:
                raise DomainConflictError("release_target is required for release_and_block.")
            if payload.release_target != conflict_preview.release_target:
                raise DomainConflictError("Release-and-block conflict is no longer authoritative.")
            result = release_task_and_ensure_restriction_for_reassignment(
                session,
                target=payload.release_target,
                actor=actor,
                reason=payload.reason_note or "Task restriction conflict release",
                restricted_user_id=payload.restricted_user_id,
                restriction_reason_code=payload.reason_code,
            )
            if result.restriction is None:
                raise DomainConflictError("Release-and-block did not create a restriction.")
            restriction = result.restriction
            if result.case.id != case.id:
                affected_cases.append(result.case)
            if result.task.id != task.id:
                affected_tasks.append(result.task)
        else:
            restriction = create_task_restriction(
                session,
                case=case,
                task_key=task_key,
                restricted_user_id=payload.restricted_user_id,
                actor_user_id=actor.id,
                source=TaskRestrictionSource.MANUAL_ADMIN,
                reason_note=payload.reason_note,
                reason_code=payload.reason_code,
            )
        assignment_plan = _refresh_case_working_draft_unlocked(
            session,
            case=case,
            role=restriction.role,
            actor_user_id=actor.id,
            block=preview_block,
        )

    response = AdminTaskRestrictionMutationResponse(
        restriction=build_task_restriction_summaries(session, restrictions=[restriction])[0],
        refresh_hint=build_refresh_hint(
            session,
            cases=affected_cases,
            tasks=affected_tasks,
            affected_block_ids=_preview_affected_block_ids(context),
        ),
        assignment_plan=assignment_plan,
    )
    return CreateTaskRestrictionCommandResult(restriction_response=response)


def resolve_task_restriction_command(
    session: Session,
    *,
    task: Task,
    payload: AdminTaskRestrictionResolveRequest,
    restriction_id: UUID,
    actor_user_id: UUID | None,
    context: AdminWorkspaceContextQuery,
) -> AdminTaskRestrictionMutationResponse:
    task_key = _mutable_task_key(task)
    current_restriction = session.get(TaskAssignmentRestriction, restriction_id)
    if current_restriction is None:
        raise DomainNotFoundError("Task restriction not found.")
    if current_restriction.case_id != task.case_id or current_restriction.task_key != task_key:
        raise DomainConflictError("Task restriction does not belong to this task.")
    case = session.get(Case, current_restriction.case_id)
    if case is None:
        lock_context = nullcontext()
    else:
        lock_context = _planner_mutation_lock(session, case=case, context=context)
    with lock_context:
        preview_block = (
            _ensure_current_restriction_context(
                session,
                case=case,
                context=context,
            )
            if case is not None
            else None
        )
        restriction = resolve_task_restriction(
            session,
            restriction_id=restriction_id,
            actor_user_id=actor_user_id,
            resolution_note=payload.resolution_note,
        )
        assignment_plan = None
        if case is not None:
            assignment_plan = _refresh_case_working_draft_unlocked(
                session,
                case=case,
                role=restriction.role,
                actor_user_id=actor_user_id,
                block=preview_block,
            )
    cases = [case] if case is not None else []
    return AdminTaskRestrictionMutationResponse(
        restriction=build_task_restriction_summaries(session, restrictions=[restriction])[0],
        refresh_hint=build_refresh_hint(
            session,
            cases=cases,
            tasks=[task],
            affected_block_ids=_preview_affected_block_ids(context),
        ),
        assignment_plan=assignment_plan,
    )


def _exposure_override_mutation_response(
    session: Session,
    *,
    override: TaskAssignmentExposureOverride,
    case: Case,
    task: Task,
) -> AdminTaskAssignmentExposureOverrideMutationResponse:
    return AdminTaskAssignmentExposureOverrideMutationResponse(
        exposure_override=build_task_assignment_exposure_override_summaries(
            session,
            overrides=[override],
        )[0],
        refresh_hint=build_refresh_hint(
            session,
            cases=[case],
            tasks=[task],
        ),
    )


def create_task_assignment_exposure_override_command(
    session: Session,
    *,
    task: Task,
    case: Case,
    payload: AdminTaskAssignmentExposureOverrideCreateRequest,
    actor: User,
) -> AdminTaskAssignmentExposureOverrideMutationResponse:
    _mutable_task_key(task)
    override = create_task_assignment_exposure_override(
        session,
        case=case,
        evaluator_user_id=payload.evaluator_user_id,
        actor_user_id=actor.id,
        mode=payload.mode,
        reason=payload.reason,
        target_task=task,
    )
    return _exposure_override_mutation_response(
        session,
        override=override,
        case=case,
        task=task,
    )


def resolve_task_assignment_exposure_override_command(
    session: Session,
    *,
    task: Task,
    override_id: UUID,
    payload: AdminTaskAssignmentExposureOverrideResolveRequest,
    actor_user_id: UUID | None,
) -> AdminTaskAssignmentExposureOverrideMutationResponse:
    task_key = _mutable_task_key(task)
    current_override = session.get(TaskAssignmentExposureOverride, override_id)
    if current_override is None:
        raise DomainNotFoundError("Exposure override not found.")
    if current_override.case_id != task.case_id or current_override.task_key != task_key:
        raise DomainConflictError("Exposure override does not belong to this task.")
    case = session.get(Case, current_override.case_id)
    if case is None:
        raise DomainNotFoundError("Case not found.")
    override = resolve_task_assignment_exposure_override(
        session,
        override_id=override_id,
        actor_user_id=actor_user_id,
        resolution_note=payload.resolution_note,
    )
    return _exposure_override_mutation_response(
        session,
        override=override,
        case=case,
        task=task,
    )


def create_case_exposure_override_command(
    session: Session,
    *,
    case: Case,
    evaluator_user_id: UUID,
    payload: AdminWorkspaceExposureOverrideCaseActionRequest,
    actor: User,
    context: AdminWorkspaceContextQuery,
    mode: TaskAssignmentExposureOverrideMode,
) -> AdminWorkspaceCaseMutationResponse:
    with _planner_mutation_lock(session, case=case, context=context):
        preview_block = _ensure_current_restriction_context(
            session,
            case=case,
            context=context,
        )
        evidence_rows = [
            evidence
            for evidence in prior_review_work_exposure_evidence(session, case=case)
            if evidence.exposed_user_id == evaluator_user_id
        ]
        if not evidence_rows:
            raise DomainConflictError(
                "Evaluator is not blocked by prior-review-work exposure for this case."
            )
        actionable_evidence_rows = [
            evidence
            for evidence in evidence_rows
            if exposure_evidence_is_override_actionable(evidence)
        ]
        if not actionable_evidence_rows:
            raise DomainConflictError(COMPLETED_EXPOSURE_OVERRIDE_DISABLED_REASON)
        target_task_keys = sorted(
            {
                evidence.task_key
                for evidence in actionable_evidence_rows
                if mode == TaskAssignmentExposureOverrideMode.FRESH_ASSIGNMENT
                or evidence.assignment_decision_id is not None
            }
        )
        if not target_task_keys:
            raise DomainConflictError("No eligible exposure override target tasks were found.")
        created_overrides: list[TaskAssignmentExposureOverride] = []
        for task_key in target_task_keys:
            task = session.exec(
                select(Task).where(
                    Task.case_id == case.id,
                    Task.role == restriction_role_for_task_key(task_key),
                )
            ).first()
            created_overrides.append(
                create_task_assignment_exposure_override(
                    session,
                    case=case,
                    evaluator_user_id=evaluator_user_id,
                    actor_user_id=actor.id,
                    mode=mode,
                    reason=payload.reason,
                    task_key=task_key,
                    target_task=task,
                )
            )
        assignment_plan = _refresh_case_working_draft_unlocked(
            session,
            case=case,
            role=created_overrides[0].role,
            actor_user_id=actor.id,
            block=preview_block,
        )
    return _case_mutation_response(
        session,
        case=case,
        context=context,
        assignment_plan=assignment_plan,
    )
