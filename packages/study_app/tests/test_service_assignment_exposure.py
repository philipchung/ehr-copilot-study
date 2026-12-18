# ruff: noqa: I001,F401

from collections import Counter
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from fastapi import HTTPException
import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from study_app.constants import DEFAULT_BLOCK_CLOSE_GRACE_MINUTES
from study_app.domain_errors import DomainConflictError, DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    AssignmentOwnershipEndReason,
    AssignmentQueueItem,
    AssignmentQueueReason,
    AssignmentQueueStatus,
    BlockPlanningAcceptedVersion,
    BlockStatus,
    Case,
    CaseClassification,
    CaseStatus,
    RaterService,
    ReviewerAssignmentConcernKind,
    ReviewerAssignmentConcernStatus,
    ReviewerEligibilityStatus,
    RuntimeSettings,
    StudyBlock,
    StudyRole,
    Task,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TaskStatus,
    TaskRestrictionReasonCode,
    TaskStep,
    User,
)
from study_app.routes import cases as cases_route
from study_app.routes._helpers import run_domain_action
from study_app.services import workflow_common
from study_app.services.assignment_queue import (
    resolve_assignment_queue_items,
    upsert_assignment_queue_item,
)
from study_app.schemas_admin import AssignmentPreviewResponse, AssignmentPreviewTaskRow
from study_app.schemas_operations import AnesAIntakeControlUpdateRequest, BlockCreateOrUpdateRequest
from study_app.services.assignments import (
    _planner_dyad_counts,
    _planner_specialty_counts,
    _planner_workload_counts,
    assignment_counts_toward_planner_exposure,
)
from study_app.services import assignment_queue as assignment_queue_service
from study_app.services import admin_case_explorer_policy
from study_app.services import assignment_integrity as assignment_integrity_service
from study_app.services import task_ownership as task_ownership_service
from study_app.services import (
    reviewer_assignment_concern_transitions as assignment_concern_transitions_service,
)
from study_app.services.assignment_integrity import repair_duplicate_active_assignment_decisions
from study_app.services.assignment_resolution import (
    TaskOwnershipSnapshot,
    force_release_confirmation_key_for_snapshot,
)
from study_app.services.admin_case_explorer_policy import (
    anes_a_stage,
    build_admin_case_explorer_summary,
    evaluator_stage,
)
from study_app.services.block_planner_publish import (
    _build_publish_preview,
    _publish_change_requires_force_release_confirmation,
    publish_accepted_version,
    publish_accepted_version_result as publish_accepted_version_with_result,
)
from study_app.services.block_planner_shared import (
    block_planner_mutation_lock_key,
    case_role_slot,
    case_role_slots,
    mutable_task_keys_for_case,
    _planner_inputs_exclusions_json,
    _planner_inputs_from_restriction_exclusions_json,
    _stored_restriction_exclusions_json,
)
from study_app.services.block_planner_validation import (
    PLANNER_ANES_A_CONFLICT_CODE,
    PLANNER_DUPLICATE_ACTIVE_ASSIGNMENT_CODE,
    PLANNER_DUPLICATE_REVIEWER_CODE,
    PLANNER_NON_APPLICABLE_CODE,
    validate_planned_assignments_invariants,
)
from study_app.services import block_planner_candidates as block_planner_candidates_service
from study_app.services.block_planner_candidates import _current_assignee_user_id
from study_app.services.block_planner_context import (
    BlockPlannerContext,
    _mutable_task_keys_for_case,
)
from study_app.services import blocks as blocks_service
from study_app.services.admin import blocks as admin_blocks_service
from study_app.services import intake_lifecycle_lock as intake_lifecycle_lock_service
from study_app.services.blocks import _ensure_block_for_window
from study_app.services.block_planner_engine import (
    PlannerPreparedCase,
    choose_planned_assignments,
)
from study_app.services.block_planner_state import (
    BlockPlannerState,
    accepted_version_has_current_scoring_weights,
    accepted_version_is_stale,
    build_accepted_version_summary,
    build_draft_summary_from_plan,
)
from study_app.services import block_planner as block_planner_service
from study_app.services.transitions.planner_publish_ownership import (
    release_planner_assignment_to_queue,
)
from study_app.services.assignment_exposure import (
    patient_care_exposure_excluded_user_ids,
)
from study_app.services.planner_exclusions import planner_exclusions_for_case_role
from study_app.services.planner_publish_plan import (
    PlannerPublishLiveVersion,
    build_planner_publish_plan,
)
from study_app.services.runtime_settings import (
    DEFAULT_RUNTIME_SETTINGS_ID,
    get_or_create_runtime_settings,
    get_or_create_runtime_settings_for_update,
)
from study_app.services.secondary_workflow_lifecycle import SecondaryRoleSlotKey
from study_app.services.task_work_evidence import prior_review_work_exposed_user_ids


