# ruff: noqa: F403,F405,I001,F401


from .api_helpers import *
from datetime import UTC, datetime, timedelta
from uuid import uuid4
import pytest
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    AssignmentDecision,
    AssignmentQueueItem,
    AssignmentQueueReason,
    AssignmentQueueStatus,
    BlockPlanningAcceptedVersion,
    BlockStatus,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    SecondaryWorkflowQuerySummary,
    StudyRole,
    SystemEventType,
    TaskAssignmentExposureOverrideMode,
    TaskStatus,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TaskAssignmentRestriction,
    TaskRestrictionReasonCode,
    TaskRestrictionSource,
    TaskRestrictionStatus,
)
from study_app.models import TaskStep
from study_app.services.block_planner_context import BlockPlannerContext
from study_app.services.planner_publish_executor import execute_planner_publish_plan
from study_app.services.planner_publish_plan import (
    PlannerPublishAssignmentDelta,
    PlannerPublishPlan,
    PlannerPublishQueueDisposition,
    PlannerPublishReviewerConstraints,
    PlannerPublishRowDecision,
    PlannerPublishRowSubject,
    PlannerPublishTaskState,
    PublishAssignmentAction,
)
from study_app.services.public_ids import case_public_id, persist_case_with_public_root
from study_app.services.rater_completion_reports import completed_task_rows, pending_task_rows
from study_app.services.secondary_workflow_lifecycle import (
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.services.admin.task_workspace.detail import build_preview_task_detail
from study_app.services.admin_workspace_projections import (
    COMPLETED_EXPOSURE_OVERRIDE_DISABLED_REASON,
    build_exposure_blocked_evaluators,
)
from study_app.services.task_assignment_exposure_overrides import (
    create_task_assignment_exposure_override,
)
from study_app.services.task_state_helpers import task_stage_for_task_read
from study_app.sqltypes import sql_attr


def _add_assignment_restriction(
    session,
    *,
    case_id,
    block_id,
    role: StudyRole,
    restricted_user_id,
    status: TaskRestrictionStatus = TaskRestrictionStatus.ACTIVE,
) -> None:
    task_key = f"anes_{role.value.lower()}_evaluation"
    session.add(
        TaskAssignmentRestriction(
            case_id=case_id,
            block_id=block_id,
            role=role,
            task_key=task_key,
            restricted_user_id=restricted_user_id,
            status=status,
            source=TaskRestrictionSource.MANUAL_ADMIN,
            reason_code=TaskRestrictionReasonCode.OTHER,
            reason_note=f"Exclude from Anes-{role.value}",
        )
    )


def test_admin_cases_endpoint_returns_case_level_progress(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2026, 4, 1, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="block-admin-cases",
        start=block_start,
        end=datetime(2026, 4, 7, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="block_admin_cases_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "CASEVIEW0001",
                "procedure_date": "2026-04-02",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Admin case explorer row",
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
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    cases_response = client.get("/api/admin/cases?page=1&page_size=50")
    assert cases_response.status_code == 200, cases_response.text
    rows = cases_response.json()["items"]
    row = next(item for item in rows if item["case_id"] == str(case_id))
    a_task = _workspace_case_task_card(row, "A")
    b_task = _workspace_case_task_card(row, "B")
    assert row["case_display_name"] == case_response.json()["case_display_name"]
    assert row["block_label"] == "block-admin-cases"
    assert row["subset_selected"] is False
    assert row["owner_display_name"]
    assert a_task["current"]["task_id"] is not None
    assert b_task["current"]["task_id"] is not None
    assert b_task["current"]["status"] in {
        "task_assigned",
        "task_in_progress",
        "task_needs_reassignment",
        "task_locked",
    }
    assert b_task["current"]["task_stage"] is not None
    assert cases_response.json()["summary"]["total_cases"] >= 1
    assert "task_stage_counts" in cases_response.json()["summary"]


def test_admin_cases_db_sorted_page_only_loads_page_case_context(
    app_client,
    monkeypatch,
) -> None:
    app, client, _settings = app_client
    from study_app.services.admin import case_explorer as case_explorer_service

    block_start = datetime(2030, 8, 5, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="case-explorer-page-context",
        start=block_start,
        end=block_start + timedelta(days=7) - timedelta(minutes=1),
    )
    occurred_at = block_start + timedelta(hours=12)

    with app.state.session_factory() as session:
        rater_id = _user_id_for_username(app, "rater1")
        for index in range(7):
            pending_terminal_case = index == 6
            case = Case(
                block_id=block_id,
                accrual_block_id=block_id,
                anes_a_user_id=rater_id,
                rater_service="OR",
                patient_mrn=f"CASE-SCALE-{index:04d}",
                patient_first_name="Case",
                patient_last_name=f"Scale {index}",
                index_accrued_at=occurred_at,
                procedure_date=(occurred_at + timedelta(days=index)).date(),
                case_classification="outpatient_elective",
                surgical_specialty="General Surgery",
                procedure_name=f"Case explorer scale {index}",
                status=(
                    CaseStatus.CASE_PHASE_1_ACTIVE
                    if pending_terminal_case
                    else CaseStatus.CASE_PHASE_2_ACTIVE
                ),
                subset_selected=None if pending_terminal_case else index % 2 == 0,
            )
            persist_case_with_public_root(session, case=case)
            _add_task_with_current_artifact(
                session,
                case_id=case.id,
                role=StudyRole.A,
                assignee_user_id=rater_id,
                status=TaskStatus.TASK_LOCKED,
                artifact_status=TaskWorkArtifactStatus.LOCKED,
                task_step=TaskStep.SUBMITTED,
                started_at=occurred_at,
                submitted_at=occurred_at,
                locked_at=occurred_at,
            )
        session.commit()

    original_load_case_context = case_explorer_service._load_case_context
    loaded_case_counts: list[int] = []

    def tracked_load_case_context(session, *, case_ids):
        loaded_case_counts.append(len(case_ids))
        return original_load_case_context(session, case_ids=case_ids)

    monkeypatch.setattr(
        case_explorer_service,
        "_load_case_context",
        tracked_load_case_context,
    )

    _login(client, username="admin", password="admin-password")
    response = client.get(
        f"/api/admin/cases?page=1&page_size=2&block_id={block_id}&sort_key=procedure_date"
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 7
    assert payload["summary"]["total_cases"] == 7
    assert payload["summary"]["subset_cases"] == 3
    stage_counts = {item["key"]: item["count"] for item in payload["summary"]["task_stage_counts"]}
    assert stage_counts["anes_a_complete"] == 6
    assert stage_counts["anes_a_workflow_in_progress"] == 1
    assert loaded_case_counts
    assert max(loaded_case_counts) <= 2


def test_admin_cases_completed_filter_uses_timestamped_terminal_artifact_history(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 8, 20, 0, 0, tzinfo=UTC)
    _create_block(
        client,
        block_id="artifact-history-completed-filter",
        start=block_start,
        end=datetime(2030, 8, 26, 23, 59, tzinfo=UTC),
    )
    completed_at = datetime(2030, 8, 21, 12, 0, tzinfo=UTC)
    _anchor_clock_within_block(client, start=block_start, reason="artifact_history_completed")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="HISTORY-COMPLETE-0001",
            procedure_date="2030-08-21",
            surgical_specialty="General Surgery",
            procedure_name="Historical terminal artifact",
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]
    status_only_case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="HISTORY-STATUS-ONLY-0001",
            procedure_date="2030-08-21",
            surgical_specialty="General Surgery",
            procedure_name="Status-only terminal artifact",
        ),
    )
    assert status_only_case_response.status_code == 201, status_only_case_response.text
    status_only_case_id = status_only_case_response.json()["id"]

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        task = _anes_task(session, case.id, StudyRole.A)
        artifact = _task_work_artifact_record(session, task)
        artifact.status = TaskWorkArtifactStatus.SUBMITTED
        artifact.task_step = TaskStep.SUBMITTED
        artifact.submitted_at = completed_at
        task.current_work_artifact_id = None
        task.assignee_user_id = None
        task.status = TaskStatus.TASK_NEEDS_REASSIGNMENT
        session.add(artifact)
        session.add(task)

        status_only_case = _case_record(session, status_only_case_id)
        status_only_task = _anes_task(session, status_only_case.id, StudyRole.A)
        status_only_artifact = _task_work_artifact_record(session, status_only_task)
        status_only_artifact.status = TaskWorkArtifactStatus.SUBMITTED
        status_only_artifact.task_step = TaskStep.SUBMITTED
        status_only_artifact.submitted_at = None
        status_only_artifact.locked_at = None
        status_only_task.status = TaskStatus.TASK_LOCKED
        session.add(status_only_artifact)
        session.add(status_only_task)
        session.commit()

    _login(client, username="admin", password="admin-password")
    cases_response = client.get(
        "/api/admin/cases?page=1&page_size=50&workflow_role=A&workflow_progress=completed"
    )
    assert cases_response.status_code == 200, cases_response.text
    completed_case_ids = {item["case_id"] for item in cases_response.json()["items"]}
    assert str(status_only_case_id) not in completed_case_ids
    row = next(item for item in cases_response.json()["items"] if item["case_id"] == str(case_id))
    a_current = _workspace_case_task_card(row, "A")["current"]
    assert a_current["task_step"] == "submitted"
    assert a_current["submitted_at"] is not None


def test_admin_cases_explorer_returns_block_summary_and_draft_overlay(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2026, 4, 8, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="cases-merged-block",
        start=block_start,
        end=datetime(2026, 4, 14, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="cases_merged_block_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "MERGED-CASE-001",
                "procedure_date": "2026-04-09",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Merged explorer preview",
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
        plan_text="Initial merged explorer plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )

    _login(client, username="admin", password="admin-password")
    preview_payload = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    preview_a_row = next(
        row for row in preview_payload["task_rows"] if row["task_key"] == "anes_a_evaluation"
    )
    preview_b_row = next(
        row for row in preview_payload["task_rows"] if row["task_key"] == "anes_b_evaluation"
    )
    assert preview_a_row["task_step"] == "submitted"
    assert preview_a_row["task_stage"] == "submitted"
    assert preview_b_row["task_step"] is None
    assert preview_b_row["task_stage"] == "assigned"

    scoped_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases?page=1&page_size=50"
    )
    assert scoped_response.status_code == 200, scoped_response.text
    scoped_payload = scoped_response.json()
    assert scoped_payload["summary"]["block_context"]["block_id"] == str(block_id)
    assert scoped_payload["summary"]["block_context"]["phase_key"] == "phase_1_active"
    assert scoped_payload["summary"]["total_cases"] == 1
    assert scoped_payload["summary"]["subset_cases"] == 0
    assert any(
        item["key"] == "anes_a_complete" and item["count"] == 1
        for item in scoped_payload["summary"]["task_stage_counts"]
    )
    scoped_row = next(item for item in scoped_payload["items"] if item["case_id"] == str(case_id))
    assert _workspace_case_task_card(scoped_row, "B")["planned"] is not None
    assert _workspace_case_task_card(scoped_row, "B")["planned"]["status"] == "assigned"
    assert _workspace_case_task_card(scoped_row, "B")["planned"]["task_stage"] == "assigned"
    assert _workspace_case_task_card(scoped_row, "C")["planned"]["status"] == "not_applicable"
    assert _workspace_case_task_card(scoped_row, "D")["planned"]["status"] == "not_applicable"

    detail_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases/{case_id}/tasks/anes_b_evaluation"
    )
    assert detail_response.status_code == 200, detail_response.text
    assert detail_response.json()["planned"]["task_stage"] == "assigned"

    phase_filtered_response = client.get(
        "/api/admin/cases?page=1&page_size=50&block_phase=phase_1_active"
    )
    assert phase_filtered_response.status_code == 200, phase_filtered_response.text
    phase_payload = phase_filtered_response.json()
    assert phase_payload["summary"]["block_context"] is None
    assert phase_payload["summary"]["total_cases"] >= 1
    assert all(item["block_phase"] == "phase_1_active" for item in phase_payload["items"])


def test_admin_live_workspace_rejects_preview_version_context_and_keeps_nested_task_state(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 5, 22, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="cases-live-context-block",
        start=block_start,
        end=datetime(2030, 5, 28, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="cases_live_context_anchor")

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "LIVE-CONTEXT-001",
                "procedure_date": "2030-05-23",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Live workspace invariant",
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
        plan_text="Initial live invariant plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    planner_payload = _assignment_plan_payload(_get_assignment_preview_snapshot(client, block_id))
    accepted_version_id = planner_payload["live_version"]["id"]

    live_cases_response = client.get(f"/api/admin/cases?page=1&page_size=50&block_id={block_id}")
    assert live_cases_response.status_code == 200, live_cases_response.text

    live_tasks_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}&role=B"
    )
    assert live_tasks_response.status_code == 200, live_tasks_response.text
    live_b_task = next(item for item in live_tasks_response.json()["items"] if item["role"] == "B")
    assert live_b_task["current"]["task_id"] is not None
    assert live_b_task["current"]["assignee_display_name"]
    assert "assignee_display_name" not in live_b_task

    ignored_preview_context_response = client.get(
        "/api/admin/cases"
        f"?page=1&page_size=50&block_id={block_id}"
        f"&accepted_version_id={accepted_version_id}"
    )
    assert ignored_preview_context_response.status_code == 200, (
        ignored_preview_context_response.text
    )
    assert ignored_preview_context_response.json()["context"]["mode"] == "live"
    assert ignored_preview_context_response.json()["context"]["accepted_version_id"] is None


