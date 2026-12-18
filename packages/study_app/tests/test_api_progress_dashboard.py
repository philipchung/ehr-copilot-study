# ruff: noqa: F403,F405,I001

from uuid import uuid4

from .api_helpers import *
from sqlalchemy import event
from study_app.models import TaskStep
from study_app.constants import STUDY_PROMPT_TEXT
from study_app.services.progress_metrics import (
    all_non_void_cases,
    build_case_block_completion_series,
    build_daily_completion_series,
    resolve_progress_clock,
    role_completion_events,
    sorted_recent_blocks,
    task_completion_events,
    task_in_progress,
    task_locked,
    tasks_by_case_role,
    tasks_for_cases,
    terminal_completion_datetime,
)
from study_app.services.secondary_workflow_lifecycle import (
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.services.task_work_artifact_read_policy import (
    load_preserved_task_work_artifacts_for_tasks,
)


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
        command_id=f"progress-dashboard-{uuid4()}",
        expected_draft_version=payload.get("draft_version"),
        form_json=payload.get("form_json", {}),
        plan_text=payload.get("plan_text", ""),
        timer_snapshot=payload.get("timer_snapshot"),
    )


def test_get_my_study_prompt_template_returns_canonical_prompt(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    response = client.get("/api/me/study-prompt-template")
    assert response.status_code == 200, response.text
    assert response.json() == {"prompt_template": STUDY_PROMPT_TEXT}


def test_get_new_case_context_includes_specialty_counts(app_client) -> None:
    app, client, _settings = app_client
    block_1_start = datetime(2030, 3, 17, 0, 0, tzinfo=UTC)
    block_1_id = _create_block(
        client,
        block_id="snapshot-block-1",
        start=block_1_start,
        end=datetime(2030, 3, 18, 23, 59, tzinfo=UTC),
    )
    block_2_start = datetime(2030, 3, 19, 0, 0, tzinfo=UTC)
    block_2_id = _create_block(
        client,
        block_id="snapshot-block-2",
        start=block_2_start,
        end=datetime(2030, 3, 20, 23, 59, tzinfo=UTC),
    )
    _login(client, username="rater1", password="rater-password")

    created_case_ids: list[str] = []
    for payload in (
        {
            "patient_mrn": "SNAP-0001",
            "patient_first_name": "Case",
            "patient_last_name": "One",
            "procedure_date": "2030-03-17",
            "surgical_specialty": "General Surgery",
            "procedure_name": "Snapshot one",
        },
        {
            "patient_mrn": "SNAP-0002",
            "patient_first_name": "Case",
            "patient_last_name": "Two",
            "procedure_date": "2030-03-18",
            "surgical_specialty": "General Surgery",
            "procedure_name": "Snapshot two",
        },
        {
            "patient_mrn": "SNAP-0003",
            "patient_first_name": "Case",
            "patient_last_name": "Three",
            "procedure_date": "2030-03-19",
            "surgical_specialty": "Head & Neck Surgery",
            "procedure_name": "Snapshot three",
        },
    ):
        response = client.post(
            "/api/cases",
            json=_case_create_payload(**payload),
        )
        assert response.status_code == 201, response.text
        created_case_ids.append(response.json()["id"])

    with app.state.session_factory() as session:
        statuses = {
            created_case_ids[0]: CaseStatus.CASE_PHASE_1_READY,
            created_case_ids[1]: CaseStatus.CASE_PHASE_2_ACTIVE,
            created_case_ids[2]: CaseStatus.CASE_COMPLETE,
        }
        for case_id, status in statuses.items():
            case = _case_record(session, case_id)
            if case_id == created_case_ids[2]:
                case.block_id = block_2_id
                case.accrual_block_id = block_2_id
            else:
                case.block_id = block_1_id
                case.accrual_block_id = block_1_id
            case.status = status
            session.add(case)
        for block in session.exec(select(StudyBlock)).all():
            if block.id in {block_1_id, block_2_id}:
                continue
            block.intake_enabled = False
            block.phase = BlockStatus.COMPLETE
            session.add(block)
        session.commit()

    new_case_context_response = client.get("/api/me/new-case-context")
    assert new_case_context_response.status_code == 200, new_case_context_response.text
    payload = new_case_context_response.json()
    assert payload["specialty_counts"]["General Surgery"] == 2
    assert payload["specialty_counts"]["Head & Neck Surgery"] == 1
    assert payload["specialty_counts"]["Cardiothoracic & Vascular Surgery"] == 0
    assert payload["last_anes_a_case_created_at"] is not None
    assert payload["show_repeat_anes_a_case_reminder"] is False


def test_get_my_dashboard_returns_operational_block_summary(app_client) -> None:
    app, client, _settings = app_client
    start = datetime(2030, 4, 1, 8, 0, tzinfo=UTC)
    block_uuid = _create_block(
        client,
        block_id="dashboard-block-1",
        start=start,
        end=start + timedelta(days=7),
    )
    _anchor_clock_within_block(
        client,
        start=start,
        hours_after_start=12,
        reason="dashboard_summary_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="DASH-0001",
            procedure_date=(start + timedelta(hours=4)).date().isoformat(),
            surgical_specialty="General Surgery",
            procedure_name="Dashboard case",
        ),
    )
    assert create_response.status_code == 201, create_response.text
    created_case = create_response.json()
    with app.state.session_factory() as session:
        case = _case_record(session, created_case["id"])
        case.subset_selected = False
        session.add(case)
        session.commit()

    dashboard_response = client.get("/api/me/dashboard")
    assert dashboard_response.status_code == 200, dashboard_response.text
    dashboard = dashboard_response.json()

    assert dashboard["anes_a_intake"]["is_open"] is True
    assert dashboard["anes_a_intake"]["current_block"]["id"] == str(block_uuid)
    assert dashboard["selected_block_id"] == str(block_uuid)
    assert len(dashboard["blocks"]) == 1
    assert dashboard["blocks"][0]["id"] == str(block_uuid)
    assert dashboard["blocks"][0]["intake_enabled"] is True
    assert dashboard["blocks"][0]["counts"]["A"]["pending"] == 1
    assert dashboard["overall_totals"]["A"]["pending"] == 1
    assert dashboard["pending_tasks"][0]["case_id"] == created_case["id"]
    assert dashboard["pending_tasks"][0]["case_display_name"] == created_case["case_display_name"]
    assert dashboard["pending_tasks"][0]["subset_selected"] is False
    assert dashboard["pending_tasks"][0]["workstream_id"]
    assert dashboard["pending_tasks"][0]["workflow_step_id"]
    assert dashboard["completed_tasks"] == []
    assert [row["workflow_role"] for row in dashboard["personal_goal_progress"]["roles"]] == [
        "A",
        "B",
        "C",
        "D",
    ]
    assert all(row["is_disabled"] is False for row in dashboard["personal_goal_progress"]["roles"])
    assert dashboard["personal_goal_progress"]["total_completed_case_count"] == 0
    assert dashboard["personal_goal_progress"]["total_goal_case_count"] == 20
    assert dashboard["personal_goal_progress"]["total_remaining_case_count"] == 20
    assert dashboard["personal_goal_progress"]["total_goal_met"] is False


def test_get_my_dashboard_completed_task_uses_owner_terminal_artifact_step(app_client) -> None:
    app, client, _settings = app_client
    start = datetime(2030, 4, 2, 8, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="dashboard-terminal-owner-step",
        start=start,
        end=start + timedelta(days=7),
    )
    _anchor_clock_within_block(
        client,
        start=start,
        hours_after_start=12,
        reason="dashboard_terminal_owner_step_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="DASH-TERMINAL-OWNER",
            procedure_date=(start + timedelta(hours=4)).date().isoformat(),
            surgical_specialty="General Surgery",
            procedure_name="Dashboard terminal owner artifact step",
        ),
    )
    assert create_response.status_code == 201, create_response.text
    public_case_id = create_response.json()["id"]

    completed_at = datetime(2030, 4, 2, 18, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        rater2_id = _user_id_for_username(app, "rater2")
        case = _case_record(session, public_case_id)
        case.subset_selected = True
        case.block_id = block_id
        case.accrual_block_id = block_id
        task = _anes_task(session, public_case_id, StudyRole.A)
        terminal_artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert terminal_artifact is not None
        terminal_artifact.status = TaskWorkArtifactStatus.LOCKED
        terminal_artifact.task_step = TaskStep.SUBMITTED
        terminal_artifact.submitted_at = completed_at
        terminal_artifact.locked_at = completed_at
        terminal_artifact.started_at = completed_at - timedelta(minutes=30)
        current_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.A,
            owner_user_id=rater2_id,
            status=TaskWorkArtifactStatus.ACTIVE,
            attribution_block_id=block_id,
            task_step=TaskStep.UPDATED_PLAN,
            started_at=completed_at + timedelta(hours=1),
        )
        session.add(current_artifact)
        session.flush()
        task.assignee_user_id = rater2_id
        task.status = TaskStatus.TASK_IN_PROGRESS
        task.current_work_artifact_id = current_artifact.id
        session.add_all([case, task, terminal_artifact])
        session.commit()

    _login(client, username="rater1", password="rater-password")
    dashboard_response = client.get("/api/me/dashboard", params={"block_id": str(block_id)})
    assert dashboard_response.status_code == 200, dashboard_response.text
    completed_tasks = dashboard_response.json()["completed_tasks"]

    assert len(completed_tasks) == 1
    assert completed_tasks[0]["case_id"] == public_case_id
    assert completed_tasks[0]["subset_selected"] is True
    assert completed_tasks[0]["task_step"] == TaskStep.SUBMITTED.value


