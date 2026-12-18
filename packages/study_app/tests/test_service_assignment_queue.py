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


def test_assignment_queue_upsert_and_resolve_use_open_case_role_row(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    now = datetime(2030, 3, 20, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        user = User(
            username="queue-case-role-owner",
            email="queue-case-role-owner@example.test",
            display_name="Queue Case Role Owner",
            password_hash="hash",
        )
        block = StudyBlock(
            block_id="queue-case-role",
            display_label="Queue Case Role",
            start_at=now,
            end_at=now + timedelta(days=7),
            phase=BlockStatus.PHASE_2_ACTIVE,
        )
        session.add(user)
        session.add(block)
        session.flush()
        case = Case(
            public_id_root=901001,
            block_id=block.id,
            accrual_block_id=block.id,
            anes_a_user_id=user.id,
            rater_service=RaterService.OR,
            patient_mrn="QUEUE-CASE-ROLE",
            patient_first_name="Queue",
            patient_last_name="Role",
            index_accrued_at=now,
            procedure_date=now.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Queue invariant test",
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
            subset_selected=True,
            subset_locked_at=now,
        )
        session.add(case)
        session.flush()
        stale_task = Task(case_id=case.id, role=StudyRole.B)
        mismatched_task = Task(case_id=case.id, role=StudyRole.C)
        session.add(stale_task)
        session.add(mismatched_task)
        session.flush()
        accepted_version = BlockPlanningAcceptedVersion(
            block_id=block.id,
            version_number=1,
        )
        artifact = TaskWorkArtifact(
            task_id=stale_task.id,
            case_id=case.id,
            role=StudyRole.B,
            owner_user_id=user.id,
            attribution_block_id=block.id,
        )
        session.add(accepted_version)
        session.add(artifact)
        session.flush()
        source_assignment = AssignmentDecision(
            case_id=case.id,
            role=StudyRole.B,
            assigned_user_id=user.id,
            task_id=stale_task.id,
            task_work_artifact_id=artifact.id,
            assignment_block_id=block.id,
            decided_by_user_id=user.id,
            decided_at=now,
        )
        session.add(source_assignment)
        session.flush()
        queue_item = AssignmentQueueItem(
            case_id=case.id,
            block_id=block.id,
            role=StudyRole.B,
            task_id=stale_task.id,
            status=AssignmentQueueStatus.OPEN,
            reason=AssignmentQueueReason.RELEASED_FROM_LIVE,
            source_assignment_decision_id=source_assignment.id,
            source_snapshot_id=accepted_version.id,
            metadata_json={"source": "stale", "stale_only": True},
            opened_at=now,
        )
        session.add(queue_item)
        session.commit()
        queue_item_id = queue_item.id
        case_id = case.id
        block_id = block.id
        stale_task_id = stale_task.id
        mismatched_task_id = mismatched_task.id

    with app.state.session_factory() as session:
        with pytest.raises(DomainConflictError, match="queued case and role"):
            upsert_assignment_queue_item(
                session,
                case_id=case_id,
                block_id=block_id,
                role=StudyRole.B,
                task_id=mismatched_task_id,
                reason=AssignmentQueueReason.INELIGIBLE_REVIEWER,
                metadata={"source": "mismatched"},
            )

    with app.state.session_factory() as session:
        updated = upsert_assignment_queue_item(
            session,
            case_id=case_id,
            block_id=block_id,
            role=StudyRole.B,
            task_id=stale_task_id,
            reason=AssignmentQueueReason.INELIGIBLE_REVIEWER,
            metadata={"source": "current"},
        )
        session.commit()
        updated_id = updated.id
        updated_task_id = updated.task_id
        updated_metadata = dict(updated.metadata_json)
        updated_source_assignment_decision_id = updated.source_assignment_decision_id
        updated_source_snapshot_id = updated.source_snapshot_id
        updated_opened_at = updated.opened_at
        updated_at = updated.updated_at

    assert updated_id == queue_item_id
    assert updated_task_id == stale_task_id
    assert updated_metadata == {"source": "current"}
    assert updated_source_assignment_decision_id is None
    assert updated_source_snapshot_id is None
    assert updated_opened_at == now
    assert updated_at != now

    real_get_open_queue_items_for_case_role = (
        assignment_queue_service.get_open_queue_items_for_case_role
    )
    lookup_calls = 0

    def stale_then_current_open_queue_items(*args, **kwargs):
        nonlocal lookup_calls
        lookup_calls += 1
        if lookup_calls == 1:
            return []
        return real_get_open_queue_items_for_case_role(*args, **kwargs)

    monkeypatch.setattr(
        assignment_queue_service,
        "get_open_queue_items_for_case_role",
        stale_then_current_open_queue_items,
    )

    with app.state.session_factory() as session:
        raced = assignment_queue_service.upsert_assignment_queue_item(
            session,
            case_id=case_id,
            block_id=block_id,
            role=StudyRole.B,
            task_id=None,
            reason=AssignmentQueueReason.MANUAL_EXCLUSION_PENDING,
            metadata={"race": "recovered"},
        )
        session.commit()
        raced_id = raced.id
        raced_task_id = raced.task_id
        raced_metadata = dict(raced.metadata_json)
        raced_opened_at = raced.opened_at

    assert lookup_calls == 2
    assert raced_id == queue_item_id
    assert raced_task_id is None
    assert raced_metadata == {"race": "recovered"}
    assert raced_opened_at == now

    with app.state.session_factory() as session:
        resolved = resolve_assignment_queue_items(
            session,
            case_id=case_id,
            role=StudyRole.B,
            metadata={"resolution": "published_assignment"},
        )
        session.commit()
        resolved_ids = [item.id for item in resolved]

    assert resolved_ids == [queue_item_id]

    with app.state.session_factory() as session:
        refreshed = session.get(AssignmentQueueItem, queue_item_id)

    assert refreshed is not None
    assert refreshed.status == AssignmentQueueStatus.RESOLVED
    assert refreshed.task_id is None


def test_planner_queue_release_resets_existing_task_with_ownership_primitive(monkeypatch) -> None:
    _patch_planner_publish_query_summary_refresh(monkeypatch)
    occurred_at = datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    task = SimpleNamespace(
        id=uuid4(),
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=uuid4(),
        status=TaskStatus.TASK_ASSIGNED,
        current_work_artifact_id=None,
        current_assignment_decision_id=uuid4(),
        due_at=occurred_at + timedelta(days=1),
        updated_at=occurred_at - timedelta(days=1),
    )
    added: list[object] = []
    flushes = 0

    def flush() -> None:
        nonlocal flushes
        flushes += 1

    queued_task = release_planner_assignment_to_queue(
        SimpleNamespace(add=added.append, flush=flush),
        task=task,
        case=SimpleNamespace(id=case_id),
        role=StudyRole.B,
        active_assignment=None,
        reason="planner_publish",
        occurred_at=occurred_at,
        release_active_assignment=False,
        update_task_for_queue=True,
    )

    assert queued_task is task
    assert added == [task]
    assert flushes == 1
    assert task.assignee_user_id is None
    assert task.current_assignment_decision_id is None
    assert task.current_work_artifact_id is None
    assert task.due_at is None
    assert task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert task.updated_at == occurred_at


def test_prepare_task_for_ownership_queue_clears_primary_current_pointers() -> None:
    occurred_at = datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    task = SimpleNamespace(
        id=uuid4(),
        role=StudyRole.A,
        assignee_user_id=uuid4(),
        status=TaskStatus.TASK_ASSIGNED,
        current_work_artifact_id=uuid4(),
        current_assignment_decision_id=uuid4(),
        due_at=occurred_at + timedelta(days=1),
        updated_at=occurred_at - timedelta(days=1),
    )
    added: list[object] = []

    queued_task = task_ownership_service.prepare_task_for_ownership_queue(
        SimpleNamespace(add=added.append),
        task=task,
        occurred_at=occurred_at,
    )

    assert queued_task is task
    assert added == [task]
    assert task.current_work_artifact_id is None
    assert task.current_assignment_decision_id is None
    assert task.assignee_user_id is None
    assert task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert task.updated_at == occurred_at


def test_assignment_decision_task_id_model_is_required() -> None:
    task_id_column = AssignmentDecision.__table__.c.task_id

    assert task_id_column.nullable is False


def test_planner_queue_release_rejects_assignment_without_task() -> None:
    occurred_at = datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    assignment = SimpleNamespace(
        id=uuid4(),
        task_id=None,
        task_work_artifact_id=uuid4(),
        case_id=uuid4(),
        role=StudyRole.B,
        released_at=None,
        ownership_ended_at=None,
        ownership_end_reason=None,
        override_reason=None,
        updated_at=None,
    )

    with pytest.raises(DomainInvariantError, match="missing its task"):
        release_planner_assignment_to_queue(
            SimpleNamespace(add=lambda *_args, **_kwargs: None, flush=lambda: None),
            task=None,
            case=SimpleNamespace(id=assignment.case_id),
            role=StudyRole.B,
            active_assignment=assignment,
            reason="planner_publish",
            occurred_at=occurred_at,
            release_active_assignment=True,
            update_task_for_queue=False,
        )

    assert assignment.ownership_ended_at is None


def test_planner_queue_release_resolves_task_from_active_assignment(monkeypatch) -> None:
    _patch_planner_publish_query_summary_refresh(monkeypatch)
    occurred_at = datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    owner_id = uuid4()
    task = SimpleNamespace(id=uuid4(), case_id=case_id, role=StudyRole.B)
    artifact = SimpleNamespace(
        id=uuid4(),
        task_id=task.id,
        case_id=case_id,
        role=StudyRole.B,
        owner_user_id=owner_id,
    )
    assignment = SimpleNamespace(
        id=uuid4(),
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        case_id=case_id,
        role=StudyRole.B,
        assigned_user_id=owner_id,
        ownership_ended_at=None,
        ownership_end_reason=None,
        override_reason=None,
        updated_at=None,
    )
    released: list[object] = []

    class FakeSession:
        def get(self, model, row_id):
            if model is Task and row_id == task.id:
                return task
            if model is TaskWorkArtifact and row_id == artifact.id:
                return artifact
            return None

        def add(self, row):
            pytest.fail(f"unexpected queue task creation: {row!r}")

        def flush(self):
            pytest.fail("unexpected queue task flush")

    def release_stub(session, **kwargs):
        released.append(kwargs["task"])
        kwargs["assignment"].released_at = kwargs["occurred_at"]
        return kwargs["assignment"]

    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.require_current_secondary_task_ownership",
        lambda session, *, task, for_update=False: TaskOwnershipSnapshot(
            task=task,
            assignment=assignment,
            artifact=artifact,
            released_user_id=owner_id,
            source="current_pointer",
        ),
    )
    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.release_task_ownership_for_queue",
        release_stub,
    )

    queued_task = release_planner_assignment_to_queue(
        FakeSession(),
        task=None,
        case=SimpleNamespace(id=case_id),
        role=StudyRole.B,
        active_assignment=assignment,
        reason="planner_publish",
        occurred_at=occurred_at,
        release_active_assignment=True,
        update_task_for_queue=False,
    )

    assert queued_task is task
    assert released == [task]
    assert assignment.released_at == occurred_at


