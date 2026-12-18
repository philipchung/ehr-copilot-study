"""Case participant and assignment concern helpers."""

from __future__ import annotations

from datetime import timedelta
from typing import Literal
from uuid import UUID

from sqlmodel import Session, select
from study_app.auth.policies import has_user_role
from study_app.domain_errors import DomainBadRequestError, DomainConflictError, DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    Case,
    CaseEventType,
    CaseParticipant,
    NotificationSeverity,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    StudyRole,
    SystemEventType,
    Task,
    TaskStatus,
    User,
    UserRole,
)
from study_app.schemas_auth import ActiveRaterOption
from study_app.schemas_shared import normalize_required_reason
from study_app.schemas_workflow import (
    AssignmentConcernImpactedTaskSummary,
    CaseParticipantsResponse,
    CaseParticipantSummary,
    ReviewerAssignmentConcernSummary,
    TaskEditLeaseIdentity,
    TaskTimerSnapshot,
)
from study_app.services.assignment_resolution import require_current_secondary_task_ownership
from study_app.services.case_participants import (
    IneligibleCaseParticipantUsersError as IneligibleCaseParticipantUsersError,
)
from study_app.services.case_participants import (
    MissingCaseParticipantUsersError as MissingCaseParticipantUsersError,
)
from study_app.services.case_participants import (
    active_case_participant_user_ids,
    list_active_case_participants,
    upsert_case_participant_record,
)
from study_app.services.case_participants import (
    ensure_case_participant_user_eligible as ensure_case_participant_user_eligible,
)
from study_app.services.case_participants import (
    resolve_case_participant_users as resolve_case_participant_users,
)
from study_app.services.events import log_case_event, log_system_event
from study_app.services.notifications import (
    build_admin_cases_action_path,
    create_notification,
)
from study_app.services.protocol_deviations import (
    protocol_deviation_event_count_for_case,
    record_protocol_deviation,
)
from study_app.services.public_ids import (
    case_identity_fields,
    case_public_id,
    task_identity_fields,
)
from study_app.services.reviewer_assignment_concern_queries import (
    OPEN_CONCERN_STATUSES,
    active_assignment_concern_for_task,
    assignment_concern_matches_current_task_ownership,
)
from study_app.services.reviewer_assignment_concern_transitions import (
    create_or_replace_assignment_concern_record,
    escalate_assignment_concern_record,
    resolve_assignment_concern_record,
)
from study_app.services.secondary_workflow_lifecycle.command_checks import (
    require_admin_escalated_assignment_concern_resolution,
    require_admin_pending_assignment_concern_override,
    require_reviewer_assignment_concern_response,
)
from study_app.services.study_clock import now as study_now
from study_app.services.task_state_helpers import (
    current_work_artifact_for_task_read,
    task_is_locked_or_submitted,
    task_step_for_task_read,
)
from study_app.services.task_work_evidence import task_has_preserved_work
from study_app.sqltypes import sql_attr

ASSIGNMENT_CONCERN_TIMEOUT = timedelta(days=2)
LeaseValidationMode = Literal["live", "admitted"]


def _require_reason(reason: str | None) -> str:
    try:
        return str(normalize_required_reason(reason))
    except ValueError as exc:
        raise DomainBadRequestError("Reason is required.") from exc


def get_active_rater_options(session: Session) -> list[ActiveRaterOption]:
    active_users = list(
        session.exec(
            select(User)
            .where(sql_attr(User.is_active).is_(True))
            .order_by(sql_attr(User.display_name))
        ).all()
    )
    options: list[ActiveRaterOption] = []
    for user in active_users:
        if not has_user_role(session, user.id, UserRole.RATER):
            continue
        options.append(
            ActiveRaterOption(
                id=user.id,
                username=user.username,
                display_name=user.display_name,
            )
        )
    return options


def ensure_case_creator_participant(
    session: Session,
    *,
    case: Case,
    actor_user_id: UUID | None,
) -> CaseParticipant:
    existing = session.exec(
        select(CaseParticipant).where(
            CaseParticipant.case_id == case.id,
            CaseParticipant.user_id == case.anes_a_user_id,
        )
    ).first()
    now = study_now(session)
    if existing is None:
        existing = CaseParticipant(
            created_at=now,
            updated_at=now,
            case_id=case.id,
            user_id=case.anes_a_user_id,
            added_by_user_id=actor_user_id,
            added_at=now,
        )
    else:
        existing.removed_at = None
        existing.removed_by_user_id = None
        existing.removal_reason = None
        existing.added_by_user_id = actor_user_id or existing.added_by_user_id
        existing.added_at = now
        existing.updated_at = now
    session.add(existing)
    return existing


