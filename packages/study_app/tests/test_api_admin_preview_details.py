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


def _add_block_secondary_task_repair_fixture(
    app,
    client,
    *,
    label: str,
    add_case_level_protocol: bool = False,
) -> tuple[UUID, UUID]:
    block_start = datetime(2030, 6, 1, 0, 0, tzinfo=UTC)
    block_uuid = _create_block(
        client,
        block_id=label,
        start=block_start,
        end=block_start + timedelta(days=6, hours=23, minutes=59),
    )
    with app.state.session_factory() as session:
        block = session.get(StudyBlock, block_uuid)
        assert block is not None
        block.phase = BlockStatus.PHASE_2_ACTIVE
        session.add(block)
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        case = Case(
            block_id=block.id,
            accrual_block_id=block.id,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn=f"{label}-MRN",
            patient_first_name="Read",
            patient_last_name="Repair",
            index_accrued_at=block_start + timedelta(hours=12),
            procedure_date=(block_start + timedelta(days=1)).date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Block summary read repair",
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
            subset_selected=True,
        )
        persist_case_with_public_root(session, case=case)
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_ASSIGNED,
            created_at=block_start,
            updated_at=block_start,
        )
        session.add(task)
        session.flush()
        if add_case_level_protocol:
            session.add(
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case.id,
                    task_id=None,
                    block_id=block.id,
                    occurred_at=block_start + timedelta(hours=1),
                    payload_json={"reason": "case-level protocol boundary"},
                )
            )
        task_id = task.id
        session.commit()
    return block_uuid, task_id


def _assert_accepted_version_exists(app, *, block_id: UUID) -> None:
    with app.state.session_factory() as session:
        accepted_version = session.exec(
            select(BlockPlanningAcceptedVersion).where(
                BlockPlanningAcceptedVersion.block_id == block_id
            )
        ).first()
    assert accepted_version is not None


def _assert_accepted_version_missing(app, *, block_id: UUID) -> None:
    with app.state.session_factory() as session:
        accepted_version = session.exec(
            select(BlockPlanningAcceptedVersion).where(
                BlockPlanningAcceptedVersion.block_id == block_id
            )
        ).first()
    assert accepted_version is None


def test_admin_preview_workspace_rejects_uninitialized_preview_reads(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 4, 15, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="cases-preview-uninitialized",
        start=block_start,
        end=datetime(2030, 4, 21, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        hours_after_start=12,
        reason="cases_preview_uninitialized_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PREVIEW-UNINITIALIZED-001",
                "procedure_date": "2030-04-16",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Uninitialized preview case",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    _login(client, username="admin", password="admin-password")
    list_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases?page=1&page_size=50"
    )
    assert list_response.status_code == 409, list_response.text
    assert list_response.json()["detail"] == (
        "Assignment preview must be initialized for this block."
    )

    detail_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases/{case_id}"
    )
    assert detail_response.status_code == 409, detail_response.text
    assert (
        detail_response.json()["detail"] == "Assignment preview must be initialized for this block."
    )