def test_admin_cases_explorer_supports_case_id_filter(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 4, 15, 0, 0, tzinfo=UTC)
    _create_block(
        client,
        block_id="cases-focus-block",
        start=block_start,
        end=datetime(2030, 4, 21, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="cases_focus_block_anchor")

    _login(client, username="rater1", password="rater-password")
    first_case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "FOCUS-CASE-001",
                "procedure_date": "2030-04-16",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Focused explorer case",
            }
        ),
    )
    assert first_case_response.status_code == 201, first_case_response.text
    first_case_id = first_case_response.json()["id"]

    second_case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "FOCUS-CASE-002",
                "procedure_date": "2030-04-17",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Background explorer case",
            }
        ),
    )
    assert second_case_response.status_code == 201, second_case_response.text

    _login(client, username="admin", password="admin-password")
    filtered_response = client.get(f"/api/admin/cases?page=1&page_size=50&case_id={first_case_id}")
    assert filtered_response.status_code == 200, filtered_response.text
    payload = filtered_response.json()
    assert payload["total"] == 1
    assert [item["case_id"] for item in payload["items"]] == [str(first_case_id)]
    assert payload["items"][0]["patient_mrn"] == "FOCUS-CASE-001"


def test_admin_cases_procedure_date_sort_ties_by_public_id_root(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 4, 22, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="cases-procedure-date-tie-breaker",
        start=block_start,
        end=datetime(2030, 4, 28, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(client, start=block_start, reason="cases_procedure_sort_anchor")

    _login(client, username="rater1", password="rater-password")
    case_ids: list[str] = []
    for index in range(2):
        response = client.post(
            "/api/cases",
            json=_case_create_payload(
                **{
                    "patient_mrn": f"PROC-SORT-{index + 1:03d}",
                    "procedure_date": "2030-04-23",
                    "surgical_specialty": "General Surgery",
                    "procedure_name": f"Procedure date tie case {index + 1}",
                }
            ),
        )
        assert response.status_code == 201, response.text
        case_ids.append(response.json()["id"])

    with app.state.session_factory() as session:
        cases = [_case_record(session, case_id) for case_id in case_ids]
        expected_case_ids = [
            str(case_ids[index])
            for index, _case in sorted(
                enumerate(cases),
                key=lambda indexed_case: indexed_case[1].public_id_root,
                reverse=True,
            )
        ]

    _login(client, username="admin", password="admin-password")
    response = client.get(
        f"/api/admin/cases?page=1&page_size=50&block_id={block_id}"
        "&sort_key=procedure_date&sort_direction=desc"
    )
    assert response.status_code == 200, response.text
    payload = response.json()

    assert [item["case_id"] for item in payload["items"]] == expected_case_ids


def test_admin_case_detail_groups_additional_restriction_blocked_evaluators(app_client) -> None:
    app, client, _settings = app_client
    block_id, case_id, _task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="case-detail-additional-exclusions",
        patient_mrn="CASE-DETAIL-EXCLUSIONS-001",
        procedure_name="Case detail additional exclusions",
    )
    _login(client, username="admin", password="admin-password")
    participant_user_id = _user_id_for_username(app, "rater4")
    missing_mode_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants",
        json={"user_id": str(participant_user_id)},
    )
    assert missing_mode_response.status_code == 422, missing_mode_response.text
    assert "mode" in missing_mode_response.text
    participant_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants?mode=live",
        json={"user_id": str(participant_user_id)},
    )
    assert participant_response.status_code == 200, participant_response.text
    missing_remove_mode_response = client.post(
        f"/api/admin/task-workspace/cases/{case_id}/participants/{participant_user_id}/remove",
        json={"reason": "Checking task workspace runtime guard."},
    )
    assert missing_remove_mode_response.status_code == 422, missing_remove_mode_response.text
    assert "mode" in missing_remove_mode_response.text
    additional_user_id = _user_id_for_username(app, "rater3")
    resolved_user_id = _user_id_for_username(app, "rater5")

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        owner_user_id = case.anes_a_user_id
        _add_assignment_restriction(
            session,
            case_id=case.id,
            block_id=block_id,
            role=StudyRole.B,
            restricted_user_id=additional_user_id,
        )
        _add_assignment_restriction(
            session,
            case_id=case.id,
            block_id=block_id,
            role=StudyRole.C,
            restricted_user_id=additional_user_id,
        )
        _add_assignment_restriction(
            session,
            case_id=case.id,
            block_id=block_id,
            role=StudyRole.D,
            restricted_user_id=participant_user_id,
        )
        _add_assignment_restriction(
            session,
            case_id=case.id,
            block_id=block_id,
            role=StudyRole.B,
            restricted_user_id=owner_user_id,
        )
        _add_assignment_restriction(
            session,
            case_id=case.id,
            block_id=block_id,
            role=StudyRole.D,
            restricted_user_id=resolved_user_id,
            status=TaskRestrictionStatus.RESOLVED,
        )
        session.commit()

    response = client.get(f"/api/admin/cases/{case_id}?block_id={block_id}")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "additional_assignment_exclusions" not in payload
    blocked_evaluators = payload["additional_restriction_blocked_evaluators"]
    assert len(blocked_evaluators) == 1
    blocked_evaluator = blocked_evaluators[0]
    assert blocked_evaluator["restricted_user_id"] == str(additional_user_id)
    assert blocked_evaluator["restricted_display_name"]
    assert blocked_evaluator["restricted_username"] == "rater3"
    assert blocked_evaluator["roles"] == ["B", "C"]
    assert blocked_evaluator["task_keys"] == ["anes_b_evaluation", "anes_c_evaluation"]
    assert blocked_evaluator["restriction_count"] == 2
    assert {restriction["task_key"] for restriction in blocked_evaluator["restrictions"]} == {
        "anes_b_evaluation",
        "anes_c_evaluation",
    }


