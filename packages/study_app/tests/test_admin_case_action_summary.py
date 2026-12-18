from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import event
from sqlalchemy import select as sa_select
from sqlmodel import select
from study_app.models import (
    BlockStatus,
    Case,
    CaseStatus,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    SecondaryWorkflowQuerySummary,
    StudyBlock,
    StudyRole,
    SystemEvent,
    SystemEventType,
    Task,
    TaskStatus,
    User,
)
from study_app.services.admin.case_action_summary import (
    admin_case_action_bucket_counts,
    case_action_subqueries,
)
from study_app.services.admin.case_explorer import (
    _load_case_context,
    build_admin_cases_explorer_page,
)
from study_app.services.public_ids import persist_case_with_public_root
from study_app.services.secondary_workflow_lifecycle import (
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.services.secondary_workflow_lifecycle.query_summary import (
    task_ids_for_secondary_workflow_admin_action_subquery,
)
from study_app.sqltypes import sql_attr

from .api_helpers import _ensure_current_assignment_artifact_for_task


def _user_id(session, username: str) -> UUID:
    return session.exec(select(User.id).where(User.username == username)).one()


def _create_block(session, *, label: str, occurred_at: datetime) -> StudyBlock:
    block = StudyBlock(
        block_id=label,
        display_label=label,
        start_at=occurred_at - timedelta(days=1),
        end_at=occurred_at + timedelta(days=6),
        phase=BlockStatus.PHASE_2_ACTIVE,
        intake_enabled=False,
    )
    session.add(block)
    session.flush()
    return block


def _create_case(
    session,
    *,
    block: StudyBlock,
    anes_a_user_id: UUID,
    mrn: str,
    procedure_name: str,
    occurred_at: datetime,
) -> Case:
    case = Case(
        block_id=block.id,
        accrual_block_id=block.id,
        anes_a_user_id=anes_a_user_id,
        rater_service="OR",
        patient_mrn=mrn,
        patient_first_name="Admin",
        patient_last_name="Action",
        index_accrued_at=occurred_at,
        procedure_date=occurred_at.date(),
        case_classification="outpatient_elective",
        surgical_specialty="General Surgery",
        procedure_name=procedure_name,
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
        subset_selected=True,
    )
    persist_case_with_public_root(session, case=case)
    return case


def _create_task(
    session,
    *,
    case: Case,
    assignee_user_id: UUID | None,
    status: TaskStatus,
    occurred_at: datetime,
    role: StudyRole = StudyRole.B,
) -> Task:
    task = Task(
        case_id=case.id,
        role=role,
        assignee_user_id=assignee_user_id,
        status=status,
        created_at=occurred_at,
        updated_at=occurred_at,
    )
    session.add(task)
    session.flush()
    return task


def _task_ids_in_subquery(session, subquery) -> set[UUID]:
    rows = session.exec(sa_select(subquery.c.task_id)).all()
    task_ids: set[UUID] = set()
    for row in rows:
        if hasattr(row, "_mapping"):
            task_ids.add(next(iter(row._mapping.values())))
        elif isinstance(row, tuple):
            task_ids.add(row[0])
        else:
            task_ids.add(row)
    return task_ids


def _case_ids_in_subquery(session, subquery) -> set[UUID]:
    rows = session.exec(sa_select(subquery.c.case_id)).all()
    case_ids: set[UUID] = set()
    for row in rows:
        if hasattr(row, "_mapping"):
            case_ids.add(next(iter(row._mapping.values())))
        elif isinstance(row, tuple):
            case_ids.add(row[0])
        else:
            case_ids.add(row)
    return case_ids


def test_admin_case_action_bucket_counts_use_sql_distinct_without_hydrating_rows(
    app_client,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 4, 1, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        reviewer_user_id = _user_id(session, "rater2")
        participant_user_id = _user_id(session, "rater3")
        block = _create_block(
            session,
            label="admin-case-action-summary",
            occurred_at=occurred_at,
        )
        needs_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-ACTION-SUMMARY-NEEDS",
            procedure_name="Needs reassignment",
            occurred_at=occurred_at,
        )
        concern_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-ACTION-SUMMARY-CONCERN",
            procedure_name="Escalated concern",
            occurred_at=occurred_at,
        )
        protocol_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-ACTION-SUMMARY-PROTOCOL",
            procedure_name="Protocol deviation",
            occurred_at=occurred_at,
        )
        non_secondary_protocol_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-ACTION-SUMMARY-NONSECONDARY-PROTOCOL",
            procedure_name="Non-secondary protocol deviation",
            occurred_at=occurred_at,
        )
        lifecycle_issue_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-ACTION-SUMMARY-LIFECYCLE",
            procedure_name="Lifecycle issue excluded",
            occurred_at=occurred_at,
        )
        overlap_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-ACTION-SUMMARY-OVERLAP",
            procedure_name="Overlapping actions",
            occurred_at=occurred_at,
        )
        needs_task = _create_task(
            session,
            case=needs_case,
            assignee_user_id=None,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            occurred_at=occurred_at,
        )
        concern_task = _create_task(
            session,
            case=concern_case,
            assignee_user_id=reviewer_user_id,
            status=TaskStatus.TASK_ASSIGNED,
            occurred_at=occurred_at,
        )
        protocol_task = _create_task(
            session,
            case=protocol_case,
            assignee_user_id=reviewer_user_id,
            status=TaskStatus.TASK_ASSIGNED,
            occurred_at=occurred_at,
        )
        non_secondary_protocol_task = _create_task(
            session,
            case=non_secondary_protocol_case,
            assignee_user_id=reviewer_user_id,
            status=TaskStatus.TASK_ASSIGNED,
            occurred_at=occurred_at,
            role=StudyRole.A,
        )
        overlap_task = _create_task(
            session,
            case=overlap_case,
            assignee_user_id=None,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            occurred_at=occurred_at,
        )
        concern_assignment, concern_artifact = _ensure_current_assignment_artifact_for_task(
            session,
            task=concern_task,
            assigned_user_id=reviewer_user_id,
            decided_at=occurred_at,
        )
        session.add(
            ReviewerAssignmentConcern(
                task_id=concern_task.id,
                case_id=concern_case.id,
                assignment_decision_id=concern_assignment.id,
                task_work_artifact_id=concern_artifact.id,
                reviewer_user_id=reviewer_user_id,
                participant_user_id=participant_user_id,
                status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
                opened_at=occurred_at,
                response_due_at=occurred_at + timedelta(days=2),
                escalated_at=occurred_at + timedelta(days=1),
            )
        )
        for case, task in (
            (protocol_case, protocol_task),
            (overlap_case, overlap_task),
            (non_secondary_protocol_case, non_secondary_protocol_task),
        ):
            session.add(
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case.id,
                    task_id=task.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "pytest protocol deviation"},
                )
            )
        session.add(
            SecondaryWorkflowQuerySummary(
                case_id=lifecycle_issue_case.id,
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
                refreshed_at=occurred_at,
            )
        )
        refresh_secondary_workflow_query_summary_for_tasks(
            session,
            (needs_task.id, concern_task.id, protocol_task.id, overlap_task.id),
        )
        session.commit()

    loaded_model_names: list[str] = []

    def track_loaded_model(_session, instance) -> None:
        if isinstance(instance, Case | Task):
            loaded_model_names.append(type(instance).__name__)

    with app.state.session_factory() as session:
        event.listen(session, "loaded_as_persistent", track_loaded_model)
        try:
            counts = admin_case_action_bucket_counts(session)
        finally:
            event.remove(session, "loaded_as_persistent", track_loaded_model)

    assert counts == {
        "needs_reassignment_cases": 2,
        "assignment_concern_escalated_cases": 1,
        "protocol_deviation_cases": 2,
        "needs_admin_action_cases": 4,
    }
    assert loaded_model_names == []


