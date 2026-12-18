from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlmodel import Session, select
from study_app.models import (
    AssignmentDecision,
    AssignmentKind,
    BlockStatus,
    Case,
    CaseArtifact,
    RaterService,
    StudyBlock,
    StudyRole,
    Task,
    TaskCorrectionRequest,
    TaskCorrectionStatus,
    TaskEvent,
    TaskEventType,
    TaskFinal,
    TaskStatus,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TaskWorkKind,
    User,
)

from .helpers.auth import _login, _reviewer_password
from .helpers.cases import (
    _chat_ehr_payload,
    _manual_chart_review_payload,
    _utility_questionnaire_payload,
)
from .helpers.tasks import _acquire_task_edit_lease, _task_public_id_for
from .helpers.workflow_commands import _post_task_workflow_command


@dataclass(frozen=True)
class CorrectionScenario:
    case_id: UUID
    task_id: UUID
    public_task_id: str
    owner_username: str
    owner_user_id: UUID
    base_artifact_id: UUID
    base_final_id: UUID
    source_anes_a_final_id: UUID | None


ROLE_ROOTS = {
    StudyRole.A: 930101,
    StudyRole.B: 930102,
    StudyRole.C: 930103,
    StudyRole.D: 930104,
}

ROLE_OWNER_USERNAME = {
    StudyRole.A: "rater1",
    StudyRole.B: "rater2",
    StudyRole.C: "rater3",
    StudyRole.D: "rater4",
}


def _enable_rater_corrections(settings) -> None:
    settings.rater_correction_open_enabled = True
    settings.rater_correction_ui_enabled = True


def _default_block(session: Session) -> StudyBlock:
    block = session.exec(
        select(StudyBlock).where(StudyBlock.block_id == "TEST-DEFAULT-INTAKE")
    ).one()
    return block


def _user(session: Session, username: str) -> User:
    return session.exec(select(User).where(User.username == username)).one()


def _efficiency_questionnaire_payload() -> dict[str, object]:
    return {
        "additional_manual_chart_review": False,
        "reason": {"value": "", "explicit_blank": True},
    }


def _questionnaire_payload_for(role: StudyRole) -> dict[str, object]:
    if role == StudyRole.D:
        return _efficiency_questionnaire_payload()
    return _utility_questionnaire_payload()


def _form_payload_for(role: StudyRole) -> dict[str, object]:
    if role == StudyRole.A:
        return {
            "manual_chart_review": _manual_chart_review_payload(),
            "chat_ehr_chart_review": _chat_ehr_payload(),
        }
    return {}


def _create_case(
    session: Session,
    *,
    block: StudyBlock,
    public_id_root: int,
    anes_a_owner_id: UUID,
    subset_selected: bool | None = True,
) -> Case:
    now = datetime(2030, 3, 16, 12, 0, tzinfo=UTC)
    case = Case(
        public_id_root=public_id_root,
        block_id=block.id,
        accrual_block_id=block.id,
        anes_a_user_id=anes_a_owner_id,
        rater_service=RaterService.OR,
        patient_mrn=f"RATER-CORRECTION-{public_id_root}",
        index_accrued_at=now,
        procedure_date=now.date(),
        case_classification="outpatient_elective",
        surgical_specialty="General Surgery",
        procedure_name=f"Rater correction role fixture {public_id_root}",
        subset_selected=subset_selected,
        subset_locked_at=now,
    )
    session.add(case)
    session.flush([case])
    session.add(
        CaseArtifact(
            case_id=case.id,
            manual_chart_review_json=_manual_chart_review_payload(),
            chat_ehr_chart_review_raw_text=str(_chat_ehr_payload().get("raw_text", "")),
            chat_ehr_chart_review_structured_json=_chat_ehr_payload(),
            study_prompt_text="Rater correction test prompt.",
        )
    )
    session.flush()
    return case