def _touch_case(session: Session, *, case: Case) -> None:
    case.updated_at = study_now(session)
    session.add(case)


def _participant_summary(
    participant: CaseParticipant,
    *,
    user_by_id: dict[UUID, User],
) -> CaseParticipantSummary:
    user = user_by_id.get(participant.user_id)
    added_by = (
        user_by_id.get(participant.added_by_user_id) if participant.added_by_user_id else None
    )
    return CaseParticipantSummary(
        user_id=participant.user_id,
        username=user.username if user is not None else str(participant.user_id),
        display_name=(user.display_name if user is not None else str(participant.user_id)),
        added_at=participant.added_at,
        added_by_user_id=participant.added_by_user_id,
        added_by_display_name=added_by.display_name if added_by is not None else None,
    )


def _impact_task_summary(
    session: Session,
    task: Task,
    case: Case,
    *,
    user_by_id: dict[UUID, User],
    concern: ReviewerAssignmentConcern | None,
) -> AssignmentConcernImpactedTaskSummary:
    assignee = user_by_id.get(task.assignee_user_id) if task.assignee_user_id else None
    identity = task_identity_fields(session, case=case, task=task)
    artifact = current_work_artifact_for_task_read(session, task=task)
    return AssignmentConcernImpactedTaskSummary(
        task_id=identity["task_id"],
        task_uuid=task.id,
        workstream_id=identity["workstream_id"],
        workflow_step_id=identity["workflow_step_id"],
        role=task.role if isinstance(task.role, StudyRole) else StudyRole(str(task.role)),
        assignee_user_id=task.assignee_user_id,
        assignee_display_name=assignee.display_name if assignee is not None else None,
        status=task.status,
        task_step=task_step_for_task_read(session, task=task, artifact=artifact),
        opened_at=artifact.opened_at if artifact is not None else None,
        started_at=artifact.started_at if artifact is not None else None,
        submitted_at=artifact.submitted_at if artifact is not None else None,
        locked_at=artifact.locked_at if artifact is not None else None,
        active_assignment_concern_status=concern.status if concern is not None else None,
    )


def build_assignment_concern_summary(
    session: Session,
    *,
    concern: ReviewerAssignmentConcern,
) -> ReviewerAssignmentConcernSummary:
    case = session.get(Case, concern.case_id)
    task = session.get(Task, concern.task_id)
    if case is None or task is None:
        raise DomainInvariantError("Assignment concern is missing related case or task context.")
    user_ids = {
        candidate
        for candidate in (
            concern.reviewer_user_id,
            concern.participant_user_id,
            concern.opened_by_user_id,
            concern.resolved_by_user_id,
        )
        if candidate is not None
    }
    user_by_id = {
        user.id: user
        for user in (
            session.exec(select(User).where(sql_attr(User.id).in_(user_ids))).all()
            if user_ids
            else []
        )
    }
    reviewer = user_by_id.get(concern.reviewer_user_id)
    participant = user_by_id.get(concern.participant_user_id)
    opened_by = user_by_id.get(concern.opened_by_user_id) if concern.opened_by_user_id else None
    resolver = user_by_id.get(concern.resolved_by_user_id) if concern.resolved_by_user_id else None
    task_identity = task_identity_fields(session, case=case, task=task)
    case_identity = case_identity_fields(session, case=case)
    return ReviewerAssignmentConcernSummary(
        id=concern.id,
        task_id=task_identity["task_id"],
        task_uuid=concern.task_id,
        case_id=case_identity["case_id"],
        case_uuid=concern.case_id,
        reviewer_user_id=concern.reviewer_user_id,
        reviewer_display_name=reviewer.display_name if reviewer is not None else None,
        participant_user_id=concern.participant_user_id,
        participant_display_name=participant.display_name if participant is not None else None,
        opened_by_user_id=concern.opened_by_user_id,
        opened_by_display_name=opened_by.display_name if opened_by is not None else None,
        status=concern.status,
        opened_at=concern.opened_at,
        response_due_at=concern.response_due_at,
        escalated_at=concern.escalated_at,
        resolved_at=concern.resolved_at,
        resolved_by_user_id=concern.resolved_by_user_id,
        resolved_by_display_name=resolver.display_name if resolver is not None else None,
        resolution_reason=concern.resolution_reason,
    )


