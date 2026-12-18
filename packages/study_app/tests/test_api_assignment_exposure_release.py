# ruff: noqa: F403,F405,I001

from uuid import uuid4

from sqlalchemy import event

from .api_helpers import *
from study_app.models import (
    AssignmentQueueItem,
    AssignmentQueueReason,
    AssignmentQueueStatus,
    BlockPlanningAcceptedVersion,
    ReviewerAssignmentConcernEvent,
    SecondaryWorkflowQuerySummary,
    TaskAssignmentRestriction,
    TaskRestrictionReasonCode,
    TaskRestrictionSource,
    TaskRestrictionStatus,
)
from study_app.services.assignment_exposure import (
    _create_or_replace_assignment_concern,
    patient_care_exposure_excluded_user_ids,
)
from study_app.services.task_restrictions import create_task_restriction


def _release_preview_target_for_task(session, task) -> dict[str, str]:
    # Identity-only target for preview requests; execution must use preview-returned commands.
    role = task.role.value if isinstance(task.role, StudyRole) else str(task.role)
    assert task.current_assignment_decision_id is not None
    assert task.current_work_artifact_id is not None
    assert task.assignee_user_id is not None
    return {
        "task_id": _task_public_id_for(session, task),
        "task_uuid": str(task.id),
        "role": role,
        "assignment_decision_id": str(task.current_assignment_decision_id),
        "task_work_artifact_id": str(task.current_work_artifact_id),
        "assignee_user_id": str(task.assignee_user_id),
    }


def _release_command_target_for_preview(client, *, task_id: str, target: dict[str, str]):
    preview_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release/preview",
        json={"target": target},
    )
    assert preview_response.status_code == 200, preview_response.text
    return preview_response.json()["preview"]["command_target"]


def _bulk_release_command_targets_for_preview(client, *, targets: list[dict[str, str]]):
    preview_response = client.post(
        "/api/admin/task-workspace/live/tasks/release/preview",
        json={"targets": targets},
    )
    assert preview_response.status_code == 200, preview_response.text
    return preview_response.json()["preview"]["command_targets"]


def _complete_anes_a_setup(
    client,
    app,
    *,
    case_id: str,
    plan_text: str = "Initial anesthetic plan",
) -> None:
    _post_anes_a_initial_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        plan_text=plan_text,
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )


def _start_task_activity(
    client,
    app,
    task_id: str,
    *,
    raw_elapsed_seconds: int = 5,
    system_active_seconds: int = 5,
    metadata_source: str = "assignment-concern-test",
) -> None:
    start_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "event_type": "TASK_STARTED",
                "raw_elapsed_seconds": raw_elapsed_seconds,
                "system_active_seconds": system_active_seconds,
                "metadata": {"source": metadata_source},
            },
        ),
    )
    assert start_response.status_code == 200, start_response.text


_api_prepare_started_b_task = _prepare_started_b_task


def _prepare_started_b_task(
    app,
    client,
    *,
    block_slug: str,
    patient_mrn: str,
    procedure_name: str,
    block_start: datetime | None = None,
) -> tuple[UUID, str, str, str]:
    block_id, case_id, task_id, reviewer_username = _api_prepare_started_b_task(
        app,
        client,
        block_slug=block_slug,
        patient_mrn=patient_mrn,
        procedure_name=procedure_name,
        block_start=block_start,
    )
    _start_task_activity(client, app, task_id)
    return block_id, case_id, task_id, reviewer_username


def test_participant_addition_releases_unstarted_secondary_task(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-participant-release",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="block_participant_release_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PARTICIPANT-RELEASE",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Release on participant add",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _complete_anes_a_setup(client, app, case_id=case_id)

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    with app.state.session_factory() as session:
        b_task = _anes_task(session, case_id, StudyRole.B)
        assert b_task.assignee_user_id is not None
        assigned_user_id = b_task.assignee_user_id

    add_participant_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(assigned_user_id)},
    )
    assert add_participant_response.status_code == 200, add_participant_response.text
    assert add_participant_response.json()["assignment_plan"] is None

    with app.state.session_factory() as session:
        refreshed_b_task = session.get(Task, b_task.id)
        active_assignment = session.exec(
            select(AssignmentDecision).where(
                AssignmentDecision.case_id == _case_uuid(session, case_id),
                AssignmentDecision.role == StudyRole.B,
            )
        ).all()
        assignment_concern_notifications = session.exec(
            select(AdminNotification).where(AdminNotification.category == "assignment_concern")
        ).all()

    assert refreshed_b_task is not None
    assert refreshed_b_task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert refreshed_b_task.assignee_user_id is None
    assert any(assignment.released_at is not None for assignment in active_assignment)
    assert assignment_concern_notifications
    assert all(
        (notification.action_path or "").startswith("/admin/cases?")
        and "view=task" in (notification.action_path or "")
        and "mode=live" in (notification.action_path or "")
        for notification in assignment_concern_notifications
    )


def _preview_task_row(
    assignment_plan: dict[str, object],
    *,
    case_id: str,
    task_key: str,
) -> dict[str, object]:
    return next(
        row
        for row in assignment_plan["task_rows"]
        if row["case_id"] == case_id and row["task_key"] == task_key
    )


def _candidate_user_ids(row: dict[str, object]) -> set[str]:
    return {candidate["user_id"] for candidate in row["candidate_users"]}


def _create_completed_anes_a_case(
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
            **{
                "patient_mrn": patient_mrn,
                "procedure_date": procedure_date,
                "surgical_specialty": "General Surgery",
                "procedure_name": procedure_name,
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]
    _complete_anes_a_setup(
        client,
        app,
        case_id=case_id,
        plan_text=f"Initial plan for {procedure_name}",
    )
    return case_id


def _set_draft_planned_assignments(
    app,
    *,
    block_id,
    assignments_by_case_id: dict[str, dict[str, str | None]],
) -> None:
    with app.state.session_factory() as session:
        draft = session.exec(
            select(BlockPlanningDraft).where(BlockPlanningDraft.block_id == block_id)
        ).one()
        planned_assignments = {
            case_uuid: dict(task_map)
            for case_uuid, task_map in (draft.planned_assignments_json or {}).items()
        }
        for case_id, task_assignments in assignments_by_case_id.items():
            case_uuid = str(_case_uuid(session, case_id))
            planned_case_assignments = dict(planned_assignments.get(case_uuid, {}))
            planned_case_assignments.update(task_assignments)
            planned_assignments[case_uuid] = planned_case_assignments
        draft.planned_assignments_json = planned_assignments
        draft.updated_at = study_now(session)
        session.add(draft)
        session.commit()


def test_publish_unchanged_saved_plan_marks_selected_version_live(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 4, 1, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-unchanged-plan-live",
        start=block_start,
        end=block_start + timedelta(days=7) - timedelta(minutes=1),
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="unchanged_plan_live_anchor",
    )
    _login(client, username="rater1", password="rater-password")
    _create_completed_anes_a_case(
        app,
        client,
        patient_mrn="UNCHANGED-LIVE-001",
        procedure_date=(block_start + timedelta(days=1)).date().isoformat(),
        procedure_name="Unchanged saved plan goes live",
    )

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)
    unchanged_preview = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    unchanged_save = _save_assignment_preview_version(client, block_id, unchanged_preview)
    unchanged_plan = _assignment_plan_payload(unchanged_save)
    accepted_version_id = unchanged_plan["selected_accepted_version"]["id"]
    assert unchanged_plan["selected_accepted_version"]["published_at"] is None

    publish_response = _publish_assignment_preview_version(
        client,
        block_id,
        accepted_version_id=accepted_version_id,
    )
    payload = publish_response.json()

    assert payload["publish"]["published_count"] == 0
    assert payload["publish"]["live_version_id"] == accepted_version_id
    assert payload["assignment_plan"]["live_version"]["id"] == accepted_version_id
    assert payload["assignment_plan"]["selected_accepted_version"]["is_live"] is True

    with app.state.session_factory() as session:
        accepted_version = session.get(
            BlockPlanningAcceptedVersion,
            UUID(accepted_version_id),
        )
    assert accepted_version is not None
    assert accepted_version.published_at is not None


def test_preview_case_list_bcd_filters_do_not_advertise_live_only_values(
    app_client,
) -> None:
    app, client, _settings = app_client
    source_block_start = datetime(2030, 5, 1, 0, 0, tzinfo=UTC)
    target_block_start = datetime(2030, 5, 8, 0, 0, tzinfo=UTC)
    source_block_id = _create_block(
        client,
        block_id="block-preview-filter-planned-source",
        start=source_block_start,
        end=source_block_start + timedelta(days=7) - timedelta(minutes=1),
    )
    target_block_id = _create_block(
        client,
        block_id="block-preview-filter-planned-target",
        start=target_block_start,
        end=target_block_start + timedelta(days=7) - timedelta(minutes=1),
    )
    _anchor_clock_within_block(
        client,
        start=source_block_start,
        reason="preview_filter_planned_source_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_id = _create_completed_anes_a_case(
        app,
        client,
        patient_mrn="PREVIEW-FILTER-PLANNED",
        procedure_date=(source_block_start + timedelta(days=1)).date().isoformat(),
        procedure_name="Preview planned filter",
    )
    live_assignees_by_role = {
        StudyRole.B: _user_id_for_username(app, "rater2"),
        StudyRole.C: _user_id_for_username(app, "rater3"),
        StudyRole.D: _user_id_for_username(app, "rater4"),
    }
    live_statuses_by_role = {
        StudyRole.B: TaskStatus.TASK_IN_PROGRESS,
        StudyRole.C: TaskStatus.TASK_OVERDUE_WARNING,
        StudyRole.D: TaskStatus.TASK_NEEDS_REASSIGNMENT,
    }
    planned_assignees_by_task_key = {
        "anes_b_evaluation": str(_user_id_for_username(app, "rater4")),
        "anes_c_evaluation": str(_user_id_for_username(app, "rater1")),
        "anes_d_evaluation": str(_user_id_for_username(app, "rater2")),
    }
    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        assert case.block_id == source_block_id
        for role, live_assignee_user_id in live_assignees_by_role.items():
            task = Task(
                case_id=case.id,
                role=role,
                assignee_user_id=live_assignee_user_id,
                status=live_statuses_by_role[role],
                created_at=source_block_start + timedelta(days=1, hours=18),
                updated_at=source_block_start + timedelta(days=1, hours=18),
                due_at=target_block_start + timedelta(days=1, hours=18),
            )
            session.add(task)
            session.flush()
            _ensure_current_assignment_artifact_for_task(
                session,
                task=task,
                decided_at=source_block_start + timedelta(days=1, hours=18),
            )
        session.commit()

    _anchor_clock_within_block(
        client,
        start=target_block_start,
        reason="preview_filter_planned_target_anchor",
    )
    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        case.subset_selected = True
        session.add(case)
        session.commit()
    _login(client, username="admin", password="admin-password")
    _generate_assignment_preview(client, target_block_id)
    _set_draft_planned_assignments(
        app,
        block_id=target_block_id,
        assignments_by_case_id={
            case_id: planned_assignees_by_task_key,
        },
    )

    planned_filter_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{target_block_id}/cases"
        f"?b_assignee={planned_assignees_by_task_key['anes_b_evaluation']}"
    )
    assert planned_filter_response.status_code == 200, planned_filter_response.text
    planned_filter_payload = planned_filter_response.json()
    assert planned_filter_payload["total"] == 1
    assert [item["case_id"] for item in planned_filter_payload["items"]] == [case_id]
    planned_b_assignee_values = {
        option["value"]
        for option in planned_filter_payload["filter_options"]["assignees_by_role"]["B"]
    }
    assert planned_assignees_by_task_key["anes_b_evaluation"] in planned_b_assignee_values
    planned_b_status_values = {
        option["value"]
        for option in planned_filter_payload["filter_options"]["task_statuses_by_role"]["B"]
    }
    assert "task_assigned" in planned_b_status_values
    task_key_by_role = {
        "B": "anes_b_evaluation",
        "C": "anes_c_evaluation",
        "D": "anes_d_evaluation",
    }
    for role in ("B", "C", "D"):
        planned_assignee_values = {
            option["value"]
            for option in planned_filter_payload["filter_options"]["assignees_by_role"][role]
        }
        assert planned_assignees_by_task_key[task_key_by_role[role]] in planned_assignee_values
        assert str(live_assignees_by_role[StudyRole(role)]) not in planned_assignee_values
        planned_status_values = {
            option["value"]
            for option in planned_filter_payload["filter_options"]["task_statuses_by_role"][role]
        }
        assert "task_assigned" in planned_status_values
        assert live_statuses_by_role[StudyRole(role)].value not in planned_status_values

    live_filter_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{target_block_id}/cases"
        f"?b_assignee={live_assignees_by_role[StudyRole.B]}"
    )
    assert live_filter_response.status_code == 200, live_filter_response.text
    assert live_filter_response.json()["total"] == 0

    live_case_list_response = client.get(f"/api/admin/cases?case_id={case_id}")
    assert live_case_list_response.status_code == 200, live_case_list_response.text
    live_filter_options = live_case_list_response.json()["filter_options"]
    for role in ("B", "C", "D"):
        assert str(live_assignees_by_role[StudyRole(role)]) in {
            option["value"] for option in live_filter_options["assignees_by_role"][role]
        }
        assert live_statuses_by_role[StudyRole(role)].value in {
            option["value"] for option in live_filter_options["task_statuses_by_role"][role]
        }


