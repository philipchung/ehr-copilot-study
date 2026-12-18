from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import event
from sqlmodel import select
from study_app.models import (
    BlockStatus,
    Case,
    CaseStatus,
    SecondaryWorkflowQuerySummary,
    StudyBlock,
    StudyRole,
    SystemEvent,
    SystemEventType,
    Task,
    TaskStatus,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.schemas_admin_workspace import (
    AdminWorkspaceTaskListQuery,
    SecondaryWorkflowFindingSummary,
    SecondaryWorkflowLifecyclePayload,
    SecondaryWorkflowReleaseAction,
)
from study_app.services import admin_workspace_projections as projection_module
from study_app.services.admin.task_workspace import live as task_workspace_live_module
from study_app.services.admin.task_workspace import page as live_page_module
from study_app.services.admin.task_workspace.page import build_admin_task_workspace_live_page
from study_app.services.public_ids import case_public_id_from_root, persist_case_with_public_root
from study_app.services.secondary_workflow_lifecycle import (
    SecondaryRoleSlotKey,
    SecondaryWorkflowFindingCategory,
    SecondaryWorkflowFindingCode,
    SecondaryWorkflowReleaseKind,
    SecondaryWorkflowReleaseReasonCode,
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.sqltypes import sql_attr

from .api_helpers import _ensure_current_assignment_artifact_for_task, _login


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
        patient_first_name="Live",
        patient_last_name="Task",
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
    assignee_user_id: UUID,
    role: StudyRole = StudyRole.B,
    status: TaskStatus = TaskStatus.TASK_ASSIGNED,
    occurred_at: datetime,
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


def _add_query_summary_for_task(
    session,
    *,
    task: Task,
    admin_action: str = "none",
    has_protocol_deviation: bool | None = None,
) -> SecondaryWorkflowQuerySummary:
    role = task.role if isinstance(task.role, StudyRole) else StudyRole(str(task.role))
    primary_code = None
    categories: list[str] = []
    has_reassignment = admin_action == "needs_reassignment"
    has_escalated = admin_action == "assignment_concern_escalated"
    has_protocol = (
        admin_action == "protocol_deviation"
        if has_protocol_deviation is None
        else has_protocol_deviation
    )
    if has_reassignment:
        primary_code = SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT.value
        categories = [SecondaryWorkflowFindingCategory.REASSIGNMENT.value]
    elif has_escalated:
        primary_code = SecondaryWorkflowFindingCode.ASSIGNMENT_CONCERN_ESCALATED.value
        categories = [SecondaryWorkflowFindingCategory.CONCERN.value]
    elif admin_action == "protocol_deviation":
        primary_code = SecondaryWorkflowFindingCode.PROTOCOL_DEVIATION_RECORDED.value
        categories = [SecondaryWorkflowFindingCategory.PROTOCOL.value]
    summary = SecondaryWorkflowQuerySummary(
        case_id=task.case_id,
        role=role,
        task_uuid=task.id,
        visible_finding_status="none" if admin_action == "none" else "action_required",
        visible_primary_finding_code=primary_code,
        visible_finding_categories=categories,
        public_admin_action_status=admin_action,
        public_lifecycle_issue_status="none",
        has_visible_lifecycle_finding=admin_action != "none" or has_protocol,
        has_visible_lifecycle_action=admin_action != "none" or has_protocol,
        has_visible_needs_reassignment=has_reassignment,
        has_visible_assignment_concern_escalated=has_escalated,
        has_visible_protocol_deviation=has_protocol,
        internal_finding_status="none" if admin_action == "none" else "action_required",
        internal_primary_finding_code=primary_code,
        internal_finding_categories=categories,
        internal_admin_action_status=admin_action,
        internal_lifecycle_issue_status="none",
        has_internal_lifecycle_finding=admin_action != "none" or has_protocol,
        has_internal_lifecycle_action=admin_action != "none" or has_protocol,
        has_internal_needs_reassignment=has_reassignment,
        has_internal_assignment_concern_escalated=has_escalated,
        has_internal_protocol_deviation=has_protocol,
        visible_admin_action_sort_priority=100 if admin_action == "none" else 1,
        refreshed_at=task.updated_at,
    )
    session.add(summary)
    session.flush()
    return summary


def test_live_no_action_excludes_canonical_task_protocol_deviation_events(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 1, 8, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(session, label="task-only-protocol-filter", occurred_at=occurred_at)
        clean_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="TASK-PROTOCOL-CLEAN",
            procedure_name="Clean no-action case",
            occurred_at=occurred_at,
        )
        deviated_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="TASK-PROTOCOL-DEVIATED",
            procedure_name="Task-only protocol deviation case",
            occurred_at=occurred_at,
        )
        clean_task = _create_task(
            session,
            case=clean_case,
            assignee_user_id=assignee_user_id,
            occurred_at=occurred_at,
        )
        deviated_task = _create_task(
            session,
            case=deviated_case,
            assignee_user_id=assignee_user_id,
            occurred_at=occurred_at,
        )
        _ensure_current_assignment_artifact_for_task(
            session,
            task=clean_task,
            decided_at=occurred_at,
        )
        _ensure_current_assignment_artifact_for_task(
            session,
            task=deviated_task,
            decided_at=occurred_at,
        )
        _add_query_summary_for_task(session, task=clean_task, admin_action="none")
        _add_query_summary_for_task(
            session,
            task=deviated_task,
            admin_action="protocol_deviation",
        )
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=deviated_case.id,
                task_id=deviated_task.id,
                occurred_at=occurred_at,
                payload_json={"reason": "canonical task protocol deviation"},
            )
        )
        session.commit()
        block_id = block.id
        clean_case_id = clean_case.id
        clean_case_root = clean_case.public_id_root
        assert clean_case_root is not None

    with app.state.session_factory() as session:
        page = build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            admin_action="no_action",
        )

    assert page.total == 1
    assert [item.case_uuid for item in page.items] == [clean_case_id]
    assert page.items[0].case_id == case_public_id_from_root(clean_case_root)


