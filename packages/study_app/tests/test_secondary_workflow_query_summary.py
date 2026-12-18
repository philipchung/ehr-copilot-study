from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, update
from sqlalchemy import select as sa_select
from sqlmodel import select
from study_app.models import (
    AssignmentDecision,
    Case,
    CaseClassification,
    CaseStatus,
    RaterService,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    ReviewerEligibilityStatus,
    SecondaryWorkflowQuerySummary,
    StudyBlock,
    StudyRole,
    SystemEvent,
    SystemEventType,
    Task,
    TaskStatus,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.schemas_workflow import TaskEditLeaseIdentity, TaskSubmitRequest, TaskTimerSnapshot
from study_app.services.protocol_deviations import record_protocol_deviation
from study_app.services.reviewer_assignment_concern_transitions import (
    create_or_replace_assignment_concern_record,
    escalate_assignment_concern_record,
    resolve_assignment_concern_record,
)
from study_app.services.secondary_workflow_lifecycle import (
    QUERY_PROJECTION_MATERIALIZED_FIELDS,
    SecondaryRoleSlotKey,
    query_case_matches_admin_action,
    rebuild_secondary_workflow_query_summary,
    refresh_secondary_workflow_query_summary_for_keys,
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.services.secondary_workflow_lifecycle import query_summary as query_summary_module
from study_app.services.secondary_workflow_lifecycle.query_summary import (
    case_ids_for_secondary_workflow_admin_action_subquery,
    repair_secondary_workflow_query_summary_for_task_id_statement_if_needed,
    repair_secondary_workflow_query_summary_for_tasks_if_needed,
    roll_up_secondary_workflow_case_actions,
    select_secondary_workflow_query_summary,
    task_ids_for_secondary_workflow_admin_action_subquery,
)
from study_app.services.study_clock import now as study_now
from study_app.services.task_edit_leases import acquire_task_edit_lease
from study_app.services.task_ownership import release_task_ownership_for_queue
from study_app.services.transitions.task_progression import submit_task
from study_app.sqltypes import sql_attr

from .api_helpers import (
    _add_task_with_current_artifact,
    _ensure_current_assignment_artifact_for_task,
    _utility_questionnaire_payload,
)


def _release_secondary_task_for_reassignment_test_setup(
    session,
    *,
    task: Task,
    reason: str,
    assignment: AssignmentDecision,
    actor_user_id=None,
) -> AssignmentDecision:
    release_task_ownership_for_queue(
        session,
        task=task,
        assignment=assignment,
        reason=reason,
        timer_snapshot=None,
        occurred_at=study_now(session),
        actor_user_id=actor_user_id,
    )
    refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))
    return assignment


def _user(session, username: str) -> User:
    user = session.exec(select(User).where(User.username == username)).one()
    assert user is not None
    return user


def _default_block(session) -> StudyBlock:
    block = session.exec(select(StudyBlock)).first()
    assert block is not None
    return block


def _case(session, *, mrn: str, anes_a_user: User, block: StudyBlock) -> Case:
    case = Case(
        block_id=block.id,
        accrual_block_id=block.id,
        anes_a_user_id=anes_a_user.id,
        rater_service=RaterService.OR,
        patient_mrn=mrn,
        patient_first_name="Summary",
        patient_last_name="Patient",
        procedure_date=datetime.now(UTC).date(),
        case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
        surgical_specialty="General Surgery",
        procedure_name="Summary Test",
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
    )
    session.add(case)
    session.flush()
    return case


def _assigned_task(
    session,
    *,
    case: Case,
    reviewer: User,
    role: StudyRole = StudyRole.B,
) -> Task:
    task = _add_task_with_current_artifact(
        session,
        case_id=case.id,
        role=role,
        assignee_user_id=reviewer.id,
        status=TaskStatus.TASK_ASSIGNED,
    )
    _ensure_current_assignment_artifact_for_task(session, task=task, assigned_user_id=reviewer.id)
    session.flush()
    return task


def _concern(
    session,
    *,
    task: Task,
    reviewer: User,
    participant: User,
    status: ReviewerAssignmentConcernStatus,
) -> ReviewerAssignmentConcern:
    concern = ReviewerAssignmentConcern(
        task_id=task.id,
        case_id=task.case_id,
        assignment_decision_id=task.current_assignment_decision_id,
        task_work_artifact_id=task.current_work_artifact_id,
        reviewer_user_id=reviewer.id,
        participant_user_id=participant.id,
        status=status,
        opened_at=datetime.now(UTC),
        response_due_at=datetime.now(UTC) + timedelta(days=2),
    )
    session.add(concern)
    session.flush()
    return concern


def _assignment_decision(
    session,
    *,
    task: Task,
    role: StudyRole,
    reviewer: User,
    artifact_id,
) -> AssignmentDecision:
    decision = AssignmentDecision(
        case_id=task.case_id,
        role=role,
        assigned_user_id=reviewer.id,
        task_id=task.id,
        task_work_artifact_id=artifact_id,
        assignment_block_id=_default_block(session).id,
        decided_at=datetime.now(UTC),
    )
    session.add(decision)
    session.flush()
    return decision


def _summary_row(session, key: SecondaryRoleSlotKey) -> SecondaryWorkflowQuerySummary | None:
    return session.exec(
        select(SecondaryWorkflowQuerySummary).where(
            SecondaryWorkflowQuerySummary.case_id == key.case_id,
            SecondaryWorkflowQuerySummary.role == key.role,
        )
    ).one_or_none()


def _materialized_value(value):
    if isinstance(value, tuple):
        return [_materialized_value(item) for item in value]
    return getattr(value, "value", value)


def _assert_summary_matches_projection(session, key: SecondaryRoleSlotKey, projection) -> None:
    row = _summary_row(session, key)
    should_persist = projection.task_uuid is not None or projection.has_internal_lifecycle_finding
    if not should_persist:
        assert row is None
        return

    assert row is not None
    for field_name in QUERY_PROJECTION_MATERIALIZED_FIELDS:
        assert getattr(row, field_name) == _materialized_value(getattr(projection, field_name)), (
            field_name
        )


def _refresh_and_assert_summary_parity(session, keys):
    batch = refresh_secondary_workflow_query_summary_for_keys(session, keys)
    for key, projection in batch.slots.items():
        _assert_summary_matches_projection(session, key, projection)
    return batch


def _summary_row_count(session, key: SecondaryRoleSlotKey) -> int:
    value = session.exec(
        sa_select(func.count())
        .select_from(SecondaryWorkflowQuerySummary)
        .where(
            SecondaryWorkflowQuerySummary.case_id == key.case_id,
            SecondaryWorkflowQuerySummary.role == key.role,
        )
    ).one()
    try:
        scalar = value[0]
    except (TypeError, KeyError, IndexError):
        scalar = value
    return int(scalar or 0)