def test_admin_case_detail_handles_active_assignment_concern_status_strings(app_client) -> None:
    app, client, _settings = app_client
    block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="admin-case-detail-assignment-exposure",
        patient_mrn="ADMIN-CASE-FRESHNESS-001",
        procedure_name="Admin case detail assignment exposure",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        assert task.assignee_user_id is not None
        assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
        assert assignment is not None
        assert task.current_work_artifact_id is not None
        session.add(
            ReviewerAssignmentConcern(
                task_id=task.id,
                case_id=task.case_id,
                assignment_decision_id=assignment.id,
                task_work_artifact_id=task.current_work_artifact_id,
                reviewer_user_id=task.assignee_user_id,
                participant_user_id=_user_id_for_username(app, "rater1"),
                status=ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN.value,
                opened_at=datetime(2030, 3, 15, 18, 0, tzinfo=UTC),
                response_due_at=datetime(2030, 3, 17, 18, 0, tzinfo=UTC),
                escalated_at=datetime(2030, 3, 16, 18, 0, tzinfo=UTC),
            )
        )
        session.commit()

    _login(client, username="admin", password="admin-password")
    response = client.get(f"/api/admin/cases/{case_id}?block_id={block_id}&mode=live")

    assert response.status_code == 200, response.text
    payload = response.json()
    task_detail = next(
        detail for detail in payload["task_details"] if detail["task_key"] == "anes_b_evaluation"
    )
    assert (
        task_detail["assignment_attention_state"]
        == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN.value
    )
    assert (
        task_detail["active_assignment_concern_status"]
        == ReviewerAssignmentConcernStatus.ESCALATED_TO_ADMIN.value
    )


