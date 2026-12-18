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


def _record_intake_lifecycle_lock(monkeypatch):
    state = {"depth": 0, "keys": []}

    @contextmanager
    def recording_advisory_lock(session, lock_key):
        del session
        state["keys"].append(lock_key)
        assert lock_key == intake_lifecycle_lock_service.INTAKE_LIFECYCLE_LOCK_KEY
        state["depth"] += 1
        try:
            yield
        finally:
            state["depth"] -= 1

    monkeypatch.setattr(
        intake_lifecycle_lock_service,
        "advisory_lock",
        recording_advisory_lock,
    )
    return state


def test_anes_a_create_and_delete_acquire_shared_intake_lifecycle_lock(monkeypatch) -> None:
    lock_state = _record_intake_lifecycle_lock(monkeypatch)
    session = object()
    actor = SimpleNamespace(id=uuid4(), username="anes-a-owner")
    deleted_case = SimpleNamespace(id=uuid4())

    def create_locked(session_arg, **kwargs):
        assert session_arg is session
        assert kwargs["actor"] is actor
        assert lock_state["depth"] == 1
        return "created-case"

    def delete_locked(session_arg, **kwargs):
        assert session_arg is session
        assert kwargs == {"case": deleted_case, "actor": actor}
        assert lock_state["depth"] == 1

    monkeypatch.setattr(workflow_common, "_create_case_for_anes_a_locked", create_locked)
    monkeypatch.setattr(workflow_common, "_delete_case_for_anes_a_locked", delete_locked)

    created = workflow_common.create_case_for_anes_a(
        session,
        actor=actor,
        rater_service=RaterService.OR,
        patient_mrn="MRN-LOCK",
        patient_first_name="Ada",
        patient_last_name="Lovelace",
        patient_dob=datetime(1980, 1, 1, tzinfo=UTC).date(),
        procedure_date=datetime(2030, 1, 2, tzinfo=UTC).date(),
        case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
        surgical_specialty="General",
        procedure_name="Procedure",
        participant_user_ids=None,
    )
    workflow_common.delete_case_for_anes_a(session, case=deleted_case, actor=actor)

    assert created == "created-case"
    assert lock_state["keys"] == [
        intake_lifecycle_lock_service.INTAKE_LIFECYCLE_LOCK_KEY,
        intake_lifecycle_lock_service.INTAKE_LIFECYCLE_LOCK_KEY,
    ]


def test_admin_intake_mutations_acquire_shared_intake_lifecycle_lock(monkeypatch) -> None:
    lock_state = _record_intake_lifecycle_lock(monkeypatch)
    session = object()
    actor = SimpleNamespace(id=uuid4(), username="admin")
    settings = SimpleNamespace()

    def assert_locked(session_arg, **kwargs):
        assert session_arg is session
        assert lock_state["depth"] == 1
        return SimpleNamespace(kwargs=kwargs)

    monkeypatch.setattr(admin_blocks_service, "_upsert_block_locked", assert_locked)
    monkeypatch.setattr(
        admin_blocks_service,
        "_set_anes_a_intake_control_locked",
        assert_locked,
    )

    upsert_payload = SimpleNamespace(block_id="LOCK-BLOCK")
    control_payload = SimpleNamespace(intake_enabled=True, reason="Open intake.")

    assert admin_blocks_service.upsert_block(session, payload=upsert_payload).kwargs == {
        "payload": upsert_payload
    }
    assert admin_blocks_service.set_anes_a_intake_control(
        session,
        payload=control_payload,
        actor=actor,
        settings=settings,
    ).kwargs == {"payload": control_payload, "actor": actor, "settings": settings}

    assert lock_state["keys"] == [
        intake_lifecycle_lock_service.INTAKE_LIFECYCLE_LOCK_KEY,
        intake_lifecycle_lock_service.INTAKE_LIFECYCLE_LOCK_KEY,
    ]


