from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlmodel import Session, select
from study_app.models import (
    AssignmentDecision,
    BackgroundJob,
    Case,
    ReviewerAssignmentConcern,
    StudyBlock,
    StudyRole,
    Task,
    TaskDraft,
    TaskStatus,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
)
from study_app.services.public_ids import (
    resolve_task_by_public_id,
    task_public_id,
)
from study_app.services.runtime_settings import (
    JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
)
from study_app.services.task_ownership import current_task_work_artifact
from study_app.sqltypes import sql_attr

from .auth import _login
from .cases import _case_uuid

_DEFAULT_TIMER_CLIENT_TIMESTAMPS: dict[str, str] = {}


def _task_uuid(session: Session, task_id: str | UUID) -> UUID:
    if isinstance(task_id, UUID):
        return task_id
    task = resolve_task_by_public_id(session, task_id)
    assert task is not None
    return task.id


def _task_record(session: Session, task_id: str | UUID) -> Task:
    task = session.get(Task, _task_uuid(session, task_id))
    assert task is not None
    return task


def _task_work_artifact_record(session: Session, task: Task) -> TaskWorkArtifact:
    assert task.current_work_artifact_id is not None
    artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
    assert artifact is not None
    return artifact


def _add_task_with_current_artifact(
    session: Session,
    *,
    case_id: UUID,
    role: StudyRole,
    assignee_user_id: UUID | None = None,
    status: TaskStatus = TaskStatus.TASK_ASSIGNED,
    owner_user_id: UUID | None = None,
    artifact_status: TaskWorkArtifactStatus = TaskWorkArtifactStatus.ACTIVE,
    task_step: TaskStep | str = TaskStep.TASK_STARTED,
    opened_at: datetime | None = None,
    started_at: datetime | None = None,
    submitted_at: datetime | None = None,
    locked_at: datetime | None = None,
    chat_ehr_chart_review_completed_at: datetime | None = None,
    updated_plan_completed_at: datetime | None = None,
    questionnaire_started_at: datetime | None = None,
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
    due_at: datetime | None = None,
) -> Task:
    artifact_owner_user_id = owner_user_id or assignee_user_id
    assert artifact_owner_user_id is not None
    task_kwargs: dict[str, object] = {
        "case_id": case_id,
        "role": role,
        "assignee_user_id": assignee_user_id,
        "status": status,
        "due_at": due_at,
    }
    if created_at is not None:
        task_kwargs["created_at"] = created_at
    if updated_at is not None:
        task_kwargs["updated_at"] = updated_at
    task = Task(**task_kwargs)
    session.add(task)
    session.flush()
    case = session.get(Case, case_id)
    assert case is not None
    attribution_block_id = case.accrual_block_id or case.block_id
    if attribution_block_id is None:
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        attribution_block_id = block.id
        case.block_id = block.id
        case.accrual_block_id = block.id
        session.add(case)
        session.flush()
    assert attribution_block_id is not None
    artifact = TaskWorkArtifact(
        task_id=task.id,
        case_id=case_id,
        role=role,
        owner_user_id=artifact_owner_user_id,
        status=artifact_status,
        attribution_block_id=attribution_block_id,
        task_step=task_step,
        opened_at=opened_at,
        started_at=started_at,
        submitted_at=submitted_at,
        locked_at=locked_at,
        chat_ehr_chart_review_completed_at=chat_ehr_chart_review_completed_at,
        updated_plan_completed_at=updated_plan_completed_at,
        questionnaire_started_at=questionnaire_started_at,
    )
    session.add(artifact)
    session.flush()
    task.current_work_artifact_id = artifact.id
    session.add(task)
    return task


def _task_public_id_for(session: Session, task: Task | str | UUID) -> str:
    if isinstance(task, Task):
        case = session.get(Case, task.case_id)
        assert case is not None
        return task_public_id(task, case_root=case.public_id_root)
    if isinstance(task, UUID):
        return _task_public_id_for(session, _task_record(session, task))
    resolved = resolve_task_by_public_id(session, task)
    if resolved is not None:
        return task
    return _task_public_id_for(session, UUID(task))


