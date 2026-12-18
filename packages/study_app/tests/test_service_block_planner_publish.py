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


def _patch_planner_publish_query_summary_refresh(monkeypatch) -> None:
    # Planner publish unit tests in this module use lightweight session stubs.
    # Query-summary refresh behavior is covered in lifecycle/integration tests.
    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.refresh_secondary_workflow_query_summary_for_keys",
        lambda *_args, **_kwargs: None,
    )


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


def _patch_block_planner_assignment_exposure(
    monkeypatch,
    *,
    patient_care_user_ids=None,
    prior_review_work_user_ids=None,
) -> None:
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.patient_care_exposure_excluded_user_ids",
        lambda session, case: set(patient_care_user_ids or set()),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.prior_review_work_exposed_user_ids",
        lambda session, case: set(prior_review_work_user_ids or set()),
    )


def _patch_planner_publish_task_identity(monkeypatch, func) -> None:
    _patch_planner_publish_query_summary_refresh(monkeypatch)
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_identity_fields",
        func,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.task_identity_fields",
        func,
    )
    monkeypatch.setattr(
        "study_app.services.block_planner_publish.task_identity_fields",
        func,
    )


def test_publish_confirmation_treats_efficiency_questionnaire_step_as_started_work(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_has_preserved_work",
        lambda session, *, task: True,
    )
    task = StubTask(
        assignee_user_id=None,
        status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
    )

    assert (
        _publish_change_requires_force_release_confirmation(
            task=task,
            current_assignee_user_id=None,
            planned_assignee_user_id=uuid4(),
        )
        is True
    )


def test_publish_confirmation_uses_canonical_work_evidence(monkeypatch) -> None:
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_has_preserved_work",
        lambda session, *, task: True,
    )

    assert (
        _publish_change_requires_force_release_confirmation(
            task=StubTask(
                assignee_user_id=uuid4(),
                status=TaskStatus.TASK_ASSIGNED,
            ),
            current_assignee_user_id=uuid4(),
            planned_assignee_user_id=uuid4(),
        )
        is True
    )


def test_publish_preview_blocks_reviewer_exposure_invalid_planned_assignments(monkeypatch) -> None:
    case_id = uuid4()
    planned_user_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=301,
    )
    response = AssignmentPreviewResponse.model_construct(
        block=SimpleNamespace(),
        task_rows=[
            AssignmentPreviewTaskRow(
                case_id="CASE-00301",
                case_uuid=case_id,
                case_display_name="Case 301",
                procedure_date=datetime(2030, 3, 19, 12, 0, tzinfo=UTC).date(),
                surgical_specialty="General Surgery",
                procedure_name="Preview case",
                case_status=CaseStatus.CASE_PHASE_1_READY,
                subset_selected=False,
                task_key="anes_b_evaluation",
                label="Anes-B",
                role=StudyRole.B,
                planned_assignee_user_id=planned_user_id,
                status="planned",
            )
        ],
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    _patch_block_planner_assignment_exposure(monkeypatch, patient_care_user_ids={planned_user_id})
    _patch_planner_publish_task_identity(
        monkeypatch, lambda session, case, task: {"case_id": "CASE-00301", "task_id": None}
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [SimpleNamespace(id=planned_user_id)],
    )

    preview = _build_publish_preview(
        session=SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
        ),
        response=response,
        context=context,
        accepted_version_is_stale=False,
    )

    assert preview.blocker_count == 0
    assert preview.warning_count == 1
    assert preview.queued_count == 1
    assert any(issue.code == "reviewer_exposure_invalid_reviewer_rows" for issue in preview.issues)


def test_publish_preview_allows_exact_prior_review_override(monkeypatch) -> None:
    case_id = uuid4()
    planned_user_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=303,
    )
    response = AssignmentPreviewResponse.model_construct(
        block=SimpleNamespace(),
        task_rows=[
            AssignmentPreviewTaskRow(
                case_id="CASE-00303",
                case_uuid=case_id,
                case_display_name="Case 303",
                procedure_date=datetime(2030, 3, 19, 12, 0, tzinfo=UTC).date(),
                surgical_specialty="General Surgery",
                procedure_name="Prior review override case",
                case_status=CaseStatus.CASE_PHASE_1_READY,
                subset_selected=False,
                task_key="anes_b_evaluation",
                label="Anes-B",
                role=StudyRole.B,
                planned_assignee_user_id=planned_user_id,
                status="planned",
            )
        ],
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    _patch_block_planner_assignment_exposure(
        monkeypatch,
        prior_review_work_user_ids={planned_user_id},
    )
    monkeypatch.setattr(
        "study_app.services.planner_exclusions.active_prior_review_exposure_override_user_ids",
        lambda session, *, case, task_key: {planned_user_id},
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_prior_review_exposure_override_user_ids",
        lambda session, *, case, task_key: {planned_user_id},
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [SimpleNamespace(id=planned_user_id)],
    )

    preview = _build_publish_preview(
        session=SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
        ),
        response=response,
        context=context,
        accepted_version_is_stale=False,
    )

    impact_row = preview.impact_rows[0]
    assert impact_row.apply_policy == "publish"
    assert impact_row.policy_reason_code == "planned_assignment"
    assert preview.queued_count == 0
    assert not any(
        issue.code == "reviewer_exposure_invalid_reviewer_rows" for issue in preview.issues
    )


def test_publish_preview_keeps_patient_care_hard_with_prior_review_override(
    monkeypatch,
) -> None:
    case_id = uuid4()
    planned_user_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=305,
    )
    response = AssignmentPreviewResponse.model_construct(
        block=SimpleNamespace(),
        task_rows=[
            AssignmentPreviewTaskRow(
                case_id="CASE-00305",
                case_uuid=case_id,
                case_display_name="Case 305",
                procedure_date=datetime(2030, 3, 19, 12, 0, tzinfo=UTC).date(),
                surgical_specialty="General Surgery",
                procedure_name="Patient care hard case",
                case_status=CaseStatus.CASE_PHASE_1_READY,
                subset_selected=False,
                task_key="anes_b_evaluation",
                label="Anes-B",
                role=StudyRole.B,
                planned_assignee_user_id=planned_user_id,
                status="planned",
            )
        ],
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    _patch_block_planner_assignment_exposure(
        monkeypatch,
        patient_care_user_ids={planned_user_id},
        prior_review_work_user_ids={planned_user_id},
    )
    monkeypatch.setattr(
        "study_app.services.planner_exclusions.active_prior_review_exposure_override_user_ids",
        lambda session, *, case, task_key: {planned_user_id},
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_prior_review_exposure_override_user_ids",
        lambda session, *, case, task_key: {planned_user_id},
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [SimpleNamespace(id=planned_user_id)],
    )

    preview = _build_publish_preview(
        session=SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
        ),
        response=response,
        context=context,
        accepted_version_is_stale=False,
    )

    impact_row = preview.impact_rows[0]
    assert impact_row.apply_policy == "queue"
    assert impact_row.policy_reason_code == "blocked_by_reviewer_exposure"
    assert preview.queued_count == 1


def test_publish_marks_exact_prior_review_override_applied(monkeypatch) -> None:
    case_id = uuid4()
    block_id = uuid4()
    planned_user_id = uuid4()
    published_assignment_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=308,
        block_id=block_id,
        updated_at=datetime(2030, 3, 19, 12, 0, tzinfo=UTC),
    )
    accepted_version = SimpleNamespace(
        id=uuid4(),
        version_number=1,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
        published_at=None,
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )
    marker_calls: list[dict[str, object]] = []

    _patch_block_planner_assignment_exposure(
        monkeypatch,
        prior_review_work_user_ids={planned_user_id},
    )
    monkeypatch.setattr(
        "study_app.services.planner_exclusions.active_prior_review_exposure_override_user_ids",
        lambda session, *, case, task_key: {planned_user_id},
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_prior_review_exposure_override_user_ids",
        lambda session, *, case, task_key: {planned_user_id},
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [SimpleNamespace(id=planned_user_id)],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor._publish_assignment_row",
        lambda *args, **kwargs: SimpleNamespace(id=published_assignment_id),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.resolve_assignment_queue_items",
        lambda session, **kwargs: [],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.sync_case_state",
        lambda session, case: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.study_now",
        lambda session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.advisory_lock",
        lambda session, lock_key: nullcontext(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.log_system_event",
        lambda session, **kwargs: None,
    )

    def mark_override_applied(session, **kwargs):
        marker_calls.append(kwargs)

    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.import_module",
        lambda module_name: SimpleNamespace(
            mark_prior_review_exposure_override_applied=mark_override_applied
        ),
    )

    result = publish_accepted_version(
        SimpleNamespace(add=lambda *args, **kwargs: None, flush=lambda: None),
        block=SimpleNamespace(
            id=block_id,
            block_id="BLOCK-308",
            phase=BlockStatus.PHASE_2_ACTIVE,
            display_label="B",
        ),
        draft=SimpleNamespace(id=uuid4()),
        accepted_version=accepted_version,
        actor_user_id=None,
        locked_preview_live_version=None,
        context=context,
    )

    assert result.published_count == 1
    assert len(marker_calls) == 1
    assert marker_calls[0]["case"] is case
    assert marker_calls[0]["task_key"] == "anes_b_evaluation"
    assert marker_calls[0]["user_id"] == planned_user_id
    assert marker_calls[0]["assignment_decision_id"] == published_assignment_id


def test_publish_preview_surfaces_unchanged_live_unassignable_rows() -> None:
    case_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=302,
    )
    response = AssignmentPreviewResponse.model_construct(
        block=SimpleNamespace(),
        live_version=SimpleNamespace(id=uuid4(), version_number=1),
        task_rows=[
            AssignmentPreviewTaskRow(
                case_id="CASE-00302",
                case_uuid=case_id,
                case_display_name="Case 302",
                procedure_date=datetime(2030, 3, 19, 12, 0, tzinfo=UTC).date(),
                surgical_specialty="General Surgery",
                procedure_name="Unchanged unassignable case",
                case_status=CaseStatus.CASE_PHASE_2_ACTIVE,
                subset_selected=False,
                task_key="anes_b_evaluation",
                label="Anes-B",
                role=StudyRole.B,
                planned_assignee_user_id=None,
                current_assignee_user_id=None,
                status="task_needs_reassignment",
                is_unassignable=True,
            )
        ],
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    preview = _build_publish_preview(
        session=SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={str(case_id): {"anes_b_evaluation": None}},
        ),
        response=response,
        context=context,
        accepted_version_is_stale=False,
    )

    assert preview.has_changes is False
    assert preview.queued_without_confirmation_count == 0
    assert preview.warning_count == 1
    issue = next(issue for issue in preview.issues if issue.code == "unassignable_evaluator_rows")
    assert issue.severity == "warning"
    assert issue.affected_case_ids == ["CASE-00302"]


