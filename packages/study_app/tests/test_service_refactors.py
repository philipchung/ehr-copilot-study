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


def test_record_terminal_assignment_concern_refreshes_query_summary(monkeypatch) -> None:
    task_id = uuid4()
    case_id = uuid4()
    assignment_decision_id = uuid4()
    task_work_artifact_id = uuid4()
    reviewer_user_id = uuid4()
    occurred_at = datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    added: list[object] = []
    refreshed_task_ids: list[set[object]] = []

    def refresh_query_summary(_session, task_ids) -> None:
        refreshed_task_ids.append(set(task_ids))

    monkeypatch.setattr(
        assignment_concern_transitions_service,
        "refresh_secondary_workflow_query_summary_for_tasks",
        refresh_query_summary,
    )

    concern = assignment_concern_transitions_service.record_terminal_assignment_concern(
        SimpleNamespace(add=added.append, flush=lambda *_args, **_kwargs: None),
        task=SimpleNamespace(id=task_id),
        case=SimpleNamespace(id=case_id, block_id=uuid4()),
        kind=ReviewerAssignmentConcernKind.PRIOR_CARE_CONFLICT,
        status=ReviewerAssignmentConcernStatus.REVIEWER_CONFIRMED_CONCERN,
        reviewer_user_id=reviewer_user_id,
        participant_user_id=reviewer_user_id,
        assignment_decision_id=assignment_decision_id,
        task_work_artifact_id=task_work_artifact_id,
        actor_user_id=reviewer_user_id,
        occurred_at=occurred_at,
        reason="summary refresh boundary",
        decision="declined_prior_care",
    )

    assert concern in added
    assert concern.task_id == task_id
    assert concern.status == ReviewerAssignmentConcernStatus.REVIEWER_CONFIRMED_CONCERN
    assert refreshed_task_ids == [{task_id}]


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


@dataclass
class StubBlock:
    id: object
    display_label: str
    start_at: datetime
    end_at: datetime
    phase: BlockStatus


def test_admin_case_explorer_summary_isolated_from_route_and_sql_layers(monkeypatch) -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    case_a_id = uuid4()
    case_b_id = uuid4()
    anes_a_user_id = uuid4()

    cases = [
        StubCase(
            id=case_a_id,
            public_id_root=101,
            anes_a_user_id=anes_a_user_id,
            surgical_specialty="General Surgery",
            subset_selected=True,
            procedure_date=anchor.date(),
            index_accrued_at=anchor,
            updated_at=anchor,
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
        ),
        StubCase(
            id=case_b_id,
            public_id_root=102,
            anes_a_user_id=anes_a_user_id,
            surgical_specialty="General Surgery",
            subset_selected=False,
            procedure_date=anchor.date(),
            index_accrued_at=anchor,
            updated_at=anchor,
            status=CaseStatus.CASE_PHASE_1_ACTIVE,
        ),
    ]
    tasks_by_case_role = {
        (case_a_id, "A"): StubTask(
            assignee_user_id=anes_a_user_id,
            status=TaskStatus.TASK_LOCKED,
            locked_at=anchor,
        ),
        (case_a_id, "B"): StubTask(
            assignee_user_id=uuid4(),
            status=TaskStatus.TASK_IN_PROGRESS,
            started_at=anchor,
        ),
        (case_b_id, "A"): StubTask(
            assignee_user_id=anes_a_user_id,
            status=TaskStatus.TASK_ASSIGNED,
            manual_chart_review_completed_at=anchor,
        ),
    }
    artifacts_by_task_id = {
        task.id: [
            _artifact_from_stub_task(
                task,
                status=TaskWorkArtifactStatus.LOCKED
                if task.status == TaskStatus.TASK_LOCKED
                else TaskWorkArtifactStatus.ACTIVE,
            )
        ]
        for task in tasks_by_case_role.values()
    }
    monkeypatch.setattr(
        admin_case_explorer_policy,
        "_artifacts_for_tasks",
        lambda tasks: {task.id: artifacts_by_task_id.get(task.id, []) for task in tasks},
    )
    block = StubBlock(
        id=uuid4(),
        display_label="Block 1",
        start_at=anchor,
        end_at=anchor,
        phase=BlockStatus.PHASE_2_ACTIVE,
    )

    summary = build_admin_case_explorer_summary(
        total=2,
        cases=cases,
        tasks_by_case_role=tasks_by_case_role,
        selected_block=block,
    )

    stage_counts = {bucket.key: bucket.count for bucket in summary.task_stage_counts}
    assert summary.total_cases == 2
    assert summary.subset_cases == 1
    assert summary.block_context is not None
    assert summary.block_context.display_label == "Block 1"
    assert stage_counts["anes_a_complete"] == 1
    assert stage_counts["anes_a_workflow_in_progress"] == 1
    assert stage_counts["anes_b_eval_in_progress"] == 1