class _FakeExecResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows

    def one(self):
        return self._rows[0] if self._rows else None

    def first(self):
        return self._rows[0] if self._rows else None


class _SequencedExecSession:
    def __init__(self, results):
        self._results = list(results)

    def exec(self, statement):
        del statement
        return _FakeExecResult(self._results.pop(0))


class _FakePlannerCounterSession:
    def __init__(self, *, assignments, cases):
        self._assignments = assignments
        self._cases = cases

    def exec(self, statement):
        del statement
        return _FakeExecResult(self._assignments)

    def get(self, model, row_id):
        del model
        return self._cases.get(row_id)


class _FakeAssignmentIntegritySession:
    def __init__(self, *, assignments, tasks):
        self._assignments = assignments
        self._tasks = tasks
        self._exec_calls = 0
        self.added = []

    def exec(self, statement):
        del statement
        self._exec_calls += 1
        if self._exec_calls == 1:
            return _FakeExecResult(self._assignments)
        return _FakeExecResult(self._tasks)

    def add(self, row):
        self.added.append(row)

    def flush(self):
        return None


def test_assignment_exposure_splits_operational_review_work_from_patient_care_exposure() -> None:
    case_id = uuid4()
    reviewer_id = uuid4()
    artifact_id = uuid4()
    assignment = SimpleNamespace(
        assigned_user_id=reviewer_id,
        task_id=None,
        task_work_artifact_id=artifact_id,
        reviewer_eligibility_status=ReviewerEligibilityStatus.PENDING,
        released_at=datetime(2030, 3, 20, 12, 5, tzinfo=UTC),
    )
    artifact = SimpleNamespace(
        id=artifact_id,
        started_at=datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
        opened_at=None,
        plan_completed_at=None,
        questionnaire_started_at=None,
        submitted_at=None,
        locked_at=None,
    )
    case = SimpleNamespace(id=case_id, anes_a_user_id=uuid4())

    patient_care_ids = patient_care_exposure_excluded_user_ids(
        _SequencedExecSession([[], [assignment], []]),
        case=case,
    )
    prior_review_ids = prior_review_work_exposed_user_ids(
        _SequencedExecSession([[], [artifact], [assignment]]),
        case=case,
    )

    assert reviewer_id not in patient_care_ids
    assert reviewer_id in prior_review_ids


def test_resolved_prior_care_history_does_not_hard_exclude_reviewer() -> None:
    reviewer_id = uuid4()
    assignment = SimpleNamespace(
        assigned_user_id=reviewer_id,
        reviewer_eligibility_status=ReviewerEligibilityStatus.DECLINED_PRIOR_CARE,
    )
    concern = SimpleNamespace(
        reviewer_user_id=reviewer_id,
        kind=ReviewerAssignmentConcernKind.PRIOR_CARE_CONFLICT,
        status=ReviewerAssignmentConcernStatus.REVIEWER_CONFIRMED_CONCERN,
    )
    case = SimpleNamespace(id=uuid4(), anes_a_user_id=uuid4())

    patient_care_ids = patient_care_exposure_excluded_user_ids(
        _SequencedExecSession([[], [assignment], [concern]]),
        case=case,
    )

    assert reviewer_id not in patient_care_ids