def get_case_participants_payload(
    session: Session,
    *,
    case: Case,
) -> CaseParticipantsResponse:
    participants = list_active_case_participants(session, case_id=case.id)
    tasks = list(
        session.exec(
            select(Task).where(
                Task.case_id == case.id,
                sql_attr(Task.role).in_([StudyRole.B, StudyRole.C, StudyRole.D]),
            )
        ).all()
    )
    concerns = list(
        session.exec(
            select(ReviewerAssignmentConcern).where(ReviewerAssignmentConcern.case_id == case.id)
        ).all()
    )
    user_ids = {participant.user_id for participant in participants}
    user_ids |= {
        candidate
        for candidate in (participant.added_by_user_id for participant in participants)
        if candidate is not None
    }
    user_ids |= {task.assignee_user_id for task in tasks if task.assignee_user_id is not None}
    user_ids |= {concern.reviewer_user_id for concern in concerns}
    user_ids |= {concern.participant_user_id for concern in concerns}
    user_ids |= {
        candidate
        for candidate in (concern.opened_by_user_id for concern in concerns)
        if candidate is not None
    }
    user_ids |= {
        candidate
        for candidate in (concern.resolved_by_user_id for concern in concerns)
        if candidate is not None
    }
    user_by_id = {
        user.id: user
        for user in (
            session.exec(select(User).where(sql_attr(User.id).in_(user_ids))).all()
            if user_ids
            else []
        )
    }
    tasks_by_id = {task.id: task for task in tasks}
    concern_by_task = {
        concern.task_id: concern
        for concern in concerns
        if concern.status in OPEN_CONCERN_STATUSES
        and (task := tasks_by_id.get(concern.task_id)) is not None
        and assignment_concern_matches_current_task_ownership(concern, task=task)
    }
    protocol_deviation_count = protocol_deviation_event_count_for_case(session, case_id=case.id)
    identity = case_identity_fields(session, case=case)
    return CaseParticipantsResponse(
        case_id=identity["case_id"],
        case_uuid=case.id,
        case_display_name=identity["case_display_name"],
        case_owner_user_id=case.anes_a_user_id,
        participants=[
            _participant_summary(participant, user_by_id=user_by_id) for participant in participants
        ],
        impacted_tasks=[
            _impact_task_summary(
                session,
                task,
                case,
                user_by_id=user_by_id,
                concern=concern_by_task.get(task.id),
            )
            for task in tasks
        ],
        active_assignment_concerns=[
            build_assignment_concern_summary(session, concern=concern)
            for concern in concerns
            if concern.status in OPEN_CONCERN_STATUSES
            and (task := tasks_by_id.get(concern.task_id)) is not None
            and assignment_concern_matches_current_task_ownership(concern, task=task)
        ],
        protocol_deviation_count=protocol_deviation_count,
    )


def patient_care_exposure_excluded_user_ids(session: Session, *, case: Case) -> set[UUID]:
    """Return reviewers excluded by direct patient-care reviewer exposure state."""
    excluded_ids = {case.anes_a_user_id}
    excluded_ids |= active_case_participant_user_ids(session, case_id=case.id)
    return excluded_ids


def hard_assignment_exposure_excluded_user_ids(session: Session, *, case: Case) -> set[UUID]:
    """Return all hard reviewer exposure exclusions for this case.

    Planner callers should use the explicit patient-care and prior-review-work
    helpers so queue metadata can preserve the exposure source.
    """
    from study_app.services.task_work_evidence import prior_review_work_exposed_user_ids

    return patient_care_exposure_excluded_user_ids(
        session,
        case=case,
    ) | prior_review_work_exposed_user_ids(session, case=case)


def case_assignment_exposure_excluded_user_ids(session: Session, *, case: Case) -> set[UUID]:
    """Return all hard reviewer exposure exclusions for this case."""
    return hard_assignment_exposure_excluded_user_ids(session, case=case)


def _active_assignment_for_task(session: Session, *, task: Task) -> AssignmentDecision | None:
    return require_current_secondary_task_ownership(session, task=task).assignment


