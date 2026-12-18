from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import event, func
from sqlmodel import select
from study_app.models import (
    BlockPlanningAcceptedVersion,
    BlockPreviewSnapshot,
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
    User,
)
from study_app.schemas_operations import BlockSummary
from study_app.services import block_planner as block_planner_module
from study_app.services import dashboard as dashboard_module
from study_app.services.admin import case_action_summary as case_action_summary_module
from study_app.services.admin.case_action_summary import (
    apply_case_admin_action_filter,
    case_action_subqueries,
)
from study_app.services.block_planner import build_block_summaries, build_block_summary
from study_app.services.public_ids import persist_case_with_public_root
from study_app.sqltypes import sql_attr


def _user_id(session, username: str) -> UUID:
    return session.exec(select(User.id).where(User.username == username)).one()


def _block(session, *, label: str, occurred_at: datetime) -> StudyBlock:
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


def _case(
    session,
    *,
    block: StudyBlock,
    anes_a_user_id: UUID,
    mrn: str,
    occurred_at: datetime,
) -> Case:
    case = Case(
        block_id=block.id,
        accrual_block_id=block.id,
        anes_a_user_id=anes_a_user_id,
        rater_service="OR",
        patient_mrn=mrn,
        patient_first_name="Block",
        patient_last_name="Counts",
        index_accrued_at=occurred_at,
        procedure_date=occurred_at.date(),
        case_classification="outpatient_elective",
        surgical_specialty="General Surgery",
        procedure_name="Live admin counts",
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
        subset_selected=True,
    )
    persist_case_with_public_root(session, case=case)
    return case


def _task(
    session,
    *,
    case: Case,
    role: StudyRole,
    occurred_at: datetime,
) -> Task:
    task = Task(
        case_id=case.id,
        role=role,
        status=TaskStatus.TASK_ASSIGNED,
        created_at=occurred_at,
        updated_at=occurred_at,
    )
    session.add(task)
    session.flush()
    return task


def _preview_payload(block: StudyBlock) -> dict[str, object]:
    return {
        "block_id": block.block_id,
        "finalized_case_count": 0,
        "subset_by_specialty": {},
        "subset_by_anes_a": {},
        "warnings": [],
        "finalized_cases": [],
        "unassignable_cases": [],
        "predicted_assignments": [],
    }


def _summary_for_block(block: StudyBlock) -> BlockSummary:
    return BlockSummary(
        id=block.id,
        block_id=block.block_id,
        display_label=block.display_label,
        start_at=block.start_at,
        end_at=block.end_at,
        intake_enabled=block.intake_enabled,
        close_grace_minutes=block.close_grace_minutes,
        phase=block.phase,
    )


def _summary_row(
    *,
    task: Task,
    case: Case,
    occurred_at: datetime,
    public_admin_action_status: str,
    has_visible_needs_reassignment: bool = False,
    has_visible_assignment_concern_escalated: bool = False,
    has_visible_protocol_deviation: bool = False,
    has_visible_lifecycle_issue: bool = False,
    summary_schema_version: int = 1,
) -> SecondaryWorkflowQuerySummary:
    return SecondaryWorkflowQuerySummary(
        case_id=case.id,
        role=task.role,
        task_uuid=task.id,
        public_admin_action_status=public_admin_action_status,
        has_visible_needs_reassignment=has_visible_needs_reassignment,
        has_visible_assignment_concern_escalated=has_visible_assignment_concern_escalated,
        has_visible_protocol_deviation=has_visible_protocol_deviation,
        public_lifecycle_issue_status="visible" if has_visible_lifecycle_issue else "none",
        has_visible_lifecycle_finding=has_visible_lifecycle_issue,
        has_visible_lifecycle_action=has_visible_lifecycle_issue,
        has_visible_lifecycle_issue=has_visible_lifecycle_issue,
        internal_admin_action_status=(
            "lifecycle_issue" if has_visible_lifecycle_issue else public_admin_action_status
        ),
        internal_lifecycle_issue_status="visible" if has_visible_lifecycle_issue else "none",
        has_internal_lifecycle_finding=has_visible_lifecycle_issue,
        has_internal_lifecycle_action=has_visible_lifecycle_issue,
        has_internal_lifecycle_issue=has_visible_lifecycle_issue,
        refreshed_at=occurred_at,
        summary_schema_version=summary_schema_version,
    )


