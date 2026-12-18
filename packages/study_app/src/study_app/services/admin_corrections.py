"""Admin correction helpers."""

from __future__ import annotations

from sqlalchemy import desc
from sqlmodel import Session, select
from study_app.domain_errors import DomainBadRequestError, DomainConflictError, DomainNotFoundError
from study_app.models import (
    Case,
    NotificationSeverity,
    StudyRole,
    SystemEventType,
    Task,
    TaskEventType,
    TaskFinal,
    TaskStatus,
    User,
)
from study_app.schemas_admin import CorrectionRequest
from study_app.schemas_shared import normalize_required_reason
from study_app.services.events import log_system_event, log_task_event
from study_app.services.notifications import create_notification
from study_app.services.rater_corrections import (
    anes_a_correction_lifecycle_lock,
    has_blocking_downstream_for_anes_a,
)
from study_app.services.study_clock import now as study_now
from study_app.services.task_work_context import require_terminal_task_work_context
from study_app.services.transitions.common import create_canonical_task_final
from study_app.services.workflow_common import sync_case_state
from study_app.services.workflow_payloads import normalize_workflow_owned_write_payload
from study_app.sqltypes import sql_attr


def _task_role_label(task: Task) -> str:
    return task.role.value if hasattr(task.role, "value") else str(task.role)


def _latest_final_for_artifact(session: Session, *, task_work_artifact_id) -> TaskFinal | None:
    return session.exec(
        select(TaskFinal)
        .where(TaskFinal.task_work_artifact_id == task_work_artifact_id)
        .order_by(desc(sql_attr(TaskFinal.final_version)))
    ).first()


def _resolve_superseded_final(
    session: Session,
    *,
    task: Task,
    task_work_artifact_id,
    supersedes_final_id,
) -> TaskFinal | None:
    latest_final = _latest_final_for_artifact(
        session,
        task_work_artifact_id=task_work_artifact_id,
    )
    if supersedes_final_id is None:
        return latest_final

    prior_final = session.get(TaskFinal, supersedes_final_id)
    if prior_final is None:
        raise DomainNotFoundError("Task final not found")
    if prior_final.task_id != task.id:
        raise DomainConflictError("Correction supersedes_final_id must belong to the same task.")
    if prior_final.task_work_artifact_id != task_work_artifact_id:
        raise DomainConflictError(
            "Correction supersedes_final_id must belong to the current task work artifact."
        )
    if latest_final is not None and prior_final.id != latest_final.id:
        raise DomainConflictError("Correction supersedes_final_id must reference the latest final.")
    return prior_final


def create_admin_correction(
    session: Session,
    *,
    task: Task,
    admin: User,
    payload: CorrectionRequest,
    public_task_id: str,
) -> TaskFinal:
    try:
        normalized_reason = str(normalize_required_reason(payload.reason))
    except ValueError as exc:
        raise DomainBadRequestError("Reason is required.") from exc

    work = require_terminal_task_work_context(session, task=task, actor=admin)
    artifact = work.artifact
    role = StudyRole(str(task.role))
    if role == StudyRole.A:
        with anes_a_correction_lifecycle_lock(
            session,
            task=task,
            block_ids=(artifact.attribution_block_id,),
        ):
            return _create_admin_correction_after_lock(
                session,
                task=task,
                admin=admin,
                payload=payload,
                public_task_id=public_task_id,
                work=work,
                artifact=artifact,
                normalized_reason=normalized_reason,
                enforce_anes_a_downstream_guard=True,
            )
    return _create_admin_correction_after_lock(
        session,
        task=task,
        admin=admin,
        payload=payload,
        public_task_id=public_task_id,
        work=work,
        artifact=artifact,
        normalized_reason=normalized_reason,
        enforce_anes_a_downstream_guard=False,
    )


def _create_admin_correction_after_lock(
    session: Session,
    *,
    task: Task,
    admin: User,
    payload: CorrectionRequest,
    public_task_id: str,
    work,
    artifact,
    normalized_reason: str,
    enforce_anes_a_downstream_guard: bool,
) -> TaskFinal:
    if enforce_anes_a_downstream_guard and has_blocking_downstream_for_anes_a(
        session,
        task=task,
    ):
        raise DomainConflictError(
            "Anes-A correction is blocked because downstream B/C/D work exists."
        )
    if payload.base_final_version != artifact.final_version:
        raise DomainConflictError(
            "Correction base_final_version must match the current final version."
        )
    prior_final = _resolve_superseded_final(
        session,
        task=task,
        task_work_artifact_id=artifact.id,
        supersedes_final_id=payload.supersedes_final_id,
    )
    now = study_now(session)
    write_result = normalize_workflow_owned_write_payload(
        role=task.role,
        task_step=artifact.task_step,
        form_json=payload.form_json,
        questionnaire_json=payload.questionnaire_json,
    )
    blocking_messages = write_result.blocking_messages()
    if blocking_messages:
        raise DomainConflictError(" ".join(blocking_messages))
    artifact.final_version += 1
    artifact.updated_at = now
    work.project(session, task_status=TaskStatus.TASK_LOCKED, occurred_at=now)
    correction = create_canonical_task_final(
        task=task,
        artifact=artifact,
        actor_user_id=admin.id,
        plan_text=payload.plan_text,
        form_json=write_result.normalized.form_json,
        questionnaire_json=write_result.normalized.questionnaire_json,
        submitted_at=now,
        updated_at=now,
        lock_reason="admin_correction",
        supersedes_final_id=prior_final.id if prior_final else None,
    )
    session.add(task)
    session.add(correction)
    log_task_event(
        session,
        task_id=task.id,
        event_type=TaskEventType.TASK_REOPENED,
        actor_user_id=admin.id,
        payload={"reason": normalized_reason},
        occurred_at=now,
    )
    log_system_event(
        session,
        event_type=SystemEventType.TASK_CORRECTION_CREATED,
        actor_user_id=admin.id,
        case_id=task.case_id,
        task_id=task.id,
        payload={"task_id": str(task.id), "reason": normalized_reason},
        occurred_at=now,
    )
    create_notification(
        session,
        severity=NotificationSeverity.INFO,
        category="correction",
        title=f"Correction revision created for task {_task_role_label(task)}",
        message=normalized_reason,
        action_path=f"/tasks/{public_task_id}",
        entity_type="task",
        entity_id=public_task_id,
        created_by_user_id=admin.id,
    )
    case = session.get(Case, task.case_id)
    if case is not None:
        sync_case_state(session, case=case)
    return correction