def test_prior_review_work_exposes_draft_only_artifact() -> None:
    case_id = uuid4()
    reviewer_id = uuid4()
    artifact_id = uuid4()
    assignment = SimpleNamespace(
        assigned_user_id=reviewer_id,
        task_id=None,
        task_work_artifact_id=artifact_id,
    )
    artifact = SimpleNamespace(
        id=artifact_id,
        started_at=None,
        opened_at=None,
        plan_completed_at=None,
        questionnaire_started_at=None,
        submitted_at=None,
        locked_at=None,
        draft_version=1,
        task_step=TaskStep.TASK_STARTED,
        status=TaskWorkArtifactStatus.RELEASED,
    )

    exposed_ids = prior_review_work_exposed_user_ids(
        _SequencedExecSession([[], [artifact], [assignment]]),
        case=SimpleNamespace(id=case_id),
    )

    assert exposed_ids == {reviewer_id}


def test_prior_review_work_exposes_started_artifact_owner() -> None:
    case_id = uuid4()
    reviewer_id = uuid4()
    artifact = SimpleNamespace(
        id=uuid4(),
        task_id=uuid4(),
        owner_user_id=reviewer_id,
        started_at=datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
        opened_at=None,
        plan_completed_at=None,
        questionnaire_started_at=None,
        submitted_at=None,
        locked_at=None,
        draft_version=0,
        task_step=TaskStep.TASK_STARTED,
        status=TaskWorkArtifactStatus.ACTIVE,
    )

    exposed_ids = prior_review_work_exposed_user_ids(
        _SequencedExecSession([[], [artifact], []]),
        case=SimpleNamespace(id=case_id),
    )

    assert exposed_ids == {reviewer_id}


def test_prior_review_work_ignores_stale_task_projection_for_linked_unstarted_artifact() -> None:
    case_id = uuid4()
    task_id = uuid4()
    reviewer_id = uuid4()
    artifact_id = uuid4()
    task = SimpleNamespace(
        id=task_id,
        assignee_user_id=reviewer_id,
        started_at=datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
        opened_at=None,
        plan_completed_at=None,
        questionnaire_started_at=None,
        submitted_at=None,
        locked_at=None,
        draft_version=1,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
    )
    artifact = SimpleNamespace(
        id=artifact_id,
        task_id=task_id,
        owner_user_id=reviewer_id,
        started_at=None,
        opened_at=None,
        plan_completed_at=None,
        questionnaire_started_at=None,
        submitted_at=None,
        locked_at=None,
        draft_version=0,
        task_step=TaskStep.TASK_STARTED,
        status=TaskWorkArtifactStatus.RELEASED,
    )
    assignment = SimpleNamespace(
        assigned_user_id=reviewer_id,
        task_id=task_id,
        task_work_artifact_id=artifact_id,
    )

    exposed_ids = prior_review_work_exposed_user_ids(
        _SequencedExecSession([[task], [artifact], [assignment]]),
        case=SimpleNamespace(id=case_id),
    )

    assert exposed_ids == set()


def test_prior_review_work_does_not_expose_unstarted_released_artifact() -> None:
    case_id = uuid4()
    reviewer_id = uuid4()
    artifact_id = uuid4()
    assignment = SimpleNamespace(
        assigned_user_id=reviewer_id,
        task_id=None,
        task_work_artifact_id=artifact_id,
    )
    artifact = SimpleNamespace(
        id=artifact_id,
        started_at=None,
        opened_at=None,
        plan_completed_at=None,
        questionnaire_started_at=None,
        submitted_at=None,
        locked_at=None,
        draft_version=0,
        task_step=TaskStep.TASK_STARTED,
        status=TaskWorkArtifactStatus.RELEASED,
    )

    exposed_ids = prior_review_work_exposed_user_ids(
        _SequencedExecSession([[], [artifact], [assignment]]),
        case=SimpleNamespace(id=case_id),
    )

    assert exposed_ids == set()