def test_publish_preview_blocks_planner_invariant_violations(monkeypatch) -> None:
    case_id = uuid4()
    planned_user_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        subset_selected=True,
        public_id_root=304,
        anes_a_user_id=uuid4(),
    )
    response = AssignmentPreviewResponse.model_construct(
        block=SimpleNamespace(),
        task_rows=[
            AssignmentPreviewTaskRow(
                case_id="CASE-00304",
                case_uuid=case_id,
                case_display_name="Case 304",
                procedure_date=datetime(2030, 3, 19, 12, 0, tzinfo=UTC).date(),
                surgical_specialty="General Surgery",
                procedure_name="Preview case",
                case_status=CaseStatus.CASE_PHASE_1_READY,
                subset_selected=True,
                task_key="anes_b_evaluation",
                label="Anes-B",
                role=StudyRole.B,
                planned_assignee_user_id=planned_user_id,
                status="planned",
            ),
            AssignmentPreviewTaskRow(
                case_id="CASE-00304",
                case_uuid=case_id,
                case_display_name="Case 304",
                procedure_date=datetime(2030, 3, 19, 12, 0, tzinfo=UTC).date(),
                surgical_specialty="General Surgery",
                procedure_name="Preview case",
                case_status=CaseStatus.CASE_PHASE_1_READY,
                subset_selected=True,
                task_key="anes_c_evaluation",
                label="Anes-C",
                role=StudyRole.C,
                planned_assignee_user_id=planned_user_id,
                status="planned",
            ),
        ],
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    _patch_block_planner_assignment_exposure(monkeypatch)
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [SimpleNamespace(id=planned_user_id)],
    )

    preview = _build_publish_preview(
        session=SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={
                str(case_id): {
                    "anes_b_evaluation": str(planned_user_id),
                    "anes_c_evaluation": str(planned_user_id),
                }
            },
        ),
        response=response,
        context=context,
        accepted_version_is_stale=False,
    )

    assert preview.publish_gate_status == "blocked"
    assert preview.blocker_count == 1
    assert preview.issues[0].code == PLANNER_DUPLICATE_REVIEWER_CODE


def test_publish_preview_queues_ineligible_planned_assignments(monkeypatch) -> None:
    case_id = uuid4()
    planned_user_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=303,
    )
    response = AssignmentPreviewResponse.model_construct(
        block=SimpleNamespace(),
        task_rows=[
            AssignmentPreviewTaskRow(
                case_id="CASE-00303",
                case_uuid=case_id,
                case_display_name="Case 303",
                procedure_date=datetime(2030, 3, 19, 12, 0, tzinfo=UTC).date(),
                surgical_specialty="General Surgery",
                procedure_name="Preview case",
                case_status=CaseStatus.CASE_PHASE_1_READY,
                subset_selected=False,
                task_key="anes_b_evaluation",
                label="Anes-B",
                role=StudyRole.B,
                planned_assignee_user_id=planned_user_id,
                status="planned",
            )
        ],
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    _patch_block_planner_assignment_exposure(monkeypatch)
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_is_locked_or_submitted",
        lambda task: task is not None and task.status == TaskStatus.TASK_LOCKED,
    )

    preview = _build_publish_preview(
        session=SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
        ),
        response=response,
        context=context,
        accepted_version_is_stale=True,
    )

    impact_row = preview.impact_rows[0]
    assert impact_row.apply_policy == "queue"
    assert impact_row.policy_reason_code == "blocked_by_ineligible_reviewer"
    assert preview.queued_count == 1
    assert any(issue.code == "ineligible_reviewer_rows" for issue in preview.issues)


def test_publish_preview_queues_unchanged_ineligible_live_assignment(
    monkeypatch,
) -> None:
    case_id = uuid4()
    planned_user_id = uuid4()
    task_id = uuid4()
    assignment_id = uuid4()
    artifact_id = uuid4()
    active_assignment = SimpleNamespace(
        id=assignment_id,
        case_id=case_id,
        role=StudyRole.B,
        assigned_user_id=planned_user_id,
        task_id=task_id,
        task_work_artifact_id=artifact_id,
    )
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=306,
    )
    task = SimpleNamespace(
        id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=planned_user_id,
        status=TaskStatus.TASK_ASSIGNED,
        current_assignment_decision_id=assignment_id,
        current_work_artifact_id=artifact_id,
        locked_at=None,
        submitted_at=None,
        task_step=TaskStep.TASK_STARTED,
    )
    response = AssignmentPreviewResponse.model_construct(
        block=SimpleNamespace(),
        task_rows=[
            AssignmentPreviewTaskRow(
                case_id="CASE-00306",
                case_uuid=case_id,
                case_display_name="Case 306",
                procedure_date=datetime(2030, 3, 19, 12, 0, tzinfo=UTC).date(),
                surgical_specialty="General Surgery",
                procedure_name="Preview case",
                case_status=CaseStatus.CASE_PHASE_2_ACTIVE,
                subset_selected=False,
                task_key="anes_b_evaluation",
                label="Anes-B",
                role=StudyRole.B,
                task_id="TASK-00306",
                task_uuid=task_id,
                current_assignee_user_id=planned_user_id,
                planned_assignee_user_id=planned_user_id,
                status="assigned",
            )
        ],
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={(case_id, "B"): [active_assignment]},
        active_assignments={},
        user_by_id={},
    )

    _patch_block_planner_assignment_exposure(monkeypatch)
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_is_locked_or_submitted",
        lambda task: task is not None and task.status == TaskStatus.TASK_LOCKED,
    )
    _patch_planner_publish_task_identity(
        monkeypatch, lambda session, case, task: {"case_id": "CASE-00306", "task_id": "TASK-00306"}
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.require_current_secondary_task_ownership",
        lambda session, *, task, for_update=False: TaskOwnershipSnapshot(
            task=task,
            assignment=active_assignment,
            artifact=SimpleNamespace(id=artifact_id),
            released_user_id=planned_user_id,
            source="current_pointer",
        ),
    )

    preview = _build_publish_preview(
        session=SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
        ),
        response=response,
        context=context,
        accepted_version_is_stale=False,
    )

    impact_row = preview.impact_rows[0]
    assert impact_row.change_type == "unchanged"
    assert impact_row.apply_policy == "queue"
    assert impact_row.policy_reason_code == "blocked_by_ineligible_reviewer"
    assert impact_row.requires_confirmation is False
    assert impact_row.force_release_required is False
    assert impact_row.will_queue is True
    assert impact_row.will_publish is False
    assert preview.queued_count == 1


def test_publish_preview_blocks_locked_unchanged_ineligible_live_assignment(
    monkeypatch,
) -> None:
    case_id = uuid4()
    planned_user_id = uuid4()
    task_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=307,
    )
    task = SimpleNamespace(
        id=task_id,
        assignee_user_id=planned_user_id,
        status=TaskStatus.TASK_LOCKED,
        current_work_artifact_id=None,
        locked_at=datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
        submitted_at=None,
        task_step=TaskStep.TASK_STARTED,
    )
    response = AssignmentPreviewResponse.model_construct(
        block=SimpleNamespace(),
        task_rows=[
            AssignmentPreviewTaskRow(
                case_id="CASE-00307",
                case_uuid=case_id,
                case_display_name="Case 307",
                procedure_date=datetime(2030, 3, 19, 12, 0, tzinfo=UTC).date(),
                surgical_specialty="General Surgery",
                procedure_name="Preview case",
                case_status=CaseStatus.CASE_PHASE_2_ACTIVE,
                subset_selected=False,
                task_key="anes_b_evaluation",
                label="Anes-B",
                role=StudyRole.B,
                task_id="TASK-00307",
                task_uuid=task_id,
                current_assignee_user_id=planned_user_id,
                planned_assignee_user_id=planned_user_id,
                status="assigned",
            )
        ],
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    _patch_block_planner_assignment_exposure(monkeypatch)
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_is_locked_or_submitted",
        lambda task: task is not None and task.status == TaskStatus.TASK_LOCKED,
    )
    _patch_planner_publish_task_identity(
        monkeypatch, lambda session, case, task: {"case_id": "CASE-00307", "task_id": "TASK-00307"}
    )

    preview = _build_publish_preview(
        session=SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
        ),
        response=response,
        context=context,
        accepted_version_is_stale=False,
    )

    impact_row = preview.impact_rows[0]
    assert impact_row.change_type == "unchanged"
    assert impact_row.apply_policy == "blocked"
    assert impact_row.policy_reason_code == "task_locked_or_submitted"
    assert impact_row.will_queue is False
    assert impact_row.will_publish is False
    assert preview.queued_count == 0
    assert not any(issue.code == "ineligible_reviewer_rows" for issue in preview.issues)
    blocker_issue = next(
        issue for issue in preview.issues if issue.code == "locked_or_submitted_rows"
    )
    assert blocker_issue.severity == "blocker"
    assert blocker_issue.row_scoped is True


