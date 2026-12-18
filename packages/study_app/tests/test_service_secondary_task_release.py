from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
import study_app.services.transitions.admin_release as admin_release
import study_app.services.workflow_drafts as workflow_drafts
from sqlalchemy import update
from sqlmodel import select
from study_app.domain_errors import DomainBadRequestError, DomainConflictError, DomainInvariantError
from study_app.models import (
    AssignmentDecision,
    AssignmentOwnershipEndReason,
    AssignmentQueueItem,
    AssignmentQueueReason,
    AssignmentQueueStatus,
    Case,
    CaseParticipant,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    ReviewerEligibilityStatus,
    StudyRole,
    SystemEvent,
    SystemEventType,
    Task,
    TaskAssignmentRestriction,
    TaskEvent,
    TaskEventType,
    TaskRestrictionReasonCode,
    TaskRestrictionSource,
    TaskRestrictionStatus,
    TaskStatus,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.schemas_admin import ReleaseCommandTarget, ReleasePreviewTarget
from study_app.schemas_workflow import DraftSaveRequest, TaskEditLeaseIdentity, TaskTimerSnapshot
from study_app.services.assignment_integrity import audit_secondary_release_integrity
from study_app.services.assignment_resolution import (
    inspect_current_task_ownership_for_audit,
    require_current_secondary_task_ownership,
)
from study_app.services.assignments import _role_lock_key
from study_app.services.block_planner_shared import block_planner_mutation_lock_key
from study_app.services.secondary_workflow_lifecycle.task_restriction_queries import (
    active_task_restriction_map,
)
from study_app.services.task_edit_leases import acquire_task_edit_lease
from study_app.services.task_ownership import (
    close_task_ownership,
    current_task_work_artifact,
    ensure_task_work_artifact,
    resolve_task_work_attribution_block_id,
)
from study_app.services.task_restrictions import resolve_task_restriction
from study_app.services.task_work_artifact_status import (
    task_work_artifact_status_matches_task,
)
from study_app.services.task_work_context import (
    require_assignment_task_work_context,
    require_task_work_context,
    require_terminal_task_work_context,
)
from study_app.services.transitions.admin_release import (
    preview_release,
    release_task_for_reassignment,
)
from study_app.services.transitions.planner_publish_ownership import (
    publish_planner_assignment_ownership,
)
from study_app.services.transitions.reviewer_assignment_eligibility import (
    record_reviewer_eligibility,
    resolve_task_assignment_concern,
)
from study_app.services.transitions.secondary_task_release import (
    POLICIES,
    SecondaryTaskReleaseReason,
    SecondaryTaskReleaseRequest,
    _acquire_release_locks,
    _release_lock_key,
    build_secondary_release_plan,
    inspect_secondary_release_eligibility,
    release_secondary_task,
    validate_secondary_release_candidate,
)
from study_app.services.workflow_drafts import (
    ensure_task_draft,
    replace_task_draft,
    save_task_draft,
    update_draft_plan,
)
from study_app.sqltypes import sql_attr

from .api_helpers import (
    _anes_task,
    _case_uuid,
    _prepare_started_b_task,
    _task_public_id_for,
)


def _release_preview_target_for_task(session, task: Task) -> ReleasePreviewTarget:
    assert task.current_assignment_decision_id is not None
    assert task.current_work_artifact_id is not None
    assert task.assignee_user_id is not None
    role = task.role if isinstance(task.role, StudyRole) else StudyRole(str(task.role))
    return ReleasePreviewTarget(
        task_id=_task_public_id_for(session, task),
        task_uuid=task.id,
        role=role,
        assignment_decision_id=task.current_assignment_decision_id,
        task_work_artifact_id=task.current_work_artifact_id,
        assignee_user_id=task.assignee_user_id,
    )


def _task_identity_without_acquired_lease(task: Task) -> TaskEditLeaseIdentity:
    assert task.current_work_artifact_id is not None
    return TaskEditLeaseIdentity(
        client_device_id="service-test-device",
        client_session_id="service-test-session",
        tab_instance_id="service-test-tab",
        task_work_artifact_id=task.current_work_artifact_id,
    )


def _release_target_for_task(session, task: Task) -> ReleaseCommandTarget:
    return preview_release(
        session,
        target=_release_preview_target_for_task(session, task),
    ).preview.command_target


def _acquired_lease_identity_for_task(
    session,
    *,
    task: Task,
    actor: User,
) -> TaskEditLeaseIdentity:
    artifact = current_task_work_artifact(session, task=task)
    assert artifact is not None
    public_task_id = _task_public_id_for(session, task)
    identity = TaskEditLeaseIdentity(
        client_device_id="pytest-device",
        client_session_id=f"pytest-session-{public_task_id}",
        tab_instance_id=f"pytest-tab-{artifact.id}",
        task_work_artifact_id=artifact.id,
    )
    response = acquire_task_edit_lease(
        session,
        task=task,
        actor=actor,
        identity=identity,
    )
    assert response.lease is not None
    return identity.model_copy(update={"lease_generation": response.lease.lease_generation})


def _bulk_release_targets_for_tasks(
    session,
    tasks: list[Task],
) -> list[ReleaseCommandTarget]:
    return admin_release.preview_bulk_release(
        session,
        targets=[_release_preview_target_for_task(session, task) for task in tasks],
    ).preview.command_targets


def _publish_replacement_owner_for_task(session, *, task: Task, actor: User) -> User:
    case = session.get(Case, task.case_id)
    assert case is not None
    original_assignee_id = task.assignee_user_id
    assert original_assignee_id is not None
    active_assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
    assert active_assignment is not None
    replacement = session.exec(
        select(User).where(
            User.username != "admin",
            User.id != original_assignee_id,
        )
    ).first()
    assert replacement is not None
    assert case.block_id is not None
    publish_planner_assignment_ownership(
        session,
        case=case,
        role=task.role if isinstance(task.role, StudyRole) else StudyRole(str(task.role)),
        publish_block_id=case.block_id,
        planned_user_id=replacement.id,
        task=task,
        current_user_id=original_assignee_id,
        active_assignment=active_assignment,
        previous_assignment=active_assignment,
        accepted_version_id=uuid4(),
        accepted_version_number=7,
        actor_user_id=actor.id,
        occurred_at=datetime(2030, 3, 18, 18, 0, tzinfo=UTC),
    )
    session.flush()
    return replacement


def test_task_work_attribution_resolution_is_role_aware() -> None:
    case_id = uuid4()
    accrual_block_id = uuid4()
    assignment_block_id = uuid4()
    existing_artifact_block_id = uuid4()
    active_block_id = uuid4()
    cases = {
        case_id: SimpleNamespace(
            id=case_id,
            accrual_block_id=accrual_block_id,
            block_id=active_block_id,
        )
    }

    class FakeSession:
        def get(self, model, row_id):
            assert model is Case
            return cases.get(row_id)

    session = FakeSession()

    assert (
        resolve_task_work_attribution_block_id(
            session,
            task=SimpleNamespace(case_id=case_id, role=StudyRole.A),
        )
        == accrual_block_id
    )
    assert (
        resolve_task_work_attribution_block_id(
            session,
            task=SimpleNamespace(case_id=case_id, role=StudyRole.B),
        )
        == active_block_id
    )
    assert (
        resolve_task_work_attribution_block_id(
            session,
            task=SimpleNamespace(case_id=case_id, role=StudyRole.C),
            artifact=SimpleNamespace(attribution_block_id=existing_artifact_block_id),
        )
        == existing_artifact_block_id
    )
    assert (
        resolve_task_work_attribution_block_id(
            session,
            task=SimpleNamespace(case_id=case_id, role=StudyRole.D),
            assignment=SimpleNamespace(assignment_block_id=assignment_block_id),
            artifact=SimpleNamespace(attribution_block_id=existing_artifact_block_id),
        )
        == assignment_block_id
    )


def _released_assignment(session, *, task_id):
    return session.exec(
        select(AssignmentDecision)
        .where(AssignmentDecision.task_id == task_id)
        .order_by(sql_attr(AssignmentDecision.decided_at).desc())
    ).first()


def _active_assignment_for_task(session, *, task):
    return session.exec(
        select(AssignmentDecision).where(
            AssignmentDecision.case_id == task.case_id,
            AssignmentDecision.role == task.role,
            sql_attr(AssignmentDecision.ownership_ended_at).is_(None),
        )
    ).one()


def _assignment_concern_for_current_task(
    session,
    *,
    task: Task,
    reviewer_user_id,
    participant_user_id,
    status: ReviewerAssignmentConcernStatus = (
        ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE
    ),
) -> ReviewerAssignmentConcern:
    assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
    assert assignment is not None
    artifact_id = task.current_work_artifact_id or assignment.task_work_artifact_id
    assert artifact_id is not None
    return ReviewerAssignmentConcern(
        task_id=task.id,
        case_id=task.case_id,
        assignment_decision_id=assignment.id,
        task_work_artifact_id=artifact_id,
        reviewer_user_id=reviewer_user_id,
        participant_user_id=participant_user_id,
        status=status,
        opened_at=datetime.now(UTC),
        response_due_at=datetime.now(UTC) + timedelta(days=2),
    )


def _task_work_context(session, *, task: Task, actor: User):
    work = require_task_work_context(
        session,
        task=task,
        actor=actor,
        permission_message="Only the assignee may update this draft.",
        locked_message="Locked tasks may not be edited.",
    )
    return replace(
        work,
        edit_lease_identity=TaskEditLeaseIdentity(
            client_device_id="service-test-device",
            client_session_id="service-test-session",
            tab_instance_id="service-test-tab",
            task_work_artifact_id=work.artifact.id,
        ),
    )


def _assignment_task_work_context(session, *, task: Task):
    assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
    assert assignment is not None
    return require_assignment_task_work_context(
        session,
        task=task,
        assignment=assignment,
        actor=None,
    )


def test_secondary_release_bulk_locks_use_planner_role_order(monkeypatch) -> None:
    block_id = uuid4()
    case_b_id = uuid4()
    case_d_id = uuid4()
    task_b_id = uuid4()
    task_d_id = uuid4()
    task_b_request = SimpleNamespace(id=task_b_id)
    task_d_request = SimpleNamespace(id=task_d_id)
    case_b = SimpleNamespace(id=case_b_id, block_id=block_id)
    case_d = SimpleNamespace(id=case_d_id, block_id=block_id)
    tasks = {
        task_b_id: SimpleNamespace(id=task_b_id, case_id=case_b_id, role=StudyRole.B),
        task_d_id: SimpleNamespace(id=task_d_id, case_id=case_d_id, role=StudyRole.D),
    }
    cases = {case_b_id: case_b, case_d_id: case_d}

    class FakeSession:
        def get(self, model, key):
            if model is Task:
                return tasks[key]
            if model.__name__ == "Case":
                return cases[key]
            return None

    acquired: list[int] = []

    @contextmanager
    def recording_advisory_lock(session, lock_key):
        del session
        acquired.append(lock_key)
        yield

    monkeypatch.setattr(
        "study_app.services.transitions.secondary_task_release.advisory_lock",
        recording_advisory_lock,
    )

    with _acquire_release_locks(
        FakeSession(),
        requests=[
            SecondaryTaskReleaseRequest(
                task=task_d_request,
                reason_kind=SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE,
                reason_note="release D",
            ),
            SecondaryTaskReleaseRequest(
                task=task_b_request,
                reason_kind=SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE,
                reason_note="release B",
            ),
        ],
    ):
        pass

    release_locks = sorted(
        {
            _release_lock_key(case=case_b, role=StudyRole.B),
            _release_lock_key(case=case_d, role=StudyRole.D),
        }
    )
    assert acquired == [
        block_planner_mutation_lock_key(block_id),
        _role_lock_key(block_id, StudyRole.B),
        _role_lock_key(block_id, StudyRole.D),
        *release_locks,
    ]


def test_secondary_release_prior_care_records_participant_restriction_and_queue(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-prior-care",
        patient_mrn="SECONDARY-PRIOR-001",
        procedure_name="Secondary release prior care",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        result = release_secondary_task(
            session,
            task=task,
            actor=actor,
            reason_kind=SecondaryTaskReleaseReason.REVIEWER_PRIOR_CARE_DECLINE,
            reason_note="I previously took care of this patient.",
            lease_identity=_acquired_lease_identity_for_task(session, task=task, actor=actor),
        )
        session.flush()
        assignment = _released_assignment(session, task_id=task.id)
        participant = session.exec(
            select(CaseParticipant).where(
                CaseParticipant.case_id == _case_uuid(session, case_id),
                CaseParticipant.user_id == actor.id,
                sql_attr(CaseParticipant.removed_at).is_(None),
            )
        ).first()

    assert result.released_user_id == actor.id
    assert task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert task.assignee_user_id is None
    assert assignment is not None
    assert assignment.reviewer_eligibility_status == ReviewerEligibilityStatus.DECLINED_PRIOR_CARE
    assert participant is not None
    assert result.queue_item is not None
    assert result.queue_item.reason == AssignmentQueueReason.RELEASED_FOR_REVIEWER_EXPOSURE
    assert result.restriction is not None
    assert result.restriction.reason_code == TaskRestrictionReasonCode.PRIOR_CARE_RELATIONSHIP


def test_secondary_release_closes_current_artifact_and_preserves_work_state(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-artifact-source",
        patient_mrn="SECONDARY-ARTIFACT-001",
        procedure_name="Secondary release artifact source",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        artifact.draft_version = 4
        artifact.task_step = TaskStep.UTILITY_QUESTIONNAIRE
        session.add(artifact)
        session.flush()
        artifact_id = artifact.id

        release_secondary_task(
            session,
            task=task,
            actor=actor,
            reason_kind=SecondaryTaskReleaseReason.REVIEWER_INSUFFICIENT_EXPERTISE_DECLINE,
            reason_note="This case is outside my scope of practice.",
            lease_identity=_acquired_lease_identity_for_task(session, task=task, actor=actor),
            timer_snapshot=TaskTimerSnapshot(raw_elapsed_seconds=91, system_active_seconds=72),
        )
        session.flush()
        closed_artifact = session.get(TaskWorkArtifact, artifact_id)

    assert closed_artifact is not None
    assert closed_artifact.status == TaskWorkArtifactStatus.RELEASED
    assert closed_artifact.draft_version == 4
    assert closed_artifact.task_step == TaskStep.UTILITY_QUESTIONNAIRE
    assert closed_artifact.raw_elapsed_seconds == 0
    assert closed_artifact.system_active_seconds == 0
    assert task.current_work_artifact_id is None


def test_secondary_release_then_reassign_opens_new_owner_artifact(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-reassign-artifact",
        patient_mrn="SECONDARY-REASSIGN-ARTIFACT-001",
        procedure_name="Secondary release reassign artifact",
    )

    occurred_at = datetime(2030, 3, 18, 17, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        case = session.get(Case, task.case_id)
        assert case is not None
        admin = session.exec(select(User).where(User.username == "admin")).one()
        original_reviewer = session.exec(
            select(User).where(User.username == reviewer_username)
        ).one()
        replacement = session.exec(
            select(User).where(
                User.username != "admin",
                User.id != original_reviewer.id,
            )
        ).first()
        assert replacement is not None
        original_artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert original_artifact is not None
        original_artifact.draft_version = 3
        session.add(original_artifact)
        session.flush()

        release_result = release_task_for_reassignment(
            session,
            target=_release_target_for_task(session, task),
            actor=admin,
            reason="Release before reassignment.",
        )
        session.flush()
        assert release_result.affected_tasks == [task]
        previous_assignment = _released_assignment(session, task_id=task.id)
        assert previous_assignment is not None
        publish_block_id = case.block_id
        assert publish_block_id is not None

        ownership_result = publish_planner_assignment_ownership(
            session,
            case=case,
            role=StudyRole.B,
            publish_block_id=publish_block_id,
            planned_user_id=replacement.id,
            task=task,
            current_user_id=None,
            active_assignment=None,
            previous_assignment=previous_assignment,
            accepted_version_id=uuid4(),
            accepted_version_number=1,
            actor_user_id=admin.id,
            occurred_at=occurred_at,
        )
        session.flush()
        refreshed_original_artifact = session.get(TaskWorkArtifact, original_artifact.id)
        replacement_artifact = session.get(
            TaskWorkArtifact,
            ownership_result.assignment.task_work_artifact_id,
        )

    assert refreshed_original_artifact is not None
    assert refreshed_original_artifact.status == TaskWorkArtifactStatus.RELEASED
    assert refreshed_original_artifact.owner_user_id == original_reviewer.id
    assert refreshed_original_artifact.draft_version == 3
    assert replacement_artifact is not None
    assert replacement_artifact.id != original_artifact.id
    assert replacement_artifact.status == TaskWorkArtifactStatus.ACTIVE
    assert replacement_artifact.owner_user_id == replacement.id
    assert task.current_work_artifact_id == replacement_artifact.id
    assert task.current_assignment_decision_id == ownership_result.assignment.id
    assert task.assignee_user_id == replacement.id
    assert replacement_artifact.draft_version == 0


def test_planner_publish_reassignment_releases_prior_owner_and_opens_new_artifact(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="planner-active-reassign-new-artifact",
        patient_mrn="PLANNER-ACTIVE-REASSIGN-NEW-001",
        procedure_name="Planner active reassignment new artifact",
    )

    occurred_at = datetime(2030, 3, 18, 17, 30, tzinfo=UTC)
    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        case = session.get(Case, task.case_id)
        assert case is not None
        admin = session.exec(select(User).where(User.username == "admin")).one()
        original_reviewer = session.exec(
            select(User).where(User.username == reviewer_username)
        ).one()
        replacement = session.exec(
            select(User).where(
                User.username != "admin",
                User.id != original_reviewer.id,
            )
        ).first()
        assert replacement is not None
        active_assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        assert active_assignment is not None
        original_artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert original_artifact is not None
        original_artifact.draft_version = 4
        session.add(original_artifact)
        session.flush()
        publish_block_id = case.block_id
        assert publish_block_id is not None

        ownership_result = publish_planner_assignment_ownership(
            session,
            case=case,
            role=StudyRole.B,
            publish_block_id=publish_block_id,
            planned_user_id=replacement.id,
            task=task,
            current_user_id=original_reviewer.id,
            active_assignment=active_assignment,
            previous_assignment=active_assignment,
            accepted_version_id=uuid4(),
            accepted_version_number=2,
            actor_user_id=admin.id,
            occurred_at=occurred_at,
        )
        session.flush()
        refreshed_original_artifact = session.get(TaskWorkArtifact, original_artifact.id)
        replacement_artifact = session.get(
            TaskWorkArtifact,
            ownership_result.assignment.task_work_artifact_id,
        )

    assert active_assignment.released_at == occurred_at
    assert active_assignment.ownership_ended_at == occurred_at
    assert active_assignment.ownership_end_reason == AssignmentOwnershipEndReason.RELEASED
    assert active_assignment.override_reason == "planner_publish"
    assert refreshed_original_artifact is not None
    assert refreshed_original_artifact.status == TaskWorkArtifactStatus.RELEASED
    assert refreshed_original_artifact.last_released_at == occurred_at
    assert refreshed_original_artifact.draft_version == 4
    assert replacement_artifact is not None
    assert replacement_artifact.id != original_artifact.id
    assert replacement_artifact.status == TaskWorkArtifactStatus.ACTIVE
    assert replacement_artifact.owner_user_id == replacement.id
    assert task.current_work_artifact_id == replacement_artifact.id
    assert task.current_assignment_decision_id == ownership_result.assignment.id
    assert task.assignee_user_id == replacement.id


def test_planner_publish_same_reviewer_resumes_released_artifact(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="planner-active-reassign-resume-artifact",
        patient_mrn="PLANNER-ACTIVE-REASSIGN-RESUME-001",
        procedure_name="Planner active reassignment resume artifact",
    )

    occurred_at = datetime(2030, 3, 18, 18, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        case = session.get(Case, task.case_id)
        assert case is not None
        admin = session.exec(select(User).where(User.username == "admin")).one()
        reviewer = session.exec(select(User).where(User.username == reviewer_username)).one()
        active_assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        assert active_assignment is not None
        original_artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert original_artifact is not None
        original_artifact.draft_version = 6
        session.add(original_artifact)
        session.flush()
        publish_block_id = case.block_id
        assert publish_block_id is not None

        ownership_result = publish_planner_assignment_ownership(
            session,
            case=case,
            role=StudyRole.B,
            publish_block_id=publish_block_id,
            planned_user_id=reviewer.id,
            task=task,
            current_user_id=reviewer.id,
            active_assignment=active_assignment,
            previous_assignment=active_assignment,
            accepted_version_id=uuid4(),
            accepted_version_number=2,
            actor_user_id=admin.id,
            occurred_at=occurred_at,
        )
        session.flush()
        resumed_artifact = session.get(TaskWorkArtifact, original_artifact.id)

    assert active_assignment.released_at == occurred_at
    assert active_assignment.ownership_end_reason == AssignmentOwnershipEndReason.RELEASED
    assert ownership_result.assignment.id != active_assignment.id
    assert ownership_result.assignment.task_work_artifact_id == original_artifact.id
    assert resumed_artifact is not None
    assert resumed_artifact.status == TaskWorkArtifactStatus.ACTIVE
    assert resumed_artifact.owner_user_id == reviewer.id
    assert resumed_artifact.draft_version == 6
    assert resumed_artifact.last_released_at == occurred_at
    assert resumed_artifact.last_resumed_at is not None
    assert task.current_work_artifact_id == original_artifact.id
    assert task.current_assignment_decision_id == ownership_result.assignment.id
    assert task.assignee_user_id == reviewer.id


def test_actorless_terminal_closeout_closes_current_artifact_ledger(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-system-closeout",
        patient_mrn="SECONDARY-SYSTEM-CLOSE-001",
        procedure_name="Secondary system closeout",
    )

    occurred_at = datetime(2030, 3, 18, 15, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        artifact_id = task.current_work_artifact_id
        assignment_id = task.current_assignment_decision_id
        assert artifact_id is not None
        assert assignment_id is not None
        work = _assignment_task_work_context(session, task=task)
        work.close_for_submission(
            session,
            timer_snapshot=TaskTimerSnapshot(raw_elapsed_seconds=33, system_active_seconds=20),
            occurred_at=occurred_at,
        )
        session.flush()
        closed_artifact = session.get(TaskWorkArtifact, artifact_id)
        closed_assignment = session.get(AssignmentDecision, assignment_id)
        current_artifact = current_task_work_artifact(session, task=task)

    assert closed_artifact is not None
    assert closed_assignment is not None
    assert current_artifact is not None
    assert current_artifact.id == artifact_id
    assert closed_artifact.status == TaskWorkArtifactStatus.SUBMITTED
    assert closed_artifact.current_assignment_id is None
    assert closed_artifact.last_released_at == occurred_at
    assert closed_artifact.raw_elapsed_seconds == 0
    assert closed_artifact.system_active_seconds == 0
    assert closed_assignment.ownership_ended_at == occurred_at
    assert closed_assignment.ownership_end_reason == AssignmentOwnershipEndReason.SUBMITTED


def test_locked_task_rejects_active_current_artifact(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-locked-active-artifact",
        patient_mrn="SECONDARY-LOCKED-ACTIVE-001",
        procedure_name="Secondary locked active artifact",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        task.status = TaskStatus.TASK_LOCKED
        artifact.status = TaskWorkArtifactStatus.ACTIVE
        artifact.locked_at = datetime(2030, 3, 18, 17, 30, tzinfo=UTC)
        session.add(task)
        session.add(artifact)
        session.flush()

        with pytest.raises(DomainInvariantError):
            current_task_work_artifact(session, task=task)
        with pytest.raises(DomainInvariantError, match="status"):
            inspect_current_task_ownership_for_audit(session, task=task, strict=True)


@pytest.mark.parametrize(
    "task_status",
    [
        TaskStatus.TASK_ASSIGNED,
        TaskStatus.TASK_IN_PROGRESS,
        TaskStatus.TASK_OVERDUE_WARNING,
        TaskStatus.TASK_OVERDUE_ESCALATED,
    ],
)
def test_live_task_rejects_released_current_artifact(
    app_client,
    task_status: TaskStatus,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug=f"secondary-live-released-artifact-{task_status.value}",
        patient_mrn=f"SECONDARY-LIVE-RELEASED-{task_status.value.upper()}",
        procedure_name=f"Secondary live released artifact {task_status.value}",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        task.status = task_status
        artifact.status = TaskWorkArtifactStatus.RELEASED
        session.add(task)
        session.add(artifact)
        session.flush()

        assert not task_work_artifact_status_matches_task(
            task_status=task.status,
            artifact_status=artifact.status,
        )
        with pytest.raises(DomainInvariantError):
            current_task_work_artifact(session, task=task)
        with pytest.raises(DomainInvariantError, match="status"):
            inspect_current_task_ownership_for_audit(session, task=task, strict=True)


@pytest.mark.parametrize(
    "task_status",
    [TaskStatus.TASK_NEEDS_REASSIGNMENT, TaskStatus.TASK_SUPERSEDED],
)
def test_noncurrent_task_statuses_reject_current_artifact_pointer(
    app_client,
    task_status: TaskStatus,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug=f"secondary-noncurrent-artifact-{task_status.value}",
        patient_mrn=f"SECONDARY-NONCURRENT-{task_status.value.upper()}",
        procedure_name=f"Secondary noncurrent artifact {task_status.value}",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        task.status = task_status
        artifact.status = TaskWorkArtifactStatus.ACTIVE
        session.add(task)
        session.add(artifact)
        session.flush()

        assert not task_work_artifact_status_matches_task(
            task_status=task.status,
            artifact_status=artifact.status,
        )
        with pytest.raises(DomainInvariantError):
            current_task_work_artifact(session, task=task)
        with pytest.raises(DomainInvariantError, match="status"):
            inspect_current_task_ownership_for_audit(session, task=task, strict=True)


def test_ensure_task_work_artifact_resumes_released_artifact_without_current_pointer(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-resume-released-artifact",
        patient_mrn="SECONDARY-RESUME-RELEASED-001",
        procedure_name="Secondary resume released artifact",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        assert assignment is not None
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        artifact_id = artifact.id
        artifact.status = TaskWorkArtifactStatus.RELEASED
        artifact.last_released_at = datetime(2030, 3, 18, 18, 0, tzinfo=UTC)
        artifact.draft_version = 3
        task.current_work_artifact_id = None
        task.status = TaskStatus.TASK_ASSIGNED
        session.add(task)
        session.add(artifact)
        session.flush()

        resumed_artifact = ensure_task_work_artifact(
            session,
            task=task,
            owner_user_id=actor.id,
            assignment=assignment,
        )
        session.flush()

    assert resumed_artifact.id == artifact_id
    assert resumed_artifact.status == TaskWorkArtifactStatus.ACTIVE
    assert resumed_artifact.last_resumed_at is not None
    assert task.current_work_artifact_id == artifact_id
    assert resumed_artifact.draft_version == 3


@pytest.mark.parametrize(
    "artifact_status",
    [TaskWorkArtifactStatus.SUBMITTED, TaskWorkArtifactStatus.LOCKED],
)
def test_locked_task_accepts_terminal_current_artifact_without_assignment_pointer(
    app_client,
    artifact_status: TaskWorkArtifactStatus,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug=f"secondary-terminal-artifact-{artifact_status.value}",
        patient_mrn=f"SECONDARY-TERMINAL-{artifact_status.value.upper()}",
        procedure_name=f"Secondary terminal {artifact_status.value} artifact",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        task.status = TaskStatus.TASK_LOCKED
        task.current_assignment_decision_id = None
        artifact.status = artifact_status
        artifact.locked_at = datetime(2030, 3, 18, 17, 45, tzinfo=UTC)
        artifact.current_assignment_id = None
        session.add(task)
        session.add(artifact)
        session.flush()

        current_artifact = current_task_work_artifact(session, task=task)
        terminal_context = require_terminal_task_work_context(session, task=task)

    assert current_artifact is not None
    assert current_artifact.id == artifact.id
    assert terminal_context.artifact.id == artifact.id
    assert terminal_context.assignment is None


def test_locked_task_rejects_terminal_artifact_with_active_assignment_pointer(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-terminal-active-assignment",
        patient_mrn="SECONDARY-TERMINAL-ACTIVE-ASSIGNMENT",
        procedure_name="Secondary terminal active assignment",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        assignment_id = artifact.current_assignment_id
        assert assignment_id is not None
        task.status = TaskStatus.TASK_LOCKED
        task.current_assignment_decision_id = None
        artifact.status = TaskWorkArtifactStatus.LOCKED
        artifact.locked_at = datetime(2030, 3, 18, 17, 45, tzinfo=UTC)
        session.add(task)
        session.add(artifact)
        session.flush()

        with pytest.raises(DomainInvariantError, match="must not point to an assignment"):
            require_terminal_task_work_context(session, task=task)

        task.current_assignment_decision_id = assignment_id
        artifact.current_assignment_id = None
        session.add(task)
        session.add(artifact)
        session.flush()

        with pytest.raises(DomainInvariantError, match="must not point to an assignment"):
            require_terminal_task_work_context(session, task=task)


def test_locked_task_rejects_terminal_artifact_with_mismatched_owner(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-terminal-owner-mismatch",
        patient_mrn="SECONDARY-TERMINAL-OWNER-MISMATCH",
        procedure_name="Secondary terminal owner mismatch",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        other_user = session.exec(select(User).where(User.username == "rater1")).one()
        assert artifact is not None
        assert other_user.id != artifact.owner_user_id
        task.status = TaskStatus.TASK_LOCKED
        task.assignee_user_id = other_user.id
        task.current_assignment_decision_id = None
        artifact.status = TaskWorkArtifactStatus.LOCKED
        artifact.locked_at = datetime(2030, 3, 18, 17, 45, tzinfo=UTC)
        artifact.current_assignment_id = None
        session.add(task)
        session.add(artifact)
        session.flush()

        with pytest.raises(DomainInvariantError, match="does not match task owner"):
            require_terminal_task_work_context(session, task=task)


def test_terminal_closeout_supersedes_active_assignment_concern(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-closeout-supersedes-challenge",
        patient_mrn="SECONDARY-SUPERSEDE-CHALLENGE-001",
        procedure_name="Secondary closeout challenge supersede",
    )

    occurred_at = datetime(2030, 3, 18, 16, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        reviewer = session.exec(select(User).where(User.username == reviewer_username)).one()
        participant = session.exec(select(User).where(User.username == "rater1")).one()
        challenge = _assignment_concern_for_current_task(
            session,
            task=task,
            reviewer_user_id=reviewer.id,
            participant_user_id=participant.id,
        )
        session.add(challenge)
        session.flush()

        work = _assignment_task_work_context(session, task=task)
        work.close_for_submission(
            session,
            timer_snapshot=None,
            occurred_at=occurred_at,
        )
        session.flush()
        refreshed = session.get(ReviewerAssignmentConcern, challenge.id)

    assert refreshed is not None
    assert refreshed.status == ReviewerAssignmentConcernStatus.SUPERSEDED
    assert refreshed.resolved_at == occurred_at
    assert refreshed.resolution_reason == (
        "Task ownership ended before the assignment concern was resolved."
    )


def test_save_task_draft_increments_current_artifact_version(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-draft-artifact-version",
        patient_mrn="SECONDARY-DRAFT-ARTIFACT-001",
        procedure_name="Secondary draft artifact version",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        work = _task_work_context(session, task=task, actor=actor)
        initial_draft = ensure_task_draft(session, work=work)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        draft = save_task_draft(
            session,
            work=work,
            payload=DraftSaveRequest(
                lease_identity=work.edit_lease_identity,
                draft_version=artifact.draft_version,
                base_final_version=artifact.final_version,
                plan_text="Updated reviewer plan.",
                form_json=dict(initial_draft.form_json),
                questionnaire_json=dict(initial_draft.questionnaire_json),
            ),
        )
        session.flush()

    assert draft.task_work_artifact_id == artifact.id
    assert draft.draft_version == 2
    assert artifact.draft_version == 2


def test_ensure_task_draft_repairs_no_history_positive_counter(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-draft-no-history-counter",
        patient_mrn="SECONDARY-DRAFT-NO-HISTORY-001",
        procedure_name="Secondary draft no history counter",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        artifact.draft_version = 4
        session.add(artifact)
        session.flush()

        work = _task_work_context(session, task=task, actor=actor)
        draft = ensure_task_draft(session, work=work)
        session.flush()

    assert draft.draft_version == 1
    assert artifact.draft_version == 1


def test_draft_write_helpers_use_supplied_artifact_without_rediscovery(
    app_client,
    monkeypatch,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-draft-supplied-artifact",
        patient_mrn="SECONDARY-DRAFT-ARTIFACT-002",
        procedure_name="Secondary draft supplied artifact",
    )

    def fail_rediscovery(*_args, **_kwargs):
        raise AssertionError("draft helper rediscovered the current task work artifact")

    monkeypatch.setattr(workflow_drafts, "resolve_task_work_read_context", fail_rediscovery)

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None

        work = _task_work_context(session, task=task, actor=actor)
        assert work.artifact.id == artifact.id

        initial_draft = ensure_task_draft(session, work=work)
        update_draft_plan(
            session,
            work=work,
            plan_text="Supplied artifact plan.",
        )
        replacement = replace_task_draft(
            session,
            work=work,
            plan_text="Supplied artifact replacement.",
            form_json=dict(initial_draft.form_json),
            questionnaire_json=dict(initial_draft.questionnaire_json),
        )
        saved = save_task_draft(
            session,
            work=work,
            payload=DraftSaveRequest(
                lease_identity=work.edit_lease_identity,
                draft_version=artifact.draft_version,
                base_final_version=artifact.final_version,
                plan_text="Supplied artifact save.",
                form_json=dict(replacement.form_json),
                questionnaire_json=dict(replacement.questionnaire_json),
            ),
        )
        session.flush()

    assert initial_draft.task_work_artifact_id == artifact.id
    assert replacement.task_work_artifact_id == artifact.id
    assert saved.task_work_artifact_id == artifact.id
    assert artifact.draft_version == saved.draft_version


def test_live_task_work_requires_current_artifact_pointer(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-live-work-no-artifact-pointer",
        patient_mrn="SECONDARY-LIVE-WORK-ARTIFACT-001",
        procedure_name="Secondary live work missing artifact pointer",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        artifact_id = task.current_work_artifact_id
        assert artifact_id is not None
        assert session.get(TaskWorkArtifact, artifact_id) is not None
        task.current_work_artifact_id = None
        session.add(task)
        session.flush()

        with pytest.raises(DomainInvariantError, match="current work artifact pointer"):
            current_task_work_artifact(session, task=task)
        with pytest.raises(DomainInvariantError, match="current work artifact pointer"):
            require_task_work_context(
                session,
                task=task,
                actor=actor,
                permission_message="Only the assignee may update this draft.",
                locked_message="Locked tasks may not be edited.",
            )


def test_live_close_rejects_missing_current_assignment_pointer(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-close-no-assignment-pointer",
        patient_mrn="SECONDARY-CLOSE-ASSIGNMENT-001",
        procedure_name="Secondary close missing assignment pointer",
    )

    occurred_at = datetime(2030, 3, 18, 18, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert assignment is not None
        assert artifact is not None
        task.current_assignment_decision_id = None
        session.add(task)
        session.flush()

        with pytest.raises(DomainInvariantError, match="current assignment pointer"):
            close_task_ownership(
                session,
                task=task,
                end_reason=AssignmentOwnershipEndReason.SUBMITTED,
                timer_snapshot=TaskTimerSnapshot(
                    raw_elapsed_seconds=33,
                    system_active_seconds=20,
                ),
                occurred_at=occurred_at,
                actor_user_id=actor.id,
            )
        session.flush()
        session.refresh(assignment)
        session.refresh(artifact)

    assert assignment.ownership_ended_at is None
    assert artifact.status == TaskWorkArtifactStatus.ACTIVE


def test_task_work_projection_rejects_stale_assignment_pointer(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-stale-projection-assignment",
        patient_mrn="SECONDARY-STALE-PROJECTION-001",
        procedure_name="Secondary stale projection assignment",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        assignment_id = task.current_assignment_decision_id
        assert assignment_id is not None
        work = _task_work_context(session, task=task, actor=actor)
        assert work.assignment is not None
        original_draft_version = work.artifact.draft_version

        session.exec(
            update(Task)
            .where(Task.id == task.id)
            .values(current_assignment_decision_id=None)
            .execution_options(synchronize_session=False)
        )
        session.flush()
        work.artifact.draft_version += 1

        with pytest.raises(DomainInvariantError, match="current assignment pointer"):
            work.project(
                session,
                occurred_at=datetime(2030, 3, 18, 18, 30, tzinfo=UTC),
            )

        with session.no_autoflush:
            db_current_assignment_id = session.exec(
                select(Task.current_assignment_decision_id).where(Task.id == task.id)
            ).one()
            db_draft_version = session.exec(
                select(TaskWorkArtifact.draft_version).where(
                    TaskWorkArtifact.id == work.artifact.id
                )
            ).one()
            assignment = session.get(AssignmentDecision, assignment_id)

    assert db_current_assignment_id is None
    assert db_draft_version == original_draft_version
    assert assignment is not None
    assert assignment.ownership_ended_at is None


def test_task_work_mutation_scope_revalidates_stale_context_before_mutation(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-mutation-entry-stale-context",
        patient_mrn="SECONDARY-MUTATION-ENTRY-STALE-001",
        procedure_name="Secondary mutation entry stale context",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        work = _task_work_context(session, task=task, actor=actor)
        original_draft_version = work.artifact.draft_version

        session.exec(
            update(Task)
            .where(Task.id == task.id)
            .values(current_assignment_decision_id=None)
            .execution_options(synchronize_session=False)
        )
        session.flush()

        with pytest.raises(DomainInvariantError, match="current assignment pointer"):
            with work.mutation(session, require_active=True):
                work.artifact.draft_version += 1

        with session.no_autoflush:
            db_draft_version = session.exec(
                select(TaskWorkArtifact.draft_version).where(
                    TaskWorkArtifact.id == work.artifact.id
                )
            ).one()

    assert db_draft_version == original_draft_version


def test_task_work_mutation_scope_revalidates_stale_context_on_successful_exit(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-mutation-exit-stale-context",
        patient_mrn="SECONDARY-MUTATION-EXIT-STALE-001",
        procedure_name="Secondary mutation exit stale context",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        assignment_id = task.current_assignment_decision_id
        assert assignment_id is not None
        work = _task_work_context(session, task=task, actor=actor)
        original_draft_version = work.artifact.draft_version

        with pytest.raises(DomainInvariantError, match="current assignment pointer"):
            with work.mutation(session, require_active=True):
                work.artifact.draft_version += 1
                session.add(work.artifact)
                session.exec(
                    update(Task)
                    .where(Task.id == task.id)
                    .values(current_assignment_decision_id=None)
                    .execution_options(synchronize_session=False)
                )

        session.rollback()

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        assert task.current_assignment_decision_id == assignment_id
        assert artifact.draft_version == original_draft_version


def test_secondary_release_insufficient_expertise_does_not_add_participant(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-expertise",
        patient_mrn="SECONDARY-EXPERTISE-001",
        procedure_name="Secondary release expertise",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        result = release_secondary_task(
            session,
            task=task,
            actor=actor,
            reason_kind=SecondaryTaskReleaseReason.REVIEWER_INSUFFICIENT_EXPERTISE_DECLINE,
            reason_note="This case is outside my scope of practice.",
            lease_identity=_acquired_lease_identity_for_task(session, task=task, actor=actor),
        )
        session.flush()
        participant = session.exec(
            select(CaseParticipant).where(
                CaseParticipant.case_id == _case_uuid(session, case_id),
                CaseParticipant.user_id == actor.id,
                sql_attr(CaseParticipant.removed_at).is_(None),
            )
        ).first()

    assert participant is None
    assert result.queue_item is not None
    assert result.queue_item.reason == AssignmentQueueReason.INSUFFICIENT_EXPERTISE_RELEASED
    assert result.restriction is not None
    assert result.restriction.reason_code == TaskRestrictionReasonCode.COVERAGE_DECISION


def test_secondary_release_rejects_insufficient_expertise_with_active_challenge(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-active-challenge",
        patient_mrn="SECONDARY-CHALLENGE-001",
        procedure_name="Secondary release active challenge",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        challenge = _assignment_concern_for_current_task(
            session,
            task=task,
            reviewer_user_id=actor.id,
            participant_user_id=actor.id,
        )
        session.add(challenge)
        session.flush()

        with pytest.raises(DomainConflictError):
            release_secondary_task(
                session,
                task=task,
                actor=actor,
                reason_kind=SecondaryTaskReleaseReason.REVIEWER_INSUFFICIENT_EXPERTISE_DECLINE,
                reason_note="This case is outside my scope of practice.",
                lease_identity=_acquired_lease_identity_for_task(session, task=task, actor=actor),
            )

        queue_item = session.exec(
            select(AssignmentQueueItem).where(
                AssignmentQueueItem.task_id == task.id,
                AssignmentQueueItem.status == AssignmentQueueStatus.OPEN,
            )
        ).first()
        restriction = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == task.case_id,
                TaskAssignmentRestriction.status == TaskRestrictionStatus.ACTIVE,
            )
        ).first()

    assert task.assignee_user_id == actor.id
    assert task.status != TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert queue_item is None
    assert restriction is None


def test_reviewer_prior_care_decline_with_active_challenge_logs_challenge_resolution(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-challenge-resolution-event",
        patient_mrn="SECONDARY-CHALLENGE-EVENT-001",
        procedure_name="Secondary release challenge event",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        challenge = _assignment_concern_for_current_task(
            session,
            task=task,
            reviewer_user_id=actor.id,
            participant_user_id=actor.id,
        )
        session.add(challenge)
        session.flush()

        record_reviewer_eligibility(
            session,
            task=task,
            actor=actor,
            decision=ReviewerEligibilityStatus.DECLINED_PRIOR_CARE,
            lease_identity=_acquired_lease_identity_for_task(session, task=task, actor=actor),
            reason="I previously cared for this patient.",
        )
        session.flush()
        task_event = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.event_type == TaskEventType.ASSIGNMENT_CONCERN_RESOLVED,
            )
        ).first()
        system_event = session.exec(
            select(SystemEvent).where(
                SystemEvent.task_id == task.id,
                SystemEvent.event_type == SystemEventType.ASSIGNMENT_CONCERN_RESOLVED,
            )
        ).first()

    assert challenge.status == ReviewerAssignmentConcernStatus.REVIEWER_CONFIRMED_CONCERN
    assert task_event is not None
    assert task_event.payload_json["decision"] == "confirm_concern"
    assert system_event is not None
    assert system_event.payload_json["decision"] == "confirm_concern"


def test_phase3_reviewer_attestation_rejects_active_assignment_concern(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="reviewer-eligibility-active-concern",
        patient_mrn="REVIEWER-ELIGIBILITY-ACTIVE-CONCERN-001",
        procedure_name="Reviewer eligibility active concern",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        challenge = _assignment_concern_for_current_task(
            session,
            task=task,
            reviewer_user_id=actor.id,
            participant_user_id=actor.id,
        )
        session.add(challenge)
        session.flush()

        with pytest.raises(DomainConflictError, match="active assignment concern"):
            record_reviewer_eligibility(
                session,
                task=task,
                actor=actor,
                decision=ReviewerEligibilityStatus.ATTESTED_ELIGIBLE,
                lease_identity=_acquired_lease_identity_for_task(session, task=task, actor=actor),
            )

    assert challenge.status == ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE


def test_reviewer_eligibility_locked_task_requires_current_assignee(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="reviewer-eligibility-locked-no-current",
        patient_mrn="REVIEWER-ELIGIBILITY-LOCKED-NO-CURRENT-001",
        procedure_name="Reviewer eligibility locked no current",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        lease_identity = _acquired_lease_identity_for_task(session, task=task, actor=actor)
        task.status = TaskStatus.TASK_LOCKED
        task.assignee_user_id = None
        task.current_assignment_decision_id = None
        task.current_work_artifact_id = None
        session.add(task)
        session.flush()

        with pytest.raises(PermissionError):
            record_reviewer_eligibility(
                session,
                task=task,
                actor=actor,
                decision=ReviewerEligibilityStatus.ATTESTED_ELIGIBLE,
                lease_identity=lease_identity,
            )


def test_reviewer_eligibility_reassigned_task_requires_current_assignee(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="reviewer-eligibility-reassigned-no-current",
        patient_mrn="REVIEWER-ELIGIBILITY-REASSIGNED-NO-CURRENT-001",
        procedure_name="Reviewer eligibility reassigned no current",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        lease_identity = _acquired_lease_identity_for_task(session, task=task, actor=actor)
        assignment = _active_assignment_for_task(session, task=task)
        assignment.ownership_ended_at = datetime.now(UTC)
        assignment.released_at = assignment.ownership_ended_at
        task.status = TaskStatus.TASK_NEEDS_REASSIGNMENT
        task.assignee_user_id = None
        task.current_assignment_decision_id = None
        task.current_work_artifact_id = None
        session.add(assignment)
        session.add(task)
        session.flush()

        with pytest.raises(PermissionError):
            record_reviewer_eligibility(
                session,
                task=task,
                actor=actor,
                decision=ReviewerEligibilityStatus.ATTESTED_ELIGIBLE,
                lease_identity=lease_identity,
            )


def test_reviewer_eligibility_ended_current_assignment_pointer_raises_invariant(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="reviewer-eligibility-no-active-assignment",
        patient_mrn="REVIEWER-ELIGIBILITY-NO-ACTIVE-001",
        procedure_name="Reviewer eligibility no active assignment",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        lease_identity = _acquired_lease_identity_for_task(session, task=task, actor=actor)
        assignment = _active_assignment_for_task(session, task=task)
        assignment.ownership_ended_at = datetime.now(UTC)
        session.add(assignment)
        session.flush()

        with pytest.raises(DomainInvariantError):
            record_reviewer_eligibility(
                session,
                task=task,
                actor=actor,
                decision=ReviewerEligibilityStatus.ATTESTED_ELIGIBLE,
                lease_identity=lease_identity,
            )


def test_reviewer_eligibility_assigned_missing_current_assignment_pointer_raises_invariant(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="reviewer-eligibility-missing-assignment-pointer",
        patient_mrn="REVIEWER-ELIGIBILITY-MISSING-ASSIGNMENT-POINTER-001",
        procedure_name="Reviewer eligibility missing assignment pointer",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        lease_identity = _acquired_lease_identity_for_task(session, task=task, actor=actor)
        assert task.assignee_user_id == actor.id
        assert task.status != TaskStatus.TASK_NEEDS_REASSIGNMENT
        task.current_assignment_decision_id = None
        session.add(task)
        session.flush()

        with pytest.raises(DomainInvariantError):
            record_reviewer_eligibility(
                session,
                task=task,
                actor=actor,
                decision=ReviewerEligibilityStatus.ATTESTED_ELIGIBLE,
                lease_identity=lease_identity,
            )


def test_reviewer_eligibility_assigned_missing_current_artifact_pointer_raises_invariant(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="reviewer-eligibility-missing-artifact-pointer",
        patient_mrn="REVIEWER-ELIGIBILITY-MISSING-ARTIFACT-POINTER-001",
        procedure_name="Reviewer eligibility missing artifact pointer",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        lease_identity = _acquired_lease_identity_for_task(session, task=task, actor=actor)
        assert task.assignee_user_id == actor.id
        assert task.status != TaskStatus.TASK_NEEDS_REASSIGNMENT
        task.current_work_artifact_id = None
        session.add(task)
        session.flush()

        with pytest.raises(DomainInvariantError):
            record_reviewer_eligibility(
                session,
                task=task,
                actor=actor,
                decision=ReviewerEligibilityStatus.ATTESTED_ELIGIBLE,
                lease_identity=lease_identity,
            )


def test_reviewer_eligibility_different_active_assignee_raises_permission_error(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="reviewer-eligibility-different-active-assignee",
        patient_mrn="REVIEWER-ELIGIBILITY-DIFFERENT-ACTIVE-001",
        procedure_name="Reviewer eligibility different active assignee",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == "admin")).one()

        with pytest.raises(PermissionError):
            record_reviewer_eligibility(
                session,
                task=task,
                actor=actor,
                decision=ReviewerEligibilityStatus.ATTESTED_ELIGIBLE,
                lease_identity=_task_identity_without_acquired_lease(task),
            )


def test_reviewer_eligibility_corrupt_artifact_mismatch_raises_invariant(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="reviewer-eligibility-corrupt-artifact",
        patient_mrn="REVIEWER-ELIGIBILITY-CORRUPT-ARTIFACT-001",
        procedure_name="Reviewer eligibility corrupt artifact",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        lease_identity = _acquired_lease_identity_for_task(session, task=task, actor=actor)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        artifact.role = StudyRole.C
        session.add(artifact)
        session.flush()

        with pytest.raises(DomainInvariantError):
            record_reviewer_eligibility(
                session,
                task=task,
                actor=actor,
                decision=ReviewerEligibilityStatus.ATTESTED_ELIGIBLE,
                lease_identity=lease_identity,
            )


def test_secondary_release_rejects_assignment_artifact_drift(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-legacy-assignment",
        patient_mrn="SECONDARY-LEGACY-001",
        procedure_name="Secondary release legacy assignment",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        assignment = _active_assignment_for_task(session, task=task)
        drift_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=task.case_id,
            role=task.role,
            owner_user_id=assignment.assigned_user_id,
            status=TaskWorkArtifactStatus.ABANDONED,
            attribution_block_id=assignment.assignment_block_id,
        )
        session.add(drift_artifact)
        session.flush()
        assignment.task_work_artifact_id = drift_artifact.id
        session.add(assignment)
        session.flush()

        with pytest.raises(DomainInvariantError, match="artifact"):
            release_secondary_task(
                session,
                task=task,
                actor=admin,
                reason_kind=SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE,
                reason_note="Admin release legacy assignment.",
            )
        session.flush()

    assert assignment.ownership_ended_at is None
    assert task.assignee_user_id is not None
    assert task.status != TaskStatus.TASK_NEEDS_REASSIGNMENT


def test_secondary_release_rejects_assigned_task_without_active_assignment(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-missing-assignment",
        patient_mrn="SECONDARY-MISSING-001",
        procedure_name="Secondary release missing assignment",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        original_assignee = task.assignee_user_id
        assignment = _active_assignment_for_task(session, task=task)
        assignment.ownership_ended_at = datetime.now(UTC)
        task.current_assignment_decision_id = None
        session.add(assignment)
        session.add(task)
        session.flush()

        with pytest.raises(DomainInvariantError):
            release_secondary_task(
                session,
                task=task,
                actor=admin,
                reason_kind=SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE,
                reason_note="Admin release without assignment.",
            )

    assert task.assignee_user_id == original_assignee
    assert task.status != TaskStatus.TASK_NEEDS_REASSIGNMENT


def test_integrity_audit_allows_started_override_queue_on_assigned_task(app_client) -> None:
    app, client, _settings = app_client
    block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-started-override-queue",
        patient_mrn="SECONDARY-STARTED-OVERRIDE-001",
        procedure_name="Secondary release started override queue",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        assignment = _active_assignment_for_task(session, task=task)
        session.add(
            AssignmentQueueItem(
                task_id=task.id,
                case_id=task.case_id,
                block_id=block_id,
                role=StudyRole.B,
                status=AssignmentQueueStatus.OPEN,
                reason=AssignmentQueueReason.STARTED_TASK_OVERRIDE_REQUIRED,
                source_assignment_decision_id=assignment.id,
            )
        )
        session.flush()
        issue_codes = {issue.code for issue in audit_secondary_release_integrity(session)}

    assert task.status != TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert task.assignee_user_id is not None
    assert "open_queue_task_not_awaiting_reassignment" not in issue_codes
    assert "invalid_started_task_override_queue_item" not in issue_codes


def test_integrity_audit_allows_admin_resolved_reviewer_skip_restriction(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-resolved-skip-restriction",
        patient_mrn="SECONDARY-RESOLVED-SKIP-RESTRICTION",
        procedure_name="Secondary release resolved skip restriction",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        reviewer = session.exec(select(User).where(User.username == reviewer_username)).one()
        admin = session.exec(select(User).where(User.username == "admin")).one()

        record_reviewer_eligibility(
            session,
            task=task,
            actor=reviewer,
            decision=ReviewerEligibilityStatus.DECLINED_PRIOR_CARE,
            lease_identity=_acquired_lease_identity_for_task(
                session,
                task=task,
                actor=reviewer,
            ),
            reason="I previously cared for this patient.",
        )
        restriction = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == task.case_id,
                TaskAssignmentRestriction.task_key == "anes_b_evaluation",
                TaskAssignmentRestriction.restricted_user_id == reviewer.id,
                TaskAssignmentRestriction.reason_code
                == TaskRestrictionReasonCode.PRIOR_CARE_RELATIONSHIP,
                TaskAssignmentRestriction.status == TaskRestrictionStatus.ACTIVE,
            )
        ).one()
        issue_codes_before_resolve = {
            issue.code for issue in audit_secondary_release_integrity(session)
        }

        resolve_task_restriction(
            session,
            restriction_id=restriction.id,
            actor_user_id=admin.id,
            resolution_note="Admin reviewed and released the restriction.",
        )
        issue_codes_after_resolve = {
            issue.code for issue in audit_secondary_release_integrity(session)
        }

    assert "reviewer_skip_missing_restriction" not in issue_codes_before_resolve
    assert "reviewer_skip_missing_restriction" not in issue_codes_after_resolve


def test_integrity_audit_flags_started_override_queue_without_current_assignment(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-stale-started-override-queue",
        patient_mrn="SECONDARY-STALE-STARTED-OVERRIDE-001",
        procedure_name="Secondary release stale started override queue",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        assignment = _active_assignment_for_task(session, task=task)
        task.status = TaskStatus.TASK_NEEDS_REASSIGNMENT
        task.assignee_user_id = None
        task.current_assignment_decision_id = None
        session.add(task)
        session.add(
            AssignmentQueueItem(
                task_id=task.id,
                case_id=task.case_id,
                block_id=block_id,
                role=StudyRole.B,
                status=AssignmentQueueStatus.OPEN,
                reason=AssignmentQueueReason.STARTED_TASK_OVERRIDE_REQUIRED,
                source_assignment_decision_id=assignment.id,
            )
        )
        session.flush()
        issue_codes = {issue.code for issue in audit_secondary_release_integrity(session)}

    assert "invalid_started_task_override_queue_item" in issue_codes
    assert "open_queue_task_not_awaiting_reassignment" not in issue_codes


def test_integrity_audit_flags_started_override_queue_with_stale_source_assignment(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-stale-started-source-queue",
        patient_mrn="SECONDARY-STALE-STARTED-SOURCE-001",
        procedure_name="Secondary release stale started source queue",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        current_assignment = _active_assignment_for_task(session, task=task)
        stale_assignment = AssignmentDecision(
            case_id=task.case_id,
            role=StudyRole.B,
            assigned_user_id=current_assignment.assigned_user_id,
            task_id=task.id,
            task_work_artifact_id=current_assignment.task_work_artifact_id,
            assignment_block_id=current_assignment.assignment_block_id,
            ownership_ended_at=datetime.now(UTC),
            released_at=datetime.now(UTC),
        )
        session.add(stale_assignment)
        session.flush()
        session.add(
            AssignmentQueueItem(
                task_id=task.id,
                case_id=task.case_id,
                block_id=block_id,
                role=StudyRole.B,
                status=AssignmentQueueStatus.OPEN,
                reason=AssignmentQueueReason.STARTED_TASK_OVERRIDE_REQUIRED,
                source_assignment_decision_id=stale_assignment.id,
            )
        )
        session.flush()
        issue_codes = {issue.code for issue in audit_secondary_release_integrity(session)}

    assert task.status != TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert task.assignee_user_id is not None
    assert "invalid_started_task_override_queue_item" in issue_codes
    assert "open_queue_task_not_awaiting_reassignment" not in issue_codes


def test_integrity_audit_flags_started_override_queue_without_task(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-started-override-missing-task",
        patient_mrn="SECONDARY-STARTED-OVERRIDE-MISSING-TASK-001",
        procedure_name="Secondary release started override missing task",
    )

    with app.state.session_factory() as session:
        case_uuid = _case_uuid(session, case_id)
        session.add(
            AssignmentQueueItem(
                task_id=None,
                case_id=case_uuid,
                block_id=block_id,
                role=StudyRole.B,
                status=AssignmentQueueStatus.OPEN,
                reason=AssignmentQueueReason.STARTED_TASK_OVERRIDE_REQUIRED,
            )
        )
        session.flush()
        issue_codes = {issue.code for issue in audit_secondary_release_integrity(session)}

    assert "invalid_started_task_override_queue_item" in issue_codes
    assert "open_queue_task_not_awaiting_reassignment" not in issue_codes


def test_secondary_release_rejects_task_id_fallback_without_current_assignment_pointer(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-missing-pointer",
        patient_mrn="SECONDARY-MISSING-POINTER-001",
        procedure_name="Secondary release missing pointer",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        assignment = _active_assignment_for_task(session, task=task)
        assert assignment.task_id == task.id
        task.current_assignment_decision_id = None
        session.add(task)
        session.flush()

        with pytest.raises(DomainInvariantError, match="pointer"):
            require_current_secondary_task_ownership(session, task=task)
        audit_snapshot = inspect_current_task_ownership_for_audit(session, task=task)
        issue_codes = {issue.code for issue in audit_secondary_release_integrity(session)}
        with pytest.raises(DomainInvariantError, match="pointer"):
            release_secondary_task(
                session,
                task=task,
                actor=admin,
                reason_kind=SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE,
                reason_note="Admin release without current assignment pointer.",
            )

    assert audit_snapshot.source == "task_id"
    assert audit_snapshot.assignment == assignment
    assert "active_assignment_not_current" in issue_codes
    assert assignment.ownership_ended_at is None
    assert task.assignee_user_id is not None
    assert task.status != TaskStatus.TASK_NEEDS_REASSIGNMENT


def test_secondary_release_rejects_missing_artifact_pointer_while_audit_reports_issue(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-missing-artifact-pointer",
        patient_mrn="SECONDARY-MISSING-ARTIFACT-001",
        procedure_name="Secondary release missing artifact pointer",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        assignment = _active_assignment_for_task(session, task=task)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        assert assignment.task_work_artifact_id == artifact.id
        task.current_work_artifact_id = None
        session.add(task)
        session.flush()

        with pytest.raises(DomainInvariantError, match="current work artifact pointer"):
            require_current_secondary_task_ownership(session, task=task)
        audit_snapshot = inspect_current_task_ownership_for_audit(session, task=task)
        issue_codes = {issue.code for issue in audit_secondary_release_integrity(session)}
        with pytest.raises(DomainInvariantError, match="current work artifact pointer"):
            release_secondary_task(
                session,
                task=task,
                actor=admin,
                reason_kind=SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE,
                reason_note="Admin release without current artifact pointer.",
            )

    assert audit_snapshot.source == "current_pointer"
    assert audit_snapshot.assignment == assignment
    assert audit_snapshot.artifact == artifact
    assert "assigned_task_missing_current_artifact_pointer" in audit_snapshot.issues
    assert "assigned_task_missing_current_artifact_pointer" in issue_codes
    assert assignment.ownership_ended_at is None
    assert task.assignee_user_id is not None
    assert task.status != TaskStatus.TASK_NEEDS_REASSIGNMENT


def test_secondary_release_rejects_duplicate_active_assignment_on_task(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-duplicate-active-assignment",
        patient_mrn="SECONDARY-DUPLICATE-ACTIVE-001",
        procedure_name="Secondary release duplicate active assignment",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        assignment = _active_assignment_for_task(session, task=task)
        duplicate_assignment = AssignmentDecision(
            case_id=assignment.case_id,
            role=StudyRole.C,
            assigned_user_id=assignment.assigned_user_id,
            task_id=assignment.task_id,
            task_work_artifact_id=assignment.task_work_artifact_id,
            assignment_block_id=assignment.assignment_block_id,
            decided_by_user_id=assignment.decided_by_user_id,
            decided_at=assignment.decided_at + timedelta(seconds=1),
            score_json=dict(assignment.score_json or {}),
            published_at=assignment.published_at,
            override_reason="test_duplicate_active_assignment",
        )
        session.add(duplicate_assignment)
        session.flush()

        with pytest.raises(DomainInvariantError, match="multiple active assignments"):
            require_current_secondary_task_ownership(session, task=task)
        with pytest.raises(DomainInvariantError, match="multiple active assignments"):
            release_secondary_task(
                session,
                task=task,
                actor=admin,
                reason_kind=SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE,
                reason_note="Admin release with duplicate active assignment.",
            )

    assert assignment.ownership_ended_at is None
    assert duplicate_assignment.ownership_ended_at is None
    assert task.assignee_user_id is not None
    assert task.status != TaskStatus.TASK_NEEDS_REASSIGNMENT


def test_secondary_release_rejects_case_role_assignment_for_different_task(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-wrong-task-link",
        patient_mrn="SECONDARY-WRONG-LINK-001",
        procedure_name="Secondary release wrong task link",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        other_task = session.exec(
            select(Task).where(Task.case_id == task.case_id, Task.role == StudyRole.C)
        ).first()
        if other_task is None:
            other_task = Task(case_id=task.case_id, role=StudyRole.C)
            session.add(other_task)
            session.flush()
        admin = session.exec(select(User).where(User.username == "admin")).one()
        assignment = _active_assignment_for_task(session, task=task)
        assignment.task_id = other_task.id
        task.current_assignment_decision_id = None
        session.add(assignment)
        session.add(task)
        session.flush()

        with pytest.raises(DomainInvariantError):
            release_secondary_task(
                session,
                task=task,
                actor=admin,
                reason_kind=SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE,
                reason_note="Admin release wrong task link.",
            )

    assert assignment.ownership_ended_at is None
    assert task.assignee_user_id is not None


def test_secondary_release_rejects_wrong_reviewer_challenge(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-wrong-reviewer-challenge",
        patient_mrn="SECONDARY-WRONG-REVIEWER-001",
        procedure_name="Secondary release wrong reviewer challenge",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        wrong_reviewer = session.exec(select(User).where(User.username == "admin")).one()
        challenge = _assignment_concern_for_current_task(
            session,
            task=task,
            reviewer_user_id=wrong_reviewer.id,
            participant_user_id=wrong_reviewer.id,
        )
        session.add(challenge)
        session.flush()

        with pytest.raises(PermissionError):
            release_secondary_task(
                session,
                task=task,
                actor=actor,
                reason_kind=SecondaryTaskReleaseReason.REVIEWER_CONFIRMED_ASSIGNMENT_CONCERN,
                reason_note="I previously took care of this patient.",
                lease_identity=_acquired_lease_identity_for_task(session, task=task, actor=actor),
                concern=challenge,
            )

    assert task.assignee_user_id == actor.id
    assert challenge.status == ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE


def test_phase3_reviewer_concern_response_rejects_non_owner_actor(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-response-non-owner",
        patient_mrn="SECONDARY-RESPONSE-NON-OWNER-001",
        procedure_name="Secondary response non-owner",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        reviewer = session.exec(select(User).where(User.username == reviewer_username)).one()
        non_owner = session.exec(select(User).where(User.username == "admin")).one()
        challenge = _assignment_concern_for_current_task(
            session,
            task=task,
            reviewer_user_id=reviewer.id,
            participant_user_id=reviewer.id,
        )
        session.add(challenge)
        session.flush()

        with pytest.raises(PermissionError, match="current assignee"):
            resolve_task_assignment_concern(
                session,
                task=task,
                actor=non_owner,
                lease_identity=_task_identity_without_acquired_lease(task),
                decision="reaffirm_eligible",
            )

    assert task.assignee_user_id == reviewer.id
    assert challenge.status == ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE


def test_secondary_release_rejects_resolved_challenge_object(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-resolved-challenge",
        patient_mrn="SECONDARY-RESOLVED-001",
        procedure_name="Secondary release resolved challenge",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        actor = session.exec(select(User).where(User.username == reviewer_username)).one()
        challenge = _assignment_concern_for_current_task(
            session,
            task=task,
            reviewer_user_id=actor.id,
            participant_user_id=actor.id,
            status=ReviewerAssignmentConcernStatus.REVIEWER_REAFFIRMED_ELIGIBLE,
        )
        session.add(challenge)
        session.flush()

        with pytest.raises(DomainConflictError):
            release_secondary_task(
                session,
                task=task,
                actor=actor,
                reason_kind=SecondaryTaskReleaseReason.REVIEWER_CONFIRMED_ASSIGNMENT_CONCERN,
                reason_note="I previously took care of this patient.",
                lease_identity=_acquired_lease_identity_for_task(session, task=task, actor=actor),
                concern=challenge,
            )

    assert task.assignee_user_id == actor.id
    assert challenge.status == ReviewerAssignmentConcernStatus.REVIEWER_REAFFIRMED_ELIGIBLE


def test_reviewer_assignment_concern_response_rejects_escalated_state(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-escalated-reviewer-response",
        patient_mrn="SECONDARY-ESCALATED-REVIEWER-001",
        procedure_name="Secondary escalated reviewer response",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        reviewer = session.exec(select(User).where(User.username == reviewer_username)).one()
        challenge = _assignment_concern_for_current_task(
            session,
            task=task,
            reviewer_user_id=reviewer.id,
            participant_user_id=reviewer.id,
            status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
        )
        session.add(challenge)
        session.flush()

        with pytest.raises(DomainConflictError, match="no longer awaiting reviewer"):
            resolve_task_assignment_concern(
                session,
                task=task,
                actor=reviewer,
                lease_identity=_acquired_lease_identity_for_task(
                    session,
                    task=task,
                    actor=reviewer,
                ),
                decision="reaffirm_eligible",
            )

    assert task.assignee_user_id == reviewer.id
    assert challenge.status == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN


def test_admin_release_preview_and_execution_reject_already_released_task(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-admin-preview-status",
        patient_mrn="SECONDARY-PREVIEW-001",
        procedure_name="Secondary release admin preview",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        target = _release_target_for_task(session, task)
        task.status = TaskStatus.TASK_NEEDS_REASSIGNMENT
        task.assignee_user_id = None
        task.current_assignment_decision_id = None
        session.add(task)
        session.flush()

        with pytest.raises(DomainConflictError, match="authoritative|eligible"):
            preview_release(session, target=target)
        with pytest.raises(DomainConflictError, match="authoritative|eligible"):
            release_task_for_reassignment(
                session,
                target=target,
                actor=admin,
                reason="Admin release already released task.",
            )


def test_admin_release_preview_reports_required_restriction_ensure_effects(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-preview-side-effects",
        patient_mrn="SECONDARY-PREVIEW-SIDE-EFFECTS-001",
        procedure_name="Secondary preview side effects",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        reviewer = session.exec(select(User).where(User.username == reviewer_username)).one()
        preview = preview_release(
            session,
            target=_release_preview_target_for_task(session, task),
        ).preview
        command_target = preview.command_target

    assert preview.release_action.kind == "enabled"
    assert preview.release_action.restriction_effects == preview.restriction_effects
    assert preview.restriction_effects.will_ensure_restrictions is True
    assert preview.restriction_effects.ensure_count == 1
    assert preview.restriction_effects.create_new_count == 1
    assert preview.restriction_effects.reuse_existing_count == 0
    assert preview.restriction_effects.restricted_user_ids == [reviewer.id]
    assert preview.release_action.assignment_decision_id == command_target.assignment_decision_id
    assert preview.release_action.task_work_artifact_id == command_target.task_work_artifact_id
    assert preview.release_action.assignee_user_id == command_target.assignee_user_id == reviewer.id
    assert preview.release_action.authority_key == command_target.authority_key
    assert preview.release_action.authority_key is not None


def test_admin_release_rejects_stale_same_task_owner_snapshot(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-stale-owner-snapshot",
        patient_mrn="SECONDARY-STALE-OWNER-SNAPSHOT",
        procedure_name="Secondary release stale owner snapshot",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        stale_target = _release_target_for_task(session, task)
        replacement = _publish_replacement_owner_for_task(session, task=task, actor=admin)

        with pytest.raises(DomainConflictError, match="authoritative"):
            release_task_for_reassignment(
                session,
                target=stale_target,
                actor=admin,
                reason="Reject stale same-task owner release.",
            )

        session.refresh(task)
        assert task.assignee_user_id == replacement.id
        assert task.current_assignment_decision_id != stale_target.assignment_decision_id
        assert task.current_work_artifact_id != stale_target.task_work_artifact_id


def test_admin_release_rejects_restriction_effect_drift_after_preview(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-restriction-effect-drift",
        patient_mrn="SECONDARY-RESTRICTION-EFFECT-DRIFT",
        procedure_name="Secondary restriction effect drift",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        case = session.get(Case, task.case_id)
        assert case is not None
        admin = session.exec(select(User).where(User.username == "admin")).one()
        reviewer = session.exec(select(User).where(User.username == reviewer_username)).one()
        preview = preview_release(
            session,
            target=_release_preview_target_for_task(session, task),
        ).preview
        stale_target = preview.command_target
        assert preview.restriction_effects.create_new_count == 1

        session.add(
            TaskAssignmentRestriction(
                case_id=task.case_id,
                block_id=case.block_id,
                role=StudyRole.B,
                task_key="anes_b_evaluation",
                restricted_user_id=reviewer.id,
                status=TaskRestrictionStatus.ACTIVE,
                source=TaskRestrictionSource.MANUAL_ADMIN,
                reason_code=TaskRestrictionReasonCode.ADMIN_OVERRIDE,
                reason_note="Created after preview.",
            )
        )
        session.flush()

        with pytest.raises(DomainConflictError, match="authoritative"):
            release_task_for_reassignment(
                session,
                target=stale_target,
                actor=admin,
                reason="Reject release after restriction effect drift.",
            )


def test_bulk_release_rejects_stale_same_task_owner_snapshot(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-bulk-release-stale-owner-snapshot",
        patient_mrn="SECONDARY-BULK-STALE-OWNER-SNAPSHOT",
        procedure_name="Secondary bulk release stale owner snapshot",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        stale_target = _bulk_release_targets_for_tasks(session, [task])[0]
        replacement = _publish_replacement_owner_for_task(session, task=task, actor=admin)

        with pytest.raises(DomainConflictError, match="authoritative"):
            admin_release.bulk_release_tasks(
                session,
                targets=[stale_target],
                actor=admin,
                reason="Reject stale bulk same-task owner release.",
            )

        session.refresh(task)
        assert task.assignee_user_id == replacement.id
        assert task.current_assignment_decision_id != stale_target.assignment_decision_id


def test_admin_release_preview_reports_existing_restriction_as_ensure_reuse(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-preview-existing-restriction",
        patient_mrn="SECONDARY-PREVIEW-EXISTING-RESTRICTION",
        procedure_name="Secondary preview existing restriction",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        case = session.get(Case, task.case_id)
        assert case is not None
        reviewer = session.exec(select(User).where(User.username == reviewer_username)).one()
        reviewer_id = reviewer.id
        session.add(
            TaskAssignmentRestriction(
                case_id=task.case_id,
                block_id=case.block_id,
                role=StudyRole.B,
                task_key="anes_b_evaluation",
                restricted_user_id=reviewer_id,
                status=TaskRestrictionStatus.ACTIVE,
                source=TaskRestrictionSource.MANUAL_ADMIN,
                reason_code=TaskRestrictionReasonCode.ADMIN_OVERRIDE,
                reason_note="Existing admin restriction.",
            )
        )
        session.flush()

        preview = preview_release(
            session,
            target=_release_preview_target_for_task(session, task),
        ).preview

    assert preview.restriction_effects is not None
    assert preview.restriction_effects.will_ensure_restrictions is True
    assert preview.restriction_effects.ensure_count == 1
    assert preview.restriction_effects.create_new_count == 0
    assert preview.restriction_effects.reuse_existing_count == 1
    assert preview.restriction_effects.restricted_user_ids == [reviewer_id]
    assert preview.release_action.restriction_effects == preview.restriction_effects


def test_active_task_restriction_map_groups_active_restrictions_only(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-active-restriction-map",
        patient_mrn="SECONDARY-ACTIVE-RESTRICTION-MAP",
        procedure_name="Secondary active restriction map",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        case = session.get(Case, task.case_id)
        assert case is not None
        reviewer = session.exec(select(User).where(User.username == reviewer_username)).one()
        other_user = session.exec(select(User).where(User.username == "rater4")).one()

        assert active_task_restriction_map(session, case_ids=set()) == {}

        active_b = TaskAssignmentRestriction(
            case_id=task.case_id,
            block_id=case.block_id,
            role=StudyRole.B,
            task_key="anes_b_evaluation",
            restricted_user_id=reviewer.id,
            status=TaskRestrictionStatus.ACTIVE,
            source=TaskRestrictionSource.MANUAL_ADMIN,
            reason_code=TaskRestrictionReasonCode.ADMIN_OVERRIDE,
            reason_note="Active B restriction.",
        )
        resolved_b = TaskAssignmentRestriction(
            case_id=task.case_id,
            block_id=case.block_id,
            role=StudyRole.B,
            task_key="anes_b_evaluation",
            restricted_user_id=other_user.id,
            status=TaskRestrictionStatus.RESOLVED,
            source=TaskRestrictionSource.MANUAL_ADMIN,
            reason_code=TaskRestrictionReasonCode.ADMIN_OVERRIDE,
            reason_note="Resolved B restriction.",
        )
        active_c = TaskAssignmentRestriction(
            case_id=task.case_id,
            block_id=case.block_id,
            role=StudyRole.C,
            task_key="anes_c_evaluation",
            restricted_user_id=other_user.id,
            status=TaskRestrictionStatus.ACTIVE,
            source=TaskRestrictionSource.MANUAL_ADMIN,
            reason_code=TaskRestrictionReasonCode.ADMIN_OVERRIDE,
            reason_note="Active C restriction.",
        )
        session.add_all([active_b, resolved_b, active_c])
        session.flush()

        restriction_map = active_task_restriction_map(session, case_ids={task.case_id})

    assert {
        key: [restriction.restricted_user_id for restriction in restrictions]
        for key, restrictions in restriction_map.items()
    } == {
        (task.case_id, "anes_b_evaluation"): [reviewer.id],
        (task.case_id, "anes_c_evaluation"): [other_user.id],
    }


def test_bulk_release_preview_reuses_batched_lifecycle_authority(
    app_client,
    monkeypatch,
) -> None:
    app, client, _settings = app_client
    _block_id, first_case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-bulk-release-batched-authority-a",
        patient_mrn="SECONDARY-BULK-BATCHED-A",
        procedure_name="Secondary bulk batched authority A",
    )
    _block_id, second_case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-bulk-release-batched-authority-b",
        patient_mrn="SECONDARY-BULK-BATCHED-B",
        procedure_name="Secondary bulk batched authority B",
        block_start=datetime(2030, 3, 21, 0, 0, tzinfo=UTC),
    )

    batch_calls = 0
    original_batch_target_builder = admin_release._admin_release_command_targets

    def reject_single_target_builder(*_args, **_kwargs):
        raise AssertionError("bulk preview should not resolve single lifecycle targets")

    def record_batch_target_builder(*args, **kwargs):
        nonlocal batch_calls
        batch_calls += 1
        return original_batch_target_builder(*args, **kwargs)

    monkeypatch.setattr(
        admin_release,
        "_admin_release_command_target",
        reject_single_target_builder,
    )
    monkeypatch.setattr(
        admin_release,
        "_admin_release_command_targets",
        record_batch_target_builder,
    )

    with app.state.session_factory() as session:
        tasks = [
            _anes_task(session, first_case_id, StudyRole.B),
            _anes_task(session, second_case_id, StudyRole.B),
        ]
        preview = admin_release.preview_bulk_release(
            session,
            targets=[_release_preview_target_for_task(session, task) for task in tasks],
        ).preview

    assert batch_calls == 1
    assert len(preview.release_actions) == 2
    assert all(action.kind == "enabled" for action in preview.release_actions)
    assert all(action.restriction_effects is not None for action in preview.release_actions)


def test_admin_release_execution_ensures_restriction_by_default(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-admin-ensure-restriction",
        patient_mrn="SECONDARY-ADMIN-ENSURE-RESTRICTION",
        procedure_name="Secondary admin ensure restriction",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        reviewer = session.exec(select(User).where(User.username == reviewer_username)).one()
        reviewer_id = reviewer.id

        release_task_for_reassignment(
            session,
            target=_release_target_for_task(session, task),
            actor=admin,
            reason="Admin release and ensure restriction.",
        )
        session.flush()

        restrictions = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == task.case_id,
                TaskAssignmentRestriction.task_key == "anes_b_evaluation",
                TaskAssignmentRestriction.restricted_user_id == reviewer_id,
                TaskAssignmentRestriction.status == TaskRestrictionStatus.ACTIVE,
            )
        ).all()

    assert task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert task.assignee_user_id is None
    assert len(restrictions) == 1
    assert restrictions[0].source == TaskRestrictionSource.MANUAL_ADMIN
    assert restrictions[0].reason_code == TaskRestrictionReasonCode.ADMIN_OVERRIDE


def test_secondary_release_eligibility_inspector_does_not_mutate_task(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-eligibility-inspector",
        patient_mrn="SECONDARY-ELIGIBILITY-001",
        procedure_name="Secondary release eligibility",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        before = (
            task.assignee_user_id,
            task.current_assignment_decision_id,
            task.current_work_artifact_id,
            task.status,
            task.due_at,
        )

        eligibility = inspect_secondary_release_eligibility(session, task=task)
        after = (
            task.assignee_user_id,
            task.current_assignment_decision_id,
            task.current_work_artifact_id,
            task.status,
            task.due_at,
        )

    assert eligibility.eligible is True
    assert eligibility.reason is None
    assert after == before


def test_secondary_release_rejects_create_restriction_when_policy_does_not_support(
    app_client,
    monkeypatch,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-create-restriction-unsupported",
        patient_mrn="SECONDARY-CREATE-RESTRICTION-UNSUPPORTED",
        procedure_name="Secondary release create restriction unsupported",
    )
    reason_kind = SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE
    monkeypatch.setitem(
        POLICIES,
        reason_kind,
        replace(POLICIES[reason_kind], supports_create_restriction=False),
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        admin = session.exec(select(User).where(User.username == "admin")).one()

        eligibility = inspect_secondary_release_eligibility(
            session,
            task=task,
            create_restriction=True,
        )
        assert eligibility.eligible is False
        assert eligibility.reason_code == "bad_request"
        assert "does not support" in (eligibility.reason or "")

        with pytest.raises(DomainBadRequestError, match="does not support"):
            validate_secondary_release_candidate(
                session,
                task=task,
                actor=admin,
                reason_kind=reason_kind,
                reason_note="Admin release without restriction support.",
                create_restriction=True,
            )

        candidate = validate_secondary_release_candidate(
            session,
            task=task,
            actor=admin,
            reason_kind=reason_kind,
            reason_note="Admin release without optional restriction.",
            create_restriction=False,
        )
        assert build_secondary_release_plan(candidate).effects.will_create_restriction is False
        with pytest.raises(DomainBadRequestError, match="does not support"):
            build_secondary_release_plan(candidate, create_restriction=True)


def test_secondary_release_validation_uses_authoritative_concern_lookup(
    app_client,
    monkeypatch,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-authoritative-concern-lookup",
        patient_mrn="SECONDARY-AUTHORITATIVE-CONCERN",
        procedure_name="Secondary release authoritative concern lookup",
    )
    concern_lookup_for_update: list[bool] = []

    def fake_active_assignment_concern_for_task(*args, for_update: bool, **kwargs):
        concern_lookup_for_update.append(for_update)
        if not for_update:
            raise AssertionError("release validation used a non-authoritative concern lookup")
        return None

    monkeypatch.setattr(
        "study_app.services.transitions.secondary_task_release.active_assignment_concern_for_task",
        fake_active_assignment_concern_for_task,
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        admin = session.exec(select(User).where(User.username == "admin")).one()

        candidate = validate_secondary_release_candidate(
            session,
            task=task,
            actor=admin,
            reason_kind=SecondaryTaskReleaseReason.ADMIN_GENERIC_RELEASE,
            reason_note="Admin release with authoritative concern lookup.",
            for_update=True,
        )

    assert candidate.concern is None
    assert concern_lookup_for_update == [True]


def test_secondary_release_integrity_audit_reports_active_assignment_drift(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="secondary-release-audit-drift",
        patient_mrn="SECONDARY-AUDIT-001",
        procedure_name="Secondary release audit drift",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        task.current_assignment_decision_id = None
        task.status = TaskStatus.TASK_NEEDS_REASSIGNMENT
        task.assignee_user_id = None
        session.add(task)
        session.flush()

        issue_codes = {issue.code for issue in audit_secondary_release_integrity(session)}

    assert "active_assignment_not_current" in issue_codes
    assert "active_assignment_on_released_task" in issue_codes