@pytest.mark.parametrize("terminal_field", ["submitted_at", "locked_at"])
def test_prior_review_work_counts_terminal_artifact_fields(terminal_field: str) -> None:
    case_id = uuid4()
    reviewer_id = uuid4()
    artifact_id = uuid4()
    assignment = SimpleNamespace(
        assigned_user_id=reviewer_id,
        task_id=None,
        task_work_artifact_id=artifact_id,
    )
    artifact_payload = {
        "id": artifact_id,
        "started_at": None,
        "opened_at": None,
        "plan_completed_at": None,
        "questionnaire_started_at": None,
        "submitted_at": None,
        "locked_at": None,
        "draft_version": 0,
        "task_step": TaskStep.TASK_STARTED,
    }
    artifact_payload[terminal_field] = datetime(2030, 3, 20, 12, 0, tzinfo=UTC)

    exposed_ids = prior_review_work_exposed_user_ids(
        _SequencedExecSession([[], [SimpleNamespace(**artifact_payload)], [assignment]]),
        case=SimpleNamespace(id=case_id),
    )

    assert exposed_ids == {reviewer_id}


def test_planner_exclusions_preserve_explicit_exposure_sources() -> None:
    patient_care_user_id = uuid4()
    prior_work_user_id = uuid4()
    exclusions = planner_exclusions_for_case_role(
        SimpleNamespace(),
        case=SimpleNamespace(id=uuid4()),
        task_key="anes_b_evaluation",
        patient_care_exposure_user_ids={patient_care_user_id},
        prior_review_work_user_ids={prior_work_user_id},
        active_restriction_user_ids=set(),
    )

    assert exclusions[patient_care_user_id].source == "patient_care_exposure"
    assert exclusions[patient_care_user_id].reason_code == "patient_care_exposure"
    assert exclusions[prior_work_user_id].source == "prior_review_work"
    assert exclusions[prior_work_user_id].reason_code == "prior_review_work"


def test_planner_exclusions_apply_exact_prior_review_override_only(monkeypatch) -> None:
    overridden_user_id = uuid4()
    other_prior_work_user_id = uuid4()
    patient_care_user_id = uuid4()
    case = SimpleNamespace(id=uuid4())

    monkeypatch.setattr(
        "study_app.services.planner_exclusions.active_prior_review_exposure_override_user_ids",
        lambda session, *, case, task_key: (
            {overridden_user_id} if task_key == "anes_b_evaluation" else set()
        ),
    )

    b_exclusions = planner_exclusions_for_case_role(
        SimpleNamespace(),
        case=case,
        task_key="anes_b_evaluation",
        patient_care_exposure_user_ids={patient_care_user_id},
        prior_review_work_user_ids={overridden_user_id, other_prior_work_user_id},
        active_restriction_user_ids=set(),
    )
    c_exclusions = planner_exclusions_for_case_role(
        SimpleNamespace(),
        case=case,
        task_key="anes_c_evaluation",
        patient_care_exposure_user_ids=set(),
        prior_review_work_user_ids={overridden_user_id},
        active_restriction_user_ids=set(),
    )

    assert overridden_user_id not in b_exclusions
    assert b_exclusions[other_prior_work_user_id].source == "prior_review_work"
    assert b_exclusions[patient_care_user_id].source == "patient_care_exposure"
    assert c_exclusions[overridden_user_id].source == "prior_review_work"