def test_publish_accepted_version_queues_reviewer_exposure_invalid_assignments(monkeypatch) -> None:
    case_id = uuid4()
    planned_user_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=302,
        block_id=uuid4(),
    )
    accepted_version = SimpleNamespace(
        id=uuid4(),
        version_number=1,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )
    notifications: list[dict[str, object]] = []
    queue_items: list[dict[str, object]] = []

    _patch_block_planner_assignment_exposure(monkeypatch, patient_care_user_ids={planned_user_id})
    _patch_planner_publish_task_identity(
        monkeypatch, lambda session, case, task: {"case_id": "CASE-00302", "task_id": None}
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.upsert_assignment_queue_item",
        lambda session, **kwargs: (
            queue_items.append(kwargs) or SimpleNamespace(id=uuid4(), **kwargs)
        ),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.resolve_assignment_queue_items",
        lambda session, **kwargs: [],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.create_notification",
        lambda session, **kwargs: notifications.append(kwargs),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.sync_case_state",
        lambda session, case: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.study_now",
        lambda session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.advisory_lock",
        lambda session, lock_key: nullcontext(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [SimpleNamespace(id=planned_user_id)],
    )
    session = SimpleNamespace(add=lambda *args, **kwargs: None, flush=lambda: None)

    result = publish_accepted_version(
        session,
        block=SimpleNamespace(
            id=case.block_id,
            block_id="BLOCK-302",
            phase=BlockStatus.PHASE_2_ACTIVE,
            display_label="B",
        ),
        draft=SimpleNamespace(id=uuid4()),
        accepted_version=accepted_version,
        actor_user_id=None,
        locked_preview_live_version=None,
        context=context,
    )

    assert result.published_count == 0
    assert result.queued_count == 1
    assert queue_items[0]["reason"] == AssignmentQueueReason.RELEASED_FOR_REVIEWER_EXPOSURE
    assert queue_items[0]["metadata"]["source"] == "patient_care_exposure"
    assert queue_items[0]["metadata"]["reason_code"] == "patient_care_exposure"
    assert queue_items[0]["metadata"]["exclusion_source"] == "patient_care_exposure"
    assert queue_items[0]["metadata"]["exclusion_reason_code"] == "patient_care_exposure"
    assert notifications
    action_path = str(notifications[0]["action_path"])
    parsed_action_path = urlparse(action_path)
    query = parse_qs(parsed_action_path.query)
    assert parsed_action_path.path == "/admin/cases"
    assert query["workspace"] == ["browse"]
    assert query["view"] == ["task"]
    assert query["mode"] == ["live"]
    assert query["block_scope"] == ["block"]
    assert query["block_id"] == [str(case.block_id)]
    assert query["admin_queue"] == ["yes"]


def test_block_planner_publish_reloads_context_under_mutation_lock(monkeypatch) -> None:
    block_id = uuid4()
    accepted_version_id = uuid4()
    block = SimpleNamespace(id=block_id, phase=BlockStatus.PHASE_2_QUEUE, intake_enabled=False)
    draft = SimpleNamespace(id=uuid4())
    preview_snapshot = SimpleNamespace(id=uuid4())
    accepted_version = SimpleNamespace(
        id=accepted_version_id,
        version_number=2,
        exclusions_json={},
        planner_inputs_json={
            "planner_fingerprint": {"hash": "current"},
            "scoring_weights": {},
        },
        planned_assignments_json={},
    )
    context = BlockPlannerContext(
        cases=[],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )
    publish_response = SimpleNamespace(published_count=0, queued_count=0)
    publish_result = SimpleNamespace(response=publish_response, affected_block_ids=(block_id,))
    lock_held = False
    events: list[str] = []

    class FakeSession:
        def expire_all(self):
            assert lock_held
            events.append("expire_all")

        def get(self, model, identity):
            assert lock_held
            assert model is StudyBlock
            assert identity == block_id
            events.append("reload_block")
            return block

    @contextmanager
    def recording_advisory_lock(session, lock_key):
        nonlocal lock_held
        assert lock_key == block_planner_mutation_lock_key(block_id)
        assert not lock_held
        lock_held = True
        events.append("lock_enter")
        try:
            yield
        finally:
            events.append("lock_exit")
            lock_held = False

    def load_context(session, *, block):
        assert lock_held
        events.append("load_context")
        return context

    def require_preview(session, *, block):
        assert lock_held
        events.append("require_preview")
        return preview_snapshot

    def require_draft(session, *, block, context, preview_snapshot, stale_message=None):
        assert lock_held
        events.append("require_draft")
        return draft

    def planner_state(session, **kwargs):
        assert lock_held
        events.append("planner_state")
        return SimpleNamespace(
            selected_accepted_version=accepted_version,
            planner_fingerprint={"hash": "current", "payload": {"scoring_weights": {}}},
        )

    def publish(session, **kwargs):
        assert lock_held
        assert kwargs["block"] is block
        assert kwargs["context"] is context
        assert kwargs["locked_preview_live_version"] == PlannerPublishLiveVersion(
            id=accepted_version_id,
            version_number=2,
        )
        events.append("publish")
        return publish_result

    def refresh_phase(session, *, block_id):
        assert lock_held
        assert block_id == block.id
        events.append("refresh_phase")

    monkeypatch.setattr(block_planner_service, "advisory_lock", recording_advisory_lock)
    monkeypatch.setattr(block_planner_service, "_load_block_context", load_context)
    monkeypatch.setattr(
        block_planner_service,
        "_require_current_preview_snapshot_for_planner_mutation",
        require_preview,
    )
    monkeypatch.setattr(
        block_planner_service,
        "_require_existing_current_planner_draft",
        require_draft,
    )
    monkeypatch.setattr(block_planner_service, "_planner_state", planner_state)
    monkeypatch.setattr(
        block_planner_service,
        "build_planner_response_from_plan",
        lambda session, **kwargs: SimpleNamespace(),
    )
    monkeypatch.setattr(
        block_planner_service,
        "build_publish_preview_for_response",
        lambda session, **kwargs: SimpleNamespace(
            live_version_id=accepted_version_id,
            live_version_number=2,
        ),
    )
    monkeypatch.setattr(block_planner_service, "_publish_accepted_version_result", publish)
    monkeypatch.setattr(block_planner_service, "refresh_block_phase_by_id", refresh_phase)

    result = block_planner_service.publish_accepted_version(
        FakeSession(),
        block=block,
        actor_user_id=None,
        accepted_version_id=accepted_version_id,
    )

    assert result is publish_response
    assert events == [
        "lock_enter",
        "expire_all",
        "reload_block",
        "require_preview",
        "load_context",
        "require_draft",
        "planner_state",
        "publish",
        "refresh_phase",
        "lock_exit",
    ]


def test_block_planner_publish_rejects_stale_selected_version_before_executor(
    monkeypatch,
) -> None:
    block_id = uuid4()
    accepted_version_id = uuid4()
    block = SimpleNamespace(id=block_id, phase=BlockStatus.PHASE_2_QUEUE, intake_enabled=False)
    draft = SimpleNamespace(id=uuid4())
    preview_snapshot = SimpleNamespace(id=uuid4())
    accepted_version = SimpleNamespace(
        id=accepted_version_id,
        version_number=2,
        exclusions_json={},
        planner_inputs_json={"planner_fingerprint": {"hash": "old"}},
        planned_assignments_json={},
    )
    context = BlockPlannerContext(
        cases=[],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    monkeypatch.setattr(
        block_planner_service,
        "_require_current_preview_snapshot_for_planner_mutation",
        lambda session, *, block: preview_snapshot,
    )
    monkeypatch.setattr(
        block_planner_service,
        "_load_block_context",
        lambda *args, **kwargs: context,
    )
    monkeypatch.setattr(
        block_planner_service,
        "_require_existing_current_planner_draft",
        lambda *args, **kwargs: draft,
    )
    monkeypatch.setattr(
        block_planner_service,
        "_planner_state",
        lambda *args, **kwargs: SimpleNamespace(
            selected_accepted_version=accepted_version,
            planner_fingerprint={"hash": "current", "payload": {"scoring_weights": {}}},
        ),
    )
    monkeypatch.setattr(
        block_planner_service,
        "build_planner_response_from_plan",
        lambda *args, **kwargs: SimpleNamespace(),
    )
    monkeypatch.setattr(
        block_planner_service,
        "build_publish_preview_for_response",
        lambda *args, **kwargs: SimpleNamespace(
            live_version_id=None,
            live_version_number=None,
        ),
    )
    monkeypatch.setattr(
        block_planner_service,
        "_publish_accepted_version_result",
        lambda *args, **kwargs: pytest.fail("stale accepted version should not publish"),
    )

    with pytest.raises(DomainConflictError, match="accepted assignment version is stale"):
        block_planner_service._publish_accepted_version_result_unlocked(
            SimpleNamespace(),
            block=block,
            actor_user_id=None,
            accepted_version_id=accepted_version_id,
        )


def test_block_planner_accept_rejects_stale_preview_without_refresh(monkeypatch) -> None:
    block = SimpleNamespace(id=uuid4())

    monkeypatch.setattr(
        block_planner_service,
        "get_block_preview",
        lambda *args, **kwargs: SimpleNamespace(is_stale=True),
    )
    monkeypatch.setattr(
        block_planner_service,
        "ensure_current_block_preview",
        lambda *args, **kwargs: pytest.fail("accept should not refresh stale preview"),
    )
    monkeypatch.setattr(
        block_planner_service,
        "_ensure_current_planner_draft",
        lambda *args, **kwargs: pytest.fail("accept should not refresh stale draft"),
    )
    monkeypatch.setattr(
        block_planner_service,
        "_load_block_context",
        lambda *args, **kwargs: pytest.fail("stale preview should stop before context load"),
    )

    with pytest.raises(DomainConflictError, match="Assignment preview is stale"):
        block_planner_service._accept_working_draft_unlocked(
            SimpleNamespace(),
            block=block,
            actor_user_id=None,
            payload=SimpleNamespace(
                reviewed_working_draft_id=uuid4(),
                reviewed_working_draft_token="stale",
            ),
        )


def test_block_planner_reset_rejects_stale_accepted_version_before_persist(
    monkeypatch,
) -> None:
    accepted_version_id = uuid4()
    block = SimpleNamespace(id=uuid4())
    draft = SimpleNamespace(id=uuid4())
    preview_snapshot = SimpleNamespace(id=uuid4())
    accepted_version = SimpleNamespace(
        id=accepted_version_id,
        planner_inputs_json={"planner_fingerprint": {"hash": "old"}},
        planned_assignments_json={},
    )
    context = BlockPlannerContext(
        cases=[],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    monkeypatch.setattr(
        block_planner_service,
        "_require_current_preview_snapshot_for_planner_mutation",
        lambda session, *, block: preview_snapshot,
    )
    monkeypatch.setattr(
        block_planner_service,
        "study_now",
        lambda session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        block_planner_service,
        "get_selected_block_planning_accepted_version",
        lambda *args, **kwargs: accepted_version,
    )
    monkeypatch.setattr(
        block_planner_service,
        "_load_block_context",
        lambda *args, **kwargs: context,
    )
    monkeypatch.setattr(
        block_planner_service,
        "_require_existing_current_planner_draft",
        lambda *args, **kwargs: draft,
    )
    monkeypatch.setattr(
        block_planner_service,
        "_current_restriction_exclusions_json",
        lambda *args, **kwargs: {},
    )
    monkeypatch.setattr(
        block_planner_service,
        "_restored_planner_inputs_for_current_restrictions",
        lambda *args, **kwargs: {},
    )
    monkeypatch.setattr(
        block_planner_service,
        "_planner_state",
        lambda *args, **kwargs: SimpleNamespace(
            selected_accepted_version=accepted_version,
            planner_fingerprint={"hash": "current", "payload": {"scoring_weights": {}}},
        ),
    )
    monkeypatch.setattr(
        block_planner_service,
        "_persist_working_draft_state",
        lambda *args, **kwargs: pytest.fail("stale accepted version should not persist"),
    )

    with pytest.raises(DomainConflictError, match="accepted assignment version is stale"):
        block_planner_service._reset_block_planner_unlocked(
            SimpleNamespace(),
            block=block,
            actor_user_id=None,
            payload=SimpleNamespace(accepted_version_id=accepted_version_id),
        )


@pytest.mark.parametrize(
    ("phase", "intake_enabled", "expected_message"),
    [
        (BlockStatus.PHASE_1_ACTIVE, False, "Phase 2 queue or active blocks"),
        (BlockStatus.PHASE_2_QUEUE, True, "Anes-A intake is closed"),
        (BlockStatus.COMPLETE, False, "Phase 2 queue or active blocks"),
    ],
)
def test_block_planner_publish_rejects_lifecycle_active_blocks(
    monkeypatch,
    phase: BlockStatus,
    intake_enabled: bool,
    expected_message: str,
) -> None:
    block_id = uuid4()
    block = SimpleNamespace(
        id=block_id,
        block_id="BLOCK-LIFECYCLE",
        phase=phase,
        intake_enabled=intake_enabled,
    )

    class FakeSession:
        def flush(self):
            return None

        def expire_all(self):
            return None

        def get(self, model, identity):
            assert model is StudyBlock
            assert identity == block_id
            return block

    monkeypatch.setattr(block_planner_service, "advisory_lock", lambda *args: nullcontext())
    monkeypatch.setattr(
        block_planner_service,
        "_load_block_context",
        lambda *args, **kwargs: pytest.fail("publish should stop before loading planner context"),
    )

    with pytest.raises(DomainConflictError, match=expected_message):
        block_planner_service.publish_accepted_version(
            FakeSession(),
            block=block,
            actor_user_id=None,
            accepted_version_id=uuid4(),
        )


def test_publish_accepted_version_rejects_planner_invariant_violations() -> None:
    case_id = uuid4()
    anes_a_user_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=308,
        anes_a_user_id=anes_a_user_id,
        block_id=uuid4(),
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    with pytest.raises(DomainConflictError, match="planner invariants"):
        publish_accepted_version(
            SimpleNamespace(),
            block=SimpleNamespace(
                id=case.block_id,
                block_id="BLOCK-308",
                phase=BlockStatus.PHASE_2_ACTIVE,
                display_label="B",
            ),
            draft=SimpleNamespace(id=uuid4()),
            accepted_version=SimpleNamespace(
                id=uuid4(),
                version_number=1,
                planned_assignments_json={str(case_id): {"anes_b_evaluation": str(anes_a_user_id)}},
            ),
            actor_user_id=None,
            locked_preview_live_version=None,
            context=context,
        )


def test_publish_accepted_version_queues_ineligible_assignments(monkeypatch) -> None:
    case_id = uuid4()
    planned_user_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=305,
        block_id=uuid4(),
    )
    accepted_version = SimpleNamespace(
        id=uuid4(),
        version_number=1,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
        published_at=None,
        published_by_user_id=None,
        updated_at=None,
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )
    queue_items: list[dict[str, object]] = []

    _patch_block_planner_assignment_exposure(monkeypatch)
    _patch_planner_publish_task_identity(
        monkeypatch, lambda session, case, task: {"case_id": "CASE-00305", "task_id": "TASK-00305"}
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.upsert_assignment_queue_item",
        lambda session, **kwargs: (
            queue_items.append(kwargs) or SimpleNamespace(id=uuid4(), **kwargs)
        ),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.create_notification",
        lambda session, **kwargs: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.sync_case_state",
        lambda session, case: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.study_now",
        lambda session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.advisory_lock",
        lambda session, lock_key: nullcontext(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [],
    )
    added_rows: list[object] = []
    session = SimpleNamespace(add=added_rows.append, flush=lambda *args, **kwargs: None)
    draft = SimpleNamespace(id=uuid4(), base_accepted_version_id=None)

    result = publish_accepted_version(
        session,
        block=SimpleNamespace(
            id=case.block_id,
            block_id="BLOCK-305",
            phase=BlockStatus.PHASE_2_ACTIVE,
            display_label="B",
        ),
        draft=draft,
        accepted_version=accepted_version,
        actor_user_id=None,
        locked_preview_live_version=None,
        context=context,
    )

    assert result.published_count == 0
    assert result.queued_count == 1
    assert result.live_version_id == accepted_version.id
    assert accepted_version.published_at == datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    assert draft.base_accepted_version_id == accepted_version.id
    queued_task = next(row for row in added_rows if isinstance(row, Task))
    assert queued_task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert queue_items
    assert queue_items[0]["reason"] == AssignmentQueueReason.INELIGIBLE_REVIEWER


def test_publish_accepted_version_preserves_live_version_unassigned_noop(
    monkeypatch,
) -> None:
    case_id = uuid4()
    block_id = uuid4()
    live_version_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=306,
        block_id=block_id,
    )
    accepted_version = SimpleNamespace(
        id=uuid4(),
        version_number=1,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": None}},
        published_at=None,
        published_by_user_id=None,
        updated_at=None,
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.upsert_assignment_queue_item",
        lambda session, **kwargs: pytest.fail("unchanged unassigned live row was queued"),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.resolve_assignment_queue_items",
        lambda session, **kwargs: pytest.fail("unchanged unassigned live row was resolved"),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.sync_case_state",
        lambda session, case: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.study_now",
        lambda session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.advisory_lock",
        lambda session, lock_key: nullcontext(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.log_system_event",
        lambda session, **kwargs: None,
    )
    session = SimpleNamespace(add=lambda *args, **kwargs: None, flush=lambda: None)
    draft = SimpleNamespace(id=uuid4())
    locked_preview_live_version = PlannerPublishLiveVersion(
        id=live_version_id,
        version_number=7,
    )

    plan = build_planner_publish_plan(
        session,
        block=SimpleNamespace(id=block_id),
        accepted_version=accepted_version,
        context=context,
        live_version=locked_preview_live_version,
    )
    assert len(plan.rows) == 1
    assert plan.rows[0].assignment.change_type == "unchanged"
    assert plan.rows[0].constraints.is_unassignable is True
    assert plan.rows[0].action.kind == "noop_unchanged"

    result = publish_accepted_version(
        session,
        block=SimpleNamespace(
            id=block_id,
            block_id="BLOCK-306",
            phase=BlockStatus.PHASE_2_ACTIVE,
            display_label="B",
        ),
        draft=draft,
        accepted_version=accepted_version,
        actor_user_id=None,
        locked_preview_live_version=locked_preview_live_version,
        context=context,
    )

    assert result.published_count == 0
    assert result.queued_count == 0
    assert result.live_version_id == accepted_version.id


def test_publish_plan_uses_noop_action_for_unchanged_live_unassigned_row(
    monkeypatch,
) -> None:
    case_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=306,
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    _patch_block_planner_assignment_exposure(monkeypatch)
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [],
    )

    plan = build_planner_publish_plan(
        SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={str(case_id): {"anes_b_evaluation": None}},
        ),
        context=context,
        live_version=PlannerPublishLiveVersion(id=uuid4(), version_number=7),
    )

    row = plan.rows[0]
    assert row.assignment.change_type == "unchanged"
    assert row.action.kind == "noop_unchanged"
    assert row.apply_policy == "unchanged"
    assert row.will_queue is False
    assert row.will_publish is False


def test_publish_plan_blocks_when_strict_snapshot_drops_context_assignment(
    monkeypatch,
) -> None:
    case_id = uuid4()
    current_user_id = uuid4()
    planned_user_id = uuid4()
    active_assignment = SimpleNamespace(
        id=uuid4(),
        case_id=case_id,
        role=StudyRole.B,
        assigned_user_id=current_user_id,
        task_id=uuid4(),
    )
    task = SimpleNamespace(
        id=active_assignment.task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=current_user_id,
        status=TaskStatus.TASK_ASSIGNED,
        current_assignment_decision_id=active_assignment.id,
        current_work_artifact_id=None,
        locked_at=None,
        submitted_at=None,
    )
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=309,
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={(case_id, "B"): [active_assignment]},
        active_assignments={(case_id, "B"): active_assignment},
        user_by_id={},
    )

    _patch_block_planner_assignment_exposure(monkeypatch)
    _patch_planner_publish_task_identity(
        monkeypatch,
        lambda session, case, task: {"case_id": "CASE-00309", "task_id": "TASK-00309"},
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [SimpleNamespace(id=planned_user_id)],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.require_current_secondary_task_ownership",
        lambda session, *, task, for_update: TaskOwnershipSnapshot(
            task=task,
            assignment=None,
            artifact=None,
            released_user_id=None,
            source="none",
        ),
    )

    plan = build_planner_publish_plan(
        SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
        ),
        context=context,
        live_version=PlannerPublishLiveVersion(id=uuid4(), version_number=7),
    )

    row = plan.rows[0]
    assert row.action.kind == "block_publish"
    assert row.policy_reason_code == "ownership_resolution_failed"
    assert row.task_state.ownership_resolution_failed is True