def test_exposure_block_actions_allow_started_incomplete_prior_work(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="exposure-override-started-incomplete",
        patient_mrn="EXPOSURE-STARTED-001",
        procedure_name="Exposure started incomplete",
    )

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        task = _task_record(session, task_id)
        assert task.assignee_user_id is not None

        blocked = next(
            row
            for row in build_exposure_blocked_evaluators(session, case=case)
            if row.evaluator_user_id == task.assignee_user_id
        )
        assert blocked.fresh_assignment_action.available is True
        assert blocked.reinstate_prior_work_action.available is True
        assert {evidence.work_state for evidence in blocked.evidence} == {"started_incomplete"}

        override = create_task_assignment_exposure_override(
            session,
            case=case,
            evaluator_user_id=task.assignee_user_id,
            actor_user_id=_user_id_for_username(app, "admin"),
            mode=TaskAssignmentExposureOverrideMode.FRESH_ASSIGNMENT,
            reason="Started but incomplete work may be restarted blank.",
            target_task=task,
        )
        assert override.source_task_work_artifact_id == task.current_work_artifact_id


def test_exposure_block_actions_reject_completed_locked_prior_work(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="exposure-override-locked-complete",
        patient_mrn="EXPOSURE-LOCKED-001",
        procedure_name="Exposure locked complete",
    )

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        task = _task_record(session, task_id)
        assert task.assignee_user_id is not None
        assert task.current_work_artifact_id is not None
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        completed_at = datetime(2030, 3, 15, 18, 0, tzinfo=UTC)
        task.status = TaskStatus.TASK_LOCKED
        artifact.status = TaskWorkArtifactStatus.LOCKED
        artifact.task_step = TaskStep.SUBMITTED
        artifact.submitted_at = completed_at
        artifact.locked_at = completed_at
        session.add(task)
        session.add(artifact)
        session.flush()

        blocked = next(
            row
            for row in build_exposure_blocked_evaluators(session, case=case)
            if row.evaluator_user_id == task.assignee_user_id
        )
        assert blocked.roles == [StudyRole.B]
        assert blocked.fresh_assignment_action.available is False
        assert (
            blocked.fresh_assignment_action.disabled_reason
            == COMPLETED_EXPOSURE_OVERRIDE_DISABLED_REASON
        )
        assert blocked.reinstate_prior_work_action.available is False
        assert (
            blocked.reinstate_prior_work_action.disabled_reason
            == COMPLETED_EXPOSURE_OVERRIDE_DISABLED_REASON
        )
        assert {evidence.work_state for evidence in blocked.evidence} == {"completed_locked"}

        with pytest.raises(DomainConflictError, match="Completed locked reviewer work"):
            create_task_assignment_exposure_override(
                session,
                case=case,
                evaluator_user_id=task.assignee_user_id,
                actor_user_id=_user_id_for_username(app, "admin"),
                mode=TaskAssignmentExposureOverrideMode.FRESH_ASSIGNMENT,
                reason="Completed work should be immutable.",
                target_task=task,
            )


