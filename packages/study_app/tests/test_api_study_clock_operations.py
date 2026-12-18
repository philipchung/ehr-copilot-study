# ruff: noqa: F403,F405,I001

import time
from uuid import uuid4

from study_app.services.block_timing import study_block_window

from .api_helpers import *


def _wait_for_no_active_jobs(app, *, timeout_seconds: float = 5.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        with app.state.session_factory() as session:
            jobs = session.exec(select(BackgroundJob)).all()
        if not any(str(job.status) in {"pending", "running"} for job in jobs):
            return
        time.sleep(0.05)
    raise AssertionError("Timed out waiting for background jobs to finish.")


def _runtime_settings_expected_updated_at(client) -> str:
    response = client.get("/api/admin/operations/runtime-settings")
    response.raise_for_status()
    return response.json()["settings"]["updated_at"]


def _post_anes_a_workflow_command(
    app,
    client,
    *,
    case_id: str,
    command_type: str,
    payload: dict,
):
    task_id = _case_role_task_public_id(app, case_id=case_id, role=StudyRole.A)
    return _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type=command_type,
        command_id=f"study-clock-{uuid4()}",
        expected_draft_version=payload.get("draft_version"),
        form_json=payload.get("form_json", {}),
        plan_text=payload.get("plan_text", ""),
        timer_snapshot=payload.get("timer_snapshot"),
    )


def test_overdue_scan_escalates_after_due_date(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2026, 3, 28, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-overdue-escalation",
        start=block_start,
        end=datetime(2026, 4, 3, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_overdue_escalation_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "55555",
                "procedure_date": "2026-03-29",
                "surgical_specialty": "Neurosurgery",
                "procedure_name": "Craniotomy",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _post_anes_a_workflow_command(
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
            "plan_text": "Initial anesthetic plan",
        },
    )
    _post_anes_a_workflow_command(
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

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)
    overdue_reference_time = _get_effective_study_clock_utc(client)

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        task.due_at = overdue_reference_time - timedelta(days=15)
        session.add(task)
        session.commit()

    queue_response = client.post("/api/jobs/overdue-scan")
    assert queue_response.status_code == 202, queue_response.text
    run_response = client.post("/api/jobs/run-pending")
    assert run_response.status_code == 200, run_response.text
    assert run_response.json()["processed"] >= 1

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)

    assert task.status == TaskStatus.TASK_OVERDUE_ESCALATED


def test_login_and_me_include_study_clock_flags(app_client) -> None:
    app, client, _settings = app_client
    runtime_settings_before = _runtime_settings_state(app)
    login_response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "admin-password"},
    )
    assert login_response.status_code == 200, login_response.text
    assert login_response.json()["study_clock_available"] is True
    assert login_response.json()["study_clock_active"] is False
    assert login_response.json()["study_clock_effective_now_utc"] is None
    assert login_response.json()["study_clock_real_now_utc"] is None
    assert login_response.json()["display_timezone"] is None
    assert login_response.json()["study_timezone"] == "America/Los_Angeles"

    me_response = client.get("/api/me")
    assert me_response.status_code == 200, me_response.text
    assert me_response.json()["study_clock_available"] is True
    assert me_response.json()["study_clock_active"] is False
    assert me_response.json()["study_clock_effective_now_utc"] is None
    assert me_response.json()["study_clock_real_now_utc"] is None
    assert me_response.json()["display_timezone"] is None
    assert me_response.json()["study_timezone"] == "America/Los_Angeles"

    assert _runtime_settings_state(app) == runtime_settings_before

    _set_study_clock(
        client,
        override_utc=datetime(2030, 3, 5, 12, 0, tzinfo=UTC),
        reason="test_auth_summary_clock_fields",
    )
    active_me_response = client.get("/api/me")
    assert active_me_response.status_code == 200, active_me_response.text
    assert active_me_response.json()["study_clock_active"] is True
    assert active_me_response.json()["study_clock_effective_now_utc"].startswith(
        "2030-03-05T12:00:00"
    )
    assert active_me_response.json()["study_clock_real_now_utc"] is not None


def test_study_clock_is_unavailable_outside_dev_and_test(production_app_client) -> None:
    _app, client, _settings = production_app_client
    login_response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "admin-password"},
        headers={"X-Study-App-CSRF": "1"},
    )
    assert login_response.status_code == 200, login_response.text
    assert login_response.json()["study_clock_available"] is False
    assert login_response.json()["study_clock_active"] is False
    assert login_response.json()["study_clock_effective_now_utc"] is None
    assert login_response.json()["study_clock_real_now_utc"] is None
    assert login_response.json()["display_timezone"] is None
    assert login_response.json()["study_timezone"] == "America/Los_Angeles"

    me_response = client.get("/api/me")
    assert me_response.status_code == 200, me_response.text
    assert me_response.json()["study_clock_available"] is False
    assert me_response.json()["study_clock_active"] is False
    assert me_response.json()["study_clock_effective_now_utc"] is None
    assert me_response.json()["study_clock_real_now_utc"] is None
    assert me_response.json()["display_timezone"] is None
    assert me_response.json()["study_timezone"] == "America/Los_Angeles"

    get_response = client.get("/api/admin/operations/study-clock")
    assert get_response.status_code == 200, get_response.text
    assert get_response.json()["clock"]["available"] is False
    assert get_response.json()["clock"]["active"] is False

    update_response = client.put(
        "/api/admin/operations/study-clock",
        json={
            "override_utc": datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
            .isoformat()
            .replace("+00:00", "Z"),
            "reason": "unsupported env",
        },
        headers={"X-Study-App-CSRF": "1"},
    )
    assert update_response.status_code == 400, update_response.text
    assert (
        update_response.json()["detail"]
        == "Study Clock is available only in development and test environments."
    )