def test_get_my_dashboard_selected_block_uses_artifact_attribution_after_case_moves(
    app_client,
) -> None:
    app, client, _settings = app_client
    source_start = datetime(2030, 4, 20, 8, 0, tzinfo=UTC)
    source_block_id = _create_block(
        client,
        block_id="dashboard-attribution-source",
        start=source_start,
        end=source_start + timedelta(days=7),
    )
    target_start = source_start + timedelta(days=7)
    target_block_id = _create_block(
        client,
        block_id="dashboard-attribution-target",
        start=target_start,
        end=target_start + timedelta(days=7),
    )
    _anchor_clock_within_block(
        client,
        start=source_start,
        hours_after_start=12,
        reason="dashboard_attribution_source_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="DASH-ATTR-BLOCK",
            procedure_date=(source_start + timedelta(hours=4)).date().isoformat(),
            surgical_specialty="General Surgery",
            procedure_name="Dashboard attribution block case",
        ),
    )
    assert create_response.status_code == 201, create_response.text
    public_case_id = create_response.json()["id"]
    completed_at = source_start + timedelta(days=1, hours=4)

    with app.state.session_factory() as session:
        case = _case_record(session, public_case_id)
        task = _anes_task(session, public_case_id, StudyRole.A)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        artifact.status = TaskWorkArtifactStatus.LOCKED
        artifact.task_step = TaskStep.SUBMITTED
        artifact.attribution_block_id = source_block_id
        artifact.submitted_at = completed_at
        artifact.locked_at = completed_at
        task.status = TaskStatus.TASK_LOCKED
        case.block_id = target_block_id
        case.status = CaseStatus.CASE_PHASE_1_READY
        session.add_all([case, task, artifact])
        session.commit()

    _anchor_clock_within_block(
        client,
        start=target_start,
        hours_after_start=12,
        reason="dashboard_attribution_target_anchor",
    )
    _login(client, username="rater1", password="rater-password")
    source_response = client.get("/api/me/dashboard", params={"block_id": str(source_block_id)})
    assert source_response.status_code == 200, source_response.text
    source_dashboard = source_response.json()
    source_blocks = {row["id"]: row for row in source_dashboard["blocks"]}
    assert source_blocks[str(source_block_id)]["counts"]["A"]["completed"] == 1
    assert source_blocks[str(target_block_id)]["counts"]["A"]["completed"] == 0
    assert [task["case_id"] for task in source_dashboard["completed_tasks"]] == [public_case_id]

    target_response = client.get("/api/me/dashboard", params={"block_id": str(target_block_id)})
    assert target_response.status_code == 200, target_response.text
    assert target_response.json()["completed_tasks"] == []


