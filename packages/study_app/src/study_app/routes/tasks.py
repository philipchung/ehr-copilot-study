"""Task routes."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import desc
from sqlmodel import Session, select

from study_app.auth.deps import get_auth_context
from study_app.auth.policies import (
    get_task_for_read_or_404,
    get_task_for_write_or_404,
    get_task_or_404,
    has_role,
)
from study_app.auth.session_service import AuthContext
from study_app.config import Settings
from study_app.dependencies import get_app_settings, get_session
from study_app.models import Task, TerminalWorkflowCommand, UserRole
from study_app.routes._helpers import run_domain_action
from study_app.schemas_workflow import (
    DraftSaveRequest,
    TaskActivityRequest,
    TaskContextResponse,
    TaskDraftResponse,
    TaskEditLeaseAcquireRequest,
    TaskEditLeaseCheckRequest,
    TaskEditLeaseReleaseRequest,
    TaskEditLeaseRenewRequest,
    TaskEditLeaseResponse,
    TaskEditLeaseTakeoverRequest,
    TaskSubmitRequest,
    TaskSummary,
    TaskWorkMutationResponse,
    TerminalWorkflowCommandAbandonRequest,
    TerminalWorkflowCommandRequest,
    TerminalWorkflowCommandResponse,
)
from study_app.services.rater_corrections import submit_rater_correction
from study_app.services.task_edit_leases import (
    acquire_task_edit_lease,
    get_task_edit_lease,
    release_task_edit_lease,
    renew_task_edit_lease,
    require_lease_validated_task_work_context,
    takeover_task_edit_lease,
)
from study_app.services.task_timer_idempotency import task_timer_event_already_recorded
from study_app.services.transitions.task_progression import record_task_activity
from study_app.services.transitions.terminal_workflow_commands import (
    abandon_terminal_workflow_command,
    execute_terminal_workflow_command,
    get_terminal_workflow_command_status,
)
from study_app.services.workflow_common import (
    build_task_draft_summary,
    build_task_summary,
    build_task_work_mutation_response,
)
from study_app.services.workflow_context import get_task_context
from study_app.services.workflow_drafts import draft_for_task, save_task_draft
from study_app.sqltypes import sql_attr

router = APIRouter(prefix="/tasks", tags=["tasks"])
logger = logging.getLogger(__name__)


@router.get("", response_model=list[TaskSummary])
def list_tasks(
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
    all_tasks: bool = False,
) -> list[TaskSummary]:
    statement = select(Task)
    if not (all_tasks and has_role(auth_context, UserRole.ADMIN)):
        statement = statement.where(Task.assignee_user_id == auth_context.user.id)
    tasks = list(session.exec(statement.order_by(desc(sql_attr(Task.updated_at)))).all())
    return [build_task_summary(session, task=task) for task in tasks]


@router.get("/{task_id}", response_model=TaskSummary)
def get_task(
    task_id: str,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> TaskSummary:
    task = get_task_for_read_or_404(session, task_id, context=auth_context)
    return build_task_summary(session, task=task)


@router.get("/{task_id}/draft", response_model=TaskDraftResponse)
def get_task_draft(
    task_id: str,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> TaskDraftResponse:
    task = get_task_for_read_or_404(session, task_id, context=auth_context)
    draft = draft_for_task(session, task)
    return TaskDraftResponse(
        task=build_task_summary(session, task=task),
        draft=build_task_draft_summary(session, task=task, draft=draft) if draft else None,
    )


@router.get("/{task_id}/context", response_model=TaskContextResponse)
def task_context(
    task_id: str,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> TaskContextResponse:
    task = get_task_for_read_or_404(session, task_id, context=auth_context)
    is_admin = has_role(auth_context, UserRole.ADMIN)
    context = run_domain_action(
        session,
        lambda: get_task_context(
            session,
            task=task,
            viewer=auth_context.user,
            is_admin=is_admin,
            settings=settings,
        ),
    )
    return context


@router.post(
    "/{task_id}/workflow-command",
    response_model=TerminalWorkflowCommandResponse,
)
def task_workflow_command(
    task_id: str,
    payload: TerminalWorkflowCommandRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> TerminalWorkflowCommandResponse:
    task = _get_task_for_workflow_command_or_404(
        session,
        task_id=task_id,
        context=auth_context,
        command_id=payload.command_id,
    )
    return execute_terminal_workflow_command(
        session,
        settings=settings,
        task=task,
        actor=auth_context.user,
        payload=payload,
    )


@router.get(
    "/{task_id}/workflow-command/{command_id}",
    response_model=TerminalWorkflowCommandResponse,
)
def task_workflow_command_status(
    task_id: str,
    command_id: str,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> TerminalWorkflowCommandResponse:
    task = _get_task_for_workflow_command_or_404(
        session,
        task_id=task_id,
        context=auth_context,
        command_id=command_id,
    )
    response = get_terminal_workflow_command_status(
        session,
        task=task,
        actor=auth_context.user,
        command_id=command_id,
    )
    if response is None:
        raise HTTPException(status_code=404, detail="Workflow command not found.")
    return response


@router.post(
    "/{task_id}/workflow-command/{command_id}/abandon",
    response_model=TerminalWorkflowCommandResponse,
)
def task_workflow_command_abandon(
    task_id: str,
    command_id: str,
    payload: TerminalWorkflowCommandAbandonRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> TerminalWorkflowCommandResponse:
    task = _get_task_for_workflow_command_or_404(
        session,
        task_id=task_id,
        context=auth_context,
        command_id=command_id,
    )
    return run_domain_action(
        session,
        lambda: abandon_terminal_workflow_command(
            session,
            task=task,
            actor=auth_context.user,
            command_id=command_id,
            payload=payload,
        ),
    )


def _get_task_for_workflow_command_or_404(
    session: Session,
    *,
    task_id: str,
    context: AuthContext,
    command_id: str,
) -> Task:
    task = get_task_or_404(session, task_id)
    if has_role(context, UserRole.ADMIN) or task.assignee_user_id == context.user.id:
        return task
    command = session.exec(
        select(TerminalWorkflowCommand).where(
            TerminalWorkflowCommand.task_id == task.id,
            TerminalWorkflowCommand.actor_user_id == context.user.id,
            TerminalWorkflowCommand.command_id == command_id,
        )
    ).first()
    if command is not None:
        return task
    raise HTTPException(status_code=404, detail="Task not found")


@router.get("/{task_id}/edit-lease", response_model=TaskEditLeaseResponse)
def task_edit_lease(
    task_id: str,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> TaskEditLeaseResponse:
    task = get_task_for_write_or_404(session, task_id, context=auth_context)
    return run_domain_action(
        session,
        lambda: get_task_edit_lease(
            session,
            task=task,
            actor=auth_context.user,
        ),
    )


@router.post("/{task_id}/edit-lease/check", response_model=TaskEditLeaseResponse)
def task_edit_lease_check(
    task_id: str,
    payload: TaskEditLeaseCheckRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> TaskEditLeaseResponse:
    task = get_task_for_write_or_404(session, task_id, context=auth_context)
    return run_domain_action(
        session,
        lambda: get_task_edit_lease(
            session,
            task=task,
            actor=auth_context.user,
            identity=payload,
        ),
    )


@router.post("/{task_id}/edit-lease/acquire", response_model=TaskEditLeaseResponse)
def task_edit_lease_acquire(
    task_id: str,
    payload: TaskEditLeaseAcquireRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> TaskEditLeaseResponse:
    task = get_task_for_write_or_404(session, task_id, context=auth_context)
    return run_domain_action(
        session,
        lambda: acquire_task_edit_lease(
            session,
            task=task,
            actor=auth_context.user,
            identity=payload,
        ),
        commit=True,
    )


@router.post("/{task_id}/edit-lease/renew", response_model=TaskEditLeaseResponse)
def task_edit_lease_renew(
    task_id: str,
    payload: TaskEditLeaseRenewRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> TaskEditLeaseResponse:
    task = get_task_for_write_or_404(session, task_id, context=auth_context)
    return run_domain_action(
        session,
        lambda: renew_task_edit_lease(
            session,
            task=task,
            actor=auth_context.user,
            identity=payload,
        ),
        commit=True,
    )


@router.post("/{task_id}/edit-lease/release", response_model=TaskEditLeaseResponse)
def task_edit_lease_release(
    task_id: str,
    payload: TaskEditLeaseReleaseRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> TaskEditLeaseResponse:
    task = get_task_for_write_or_404(session, task_id, context=auth_context)
    return run_domain_action(
        session,
        lambda: release_task_edit_lease(
            session,
            task=task,
            actor=auth_context.user,
            identity=payload,
            lease_acquired_at=payload.lease_acquired_at,
        ),
        commit=True,
    )


@router.post("/{task_id}/edit-lease/takeover", response_model=TaskEditLeaseResponse)
def task_edit_lease_takeover(
    task_id: str,
    payload: TaskEditLeaseTakeoverRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> TaskEditLeaseResponse:
    task = get_task_for_write_or_404(session, task_id, context=auth_context)
    return run_domain_action(
        session,
        lambda: takeover_task_edit_lease(
            session,
            task=task,
            actor=auth_context.user,
            identity=payload,
            takeover_reason=payload.takeover_reason,
        ),
        commit=True,
    )


@router.post("/{task_id}/activity", response_model=TaskWorkMutationResponse)
def task_activity(
    task_id: str,
    payload: TaskActivityRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> TaskWorkMutationResponse | Response:
    task = get_task_or_404(session, task_id)
    duplicate_recorded = run_domain_action(
        session,
        lambda: task_timer_event_already_recorded(
            session,
            task_id=task.id,
            actor_user_id=auth_context.user.id,
            event=payload,
            logger=logger,
            log_message="Task activity timer idempotency collision",
            actor_scoped=True,
        ),
        commit=True,
    )
    if duplicate_recorded:
        if task.assignee_user_id != auth_context.user.id and not has_role(
            auth_context, UserRole.ADMIN
        ):
            return Response(status_code=204)
        return build_task_work_mutation_response(
            session,
            task=task,
            draft=draft_for_task(session, task),
        )
    task = get_task_for_write_or_404(session, task_id, context=auth_context)
    task = run_domain_action(
        session,
        lambda: record_task_activity(
            session,
            task=task,
            actor=auth_context.user,
            activity=payload,
        ),
        commit=True,
    )
    return build_task_work_mutation_response(
        session,
        task=task,
        draft=draft_for_task(session, task),
    )


@router.post("/{task_id}/draft", response_model=TaskWorkMutationResponse)
def draft_save(
    task_id: str,
    payload: DraftSaveRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> TaskWorkMutationResponse:
    task = get_task_for_write_or_404(session, task_id, context=auth_context)
    draft = run_domain_action(
        session,
        lambda: _save_live_task_draft(
            session=session,
            task=task,
            actor=auth_context.user,
            payload=payload,
        ),
        commit=True,
    )
    return build_task_work_mutation_response(session, task=task, draft=draft)


def _save_live_task_draft(
    *,
    session: Session,
    task: Task,
    actor,
    payload: DraftSaveRequest,
):
    work = require_lease_validated_task_work_context(
        session,
        task=task,
        actor=actor,
        identity=payload.lease_identity,
        permission_message="Only the assignee may update this draft.",
        locked_message="Completed tasks may not be edited.",
    )
    with work.mutation(session, require_active=True):
        return save_task_draft(
            session,
            work=work,
            payload=payload,
        )


@router.post(
    "/{task_id}/rater-correction/submit",
    response_model=TaskWorkMutationResponse,
)
def task_rater_correction_submit(
    task_id: str,
    payload: TaskSubmitRequest,
    auth_context: AuthContext = Depends(get_auth_context),
    session: Session = Depends(get_session),
) -> TaskWorkMutationResponse:
    task = get_task_for_write_or_404(session, task_id, context=auth_context)
    run_domain_action(
        session,
        lambda: submit_rater_correction(
            session,
            task=task,
            actor=auth_context.user,
            payload=payload,
        ),
        commit=True,
    )
    return build_task_work_mutation_response(
        session,
        task=task,
        draft=draft_for_task(session, task),
    )
