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


@dataclass
class StubCase:
    id: object
    public_id_root: int
    anes_a_user_id: object
    surgical_specialty: str
    subset_selected: bool | None
    procedure_date: datetime
    index_accrued_at: datetime
    updated_at: datetime
    status: CaseStatus


@dataclass
class StubTask:
    assignee_user_id: object | None
    status: TaskStatus
    id: object = field(default_factory=uuid4)
    current_work_artifact_id: object | None = None
    started_at: datetime | None = None
    opened_at: datetime | None = None
    locked_at: datetime | None = None
    submitted_at: datetime | None = None
    task_step: object | None = None
    questionnaire_started_at: datetime | None = None
    draft_version: int = 0
    manual_chart_review_completed_at: datetime | None = None
    initial_plan_completed_at: datetime | None = None
    chat_ehr_chart_review_completed_at: datetime | None = None
    updated_plan_completed_at: datetime | None = None


def _artifact_from_stub_task(
    task: StubTask,
    *,
    status: TaskWorkArtifactStatus = TaskWorkArtifactStatus.ACTIVE,
) -> SimpleNamespace:
    source = getattr(task, "work_artifact", task)
    return SimpleNamespace(
        id=uuid4(),
        task_id=task.id,
        status=status,
        started_at=getattr(source, "started_at", None),
        opened_at=getattr(source, "opened_at", None),
        locked_at=getattr(source, "locked_at", None),
        submitted_at=getattr(source, "submitted_at", None),
        task_step=getattr(source, "task_step", None) or TaskStep.TASK_STARTED,
        questionnaire_started_at=getattr(source, "questionnaire_started_at", None),
        draft_version=getattr(source, "draft_version", 0),
        manual_chart_review_completed_at=getattr(source, "manual_chart_review_completed_at", None),
        initial_plan_completed_at=getattr(source, "initial_plan_completed_at", None),
        chat_ehr_chart_review_completed_at=getattr(
            source, "chat_ehr_chart_review_completed_at", None
        ),
        updated_plan_completed_at=getattr(source, "updated_plan_completed_at", None),
    )


@dataclass
class StubUser:
    id: object
    username: str