def test_admin_case_explorer_summary_ignores_non_completion_artifacts(monkeypatch) -> None:
    anchor = datetime(2030, 3, 17, 12, 0, tzinfo=UTC)
    anes_a_user_id = uuid4()
    cases = [
        StubCase(
            id=uuid4(),
            public_id_root=public_id_root,
            anes_a_user_id=anes_a_user_id,
            surgical_specialty="General Surgery",
            subset_selected=True,
            procedure_date=anchor.date(),
            index_accrued_at=anchor,
            updated_at=anchor,
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
        )
        for public_id_root in (201, 202, 203, 204)
    ]
    tasks_by_case_role = {
        (case.id, "A"): StubTask(
            assignee_user_id=anes_a_user_id,
            status=TaskStatus.TASK_IN_PROGRESS,
        )
        for case in cases
    }
    artifacts_by_case_index = [
        [
            SimpleNamespace(
                id=uuid4(),
                status=TaskWorkArtifactStatus.ABANDONED,
                locked_at=anchor,
                submitted_at=None,
                task_step=TaskStep.SUBMITTED,
                questionnaire_started_at=None,
            )
        ],
        [
            SimpleNamespace(
                id=uuid4(),
                status=TaskWorkArtifactStatus.SUPERSEDED,
                locked_at=None,
                submitted_at=anchor,
                task_step=TaskStep.SUBMITTED,
                questionnaire_started_at=None,
            )
        ],
        [
            SimpleNamespace(
                id=uuid4(),
                status=TaskWorkArtifactStatus.SUBMITTED,
                locked_at=None,
                submitted_at=None,
                task_step=TaskStep.SUBMITTED,
                questionnaire_started_at=None,
            )
        ],
        [
            SimpleNamespace(
                id=uuid4(),
                status=TaskWorkArtifactStatus.ACTIVE,
                locked_at=None,
                submitted_at=anchor,
                task_step=TaskStep.SUBMITTED,
                questionnaire_started_at=None,
            )
        ],
    ]
    artifacts_by_task_id = {
        tasks_by_case_role[(case.id, "A")].id: artifacts_by_case_index[index]
        for index, case in enumerate(cases)
    }
    monkeypatch.setattr(
        admin_case_explorer_policy,
        "_artifacts_for_tasks",
        lambda tasks: {task.id: artifacts_by_task_id.get(task.id, []) for task in tasks},
    )

    summary = build_admin_case_explorer_summary(
        total=len(cases),
        cases=cases,
        tasks_by_case_role=tasks_by_case_role,
        selected_block=None,
    )

    stage_counts = {bucket.key: bucket.count for bucket in summary.task_stage_counts}
    assert stage_counts.get("anes_a_complete", 0) == 0
    assert stage_counts["anes_a_assigned"] == len(cases)


def test_admin_case_stage_helpers_preserve_expected_transitions() -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    case = StubCase(
        id=uuid4(),
        public_id_root=106,
        anes_a_user_id=uuid4(),
        surgical_specialty="General Surgery",
        subset_selected=True,
        procedure_date=anchor.date(),
        index_accrued_at=anchor,
        updated_at=anchor,
        status=CaseStatus.CASE_PHASE_1_ACTIVE,
    )
    anes_a_workflow_task = StubTask(
        assignee_user_id=case.anes_a_user_id,
        status=TaskStatus.TASK_IN_PROGRESS,
        task_step="utility_questionnaire",
        updated_plan_completed_at=anchor,
    )
    evaluator_task = StubTask(
        assignee_user_id=uuid4(),
        status=TaskStatus.TASK_OVERDUE_WARNING,
        started_at=anchor,
    )
    artifacts_by_task_id = {
        anes_a_workflow_task.id: [_artifact_from_stub_task(anes_a_workflow_task)],
        evaluator_task.id: [_artifact_from_stub_task(evaluator_task)],
    }

    assert (
        anes_a_stage(
            case,
            anes_a_workflow_task,
            artifacts_by_task_id=artifacts_by_task_id,
        )
        == "anes_a_eval_in_progress"
    )
    assert (
        evaluator_stage(
            evaluator_task,
            "B",
            artifacts_by_task_id=artifacts_by_task_id,
        )
        == "anes_b_eval_in_progress"
    )


def test_admin_case_stage_helpers_treat_completed_tasks_as_complete() -> None:
    anchor = datetime(2030, 3, 15, 12, 0, tzinfo=UTC)
    case = StubCase(
        id=uuid4(),
        public_id_root=107,
        anes_a_user_id=uuid4(),
        surgical_specialty="General Surgery",
        subset_selected=False,
        procedure_date=anchor.date(),
        index_accrued_at=anchor,
        updated_at=anchor,
        status=CaseStatus.CASE_PHASE_1_READY,
    )
    anes_a_workflow_task = StubTask(
        assignee_user_id=case.anes_a_user_id,
        status=TaskStatus.TASK_LOCKED,
        locked_at=anchor,
        chat_ehr_chart_review_completed_at=anchor,
    )
    evaluator_task = StubTask(
        assignee_user_id=uuid4(),
        status=TaskStatus.TASK_LOCKED,
        locked_at=anchor,
    )
    artifacts_by_task_id = {
        anes_a_workflow_task.id: [
            _artifact_from_stub_task(
                anes_a_workflow_task,
                status=TaskWorkArtifactStatus.LOCKED,
            )
        ],
        evaluator_task.id: [
            _artifact_from_stub_task(
                evaluator_task,
                status=TaskWorkArtifactStatus.LOCKED,
            )
        ],
    }

    assert (
        anes_a_stage(
            case,
            anes_a_workflow_task,
            artifacts_by_task_id=artifacts_by_task_id,
        )
        == "anes_a_complete"
    )
    assert (
        evaluator_stage(
            evaluator_task,
            "D",
            artifacts_by_task_id=artifacts_by_task_id,
        )
        == "anes_d_complete"
    )