def _count_case(session, subquery, case_id) -> int:
    value = session.exec(
        sa_select(func.count()).select_from(subquery).where(sql_attr(subquery.c.case_id) == case_id)
    ).one()
    try:
        scalar = value[0]
    except (TypeError, KeyError, IndexError):
        scalar = value
    return int(scalar or 0)


def _case_ids_in_subquery(session, subquery, case_ids) -> set:
    target_case_ids = tuple(case_ids)
    rows = session.exec(
        sa_select(sql_attr(subquery.c.case_id)).where(
            sql_attr(subquery.c.case_id).in_(target_case_ids)
        )
    ).all()
    case_id_values = set()
    for row in rows:
        if hasattr(row, "_mapping"):
            case_id_values.add(next(iter(row._mapping.values())))
        elif isinstance(row, tuple):
            case_id_values.add(row[0])
        else:
            case_id_values.add(row)
    return case_id_values


def _task_ids_in_subquery(session, subquery, task_ids) -> set:
    target_task_ids = tuple(task_ids)
    rows = session.exec(
        sa_select(sql_attr(subquery.c.task_id)).where(
            sql_attr(subquery.c.task_id).in_(target_task_ids)
        )
    ).all()
    task_id_values = set()
    for row in rows:
        if hasattr(row, "_mapping"):
            task_id_values.add(next(iter(row._mapping.values())))
        elif isinstance(row, tuple):
            task_id_values.add(row[0])
        else:
            task_id_values.add(row)
    return task_id_values


EXPECTED_QUERY_SUMMARY_MODEL_COLUMNS = frozenset(
    (
        "id",
        *QUERY_PROJECTION_MATERIALIZED_FIELDS,
        "refreshed_at",
        "summary_schema_version",
    )
)
FORBIDDEN_QUERY_SUMMARY_ALIAS_COLUMNS = frozenset(
    (
        "finding_status",
        "primary_finding_code",
        "admin_action_status",
        "has_any_lifecycle_finding",
        "all_categories",
        "has_reassignment",
        "has_escalated_concern",
        "has_protocol_deviation",
        "has_blocking_integrity",
        "has_pending_reviewer_concern",
        "has_lifecycle_issue",
        "sort_priority",
    )
)


def _expected_case_ids_for_public_action(
    batch,
    keys,
    admin_action: str | None,
    *,
    include_lifecycle_issue: bool = False,
) -> set:
    slots_by_case_id = {}
    for key in keys:
        projection = batch.slots.get(key)
        if projection is not None:
            slots_by_case_id.setdefault(key.case_id, []).append(projection)

    expected_case_ids = set()
    for case_id, slots in slots_by_case_id.items():
        category_count = sum(
            (
                any(slot.has_visible_needs_reassignment for slot in slots),
                any(slot.has_visible_assignment_concern_escalated for slot in slots),
                case_id in batch.case_level_protocol_case_ids
                or any(slot.has_visible_protocol_deviation for slot in slots),
                include_lifecycle_issue and any(slot.has_visible_lifecycle_issue for slot in slots),
            )
        )
        matches = query_case_matches_admin_action(
            slots,
            admin_action,
            has_case_level_protocol_deviation=case_id in batch.case_level_protocol_case_ids,
        )
        if admin_action in {
            "none",
            "no_action",
            "action_required",
            "lifecycle_issue",
            "multiple",
        }:
            matches = {
                "none": category_count == 0,
                "no_action": category_count == 0,
                "action_required": category_count > 0,
                "lifecycle_issue": include_lifecycle_issue
                and any(slot.has_visible_lifecycle_issue for slot in slots),
                "multiple": category_count > 1,
            }[admin_action]
        if matches:
            expected_case_ids.add(case_id)
    return expected_case_ids


def _assert_case_action_query_parity(
    session,
    batch,
    keys,
    admin_actions,
    *,
    include_lifecycle_issue: bool = False,
) -> None:
    target_case_ids = {key.case_id for key in keys}
    for admin_action in admin_actions:
        subquery = case_ids_for_secondary_workflow_admin_action_subquery(
            admin_action,
            include_lifecycle_issue=include_lifecycle_issue,
        )
        assert _case_ids_in_subquery(session, subquery, target_case_ids) == (
            _expected_case_ids_for_public_action(
                batch,
                keys,
                admin_action,
                include_lifecycle_issue=include_lifecycle_issue,
            )
        ), admin_action


def test_summary_model_columns_match_query_projection_contract() -> None:
    model_columns = set(SecondaryWorkflowQuerySummary.__table__.columns.keys())
    assert model_columns == EXPECTED_QUERY_SUMMARY_MODEL_COLUMNS
    assert FORBIDDEN_QUERY_SUMMARY_ALIAS_COLUMNS.isdisjoint(model_columns)