def _task_started(session: Session, *, task: Task) -> bool:
    return task_has_preserved_work(session, task=task)


def _release_task_due_to_assignment_concern_conflict(
    session: Session,
    *,
    task: Task,
    case: Case,
    actor_user_id: UUID | None,
    reason: str,
    notification_message: str,
    create_restriction: bool = False,
    restriction_note: str | None = None,
    timer_snapshot: TaskTimerSnapshot | None = None,
) -> None:
    actor = session.get(User, actor_user_id) if actor_user_id is not None else None
    from study_app.services.transitions.secondary_task_release import (
        SecondaryTaskReleaseReason,
        release_secondary_task,
    )

    release_secondary_task(
        session,
        task=task,
        actor=actor,
        reason_kind=SecondaryTaskReleaseReason.PARTICIPANT_CONFLICT_UNSTARTED,
        reason_note=restriction_note or reason,
        create_restriction=create_restriction,
        notification_message=notification_message,
        timer_snapshot=timer_snapshot,
        event_metadata={"assignment_concern_conflict": True, "legacy_release_reason": reason},
    )


def _create_or_replace_assignment_concern(
    session: Session,
    *,
    task: Task,
    case: Case,
    reviewer_user_id: UUID,
    participant_user_id: UUID,
    actor_user_id: UUID | None,
    resolution_reason: str | None = None,
) -> ReviewerAssignmentConcern:
    now = study_now(session)
    assignment = _active_assignment_for_task(session, task=task)
    if assignment is None:
        raise DomainInvariantError("Active assignment not found for task assignment concern.")
    task_work_artifact_id = task.current_work_artifact_id or assignment.task_work_artifact_id
    if task_work_artifact_id is None:
        raise DomainInvariantError("Active work artifact not found for task assignment concern.")
    if (
        task.current_assignment_decision_id is not None
        and task.current_assignment_decision_id != assignment.id
    ):
        raise DomainInvariantError("Task current assignment does not match active assignment.")
    if (
        task.current_work_artifact_id is not None
        and assignment.task_work_artifact_id != task.current_work_artifact_id
    ):
        raise DomainInvariantError("Task current work artifact does not match active assignment.")
    concern = session.exec(
        select(ReviewerAssignmentConcern)
        .where(
            ReviewerAssignmentConcern.task_id == task.id,
            ReviewerAssignmentConcern.task_work_artifact_id == task_work_artifact_id,
            sql_attr(ReviewerAssignmentConcern.status).in_(tuple(OPEN_CONCERN_STATUSES)),
        )
        .order_by(
            sql_attr(ReviewerAssignmentConcern.opened_at).desc(),
            sql_attr(ReviewerAssignmentConcern.id).desc(),
        )
    ).first()
    return create_or_replace_assignment_concern_record(
        session,
        concern=concern,
        task=task,
        case=case,
        reviewer_user_id=reviewer_user_id,
        participant_user_id=participant_user_id,
        assignment_decision_id=assignment.id,
        task_work_artifact_id=task_work_artifact_id,
        actor_user_id=actor_user_id,
        opened_at=now,
        response_due_at=now + ASSIGNMENT_CONCERN_TIMEOUT,
        resolution_reason=resolution_reason,
    )


def _resolve_concern_as_source_removed(
    session: Session,
    *,
    concern: ReviewerAssignmentConcern,
    actor_user_id: UUID | None,
    reason: str,
) -> ReviewerAssignmentConcern:
    now = study_now(session)
    task = session.get(Task, concern.task_id)
    case = session.get(Case, concern.case_id)
    return resolve_assignment_concern_record(
        session,
        concern=concern,
        status=ReviewerAssignmentConcernStatus.SOURCE_REMOVED,
        resolved_at=now,
        actor_user_id=actor_user_id,
        reason=reason,
        decision="participant_removed",
        task=task,
        case=case,
        payload={"participant_removed": True},
    )