def test_live_protocol_filter_uses_membership_when_protocol_is_not_primary_finding(
    app_client,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 1, 9, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="task-protocol-membership-filter",
            occurred_at=occurred_at,
        )
        clean_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="TASK-PROTOCOL-MEMBER-CLEAN",
            procedure_name="Clean protocol membership case",
            occurred_at=occurred_at,
        )
        protocol_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="TASK-PROTOCOL-MEMBER-ACTION",
            procedure_name="Protocol membership action case",
            occurred_at=occurred_at,
        )
        clean_task = _create_task(
            session,
            case=clean_case,
            assignee_user_id=assignee_user_id,
            occurred_at=occurred_at,
        )
        _ensure_current_assignment_artifact_for_task(
            session,
            task=clean_task,
            decided_at=occurred_at,
        )
        protocol_task = Task(
            case_id=protocol_case.id,
            role=StudyRole.B,
            assignee_user_id=None,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            created_at=occurred_at,
            updated_at=occurred_at,
        )
        session.add(protocol_task)
        session.flush()
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=protocol_case.id,
                task_id=protocol_task.id,
                occurred_at=occurred_at,
                payload_json={"reason": "protocol on reassignment task"},
            )
        )
        _add_query_summary_for_task(
            session,
            task=protocol_task,
            admin_action="needs_reassignment",
            has_protocol_deviation=True,
        )
        session.commit()
        block_id = block.id
        protocol_case_id = protocol_case.id

    with app.state.session_factory() as session:
        page = build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            admin_action="protocol_deviation",
        )

    assert page.total == 1
    assert [item.case_uuid for item in page.items] == [protocol_case_id]
    assert page.items[0].has_protocol_deviation is True


def test_live_protocol_rows_and_filters_read_repair_stale_summary(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 1, 10, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="task-protocol-summary-authority",
            occurred_at=occurred_at,
        )
        task_protocol_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="TASK-PROTOCOL-SUMMARY",
            procedure_name="Task protocol summary authority",
            occurred_at=occurred_at,
        )
        case_only_protocol_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="CASE-PROTOCOL-SUMMARY",
            procedure_name="Case protocol stays out of task row",
            occurred_at=occurred_at,
        )
        task_protocol_task = _create_task(
            session,
            case=task_protocol_case,
            assignee_user_id=assignee_user_id,
            role=StudyRole.B,
            occurred_at=occurred_at,
        )
        case_only_protocol_task = _create_task(
            session,
            case=case_only_protocol_case,
            assignee_user_id=assignee_user_id,
            role=StudyRole.B,
            occurred_at=occurred_at,
        )
        _ensure_current_assignment_artifact_for_task(
            session,
            task=task_protocol_task,
            decided_at=occurred_at,
        )
        _ensure_current_assignment_artifact_for_task(
            session,
            task=case_only_protocol_task,
            decided_at=occurred_at,
        )
        _add_query_summary_for_task(session, task=task_protocol_task, admin_action="none")
        _add_query_summary_for_task(session, task=case_only_protocol_task, admin_action="none")
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=task_protocol_case.id,
                task_id=task_protocol_task.id,
                occurred_at=occurred_at + timedelta(minutes=1),
                payload_json={"reason": "task protocol triggers summary read repair"},
            )
        )
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=case_only_protocol_case.id,
                occurred_at=occurred_at,
                payload_json={"reason": "case-only protocol"},
            )
        )
        session.commit()
        block_id = block.id
        task_protocol_case_id = task_protocol_case.id
        case_only_protocol_case_id = case_only_protocol_case.id
        task_protocol_task_id = task_protocol_task.id
        case_only_protocol_task_id = case_only_protocol_task.id

    with app.state.session_factory() as session:
        repaired_page = build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            sort_key="case_id",
            sort_direction="asc",
        )
        repaired_protocol_page = build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            admin_action="protocol_deviation",
        )
        repaired_attention_page = build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            assignment_attention_state="protocol_deviation",
        )

    repaired_rows_by_case_id = {row.case_uuid: row for row in repaired_page.items}
    assert repaired_rows_by_case_id[task_protocol_case_id].has_protocol_deviation is True
    assert (
        repaired_rows_by_case_id[task_protocol_case_id].assignment_attention_state
        == "protocol_deviation"
    )
    assert repaired_rows_by_case_id[case_only_protocol_case_id].has_protocol_deviation is False
    assert (
        repaired_rows_by_case_id[case_only_protocol_case_id].assignment_attention_state == "clear"
    )
    assert [row.case_uuid for row in repaired_protocol_page.items] == [task_protocol_case_id]
    assert [row.case_uuid for row in repaired_attention_page.items] == [task_protocol_case_id]

    with app.state.session_factory() as session:
        refresh_secondary_workflow_query_summary_for_tasks(
            session,
            (task_protocol_task_id, case_only_protocol_task_id),
        )
        session.commit()

    with app.state.session_factory() as session:
        refreshed_page = build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            sort_key="case_id",
            sort_direction="asc",
        )
        refreshed_protocol_page = build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            admin_action="protocol_deviation",
        )
        refreshed_attention_page = build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            assignment_attention_state="protocol_deviation",
        )

    refreshed_rows_by_case_id = {row.case_uuid: row for row in refreshed_page.items}
    assert refreshed_rows_by_case_id[task_protocol_case_id].has_protocol_deviation is True
    assert (
        refreshed_rows_by_case_id[task_protocol_case_id].assignment_attention_state
        == "protocol_deviation"
    )
    assert refreshed_rows_by_case_id[case_only_protocol_case_id].has_protocol_deviation is False
    assert (
        refreshed_rows_by_case_id[case_only_protocol_case_id].assignment_attention_state == "clear"
    )
    assert [row.case_uuid for row in refreshed_protocol_page.items] == [task_protocol_case_id]
    assert refreshed_protocol_page.items[0].has_protocol_deviation is True
    assert [row.case_uuid for row in refreshed_attention_page.items] == [task_protocol_case_id]