def test_task_admin_action_subquery_helper_uses_public_summary_semantics(
    app_client,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 4, 2, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        reviewer_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="admin-task-action-summary",
            occurred_at=occurred_at,
        )
        reassignment_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-TASK-ACTION-REASSIGN",
            procedure_name="Task needs reassignment",
            occurred_at=occurred_at,
        )
        lifecycle_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-TASK-ACTION-LIFECYCLE",
            procedure_name="Task lifecycle issue",
            occurred_at=occurred_at,
        )
        reassignment_task = _create_task(
            session,
            case=reassignment_case,
            assignee_user_id=None,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            occurred_at=occurred_at,
        )
        lifecycle_task = _create_task(
            session,
            case=lifecycle_case,
            assignee_user_id=reviewer_user_id,
            status=TaskStatus.TASK_ASSIGNED,
            occurred_at=occurred_at,
        )
        refresh_secondary_workflow_query_summary_for_tasks(session, (reassignment_task.id,))
        session.add(
            SecondaryWorkflowQuerySummary(
                case_id=lifecycle_case.id,
                role=StudyRole.B,
                task_uuid=lifecycle_task.id,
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
                refreshed_at=occurred_at,
            )
        )
        session.flush()

        action_required_task_ids = _task_ids_in_subquery(
            session,
            task_ids_for_secondary_workflow_admin_action_subquery("action_required"),
        )
        lifecycle_task_ids = _task_ids_in_subquery(
            session,
            task_ids_for_secondary_workflow_admin_action_subquery("lifecycle_issue"),
        )
        no_action_task_ids = _task_ids_in_subquery(
            session,
            task_ids_for_secondary_workflow_admin_action_subquery("no_action"),
        )

    assert reassignment_task.id in action_required_task_ids
    assert lifecycle_task.id not in action_required_task_ids
    assert lifecycle_task_ids == set()
    assert lifecycle_task.id in no_action_task_ids