def test_study_clock_set_advance_reset_and_forward_only(app_client) -> None:
    app, client, _settings = app_client
    block_id = _create_block(
        client,
        block_id="study-clock-block",
        start=datetime(2030, 3, 1, 0, 0, tzinfo=UTC),
        end=datetime(2030, 3, 7, 23, 59, tzinfo=UTC),
    )

    _login(client, username="admin", password="admin-password")

    initial_response = client.get("/api/admin/operations/study-clock")
    assert initial_response.status_code == 200, initial_response.text
    assert initial_response.json()["clock"]["available"] is True
    assert initial_response.json()["clock"]["active"] is False

    set_response = _set_study_clock(
        client,
        override_utc=datetime(2030, 3, 5, 12, 0, tzinfo=UTC),
    )
    assert set_response.json()["clock"]["active"] is True
    assert set_response.json()["clock"]["effective_now_utc"].startswith("2030-03-05T12:00:00")
    assert set_response.json()["reconciliation"]["closed_blocks"] == 1
    assert set_response.json()["reconciliation"]["created_blocks"] == 0

    backward_response = client.put(
        "/api/admin/operations/study-clock",
        json={
            "override_utc": "2030-03-04T12:00:00Z",
            "reason": "backward_should_fail",
        },
    )
    assert backward_response.status_code == 400, backward_response.text
    assert "forward" in backward_response.json()["detail"].lower()

    advance_response = _advance_study_clock(client, minutes=72 * 60)
    assert advance_response.json()["clock"]["effective_now_utc"].startswith("2030-03-08T12:00:00")
    assert advance_response.json()["reconciliation"]["closed_blocks"] == 1
    assert advance_response.json()["reconciliation"]["created_blocks"] == 1

    with app.state.session_factory() as session:
        block = session.get(StudyBlock, block_id)
        assert block is not None
        next_open_block = session.exec(
            select(StudyBlock)
            .where(StudyBlock.phase == BlockStatus.PHASE_1_ACTIVE)
            .order_by(sql_attr(StudyBlock.start_at).desc())
        ).first()

    assert block.phase == BlockStatus.COMPLETE
    assert next_open_block is not None
    assert next_open_block.id != block_id

    reset_response = _reset_study_clock(client)
    assert reset_response.json()["clock"]["active"] is False

    with app.state.session_factory() as session:
        block = session.get(StudyBlock, block_id)
        assert block is not None
        next_open_block = session.exec(
            select(StudyBlock)
            .where(StudyBlock.phase == BlockStatus.PHASE_1_ACTIVE)
            .order_by(sql_attr(StudyBlock.start_at).desc())
        ).first()

    assert block.phase == BlockStatus.COMPLETE
    assert next_open_block is not None


def test_study_clock_advance_respects_two_day_block_cadence(two_day_block_app_client) -> None:
    app, client, settings = two_day_block_app_client
    anchor = datetime(2030, 4, 10, 12, 0, tzinfo=UTC)
    block_start, block_end = study_block_window(anchor, settings=settings)
    block_id = _create_block(
        client,
        block_id="two-day-block",
        start=block_start,
        end=block_end,
    )

    _login(client, username="admin", password="admin-password")
    _set_study_clock(client, override_utc=block_start + timedelta(hours=12))

    advance_response = _advance_study_clock(client, minutes=72 * 60)
    assert advance_response.status_code == 200, advance_response.text
    assert advance_response.json()["reconciliation"]["closed_blocks"] == 1
    assert advance_response.json()["reconciliation"]["created_blocks"] == 1

    expected_start, expected_end = study_block_window(
        block_start + timedelta(days=3),
        settings=settings,
    )

    with app.state.session_factory() as session:
        original_block = session.get(StudyBlock, block_id)
        assert original_block is not None
        next_open_block = session.exec(
            select(StudyBlock)
            .where(StudyBlock.phase == BlockStatus.PHASE_1_ACTIVE)
            .order_by(sql_attr(StudyBlock.start_at).desc())
        ).first()

    assert original_block.phase == BlockStatus.COMPLETE
    assert next_open_block is not None
    assert next_open_block.start_at == expected_start
    assert next_open_block.end_at == expected_end


def test_study_clock_progresses_overdue_statuses_without_job_queue(app_client) -> None:
    app, client, _settings = app_client
    block_id = _create_block(
        client,
        block_id="study-clock-overdue",
        start=datetime(2030, 4, 1, 0, 0, tzinfo=UTC),
        end=datetime(2030, 4, 7, 23, 59, tzinfo=UTC),
    )

    _login(client, username="admin", password="admin-password")
    _set_study_clock(client, override_utc=datetime(2030, 4, 2, 12, 0, tzinfo=UTC))

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "CLOCK-OVERDUE-001",
                "procedure_date": "2030-04-03",
                "surgical_specialty": "Neurosurgery",
                "procedure_name": "Clock overdue workflow",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _post_anes_a_workflow_command(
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
            "plan_text": "Initial anesthetic plan",
        },
    )
    _post_anes_a_workflow_command(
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

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        assert task.due_at == datetime(2030, 4, 9, 12, 0, tzinfo=UTC)
        assert task.status == TaskStatus.TASK_ASSIGNED

    warning_response = _advance_study_clock(client, minutes=14 * 24 * 60)
    assert warning_response.json()["reconciliation"]["warned_tasks"] >= 1

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        assert task.status == TaskStatus.TASK_OVERDUE_WARNING

    escalation_response = _advance_study_clock(client, minutes=7 * 24 * 60)
    assert escalation_response.json()["reconciliation"]["escalated_tasks"] >= 1

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.B)
        assert task.status == TaskStatus.TASK_OVERDUE_ESCALATED