def test_preview_case_list_filter_options_exclude_cases_outside_preview_source(
    app_client,
) -> None:
    app, client, _settings = app_client
    target_block_start = datetime(2030, 6, 5, 0, 0, tzinfo=UTC)
    outside_block_start = datetime(2030, 6, 12, 0, 0, tzinfo=UTC)
    target_block_id = _create_block(
        client,
        block_id="block-preview-filter-options-target",
        start=target_block_start,
        end=target_block_start + timedelta(days=7) - timedelta(minutes=1),
    )
    _create_block(
        client,
        block_id="block-preview-filter-options-outside",
        start=outside_block_start,
        end=outside_block_start + timedelta(days=7) - timedelta(minutes=1),
    )

    _anchor_clock_within_block(
        client,
        start=target_block_start,
        reason="preview_filter_options_target_anchor",
    )
    _login(client, username="rater1", password="rater-password")
    target_case_id = _create_completed_anes_a_case(
        app,
        client,
        patient_mrn="PREVIEW-FILTER-OPTIONS-TARGET",
        procedure_date=(target_block_start + timedelta(days=1)).date().isoformat(),
        procedure_name="Preview filter options target",
    )

    _anchor_clock_within_block(
        client,
        start=outside_block_start,
        reason="preview_filter_options_outside_anchor",
    )
    _login(client, username="rater1", password="rater-password")
    outside_case_id = _create_completed_anes_a_case(
        app,
        client,
        patient_mrn="PREVIEW-FILTER-OPTIONS-OUTSIDE",
        procedure_date=(outside_block_start + timedelta(days=1)).date().isoformat(),
        procedure_name="Preview filter options outside",
    )

    with app.state.session_factory() as session:
        target_case = _case_record(session, target_case_id)
        target_case.subset_selected = True
        outside_case = _case_record(session, outside_case_id)
        outside_case.surgical_specialty = "Neurosurgery"
        outside_case.status = CaseStatus.CASE_VOID
        outside_case.subset_selected = False
        session.add(target_case)
        session.add(outside_case)
        session.commit()

    _anchor_clock_within_block(
        client,
        start=target_block_start,
        reason="preview_filter_options_return_to_target_anchor",
    )
    _login(client, username="admin", password="admin-password")
    _generate_assignment_preview(client, target_block_id)

    preview_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{target_block_id}/cases"
    )
    assert preview_response.status_code == 200, preview_response.text
    preview_payload = preview_response.json()
    assert preview_payload["total"] == 1
    assert [item["case_id"] for item in preview_payload["items"]] == [target_case_id]
    preview_filter_options = preview_payload["filter_options"]
    assert "Neurosurgery" not in {
        option["value"] for option in preview_filter_options["specialties"]
    }
    assert "case_void" not in {
        option["value"] for option in preview_filter_options["case_statuses"]
    }
    assert "not_applicable" not in {
        option["value"] for option in preview_filter_options["task_statuses_by_role"]["A"]
    }

    live_case_list_response = client.get("/api/admin/cases")
    assert live_case_list_response.status_code == 200, live_case_list_response.text
    live_filter_options = live_case_list_response.json()["filter_options"]
    assert "Neurosurgery" in {option["value"] for option in live_filter_options["specialties"]}
    assert "case_void" in {option["value"] for option in live_filter_options["case_statuses"]}


def test_preview_case_list_role_sort_uses_planned_rows_before_pagination(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 5, 15, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-preview-planned-sort-pagination",
        start=block_start,
        end=block_start + timedelta(days=7) - timedelta(minutes=1),
        intake_enabled=True,
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="preview_planned_sort_pagination_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_ids = [
        _create_completed_anes_a_case(
            app,
            client,
            patient_mrn=f"PREVIEW-SORT-PAGE-{index}",
            procedure_date=(block_start + timedelta(days=index)).date().isoformat(),
            procedure_name=f"Preview planned sort {index}",
        )
        for index in (1, 2, 3)
    ]
    with app.state.session_factory() as session:
        sorted_raters = sorted(
            session.exec(
                select(User).where(sql_attr(User.username).in_(["rater2", "rater3", "rater4"]))
            ).all(),
            key=lambda user: (user.display_name or user.username).casefold(),
        )
    lowest, middle, highest = sorted_raters

    _login(client, username="admin", password="admin-password")
    _generate_assignment_preview(client, block_id)
    _set_draft_planned_assignments(
        app,
        block_id=block_id,
        assignments_by_case_id={
            case_ids[0]: {"anes_b_evaluation": str(highest.id)},
            case_ids[1]: {"anes_b_evaluation": str(lowest.id)},
            case_ids[2]: {"anes_b_evaluation": str(middle.id)},
        },
    )

    statements: list[str] = []

    def track_statement(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(" ".join(statement.lower().split()))

    event.listen(app.state.engine, "before_cursor_execute", track_statement)
    try:
        sort_response = client.get(
            f"/api/admin/task-workspace/preview/blocks/{block_id}/cases"
            "?sort_key=anes_b_eval&sort_direction=asc&page=1&page_size=2"
        )
    finally:
        event.remove(app.state.engine, "before_cursor_execute", track_statement)
    assert sort_response.status_code == 200, sort_response.text
    sort_payload = sort_response.json()
    assert sort_payload["total"] == 3
    assert [item["case_id"] for item in sort_payload["items"]] == [
        case_ids[1],
        case_ids[2],
    ]
    draft_rank_page_statements = [
        statement
        for statement in statements
        if "draft_role_sort_rank" in statement or "union all" in statement
    ]
    assert any("order by" in statement for statement in draft_rank_page_statements)
    assert any("limit" in statement for statement in draft_rank_page_statements)
    assert any("offset" in statement for statement in draft_rank_page_statements)


def test_preview_case_list_desc_role_sort_handles_prefix_assignee_names(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 5, 22, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-preview-planned-sort-prefixes",
        start=block_start,
        end=block_start + timedelta(days=7) - timedelta(minutes=1),
        intake_enabled=True,
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="preview_planned_sort_prefix_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_ids = [
        _create_completed_anes_a_case(
            app,
            client,
            patient_mrn=f"PREVIEW-SORT-PREFIX-{index}",
            procedure_date=(block_start + timedelta(days=index)).date().isoformat(),
            procedure_name=f"Preview planned prefix sort {index}",
        )
        for index in (1, 2, 3)
    ]
    with app.state.session_factory() as session:
        rater2 = session.exec(select(User).where(User.username == "rater2")).one()
        rater3 = session.exec(select(User).where(User.username == "rater3")).one()
        rater4 = session.exec(select(User).where(User.username == "rater4")).one()
        rater2.display_name = "Ann"
        rater3.display_name = "Anna"
        rater4.display_name = "Anne"
        session.add(rater2)
        session.add(rater3)
        session.add(rater4)
        session.commit()

    _login(client, username="admin", password="admin-password")
    _generate_assignment_preview(client, block_id)
    _set_draft_planned_assignments(
        app,
        block_id=block_id,
        assignments_by_case_id={
            case_ids[0]: {"anes_b_evaluation": str(_user_id_for_username(app, "rater2"))},
            case_ids[1]: {"anes_b_evaluation": str(_user_id_for_username(app, "rater3"))},
            case_ids[2]: {"anes_b_evaluation": str(_user_id_for_username(app, "rater4"))},
        },
    )

    sort_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases"
        "?sort_key=anes_b_eval&sort_direction=desc&page=1&page_size=3"
    )
    assert sort_response.status_code == 200, sort_response.text
    assert [item["case_id"] for item in sort_response.json()["items"]] == [
        case_ids[2],
        case_ids[1],
        case_ids[0],
    ]


def test_preview_case_list_unassigned_assignee_filter_excludes_not_applicable_rows(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 5, 29, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-preview-unassigned-excludes-na",
        start=block_start,
        end=block_start + timedelta(days=7) - timedelta(minutes=1),
        intake_enabled=True,
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="preview_unassigned_excludes_not_applicable_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_id = _create_completed_anes_a_case(
        app,
        client,
        patient_mrn="PREVIEW-UNASSIGNED-EXCLUDES-NA",
        procedure_date=(block_start + timedelta(days=1)).date().isoformat(),
        procedure_name="Preview unassigned excludes not applicable",
    )
    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        case.subset_selected = False
        session.add(case)
        session.commit()

    _login(client, username="admin", password="admin-password")
    _generate_assignment_preview(client, block_id)

    not_applicable_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases?c_status=not_applicable"
    )
    assert not_applicable_response.status_code == 200, not_applicable_response.text
    assert not_applicable_response.json()["total"] == 1

    unassigned_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases?c_assignee=unassigned"
    )
    assert unassigned_response.status_code == 200, unassigned_response.text
    assert unassigned_response.json()["total"] == 0


def test_task_workspace_participant_mutations_refresh_preview_draft(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-task-workspace-participant-refresh",
        start=block_start,
        end=block_start + timedelta(days=7) - timedelta(minutes=1),
        intake_enabled=True,
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="task_workspace_participant_refresh_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "TASK-WORKSPACE-PARTICIPANT",
                "procedure_date": (block_start + timedelta(days=1)).date().isoformat(),
                "surgical_specialty": "General Surgery",
                "procedure_name": "Task workspace participant refresh",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _complete_anes_a_setup(client, app, case_id=case_id)

    participant_user_id = _user_id_for_username(app, "rater4")
    _login(client, username="admin", password="admin-password")
    initial_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert initial_response.status_code == 200, initial_response.text
    initial_plan = _assignment_plan_payload(initial_response)
    initial_draft = initial_plan["working_draft"]
    assert str(participant_user_id) in _candidate_user_ids(
        _preview_task_row(initial_plan, case_id=case_id, task_key="anes_b_evaluation")
    )

    read_only_context_query = f"mode=preview&block_id={block_id}"
    read_only_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?{read_only_context_query}",
        json={"user_id": str(participant_user_id)},
    )
    assert read_only_response.status_code == 409, read_only_response.text
    assert "current Planner Studio working draft" in read_only_response.text

    accepted_context_query = (
        f"mode=preview&block_id={block_id}&working_draft=true&accepted_version_id={uuid4()}"
    )
    accepted_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?{accepted_context_query}",
        json={"user_id": str(participant_user_id)},
    )
    assert accepted_response.status_code in {404, 409}, accepted_response.text

    unverified_working_draft_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants"
        f"?mode=preview&block_id={block_id}&working_draft=true",
        json={"user_id": str(participant_user_id)},
    )
    assert unverified_working_draft_response.status_code == 409
    assert "Reviewed assignment draft is required" in unverified_working_draft_response.text

    stale_context_query = (
        f"mode=preview&block_id={block_id}&working_draft=true"
        f"&working_draft_id={initial_draft['id']}&working_draft_token=stale-token"
    )
    stale_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?{stale_context_query}",
        json={"user_id": str(participant_user_id)},
    )
    assert stale_response.status_code == 409, stale_response.text
    assert "no longer current" in stale_response.text

    context_query = (
        f"mode=preview&block_id={block_id}&working_draft=true"
        f"&working_draft_id={initial_draft['id']}"
        f"&working_draft_token={initial_draft['review_token']}"
    )
    add_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?{context_query}",
        json={"user_id": str(participant_user_id)},
    )
    assert add_response.status_code == 200, add_response.text
    add_payload = add_response.json()
    assert add_payload["case_detail"]["context"]["mode"] == "preview"
    assert add_payload["case_detail"]["case"]["case_id"] == case_id
    assert add_payload["refresh_hint"]["affected_case_ids"] == [case_id]
    assert str(block_id) in add_payload["refresh_hint"]["affected_block_ids"]
    assert add_payload["refresh_hint"]["invalidate_planner"] is True
    add_plan = add_payload["assignment_plan"]
    assert add_plan["context"]["plan_selection"] == "working_draft"
    assert str(participant_user_id) not in _candidate_user_ids(
        _preview_task_row(add_plan, case_id=case_id, task_key="anes_b_evaluation")
    )

    refreshed_response = client.get(f"/api/admin/task-workspace/preview/blocks/{block_id}")
    assert refreshed_response.status_code == 200, refreshed_response.text
    refreshed_plan = _assignment_plan_payload(refreshed_response)
    refreshed_draft = refreshed_plan["working_draft"]
    assert str(participant_user_id) not in _candidate_user_ids(
        _preview_task_row(refreshed_plan, case_id=case_id, task_key="anes_b_evaluation")
    )

    refreshed_context_query = (
        f"mode=preview&block_id={block_id}&working_draft=true"
        f"&working_draft_id={refreshed_draft['id']}"
        f"&working_draft_token={refreshed_draft['review_token']}"
    )
    remove_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants/{participant_user_id}/remove"
        f"?{refreshed_context_query}",
        json={"reason": "Correcting task workspace participant test setup."},
    )
    assert remove_response.status_code == 200, remove_response.text
    remove_payload = remove_response.json()
    assert all(
        participant["user_id"] != str(participant_user_id)
        for participant in remove_payload["case_detail"]["participants"]["participants"]
    )
    assert remove_payload["refresh_hint"]["invalidate_planner"] is True
    remove_plan = remove_payload["assignment_plan"]
    assert remove_plan["context"]["plan_selection"] == "working_draft"
    assert str(participant_user_id) in _candidate_user_ids(
        _preview_task_row(remove_plan, case_id=case_id, task_key="anes_b_evaluation")
    )

    post_remove_response = client.get(f"/api/admin/task-workspace/preview/blocks/{block_id}")
    assert post_remove_response.status_code == 200, post_remove_response.text
    post_remove_plan = _assignment_plan_payload(post_remove_response)
    assert str(participant_user_id) in _candidate_user_ids(
        _preview_task_row(post_remove_plan, case_id=case_id, task_key="anes_b_evaluation")
    )