def test_preview_case_detail_supports_carry_forward_cases_in_planner_context(app_client) -> None:
    app, client, _settings = app_client
    first_block_start = datetime(2030, 8, 1, 0, 0, tzinfo=UTC)
    second_block_start = datetime(2030, 8, 8, 0, 0, tzinfo=UTC)
    _create_block(
        client,
        block_id="preview-carry-forward-source",
        start=first_block_start,
        end=datetime(2030, 8, 7, 23, 59, tzinfo=UTC),
    )
    second_block_id = _create_block(
        client,
        block_id="preview-carry-forward-target",
        start=second_block_start,
        end=datetime(2030, 8, 14, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=first_block_start,
        hours_after_start=12,
        reason="preview_carry_forward_source_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PREVIEW-CARRY-001",
                "procedure_date": "2030-08-02",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Preview carry-forward detail case",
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
        plan_text="Initial carry-forward preview plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=_user_id_for_username(app, "rater2"),
            status=TaskStatus.TASK_ASSIGNED,
            created_at=datetime(2030, 8, 2, 18, 0, tzinfo=UTC),
            updated_at=datetime(2030, 8, 2, 18, 0, tzinfo=UTC),
            due_at=datetime(2030, 8, 9, 18, 0, tzinfo=UTC),
        )
        session.add(task)
        session.flush()
        _ensure_current_assignment_artifact_for_task(
            session,
            task=task,
            decided_at=datetime(2030, 8, 2, 18, 0, tzinfo=UTC),
        )
        session.commit()

    _anchor_clock_within_block(
        client,
        start=second_block_start,
        hours_after_start=12,
        reason="preview_carry_forward_target_anchor",
    )

    _login(client, username="admin", password="admin-password")
    preview_response = _generate_assignment_preview(client, second_block_id)
    assert preview_response.status_code == 200, preview_response.text
    preview_payload = _assignment_plan_payload(preview_response)
    assert any(
        row["case_id"] == case_id and row["task_key"] == "anes_b_evaluation"
        for row in preview_payload["task_rows"]
    )

    detail_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{second_block_id}/cases/{case_id}"
    )
    assert detail_response.status_code == 200, detail_response.text
    detail_payload = detail_response.json()
    assert detail_payload["case"]["case_id"] == case_id
    assert detail_payload["context"]["mode"] == "preview"
    assert detail_payload["participants"]
    b_task_detail = next(
        detail
        for detail in detail_payload["task_details"]
        if detail["task_key"] == "anes_b_evaluation"
    )
    b_task_card = _workspace_case_task_card(detail_payload["case"], "B")
    assert b_task_detail["role"] == "B"
    assert b_task_detail["planned"]["assignee_display_name"] is not None
    assert "release_action" not in b_task_detail
    assert "release_eligibility" not in b_task_detail
    assert b_task_detail["lifecycle"] is None
    assert "release_action" not in b_task_card
    assert "release_eligibility" not in b_task_card

    list_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{second_block_id}/cases?page=1&page_size=50"
    )
    assert list_response.status_code == 200, list_response.text
    list_item = next(item for item in list_response.json()["items"] if item["case_id"] == case_id)
    b_list_card = _workspace_case_task_card(list_item, "B")
    assert "release_action" not in b_list_card
    assert "release_eligibility" not in b_list_card