def _record_protocol_deviation(
    session: Session,
    *,
    task: Task,
    case: Case,
    actor_user_id: UUID | None,
    participant_user_id: UUID,
) -> None:
    event_at = study_now(session)
    record_protocol_deviation(
        session,
        case=case,
        task=task,
        actor_user_id=actor_user_id,
        reason="participant_added_after_submission",
        payload={
            "participant_user_id": str(participant_user_id),
        },
        occurred_at=event_at,
    )
    create_notification(
        session,
        severity=NotificationSeverity.CRITICAL,
        category="protocol_deviation",
        fingerprint=f"reviewer-exposure-protocol-deviation-{task.id}",
        title=f"{StudyRole(str(task.role)).value} task has a reviewer exposure protocol deviation",
        message=(
            f"Task {StudyRole(str(task.role)).value} for case {case_public_id(case)} was already "
            "submitted "
            "or completed when the assigned evaluator was added to the anesthetist list."
        ),
        action_path=build_admin_cases_action_path(
            session,
            task_id=task.id,
            case_id=case.id,
            mode="live",
        ),
        entity_type="task",
        entity_id=str(task.id),
        created_by_user_id=actor_user_id,
    )


def _handle_participant_conflicts(
    session: Session,
    *,
    case: Case,
    participant_user_id: UUID,
    actor_user_id: UUID | None,
) -> None:
    tasks = session.exec(
        select(Task).where(
            Task.case_id == case.id,
            sql_attr(Task.role).in_([StudyRole.B, StudyRole.C, StudyRole.D]),
            Task.assignee_user_id == participant_user_id,
        )
    ).all()
    for task in tasks:
        artifact = current_work_artifact_for_task_read(session, task=task)
        if (
            task_is_locked_or_submitted(task, artifact=artifact)
            or task.status == TaskStatus.TASK_LOCKED
        ):
            _record_protocol_deviation(
                session,
                task=task,
                case=case,
                actor_user_id=actor_user_id,
                participant_user_id=participant_user_id,
            )
            continue
        if not _task_started(session, task=task):
            from study_app.services.transitions.secondary_task_release import (
                SecondaryTaskReleaseReason,
                release_secondary_task,
            )

            release_secondary_task(
                session,
                task=task,
                actor=session.get(User, actor_user_id) if actor_user_id is not None else None,
                reason_kind=SecondaryTaskReleaseReason.PARTICIPANT_CONFLICT_UNSTARTED,
                reason_note="case_participant_conflict_unstarted",
                notification_message=(
                    f"Case participant update released {StudyRole(str(task.role)).value} task "
                    f"for case {case_public_id(case)}; admin should recompute allocation."
                ),
                event_metadata={"assignment_concern_conflict": True},
            )
            continue
        _create_or_replace_assignment_concern(
            session,
            task=task,
            case=case,
            reviewer_user_id=participant_user_id,
            participant_user_id=participant_user_id,
            actor_user_id=actor_user_id,
        )


def add_case_participant(
    session: Session,
    *,
    case: Case,
    participant_user: User,
    actor: User,
    trigger_conflicts: bool = True,
) -> CaseParticipant:
    participant, created_or_reactivated = upsert_case_participant_record(
        session,
        case=case,
        participant_user=participant_user,
        actor=actor,
    )
    if trigger_conflicts and created_or_reactivated:
        _handle_participant_conflicts(
            session,
            case=case,
            participant_user_id=participant_user.id,
            actor_user_id=actor.id,
        )
    return participant


def remove_case_participant(
    session: Session,
    *,
    case: Case,
    participant_user_id: UUID,
    actor: User,
    reason: str,
) -> CaseParticipant:
    if participant_user_id == case.anes_a_user_id:
        raise DomainConflictError(
            "The Anes-A case owner cannot be removed from anesthetists on case."
        )
    participant = session.exec(
        select(CaseParticipant).where(
            CaseParticipant.case_id == case.id,
            CaseParticipant.user_id == participant_user_id,
        )
    ).first()
    if participant is None or participant.removed_at is not None:
        raise DomainConflictError("Anesthetist is not active on this case.")
    now = study_now(session)
    removal_reason = _require_reason(reason)
    participant.removed_at = now
    participant.removed_by_user_id = actor.id
    participant.removal_reason = removal_reason
    participant.updated_at = now
    session.add(participant)
    log_case_event(
        session,
        case_id=case.id,
        event_type=CaseEventType.SOURCE_REMOVED,
        actor_user_id=actor.id,
        payload={
            "participant_user_id": str(participant_user_id),
            "reason": participant.removal_reason,
        },
        occurred_at=now,
    )
    log_system_event(
        session,
        event_type=SystemEventType.CASE_PARTICIPANT_UPDATED,
        actor_user_id=actor.id,
        case_id=case.id,
        block_id=case.block_id,
        payload={
            "action": "removed",
            "participant_user_id": str(participant_user_id),
            "reason": participant.removal_reason,
        },
        occurred_at=now,
    )
    concerns = list(
        session.exec(
            select(ReviewerAssignmentConcern).where(
                ReviewerAssignmentConcern.case_id == case.id,
                ReviewerAssignmentConcern.participant_user_id == participant_user_id,
                sql_attr(ReviewerAssignmentConcern.status).in_(tuple(OPEN_CONCERN_STATUSES)),
            )
        ).all()
    )
    for concern in concerns:
        task = session.get(Task, concern.task_id)
        if task is None or not assignment_concern_matches_current_task_ownership(
            concern,
            task=task,
        ):
            continue
        _resolve_concern_as_source_removed(
            session,
            concern=concern,
            actor_user_id=actor.id,
            reason=(
                "Participant entry was removed from the case, clearing the assignment concern: "
                f"{removal_reason}"
            ),
        )
    _touch_case(session, case=case)
    return participant