def test_get_new_case_context_includes_anes_a_intake_status(app_client) -> None:
    _app, client, _settings = app_client
    block_start = datetime(2030, 4, 1, 0, 0, tzinfo=UTC)
    block_uuid = _create_block(
        client,
        block_id="new-case-intake-block",
        start=block_start,
        end=datetime(2030, 4, 7, 23, 59, tzinfo=UTC),
        intake_enabled=True,
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        hours_after_start=12,
        reason="new_case_context_intake_status_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    response = client.get("/api/me/new-case-context")
    assert response.status_code == 200, response.text
    payload = response.json()

    assert payload["anes_a_intake"]["is_open"] is True
    assert payload["anes_a_intake"]["current_block"]["id"] == str(block_uuid)
    assert payload["anes_a_intake"]["current_block"]["intake_enabled"] is True


def test_get_my_dashboard_personal_goal_progress_counts_only_locked_current_user_tasks(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_1_start = datetime(2030, 4, 1, 0, 0, tzinfo=UTC)
    block_1_id = _create_block(
        client,
        block_id="goals-block-1",
        start=block_1_start,
        end=datetime(2030, 4, 7, 23, 59, tzinfo=UTC),
    )
    block_2_start = datetime(2030, 4, 8, 0, 0, tzinfo=UTC)
    block_2_id = _create_block(
        client,
        block_id="goals-block-2",
        start=block_2_start,
        end=datetime(2030, 4, 14, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=block_2_start,
        hours_after_start=12,
        reason="dashboard_personal_goals_anchor",
    )

    def create_case_for(username: str, password: str, mrn: str, procedure_name: str) -> str:
        _login(client, username=username, password=password)
        response = client.post(
            "/api/cases",
            json=_case_create_payload(
                patient_mrn=mrn,
                patient_first_name="Goals",
                patient_last_name="Dashboard",
                procedure_date="2030-04-08",
                surgical_specialty="General Surgery",
                procedure_name=procedure_name,
            ),
        )
        assert response.status_code == 201, response.text
        return response.json()["id"]

    case_a_1 = create_case_for("rater1", "rater-password", "GOAL-0001", "Anes-A block 1")
    case_a_2 = create_case_for("rater1", "rater-password", "GOAL-0002", "Anes-A block 2")
    case_b_complete = create_case_for("rater1", "rater-password", "GOAL-0003", "Anes-B complete")
    case_c_complete = create_case_for("rater1", "rater-password", "GOAL-0004", "Anes-C complete")
    case_d_complete = create_case_for("rater1", "rater-password", "GOAL-0005", "Anes-D complete")
    case_b_in_progress = create_case_for(
        "rater1",
        "rater-password",
        "GOAL-0006",
        "Anes-B in progress",
    )
    case_superseded = create_case_for(
        "rater1",
        "rater-password",
        "GOAL-0007",
        "Superseded task should not count",
    )
    case_other_user = create_case_for(
        "rater2",
        "rater2-password",
        "GOAL-0008",
        "Other user complete",
    )

    with app.state.session_factory() as session:
        rater1_id = _user_id_for_username(app, "rater1")
        rater2_id = _user_id_for_username(app, "rater2")

        def set_case_block(case_id: str, block_id: UUID, status: CaseStatus) -> None:
            case = _case_record(session, case_id)
            case.block_id = block_id
            case.accrual_block_id = block_id
            case.status = status
            session.add(case)

        def lock_existing_a_task(case_id: str, block_id: UUID, locked_at: datetime) -> None:
            set_case_block(case_id, block_id, CaseStatus.CASE_PHASE_1_READY)
            task = _anes_task(session, case_id, StudyRole.A)
            task.status = TaskStatus.TASK_LOCKED
            session.add(task)
            assert task.current_work_artifact_id is not None
            artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
            assert artifact is not None
            artifact.status = TaskWorkArtifactStatus.LOCKED
            artifact.task_step = TaskStep.SUBMITTED
            artifact.submitted_at = locked_at
            artifact.locked_at = locked_at
            artifact.questionnaire_started_at = locked_at - timedelta(minutes=10)
            artifact.started_at = locked_at - timedelta(minutes=15)
            session.add(artifact)

        def add_secondary_task(
            *,
            case_id: str,
            block_id: UUID,
            role: StudyRole,
            assignee_user_id: UUID,
            status: TaskStatus,
            occurred_at: datetime | None = None,
        ) -> None:
            set_case_block(case_id, block_id, CaseStatus.CASE_COMPLETE)
            task = Task(
                case_id=_case_uuid(session, case_id),
                role=role,
                assignee_user_id=assignee_user_id,
                status=status,
            )
            session.add(task)
            session.flush()
            if status == TaskStatus.TASK_LOCKED and occurred_at is not None:
                artifact_status = TaskWorkArtifactStatus.LOCKED
                task_step = TaskStep.SUBMITTED
                submitted_at = occurred_at
                locked_at = occurred_at
            elif occurred_at is not None:
                artifact_status = TaskWorkArtifactStatus.RELEASED
                task_step = TaskStep.PLAN
                submitted_at = None
                locked_at = None
            else:
                artifact_status = TaskWorkArtifactStatus.ACTIVE
                task_step = TaskStep.PLAN
                submitted_at = None
                locked_at = None
            artifact = TaskWorkArtifact(
                task_id=task.id,
                case_id=task.case_id,
                role=role,
                owner_user_id=assignee_user_id,
                status=artifact_status,
                attribution_block_id=block_id,
                task_step=task_step,
                started_at=(occurred_at - timedelta(minutes=20)) if occurred_at else None,
                questionnaire_started_at=(occurred_at - timedelta(minutes=10))
                if occurred_at
                else None,
                submitted_at=submitted_at,
                locked_at=locked_at,
            )
            session.add(artifact)
            session.flush()
            task.current_work_artifact_id = (
                artifact.id if artifact_status == TaskWorkArtifactStatus.ACTIVE else None
            )
            session.add(task)

        lock_existing_a_task(case_a_1, block_1_id, datetime(2030, 4, 3, 16, 0, tzinfo=UTC))
        lock_existing_a_task(case_a_2, block_2_id, datetime(2030, 4, 10, 16, 0, tzinfo=UTC))

        add_secondary_task(
            case_id=case_b_complete,
            block_id=block_2_id,
            role=StudyRole.B,
            assignee_user_id=rater1_id,
            status=TaskStatus.TASK_LOCKED,
            occurred_at=datetime(2030, 4, 10, 17, 0, tzinfo=UTC),
        )
        add_secondary_task(
            case_id=case_c_complete,
            block_id=block_1_id,
            role=StudyRole.C,
            assignee_user_id=rater1_id,
            status=TaskStatus.TASK_LOCKED,
            occurred_at=datetime(2030, 4, 4, 17, 0, tzinfo=UTC),
        )
        add_secondary_task(
            case_id=case_d_complete,
            block_id=block_2_id,
            role=StudyRole.D,
            assignee_user_id=rater1_id,
            status=TaskStatus.TASK_LOCKED,
            occurred_at=datetime(2030, 4, 11, 17, 0, tzinfo=UTC),
        )
        add_secondary_task(
            case_id=case_b_in_progress,
            block_id=block_2_id,
            role=StudyRole.B,
            assignee_user_id=rater1_id,
            status=TaskStatus.TASK_IN_PROGRESS,
        )
        add_secondary_task(
            case_id=case_superseded,
            block_id=block_1_id,
            role=StudyRole.B,
            assignee_user_id=rater1_id,
            status=TaskStatus.TASK_SUPERSEDED,
            occurred_at=datetime(2030, 4, 5, 17, 0, tzinfo=UTC),
        )
        lock_existing_a_task(case_other_user, block_1_id, datetime(2030, 4, 5, 18, 0, tzinfo=UTC))
        other_user_a_task = _anes_task(session, case_other_user, StudyRole.A)
        other_user_a_task.assignee_user_id = rater2_id
        session.add(other_user_a_task)

        session.commit()

    _login(client, username="rater1", password="rater-password")
    dashboard_response = client.get("/api/me/dashboard")
    assert dashboard_response.status_code == 200, dashboard_response.text
    dashboard = dashboard_response.json()
    goal_progress = dashboard["personal_goal_progress"]
    role_progress = {row["workflow_role"]: row for row in goal_progress["roles"]}

    assert dashboard["selected_block_id"] == str(block_2_id)
    assert [row["workflow_role"] for row in goal_progress["roles"]] == ["A", "B", "C", "D"]
    assert role_progress["A"]["completed_case_count"] == 2
    assert role_progress["B"]["completed_case_count"] == 1
    assert role_progress["C"]["completed_case_count"] == 1
    assert role_progress["D"]["completed_case_count"] == 1
    assert role_progress["A"]["goal_case_count"] == 8
    assert role_progress["B"]["goal_case_count"] == 8
    assert role_progress["C"]["goal_case_count"] == 2
    assert role_progress["D"]["goal_case_count"] == 2
    assert role_progress["A"]["is_disabled"] is False
    assert role_progress["B"]["is_disabled"] is False
    assert role_progress["C"]["is_disabled"] is False
    assert role_progress["D"]["is_disabled"] is False
    assert role_progress["A"]["remaining_case_count"] == 6
    assert role_progress["B"]["remaining_case_count"] == 7
    assert role_progress["C"]["remaining_case_count"] == 1
    assert role_progress["D"]["remaining_case_count"] == 1
    assert role_progress["A"]["goal_met"] is False
    assert role_progress["B"]["goal_met"] is False
    assert goal_progress["total_completed_case_count"] == 5
    assert goal_progress["total_goal_case_count"] == 20
    assert goal_progress["total_remaining_case_count"] == 15
    assert goal_progress["total_goal_met"] is False

    selected_block_response = client.get("/api/me/dashboard", params={"block_id": str(block_1_id)})
    assert selected_block_response.status_code == 200, selected_block_response.text
    assert selected_block_response.json()["selected_block_id"] == str(block_1_id)
    assert selected_block_response.json()["personal_goal_progress"] == goal_progress

    _login(client, username="admin", password="admin-password")
    settings_response = client.get("/api/admin/operations/runtime-settings")
    assert settings_response.status_code == 200, settings_response.text
    disable_some_roles_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "personal_goal_anes_a_cases": 0,
            "personal_goal_anes_b_cases": 2,
            "personal_goal_anes_c_cases": 0,
            "personal_goal_anes_d_cases": 2,
            "expected_updated_at": settings_response.json()["settings"]["updated_at"],
            "reason": "dashboard_disable_some_personal_goals",
        },
    )
    assert disable_some_roles_response.status_code == 200, disable_some_roles_response.text

    _login(client, username="rater1", password="rater-password")
    disabled_roles_dashboard_response = client.get("/api/me/dashboard")
    assert disabled_roles_dashboard_response.status_code == 200, (
        disabled_roles_dashboard_response.text
    )
    disabled_goal_progress = disabled_roles_dashboard_response.json()["personal_goal_progress"]
    disabled_role_progress = {row["workflow_role"]: row for row in disabled_goal_progress["roles"]}

    assert disabled_role_progress["A"]["completed_case_count"] == 2
    assert disabled_role_progress["A"]["goal_case_count"] == 0
    assert disabled_role_progress["A"]["remaining_case_count"] == 0
    assert disabled_role_progress["A"]["goal_met"] is False
    assert disabled_role_progress["A"]["is_disabled"] is True
    assert disabled_role_progress["C"]["completed_case_count"] == 1
    assert disabled_role_progress["C"]["goal_case_count"] == 0
    assert disabled_role_progress["C"]["remaining_case_count"] == 0
    assert disabled_role_progress["C"]["goal_met"] is False
    assert disabled_role_progress["C"]["is_disabled"] is True
    assert disabled_role_progress["B"]["is_disabled"] is False
    assert disabled_role_progress["D"]["is_disabled"] is False
    assert disabled_goal_progress["total_completed_case_count"] == 2
    assert disabled_goal_progress["total_goal_case_count"] == 4
    assert disabled_goal_progress["total_remaining_case_count"] == 2
    assert disabled_goal_progress["total_goal_met"] is False


def test_progress_metrics_use_current_artifact_for_live_state() -> None:
    case_id = UUID("11111111-1111-1111-1111-111111111111")
    task_id = UUID("22222222-2222-2222-2222-222222222222")
    current_artifact_id = UUID("33333333-3333-3333-3333-333333333333")
    stale_artifact_id = UUID("44444444-4444-4444-4444-444444444444")
    owner_id = UUID("55555555-5555-5555-5555-555555555555")
    block_id = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    task = Task(
        id=task_id,
        case_id=case_id,
        role=StudyRole.B,
        assignee_user_id=owner_id,
        status=TaskStatus.TASK_LOCKED,
        current_work_artifact_id=current_artifact_id,
    )
    current_artifact = TaskWorkArtifact(
        id=current_artifact_id,
        task_id=task.id,
        case_id=case_id,
        role=StudyRole.B,
        owner_user_id=owner_id,
        status=TaskWorkArtifactStatus.ACTIVE,
        attribution_block_id=block_id,
        task_step=TaskStep.PLAN,
        started_at=datetime(2030, 4, 2, 12, 0, tzinfo=UTC),
    )
    stale_terminal_artifact = TaskWorkArtifact(
        id=stale_artifact_id,
        task_id=task.id,
        case_id=case_id,
        role=StudyRole.B,
        owner_user_id=owner_id,
        status=TaskWorkArtifactStatus.LOCKED,
        attribution_block_id=block_id,
        task_step=TaskStep.SUBMITTED,
        submitted_at=datetime(2030, 4, 1, 12, 0, tzinfo=UTC),
        locked_at=datetime(2030, 4, 1, 12, 5, tzinfo=UTC),
    )
    artifacts_by_task_id = {task.id: [stale_terminal_artifact, current_artifact]}

    assert task_locked(task, artifacts_by_task_id=artifacts_by_task_id) is False
    assert task_in_progress(task, artifacts_by_task_id=artifacts_by_task_id) is True


def test_progress_completion_events_count_terminal_artifacts_but_not_released() -> None:
    case_id = UUID("66666666-6666-6666-6666-666666666666")
    block_id = UUID("55555555-5555-5555-5555-555555555555")
    owner_id = UUID("77777777-7777-7777-7777-777777777777")
    submitted_at = datetime(2030, 4, 3, 12, 0, tzinfo=UTC)
    locked_at = datetime(2030, 4, 4, 12, 0, tzinfo=UTC)
    released_at = datetime(2030, 4, 5, 12, 0, tzinfo=UTC)

    submitted_task = Task(
        id=UUID("88888888-8888-8888-8888-888888888888"),
        case_id=case_id,
        role=StudyRole.B,
        status=TaskStatus.TASK_LOCKED,
    )
    locked_task = Task(
        id=UUID("99999999-9999-9999-9999-999999999999"),
        case_id=case_id,
        role=StudyRole.C,
        status=TaskStatus.TASK_LOCKED,
    )
    released_task = Task(
        id=UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"),
        case_id=case_id,
        role=StudyRole.D,
        status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
    )
    artifacts_by_task_id = {
        submitted_task.id: [
            TaskWorkArtifact(
                task_id=submitted_task.id,
                case_id=case_id,
                role=StudyRole.B,
                owner_user_id=owner_id,
                status=TaskWorkArtifactStatus.SUBMITTED,
                attribution_block_id=block_id,
                submitted_at=submitted_at,
                locked_at=submitted_at,
            )
        ],
        locked_task.id: [
            TaskWorkArtifact(
                task_id=locked_task.id,
                case_id=case_id,
                role=StudyRole.C,
                owner_user_id=owner_id,
                status=TaskWorkArtifactStatus.LOCKED,
                attribution_block_id=block_id,
                submitted_at=locked_at,
                locked_at=locked_at,
            )
        ],
        released_task.id: [
            TaskWorkArtifact(
                task_id=released_task.id,
                case_id=case_id,
                role=StudyRole.D,
                owner_user_id=owner_id,
                status=TaskWorkArtifactStatus.RELEASED,
                attribution_block_id=block_id,
                submitted_at=released_at,
                locked_at=released_at,
            )
        ],
    }

    assert role_completion_events(
        [submitted_task, locked_task, released_task],
        artifacts_by_task_id=artifacts_by_task_id,
    ) == [
        (submitted_at, "anes_b_eval"),
        (locked_at, "anes_c_eval"),
    ]


def test_get_my_dashboard_personal_goal_progress_uses_runtime_settings_targets(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    settings_response = client.get("/api/admin/operations/runtime-settings")
    assert settings_response.status_code == 200, settings_response.text
    update_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "personal_goal_anes_a_cases": 12,
            "personal_goal_anes_b_cases": 3,
            "personal_goal_anes_c_cases": 4,
            "personal_goal_anes_d_cases": 5,
            "expected_updated_at": settings_response.json()["settings"]["updated_at"],
            "reason": "dashboard_personal_goal_target_update",
        },
    )
    assert update_response.status_code == 200, update_response.text

    _login(client, username="rater1", password="rater-password")
    dashboard_response = client.get("/api/me/dashboard")
    assert dashboard_response.status_code == 200, dashboard_response.text
    goal_progress = dashboard_response.json()["personal_goal_progress"]
    role_progress = {row["workflow_role"]: row for row in goal_progress["roles"]}

    assert role_progress["A"]["goal_case_count"] == 12
    assert role_progress["B"]["goal_case_count"] == 3
    assert role_progress["C"]["goal_case_count"] == 4
    assert role_progress["D"]["goal_case_count"] == 5
    assert goal_progress["total_goal_case_count"] == 24
    assert goal_progress["total_remaining_case_count"] == 24