def test_advance_block_lifecycle_acquires_shared_intake_lifecycle_lock(monkeypatch) -> None:
    lock_state = _record_intake_lifecycle_lock(monkeypatch)
    session = object()
    actor_user_id = uuid4()
    settings = SimpleNamespace()

    def advance_locked(session_arg, **kwargs):
        assert session_arg is session
        assert kwargs == {"actor_user_id": actor_user_id, "settings": settings}
        assert lock_state["depth"] == 1
        return {"closed": 1, "created": 2}

    monkeypatch.setattr(blocks_service, "_advance_block_lifecycle_locked", advance_locked)

    assert blocks_service.advance_block_lifecycle(
        session,
        actor_user_id=actor_user_id,
        settings=settings,
    ) == {"closed": 1, "created": 2}
    assert lock_state["keys"] == [intake_lifecycle_lock_service.INTAKE_LIFECYCLE_LOCK_KEY]


def test_create_case_duplicate_integrity_error_does_not_full_rollback_inside_lifecycle_lock(
    monkeypatch,
) -> None:
    lock_state = _record_intake_lifecycle_lock(monkeypatch)
    now = datetime(2030, 1, 2, 12, 0, tzinfo=UTC)
    actor = SimpleNamespace(id=uuid4(), username="anes-a-owner")
    duplicate_case_id = uuid4()

    class RollbackRecordingSession:
        rollback_calls_inside_lock = 0

        @contextmanager
        def begin_nested(self):
            yield

        def rollback(self):
            if lock_state["depth"]:
                self.rollback_calls_inside_lock += 1

    session = RollbackRecordingSession()
    monkeypatch.setattr(workflow_common, "study_now", lambda session_arg: now)
    monkeypatch.setattr(
        "study_app.services.runtime_settings.get_or_create_runtime_settings_for_update",
        lambda session_arg: SimpleNamespace(anes_a_goal_pause_goal_cases=None),
    )
    monkeypatch.setattr(
        "study_app.services.study_goals.anes_a_accrual_snapshot",
        lambda session_arg: SimpleNamespace(completed_count=0, goal_count=250),
    )
    monkeypatch.setattr(
        blocks_service,
        "resolve_current_intake_context_block_for_update",
        lambda session_arg, *, now: SimpleNamespace(id=uuid4(), intake_enabled=True),
    )
    monkeypatch.setattr(
        workflow_common,
        "resolve_case_participant_users",
        lambda *args, **kwargs: [],
    )
    monkeypatch.setattr(
        workflow_common,
        "build_case_identity_key",
        lambda **kwargs: "duplicate-case-key",
    )
    monkeypatch.setattr(workflow_common, "advisory_lock", lambda *args, **kwargs: nullcontext())

    find_results = iter([None, SimpleNamespace(id=duplicate_case_id)])
    monkeypatch.setattr(
        workflow_common,
        "find_case_by_identity_key",
        lambda *args, **kwargs: next(find_results),
    )

    def raise_duplicate_integrity_error(*args, **kwargs):
        del args, kwargs
        raise IntegrityError("insert case", {}, Exception("duplicate case"))

    monkeypatch.setattr(
        workflow_common,
        "persist_case_with_public_root",
        raise_duplicate_integrity_error,
    )

    with pytest.raises(workflow_common.DuplicateCaseConflictError) as exc_info:
        workflow_common.create_case_for_anes_a(
            session,
            actor=actor,
            rater_service=RaterService.OR,
            patient_mrn="MRN-DUPLICATE",
            patient_first_name="Ada",
            patient_last_name="Lovelace",
            patient_dob=datetime(1980, 1, 1, tzinfo=UTC).date(),
            procedure_date=datetime(2030, 1, 2, tzinfo=UTC).date(),
            case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
            surgical_specialty="General",
            procedure_name="Procedure",
            participant_user_ids=None,
        )

    assert exc_info.value.existing_case_id == duplicate_case_id
    assert session.rollback_calls_inside_lock == 0