def test_study_clock_progresses_assignment_concern_escalation_without_job_queue(app_client) -> None:
    _app, client, _settings = app_client
    _block_id, case_id, task_id, reviewer_username = _prepare_started_b_task(
        client.app,
        client,
        block_slug="study-clock-assignment-exposure",
        patient_mrn="CLOCK-FRESH-001",
        procedure_name="Clock reviewer exposure workflow",
    )

    _login(client, username="admin", password="admin-password")
    _set_study_clock(client, override_utc=datetime(2030, 5, 1, 9, 0, tzinfo=UTC))

    participant_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(_user_id_for_username(client.app, reviewer_username))},
    )
    assert participant_response.status_code == 200, participant_response.text
    active_challenge = participant_response.json()["case_detail"]["participants"][
        "active_assignment_concerns"
    ][0]
    assert (
        active_challenge["status"]
        == ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE.value
    )
    assert active_challenge["response_due_at"].startswith("2030-05-03T09:00:00")

    advance_response = _advance_study_clock(client, minutes=3 * 24 * 60)
    assert advance_response.json()["reconciliation"]["escalated_assignment_concerns"] >= 1

    with client.app.state.session_factory() as session:
        challenge = session.exec(
            select(ReviewerAssignmentConcern).where(
                ReviewerAssignmentConcern.task_id == _task_uuid(session, task_id)
            )
        ).one()

    assert challenge.status == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN


def test_study_clock_anchors_admin_progress_series(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    _set_study_clock(client, override_utc=datetime(2030, 6, 15, 12, 0, tzinfo=UTC))

    analytics_response = client.get("/api/admin/dashboard/analytics")
    assert analytics_response.status_code == 200, analytics_response.text
    analytics = analytics_response.json()
    assert analytics["completed_task_series"]["daily_28d"][-1]["label"] == "6/15"

    overview_response = client.get("/api/admin/dashboard/progress")
    assert overview_response.status_code == 200, overview_response.text
    overview = overview_response.json()
    assert overview["completed_task_series"]["daily"][-1]["label"] == "6/15"


def test_admin_progress_series_use_configured_study_timezone(app_client_new_york) -> None:
    _app, client, settings = app_client_new_york
    assert settings.default_timezone == "America/New_York"

    _login(client, username="admin", password="admin-password")
    _set_study_clock(client, override_utc=datetime(2030, 6, 15, 2, 30, tzinfo=UTC))

    analytics_response = client.get("/api/admin/dashboard/analytics")
    assert analytics_response.status_code == 200, analytics_response.text
    analytics = analytics_response.json()
    assert analytics["completed_task_series"]["daily_28d"][-1]["label"] == "6/14"

    overview_response = client.get("/api/admin/dashboard/progress")
    assert overview_response.status_code == 200, overview_response.text
    overview = overview_response.json()
    assert overview["completed_task_series"]["daily"][-1]["label"] == "6/14"


def test_admin_runtime_settings_and_path_testing(app_client, tmp_path) -> None:
    app, client, settings = app_client
    _login(client, username="admin", password="admin-password")
    runtime_settings_before_get = _runtime_settings_state(app)

    settings_response = client.get("/api/admin/operations/runtime-settings")
    assert settings_response.status_code == 200, settings_response.text
    assert settings_response.json()["settings"]["scheduler_enabled"] is True
    assert settings_response.json()["settings"]["component_1_goal_cases"] == 250
    assert settings_response.json()["settings"]["component_2_goal_cases"] == 60
    assert settings_response.json()["settings"]["component_3_goal_cases"] == 60
    assert settings_response.json()["settings"]["component_4_goal_cases"] == 60
    assert settings_response.json()["settings"]["personal_goal_anes_a_cases"] == 8
    assert settings_response.json()["settings"]["personal_goal_anes_b_cases"] == 8
    assert settings_response.json()["settings"]["personal_goal_anes_c_cases"] == 2
    assert settings_response.json()["settings"]["personal_goal_anes_d_cases"] == 2
    assert "future_auto_created_blocks_intake_enabled" not in settings_response.json()["settings"]
    intake_response = client.get("/api/admin/operations/anes-a-intake")
    assert intake_response.status_code == 200, intake_response.text
    assert intake_response.json()["future_auto_created_blocks_intake_enabled"] is True
    assert settings_response.json()["settings"]["primary_export_dir"] is None
    assert settings_response.json()["settings"]["secondary_export_dir"] is None
    assert settings_response.json()["settings"]["backup_dir"] is None
    assert settings_response.json()["settings"]["secondary_backup_dir"] is None
    assert settings_response.json()["settings"]["effective_primary_export_dir"] == str(
        settings.exports_dir
    )
    assert settings_response.json()["settings"]["effective_secondary_export_dir"] == (
        str(settings.secondary_export_dir) if settings.secondary_export_dir is not None else None
    )
    assert settings_response.json()["settings"]["effective_backup_dir"] == str(settings.backup_dir)
    assert settings_response.json()["settings"]["effective_secondary_backup_dir"] == (
        str(settings.secondary_backup_dir) if settings.secondary_backup_dir is not None else None
    )

    assert _runtime_settings_state(app) == runtime_settings_before_get
    expected_updated_at = settings_response.json()["settings"]["updated_at"]

    patch_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "scheduler_enabled": False,
            "component_1_goal_cases": 210,
            "component_2_goal_cases": 65,
            "component_3_goal_cases": 66,
            "component_4_goal_cases": 67,
            "personal_goal_anes_a_cases": 14,
            "personal_goal_anes_b_cases": 4,
            "personal_goal_anes_c_cases": 5,
            "personal_goal_anes_d_cases": 6,
            "primary_export_dir": str((tmp_path / "exports").resolve()),
            "secondary_export_dir": str((tmp_path / "secondary-exports").resolve()),
            "backup_dir": str((tmp_path / "backups").resolve()),
            "secondary_backup_dir": str((tmp_path / "secondary-backups").resolve()),
            "expected_updated_at": expected_updated_at,
            "reason": "test_update",
        },
    )
    assert patch_response.status_code == 200, patch_response.text
    assert patch_response.json()["settings"]["scheduler_enabled"] is False
    assert patch_response.json()["settings"]["component_1_goal_cases"] == 210
    assert patch_response.json()["settings"]["component_2_goal_cases"] == 65
    assert patch_response.json()["settings"]["component_3_goal_cases"] == 66
    assert patch_response.json()["settings"]["component_4_goal_cases"] == 67
    assert patch_response.json()["settings"]["personal_goal_anes_a_cases"] == 14
    assert patch_response.json()["settings"]["personal_goal_anes_b_cases"] == 4
    assert patch_response.json()["settings"]["personal_goal_anes_c_cases"] == 5
    assert patch_response.json()["settings"]["personal_goal_anes_d_cases"] == 6
    assert "future_auto_created_blocks_intake_enabled" not in patch_response.json()["settings"]
    assert patch_response.json()["settings"]["secondary_export_dir"] == str(
        (tmp_path / "secondary-exports").resolve()
    )
    assert patch_response.json()["settings"]["secondary_backup_dir"] == str(
        (tmp_path / "secondary-backups").resolve()
    )
    expected_updated_at = patch_response.json()["settings"]["updated_at"]

    personal_only_patch_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "personal_goal_anes_a_cases": 0,
            "personal_goal_anes_b_cases": 0,
            "expected_updated_at": expected_updated_at,
            "reason": "disable_personal_goals",
        },
    )
    assert personal_only_patch_response.status_code == 200, personal_only_patch_response.text
    assert personal_only_patch_response.json()["settings"]["personal_goal_anes_a_cases"] == 0
    assert personal_only_patch_response.json()["settings"]["personal_goal_anes_b_cases"] == 0
    assert personal_only_patch_response.json()["settings"]["personal_goal_anes_c_cases"] == 5
    assert personal_only_patch_response.json()["settings"]["personal_goal_anes_d_cases"] == 6
    assert (
        "future_auto_created_blocks_intake_enabled"
        not in personal_only_patch_response.json()["settings"]
    )
    assert personal_only_patch_response.json()["settings"]["component_1_goal_cases"] == 210
    assert personal_only_patch_response.json()["settings"]["component_2_goal_cases"] == 65
    assert personal_only_patch_response.json()["settings"]["component_3_goal_cases"] == 66
    assert personal_only_patch_response.json()["settings"]["component_4_goal_cases"] == 67
    expected_updated_at = personal_only_patch_response.json()["settings"]["updated_at"]

    study_only_patch_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "component_1_goal_cases": 333,
            "component_4_goal_cases": 77,
            "expected_updated_at": expected_updated_at,
            "reason": "study_goal_partial_update",
        },
    )
    assert study_only_patch_response.status_code == 200, study_only_patch_response.text
    assert study_only_patch_response.json()["settings"]["component_1_goal_cases"] == 333
    assert study_only_patch_response.json()["settings"]["component_4_goal_cases"] == 77
    assert study_only_patch_response.json()["settings"]["personal_goal_anes_a_cases"] == 0
    assert study_only_patch_response.json()["settings"]["personal_goal_anes_b_cases"] == 0
    assert study_only_patch_response.json()["settings"]["personal_goal_anes_c_cases"] == 5
    assert study_only_patch_response.json()["settings"]["personal_goal_anes_d_cases"] == 6
    expected_updated_at = study_only_patch_response.json()["settings"]["updated_at"]

    invalid_component_goal_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "component_1_goal_cases": 0,
            "expected_updated_at": expected_updated_at,
            "reason": "reject_zero_component_goal",
        },
    )
    assert invalid_component_goal_response.status_code == 422, invalid_component_goal_response.text

    invalid_negative_personal_goal_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "personal_goal_anes_a_cases": -1,
            "expected_updated_at": expected_updated_at,
            "reason": "reject_negative_personal_goal",
        },
    )
    assert invalid_negative_personal_goal_response.status_code == 422, (
        invalid_negative_personal_goal_response.text
    )

    test_path_response = client.post(
        "/api/admin/operations/runtime-settings/test-path",
        json={"path": str((tmp_path / "exports").resolve())},
    )
    assert test_path_response.status_code == 200, test_path_response.text
    assert test_path_response.json()["ok"] is True


def test_admin_runtime_settings_rejects_future_auto_created_block_intake_update(
    app_client,
) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    expected_updated_at = _runtime_settings_expected_updated_at(client)
    runtime_settings_before = _runtime_settings_state(app)

    patch_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "future_auto_created_blocks_intake_enabled": False,
            "expected_updated_at": expected_updated_at,
            "reason": "This is controlled by the unified intake endpoint.",
        },
    )

    assert patch_response.status_code == 422, patch_response.text
    assert "future_auto_created_blocks_intake_enabled" in patch_response.text
    assert _runtime_settings_state(app) == runtime_settings_before