def test_preview_task_detail_supports_carry_forward_cases_in_planner_context(app_client) -> None:
    app, client, _settings = app_client
    first_block_start = datetime(2030, 9, 1, 0, 0, tzinfo=UTC)
    second_block_start = datetime(2030, 9, 8, 0, 0, tzinfo=UTC)
    _create_block(
        client,
        block_id="preview-task-detail-source",
        start=first_block_start,
        end=datetime(2030, 9, 7, 23, 59, tzinfo=UTC),
    )
    second_block_id = _create_block(
        client,
        block_id="preview-task-detail-target",
        start=second_block_start,
        end=datetime(2030, 9, 14, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=first_block_start,
        hours_after_start=12,
        reason="preview_task_detail_source_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PREVIEW-TASK-DETAIL-001",
                "procedure_date": "2030-09-02",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Preview task detail case",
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
        plan_text="Initial preview task detail plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=_user_id_for_username(app, "rater2"),
            status=TaskStatus.TASK_ASSIGNED,
            created_at=datetime(2030, 9, 2, 18, 0, tzinfo=UTC),
            updated_at=datetime(2030, 9, 2, 18, 0, tzinfo=UTC),
            due_at=datetime(2030, 9, 9, 18, 0, tzinfo=UTC),
        )
        session.add(task)
        session.flush()
        _ensure_current_assignment_artifact_for_task(
            session,
            task=task,
            decided_at=datetime(2030, 9, 2, 18, 0, tzinfo=UTC),
        )
        session.commit()

    _anchor_clock_within_block(
        client,
        start=second_block_start,
        hours_after_start=12,
        reason="preview_task_detail_target_anchor",
    )

    _login(client, username="admin", password="admin-password")
    _generate_assignment_preview(client, second_block_id)

    response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{second_block_id}/cases/{case_id}/tasks/anes_b_evaluation"
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["case"]["case_id"] == case_id
    assert payload["task_key"] == "anes_b_evaluation"
    assert payload["role"] == "B"
    assert payload["current"]["assignee_display_name"] is not None
    assert payload["planned"]["candidate_count"] >= 0
    nested_b_card = _workspace_case_task_card(payload["case"], "B")
    assert "release_action" not in nested_b_card
    assert "release_eligibility" not in nested_b_card


def test_preview_detail_plan_selection_distinguishes_saved_version_from_working_draft(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 9, 22, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="preview-detail-source-contract",
        start=block_start,
        end=datetime(2030, 9, 28, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        hours_after_start=12,
        reason="preview_detail_source_contract_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PREVIEW-SOURCE-CONTRACT-001",
                "procedure_date": "2030-09-23",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Preview detail source contract case",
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
        plan_text="Initial preview source contract plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )

    _login(client, username="admin", password="admin-password")
    preview_payload = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        case_uuid = str(case.id)
        saved_user_id = str(session.exec(select(User.id).where(User.username == "rater2")).one())
        working_user_id = str(session.exec(select(User.id).where(User.username == "rater3")).one())

    task_key = "anes_b_evaluation"
    saved_assignments = {
        case_key: dict(task_map)
        for case_key, task_map in preview_payload["working_draft"][
            "planned_assignments_json"
        ].items()
    }
    saved_assignments.setdefault(case_uuid, {})[task_key] = saved_user_id
    saved_preview_payload = {
        **preview_payload,
        "working_draft": {
            **preview_payload["working_draft"],
            "planned_assignments_json": saved_assignments,
        },
    }
    save_response = _save_assignment_preview_version(client, block_id, saved_preview_payload)
    accepted_version = _assignment_plan_payload(save_response)["selected_accepted_version"]

    with app.state.session_factory() as session:
        draft = session.exec(
            select(BlockPlanningDraft).where(BlockPlanningDraft.block_id == block_id)
        ).one()
        working_assignments = {
            case_key: dict(task_map)
            for case_key, task_map in draft.planned_assignments_json.items()
        }
        working_assignments.setdefault(case_uuid, {})[task_key] = working_user_id
        draft.planned_assignments_json = working_assignments
        draft.updated_at = datetime(2030, 9, 23, 18, 0, tzinfo=UTC)
        session.add(draft)
        session.commit()

    working_case_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases/{case_id}"
        "?plan_selection=working_draft"
    )
    latest_case_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases/{case_id}"
        "?plan_selection=latest_saved"
    )
    working_task_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases/{case_id}"
        f"/tasks/{task_key}?plan_selection=working_draft"
    )
    latest_task_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases/{case_id}"
        f"/tasks/{task_key}?plan_selection=latest_saved"
    )

    assert working_case_response.status_code == 200, working_case_response.text
    assert latest_case_response.status_code == 200, latest_case_response.text
    assert working_task_response.status_code == 200, working_task_response.text
    assert latest_task_response.status_code == 200, latest_task_response.text

    working_case = working_case_response.json()
    latest_case = latest_case_response.json()
    working_task = working_task_response.json()
    latest_task = latest_task_response.json()
    working_case_task = next(
        detail for detail in working_case["task_details"] if detail["task_key"] == task_key
    )
    latest_case_task = next(
        detail for detail in latest_case["task_details"] if detail["task_key"] == task_key
    )

    assert working_case["context"]["preview_source"] == "working_draft"
    assert working_case["context"]["accepted_version_id"] is None
    assert latest_case["context"]["preview_source"] == "latest_saved"
    assert latest_case["context"]["accepted_version_id"] == accepted_version["id"]
    assert working_case_task["planned"]["assignee_user_id"] == working_user_id
    assert latest_case_task["planned"]["assignee_user_id"] == saved_user_id
    assert working_task["context"]["preview_source"] == "working_draft"
    assert working_task["context"]["accepted_version_id"] is None
    assert latest_task["context"]["preview_source"] == "latest_saved"
    assert latest_task["context"]["accepted_version_id"] == accepted_version["id"]
    assert working_task["planned"]["assignee_user_id"] == working_user_id
    assert latest_task["planned"]["assignee_user_id"] == saved_user_id