def _create_terminal_task(
    session: Session,
    *,
    case: Case,
    role: StudyRole,
    owner: User,
    block: StudyBlock,
    source_anes_a_final_id: UUID | None = None,
    plan_text: str | None = None,
    questionnaire_json: dict[str, object] | None = None,
) -> tuple[Task, TaskWorkArtifact, TaskFinal]:
    now = datetime(2030, 3, 16, 12, 5, tzinfo=UTC)
    task = Task(
        case_id=case.id,
        role=role,
        assignee_user_id=None,
        source_anes_a_final_id=source_anes_a_final_id,
        status=TaskStatus.TASK_LOCKED,
        created_at=now,
        updated_at=now,
    )
    session.add(task)
    session.flush([task])
    artifact = TaskWorkArtifact(
        task_id=task.id,
        case_id=case.id,
        role=role,
        owner_user_id=owner.id,
        status=TaskWorkArtifactStatus.LOCKED,
        attribution_block_id=block.id,
        task_step=TaskStep.SUBMITTED,
        submitted_at=now,
        locked_at=now,
        final_version=1,
        created_at=now,
        updated_at=now,
    )
    session.add(artifact)
    session.flush([artifact])
    task.current_work_artifact_id = artifact.id
    session.add(task)
    final = TaskFinal(
        task_id=task.id,
        task_work_artifact_id=artifact.id,
        final_version=1,
        submitted_by_user_id=owner.id,
        plan_text=plan_text or f"Canonical {role.value} plan before correction.",
        form_json=_form_payload_for(role),
        questionnaire_json=(
            questionnaire_json
            if questionnaire_json is not None
            else _questionnaire_payload_for(role)
        ),
        submitted_at=now,
        lock_reason="submitted",
        created_at=now,
        updated_at=now,
    )
    session.add(final)
    session.flush([task, artifact, final])
    return task, artifact, final


def _setup_terminal_role_task(app, role: StudyRole) -> CorrectionScenario:
    with app.state.session_factory() as session:
        block = _default_block(session)
        anes_a_owner = _user(session, "rater1")
        owner = _user(session, ROLE_OWNER_USERNAME[role])
        case = _create_case(
            session,
            block=block,
            public_id_root=ROLE_ROOTS[role],
            anes_a_owner_id=anes_a_owner.id,
        )
        source_anes_a_final_id = None
        if role != StudyRole.A:
            _source_task, _source_artifact, source_final = _create_terminal_task(
                session,
                case=case,
                role=StudyRole.A,
                owner=anes_a_owner,
                block=block,
                plan_text="Frozen source Anes-A plan.",
            )
            source_anes_a_final_id = source_final.id
        task, artifact, final = _create_terminal_task(
            session,
            case=case,
            role=role,
            owner=owner,
            block=block,
            source_anes_a_final_id=source_anes_a_final_id,
        )
        public_task_id = _task_public_id_for(session, task)
        session.commit()
        return CorrectionScenario(
            case_id=case.id,
            task_id=task.id,
            public_task_id=public_task_id,
            owner_username=owner.username,
            owner_user_id=owner.id,
            base_artifact_id=artifact.id,
            base_final_id=final.id,
            source_anes_a_final_id=source_anes_a_final_id,
        )


def _setup_non_subset_anes_a_task(app) -> CorrectionScenario:
    with app.state.session_factory() as session:
        block = _default_block(session)
        owner = _user(session, ROLE_OWNER_USERNAME[StudyRole.A])
        case = _create_case(
            session,
            block=block,
            public_id_root=930201,
            anes_a_owner_id=owner.id,
            subset_selected=False,
        )
        task, artifact, final = _create_terminal_task(
            session,
            case=case,
            role=StudyRole.A,
            owner=owner,
            block=block,
            questionnaire_json={},
        )
        public_task_id = _task_public_id_for(session, task)
        session.commit()
        return CorrectionScenario(
            case_id=case.id,
            task_id=task.id,
            public_task_id=public_task_id,
            owner_username=owner.username,
            owner_user_id=owner.id,
            base_artifact_id=artifact.id,
            base_final_id=final.id,
            source_anes_a_final_id=None,
        )


def _post_open_correction(client, scenario: CorrectionScenario, *, reason: str):
    _login(client, username="admin", password="admin-password")
    return client.post(
        f"/api/admin/task-workspace/live/tasks/{scenario.public_task_id}/rater-correction",
        json={"reason": reason},
    )


def _open_correction(client, scenario: CorrectionScenario) -> dict[str, object]:
    response = _post_open_correction(
        client,
        scenario,
        reason="The submitted task needs rater correction.",
    )
    assert response.status_code == 200, response.text
    return response.json()