def test_get_my_dashboard_personal_goal_progress_marks_all_disabled_when_targets_are_zero(
    app_client,
) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    settings_response = client.get("/api/admin/operations/runtime-settings")
    assert settings_response.status_code == 200, settings_response.text
    update_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "personal_goal_anes_a_cases": 0,
            "personal_goal_anes_b_cases": 0,
            "personal_goal_anes_c_cases": 0,
            "personal_goal_anes_d_cases": 0,
            "expected_updated_at": settings_response.json()["settings"]["updated_at"],
            "reason": "dashboard_disable_all_personal_goals",
        },
    )
    assert update_response.status_code == 200, update_response.text

    _login(client, username="rater1", password="rater-password")
    dashboard_response = client.get("/api/me/dashboard")
    assert dashboard_response.status_code == 200, dashboard_response.text
    goal_progress = dashboard_response.json()["personal_goal_progress"]

    assert [row["workflow_role"] for row in goal_progress["roles"]] == ["A", "B", "C", "D"]
    assert all(row["is_disabled"] is True for row in goal_progress["roles"])
    assert all(row["goal_case_count"] == 0 for row in goal_progress["roles"])
    assert all(row["remaining_case_count"] == 0 for row in goal_progress["roles"])
    assert all(row["goal_met"] is False for row in goal_progress["roles"])
    assert goal_progress["total_completed_case_count"] == 0
    assert goal_progress["total_goal_case_count"] == 0
    assert goal_progress["total_remaining_case_count"] == 0
    assert goal_progress["total_goal_met"] is False


def test_study_progress_overview_tracks_component_statuses_and_full_history(app_client) -> None:
    app, client, _settings = app_client
    _create_block(
        client,
        block_id="progress-block-1",
        start=datetime(2030, 3, 1, 0, 0, tzinfo=UTC),
        end=datetime(2030, 3, 3, 23, 59, tzinfo=UTC),
    )
    _create_block(
        client,
        block_id="progress-block-2",
        start=datetime(2030, 3, 4, 0, 0, tzinfo=UTC),
        end=datetime(2030, 3, 7, 23, 59, tzinfo=UTC),
    )
    _login(client, username="admin", password="admin-password")
    _set_study_clock(client, override_utc=datetime(2030, 3, 7, 12, 0, tzinfo=UTC))

    _login(client, username="rater1", password="rater-password")

    case_payloads = [
        ("PROG-0001", "General Surgery", "Phase 1 in progress", "2030-03-01"),
        (
            "PROG-0002",
            "Cardiothoracic & Vascular Surgery",
            "Ready for Anes-B",
            "2030-03-01",
        ),
        (
            "PROG-0003",
            "Cardiothoracic & Vascular Surgery",
            "Anes-B assigned",
            "2030-03-02",
        ),
        ("PROG-0004", "Head & Neck Surgery", "Anes-B in progress", "2030-03-04"),
        ("PROG-0005", "General Surgery", "Anes-B complete", "2030-03-05"),
        (
            "PROG-0006",
            "Urologic & Gynecologic Surgery",
            "Subset awaiting A eval",
            "2030-03-02",
        ),
        (
            "PROG-0007",
            "Urologic & Gynecologic Surgery",
            "Subset A eval in progress",
            "2030-03-02",
        ),
        (
            "PROG-0008",
            "Neurosurgery",
            "Subset C assigned",
            "2030-03-04",
        ),
        (
            "PROG-0009",
            "Cutaneous & Reconstructive Surgery",
            "Subset C in progress",
            "2030-03-04",
        ),
        (
            "PROG-0010",
            "Orthopedic Surgery & Podiatry",
            "Subset fully complete",
            "2030-03-05",
        ),
    ]
    case_ids: list[str] = []
    for mrn, specialty, procedure_name, procedure_date in case_payloads:
        response = client.post(
            "/api/cases",
            json=_case_create_payload(
                **{
                    "patient_mrn": mrn,
                    "patient_first_name": "Progress",
                    "patient_last_name": "Case",
                    "procedure_date": procedure_date,
                    "surgical_specialty": specialty,
                    "procedure_name": procedure_name,
                }
            ),
        )
        assert response.status_code == 201, response.text
        case_ids.append(response.json()["id"])

    with app.state.session_factory() as session:
        user_ids = {
            username: _user_id_for_username(app, username)
            for username in ("rater2", "rater3", "rater4")
        }

        def ensure_secondary_task(
            *,
            case_id: str | UUID,
            role: StudyRole,
            assignee_username: str | None,
            status: TaskStatus,
            occurred_at: datetime | None = None,
            questionnaire_started_at: datetime | None = None,
        ) -> None:
            case_uuid = _case_uuid(session, case_id)
            task = session.exec(
                select(Task).where(Task.case_id == case_uuid, Task.role == role)
            ).first()
            assignee_user_id = (
                user_ids[assignee_username] if assignee_username is not None else None
            )
            if task is None:
                task = Task(
                    case_id=case_uuid,
                    role=role,
                    assignee_user_id=assignee_user_id,
                    status=status,
                )
            else:
                task.assignee_user_id = assignee_user_id
                task.status = status
            session.add(task)
            session.flush()
            if assignee_user_id is None:
                return
            artifact = session.exec(
                select(TaskWorkArtifact).where(TaskWorkArtifact.task_id == task.id)
            ).first()
            if artifact is None:
                case = session.get(Case, task.case_id)
                assert case is not None
                attribution_block_id = case.accrual_block_id or case.block_id
                assert attribution_block_id is not None
                artifact = TaskWorkArtifact(
                    task_id=task.id,
                    case_id=task.case_id,
                    role=task.role,
                    owner_user_id=assignee_user_id,
                    attribution_block_id=attribution_block_id,
                )
            artifact.owner_user_id = assignee_user_id
            artifact.status = (
                TaskWorkArtifactStatus.LOCKED
                if status == TaskStatus.TASK_LOCKED
                else TaskWorkArtifactStatus.ACTIVE
            )
            artifact.task_step = (
                "utility_questionnaire"
                if questionnaire_started_at is not None or status == TaskStatus.TASK_LOCKED
                else "task_started"
            )
            artifact.started_at = questionnaire_started_at
            artifact.questionnaire_started_at = questionnaire_started_at
            artifact.submitted_at = occurred_at if status == TaskStatus.TASK_LOCKED else None
            artifact.locked_at = occurred_at if status == TaskStatus.TASK_LOCKED else None
            session.add(artifact)
            session.flush()
            task.current_work_artifact_id = artifact.id
            session.add(task)

        def set_anes_a_state(
            *,
            case_id: str | UUID,
            case_status: CaseStatus,
            subset_selected: bool,
            chat_ehr_chart_review_completed_at: datetime | None = None,
            updated_plan_completed_at: datetime | None = None,
            questionnaire_started_at: datetime | None = None,
            locked_at: datetime | None = None,
        ) -> None:
            case = _case_record(session, case_id)
            task = _anes_task(session, case_id, StudyRole.A)
            artifact = session.exec(
                select(TaskWorkArtifact).where(TaskWorkArtifact.task_id == task.id)
            ).first()
            if artifact is None:
                attribution_block_id = case.accrual_block_id or case.block_id
                assert attribution_block_id is not None
                artifact = TaskWorkArtifact(
                    task_id=task.id,
                    case_id=task.case_id,
                    role=task.role,
                    owner_user_id=task.assignee_user_id,
                    attribution_block_id=attribution_block_id,
                )
            case.status = case_status
            case.subset_selected = subset_selected
            case.subset_locked_at = (
                (
                    updated_plan_completed_at
                    or chat_ehr_chart_review_completed_at
                    or questionnaire_started_at
                    or locked_at
                )
                if subset_selected
                else None
            )
            task.status = (
                TaskStatus.TASK_LOCKED if locked_at is not None else TaskStatus.TASK_IN_PROGRESS
            )
            artifact.status = (
                TaskWorkArtifactStatus.LOCKED
                if locked_at is not None
                else TaskWorkArtifactStatus.ACTIVE
            )
            artifact.chat_ehr_chart_review_completed_at = chat_ehr_chart_review_completed_at
            artifact.updated_plan_completed_at = updated_plan_completed_at
            artifact.questionnaire_started_at = questionnaire_started_at
            artifact.started_at = questionnaire_started_at
            artifact.submitted_at = locked_at
            artifact.locked_at = locked_at
            artifact.task_step = (
                "utility_questionnaire" if questionnaire_started_at else "manual_chart_review"
            )
            session.add(artifact)
            session.flush()
            task.current_work_artifact_id = artifact.id
            session.add(case)
            session.add(task)

        set_anes_a_state(
            case_id=case_ids[0],
            case_status=CaseStatus.CASE_PHASE_1_ACTIVE,
            subset_selected=False,
        )
        set_anes_a_state(
            case_id=case_ids[1],
            case_status=CaseStatus.CASE_PHASE_1_READY,
            subset_selected=False,
            chat_ehr_chart_review_completed_at=datetime(2030, 3, 1, 20, 0, tzinfo=UTC),
            locked_at=datetime(2030, 3, 1, 20, 30, tzinfo=UTC),
        )
        set_anes_a_state(
            case_id=case_ids[2],
            case_status=CaseStatus.CASE_PHASE_2_ACTIVE,
            subset_selected=False,
            chat_ehr_chart_review_completed_at=datetime(2030, 3, 2, 19, 0, tzinfo=UTC),
            locked_at=datetime(2030, 3, 2, 19, 30, tzinfo=UTC),
        )
        ensure_secondary_task(
            case_id=case_ids[2],
            role=StudyRole.B,
            assignee_username="rater2",
            status=TaskStatus.TASK_ASSIGNED,
        )
        set_anes_a_state(
            case_id=case_ids[3],
            case_status=CaseStatus.CASE_PHASE_2_ACTIVE,
            subset_selected=False,
            chat_ehr_chart_review_completed_at=datetime(2030, 3, 4, 19, 0, tzinfo=UTC),
            locked_at=datetime(2030, 3, 4, 19, 30, tzinfo=UTC),
        )
        ensure_secondary_task(
            case_id=case_ids[3],
            role=StudyRole.B,
            assignee_username="rater2",
            status=TaskStatus.TASK_IN_PROGRESS,
            questionnaire_started_at=datetime(2030, 3, 4, 20, 0, tzinfo=UTC),
        )
        set_anes_a_state(
            case_id=case_ids[4],
            case_status=CaseStatus.CASE_COMPLETE,
            subset_selected=False,
            chat_ehr_chart_review_completed_at=datetime(2030, 3, 5, 18, 0, tzinfo=UTC),
            locked_at=datetime(2030, 3, 5, 18, 30, tzinfo=UTC),
        )
        ensure_secondary_task(
            case_id=case_ids[4],
            role=StudyRole.B,
            assignee_username="rater2",
            status=TaskStatus.TASK_LOCKED,
            occurred_at=datetime(2030, 3, 5, 19, 0, tzinfo=UTC),
        )
        set_anes_a_state(
            case_id=case_ids[5],
            case_status=CaseStatus.CASE_PHASE_1_ACTIVE,
            subset_selected=True,
        )
        set_anes_a_state(
            case_id=case_ids[6],
            case_status=CaseStatus.CASE_PHASE_1_ACTIVE,
            subset_selected=True,
            updated_plan_completed_at=datetime(2030, 3, 2, 21, 0, tzinfo=UTC),
            questionnaire_started_at=datetime(2030, 3, 2, 21, 15, tzinfo=UTC),
        )
        set_anes_a_state(
            case_id=case_ids[7],
            case_status=CaseStatus.CASE_PHASE_2_ACTIVE,
            subset_selected=True,
            updated_plan_completed_at=datetime(2030, 3, 4, 21, 0, tzinfo=UTC),
            locked_at=datetime(2030, 3, 4, 21, 20, tzinfo=UTC),
        )
        ensure_secondary_task(
            case_id=case_ids[7],
            role=StudyRole.C,
            assignee_username="rater3",
            status=TaskStatus.TASK_ASSIGNED,
        )
        set_anes_a_state(
            case_id=case_ids[8],
            case_status=CaseStatus.CASE_PHASE_2_ACTIVE,
            subset_selected=True,
            updated_plan_completed_at=datetime(2030, 3, 4, 22, 0, tzinfo=UTC),
            locked_at=datetime(2030, 3, 4, 22, 20, tzinfo=UTC),
        )
        ensure_secondary_task(
            case_id=case_ids[8],
            role=StudyRole.C,
            assignee_username="rater3",
            status=TaskStatus.TASK_IN_PROGRESS,
            questionnaire_started_at=datetime(2030, 3, 4, 22, 45, tzinfo=UTC),
        )
        ensure_secondary_task(
            case_id=case_ids[8],
            role=StudyRole.D,
            assignee_username="rater4",
            status=TaskStatus.TASK_ASSIGNED,
        )
        set_anes_a_state(
            case_id=case_ids[9],
            case_status=CaseStatus.CASE_COMPLETE,
            subset_selected=True,
            updated_plan_completed_at=datetime(2030, 3, 5, 21, 0, tzinfo=UTC),
            locked_at=datetime(2030, 3, 5, 21, 20, tzinfo=UTC),
        )
        ensure_secondary_task(
            case_id=case_ids[9],
            role=StudyRole.B,
            assignee_username="rater2",
            status=TaskStatus.TASK_LOCKED,
            occurred_at=datetime(2030, 3, 5, 21, 30, tzinfo=UTC),
        )
        ensure_secondary_task(
            case_id=case_ids[9],
            role=StudyRole.C,
            assignee_username="rater3",
            status=TaskStatus.TASK_LOCKED,
            occurred_at=datetime(2030, 3, 5, 21, 40, tzinfo=UTC),
        )
        ensure_secondary_task(
            case_id=case_ids[9],
            role=StudyRole.D,
            assignee_username="rater4",
            status=TaskStatus.TASK_LOCKED,
            occurred_at=datetime(2030, 3, 5, 21, 50, tzinfo=UTC),
        )
        session.commit()

    _login(client, username="admin", password="admin-password")
    overview_response = client.get("/api/admin/dashboard/progress")
    assert overview_response.status_code == 200, overview_response.text
    overview = overview_response.json()

    assert overview["study_snapshot"] == {
        "total_case_count": 10,
        "phase_1_completed_case_count": 7,
        "phase_1_in_progress_case_count": 3,
        "phase_2_completed_case_count": 2,
        "phase_2_in_progress_case_count": 5,
    }

    assert overview["completed_task_series"]["daily"][0]["label"] == "3/1"
    assert overview["completed_task_series"]["daily"][-1]["label"] == "3/7"
    assert len(overview["completed_task_series"]["daily"]) == 7
    assert any(
        bucket["label"] == "3/3" and bucket["total"] == 0
        for bucket in overview["completed_task_series"]["daily"]
    )

    workflow_progress_row = overview["anes_a_workflow_progress"]
    assert workflow_progress_row["completed_case_count"] == 7
    assert workflow_progress_row["goal_case_count"] == 250
    assert {
        bucket["key"]: bucket["count"] for bucket in workflow_progress_row["status_buckets"]
    } == {
        "in_progress": 3,
        "completed": 7,
    }

    component_rows = {
        row["key"]: {bucket["key"]: bucket["count"] for bucket in row["status_buckets"]}
        for row in overview["study_component_progress"]
    }
    component_completed = {
        row["key"]: row["completed_case_count"] for row in overview["study_component_progress"]
    }

    assert component_rows["study_component_1"] == {
        "phase_1_in_progress": 3,
        "ready_for_anes_b": 3,
        "anes_b_assigned": 1,
        "anes_b_in_progress": 1,
        "complete": 2,
    }
    assert component_completed["study_component_1"] == 2
    assert component_rows["study_component_2"] == {
        "awaiting_anes_a_eval": 1,
        "anes_a_eval_in_progress": 1,
        "complete": 3,
    }
    assert component_rows["study_component_3"] == {
        "waiting_for_anes_c": 2,
        "anes_c_assigned": 1,
        "anes_c_in_progress": 1,
        "complete": 1,
    }
    assert component_rows["study_component_4"] == {
        "waiting_for_anes_d": 3,
        "anes_d_assigned": 1,
        "anes_d_in_progress": 0,
        "complete": 1,
    }
    assert component_completed["study_component_4"] == 1

    all_case_specialties = overview["specialty_distribution"]["all_cases"]["specialty_counts"]
    subset_specialties = overview["specialty_distribution"]["subset_cases"]["specialty_counts"]
    assert sum(all_case_specialties.values()) == 7
    assert sum(subset_specialties.values()) == 3
    assert all_case_specialties["Cardiothoracic & Vascular Surgery"] == 2
    assert subset_specialties["Cardiothoracic & Vascular Surgery"] == 0
    assert subset_specialties["Neurosurgery"] == 1


