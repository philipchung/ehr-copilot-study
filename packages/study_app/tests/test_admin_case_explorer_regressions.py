# ruff: noqa: F403,F405,I001

from uuid import uuid4

from study_app.models import SecondaryWorkflowQuerySummary
from sqlalchemy import event
from study_app.services.admin.case_explorer import build_admin_cases_explorer_result
from study_app.services.admin_workspace_projections import case_lifecycle_summaries_by_case_id

from .api_helpers import *


def _case_lifecycle_summary(row):
    assert "admin_action_status" not in row
    assert "needs_admin_action" not in row
    assert "admin_action_reasons" not in row
    return row["lifecycle_summary"]


def _assert_no_legacy_admin_action_fields(row):
    assert "admin_action_status" not in row
    assert "needs_admin_action" not in row
    assert "admin_action_reasons" not in row


def _post_case_role_workflow_command(
    app,
    client,
    *,
    case_id: str,
    command_type: str,
    payload: dict,
):
    task_id = _case_role_task_public_id(app, case_id=case_id, role=StudyRole.A)
    lease_identity = _acquire_task_edit_lease(client, app, task_id)
    command_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=_workflow_command_payload(
            client,
            app,
            task_id,
            command_id=f"case-explorer-{uuid4()}",
            command_type=command_type,
            expected_draft_version=payload.get("draft_version"),
            form_json=payload.get("form_json", {}),
            lease_identity=lease_identity,
            plan_text=payload.get("plan_text", ""),
            timer_snapshot=payload.get("timer_snapshot"),
        ),
    )
    assert command_response.status_code == 200, command_response.text
    assert command_response.json()["status"] == "completed"
    return command_response


def _create_case_and_complete_a_workflow(
    app,
    client,
    *,
    patient_mrn: str,
    procedure_date: str,
    procedure_name: str,
) -> str:
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn=patient_mrn,
            procedure_date=procedure_date,
            surgical_specialty="General Surgery",
            procedure_name=procedure_name,
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _post_case_role_workflow_command(
        app,
        client,
        case_id=case_id,
        command_type="ANES_A_INITIAL_PLAN_COMPLETE",
        payload={
            "draft_version": _task_draft_version_for_case_role(
                app,
                case_id=case_id,
                role=StudyRole.A,
            ),
            "form_json": {"manual_chart_review": _manual_chart_review_payload()},
            "plan_text": f"Initial plan for {procedure_name}",
        },
    )
    _post_case_role_workflow_command(
        app,
        client,
        case_id=case_id,
        command_type="ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE",
        payload={
            "draft_version": _task_draft_version_for_case_role(
                app,
                case_id=case_id,
                role=StudyRole.A,
            ),
            "form_json": _chat_ehr_payload(),
        },
    )
    return case_id


def test_preview_case_list_a_not_applicable_filter_matches_non_subset_cases(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 8, 5, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="preview-a-not-applicable-filter",
        start=block_start,
        end=block_start + timedelta(days=7) - timedelta(minutes=1),
        intake_enabled=True,
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="preview_a_not_applicable_filter_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    not_applicable_case_id = _create_case_and_complete_a_workflow(
        app,
        client,
        patient_mrn="PREVIEW-A-NA-001",
        procedure_date=(block_start + timedelta(days=1)).date().isoformat(),
        procedure_name="Preview A not applicable",
    )
    applicable_case_id = _create_case_and_complete_a_workflow(
        app,
        client,
        patient_mrn="PREVIEW-A-NA-002",
        procedure_date=(block_start + timedelta(days=2)).date().isoformat(),
        procedure_name="Preview A applicable",
    )
    with app.state.session_factory() as session:
        not_applicable_case = _case_record(session, not_applicable_case_id)
        applicable_case = _case_record(session, applicable_case_id)
        not_applicable_case.subset_selected = False
        applicable_case.subset_selected = True
        session.add(not_applicable_case)
        session.add(applicable_case)
        session.commit()

    _login(client, username="admin", password="admin-password")
    _generate_assignment_preview(client, block_id)

    response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases?a_status=not_applicable"
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 1
    assert [row["case_id"] for row in payload["items"]] == [not_applicable_case_id]
    assert {
        option["value"] for option in payload["filter_options"]["task_statuses_by_role"]["A"]
    } >= {"not_applicable"}