def _submit_correction(
    app,
    client,
    scenario: CorrectionScenario,
    *,
    plan_text: str = "Corrected canonical plan.",
) -> dict[str, object]:
    _login(
        client,
        username=scenario.owner_username,
        password=_reviewer_password(scenario.owner_username),
    )
    lease_identity = _acquire_task_edit_lease(client, app, scenario.public_task_id)
    with app.state.session_factory() as session:
        task = session.get(Task, scenario.task_id)
        assert task is not None
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        role = StudyRole(str(task.role))
        draft_version = artifact.draft_version
        base_final_version = artifact.final_version
    response = client.post(
        f"/api/tasks/{scenario.public_task_id}/rater-correction/submit",
        json={
            "lease_identity": lease_identity,
            "draft_version": draft_version,
            "base_final_version": base_final_version,
            "plan_text": plan_text,
            "form_json": _form_payload_for(role),
            "questionnaire_json": _questionnaire_payload_for(role),
            "self_reported_inactive_seconds": 3,
            "timer_snapshot": {
                "raw_elapsed_seconds": 31,
                "system_active_seconds": 29,
            },
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _add_downstream_task_evidence(
    app,
    scenario: CorrectionScenario,
    *,
    role: StudyRole,
) -> None:
    with app.state.session_factory() as session:
        anes_a_task = session.get(Task, scenario.task_id)
        assert anes_a_task is not None
        latest_anes_a_final = session.exec(
            select(TaskFinal)
            .where(TaskFinal.task_id == scenario.task_id)
            .order_by(TaskFinal.final_version.desc())
        ).first()
        assert latest_anes_a_final is not None
        session.add(
            Task(
                case_id=anes_a_task.case_id,
                role=role,
                source_anes_a_final_id=latest_anes_a_final.id,
                status=TaskStatus.TASK_ASSIGNED,
            )
        )
        session.commit()


@pytest.mark.parametrize("role", [StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D])
def test_admin_open_rater_correction_assigns_original_submitter_for_all_roles(
    app_client,
    role: StudyRole,
) -> None:
    app, client, settings = app_client
    _enable_rater_corrections(settings)
    scenario = _setup_terminal_role_task(app, role)

    body = _open_correction(client, scenario)

    with app.state.session_factory() as session:
        task = session.get(Task, scenario.task_id)
        assert task is not None
        request = session.get(TaskCorrectionRequest, body["correction_request_id"])
        assert request is not None
        artifact = session.get(TaskWorkArtifact, body["task_work_artifact_id"])
        assert artifact is not None
        assert body["status"] == TaskCorrectionStatus.OPEN.value
        assert request.status == TaskCorrectionStatus.OPEN
        assert request.sequence == 1
        assert request.assigned_to_user_id == scenario.owner_user_id
        assert request.base_artifact_id == scenario.base_artifact_id
        assert request.base_final_id == scenario.base_final_id
        assert request.correction_artifact_id == artifact.id
        assert task.status == TaskStatus.TASK_ASSIGNED
        assert task.assignee_user_id == scenario.owner_user_id
        assert task.due_at is not None
        assert task.current_work_artifact_id == artifact.id
        assert task.source_anes_a_final_id == scenario.source_anes_a_final_id
        assert artifact.owner_user_id == scenario.owner_user_id
        assert artifact.status == TaskWorkArtifactStatus.ACTIVE
        assert artifact.work_kind == TaskWorkKind.RATER_CORRECTION
        assert artifact.correction_request_id == request.id
        assert artifact.resumed_from_artifact_id == scenario.base_artifact_id
        assert artifact.task_step == (
            TaskStep.EFFICIENCY_QUESTIONNAIRE
            if role == StudyRole.D
            else TaskStep.UTILITY_QUESTIONNAIRE
        )
        if role == StudyRole.A:
            assert task.current_assignment_decision_id is None
        else:
            assignment = session.get(AssignmentDecision, task.current_assignment_decision_id)
            assert assignment is not None
            assert assignment.assignment_kind == AssignmentKind.RATER_CORRECTION
            assert assignment.assigned_user_id == scenario.owner_user_id
            assert assignment.task_work_artifact_id == artifact.id


def test_non_subset_anes_a_rater_correction_opens_at_chat_ehr_review(
    app_client,
) -> None:
    app, client, settings = app_client
    _enable_rater_corrections(settings)
    scenario = _setup_non_subset_anes_a_task(app)

    body = _open_correction(client, scenario)

    with app.state.session_factory() as session:
        case = session.get(Case, scenario.case_id)
        assert case is not None
        assert case.subset_selected is False
        task = session.get(Task, scenario.task_id)
        assert task is not None
        artifact = session.get(TaskWorkArtifact, body["task_work_artifact_id"])
        assert artifact is not None
        assert artifact.task_step == TaskStep.CHAT_EHR_CHART_REVIEW
        assert artifact.work_kind == TaskWorkKind.RATER_CORRECTION
        assert task.current_assignment_decision_id is None

    _login(
        client,
        username=scenario.owner_username,
        password=_reviewer_password(scenario.owner_username),
    )
    context_response = client.get(f"/api/tasks/{scenario.public_task_id}/context")
    assert context_response.status_code == 200, context_response.text
    steps = {step["key"]: step for step in context_response.json()["workflow"]["steps"]}
    assert steps["manual_chart_review"]["can_edit"] is True
    assert steps["chat_ehr_chart_review"]["can_edit"] is True
    assert "utility_questionnaire" not in steps


def test_subset_anes_a_rater_correction_allows_whole_task_edit_scope(
    app_client,
) -> None:
    app, client, settings = app_client
    _enable_rater_corrections(settings)
    scenario = _setup_terminal_role_task(app, StudyRole.A)

    body = _open_correction(client, scenario)

    with app.state.session_factory() as session:
        artifact = session.get(TaskWorkArtifact, body["task_work_artifact_id"])
        assert artifact is not None
        assert artifact.task_step == TaskStep.UTILITY_QUESTIONNAIRE
        assert artifact.work_kind == TaskWorkKind.RATER_CORRECTION

    _login(
        client,
        username=scenario.owner_username,
        password=_reviewer_password(scenario.owner_username),
    )
    context_response = client.get(f"/api/tasks/{scenario.public_task_id}/context")
    assert context_response.status_code == 200, context_response.text
    steps = {step["key"]: step for step in context_response.json()["workflow"]["steps"]}

    assert [key for key, step in steps.items() if step["can_view"]] == [
        "manual_chart_review",
        "chat_ehr_chart_review",
        "updated_plan",
        "utility_questionnaire",
    ]
    assert {key for key, step in steps.items() if step["can_edit"]} == {
        "manual_chart_review",
        "chat_ehr_chart_review",
        "updated_plan",
        "utility_questionnaire",
    }
    assert steps["utility_questionnaire"]["is_current"] is True


@pytest.mark.parametrize("role", [StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D])
def test_open_rater_correction_replaces_prior_completion_on_rater_dashboard(
    app_client,
    role: StudyRole,
) -> None:
    _app, client, settings = app_client
    _enable_rater_corrections(settings)
    scenario = _setup_terminal_role_task(_app, role)

    _login(
        client,
        username=scenario.owner_username,
        password=_reviewer_password(scenario.owner_username),
    )
    before_response = client.get("/api/me/dashboard")
    assert before_response.status_code == 200, before_response.text
    before_dashboard = before_response.json()
    assert [
        task["task_id"]
        for task in before_dashboard["completed_tasks"]
        if task["task_id"] == scenario.public_task_id
    ] == [scenario.public_task_id]
    assert before_dashboard["overall_totals"][role.value]["completed"] == 1
    assert before_dashboard["overall_totals"][role.value]["pending"] == 0
    before_selected_block = next(
        block
        for block in before_dashboard["blocks"]
        if block["id"] == before_dashboard["selected_block_id"]
    )
    assert before_selected_block["pending_correction_count"] == 0

    opened = _open_correction(client, scenario)

    _login(
        client,
        username=scenario.owner_username,
        password=_reviewer_password(scenario.owner_username),
    )
    after_response = client.get("/api/me/dashboard")
    assert after_response.status_code == 200, after_response.text
    after_dashboard = after_response.json()
    pending_matches = [
        task
        for task in after_dashboard["pending_tasks"]
        if task["task_id"] == scenario.public_task_id
    ]
    completed_matches = [
        task
        for task in after_dashboard["completed_tasks"]
        if task["task_id"] == scenario.public_task_id
    ]

    assert len(pending_matches) == 1
    assert completed_matches == []
    assert pending_matches[0]["status"] == TaskStatus.TASK_ASSIGNED.value
    assert pending_matches[0]["work_kind"] == TaskWorkKind.RATER_CORRECTION.value
    assert pending_matches[0]["correction_request_id"] == opened["correction_request_id"]
    assert after_dashboard["overall_totals"][role.value]["completed"] == 0
    assert after_dashboard["overall_totals"][role.value]["pending"] == 1
    after_selected_block = next(
        block
        for block in after_dashboard["blocks"]
        if block["id"] == after_dashboard["selected_block_id"]
    )
    assert after_selected_block["pending_correction_count"] == 1


def test_rater_dashboard_reports_pending_correction_count_on_non_selected_block(
    app_client,
) -> None:
    app, client, settings = app_client
    _enable_rater_corrections(settings)
    with app.state.session_factory() as session:
        selected_block = _default_block(session)
        correction_block = StudyBlock(
            block_id="dashboard-correction-non-selected",
            display_label="Dashboard Correction Non-selected",
            start_at=datetime(2030, 4, 1, 0, 0, tzinfo=UTC),
            end_at=datetime(2030, 4, 8, 0, 0, tzinfo=UTC),
            intake_enabled=False,
            phase=BlockStatus.PHASE_2_ACTIVE,
        )
        session.add(correction_block)
        session.flush([correction_block])
        anes_a_owner = _user(session, "rater1")
        owner = _user(session, ROLE_OWNER_USERNAME[StudyRole.B])
        case = _create_case(
            session,
            block=correction_block,
            public_id_root=930301,
            anes_a_owner_id=anes_a_owner.id,
        )
        _source_task, _source_artifact, source_final = _create_terminal_task(
            session,
            case=case,
            role=StudyRole.A,
            owner=anes_a_owner,
            block=correction_block,
            plan_text="Frozen source Anes-A plan.",
        )
        task, artifact, final = _create_terminal_task(
            session,
            case=case,
            role=StudyRole.B,
            owner=owner,
            block=correction_block,
            source_anes_a_final_id=source_final.id,
        )
        scenario = CorrectionScenario(
            case_id=case.id,
            task_id=task.id,
            public_task_id=_task_public_id_for(session, task),
            owner_username=owner.username,
            owner_user_id=owner.id,
            base_artifact_id=artifact.id,
            base_final_id=final.id,
            source_anes_a_final_id=source_final.id,
        )
        selected_block_id = selected_block.id
        correction_block_id = correction_block.id
        session.commit()

    _open_correction(client, scenario)

    _login(
        client,
        username=scenario.owner_username,
        password=_reviewer_password(scenario.owner_username),
    )
    response = client.get("/api/me/dashboard", params={"block_id": str(selected_block_id)})
    assert response.status_code == 200, response.text
    dashboard = response.json()
    assert dashboard["selected_block_id"] == str(selected_block_id)
    blocks = {block["id"]: block for block in dashboard["blocks"]}
    assert blocks[str(selected_block_id)]["pending_correction_count"] == 0
    assert blocks[str(correction_block_id)]["pending_correction_count"] == 1
    assert dashboard["pending_tasks"] == []
    assert dashboard["overall_totals"][StudyRole.B.value]["pending"] == 1


@pytest.mark.parametrize("role", [StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D])
def test_rater_correction_submit_creates_new_canonical_final_for_all_roles(
    app_client,
    role: StudyRole,
) -> None:
    app, client, settings = app_client
    _enable_rater_corrections(settings)
    scenario = _setup_terminal_role_task(app, role)
    _open_correction(client, scenario)

    body = _submit_correction(app, client, scenario)

    with app.state.session_factory() as session:
        task = session.get(Task, scenario.task_id)
        assert task is not None
        request = session.exec(
            select(TaskCorrectionRequest).where(TaskCorrectionRequest.task_id == task.id)
        ).one()
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        latest_final = session.get(TaskFinal, request.submitted_final_id)
        assert latest_final is not None
        assert body["task"]["status"] == TaskStatus.TASK_LOCKED.value
        assert request.status == TaskCorrectionStatus.SUBMITTED
        assert request.submitted_final_id == latest_final.id
        assert task.status == TaskStatus.TASK_LOCKED
        assert task.assignee_user_id == scenario.owner_user_id
        assert task.current_assignment_decision_id is None
        assert task.source_anes_a_final_id == scenario.source_anes_a_final_id
        assert artifact.status == TaskWorkArtifactStatus.SUBMITTED
        assert artifact.task_step == TaskStep.SUBMITTED
        assert artifact.final_version == 2
        assert artifact.work_kind == TaskWorkKind.RATER_CORRECTION
        assert latest_final.final_version == 2
        assert latest_final.task_work_artifact_id == artifact.id
        assert latest_final.correction_request_id == request.id
        assert latest_final.supersedes_final_id == scenario.base_final_id
        assert latest_final.submitted_by_user_id == scenario.owner_user_id
        assert latest_final.plan_text == "Corrected canonical plan."
        if role != StudyRole.A:
            assignment = session.exec(
                select(AssignmentDecision).where(
                    AssignmentDecision.id == artifact.created_by_assignment_id
                )
            ).one()
            assert assignment.ownership_end_reason == "submitted"


def test_non_subset_anes_a_rater_correction_submits_without_utility_questionnaire(
    app_client,
) -> None:
    app, client, settings = app_client
    _enable_rater_corrections(settings)
    scenario = _setup_non_subset_anes_a_task(app)
    _open_correction(client, scenario)
    _login(
        client,
        username=scenario.owner_username,
        password=_reviewer_password(scenario.owner_username),
    )
    lease_identity = _acquire_task_edit_lease(client, app, scenario.public_task_id)
    with app.state.session_factory() as session:
        task = session.get(Task, scenario.task_id)
        assert task is not None
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        draft_version = artifact.draft_version
        base_final_version = artifact.final_version

    response = client.post(
        f"/api/tasks/{scenario.public_task_id}/rater-correction/submit",
        json={
            "lease_identity": lease_identity,
            "draft_version": draft_version,
            "base_final_version": base_final_version,
            "plan_text": "Corrected non-subset Anes-A plan.",
            "form_json": _form_payload_for(StudyRole.A),
            "questionnaire_json": {},
            "self_reported_inactive_seconds": 0,
            "timer_snapshot": {
                "raw_elapsed_seconds": 31,
                "system_active_seconds": 29,
            },
        },
    )

    assert response.status_code == 200, response.text
    with app.state.session_factory() as session:
        case = session.get(Case, scenario.case_id)
        assert case is not None
        assert case.subset_selected is False
        request = session.exec(
            select(TaskCorrectionRequest).where(TaskCorrectionRequest.task_id == scenario.task_id)
        ).one()
        assert request.status == TaskCorrectionStatus.SUBMITTED
        latest_final = session.get(TaskFinal, request.submitted_final_id)
        assert latest_final is not None
        assert latest_final.final_version == 2
        assert latest_final.supersedes_final_id == scenario.base_final_id
        assert latest_final.plan_text == "Corrected non-subset Anes-A plan."
        assert latest_final.questionnaire_json == {}


@pytest.mark.parametrize("role", [StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D])
def test_terminal_workflow_submit_routes_open_correction_to_correction_submit(
    app_client,
    role: StudyRole,
) -> None:
    app, client, settings = app_client
    _enable_rater_corrections(settings)
    scenario = _setup_terminal_role_task(app, role)
    _open_correction(client, scenario)
    _login(
        client,
        username=scenario.owner_username,
        password=_reviewer_password(scenario.owner_username),
    )

    response = _post_task_workflow_command(
        client,
        app,
        scenario.public_task_id,
        command_type="TASK_SUBMIT",
        expected_final_version="current",
        form_json=_form_payload_for(role),
        plan_text="Terminal correction submit plan.",
        questionnaire_json=_questionnaire_payload_for(role),
        self_reported_inactive_seconds=5,
    )

    assert response.json()["status"] == "completed"
    with app.state.session_factory() as session:
        request = session.exec(
            select(TaskCorrectionRequest).where(TaskCorrectionRequest.task_id == scenario.task_id)
        ).one()
        assert request.status == TaskCorrectionStatus.SUBMITTED
        latest_final = session.get(TaskFinal, request.submitted_final_id)
        assert latest_final is not None
        artifact = session.get(TaskWorkArtifact, latest_final.task_work_artifact_id)
        assert artifact is not None
        assert latest_final.correction_request_id == request.id
        assert latest_final.supersedes_final_id == scenario.base_final_id
        assert latest_final.plan_text == "Terminal correction submit plan."
        plan_events = session.exec(
            select(TaskEvent)
            .where(
                TaskEvent.task_id == scenario.task_id,
                TaskEvent.task_work_artifact_id == artifact.id,
                TaskEvent.event_type == TaskEventType.PLAN_COMPLETED,
            )
            .order_by(TaskEvent.occurred_at)
        ).all()
        expected_phase = "initial_plan" if role == StudyRole.A else "task_plan"
        assert any(
            (event.payload_json or {}).get("phase") == expected_phase for event in plan_events
        )
        if role == StudyRole.A:
            assert artifact.initial_plan_raw_elapsed_seconds > 0
            assert artifact.initial_plan_active_seconds > 0
        else:
            assert artifact.plan_completion_raw_elapsed_seconds > 0
            assert artifact.plan_completion_active_seconds > 0


def test_terminal_workflow_submit_handles_non_subset_anes_a_correction(
    app_client,
) -> None:
    app, client, settings = app_client
    _enable_rater_corrections(settings)
    scenario = _setup_non_subset_anes_a_task(app)
    _open_correction(client, scenario)
    _login(
        client,
        username=scenario.owner_username,
        password=_reviewer_password(scenario.owner_username),
    )

    response = _post_task_workflow_command(
        client,
        app,
        scenario.public_task_id,
        command_type="TASK_SUBMIT",
        expected_final_version="current",
        form_json=_form_payload_for(StudyRole.A),
        plan_text="Terminal non-subset correction submit plan.",
        questionnaire_json={},
        self_reported_inactive_seconds=0,
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"
    with app.state.session_factory() as session:
        case = session.get(Case, scenario.case_id)
        assert case is not None
        assert case.subset_selected is False
        request = session.exec(
            select(TaskCorrectionRequest).where(TaskCorrectionRequest.task_id == scenario.task_id)
        ).one()
        assert request.status == TaskCorrectionStatus.SUBMITTED
        latest_final = session.get(TaskFinal, request.submitted_final_id)
        assert latest_final is not None
        assert latest_final.plan_text == "Terminal non-subset correction submit plan."
        assert latest_final.questionnaire_json == {}
        artifact = session.get(TaskWorkArtifact, latest_final.task_work_artifact_id)
        assert artifact is not None
        assert artifact.task_step == TaskStep.SUBMITTED
        assert artifact.work_kind == TaskWorkKind.RATER_CORRECTION
        assert artifact.initial_plan_raw_elapsed_seconds > 0


@pytest.mark.parametrize(
    ("role", "first_plan_text", "second_plan_text"),
    [
        (StudyRole.B, "First corrected plan.", "Second corrected plan."),
        (
            StudyRole.A,
            "First corrected Anes-A plan.",
            "Second corrected Anes-A plan.",
        ),
    ],
)
def test_multiple_sequential_rater_corrections_allowed_when_unblocked(
    app_client,
    role: StudyRole,
    first_plan_text: str,
    second_plan_text: str,
) -> None:
    app, client, settings = app_client
    _enable_rater_corrections(settings)
    scenario = _setup_terminal_role_task(app, role)

    _open_correction(client, scenario)
    _submit_correction(app, client, scenario, plan_text=first_plan_text)
    _open_correction(client, scenario)
    _submit_correction(app, client, scenario, plan_text=second_plan_text)

    with app.state.session_factory() as session:
        requests = session.exec(
            select(TaskCorrectionRequest)
            .where(TaskCorrectionRequest.task_id == scenario.task_id)
            .order_by(TaskCorrectionRequest.sequence)
        ).all()
        task = session.get(Task, scenario.task_id)
        assert task is not None
        latest_final = session.exec(
            select(TaskFinal)
            .where(TaskFinal.task_id == scenario.task_id)
            .order_by(TaskFinal.final_version.desc())
        ).first()
        assert latest_final is not None
        assert [request.sequence for request in requests] == [1, 2]
        assert [request.status for request in requests] == [
            TaskCorrectionStatus.SUBMITTED,
            TaskCorrectionStatus.SUBMITTED,
        ]
        assert task.status == TaskStatus.TASK_LOCKED
        assert latest_final.final_version == 3
        assert latest_final.plan_text == second_plan_text
        assert requests[1].base_final_id == requests[0].submitted_final_id
        assert latest_final.supersedes_final_id == requests[0].submitted_final_id


def test_overlapping_rater_correction_rejected_for_secondary_task(app_client) -> None:
    app, client, settings = app_client
    _enable_rater_corrections(settings)
    scenario = _setup_terminal_role_task(app, StudyRole.C)
    _open_correction(client, scenario)

    _login(client, username="admin", password="admin-password")
    response = client.post(
        f"/api/admin/task-workspace/live/tasks/{scenario.public_task_id}/rater-correction",
        json={"reason": "Duplicate correction request."},
    )

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "Task already has an open rater correction."


@pytest.mark.parametrize("downstream_role", [StudyRole.B, StudyRole.C, StudyRole.D])
def test_anes_a_rater_correction_rejected_when_downstream_task_exists(
    app_client,
    downstream_role: StudyRole,
) -> None:
    app, client, settings = app_client
    _enable_rater_corrections(settings)
    scenario = _setup_terminal_role_task(app, StudyRole.A)
    _add_downstream_task_evidence(app, scenario, role=downstream_role)

    response = _post_open_correction(
        client,
        scenario,
        reason="Unsafe after downstream work exists.",
    )

    assert response.status_code == 409, response.text
    assert (
        response.json()["detail"]
        == "Anes-A correction is blocked because downstream B/C/D work exists."
    )
    with app.state.session_factory() as session:
        requests = session.exec(
            select(TaskCorrectionRequest).where(TaskCorrectionRequest.task_id == scenario.task_id)
        ).all()
        assert requests == []


def test_anes_a_rater_correction_rejected_after_canonical_correction_when_downstream_exists(
    app_client,
) -> None:
    app, client, settings = app_client
    _enable_rater_corrections(settings)
    scenario = _setup_terminal_role_task(app, StudyRole.A)
    _open_correction(client, scenario)
    _submit_correction(app, client, scenario, plan_text="Canonical corrected Anes-A plan.")
    _add_downstream_task_evidence(app, scenario, role=StudyRole.B)

    response = _post_open_correction(
        client,
        scenario,
        reason="Unsafe after downstream work exists.",
    )

    assert response.status_code == 409, response.text
    assert (
        response.json()["detail"]
        == "Anes-A correction is blocked because downstream B/C/D work exists."
    )
    with app.state.session_factory() as session:
        requests = session.exec(
            select(TaskCorrectionRequest)
            .where(TaskCorrectionRequest.task_id == scenario.task_id)
            .order_by(TaskCorrectionRequest.sequence)
        ).all()
        latest_final = session.exec(
            select(TaskFinal)
            .where(TaskFinal.task_id == scenario.task_id)
            .order_by(TaskFinal.final_version.desc())
        ).first()
        assert latest_final is not None
        assert [request.sequence for request in requests] == [1]
        assert [request.status for request in requests] == [TaskCorrectionStatus.SUBMITTED]
        assert latest_final.final_version == 2
        assert latest_final.plan_text == "Canonical corrected Anes-A plan."


@pytest.mark.parametrize("role", [StudyRole.A, StudyRole.D])
def test_cancel_rater_correction_restores_base_artifact_when_open_disabled_later(
    app_client,
    role: StudyRole,
) -> None:
    app, client, settings = app_client
    _enable_rater_corrections(settings)
    scenario = _setup_terminal_role_task(app, role)
    opened = _open_correction(client, scenario)
    settings.rater_correction_open_enabled = False

    _login(client, username="admin", password="admin-password")
    response = client.post(
        f"/api/admin/task-workspace/live/tasks/{scenario.public_task_id}/rater-correction/cancel",
        json={"reason": "Correction is no longer needed."},
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == TaskCorrectionStatus.CANCELED.value
    with app.state.session_factory() as session:
        task = session.get(Task, scenario.task_id)
        assert task is not None
        request = session.get(TaskCorrectionRequest, opened["correction_request_id"])
        assert request is not None
        correction_artifact = session.get(TaskWorkArtifact, opened["task_work_artifact_id"])
        assert correction_artifact is not None
        finals = session.exec(
            select(TaskFinal)
            .where(TaskFinal.task_id == scenario.task_id)
            .order_by(TaskFinal.final_version)
        ).all()
        assert request.status == TaskCorrectionStatus.CANCELED
        assert request.submitted_final_id is None
        assert request.canceled_by_user_id is not None
        assert task.status == TaskStatus.TASK_LOCKED
        assert task.assignee_user_id is None
        assert task.current_assignment_decision_id is None
        assert task.current_work_artifact_id == scenario.base_artifact_id
        assert task.source_anes_a_final_id == scenario.source_anes_a_final_id
        assert correction_artifact.status == TaskWorkArtifactStatus.ABANDONED
        assert [final.id for final in finals] == [scenario.base_final_id]


def test_non_original_rater_cannot_acquire_correction_lease(app_client) -> None:
    app, client, settings = app_client
    _enable_rater_corrections(settings)
    scenario = _setup_terminal_role_task(app, StudyRole.A)
    _open_correction(client, scenario)

    _login(client, username="rater2", password="rater2-password")
    response = client.post(
        f"/api/tasks/{scenario.public_task_id}/edit-lease/acquire",
        json={
            "client_device_id": "wrong-rater-device",
            "client_session_id": "wrong-rater-session",
            "tab_instance_id": "wrong-rater-tab",
            "task_work_artifact_id": str(_current_artifact_id(app, scenario.task_id)),
        },
    )

    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "Task not found"


def _current_artifact_id(app, task_id: UUID) -> UUID:
    with app.state.session_factory() as session:
        task = session.get(Task, task_id)
        assert task is not None
        assert task.current_work_artifact_id is not None
        return task.current_work_artifact_id