def test_planner_exclusions_policy_blocks_unchanged_task_restrictions(monkeypatch) -> None:
    restricted_user_id = uuid4()
    restriction_id = uuid4()
    monkeypatch.setattr(
        "study_app.services.planner_exclusions.list_task_restrictions",
        lambda session, **kwargs: [
            SimpleNamespace(
                id=restriction_id,
                restricted_user_id=restricted_user_id,
                reason_code=TaskRestrictionReasonCode.COVERAGE_DECISION,
            )
        ],
    )

    exclusions = planner_exclusions_for_case_role(
        SimpleNamespace(),
        case=SimpleNamespace(id=uuid4()),
        task_key="anes_b_evaluation",
        patient_care_exposure_user_ids=set(),
        prior_review_work_user_ids=set(),
    )

    exclusion = exclusions[restricted_user_id]
    assert exclusion.source == "task_restriction"
    assert exclusion.reason_code == "coverage_decision"
    assert exclusion.queue_reason == AssignmentQueueReason.INSUFFICIENT_EXPERTISE_RELEASED
    assert exclusion.restriction_id == restriction_id
    assert exclusion.blocks_unchanged_current_assignment is True
    assert exclusion.blocks_assignment(current_user_id=restricted_user_id)
    assert exclusion.queue_metadata() == {
        "source": "task_restriction",
        "reason_code": "coverage_decision",
        "exclusion_source": "task_restriction",
        "exclusion_reason_code": "coverage_decision",
        "blocks_unchanged_current_assignment": True,
        "restriction_id": str(restriction_id),
    }


def test_assignment_counts_toward_planner_exposure_policy() -> None:
    active = SimpleNamespace(ownership_ended_at=None, ownership_end_reason=None)
    submitted = SimpleNamespace(
        ownership_ended_at=datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
        ownership_end_reason=AssignmentOwnershipEndReason.SUBMITTED,
    )
    locked = SimpleNamespace(
        ownership_ended_at=datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
        ownership_end_reason=AssignmentOwnershipEndReason.LOCKED,
    )
    released = SimpleNamespace(
        ownership_ended_at=datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
        ownership_end_reason=AssignmentOwnershipEndReason.RELEASED,
    )
    superseded = SimpleNamespace(
        ownership_ended_at=datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
        ownership_end_reason=AssignmentOwnershipEndReason.SUPERSEDED,
    )
    admin_correction = SimpleNamespace(
        ownership_ended_at=datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
        ownership_end_reason=AssignmentOwnershipEndReason.ADMIN_CORRECTION,
    )

    assert assignment_counts_toward_planner_exposure(active)
    assert assignment_counts_toward_planner_exposure(submitted)
    assert assignment_counts_toward_planner_exposure(locked)
    assert not assignment_counts_toward_planner_exposure(released)
    assert not assignment_counts_toward_planner_exposure(superseded)
    assert not assignment_counts_toward_planner_exposure(admin_correction)


def test_planner_counters_include_completed_exposure_and_exclude_released_rows() -> None:
    case_id = uuid4()
    anes_a_user_id = uuid4()
    active_user_id = uuid4()
    completed_user_id = uuid4()
    released_user_id = uuid4()
    ended_at = datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    assignments = [
        SimpleNamespace(
            case_id=case_id,
            role=StudyRole.B,
            assigned_user_id=active_user_id,
            ownership_ended_at=None,
            ownership_end_reason=None,
        ),
        SimpleNamespace(
            case_id=case_id,
            role=StudyRole.B,
            assigned_user_id=completed_user_id,
            ownership_ended_at=ended_at,
            ownership_end_reason=AssignmentOwnershipEndReason.SUBMITTED,
        ),
        SimpleNamespace(
            case_id=case_id,
            role=StudyRole.B,
            assigned_user_id=released_user_id,
            ownership_ended_at=ended_at,
            ownership_end_reason=AssignmentOwnershipEndReason.RELEASED,
        ),
        SimpleNamespace(
            case_id=case_id,
            role=StudyRole.C,
            assigned_user_id=uuid4(),
            ownership_ended_at=None,
            ownership_end_reason=None,
        ),
    ]
    session = _FakePlannerCounterSession(
        assignments=assignments,
        cases={
            case_id: SimpleNamespace(
                id=case_id,
                anes_a_user_id=anes_a_user_id,
                surgical_specialty="General Surgery",
            )
        },
    )

    workload_counts = _planner_workload_counts(session, StudyRole.B)
    dyad_counts = _planner_dyad_counts(session, StudyRole.B)
    specialty_counts = _planner_specialty_counts(session, StudyRole.B)

    assert workload_counts[active_user_id] == 1
    assert workload_counts[completed_user_id] == 1
    assert workload_counts[released_user_id] == 0
    assert dyad_counts[(anes_a_user_id, active_user_id)] == 1
    assert dyad_counts[(anes_a_user_id, completed_user_id)] == 1
    assert dyad_counts[(anes_a_user_id, released_user_id)] == 0
    assert specialty_counts[(active_user_id, "General Surgery")] == 1
    assert specialty_counts[(completed_user_id, "General Surgery")] == 1
    assert specialty_counts[(released_user_id, "General Surgery")] == 0


