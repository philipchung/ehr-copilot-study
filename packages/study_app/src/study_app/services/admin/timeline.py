"""Admin case timeline and assignment history queries."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, desc, or_
from sqlmodel import Session, select
from study_app.domain_errors import DomainNotFoundError
from study_app.models import (
    AssignmentDecision,
    StudyRole,
    SystemEvent,
    SystemEventType,
    Task,
    TaskWorkArtifact,
    User,
)
from study_app.schemas_admin import AdminCaseTimelineEvent, AdminCaseTimelineResponse
from study_app.schemas_workflow import AssignmentSummary
from study_app.services.admin.shared import coerce_study_role, enum_value, role_label
from study_app.services.protocol_deviations import canonical_protocol_deviation_event_predicate
from study_app.services.public_ids import (
    case_display_name,
    case_public_id,
    resolve_case_by_public_id,
)
from study_app.services.workflow_common import build_assignment_summary
from study_app.sqltypes import sql_attr


def list_case_assignment_history(session: Session, *, case_id: str) -> list[AssignmentSummary]:
    case = resolve_case_by_public_id(session, case_id)
    if case is None:
        return []
    assignments = list(
        session.exec(
            select(AssignmentDecision)
            .where(AssignmentDecision.case_id == case.id)
            .order_by(desc(sql_attr(AssignmentDecision.decided_at)))
        ).all()
    )
    return [build_assignment_summary(session, assignment=assignment) for assignment in assignments]


def build_admin_case_timeline(session: Session, *, case_id: str) -> AdminCaseTimelineResponse:
    case = resolve_case_by_public_id(session, case_id)
    if case is None:
        raise DomainNotFoundError("Case not found")

    tasks = list(session.exec(select(Task).where(Task.case_id == case.id)).all())
    task_by_role = {enum_value(task.role): task for task in tasks}
    task_by_id = {task.id: task for task in tasks}
    artifacts_by_task_id: dict[UUID, list[TaskWorkArtifact]] = {}
    for artifact in session.exec(
        select(TaskWorkArtifact)
        .where(TaskWorkArtifact.case_id == case.id)
        .order_by(
            sql_attr(TaskWorkArtifact.updated_at).desc(),
            sql_attr(TaskWorkArtifact.created_at).desc(),
        )
    ).all():
        artifacts_by_task_id.setdefault(artifact.task_id, []).append(artifact)
    task_ids = set(task_by_id)
    if task_ids:
        system_statement = select(SystemEvent).where(
            or_(
                sql_attr(SystemEvent.case_id) == case.id,
                and_(
                    sql_attr(SystemEvent.event_type) != SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    sql_attr(SystemEvent.task_id).in_(task_ids),
                ),
            )
        )
    else:
        system_statement = select(SystemEvent).where(sql_attr(SystemEvent.case_id) == case.id)
    system_statement = system_statement.where(
        or_(
            sql_attr(SystemEvent.event_type) != SystemEventType.PROTOCOL_DEVIATION_RECORDED,
            canonical_protocol_deviation_event_predicate(),
        )
    )
    system_events = list(
        session.exec(system_statement.order_by(desc(sql_attr(SystemEvent.occurred_at)))).all()
    )
    assignments = list(
        session.exec(
            select(AssignmentDecision)
            .where(AssignmentDecision.case_id == case.id)
            .order_by(desc(sql_attr(AssignmentDecision.decided_at)))
        ).all()
    )
    actor_ids = {event.actor_user_id for event in system_events if event.actor_user_id is not None}
    actor_ids.add(case.anes_a_user_id)
    actor_ids |= {task.assignee_user_id for task in tasks if task.assignee_user_id is not None}
    actor_ids |= {assignment.assigned_user_id for assignment in assignments}
    actor_ids |= {
        assignment.decided_by_user_id
        for assignment in assignments
        if assignment.decided_by_user_id is not None
    }
    users = {
        user.id: user
        for user in (
            session.exec(select(User).where(sql_attr(User.id).in_(actor_ids))).all()
            if actor_ids
            else []
        )
    }

    def actor_name(actor_id: UUID | None) -> str | None:
        if actor_id is None:
            return None
        user = users.get(actor_id)
        return user.display_name if user is not None else None

    events: list[AdminCaseTimelineEvent] = []

    def add_event(
        *,
        event_id: str,
        source: str,
        event_type: str,
        occurred_at,
        title: str,
        actor_user_id: UUID | None = None,
        role: StudyRole | None = None,
        details: list[str] | None = None,
    ) -> None:
        events.append(
            AdminCaseTimelineEvent(
                id=event_id,
                source=source,
                event_type=event_type,
                occurred_at=occurred_at,
                actor_user_id=actor_user_id,
                actor_display_name=actor_name(actor_user_id),
                role=role,
                title=title,
                details=[detail for detail in (details or []) if detail],
            )
        )

    def normalize_occurred_at(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def latest_task_artifact_datetime(task: Task | None, field_name: str) -> datetime | None:
        if task is None:
            return None
        values = [
            value
            for artifact in artifacts_by_task_id.get(task.id, [])
            if (value := getattr(artifact, field_name, None)) is not None
        ]
        return max(values) if values else None

    add_event(
        event_id=f"case-created-{case.id}",
        source="case",
        event_type="CASE_CREATED",
        occurred_at=case.created_at,
        actor_user_id=case.anes_a_user_id,
        title="Case created",
        details=[],
    )

    anes_a_workflow_task = task_by_role.get("A")
    if anes_a_workflow_task is not None:
        chat_ehr_completed_at = latest_task_artifact_datetime(
            anes_a_workflow_task,
            "chat_ehr_chart_review_completed_at",
        )
        if chat_ehr_completed_at is not None:
            add_event(
                event_id=f"milestone-chat-ehr-{anes_a_workflow_task.id}",
                source="milestone",
                event_type="CHAT_EHR_CHART_REVIEW_COMPLETED",
                occurred_at=chat_ehr_completed_at,
                actor_user_id=anes_a_workflow_task.assignee_user_id,
                role=StudyRole.A,
                title="ChatEHR Chart Review completed",
                details=[],
            )
        if case.subset_locked_at is not None:
            add_event(
                event_id=f"milestone-subset-{case.id}",
                source="milestone",
                event_type="SUBSET_DECIDED",
                occurred_at=case.subset_locked_at,
                actor_user_id=anes_a_workflow_task.assignee_user_id or case.anes_a_user_id,
                role=StudyRole.A,
                title=f"Subset {'selected' if case.subset_selected else 'not selected'}",
                details=[],
            )
        updated_plan_completed_at = latest_task_artifact_datetime(
            anes_a_workflow_task,
            "updated_plan_completed_at",
        )
        if updated_plan_completed_at is not None:
            add_event(
                event_id=f"milestone-updated-plan-{anes_a_workflow_task.id}",
                source="milestone",
                event_type="UPDATED_PLAN_COMPLETED",
                occurred_at=updated_plan_completed_at,
                actor_user_id=anes_a_workflow_task.assignee_user_id,
                role=StudyRole.A,
                title="Updated Plan completed",
                details=[],
            )
        anes_a_locked_at = latest_task_artifact_datetime(anes_a_workflow_task, "locked_at")
        if anes_a_locked_at is not None:
            add_event(
                event_id=f"milestone-anes-a-{anes_a_workflow_task.id}",
                source="milestone",
                event_type="ANES_A_EVAL_COMPLETED",
                occurred_at=anes_a_locked_at,
                actor_user_id=anes_a_workflow_task.assignee_user_id,
                role=StudyRole.A,
                title="Anes-A Evaluation completed",
                details=[],
            )

    for role in (StudyRole.B, StudyRole.C, StudyRole.D):
        task = task_by_role.get(role.value)
        locked_at = latest_task_artifact_datetime(task, "locked_at")
        if task is None or locked_at is None:
            continue
        add_event(
            event_id=f"milestone-{role.value.lower()}-{task.id}",
            source="milestone",
            event_type=f"{role.value}_EVAL_COMPLETED",
            occurred_at=locked_at,
            actor_user_id=task.assignee_user_id,
            role=role,
            title=f"{role_label(role)} Evaluation completed",
            details=[],
        )

    for assignment in assignments:
        role = coerce_study_role(assignment.role)
        details = [actor_name(assignment.assigned_user_id) or str(assignment.assigned_user_id)]
        if str(assignment.reviewer_eligibility_status) == "attested_eligible":
            details.append("Eligibility review attested")
        elif str(assignment.reviewer_eligibility_status) == "declined_prior_care":
            details.append("Declined due to prior patient care")
        elif str(assignment.reviewer_eligibility_status) == "declined_insufficient_expertise":
            details.append("Declined due to insufficient expertise")
        if assignment.override_reason:
            details.append(assignment.override_reason)
        add_event(
            event_id=f"assignment-{assignment.id}",
            source="assignment",
            event_type="ASSIGNMENT_DECIDED",
            occurred_at=assignment.decided_at,
            actor_user_id=assignment.decided_by_user_id,
            role=role,
            title=f"{role_label(role)} assigned",
            details=details,
        )

    for event in system_events:
        payload = event.payload_json or {}
        try:
            event_type = (
                event.event_type
                if isinstance(event.event_type, SystemEventType)
                else SystemEventType(enum_value(event.event_type))
            )
        except ValueError:
            continue
        related_task = task_by_id.get(event.task_id) if event.task_id else None
        related_role = (
            coerce_study_role(related_task.role)
            if related_task is not None
            else coerce_study_role(payload["role"])
            if payload.get("role")
            else None
        )
        details: list[str] = []
        title = None
        if event_type == SystemEventType.TASK_CORRECTION_CREATED:
            title = (
                f"{role_label(related_role)} correction created"
                if related_role is not None
                else "Task correction created"
            )
            if payload.get("reason"):
                details.append(str(payload["reason"]))
        elif event_type == SystemEventType.TASK_RELEASED:
            title = (
                f"{role_label(related_role)} released"
                if related_role is not None
                else "Task released"
            )
            if payload.get("reason"):
                details.append(str(payload["reason"]))
        elif event_type == SystemEventType.CASE_PARTICIPANT_UPDATED:
            title = "Case anesthetists updated"
            if payload.get("action"):
                details.append(str(payload["action"]).capitalize())
            if payload.get("reason"):
                details.append(str(payload["reason"]))
        elif event_type == SystemEventType.ASSIGNMENT_CONCERN_CREATED:
            title = (
                f"{role_label(related_role)} assignment concern created"
                if related_role is not None
                else "Assignment concern created"
            )
        elif event_type == SystemEventType.ASSIGNMENT_CONCERN_ESCALATED:
            title = (
                f"{role_label(related_role)} assignment concern escalated"
                if related_role is not None
                else "Assignment concern escalated"
            )
        elif event_type == SystemEventType.ASSIGNMENT_CONCERN_RESOLVED:
            title = (
                f"{role_label(related_role)} assignment concern resolved"
                if related_role is not None
                else "Assignment concern resolved"
            )
            if payload.get("decision"):
                details.append(str(payload["decision"]))
        elif event_type == SystemEventType.PROTOCOL_DEVIATION_RECORDED:
            title = (
                "Reviewer exposure protocol deviation recorded"
                if event.task_id is not None
                else "Case protocol deviation recorded"
            )
            if payload.get("reason"):
                details.append(str(payload["reason"]))
        elif event_type == SystemEventType.SUBSET_OVERRIDE:
            title = "Subset overridden"
            if payload.get("selected") is not None:
                details.append("Selected" if payload.get("selected") else "Not selected")
            if payload.get("reason"):
                details.append(str(payload["reason"]))
        elif event_type == SystemEventType.ASSIGNMENTS_PUBLISHED:
            title = "Assignments published"
            role_changes = payload.get("role_changes")
            if isinstance(role_changes, dict):
                for role_value in ("B", "C", "D"):
                    role_change = role_changes.get(role_value)
                    if not isinstance(role_change, dict):
                        continue
                    change_status = str(role_change.get("status") or "unchanged").replace("_", " ")
                    details.append(f"Anes-{role_value}: {change_status}")
        if title is None:
            continue
        add_event(
            event_id=f"system-{event.id}",
            source="system",
            event_type=enum_value(event.event_type),
            occurred_at=event.occurred_at,
            actor_user_id=event.actor_user_id,
            role=related_role,
            title=title,
            details=details,
        )

    events.sort(key=lambda event: normalize_occurred_at(event.occurred_at), reverse=True)
    return AdminCaseTimelineResponse(
        case_id=case_public_id(case),
        case_uuid=case.id,
        case_display_name=case_display_name(session, case=case),
        events=events,
    )