def test_block_close_grace_defaults_remain_canonical(app_client) -> None:
    app, _client, _settings = app_client
    start_at = datetime(2030, 3, 16, 0, 0, tzinfo=UTC)
    end_at = datetime(2030, 3, 23, 0, 0, tzinfo=UTC)

    request = BlockCreateOrUpdateRequest(
        block_id="BLOCK-REQUEST",
        display_label="Block Request",
        start_at=start_at,
        end_at=end_at,
    )
    model = StudyBlock(
        block_id="BLOCK-MODEL",
        display_label="Block Model",
        start_at=start_at,
        end_at=end_at,
    )

    assert request.close_grace_minutes == DEFAULT_BLOCK_CLOSE_GRACE_MINUTES
    assert model.close_grace_minutes == DEFAULT_BLOCK_CLOSE_GRACE_MINUTES

    with app.state.session_factory() as session:
        auto_block, created = _ensure_block_for_window(
            session,
            start_at=start_at,
            end_at=end_at,
            now=end_at - timedelta(minutes=1),
        )

    assert created == 1
    assert auto_block.close_grace_minutes == DEFAULT_BLOCK_CLOSE_GRACE_MINUTES
    assert auto_block.intake_enabled is True


def test_runtime_setting_can_auto_open_future_blocks(app_client) -> None:
    app, _client, _settings = app_client
    start_at = datetime(2030, 3, 23, 0, 0, tzinfo=UTC)
    end_at = datetime(2030, 3, 30, 0, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        runtime = session.exec(select(RuntimeSettings)).one()
        runtime.future_auto_created_blocks_intake_enabled = True
        session.add(runtime)
        session.flush()

        auto_block, created = _ensure_block_for_window(
            session,
            start_at=start_at,
            end_at=end_at,
            now=end_at - timedelta(minutes=1),
        )

    assert created == 1
    assert auto_block.intake_enabled is True


def test_runtime_settings_get_or_create_helpers_share_default_singleton(app_client) -> None:
    app, _client, settings = app_client

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        assert runtime.id == DEFAULT_RUNTIME_SETTINGS_ID
        session.commit()

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings_for_update(session)
        assert runtime.id == DEFAULT_RUNTIME_SETTINGS_ID
        assert runtime.settings_key == "default"
        assert len(list(session.exec(select(RuntimeSettings)).all())) == 1


def test_intake_resolution_raises_on_multiple_enabled_covering_blocks(monkeypatch) -> None:
    anchor = datetime(2030, 3, 10, 12, 0, tzinfo=UTC)
    covering_blocks = [
        StudyBlock(
            block_id="enabled-covering-1",
            display_label="enabled-covering-1",
            start_at=anchor - timedelta(days=1),
            end_at=anchor + timedelta(days=1),
            intake_enabled=True,
        ),
        StudyBlock(
            block_id="enabled-covering-2",
            display_label="enabled-covering-2",
            start_at=anchor - timedelta(hours=1),
            end_at=anchor + timedelta(days=2),
            intake_enabled=True,
        ),
    ]
    monkeypatch.setattr(
        blocks_service,
        "_current_covering_blocks",
        lambda session, *, now: covering_blocks,
    )

    with pytest.raises(DomainConflictError, match="may not overlap"):
        blocks_service.resolve_current_intake_block(object(), now=anchor)
    with pytest.raises(DomainConflictError, match="may not overlap"):
        blocks_service.resolve_current_intake_context_block(object(), now=anchor)


def test_admin_intake_context_uses_current_block_ordering_with_enabled_overlap(app_client) -> None:
    app, _client, _settings = app_client
    anchor = datetime(2031, 2, 4, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        session.add(
            StudyBlock(
                block_id="admin-context-older-enabled",
                display_label="admin-context-older-enabled",
                start_at=anchor - timedelta(days=3),
                end_at=anchor + timedelta(days=2),
                intake_enabled=True,
                phase=BlockStatus.PHASE_1_ACTIVE,
            )
        )
        expected_block = StudyBlock(
            block_id="admin-context-newer-disabled",
            display_label="admin-context-newer-disabled",
            start_at=anchor - timedelta(days=1),
            end_at=anchor + timedelta(days=3),
            intake_enabled=False,
            phase=BlockStatus.PHASE_1_ACTIVE,
        )
        session.add(expected_block)
        session.flush()
        expected_block_id = expected_block.id

        current_block = admin_blocks_service._current_intake_context_block_for_update(
            session,
            now=anchor,
        )

    assert current_block is not None
    assert current_block.id == expected_block_id


def test_ensure_block_for_window_pauses_new_block_on_active_intake_overlap(
    app_client,
) -> None:
    app, _client, settings = app_client
    existing_start = datetime(2031, 3, 1, 0, 0, tzinfo=UTC)
    existing_end = datetime(2031, 3, 8, 0, 0, tzinfo=UTC)
    target_start = datetime(2031, 3, 7, 0, 0, tzinfo=UTC)
    target_end = datetime(2031, 3, 14, 0, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.future_auto_created_blocks_intake_enabled = True
        session.add(
            StudyBlock(
                block_id="ensure-overlap-existing",
                display_label="ensure-overlap-existing",
                start_at=existing_start,
                end_at=existing_end,
                intake_enabled=True,
            )
        )
        session.flush()

        block, created = _ensure_block_for_window(
            session,
            start_at=target_start,
            end_at=target_end,
            now=target_start,
            settings=settings,
        )

        assert created == 1
        assert block.intake_enabled is False
        enabled_overlaps = session.exec(
            select(StudyBlock).where(
                StudyBlock.intake_enabled.is_(True),
                StudyBlock.start_at < target_end,
                StudyBlock.end_at > target_start,
            )
        ).all()

        assert len(enabled_overlaps) == 1


def test_ensure_block_for_window_opens_after_closing_expired_intake_overlap(
    app_client,
) -> None:
    app, _client, settings = app_client
    existing_start = datetime(2031, 4, 1, 0, 0, tzinfo=UTC)
    existing_end = datetime(2031, 4, 8, 0, 0, tzinfo=UTC)
    target_start = datetime(2031, 4, 7, 0, 0, tzinfo=UTC)
    target_end = datetime(2031, 4, 14, 0, 0, tzinfo=UTC)
    now = existing_end + timedelta(minutes=DEFAULT_BLOCK_CLOSE_GRACE_MINUTES + 1)

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.future_auto_created_blocks_intake_enabled = True
        expired_block = StudyBlock(
            block_id="ensure-overlap-expired",
            display_label="ensure-overlap-expired",
            start_at=existing_start,
            end_at=existing_end,
            intake_enabled=True,
        )
        session.add(expired_block)
        session.flush()
        expired_block_id = expired_block.id

        block, created = _ensure_block_for_window(
            session,
            start_at=target_start,
            end_at=target_end,
            now=now,
            settings=settings,
        )

        session.flush()
        expired_block = session.get(StudyBlock, expired_block_id)
        enabled_overlaps = session.exec(
            select(StudyBlock).where(
                StudyBlock.intake_enabled.is_(True),
                StudyBlock.start_at < target_end,
                StudyBlock.end_at > target_start,
            )
        ).all()

    assert created == 1
    assert block.intake_enabled is True
    assert expired_block is not None
    assert expired_block.intake_enabled is False
    assert [enabled.block_id for enabled in enabled_overlaps] == [block.block_id]


def test_ensure_block_for_window_keeps_current_block_closed_for_preexisting_disabled_overlap(
    app_client,
) -> None:
    app, _client, settings = app_client
    existing_start = datetime(2031, 5, 1, 0, 0, tzinfo=UTC)
    existing_end = datetime(2031, 5, 8, 0, 0, tzinfo=UTC)
    target_start = datetime(2031, 5, 7, 0, 0, tzinfo=UTC)
    target_end = datetime(2031, 5, 14, 0, 0, tzinfo=UTC)
    now = existing_end + timedelta(minutes=DEFAULT_BLOCK_CLOSE_GRACE_MINUTES + 1)

    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.future_auto_created_blocks_intake_enabled = True
        expired_block = StudyBlock(
            block_id="ensure-overlap-expired-with-disabled",
            display_label="ensure-overlap-expired-with-disabled",
            start_at=existing_start,
            end_at=existing_end,
            intake_enabled=True,
        )
        disabled_block = StudyBlock(
            block_id="ensure-overlap-preexisting-disabled",
            display_label="ensure-overlap-preexisting-disabled",
            start_at=target_start - timedelta(hours=12),
            end_at=target_start + timedelta(days=2),
            intake_enabled=False,
        )
        session.add(expired_block)
        session.add(disabled_block)
        session.flush()
        expired_block_id = expired_block.id

        block, created = _ensure_block_for_window(
            session,
            start_at=target_start,
            end_at=target_end,
            now=now,
            settings=settings,
        )

        session.flush()
        expired_block = session.get(StudyBlock, expired_block_id)

    assert created == 1
    assert block.intake_enabled is False
    assert expired_block is not None
    assert expired_block.intake_enabled is False


def test_create_case_route_maps_generic_domain_conflict_to_http_409(monkeypatch) -> None:
    rollback_calls = 0

    class FakeSession:
        def rollback(self):
            nonlocal rollback_calls
            rollback_calls += 1

    def raise_conflict(*args, **kwargs):
        raise DomainConflictError("Intake-enabled blocks may not overlap other blocks.")

    monkeypatch.setattr(cases_route, "create_case_command", raise_conflict)

    auth_context = SimpleNamespace(
        user=SimpleNamespace(id=uuid4()),
        roles=frozenset({cases_route.UserRole.RATER}),
    )
    with pytest.raises(HTTPException) as exc_info:
        cases_route.create_case(
            SimpleNamespace(),
            auth_context=auth_context,
            session=FakeSession(),
        )

    assert exc_info.value.status_code == 409
    assert "may not overlap" in exc_info.value.detail
    assert rollback_calls == 1


def test_run_domain_action_rolls_back_before_mapping_domain_errors() -> None:
    class FakeSession:
        rollback_calls = 0

        def rollback(self):
            self.rollback_calls += 1

    session = FakeSession()

    with pytest.raises(HTTPException) as exc_info:
        run_domain_action(session, lambda: (_ for _ in ()).throw(DomainConflictError("conflict")))

    assert exc_info.value.status_code == 409
    assert session.rollback_calls == 1


def test_anes_a_intake_control_maps_exclusion_race_to_domain_conflict(
    app_client,
    monkeypatch,
) -> None:
    app, _client, settings = app_client
    existing_start = datetime(2032, 3, 1, 0, 0, tzinfo=UTC)
    existing_end = datetime(2032, 3, 8, 0, 0, tzinfo=UTC)
    disabled_start = datetime(2032, 3, 7, 0, 0, tzinfo=UTC)
    disabled_end = datetime(2032, 3, 14, 0, 0, tzinfo=UTC)
    now = disabled_start + timedelta(hours=12)

    monkeypatch.setattr(
        admin_blocks_service,
        "validate_intake_enabled_block_window",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        admin_blocks_service,
        "study_now",
        lambda session, *, settings: now,
    )

    with app.state.session_factory() as session:
        actor = session.exec(select(User).where(User.username == "admin")).one()
        session.add(
            StudyBlock(
                block_id="admin-overlap-enabled",
                display_label="admin-overlap-enabled",
                start_at=existing_start,
                end_at=existing_end,
                intake_enabled=True,
                phase=BlockStatus.PHASE_1_ACTIVE,
            )
        )
        session.add(
            StudyBlock(
                block_id="admin-overlap-disabled",
                display_label="admin-overlap-disabled",
                start_at=disabled_start,
                end_at=disabled_end,
                intake_enabled=False,
                phase=BlockStatus.PHASE_1_ACTIVE,
            )
        )
        session.flush()

        payload = AnesAIntakeControlUpdateRequest(
            intake_enabled=True,
            reason="Reopen intake.",
        )
        with pytest.raises(DomainConflictError, match="may not overlap"):
            admin_blocks_service.set_anes_a_intake_control(
                session,
                payload=payload,
                actor=actor,
                settings=settings,
            )