def test_refresh_summary_matches_provider_for_parity_matrix(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime.now(UTC)
    with app.state.session_factory() as session:
        block = _default_block(session)
        anes_a_user = _user(session, "rater1")
        reviewer = _user(session, "rater2")
        other_reviewer = _user(session, "rater3")
        participant = _user(session, "rater4")

        no_task_case = _case(
            session,
            mrn="SUMMARY-PARITY-NO-TASK",
            anes_a_user=anes_a_user,
            block=block,
        )
        clear_case = _case(
            session,
            mrn="SUMMARY-PARITY-CLEAR",
            anes_a_user=anes_a_user,
            block=block,
        )
        clear_task = _assigned_task(session, case=clear_case, reviewer=reviewer)
        reassignment_case = _case(
            session,
            mrn="SUMMARY-PARITY-REASSIGN",
            anes_a_user=anes_a_user,
            block=block,
        )
        session.add(
            Task(
                case_id=reassignment_case.id,
                role=StudyRole.B,
                status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            )
        )
        pending_case = _case(
            session,
            mrn="SUMMARY-PARITY-PENDING",
            anes_a_user=anes_a_user,
            block=block,
        )
        pending_task = _assigned_task(session, case=pending_case, reviewer=reviewer)
        _concern(
            session,
            task=pending_task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        )
        escalated_case = _case(
            session,
            mrn="SUMMARY-PARITY-ESCALATED",
            anes_a_user=anes_a_user,
            block=block,
        )
        escalated_task = _assigned_task(session, case=escalated_case, reviewer=reviewer)
        _concern(
            session,
            task=escalated_task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
        )
        protocol_case = _case(
            session,
            mrn="SUMMARY-PARITY-TASK-PROTOCOL",
            anes_a_user=anes_a_user,
            block=block,
        )
        protocol_task = _assigned_task(session, case=protocol_case, reviewer=reviewer)
        missing_pointer_case = _case(
            session,
            mrn="SUMMARY-PARITY-MISSING-POINTER",
            anes_a_user=anes_a_user,
            block=block,
        )
        missing_pointer_task = _assigned_task(
            session,
            case=missing_pointer_case,
            reviewer=reviewer,
        )
        missing_pointer_task.current_assignment_decision_id = None
        missing_pointer_task.current_work_artifact_id = None
        stale_concern_case = _case(
            session,
            mrn="SUMMARY-PARITY-STALE-CONCERN",
            anes_a_user=anes_a_user,
            block=block,
        )
        stale_concern_task = _assigned_task(session, case=stale_concern_case, reviewer=reviewer)
        _concern(
            session,
            task=stale_concern_task,
            reviewer=other_reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        )
        # Duplicate active concern is a resolver finding, but current persistence prevents
        # constructing two open concerns for the same artifact via normal writes. The corrupted
        # snapshot classification is covered by
        # test_duplicate_current_concerns_constraint_bypass_is_blocking_findings in
        # test_secondary_workflow_lifecycle.py; this matrix keeps executable rows for integrity
        # drifts that can be represented under current constraints.
        artifact_drift_case = _case(
            session,
            mrn="SUMMARY-PARITY-ARTIFACT-DRIFT",
            anes_a_user=anes_a_user,
            block=block,
        )
        artifact_drift_task = _assigned_task(
            session,
            case=artifact_drift_case,
            reviewer=reviewer,
        )
        artifact_drift_artifact = session.get(
            TaskWorkArtifact,
            artifact_drift_task.current_work_artifact_id,
        )
        assert artifact_drift_artifact is not None
        artifact_drift_artifact.status = TaskWorkArtifactStatus.SUBMITTED
        session.add(artifact_drift_artifact)
        invalid_status_case = _case(
            session,
            mrn="SUMMARY-PARITY-INVALID-STATUS",
            anes_a_user=anes_a_user,
            block=block,
        )
        invalid_status_task = _assigned_task(
            session,
            case=invalid_status_case,
            reviewer=reviewer,
        )
        session.exec(
            update(Task)
            .where(Task.id == invalid_status_task.id)
            .values(status="task_status_not_in_enum")
            .execution_options(synchronize_session=False)
        )
        session.expire(invalid_status_task)
        duplicate_assignment_case = _case(
            session,
            mrn="SUMMARY-PARITY-DUP-ACTIVE-ASSIGN",
            anes_a_user=anes_a_user,
            block=block,
        )
        duplicate_assignment_task = _assigned_task(
            session,
            case=duplicate_assignment_case,
            reviewer=reviewer,
        )
        _assignment_decision(
            session,
            task=duplicate_assignment_task,
            role=StudyRole.C,
            reviewer=other_reviewer,
            artifact_id=duplicate_assignment_task.current_work_artifact_id,
        )
        session.add_all(
            [
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=protocol_case.id,
                    task_id=protocol_task.id,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "task protocol"},
                ),
                missing_pointer_task,
            ]
        )
        session.flush()

        keys = (
            SecondaryRoleSlotKey(case_id=no_task_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=clear_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=reassignment_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=pending_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=escalated_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=protocol_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=missing_pointer_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=stale_concern_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=artifact_drift_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=invalid_status_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=duplicate_assignment_case.id, role=StudyRole.B),
        )
        batch = _refresh_and_assert_summary_parity(session, keys)
        rows = {key: _summary_row(session, key) for key in keys}
        _assert_case_action_query_parity(
            session,
            batch,
            keys,
            (
                "all",
                "no_action",
                "needs_reassignment",
                "assignment_concern_escalated",
                "protocol_deviation",
                "action_required",
                "multiple",
            ),
        )
        _assert_case_action_query_parity(
            session,
            batch,
            keys,
            ("no_action", "action_required", "lifecycle_issue"),
            include_lifecycle_issue=True,
        )

    assert rows[keys[0]] is None
    assert rows[keys[1]].task_uuid == clear_task.id
    assert rows[keys[1]].public_admin_action_status == "none"
    assert rows[keys[2]].public_admin_action_status == "needs_reassignment"
    assert rows[keys[3]].public_admin_action_status == "none"
    assert rows[keys[3]].internal_admin_action_status == "lifecycle_issue"
    assert rows[keys[3]].internal_lifecycle_issue_status == "hidden"
    assert rows[keys[3]].has_internal_pending_reviewer_concern is True
    assert rows[keys[4]].public_admin_action_status == "assignment_concern_escalated"
    assert rows[keys[4]].has_visible_assignment_concern_escalated is True
    assert rows[keys[5]].public_admin_action_status == "protocol_deviation"
    assert rows[keys[5]].has_visible_protocol_deviation is True
    assert rows[keys[6]].public_admin_action_status == "none"
    assert rows[keys[6]].internal_admin_action_status == "lifecycle_issue"
    assert "integrity" in rows[keys[6]].internal_finding_categories
    assert rows[keys[7]].internal_admin_action_status == "lifecycle_issue"
    assert rows[keys[7]].has_internal_lifecycle_issue is True
    assert rows[keys[8]].internal_admin_action_status == "lifecycle_issue"
    assert rows[keys[8]].internal_primary_finding_code == "artifact_status_mismatch"
    assert "integrity" in rows[keys[8]].internal_finding_categories
    assert rows[keys[9]].internal_admin_action_status == "lifecycle_issue"
    assert rows[keys[9]].internal_primary_finding_code == "task_status_invalid"
    assert "integrity" in rows[keys[9]].internal_finding_categories
    assert rows[keys[10]].internal_admin_action_status == "lifecycle_issue"
    assert rows[keys[10]].internal_primary_finding_code == "duplicate_active_assignment"
    assert "integrity" in rows[keys[10]].internal_finding_categories