def test_publish_plan_blocks_planned_release_when_strict_ownership_fails(
    monkeypatch,
) -> None:
    case_id = uuid4()
    current_user_id = uuid4()
    active_assignment = SimpleNamespace(
        id=uuid4(),
        case_id=case_id,
        role=StudyRole.B,
        assigned_user_id=current_user_id,
        task_id=uuid4(),
    )
    task = SimpleNamespace(
        id=active_assignment.task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=current_user_id,
        status=TaskStatus.TASK_ASSIGNED,
        current_assignment_decision_id=active_assignment.id,
        current_work_artifact_id=None,
        locked_at=None,
        submitted_at=None,
    )
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=310,
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={(case_id, "B"): [active_assignment]},
        active_assignments={(case_id, "B"): active_assignment},
        user_by_id={},
    )

    _patch_block_planner_assignment_exposure(monkeypatch)
    _patch_planner_publish_task_identity(
        monkeypatch,
        lambda session, case, task: {"case_id": "CASE-00310", "task_id": "TASK-00310"},
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [],
    )

    def fail_strict_ownership(*args, **kwargs):
        raise DomainInvariantError("strict ownership drift")

    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.require_current_secondary_task_ownership",
        fail_strict_ownership,
    )

    plan = build_planner_publish_plan(
        SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={str(case_id): {"anes_b_evaluation": None}},
        ),
        context=context,
        live_version=PlannerPublishLiveVersion(id=uuid4(), version_number=7),
    )

    row = plan.rows[0]
    assert row.assignment.change_type == "release"
    assert row.action.kind == "block_publish"
    assert row.policy_reason_code == "ownership_resolution_failed"
    assert row.task_state.ownership_resolution_failed is True
    assert row.task_state.ownership_resolution_issue == "strict ownership drift"


def test_publish_plan_reassignment_resolves_missing_context_assignment_from_strict_snapshot(
    monkeypatch,
) -> None:
    case_id = uuid4()
    current_user_id = uuid4()
    planned_user_id = uuid4()
    task_id = uuid4()
    artifact_id = uuid4()
    snapshot_assignment = SimpleNamespace(
        id=uuid4(),
        case_id=case_id,
        role=StudyRole.B,
        assigned_user_id=current_user_id,
        task_id=task_id,
        task_work_artifact_id=artifact_id,
    )
    task = SimpleNamespace(
        id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=current_user_id,
        status=TaskStatus.TASK_ASSIGNED,
        current_assignment_decision_id=snapshot_assignment.id,
        current_work_artifact_id=artifact_id,
        locked_at=None,
        submitted_at=None,
    )
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=311,
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={(case_id, "B"): [snapshot_assignment]},
        active_assignments={},
        user_by_id={},
    )
    strict_calls: list[object] = []

    _patch_block_planner_assignment_exposure(monkeypatch)
    _patch_planner_publish_task_identity(
        monkeypatch,
        lambda session, case, task: {"case_id": "CASE-00311", "task_id": "TASK-00311"},
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [SimpleNamespace(id=planned_user_id)],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_is_locked_or_submitted",
        lambda task: False,
    )

    def strict_ownership(session, *, task, for_update=False):
        _ = session, for_update
        strict_calls.append(task)
        return TaskOwnershipSnapshot(
            task=task,
            assignment=snapshot_assignment,
            artifact=SimpleNamespace(id=artifact_id),
            released_user_id=current_user_id,
            source="current_pointer",
        )

    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.require_current_secondary_task_ownership",
        strict_ownership,
    )

    plan = build_planner_publish_plan(
        SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
        ),
        context=context,
        live_version=PlannerPublishLiveVersion(id=uuid4(), version_number=7),
    )

    row = plan.rows[0]
    assert strict_calls == [task]
    assert row.assignment.change_type == "reassign"
    assert row.action.kind == "publish_assignment"
    assert row.task_state.active_assignment is snapshot_assignment
    assert row.task_state.ownership_resolution_failed is False


def test_publish_plan_release_blocks_when_context_assignment_missing_and_strict_fails(
    monkeypatch,
) -> None:
    case_id = uuid4()
    current_user_id = uuid4()
    task_id = uuid4()
    task = SimpleNamespace(
        id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=current_user_id,
        status=TaskStatus.TASK_ASSIGNED,
        current_assignment_decision_id=uuid4(),
        current_work_artifact_id=None,
        locked_at=None,
        submitted_at=None,
    )
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=312,
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )
    strict_calls: list[object] = []

    _patch_block_planner_assignment_exposure(monkeypatch)
    _patch_planner_publish_task_identity(
        monkeypatch,
        lambda session, case, task: {"case_id": "CASE-00312", "task_id": "TASK-00312"},
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [],
    )

    def fail_strict_ownership(session, *, task, for_update=False):
        _ = session, for_update
        strict_calls.append(task)
        raise DomainInvariantError("missing live assignment")

    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.require_current_secondary_task_ownership",
        fail_strict_ownership,
    )

    plan = build_planner_publish_plan(
        SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={str(case_id): {"anes_b_evaluation": None}},
        ),
        context=context,
        live_version=PlannerPublishLiveVersion(id=uuid4(), version_number=7),
    )

    row = plan.rows[0]
    assert strict_calls == [task]
    assert row.assignment.change_type == "release"
    assert row.action.kind == "block_publish"
    assert row.policy_reason_code == "ownership_resolution_failed"
    assert row.task_state.ownership_resolution_failed is True
    assert row.task_state.ownership_resolution_issue == "missing live assignment"
    assert row.will_queue is False