def test_live_aggregates_count_filtered_scope_without_hydrating_every_task(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 2, 12, 12, 0, tzinfo=UTC)
    statuses = (
        TaskStatus.TASK_ASSIGNED,
        TaskStatus.TASK_IN_PROGRESS,
        TaskStatus.TASK_NEEDS_REASSIGNMENT,
        TaskStatus.TASK_OVERDUE_WARNING,
        TaskStatus.TASK_LOCKED,
    )

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(session, label="live-aggregate-grouped-sql", occurred_at=occurred_at)
        for index, status in enumerate(statuses, start=1):
            case = _create_case(
                session,
                block=block,
                anes_a_user_id=anes_a_user_id,
                mrn=f"LIVE-AGG-{index:04d}",
                procedure_name=f"Aggregate case {index}",
                occurred_at=occurred_at,
            )
            task = _create_task(
                session,
                case=case,
                assignee_user_id=assignee_user_id,
                status=status,
                occurred_at=occurred_at,
            )
            if status == TaskStatus.TASK_LOCKED:
                artifact = TaskWorkArtifact(
                    task_id=task.id,
                    case_id=case.id,
                    role=task.role,
                    owner_user_id=assignee_user_id,
                    status=TaskWorkArtifactStatus.LOCKED,
                    attribution_block_id=block.id,
                    submitted_at=occurred_at + timedelta(minutes=10),
                    locked_at=occurred_at + timedelta(minutes=20),
                    created_at=occurred_at,
                    updated_at=occurred_at + timedelta(minutes=20),
                )
                session.add(artifact)
                session.flush()
                task.current_work_artifact_id = artifact.id
                session.add(task)
        session.commit()
        block_id = block.id
        assignee_display_name = session.exec(
            select(User.display_name).where(sql_attr(User.id) == assignee_user_id)
        ).one()

    loaded_task_ids: list[UUID] = []

    def track_loaded_task(_session, instance) -> None:
        if isinstance(instance, Task):
            loaded_task_ids.append(instance.id)

    with app.state.session_factory() as session:
        event.listen(session, "loaded_as_persistent", track_loaded_task)
        try:
            page = build_admin_task_workspace_live_page(
                session,
                page=1,
                page_size=1,
                block_id=block_id,
            )
        finally:
            event.remove(session, "loaded_as_persistent", track_loaded_task)

    assert page.total == len(statuses)
    assert len(set(loaded_task_ids)) == 1

    rater_summary = next(
        summary for summary in page.rater_summaries if summary.display_name == assignee_display_name
    )
    assert rater_summary.total_count == len(statuses)
    assert rater_summary.assigned_count == 1
    assert rater_summary.in_progress_count == 1
    assert rater_summary.needs_reassignment_count == 1
    assert rater_summary.overdue_count == 1
    assert rater_summary.completed_count == 1

    matrix_cell = next(
        cell
        for cell in page.matrix_cells
        if cell.rater_display_name == assignee_display_name and cell.role == StudyRole.B
    )
    assert matrix_cell.total_count == len(statuses)
    assert matrix_cell.completed_count == 1