def test_rater_case_count_reports_split_completed_and_pending_tasks(app_client) -> None:
    app, client, _settings = app_client
    with app.state.session_factory() as session:
        users = {
            user.username: user
            for user in session.exec(
                select(User).where(User.username.in_(["rater1", "rater2"]))
            ).all()
        }
        completed_at = datetime(2030, 4, 1, 18, 0, tzinfo=UTC)
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        for index, (username, role, status) in enumerate(
            [
                ("rater1", StudyRole.A, TaskStatus.TASK_LOCKED),
                ("rater2", StudyRole.B, TaskStatus.TASK_LOCKED),
                ("rater2", StudyRole.C, TaskStatus.TASK_IN_PROGRESS),
            ],
            start=1,
        ):
            case = Case(
                anes_a_user_id=users["rater1"].id,
                rater_service="OR",
                patient_mrn=f"REPORT-{index:04d}",
                patient_first_name="Report",
                patient_last_name=f"Case {index}",
                block_id=block.id,
                accrual_block_id=block.id,
                index_accrued_at=completed_at,
                procedure_date=completed_at.date(),
                case_classification="outpatient_elective",
                surgical_specialty="General Surgery",
                procedure_name=f"Completed report case {index}",
            )
            session.add(case)
            session.flush()
            is_locked = status == TaskStatus.TASK_LOCKED
            task = Task(
                case_id=case.id,
                role=role,
                assignee_user_id=users[username].id,
                status=status,
            )
            session.add(task)
            session.flush()
            artifact = TaskWorkArtifact(
                task_id=task.id,
                case_id=case.id,
                role=role,
                owner_user_id=users[username].id,
                status=TaskWorkArtifactStatus.LOCKED
                if is_locked
                else TaskWorkArtifactStatus.ACTIVE,
                attribution_block_id=block.id,
                started_at=completed_at,
                submitted_at=completed_at if is_locked else None,
                locked_at=completed_at if is_locked else None,
            )
            session.add(artifact)
            session.flush()
            task.current_work_artifact_id = artifact.id
            session.add(task)
        session.commit()

    _login(client, username="admin", password="admin-password")
    response = client.get("/api/admin/dashboard/completed-cases-by-rater")
    assert response.status_code == 200, response.text
    rows = {row["username"]: row for row in response.json()["rows"]}

    assert rows["rater1"]["anes_a_completed_case_count"] == 1
    assert rows["rater1"]["total_completed_case_count"] == 1
    assert rows["rater2"]["anes_b_completed_case_count"] == 1
    assert rows["rater2"]["anes_c_completed_case_count"] == 0
    assert rows["rater2"]["total_completed_case_count"] == 1
    assert rows["rater3"]["total_completed_case_count"] == 0

    pending_response = client.get("/api/admin/dashboard/pending-cases-by-rater")
    assert pending_response.status_code == 200, pending_response.text
    pending_rows = {row["username"]: row for row in pending_response.json()["rows"]}

    assert pending_rows["rater1"]["anes_a_pending_case_count"] == 0
    assert pending_rows["rater1"]["total_pending_case_count"] == 0
    assert pending_rows["rater2"]["anes_b_pending_case_count"] == 0
    assert pending_rows["rater2"]["anes_c_pending_case_count"] == 1
    assert pending_rows["rater2"]["total_pending_case_count"] == 1
    assert pending_rows["rater3"]["total_pending_case_count"] == 0