def test_case_protocol_and_multiple_category_query_shapes(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime.now(UTC)
    with app.state.session_factory() as session:
        block = _default_block(session)
        anes_a_user = _user(session, "rater1")
        reviewer = _user(session, "rater2")
        participant = _user(session, "rater3")

        case_protocol_case = _case(
            session,
            mrn="SUMMARY-PARITY-CASE-PROTOCOL",
            anes_a_user=anes_a_user,
            block=block,
        )
        _assigned_task(session, case=case_protocol_case, reviewer=reviewer)
        case_protocol_with_slot_action_case = _case(
            session,
            mrn="SUMMARY-PARITY-CASE-PROTOCOL-SLOT-ACTION",
            anes_a_user=anes_a_user,
            block=block,
        )
        session.add(
            Task(
                case_id=case_protocol_with_slot_action_case.id,
                role=StudyRole.B,
                status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            )
        )
        one_slot_multiple_case = _case(
            session,
            mrn="SUMMARY-PARITY-MULTI-ONE-SLOT",
            anes_a_user=anes_a_user,
            block=block,
        )
        one_slot_multiple_task = Task(
            case_id=one_slot_multiple_case.id,
            role=StudyRole.B,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
        )
        session.add(one_slot_multiple_task)
        across_slots_case = _case(
            session,
            mrn="SUMMARY-PARITY-MULTI-SLOTS",
            anes_a_user=anes_a_user,
            block=block,
        )
        session.add(
            Task(
                case_id=across_slots_case.id,
                role=StudyRole.B,
                status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            )
        )
        across_slots_task = _assigned_task(
            session,
            case=across_slots_case,
            reviewer=reviewer,
            role=StudyRole.C,
        )
        _concern(
            session,
            task=across_slots_task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
        )
        session.flush()
        session.add_all(
            [
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case_protocol_case.id,
                    task_id=None,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "case protocol"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case_protocol_with_slot_action_case.id,
                    task_id=None,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "case protocol plus slot action"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=one_slot_multiple_case.id,
                    task_id=one_slot_multiple_task.id,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "task protocol"},
                ),
            ]
        )
        session.flush()

        keys = (
            SecondaryRoleSlotKey(case_id=case_protocol_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(
                case_id=case_protocol_with_slot_action_case.id,
                role=StudyRole.B,
            ),
            SecondaryRoleSlotKey(case_id=one_slot_multiple_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=across_slots_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=across_slots_case.id, role=StudyRole.C),
        )
        batch = _refresh_and_assert_summary_parity(session, keys)
        case_protocol_row = _summary_row(session, keys[0])
        case_protocol_with_slot_action_row = _summary_row(session, keys[1])
        one_slot_multiple_row = _summary_row(session, keys[2])
        _assert_case_action_query_parity(
            session,
            batch,
            keys,
            (
                "no_action",
                "needs_reassignment",
                "assignment_concern_escalated",
                "protocol_deviation",
                "action_required",
                "multiple",
            ),
        )

        multiple_case_ids = _case_ids_in_subquery(
            session,
            case_ids_for_secondary_workflow_admin_action_subquery("multiple"),
            {key.case_id for key in keys},
        )
        protocol_rollup = roll_up_secondary_workflow_case_actions()
        case_level_count = _count_case(
            session,
            protocol_rollup.case_level_protocol_deviation_case_ids,
            case_protocol_case.id,
        )

    assert case_protocol_row.public_admin_action_status == "none"
    assert case_protocol_row.has_visible_protocol_deviation is False
    assert case_protocol_case.id in batch.case_level_protocol_case_ids
    assert case_protocol_with_slot_action_case.id in batch.case_level_protocol_case_ids
    assert case_level_count == 1
    assert case_protocol_with_slot_action_row.has_visible_needs_reassignment is True
    assert case_protocol_with_slot_action_row.has_visible_protocol_deviation is False
    assert one_slot_multiple_row.has_visible_needs_reassignment is True
    assert one_slot_multiple_row.has_visible_protocol_deviation is True
    assert multiple_case_ids == {
        case_protocol_with_slot_action_case.id,
        one_slot_multiple_case.id,
        across_slots_case.id,
    }


def test_rollup_query_helpers_do_not_call_resolver_or_provider(monkeypatch: pytest.MonkeyPatch):
    def fail_provider_call(*args, **kwargs):
        raise AssertionError("rollup helpers must stay summary/query-only")

    monkeypatch.setattr(
        query_summary_module,
        "resolve_admin_query_projections_for_keys",
        fail_provider_call,
    )

    rollup = roll_up_secondary_workflow_case_actions()
    action_required = case_ids_for_secondary_workflow_admin_action_subquery("action_required")
    multiple = case_ids_for_secondary_workflow_admin_action_subquery("multiple")

    assert rollup.action_required_case_ids is not None
    assert action_required is not None
    assert multiple is not None


def test_refresh_writes_clean_assigned_task_summary(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        case = _case(
            session,
            mrn="SUMMARY-CLEAR",
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
        )
        task = _assigned_task(session, case=case, reviewer=_user(session, "rater2"))
        key = SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B)

        batch = refresh_secondary_workflow_query_summary_for_keys(session, (key,))
        row = session.exec(
            select(SecondaryWorkflowQuerySummary).where(
                SecondaryWorkflowQuerySummary.case_id == case.id,
                SecondaryWorkflowQuerySummary.role == StudyRole.B,
            )
        ).one()

    assert batch.slots[key].task_uuid == task.id
    assert row.task_uuid == task.id
    assert row.public_admin_action_status == "none"
    assert row.has_visible_lifecycle_action is False
    assert row.internal_admin_action_status == "none"


def test_refresh_deletes_absent_no_action_slot_summary(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        case = _case(
            session,
            mrn="SUMMARY-ABSENT",
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
        )
        session.add(
            SecondaryWorkflowQuerySummary(
                case_id=case.id,
                role=StudyRole.B,
                visible_finding_status="none",
                visible_finding_categories=[],
                public_admin_action_status="none",
                public_lifecycle_issue_status="none",
                internal_finding_status="none",
                internal_finding_categories=[],
                internal_admin_action_status="none",
                internal_lifecycle_issue_status="none",
                refreshed_at=datetime.now(UTC),
            )
        )
        session.flush()
        key = SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B)

        refresh_secondary_workflow_query_summary_for_keys(session, (key,))
        rows = session.exec(
            select(SecondaryWorkflowQuerySummary).where(
                SecondaryWorkflowQuerySummary.case_id == case.id,
                SecondaryWorkflowQuerySummary.role == StudyRole.B,
            )
        ).all()

    assert rows == []


def test_refresh_writes_reassignment_escalated_and_protocol_summaries(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime.now(UTC)
    with app.state.session_factory() as session:
        block = _default_block(session)
        anes_a_user = _user(session, "rater1")
        reviewer = _user(session, "rater2")
        participant = _user(session, "rater3")

        reassignment_case = _case(
            session,
            mrn="SUMMARY-REASSIGN",
            anes_a_user=anes_a_user,
            block=block,
        )
        session.add(
            Task(
                case_id=reassignment_case.id,
                role=StudyRole.B,
                status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            )
        )
        escalated_case = _case(
            session,
            mrn="SUMMARY-ESCALATED",
            anes_a_user=anes_a_user,
            block=block,
        )
        escalated_task = _assigned_task(session, case=escalated_case, reviewer=reviewer)
        session.add(
            ReviewerAssignmentConcern(
                task_id=escalated_task.id,
                case_id=escalated_case.id,
                assignment_decision_id=escalated_task.current_assignment_decision_id,
                task_work_artifact_id=escalated_task.current_work_artifact_id,
                reviewer_user_id=reviewer.id,
                participant_user_id=participant.id,
                status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
                opened_at=occurred_at,
                response_due_at=occurred_at + timedelta(days=2),
            )
        )
        protocol_case = _case(
            session,
            mrn="SUMMARY-PROTOCOL",
            anes_a_user=anes_a_user,
            block=block,
        )
        protocol_task = _assigned_task(session, case=protocol_case, reviewer=reviewer)
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=protocol_case.id,
                task_id=protocol_task.id,
                block_id=block.id,
                occurred_at=occurred_at,
                payload_json={"reason": "task protocol"},
            )
        )
        session.flush()

        keys = (
            SecondaryRoleSlotKey(case_id=reassignment_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=escalated_case.id, role=StudyRole.B),
            SecondaryRoleSlotKey(case_id=protocol_case.id, role=StudyRole.B),
        )
        refresh_secondary_workflow_query_summary_for_keys(session, keys)
        rows = {
            row.case_id: row
            for row in session.exec(
                select(SecondaryWorkflowQuerySummary).where(
                    sql_attr(SecondaryWorkflowQuerySummary.case_id).in_(
                        [key.case_id for key in keys]
                    )
                )
            ).all()
        }

    assert rows[reassignment_case.id].public_admin_action_status == "needs_reassignment"
    assert rows[reassignment_case.id].has_visible_needs_reassignment is True
    assert rows[escalated_case.id].public_admin_action_status == ("assignment_concern_escalated")
    assert rows[escalated_case.id].has_visible_assignment_concern_escalated is True
    assert rows[protocol_case.id].public_admin_action_status == "protocol_deviation"
    assert rows[protocol_case.id].has_visible_protocol_deviation is True