def ensure_no_pending_assignment_concern(session: Session, *, task: Task) -> None:
    concern = active_assignment_concern_for_task(session, task_id=task.id, task=task)
    if concern is None:
        return
    raise PermissionError(
        "This task is blocked by an assignment concern and must be resolved before "
        "editing can continue."
    )


def respond_to_assignment_concern(
    session: Session,
    *,
    task: Task,
    actor: User,
    lease_identity: TaskEditLeaseIdentity,
    decision: str,
    reason: str | None = None,
    timer_snapshot: TaskTimerSnapshot | None = None,
    lease_validation_mode: LeaseValidationMode = "live",
) -> ReviewerAssignmentConcern:
    concern = require_reviewer_assignment_concern_response(
        session,
        task=task,
        actor=actor,
    )
    case = session.get(Case, task.case_id)
    if case is None:
        raise DomainInvariantError("Case not found for task assignment concern.")
    now = study_now(session)
    if decision in {"confirm_concern", "release"}:
        release_reason_note = _require_reason(reason)
        from study_app.services.transitions.secondary_task_release import (
            SecondaryTaskReleaseReason,
            release_secondary_task,
        )

        release_secondary_task(
            session,
            task=task,
            actor=actor,
            reason_kind=SecondaryTaskReleaseReason.REVIEWER_CONFIRMED_ASSIGNMENT_CONCERN,
            reason_note=release_reason_note,
            notification_message=(
                f"{actor.display_name} confirmed prior participation for case "
                f"{case_public_id(case)}; "
                "the task was released and allocation should be recomputed."
            ),
            lease_identity=lease_identity,
            timer_snapshot=timer_snapshot,
            concern=concern,
            event_metadata={"assignment_concern_conflict": True},
            lease_validation_mode=lease_validation_mode,
        )
    elif decision == "reaffirm_eligible":
        reaffirm_reason = "Reviewer reaffirmed they had not participated in patient care."
        resolve_assignment_concern_record(
            session,
            concern=concern,
            status=ReviewerAssignmentConcernStatus.REVIEWER_REAFFIRMED_ELIGIBLE,
            resolved_at=now,
            actor_user_id=actor.id,
            reason=reaffirm_reason,
            decision="reaffirm_eligible",
            task=task,
            case=case,
            payload={"reason": reaffirm_reason},
        )
        remove_case_participant(
            session,
            case=case,
            participant_user_id=actor.id,
            actor=actor,
            reason=(
                "Removed after reviewer reaffirmed eligibility during task assignment concern."
            ),
        )
    else:
        raise DomainInvariantError("Unsupported assignment concern decision.")
    return concern


def check_admin_override_pending_assignment_concern(
    session: Session,
    *,
    task: Task,
    actor: User,
    for_update: bool = False,
) -> ReviewerAssignmentConcern:
    return require_admin_pending_assignment_concern_override(
        session,
        task=task,
        actor=actor,
        for_update=for_update,
    )