def test_live_case_list_rejects_bcd_not_applicable_status_filters(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    a_response = client.get("/api/admin/cases?a_status=not_applicable")
    assert a_response.status_code == 200, a_response.text
    a_task_status_options = a_response.json()["filter_options"]["task_statuses_by_role"]["A"]
    assert {option["value"] for option in a_task_status_options} >= {"not_applicable"}

    for status_param in ("b_status", "c_status", "d_status"):
        response = client.get(f"/api/admin/cases?{status_param}=not_applicable")
        assert response.status_code == 422, response.text


def test_live_case_list_a_not_applicable_filter_matches_non_subset_cases(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 8, 10, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="live-a-not-applicable-filter",
        start=block_start,
        end=block_start + timedelta(days=7) - timedelta(minutes=1),
        intake_enabled=True,
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="live_a_not_applicable_filter_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    not_applicable_case_id = _create_case_and_complete_a_workflow(
        app,
        client,
        patient_mrn="LIVE-A-NA-001",
        procedure_date=(block_start + timedelta(days=1)).date().isoformat(),
        procedure_name="Live A not applicable",
    )
    applicable_case_id = _create_case_and_complete_a_workflow(
        app,
        client,
        patient_mrn="LIVE-A-NA-002",
        procedure_date=(block_start + timedelta(days=2)).date().isoformat(),
        procedure_name="Live A applicable",
    )
    with app.state.session_factory() as session:
        not_applicable_case = _case_record(session, not_applicable_case_id)
        applicable_case = _case_record(session, applicable_case_id)
        not_applicable_case.subset_selected = False
        applicable_case.subset_selected = True
        session.add(not_applicable_case)
        session.add(applicable_case)
        session.commit()

    _login(client, username="admin", password="admin-password")
    response = client.get(f"/api/admin/cases?block_id={block_id}&a_status=not_applicable")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 1
    assert [row["case_id"] for row in payload["items"]] == [not_applicable_case_id]
    assert {
        option["value"] for option in payload["filter_options"]["task_statuses_by_role"]["A"]
    } >= {"not_applicable"}


def test_live_case_list_filters_by_anes_a_current_evaluator(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 8, 12, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="live-a-assignee-filter",
        start=block_start,
        end=block_start + timedelta(days=7) - timedelta(minutes=1),
        intake_enabled=True,
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="live_a_assignee_filter_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    rater_one_case_id = _create_case_and_complete_a_workflow(
        app,
        client,
        patient_mrn="LIVE-A-ASSIGNEE-001",
        procedure_date=(block_start + timedelta(days=1)).date().isoformat(),
        procedure_name="Live A assignee one",
    )
    _login(client, username="rater2", password="rater2-password")
    rater_two_case_id = _create_case_and_complete_a_workflow(
        app,
        client,
        patient_mrn="LIVE-A-ASSIGNEE-002",
        procedure_date=(block_start + timedelta(days=2)).date().isoformat(),
        procedure_name="Live A assignee two",
    )

    rater_one_user_id = _user_id_for_username(app, "rater1")
    with app.state.session_factory() as session:
        rater_two_task = session.exec(
            select(Task).where(
                sql_attr(Task.case_id) == _case_uuid(session, rater_two_case_id),
                sql_attr(Task.role) == StudyRole.A,
            )
        ).one()
        rater_two_task.assignee_user_id = None
        session.add(rater_two_task)
        session.commit()

    _login(client, username="admin", password="admin-password")
    assigned_response = client.get(
        f"/api/admin/cases?block_id={block_id}&a_assignee={rater_one_user_id}"
    )

    assert assigned_response.status_code == 200, assigned_response.text
    assigned_payload = assigned_response.json()
    assert assigned_payload["total"] == 1
    assert [row["case_id"] for row in assigned_payload["items"]] == [rater_one_case_id]
    assert {
        option["value"] for option in assigned_payload["filter_options"]["assignees_by_role"]["A"]
    } >= {str(rater_one_user_id)}

    unassigned_response = client.get(f"/api/admin/cases?block_id={block_id}&a_assignee=unassigned")

    assert unassigned_response.status_code == 200, unassigned_response.text
    unassigned_payload = unassigned_response.json()
    assert unassigned_payload["total"] == 1
    assert [row["case_id"] for row in unassigned_payload["items"]] == [rater_two_case_id]


def test_case_only_protocol_deviation_is_case_level_admin_action(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 8, 9, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="case-only-protocol-deviation",
        start=block_start,
        end=block_start + timedelta(days=7) - timedelta(minutes=1),
        intake_enabled=True,
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="case_only_protocol_deviation_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    clean_case_id = _create_case_and_complete_a_workflow(
        app,
        client,
        patient_mrn="CASE-PROTOCOL-CLEAN",
        procedure_date=(block_start + timedelta(days=1)).date().isoformat(),
        procedure_name="Case protocol clean",
    )
    deviated_case_id = _create_case_and_complete_a_workflow(
        app,
        client,
        patient_mrn="CASE-PROTOCOL-DEVIATED",
        procedure_date=(block_start + timedelta(days=2)).date().isoformat(),
        procedure_name="Case protocol deviated",
    )
    with app.state.session_factory() as session:
        deviated_case_uuid = _case_uuid(session, deviated_case_id)
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=deviated_case_uuid,
                task_id=None,
                block_id=block_id,
                occurred_at=block_start + timedelta(hours=2),
                payload_json={"reason": "case-only protocol deviation"},
            )
        )
        session.commit()

    _login(client, username="admin", password="admin-password")
    protocol_response = client.get(
        f"/api/admin/cases?page=1&page_size=50&block_id={block_id}&admin_action=protocol_deviation"
    )
    assert protocol_response.status_code == 200, protocol_response.text
    payload = protocol_response.json()
    assert payload["total"] == 1
    row = payload["items"][0]
    assert row["case_id"] == deviated_case_id
    lifecycle_summary = _case_lifecycle_summary(row)
    assert lifecycle_summary["public_action_status"] == "protocol_deviation"
    assert lifecycle_summary["public_action_bucket"] == "action_required"
    assert lifecycle_summary["visible_reasons"] == ["Case: Protocol deviation"]
    assert lifecycle_summary["finding_summary"] == {
        "status": "action_required",
        "primary_code": "protocol_deviation_recorded",
        "categories": ["protocol"],
    }
    assert lifecycle_summary["has_visible_protocol_deviation"] is True

    no_action_response = client.get(
        f"/api/admin/cases?page=1&page_size=50&block_id={block_id}&admin_action=no_action"
    )
    assert no_action_response.status_code == 200, no_action_response.text
    assert {row["case_id"] for row in no_action_response.json()["items"]} == {clean_case_id}