def test_case_only_protocol_is_rollup_source_not_slot_summary(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime.now(UTC)
    with app.state.session_factory() as session:
        block = _default_block(session)
        case = _case(
            session,
            mrn="SUMMARY-CASE-PROTOCOL",
            anes_a_user=_user(session, "rater1"),
            block=block,
        )
        _assigned_task(session, case=case, reviewer=_user(session, "rater2"))
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=case.id,
                task_id=None,
                block_id=block.id,
                occurred_at=occurred_at,
                payload_json={"reason": "case protocol"},
            )
        )
        session.flush()

        refresh_secondary_workflow_query_summary_for_keys(
            session,
            (SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B),),
        )
        row = session.exec(
            select(SecondaryWorkflowQuerySummary).where(
                SecondaryWorkflowQuerySummary.case_id == case.id,
                SecondaryWorkflowQuerySummary.role == StudyRole.B,
            )
        ).one()
        rollup = roll_up_secondary_workflow_case_actions()

        protocol_case_count = _count_case(session, rollup.protocol_deviation_case_ids, case.id)
        action_required_count = _count_case(session, rollup.action_required_case_ids, case.id)
        no_action_count = _count_case(
            session,
            case_ids_for_secondary_workflow_admin_action_subquery("no_action"),
            case.id,
        )
        case_level_count = _count_case(
            session,
            rollup.case_level_protocol_deviation_case_ids,
            case.id,
        )

    assert row.has_visible_protocol_deviation is False
    assert row.public_admin_action_status == "none"
    assert protocol_case_count == 1
    assert action_required_count == 1
    assert no_action_count == 0
    assert case_level_count == 1


def test_task_protocol_case_rollup_requires_current_query_summary(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime.now(UTC)
    with app.state.session_factory() as session:
        block = _default_block(session)
        case = _case(
            session,
            mrn="SUMMARY-TASK-PROTOCOL-MISSING-SUMMARY",
            anes_a_user=_user(session, "rater1"),
            block=block,
        )
        task = _assigned_task(session, case=case, reviewer=_user(session, "rater2"))
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=case.id,
                task_id=task.id,
                block_id=block.id,
                occurred_at=occurred_at,
                payload_json={"reason": "task protocol without summary"},
            )
        )
        session.flush()

        rollup_before_refresh = roll_up_secondary_workflow_case_actions()
        protocol_count_before_refresh = _count_case(
            session,
            rollup_before_refresh.protocol_deviation_case_ids,
            case.id,
        )
        action_count_before_refresh = _count_case(
            session,
            rollup_before_refresh.action_required_case_ids,
            case.id,
        )

        refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))

        rollup_after_refresh = roll_up_secondary_workflow_case_actions()
        protocol_count_after_refresh = _count_case(
            session,
            rollup_after_refresh.protocol_deviation_case_ids,
            case.id,
        )
        action_count_after_refresh = _count_case(
            session,
            rollup_after_refresh.action_required_case_ids,
            case.id,
        )

    assert protocol_count_before_refresh == 0
    assert action_count_before_refresh == 0
    assert protocol_count_after_refresh == 1
    assert action_count_after_refresh == 1


def test_case_rollup_keeps_lifecycle_issue_diagnostic_until_enabled(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        case = _case(
            session,
            mrn="SUMMARY-LIFECYCLE-ISSUE",
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
        )
        session.add(
            SecondaryWorkflowQuerySummary(
                case_id=case.id,
                role=StudyRole.B,
                visible_finding_status="blocked",
                visible_primary_finding_code="ownership_pointer_mismatch",
                visible_finding_categories=["integrity"],
                public_admin_action_status="none",
                public_lifecycle_issue_status="visible",
                has_visible_lifecycle_finding=True,
                has_visible_lifecycle_action=True,
                has_visible_lifecycle_issue=True,
                internal_finding_status="blocked",
                internal_primary_finding_code="ownership_pointer_mismatch",
                internal_finding_categories=["integrity"],
                internal_admin_action_status="lifecycle_issue",
                internal_lifecycle_issue_status="visible",
                has_internal_lifecycle_finding=True,
                has_internal_lifecycle_action=True,
                has_internal_lifecycle_issue=True,
                visible_admin_action_sort_priority=0,
                refreshed_at=datetime.now(UTC),
            )
        )
        session.flush()

        public_rollup = roll_up_secondary_workflow_case_actions(include_lifecycle_issue=False)
        diagnostic_rollup = roll_up_secondary_workflow_case_actions(include_lifecycle_issue=True)

        public_count = _count_case(session, public_rollup.action_required_case_ids, case.id)
        diagnostic_count = _count_case(
            session,
            diagnostic_rollup.action_required_case_ids,
            case.id,
        )

    assert public_count == 0
    assert diagnostic_count == 1


def test_case_action_helper_supports_all_and_no_action_semantics(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        block = _default_block(session)
        clear_case = _case(
            session,
            mrn="SUMMARY-NO-ACTION",
            anes_a_user=_user(session, "rater1"),
            block=block,
        )
        action_case = _case(
            session,
            mrn="SUMMARY-ACTION",
            anes_a_user=_user(session, "rater1"),
            block=block,
        )
        _assigned_task(session, case=clear_case, reviewer=_user(session, "rater2"))
        session.add(
            Task(
                case_id=action_case.id,
                role=StudyRole.B,
                status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            )
        )
        session.flush()
        refresh_secondary_workflow_query_summary_for_keys(
            session,
            (
                SecondaryRoleSlotKey(case_id=clear_case.id, role=StudyRole.B),
                SecondaryRoleSlotKey(case_id=action_case.id, role=StudyRole.B),
            ),
        )

        all_count = _count_case(
            session,
            case_ids_for_secondary_workflow_admin_action_subquery("all"),
            clear_case.id,
        )
        no_action_clear_count = _count_case(
            session,
            case_ids_for_secondary_workflow_admin_action_subquery("no_action"),
            clear_case.id,
        )
        no_action_action_count = _count_case(
            session,
            case_ids_for_secondary_workflow_admin_action_subquery("no_action"),
            action_case.id,
        )

    assert all_count == 1
    assert no_action_clear_count == 1
    assert no_action_action_count == 0


def test_rollup_case_ids_are_distinct_when_multiple_sources_match(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime.now(UTC)
    with app.state.session_factory() as session:
        block = _default_block(session)
        case = _case(
            session,
            mrn="SUMMARY-DISTINCT",
            anes_a_user=_user(session, "rater1"),
            block=block,
        )
        task = _assigned_task(session, case=case, reviewer=_user(session, "rater2"))
        session.add_all(
            [
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case.id,
                    task_id=task.id,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "task protocol"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case.id,
                    task_id=None,
                    block_id=block.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "case protocol"},
                ),
            ]
        )
        session.flush()
        refresh_secondary_workflow_query_summary_for_keys(
            session,
            (SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B),),
        )
        rollup = roll_up_secondary_workflow_case_actions()
        protocol_count = _count_case(session, rollup.protocol_deviation_case_ids, case.id)
        action_count = _count_case(session, rollup.action_required_case_ids, case.id)

    assert protocol_count == 1
    assert action_count == 1