def test_publish_accepted_version_resolves_queue_for_unchanged_live_assignment(
    monkeypatch,
) -> None:
    case_id = uuid4()
    block_id = uuid4()
    planned_user_id = uuid4()
    task_id = uuid4()
    active_assignment = SimpleNamespace(
        id=uuid4(),
        case_id=case_id,
        role=StudyRole.B,
        assigned_user_id=planned_user_id,
    )
    task = SimpleNamespace(
        id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=planned_user_id,
        status=TaskStatus.TASK_ASSIGNED,
        current_assignment_decision_id=active_assignment.id,
        current_work_artifact_id=None,
        locked_at=None,
        submitted_at=None,
        task_step=TaskStep.TASK_STARTED,
    )
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=307,
        block_id=block_id,
    )
    accepted_version = SimpleNamespace(
        id=uuid4(),
        version_number=1,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
        published_at=None,
        published_by_user_id=None,
        updated_at=None,
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={(case_id, "B"): [active_assignment]},
        active_assignments={(case_id, "B"): active_assignment},
        user_by_id={},
    )
    resolved_calls: list[dict[str, object]] = []

    _patch_block_planner_assignment_exposure(monkeypatch)
    _patch_planner_publish_task_identity(
        monkeypatch,
        lambda session, case, task: {"case_id": "CASE-00307", "task_id": "TASK-00307"},
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [SimpleNamespace(id=planned_user_id)],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.require_current_secondary_task_ownership",
        lambda *args, **kwargs: pytest.fail(
            "unchanged live assignment should not require strict ownership resolution"
        ),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.resolve_assignment_queue_items",
        lambda session, **kwargs: resolved_calls.append(kwargs) or [],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.upsert_assignment_queue_item",
        lambda session, **kwargs: pytest.fail("unchanged live assignment was queued"),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.sync_case_state",
        lambda session, case: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.study_now",
        lambda session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.advisory_lock",
        lambda session, lock_key: nullcontext(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.log_system_event",
        lambda session, **kwargs: None,
    )

    result = publish_accepted_version(
        SimpleNamespace(add=lambda *args, **kwargs: None, flush=lambda: None),
        block=SimpleNamespace(
            id=block_id,
            block_id="BLOCK-307",
            phase=BlockStatus.PHASE_2_ACTIVE,
            display_label="B",
        ),
        draft=SimpleNamespace(id=uuid4()),
        accepted_version=accepted_version,
        actor_user_id=None,
        locked_preview_live_version=PlannerPublishLiveVersion(id=uuid4(), version_number=7),
        context=context,
    )

    assert result.published_count == 0
    assert result.queued_count == 0
    assert resolved_calls == [
        {
            "case_id": case_id,
            "role": StudyRole.B,
            "resolved_by_snapshot_id": accepted_version.id,
            "metadata": {"resolution": "unchanged_live_assignment"},
        }
    ]


def test_publish_accepted_version_releases_unchanged_ineligible_live_assignment(
    monkeypatch,
) -> None:
    case_id = uuid4()
    block_id = uuid4()
    planned_user_id = uuid4()
    task_id = uuid4()
    artifact_id = uuid4()
    active_assignment = SimpleNamespace(
        id=uuid4(),
        case_id=case_id,
        role=StudyRole.B,
        assigned_user_id=planned_user_id,
        task_id=task_id,
        task_work_artifact_id=artifact_id,
        released_at=None,
        ownership_ended_at=None,
        ownership_end_reason=None,
        override_reason=None,
        updated_at=None,
    )
    task = SimpleNamespace(
        id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=planned_user_id,
        status=TaskStatus.TASK_ASSIGNED,
        started_at=None,
        opened_at=None,
        locked_at=None,
        submitted_at=None,
        task_step=TaskStep.TASK_STARTED,
        questionnaire_started_at=None,
        draft_version=0,
        manual_chart_review_completed_at=None,
        initial_plan_completed_at=None,
        chat_ehr_chart_review_completed_at=None,
        updated_plan_completed_at=None,
        current_work_artifact_id=artifact_id,
        current_assignment_decision_id=active_assignment.id,
        due_at=datetime(2030, 3, 21, 12, 0, tzinfo=UTC),
        updated_at=None,
    )
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=306,
        block_id=block_id,
    )
    accepted_version = SimpleNamespace(
        id=uuid4(),
        version_number=1,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={(case_id, "B"): [active_assignment]},
        active_assignments={(case_id, "B"): active_assignment},
        user_by_id={},
    )
    queue_items: list[dict[str, object]] = []
    released_tasks: list[object] = []

    _patch_block_planner_assignment_exposure(monkeypatch)
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_is_locked_or_submitted",
        lambda task: False,
    )
    _patch_planner_publish_task_identity(
        monkeypatch, lambda session, case, task: {"case_id": "CASE-00306", "task_id": "TASK-00306"}
    )
    ownership_snapshot = TaskOwnershipSnapshot(
        task=task,
        assignment=active_assignment,
        artifact=SimpleNamespace(id=artifact_id),
        released_user_id=planned_user_id,
        source="current_pointer",
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.require_current_secondary_task_ownership",
        lambda session, *, task, for_update=False: ownership_snapshot,
    )
    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.require_current_secondary_task_ownership",
        lambda session, *, task, for_update=False: ownership_snapshot,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.upsert_assignment_queue_item",
        lambda session, **kwargs: (
            queue_items.append(kwargs) or SimpleNamespace(id=uuid4(), **kwargs)
        ),
    )

    def _fake_release_for_queue(
        session,
        *,
        task,
        assignment,
        reason,
        timer_snapshot,
        occurred_at,
        actor_user_id,
    ):
        _ = session, timer_snapshot, actor_user_id
        assignment.released_at = occurred_at
        assignment.ownership_ended_at = occurred_at
        assignment.ownership_end_reason = AssignmentOwnershipEndReason.RELEASED
        assignment.override_reason = reason
        assignment.updated_at = occurred_at
        task.assignee_user_id = None
        task.status = TaskStatus.TASK_NEEDS_REASSIGNMENT
        task.due_at = None
        released_tasks.append(task)
        return assignment

    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.release_task_ownership_for_queue",
        _fake_release_for_queue,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.resolve_assignment_queue_items",
        lambda session, **kwargs: pytest.fail("unchanged ineligible assignment resolved"),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.create_notification",
        lambda session, **kwargs: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.sync_case_state",
        lambda session, case: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.study_now",
        lambda session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.advisory_lock",
        lambda session, lock_key: nullcontext(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.log_system_event",
        lambda session, **kwargs: None,
    )
    session = SimpleNamespace(add=lambda *args, **kwargs: None, flush=lambda: None)
    draft = SimpleNamespace(id=uuid4())

    result = publish_accepted_version(
        session,
        block=SimpleNamespace(
            id=block_id,
            block_id="BLOCK-306",
            phase=BlockStatus.PHASE_2_ACTIVE,
            display_label="B",
        ),
        draft=draft,
        accepted_version=accepted_version,
        actor_user_id=None,
        locked_preview_live_version=None,
        context=context,
    )

    assert result.published_count == 0
    assert result.queued_count == 1
    assert active_assignment.released_at == datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    assert active_assignment.ownership_ended_at == active_assignment.released_at
    assert active_assignment.ownership_end_reason == AssignmentOwnershipEndReason.RELEASED
    assert active_assignment.override_reason == AssignmentQueueReason.INELIGIBLE_REVIEWER
    assert task.assignee_user_id is None
    assert task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert task.due_at is None
    assert released_tasks == [task]
    assert queue_items[0]["reason"] == AssignmentQueueReason.INELIGIBLE_REVIEWER
    assert queue_items[0]["source_assignment_decision_id"] == active_assignment.id
    assert result.live_version_id == accepted_version.id
    assert accepted_version.published_at == datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    assert draft.base_accepted_version_id == accepted_version.id


def test_publish_accepted_version_blocks_locked_unchanged_ineligible_live_assignment(
    monkeypatch,
) -> None:
    case_id = uuid4()
    block_id = uuid4()
    planned_user_id = uuid4()
    task_id = uuid4()
    active_assignment = SimpleNamespace(
        id=uuid4(),
        case_id=case_id,
        role=StudyRole.B,
        assigned_user_id=planned_user_id,
        released_at=None,
        ownership_ended_at=None,
        ownership_end_reason=None,
        override_reason=None,
        updated_at=None,
    )
    task = SimpleNamespace(
        id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=planned_user_id,
        status=TaskStatus.TASK_LOCKED,
        started_at=None,
        opened_at=None,
        locked_at=datetime(2030, 3, 20, 11, 0, tzinfo=UTC),
        submitted_at=None,
        task_step=TaskStep.TASK_STARTED,
        questionnaire_started_at=None,
        draft_version=0,
        manual_chart_review_completed_at=None,
        initial_plan_completed_at=None,
        chat_ehr_chart_review_completed_at=None,
        updated_plan_completed_at=None,
        current_work_artifact_id=None,
        current_assignment_decision_id=active_assignment.id,
        due_at=datetime(2030, 3, 21, 12, 0, tzinfo=UTC),
        updated_at=None,
    )
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=307,
        block_id=block_id,
    )
    accepted_version = SimpleNamespace(
        id=uuid4(),
        version_number=1,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={(case_id, "B"): [active_assignment]},
        active_assignments={(case_id, "B"): active_assignment},
        user_by_id={},
    )

    _patch_block_planner_assignment_exposure(monkeypatch)
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_is_locked_or_submitted",
        lambda task: task is not None and task.status == TaskStatus.TASK_LOCKED,
    )
    _patch_planner_publish_task_identity(
        monkeypatch, lambda session, case, task: {"case_id": "CASE-00307", "task_id": "TASK-00307"}
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.upsert_assignment_queue_item",
        lambda session, **kwargs: pytest.fail("locked unchanged invalid assignment was queued"),
    )
    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.release_task_ownership_for_queue",
        lambda *args, **kwargs: pytest.fail("locked unchanged invalid assignment was released"),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.resolve_assignment_queue_items",
        lambda session, **kwargs: pytest.fail("locked blocked assignment was resolved"),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.sync_case_state",
        lambda session, case: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.study_now",
        lambda session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.advisory_lock",
        lambda session, lock_key: nullcontext(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.log_system_event",
        lambda session, **kwargs: None,
    )

    with pytest.raises(DomainConflictError, match="blocking publish issues"):
        publish_accepted_version(
            SimpleNamespace(add=lambda *args, **kwargs: None, flush=lambda: None),
            block=SimpleNamespace(id=block_id),
            draft=SimpleNamespace(id=uuid4()),
            accepted_version=accepted_version,
            actor_user_id=None,
            locked_preview_live_version=None,
            context=context,
        )

    assert active_assignment.released_at is None
    assert active_assignment.ownership_ended_at is None
    assert task.assignee_user_id == planned_user_id
    assert task.status == TaskStatus.TASK_LOCKED
    assert task.due_at == datetime(2030, 3, 21, 12, 0, tzinfo=UTC)