def test_study_progress_overview_filters_by_case_owner_scope(app_client) -> None:
    app, client, _settings = app_client

    def create_case_for(username: str, mrn: str, procedure_name: str) -> str:
        password = {
            "rater1": "rater-password",
            "rater2": "rater2-password",
        }.get(username, f"{username}-pass")
        _login(client, username=username, password=password)
        response = client.post(
            "/api/cases",
            json=_case_create_payload(
                **{
                    "patient_mrn": mrn,
                    "patient_first_name": "Owner",
                    "patient_last_name": "Filtered",
                    "procedure_date": "2030-04-01",
                    "surgical_specialty": "General Surgery",
                    "procedure_name": procedure_name,
                }
            ),
        )
        assert response.status_code == 201, response.text
        return response.json()["id"]

    case_1 = create_case_for("rater1", "OWNER-0001", "Owner one in progress")
    case_2 = create_case_for("rater1", "OWNER-0002", "Owner one complete")
    case_3 = create_case_for("rater2", "OWNER-0003", "Owner two ready")

    with app.state.session_factory() as session:
        rater2_id = _user_id_for_username(app, "rater2")
        case_2_uuid = _case_uuid(session, case_2)

        case = _case_record(session, case_1)
        case.status = CaseStatus.CASE_PHASE_1_ACTIVE
        case.subset_selected = False
        task = _anes_task(session, case_1, StudyRole.A)
        artifact = _task_work_artifact_record(session, task)
        task.status = TaskStatus.TASK_IN_PROGRESS
        artifact.task_step = "manual_chart_review"
        artifact.chat_ehr_chart_review_completed_at = None
        artifact.updated_plan_completed_at = None
        artifact.started_at = datetime(2030, 4, 1, 16, 15, tzinfo=UTC)
        artifact.questionnaire_started_at = None
        artifact.locked_at = None
        session.add(case)
        session.add(task)
        session.add(artifact)

        case = _case_record(session, case_2)
        case.status = CaseStatus.CASE_COMPLETE
        case.subset_selected = False
        task = _anes_task(session, case_2, StudyRole.A)
        artifact = _task_work_artifact_record(session, task)
        task.status = TaskStatus.TASK_LOCKED
        artifact.status = TaskWorkArtifactStatus.LOCKED
        artifact.task_step = "utility_questionnaire"
        artifact.chat_ehr_chart_review_completed_at = datetime(2030, 4, 1, 18, 0, tzinfo=UTC)
        artifact.updated_plan_completed_at = None
        artifact.started_at = datetime(2030, 4, 1, 18, 5, tzinfo=UTC)
        artifact.questionnaire_started_at = datetime(2030, 4, 1, 18, 5, tzinfo=UTC)
        artifact.locked_at = datetime(2030, 4, 1, 18, 30, tzinfo=UTC)
        session.add(case)
        session.add(task)
        session.add(artifact)
        b_task = Task(
            case_id=case_2_uuid,
            role=StudyRole.B,
            assignee_user_id=rater2_id,
            status=TaskStatus.TASK_LOCKED,
        )
        session.add(b_task)
        session.flush()
        b_attribution_block_id = case.block_id
        assert b_attribution_block_id is not None
        b_artifact = TaskWorkArtifact(
            task_id=b_task.id,
            case_id=case_2_uuid,
            role=StudyRole.B,
            owner_user_id=rater2_id,
            status=TaskWorkArtifactStatus.LOCKED,
            attribution_block_id=b_attribution_block_id,
            task_step="utility_questionnaire",
            started_at=datetime(2030, 4, 1, 18, 35, tzinfo=UTC),
            questionnaire_started_at=datetime(2030, 4, 1, 18, 35, tzinfo=UTC),
            submitted_at=datetime(2030, 4, 1, 19, 0, tzinfo=UTC),
            locked_at=datetime(2030, 4, 1, 19, 0, tzinfo=UTC),
        )
        session.add(b_artifact)
        session.flush()
        b_task.current_work_artifact_id = b_artifact.id
        session.add(b_task)

        case = _case_record(session, case_3)
        case.status = CaseStatus.CASE_PHASE_1_READY
        case.subset_selected = False
        task = _anes_task(session, case_3, StudyRole.A)
        artifact = _task_work_artifact_record(session, task)
        task.status = TaskStatus.TASK_LOCKED
        artifact.status = TaskWorkArtifactStatus.LOCKED
        artifact.task_step = "utility_questionnaire"
        artifact.chat_ehr_chart_review_completed_at = datetime(2030, 4, 1, 20, 0, tzinfo=UTC)
        artifact.updated_plan_completed_at = None
        artifact.started_at = datetime(2030, 4, 1, 20, 5, tzinfo=UTC)
        artifact.questionnaire_started_at = datetime(2030, 4, 1, 20, 5, tzinfo=UTC)
        artifact.locked_at = datetime(2030, 4, 1, 20, 30, tzinfo=UTC)
        session.add(case)
        session.add(task)
        session.add(artifact)
        session.commit()

    rater2_id = _user_id_for_username(app, "rater2")
    rater1_id = _user_id_for_username(app, "rater1")

    _login(client, username="rater1", password="rater-password")

    all_cases_response = client.get("/api/admin/dashboard/progress")
    assert all_cases_response.status_code == 403, all_cases_response.text

    forbidden_response = client.get(
        "/api/admin/dashboard/progress",
        params={"case_scope": "selected", "owner_user_ids": str(rater2_id)},
    )
    assert forbidden_response.status_code == 403, forbidden_response.text

    _login(client, username="admin", password="admin-password")

    selected_single_response = client.get(
        "/api/admin/dashboard/progress",
        params={"case_scope": "selected", "owner_user_ids": str(rater2_id)},
    )
    assert selected_single_response.status_code == 200, selected_single_response.text
    assert selected_single_response.json()["study_snapshot"]["total_case_count"] == 1

    selected_multi_response = client.get(
        "/api/admin/dashboard/progress",
        params=[
            ("case_scope", "selected"),
            ("owner_user_ids", str(rater1_id)),
            ("owner_user_ids", str(rater2_id)),
        ],
    )
    assert selected_multi_response.status_code == 200, selected_multi_response.text
    assert selected_multi_response.json()["study_snapshot"]["total_case_count"] == 3

    clear_all_response = client.get(
        "/api/admin/dashboard/progress",
        params={"case_scope": "selected"},
    )
    assert clear_all_response.status_code == 200, clear_all_response.text
    assert clear_all_response.json()["study_snapshot"]["total_case_count"] == 0
    assert clear_all_response.json()["anes_a_workflow_progress"]["completed_case_count"] == 0


def test_progress_pages_use_assignment_blocks_and_dashboard_analytics_use_accrual_blocks(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_1_id = _create_block(
        client,
        block_id="lens-block-1",
        start=datetime(2030, 4, 7, 0, 0, tzinfo=UTC),
        end=datetime(2030, 4, 13, 23, 59, tzinfo=UTC),
    )
    block_2_id = _create_block(
        client,
        block_id="lens-block-2",
        start=datetime(2030, 4, 14, 0, 0, tzinfo=UTC),
        end=datetime(2030, 4, 20, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=datetime(2030, 4, 7, 0, 0, tzinfo=UTC),
        hours_after_start=12,
        reason="lens_block_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "LENS-0001",
                "procedure_date": "2030-04-08",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Block lens case",
            }
        ),
    )
    assert create_response.status_code == 201, create_response.text
    case_id = create_response.json()["id"]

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
            "plan_text": "Lens initial plan",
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

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        a_task = _anes_task(session, case_id, StudyRole.A)
        locked_at = datetime(2030, 4, 8, 18, 0, tzinfo=UTC)
        case.block_id = block_2_id
        case.accrual_block_id = block_1_id
        case.status = CaseStatus.CASE_PHASE_1_READY
        artifact = _task_work_artifact_record(session, a_task)
        a_task.status = TaskStatus.TASK_LOCKED
        artifact.status = TaskWorkArtifactStatus.LOCKED
        artifact.task_step = "submitted"
        artifact.submitted_at = locked_at
        artifact.locked_at = locked_at
        session.add(case)
        session.add(a_task)
        session.add(artifact)
        session.commit()

    _login(client, username="admin", password="admin-password")
    overview_response = client.get("/api/admin/dashboard/progress")
    assert overview_response.status_code == 200, overview_response.text
    overview = overview_response.json()
    overview_specialty_by_block = {
        bucket["label"]: bucket["total"]
        for bucket in overview["specialty_distribution"]["all_cases"]["specialty_counts_by_block"]
    }
    assert overview_specialty_by_block["lens-block-1"] == 0
    assert overview_specialty_by_block["lens-block-2"] == 1

    analytics_response = client.get("/api/admin/dashboard/analytics")
    assert analytics_response.status_code == 200, analytics_response.text
    analytics = analytics_response.json()
    analytics_by_block = {
        bucket["label"]: bucket["total"]
        for bucket in analytics["completed_task_series"]["by_block_8"]
    }
    assert analytics_by_block["lens-block-1"] > 0
    assert analytics_by_block["lens-block-2"] == 0