def test_admin_runtime_settings_normalizes_blank_optional_reason_to_none(
    app_client,
    tmp_path,
) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    expected_updated_at = _runtime_settings_expected_updated_at(client)

    patch_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "scheduler_enabled": False,
            "primary_export_dir": "",
            "backup_dir": "",
            "expected_updated_at": expected_updated_at,
            "reason": "   ",
        },
    )
    assert patch_response.status_code == 200, patch_response.text
    payload = patch_response.json()["settings"]
    assert payload["primary_export_dir"] is None
    assert payload["backup_dir"] is None

    with app.state.session_factory() as session:
        event = session.exec(
            select(SystemEvent)
            .where(SystemEvent.event_type == SystemEventType.RUNTIME_SETTINGS_UPDATED)
            .order_by(sql_attr(SystemEvent.occurred_at).desc())
        ).first()

    assert event is not None
    assert event.payload_json["reason"] is None


def test_admin_runtime_settings_rejects_invalid_times_and_explicit_nulls(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    expected_updated_at = _runtime_settings_expected_updated_at(client)

    invalid_exports_time_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "nightly_exports_time_local": "24:00",
            "expected_updated_at": expected_updated_at,
            "reason": "reject_invalid_exports_time",
        },
    )
    assert invalid_exports_time_response.status_code == 422, invalid_exports_time_response.text
    assert invalid_exports_time_response.json()["detail"][0]["loc"] == [
        "body",
        "nightly_exports_time_local",
    ]

    invalid_pg_dump_time_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "nightly_pg_dump_time_local": "02:60",
            "expected_updated_at": expected_updated_at,
            "reason": "reject_invalid_pg_dump_time",
        },
    )
    assert invalid_pg_dump_time_response.status_code == 422, invalid_pg_dump_time_response.text
    assert invalid_pg_dump_time_response.json()["detail"][0]["loc"] == [
        "body",
        "nightly_pg_dump_time_local",
    ]

    explicit_null_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "scheduler_enabled": None,
            "expected_updated_at": expected_updated_at,
            "reason": "reject_explicit_null",
        },
    )
    assert explicit_null_response.status_code == 422, explicit_null_response.text
    assert explicit_null_response.json()["detail"][0]["loc"] == ["body", "scheduler_enabled"]


def test_admin_runtime_settings_patch_uses_expected_updated_at_for_optimistic_concurrency(
    app_client,
) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    initial_response = client.get("/api/admin/operations/runtime-settings")
    assert initial_response.status_code == 200, initial_response.text
    initial_updated_at = initial_response.json()["settings"]["updated_at"]

    missing_expected_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "scheduler_enabled": False,
            "reason": "missing_concurrency_token",
        },
    )
    assert missing_expected_response.status_code == 422, missing_expected_response.text
    assert missing_expected_response.json()["detail"][0]["loc"] == [
        "body",
        "expected_updated_at",
    ]

    first_patch_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "scheduler_enabled": False,
            "expected_updated_at": initial_updated_at,
            "reason": "first_concurrency_update",
        },
    )
    assert first_patch_response.status_code == 200, first_patch_response.text
    fresh_updated_at = first_patch_response.json()["settings"]["updated_at"]
    assert fresh_updated_at != initial_updated_at

    stale_patch_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "scheduler_enabled": True,
            "expected_updated_at": initial_updated_at,
            "reason": "stale_concurrency_update",
        },
    )
    assert stale_patch_response.status_code == 409, stale_patch_response.text
    detail = stale_patch_response.json()
    assert detail["code"] == "runtime_settings_stale_write"
    assert detail["detail"] == (
        "Runtime settings were updated by another request. Refresh and retry."
    )
    assert datetime.fromisoformat(detail["current_updated_at"].replace("Z", "+00:00")) == (
        datetime.fromisoformat(fresh_updated_at.replace("Z", "+00:00"))
    )
    assert detail["latest"]["settings"]["updated_at"] == fresh_updated_at


def test_admin_runtime_settings_get_sanitizes_invalid_persisted_local_times(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    with app.state.session_factory() as session:
        runtime = session.exec(select(RuntimeSettings)).one()
        runtime.nightly_exports_time_local = "24:00"
        runtime.nightly_pg_dump_time_local = "99:99"
        session.add(runtime)
        session.commit()

    response = client.get("/api/admin/operations/runtime-settings")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["settings"]["nightly_exports_time_local"] == "02:00"
    assert payload["settings"]["nightly_pg_dump_time_local"] == "02:15"

    operations_by_job_type = {
        operation["job_type"]: operation for operation in payload["operations"]
    }
    assert operations_by_job_type["nightly_exports"]["next_run_at"] is not None
    assert operations_by_job_type["pg_dump_backup"]["next_run_at"] is not None


def test_unified_intake_control_controls_future_auto_created_block_intake_status(
    app_client,
) -> None:
    app, client, settings = app_client
    block_start, block_end = study_block_window(
        datetime(2030, 4, 1, 12, 0, tzinfo=UTC),
        settings=settings,
    )
    block_id = _create_block(
        client,
        block_id="auto-created-intake-setting",
        start=block_start,
        end=block_end,
        intake_enabled=True,
    )

    _login(client, username="admin", password="admin-password")
    pause_response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": False,
            "reason": "Pause future block intake before reopening it.",
        },
    )
    assert pause_response.status_code == 200, pause_response.text
    assert pause_response.json()["future_auto_created_blocks_intake_enabled"] is False

    patch_response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": True,
            "reason": "Auto-open future blocks after rollover.",
        },
    )
    assert patch_response.status_code == 200, patch_response.text
    assert patch_response.json()["future_auto_created_blocks_intake_enabled"] is True

    _set_study_clock(client, override_utc=block_start + timedelta(hours=12))
    advance_response = _advance_study_clock(client, minutes=8 * 24 * 60)
    assert advance_response.status_code == 200, advance_response.text
    assert advance_response.json()["reconciliation"]["created_blocks"] >= 1

    with app.state.session_factory() as session:
        original_block = session.get(StudyBlock, block_id)
        assert original_block is not None
        next_open_block = session.exec(
            select(StudyBlock)
            .where(
                StudyBlock.phase == BlockStatus.PHASE_1_ACTIVE,
                StudyBlock.id != block_id,
            )
            .order_by(sql_attr(StudyBlock.start_at).desc())
        ).first()
        runtime = session.exec(select(RuntimeSettings)).first()

    assert runtime is not None
    assert runtime.future_auto_created_blocks_intake_enabled is True
    assert next_open_block is not None
    assert next_open_block.intake_enabled is True