def _anes_task(session: Session, case_id: str | UUID, role: StudyRole) -> Task:
    case_uuid = _case_uuid(session, case_id)
    return session.exec(select(Task).where(Task.case_id == case_uuid, Task.role == role)).one()


def _task_draft_version_for_case_role(app, *, case_id: str, role: StudyRole) -> int:
    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, role)
        artifact = current_task_work_artifact(session, task=task)
        return artifact.draft_version if artifact is not None else 0


def _task_draft_version(app, task_id: str | UUID) -> int:
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = current_task_work_artifact(session, task=task)
        return artifact.draft_version if artifact is not None else 0


def _task_final_version(app, task_id: str | UUID) -> int:
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = current_task_work_artifact(session, task=task)
        return artifact.final_version if artifact is not None else 0


def _task_edit_lease_identity(app, task_id: str | UUID) -> dict[str, str]:
    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        artifact = current_task_work_artifact(session, task=task)
        assert artifact is not None
        public_task_id = _task_public_id_for(session, task)
    identity_suffix = str(artifact.id)
    return {
        "client_device_id": "pytest-device",
        "client_session_id": f"pytest-session-{public_task_id}",
        "tab_instance_id": f"pytest-tab-{identity_suffix}",
        "task_work_artifact_id": str(artifact.id),
    }


def _case_role_task_public_id(app, *, case_id: str | UUID, role: StudyRole) -> str:
    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, role)
        return _task_public_id_for(session, task)


def _acquire_task_edit_lease(
    client,
    app,
    task_id: str | UUID,
    *,
    post=None,
) -> dict[str, str]:
    identity = _task_edit_lease_identity(app, task_id)
    post_request = post or client.post
    with app.state.session_factory() as session:
        public_task_id = _task_public_id_for(session, _task_record(session, task_id))
    response = post_request(f"/api/tasks/{public_task_id}/edit-lease/acquire", json=identity)
    assert response.status_code == 200, response.text
    lease = response.json()["lease"]
    return {**identity, "lease_generation": lease["lease_generation"]}


def _with_task_edit_lease(
    client,
    app,
    task_id: str | UUID,
    payload: dict[str, Any],
    *,
    include_task_work_artifact_id: bool = True,
    base_final_version: int | Literal["current"] | None = None,
    post=None,
) -> dict[str, Any]:
    if "draft_version" in payload and "base_final_version" not in payload:
        if base_final_version == "current":
            payload = {**payload, "base_final_version": _task_final_version(app, task_id)}
        elif isinstance(base_final_version, int):
            payload = {**payload, "base_final_version": base_final_version}
        else:
            raise AssertionError(
                "Test payloads with draft_version must set base_final_version explicitly."
            )
    lease_identity = _acquire_task_edit_lease(client, app, task_id, post=post)
    if (
        include_task_work_artifact_id
        and "event_type" in payload
        and "task_work_artifact_id" not in payload
    ):
        payload = {
            **payload,
            "task_work_artifact_id": lease_identity["task_work_artifact_id"],
        }
    if "event_type" in payload:
        timer_payload_defaults: dict[str, Any] = {}
        if "activity_id" not in payload and "client_event_id" not in payload:
            timer_payload_defaults["client_event_id"] = f"pytest-activity-{uuid4()}"
        if "client_id" not in payload:
            timer_payload_defaults["client_id"] = "pytest-activity-client"
        if "client_session_id" not in payload:
            timer_payload_defaults["client_session_id"] = "pytest-activity-session"
        if "client_sequence" not in payload:
            timer_payload_defaults["client_sequence"] = 0
        if "client_occurred_at" not in payload:
            timer_identity = (
                payload.get("activity_id")
                or payload.get("client_event_id")
                or timer_payload_defaults.get("client_event_id")
            )
            if isinstance(timer_identity, str) and timer_identity:
                timer_payload_defaults["client_occurred_at"] = (
                    _DEFAULT_TIMER_CLIENT_TIMESTAMPS.setdefault(
                        timer_identity,
                        datetime.now(UTC).isoformat(),
                    )
                )
            else:
                timer_payload_defaults["client_occurred_at"] = datetime.now(UTC).isoformat()
        if timer_payload_defaults:
            payload = {**timer_payload_defaults, **payload}
    return {
        **payload,
        "lease_identity": lease_identity,
    }