def test_admin_case_detail_protocol_flag_comes_from_lifecycle_payload(app_client) -> None:
    app, client, _settings = app_client
    block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="admin-case-detail-protocol-lifecycle",
        patient_mrn="ADMIN-CASE-PROTOCOL-001",
        procedure_name="Admin case detail protocol lifecycle",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        session.add(
            SystemEvent(
                event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                case_id=task.case_id,
                task_id=task.id,
                occurred_at=datetime(2030, 3, 15, 18, 0, tzinfo=UTC),
                payload_json={"reason": "pytest protocol detail"},
            )
        )
        session.commit()

    _login(client, username="admin", password="admin-password")
    response = client.get(f"/api/admin/cases/{case_id}?block_id={block_id}&mode=live")

    assert response.status_code == 200, response.text
    task_detail = next(
        detail
        for detail in response.json()["task_details"]
        if detail["task_key"] == "anes_b_evaluation"
    )
    assert task_detail["has_protocol_deviation"] is True
    assert task_detail["assignment_attention_state"] == "protocol_deviation"
    assert "protocol_deviation_recorded" in {
        finding["code"] for finding in task_detail["lifecycle"]["findings"]
    }


def test_admin_workspace_case_detail_returns_404_for_missing_case(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    response = client.get("/api/admin/cases/ABCDEF00")

    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "Case not found"


def test_admin_timeline_splits_chat_ehr_subset_and_updated_plan(app_client_all_selected) -> None:
    app, client, _settings = app_client_all_selected
    _set_runtime_goal_counts(
        client,
        component_1_goal_cases=1,
        component_4_goal_cases=1,
        reason="timeline_subset_selected_case",
    )
    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "ADMIN-TIMELINE-001",
                "procedure_date": "2030-03-15",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Timeline subset workflow",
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
        plan_text="Initial timeline plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )
    _post_anes_a_updated_plan_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        plan_text="Updated timeline plan",
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        task_id = _task_public_id_for(session, task)

    _post_task_submit_workflow_command(
        client,
        app,
        task_id,
        plan_text="Updated timeline plan",
        form_json={},
        questionnaire_json=_utility_questionnaire_payload(),
        self_reported_inactive_seconds=0,
    )

    _login(client, username="admin", password="admin-password")
    case_detail_response = client.get(f"/api/admin/cases/{case_id}")
    assert case_detail_response.status_code == 200, case_detail_response.text
    timeline = case_detail_response.json()["timeline"]
    titles = [event["title"] for event in timeline["events"]]
    chronological_titles = list(reversed(titles))
    assert "Anes-A Workflow completed" not in titles
    assert "ChatEHR Chart Review completed" in titles
    assert "Subset selected" in titles
    assert "Updated Plan completed" in titles
    assert "Anes-A Evaluation completed" in titles
    assert chronological_titles.index("Case created") < chronological_titles.index(
        "ChatEHR Chart Review completed"
    )
    assert chronological_titles.index(
        "ChatEHR Chart Review completed"
    ) < chronological_titles.index("Subset selected")
    assert chronological_titles.index("Subset selected") < chronological_titles.index(
        "Updated Plan completed"
    )
    assert chronological_titles.index("Updated Plan completed") < chronological_titles.index(
        "Anes-A Evaluation completed"
    )


def test_admin_read_models_include_assignment_and_accrual_block_context(app_client) -> None:
    app, client, _settings = app_client
    block_1_id = _create_block(
        client,
        block_id="admin-context-block-1",
        start=datetime(2030, 6, 2, 0, 0, tzinfo=UTC),
        end=datetime(2030, 6, 8, 23, 59, tzinfo=UTC),
    )
    block_2_id = _create_block(
        client,
        block_id="admin-context-block-2",
        start=datetime(2030, 6, 9, 0, 0, tzinfo=UTC),
        end=datetime(2030, 6, 15, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=datetime(2030, 6, 2, 0, 0, tzinfo=UTC),
        hours_after_start=12,
        reason="admin_context_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "ADMIN-CONTEXT-0001",
                "procedure_date": "2030-06-03",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Carry-forward context case",
            }
        ),
    )
    assert create_response.status_code == 201, create_response.text
    case_id = create_response.json()["id"]

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        case.block_id = block_2_id
        case.accrual_block_id = block_1_id
        case.status = CaseStatus.CASE_PHASE_2_ACTIVE
        case.updated_at = datetime(2030, 6, 3, 16, 0, tzinfo=UTC)
        session.add(case)
        _add_task_with_current_artifact(
            session,
            case_id=_case_uuid(session, case_id),
            role=StudyRole.B,
            assignee_user_id=_user_id_for_username(app, "rater2"),
            status=TaskStatus.TASK_ASSIGNED,
            task_step=TaskStep.TASK_STARTED,
            created_at=datetime(2030, 6, 3, 16, 0, tzinfo=UTC),
            updated_at=datetime(2030, 6, 3, 16, 0, tzinfo=UTC),
        )
        session.commit()

    _login(client, username="admin", password="admin-password")
    cases_response = client.get(f"/api/admin/cases?page=1&page_size=50&block_id={block_2_id}")
    assert cases_response.status_code == 200, cases_response.text
    case_row = cases_response.json()["items"][0]
    assert case_row["assignment_block_id"] == str(block_2_id)
    assert case_row["accrual_block_id"] == str(block_1_id)
    assert case_row["block_id"] == str(block_2_id)
    assert case_row["is_carry_forward"] is True
    assert case_row["index_accrued_at"] is not None

    assignments_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_2_id}&role=B"
    )
    assert assignments_response.status_code == 200, assignments_response.text
    assignment_row = assignments_response.json()["items"][0]
    assert assignment_row["assignment_block_id"] == str(block_2_id)
    assert assignment_row["accrual_block_id"] == str(block_1_id)
    assert assignment_row["block_id"] == str(block_2_id)
    assert assignment_row["is_carry_forward"] is True
    assert assignment_row["index_accrued_at"] is not None