def test_planner_queue_release_rejects_artifact_only_assignment(monkeypatch) -> None:
    occurred_at = datetime(2030, 3, 20, 12, 0, tzinfo=UTC)
    case_id = uuid4()
    task = SimpleNamespace(id=uuid4(), case_id=case_id, role=StudyRole.B)
    artifact = SimpleNamespace(id=uuid4(), task_id=task.id, case_id=case_id, role=StudyRole.B)
    assignment = SimpleNamespace(
        id=uuid4(),
        task_id=None,
        task_work_artifact_id=artifact.id,
        case_id=case_id,
        role=StudyRole.B,
        released_at=None,
        ownership_ended_at=None,
        ownership_end_reason=None,
        override_reason=None,
        updated_at=None,
    )

    class FakeSession:
        def get(self, model, row_id):
            if model is TaskWorkArtifact and row_id == artifact.id:
                return artifact
            if model is Task and row_id == task.id:
                return task
            return None

        def add(self, row):
            pytest.fail(f"unexpected queue task creation: {row!r}")

        def flush(self):
            pytest.fail("unexpected queue task flush")

    monkeypatch.setattr(
        "study_app.services.transitions.planner_publish_ownership.release_task_ownership_for_queue",
        lambda *args, **kwargs: pytest.fail("artifact-only assignment was released"),
    )

    with pytest.raises(DomainInvariantError, match="missing its task"):
        release_planner_assignment_to_queue(
            FakeSession(),
            task=None,
            case=SimpleNamespace(id=case_id),
            role=StudyRole.B,
            active_assignment=assignment,
            reason="planner_publish",
            occurred_at=occurred_at,
            release_active_assignment=True,
            update_task_for_queue=False,
        )