def test_publish_accepted_version_preserves_current_assignment_when_planned_user_invalid(
    monkeypatch,
) -> None:
    case_id = uuid4()
    block_id = uuid4()
    current_user_id = uuid4()
    planned_user_id = uuid4()
    task_id = uuid4()
    artifact_id = uuid4()
    active_assignment = SimpleNamespace(
        id=uuid4(),
        case_id=case_id,
        role=StudyRole.B,
        assigned_user_id=current_user_id,
        task_id=task_id,
        task_work_artifact_id=artifact_id,
        released_at=None,
        ownership_ended_at=None,
        ownership_end_reason=None,
        override_reason=None,
        updated_at=None,
    )
    task = SimpleNamespace(
        id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=current_user_id,
        status=TaskStatus.TASK_ASSIGNED,
        started_at=None,
        opened_at=None,
        locked_at=None,
        submitted_at=None,
        task_step=TaskStep.TASK_STARTED,
        questionnaire_started_at=None,
        draft_version=0,
        current_work_artifact_id=None,
        current_assignment_decision_id=active_assignment.id,
        due_at=datetime(2030, 3, 21, 12, 0, tzinfo=UTC),
        updated_at=None,
    )
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=307,
        block_id=block_id,
    )
    accepted_version = SimpleNamespace(
        id=uuid4(),
        version_number=1,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
        published_at=None,
        published_by_user_id=None,
        updated_at=None,
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={(case_id, "B"): [active_assignment]},
        active_assignments={(case_id, "B"): active_assignment},
        user_by_id={},
    )
    queue_items: list[dict[str, object]] = []

    _patch_block_planner_assignment_exposure(monkeypatch)
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_has_preserved_work",
        lambda session, *, task: True,
    )
    _patch_planner_publish_task_identity(
        monkeypatch, lambda session, case, task: {"case_id": "CASE-00307", "task_id": "TASK-00307"}
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.upsert_assignment_queue_item",
        lambda session, **kwargs: (
            queue_items.append(kwargs) or SimpleNamespace(id=uuid4(), **kwargs)
        ),
    )
    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.reset_secondary_task_for_reassignment",
        lambda session, task: pytest.fail("valid current assignment was reset"),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.create_notification",
        lambda session, **kwargs: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.sync_case_state",
        lambda session, case: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.study_now",
        lambda session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.advisory_lock",
        lambda session, lock_key: nullcontext(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.log_system_event",
        lambda session, **kwargs: None,
    )
    draft = SimpleNamespace(id=uuid4(), base_accepted_version_id=None)

    result = publish_accepted_version(
        SimpleNamespace(add=lambda *args, **kwargs: None, flush=lambda: None),
        block=SimpleNamespace(
            id=block_id,
            block_id="BLOCK-307",
            phase=BlockStatus.PHASE_2_ACTIVE,
            display_label="B",
        ),
        draft=draft,
        accepted_version=accepted_version,
        actor_user_id=None,
        locked_preview_live_version=None,
        context=context,
    )

    assert result.published_count == 0
    assert result.queued_count == 1
    assert result.force_released_task_ids == []
    assert result.force_released_confirmation_keys == []
    assert result.live_version_id == accepted_version.id
    assert accepted_version.published_at == datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    assert draft.base_accepted_version_id == accepted_version.id
    assert active_assignment.ownership_ended_at is None
    assert active_assignment.released_at is None
    assert task.assignee_user_id == current_user_id
    assert task.status == TaskStatus.TASK_ASSIGNED
    assert task.due_at == datetime(2030, 3, 21, 12, 0, tzinfo=UTC)
    assert queue_items[0]["reason"] == AssignmentQueueReason.INELIGIBLE_REVIEWER
    assert queue_items[0]["source_assignment_decision_id"] == active_assignment.id


def test_publish_accepted_version_requires_confirmation_for_started_same_reviewer_invalid_queue(
    monkeypatch,
) -> None:
    case_id = uuid4()
    block_id = uuid4()
    reviewer_id = uuid4()
    task_id = uuid4()
    artifact_id = uuid4()
    active_assignment = SimpleNamespace(
        id=uuid4(),
        case_id=case_id,
        role=StudyRole.B,
        assigned_user_id=reviewer_id,
        task_id=task_id,
        task_work_artifact_id=artifact_id,
        released_at=None,
        ownership_ended_at=None,
        ownership_end_reason=None,
        override_reason=None,
        updated_at=None,
    )
    task = SimpleNamespace(
        id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=reviewer_id,
        status=TaskStatus.TASK_ASSIGNED,
        started_at=datetime(2030, 3, 20, 11, 30, tzinfo=UTC),
        opened_at=None,
        locked_at=None,
        submitted_at=None,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        questionnaire_started_at=datetime(2030, 3, 20, 11, 35, tzinfo=UTC),
        draft_version=1,
        current_work_artifact_id=artifact_id,
        current_assignment_decision_id=active_assignment.id,
        due_at=datetime(2030, 3, 21, 12, 0, tzinfo=UTC),
        updated_at=None,
    )
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=308,
        block_id=block_id,
    )
    accepted_version = SimpleNamespace(
        id=uuid4(),
        version_number=1,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": str(reviewer_id)}},
        published_at=None,
        published_by_user_id=None,
        updated_at=None,
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={(case_id, "B"): [active_assignment]},
        active_assignments={(case_id, "B"): active_assignment},
        user_by_id={},
    )
    queue_items: list[dict[str, object]] = []
    ownership_snapshot = TaskOwnershipSnapshot(
        task=task,
        assignment=active_assignment,
        artifact=SimpleNamespace(id=artifact_id),
        released_user_id=reviewer_id,
        source="current_pointer",
    )
    confirmation_key = force_release_confirmation_key_for_snapshot(ownership_snapshot)

    _patch_block_planner_assignment_exposure(monkeypatch)
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_has_preserved_work",
        lambda session, *, task: True,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_is_locked_or_submitted",
        lambda task: False,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.require_current_secondary_task_ownership",
        lambda session, *, task, for_update=False: ownership_snapshot,
    )
    _patch_planner_publish_task_identity(
        monkeypatch, lambda session, case, task: {"case_id": "CASE-00308", "task_id": "TASK-00308"}
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.upsert_assignment_queue_item",
        lambda session, **kwargs: (
            queue_items.append(kwargs) or SimpleNamespace(id=uuid4(), **kwargs)
        ),
    )
    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.release_task_ownership_for_queue",
        lambda *args, **kwargs: pytest.fail("unconfirmed started assignment was released"),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.create_notification",
        lambda session, **kwargs: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.sync_case_state",
        lambda session, case: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.study_now",
        lambda session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.advisory_lock",
        lambda session, lock_key: nullcontext(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.log_system_event",
        lambda session, **kwargs: None,
    )
    draft = SimpleNamespace(id=uuid4(), base_accepted_version_id=None)

    result = publish_accepted_version(
        SimpleNamespace(add=lambda *args, **kwargs: None, flush=lambda: None),
        block=SimpleNamespace(
            id=block_id,
            block_id="BLOCK-308",
            phase=BlockStatus.PHASE_2_ACTIVE,
            display_label="B",
        ),
        draft=draft,
        accepted_version=accepted_version,
        actor_user_id=None,
        confirmed_force_release_keys=[],
        locked_preview_live_version=None,
        context=context,
    )

    assert confirmation_key is not None
    assert result.published_count == 0
    assert result.queued_count == 1
    assert result.force_released_task_ids == []
    assert result.force_released_confirmation_keys == []
    assert queue_items[0]["reason"] == AssignmentQueueReason.STARTED_TASK_OVERRIDE_REQUIRED
    assert queue_items[0]["source_assignment_decision_id"] == active_assignment.id
    assert active_assignment.released_at is None
    assert active_assignment.ownership_ended_at is None
    assert task.assignee_user_id == reviewer_id
    assert task.status == TaskStatus.TASK_ASSIGNED


def test_publish_accepted_version_confirmed_started_same_reviewer_invalid_queue_releases(
    monkeypatch,
) -> None:
    case_id = uuid4()
    block_id = uuid4()
    reviewer_id = uuid4()
    task_id = uuid4()
    artifact_id = uuid4()
    active_assignment = SimpleNamespace(
        id=uuid4(),
        case_id=case_id,
        role=StudyRole.B,
        assigned_user_id=reviewer_id,
        task_id=task_id,
        task_work_artifact_id=artifact_id,
        released_at=None,
        ownership_ended_at=None,
        ownership_end_reason=None,
        override_reason=None,
        updated_at=None,
    )
    task = SimpleNamespace(
        id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=reviewer_id,
        status=TaskStatus.TASK_ASSIGNED,
        started_at=datetime(2030, 3, 20, 11, 30, tzinfo=UTC),
        opened_at=None,
        locked_at=None,
        submitted_at=None,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        questionnaire_started_at=datetime(2030, 3, 20, 11, 35, tzinfo=UTC),
        draft_version=1,
        current_work_artifact_id=artifact_id,
        current_assignment_decision_id=active_assignment.id,
        due_at=datetime(2030, 3, 21, 12, 0, tzinfo=UTC),
        updated_at=None,
    )
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=308,
        block_id=block_id,
    )
    accepted_version = SimpleNamespace(
        id=uuid4(),
        version_number=1,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": str(reviewer_id)}},
        published_at=None,
        published_by_user_id=None,
        updated_at=None,
    )
    draft = SimpleNamespace(id=uuid4(), base_accepted_version_id=None)
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={(case_id, "B"): [active_assignment]},
        active_assignments={(case_id, "B"): active_assignment},
        user_by_id={},
    )
    queue_items: list[dict[str, object]] = []
    ownership_snapshot = TaskOwnershipSnapshot(
        task=task,
        assignment=active_assignment,
        artifact=SimpleNamespace(id=artifact_id),
        released_user_id=reviewer_id,
        source="current_pointer",
    )
    confirmation_key = force_release_confirmation_key_for_snapshot(ownership_snapshot)
    assert confirmation_key is not None

    _patch_block_planner_assignment_exposure(monkeypatch)
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_has_preserved_work",
        lambda session, *, task: True,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_is_locked_or_submitted",
        lambda task: False,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.require_current_secondary_task_ownership",
        lambda session, *, task, for_update=False: ownership_snapshot,
    )
    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.require_current_secondary_task_ownership",
        lambda session, *, task, for_update=False: ownership_snapshot,
    )
    _patch_planner_publish_task_identity(
        monkeypatch, lambda session, case, task: {"case_id": "CASE-00308", "task_id": "TASK-00308"}
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.upsert_assignment_queue_item",
        lambda session, **kwargs: (
            queue_items.append(kwargs) or SimpleNamespace(id=uuid4(), **kwargs)
        ),
    )

    def release_stub(session, **kwargs):
        _ = session
        assignment = kwargs["assignment"]
        released_task = kwargs["task"]
        assignment.released_at = kwargs["occurred_at"]
        assignment.ownership_ended_at = kwargs["occurred_at"]
        assignment.ownership_end_reason = AssignmentOwnershipEndReason.RELEASED
        assignment.override_reason = kwargs["reason"]
        released_task.assignee_user_id = None
        released_task.current_work_artifact_id = None
        released_task.current_assignment_decision_id = None
        released_task.status = TaskStatus.TASK_NEEDS_REASSIGNMENT
        released_task.due_at = None
        return assignment

    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.release_task_ownership_for_queue",
        release_stub,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.create_notification",
        lambda session, **kwargs: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.sync_case_state",
        lambda session, case: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.study_now",
        lambda session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.advisory_lock",
        lambda session, lock_key: nullcontext(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.log_system_event",
        lambda session, **kwargs: None,
    )

    result = publish_accepted_version(
        SimpleNamespace(add=lambda *args, **kwargs: None, flush=lambda: None),
        block=SimpleNamespace(
            id=block_id,
            block_id="BLOCK-308",
            phase=BlockStatus.PHASE_2_ACTIVE,
            display_label="B",
        ),
        draft=draft,
        accepted_version=accepted_version,
        actor_user_id=None,
        confirmed_force_release_keys=[confirmation_key],
        locked_preview_live_version=None,
        context=context,
    )

    assert result.published_count == 0
    assert result.queued_count == 1
    assert result.force_released_task_ids == ["TASK-00308"]
    assert result.force_released_confirmation_keys == [confirmation_key]
    assert result.live_version_id == accepted_version.id
    assert queue_items[0]["reason"] == AssignmentQueueReason.INELIGIBLE_REVIEWER
    assert queue_items[0]["source_assignment_decision_id"] == active_assignment.id
    assert active_assignment.released_at == datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    assert active_assignment.ownership_ended_at == active_assignment.released_at
    assert active_assignment.ownership_end_reason == AssignmentOwnershipEndReason.RELEASED
    assert task.assignee_user_id is None
    assert task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT


def test_publish_accepted_version_ends_ownership_for_planned_release(monkeypatch) -> None:
    case_id = uuid4()
    block_id = uuid4()
    task_id = uuid4()
    artifact_id = uuid4()
    owner_id = uuid4()
    active_assignment = SimpleNamespace(
        id=uuid4(),
        case_id=case_id,
        role=StudyRole.B,
        assigned_user_id=owner_id,
        task_id=task_id,
        task_work_artifact_id=artifact_id,
        released_at=None,
        ownership_ended_at=None,
        ownership_end_reason=None,
        override_reason=None,
    )
    task = SimpleNamespace(
        id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=owner_id,
        status=TaskStatus.TASK_ASSIGNED,
        current_work_artifact_id=artifact_id,
        current_assignment_decision_id=active_assignment.id,
        due_at=datetime(2030, 3, 21, 12, 0, tzinfo=UTC),
        updated_at=None,
    )
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=304,
        block_id=block_id,
    )
    accepted_version = SimpleNamespace(
        id=uuid4(),
        version_number=1,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": None}},
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={(case_id, "B"): [active_assignment]},
        active_assignments={(case_id, "B"): active_assignment},
        user_by_id={},
    )

    _patch_planner_publish_task_identity(
        monkeypatch, lambda session, case, task: {"case_id": "CASE-00304", "task_id": "TASK-00304"}
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_is_locked_or_submitted",
        lambda task: False,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.upsert_assignment_queue_item",
        lambda session, **kwargs: SimpleNamespace(id=uuid4(), **kwargs),
    )
    ownership_snapshot = SimpleNamespace(
        task=task,
        assignment=active_assignment,
        artifact=SimpleNamespace(id=artifact_id),
        released_user_id=owner_id,
        source="current_pointer",
        issues=(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.require_current_secondary_task_ownership",
        lambda session, *, task, for_update=False: ownership_snapshot,
    )
    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.require_current_secondary_task_ownership",
        lambda session, *, task, for_update=False: ownership_snapshot,
    )

    def release_stub(session, **kwargs):
        _ = session
        assignment = kwargs["assignment"]
        released_task = kwargs["task"]
        assignment.released_at = kwargs["occurred_at"]
        assignment.ownership_ended_at = kwargs["occurred_at"]
        assignment.ownership_end_reason = AssignmentOwnershipEndReason.RELEASED
        assignment.override_reason = kwargs["reason"]
        released_task.assignee_user_id = None
        released_task.current_work_artifact_id = None
        released_task.current_assignment_decision_id = None
        released_task.status = TaskStatus.TASK_NEEDS_REASSIGNMENT
        released_task.due_at = None
        return assignment

    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.release_task_ownership_for_queue",
        release_stub,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.sync_case_state",
        lambda session, case: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.study_now",
        lambda session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.advisory_lock",
        lambda session, lock_key: nullcontext(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.log_system_event",
        lambda session, **kwargs: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.create_notification",
        lambda session, **kwargs: None,
    )

    result = publish_accepted_version(
        SimpleNamespace(add=lambda *args, **kwargs: None, flush=lambda: None),
        block=SimpleNamespace(
            id=block_id,
            block_id="BLOCK-304",
            phase=BlockStatus.PHASE_2_ACTIVE,
            display_label="B",
        ),
        draft=SimpleNamespace(id=uuid4()),
        accepted_version=accepted_version,
        actor_user_id=None,
        locked_preview_live_version=None,
        context=context,
    )

    assert result.published_count == 0
    assert result.queued_count == 1
    assert active_assignment.released_at == datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    assert active_assignment.ownership_ended_at == active_assignment.released_at
    assert active_assignment.ownership_end_reason == AssignmentOwnershipEndReason.RELEASED
    assert active_assignment.override_reason == str(AssignmentQueueReason.AUTO_PUBLISH_UNASSIGNED)


def test_publish_accepted_version_moves_unchanged_carry_forward_case(monkeypatch) -> None:
    case_id = uuid4()
    source_block_id = uuid4()
    target_block_id = uuid4()
    planned_user_id = uuid4()
    task_id = uuid4()
    task = SimpleNamespace(
        id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=planned_user_id,
        status=TaskStatus.TASK_ASSIGNED,
        started_at=None,
        opened_at=None,
        questionnaire_started_at=None,
        draft_version=0,
        locked_at=None,
        submitted_at=None,
        task_step=TaskStep.TASK_STARTED,
        current_work_artifact_id=None,
        current_assignment_decision_id=None,
    )
    active_assignment = SimpleNamespace(
        id=uuid4(),
        case_id=case_id,
        role=StudyRole.B,
        assigned_user_id=planned_user_id,
        task_id=task_id,
        released_at=None,
        ownership_ended_at=None,
        ownership_end_reason=None,
        decided_at=datetime(2030, 3, 19, 12, 0, tzinfo=UTC),
    )
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=309,
        anes_a_user_id=uuid4(),
        block_id=source_block_id,
        accrual_block_id=source_block_id,
        updated_at=datetime(2030, 3, 19, 12, 0, tzinfo=UTC),
    )
    accepted_version = SimpleNamespace(
        id=uuid4(),
        version_number=1,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
        published_at=None,
        published_by_user_id=None,
        updated_at=None,
    )
    draft = SimpleNamespace(id=uuid4(), base_accepted_version_id=None)
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={(case_id, "B"): [active_assignment]},
        active_assignments={(case_id, "B"): active_assignment},
        user_by_id={},
    )
    events: list[dict[str, object]] = []

    _patch_block_planner_assignment_exposure(monkeypatch)
    _patch_planner_publish_task_identity(
        monkeypatch, lambda session, case, task: {"case_id": "CASE-00309", "task_id": "TASK-00309"}
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.resolve_assignment_queue_items",
        lambda session, **kwargs: [],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.sync_case_state",
        lambda session, case: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.log_system_event",
        lambda session, **kwargs: events.append(kwargs),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.create_notification",
        lambda session, **kwargs: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.study_now",
        lambda session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.advisory_lock",
        lambda session, lock_key: nullcontext(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [SimpleNamespace(id=planned_user_id)],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.require_current_secondary_task_ownership",
        lambda *args, **kwargs: pytest.fail(
            "unchanged carry-forward row should not require strict ownership resolution"
        ),
    )

    result = publish_accepted_version_with_result(
        SimpleNamespace(add=lambda *args, **kwargs: None, flush=lambda *args, **kwargs: None),
        block=SimpleNamespace(
            id=target_block_id,
            block_id="BLOCK-309",
            phase=BlockStatus.PHASE_2_ACTIVE,
            display_label="B",
        ),
        draft=draft,
        accepted_version=accepted_version,
        actor_user_id=None,
        locked_preview_live_version=None,
        context=context,
    )

    assert result.response.published_count == 0
    assert result.response.queued_count == 0
    assert result.response.live_version_id == accepted_version.id
    assert result.affected_block_ids == tuple(sorted((source_block_id, target_block_id), key=str))
    assert case.block_id == target_block_id
    assert case.accrual_block_id == source_block_id
    case_events = [event for event in events if event.get("case_id") == case_id]
    assert case_events
    assert case_events[0]["payload"]["role_changes"]["B"]["status"] == "unchanged"
    assert case_events[0]["payload"]["is_carry_forward"] is True
    assert case_events[0]["payload"]["source_block_id"] == str(source_block_id)


def test_publish_accepted_version_ends_ownership_for_reassignment(monkeypatch) -> None:
    case_id = uuid4()
    block_id = uuid4()
    current_user_id = uuid4()
    planned_user_id = uuid4()
    task_id = uuid4()
    artifact_id = uuid4()
    active_assignment = SimpleNamespace(
        id=uuid4(),
        case_id=case_id,
        role=StudyRole.B,
        assigned_user_id=current_user_id,
        task_id=task_id,
        task_work_artifact_id=artifact_id,
        released_at=None,
        ownership_ended_at=None,
        ownership_end_reason=None,
        override_reason=None,
    )
    task = SimpleNamespace(
        id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=current_user_id,
        status=TaskStatus.TASK_ASSIGNED,
        started_at=None,
        opened_at=None,
        locked_at=None,
        submitted_at=None,
        task_step=TaskStep.TASK_STARTED,
        questionnaire_started_at=None,
        draft_version=0,
        manual_chart_review_completed_at=None,
        initial_plan_completed_at=None,
        chat_ehr_chart_review_completed_at=None,
        updated_plan_completed_at=None,
        current_work_artifact_id=artifact_id,
        current_assignment_decision_id=active_assignment.id,
        due_at=None,
        updated_at=None,
    )
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=305,
        block_id=block_id,
    )
    accepted_version = SimpleNamespace(
        id=uuid4(),
        version_number=1,
        planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): task},
        assignments_by_case_role={(case_id, "B"): [active_assignment]},
        active_assignments={(case_id, "B"): active_assignment},
        user_by_id={},
    )

    _patch_block_planner_assignment_exposure(monkeypatch)
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [SimpleNamespace(id=planned_user_id)],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_is_locked_or_submitted",
        lambda task: False,
    )
    _patch_planner_publish_task_identity(
        monkeypatch, lambda session, case, task: {"case_id": "CASE-00305", "task_id": "TASK-00305"}
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.resolve_assignment_queue_items",
        lambda session, **kwargs: [],
    )
    ownership_snapshot = SimpleNamespace(
        task=task,
        assignment=active_assignment,
        artifact=SimpleNamespace(id=artifact_id),
        released_user_id=current_user_id,
        source="current_pointer",
        issues=(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.require_current_secondary_task_ownership",
        lambda session, *, task, for_update=False: ownership_snapshot,
    )
    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.require_current_secondary_task_ownership",
        lambda session, *, task, for_update=False: ownership_snapshot,
    )
    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.reset_secondary_task_for_reassignment",
        lambda session, task: None,
    )

    def release_stub(
        session,
        *,
        task,
        assignment,
        reason,
        timer_snapshot,
        occurred_at,
        actor_user_id,
    ):
        _ = session, timer_snapshot, actor_user_id
        assignment.released_at = occurred_at
        assignment.ownership_ended_at = occurred_at
        assignment.ownership_end_reason = AssignmentOwnershipEndReason.RELEASED
        assignment.override_reason = reason
        task.assignee_user_id = None
        task.current_work_artifact_id = None
        task.current_assignment_decision_id = None
        task.status = TaskStatus.TASK_NEEDS_REASSIGNMENT
        task.due_at = None
        return assignment

    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.release_task_ownership_for_queue",
        release_stub,
    )

    def open_stub_task_work_context(
        session,
        *,
        task,
        owner_user_id,
        assignment_factory,
        **_kwargs,
    ):
        artifact_id = uuid4()
        assignment = assignment_factory(artifact_id)
        task.assignee_user_id = owner_user_id
        task.current_work_artifact_id = artifact_id
        task.current_assignment_decision_id = assignment.id
        return SimpleNamespace(
            task=task,
            artifact=SimpleNamespace(id=artifact_id),
            assignment=assignment,
        )

    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.open_task_work_context",
        open_stub_task_work_context,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.sync_case_state",
        lambda session, case: None,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.study_now",
        lambda session: datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.advisory_lock",
        lambda session, lock_key: nullcontext(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_executor.log_system_event",
        lambda session, **kwargs: None,
    )

    result = publish_accepted_version(
        SimpleNamespace(add=lambda *args, **kwargs: None, flush=lambda: None),
        block=SimpleNamespace(
            id=block_id,
            block_id="BLOCK-305",
            phase=BlockStatus.PHASE_2_ACTIVE,
            display_label="B",
        ),
        draft=SimpleNamespace(id=uuid4()),
        accepted_version=accepted_version,
        actor_user_id=None,
        locked_preview_live_version=None,
        context=context,
    )

    assert result.published_count == 1
    assert result.queued_count == 0
    assert active_assignment.released_at == datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    assert active_assignment.ownership_ended_at == datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    assert active_assignment.ownership_end_reason == AssignmentOwnershipEndReason.RELEASED
    assert active_assignment.override_reason == "planner_publish"