def test_task_workspace_participant_mutations_refresh_carry_forward_preview_draft(
    app_client,
) -> None:
    app, client, _settings = app_client
    source_block_start = datetime(2030, 4, 1, 0, 0, tzinfo=UTC)
    target_block_start = datetime(2030, 4, 8, 0, 0, tzinfo=UTC)
    source_block_id = _create_block(
        client,
        block_id="block-carry-forward-participant-source",
        start=source_block_start,
        end=source_block_start + timedelta(days=7) - timedelta(minutes=1),
    )
    target_block_id = _create_block(
        client,
        block_id="block-carry-forward-participant-target",
        start=target_block_start,
        end=target_block_start + timedelta(days=7) - timedelta(minutes=1),
    )
    _anchor_clock_within_block(
        client,
        start=source_block_start,
        reason="carry_forward_participant_source_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "CARRY-FORWARD-PARTICIPANT",
                "procedure_date": (source_block_start + timedelta(days=1)).date().isoformat(),
                "surgical_specialty": "General Surgery",
                "procedure_name": "Carry-forward participant refresh",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _complete_anes_a_setup(
        client,
        app,
        case_id=case_id,
        plan_text="Initial carry-forward participant plan",
    )

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        assert case.block_id == source_block_id
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=_user_id_for_username(app, "rater2"),
            status=TaskStatus.TASK_ASSIGNED,
            created_at=source_block_start + timedelta(days=1, hours=18),
            updated_at=source_block_start + timedelta(days=1, hours=18),
            due_at=target_block_start + timedelta(days=1, hours=18),
        )
        session.add(task)
        session.flush()
        _ensure_current_assignment_artifact_for_task(
            session,
            task=task,
            decided_at=source_block_start + timedelta(days=1, hours=18),
        )
        session.commit()

    _anchor_clock_within_block(
        client,
        start=target_block_start,
        reason="carry_forward_participant_target_anchor",
    )
    participant_user_id = _user_id_for_username(app, "rater4")
    _login(client, username="admin", password="admin-password")
    initial_response = _generate_assignment_preview(client, target_block_id)
    initial_plan = _assignment_plan_payload(initial_response)
    initial_draft = initial_plan["working_draft"]
    assert str(participant_user_id) in _candidate_user_ids(
        _preview_task_row(initial_plan, case_id=case_id, task_key="anes_b_evaluation")
    )
    case_list_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{target_block_id}/cases"
    )
    assert case_list_response.status_code == 200, case_list_response.text
    case_list_payload = case_list_response.json()
    assert case_list_payload["total"] == 1
    assert case_list_payload["summary"]["block_context"]["block_id"] == str(target_block_id)
    case_item = case_list_payload["items"][0]
    assert case_item["case_id"] == case_id
    assert case_item["block_id"] == str(target_block_id)
    assert case_item["assignment_block_id"] == str(target_block_id)
    assert case_item["accrual_block_id"] == str(source_block_id)
    assert case_item["is_carry_forward"] is True

    stale_context_query = (
        f"mode=preview&block_id={target_block_id}&working_draft=true"
        f"&working_draft_id={initial_draft['id']}&working_draft_token=stale-token"
    )
    stale_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?{stale_context_query}",
        json={"user_id": str(participant_user_id)},
    )
    assert stale_response.status_code == 409, stale_response.text
    assert "no longer current" in stale_response.text

    context_query = (
        f"mode=preview&block_id={target_block_id}&working_draft=true"
        f"&working_draft_id={initial_draft['id']}"
        f"&working_draft_token={initial_draft['review_token']}"
    )
    add_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?{context_query}",
        json={"user_id": str(participant_user_id)},
    )
    assert add_response.status_code == 200, add_response.text
    add_payload = add_response.json()
    assert add_payload["case_detail"]["context"]["block_id"] == str(target_block_id)
    assert add_payload["case_detail"]["case"]["is_carry_forward"] is True
    assert str(target_block_id) in add_payload["refresh_hint"]["affected_block_ids"]
    assert add_payload["refresh_hint"]["invalidate_planner"] is True
    add_plan = add_payload["assignment_plan"]
    assert add_plan["context"]["block_id"] == str(target_block_id)
    assert str(participant_user_id) not in _candidate_user_ids(
        _preview_task_row(add_plan, case_id=case_id, task_key="anes_b_evaluation")
    )

    refreshed_response = client.get(f"/api/admin/task-workspace/preview/blocks/{target_block_id}")
    assert refreshed_response.status_code == 200, refreshed_response.text
    refreshed_plan = _assignment_plan_payload(refreshed_response)
    refreshed_draft = refreshed_plan["working_draft"]
    assert str(participant_user_id) not in _candidate_user_ids(
        _preview_task_row(refreshed_plan, case_id=case_id, task_key="anes_b_evaluation")
    )

    refreshed_context_query = (
        f"mode=preview&block_id={target_block_id}&working_draft=true"
        f"&working_draft_id={refreshed_draft['id']}"
        f"&working_draft_token={refreshed_draft['review_token']}"
    )
    remove_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants/{participant_user_id}/remove"
        f"?{refreshed_context_query}",
        json={"reason": "Correcting carry-forward participant test setup."},
    )
    assert remove_response.status_code == 200, remove_response.text
    remove_payload = remove_response.json()
    assert str(target_block_id) in remove_payload["refresh_hint"]["affected_block_ids"]
    assert all(
        participant["user_id"] != str(participant_user_id)
        for participant in remove_payload["case_detail"]["participants"]["participants"]
    )
    remove_plan = remove_payload["assignment_plan"]
    assert remove_plan["context"]["block_id"] == str(target_block_id)
    assert str(participant_user_id) in _candidate_user_ids(
        _preview_task_row(remove_plan, case_id=case_id, task_key="anes_b_evaluation")
    )

    post_remove_response = client.get(f"/api/admin/task-workspace/preview/blocks/{target_block_id}")
    assert post_remove_response.status_code == 200, post_remove_response.text
    post_remove_plan = _assignment_plan_payload(post_remove_response)
    assert str(participant_user_id) in _candidate_user_ids(
        _preview_task_row(post_remove_plan, case_id=case_id, task_key="anes_b_evaluation")
    )


def test_admin_release_creates_task_restriction_by_default(app_client) -> None:
    app, client, _settings = app_client
    block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-release-restriction",
        patient_mrn="REL-RESTRICT-001",
        procedure_name="Release with restriction creation",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        case_uuid = _case_uuid(session, case_id)
        restricted_user_id = task.assignee_user_id
        target = _release_preview_target_for_task(session, task)
        assert restricted_user_id is not None

    _login(client, username="admin", password="admin-password")
    command_target = _release_command_target_for_preview(client, task_id=task_id, target=target)
    release_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release",
        json={
            "target": command_target,
            "reason": "Coverage rebalance required.",
        },
    )
    assert release_response.status_code == 200, release_response.text

    with app.state.session_factory() as session:
        restrictions = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == case_uuid,
                TaskAssignmentRestriction.task_key == "anes_b_evaluation",
                TaskAssignmentRestriction.restricted_user_id == restricted_user_id,
            )
        ).all()

    assert len(restrictions) == 1
    assert restrictions[0].status == TaskRestrictionStatus.ACTIVE

    preview_response = client.get(f"/api/admin/task-workspace/preview/blocks/{block_id}")
    assert preview_response.status_code == 200, preview_response.text
    b_row = next(
        row
        for row in preview_response.json()["task_rows"]
        if row["case_id"] == case_id and row["task_key"] == "anes_b_evaluation"
    )
    assert b_row["active_restriction_count"] == 1
    assert b_row["active_restrictions"][0]["restricted_user_id"] == str(restricted_user_id)


def test_admin_bulk_release_creates_task_restrictions_by_default(app_client) -> None:
    app, client, _settings = app_client
    _first_block_id, first_case_id, first_task_id, _first_reviewer = _prepare_started_b_task(
        app,
        client,
        block_slug="block-bulk-release-restriction-1",
        patient_mrn="BULK-REL-RESTRICT-001",
        procedure_name="Bulk release restriction one",
    )
    _second_block_id, second_case_id, second_task_id, _second_reviewer = _prepare_started_b_task(
        app,
        client,
        block_slug="block-bulk-release-restriction-2",
        patient_mrn="BULK-REL-RESTRICT-002",
        procedure_name="Bulk release restriction two",
        block_start=datetime(2030, 3, 21, 0, 0, tzinfo=UTC),
    )

    with app.state.session_factory() as session:
        first_task = _task_record(session, first_task_id)
        second_task = _task_record(session, second_task_id)
        first_restricted_user_id = first_task.assignee_user_id
        second_restricted_user_id = second_task.assignee_user_id
        first_case_uuid = _case_uuid(session, first_case_id)
        second_case_uuid = _case_uuid(session, second_case_id)
        first_target = _release_preview_target_for_task(session, first_task)
        second_target = _release_preview_target_for_task(session, second_task)
        assert first_restricted_user_id is not None
        assert second_restricted_user_id is not None

    _login(client, username="admin", password="admin-password")
    command_targets = _bulk_release_command_targets_for_preview(
        client,
        targets=[first_target, second_target],
    )
    release_response = client.post(
        "/api/admin/task-workspace/live/tasks/release",
        json={
            "targets": command_targets,
            "reason": "Bulk coverage rebalance with exclusions.",
        },
    )
    assert release_response.status_code == 200, release_response.text

    with app.state.session_factory() as session:
        restrictions = session.exec(select(TaskAssignmentRestriction)).all()
        first_restriction = next(
            restriction
            for restriction in restrictions
            if restriction.case_id == first_case_uuid
            and restriction.task_key == "anes_b_evaluation"
            and restriction.restricted_user_id == first_restricted_user_id
        )
        second_restriction = next(
            restriction
            for restriction in restrictions
            if restriction.case_id == second_case_uuid
            and restriction.task_key == "anes_b_evaluation"
            and restriction.restricted_user_id == second_restricted_user_id
        )

    assert first_restriction.status == TaskRestrictionStatus.ACTIVE
    assert second_restriction.status == TaskRestrictionStatus.ACTIVE