def test_case_explorer_admin_action_rows_use_public_secondary_summary(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 8, 10, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="case-row-summary-admin-actions",
        start=block_start,
        end=block_start + timedelta(days=7) - timedelta(minutes=1),
        intake_enabled=True,
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="case_row_summary_admin_actions_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    raw_reassignment_case_id = _create_case_and_complete_a_workflow(
        app,
        client,
        patient_mrn="CASE-ROW-RAW-REASSIGN",
        procedure_date=(block_start + timedelta(days=1)).date().isoformat(),
        procedure_name="Raw task reassignment",
    )
    summary_reassignment_case_id = _create_case_and_complete_a_workflow(
        app,
        client,
        patient_mrn="CASE-ROW-SUMMARY-REASSIGN",
        procedure_date=(block_start + timedelta(days=2)).date().isoformat(),
        procedure_name="Summary reassignment",
    )
    summary_protocol_case_id = _create_case_and_complete_a_workflow(
        app,
        client,
        patient_mrn="CASE-ROW-SUMMARY-PROTOCOL",
        procedure_date=(block_start + timedelta(days=3)).date().isoformat(),
        procedure_name="Summary protocol",
    )
    lifecycle_case_id = _create_case_and_complete_a_workflow(
        app,
        client,
        patient_mrn="CASE-ROW-LIFECYCLE",
        procedure_date=(block_start + timedelta(days=4)).date().isoformat(),
        procedure_name="Lifecycle public none",
    )
    primary_protocol_case_id = _create_case_and_complete_a_workflow(
        app,
        client,
        patient_mrn="CASE-ROW-PRIMARY-PROTOCOL",
        procedure_date=(block_start + timedelta(days=5)).date().isoformat(),
        procedure_name="Primary protocol",
    )

    with app.state.session_factory() as session:
        reviewer_user_id = session.exec(select(User.id).where(User.username == "rater2")).one()
        raw_case = _case_record(session, raw_reassignment_case_id)
        raw_task = Task(
            case_id=raw_case.id,
            role=StudyRole.B,
            assignee_user_id=None,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            created_at=block_start,
            updated_at=block_start,
        )
        session.add(raw_task)
        session.flush()
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=raw_case.id,
                task_id=raw_task.id,
                block_id=block_id,
                occurred_at=block_start,
                payload_json={"reason": "raw task-level event ignored by row display"},
            )
        )
        primary_protocol_case = _case_record(session, primary_protocol_case_id)
        primary_protocol_task = _anes_task(session, primary_protocol_case_id, StudyRole.A)
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=primary_protocol_case.id,
                task_id=primary_protocol_task.id,
                block_id=block_id,
                occurred_at=block_start,
                payload_json={"reason": "primary task-level protocol"},
            )
        )
        summary_case = _case_record(session, summary_reassignment_case_id)
        summary_task = Task(
            case_id=summary_case.id,
            role=StudyRole.B,
            assignee_user_id=reviewer_user_id,
            status=TaskStatus.TASK_ASSIGNED,
            created_at=block_start,
            updated_at=block_start,
        )
        session.add(summary_task)
        summary_protocol_case = _case_record(session, summary_protocol_case_id)
        summary_protocol_task = Task(
            case_id=summary_protocol_case.id,
            role=StudyRole.C,
            assignee_user_id=reviewer_user_id,
            status=TaskStatus.TASK_ASSIGNED,
            created_at=block_start,
            updated_at=block_start,
        )
        session.add(summary_protocol_task)
        lifecycle_case = _case_record(session, lifecycle_case_id)
        lifecycle_task = Task(
            case_id=lifecycle_case.id,
            role=StudyRole.B,
            assignee_user_id=reviewer_user_id,
            status=TaskStatus.TASK_ASSIGNED,
            created_at=block_start,
            updated_at=block_start,
        )
        session.add(lifecycle_task)
        session.flush()
        session.add(
            SecondaryWorkflowQuerySummary(
                case_id=summary_case.id,
                role=StudyRole.B,
                task_uuid=summary_task.id,
                public_admin_action_status="needs_reassignment",
                has_visible_needs_reassignment=True,
                has_visible_lifecycle_action=True,
                internal_admin_action_status="needs_reassignment",
                has_internal_needs_reassignment=True,
                has_internal_lifecycle_action=True,
                visible_admin_action_sort_priority=1,
                refreshed_at=block_start,
            )
        )
        session.add(
            SecondaryWorkflowQuerySummary(
                case_id=summary_protocol_case.id,
                role=StudyRole.C,
                task_uuid=summary_protocol_task.id,
                public_admin_action_status="protocol_deviation",
                has_visible_protocol_deviation=True,
                has_visible_lifecycle_action=True,
                internal_admin_action_status="protocol_deviation",
                has_internal_protocol_deviation=True,
                has_internal_lifecycle_action=True,
                visible_admin_action_sort_priority=3,
                refreshed_at=block_start,
            )
        )
        session.add(
            SecondaryWorkflowQuerySummary(
                case_id=lifecycle_case.id,
                role=StudyRole.B,
                task_uuid=lifecycle_task.id,
                public_admin_action_status="none",
                public_lifecycle_issue_status="visible",
                has_visible_lifecycle_finding=True,
                has_visible_lifecycle_action=True,
                has_visible_lifecycle_issue=True,
                internal_admin_action_status="lifecycle_issue",
                internal_lifecycle_issue_status="visible",
                has_internal_lifecycle_finding=True,
                has_internal_lifecycle_action=True,
                has_internal_lifecycle_issue=True,
                visible_admin_action_sort_priority=0,
                refreshed_at=block_start,
            )
        )
        session.commit()

    with app.state.session_factory() as session:
        summary_reassignment_case_uuid = _case_uuid(session, summary_reassignment_case_id)
        explorer_result = build_admin_cases_explorer_result(
            session,
            page=1,
            page_size=50,
            block_id=block_id,
        )
        explorer = explorer_result.response
        for row in explorer.items:
            _assert_no_legacy_admin_action_fields(row.model_dump())
        statements: list[str] = []

        def track_statement(_conn, _cursor, statement, _parameters, _context, _executemany):
            statements.append(" ".join(statement.lower().split()))

        event.listen(session.bind, "before_cursor_execute", track_statement)
        try:
            lifecycle_summaries = case_lifecycle_summaries_by_case_id(
                explorer.items,
                summaries_by_case_role=explorer_result.summaries_by_case_role,
                case_level_protocol_case_ids=explorer_result.case_level_protocol_case_ids,
            )
        finally:
            event.remove(session.bind, "before_cursor_execute", track_statement)

    assert lifecycle_summaries[summary_reassignment_case_uuid].public_action_status == (
        "needs_reassignment"
    )
    assert statements == []

    _login(client, username="admin", password="admin-password")
    response = client.get(f"/api/admin/cases?page=1&page_size=50&block_id={block_id}")

    assert response.status_code == 200, response.text
    rows = {row["case_id"]: row for row in response.json()["items"]}
    raw_lifecycle_summary = _case_lifecycle_summary(rows[raw_reassignment_case_id])
    assert raw_lifecycle_summary["public_action_status"] == "multiple"
    assert raw_lifecycle_summary["public_action_bucket"] == "multiple"
    assert raw_lifecycle_summary["visible_reasons"] == [
        "Anes-B: Needs Assignment",
        "Anes-B: Protocol deviation",
    ]
    summary_reassignment_lifecycle = _case_lifecycle_summary(rows[summary_reassignment_case_id])
    assert summary_reassignment_lifecycle["public_action_status"] == "needs_reassignment"
    assert summary_reassignment_lifecycle["public_action_bucket"] == "action_required"
    assert summary_reassignment_lifecycle["visible_reasons"] == ["Anes-B: Needs Assignment"]
    summary_protocol_lifecycle = _case_lifecycle_summary(rows[summary_protocol_case_id])
    assert summary_protocol_lifecycle["public_action_status"] == "protocol_deviation"
    assert summary_protocol_lifecycle["public_action_bucket"] == "action_required"
    assert summary_protocol_lifecycle["visible_reasons"] == ["Anes-C: Protocol deviation"]
    lifecycle_summary = _case_lifecycle_summary(rows[lifecycle_case_id])
    assert lifecycle_summary["public_action_status"] == "none"
    assert lifecycle_summary["public_action_bucket"] == "no_action"
    assert lifecycle_summary["visible_reasons"] == []
    assert lifecycle_summary["has_visible_lifecycle_issue"] is True
    assert lifecycle_summary["public_lifecycle_issue_status"] == "visible"
    primary_protocol_lifecycle = _case_lifecycle_summary(rows[primary_protocol_case_id])
    assert primary_protocol_lifecycle["public_action_status"] == "none"
    assert primary_protocol_lifecycle["public_action_bucket"] == "no_action"
    assert primary_protocol_lifecycle["visible_reasons"] == []

    protocol_response = client.get(
        f"/api/admin/cases?page=1&page_size=50&block_id={block_id}&admin_action=protocol_deviation"
    )
    assert protocol_response.status_code == 200, protocol_response.text
    assert {row["case_id"] for row in protocol_response.json()["items"]} == {
        raw_reassignment_case_id,
        summary_protocol_case_id,
    }