def test_study_clock_reconciliation_does_not_create_enabled_overlap_with_disabled_block(
    app_client,
) -> None:
    app, client, _settings = app_client
    disabled_start = datetime(2030, 3, 18, 0, 0, tzinfo=UTC)
    disabled_block_id = _create_block(
        client,
        block_id="disabled-catch-up-overlap",
        start=disabled_start,
        end=datetime(2030, 3, 25, 0, 0, tzinfo=UTC),
        intake_enabled=False,
    )

    _login(client, username="admin", password="admin-password")
    advance_response = _set_study_clock(
        client,
        override_utc=datetime(2030, 3, 26, 12, 0, tzinfo=UTC),
        reason="reconcile_past_disabled_overlap",
    )
    assert advance_response.status_code == 200, advance_response.text

    with app.state.session_factory() as session:
        disabled_block = session.get(StudyBlock, disabled_block_id)
        assert disabled_block is not None
        enabled_overlaps = session.exec(
            select(StudyBlock).where(
                StudyBlock.id != disabled_block_id,
                sql_attr(StudyBlock.intake_enabled).is_(True),
                sql_attr(StudyBlock.start_at) < disabled_block.end_at,
                sql_attr(StudyBlock.end_at) > disabled_block.start_at,
            )
        ).all()

    assert enabled_overlaps == []


def test_admin_runtime_settings_reject_relative_paths_as_validation_error(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    expected_updated_at = _runtime_settings_expected_updated_at(client)

    patch_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "primary_export_dir": "relative/exports",
            "expected_updated_at": expected_updated_at,
            "reason": "reject_relative_path",
        },
    )

    assert patch_response.status_code == 422, patch_response.text
    assert patch_response.json()["detail"][0]["loc"] == ["body", "primary_export_dir"]
    assert patch_response.json()["detail"][0]["msg"] == "Value error, Path must be absolute."


def test_manual_exports_and_pg_dump_results_are_visible(app_client, tmp_path) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    secondary_dir = (tmp_path / "secondary-exports").resolve()
    expected_updated_at = _runtime_settings_expected_updated_at(client)
    client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "primary_export_dir": str((tmp_path / "exports").resolve()),
            "secondary_export_dir": str(secondary_dir),
            "backup_dir": str((tmp_path / "backups").resolve()),
            "expected_updated_at": expected_updated_at,
            "reason": "test_exports",
        },
    ).raise_for_status()

    export_response = client.post("/api/exports")
    assert export_response.status_code == 202, export_response.text
    assert export_response.json()["job_type"] == "manual_exports"
    assert export_response.json()["status"] == "pending"

    pg_dump_response = client.post("/api/exports/pg-dump")
    assert pg_dump_response.status_code == 202, pg_dump_response.text
    assert pg_dump_response.json()["job_type"] == "manual_pg_dump_backup"
    assert pg_dump_response.json()["status"] == "pending"

    run_pending_response = client.post("/api/jobs/run-pending")
    assert run_pending_response.status_code == 200, run_pending_response.text
    _wait_for_no_active_jobs(app)

    notifications_response = client.get("/api/admin/operations/notifications")
    assert notifications_response.status_code == 200, notifications_response.text
    notifications = notifications_response.json()
    assert any(item["fingerprint"] == "exports:manual" for item in notifications)
    assert any(item["fingerprint"] == "pg_dump:manual" for item in notifications)

    with app.state.session_factory() as session:
        export_rows = session.exec(select(ExportRun)).all()
        export_statuses = {row.status for row in export_rows}
        stored_notifications = session.exec(select(AdminNotification)).all()

    assert ExportRunStatus.CREATED in export_statuses
    assert stored_notifications
    export_types = {row.export_type for row in export_rows}
    assert "rater_role_case_counts_cumulative_csv" in export_types
    assert "rater_role_case_counts_weekly_csv" in export_types
    assert "rater_role_case_counts_by_block_csv" in export_types
    mirrored_files = [path for path in secondary_dir.rglob("*") if path.is_file()]
    mirrored_names = {path.name for path in mirrored_files}
    assert "rater-role-case-counts-cumulative.csv" in mirrored_names
    assert "rater-role-case-counts-weekly.csv" in mirrored_names
    assert "rater-role-case-counts-by-block.csv" in mirrored_names