def test_admin_release_recompute_reassigns_with_restriction_and_resolves_queue(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-release-recompute-recovery",
        patient_mrn="REL-RECOMPUTE-001",
        procedure_name="Release recompute recovery",
    )

    with app.state.session_factory() as session:
        original_task = _task_record(session, task_id)
        case_uuid = _case_uuid(session, case_id)
        original_reviewer_id = original_task.assignee_user_id
        target = _release_preview_target_for_task(session, original_task)
        assert original_reviewer_id is not None

    _login(client, username="admin", password="admin-password")
    command_target = _release_command_target_for_preview(client, task_id=task_id, target=target)
    release_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release",
        json={
            "target": command_target,
            "reason": "Reviewer opted out due to expertise mismatch.",
        },
    )
    assert release_response.status_code == 200, release_response.text

    recompute_response = client.post(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft/recompute",
        json={},
    )
    assert recompute_response.status_code == 200, recompute_response.text
    recomputed = _assignment_plan_payload(recompute_response)
    b_row = next(
        row
        for row in recomputed["task_rows"]
        if row["case_id"] == case_id and row["task_key"] == "anes_b_evaluation"
    )
    assert b_row["planned_assignee_user_id"] is not None
    assert b_row["planned_assignee_user_id"] != str(original_reviewer_id)
    assert (
        str(original_reviewer_id)
        in recomputed["working_draft"]["exclusions_json"][str(case_uuid)]["anes_b_evaluation"]
    )

    accept_response = _save_assignment_preview_version(client, block_id, recomputed)
    accepted = _assignment_plan_payload(accept_response)
    accepted_version_id = accepted["selected_accepted_version"]["id"]
    publish_response = _publish_assignment_preview_version(
        client,
        block_id,
        accepted_version_id=accepted_version_id,
    )
    assert publish_response.status_code == 200, publish_response.text

    with app.state.session_factory() as session:
        reassigned_task = _task_record(session, task_id)
        assignments = session.exec(
            select(AssignmentDecision).where(
                AssignmentDecision.case_id == case_uuid,
                AssignmentDecision.role == StudyRole.B,
            )
        ).all()
        active_assignments = [
            assignment for assignment in assignments if assignment.ownership_ended_at is None
        ]
        queue_items = session.exec(
            select(AssignmentQueueItem).where(
                AssignmentQueueItem.case_id == case_uuid,
                AssignmentQueueItem.role == StudyRole.B,
            )
        ).all()
        restriction = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == case_uuid,
                TaskAssignmentRestriction.task_key == "anes_b_evaluation",
                TaskAssignmentRestriction.restricted_user_id == original_reviewer_id,
            )
        ).one()

    assert reassigned_task.assignee_user_id is not None
    assert reassigned_task.assignee_user_id != original_reviewer_id
    assert len(active_assignments) == 1
    assert active_assignments[0].assigned_user_id == reassigned_task.assignee_user_id
    assert queue_items
    assert all(item.status == AssignmentQueueStatus.RESOLVED for item in queue_items)
    assert restriction.status == TaskRestrictionStatus.ACTIVE


def test_task_restriction_routes_reject_stale_preview_contexts(app_client) -> None:
    app, client, _settings = app_client
    block_id, _case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-restriction-preview-context",
        patient_mrn="RESTRICT-PREVIEW-CTX-001",
        procedure_name="Restriction preview context validation",
    )
    restricted_user_id = _user_id_for_username(app, "rater3")

    _login(client, username="admin", password="admin-password")
    draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert draft_response.status_code == 200, draft_response.text
    draft_plan = _assignment_plan_payload(draft_response)
    working_draft = draft_plan["working_draft"]
    accept_response = _save_assignment_preview_version(client, block_id, draft_plan)
    accepted_plan = _assignment_plan_payload(accept_response)
    accepted_version_id = accepted_plan["selected_accepted_version"]["id"]

    accepted_context_query = (
        f"mode=preview&block_id={block_id}&working_draft=true"
        f"&accepted_version_id={accepted_version_id}"
    )
    accepted_create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{accepted_context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Should reject accepted preview context.",
        },
    )
    assert accepted_create_response.status_code == 422, accepted_create_response.text
    assert "working_draft_id" in accepted_create_response.text
    assert "working_draft_token" in accepted_create_response.text

    accepted_working_draft_context_query = (
        f"{_working_draft_context_query(block_id, working_draft)}"
        f"&accepted_version_id={accepted_version_id}"
    )
    accepted_working_draft_create_response = client.post(
        "/api/admin/task-workspace/live/tasks/"
        f"{task_id}/restrictions?{accepted_working_draft_context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Command guard should reject accepted version context.",
        },
    )
    assert accepted_working_draft_create_response.status_code == 409
    assert "current Planner Studio working draft" in accepted_working_draft_create_response.text

    missing_context_create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Missing context should not default to live.",
        },
    )
    assert missing_context_create_response.status_code == 422
    assert "mode" in missing_context_create_response.text

    live_context_query = _working_draft_context_query(block_id, working_draft).replace(
        "mode=preview",
        "mode=live",
        1,
    )
    live_create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{live_context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Live restriction ledger is read-only.",
        },
    )
    assert live_create_response.status_code == 422, live_create_response.text
    assert "preview" in live_create_response.text

    false_working_draft_context_query = _working_draft_context_query(
        block_id,
        working_draft,
    ).replace("working_draft=true", "working_draft=false", 1)
    false_working_draft_create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions"
        f"?{false_working_draft_context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Restriction mutation requires the working draft authority.",
        },
    )
    assert false_working_draft_create_response.status_code == 422
    assert "working_draft=true" in false_working_draft_create_response.text

    current_draft_response = client.put(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/working-draft"
    )
    assert current_draft_response.status_code == 200, current_draft_response.text
    current_working_draft = _assignment_plan_payload(current_draft_response)["working_draft"]
    context_query = _working_draft_context_query(block_id, current_working_draft)
    create_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions?{context_query}",
        json={
            "restricted_user_id": str(restricted_user_id),
            "reason_note": "Working draft restriction remains supported.",
        },
    )
    assert create_response.status_code == 200, create_response.text
    create_payload = create_response.json()
    restriction_id = create_payload["restriction"]["id"]
    assert create_payload["assignment_plan"]["context"]["plan_selection"] == "working_draft"

    stale_context_query = (
        f"mode=preview&block_id={block_id}&working_draft=true"
        f"&working_draft_id={working_draft['id']}&working_draft_token=stale-token"
    )
    stale_resolve_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions/{restriction_id}/resolve"
        f"?{stale_context_query}",
        json={"resolution_note": "Should reject stale preview context."},
    )
    assert stale_resolve_response.status_code == 409, stale_resolve_response.text
    assert "no longer current" in stale_resolve_response.text

    live_resolve_context_query = context_query.replace("mode=preview", "mode=live", 1)
    live_resolve_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions/{restriction_id}/resolve"
        f"?{live_resolve_context_query}",
        json={"resolution_note": "Live restriction ledger is read-only."},
    )
    assert live_resolve_response.status_code == 422, live_resolve_response.text
    assert "preview" in live_resolve_response.text

    refreshed_context_query = _working_draft_context_query(
        block_id,
        create_payload["assignment_plan"]["working_draft"],
    )
    resolve_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/restrictions/{restriction_id}/resolve"
        f"?{refreshed_context_query}",
        json={"resolution_note": "Working draft resolve remains supported."},
    )
    assert resolve_response.status_code == 200, resolve_response.text
    assert resolve_response.json()["restriction"]["status"] == "resolved"
    assert resolve_response.json()["assignment_plan"]["context"]["plan_selection"] == (
        "working_draft"
    )


def test_admin_assignment_concern_resolution_creates_task_restriction(app_client) -> None:
    app, client, _settings = app_client
    block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-assignment-concern-resolution-restriction",
        patient_mrn="FRESH-RESTRICT-001",
        procedure_name="Assignment concern resolution with restriction creation",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        case_uuid = _case_uuid(session, case_id)
        restricted_user_id = task.assignee_user_id
        assert restricted_user_id is not None

    _login(client, username="admin", password="admin-password")
    client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(restricted_user_id)},
    ).raise_for_status()
    _queue_and_run_assignment_concern_scan(app, client, task_id=task_id)

    resolve_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/assignment-concerns/current/resolve",
        json={
            "decision": "release",
            "reason": "Confirmed prior patient care after escalation.",
        },
    )
    assert resolve_response.status_code == 200, resolve_response.text

    with app.state.session_factory() as session:
        restrictions = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == case_uuid,
                TaskAssignmentRestriction.task_key == "anes_b_evaluation",
                TaskAssignmentRestriction.restricted_user_id == restricted_user_id,
            )
        ).all()

    assert len(restrictions) == 1
    assert restrictions[0].status == TaskRestrictionStatus.ACTIVE

    preview_response = client.get(f"/api/admin/task-workspace/preview/blocks/{block_id}")
    assert preview_response.status_code == 200, preview_response.text
    b_row = next(
        row
        for row in preview_response.json()["task_rows"]
        if row["case_id"] == case_id and row["task_key"] == "anes_b_evaluation"
    )
    assert b_row["active_restriction_count"] == 1
    assert b_row["active_restrictions"][0]["restricted_user_id"] == str(restricted_user_id)


def test_admin_assignment_concern_resolution_reuses_task_restriction(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-assignment-concern-resolution-reuse-restriction",
        patient_mrn="FRESH-RESTRICT-REUSE-001",
        procedure_name="Assignment concern resolution with restriction reuse",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        case = _case_record(session, case_id)
        restricted_user_id = task.assignee_user_id
        assert restricted_user_id is not None
        existing_restriction = create_task_restriction(
            session,
            case=case,
            role=StudyRole.B,
            restricted_user_id=restricted_user_id,
            actor_user_id=None,
            source=TaskRestrictionSource.ASSIGNMENT_CONCERN_RESOLUTION,
            reason_note="Existing assignment concern restriction.",
            reason_code=TaskRestrictionReasonCode.ASSIGNMENT_CONCERN_CONFLICT,
        )
        existing_restriction_id = existing_restriction.id
        session.commit()

    _login(client, username="admin", password="admin-password")
    client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(restricted_user_id)},
    ).raise_for_status()
    _queue_and_run_assignment_concern_scan(app, client, task_id=task_id)

    resolve_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/assignment-concerns/current/resolve",
        json={
            "decision": "release",
            "reason": "Confirmed prior patient care after escalation.",
        },
    )
    assert resolve_response.status_code == 200, resolve_response.text

    with app.state.session_factory() as session:
        restrictions = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == _case_uuid(session, case_id),
                TaskAssignmentRestriction.task_key == "anes_b_evaluation",
                TaskAssignmentRestriction.restricted_user_id == restricted_user_id,
            )
        ).all()

    assert len(restrictions) == 1
    assert restrictions[0].id == existing_restriction_id
    assert restrictions[0].status == TaskRestrictionStatus.ACTIVE


def test_participant_addition_creates_and_resolves_started_task_assignment_concern(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 14, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-assignment-exposure-challenge",
        start=block_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="block_assignment_concern_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PARTICIPANT-CHALLENGE",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Challenge on participant add",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _complete_anes_a_setup(client, app, case_id=case_id)

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    with app.state.session_factory() as session:
        b_task = _anes_task(session, case_id, StudyRole.B)
        assert b_task.assignee_user_id is not None
        reviewer = session.get(User, b_task.assignee_user_id)
        assert reviewer is not None
        reviewer_username = reviewer.username
        b_task_id = _task_public_id_for(session, b_task)

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    _post_reviewer_eligibility_workflow_command(
        client,
        app,
        b_task_id,
        role=StudyRole.B,
        decision="attested_eligible",
    )
    _start_task_activity(client, app, b_task_id)

    _login(client, username="admin", password="admin-password")
    add_participant_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(b_task.assignee_user_id)},
    )
    assert add_participant_response.status_code == 200, add_participant_response.text

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    context_response = client.get(f"/api/tasks/{b_task_id}/context")
    assert context_response.status_code == 200, context_response.text
    assert (
        context_response.json()["assignment_concern"]["status"]
        == ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE
    )

    draft_blocked_response = _post_task_workflow_command(
        client,
        app,
        b_task_id,
        command_type="TASK_PLAN_COMPLETE",
        expected_draft_version="current",
        plan_text="Blocked by assignment concern",
        expect_completed=False,
    )
    _assert_workflow_command_rejected(draft_blocked_response)

    reaffirm_response = _post_assignment_concern_response_workflow_command(
        client,
        app,
        b_task_id,
        role=StudyRole.B,
        decision="reaffirm_eligible",
    )
    reaffirm_result = _workflow_command_result(reaffirm_response)
    assert reaffirm_result["task_released"] is False
    assert (
        reaffirm_result["concern"]["status"]
        == ReviewerAssignmentConcernStatus.REVIEWER_REAFFIRMED_ELIGIBLE
    )

    with app.state.session_factory() as session:
        challenge = session.exec(
            select(ReviewerAssignmentConcern).where(ReviewerAssignmentConcern.task_id == b_task.id)
        ).one()
        participant = session.exec(
            select(CaseParticipant).where(
                CaseParticipant.case_id == _case_uuid(session, case_id),
                CaseParticipant.user_id == b_task.assignee_user_id,
            )
        ).one()

    assert challenge.status == ReviewerAssignmentConcernStatus.REVIEWER_REAFFIRMED_ELIGIBLE
    assert participant.removed_at is not None