def test_live_rows_request_lifecycle_payloads_in_single_page_batch(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 3, 14, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(session, label="live-row-lifecycle-batch", occurred_at=occurred_at)
        expected_keys = set()
        for role in (StudyRole.B, StudyRole.C, StudyRole.D):
            case = _create_case(
                session,
                block=block,
                anes_a_user_id=anes_a_user_id,
                mrn=f"LIVE-LIFECYCLE-BATCH-{role.value}",
                procedure_name=f"Lifecycle batch {role.value}",
                occurred_at=occurred_at,
            )
            _create_task(
                session,
                case=case,
                assignee_user_id=assignee_user_id,
                role=role,
                occurred_at=occurred_at,
            )
            expected_keys.add(SecondaryRoleSlotKey(case_id=case.id, role=role))
        session.commit()
        block_id = block.id

    calls: list[tuple[tuple[SecondaryRoleSlotKey, ...], str, bool]] = []

    def fake_lifecycle_payloads_for_keys(
        session,
        *,
        keys,
        surface: str = "detail",
        include_restriction_effects: bool = False,
    ):
        key_tuple = tuple(keys)
        calls.append((key_tuple, surface, include_restriction_effects))
        return {
            key: SecondaryWorkflowLifecyclePayload(
                release_action=SecondaryWorkflowReleaseAction(
                    kind=SecondaryWorkflowReleaseKind.NO_TARGET,
                    task_id=None,
                    task_uuid=None,
                    role=key.role,
                    reason_code=SecondaryWorkflowReleaseReasonCode.TASK_MISSING,
                    reason=None,
                ),
                finding_summary=SecondaryWorkflowFindingSummary(status="none"),
            )
            for key in key_tuple
        }

    monkeypatch.setattr(
        live_page_module,
        "secondary_lifecycle_payloads_for_keys",
        fake_lifecycle_payloads_for_keys,
    )

    with app.state.session_factory() as session:
        page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
        )

    assert page.total == 3
    assert len(calls) == 1
    keys, surface, include_restriction_effects = calls[0]
    assert set(keys) == expected_keys
    assert surface == "live_row"
    assert include_restriction_effects is False
    assert {item.lifecycle.release_action.role for item in page.items if item.lifecycle} == {
        StudyRole.B,
        StudyRole.C,
        StudyRole.D,
    }


def test_live_row_admin_action_status_ignores_lifecycle_when_summary_is_missing(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 3, 15, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="live-row-lifecycle-admin-action",
            occurred_at=occurred_at,
        )
        case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="LIVE-LIFECYCLE-ACTION",
            procedure_name="Lifecycle admin action",
            occurred_at=occurred_at,
        )
        _create_task(
            session,
            case=case,
            assignee_user_id=assignee_user_id,
            role=StudyRole.B,
            occurred_at=occurred_at,
        )
        session.commit()
        block_id = block.id

    def fake_lifecycle_payloads_for_keys(
        session,
        *,
        keys,
        surface: str = "detail",
        include_restriction_effects: bool = False,
    ):
        del session, surface, include_restriction_effects
        return {
            key: SecondaryWorkflowLifecyclePayload(
                release_action=SecondaryWorkflowReleaseAction(
                    kind=SecondaryWorkflowReleaseKind.NO_TARGET,
                    task_id=None,
                    task_uuid=None,
                    role=key.role,
                    reason_code=SecondaryWorkflowReleaseReasonCode.TASK_MISSING,
                    reason=None,
                ),
                finding_summary=SecondaryWorkflowFindingSummary(
                    status="action_required",
                    primary_code=SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT,
                    categories=["reassignment"],
                ),
            )
            for key in keys
        }

    monkeypatch.setattr(
        live_page_module,
        "secondary_lifecycle_payloads_for_keys",
        fake_lifecycle_payloads_for_keys,
    )

    with app.state.session_factory() as session:
        page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
        )

    assert page.total == 1
    assert page.items[0].lifecycle is not None
    assert (
        page.items[0].lifecycle.finding_summary.primary_code
        == SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT
    )


def test_live_task_list_contract_exposes_summary_backed_admin_action_fields(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 3, 15, 12, 30, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="live-row-contract-admin-action",
            occurred_at=occurred_at,
        )
        case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="LIVE-CONTRACT-ACTION",
            procedure_name="Live contract admin action",
            occurred_at=occurred_at,
        )
        task = _create_task(
            session,
            case=case,
            assignee_user_id=assignee_user_id,
            role=StudyRole.B,
            occurred_at=occurred_at,
        )
        _add_query_summary_for_task(session, task=task, admin_action="none")
        session.commit()
        block_id = block.id

    def fake_lifecycle_payloads_for_keys(
        session,
        *,
        keys,
        surface: str = "detail",
        include_restriction_effects: bool = False,
    ):
        del session, surface, include_restriction_effects
        return {
            key: SecondaryWorkflowLifecyclePayload(
                release_action=SecondaryWorkflowReleaseAction(
                    kind=SecondaryWorkflowReleaseKind.NO_TARGET,
                    task_id=None,
                    task_uuid=None,
                    role=key.role,
                    reason_code=SecondaryWorkflowReleaseReasonCode.TASK_MISSING,
                    reason=None,
                ),
                finding_summary=SecondaryWorkflowFindingSummary(
                    status="action_required",
                    primary_code=SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT,
                    categories=["reassignment"],
                ),
            )
            for key in keys
        }

    monkeypatch.setattr(
        live_page_module,
        "secondary_lifecycle_payloads_for_keys",
        fake_lifecycle_payloads_for_keys,
    )

    with app.state.session_factory() as session:
        response = task_workspace_live_module.build_task_list(
            session,
            query=AdminWorkspaceTaskListQuery(block_id=block_id),
        )

    assert response.total == 1
    assert response.items[0].lifecycle is not None
    assert (
        response.items[0].lifecycle.finding_summary.primary_code
        == SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT
    )