def test_task_refresh_deletes_stale_task_uuid_summary(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        case = _case(
            session,
            mrn="SUMMARY-STALE-TASK",
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
        )
        task = _assigned_task(session, case=case, reviewer=_user(session, "rater2"))
        refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))
        task.role = StudyRole.A
        session.add(task)
        session.flush()

        refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))
        rows = session.exec(
            select(SecondaryWorkflowQuerySummary).where(
                SecondaryWorkflowQuerySummary.task_uuid == task.id
            )
        ).all()

    assert rows == []


def test_rebuild_removes_obsolete_summary_rows(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        case = _case(
            session,
            mrn="SUMMARY-REBUILD-STALE",
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
        )
        session.add(
            SecondaryWorkflowQuerySummary(
                case_id=case.id,
                role=StudyRole.B,
                task_uuid=None,
                visible_finding_status="none",
                visible_finding_categories=[],
                public_admin_action_status="protocol_deviation",
                public_lifecycle_issue_status="none",
                has_visible_lifecycle_action=True,
                has_visible_protocol_deviation=True,
                internal_finding_status="action_required",
                internal_finding_categories=["protocol"],
                internal_admin_action_status="protocol_deviation",
                internal_lifecycle_issue_status="none",
                has_internal_lifecycle_finding=True,
                has_internal_lifecycle_action=True,
                has_internal_protocol_deviation=True,
                visible_admin_action_sort_priority=3,
                refreshed_at=datetime.now(UTC),
            )
        )
        session.flush()

        rebuild_secondary_workflow_query_summary(session, case_ids=(case.id,))
        rows = session.exec(
            select(SecondaryWorkflowQuerySummary).where(
                SecondaryWorkflowQuerySummary.case_id == case.id
            )
        ).all()

    assert rows == []


def test_reassignment_release_boundary_refreshes_stale_summary(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        case = _case(
            session,
            mrn="SUMMARY-RELEASE-REFRESH",
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
        )
        task = _assigned_task(session, case=case, reviewer=_user(session, "rater2"))
        key = SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B)
        assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        assert assignment is not None
        refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))
        row = _summary_row(session, key)
        assert row is not None
        assert row.public_admin_action_status == "none"

        _release_secondary_task_for_reassignment_test_setup(
            session,
            task=task,
            reason="summary refresh boundary",
            assignment=assignment,
            actor_user_id=None,
        )
        row = _summary_row(session, key)

    assert row is not None
    assert row.public_admin_action_status == "needs_reassignment"
    assert row.has_visible_needs_reassignment is True


def test_completed_ownership_boundary_refreshes_stale_summary(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        case = _case(
            session,
            mrn="SUMMARY-COMPLETE-REFRESH",
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
        )
        reviewer = _user(session, "rater2")
        task = _add_task_with_current_artifact(
            session,
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=reviewer.id,
            status=TaskStatus.TASK_IN_PROGRESS,
            task_step=TaskStep.UTILITY_QUESTIONNAIRE,
            opened_at=datetime.now(UTC),
            started_at=datetime.now(UTC),
        )
        assignment, _artifact = _ensure_current_assignment_artifact_for_task(
            session,
            task=task,
            assigned_user_id=reviewer.id,
        )
        assignment.reviewer_eligibility_status = ReviewerEligibilityStatus.ATTESTED_ELIGIBLE
        session.add(assignment)
        session.flush()
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        lease_identity = TaskEditLeaseIdentity(
            client_device_id="service-test-device",
            client_session_id="service-test-session",
            tab_instance_id="service-test-tab",
            task_work_artifact_id=artifact.id,
        )
        lease_response = acquire_task_edit_lease(
            session,
            task=task,
            actor=reviewer,
            identity=lease_identity,
        )
        assert lease_response.lease is not None
        lease_identity = lease_identity.model_copy(
            update={"lease_generation": lease_response.lease.lease_generation}
        )
        key = SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B)
        refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))
        row = _summary_row(session, key)
        assert row is not None
        assert row.public_admin_action_status == "none"

        submit_task(
            session,
            task=task,
            actor=reviewer,
            payload=TaskSubmitRequest(
                lease_identity=lease_identity,
                draft_version=0,
                base_final_version=artifact.final_version,
                plan_text="Completed ownership summary refresh plan.",
                form_json={},
                questionnaire_json=_utility_questionnaire_payload(),
                self_reported_inactive_seconds=0,
                timer_snapshot=TaskTimerSnapshot(
                    raw_elapsed_seconds=120,
                    system_active_seconds=90,
                ),
            ),
        )
        row = _summary_row(session, key)

    assert row is not None
    assert row.public_admin_action_status == "none"
    assert row.has_visible_lifecycle_action is False, (
        row.visible_primary_finding_code,
        row.internal_primary_finding_code,
    )
    assert row.internal_admin_action_status == "none"


def test_key_refresh_dedupes_requested_slots(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        case = _case(
            session,
            mrn="SUMMARY-DEDUPED-KEYS",
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
        )
        _assigned_task(session, case=case, reviewer=_user(session, "rater2"))
        key = SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B)

        refresh_secondary_workflow_query_summary_for_keys(session, (key, key, key))
        row_count = _summary_row_count(session, key)

    assert row_count == 1