def _explorer_filter_count(
    session,
    *,
    block: StudyBlock,
    admin_action: str,
    action_subqueries,
) -> int:
    statement = select(func.count(func.distinct(sql_attr(Case.id)))).where(
        sql_attr(Case.block_id) == block.id
    )
    statement = apply_case_admin_action_filter(
        statement,
        case_id_column=sql_attr(Case.id),
        admin_action=admin_action,
        action_subqueries=action_subqueries,
    )
    return int(session.exec(statement).one() or 0)


def test_block_summary_live_admin_counts_use_task_rollups_scoped_to_block(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 5, 1, 12, 0, tzinfo=UTC)
    repair_call_count = 0
    repair_helper_name = "repair_secondary_workflow_query_summary_for_task_id_statement_if_needed"
    original_repair = getattr(case_action_summary_module, repair_helper_name)

    def counting_repair(*args, **kwargs):
        nonlocal repair_call_count
        repair_call_count += 1
        return original_repair(*args, **kwargs)

    monkeypatch.setattr(
        case_action_summary_module,
        repair_helper_name,
        counting_repair,
    )

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        target_block = _block(session, label="block-admin-counts", occurred_at=occurred_at)
        other_block = _block(
            session,
            label="block-admin-counts-other",
            occurred_at=occurred_at + timedelta(days=20),
        )

        multi_action_case = _case(
            session,
            block=target_block,
            anes_a_user_id=anes_a_user_id,
            mrn="BLOCK-COUNTS-MULTI",
            occurred_at=occurred_at,
        )
        escalated_case = _case(
            session,
            block=target_block,
            anes_a_user_id=anes_a_user_id,
            mrn="BLOCK-COUNTS-ESCALATED",
            occurred_at=occurred_at,
        )
        lifecycle_case = _case(
            session,
            block=target_block,
            anes_a_user_id=anes_a_user_id,
            mrn="BLOCK-COUNTS-LIFECYCLE",
            occurred_at=occurred_at,
        )
        stale_protocol_case = _case(
            session,
            block=target_block,
            anes_a_user_id=anes_a_user_id,
            mrn="BLOCK-COUNTS-STALE-PROTOCOL",
            occurred_at=occurred_at,
        )
        case_only_protocol_case = _case(
            session,
            block=target_block,
            anes_a_user_id=anes_a_user_id,
            mrn="BLOCK-COUNTS-CASE-PROTOCOL",
            occurred_at=occurred_at,
        )
        out_of_block_case = _case(
            session,
            block=other_block,
            anes_a_user_id=anes_a_user_id,
            mrn="BLOCK-COUNTS-OTHER",
            occurred_at=occurred_at,
        )

        multi_action_task = _task(
            session,
            case=multi_action_case,
            role=StudyRole.B,
            occurred_at=occurred_at,
        )
        escalated_task = _task(
            session,
            case=escalated_case,
            role=StudyRole.C,
            occurred_at=occurred_at,
        )
        lifecycle_task = _task(
            session,
            case=lifecycle_case,
            role=StudyRole.D,
            occurred_at=occurred_at,
        )
        stale_protocol_task = _task(
            session,
            case=stale_protocol_case,
            role=StudyRole.B,
            occurred_at=occurred_at,
        )
        case_only_protocol_task = _task(
            session,
            case=case_only_protocol_case,
            role=StudyRole.C,
            occurred_at=occurred_at,
        )
        out_of_block_task = _task(
            session,
            case=out_of_block_case,
            role=StudyRole.B,
            occurred_at=occurred_at,
        )
        session.add_all(
            [
                _summary_row(
                    task=multi_action_task,
                    case=multi_action_case,
                    occurred_at=occurred_at,
                    public_admin_action_status="needs_reassignment",
                    has_visible_needs_reassignment=True,
                    has_visible_protocol_deviation=True,
                ),
                _summary_row(
                    task=escalated_task,
                    case=escalated_case,
                    occurred_at=occurred_at,
                    public_admin_action_status="assignment_concern_escalated",
                    has_visible_assignment_concern_escalated=True,
                ),
                _summary_row(
                    task=lifecycle_task,
                    case=lifecycle_case,
                    occurred_at=occurred_at,
                    public_admin_action_status="none",
                    has_visible_lifecycle_issue=True,
                ),
                _summary_row(
                    task=stale_protocol_task,
                    case=stale_protocol_case,
                    occurred_at=occurred_at,
                    public_admin_action_status="protocol_deviation",
                    has_visible_protocol_deviation=True,
                    summary_schema_version=0,
                ),
                _summary_row(
                    task=case_only_protocol_task,
                    case=case_only_protocol_case,
                    occurred_at=occurred_at,
                    public_admin_action_status="none",
                ),
                _summary_row(
                    task=out_of_block_task,
                    case=out_of_block_case,
                    occurred_at=occurred_at,
                    public_admin_action_status="needs_reassignment",
                    has_visible_needs_reassignment=True,
                ),
            ]
        )
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=case_only_protocol_case.id,
                task_id=None,
                occurred_at=occurred_at,
                payload_json={"reason": "case-only protocol parity"},
            )
        )
        session.flush()

        summary = build_block_summary(session, block=target_block)
        action_subqueries = case_action_subqueries()
        explorer_needs_reassignment = _explorer_filter_count(
            session,
            block=target_block,
            admin_action="needs_reassignment",
            action_subqueries=action_subqueries,
        )
        explorer_assignment_concern_escalated = _explorer_filter_count(
            session,
            block=target_block,
            admin_action="assignment_concern_escalated",
            action_subqueries=action_subqueries,
        )
        explorer_protocol_deviation = _explorer_filter_count(
            session,
            block=target_block,
            admin_action="protocol_deviation",
            action_subqueries=action_subqueries,
        )
        explorer_action_required = _explorer_filter_count(
            session,
            block=target_block,
            admin_action="action_required",
            action_subqueries=action_subqueries,
        )

    assert summary.live_admin_action_counts.needs_reassignment == explorer_needs_reassignment == 1
    assert (
        summary.live_admin_action_counts.assignment_concern_escalated
        == explorer_assignment_concern_escalated
        == 1
    )
    assert summary.live_admin_action_counts.protocol_deviation == explorer_protocol_deviation == 2
    assert summary.live_admin_intervention_count == explorer_action_required == 3
    assert repair_call_count == 1