def test_case_action_surfaces_require_summary_for_secondary_task_protocol(
    app_client,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 4, 3, 10, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        reviewer_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="admin-case-task-protocol-summary-required",
            occurred_at=occurred_at,
        )
        raw_protocol_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-CASE-RAW-TASK-PROTOCOL",
            procedure_name="Raw secondary task protocol",
            occurred_at=occurred_at,
        )
        summary_protocol_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-CASE-SUMMARY-TASK-PROTOCOL",
            procedure_name="Summary secondary task protocol",
            occurred_at=occurred_at,
        )
        case_protocol_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-CASE-CASE-ONLY-PROTOCOL",
            procedure_name="Case-only protocol",
            occurred_at=occurred_at,
        )
        raw_protocol_task = _create_task(
            session,
            case=raw_protocol_case,
            assignee_user_id=reviewer_user_id,
            status=TaskStatus.TASK_ASSIGNED,
            occurred_at=occurred_at,
            role=StudyRole.B,
        )
        summary_protocol_task = _create_task(
            session,
            case=summary_protocol_case,
            assignee_user_id=reviewer_user_id,
            status=TaskStatus.TASK_ASSIGNED,
            occurred_at=occurred_at,
            role=StudyRole.C,
        )
        session.add_all(
            [
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=raw_protocol_case.id,
                    task_id=raw_protocol_task.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "raw secondary task protocol"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=summary_protocol_case.id,
                    task_id=summary_protocol_task.id,
                    occurred_at=occurred_at,
                    payload_json={"reason": "summary secondary task protocol"},
                ),
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case_protocol_case.id,
                    task_id=None,
                    occurred_at=occurred_at,
                    payload_json={"reason": "case-only protocol"},
                ),
            ]
        )
        refresh_secondary_workflow_query_summary_for_tasks(
            session,
            (summary_protocol_task.id,),
        )
        session.flush()

        subqueries = case_action_subqueries()
        protocol_case_ids = _case_ids_in_subquery(
            session,
            subqueries.protocol_deviation_case_ids,
        )
        action_required_case_ids = _case_ids_in_subquery(
            session,
            subqueries.action_required_case_ids,
        )
        no_action_case_ids = _case_ids_in_subquery(session, subqueries.no_action_case_ids)

    assert protocol_case_ids == {summary_protocol_case.id, case_protocol_case.id}
    assert action_required_case_ids == {summary_protocol_case.id, case_protocol_case.id}
    assert raw_protocol_case.id not in no_action_case_ids