def test_admin_dashboard_analytics_matches_progress_metric_closeout_semantics(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_1_start = datetime(2030, 6, 1, 0, 0, tzinfo=UTC)
    accrual_block_id = _create_block(
        client,
        block_id="analytics-parity-accrual",
        start=block_1_start,
        end=block_1_start + timedelta(days=6, hours=23, minutes=59),
    )
    block_2_start = datetime(2030, 6, 8, 0, 0, tzinfo=UTC)
    assignment_block_id = _create_block(
        client,
        block_id="analytics-parity-assignment",
        start=block_2_start,
        end=block_2_start + timedelta(days=6, hours=23, minutes=59),
    )
    _anchor_clock_within_block(
        client,
        start=block_2_start,
        hours_after_start=12,
        reason="analytics_parity_closeout_anchor",
    )

    chat_completed_at = datetime(2030, 6, 2, 20, 0, tzinfo=UTC)
    updated_completed_at = datetime(2030, 6, 3, 20, 0, tzinfo=UTC)
    old_terminal_at = datetime(2030, 6, 3, 21, 0, tzinfo=UTC)
    latest_terminal_at = datetime(2030, 6, 4, 22, 0, tzinfo=UTC)
    secondary_completed_at = datetime(2030, 6, 5, 20, 0, tzinfo=UTC)
    no_completion_at = datetime(2030, 6, 6, 20, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        users = {
            user.username: user
            for user in session.exec(
                select(User).where(User.username.in_(["rater1", "rater2"]))
            ).all()
        }
        rater1_id = users["rater1"].id
        rater2_id = users["rater2"].id

        def add_case(
            *,
            mrn: str,
            procedure_name: str,
            status: CaseStatus,
            subset_selected: bool,
            block_id: UUID,
            accrual_id: UUID,
        ) -> Case:
            case = Case(
                anes_a_user_id=rater1_id,
                rater_service="OR",
                patient_mrn=mrn,
                patient_first_name="Analytics",
                patient_last_name="Parity",
                block_id=block_id,
                accrual_block_id=accrual_id,
                index_accrued_at=block_1_start,
                procedure_date=block_1_start.date(),
                case_classification="outpatient_elective",
                surgical_specialty="General Surgery",
                procedure_name=procedure_name,
                status=status,
                subset_selected=subset_selected,
            )
            session.add(case)
            session.flush()
            return case

        moved_case = add_case(
            mrn="ANALYTICS-PARITY-001",
            procedure_name="Subset false chat workflow moved case",
            status=CaseStatus.CASE_PHASE_1_READY,
            subset_selected=False,
            block_id=assignment_block_id,
            accrual_id=accrual_block_id,
        )
        _add_task_with_current_artifact(
            session,
            case_id=moved_case.id,
            role=StudyRole.A,
            assignee_user_id=rater1_id,
            status=TaskStatus.TASK_LOCKED,
            artifact_status=TaskWorkArtifactStatus.LOCKED,
            task_step=TaskStep.SUBMITTED,
            submitted_at=chat_completed_at + timedelta(minutes=20),
            locked_at=chat_completed_at + timedelta(minutes=20),
            chat_ehr_chart_review_completed_at=chat_completed_at,
        )

        subset_case = add_case(
            mrn="ANALYTICS-PARITY-002",
            procedure_name="Subset true updated workflow latest terminal case",
            status=CaseStatus.CASE_COMPLETE,
            subset_selected=True,
            block_id=assignment_block_id,
            accrual_id=assignment_block_id,
        )
        a_task = _add_task_with_current_artifact(
            session,
            case_id=subset_case.id,
            role=StudyRole.A,
            assignee_user_id=rater1_id,
            status=TaskStatus.TASK_LOCKED,
            artifact_status=TaskWorkArtifactStatus.LOCKED,
            task_step=TaskStep.UPDATED_PLAN,
            submitted_at=old_terminal_at - timedelta(minutes=5),
            locked_at=old_terminal_at,
            updated_plan_completed_at=updated_completed_at,
        )
        latest_a_artifact = TaskWorkArtifact(
            task_id=a_task.id,
            case_id=subset_case.id,
            role=StudyRole.A,
            owner_user_id=rater1_id,
            status=TaskWorkArtifactStatus.LOCKED,
            attribution_block_id=assignment_block_id,
            task_step=TaskStep.SUBMITTED,
            submitted_at=latest_terminal_at - timedelta(minutes=10),
            locked_at=latest_terminal_at,
        )
        session.add(latest_a_artifact)
        session.flush()
        a_task.current_work_artifact_id = latest_a_artifact.id
        session.add(a_task)
        _add_task_with_current_artifact(
            session,
            case_id=subset_case.id,
            role=StudyRole.B,
            assignee_user_id=rater2_id,
            status=TaskStatus.TASK_LOCKED,
            artifact_status=TaskWorkArtifactStatus.LOCKED,
            task_step=TaskStep.SUBMITTED,
            submitted_at=secondary_completed_at,
            locked_at=secondary_completed_at,
        )

        no_completion_case = add_case(
            mrn="ANALYTICS-PARITY-003",
            procedure_name="Terminal status without completion timestamp case",
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
            subset_selected=True,
            block_id=assignment_block_id,
            accrual_id=assignment_block_id,
        )
        _add_task_with_current_artifact(
            session,
            case_id=no_completion_case.id,
            role=StudyRole.A,
            assignee_user_id=rater1_id,
            status=TaskStatus.TASK_LOCKED,
            artifact_status=TaskWorkArtifactStatus.LOCKED,
            task_step=TaskStep.SUBMITTED,
            opened_at=no_completion_at,
        )
        _add_task_with_current_artifact(
            session,
            case_id=no_completion_case.id,
            role=StudyRole.B,
            assignee_user_id=rater2_id,
            status=TaskStatus.TASK_LOCKED,
            artifact_status=TaskWorkArtifactStatus.LOCKED,
            task_step=TaskStep.SUBMITTED,
            opened_at=no_completion_at,
        )

        void_case = add_case(
            mrn="ANALYTICS-PARITY-004",
            procedure_name="Void case excluded from closeout analytics",
            status=CaseStatus.CASE_VOID,
            subset_selected=True,
            block_id=assignment_block_id,
            accrual_id=assignment_block_id,
        )
        _add_task_with_current_artifact(
            session,
            case_id=void_case.id,
            role=StudyRole.A,
            assignee_user_id=rater1_id,
            status=TaskStatus.TASK_LOCKED,
            artifact_status=TaskWorkArtifactStatus.LOCKED,
            task_step=TaskStep.UPDATED_PLAN,
            submitted_at=latest_terminal_at,
            locked_at=latest_terminal_at,
            updated_plan_completed_at=updated_completed_at,
        )
        _add_task_with_current_artifact(
            session,
            case_id=void_case.id,
            role=StudyRole.B,
            assignee_user_id=rater2_id,
            status=TaskStatus.TASK_LOCKED,
            artifact_status=TaskWorkArtifactStatus.LOCKED,
            task_step=TaskStep.SUBMITTED,
            submitted_at=secondary_completed_at,
            locked_at=secondary_completed_at,
        )
        session.commit()

    with app.state.session_factory() as session:
        cases = all_non_void_cases(session)
        tasks = tasks_for_cases(session, case_ids=[case.id for case in cases])
        task_map = tasks_by_case_role(tasks)
        artifacts_by_task_id = load_preserved_task_work_artifacts_for_tasks(
            session,
            tasks=tasks,
        )
        resolved_settings, today = resolve_progress_clock(session)
        expected_daily = build_daily_completion_series(
            events=task_completion_events(
                cases,
                task_map,
                artifacts_by_task_id=artifacts_by_task_id,
            ),
            settings=resolved_settings,
            today=today,
            window_days=28,
        )
        expected_blocks = build_case_block_completion_series(
            cases=cases,
            recent_blocks=sorted_recent_blocks(session),
            task_map=task_map,
            block_lens="accrual",
            artifacts_by_task_id=artifacts_by_task_id,
        )
        expected_assigned = {role.value: set() for role in (StudyRole.A, StudyRole.B)}
        expected_completed = {role.value: set() for role in (StudyRole.A, StudyRole.B)}
        for task in tasks:
            role = StudyRole(str(task.role))
            if role not in (StudyRole.A, StudyRole.B):
                continue
            if task.assignee_user_id is not None:
                expected_assigned[role.value].add(task.case_id)
            if (
                terminal_completion_datetime(
                    None,
                    task=task,
                    artifacts_by_task_id=artifacts_by_task_id,
                )
                is not None
            ):
                expected_completed[role.value].add(task.case_id)

    _login(client, username="admin", password="admin-password")
    response = client.get("/api/admin/dashboard/analytics")
    assert response.status_code == 200, response.text
    analytics = response.json()

    expected_daily_by_label = {
        bucket.label: {"tasks": bucket.tasks, "total": bucket.total} for bucket in expected_daily
    }
    actual_daily_by_label = {
        bucket["label"]: {"tasks": bucket["tasks"], "total": bucket["total"]}
        for bucket in analytics["completed_task_series"]["daily_28d"]
    }
    for label in ("6/2", "6/3", "6/4", "6/5", "6/6"):
        assert actual_daily_by_label[label] == expected_daily_by_label[label]
    assert expected_daily_by_label["6/2"]["tasks"]["chart_review_plan_creation"] == 1
    assert expected_daily_by_label["6/2"]["tasks"]["anes_a_eval"] == 0
    assert expected_daily_by_label["6/3"]["tasks"]["chart_review_plan_creation"] == 1
    assert expected_daily_by_label["6/3"]["tasks"]["anes_a_eval"] == 0
    assert expected_daily_by_label["6/4"]["tasks"]["anes_a_eval"] == 1
    assert expected_daily_by_label["6/5"]["tasks"]["anes_b_eval"] == 1
    assert expected_daily_by_label["6/6"]["total"] == 0

    expected_blocks_by_label = {
        bucket.label: {"tasks": bucket.tasks, "total": bucket.total} for bucket in expected_blocks
    }
    actual_blocks_by_label = {
        bucket["label"]: {"tasks": bucket["tasks"], "total": bucket["total"]}
        for bucket in analytics["completed_task_series"]["by_block_8"]
    }
    for label in ("analytics-parity-accrual", "analytics-parity-assignment"):
        assert actual_blocks_by_label[label] == expected_blocks_by_label[label]
    assert expected_blocks_by_label["analytics-parity-accrual"]["tasks"] == {
        "chart_review_plan_creation": 1,
        "anes_a_eval": 0,
        "anes_b_eval": 0,
        "anes_c_eval": 0,
        "anes_d_eval": 0,
    }
    assert expected_blocks_by_label["analytics-parity-assignment"]["tasks"] == {
        "chart_review_plan_creation": 1,
        "anes_a_eval": 1,
        "anes_b_eval": 1,
        "anes_c_eval": 0,
        "anes_d_eval": 0,
    }

    progress_by_role = {row["workflow_role"]: row for row in analytics["workflow_case_progress"]}
    for role in ("A", "B"):
        assert progress_by_role[role]["assigned_count"] == len(expected_assigned[role])
        assert progress_by_role[role]["completed_count"] == len(expected_completed[role])
    assert progress_by_role["A"]["assigned_count"] == 3
    assert progress_by_role["A"]["completed_count"] == 2
    assert progress_by_role["B"]["assigned_count"] == 2
    assert progress_by_role["B"]["completed_count"] == 1


def test_admin_dashboard_analytics_uses_sql_aggregates_without_broad_hydration(
    app_client,
) -> None:
    app, client, _settings = app_client
    start = datetime(2030, 4, 10, 8, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="analytics-sql-aggregates",
        start=start,
        end=start + timedelta(days=7),
    )
    _anchor_clock_within_block(
        client,
        start=start,
        hours_after_start=12,
        reason="analytics_sql_aggregates_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="ANALYTICS-SQL",
            procedure_date=start.date().isoformat(),
            surgical_specialty="General Surgery",
            procedure_name="Analytics aggregate case",
        ),
    )
    assert create_response.status_code == 201, create_response.text
    case_id = create_response.json()["id"]

    completed_at = start + timedelta(hours=6)
    with app.state.session_factory() as session:
        rater2_id = _user_id_for_username(app, "rater2")
        case = _case_record(session, case_id)
        case.status = CaseStatus.CASE_COMPLETE
        case.subset_selected = True
        case.block_id = block_id
        case.accrual_block_id = block_id
        a_task = _anes_task(session, case_id, StudyRole.A)
        a_artifact = _task_work_artifact_record(session, a_task)
        a_task.status = TaskStatus.TASK_LOCKED
        a_artifact.status = TaskWorkArtifactStatus.LOCKED
        a_artifact.updated_plan_completed_at = completed_at - timedelta(minutes=15)
        a_artifact.submitted_at = completed_at
        a_artifact.locked_at = completed_at
        b_task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=rater2_id,
            status=TaskStatus.TASK_LOCKED,
        )
        session.add(b_task)
        session.flush()
        b_artifact = TaskWorkArtifact(
            task_id=b_task.id,
            case_id=case.id,
            role=StudyRole.B,
            owner_user_id=rater2_id,
            status=TaskWorkArtifactStatus.LOCKED,
            attribution_block_id=block_id,
            submitted_at=completed_at + timedelta(minutes=30),
            locked_at=completed_at + timedelta(minutes=30),
        )
        session.add(b_artifact)
        session.flush()
        b_task.current_work_artifact_id = b_artifact.id
        session.add_all([case, a_task, a_artifact, b_task])
        session.commit()

    loaded_models: list[str] = []

    def record_load(target, _context) -> None:
        loaded_models.append(type(target).__name__)

    for model in (Case, Task, TaskWorkArtifact):
        event.listen(model, "load", record_load)
    try:
        _login(client, username="admin", password="admin-password")
        response = client.get("/api/admin/dashboard/analytics")
    finally:
        for model in (Case, Task, TaskWorkArtifact):
            event.remove(model, "load", record_load)

    assert response.status_code == 200, response.text
    assert loaded_models == []
    analytics = response.json()
    progress_by_role = {row["workflow_role"]: row for row in analytics["workflow_case_progress"]}
    assert progress_by_role["A"]["assigned_count"] == 1
    assert progress_by_role["A"]["completed_count"] == 1
    assert progress_by_role["B"]["assigned_count"] == 1
    assert progress_by_role["B"]["completed_count"] == 1
    assert any(
        bucket["block_id"] == str(block_id) and bucket["total"] >= 3
        for bucket in analytics["completed_task_series"]["by_block_8"]
    )