def test_live_row_admin_action_status_prefers_summary_over_raw_task_state(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 3, 15, 13, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="live-row-summary-admin-action",
            occurred_at=occurred_at,
        )
        case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="LIVE-SUMMARY-ACTION",
            procedure_name="Summary admin action",
            occurred_at=occurred_at,
        )
        task = _create_task(
            session,
            case=case,
            assignee_user_id=assignee_user_id,
            role=StudyRole.B,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            occurred_at=occurred_at,
        )
        _add_query_summary_for_task(session, task=task, admin_action="none")
        session.commit()
        block_id = block.id

    monkeypatch.setattr(
        live_page_module,
        "secondary_lifecycle_payloads_for_keys",
        lambda *args, **kwargs: {},
    )

    with app.state.session_factory() as session:
        page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
        )

    assert page.total == 1
    assert page.items[0].lifecycle is None


def test_live_admin_action_filter_uses_summary_status_before_pagination(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 3, 16, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="live-row-lifecycle-admin-action-filter",
            occurred_at=occurred_at,
        )
        clean_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="LIVE-LIFECYCLE-FILTER-CLEAN",
            procedure_name="Lifecycle filter clean",
            occurred_at=occurred_at,
        )
        lifecycle_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="LIVE-LIFECYCLE-FILTER-ACTION",
            procedure_name="Lifecycle filter action",
            occurred_at=occurred_at,
        )
        clean_task = _create_task(
            session,
            case=clean_case,
            assignee_user_id=assignee_user_id,
            role=StudyRole.B,
            status=TaskStatus.TASK_ASSIGNED,
            occurred_at=occurred_at,
        )
        lifecycle_task = _create_task(
            session,
            case=lifecycle_case,
            assignee_user_id=assignee_user_id,
            role=StudyRole.B,
            status=TaskStatus.TASK_ASSIGNED,
            occurred_at=occurred_at,
        )
        _add_query_summary_for_task(session, task=clean_task, admin_action="none")
        _add_query_summary_for_task(
            session,
            task=lifecycle_task,
            admin_action="needs_reassignment",
        )
        session.commit()
        block_id = block.id
        lifecycle_case_id = lifecycle_case.id

    payload_calls: list[tuple[tuple[SecondaryRoleSlotKey, ...], str, bool]] = []

    def fake_lifecycle_payloads_for_keys(
        session,
        *,
        keys,
        surface: str = "detail",
        include_restriction_effects: bool = False,
    ):
        del session
        key_tuple = tuple(keys)
        payload_calls.append((key_tuple, surface, include_restriction_effects))
        payloads = {}
        for key in key_tuple:
            is_action_case = key.case_id == lifecycle_case_id
            payloads[key] = SecondaryWorkflowLifecyclePayload(
                release_action=SecondaryWorkflowReleaseAction(
                    kind=SecondaryWorkflowReleaseKind.NO_TARGET,
                    task_id=None,
                    task_uuid=None,
                    role=key.role,
                    reason_code=SecondaryWorkflowReleaseReasonCode.TASK_MISSING,
                    reason=None,
                ),
                finding_summary=SecondaryWorkflowFindingSummary(
                    status="action_required" if is_action_case else "none",
                    primary_code=(
                        SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT if is_action_case else None
                    ),
                    categories=["reassignment"] if is_action_case else [],
                ),
            )
        return payloads

    monkeypatch.setattr(
        live_page_module,
        "secondary_lifecycle_payloads_for_keys",
        fake_lifecycle_payloads_for_keys,
    )

    with app.state.session_factory() as session:
        page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=1,
            block_id=block_id,
            admin_action="needs_reassignment",
        )

    assert len(payload_calls) == 1
    keys, surface, include_restriction_effects = payload_calls[0]
    assert len(keys) == 1
    assert keys[0].case_id == lifecycle_case_id
    assert keys[0].role == StudyRole.B
    assert surface == "live_row"
    assert include_restriction_effects is False
    assert page.total == 1
    assert len(page.items) == 1
    assert page.items[0].case_uuid == lifecycle_case_id
    assert page.items[0].lifecycle is not None
    assert (
        page.items[0].lifecycle.finding_summary.primary_code
        == SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT
    )
    assert page.rater_summaries[0].total_count == 1
    assert page.task_summaries[0].total_count == 1
    assert page.matrix_cells[0].role == StudyRole.B
    assert page.matrix_cells[0].total_count == 1


