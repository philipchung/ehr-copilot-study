"""Reviewer eligibility and assignment concern transitions."""

from __future__ import annotations

from typing import Literal

from sqlmodel import Session
from study_app.domain_errors import DomainBadRequestError, DomainConflictError, DomainInvariantError
from study_app.models import (
    Case,
    ReviewerAssignmentConcernKind,
    ReviewerAssignmentConcernStatus,
    ReviewerEligibilityStatus,
    Task,
    TaskEventType,
    User,
)
from study_app.schemas_shared import normalize_required_reason
from study_app.schemas_workflow import (
    ReviewerAssignmentConcernActionResponse,
    ReviewerEligibilityResponse,
    TaskEditLeaseIdentity,
    TaskTimerSnapshot,
)
from study_app.services.assignment_exposure import (
    admin_override_pending_assignment_concern,
    admin_resolve_assignment_concern,
    build_assignment_concern_summary,
    respond_to_assignment_concern,
)
from study_app.services.events import log_task_event
from study_app.services.reviewer_assignment_concern_transitions import (
    record_terminal_assignment_concern,
)
from study_app.services.secondary_workflow_lifecycle.command_checks import (
    require_reviewer_eligibility_command,
)
from study_app.services.study_clock import now as study_now
from study_app.services.task_edit_leases import (
    require_admitted_task_edit_lease,
    require_owned_task_edit_lease,
)
from study_app.services.transitions.secondary_task_release import (
    SecondaryTaskReleaseReason,
    release_secondary_task,
)

LeaseValidationMode = Literal["live", "admitted"]


def _require_task_edit_lease_for_mode(
    session: Session,
    *,
    task: Task,
    actor: User,
    identity: TaskEditLeaseIdentity,
    lease_validation_mode: LeaseValidationMode,
) -> None:
    if lease_validation_mode == "admitted":
        require_admitted_task_edit_lease(
            session,
            task=task,
            actor=actor,
            identity=identity,
        )
        return
    require_owned_task_edit_lease(
        session,
        task=task,
        actor=actor,
        identity=identity,
    )


def _require_decline_reason(reason: str | None) -> str:
    try:
        return str(normalize_required_reason(reason))
    except ValueError as exc:
        raise DomainBadRequestError("Reason is required when declining a task.") from exc