def test_admin_dashboard_metrics_split_operational_and_exception_buckets(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 5, 5, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="admin-dashboard-metrics",
        start=block_start,
        end=datetime(2030, 5, 11, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        hours_after_start=8,
        reason="admin_dashboard_metrics_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_ids: list[str] = []
    for index, procedure_name in enumerate(
        (
            "Active only case",
            "Needs reassignment case",
            "Assignment concern escalation case",
            "Protocol deviation case",
            "Case-level protocol deviation case",
        ),
        start=1,
    ):
        create_response = client.post(
            "/api/cases",
            json=_case_create_payload(
                **{
                    "patient_mrn": f"ADMIN-METRIC-{index:04d}",
                    "procedure_date": f"2030-05-{index + 5:02d}",
                    "surgical_specialty": "General Surgery",
                    "procedure_name": procedure_name,
                }
            ),
        )
        assert create_response.status_code == 201, create_response.text
        case_ids.append(create_response.json()["id"])

    with app.state.session_factory() as session:
        rater_two_id = _user_id_for_username(app, "rater2")
        task_now = datetime(2030, 5, 6, 12, 0, tzinfo=UTC)
        for case_id in case_ids:
            case = _case_record(session, case_id)
            case.status = CaseStatus.CASE_PHASE_2_ACTIVE
            session.add(case)

        reassignment_task = Task(
            case_id=_case_uuid(session, case_ids[1]),
            role=StudyRole.B,
            assignee_user_id=rater_two_id,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            created_at=task_now,
            updated_at=task_now,
        )
        assignment_concern_task = Task(
            case_id=_case_uuid(session, case_ids[2]),
            role=StudyRole.B,
            assignee_user_id=rater_two_id,
            status=TaskStatus.TASK_ASSIGNED,
            created_at=task_now,
            updated_at=task_now,
        )
        deviation_task = Task(
            case_id=_case_uuid(session, case_ids[3]),
            role=StudyRole.B,
            assignee_user_id=rater_two_id,
            status=TaskStatus.TASK_ASSIGNED,
            created_at=task_now,
            updated_at=task_now,
        )
        session.add(reassignment_task)
        session.add(assignment_concern_task)
        session.add(deviation_task)
        session.flush()
        (
            assignment_concern_assignment,
            assignment_concern_artifact,
        ) = _ensure_current_assignment_artifact_for_task(
            session,
            task=assignment_concern_task,
            assigned_user_id=rater_two_id,
            decided_at=task_now,
        )
        session.add(
            ReviewerAssignmentConcern(
                task_id=assignment_concern_task.id,
                case_id=_case_uuid(session, case_ids[2]),
                assignment_decision_id=assignment_concern_assignment.id,
                task_work_artifact_id=assignment_concern_artifact.id,
                reviewer_user_id=rater_two_id,
                participant_user_id=_user_id_for_username(app, "rater1"),
                status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN,
                opened_at=task_now,
                response_due_at=task_now + timedelta(days=2),
                escalated_at=task_now + timedelta(days=1),
            )
        )
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=_case_uuid(session, case_ids[3]),
                task_id=deviation_task.id,
                occurred_at=task_now,
                payload_json={"reason": "pytest protocol deviation"},
            )
        )
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=_case_uuid(session, case_ids[4]),
                task_id=None,
                block_id=block_id,
                occurred_at=task_now,
                payload_json={"reason": "pytest case-level protocol deviation"},
            )
        )
        refresh_secondary_workflow_query_summary_for_tasks(
            session,
            (reassignment_task.id, assignment_concern_task.id, deviation_task.id),
        )
        session.commit()

    _login(client, username="admin", password="admin-password")
    dashboard_response = client.get("/api/admin/dashboard/summary")
    assert dashboard_response.status_code == 200, dashboard_response.text
    overview = dashboard_response.json()["overview"]
    assert overview["phase_2_active_cases"] == 5
    assert overview["needs_reassignment_cases"] == 1
    assert overview["assignment_concern_escalated_cases"] == 1
    assert overview["protocol_deviation_cases"] == 2
    assert overview["needs_admin_action_cases"] == 4


def test_admin_dashboard_assignment_preview_focus_uses_current_phase_1_block_preview_capabilities(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 10, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="dashboard-preview-focus",
        start=block_start,
        end=datetime(2030, 3, 16, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="dashboard_preview_focus")

    with app.state.session_factory() as session:
        block = session.get(StudyBlock, block_id)

    assert block is not None
    assert block.phase == BlockStatus.PHASE_1_ACTIVE

    _login(client, username="admin", password="admin-password")
    dashboard_response = client.get("/api/admin/dashboard/summary")
    assert dashboard_response.status_code == 200, dashboard_response.text
    phase_focus = dashboard_response.json()["phase_focus"]

    assert phase_focus["current_phase_1_block"]["id"] == str(block_id)
    assert phase_focus["assignment_preview_block"]["id"] == str(block_id)
    assert phase_focus["assignment_preview_block"]["phase"] == "phase_1_active"
    assert phase_focus["assignment_preview_block"]["draft_view_available"] is True
    assert phase_focus["assignment_preview_block"]["default_view_mode"] == "live"
    assert phase_focus["assignment_preview_block"]["live_view_available"] is True


def test_study_progress_counts_questionnaire_step_as_anes_a_eval_in_progress(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 8, 0, 0, tzinfo=UTC)
    _create_block(
        client,
        block_id="questionnaire-step-progress",
        start=block_start,
        end=datetime(2030, 3, 10, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="questionnaire_step_progress")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="PROG-QUESTIONNAIRE-0001",
            procedure_date="2030-03-08",
            surgical_specialty="General Surgery",
            procedure_name="Questionnaire step only",
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        case.subset_selected = True
        case.status = CaseStatus.CASE_PHASE_1_ACTIVE
        task = session.exec(
            select(Task).where(Task.case_id == case.id, Task.role == StudyRole.A)
        ).one()
        task.status = TaskStatus.TASK_IN_PROGRESS
        assert task.current_work_artifact_id is not None
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        artifact.task_step = TaskStep.UTILITY_QUESTIONNAIRE
        artifact.questionnaire_started_at = None
        artifact.submitted_at = None
        artifact.locked_at = None
        session.add(case)
        session.add(task)
        session.add(artifact)
        session.commit()

    _login(client, username="admin", password="admin-password")
    overview_response = client.get("/api/admin/dashboard/progress")
    assert overview_response.status_code == 200, overview_response.text
    component_2 = next(
        row
        for row in overview_response.json()["study_component_progress"]
        if row["key"] == "study_component_2"
    )
    status_counts = {bucket["key"]: bucket["count"] for bucket in component_2["status_buckets"]}
    assert status_counts["anes_a_eval_in_progress"] == 1