def test_live_admin_action_filter_uses_summary_subquery_for_exact_pagination(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 3, 17, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="live-row-lifecycle-admin-action-filter-chunked",
            occurred_at=occurred_at,
        )
        cases = [
            _create_case(
                session,
                block=block,
                anes_a_user_id=anes_a_user_id,
                mrn=f"LIVE-LIFECYCLE-FILTER-CHUNK-{index}",
                procedure_name=f"Lifecycle filter chunk {index}",
                occurred_at=occurred_at,
            )
            for index in range(5)
        ]
        for case in cases:
            task = _create_task(
                session,
                case=case,
                assignee_user_id=assignee_user_id,
                role=StudyRole.B,
                status=TaskStatus.TASK_ASSIGNED,
                occurred_at=occurred_at,
            )
            _add_query_summary_for_task(
                session,
                task=task,
                admin_action=(
                    "needs_reassignment" if case.id in {cases[1].id, cases[3].id} else "none"
                ),
            )
        session.commit()
        block_id = block.id
        action_case_ids = {cases[1].id, cases[3].id}
        second_page_case_id = cases[3].id

    payload_calls: list[tuple[SecondaryRoleSlotKey, ...]] = []

    def fake_lifecycle_payloads_for_keys(
        session,
        *,
        keys,
        surface: str = "detail",
        include_restriction_effects: bool = False,
    ):
        del session
        assert surface == "live_row"
        assert include_restriction_effects is False
        key_tuple = tuple(keys)
        payload_calls.append(key_tuple)
        payloads = {}
        for key in key_tuple:
            is_action_case = key.case_id in action_case_ids
            payloads[key] = SecondaryWorkflowLifecyclePayload(
                release_action=SecondaryWorkflowReleaseAction(
                    kind=SecondaryWorkflowReleaseKind.NO_TARGET,
                    task_id=None,
                    task_uuid=None,
                    role=key.role,
                    reason_code=SecondaryWorkflowReleaseReasonCode.TASK_MISSING,
                    reason=None,
                ),
                finding_summary=SecondaryWorkflowFindingSummary(
                    status="action_required" if is_action_case else "none",
                    primary_code=(
                        SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT if is_action_case else None
                    ),
                    categories=["reassignment"] if is_action_case else [],
                ),
            )
        return payloads

    monkeypatch.setattr(
        live_page_module,
        "secondary_lifecycle_payloads_for_keys",
        fake_lifecycle_payloads_for_keys,
    )

    with app.state.session_factory() as session:
        page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=2,
            page_size=1,
            block_id=block_id,
            admin_action="needs_reassignment",
            sort_key="case_id",
            sort_direction="asc",
        )

    assert [len(call) for call in payload_calls] == [1]
    assert payload_calls[0][0].case_id == second_page_case_id
    assert page.total == 2
    assert len(page.items) == 1
    assert page.items[0].case_uuid == second_page_case_id
    assert page.items[0].lifecycle is not None
    assert (
        page.items[0].lifecycle.finding_summary.primary_code
        == SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT
    )
    assert page.summary.open_count == 2
    assert page.rater_summaries[0].total_count == 2
    assert page.task_summaries[0].total_count == 2
    assert page.matrix_cells[0].role == StudyRole.B
    assert page.matrix_cells[0].total_count == 2


def test_live_row_admin_action_fields_read_repair_missing_or_stale_summary(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 3, 18, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="live-row-missing-stale-summary",
            occurred_at=occurred_at,
        )
        missing_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="LIVE-MISSING-SUMMARY",
            procedure_name="Missing query summary",
            occurred_at=occurred_at,
        )
        stale_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="LIVE-STALE-SUMMARY",
            procedure_name="Stale query summary",
            occurred_at=occurred_at,
        )
        _create_task(
            session,
            case=missing_case,
            assignee_user_id=None,
            role=StudyRole.B,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            occurred_at=occurred_at,
        )
        stale_task = _create_task(
            session,
            case=stale_case,
            assignee_user_id=assignee_user_id,
            role=StudyRole.B,
            status=TaskStatus.TASK_ASSIGNED,
            occurred_at=occurred_at,
        )
        stale_summary = _add_query_summary_for_task(
            session,
            task=stale_task,
            admin_action="needs_reassignment",
        )
        stale_summary.summary_schema_version = 0
        session.add(stale_summary)
        session.commit()
        block_id = block.id
        missing_case_id = missing_case.id
        stale_case_id = stale_case.id

    def fake_lifecycle_payloads_for_keys(
        session,
        *,
        keys,
        surface: str = "detail",
        include_restriction_effects: bool = False,
    ):
        del session, surface, include_restriction_effects
        return {
            key: SecondaryWorkflowLifecyclePayload(
                release_action=SecondaryWorkflowReleaseAction(
                    kind=SecondaryWorkflowReleaseKind.NO_TARGET,
                    task_id=None,
                    task_uuid=None,
                    role=key.role,
                    reason_code=SecondaryWorkflowReleaseReasonCode.TASK_MISSING,
                    reason=None,
                ),
                finding_summary=SecondaryWorkflowFindingSummary(
                    status="action_required",
                    primary_code=SecondaryWorkflowFindingCode.NEEDS_REASSIGNMENT,
                    categories=["reassignment"],
                ),
            )
            for key in keys
        }

    monkeypatch.setattr(
        live_page_module,
        "secondary_lifecycle_payloads_for_keys",
        fake_lifecycle_payloads_for_keys,
    )

    with app.state.session_factory() as session:
        page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            sort_key="case_id",
            sort_direction="asc",
        )
        action_required_page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            admin_action="action_required",
        )
        no_action_page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            admin_action="no_action",
        )

    rows_by_case_id = {row.case_uuid: row for row in page.items}
    assert set(rows_by_case_id) == {missing_case_id, stale_case_id}
    assert rows_by_case_id[missing_case_id].lifecycle is not None
    assert rows_by_case_id[stale_case_id].lifecycle is not None
    assert action_required_page.total == 1
    assert [row.case_uuid for row in action_required_page.items] == [missing_case_id]
    assert no_action_page.total == 1
    assert [row.case_uuid for row in no_action_page.items] == [stale_case_id]