def test_assignment_concern_boundaries_refresh_stale_summary(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime.now(UTC)
    with app.state.session_factory() as session:
        case = _case(
            session,
            mrn="SUMMARY-CONCERN-REFRESH",
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
        )
        reviewer = _user(session, "rater2")
        participant = _user(session, "rater3")
        task = _assigned_task(session, case=case, reviewer=reviewer)
        key = SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B)
        concern = _concern(
            session,
            task=task,
            reviewer=reviewer,
            participant=participant,
            status=ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE,
        )
        refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))

        escalate_assignment_concern_record(
            session,
            concern=concern,
            escalated_at=occurred_at + timedelta(days=3),
            task=task,
            case=case,
        )
        escalated_row = _summary_row(session, key)

        resolve_assignment_concern_record(
            session,
            concern=concern,
            status=ReviewerAssignmentConcernStatus.ADMIN_OVERRIDDEN_KEEP,
            resolved_at=occurred_at + timedelta(days=4),
            actor_user_id=None,
            reason="summary refresh boundary",
            decision="admin_keep",
            task=task,
            case=case,
        )
        resolved_row = _summary_row(session, key)

    assert escalated_row is not None
    assert escalated_row.public_admin_action_status == "assignment_concern_escalated"
    assert escalated_row.has_visible_assignment_concern_escalated is True
    assert resolved_row is not None
    assert resolved_row.public_admin_action_status == "none"
    assert resolved_row.has_visible_assignment_concern_escalated is False


def test_assignment_concern_create_boundary_refreshes_pending_summary(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime.now(UTC)
    with app.state.session_factory() as session:
        case = _case(
            session,
            mrn="SUMMARY-CONCERN-CREATE-REFRESH",
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
        )
        reviewer = _user(session, "rater2")
        participant = _user(session, "rater3")
        task = _assigned_task(session, case=case, reviewer=reviewer)
        assert task.current_assignment_decision_id is not None
        assert task.current_work_artifact_id is not None
        key = SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B)
        refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))
        row = _summary_row(session, key)
        assert row is not None
        assert row.has_internal_pending_reviewer_concern is False

        create_or_replace_assignment_concern_record(
            session,
            concern=None,
            task=task,
            case=case,
            reviewer_user_id=reviewer.id,
            participant_user_id=participant.id,
            assignment_decision_id=task.current_assignment_decision_id,
            task_work_artifact_id=task.current_work_artifact_id,
            actor_user_id=None,
            opened_at=occurred_at,
            response_due_at=occurred_at + timedelta(days=2),
        )
        row = _summary_row(session, key)

    assert row is not None
    assert row.public_admin_action_status == "none"
    assert row.has_internal_pending_reviewer_concern is True
    assert row.has_internal_lifecycle_action is True


def test_task_protocol_deviation_boundary_refreshes_stale_summary(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        case = _case(
            session,
            mrn="SUMMARY-PROTOCOL-REFRESH",
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
        )
        task = _assigned_task(session, case=case, reviewer=_user(session, "rater2"))
        key = SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B)
        refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))
        row = _summary_row(session, key)
        assert row is not None
        assert row.public_admin_action_status == "none"

        record_protocol_deviation(
            session,
            case=case,
            task=task,
            actor_user_id=None,
            reason="summary refresh boundary",
        )
        row = _summary_row(session, key)

    assert row is not None
    assert row.public_admin_action_status == "protocol_deviation"
    assert row.has_visible_protocol_deviation is True