def test_publish_preview_blocks_locked_rows(monkeypatch) -> None:
    case_id = uuid4()
    current_user_id = uuid4()
    planned_user_id = uuid4()
    case = SimpleNamespace(
        id=case_id,
        subset_selected=False,
        public_id_root=303,
        block_id=uuid4(),
    )
    locked_task = StubTask(
        assignee_user_id=current_user_id,
        status=TaskStatus.TASK_LOCKED,
        locked_at=datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
        task_step=TaskStep.SUBMITTED,
    )
    locked_task.current_assignment_decision_id = None
    response = SimpleNamespace(
        live_version=None,
        task_rows=[
            AssignmentPreviewTaskRow(
                case_id="CASE-00303",
                case_uuid=case_id,
                case_display_name="Case 303",
                procedure_date=datetime(2030, 3, 20, 12, 0, tzinfo=UTC).date(),
                surgical_specialty="General Surgery",
                procedure_name="Locked case",
                case_status=CaseStatus.CASE_PHASE_2_ACTIVE,
                subset_selected=False,
                task_key="anes_b_evaluation",
                label="Anes-B",
                role=StudyRole.B,
                task_id="TASK-00303",
                current_assignee_user_id=current_user_id,
                planned_assignee_user_id=planned_user_id,
                status="assigned",
            )
        ],
    )
    context = BlockPlannerContext(
        cases=[case],
        tasks_by_case_role={(case_id, "B"): locked_task},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )

    _patch_block_planner_assignment_exposure(monkeypatch)
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [SimpleNamespace(id=planned_user_id)],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_is_locked_or_submitted",
        lambda task: task is locked_task,
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.require_current_secondary_task_ownership",
        lambda *args, **kwargs: pytest.fail(
            "locked changed row should be classified before strict ownership resolution"
        ),
    )

    preview = _build_publish_preview(
        session=SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={str(case_id): {"anes_b_evaluation": str(planned_user_id)}},
        ),
        response=response,
        context=context,
        accepted_version_is_stale=False,
    )

    impact_row = preview.impact_rows[0]
    assert impact_row.apply_policy == "blocked"
    assert impact_row.policy_reason_code == "task_locked_or_submitted"
    assert preview.hard_blocked_count == 1
    assert preview.publish_gate_status == "blocked"
    assert preview.has_global_blockers is False
    blocker_issue = next(
        issue for issue in preview.issues if issue.code == "locked_or_submitted_rows"
    )
    assert blocker_issue.severity == "blocker"
    assert blocker_issue.row_scoped is True


def test_publish_preview_blocks_mixed_row_scoped_blocker_preview(monkeypatch) -> None:
    locked_case_id = uuid4()
    publishable_case_id = uuid4()
    locked_current_user_id = uuid4()
    locked_planned_user_id = uuid4()
    publishable_planned_user_id = uuid4()
    block_id = uuid4()
    locked_case = SimpleNamespace(
        id=locked_case_id,
        subset_selected=False,
        public_id_root=304,
        block_id=block_id,
    )
    publishable_case = SimpleNamespace(
        id=publishable_case_id,
        subset_selected=False,
        public_id_root=305,
        block_id=block_id,
    )
    locked_task = StubTask(
        assignee_user_id=locked_current_user_id,
        status=TaskStatus.TASK_LOCKED,
        locked_at=datetime(2030, 3, 20, 12, 0, tzinfo=UTC),
        task_step=TaskStep.SUBMITTED,
    )
    response = SimpleNamespace(
        live_version=None,
        task_rows=[
            AssignmentPreviewTaskRow(
                case_id="CASE-00304",
                case_uuid=locked_case_id,
                case_display_name="Case 304",
                procedure_date=datetime(2030, 3, 20, 12, 0, tzinfo=UTC).date(),
                surgical_specialty="General Surgery",
                procedure_name="Locked case",
                case_status=CaseStatus.CASE_PHASE_2_ACTIVE,
                subset_selected=False,
                task_key="anes_b_evaluation",
                label="Anes-B",
                role=StudyRole.B,
                task_id="TASK-00304",
                current_assignee_user_id=locked_current_user_id,
                planned_assignee_user_id=locked_planned_user_id,
                status="assigned",
            ),
            AssignmentPreviewTaskRow(
                case_id="CASE-00305",
                case_uuid=publishable_case_id,
                case_display_name="Case 305",
                procedure_date=datetime(2030, 3, 20, 12, 0, tzinfo=UTC).date(),
                surgical_specialty="General Surgery",
                procedure_name="Publishable case",
                case_status=CaseStatus.CASE_PHASE_2_ACTIVE,
                subset_selected=False,
                task_key="anes_b_evaluation",
                label="Anes-B",
                role=StudyRole.B,
                task_id=None,
                current_assignee_user_id=None,
                planned_assignee_user_id=publishable_planned_user_id,
                status="assigned",
            ),
        ],
    )
    context = BlockPlannerContext(
        cases=[locked_case, publishable_case],
        tasks_by_case_role={(locked_case_id, "B"): locked_task},
        assignments_by_case_role={},
        active_assignments={},
        user_by_id={},
    )
    accepted_version = SimpleNamespace(
        id=uuid4(),
        version_number=1,
        planned_assignments_json={
            str(locked_case_id): {"anes_b_evaluation": str(locked_planned_user_id)},
            str(publishable_case_id): {"anes_b_evaluation": str(publishable_planned_user_id)},
        },
    )

    _patch_block_planner_assignment_exposure(monkeypatch)
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.active_task_restriction_user_ids",
        lambda session, case, task_key: set(),
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan._eligible_users",
        lambda session, role, *, excluded_user_ids: [
            SimpleNamespace(id=locked_planned_user_id),
            SimpleNamespace(id=publishable_planned_user_id),
        ],
    )
    monkeypatch.setattr(
        "study_app.services.planner_publish_plan.task_is_locked_or_submitted",
        lambda task: task is locked_task,
    )

    preview = _build_publish_preview(
        session=SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=accepted_version,
        response=response,
        context=context,
        accepted_version_is_stale=False,
    )

    assert preview.blocker_count == 1
    assert preview.hard_blocked_count == 1
    assert preview.publishable_count == 1
    assert preview.publish_gate_status == "blocked"
    blocker_issue = next(
        issue for issue in preview.issues if issue.code == "locked_or_submitted_rows"
    )
    assert blocker_issue.row_scoped is True

    with pytest.raises(DomainConflictError, match="blocking publish issues"):
        publish_accepted_version(
            SimpleNamespace(),
            block=SimpleNamespace(id=block_id),
            draft=SimpleNamespace(id=uuid4()),
            accepted_version=accepted_version,
            actor_user_id=None,
            locked_preview_live_version=None,
            context=context,
        )


def test_publish_preview_blocks_old_assignment_scoring_weights() -> None:
    preview = _build_publish_preview(
        session=SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={},
        ),
        response=SimpleNamespace(live_version=None, task_rows=[]),
        context=BlockPlannerContext(
            cases=[],
            tasks_by_case_role={},
            assignments_by_case_role={},
            active_assignments={},
            user_by_id={},
        ),
        accepted_version_is_stale=True,
        accepted_version_has_current_scoring_weights=False,
    )

    issue = next(
        issue for issue in preview.issues if issue.code == "stale_assignment_scoring_weights"
    )
    assert issue.severity == "blocker"
    assert preview.has_global_blockers is True
    assert preview.publish_gate_status == "blocked"


def test_publish_preview_blocks_semantic_stale_accepted_version() -> None:
    preview = _build_publish_preview(
        session=SimpleNamespace(),
        block=SimpleNamespace(),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={},
        ),
        response=SimpleNamespace(live_version=None, task_rows=[]),
        context=BlockPlannerContext(
            cases=[],
            tasks_by_case_role={},
            assignments_by_case_role={},
            active_assignments={},
            user_by_id={},
        ),
        accepted_version_is_stale=True,
    )

    issue = next(issue for issue in preview.issues if issue.code == "stale_accepted_version")
    assert issue.severity == "blocker"
    assert preview.has_global_blockers is True
    assert preview.publish_gate_status == "blocked"


def test_publish_preview_blocks_open_anes_a_intake() -> None:
    preview = _build_publish_preview(
        session=SimpleNamespace(),
        block=SimpleNamespace(phase=BlockStatus.PHASE_2_QUEUE, intake_enabled=True),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={},
        ),
        response=SimpleNamespace(live_version=None, task_rows=[]),
        context=BlockPlannerContext(
            cases=[],
            tasks_by_case_role={},
            assignments_by_case_role={},
            active_assignments={},
            user_by_id={},
        ),
        accepted_version_is_stale=False,
    )

    issue = next(issue for issue in preview.issues if issue.code == "anes_a_intake_open")
    assert issue.severity == "blocker"
    assert (
        issue.detail == "Assignment Plan publish is available only after Anes-A intake is closed."
    )
    assert preview.global_blocker_codes == ["anes_a_intake_open"]
    assert preview.has_global_blockers is True
    assert preview.publish_gate_status == "blocked"


def test_publish_preview_blocks_nonpublishable_block_phase() -> None:
    preview = _build_publish_preview(
        session=SimpleNamespace(),
        block=SimpleNamespace(phase=BlockStatus.COMPLETE, intake_enabled=False),
        accepted_version=SimpleNamespace(
            id=uuid4(),
            version_number=1,
            planned_assignments_json={},
        ),
        response=SimpleNamespace(live_version=None, task_rows=[]),
        context=BlockPlannerContext(
            cases=[],
            tasks_by_case_role={},
            assignments_by_case_role={},
            active_assignments={},
            user_by_id={},
        ),
        accepted_version_is_stale=False,
    )

    issue = next(
        issue for issue in preview.issues if issue.code == "assignment_publish_phase_not_ready"
    )
    assert issue.severity == "blocker"
    assert issue.title == "Block is not ready for assignment publish"
    assert (
        issue.detail
        == "Assignment Plan publish is available only for Phase 2 queue or active blocks."
    )
    assert preview.global_blocker_codes == ["assignment_publish_phase_not_ready"]
    assert preview.has_global_blockers is True
    assert preview.publish_gate_status == "blocked"


def test_publish_execution_rejects_semantic_stale_accepted_version() -> None:
    with pytest.raises(DomainConflictError, match="blocking publish issues"):
        publish_accepted_version(
            SimpleNamespace(),
            block=SimpleNamespace(id=uuid4()),
            draft=SimpleNamespace(id=uuid4()),
            accepted_version=SimpleNamespace(
                id=uuid4(),
                version_number=1,
                planned_assignments_json={},
            ),
            actor_user_id=None,
            locked_preview_live_version=None,
            context=BlockPlannerContext(
                cases=[],
                tasks_by_case_role={},
                assignments_by_case_role={},
                active_assignments={},
                user_by_id={},
            ),
            accepted_version_is_stale=True,
        )


def test_publish_execution_rejects_old_assignment_scoring_weights() -> None:
    with pytest.raises(DomainConflictError, match="blocking publish issues"):
        publish_accepted_version(
            SimpleNamespace(),
            block=SimpleNamespace(id=uuid4()),
            draft=SimpleNamespace(id=uuid4()),
            accepted_version=SimpleNamespace(
                id=uuid4(),
                version_number=1,
                planned_assignments_json={},
            ),
            actor_user_id=None,
            locked_preview_live_version=None,
            context=BlockPlannerContext(
                cases=[],
                tasks_by_case_role={},
                assignments_by_case_role={},
                active_assignments={},
                user_by_id={},
            ),
            accepted_version_has_current_scoring_weights=False,
        )