def test_live_admin_action_filter_repairs_missing_summaries_before_totals(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 3, 18, 13, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="live-filter-read-repair-summary",
            occurred_at=occurred_at,
        )
        clean_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="LIVE-FILTER-READ-REPAIR-CLEAN",
            procedure_name="Filter read repair clean",
            occurred_at=occurred_at,
        )
        action_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="LIVE-FILTER-READ-REPAIR-ACTION",
            procedure_name="Filter read repair action",
            occurred_at=occurred_at,
        )
        clean_task = _create_task(
            session,
            case=clean_case,
            assignee_user_id=assignee_user_id,
            role=StudyRole.B,
            status=TaskStatus.TASK_ASSIGNED,
            occurred_at=occurred_at,
        )
        action_task = _create_task(
            session,
            case=action_case,
            assignee_user_id=None,
            role=StudyRole.B,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            occurred_at=occurred_at,
        )
        _ensure_current_assignment_artifact_for_task(
            session,
            task=clean_task,
            decided_at=occurred_at,
        )
        session.commit()
        block_id = block.id
        clean_case_id = clean_case.id
        action_case_id = action_case.id
        clean_task_id = clean_task.id
        action_task_id = action_task.id

    monkeypatch.setattr(
        live_page_module,
        "secondary_lifecycle_payloads_for_keys",
        lambda *args, **kwargs: {},
    )

    with app.state.session_factory() as session:
        action_required_page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            admin_action="action_required",
        )
        no_action_page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            admin_action="no_action",
        )
        repaired_summaries = {
            row.task_uuid: row
            for row in session.exec(
                select(SecondaryWorkflowQuerySummary).where(
                    sql_attr(SecondaryWorkflowQuerySummary.task_uuid).in_(
                        (clean_task_id, action_task_id)
                    )
                )
            ).all()
        }

    assert action_required_page.total == 1
    assert [row.case_uuid for row in action_required_page.items] == [action_case_id]
    assert action_required_page.summary.needs_reassignment_count == 1
    assert no_action_page.total == 1
    assert [row.case_uuid for row in no_action_page.items] == [clean_case_id]
    assert repaired_summaries[action_task_id].public_admin_action_status == "needs_reassignment"
    assert repaired_summaries[clean_task_id].public_admin_action_status == "none"


def test_live_admin_action_filter_read_repair_is_exact_when_missing_exceeds_page_size(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 3, 18, 14, 0, tzinfo=UTC)
    task_count = live_page_module.MAX_ADMIN_PAGE_SIZE + 2

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        block = _create_block(
            session,
            label="live-filter-read-repair-converges",
            occurred_at=occurred_at,
        )
        task_ids: list[UUID] = []
        for index in range(task_count):
            case = _create_case(
                session,
                block=block,
                anes_a_user_id=anes_a_user_id,
                mrn=f"LIVE-REPAIR-CONVERGES-{index:03d}",
                procedure_name=f"Read repair convergence {index:03d}",
                occurred_at=occurred_at + timedelta(minutes=index),
            )
            task = _create_task(
                session,
                case=case,
                assignee_user_id=None,
                role=StudyRole.B,
                status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
                occurred_at=occurred_at + timedelta(minutes=index),
            )
            task_ids.append(task.id)
        session.commit()
        block_id = block.id

    monkeypatch.setattr(
        live_page_module,
        "secondary_lifecycle_payloads_for_keys",
        lambda *args, **kwargs: {},
    )

    with app.state.session_factory() as session:
        first_page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            admin_action="action_required",
        )
        first_repaired_count = session.exec(
            select(SecondaryWorkflowQuerySummary).where(
                sql_attr(SecondaryWorkflowQuerySummary.task_uuid).in_(tuple(task_ids))
            )
        ).all()

        second_page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            admin_action="action_required",
        )
        second_repaired_count = session.exec(
            select(SecondaryWorkflowQuerySummary).where(
                sql_attr(SecondaryWorkflowQuerySummary.task_uuid).in_(tuple(task_ids))
            )
        ).all()

    assert first_page.total == task_count
    assert len(first_repaired_count) == task_count
    assert second_page.total == task_count
    assert len(second_repaired_count) == task_count