def record_reviewer_eligibility(
    session: Session,
    *,
    task: Task,
    actor: User,
    decision: ReviewerEligibilityStatus | str,
    lease_identity: TaskEditLeaseIdentity,
    reason: str | None = None,
    timer_snapshot: TaskTimerSnapshot | None = None,
    lease_validation_mode: LeaseValidationMode = "live",
) -> ReviewerEligibilityResponse:
    try:
        decision = ReviewerEligibilityStatus(str(decision))
    except ValueError as exc:
        raise DomainBadRequestError("Unsupported reviewer eligibility decision.") from exc
    _require_task_edit_lease_for_mode(
        session,
        task=task,
        actor=actor,
        identity=lease_identity,
        lease_validation_mode=lease_validation_mode,
    )
    command_check = require_reviewer_eligibility_command(
        session,
        task=task,
        actor=actor,
        decision=decision,
    )
    assignment = command_check.assignment

    now = study_now(session)
    task_released = False
    recorded_reason: str | None = None
    if decision == ReviewerEligibilityStatus.ATTESTED_ELIGIBLE:
        assignment.reviewer_eligibility_status = ReviewerEligibilityStatus.ATTESTED_ELIGIBLE
        assignment.reviewer_eligibility_recorded_at = now
        assignment.reviewer_eligibility_recorded_by_user_id = actor.id
        assignment.reviewer_eligibility_note = (
            "Reviewer attested they have not taken care of this patient before."
        )
        session.add(assignment)
    elif decision in {
        ReviewerEligibilityStatus.DECLINED_PRIOR_CARE,
        ReviewerEligibilityStatus.DECLINED_INSUFFICIENT_EXPERTISE,
    }:
        decline_reason = _require_decline_reason(reason)
        recorded_reason = decline_reason
        task_released = True
        active_concern = command_check.active_concern
        if decision == ReviewerEligibilityStatus.DECLINED_PRIOR_CARE and active_concern is not None:
            reason_kind = SecondaryTaskReleaseReason.REVIEWER_CONFIRMED_ASSIGNMENT_CONCERN
        elif (
            decision == ReviewerEligibilityStatus.DECLINED_INSUFFICIENT_EXPERTISE
            and active_concern is not None
        ):
            raise DomainConflictError(
                "Resolve the active assignment concern before skipping for another reason."
            )
        elif decision == ReviewerEligibilityStatus.DECLINED_PRIOR_CARE:
            reason_kind = SecondaryTaskReleaseReason.REVIEWER_PRIOR_CARE_DECLINE
        else:
            reason_kind = SecondaryTaskReleaseReason.REVIEWER_INSUFFICIENT_EXPERTISE_DECLINE
        if active_concern is None:
            case = session.get(Case, task.case_id)
            if case is None:
                raise DomainInvariantError("Case not found for reviewer eligibility concern.")
            concern_kind = (
                ReviewerAssignmentConcernKind.PRIOR_CARE_CONFLICT
                if decision == ReviewerEligibilityStatus.DECLINED_PRIOR_CARE
                else ReviewerAssignmentConcernKind.INSUFFICIENT_EXPERTISE
            )
            record_terminal_assignment_concern(
                session,
                task=task,
                case=case,
                kind=concern_kind,
                status=ReviewerAssignmentConcernStatus.REVIEWER_CONFIRMED_CONCERN,
                reviewer_user_id=actor.id,
                participant_user_id=actor.id
                if concern_kind == ReviewerAssignmentConcernKind.PRIOR_CARE_CONFLICT
                else None,
                assignment_decision_id=assignment.id,
                task_work_artifact_id=assignment.task_work_artifact_id,
                actor_user_id=actor.id,
                occurred_at=now,
                reason=decline_reason,
                decision=decision.value,
                payload={"reviewer_decline_reason": decline_reason},
            )
        release_secondary_task(
            session,
            task=task,
            actor=actor,
            reason_kind=reason_kind,
            reason_note=decline_reason,
            lease_identity=lease_identity,
            timer_snapshot=timer_snapshot,
            concern=active_concern,
            event_metadata={
                "reviewer_skip": True,
                "reviewer_decline_reason": decline_reason,
            },
            lease_validation_mode=lease_validation_mode,
        )
    else:
        raise DomainInvariantError("Unsupported reviewer eligibility decision.")

    log_task_event(
        session,
        task_id=task.id,
        event_type=TaskEventType.REVIEWER_ELIGIBILITY_RECORDED,
        actor_user_id=actor.id,
        payload={
            "status": decision.value,
            "task_released": task_released,
            **({"reason": recorded_reason} if recorded_reason else {}),
        },
        occurred_at=now,
    )
    session.flush()
    return ReviewerEligibilityResponse(
        reviewer_eligibility_status=decision,
        task_released=task_released,
    )


def resolve_task_assignment_concern(
    session: Session,
    *,
    task: Task,
    actor: User,
    decision: str,
    lease_identity: TaskEditLeaseIdentity,
    reason: str | None = None,
    timer_snapshot: TaskTimerSnapshot | None = None,
    lease_validation_mode: LeaseValidationMode = "live",
) -> ReviewerAssignmentConcernActionResponse:
    _require_task_edit_lease_for_mode(
        session,
        task=task,
        actor=actor,
        identity=lease_identity,
        lease_validation_mode=lease_validation_mode,
    )
    concern = respond_to_assignment_concern(
        session,
        task=task,
        actor=actor,
        lease_identity=lease_identity,
        decision=decision,
        reason=reason,
        timer_snapshot=timer_snapshot,
        lease_validation_mode=lease_validation_mode,
    )
    summary = build_assignment_concern_summary(session, concern=concern)
    return ReviewerAssignmentConcernActionResponse(
        concern=summary,
        task_released=decision in {"confirm_concern", "release"},
    )


def admin_resolve_task_assignment_concern(
    session: Session,
    *,
    task: Task,
    actor: User,
    decision: str,
    reason: str,
    timer_snapshot: TaskTimerSnapshot | None = None,
) -> ReviewerAssignmentConcernActionResponse:
    concern = admin_resolve_assignment_concern(
        session,
        task=task,
        actor=actor,
        decision=decision,
        reason=reason,
        timer_snapshot=timer_snapshot,
    )
    summary = build_assignment_concern_summary(session, concern=concern)
    return ReviewerAssignmentConcernActionResponse(
        concern=summary,
        task_released=decision == "release",
    )


def admin_override_pending_task_assignment_concern(
    session: Session,
    *,
    task: Task,
    actor: User,
    reason: str | None = None,
) -> ReviewerAssignmentConcernActionResponse:
    concern = admin_override_pending_assignment_concern(
        session,
        task=task,
        actor=actor,
        reason=reason,
    )
    summary = build_assignment_concern_summary(session, concern=concern)
    return ReviewerAssignmentConcernActionResponse(
        concern=summary,
        task_released=False,
    )