def test_case_explorer_summary_loading_ignores_stale_schema_rows(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 4, 3, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        reviewer_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="admin-case-stale-summary-load",
            occurred_at=occurred_at,
        )
        case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-CASE-STALE-SUMMARY",
            procedure_name="Stale case explorer summary",
            occurred_at=occurred_at,
        )
        task = _create_task(
            session,
            case=case,
            assignee_user_id=reviewer_user_id,
            status=TaskStatus.TASK_ASSIGNED,
            occurred_at=occurred_at,
        )
        session.add(
            SecondaryWorkflowQuerySummary(
                case_id=case.id,
                role=StudyRole.B,
                task_uuid=task.id,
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
                refreshed_at=occurred_at,
                summary_schema_version=0,
            )
        )
        session.flush()

        (
            _cases,
            _blocks,
            _tasks_by_case_role,
            _users,
            summaries_by_case_role,
            _protocol_case_ids,
        ) = _load_case_context(session, case_ids=[case.id])

    assert summaries_by_case_role == {}


def test_no_action_task_filter_requires_current_query_summary(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 4, 3, 13, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        reviewer_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="admin-task-stale-no-action-summary",
            occurred_at=occurred_at,
        )
        case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-TASK-STALE-NO-ACTION",
            procedure_name="Stale no-action summary",
            occurred_at=occurred_at,
        )
        stale_task = _create_task(
            session,
            case=case,
            assignee_user_id=reviewer_user_id,
            status=TaskStatus.TASK_ASSIGNED,
            occurred_at=occurred_at,
        )
        session.add(
            SecondaryWorkflowQuerySummary(
                case_id=case.id,
                role=StudyRole.B,
                task_uuid=stale_task.id,
                visible_finding_status="none",
                visible_finding_categories=[],
                public_admin_action_status="none",
                internal_finding_status="none",
                internal_finding_categories=[],
                internal_admin_action_status="none",
                visible_admin_action_sort_priority=100,
                refreshed_at=occurred_at,
                summary_schema_version=0,
            )
        )
        session.flush()

        no_action_task_ids = _task_ids_in_subquery(
            session,
            task_ids_for_secondary_workflow_admin_action_subquery("no_action"),
        )

    assert stale_task.id not in no_action_task_ids


def test_case_explorer_repairs_missing_summaries_before_admin_action_filters(
    app_client,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 4, 3, 14, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        reviewer_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="admin-case-explorer-repairs-summary",
            occurred_at=occurred_at,
        )
        action_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-CASE-REPAIR-ACTION",
            procedure_name="Missing summary action",
            occurred_at=occurred_at,
        )
        clean_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="ADMIN-CASE-REPAIR-CLEAN",
            procedure_name="Missing summary clean",
            occurred_at=occurred_at + timedelta(minutes=1),
        )
        action_task = _create_task(
            session,
            case=action_case,
            assignee_user_id=None,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            occurred_at=occurred_at,
        )
        clean_task = _create_task(
            session,
            case=clean_case,
            assignee_user_id=reviewer_user_id,
            status=TaskStatus.TASK_ASSIGNED,
            occurred_at=occurred_at,
        )
        _ensure_current_assignment_artifact_for_task(
            session,
            task=clean_task,
            decided_at=occurred_at,
        )
        session.flush()

        action_required_page = build_admin_cases_explorer_page(
            session,
            page=1,
            page_size=10,
            block_id=block.id,
            admin_action="action_required",
        )
        no_action_page = build_admin_cases_explorer_page(
            session,
            page=1,
            page_size=10,
            block_id=block.id,
            admin_action="no_action",
        )
        repaired_summary_task_ids = {
            row.task_uuid
            for row in session.exec(
                select(SecondaryWorkflowQuerySummary).where(
                    sql_attr(SecondaryWorkflowQuerySummary.task_uuid).in_(
                        (action_task.id, clean_task.id)
                    )
                )
            ).all()
        }

    assert action_required_page.total == 1
    assert [row.case_uuid for row in action_required_page.items] == [action_case.id]
    assert no_action_page.total == 1
    assert [row.case_uuid for row in no_action_page.items] == [clean_case.id]
    assert repaired_summary_task_ids == {action_task.id, clean_task.id}