def test_repair_duplicate_active_assignments_keeps_task_current_assignment(
    monkeypatch,
) -> None:
    case_id = uuid4()
    task_id = uuid4()
    stale_linked_task_id = uuid4()
    keep_assignment_id = uuid4()
    repair_assignment_id = uuid4()
    repaired_at = datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    keep_assignment = SimpleNamespace(
        id=keep_assignment_id,
        case_id=case_id,
        role=StudyRole.B,
        task_id=task_id,
        decided_at=datetime(2030, 3, 20, 10, 0, tzinfo=UTC),
        created_at=datetime(2030, 3, 20, 10, 0, tzinfo=UTC),
        released_at=None,
        ownership_ended_at=None,
        ownership_end_reason=None,
        updated_at=datetime(2030, 3, 20, 10, 0, tzinfo=UTC),
    )
    repair_assignment = SimpleNamespace(
        id=repair_assignment_id,
        case_id=case_id,
        role=StudyRole.B,
        task_id=stale_linked_task_id,
        decided_at=datetime(2030, 3, 20, 11, 0, tzinfo=UTC),
        created_at=datetime(2030, 3, 20, 11, 0, tzinfo=UTC),
        released_at=None,
        ownership_ended_at=None,
        ownership_end_reason=None,
        updated_at=datetime(2030, 3, 20, 11, 0, tzinfo=UTC),
    )
    session = _FakeAssignmentIntegritySession(
        assignments=[keep_assignment, repair_assignment],
        tasks=[
            SimpleNamespace(
                id=task_id,
                case_id=case_id,
                role=StudyRole.B,
                current_assignment_decision_id=keep_assignment_id,
            )
        ],
    )
    refreshed_task_ids = []
    refreshed_keys = []

    def record_task_refresh(_session, task_ids):
        refreshed_task_ids.append(set(task_ids))

    def record_key_refresh(_session, keys):
        refreshed_keys.append(set(keys))

    monkeypatch.setattr(
        assignment_integrity_service,
        "refresh_secondary_workflow_query_summary_for_tasks",
        record_task_refresh,
    )
    monkeypatch.setattr(
        assignment_integrity_service,
        "refresh_secondary_workflow_query_summary_for_keys",
        record_key_refresh,
    )

    result = repair_duplicate_active_assignment_decisions(
        session,
        repaired_at=repaired_at,
    )

    assert result.duplicate_groups == 1
    assert result.repaired_assignments == 1
    assert keep_assignment.ownership_ended_at is None
    assert repair_assignment.ownership_ended_at == repaired_at
    assert repair_assignment.released_at is None
    assert repair_assignment.ownership_end_reason == AssignmentOwnershipEndReason.SUPERSEDED
    assert session.added == [repair_assignment]
    assert refreshed_task_ids == [{task_id, stale_linked_task_id}]
    assert refreshed_keys == [{SecondaryRoleSlotKey(case_id=case_id, role=StudyRole.B)}]