def test_pg_dump_master_switch_disables_manual_runs_and_scheduled_status(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    expected_updated_at = _runtime_settings_expected_updated_at(client)

    patch_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "pg_dump_enabled": False,
            "auto_pg_dump_enabled": True,
            "expected_updated_at": expected_updated_at,
            "reason": "disable_pg_dump_master_switch",
        },
    )
    assert patch_response.status_code == 200, patch_response.text
    operations = patch_response.json()["operations"]
    pg_dump_status = next(item for item in operations if item["job_type"] == "pg_dump_backup")
    assert pg_dump_status["enabled"] is False
    assert pg_dump_status["next_run_at"] is None

    pg_dump_response = client.post("/api/exports/pg-dump")
    assert pg_dump_response.status_code == 409, pg_dump_response.text
    assert pg_dump_response.json()["detail"] == "pg_dump backups are disabled in runtime settings."

    with app.state.session_factory() as session:
        assert session.exec(select(ExportRun)).all() == []
        assert session.exec(select(BackgroundJob)).all() == []


def test_export_runs_endpoint_paginates_and_filters(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    with app.state.session_factory() as session:
        for index in range(60):
            session.add(
                ExportRun(
                    export_type="pg_dump_backup" if index % 2 == 0 else "cases_csv",
                    status=(ExportRunStatus.FAILED if index % 3 == 0 else ExportRunStatus.CREATED),
                    artifact_path=f"/tmp/export-{index}.dat",
                    content_hash=f"hash-{index}",
                    size_bytes=1024 + index,
                    previous_export_run_id=None,
                    created_at=datetime.now(UTC) - timedelta(minutes=index),
                )
            )
        session.commit()

    first_page_response = client.get("/api/exports?page=1&page_size=50")
    assert first_page_response.status_code == 200, first_page_response.text
    first_page = first_page_response.json()
    assert first_page["page"] == 1
    assert first_page["page_size"] == 50
    assert len(first_page["items"]) == 50
    assert first_page["total"] >= 60
    assert first_page["items"][0]["persistence_target"] == "primary"

    second_page_response = client.get("/api/exports?page=2&page_size=50")
    assert second_page_response.status_code == 200, second_page_response.text
    second_page = second_page_response.json()
    assert second_page["page"] == 2
    assert second_page["items"]

    filtered_response = client.get(
        "/api/exports?page=1&page_size=50&export_type=pg_dump_backup&status=failed"
    )
    assert filtered_response.status_code == 200, filtered_response.text
    filtered_page = filtered_response.json()
    assert filtered_page["items"]
    assert all(item["export_type"] == "pg_dump_backup" for item in filtered_page["items"])
    assert all(item["status"] == "failed" for item in filtered_page["items"])

    invalid_page_size_response = client.get("/api/exports?page=1&page_size=51")
    assert invalid_page_size_response.status_code == 422, invalid_page_size_response.text


def test_operations_feed_endpoint_returns_job_oriented_rows_and_legacy_outputs(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    base_time = datetime(2030, 5, 1, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        for index in range(75):
            session.add(
                BackgroundJob(
                    job_type=f"unrelated_feed_job_{index}",
                    status="succeeded",
                    source="noise-feed",
                    payload_json={"source": "noise-feed"},
                    scheduled_at=base_time + timedelta(minutes=index + 1),
                    started_at=base_time + timedelta(minutes=index + 1, seconds=10),
                    finished_at=base_time + timedelta(minutes=index + 1, seconds=20),
                )
            )
        alpha_job = BackgroundJob(
            job_type="ops_feed_job_alpha",
            status="failed",
            source="scheduler-feed-test",
            payload_json={"source": "scheduler-feed-test", "debug": "alpha"},
            scheduled_at=base_time,
            started_at=base_time + timedelta(minutes=1),
            finished_at=base_time + timedelta(minutes=2),
            error_text="alpha failure",
        )
        beta_job = BackgroundJob(
            job_type="ops_feed_job_beta",
            status="succeeded",
            source="manual",
            payload_json={"source": "manual"},
            scheduled_at=base_time - timedelta(minutes=2),
            started_at=base_time - timedelta(minutes=1),
            finished_at=base_time,
        )
        gamma_job = BackgroundJob(
            job_type="ops_feed_job_gamma",
            status="pending",
            source="manual",
            payload_json={"source": "manual"},
            scheduled_at=base_time - timedelta(minutes=4),
        )
        payload_only_source_job = BackgroundJob(
            job_type="payload_only_source_job",
            status="succeeded",
            payload_json={"source": "scheduler-feed-test"},
            scheduled_at=base_time + timedelta(hours=2),
        )
        session.add(alpha_job)
        session.add(beta_job)
        session.add(gamma_job)
        session.add(payload_only_source_job)
        session.flush()
        session.add(
            ExportRun(
                export_type="ops_feed_export_alpha",
                status=ExportRunStatus.CREATED,
                artifact_path="/tmp/ops-feed-export-alpha.json",
                content_hash="ops-feed-hash-alpha",
                background_job_id=beta_job.id,
                size_bytes=2048,
                created_at=base_time - timedelta(minutes=1),
            )
        )
        session.add(
            ExportRun(
                export_type="ops_feed_export_beta",
                status=ExportRunStatus.FAILED,
                artifact_path="/tmp/ops-feed-export-beta.json",
                content_hash="ops-feed-hash-beta",
                size_bytes=4096,
                error_text="beta failure",
                created_at=base_time - timedelta(minutes=3),
            )
        )
        session.commit()

    page_one_response = client.get("/api/admin/operations/feed?page=1&page_size=2&search=ops_feed")
    assert page_one_response.status_code == 200, page_one_response.text
    page_one = page_one_response.json()
    assert page_one["total"] == 4
    assert page_one["page"] == 1
    assert page_one["page_size"] == 2
    assert [item["row_key"] for item in page_one["items"]] == [
        f"job:{alpha_job.id}",
        f"job:{beta_job.id}",
    ]
    assert page_one["items"][0]["job_type"] == "ops_feed_job_alpha"
    assert page_one["items"][1]["job_type"] == "ops_feed_job_beta"
    assert page_one["items"][1]["output_count"] == 1
    assert page_one["items"][1]["outputs"][0]["output_type"] == "ops_feed_export_alpha"
    assert page_one["items"][1]["outputs"][0]["status"] == "succeeded"
    assert page_one["items"][1]["outputs"][0]["persistence_target"] == "primary"
    assert "exports" in page_one["filter_options"]["job_types"]
    assert "ops_feed_job_gamma" in page_one["filter_options"]["job_types"]
    assert "scheduler-feed-test" in page_one["filter_options"]["sources"]

    page_two_response = client.get("/api/admin/operations/feed?page=2&page_size=2&search=ops_feed")
    assert page_two_response.status_code == 200, page_two_response.text
    page_two = page_two_response.json()
    assert [item["job_type"] for item in page_two["items"]] == [
        "exports",
        "ops_feed_job_gamma",
    ]

    job_filter_response = client.get(
        "/api/admin/operations/feed?job_type=ops_feed_job_alpha&status=failed"
        "&source=scheduler-feed-test"
    )
    assert job_filter_response.status_code == 200, job_filter_response.text
    job_filter_page = job_filter_response.json()
    assert [item["job_type"] for item in job_filter_page["items"]] == ["ops_feed_job_alpha"]
    assert all(not item["is_legacy"] for item in job_filter_page["items"])

    source_filter_response = client.get(
        "/api/admin/operations/feed?page=1&page_size=1&source=scheduler-feed-test"
    )
    assert source_filter_response.status_code == 200, source_filter_response.text
    source_filter_page = source_filter_response.json()
    assert source_filter_page["total"] == 1
    assert [item["row_key"] for item in source_filter_page["items"]] == [f"job:{alpha_job.id}"]
    assert source_filter_page["filter_options"]["sources"] == ["scheduler-feed-test"]

    source_search_response = client.get(
        "/api/admin/operations/feed?page=1&page_size=50&search=scheduler-feed-test"
    )
    assert source_search_response.status_code == 200, source_search_response.text
    source_search_page = source_search_response.json()
    assert source_search_page["total"] == 1
    assert [item["row_key"] for item in source_search_page["items"]] == [f"job:{alpha_job.id}"]
    assert f"job:{payload_only_source_job.id}" not in {
        item["row_key"] for item in source_search_page["items"]
    }

    export_filter_response = client.get(
        "/api/admin/operations/feed?job_type=exports&status=failed&search=ops-feed-export-beta"
    )
    assert export_filter_response.status_code == 200, export_filter_response.text
    export_filter_page = export_filter_response.json()
    assert [item["job_type"] for item in export_filter_page["items"]] == ["exports"]
    assert export_filter_page["items"][0]["is_legacy"] is True
    assert export_filter_page["items"][0]["outputs"][0]["output_type"] == "ops_feed_export_beta"
    assert export_filter_page["items"][0]["outputs"][0]["persistence_target"] == "primary"
    assert export_filter_page["items"][0]["outputs"][0]["error_text"] == "beta failure"
    assert "legacy" in export_filter_page["filter_options"]["sources"]

    invalid_page_size_response = client.get("/api/admin/operations/feed?page_size=51")
    assert invalid_page_size_response.status_code == 422, invalid_page_size_response.text
    invalid_status_response = client.get("/api/admin/operations/feed?status=created")
    assert invalid_status_response.status_code == 422, invalid_status_response.text


def test_notification_rollups_recur_and_support_bulk_triage(app_client, tmp_path) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    expected_updated_at = _runtime_settings_expected_updated_at(client)
    client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "primary_export_dir": str((tmp_path / "exports").resolve()),
            "backup_dir": str((tmp_path / "backups").resolve()),
            "expected_updated_at": expected_updated_at,
            "reason": "notification_rollup_test",
        },
    ).raise_for_status()

    client.post("/api/exports").raise_for_status()
    client.post("/api/jobs/run-pending").raise_for_status()
    _wait_for_no_active_jobs(app)
    client.post("/api/exports").raise_for_status()
    client.post("/api/jobs/run-pending").raise_for_status()
    _wait_for_no_active_jobs(app)

    notifications_response = client.get("/api/admin/operations/notifications")
    assert notifications_response.status_code == 200, notifications_response.text
    notifications = notifications_response.json()
    export_notification = next(
        item for item in notifications if item["fingerprint"] == "exports:manual"
    )
    assert export_notification["occurrence_count"] == 2

    read_response = client.post(
        "/api/admin/operations/notifications/bulk-read",
        json={"ids": [export_notification["id"]]},
    )
    assert read_response.status_code == 200, read_response.text

    client.post("/api/exports").raise_for_status()
    client.post("/api/jobs/run-pending").raise_for_status()
    _wait_for_no_active_jobs(app)
    notifications_after_recur = client.get("/api/admin/operations/notifications").json()
    refreshed_notification = next(
        item for item in notifications_after_recur if item["fingerprint"] == "exports:manual"
    )
    assert refreshed_notification["occurrence_count"] == 3
    assert refreshed_notification["read_at"] is None

    dismiss_response = client.post(
        "/api/admin/operations/notifications/bulk-dismiss",
        json={"ids": [refreshed_notification["id"]]},
    )
    assert dismiss_response.status_code == 200, dismiss_response.text

    with app.state.session_factory() as session:
        stored_notifications = session.exec(select(AdminNotification)).all()
        preview_snapshots = session.exec(select(BlockPreviewSnapshot)).all()

    assert any(notification.occurrence_count >= 3 for notification in stored_notifications)
    assert preview_snapshots == []