def test_preview_latest_saved_initializes_phase_2_active_baseline_for_preview_reads(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_id, task_id = _add_block_secondary_task_repair_fixture(
        app,
        client,
        label="preview-latest-saved-baseline",
    )
    with app.state.session_factory() as session:
        task = session.get(Task, task_id)
        assert task is not None
        case = session.get(Case, task.case_id)
        assert case is not None
        public_case_id = case_public_id(case)
        expected_assignee_user_id = str(task.assignee_user_id)

    _assert_accepted_version_missing(app, block_id=block_id)

    _login(client, username="admin", password="admin-password")
    plan_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}?plan_selection=latest_saved"
    )
    assert plan_response.status_code == 200, plan_response.text
    plan = plan_response.json()
    accepted_version_id = plan["context"]["accepted_version_id"]
    assert plan["context"]["preview_source"] == "latest_saved"
    assert accepted_version_id is not None
    assert plan["selected_accepted_version"]["id"] == accepted_version_id
    assert plan["live_version"]["id"] == accepted_version_id
    b_row = next(row for row in plan["task_rows"] if row["task_key"] == "anes_b_evaluation")
    assert b_row["case_id"] == public_case_id
    assert b_row["planned_assignee_user_id"] == expected_assignee_user_id

    _assert_accepted_version_exists(app, block_id=block_id)


def test_preview_stale_saved_sources_recover_to_working_draft_without_saving_versions(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 10, 13, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="preview-stale-source-recovery",
        start=block_start,
        end=datetime(2030, 10, 19, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        hours_after_start=12,
        reason="preview_stale_source_recovery_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PREVIEW-STALE-SOURCE-001",
                "procedure_date": "2030-10-14",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Preview stale source recovery case",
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
        plan_text="Initial preview stale source recovery plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )

    _login(client, username="admin", password="admin-password")
    preview_payload = _assignment_plan_payload(_generate_assignment_preview(client, block_id))
    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        case_uuid = str(case.id)
        saved_user_id = str(session.exec(select(User.id).where(User.username == "rater2")).one())
        working_user_id = str(session.exec(select(User.id).where(User.username == "rater3")).one())

    task_key = "anes_b_evaluation"
    saved_assignments = {
        case_key: dict(task_map)
        for case_key, task_map in preview_payload["working_draft"][
            "planned_assignments_json"
        ].items()
    }
    saved_assignments.setdefault(case_uuid, {})[task_key] = saved_user_id
    saved_preview_payload = {
        **preview_payload,
        "working_draft": {
            **preview_payload["working_draft"],
            "planned_assignments_json": saved_assignments,
        },
    }
    save_response = _save_assignment_preview_version(client, block_id, saved_preview_payload)
    accepted_version = _assignment_plan_payload(save_response)["selected_accepted_version"]

    with app.state.session_factory() as session:
        draft = session.exec(
            select(BlockPlanningDraft).where(BlockPlanningDraft.block_id == block_id)
        ).one()
        working_assignments = {
            case_key: dict(task_map)
            for case_key, task_map in draft.planned_assignments_json.items()
        }
        working_assignments.setdefault(case_uuid, {})[task_key] = working_user_id
        draft.planned_assignments_json = working_assignments
        draft.updated_at = datetime(2030, 10, 14, 18, 0, tzinfo=UTC)
        version = session.get(BlockPlanningAcceptedVersion, UUID(accepted_version["id"]))
        assert version is not None
        accepted_assignments_before = version.planned_assignments_json
        stale_inputs = dict(version.planner_inputs_json)
        stale_fingerprint = dict(stale_inputs.get("planner_fingerprint", {}))
        stale_fingerprint["hash"] = "stale-preview-source-recovery"
        stale_inputs["planner_fingerprint"] = stale_fingerprint
        version.planner_inputs_json = stale_inputs
        session.add(draft)
        session.add(version)
        session.commit()
        accepted_updated_at_after_stale_mark = version.updated_at

    plan_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}?plan_selection=latest_saved"
    )
    case_detail_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases/{case_id}"
        f"?plan_selection=accepted_version&accepted_version_id={accepted_version['id']}"
    )
    task_detail_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases/{case_id}"
        f"/tasks/{task_key}?plan_selection=latest_saved"
    )
    assert plan_response.status_code == 200, plan_response.text
    assert case_detail_response.status_code == 200, case_detail_response.text
    assert task_detail_response.status_code == 200, task_detail_response.text

    plan = plan_response.json()
    case_detail = case_detail_response.json()
    task_detail = task_detail_response.json()
    plan_b_row = next(row for row in plan["task_rows"] if row["task_key"] == task_key)
    case_b_task = next(
        detail for detail in case_detail["task_details"] if detail["task_key"] == task_key
    )
    assert plan["context"]["preview_source"] == "latest_saved"
    assert plan["context"]["accepted_version_id"] == accepted_version["id"]
    assert plan["selected_accepted_version"]["id"] == accepted_version["id"]
    assert plan_b_row["planned_assignee_user_id"] == saved_user_id
    assert case_detail["context"]["preview_source"] == "accepted_version"
    assert case_detail["context"]["accepted_version_id"] == accepted_version["id"]
    assert case_b_task["planned"]["assignee_user_id"] == saved_user_id
    assert task_detail["context"]["preview_source"] == "latest_saved"
    assert task_detail["context"]["accepted_version_id"] == accepted_version["id"]
    assert task_detail["planned"]["assignee_user_id"] == saved_user_id

    with app.state.session_factory() as session:
        versions = list(
            session.exec(
                select(BlockPlanningAcceptedVersion).where(
                    BlockPlanningAcceptedVersion.block_id == block_id
                )
            ).all()
        )
        assert len(versions) == 1
        assert versions[0].planned_assignments_json == accepted_assignments_before
        assert versions[0].updated_at == accepted_updated_at_after_stale_mark