def test_block_planner_engine_respects_subset_role_separation_with_prepared_inputs() -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    anes_a_user_id = uuid4()
    fixed_secondary_user_id = uuid4()
    candidate_b = StubUser(id=uuid4(), username="b-candidate")
    candidate_d = StubUser(id=uuid4(), username="d-candidate")

    prepared_case = PlannerPreparedCase(
        case=StubCase(
            id=case_id,
            public_id_root=103,
            anes_a_user_id=anes_a_user_id,
            surgical_specialty="General Surgery",
            subset_selected=True,
            procedure_date=anchor.date(),
            index_accrued_at=anchor,
            updated_at=anchor,
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
        ),
        fixed_assignments={StudyRole.C: fixed_secondary_user_id},
        role_candidates={
            StudyRole.B: [
                StubUser(id=anes_a_user_id, username="anes-a"),
                candidate_b,
            ],
            StudyRole.D: [
                StubUser(id=fixed_secondary_user_id, username="fixed-secondary"),
                candidate_d,
            ],
        },
        unresolved_roles=[StudyRole.B, StudyRole.D],
        carry_forward_sort_at=anchor,
        case_sort_id="00010300",
    )

    chosen = choose_planned_assignments(
        planning_cases=[prepared_case],
        workload_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        dyad_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_counts={role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        role_targets={role: 0.0 for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        specialty_targets={
            (role, "General Surgery"): 0.0 for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
    )

    assert chosen[case_id][StudyRole.B] == candidate_b.id
    assert chosen[case_id][StudyRole.D] == candidate_d.id


def test_block_planner_context_mutable_task_keys_follow_subset_selection() -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    subset_case = StubCase(
        id=uuid4(),
        public_id_root=104,
        anes_a_user_id=uuid4(),
        surgical_specialty="General Surgery",
        subset_selected=True,
        procedure_date=anchor.date(),
        index_accrued_at=anchor,
        updated_at=anchor,
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
    )
    non_subset_case = StubCase(
        id=uuid4(),
        public_id_root=105,
        anes_a_user_id=uuid4(),
        surgical_specialty="General Surgery",
        subset_selected=False,
        procedure_date=anchor.date(),
        index_accrued_at=anchor,
        updated_at=anchor,
        status=CaseStatus.CASE_PHASE_1_ACTIVE,
    )

    assert _mutable_task_keys_for_case(subset_case) == [
        "anes_b_evaluation",
        "anes_c_evaluation",
        "anes_d_evaluation",
    ]
    assert mutable_task_keys_for_case(subset_case) == [
        "anes_b_evaluation",
        "anes_c_evaluation",
        "anes_d_evaluation",
    ]
    assert _mutable_task_keys_for_case(non_subset_case) == ["anes_b_evaluation"]
    assert mutable_task_keys_for_case(non_subset_case) == ["anes_b_evaluation"]
    assert case_role_slot(non_subset_case, StudyRole.B).applicable is True
    assert case_role_slot(non_subset_case, StudyRole.C).applicable is False
    assert [slot.task_key for slot in case_role_slots(non_subset_case)] == ["anes_b_evaluation"]
    assert [
        (slot.task_key, slot.applicable)
        for slot in case_role_slots(non_subset_case, include_inapplicable=True)
    ] == [
        ("anes_b_evaluation", True),
        ("anes_c_evaluation", False),
        ("anes_d_evaluation", False),
    ]


def test_planner_validator_rejects_anes_a_and_duplicate_reviewers() -> None:
    case_id = uuid4()
    anes_a_user_id = uuid4()
    duplicate_user_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        public_id_root=106,
        subset_selected=True,
        anes_a_user_id=anes_a_user_id,
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    violations = validate_planned_assignments_invariants(
        context=context,
        planned_assignments_json={
            str(case_id): {
                "anes_b_evaluation": str(anes_a_user_id),
                "anes_c_evaluation": str(duplicate_user_id),
                "anes_d_evaluation": str(duplicate_user_id),
            }
        },
    )

    assert {violation.code for violation in violations} == {
        PLANNER_ANES_A_CONFLICT_CODE,
        PLANNER_DUPLICATE_REVIEWER_CODE,
    }


def test_planner_validator_rejects_non_applicable_secondary_assignment() -> None:
    case_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        public_id_root=107,
        subset_selected=False,
        anes_a_user_id=uuid4(),
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    violations = validate_planned_assignments_invariants(
        context=context,
        planned_assignments_json={str(case_id): {"anes_c_evaluation": str(uuid4())}},
    )

    assert [violation.code for violation in violations] == [PLANNER_NON_APPLICABLE_CODE]


def test_planner_validator_blocks_duplicate_active_assignments_by_case_role() -> None:
    case_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        public_id_root=108,
        subset_selected=False,
        anes_a_user_id=uuid4(),
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
        duplicate_active_assignment_keys=((case_id, StudyRole.B.value),),
    )

    violations = validate_planned_assignments_invariants(
        context=context,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": str(uuid4())}},
    )

    assert PLANNER_DUPLICATE_ACTIVE_ASSIGNMENT_CODE in {violation.code for violation in violations}
    duplicate_violation = next(
        violation
        for violation in violations
        if violation.code == PLANNER_DUPLICATE_ACTIVE_ASSIGNMENT_CODE
    )
    assert duplicate_violation.case_uuid == case_id
    assert duplicate_violation.role == StudyRole.B


def test_planner_validator_blocks_duplicate_active_assignments_by_task_id() -> None:
    case_id = uuid4()
    task_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        public_id_root=109,
        subset_selected=False,
        anes_a_user_id=uuid4(),
    )
    task = SimpleNamespace(id=task_id, case_id=case_id, role=StudyRole.B)
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, StudyRole.B.value): task},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
        duplicate_active_assignment_task_ids=(task_id,),
    )

    violations = validate_planned_assignments_invariants(
        context=context,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": str(uuid4())}},
    )

    duplicate_violation = next(
        violation
        for violation in violations
        if violation.code == PLANNER_DUPLICATE_ACTIVE_ASSIGNMENT_CODE
    )
    assert duplicate_violation.case_uuid == case_id
    assert duplicate_violation.role == StudyRole.B