def test_block_summaries_batch_live_admin_counts_for_multiple_blocks(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 6, 1, 12, 0, tzinfo=UTC)
    repair_call_count = 0
    repair_helper_name = "repair_secondary_workflow_query_summary_for_task_id_statement_if_needed"
    original_repair = getattr(case_action_summary_module, repair_helper_name)

    def counting_repair(*args, **kwargs):
        nonlocal repair_call_count
        repair_call_count += 1
        return original_repair(*args, **kwargs)

    monkeypatch.setattr(
        case_action_summary_module,
        repair_helper_name,
        counting_repair,
    )

    with app.state.session_factory() as session:
        anes_a_user_id = _user_id(session, "rater1")
        first_block = _block(session, label="batch-admin-counts-one", occurred_at=occurred_at)
        second_block = _block(
            session,
            label="batch-admin-counts-two",
            occurred_at=occurred_at + timedelta(days=20),
        )
        first_case = _case(
            session,
            block=first_block,
            anes_a_user_id=anes_a_user_id,
            mrn="BATCH-COUNTS-ONE",
            occurred_at=occurred_at,
        )
        second_case = _case(
            session,
            block=second_block,
            anes_a_user_id=anes_a_user_id,
            mrn="BATCH-COUNTS-TWO",
            occurred_at=occurred_at,
        )
        first_task = _task(
            session,
            case=first_case,
            role=StudyRole.B,
            occurred_at=occurred_at,
        )
        second_task = _task(
            session,
            case=second_case,
            role=StudyRole.C,
            occurred_at=occurred_at,
        )
        session.add_all(
            [
                _summary_row(
                    task=first_task,
                    case=first_case,
                    occurred_at=occurred_at,
                    public_admin_action_status="needs_reassignment",
                    has_visible_needs_reassignment=True,
                ),
                _summary_row(
                    task=second_task,
                    case=second_case,
                    occurred_at=occurred_at,
                    public_admin_action_status="none",
                ),
            ]
        )
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=second_case.id,
                task_id=None,
                occurred_at=occurred_at,
                payload_json={"reason": "batch case-level protocol"},
            )
        )
        session.flush()

        first_summary, second_summary = build_block_summaries(
            session,
            blocks=[first_block, second_block],
        )

    assert first_summary.live_admin_action_counts.needs_reassignment == 1
    assert first_summary.live_admin_intervention_count == 1
    assert second_summary.live_admin_action_counts.protocol_deviation == 1
    assert second_summary.live_admin_intervention_count == 1
    assert repair_call_count == 1


