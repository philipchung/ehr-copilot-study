"""Planner exclusion descriptors for planning and publish queue decisions."""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import import_module
from typing import Any, Literal
from uuid import UUID

from sqlmodel import Session, select
from study_app.models import (
    AssignmentQueueReason,
    Case,
    TaskAssignmentRestriction,
    TaskRestrictionReasonCode,
    TaskRestrictionStatus,
)
from study_app.services.assignment_exposure import patient_care_exposure_excluded_user_ids
from study_app.services.task_restrictions import list_task_restrictions
from study_app.services.task_work_evidence import prior_review_work_exposed_user_ids

PlannerExclusionSource = Literal[
    "patient_care_exposure",
    "prior_review_work",
    "task_restriction",
]


@dataclass(frozen=True)
class AssignmentExclusionPolicy:
    user_id: UUID
    source: PlannerExclusionSource
    reason_code: str
    queue_reason: AssignmentQueueReason
    restriction_id: UUID | None = None
    blocks_unchanged_current_assignment: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def blocks_assignment(self, *, current_user_id: UUID | None) -> bool:
        return self.blocks_unchanged_current_assignment or self.user_id != current_user_id

    def queue_metadata(self) -> dict[str, Any]:
        metadata: dict[str, Any] = {
            **self.metadata,
            "source": self.source,
            "reason_code": self.reason_code,
            "exclusion_source": self.source,
            "exclusion_reason_code": self.reason_code,
            "blocks_unchanged_current_assignment": self.blocks_unchanged_current_assignment,
        }
        if self.restriction_id is not None:
            metadata["restriction_id"] = str(self.restriction_id)
        return metadata


PlannerExclusion = AssignmentExclusionPolicy


def active_prior_review_exposure_override_user_ids(
    session: Session,
    *,
    case: Case,
    task_key: str,
) -> set[UUID]:
    try:
        service = import_module("study_app.services.task_assignment_exposure_overrides")
        active_user_ids = getattr(
            service,
            "active_prior_review_exposure_override_user_ids",
            None,
        ) or getattr(
            service,
            "active_prior_review_work_override_user_ids",
            None,
        )
        if active_user_ids is None:
            raise AttributeError("active prior-review override helper is missing")
        override_user_ids = active_user_ids(
            session,
            case=case,
            task_key=task_key,
        )
    except (AttributeError, ImportError, ModuleNotFoundError):
        if not hasattr(session, "exec"):
            return set()
        from study_app.models import (
            TaskAssignmentExposureOverride,
            TaskAssignmentExposureOverrideSource,
            TaskAssignmentExposureOverrideStatus,
        )

        override_user_ids = session.exec(
            select(TaskAssignmentExposureOverride.evaluator_user_id).where(
                TaskAssignmentExposureOverride.case_id == case.id,
                TaskAssignmentExposureOverride.task_key == task_key,
                TaskAssignmentExposureOverride.exposure_source
                == TaskAssignmentExposureOverrideSource.PRIOR_REVIEW_WORK,
                TaskAssignmentExposureOverride.status
                == TaskAssignmentExposureOverrideStatus.ACTIVE,
            )
        ).all()
    return {
        user_id if isinstance(user_id, UUID) else UUID(str(user_id))
        for user_id in (override_user_ids or set())
    }


def reduced_prior_review_work_user_ids_for_planner(
    session: Session,
    *,
    case: Case,
    task_key: str,
    prior_review_work_user_ids: set[UUID] | None = None,
) -> set[UUID]:
    if prior_review_work_user_ids is None:
        prior_review_work_user_ids = prior_review_work_exposed_user_ids(session, case=case)
    return set(prior_review_work_user_ids) - active_prior_review_exposure_override_user_ids(
        session,
        case=case,
        task_key=task_key,
    )


def _queue_reason_for_restriction(
    restriction: TaskAssignmentRestriction,
) -> AssignmentQueueReason:
    reason_code = (
        restriction.reason_code
        if isinstance(restriction.reason_code, TaskRestrictionReasonCode)
        else TaskRestrictionReasonCode(str(restriction.reason_code))
    )
    if reason_code in {
        TaskRestrictionReasonCode.ASSIGNMENT_CONCERN_CONFLICT,
        TaskRestrictionReasonCode.PRIOR_CARE_RELATIONSHIP,
    }:
        return AssignmentQueueReason.RELEASED_FOR_REVIEWER_EXPOSURE
    if reason_code == TaskRestrictionReasonCode.COVERAGE_DECISION:
        return AssignmentQueueReason.INSUFFICIENT_EXPERTISE_RELEASED
    return AssignmentQueueReason.MANUAL_EXCLUSION_PENDING


def planner_exclusions_for_case_role(
    session: Session,
    *,
    case: Case,
    task_key: str,
    patient_care_exposure_user_ids: set[UUID] | None = None,
    prior_review_work_user_ids: set[UUID] | None = None,
    active_restriction_user_ids: set[UUID] | None = None,
) -> dict[UUID, AssignmentExclusionPolicy]:
    if patient_care_exposure_user_ids is None:
        patient_care_exposure_user_ids = patient_care_exposure_excluded_user_ids(
            session,
            case=case,
        )
    if prior_review_work_user_ids is None:
        prior_review_work_user_ids = prior_review_work_exposed_user_ids(session, case=case)
    prior_review_work_user_ids = reduced_prior_review_work_user_ids_for_planner(
        session,
        case=case,
        task_key=task_key,
        prior_review_work_user_ids=prior_review_work_user_ids,
    )

    exclusions: dict[UUID, AssignmentExclusionPolicy] = {
        user_id: AssignmentExclusionPolicy(
            user_id=user_id,
            source="patient_care_exposure",
            reason_code="patient_care_exposure",
            queue_reason=AssignmentQueueReason.RELEASED_FOR_REVIEWER_EXPOSURE,
        )
        for user_id in patient_care_exposure_user_ids
    }
    for user_id in prior_review_work_user_ids:
        exclusions.setdefault(
            user_id,
            AssignmentExclusionPolicy(
                user_id=user_id,
                source="prior_review_work",
                reason_code="prior_review_work",
                queue_reason=AssignmentQueueReason.RELEASED_FOR_REVIEWER_EXPOSURE,
            ),
        )
    if active_restriction_user_ids is not None and not active_restriction_user_ids:
        return exclusions
    restrictions = list_task_restrictions(
        session,
        case_uuid=case.id,
        task_key=task_key,
        status=TaskRestrictionStatus.ACTIVE,
    )
    for restriction in restrictions:
        if (
            active_restriction_user_ids is not None
            and restriction.restricted_user_id not in active_restriction_user_ids
        ):
            continue
        exclusions[restriction.restricted_user_id] = AssignmentExclusionPolicy(
            user_id=restriction.restricted_user_id,
            source="task_restriction",
            reason_code=(
                restriction.reason_code.value
                if isinstance(restriction.reason_code, TaskRestrictionReasonCode)
                else str(restriction.reason_code)
            ),
            queue_reason=_queue_reason_for_restriction(restriction),
            restriction_id=restriction.id,
            blocks_unchanged_current_assignment=True,
        )
    return exclusions