def test_live_admin_action_route_persists_read_repaired_query_summaries(app_client) -> None:
    app, client, _settings = app_client
    occurred_at = datetime(2031, 3, 18, 15, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        block = _create_block(
            session,
            label="live-route-read-repair-persists",
            occurred_at=occurred_at,
        )
        task_ids: list[UUID] = []
        for index in range(3):
            case = _create_case(
                session,
                block=block,
                anes_a_user_id=anes_a_user_id,
                mrn=f"LIVE-ROUTE-REPAIR-{index:03d}",
                procedure_name=f"Route read repair persists {index:03d}",
                occurred_at=occurred_at + timedelta(minutes=index),
            )
            task = _create_task(
                session,
                case=case,
                assignee_user_id=None,
                role=StudyRole.B,
                status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
                occurred_at=occurred_at + timedelta(minutes=index),
            )
            task_ids.append(task.id)
        session.commit()
        block_id = block.id

    _login(client, username="admin", password="admin-password")
    response = client.get(
        f"/api/admin/task-workspace/live/tasks?block_id={block_id}&admin_action=action_required"
    )

    assert response.status_code == 200, response.text
    assert response.json()["total"] == 3
    with app.state.session_factory() as session:
        repaired_count = len(
            session.exec(
                select(SecondaryWorkflowQuerySummary).where(
                    sql_attr(SecondaryWorkflowQuerySummary.task_uuid).in_(tuple(task_ids))
                )
            ).all()
        )
    assert repaired_count == 3


def test_live_row_admin_action_fields_match_summary_backed_filters(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 3, 19, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        assignee_user_id = _user_id(session, "rater2")
        block = _create_block(
            session,
            label="live-row-summary-filter-parity",
            occurred_at=occurred_at,
        )
        clean_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="LIVE-SUMMARY-PARITY-CLEAN",
            procedure_name="Summary parity clean",
            occurred_at=occurred_at,
        )
        action_case = _create_case(
            session,
            block=block,
            anes_a_user_id=anes_a_user_id,
            mrn="LIVE-SUMMARY-PARITY-ACTION",
            procedure_name="Summary parity action",
            occurred_at=occurred_at,
        )
        clean_task = _create_task(
            session,
            case=clean_case,
            assignee_user_id=assignee_user_id,
            role=StudyRole.B,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            occurred_at=occurred_at,
        )
        action_task = _create_task(
            session,
            case=action_case,
            assignee_user_id=assignee_user_id,
            role=StudyRole.B,
            status=TaskStatus.TASK_ASSIGNED,
            occurred_at=occurred_at,
        )
        _add_query_summary_for_task(session, task=clean_task, admin_action="none")
        _add_query_summary_for_task(
            session,
            task=action_task,
            admin_action="needs_reassignment",
        )
        session.commit()
        block_id = block.id
        clean_case_id = clean_case.id
        action_case_id = action_case.id

    monkeypatch.setattr(
        live_page_module,
        "secondary_lifecycle_payloads_for_keys",
        lambda *args, **kwargs: {},
    )

    with app.state.session_factory() as session:
        page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
        )
        needs_reassignment_page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            admin_action="needs_reassignment",
        )
        no_action_page = live_page_module.build_admin_task_workspace_live_page(
            session,
            page=1,
            page_size=10,
            block_id=block_id,
            admin_action="no_action",
        )

    rows_by_case_id = {row.case_uuid: row for row in page.items}
    assert set(rows_by_case_id) == {clean_case_id, action_case_id}
    assert [row.case_uuid for row in needs_reassignment_page.items] == [action_case_id]
    assert [row.case_uuid for row in no_action_page.items] == [clean_case_id]


def test_secondary_lifecycle_payload_adapter_calls_resolver_once_per_key_set(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    keys = tuple(
        SecondaryRoleSlotKey(case_id=UUID(int=index + 1), role=role)
        for index, role in enumerate((StudyRole.B, StudyRole.C, StudyRole.D))
    )
    resolve_calls: list[tuple[SecondaryRoleSlotKey, ...]] = []
    project_calls: list[object] = []

    def fake_resolve_slots(_session, requested_keys):
        requested_key_tuple = tuple(requested_keys)
        resolve_calls.append(requested_key_tuple)
        return {
            key: SimpleNamespace(role=key.role, public_task_id=None, task_uuid=None)
            for key in requested_key_tuple
        }

    def fake_project_slot(facts, *, context, release_context=None, release_policy=None):
        project_calls.append(
            SimpleNamespace(
                facts=facts,
                context=context,
                release_context=release_context,
                release_policy=release_policy,
            )
        )
        return SimpleNamespace(
            release_action=SimpleNamespace(
                kind=SecondaryWorkflowReleaseKind.NO_TARGET,
                task_id=None,
                task_uuid=None,
                role=facts.role,
                assignment_decision_id=None,
                task_work_artifact_id=None,
                assignee_user_id=None,
                authority_key=None,
                reason_code=SecondaryWorkflowReleaseReasonCode.TASK_MISSING,
                reason=None,
                restriction_effects=None,
            ),
            findings=(),
            finding_summary=SimpleNamespace(
                status="none",
                primary_code=None,
                categories=(),
            ),
        )

    monkeypatch.setattr(
        projection_module,
        "resolve_secondary_workflow_slots",
        fake_resolve_slots,
    )
    monkeypatch.setattr(
        projection_module,
        "project_secondary_workflow_slot",
        fake_project_slot,
    )

    with app.state.session_factory() as session:
        payloads = projection_module.secondary_lifecycle_payloads_for_keys(
            session,
            keys=keys,
            surface="live_row",
            include_restriction_effects=False,
        )

    assert resolve_calls == [keys]
    assert len(project_calls) == len(keys)
    assert set(payloads) == set(keys)
