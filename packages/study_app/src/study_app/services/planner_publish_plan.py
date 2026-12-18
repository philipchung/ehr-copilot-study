"""Canonical publish decisions for accepted assignment plans."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from sqlmodel import Session
from study_app.domain_errors import DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    AssignmentQueueReason,
    BlockPlanningAcceptedVersion,
    StudyBlock,
    StudyRole,
    Task,
    TaskStatus,
)
from study_app.services.assignment_exposure import (
    patient_care_exposure_excluded_user_ids,
)
from study_app.services.assignment_resolution import (
    force_release_confirmation_key_for_preserved_artifact,
    force_release_confirmation_key_for_snapshot,
    require_current_secondary_task_ownership,
)
from study_app.services.assignments import _eligible_users
from study_app.services.block_planner_context import BlockPlannerContext
from study_app.services.block_planner_shared import (
    PLANNER_EVALUATOR_ROLES,
    _as_uuid,
    _normalize_planned_assignments_json,
    case_role_slots,
)
from study_app.services.block_planner_validation import (
    PlannerInvariantViolation,
    validate_planned_assignments_invariants,
)
from study_app.services.planner_exclusions import (
    active_prior_review_exposure_override_user_ids,
    planner_exclusions_for_case_role,
    reduced_prior_review_work_user_ids_for_planner,
)
from study_app.services.public_ids import case_public_id, task_identity_fields
from study_app.services.task_restrictions import active_task_restriction_user_ids
from study_app.services.task_state_helpers import task_is_locked_or_submitted
from study_app.services.task_work_evidence import (
    latest_started_preserved_work_artifact,
    prior_review_work_exposed_user_ids,
    task_has_preserved_work,
)

_PENDING_FORCE_RELEASE_CONFIRMATION_KEY = "pending-force-release-confirmation"

PlannerPublishApplyPolicy = Literal[
    "publish",
    "publish_with_confirmation",
    "queue",
    "blocked",
    "unchanged",
]
PlannerPublishPolicyReason = Literal[
    "no_change",
    "planned_assignment",
    "planned_reassign",
    "planned_release",
    "started_work_confirmation_required",
    "task_locked_or_submitted",
    "blocked_by_restriction",
    "blocked_by_reviewer_exposure",
    "blocked_by_ineligible_reviewer",
    "no_planned_assignee",
    "accepted_version_stale",
    "ownership_resolution_failed",
]


@dataclass(frozen=True)
class ResolveUnchangedAction:
    kind: Literal["resolve_unchanged"] = "resolve_unchanged"
    apply_policy: Literal["unchanged"] = "unchanged"
    policy_reason_code: Literal["no_change"] = "no_change"
    requires_confirmation: Literal[False] = False
    will_queue: Literal[False] = False
    will_publish: Literal[False] = False


@dataclass(frozen=True)
class NoopUnchangedAction:
    kind: Literal["noop_unchanged"] = "noop_unchanged"
    apply_policy: Literal["unchanged"] = "unchanged"
    policy_reason_code: Literal["no_change"] = "no_change"
    requires_confirmation: Literal[False] = False
    will_queue: Literal[False] = False
    will_publish: Literal[False] = False


@dataclass(frozen=True)
class PublishAssignmentAction:
    policy_reason_code: Literal[
        "planned_assignment",
        "planned_reassign",
        "planned_release",
    ]
    kind: Literal["publish_assignment"] = "publish_assignment"
    apply_policy: Literal["publish"] = "publish"
    requires_confirmation: Literal[False] = False
    will_queue: Literal[False] = False
    will_publish: Literal[True] = True


@dataclass(frozen=True)
class ConfirmablePublishAssignmentAction:
    kind: Literal["confirmable_publish_assignment"] = "confirmable_publish_assignment"
    apply_policy: Literal["publish_with_confirmation"] = "publish_with_confirmation"
    policy_reason_code: Literal["started_work_confirmation_required"] = (
        "started_work_confirmation_required"
    )
    requires_confirmation: Literal[True] = True
    will_queue: Literal[True] = True
    will_publish: Literal[False] = False


@dataclass(frozen=True)
class ConfirmableQueueAssignmentAction:
    policy_reason_code: Literal[
        "blocked_by_restriction",
        "blocked_by_reviewer_exposure",
        "blocked_by_ineligible_reviewer",
    ]
    kind: Literal["queue_assignment"] = "queue_assignment"
    apply_policy: Literal["publish_with_confirmation"] = "publish_with_confirmation"
    requires_confirmation: Literal[True] = True
    will_queue: Literal[True] = True
    will_publish: Literal[False] = False


@dataclass(frozen=True)
class ReleaseToQueueAction:
    kind: Literal["release_to_queue"] = "release_to_queue"
    apply_policy: Literal["publish"] = "publish"
    policy_reason_code: Literal["planned_release"] = "planned_release"
    requires_confirmation: Literal[False] = False
    will_queue: Literal[True] = True
    will_publish: Literal[True] = True


@dataclass(frozen=True)
class QueueAssignmentAction:
    policy_reason_code: Literal[
        "blocked_by_restriction",
        "blocked_by_reviewer_exposure",
        "blocked_by_ineligible_reviewer",
        "no_planned_assignee",
    ]
    kind: Literal["queue_assignment"] = "queue_assignment"
    apply_policy: Literal["queue"] = "queue"
    requires_confirmation: Literal[False] = False
    will_queue: Literal[True] = True
    will_publish: Literal[False] = False


@dataclass(frozen=True)
class BlockPublishAction:
    policy_reason_code: Literal[
        "task_locked_or_submitted",
        "ownership_resolution_failed",
    ] = "task_locked_or_submitted"
    kind: Literal["block_publish"] = "block_publish"
    apply_policy: Literal["blocked"] = "blocked"
    requires_confirmation: Literal[False] = False
    will_queue: Literal[False] = False
    will_publish: Literal[False] = False


PlannerPublishAction = (
    ResolveUnchangedAction
    | NoopUnchangedAction
    | PublishAssignmentAction
    | ConfirmablePublishAssignmentAction
    | ConfirmableQueueAssignmentAction
    | ReleaseToQueueAction
    | QueueAssignmentAction
    | BlockPublishAction
)


@dataclass(frozen=True)
class PlannerPublishDisplayRow:
    case_id: str | None = None
    case_display_name: str | None = None
    current_assignee_display_name: str | None = None
    planned_assignee_display_name: str | None = None


@dataclass(frozen=True)
class PlannerPublishLiveVersion:
    id: UUID
    version_number: int | None = None


@dataclass(frozen=True)
class PlannerPublishRowSubject:
    case: Any
    case_id: str
    case_uuid: UUID
    case_display_name: str
    role: StudyRole
    task_key: str


@dataclass(frozen=True)
class PlannerPublishTaskState:
    task: Task | None
    active_assignment: AssignmentDecision | None
    task_id: str | None
    task_uuid: UUID | None
    ownership_resolution_failed: bool = False
    ownership_resolution_issue: str | None = None


@dataclass(frozen=True)
class PlannerPublishAssignmentDelta:
    current_assignee_user_id: UUID | None
    current_assignee_display_name: str | None
    planned_assignee_user_id: UUID | None
    planned_assignee_display_name: str | None
    change_type: str
    force_release_required: bool
    force_release_confirmation_key: str | None = None


@dataclass(frozen=True)
class PlannerPublishReviewerConstraints:
    reviewer_restriction_blocked: bool = False
    reviewer_exposure_blocked: bool = False
    reviewer_ineligible: bool = False
    is_unassignable: bool = False
    prior_review_exposure_override_applies: bool = False


@dataclass(frozen=True)
class PlannerPublishQueueDisposition:
    queue_reason: AssignmentQueueReason | None = None
    queue_metadata: dict[str, Any] = field(default_factory=dict)
    release_active_assignment_for_queue: bool = False
    update_task_for_queue: bool = True


@dataclass(frozen=True)
class PlannerPublishRowDecision:
    subject: PlannerPublishRowSubject
    task_state: PlannerPublishTaskState
    assignment: PlannerPublishAssignmentDelta
    constraints: PlannerPublishReviewerConstraints
    queue: PlannerPublishQueueDisposition
    action: PlannerPublishAction

    @property
    def apply_policy(self) -> PlannerPublishApplyPolicy:
        return self.action.apply_policy

    @property
    def policy_reason_code(self) -> PlannerPublishPolicyReason:
        return self.action.policy_reason_code

    @property
    def requires_confirmation(self) -> bool:
        return self.action.requires_confirmation

    @property
    def will_queue(self) -> bool:
        return self.action.will_queue

    @property
    def will_publish(self) -> bool:
        return self.action.will_publish


@dataclass(frozen=True)
class PlannerPublishPlan:
    rows: list[PlannerPublishRowDecision]
    planner_invariant_violations: list[PlannerInvariantViolation]
    accepted_version_is_stale: bool
    accepted_version_has_current_scoring_weights: bool
    live_version: Any | None = None

    @property
    def impact_rows(self) -> list[PlannerPublishRowDecision]:
        return self.rows


def _blocked_policy_reason(
    *,
    restriction_blocked: bool,
) -> Literal["blocked_by_restriction", "blocked_by_reviewer_exposure"]:
    if restriction_blocked:
        return "blocked_by_restriction"
    return "blocked_by_reviewer_exposure"


def _explicit_assignment_exposure_excluded_user_ids(
    session: Session,
    *,
    case,
    task_key: str,
    prior_review_work_user_ids: set[UUID] | None = None,
) -> set[UUID]:
    prior_review_user_ids = reduced_prior_review_work_user_ids_for_planner(
        session,
        case=case,
        task_key=task_key,
        prior_review_work_user_ids=prior_review_work_user_ids,
    )
    return (
        patient_care_exposure_excluded_user_ids(
            session,
            case=case,
        )
        | prior_review_user_ids
    )


def _publish_change_requires_force_release_confirmation(
    *,
    session: Session | None = None,
    task: Task | None,
    current_assignee_user_id: UUID | None,
    planned_assignee_user_id: UUID | None,
) -> bool:
    if planned_assignee_user_id is None:
        return False
    if current_assignee_user_id == planned_assignee_user_id:
        return False
    return task_has_preserved_work(session, task=task)


def _invalid_queue_release_requires_force_release_confirmation(
    *,
    session: Session | None = None,
    task: Task | None,
    release_active_assignment_for_queue: bool,
    reviewer_restriction_blocked: bool,
    reviewer_exposure_blocked: bool,
    reviewer_ineligible: bool,
) -> bool:
    if not release_active_assignment_for_queue:
        return False
    if not (reviewer_restriction_blocked or reviewer_exposure_blocked or reviewer_ineligible):
        return False
    return task_has_preserved_work(session, task=task)


def _eligible_reviewer_user_ids_by_role(
    session: Session, *, roles: set[StudyRole] | None = None
) -> dict[StudyRole, set[UUID]]:
    target_roles = roles if roles is not None else set(PLANNER_EVALUATOR_ROLES)
    return {
        role: {user.id for user in _eligible_users(session, role, excluded_user_ids=set())}
        for role in target_roles
    }


def _planner_publish_action(
    *,
    session: Session,
    task: Task | None,
    task_id: str | None,
    current_user_id: UUID | None,
    planned_user_id: UUID | None,
    change_type: str,
    is_unassignable: bool,
    reviewer_restriction_blocked: bool,
    reviewer_exposure_blocked: bool,
    reviewer_ineligible: bool,
    live_version_exists: bool,
    ownership_resolution_failed: bool,
    force_release_confirmation_key: str | None,
    release_active_assignment_for_queue: bool,
) -> tuple[bool, PlannerPublishAction]:
    locked_or_submitted = task_is_locked_or_submitted(task)
    invalid_policy_reason: (
        Literal[
            "blocked_by_restriction",
            "blocked_by_reviewer_exposure",
            "blocked_by_ineligible_reviewer",
        ]
        | None
    ) = None
    if reviewer_restriction_blocked:
        invalid_policy_reason = _blocked_policy_reason(restriction_blocked=True)
    elif reviewer_ineligible:
        invalid_policy_reason = "blocked_by_ineligible_reviewer"
    elif reviewer_exposure_blocked:
        invalid_policy_reason = _blocked_policy_reason(restriction_blocked=False)
    invalid_queue_release_force_release_required = (
        task_id is not None
        and _invalid_queue_release_requires_force_release_confirmation(
            task=task,
            session=session,
            release_active_assignment_for_queue=release_active_assignment_for_queue,
            reviewer_restriction_blocked=reviewer_restriction_blocked,
            reviewer_exposure_blocked=reviewer_exposure_blocked,
            reviewer_ineligible=reviewer_ineligible,
        )
    )
    publish_change_force_release_required = (
        task_id is not None
        and invalid_policy_reason is None
        and _publish_change_requires_force_release_confirmation(
            task=task,
            session=session,
            current_assignee_user_id=current_user_id,
            planned_assignee_user_id=planned_user_id,
        )
    )
    force_release_required = (
        publish_change_force_release_required or invalid_queue_release_force_release_required
    )
    queue_for_missing_planned_assignee = planned_user_id is None and (
        change_type != "unchanged" or (is_unassignable and not live_version_exists)
    )
    action: PlannerPublishAction
    if ownership_resolution_failed:
        action = BlockPublishAction(policy_reason_code="ownership_resolution_failed")
    elif invalid_policy_reason is not None and invalid_queue_release_force_release_required:
        if force_release_confirmation_key is None:
            action = BlockPublishAction(policy_reason_code="ownership_resolution_failed")
        else:
            action = ConfirmableQueueAssignmentAction(policy_reason_code=invalid_policy_reason)
    elif invalid_policy_reason is not None:
        action = QueueAssignmentAction(policy_reason_code=invalid_policy_reason)
    elif force_release_required and force_release_confirmation_key is None:
        action = BlockPublishAction(policy_reason_code="ownership_resolution_failed")
    elif force_release_required:
        action = ConfirmablePublishAssignmentAction()
    elif queue_for_missing_planned_assignee:
        if change_type == "release":
            action = ReleaseToQueueAction()
        else:
            action = QueueAssignmentAction(policy_reason_code="no_planned_assignee")
    elif change_type == "unchanged":
        if current_user_id is None and planned_user_id is None:
            action = NoopUnchangedAction()
        else:
            action = ResolveUnchangedAction()
    else:
        action = PublishAssignmentAction(
            policy_reason_code=(
                "planned_reassign" if change_type == "reassign" else "planned_assignment"
            )
        )
    if locked_or_submitted and action.kind not in {"noop_unchanged", "resolve_unchanged"}:
        action = BlockPublishAction()
    return force_release_required, action


def _current_assignee_user_id_for_publish(
    *,
    task: Task | None,
    active_assignment: AssignmentDecision | None,
) -> UUID | None:
    if task is not None and task.status != TaskStatus.TASK_NEEDS_REASSIGNMENT:
        return (
            task.assignee_user_id
            if task.assignee_user_id is not None
            else active_assignment.assigned_user_id
            if active_assignment is not None
            else None
        )
    if task is None and active_assignment is not None:
        return active_assignment.assigned_user_id
    return None


def _display_name_for_user(context: BlockPlannerContext, user_id: UUID | None) -> str | None:
    if user_id is None:
        return None
    user = context.user_by_id.get(user_id)
    if user is None:
        return None
    return getattr(user, "display_name", None) or getattr(user, "username", None)


def _change_type(
    *,
    current_user_id: UUID | None,
    planned_user_id: UUID | None,
) -> str:
    if current_user_id == planned_user_id:
        return "unchanged"
    if current_user_id is None and planned_user_id is not None:
        return "assign"
    if current_user_id is not None and planned_user_id is None:
        return "release"
    return "reassign"


def _preserved_force_release_confirmation_key(
    session: Session,
    *,
    task: Task,
) -> str | None:
    preserved_artifact = latest_started_preserved_work_artifact(
        session,
        task=task,
    )
    if preserved_artifact is None:
        return None
    return force_release_confirmation_key_for_preserved_artifact(
        task=task,
        artifact=preserved_artifact,
    )


def _strict_live_ownership_resolution_for_publish(
    session: Session,
    *,
    task: Task | None,
    context_active_assignment: AssignmentDecision | None,
) -> tuple[AssignmentDecision | None, str | None, bool, str | None]:
    if task is None:
        return (
            context_active_assignment,
            None,
            True,
            "Active assignment task could not be resolved.",
        )
    try:
        ownership_snapshot = require_current_secondary_task_ownership(
            session,
            task=task,
            for_update=False,
        )
    except DomainInvariantError as exc:
        return context_active_assignment, None, True, str(exc)
    if context_active_assignment is not None and (
        ownership_snapshot.assignment is None
        or ownership_snapshot.assignment.id != context_active_assignment.id
    ):
        return (
            context_active_assignment,
            None,
            True,
            "Strict task ownership does not match active assignment context.",
        )
    return (
        ownership_snapshot.assignment,
        force_release_confirmation_key_for_snapshot(ownership_snapshot),
        False,
        None,
    )


def _task_has_current_live_ownership_pointer(task: Task | None) -> bool:
    return task is not None and (
        getattr(task, "current_assignment_decision_id", None) is not None
        or getattr(task, "current_work_artifact_id", None) is not None
    )


def _publish_action_requires_strict_live_ownership(
    action: PlannerPublishAction,
    *,
    has_current_live_ownership: bool,
    release_active_assignment_for_queue: bool,
) -> bool:
    if not has_current_live_ownership:
        return False
    if action.kind in {"publish_assignment", "confirmable_publish_assignment"}:
        return True
    return (
        action.kind in {"queue_assignment", "release_to_queue"}
        and release_active_assignment_for_queue
    )


def _planner_publish_plan_row(
    *,
    session: Session,
    case,
    case_id: str,
    case_display_name: str,
    role: StudyRole,
    task_key: str,
    task: Task | None,
    active_assignment: AssignmentDecision | None,
    task_id: str | None,
    task_uuid: UUID | None,
    current_user_id: UUID | None,
    current_display_name: str | None,
    planned_user_id: UUID | None,
    planned_display_name: str | None,
    change_type: str,
    is_unassignable: bool,
    reviewer_restriction_blocked: bool,
    reviewer_exposure_blocked: bool,
    reviewer_ineligible: bool,
    queue_reason: AssignmentQueueReason | None,
    live_version_exists: bool,
    ownership_resolution_failed: bool = False,
    ownership_resolution_issue: str | None = None,
    force_release_confirmation_key: str | None = None,
    queue_metadata: dict[str, Any] | None = None,
    release_active_assignment_for_queue: bool = False,
    update_task_for_queue: bool = True,
    prior_review_exposure_override_applies: bool = False,
) -> PlannerPublishRowDecision:
    force_release_required, action = _planner_publish_action(
        session=session,
        task=task,
        task_id=task_id,
        current_user_id=current_user_id,
        planned_user_id=planned_user_id,
        change_type=change_type,
        is_unassignable=is_unassignable,
        reviewer_restriction_blocked=reviewer_restriction_blocked,
        reviewer_exposure_blocked=reviewer_exposure_blocked,
        reviewer_ineligible=reviewer_ineligible,
        live_version_exists=live_version_exists,
        ownership_resolution_failed=ownership_resolution_failed,
        force_release_confirmation_key=force_release_confirmation_key,
        release_active_assignment_for_queue=release_active_assignment_for_queue,
    )
    if (
        action.policy_reason_code == "ownership_resolution_failed"
        and force_release_required
        and force_release_confirmation_key is None
        and ownership_resolution_issue is None
    ):
        ownership_resolution_issue = "Force-release confirmation key could not be resolved."
    if action.kind == "queue_assignment" and queue_reason is None:
        if action.policy_reason_code == "no_planned_assignee":
            queue_reason = AssignmentQueueReason.AUTO_PUBLISH_UNASSIGNED
        elif action.policy_reason_code == "blocked_by_ineligible_reviewer":
            queue_reason = AssignmentQueueReason.INELIGIBLE_REVIEWER
        elif action.policy_reason_code == "blocked_by_reviewer_exposure":
            queue_reason = AssignmentQueueReason.RELEASED_FOR_REVIEWER_EXPOSURE
        elif action.policy_reason_code == "blocked_by_restriction":
            queue_reason = AssignmentQueueReason.MANUAL_EXCLUSION_PENDING
    return PlannerPublishRowDecision(
        subject=PlannerPublishRowSubject(
            case=case,
            case_id=case_id,
            case_uuid=case.id,
            case_display_name=case_display_name,
            role=role,
            task_key=task_key,
        ),
        task_state=PlannerPublishTaskState(
            task=task,
            active_assignment=active_assignment,
            task_id=task_id,
            task_uuid=task_uuid,
            ownership_resolution_failed=ownership_resolution_failed,
            ownership_resolution_issue=ownership_resolution_issue,
        ),
        assignment=PlannerPublishAssignmentDelta(
            current_assignee_user_id=current_user_id,
            current_assignee_display_name=current_display_name,
            planned_assignee_user_id=planned_user_id,
            planned_assignee_display_name=planned_display_name,
            change_type=change_type,
            force_release_required=force_release_required,
            force_release_confirmation_key=(
                force_release_confirmation_key if force_release_required else None
            ),
        ),
        constraints=PlannerPublishReviewerConstraints(
            reviewer_restriction_blocked=reviewer_restriction_blocked,
            reviewer_exposure_blocked=reviewer_exposure_blocked,
            reviewer_ineligible=reviewer_ineligible,
            is_unassignable=is_unassignable,
            prior_review_exposure_override_applies=(prior_review_exposure_override_applies),
        ),
        queue=PlannerPublishQueueDisposition(
            queue_reason=queue_reason,
            queue_metadata=queue_metadata or {},
            release_active_assignment_for_queue=release_active_assignment_for_queue,
            update_task_for_queue=update_task_for_queue,
        ),
        action=action,
    )


def build_planner_publish_plan(
    session: Session,
    *,
    block: StudyBlock,
    accepted_version: BlockPlanningAcceptedVersion,
    context: BlockPlannerContext,
    display_rows: Mapping[tuple[UUID, str], PlannerPublishDisplayRow] | None = None,
    live_version: Any | None = None,
    accepted_version_is_stale: bool = False,
    accepted_version_has_current_scoring_weights: bool = True,
) -> PlannerPublishPlan:
    _ = block
    planned_assignments = _normalize_planned_assignments_json(
        accepted_version.planned_assignments_json
    )
    planner_invariant_violations = validate_planned_assignments_invariants(
        context=context,
        planned_assignments_json=accepted_version.planned_assignments_json,
    )
    planned_roles = {
        slot.role
        for case in context.cases
        for slot in case_role_slots(case)
        if _as_uuid(planned_assignments.get(str(case.id), {}).get(slot.task_key)) is not None
    }
    eligible_user_ids_by_role = _eligible_reviewer_user_ids_by_role(
        session,
        roles=planned_roles,
    )
    resolved_display_rows = display_rows or {}
    resolved_live_version = live_version
    live_version_exists = resolved_live_version is not None
    rows: list[PlannerPublishRowDecision] = []

    for case in context.cases:
        for slot in case_role_slots(case):
            role = slot.role
            if role not in set(PLANNER_EVALUATOR_ROLES):
                continue
            task_key = slot.task_key
            task = context.tasks_by_case_role.get((case.id, role.value))
            active_assignment = context.active_assignments.get((case.id, role.value))
            context_active_assignment = active_assignment
            ownership_resolution_failed = False
            ownership_resolution_issue: str | None = None
            force_release_confirmation_key: str | None = None
            planned_user_id = _as_uuid(planned_assignments.get(str(case.id), {}).get(task_key))
            current_user_id = _current_assignee_user_id_for_publish(
                task=task,
                active_assignment=active_assignment,
            )
            try:
                task_identity = (
                    task_identity_fields(session, case=case, task=task)
                    if task is not None
                    else None
                )
            except AttributeError:
                task_identity = None
            task_id = task_identity["task_id"] if task_identity is not None else None
            task_uuid = getattr(task, "id", None) if task is not None else None
            change_type = _change_type(
                current_user_id=current_user_id,
                planned_user_id=planned_user_id,
            )
            if planned_user_id is None:
                planner_exclusions = {}
                explicit_assignment_exposure_excluded_user_ids: set[UUID] = set()
                prior_review_exposure_override_applies = False
            else:
                raw_prior_review_user_ids = prior_review_work_exposed_user_ids(
                    session,
                    case=case,
                )
                explicit_assignment_exposure_excluded_user_ids = (
                    _explicit_assignment_exposure_excluded_user_ids(
                        session,
                        case=case,
                        task_key=task_key,
                        prior_review_work_user_ids=raw_prior_review_user_ids,
                    )
                )
                patient_care_user_ids = patient_care_exposure_excluded_user_ids(
                    session,
                    case=case,
                )
                prior_review_override_user_ids = active_prior_review_exposure_override_user_ids(
                    session,
                    case=case,
                    task_key=task_key,
                )
                prior_review_exposure_override_applies = (
                    planned_user_id in raw_prior_review_user_ids
                    and planned_user_id in prior_review_override_user_ids
                )
                prior_review_user_ids = reduced_prior_review_work_user_ids_for_planner(
                    session,
                    case=case,
                    task_key=task_key,
                    prior_review_work_user_ids=raw_prior_review_user_ids,
                )
                active_restriction_user_ids = active_task_restriction_user_ids(
                    session,
                    case=case,
                    task_key=task_key,
                )
                planner_exclusions = planner_exclusions_for_case_role(
                    session,
                    case=case,
                    task_key=task_key,
                    patient_care_exposure_user_ids=patient_care_user_ids,
                    prior_review_work_user_ids=prior_review_user_ids,
                    active_restriction_user_ids=active_restriction_user_ids,
                )
            exclusion = (
                planner_exclusions.get(planned_user_id) if planned_user_id is not None else None
            )
            reviewer_blocked = (
                planned_user_id is not None
                and exclusion is not None
                and exclusion.blocks_assignment(current_user_id=current_user_id)
            )
            reviewer_restriction_blocked = bool(
                reviewer_blocked
                and exclusion is not None
                and exclusion.source == "task_restriction"
            )
            reviewer_exposure_blocked = bool(
                (
                    reviewer_blocked
                    and exclusion is not None
                    and exclusion.source != "task_restriction"
                )
                or (
                    planned_user_id is not None
                    and planned_user_id in explicit_assignment_exposure_excluded_user_ids
                    and change_type != "unchanged"
                )
            )
            reviewer_ineligible = (
                planned_user_id is not None
                and planned_user_id not in eligible_user_ids_by_role.get(role, set())
            )
            queue_reason = exclusion.queue_reason if reviewer_blocked and exclusion else None
            queue_metadata = exclusion.queue_metadata() if reviewer_blocked and exclusion else {}
            if reviewer_exposure_blocked and queue_reason is None and planned_user_id is not None:
                queue_reason = AssignmentQueueReason.RELEASED_FOR_REVIEWER_EXPOSURE
                queue_metadata = {"planned_user_id": str(planned_user_id)}
            if reviewer_ineligible and not reviewer_blocked:
                queue_reason = AssignmentQueueReason.INELIGIBLE_REVIEWER
                queue_metadata = {"planned_user_id": str(planned_user_id)}
            elif planned_user_id is None:
                queue_reason = AssignmentQueueReason.AUTO_PUBLISH_UNASSIGNED
            has_current_live_ownership = (
                active_assignment is not None or _task_has_current_live_ownership_pointer(task)
            )
            release_active_assignment_for_queue = (
                has_current_live_ownership
                if planned_user_id is None
                else has_current_live_ownership and current_user_id == planned_user_id
            )
            update_task_for_queue = (
                True if planned_user_id is None else current_user_id == planned_user_id
            )
            force_release_required = task_id is not None and (
                _publish_change_requires_force_release_confirmation(
                    task=task,
                    session=session,
                    current_assignee_user_id=current_user_id,
                    planned_assignee_user_id=planned_user_id,
                )
                or _invalid_queue_release_requires_force_release_confirmation(
                    task=task,
                    session=session,
                    release_active_assignment_for_queue=(release_active_assignment_for_queue),
                    reviewer_restriction_blocked=reviewer_restriction_blocked,
                    reviewer_exposure_blocked=reviewer_exposure_blocked,
                    reviewer_ineligible=reviewer_ineligible,
                )
            )
            provisional_confirmation_key = (
                _PENDING_FORCE_RELEASE_CONFIRMATION_KEY if force_release_required else None
            )
            _, provisional_action = _planner_publish_action(
                session=session,
                task=task,
                task_id=task_id,
                current_user_id=current_user_id,
                planned_user_id=planned_user_id,
                change_type=change_type,
                is_unassignable=planned_user_id is None,
                reviewer_restriction_blocked=reviewer_restriction_blocked,
                reviewer_exposure_blocked=reviewer_exposure_blocked,
                reviewer_ineligible=reviewer_ineligible,
                live_version_exists=live_version_exists,
                ownership_resolution_failed=False,
                force_release_confirmation_key=provisional_confirmation_key,
                release_active_assignment_for_queue=release_active_assignment_for_queue,
            )
            if _publish_action_requires_strict_live_ownership(
                provisional_action,
                has_current_live_ownership=has_current_live_ownership,
                release_active_assignment_for_queue=release_active_assignment_for_queue,
            ):
                (
                    active_assignment,
                    force_release_confirmation_key,
                    ownership_resolution_failed,
                    ownership_resolution_issue,
                ) = _strict_live_ownership_resolution_for_publish(
                    session,
                    task=task,
                    context_active_assignment=context_active_assignment,
                )
                if not ownership_resolution_failed:
                    current_user_id = _current_assignee_user_id_for_publish(
                        task=task,
                        active_assignment=active_assignment,
                    )
                    change_type = _change_type(
                        current_user_id=current_user_id,
                        planned_user_id=planned_user_id,
                    )
                    has_current_live_ownership = (
                        active_assignment is not None
                        or _task_has_current_live_ownership_pointer(task)
                    )
                    release_active_assignment_for_queue = (
                        has_current_live_ownership
                        if planned_user_id is None
                        else has_current_live_ownership and current_user_id == planned_user_id
                    )
                    update_task_for_queue = (
                        True if planned_user_id is None else current_user_id == planned_user_id
                    )
            elif force_release_required and task is not None:
                force_release_confirmation_key = _preserved_force_release_confirmation_key(
                    session,
                    task=task,
                )

            display_row = resolved_display_rows.get(
                (case.id, role.value), PlannerPublishDisplayRow()
            )
            rows.append(
                _planner_publish_plan_row(
                    session=session,
                    case=case,
                    case_id=display_row.case_id or case_public_id(case),
                    case_display_name=display_row.case_display_name or case_public_id(case),
                    role=role,
                    task_key=task_key,
                    task=task,
                    active_assignment=active_assignment,
                    task_id=task_id,
                    task_uuid=task_uuid,
                    current_user_id=current_user_id,
                    current_display_name=(
                        display_row.current_assignee_display_name
                        or _display_name_for_user(context, current_user_id)
                    ),
                    planned_user_id=planned_user_id,
                    planned_display_name=(
                        display_row.planned_assignee_display_name
                        or _display_name_for_user(context, planned_user_id)
                    ),
                    change_type=change_type,
                    is_unassignable=planned_user_id is None,
                    reviewer_restriction_blocked=reviewer_restriction_blocked,
                    reviewer_exposure_blocked=reviewer_exposure_blocked,
                    reviewer_ineligible=reviewer_ineligible,
                    prior_review_exposure_override_applies=(prior_review_exposure_override_applies),
                    queue_reason=queue_reason,
                    live_version_exists=live_version_exists,
                    ownership_resolution_failed=ownership_resolution_failed,
                    ownership_resolution_issue=ownership_resolution_issue,
                    force_release_confirmation_key=force_release_confirmation_key,
                    queue_metadata=queue_metadata,
                    release_active_assignment_for_queue=release_active_assignment_for_queue,
                    update_task_for_queue=update_task_for_queue,
                )
            )
    return PlannerPublishPlan(
        rows=rows,
        planner_invariant_violations=planner_invariant_violations,
        accepted_version_is_stale=accepted_version_is_stale,
        accepted_version_has_current_scoring_weights=accepted_version_has_current_scoring_weights,
        live_version=resolved_live_version,
    )
