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


def _add_case_with_tasks(
    session: Session,
    *,
    block: StudyBlock,
    public_id_root: int,
    subset_selected: bool,
    statuses_by_role: dict[StudyRole, TaskStatus],
) -> Case:
    now = datetime(2030, 4, 1, 12, 0, tzinfo=UTC)
    user = User(
        username=f"sync-case-state-{public_id_root}",
        email=f"sync-case-state-{public_id_root}@example.test",
        display_name=f"Sync Case State {public_id_root}",
        password_hash="hash",
    )
    session.add(user)
    session.flush()
    case = Case(
        public_id_root=public_id_root,
        block_id=block.id,
        accrual_block_id=block.id,
        anes_a_user_id=user.id,
        rater_service=RaterService.OR,
        patient_mrn=f"SYNC-{public_id_root}",
        index_accrued_at=now,
        procedure_date=now.date(),
        case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
        surgical_specialty="General Surgery",
        procedure_name="Sync case state",
        subset_selected=subset_selected,
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
    )
    session.add(case)
    session.flush()
    for role, status in statuses_by_role.items():
        session.add(
            Task(
                case_id=case.id,
                role=role,
                assignee_user_id=user.id,
                status=status,
            )
        )
    session.flush()
    return case


def test_sync_case_state_completes_non_phase_1_block_when_required_roles_locked(
    app_client,
) -> None:
    app, _client, _settings = app_client
    now = datetime(2030, 4, 1, 12, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        block = StudyBlock(
            block_id="sync-case-state-phase-2-complete",
            display_label="Sync Case State Phase 2 Complete",
            start_at=now - timedelta(days=7),
            end_at=now,
            phase=BlockStatus.PHASE_2_ACTIVE,
        )
        session.add(block)
        session.flush()
        case = _add_case_with_tasks(
            session,
            block=block,
            public_id_root=810001,
            subset_selected=False,
            statuses_by_role={
                StudyRole.A: TaskStatus.TASK_LOCKED,
                StudyRole.B: TaskStatus.TASK_LOCKED,
            },
        )

        workflow_common.sync_case_state(session, case=case)
        session.flush()

        assert case.status == CaseStatus.CASE_COMPLETE
        assert block.phase == BlockStatus.COMPLETE


def test_sync_case_state_does_not_complete_phase_1_block(
    app_client,
) -> None:
    app, _client, _settings = app_client
    now = datetime(2030, 4, 1, 12, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        block = StudyBlock(
            block_id="sync-case-state-phase-1-preserved",
            display_label="Sync Case State Phase 1 Preserved",
            start_at=now - timedelta(days=1),
            end_at=now + timedelta(days=6),
            phase=BlockStatus.PHASE_1_ACTIVE,
        )
        session.add(block)
        session.flush()
        case = _add_case_with_tasks(
            session,
            block=block,
            public_id_root=810002,
            subset_selected=False,
            statuses_by_role={
                StudyRole.A: TaskStatus.TASK_LOCKED,
                StudyRole.B: TaskStatus.TASK_LOCKED,
            },
        )

        workflow_common.sync_case_state(session, case=case)
        session.flush()

        assert case.status == CaseStatus.CASE_COMPLETE
        assert block.phase == BlockStatus.PHASE_1_ACTIVE


def test_sync_case_state_keeps_incomplete_phase_2_block_open(
    app_client,
) -> None:
    app, _client, _settings = app_client
    now = datetime(2030, 4, 1, 12, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        block = StudyBlock(
            block_id="sync-case-state-phase-2-incomplete",
            display_label="Sync Case State Phase 2 Incomplete",
            start_at=now - timedelta(days=7),
            end_at=now,
            phase=BlockStatus.PHASE_2_ACTIVE,
        )
        session.add(block)
        session.flush()
        case = _add_case_with_tasks(
            session,
            block=block,
            public_id_root=810003,
            subset_selected=False,
            statuses_by_role={
                StudyRole.A: TaskStatus.TASK_LOCKED,
                StudyRole.B: TaskStatus.TASK_IN_PROGRESS,
            },
        )

        workflow_common.sync_case_state(session, case=case)
        session.flush()

        assert case.status == CaseStatus.CASE_PHASE_2_ACTIVE
        assert block.phase == BlockStatus.PHASE_2_ACTIVE