def test_query_summary_readers_ignore_stale_schema_rows(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        block = _default_block(session)
        anes_a_user = _user(session, "rater1")
        reviewer = _user(session, "rater2")
        stale_case = _case(
            session,
            mrn="SUMMARY-STALE-SCHEMA",
            anes_a_user=anes_a_user,
            block=block,
        )
        stale_task = _assigned_task(session, case=stale_case, reviewer=reviewer)
        current_case = _case(
            session,
            mrn="SUMMARY-CURRENT-SCHEMA",
            anes_a_user=anes_a_user,
            block=block,
        )
        current_task = Task(
            case_id=current_case.id,
            role=StudyRole.B,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
        )
        session.add(current_task)
        session.flush()
        session.add(
            SecondaryWorkflowQuerySummary(
                case_id=stale_case.id,
                role=StudyRole.B,
                task_uuid=stale_task.id,
                visible_finding_status="blocked",
                visible_primary_finding_code="needs_reassignment",
                visible_finding_categories=["assignment"],
                public_admin_action_status="needs_reassignment",
                has_visible_lifecycle_finding=True,
                has_visible_lifecycle_action=True,
                has_visible_needs_reassignment=True,
                internal_finding_status="blocked",
                internal_primary_finding_code="needs_reassignment",
                internal_finding_categories=["assignment"],
                internal_admin_action_status="needs_reassignment",
                has_internal_lifecycle_finding=True,
                has_internal_lifecycle_action=True,
                has_internal_needs_reassignment=True,
                visible_admin_action_sort_priority=1,
                refreshed_at=datetime.now(UTC),
                summary_schema_version=query_summary_module.SUMMARY_SCHEMA_VERSION - 1,
            )
        )
        refresh_secondary_workflow_query_summary_for_tasks(session, (current_task.id,))

        selected_rows = session.exec(
            select_secondary_workflow_query_summary(
                case_ids=(stale_case.id, current_case.id),
                public_admin_action_statuses=("needs_reassignment",),
            )
        ).all()
        needs_reassignment_case_ids = _case_ids_in_subquery(
            session,
            case_ids_for_secondary_workflow_admin_action_subquery("needs_reassignment"),
            (stale_case.id, current_case.id),
        )
        no_action_case_ids = _case_ids_in_subquery(
            session,
            case_ids_for_secondary_workflow_admin_action_subquery("no_action"),
            (stale_case.id, current_case.id),
        )

    assert {row.case_id for row in selected_rows} == {current_case.id}
    assert needs_reassignment_case_ids == {current_case.id}
    assert stale_case.id not in no_action_case_ids


def test_task_read_repair_refreshes_missing_and_stale_query_summaries(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        block = _default_block(session)
        anes_a_user = _user(session, "rater1")
        reviewer = _user(session, "rater2")
        missing_case = _case(
            session,
            mrn="SUMMARY-READ-REPAIR-MISSING",
            anes_a_user=anes_a_user,
            block=block,
        )
        missing_task = Task(
            case_id=missing_case.id,
            role=StudyRole.B,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
        )
        session.add(missing_task)
        stale_case = _case(
            session,
            mrn="SUMMARY-READ-REPAIR-STALE",
            anes_a_user=anes_a_user,
            block=block,
        )
        stale_task = _assigned_task(session, case=stale_case, reviewer=reviewer)
        session.flush()
        refresh_secondary_workflow_query_summary_for_tasks(session, (stale_task.id,))
        stale_key = SecondaryRoleSlotKey(case_id=stale_case.id, role=StudyRole.B)
        stale_row = _summary_row(session, stale_key)
        assert stale_row is not None
        stale_row.public_admin_action_status = "needs_reassignment"
        stale_row.has_visible_needs_reassignment = True
        stale_row.summary_schema_version = query_summary_module.SUMMARY_SCHEMA_VERSION - 1
        session.add(stale_row)
        session.flush()

        target_task_ids = (missing_task.id, stale_task.id)
        before_no_action_task_ids = _task_ids_in_subquery(
            session,
            task_ids_for_secondary_workflow_admin_action_subquery("no_action"),
            target_task_ids,
        )

        first_repaired_task_ids = repair_secondary_workflow_query_summary_for_tasks_if_needed(
            session,
            target_task_ids,
            limit=1,
        )
        second_repaired_task_ids = repair_secondary_workflow_query_summary_for_tasks_if_needed(
            session,
            target_task_ids,
            limit=10,
        )
        rows = {
            row.task_uuid: row
            for row in session.exec(
                select_secondary_workflow_query_summary(task_ids=target_task_ids)
            ).all()
        }
        after_no_action_task_ids = _task_ids_in_subquery(
            session,
            task_ids_for_secondary_workflow_admin_action_subquery("no_action"),
            target_task_ids,
        )

    assert before_no_action_task_ids == set()
    assert first_repaired_task_ids == (missing_task.id,)
    assert second_repaired_task_ids == (stale_task.id,)
    assert rows[missing_task.id].public_admin_action_status == "needs_reassignment"
    assert rows[missing_task.id].has_visible_needs_reassignment is True
    assert rows[stale_task.id].public_admin_action_status == "none"
    assert rows[stale_task.id].has_visible_needs_reassignment is False
    assert after_no_action_task_ids == {stale_task.id}


def test_source_mutation_at_same_timestamp_invalidates_query_summary(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        case = _case(
            session,
            mrn="SUMMARY-SAME-TIMESTAMP-INVALIDATION",
            anes_a_user=_user(session, "rater1"),
            block=_default_block(session),
        )
        task = _assigned_task(session, case=case, reviewer=_user(session, "rater2"))
        key = SecondaryRoleSlotKey(case_id=case.id, role=StudyRole.B)
        refresh_secondary_workflow_query_summary_for_tasks(session, (task.id,))
        row = _summary_row(session, key)
        assert row is not None
        refreshed_at = row.refreshed_at
        assert row.public_admin_action_status == "none"

        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=case.id,
                task_id=task.id,
                block_id=case.block_id,
                occurred_at=refreshed_at,
                payload_json={"reason": "same timestamp invalidation"},
            )
        )
        session.flush()

        invalidated_row = _summary_row(session, key)
        repaired_task_ids = repair_secondary_workflow_query_summary_for_task_id_statement_if_needed(
            session,
            sa_select(sql_attr(Task.id)).where(sql_attr(Task.id) == task.id),
            chunk_size=1,
        )
        repaired_row = _summary_row(session, key)

    assert invalidated_row is None
    assert repaired_task_ids == (task.id,)
    assert repaired_row is not None
    assert repaired_row.public_admin_action_status == "protocol_deviation"
    assert repaired_row.has_visible_protocol_deviation is True


def test_pending_source_mutation_invalidates_unrelated_summary_during_refresh(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        block = _default_block(session)
        reviewer = _user(session, "rater2")
        first_case = _case(
            session,
            mrn="SUMMARY-REFRESH-AUTOFLUSH-REFRESHED",
            anes_a_user=_user(session, "rater1"),
            block=block,
        )
        second_case = _case(
            session,
            mrn="SUMMARY-REFRESH-AUTOFLUSH-DIRTY",
            anes_a_user=_user(session, "rater1"),
            block=block,
        )
        _assigned_task(session, case=first_case, reviewer=reviewer)
        second_task = _assigned_task(session, case=second_case, reviewer=reviewer)
        first_key = SecondaryRoleSlotKey(case_id=first_case.id, role=StudyRole.B)
        second_key = SecondaryRoleSlotKey(case_id=second_case.id, role=StudyRole.B)
        refresh_secondary_workflow_query_summary_for_keys(session, (first_key, second_key))
        first_row = _summary_row(session, first_key)
        second_row = _summary_row(session, second_key)
        assert first_row is not None
        assert second_row is not None
        assert second_row.public_admin_action_status == "none"

        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=second_case.id,
                task_id=second_task.id,
                block_id=second_case.block_id,
                occurred_at=second_row.refreshed_at,
                payload_json={"reason": "pending source invalidation"},
            )
        )

        refresh_secondary_workflow_query_summary_for_keys(session, (first_key,))
        invalidated_second_row = _summary_row(session, second_key)
        repaired_second_task_ids = (
            repair_secondary_workflow_query_summary_for_task_id_statement_if_needed(
                session,
                sa_select(sql_attr(Task.id)).where(sql_attr(Task.id) == second_task.id),
                chunk_size=1,
            )
        )
        repaired_second_row = _summary_row(session, second_key)

    assert invalidated_second_row is None
    assert repaired_second_task_ids == (second_task.id,)
    assert repaired_second_row is not None
    assert repaired_second_row.public_admin_action_status == "protocol_deviation"


def test_task_statement_read_repair_chunks_until_all_candidates_are_exact(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        block = _default_block(session)
        anes_a_user = _user(session, "rater1")
        cases = [
            _case(
                session,
                mrn=f"SUMMARY-CHUNKED-REPAIR-{index}",
                anes_a_user=anes_a_user,
                block=block,
            )
            for index in range(5)
        ]
        tasks = []
        for case in cases:
            task = Task(
                case_id=case.id,
                role=StudyRole.B,
                status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            )
            session.add(task)
            tasks.append(task)
        session.flush()

        repaired_task_ids = repair_secondary_workflow_query_summary_for_task_id_statement_if_needed(
            session,
            sa_select(sql_attr(Task.id)).where(
                sql_attr(Task.id).in_(tuple(task.id for task in tasks))
            ),
            chunk_size=2,
        )
        rows = {
            row.task_uuid: row
            for row in session.exec(
                select_secondary_workflow_query_summary(
                    task_ids=tuple(task.id for task in tasks),
                )
            ).all()
        }
        needs_reassignment_task_ids = _task_ids_in_subquery(
            session,
            task_ids_for_secondary_workflow_admin_action_subquery("needs_reassignment"),
            tuple(task.id for task in tasks),
        )

    assert set(repaired_task_ids) == {task.id for task in tasks}
    assert set(rows) == {task.id for task in tasks}
    assert all(row.public_admin_action_status == "needs_reassignment" for row in rows.values())
    assert needs_reassignment_task_ids == {task.id for task in tasks}