def admin_override_pending_assignment_concern(
    session: Session,
    *,
    task: Task,
    actor: User,
    reason: str | None = None,
) -> ReviewerAssignmentConcern:
    concern = check_admin_override_pending_assignment_concern(
        session,
        task=task,
        actor=actor,
        for_update=True,
    )
    case = session.get(Case, task.case_id)
    if case is None:
        raise DomainInvariantError("Case not found for task assignment concern.")
    if reason is None:
        override_reason = "Admin took over pending assignment concern."
    else:
        try:
            override_reason = str(normalize_required_reason(reason))
        except ValueError as exc:
            raise DomainBadRequestError("Reason is required.") from exc
    now = study_now(session)
    return escalate_assignment_concern_record(
        session,
        concern=concern,
        escalated_at=now,
        task=task,
        case=case,
        actor_user_id=actor.id,
        reason=override_reason,
        payload={
            "decision": "admin_override_pending_concern",
            "admin_override_pending_concern": True,
        },
    )


def admin_resolve_assignment_concern(
    session: Session,
    *,
    task: Task,
    actor: User,
    decision: str,
    reason: str,
    timer_snapshot: TaskTimerSnapshot | None = None,
) -> ReviewerAssignmentConcern:
    resolution_reason = _require_reason(reason)
    concern = require_admin_escalated_assignment_concern_resolution(
        session,
        task=task,
        actor=actor,
        for_update=True,
    )
    case = session.get(Case, task.case_id)
    if case is None:
        raise DomainInvariantError("Case not found for task assignment concern.")
    now = study_now(session)
    if decision == "release":
        from study_app.services.transitions.secondary_task_release import (
            SecondaryTaskReleaseReason,
            release_secondary_task,
        )

        release_secondary_task(
            session,
            task=task,
            actor=actor,
            reason_kind=SecondaryTaskReleaseReason.ADMIN_ASSIGNMENT_CONCERN_RELEASE,
            reason_note=resolution_reason,
            notification_message=(
                f"Admin resolved assignment concern for case {case_public_id(case)} by releasing "
                f"{StudyRole(str(task.role)).value}; allocation should be recomputed."
            ),
            create_restriction=True,
            timer_snapshot=timer_snapshot,
            concern=concern,
            event_metadata={"assignment_concern_conflict": True},
        )
    elif decision == "override_keep":
        participant_user_id = concern.participant_user_id
        if participant_user_id is None:
            raise DomainInvariantError("Assignment concern is missing participant user context.")
        resolve_assignment_concern_record(
            session,
            concern=concern,
            status=ReviewerAssignmentConcernStatus.ADMIN_OVERRIDDEN_KEEP,
            resolved_at=now,
            actor_user_id=actor.id,
            reason=resolution_reason,
            decision="override_keep",
            task=task,
            case=case,
            payload={"admin_resolution": True},
        )
        remove_case_participant(
            session,
            case=case,
            participant_user_id=participant_user_id,
            actor=actor,
            reason=(
                "Admin override keep assignment after escalated assignment concern: "
                f"{resolution_reason}"
            ),
        )
    else:
        raise DomainInvariantError("Unsupported admin assignment concern resolution.")
    return concern


def escalate_stale_assignment_concerns(
    session: Session,
    *,
    settings=None,
) -> dict[str, int]:
    now = study_now(session, settings=settings)
    escalated = 0
    concerns = list(
        session.exec(
            select(ReviewerAssignmentConcern).where(
                ReviewerAssignmentConcern.status
                == ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
                sql_attr(ReviewerAssignmentConcern.response_due_at).is_not(None),
                sql_attr(ReviewerAssignmentConcern.response_due_at) <= now,
            )
        ).all()
    )
    for concern in concerns:
        task = session.get(Task, concern.task_id)
        case = session.get(Case, concern.case_id)
        if task is None or not assignment_concern_matches_current_task_ownership(
            concern,
            task=task,
        ):
            continue
        escalate_assignment_concern_record(
            session,
            concern=concern,
            escalated_at=now,
            task=task,
            case=case,
        )
        create_notification(
            session,
            severity=NotificationSeverity.WARNING,
            category="assignment_concern",
            fingerprint=f"assignment-concern-escalated-{concern.task_id}",
            title="Assignment concern requires admin resolution",
            message=(
                f"A reviewer did not respond within 2 days to an assignment concern for "
                f"task {concern.task_id}."
            ),
            action_path=build_admin_cases_action_path(
                session,
                task_id=concern.task_id,
                case_id=concern.case_id,
                mode="live",
            ),
            entity_type="task",
            entity_id=str(concern.task_id),
        )
        escalated += 1
    return {"escalated": escalated}