def test_manual_participant_removal_clears_started_task_assignment_concern(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-assignment-exposure-remove",
        patient_mrn="PARTICIPANT-REMOVE",
        procedure_name="Remove participant clears challenge",
    )

    with app.state.session_factory() as session:
        b_task = _task_record(session, task_id)
        reviewer_user_id = b_task.assignee_user_id
        assert reviewer_user_id is not None

    _login(client, username="admin", password="admin-password")
    add_participant_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(reviewer_user_id)},
    )
    assert add_participant_response.status_code == 200, add_participant_response.text

    remove_participant_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants/{reviewer_user_id}/remove"
        "?mode=live",
        json={"reason": "Participant entry added in error."},
    )
    assert remove_participant_response.status_code == 200, remove_participant_response.text
    remove_participants = remove_participant_response.json()["case_detail"]["participants"]
    assert remove_participants["active_assignment_concerns"] == []

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    context_response = client.get(f"/api/tasks/{task_id}/context")
    assert context_response.status_code == 200, context_response.text
    assert context_response.json()["assignment_concern"] is None
    assert context_response.json()["workflow"]["can_edit"] is True

    draft_response = _post_secondary_plan_complete_workflow_command(
        client,
        app,
        task_id,
        plan_text="Editing resumed after participant removal",
    )
    _workflow_command_result(draft_response)

    with app.state.session_factory() as session:
        challenge = session.exec(
            select(ReviewerAssignmentConcern).where(
                ReviewerAssignmentConcern.task_id == _task_uuid(session, task_id)
            )
        ).one()

    assert challenge.status == ReviewerAssignmentConcernStatus.SOURCE_REMOVED


def test_assignment_concern_creation_preserves_history_and_supersedes_active_row(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-assignment-exposure-history-cutover",
        patient_mrn="FRESHNESS-HISTORY-001",
        procedure_name="Assignment concern history cutover",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        case = _case_record(session, case_id)
        reviewer_user_id = task.assignee_user_id
        assert reviewer_user_id is not None

        first = _create_or_replace_assignment_concern(
            session,
            task=task,
            case=case,
            reviewer_user_id=reviewer_user_id,
            participant_user_id=reviewer_user_id,
            actor_user_id=None,
        )
        session.flush()
        first_id = first.id
        first.status = ReviewerAssignmentConcernStatus.SOURCE_REMOVED
        first.resolved_at = datetime.now(UTC)
        first.resolution_reason = "Participant was removed."
        session.add(first)
        session.flush()

        second = _create_or_replace_assignment_concern(
            session,
            task=task,
            case=case,
            reviewer_user_id=reviewer_user_id,
            participant_user_id=reviewer_user_id,
            actor_user_id=None,
        )
        session.flush()
        second_id = second.id
        third = _create_or_replace_assignment_concern(
            session,
            task=task,
            case=case,
            reviewer_user_id=reviewer_user_id,
            participant_user_id=reviewer_user_id,
            actor_user_id=None,
        )
        session.flush()

        challenges = list(
            session.exec(
                select(ReviewerAssignmentConcern)
                .where(ReviewerAssignmentConcern.task_id == task.id)
                .order_by(ReviewerAssignmentConcern.opened_at)
            ).all()
        )
        first = session.get(ReviewerAssignmentConcern, first_id)
        second = session.get(ReviewerAssignmentConcern, second_id)

    assert len(challenges) == 3
    assert first is not None
    assert first.status == ReviewerAssignmentConcernStatus.SOURCE_REMOVED
    assert second is not None
    assert second.status == ReviewerAssignmentConcernStatus.SUPERSEDED
    assert second.superseded_by_concern_id == third.id
    assert third.status == ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE


def test_participant_removal_rejects_blank_reason_for_rater_and_admin(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-assignment-exposure-blank-removal-reason",
        patient_mrn="PARTICIPANT-BLANK-REASON",
        procedure_name="Blank participant removal reason",
    )

    with app.state.session_factory() as session:
        b_task = _task_record(session, task_id)
        reviewer_user_id = b_task.assignee_user_id
        assert reviewer_user_id is not None

    _login(client, username="admin", password="admin-password")
    client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(reviewer_user_id)},
    ).raise_for_status()

    admin_remove_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants/{reviewer_user_id}/remove?mode=live",
        json={"reason": "   "},
    )
    assert admin_remove_response.status_code == 422, admin_remove_response.text

    _login(client, username="rater1", password="rater-password")
    rater_remove_response = client.post(
        f"/api/cases/{case_id}/participants/{reviewer_user_id}/remove",
        json={"reason": "   "},
    )
    assert rater_remove_response.status_code == 422, rater_remove_response.text

    _login(client, username="admin", password="admin-password")
    explicit_live_remove_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants"
        f"/{reviewer_user_id}/remove?mode=live",
        json={"reason": "Participant entry added in error."},
    )
    assert explicit_live_remove_response.status_code == 200, explicit_live_remove_response.text


def test_legacy_admin_case_participant_mutation_routes_are_not_available(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-legacy-admin-participant-routes",
        patient_mrn="LEGACY-ADMIN-PARTICIPANTS",
        procedure_name="Legacy admin participant routes",
    )

    with app.state.session_factory() as session:
        b_task = _task_record(session, task_id)
        reviewer_user_id = b_task.assignee_user_id
        assert reviewer_user_id is not None
        case = session.get(Case, b_task.case_id)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        a_task = _anes_task(session, case_id, StudyRole.A)
        assert case is not None
        case.anes_a_user_id = admin.id
        a_task.assignee_user_id = admin.id
        session.add(case)
        session.add(a_task)
        session.commit()

    _login(client, username="admin", password="admin-password")
    generic_add_response = client.post(
        f"/api/cases/{case_id}/participants",
        json={"user_id": str(reviewer_user_id)},
    )
    assert generic_add_response.status_code == 403, generic_add_response.text

    generic_remove_response = client.post(
        f"/api/cases/{case_id}/participants/{reviewer_user_id}/remove",
        json={"reason": "Admins must use task workspace participant routes."},
    )
    assert generic_remove_response.status_code == 403, generic_remove_response.text

    add_response = client.post(
        f"/api/admin/cases/{case_id}/participants",
        json={"user_id": str(reviewer_user_id)},
    )
    assert add_response.status_code == 405, add_response.text

    remove_response = client.post(
        f"/api/admin/cases/{case_id}/participants/{reviewer_user_id}/remove",
        json={"reason": "No longer supported."},
    )
    assert remove_response.status_code == 405, remove_response.text


def test_assignment_concern_scan_escalates_pending_review_and_blocks_editing(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-assignment-exposure-escalation",
        patient_mrn="FRESHNESS-ESCALATE-001",
        procedure_name="Assignment concern escalation",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        reviewer_user_id = task.assignee_user_id
        assert reviewer_user_id is not None

    _login(client, username="admin", password="admin-password")
    add_participant_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(reviewer_user_id)},
    )
    assert add_participant_response.status_code == 200, add_participant_response.text

    _queue_and_run_assignment_concern_scan(app, client, task_id=task_id)

    with app.state.session_factory() as session:
        challenge = session.exec(
            select(ReviewerAssignmentConcern).where(
                ReviewerAssignmentConcern.task_id == _task_uuid(session, task_id)
            )
        ).one()
        assignment_concern_notifications = session.exec(
            select(AdminNotification).where(
                AdminNotification.fingerprint
                == f"assignment-concern-escalated-{_task_uuid(session, task_id)}"
            )
        ).all()

    assert challenge.status == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN
    assert challenge.escalated_at is not None
    assert assignment_concern_notifications
    assert assignment_concern_notifications[0].action_path is not None
    assert assignment_concern_notifications[0].action_path.startswith("/admin/cases?")
    assert "view=task" in assignment_concern_notifications[0].action_path
    assert "mode=live" in assignment_concern_notifications[0].action_path

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    context_response = client.get(f"/api/tasks/{task_id}/context")
    assert context_response.status_code == 200, context_response.text
    assert (
        context_response.json()["assignment_concern"]["status"]
        == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN.value
    )
    assert context_response.json()["workflow"]["can_edit"] is False


def test_admin_can_release_escalated_assignment_concern(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-assignment-exposure-admin-release",
        patient_mrn="FRESHNESS-ADMIN-REL-001",
        procedure_name="Admin release escalated assignment concern",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        reviewer_user_id = task.assignee_user_id
        assert reviewer_user_id is not None

    draft_response = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "draft_version": _task_draft_version(app, task_id),
                "base_final_version": _task_final_version(app, task_id),
                "plan_text": "Reviewer draft before admin release",
                "form_json": {},
                "questionnaire_json": _utility_questionnaire_payload(),
            },
        ),
    )
    assert draft_response.status_code == 200, draft_response.text

    _login(client, username="admin", password="admin-password")
    client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(reviewer_user_id)},
    ).raise_for_status()
    _queue_and_run_assignment_concern_scan(app, client, task_id=task_id)

    resolve_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/assignment-concerns/current/resolve",
        json={
            "decision": "release",
            "reason": "Reviewer did not respond after escalation.",
        },
    )
    assert resolve_response.status_code == 200, resolve_response.text
    assert resolve_response.json()["status"] == "resolved"
    assert resolve_response.json()["affected_task_count"] == 1

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        challenge = session.exec(
            select(ReviewerAssignmentConcern).where(
                ReviewerAssignmentConcern.task_id == _task_uuid(session, task_id)
            )
        ).one()
        drafts = session.exec(
            select(TaskDraft).where(TaskDraft.task_id == _task_uuid(session, task_id))
        ).all()

    assert task is not None
    assert task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert task.assignee_user_id is None
    assert task.current_work_artifact_id is None
    assert challenge.status == ReviewerAssignmentConcernStatus.ADMIN_RELEASED_TASK
    assert drafts
    assert all(draft.task_work_artifact_id is not None for draft in drafts)


def test_admin_can_override_keep_escalated_assignment_concern(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-assignment-exposure-admin-keep",
        patient_mrn="FRESHNESS-ADMIN-KEEP-001",
        procedure_name="Admin keeps escalated assignment concern assignment",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        reviewer_user_id = task.assignee_user_id
        assert reviewer_user_id is not None

    _login(client, username="admin", password="admin-password")
    client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(reviewer_user_id)},
    ).raise_for_status()
    _queue_and_run_assignment_concern_scan(app, client, task_id=task_id)

    resolve_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/assignment-concerns/current/resolve",
        json={
            "decision": "override_keep",
            "reason": "Participant entry was added in error after confirming the schedule.",
        },
    )
    assert resolve_response.status_code == 200, resolve_response.text
    assert resolve_response.json()["status"] == "resolved"
    assert resolve_response.json()["affected_task_count"] == 1

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        challenge = session.exec(
            select(ReviewerAssignmentConcern).where(
                ReviewerAssignmentConcern.task_id == _task_uuid(session, task_id)
            )
        ).one()
        participant = session.exec(
            select(CaseParticipant).where(
                CaseParticipant.case_id == _case_uuid(session, case_id),
                CaseParticipant.user_id == reviewer_user_id,
            )
        ).one()

    assert task is not None
    assert task.assignee_user_id == reviewer_user_id
    assert task.status == TaskStatus.TASK_IN_PROGRESS
    assert challenge.status == ReviewerAssignmentConcernStatus.ADMIN_OVERRIDDEN_KEEP
    assert participant.removed_at is not None
    assert "override keep assignment" in (participant.removal_reason or "").lower()

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    context_response = client.get(f"/api/tasks/{task_id}/context")
    assert context_response.status_code == 200, context_response.text
    assert context_response.json()["assignment_concern"] is None
    assert context_response.json()["workflow"]["can_edit"] is True


def test_reviewer_cannot_respond_without_active_assignment_concern(app_client) -> None:
    app, client, _settings = app_client
    _block_id, _case_id, task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-assignment-exposure-no-active-challenge",
        patient_mrn="FRESHNESS-NONE-0001",
        procedure_name="No active assignment concern",
    )

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="ANES_B_ASSIGNMENT_CONCERN_RESPONSE",
        decision="confirm_concern",
        expect_completed=False,
    )

    _assert_workflow_command_rejected(
        response,
        detail="No active assignment concern was found for this task.",
    )


def test_admin_resolution_requires_escalated_assignment_concern(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-assignment-exposure-requires-escalation",
        patient_mrn="FRESHNESS-ESCALATION-0001",
        procedure_name="Admin resolution requires escalation",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        reviewer_user_id = task.assignee_user_id
        assert reviewer_user_id is not None

    _login(client, username="admin", password="admin-password")
    client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(reviewer_user_id)},
    ).raise_for_status()

    response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/assignment-concerns/current/resolve",
        json={
            "decision": "release",
            "reason": "Attempting admin resolution before escalation.",
        },
    )

    assert response.status_code == 409, response.text
    assert (
        response.json()["detail"]
        == "Only escalated assignment concerns may be resolved by an admin."
    )

    with app.state.session_factory() as session:
        challenge = session.exec(
            select(ReviewerAssignmentConcern).where(
                ReviewerAssignmentConcern.task_id == _task_uuid(session, task_id)
            )
        ).one()

    assert challenge.status == ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE


def test_phase3_admin_explicit_override_takes_over_pending_assignment_concern(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-assignment-exposure-pending-override",
        patient_mrn="FRESHNESS-PENDING-OVERRIDE-0001",
        procedure_name="Admin pending assignment concern override",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        reviewer_user_id = task.assignee_user_id
        assert reviewer_user_id is not None

    _login(client, username="admin", password="admin-password")
    client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(reviewer_user_id)},
    ).raise_for_status()

    override_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}"
        "/assignment-concerns/current/override-pending",
        json={"reason": "Admin is taking over after contacting the reviewer outside the app."},
    )

    assert override_response.status_code == 200, override_response.text
    assert override_response.json()["status"] == "escalated"
    assert override_response.json()["affected_task_count"] == 1

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        concern = session.exec(
            select(ReviewerAssignmentConcern).where(
                ReviewerAssignmentConcern.task_id == _task_uuid(session, task_id)
            )
        ).one()
        concern_event = session.exec(
            select(ReviewerAssignmentConcernEvent).where(
                ReviewerAssignmentConcernEvent.concern_id == concern.id,
                ReviewerAssignmentConcernEvent.to_status
                == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
            )
        ).one()
        task_event = session.exec(
            select(TaskEvent).where(
                TaskEvent.task_id == task.id,
                TaskEvent.event_type == TaskEventType.ASSIGNMENT_CONCERN_ESCALATED,
            )
        ).one()
        system_event = session.exec(
            select(SystemEvent).where(
                SystemEvent.task_id == task.id,
                SystemEvent.event_type == SystemEventType.ASSIGNMENT_CONCERN_ESCALATED,
            )
        ).one()
        query_summary = session.exec(
            select(SecondaryWorkflowQuerySummary).where(
                SecondaryWorkflowQuerySummary.task_uuid == task.id
            )
        ).one()

    assert task.assignee_user_id == reviewer_user_id
    assert task.status == TaskStatus.TASK_IN_PROGRESS
    assert concern.status == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN
    assert concern.escalated_at is not None
    assert concern.resolved_at is None
    assert concern_event.actor_user_id == admin.id
    assert concern_event.payload_json["decision"] == "admin_override_pending_concern"
    assert task_event.actor_user_id == admin.id
    assert task_event.payload_json["admin_override_pending_concern"] is True
    assert system_event.actor_user_id == admin.id
    assert system_event.payload_json["admin_override_pending_concern"] is True
    assert query_summary.public_admin_action_status == "assignment_concern_escalated"
    assert query_summary.has_visible_assignment_concern_escalated is True
    assert query_summary.has_internal_pending_reviewer_concern is False


def test_assignment_exposure_release_clears_task_drafts_before_reassignment(app_client) -> None:
    app, client, _settings = app_client
    block_id, case_id, task_id, reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-assignment-exposure-release-drafts",
        patient_mrn="PARTICIPANT-RELEASE-DRAFT",
        procedure_name="Assignment concern release clears drafts",
    )

    draft_save_response = _post_secondary_plan_complete_workflow_command(
        client,
        app,
        task_id,
        plan_text="Stale draft content that must be deleted",
    )
    _workflow_command_result(draft_save_response)

    with app.state.session_factory() as session:
        b_task = _task_record(session, task_id)
        assert b_task is not None
        reviewer_user_id = b_task.assignee_user_id
        assert reviewer_user_id is not None

    _login(client, username="admin", password="admin-password")
    add_participant_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(reviewer_user_id)},
    )
    assert add_participant_response.status_code == 200, add_participant_response.text

    _login(client, username=reviewer_username, password=_reviewer_password(reviewer_username))
    release_response = _post_assignment_concern_response_workflow_command(
        client,
        app,
        task_id,
        role=StudyRole.B,
        decision="confirm_concern",
        reason="Reviewer confirmed prior participation in this case.",
    )
    assert _workflow_command_result(release_response)["task_released"] is True

    with app.state.session_factory() as session:
        released_task = _task_record(session, task_id)
        released_drafts = session.exec(
            select(TaskDraft).where(TaskDraft.task_id == _task_uuid(session, task_id))
        ).all()

    assert released_task is not None
    assert released_task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert released_task.current_work_artifact_id is None
    assert released_drafts
    assert any(
        draft.plan_text == "Stale draft content that must be deleted"
        and draft.task_work_artifact_id is not None
        for draft in released_drafts
    )

    _login(client, username="admin", password="admin-password")
    _publish_assignment_preview(client, block_id)

    with app.state.session_factory() as session:
        reassigned_task = _task_record(session, task_id)
        assert reassigned_task is not None
        assert reassigned_task.assignee_user_id is not None
        assert reassigned_task.status == TaskStatus.TASK_ASSIGNED
        new_reviewer = session.get(User, reassigned_task.assignee_user_id)
        assert new_reviewer is not None
        assert new_reviewer.username != reviewer_username

    _login(
        client,
        username=new_reviewer.username,
        password=_reviewer_password(new_reviewer.username),
    )
    _post_reviewer_eligibility_workflow_command(
        client,
        app,
        task_id,
        role=StudyRole.B,
        decision="attested_eligible",
    )
    _start_task_activity(
        client,
        app,
        task_id,
        raw_elapsed_seconds=3,
        system_active_seconds=3,
        metadata_source="reassignment-clean-draft",
    )
    draft_response = client.get(f"/api/tasks/{task_id}/draft")
    assert draft_response.status_code == 200, draft_response.text
    assert draft_response.json()["draft"]["plan_text"] == ""


def test_chat_ehr_revisit_from_updated_plan_preserves_subset_and_keeps_updated_plan_draft(
    app_client_all_selected,
) -> None:
    app, client, _settings = app_client_all_selected
    _set_runtime_goal_counts(
        client,
        component_1_goal_cases=1,
        component_4_goal_cases=1,
        reason="force_revisit_subset_case",
    )
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "REVISIT-A2",
                "procedure_date": "2026-03-16",
                "surgical_specialty": "Cardiothoracic & Vascular Surgery",
                "procedure_name": "ChatEHR revisit",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _post_anes_a_initial_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        plan_text="Initial anesthetic plan",
    )

    first_chat_response = _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )
    assert _workflow_command_result(first_chat_response)["subset_selected"] is True

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = _task_work_artifact_record(session, task)
        draft = _latest_task_draft(session, task.id)
        case = _case_record(session, case_id)
        decision_count_before = session.exec(
            select(SubsetDecision).where(SubsetDecision.case_id == _case_uuid(session, case_id))
        ).all()
        subset_locked_at = case.subset_locked_at
        task_id = _task_public_id_for(session, task)
        draft_version = draft.draft_version

    save_draft_response = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            {
                "draft_version": draft_version,
                "base_final_version": 0,
                "plan_text": "Working updated plan draft",
                "form_json": {
                    "manual_chart_review": _manual_chart_review_payload(),
                    "chat_ehr_chart_review": _chat_ehr_payload(),
                    "initial_plan_snapshot": "Initial anesthetic plan",
                    "updated_plan_snapshot": "Stale updated plan snapshot",
                },
                "questionnaire_json": {"draft_note": "clear me"},
            },
        ),
    )
    assert save_draft_response.status_code == 200, save_draft_response.text

    revised_chat_payload = _chat_ehr_payload()
    revised_chat_payload["raw_text"] = revised_chat_payload["raw_text"].replace(
        "ChatEHR Allergies",
        "Revised ChatEHR Allergies",
    )
    revised_chat_payload["sections"][0]["entry"]["value"] = "Revised ChatEHR section"
    revisit_response = _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=revised_chat_payload,
    )
    revisit_body = _workflow_command_result(revisit_response)
    assert revisit_body["subset_selected"] is True
    assert revisit_body["draft_reset"] is True
    assert revisit_body["revisited"] is True
    assert revisit_body["next_view"] == "updated_plan"

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        draft = _latest_task_draft(session, task.id)
        case = _case_record(session, case_id)
        reopen_event = session.exec(
            select(TaskEvent)
            .where(
                TaskEvent.task_id == task.id,
                TaskEvent.event_type == TaskEventType.TASK_REOPENED,
            )
            .order_by(sql_attr(TaskEvent.occurred_at).desc())
        ).first()
        decisions = session.exec(
            select(SubsetDecision).where(SubsetDecision.case_id == _case_uuid(session, case_id))
        ).all()

    assert artifact.task_step == "updated_plan"
    assert draft.plan_text == "Working updated plan draft"
    assert draft.questionnaire_json == {}
    assert draft.form_json["chat_ehr_chart_review"]["raw_text"] == revised_chat_payload["raw_text"]
    assert draft.form_json["chat_ehr_chart_review"]["sections"][0]["entry"]["value"] == (
        "Revised ChatEHR section"
    )
    assert draft.form_json["initial_plan_snapshot"] == "Initial anesthetic plan"
    assert "updated_plan_snapshot" not in draft.form_json
    assert case is not None
    assert case.subset_selected is True
    assert case.subset_locked_at == subset_locked_at
    assert len(decisions) == len(decision_count_before) == 1
    assert reopen_event is not None
    assert reopen_event.payload_json["step"] == "chat_ehr_chart_review"
    assert reopen_event.payload_json["from_step"] == "updated_plan"
    assert reopen_event.payload_json["draft_reset"] is True
    assert reopen_event.payload_json["subset_locked"] is True


def test_revisit_outside_edit_window_is_rejected(app_client_all_selected) -> None:
    _app, client, _settings = app_client_all_selected
    app = _app
    _set_runtime_goal_counts(
        client,
        component_1_goal_cases=1,
        component_4_goal_cases=1,
        reason="force_locked_revisit_subset_case",
    )
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "REVISIT-A3",
                "procedure_date": "2026-03-16",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Locked revisit window",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _complete_anes_a_setup(client, app, case_id=case_id)
    _post_anes_a_updated_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        plan_text="Updated anesthetic plan",
    )

    chat_revisit_response = _post_task_workflow_command(
        client,
        app,
        _case_role_task_public_id(app, case_id=case_id, role=StudyRole.A),
        command_type="ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE",
        expected_draft_version="current",
        form_json=_chat_ehr_payload(),
        expect_completed=False,
    )
    _assert_workflow_command_rejected(chat_revisit_response)


def test_release_and_reassign_creates_replacement_assignment(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 21, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-release-reassign",
        start=block_start,
        end=datetime(2030, 3, 27, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_release_reassign_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "44444",
                "procedure_date": "2030-03-22",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Cholecystectomy",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _complete_anes_a_setup(client, app, case_id=case_id)

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        task_id = _task_public_id_for(session, task)
        target = _release_preview_target_for_task(session, task)
        first_assignment = session.exec(
            select(AssignmentDecision)
            .where(
                AssignmentDecision.case_id == _case_uuid(session, case_id),
                AssignmentDecision.role == StudyRole.B,
            )
            .order_by(sql_attr(AssignmentDecision.decided_at).desc())
        ).first()
        assert first_assignment is not None
        original_assignee = first_assignment.assigned_user_id

    release_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release",
        json={
            "target": _release_command_target_for_preview(
                client,
                task_id=task_id,
                target=target,
            ),
            "reason": "reviewer_unavailable",
        },
    )
    assert release_response.status_code == 200, release_response.text

    _publish_assignment_preview(client, block_id)

    with app.state.session_factory() as session:
        refreshed_task = _anes_task(session, case_id, StudyRole.B)
        assignments = session.exec(
            select(AssignmentDecision)
            .where(
                AssignmentDecision.case_id == _case_uuid(session, case_id),
                AssignmentDecision.role == StudyRole.B,
            )
            .order_by(sql_attr(AssignmentDecision.decided_at))
        ).all()

    assert refreshed_task.status == TaskStatus.TASK_ASSIGNED
    assert refreshed_task.assignee_user_id is not None
    assert len(assignments) == 2
    assert assignments[0].released_at is not None
    assert assignments[1].replaces_assignment_id == assignments[0].id
    assert assignments[1].assigned_user_id == refreshed_task.assignee_user_id
    # Generic admin release ensures a restriction separately; this assertion only
    # verifies that the released assignment remains in the replacement history.
    assert original_assignee in {assignment.assigned_user_id for assignment in assignments}


def test_admin_release_rejects_blank_reason(app_client) -> None:
    app, client, _settings = app_client
    _block_id, _case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-release-blank-reason",
        patient_mrn="REL-BLANK-001",
        procedure_name="Blank admin release reason",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        target = _release_preview_target_for_task(session, task)

    _login(client, username="admin", password="admin-password")
    command_target = _release_command_target_for_preview(client, task_id=task_id, target=target)
    release_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release",
        json={"target": command_target, "reason": "   "},
    )

    assert release_response.status_code == 422, release_response.text