def test_block_planner_current_assignee_handles_needs_reassignment() -> None:
    active_assignment = SimpleNamespace(assigned_user_id=uuid4())
    retained_assignee_id = uuid4()

    assert (
        _current_assignee_user_id(
            task=StubTask(
                assignee_user_id=retained_assignee_id,
                status=TaskStatus.TASK_ASSIGNED,
            ),
            active_assignment=None,
        )
        == retained_assignee_id
    )
    assert (
        _current_assignee_user_id(
            task=StubTask(
                assignee_user_id=retained_assignee_id,
                status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            ),
            active_assignment=None,
        )
        is None
    )
    assert (
        _current_assignee_user_id(
            task=StubTask(
                assignee_user_id=retained_assignee_id,
                status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            ),
            active_assignment=active_assignment,  # type: ignore[arg-type]
        )
        == active_assignment.assigned_user_id
    )


def test_block_planner_preparation_treats_locked_b_as_fixed_for_subset_cd(
    monkeypatch,
) -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    anes_a_user_id = uuid4()
    locked_b_user_id = uuid4()
    c_candidate = SimpleNamespace(id=uuid4(), username="test-rater-c", display_name="Test Rater C")
    d_candidate = SimpleNamespace(id=uuid4(), username="test-rater-d", display_name="Test Rater D")
    case = StubCase(
        id=case_id,
        public_id_root=800,
        anes_a_user_id=anes_a_user_id,
        surgical_specialty="Procedural Services (NORA)",
        subset_selected=True,
        procedure_date=anchor.date(),
        index_accrued_at=anchor,
        updated_at=anchor,
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
    )
    case.block_id = uuid4()  # type: ignore[attr-defined]
    case.accrual_block_id = case.block_id  # type: ignore[attr-defined]
    locked_b_task = StubTask(
        assignee_user_id=locked_b_user_id,
        status=TaskStatus.TASK_LOCKED,
        locked_at=anchor,
        task_step=TaskStep.SUBMITTED,
    )
    c_task = StubTask(
        assignee_user_id=None,
        status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
    )
    d_task = StubTask(
        assignee_user_id=None,
        status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
    )
    eligible_users = [c_candidate, d_candidate]

    monkeypatch.setattr(
        block_planner_candidates_service,
        "_baseline_counters",
        lambda session: (
            {role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
            {role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
            {role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        ),
    )
    monkeypatch.setattr(
        block_planner_candidates_service,
        "_active_pool_user_ids",
        lambda session: {
            role: {user.id for user in eligible_users}
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
    )
    monkeypatch.setattr(
        block_planner_candidates_service,
        "_eligible_users",
        lambda session, role, *, excluded_user_ids: [
            user for user in eligible_users if user.id not in excluded_user_ids
        ],
    )
    monkeypatch.setattr(
        block_planner_candidates_service,
        "active_task_restriction_map",
        lambda session, *, case_ids: {},
    )
    monkeypatch.setattr(
        block_planner_candidates_service,
        "patient_care_exposure_excluded_user_ids",
        lambda session, *, case: {anes_a_user_id},
    )
    monkeypatch.setattr(
        block_planner_candidates_service,
        "prior_review_work_exposed_user_ids",
        lambda session, *, case: {locked_b_user_id},
    )

    planned_assignments, candidate_map = block_planner_candidates_service._compute_suggested_plan(
        SimpleNamespace(info={}),
        block_cases=[case],
        tasks_by_case_role={
            (case_id, StudyRole.B.value): locked_b_task,  # type: ignore[dict-item]
            (case_id, StudyRole.C.value): c_task,  # type: ignore[dict-item]
            (case_id, StudyRole.D.value): d_task,  # type: ignore[dict-item]
        },
        assignments_by_case_role={},
        active_assignments={},
        exclusions_json={},
    )

    planned_case = planned_assignments[str(case_id)]
    assert planned_case["anes_b_evaluation"] == str(locked_b_user_id)
    c_assignee = planned_case["anes_c_evaluation"]
    d_assignee = planned_case["anes_d_evaluation"]
    assert {c_assignee, d_assignee} == {str(c_candidate.id), str(d_candidate.id)}
    assert c_assignee != d_assignee
    assert [
        candidate.display_name for candidate in candidate_map[(case_id, "anes_c_evaluation")]
    ] == ["Test Rater C", "Test Rater D"]


def test_block_planner_preparation_treats_locked_c_as_fixed_for_subset_d(
    monkeypatch,
) -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    anes_a_user_id = uuid4()
    locked_b_user_id = uuid4()
    locked_c_user_id = uuid4()
    locked_c_candidate = SimpleNamespace(
        id=locked_c_user_id,
        username="locked-c",
        display_name="Locked C",
    )
    d_candidate = SimpleNamespace(id=uuid4(), username="d-candidate", display_name="D Candidate")
    case = StubCase(
        id=case_id,
        public_id_root=801,
        anes_a_user_id=anes_a_user_id,
        surgical_specialty="General Surgery",
        subset_selected=True,
        procedure_date=anchor.date(),
        index_accrued_at=anchor,
        updated_at=anchor,
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
    )
    case.block_id = uuid4()  # type: ignore[attr-defined]
    case.accrual_block_id = case.block_id  # type: ignore[attr-defined]
    locked_b_task = StubTask(
        assignee_user_id=locked_b_user_id,
        status=TaskStatus.TASK_LOCKED,
        locked_at=anchor,
        task_step=TaskStep.SUBMITTED,
    )
    locked_c_task = StubTask(
        assignee_user_id=locked_c_user_id,
        status=TaskStatus.TASK_LOCKED,
        locked_at=anchor,
        task_step=TaskStep.SUBMITTED,
    )
    d_task = StubTask(
        assignee_user_id=None,
        status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
    )
    eligible_users = [locked_c_candidate, d_candidate]

    monkeypatch.setattr(
        block_planner_candidates_service,
        "_baseline_counters",
        lambda session: (
            {role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
            {role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
            {role: Counter() for role in (StudyRole.B, StudyRole.C, StudyRole.D)},
        ),
    )
    monkeypatch.setattr(
        block_planner_candidates_service,
        "_active_pool_user_ids",
        lambda session: {
            role: {user.id for user in eligible_users}
            for role in (StudyRole.B, StudyRole.C, StudyRole.D)
        },
    )
    monkeypatch.setattr(
        block_planner_candidates_service,
        "_eligible_users",
        lambda session, role, *, excluded_user_ids: [
            user for user in eligible_users if user.id not in excluded_user_ids
        ],
    )
    monkeypatch.setattr(
        block_planner_candidates_service,
        "active_task_restriction_map",
        lambda session, *, case_ids: {},
    )
    monkeypatch.setattr(
        block_planner_candidates_service,
        "patient_care_exposure_excluded_user_ids",
        lambda session, *, case: {anes_a_user_id},
    )
    monkeypatch.setattr(
        block_planner_candidates_service,
        "prior_review_work_exposed_user_ids",
        lambda session, *, case: {locked_b_user_id},
    )

    planned_assignments, _candidate_map = block_planner_candidates_service._compute_suggested_plan(
        SimpleNamespace(info={}),
        block_cases=[case],
        tasks_by_case_role={
            (case_id, StudyRole.B.value): locked_b_task,  # type: ignore[dict-item]
            (case_id, StudyRole.C.value): locked_c_task,  # type: ignore[dict-item]
            (case_id, StudyRole.D.value): d_task,  # type: ignore[dict-item]
        },
        assignments_by_case_role={},
        active_assignments={},
        exclusions_json={},
    )

    planned_case = planned_assignments[str(case_id)]
    assert planned_case["anes_b_evaluation"] == str(locked_b_user_id)
    assert planned_case["anes_c_evaluation"] == str(locked_c_user_id)
    assert planned_case["anes_d_evaluation"] == str(d_candidate.id)


def test_planner_inputs_store_restriction_exclusions_only() -> None:
    case_id = uuid4()
    restricted_user_id = uuid4()
    planner_inputs = _planner_inputs_from_restriction_exclusions_json(
        restriction_exclusions_json={
            str(case_id): {
                "anes_b_evaluation": [restricted_user_id],
            }
        },
    )

    assert planner_inputs["restriction_exclusions"] == {
        str(case_id): {"anes_b_evaluation": [str(restricted_user_id)]}
    }
    assert _planner_inputs_exclusions_json(planner_inputs) == {
        str(case_id): {"anes_b_evaluation": [str(restricted_user_id)]}
    }
    assert _stored_restriction_exclusions_json(planner_inputs) == {
        str(case_id): {"anes_b_evaluation": [str(restricted_user_id)]}
    }
    assert "manual_exclusions" not in planner_inputs


def test_block_planner_state_draft_summary_tracks_preview_currency() -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    preview_snapshot_id = uuid4()
    draft_id = uuid4()
    block_id = uuid4()
    case_id = uuid4()
    state = BlockPlannerState(
        block=SimpleNamespace(id=block_id),
        block_summary=SimpleNamespace(),
        preview=None,
        preview_snapshot=SimpleNamespace(id=preview_snapshot_id, generated_at=anchor),
        context=SimpleNamespace(
            cases=[],
            tasks_by_case_role={},
            assignments_by_case_role={},
            active_assignments={},
            user_by_id={},
        ),
        accepted_versions=[],
        live_version=None,
        selected_accepted_version=None,
        source_updated_at=anchor,
        planner_fingerprint={},
    )
    draft = SimpleNamespace(
        id=draft_id,
        block_id=block_id,
        generated_at=anchor,
    )

    summary = build_draft_summary_from_plan(
        SimpleNamespace(get=lambda *_args, **_kwargs: None),  # type: ignore[arg-type]
        state=state,
        draft=draft,  # type: ignore[arg-type]
        base_accepted_version_id=None,
        exclusions_json={str(case_id): {"anes_b_evaluation": []}},
        planned_assignments_json={str(case_id): {"anes_b_evaluation": None}},
    )

    assert summary.source_preview_snapshot_id == preview_snapshot_id
    assert summary.source_preview_generated_at == anchor
    assert summary.source_block_updated_at == anchor
    assert summary.is_current_with_preview is True


def test_accepted_version_is_stale_when_planner_fingerprint_differs() -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    state = BlockPlannerState(
        block=SimpleNamespace(id=uuid4()),
        block_summary=SimpleNamespace(),
        preview=None,
        preview_snapshot=None,
        context=SimpleNamespace(
            cases=[],
            tasks_by_case_role={},
            assignments_by_case_role={},
            active_assignments={},
            user_by_id={},
        ),
        accepted_versions=[],
        live_version=None,
        selected_accepted_version=None,
        source_updated_at=anchor,
        planner_fingerprint={"hash": "current"},
    )
    accepted_version = SimpleNamespace(
        source_block_updated_at=anchor,
        planner_inputs_json={"planner_fingerprint": {"hash": "old"}},
    )

    assert accepted_version_is_stale(state, accepted_version=accepted_version)


def test_accepted_version_is_not_stale_when_planner_fingerprint_matches() -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    semantic_payload = {
        "version": 1,
        "block_id": str(uuid4()),
        "scoring_weights": {},
        "active_secondary_pool": {},
        "restriction_exclusions": {},
        "assignment_ledger_updated_at": None,
        "planner_countable_assignment_count": 0,
        "planner_roles": ["B", "C", "D"],
    }
    stored_payload = {**semantic_payload, "source_updated_at": anchor.isoformat()}
    current_payload = {**semantic_payload, "source_updated_at": anchor.isoformat()}
    state = BlockPlannerState(
        block=SimpleNamespace(id=uuid4()),
        block_summary=SimpleNamespace(),
        preview=None,
        preview_snapshot=None,
        context=SimpleNamespace(
            cases=[],
            tasks_by_case_role={},
            assignments_by_case_role={},
            active_assignments={},
            user_by_id={},
        ),
        accepted_versions=[],
        live_version=None,
        selected_accepted_version=None,
        source_updated_at=anchor + timedelta(minutes=5),
        planner_fingerprint={"hash": "same", "payload": current_payload},
    )
    accepted_version = SimpleNamespace(
        source_block_updated_at=anchor,
        planner_inputs_json={"planner_fingerprint": {"hash": "same", "payload": stored_payload}},
    )

    assert not accepted_version_is_stale(state, accepted_version=accepted_version)


def test_accepted_version_summary_exposes_current_scoring_weight_freshness() -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    accepted_version_id = uuid4()
    block_id = uuid4()
    state = BlockPlannerState(
        block=SimpleNamespace(id=block_id),
        block_summary=SimpleNamespace(),
        preview=None,
        preview_snapshot=None,
        context=SimpleNamespace(
            cases=[],
            tasks_by_case_role={},
            assignments_by_case_role={},
            active_assignments={},
            user_by_id={},
        ),
        accepted_versions=[],
        live_version=None,
        selected_accepted_version=None,
        source_updated_at=anchor,
        planner_fingerprint={
            "hash": "current",
            "payload": {
                "scoring_weights": {
                    "load_balance_weight": 1.5,
                    "directed_dyad_weight": 0.2,
                    "reciprocal_dyad_weight": 0.3,
                    "specialty_exposure_weight": 0.4,
                }
            },
        },
    )
    accepted_version = SimpleNamespace(
        id=accepted_version_id,
        block_id=block_id,
        version_number=1,
        base_accepted_version_id=None,
        source_preview_snapshot_id=None,
        source_preview_generated_at=None,
        source_block_updated_at=anchor,
        planner_inputs_json={
            "scoring_weights": {
                "load_balance_weight": 1.0,
                "directed_dyad_weight": 0.2,
                "reciprocal_dyad_weight": 0.3,
                "specialty_exposure_weight": 0.4,
            },
            "planner_fingerprint": {"hash": "old"},
        },
        planned_assignments_json={},
        accepted_at=anchor,
        accepted_by_user_id=None,
        published_at=None,
        published_by_user_id=None,
    )

    summary = build_accepted_version_summary(
        SimpleNamespace(get=lambda *_args, **_kwargs: None),  # type: ignore[arg-type]
        state=state,
        accepted_version=accepted_version,  # type: ignore[arg-type]
    )

    assert (
        accepted_version_has_current_scoring_weights(
            state,
            accepted_version=accepted_version,  # type: ignore[arg-type]
        )
        is False
    )
    assert summary.is_stale is True
    assert summary.has_current_scoring_weights is False
    assert summary.model_dump()["has_current_scoring_weights"] is False


def test_accepted_version_is_stale_when_semantic_source_timestamp_differs() -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    state = BlockPlannerState(
        block=SimpleNamespace(id=uuid4()),
        block_summary=SimpleNamespace(),
        preview=None,
        preview_snapshot=None,
        context=SimpleNamespace(
            cases=[],
            tasks_by_case_role={},
            assignments_by_case_role={},
            active_assignments={},
            user_by_id={},
        ),
        accepted_versions=[],
        live_version=None,
        selected_accepted_version=None,
        source_updated_at=anchor,
        planner_fingerprint={
            "hash": "current",
            "payload": {"source_updated_at": (anchor + timedelta(minutes=5)).isoformat()},
        },
    )
    accepted_version = SimpleNamespace(
        source_block_updated_at=anchor,
        planner_inputs_json={
            "planner_fingerprint": {
                "hash": "stored",
                "payload": {"source_updated_at": anchor.isoformat()},
            }
        },
    )

    assert accepted_version_is_stale(state, accepted_version=accepted_version)