def _with_case_role_edit_lease(
    client,
    app,
    *,
    case_id: str | UUID,
    role: StudyRole,
    payload: dict[str, Any],
    base_final_version: int | Literal["current"] | None = None,
    post=None,
) -> dict[str, Any]:
    return _with_task_edit_lease(
        client,
        app,
        _case_role_task_public_id(app, case_id=case_id, role=role),
        payload,
        base_final_version=base_final_version,
        post=post,
    )


def _latest_task_draft(session: Session, task_id: str | UUID) -> TaskDraft:
    task_uuid = _task_uuid(session, task_id)
    draft = session.exec(
        select(TaskDraft)
        .where(TaskDraft.task_id == task_uuid)
        .order_by(sql_attr(TaskDraft.draft_version).desc())
    ).first()
    assert draft is not None
    return draft


def _queue_and_run_assignment_concern_scan(app, client, *, task_id: str | UUID) -> None:
    with app.state.session_factory() as session:
        challenge = session.exec(
            select(ReviewerAssignmentConcern).where(
                ReviewerAssignmentConcern.task_id == _task_uuid(session, task_id)
            )
        ).one()
        challenge.response_due_at = datetime.now(UTC) - timedelta(days=3)
        session.add(challenge)
        session.add(
            BackgroundJob(
                job_type=JOB_TYPE_ASSIGNMENT_CONCERN_SCAN,
                payload_json={"source": "pytest"},
            )
        )
        session.commit()
    _login(client, username="admin", password="admin-password")
    run_response = client.post("/api/jobs/run-pending")
    assert run_response.status_code == 200, run_response.text
    assert run_response.json()["processed"] >= 1


def _ensure_current_assignment_artifact_for_task(
    session: Session,
    *,
    task: Task,
    assigned_user_id: UUID | None = None,
    decided_at: datetime | None = None,
) -> tuple[AssignmentDecision, TaskWorkArtifact]:
    owner_user_id = assigned_user_id or task.assignee_user_id
    assert owner_user_id is not None
    occurred_at = decided_at or datetime.now(UTC)
    artifact = session.exec(
        select(TaskWorkArtifact)
        .where(
            TaskWorkArtifact.task_id == task.id,
            TaskWorkArtifact.owner_user_id == owner_user_id,
            sql_attr(TaskWorkArtifact.status).in_(
                [TaskWorkArtifactStatus.ACTIVE, TaskWorkArtifactStatus.RELEASED]
            ),
        )
        .order_by(sql_attr(TaskWorkArtifact.updated_at).desc())
    ).first()
    if artifact is None:
        case = session.get(Case, task.case_id)
        assert case is not None
        attribution_block_id = case.accrual_block_id or case.block_id
        if attribution_block_id is None:
            block = session.exec(select(StudyBlock)).first()
            assert block is not None
            attribution_block_id = block.id
            case.block_id = block.id
            case.accrual_block_id = block.id
            session.add(case)
            session.flush()
        assert attribution_block_id is not None
        artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=task.case_id,
            role=task.role,
            owner_user_id=owner_user_id,
            attribution_block_id=attribution_block_id,
            created_at=occurred_at,
            updated_at=occurred_at,
        )
        session.add(artifact)
        session.flush()
    else:
        artifact.status = TaskWorkArtifactStatus.ACTIVE
        artifact.updated_at = occurred_at
        session.add(artifact)
    assignment = AssignmentDecision(
        case_id=task.case_id,
        role=task.role,
        assigned_user_id=owner_user_id,
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        assignment_block_id=artifact.attribution_block_id,
        decided_at=occurred_at,
        created_at=occurred_at,
        updated_at=occurred_at,
    )
    session.add(assignment)
    session.flush()
    artifact.current_assignment_id = assignment.id
    artifact.created_by_assignment_id = assignment.id
    task.current_assignment_decision_id = assignment.id
    task.current_work_artifact_id = artifact.id
    task.updated_at = occurred_at
    session.add(artifact)
    session.add(task)
    return assignment, artifact


__all__ = [name for name in globals() if not name.startswith("__")]