def test_new_anes_a_and_planner_work_store_immutable_block_attribution(app_client) -> None:
    app, client, _settings = app_client
    block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="immutable-work-attribution",
        patient_mrn="IMMUTABLE-WORK-ATTR",
        procedure_name="Immutable work attribution",
    )

    with app.state.session_factory() as session:
        case = resolve_case_by_public_id(session, case_id)
        assert case is not None
        anes_a_task = _anes_task(session, case_id, StudyRole.A)
        anes_b_task = _task_record(session, task_id)
        anes_a_artifact = session.get(TaskWorkArtifact, anes_a_task.current_work_artifact_id)
        anes_b_artifact = session.get(TaskWorkArtifact, anes_b_task.current_work_artifact_id)
        assignment = session.exec(
            select(AssignmentDecision).where(AssignmentDecision.task_id == anes_b_task.id)
        ).one()
        case_block_id = case.block_id
        anes_a_attribution_block_id = (
            anes_a_artifact.attribution_block_id if anes_a_artifact is not None else None
        )
        anes_b_attribution_block_id = (
            anes_b_artifact.attribution_block_id if anes_b_artifact is not None else None
        )
        assignment_block_id = assignment.assignment_block_id

    assert case_block_id == block_id
    assert anes_a_attribution_block_id == block_id
    assert anes_b_attribution_block_id == block_id
    assert assignment_block_id == block_id