def test_case_explorer_rejects_lifecycle_issue_filter_until_query_projection_migration(
    app_client,
) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    response = client.get("/api/admin/cases?admin_action=lifecycle_issue")

    assert response.status_code == 422, response.text


def test_case_explorer_adds_stable_identity_tie_breaker_for_db_sorts(app_client) -> None:
    _app, client, _settings = app_client
    block_start = datetime(2030, 8, 12, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="case-sort-stable-ties",
        start=block_start,
        end=block_start + timedelta(days=7) - timedelta(minutes=1),
        intake_enabled=True,
    )
    _anchor_clock_within_block(client, start=block_start, reason="case_sort_stable_ties_anchor")

    _login(client, username="rater1", password="rater-password")
    created_case_ids: list[str] = []
    for index in range(4):
        response = client.post(
            "/api/cases",
            json=_case_create_payload(
                patient_mrn=f"CASE-SORT-TIES-{index}",
                procedure_date=(block_start + timedelta(days=1)).date().isoformat(),
                surgical_specialty="General Surgery",
                procedure_name=f"Stable sort tie {index}",
            ),
        )
        assert response.status_code == 201, response.text
        created_case_ids.append(response.json()["id"])

    _login(client, username="admin", password="admin-password")
    response = client.get(
        f"/api/admin/cases?page=1&page_size=50&block_id={block_id}"
        "&sort_key=surgical_specialty&sort_direction=asc"
    )

    assert response.status_code == 200, response.text
    rows = [row for row in response.json()["items"] if row["case_id"] in set(created_case_ids)]
    row_uuids = [row["case_uuid"] for row in rows]
    assert row_uuids == sorted(row_uuids)