def test_secondary_reviewer_must_attest_before_starting_task(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2026, 3, 28, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-attest",
        start=block_start,
        end=datetime(2026, 4, 3, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_attest_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "ATTEST-001",
                "patient_first_name": "Taylor",
                "patient_last_name": "Review",
                "procedure_date": "2026-03-29",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Eligibility review attestation case",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _complete_anes_a_setup(client, app, case_id=case_id)

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    with app.state.session_factory() as session:
        b_task = _anes_task(session, case_id, StudyRole.B)
        b_task_id = _task_public_id_for(session, b_task)
        reviewer = session.get(User, b_task.assignee_user_id)
        assert reviewer is not None

    _login(client, username=reviewer.username, password=_reviewer_password(reviewer.username))
    blocked_response = _post_task_workflow_command(
        client,
        app,
        b_task_id,
        command_type="TASK_PLAN_COMPLETE",
        expected_draft_version="current",
        plan_text="Plan attempt before attestation",
        timer_events=[
            _workflow_timer_event(
                TaskEventType.TASK_STARTED,
                raw_elapsed_seconds=3,
                system_active_seconds=3,
                metadata={"source": "pre-attestation"},
            )
        ],
        expect_completed=False,
    )
    _assert_workflow_command_rejected(blocked_response)

    attestation_response = _post_reviewer_eligibility_workflow_command(
        client,
        app,
        b_task_id,
        role=StudyRole.B,
        decision="attested_eligible",
    )
    attestation_result = _workflow_command_result(attestation_response)
    assert attestation_result["reviewer_eligibility_status"] == "attested_eligible"
    assert attestation_result["task_released"] is False
    _start_task_activity(
        client,
        app,
        b_task_id,
        metadata_source="post-attestation",
    )

    with app.state.session_factory() as session:
        assignment = session.exec(
            select(AssignmentDecision).where(
                AssignmentDecision.case_id == _case_uuid(session, case_id),
                AssignmentDecision.role == StudyRole.B,
                sql_attr(AssignmentDecision.released_at).is_(None),
            )
        ).first()
        assert assignment is not None
        assert assignment.reviewer_eligibility_status == ReviewerEligibilityStatus.ATTESTED_ELIGIBLE
        assert assignment.reviewer_eligibility_recorded_at is not None


def test_secondary_reviewer_skip_releases_task_and_tracks_case_participant(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2026, 4, 4, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-skip",
        start=block_start,
        end=datetime(2026, 4, 10, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_skip_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "SKIP-001",
                "patient_first_name": "Morgan",
                "patient_last_name": "Conflict",
                "procedure_date": "2026-04-05",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Reviewer skip case",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _complete_anes_a_setup(client, app, case_id=case_id)

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    with app.state.session_factory() as session:
        b_task = _anes_task(session, case_id, StudyRole.B)
        b_task_id = _task_public_id_for(session, b_task)
        original_reviewer = session.get(User, b_task.assignee_user_id)
        assert original_reviewer is not None
        original_assignment = session.exec(
            select(AssignmentDecision)
            .where(
                AssignmentDecision.case_id == _case_uuid(session, case_id),
                AssignmentDecision.role == StudyRole.B,
                sql_attr(AssignmentDecision.released_at).is_(None),
            )
            .order_by(sql_attr(AssignmentDecision.decided_at).desc())
        ).first()
        assert original_assignment is not None

    _login(
        client,
        username=original_reviewer.username,
        password=_reviewer_password(original_reviewer.username),
    )
    skip_response = _post_reviewer_eligibility_workflow_command(
        client,
        app,
        b_task_id,
        role=StudyRole.B,
        decision="declined_prior_care",
        reason="I previously cared for this patient.",
    )
    skip_result = _workflow_command_result(skip_response)
    assert skip_result["reviewer_eligibility_status"] == "declined_prior_care"
    assert skip_result["task_released"] is True

    with app.state.session_factory() as session:
        released_task = _anes_task(session, case_id, StudyRole.B)
        case_uuid = str(_case_uuid(session, case_id))
        released_assignment = session.exec(
            select(AssignmentDecision)
            .where(
                AssignmentDecision.case_id == _case_uuid(session, case_id),
                AssignmentDecision.role == StudyRole.B,
            )
            .order_by(sql_attr(AssignmentDecision.decided_at).desc())
        ).first()
        draft = session.exec(
            select(BlockPlanningDraft).where(BlockPlanningDraft.block_id == block_id)
        ).first()
        participant = session.exec(
            select(CaseParticipant).where(
                CaseParticipant.case_id == _case_uuid(session, case_id),
                CaseParticipant.user_id == original_reviewer.id,
                sql_attr(CaseParticipant.removed_at).is_(None),
            )
        ).first()
        assignment_drafts = session.exec(
            select(TaskDraft).where(TaskDraft.task_id == released_task.id)
        ).all()
        release_events = session.exec(
            select(TaskEvent)
            .where(TaskEvent.task_id == released_task.id)
            .order_by(sql_attr(TaskEvent.occurred_at))
        ).all()

    assert released_task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert released_task.assignee_user_id is None
    assert assignment_drafts == []
    assert released_assignment is not None
    assert (
        released_assignment.reviewer_eligibility_status
        == ReviewerEligibilityStatus.DECLINED_PRIOR_CARE
    )
    assert released_assignment.released_at is not None
    assert released_assignment.override_reason == "reviewer_prior_patient_care"
    assert participant is not None
    assert draft is not None
    assert str(original_reviewer.id) in draft.exclusions_json.get(case_uuid, {}).get(
        "anes_b_evaluation", []
    )
    paused_event = next(
        event for event in release_events if event.event_type == TaskEventType.TASK_PAUSED
    )
    released_event = next(
        event for event in release_events if event.event_type == TaskEventType.TASK_RELEASED
    )
    assert paused_event.payload_json["metadata"] == {"reason": "task_reassigned"}
    assert paused_event.occurred_at <= released_event.occurred_at

    _login(client, username="admin", password="admin-password")
    _publish_assignment_preview(client, block_id)

    with app.state.session_factory() as session:
        reassigned_task = _anes_task(session, case_id, StudyRole.B)
        assignments = session.exec(
            select(AssignmentDecision)
            .where(
                AssignmentDecision.case_id == _case_uuid(session, case_id),
                AssignmentDecision.role == StudyRole.B,
            )
            .order_by(sql_attr(AssignmentDecision.decided_at))
        ).all()

    assert reassigned_task.assignee_user_id is not None
    assert reassigned_task.assignee_user_id != original_reviewer.id
    assert reassigned_task.status == TaskStatus.TASK_ASSIGNED
    assert len(assignments) == 2
    assert assignments[0].id == original_assignment.id
    assert assignments[1].replaces_assignment_id == assignments[0].id


def test_secondary_reviewer_can_decline_for_insufficient_expertise(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2026, 4, 11, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-expertise-skip",
        start=block_start,
        end=datetime(2026, 4, 17, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_expertise_skip_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "EXPERTISE-001",
                "patient_first_name": "Taylor",
                "patient_last_name": "Specialty",
                "procedure_date": "2026-04-12",
                "surgical_specialty": "Cardiothoracic & Vascular Surgery",
                "procedure_name": "Open heart bypass case",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _complete_anes_a_setup(client, app, case_id=case_id)

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    with app.state.session_factory() as session:
        b_task = _anes_task(session, case_id, StudyRole.B)
        b_task_id = _task_public_id_for(session, b_task)
        original_reviewer = session.get(User, b_task.assignee_user_id)
        assert original_reviewer is not None

    _login(
        client,
        username=original_reviewer.username,
        password=_reviewer_password(original_reviewer.username),
    )
    decline_reason = "I rarely do open heart bypass cases and lack adequate expertise."
    skip_response = _post_reviewer_eligibility_workflow_command(
        client,
        app,
        b_task_id,
        role=StudyRole.B,
        decision="declined_insufficient_expertise",
        reason=decline_reason,
    )
    skip_result = _workflow_command_result(skip_response)
    assert skip_result["reviewer_eligibility_status"] == ("declined_insufficient_expertise")
    assert skip_result["task_released"] is True

    with app.state.session_factory() as session:
        released_task = _anes_task(session, case_id, StudyRole.B)
        released_assignment = session.exec(
            select(AssignmentDecision)
            .where(
                AssignmentDecision.case_id == _case_uuid(session, case_id),
                AssignmentDecision.role == StudyRole.B,
            )
            .order_by(sql_attr(AssignmentDecision.decided_at).desc())
        ).first()
        participant = session.exec(
            select(CaseParticipant).where(
                CaseParticipant.case_id == _case_uuid(session, case_id),
                CaseParticipant.user_id == original_reviewer.id,
                sql_attr(CaseParticipant.removed_at).is_(None),
            )
        ).first()
        queue_item = session.exec(
            select(AssignmentQueueItem).where(AssignmentQueueItem.task_id == released_task.id)
        ).first()
        restriction = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == _case_uuid(session, case_id),
                TaskAssignmentRestriction.restricted_user_id == original_reviewer.id,
                TaskAssignmentRestriction.status == TaskRestrictionStatus.ACTIVE,
            )
        ).first()
        case_record = session.get(Case, _case_uuid(session, case_id))
        assert case_record is not None
        patient_care_excluded_ids = patient_care_exposure_excluded_user_ids(
            session,
            case=case_record,
        )

    assert released_task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert released_task.assignee_user_id is None
    assert released_assignment is not None
    assert released_assignment.reviewer_eligibility_status == (
        ReviewerEligibilityStatus.DECLINED_INSUFFICIENT_EXPERTISE
    )
    assert released_assignment.reviewer_eligibility_note == decline_reason
    assert released_assignment.override_reason == "reviewer_insufficient_expertise"
    assert participant is None
    assert queue_item is not None
    assert queue_item.reason == AssignmentQueueReason.INSUFFICIENT_EXPERTISE_RELEASED
    assert restriction is not None
    assert restriction.reason_note == decline_reason
    assert original_reviewer.id not in patient_care_excluded_ids


def test_secondary_reviewer_skip_can_restrict_existing_c_task_after_subset_flag_changes(
    app_client_all_selected,
) -> None:
    app, client, _settings = app_client_all_selected
    _set_runtime_goal_counts(
        client,
        component_1_goal_cases=1,
        component_4_goal_cases=1,
        reason="force_existing_c_task_restriction_case",
    )
    block_start = datetime(2026, 4, 18, 0, 0, tzinfo=UTC)
    _create_block(
        client,
        block_id="block-existing-c-task-restriction",
        start=block_start,
        end=datetime(2026, 4, 24, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="existing_c_task_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "EXISTING-C-001",
                "patient_first_name": "Olivia",
                "patient_last_name": "Bennett",
                "procedure_date": "2026-04-19",
                "surgical_specialty": "Cardiothoracic & Vascular Surgery",
                "procedure_name": "Coronary Artery Bypass",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _post_anes_a_initial_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        plan_text="Initial anesthetic plan",
    )
    chat_response = _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )
    assert _workflow_command_result(chat_response)["subset_selected"] is True

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        c_task = (
            session.exec(select(Task).where(Task.case_id == case.id, Task.role == StudyRole.C))
            .unique()
            .first()
        )
        if c_task is None:
            c_task = Task(case_id=case.id, role=StudyRole.C)
            session.add(c_task)
            session.flush()
        original_reviewer = session.exec(select(User).where(User.username == "rater2")).one()
        assignment, _artifact = _ensure_current_assignment_artifact_for_task(
            session,
            task=c_task,
            assigned_user_id=original_reviewer.id,
            decided_at=datetime.now(UTC),
        )
        assignment.decided_by_user_id = original_reviewer.id
        assignment.published_at = datetime.now(UTC)
        assignment.override_reason = "test_existing_assignment"
        session.add(assignment)
        c_task.assignee_user_id = original_reviewer.id
        c_task.status = TaskStatus.TASK_ASSIGNED
        session.add(c_task)
        c_task_id = _task_public_id_for(session, c_task)
        assert original_reviewer is not None
        case.subset_selected = False
        session.add(case)
        session.commit()

    _login(
        client,
        username=original_reviewer.username,
        password=_reviewer_password(original_reviewer.username),
    )
    decline_reason = "This cardiac case is outside my current scope of practice."
    skip_response = _post_reviewer_eligibility_workflow_command(
        client,
        app,
        c_task_id,
        role=StudyRole.C,
        decision="declined_insufficient_expertise",
        reason=decline_reason,
    )
    assert _workflow_command_result(skip_response)["task_released"] is True

    with app.state.session_factory() as session:
        released_task = _anes_task(session, case_id, StudyRole.C)
        restriction = session.exec(
            select(TaskAssignmentRestriction).where(
                TaskAssignmentRestriction.case_id == _case_uuid(session, case_id),
                TaskAssignmentRestriction.role == StudyRole.C,
                TaskAssignmentRestriction.restricted_user_id == original_reviewer.id,
                TaskAssignmentRestriction.status == TaskRestrictionStatus.ACTIVE,
            )
        ).first()
        queue_item = session.exec(
            select(AssignmentQueueItem).where(AssignmentQueueItem.task_id == released_task.id)
        ).first()

    assert released_task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert released_task.assignee_user_id is None
    assert restriction is not None
    assert restriction.reason_note == decline_reason
    assert queue_item is not None
    assert queue_item.reason == AssignmentQueueReason.INSUFFICIENT_EXPERTISE_RELEASED


def test_release_preview_for_secondary_task_is_task_scoped_and_rejects_anes_a(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 24, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-preview",
        start=block_start,
        end=datetime(2030, 3, 30, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_preview_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PREVIEW0001",
                "procedure_date": "2030-03-25",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Preview release case",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _complete_anes_a_setup(client, app, case_id=case_id)

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    with app.state.session_factory() as session:
        b_task = _anes_task(session, case_id, StudyRole.B)
        a_task = _anes_task(session, case_id, StudyRole.A)
        b_task_id = _task_public_id_for(session, b_task)
        a_task_id = _task_public_id_for(session, a_task)
        b_target = _release_preview_target_for_task(session, b_task)
        a_target = {
            "task_id": a_task_id,
            "task_uuid": str(a_task.id),
            "role": "A",
            "assignment_decision_id": str(uuid4()),
            "task_work_artifact_id": str(uuid4()),
            "assignee_user_id": str(uuid4()),
        }

    preview_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{b_task_id}/release/preview",
        json={"target": b_target},
    )
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()["preview"]
    assert preview["affected_task_count"] == 1
    assert len(preview["affected_tasks"]) == 1
    assert preview["affected_tasks"][0]["task_id"] == b_task_id
    assert preview["release_action"]["kind"] == "enabled"
    assert preview["release_action"]["task_id"] == b_task_id
    assert preview["release_action"]["restriction_effects"] == preview["restriction_effects"]
    assert preview["command_target"]["task_id"] == b_task_id
    assert preview["command_target"]["authority_key"]
    assert preview["restriction_effects"]["will_ensure_restrictions"] is True
    assert preview["restriction_effects"]["ensure_count"] == 1
    assert preview["restriction_effects"]["create_new_count"] == 1
    assert preview["restriction_effects"]["reuse_existing_count"] == 0

    anes_a_preview_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{a_task_id}/release/preview",
        json={"target": a_target},
    )
    assert anes_a_preview_response.status_code == 422, anes_a_preview_response.text
    assert any(
        tuple(error.get("loc", ())) == ("body", "target", "role")
        and error.get("type") == "literal_error"
        for error in anes_a_preview_response.json()["detail"]
    )

    anes_a_release_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{a_task_id}/release",
        json={"target": a_target, "reason": "Should reject Anes-A generic release"},
    )
    assert anes_a_release_response.status_code == 422, anes_a_release_response.text
    assert any(
        tuple(error.get("loc", ())) == ("body", "target", "role")
        and error.get("type") == "literal_error"
        for error in anes_a_release_response.json()["detail"]
    )


def test_admin_generic_release_rejects_stale_single_target_identity(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-admin-release-stale-target",
        patient_mrn="ADMIN-REL-STALE-TARGET",
        procedure_name="Admin release stale target",
    )

    with app.state.session_factory() as session:
        b_task = _task_record(session, task_id)
        a_task = _anes_task(session, case_id, StudyRole.A)
        target = _release_preview_target_for_task(session, b_task)
        path_mismatch_target = {**target, "task_id": _task_public_id_for(session, a_task)}
        stale_uuid_target = {**target, "task_uuid": str(uuid4())}
        stale_role_target = {**target, "role": "C"}

    _login(client, username="admin", password="admin-password")
    command_target = _release_command_target_for_preview(client, task_id=task_id, target=target)
    stale_pairs = [
        (path_mismatch_target, {**command_target, "task_id": path_mismatch_target["task_id"]}),
        (stale_uuid_target, {**command_target, "task_uuid": stale_uuid_target["task_uuid"]}),
        (stale_role_target, {**command_target, "role": stale_role_target["role"]}),
    ]
    for preview_target, release_target in stale_pairs:
        preview_response = client.post(
            f"/api/admin/task-workspace/live/tasks/{task_id}/release/preview",
            json={"target": preview_target},
        )
        assert preview_response.status_code == 409, preview_response.text
        assert "authoritative" in preview_response.json()["detail"].lower()

        release_response = client.post(
            f"/api/admin/task-workspace/live/tasks/{task_id}/release",
            json={
                "target": release_target,
                "reason": "Reject stale single release target",
            },
        )
        assert release_response.status_code == 409, release_response.text
        assert "authoritative" in release_response.json()["detail"].lower()


def test_admin_generic_release_rejects_closed_tasks(app_client) -> None:
    app, client, _settings = app_client
    block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-admin-release-closed",
        patient_mrn="ADMIN-REL-CLOSED",
        procedure_name="Admin release closed task",
    )

    with app.state.session_factory() as session:
        b_task = _task_record(session, task_id)
        assert b_task is not None
        target = _release_preview_target_for_task(session, b_task)
    _login(client, username="admin", password="admin-password")
    command_target = _release_command_target_for_preview(client, task_id=task_id, target=target)

    with app.state.session_factory() as session:
        b_task = _task_record(session, task_id)
        assert b_task is not None
        artifact = _task_work_artifact_record(session, b_task)
        b_task.status = TaskStatus.TASK_LOCKED
        artifact.status = TaskWorkArtifactStatus.LOCKED
        artifact.locked_at = datetime(2030, 3, 15, 18, 0, tzinfo=UTC)
        session.add(b_task)
        session.add(artifact)
        session.commit()

    list_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}&role=B"
    )
    assert list_response.status_code == 200, list_response.text
    matching_item = next(
        item for item in list_response.json()["items"] if item["current"]["task_id"] == task_id
    )
    assert "release_action" not in matching_item
    assert "release_eligibility" not in matching_item
    assert "admin_action_status" not in matching_item
    assert "needs_admin_action" not in matching_item
    expected_disabled_release_action = {
        "kind": "disabled",
        "task_id": task_id,
        "task_uuid": matching_item["current"]["task_uuid"],
        "role": "B",
        "assignment_decision_id": target["assignment_decision_id"],
        "task_work_artifact_id": target["task_work_artifact_id"],
        "assignee_user_id": target["assignee_user_id"],
        "authority_key": None,
        "reason_code": "task_terminal",
        "reason": None,
    }
    assert matching_item["lifecycle"]["release_action"] == expected_disabled_release_action

    detail_response = client.get(f"/api/admin/task-workspace/live/tasks/{task_id}/detail")
    assert detail_response.status_code == 200, detail_response.text
    detail_payload = detail_response.json()
    assert "release_action" not in detail_payload
    assert "release_eligibility" not in detail_payload
    assert detail_payload["lifecycle"]["release_action"] == expected_disabled_release_action
    assert detail_payload["lifecycle"]["finding_summary"] == {
        "status": "none",
        "primary_code": None,
        "categories": [],
    }
    detail_card = _workspace_case_task_card(detail_payload["case"], "B")
    assert "release_action" not in detail_card
    assert "release_eligibility" not in detail_card

    case_list_response = client.get(f"/api/admin/cases?page=1&page_size=50&block_id={block_id}")
    assert case_list_response.status_code == 200, case_list_response.text
    case_list_item = next(
        item for item in case_list_response.json()["items"] if item["case_id"] == case_id
    )
    assert "release_action" not in _workspace_case_task_card(case_list_item, "B")
    assert "release_eligibility" not in _workspace_case_task_card(case_list_item, "B")

    case_detail_response = client.get(f"/api/admin/cases/{case_id}")
    assert case_detail_response.status_code == 200, case_detail_response.text
    case_detail_payload = case_detail_response.json()
    case_detail_b_card = _workspace_case_task_card(case_detail_payload["case"], "B")
    assert "release_action" not in case_detail_b_card
    assert "release_eligibility" not in case_detail_b_card
    b_detail = next(
        detail
        for detail in case_detail_payload["task_details"]
        if detail["task_key"] == "anes_b_evaluation"
    )
    assert "release_action" not in b_detail
    assert "release_eligibility" not in b_detail
    assert b_detail["lifecycle"]["release_action"] == expected_disabled_release_action

    preview_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release/preview",
        json={"target": target},
    )
    assert preview_response.status_code == 409, preview_response.text
    assert "eligible for generic release" in preview_response.json()["detail"].lower()

    release_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release",
        json={"target": command_target, "reason": "Should reject closed task release"},
    )
    assert release_response.status_code == 409, release_response.text
    assert "eligible for generic release" in release_response.json()["detail"].lower()