def test_carry_forward_publish_attributes_new_work_to_publish_block(app_client) -> None:
    app, client, _settings = app_client
    source_start = datetime(2030, 10, 1, 0, 0, tzinfo=UTC)
    target_start = datetime(2030, 10, 8, 0, 0, tzinfo=UTC)
    source_block_id = _create_block(
        client,
        block_id="carry-forward-attribution-source",
        start=source_start,
        end=datetime(2030, 10, 7, 23, 59, tzinfo=UTC),
    )
    target_block_id = _create_block(
        client,
        block_id="carry-forward-attribution-target",
        start=target_start,
        end=datetime(2030, 10, 14, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=source_start,
        hours_after_start=12,
        reason="carry_forward_attribution_source_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "CARRY-FWD-ATTR-001",
                "procedure_date": "2030-10-02",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Carry-forward attribution case",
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
        plan_text="Initial carry-forward attribution plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        assert case.block_id == source_block_id

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        target_block = session.get(StudyBlock, target_block_id)
        reviewer = session.exec(select(User).where(User.username == "rater2")).one()
        admin = session.exec(select(User).where(User.username == "admin")).one()
        assert target_block is not None
        assert case.block_id == source_block_id
        assert (
            session.exec(
                select(Task).where(Task.case_id == case.id, Task.role == StudyRole.B)
            ).first()
            is None
        )

        draft = BlockPlanningDraft(
            block_id=target_block_id,
            planned_assignments_json={str(case.id): {"anes_b_evaluation": str(reviewer.id)}},
        )
        accepted_version = BlockPlanningAcceptedVersion(
            block_id=target_block_id,
            version_number=1,
            planned_assignments_json={str(case.id): {"anes_b_evaluation": str(reviewer.id)}},
            accepted_by_user_id=admin.id,
        )
        session.add(draft)
        session.add(accepted_version)
        session.flush()

        plan = PlannerPublishPlan(
            rows=[
                PlannerPublishRowDecision(
                    subject=PlannerPublishRowSubject(
                        case=case,
                        case_id=case_id,
                        case_uuid=case.id,
                        case_display_name=case.patient_mrn,
                        role=StudyRole.B,
                        task_key="anes_b_evaluation",
                    ),
                    task_state=PlannerPublishTaskState(
                        task=None,
                        active_assignment=None,
                        task_id=None,
                        task_uuid=None,
                    ),
                    assignment=PlannerPublishAssignmentDelta(
                        current_assignee_user_id=None,
                        current_assignee_display_name=None,
                        planned_assignee_user_id=reviewer.id,
                        planned_assignee_display_name=reviewer.display_name,
                        change_type="planned_assignment",
                        force_release_required=False,
                    ),
                    constraints=PlannerPublishReviewerConstraints(),
                    queue=PlannerPublishQueueDisposition(),
                    action=PublishAssignmentAction(policy_reason_code="planned_assignment"),
                )
            ],
            planner_invariant_violations=[],
            accepted_version_is_stale=False,
            accepted_version_has_current_scoring_weights=True,
        )
        execute_planner_publish_plan(
            session,
            block=target_block,
            draft=draft,
            accepted_version=accepted_version,
            actor_user_id=admin.id,
            confirmed_force_release_keys=[],
            context=BlockPlannerContext(
                cases=[case],
                tasks_by_case_role={},
                assignments_by_case_role={},
                active_assignments={},
                user_by_id={reviewer.id: reviewer},
            ),
            plan=plan,
        )
        session.commit()

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        b_task = _anes_task(session, case_id, StudyRole.B)
        assignment = session.exec(
            select(AssignmentDecision).where(
                AssignmentDecision.task_id == b_task.id,
                AssignmentDecision.role == StudyRole.B,
            )
        ).one()
        artifact = session.get(TaskWorkArtifact, assignment.task_work_artifact_id)
        case_assignment_block_id = case.block_id
        assignment_block_id = assignment.assignment_block_id
        artifact_attribution_block_id = (
            artifact.attribution_block_id if artifact is not None else None
        )

    assert case_assignment_block_id == target_block_id
    assert assignment_block_id == target_block_id
    assert artifact_attribution_block_id == target_block_id


def test_admin_intervention_read_models_and_filters_surface_canonical_action_statuses(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 6, 30, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="admin-action-statuses",
        start=block_start,
        end=datetime(2030, 7, 6, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        hours_after_start=8,
        reason="admin_action_status_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_ids: list[str] = []
    for index, procedure_name in enumerate(
        (
            "No action case",
            "Needs reassignment case",
            "Assignment concern escalated case",
            "Protocol deviation case",
            "Multiple intervention case",
            "Case-only protocol deviation case",
        ),
        start=1,
    ):
        create_response = client.post(
            "/api/cases",
            json=_case_create_payload(
                **{
                    "patient_mrn": f"ADMIN-ACTION-{index:04d}",
                    "procedure_date": f"2030-07-{index:02d}",
                    "surgical_specialty": "General Surgery",
                    "procedure_name": procedure_name,
                }
            ),
        )
        assert create_response.status_code == 201, create_response.text
        case_ids.append(create_response.json()["id"])

    with app.state.session_factory() as session:
        rater_two_id = _user_id_for_username(app, "rater2")
        rater_three_id = _user_id_for_username(app, "rater3")
        task_now = datetime(2030, 7, 1, 12, 0, tzinfo=UTC)
        for case_id in case_ids:
            case = _case_record(session, case_id)
            case.status = CaseStatus.CASE_PHASE_2_ACTIVE
            session.add(case)

        none_task = Task(
            case_id=_case_uuid(session, case_ids[0]),
            role=StudyRole.B,
            assignee_user_id=rater_two_id,
            status=TaskStatus.TASK_ASSIGNED,
            created_at=task_now,
            updated_at=task_now,
        )
        reassignment_task = Task(
            case_id=_case_uuid(session, case_ids[1]),
            role=StudyRole.B,
            assignee_user_id=None,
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
        multiple_reassignment_task = Task(
            case_id=_case_uuid(session, case_ids[4]),
            role=StudyRole.B,
            assignee_user_id=None,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
            created_at=task_now,
            updated_at=task_now,
        )
        multiple_assignment_concern_task = Task(
            case_id=_case_uuid(session, case_ids[4]),
            role=StudyRole.C,
            assignee_user_id=rater_three_id,
            status=TaskStatus.TASK_ASSIGNED,
            created_at=task_now,
            updated_at=task_now,
        )
        session.add_all(
            [
                none_task,
                reassignment_task,
                assignment_concern_task,
                deviation_task,
                multiple_reassignment_task,
                multiple_assignment_concern_task,
            ]
        )
        session.flush()
        _ensure_current_assignment_artifact_for_task(
            session,
            task=none_task,
            assigned_user_id=rater_two_id,
            decided_at=task_now,
        )
        _ensure_current_assignment_artifact_for_task(
            session,
            task=deviation_task,
            assigned_user_id=rater_two_id,
            decided_at=task_now,
        )
        (
            assignment_concern_assignment,
            assignment_concern_artifact,
        ) = _ensure_current_assignment_artifact_for_task(
            session,
            task=assignment_concern_task,
            assigned_user_id=rater_two_id,
            decided_at=task_now,
        )
        (
            multiple_assignment_concern_assignment,
            multiple_assignment_concern_artifact,
        ) = _ensure_current_assignment_artifact_for_task(
            session,
            task=multiple_assignment_concern_task,
            assigned_user_id=rater_three_id,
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
            ReviewerAssignmentConcern(
                task_id=multiple_assignment_concern_task.id,
                case_id=_case_uuid(session, case_ids[4]),
                assignment_decision_id=multiple_assignment_concern_assignment.id,
                task_work_artifact_id=multiple_assignment_concern_artifact.id,
                reviewer_user_id=rater_three_id,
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
                case_id=_case_uuid(session, case_ids[5]),
                task_id=None,
                occurred_at=task_now,
                payload_json={"reason": "pytest case-only protocol deviation"},
            )
        )
        refresh_secondary_workflow_query_summary_for_tasks(
            session,
            (
                none_task.id,
                reassignment_task.id,
                assignment_concern_task.id,
                deviation_task.id,
                multiple_reassignment_task.id,
                multiple_assignment_concern_task.id,
            ),
        )
        session.commit()

    _login(client, username="admin", password="admin-password")
    live_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}"
    )
    assert live_response.status_code == 200, live_response.text
    live_rows_by_case = {
        row["case_id"]: row for row in live_response.json()["items"] if row["role"] == "B"
    }
    for row in live_rows_by_case.values():
        assert "admin_action_status" not in row
        assert "needs_admin_action" not in row
    assert "needs_reassignment" in {
        finding["code"] for finding in live_rows_by_case[str(case_ids[1])]["lifecycle"]["findings"]
    }
    assert "assignment_concern_escalated" in {
        finding["code"] for finding in live_rows_by_case[str(case_ids[2])]["lifecycle"]["findings"]
    }

    reassignment_filter_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}&admin_action=needs_reassignment"
    )
    assert reassignment_filter_response.status_code == 200, reassignment_filter_response.text
    reassignment_case_ids = {row["case_id"] for row in reassignment_filter_response.json()["items"]}
    assert reassignment_case_ids == {str(case_ids[1]), str(case_ids[4])}

    action_required_filter_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}&admin_action=action_required"
    )
    assert action_required_filter_response.status_code == 200, action_required_filter_response.text
    action_required_case_ids = {
        row["case_id"] for row in action_required_filter_response.json()["items"]
    }
    assert action_required_case_ids == {
        str(case_ids[1]),
        str(case_ids[2]),
        str(case_ids[3]),
        str(case_ids[4]),
    }

    no_action_filter_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}&admin_action=no_action"
    )
    assert no_action_filter_response.status_code == 200, no_action_filter_response.text
    no_action_case_ids = {row["case_id"] for row in no_action_filter_response.json()["items"]}
    assert no_action_case_ids == {str(case_ids[0])}
    none_filter_response = client.get(
        f"/api/admin/task-workspace/live/tasks?page=1&page_size=50&block_id={block_id}&admin_action=none"
    )
    assert none_filter_response.status_code == 200, none_filter_response.text
    assert {row["case_id"] for row in none_filter_response.json()["items"]} == no_action_case_ids

    action_required_cases_response = client.get(
        f"/api/admin/cases?page=1&page_size=50&block_id={block_id}&admin_action=action_required"
    )
    assert action_required_cases_response.status_code == 200, action_required_cases_response.text
    action_required_case_rows = action_required_cases_response.json()["items"]
    assert {row["case_id"] for row in action_required_case_rows} == {
        str(case_ids[1]),
        str(case_ids[2]),
        str(case_ids[3]),
        str(case_ids[4]),
        str(case_ids[5]),
    }

    protocol_cases_response = client.get(
        f"/api/admin/cases?page=1&page_size=50&block_id={block_id}&admin_action=protocol_deviation"
    )
    assert protocol_cases_response.status_code == 200, protocol_cases_response.text
    protocol_case_rows = protocol_cases_response.json()["items"]
    assert {row["case_id"] for row in protocol_case_rows} == {
        str(case_ids[3]),
        str(case_ids[5]),
    }
    case_only_protocol_row = next(
        row for row in protocol_case_rows if row["case_id"] == str(case_ids[5])
    )
    for role in ("B", "C", "D"):
        task_card = _workspace_case_task_card(case_only_protocol_row, role)
        assert "release_action" not in task_card
        assert "release_eligibility" not in task_card

    no_action_cases_response = client.get(
        f"/api/admin/cases?page=1&page_size=50&block_id={block_id}&admin_action=no_action"
    )
    assert no_action_cases_response.status_code == 200, no_action_cases_response.text
    no_action_case_rows = no_action_cases_response.json()["items"]
    assert {row["case_id"] for row in no_action_case_rows} == {str(case_ids[0])}
    none_cases_response = client.get(
        f"/api/admin/cases?page=1&page_size=50&block_id={block_id}&admin_action=none"
    )
    assert none_cases_response.status_code == 200, none_cases_response.text
    assert {row["case_id"] for row in none_cases_response.json()["items"]} == {str(case_ids[0])}

    cases_response = client.get(
        f"/api/admin/cases?page=1&page_size=50&block_id={block_id}&admin_action=multiple"
    )
    assert cases_response.status_code == 200, cases_response.text
    assert cases_response.json()["total"] == 1
    case_row = cases_response.json()["items"][0]
    assert case_row["case_id"] == str(case_ids[4])
    assert "admin_action_status" not in case_row
    assert "needs_admin_action" not in case_row
    assert "admin_action_reasons" not in case_row
    lifecycle_summary = case_row["lifecycle_summary"]
    assert lifecycle_summary["public_action_status"] == "multiple"
    assert lifecycle_summary["public_action_bucket"] == "multiple"
    assert "Anes-B: Needs Assignment" in lifecycle_summary["visible_reasons"]
    assert "Anes-C: Assignment concern escalated" in lifecycle_summary["visible_reasons"]
    assert lifecycle_summary["has_visible_needs_reassignment"] is True
    assert lifecycle_summary["has_visible_assignment_concern_escalated"] is True