def test_preview_source_contract_fails_closed_for_invalid_selection_combinations_and_legacy_queries(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 10, 6, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="preview-source-contract-invalid",
        start=block_start,
        end=datetime(2030, 10, 12, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        hours_after_start=12,
        reason="preview_source_contract_invalid_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PREVIEW-SOURCE-CONTRACT-INVALID-001",
                "procedure_date": "2030-10-07",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Preview source contract invalid case",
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
        plan_text="Initial preview invalid source contract plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )

    _login(client, username="admin", password="admin-password")
    _generate_assignment_preview(client, block_id)

    endpoints = [
        f"/api/admin/task-workspace/preview/blocks/{block_id}",
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases",
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases/{case_id}",
        (
            f"/api/admin/task-workspace/preview/blocks/{block_id}/cases/{case_id}"
            "/tasks/anes_b_evaluation"
        ),
    ]
    invalid_queries = [
        (
            "?plan_selection=latest_saved",
            "No accepted assignment version exists for this block.",
        ),
        (
            "?plan_selection=accepted_version",
            "accepted_version_id is required when plan_selection=accepted_version.",
        ),
        (
            f"?plan_selection=working_draft&accepted_version_id={uuid4()}",
            "accepted_version_id is only valid when plan_selection=accepted_version.",
        ),
        (
            f"?plan_selection=latest_saved&accepted_version_id={uuid4()}",
            "accepted_version_id is only valid when plan_selection=accepted_version.",
        ),
        (
            f"?accepted_version_id={uuid4()}",
            "plan_selection=accepted_version is required with accepted_version_id.",
        ),
    ]
    for endpoint in endpoints:
        for query, expected_detail in invalid_queries:
            response = client.get(f"{endpoint}{query}")
            assert response.status_code == 409, response.text
            assert response.json()["detail"] == expected_detail

    legacy_queries = [
        "?snapshot_selection=latest_saved",
        "?planner_snapshot=accepted",
        "?AdminPlannerSelection=latest_saved",
        "?adminPlannerSelection=latest_saved",
        "?plan_selection=working_draft&snapshot_selection=latest_saved",
    ]
    for endpoint in endpoints:
        for query in legacy_queries:
            response = client.get(f"{endpoint}{query}")
            assert response.status_code == 422, response.text
            assert "Unsupported legacy planner query parameter" in response.json()["detail"]

    with app.state.session_factory() as session:
        block = session.get(StudyBlock, block_id)
        assert block is not None
        try:
            build_preview_task_detail(
                session,
                block=block,
                case_id=case_id,
                task_key="anes_b_evaluation",
                accepted_version_id=uuid4(),
                plan_selection="working_draft",
            )
        except DomainConflictError as exc:
            assert str(exc) == (
                "accepted_version_id is only valid when plan_selection=accepted_version."
            )
        else:
            raise AssertionError("build_preview_task_detail accepted an invalid source context")


def test_preview_case_detail_includes_additional_restriction_blocked_evaluators(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 9, 15, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="preview-case-additional-exclusions",
        start=block_start,
        end=datetime(2030, 9, 21, 23, 59, tzinfo=UTC),
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        hours_after_start=12,
        reason="preview_case_additional_exclusions_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PREVIEW-CASE-EXCLUSIONS-001",
                "procedure_date": "2030-09-16",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Preview case additional exclusions",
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
        plan_text="Initial preview additional exclusion plan",
    )
    _post_anes_a_chat_ehr_chart_review_complete_workflow_command(
        client,
        app,
        case_id=case_id,
        form_json=_chat_ehr_payload(),
    )

    additional_user_id = _user_id_for_username(app, "rater5")
    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        _add_assignment_restriction(
            session,
            case_id=case.id,
            block_id=block_id,
            role=StudyRole.D,
            restricted_user_id=additional_user_id,
        )
        _add_assignment_restriction(
            session,
            case_id=case.id,
            block_id=block_id,
            role=StudyRole.C,
            restricted_user_id=case.anes_a_user_id,
        )
        session.commit()

    _login(client, username="admin", password="admin-password")
    _generate_assignment_preview(client, block_id)

    response = client.get(f"/api/admin/task-workspace/preview/blocks/{block_id}/cases/{case_id}")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "additional_assignment_exclusions" not in payload
    blocked_evaluators = payload["additional_restriction_blocked_evaluators"]
    assert len(blocked_evaluators) == 1
    assert blocked_evaluators[0]["restricted_user_id"] == str(additional_user_id)
    assert blocked_evaluators[0]["roles"] == ["D"]
    assert blocked_evaluators[0]["task_keys"] == ["anes_d_evaluation"]


def test_preview_task_detail_live_lifecycle_omits_restriction_effects(
    app_client,
) -> None:
    app, client, _settings = app_client
    block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="preview-live-lifecycle-restriction-boundary",
        patient_mrn="PREVIEW-LIVE-LIFECYCLE-001",
        procedure_name="Preview live lifecycle restriction boundary",
    )

    _login(client, username="admin", password="admin-password")
    _generate_assignment_preview(client, block_id)

    detail_response = client.get(
        f"/api/admin/task-workspace/preview/blocks/{block_id}/cases/{case_id}/tasks/anes_b_evaluation"
    )
    assert detail_response.status_code == 200, detail_response.text
    detail_payload = detail_response.json()
    assert detail_payload["lifecycle"] is None
    assert detail_payload["live_lifecycle"] is not None

    release_action = detail_payload["live_lifecycle"]["release_action"]
    assert release_action["kind"] == "enabled"
    assert release_action["task_id"] == task_id
    assert release_action["role"] == "B"
    assert release_action["authority_key"].startswith("secondary-release:v1:")
    assert "restriction_effects" not in release_action