def test_block_summaries_batch_preview_freshness_and_versions_query_shape(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 7, 1, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        blocks = [
            _block(
                session,
                label=f"batch-summary-shape-{index}",
                occurred_at=occurred_at + timedelta(days=index * 20),
            )
            for index in range(3)
        ]
        snapshots_by_block_id: dict[UUID, BlockPreviewSnapshot] = {}
        for block in blocks:
            snapshot = BlockPreviewSnapshot(
                block_id=block.id,
                payload_json=_preview_payload(block),
                generated_at=occurred_at,
                generated_by_user_id=None,
                source_block_updated_at=occurred_at,
            )
            snapshots_by_block_id[block.id] = snapshot
            session.add(snapshot)
        session.flush()
        for block in blocks:
            snapshot = snapshots_by_block_id[block.id]
            session.add(
                BlockPlanningAcceptedVersion(
                    block_id=block.id,
                    version_number=1,
                    source_preview_snapshot_id=snapshot.id,
                    source_preview_generated_at=snapshot.generated_at,
                    source_block_updated_at=occurred_at,
                    accepted_at=occurred_at,
                    published_at=occurred_at,
                )
            )
        session.flush()

        statements: list[str] = []

        def track_statement(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(" ".join(statement.lower().split()))

        event.listen(session.bind, "before_cursor_execute", track_statement)
        try:
            summaries = build_block_summaries(
                session,
                blocks=blocks,
                include_admin_action_counts=False,
            )
        finally:
            event.remove(session.bind, "before_cursor_execute", track_statement)

    assert [summary.id for summary in summaries] == [block.id for block in blocks]
    assert [summary.accepted_version_count for summary in summaries] == [1, 1, 1]
    assert [summary.preview_generated_at for summary in summaries] == [occurred_at] * 3
    assert sum("from block_preview_snapshots" in statement for statement in statements) == 1
    assert (
        sum("from block_planning_accepted_versions" in statement for statement in statements) == 1
    )
    assert sum("group by cases.block_id" in statement for statement in statements) == 4


def test_block_summaries_batch_initializes_missing_accepted_versions(app_client) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 8, 1, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        blocks = [
            _block(
                session,
                label=f"batch-summary-init-{index}",
                occurred_at=occurred_at + timedelta(days=index * 20),
            )
            for index in range(2)
        ]
        summaries = build_block_summaries(
            session,
            blocks=blocks,
            include_admin_action_counts=False,
        )
        version_counts = {
            block_id: count
            for block_id, count in session.exec(
                select(BlockPlanningAcceptedVersion.block_id, func.count())
                .where(
                    sql_attr(BlockPlanningAcceptedVersion.block_id).in_(
                        [block.id for block in blocks]
                    )
                )
                .group_by(sql_attr(BlockPlanningAcceptedVersion.block_id))
            ).all()
        }

    assert [summary.accepted_version_count for summary in summaries] == [1, 1]
    assert version_counts == {block.id: 1 for block in blocks}


def test_admin_dashboard_reuses_deduped_focus_block_summaries(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 9, 1, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        phase_1_block = _block(session, label="dashboard-dedupe-phase-1", occurred_at=occurred_at)
        phase_1_block.phase = BlockStatus.PHASE_1_ACTIVE
        phase_2_block = _block(
            session,
            label="dashboard-dedupe-phase-2",
            occurred_at=occurred_at + timedelta(days=20),
        )
        session.add_all([phase_1_block, phase_2_block])
        session.flush()

        monkeypatch.setattr(
            dashboard_module,
            "resolve_phase_1_focus_block",
            lambda _session: phase_1_block,
        )
        monkeypatch.setattr(
            dashboard_module,
            "resolve_assignment_preview_block",
            lambda _session: phase_1_block,
        )
        monkeypatch.setattr(
            dashboard_module,
            "resolve_phase_2_focus_block",
            lambda _session: phase_2_block,
        )
        monkeypatch.setattr(
            dashboard_module,
            "build_block_readiness",
            lambda _session, *, block: SimpleNamespace(
                block=_summary_for_block(block),
                summary=SimpleNamespace(
                    preview_generated_at=None,
                    preview_is_stale=False,
                    preview_ready_count=0,
                    preview_blocked_count=0,
                ),
            ),
        )
        calls: list[tuple[UUID, ...]] = []

        def fake_build_block_summaries(_session, *, blocks, **_kwargs):
            calls.append(tuple(block.id for block in blocks))
            return [_summary_for_block(block) for block in blocks]

        monkeypatch.setattr(
            dashboard_module,
            "build_block_summaries",
            fake_build_block_summaries,
        )

        summary = dashboard_module.build_admin_dashboard(session)

    assert calls == [(phase_2_block.id,)]
    assert summary.phase_focus.current_phase_1_block is summary.phase_focus.assignment_preview_block
    assert summary.phase_focus.current_phase_1_block.id == phase_1_block.id
    assert summary.phase_focus.phase_2_focus_block.id == phase_2_block.id


def test_admin_dashboard_does_not_recompute_assignment_preview_focus_summary(
    app_client,
    monkeypatch,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2031, 10, 1, 12, 0, tzinfo=UTC)
    summary_build_counts: dict[UUID, int] = {}
    original_build_from_state = block_planner_module._build_block_summary_from_state

    def counting_build_from_state(*args, **kwargs):
        block = kwargs["block"]
        summary_build_counts[block.id] = summary_build_counts.get(block.id, 0) + 1
        return original_build_from_state(*args, **kwargs)

    monkeypatch.setattr(
        block_planner_module,
        "_build_block_summary_from_state",
        counting_build_from_state,
    )

    with app.state.session_factory() as session:
        phase_1_block = _block(
            session,
            label="dashboard-preview-summary-reuse-phase-1",
            occurred_at=occurred_at,
        )
        phase_1_block.phase = BlockStatus.PHASE_1_ACTIVE
        phase_2_block = _block(
            session,
            label="dashboard-preview-summary-reuse-phase-2",
            occurred_at=occurred_at + timedelta(days=20),
        )
        session.add_all([phase_1_block, phase_2_block])
        session.flush()

        monkeypatch.setattr(
            dashboard_module,
            "resolve_phase_1_focus_block",
            lambda _session: phase_1_block,
        )
        monkeypatch.setattr(
            dashboard_module,
            "resolve_assignment_preview_block",
            lambda _session: phase_1_block,
        )
        monkeypatch.setattr(
            dashboard_module,
            "resolve_phase_2_focus_block",
            lambda _session: phase_2_block,
        )

        summary = dashboard_module.build_admin_dashboard(session)

    assert summary_build_counts[phase_1_block.id] == 1
    assert summary_build_counts[phase_2_block.id] == 1
    assert summary.phase_focus.current_phase_1_block is summary.phase_focus.assignment_preview_block
    assert summary.phase_focus.current_phase_1_block.id == phase_1_block.id
    assert summary.phase_focus.phase_2_focus_block.id == phase_2_block.id