def test_admin_generic_release_rejects_unresolved_assignment_concern(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="block-admin-release-blocked",
        patient_mrn="ADMIN-REL-BLOCKED",
        procedure_name="Admin release blocked by challenge",
    )

    with app.state.session_factory() as session:
        b_task = _task_record(session, task_id)
        assert b_task is not None
        reviewer_user_id = b_task.assignee_user_id
        assert reviewer_user_id is not None
        target = _release_preview_target_for_task(session, b_task)

    _login(client, username="admin", password="admin-password")
    command_target = _release_command_target_for_preview(client, task_id=task_id, target=target)
    client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(reviewer_user_id)},
    ).raise_for_status()

    preview_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release/preview",
        json={"target": target},
    )
    assert preview_response.status_code == 409, preview_response.text
    assert "assignment concern" in preview_response.json()["detail"].lower()

    release_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release",
        json={"target": command_target, "reason": "Should be blocked by unresolved challenge"},
    )
    assert release_response.status_code == 409, release_response.text
    assert "assignment concern" in release_response.json()["detail"].lower()


def test_participant_addition_to_locked_task_records_protocol_deviation(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2026, 4, 11, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-protocol-deviation",
        start=block_start,
        end=datetime(2026, 4, 17, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        reason="block_protocol_deviation_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PROTOCOL-DEV-001",
                "patient_first_name": "Bailey",
                "patient_last_name": "Locked",
                "procedure_date": "2026-04-12",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Protocol deviation example",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _complete_anes_a_setup(client, app, case_id=case_id)

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        task_public_id = _task_public_id_for(session, task)
        reviewer_user_id = task.assignee_user_id
        assert reviewer_user_id is not None
        artifact = _task_work_artifact_record(session, task)
        locked_at = datetime.now(UTC) - timedelta(minutes=5)
        task.status = TaskStatus.TASK_LOCKED
        artifact.status = TaskWorkArtifactStatus.LOCKED
        artifact.task_step = "submitted"
        artifact.submitted_at = locked_at
        artifact.locked_at = locked_at
        session.add(task)
        session.add(artifact)
        session.commit()

    add_participant_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(reviewer_user_id)},
    )
    assert add_participant_response.status_code == 200, add_participant_response.text
    participants = add_participant_response.json()["case_detail"]["participants"]
    assert participants["protocol_deviation_count"] == 1
    assert participants["active_assignment_concerns"] == []

    live_assignments_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}&role=B&assignment_attention_state=protocol_deviation"
    )
    assert live_assignments_response.status_code == 200, live_assignments_response.text
    deviation_row = next(
        item
        for item in live_assignments_response.json()["items"]
        if item["current"]["task_id"] == task_public_id
    )
    assert deviation_row["has_protocol_deviation"] is True
    assert deviation_row["assignment_attention_state"] == "protocol_deviation"

    with app.state.session_factory() as session:
        system_events = session.exec(
            select(SystemEvent).where(
                SystemEvent.case_id == _case_uuid(session, case_id),
                SystemEvent.task_id == task.id,
                SystemEvent.event_type == SystemEventType.PROTOCOL_DEVIATION_RECORDED,
            )
        ).all()
        notifications = session.exec(
            select(AdminNotification).where(AdminNotification.category == "protocol_deviation")
        ).all()

    assert system_events
    assert notifications
    assert all(
        (notification.action_path or "").startswith("/admin/cases?")
        and "view=task" in (notification.action_path or "")
        and "mode=live" in (notification.action_path or "")
        for notification in notifications
    )