def test_rater_completion_report_uses_history_based_completion_partition(
    app_client,
) -> None:
    app, _client, _settings = app_client
    occurred_at = datetime(2030, 9, 2, 12, 0, tzinfo=UTC)

    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        case = Case(
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="RATER-STATUS-ONLY-COMPLETE",
            patient_first_name="Rater",
            patient_last_name="Status Only",
            index_accrued_at=occurred_at,
            procedure_date=occurred_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Status-only report artifact",
        )
        session.add(case)
        session.flush()
        task = _add_task_with_current_artifact(
            session,
            case_id=case.id,
            role=StudyRole.A,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_LOCKED,
            artifact_status=TaskWorkArtifactStatus.SUBMITTED,
            task_step=TaskStep.SUBMITTED,
            submitted_at=None,
            locked_at=None,
            started_at=occurred_at,
        )
        status_only_task_id = str(task.id)
        completed_case = Case(
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="RATER-HISTORICAL-COMPLETE",
            patient_first_name="Rater",
            patient_last_name="Historical Complete",
            index_accrued_at=occurred_at,
            procedure_date=occurred_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Historical completed report artifact",
        )
        session.add(completed_case)
        session.flush()
        completed_task = _add_task_with_current_artifact(
            session,
            case_id=completed_case.id,
            role=StudyRole.B,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_IN_PROGRESS,
            artifact_status=TaskWorkArtifactStatus.ACTIVE,
            task_step=TaskStep.PLAN,
            submitted_at=None,
            locked_at=None,
            started_at=occurred_at,
        )
        completed_attribution_block_id = completed_case.block_id
        assert completed_attribution_block_id is not None
        historical_completion = TaskWorkArtifact(
            task_id=completed_task.id,
            case_id=completed_task.case_id,
            role=StudyRole.B,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.LOCKED,
            attribution_block_id=completed_attribution_block_id,
            task_step=TaskStep.SUBMITTED,
            submitted_at=occurred_at + timedelta(minutes=30),
            locked_at=occurred_at + timedelta(minutes=35),
            started_at=occurred_at,
        )
        session.add(historical_completion)
        completed_task_id = str(completed_task.id)
        session.commit()

        completed_task_ids = {row["task_id"] for row in completed_task_rows(session)}
        pending_task_ids = {row["task_id"] for row in pending_task_rows(session)}

    assert status_only_task_id not in completed_task_ids
    assert status_only_task_id in pending_task_ids
    assert completed_task_id in completed_task_ids
    assert completed_task_id not in pending_task_ids
