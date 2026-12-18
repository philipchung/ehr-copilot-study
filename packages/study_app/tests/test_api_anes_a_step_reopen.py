from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlmodel import Session, select
from study_app.models import (
    Case,
    CaseArtifact,
    RaterService,
    StudyBlock,
    StudyRole,
    Task,
    TaskDraft,
    TaskEvent,
    TaskEventType,
    TaskFinal,
    TaskStatus,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TaskWorkEditLease,
    User,
)
from study_app.sqltypes import sql_attr

from .helpers.auth import _login
from .helpers.cases import (
    _chat_ehr_payload,
    _manual_chart_review_payload,
    _utility_questionnaire_payload,
)
from .helpers.tasks import (
    _add_task_with_current_artifact,
    _task_public_id_for,
    _task_work_artifact_record,
)


@dataclass(frozen=True)
class ActiveAnesAScenario:
    case_id: UUID
    public_task_id: str
    task_id: UUID
    task_work_artifact_id: UUID
    draft_id: UUID
    owner_user_id: UUID
    subset_locked_at: datetime | None


def _default_block(session: Session) -> StudyBlock:
    return session.exec(
        select(StudyBlock).where(StudyBlock.block_id == "TEST-DEFAULT-INTAKE")
    ).one()


def _user(session: Session, username: str) -> User:
    return session.exec(select(User).where(User.username == username)).one()


def _create_case(
    session: Session,
    *,
    public_id_root: int,
    owner: User,
    block: StudyBlock,
    subset_selected: bool | None,
) -> Case:
    now = datetime(2030, 4, 8, 12, 0, tzinfo=UTC)
    case = Case(
        public_id_root=public_id_root,
        block_id=block.id,
        accrual_block_id=block.id,
        anes_a_user_id=owner.id,
        rater_service=RaterService.OR,
        patient_mrn=f"STEP-REOPEN-{public_id_root}",
        patient_first_name="Step",
        patient_last_name="Reopen",
        patient_dob=datetime(1980, 1, 1, tzinfo=UTC).date(),
        index_accrued_at=now,
        procedure_date=now.date(),
        case_classification="outpatient_elective",
        surgical_specialty="General Surgery",
        procedure_name=f"Step reopen fixture {public_id_root}",
        subset_selected=subset_selected,
        subset_locked_at=now if subset_selected is not None else None,
    )
    session.add(case)
    session.flush([case])
    session.add(
        CaseArtifact(
            case_id=case.id,
            manual_chart_review_json=_manual_chart_review_payload(),
            chat_ehr_chart_review_raw_text=str(_chat_ehr_payload()["raw_text"]),
            chat_ehr_chart_review_structured_json=_chat_ehr_payload(),
            study_prompt_text="Step reopen fixture prompt.",
        )
    )
    session.flush()
    return case


def _setup_active_anes_a_scenario(
    app,
    *,
    public_id_root: int,
    current_step: TaskStep,
    subset_selected: bool | None = True,
) -> ActiveAnesAScenario:
    with app.state.session_factory() as session:
        block = _default_block(session)
        owner = _user(session, "rater1")
        case = _create_case(
            session,
            public_id_root=public_id_root,
            owner=owner,
            block=block,
            subset_selected=subset_selected,
        )
        completed_at = datetime(2030, 4, 8, 12, 30, tzinfo=UTC)
        chat_completed_at = (
            completed_at - timedelta(minutes=12)
            if current_step
            in {
                TaskStep.UPDATED_PLAN,
                TaskStep.UTILITY_QUESTIONNAIRE,
            }
            else None
        )
        updated_completed_at = (
            completed_at - timedelta(minutes=5)
            if current_step == TaskStep.UTILITY_QUESTIONNAIRE
            else None
        )
        questionnaire_started_at = (
            completed_at - timedelta(minutes=1)
            if current_step == TaskStep.UTILITY_QUESTIONNAIRE
            else None
        )
        task = _add_task_with_current_artifact(
            session,
            case_id=case.id,
            role=StudyRole.A,
            assignee_user_id=owner.id,
            status=TaskStatus.TASK_IN_PROGRESS,
            task_step=current_step,
            opened_at=completed_at - timedelta(minutes=30),
            started_at=completed_at - timedelta(minutes=29),
            chat_ehr_chart_review_completed_at=chat_completed_at,
            updated_plan_completed_at=updated_completed_at,
            questionnaire_started_at=questionnaire_started_at,
        )
        artifact = _task_work_artifact_record(session, task)
        artifact.manual_chart_review_completed_at = completed_at - timedelta(minutes=24)
        artifact.initial_plan_completed_at = completed_at - timedelta(minutes=18)
        artifact.plan_completed_at = completed_at - timedelta(minutes=18)
        artifact.draft_version = 1
        milestone_timings = {
            "manual_chart_review_completed": {"at": "manual"},
            "initial_plan_completed": {"at": "initial"},
            "unrelated_timer": {"at": "keep"},
        }
        if chat_completed_at is not None:
            milestone_timings["chat_ehr_chart_review_completed"] = {"at": "chat"}
        if updated_completed_at is not None:
            milestone_timings["updated_plan_completed"] = {"at": "updated"}
        if questionnaire_started_at is not None:
            milestone_timings["questionnaire_started"] = {"at": "questionnaire"}
        artifact.milestone_timings_json = milestone_timings
        session.add(artifact)
        draft = TaskDraft(
            task_id=task.id,
            task_work_artifact_id=artifact.id,
            draft_version=1,
            base_final_version=0,
            plan_text="User edited plan content.",
            form_json={
                "manual_chart_review": _manual_chart_review_payload(),
                "chat_ehr_chart_review": _chat_ehr_payload(),
                "updated_plan_snapshot": "Keep this draft value.",
                "checkbox_value": True,
            },
            questionnaire_json=_utility_questionnaire_payload(),
            editor_user_id=owner.id,
        )
        session.add(draft)
        session.flush([task, artifact, draft])
        public_task_id = _task_public_id_for(session, task)
        subset_locked_at = case.subset_locked_at
        session.commit()
        return ActiveAnesAScenario(
            case_id=case.id,
            public_task_id=public_task_id,
            task_id=task.id,
            task_work_artifact_id=artifact.id,
            draft_id=draft.id,
            owner_user_id=owner.id,
            subset_locked_at=subset_locked_at,
        )


def _latest_drafts(session: Session, scenario: ActiveAnesAScenario) -> list[TaskDraft]:
    return session.exec(
        select(TaskDraft)
        .where(TaskDraft.task_work_artifact_id == scenario.task_work_artifact_id)
        .order_by(sql_attr(TaskDraft.draft_version))
    ).all()


def _post_preview(client, scenario: ActiveAnesAScenario, **payload):
    _login(client, username="admin", password="admin-password")
    return client.post(
        f"/api/admin/task-workspace/live/tasks/{scenario.public_task_id}/anes-a-step-reopen/preview",
        json=payload,
    )


def _post_reopen(
    client,
    scenario: ActiveAnesAScenario,
    *,
    target_step: TaskStep,
    reason: str = "Reopen the active Anes-A step for focused edits.",
    expected_task_work_artifact_id: UUID | None = None,
    expected_draft_version: int | None = 1,
):
    _login(client, username="admin", password="admin-password")
    payload: dict[str, object] = {
        "target_step": target_step.value,
        "reason": reason,
        "expected_task_work_artifact_id": str(
            expected_task_work_artifact_id or scenario.task_work_artifact_id
        ),
        "expected_draft_version": expected_draft_version,
    }
    if expected_draft_version is None:
        payload.pop("expected_draft_version")
    return client.post(
        f"/api/admin/task-workspace/live/tasks/{scenario.public_task_id}/anes-a-step-reopen",
        json=payload,
    )


def test_admin_preview_lists_eligible_rollback_targets_for_active_subset_utility_step(
    app_client,
) -> None:
    app, client, _settings = app_client
    scenario = _setup_active_anes_a_scenario(
        app,
        public_id_root=940101,
        current_step=TaskStep.UTILITY_QUESTIONNAIRE,
        subset_selected=True,
    )

    response = _post_preview(client, scenario)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["eligible"] is True
    assert body["blocking_reasons"] == []
    assert body["case_uuid"] == str(scenario.case_id)
    assert body["task_uuid"] == str(scenario.task_id)
    assert body["task_work_artifact_id"] == str(scenario.task_work_artifact_id)
    assert body["current_step"] == TaskStep.UTILITY_QUESTIONNAIRE.value
    assert body["latest_draft_version"] == 1
    assert [target["target_step"] for target in body["targets"]] == [
        TaskStep.UPDATED_PLAN.value,
        TaskStep.CHAT_EHR_CHART_REVIEW.value,
        TaskStep.MANUAL_CHART_REVIEW.value,
    ]
    assert body["targets"][2]["label"] == "Manual Chart Review & Plan"
    assert body["preserved_content_summary"]


def test_admin_reopen_to_updated_plan_preserves_draft_and_clears_only_downstream_milestones(
    app_client,
) -> None:
    app, client, _settings = app_client
    scenario = _setup_active_anes_a_scenario(
        app,
        public_id_root=940102,
        current_step=TaskStep.UTILITY_QUESTIONNAIRE,
        subset_selected=True,
    )

    response = _post_reopen(client, scenario, target_step=TaskStep.UPDATED_PLAN)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "reopened"
    assert body["case_uuid"] == str(scenario.case_id)
    assert body["task_uuid"] == str(scenario.task_id)
    assert body["task_work_artifact_id"] == str(scenario.task_work_artifact_id)
    assert body["from_step"] == TaskStep.UTILITY_QUESTIONNAIRE.value
    assert body["target_step"] == TaskStep.UPDATED_PLAN.value
    assert body["previous_draft_version"] == 1
    assert body["new_draft_version"] == 2
    assert body["cleared_milestones"] == [
        "updated_plan_completed",
        "questionnaire_started",
    ]
    assert body["refresh_hint"]["affected_case_ids"] == [body["case_id"]]
    assert body["refresh_hint"]["affected_task_ids"] == [body["task_id"]]

    with app.state.session_factory() as session:
        case = session.get(Case, scenario.case_id)
        task = session.get(Task, scenario.task_id)
        artifact = session.get(TaskWorkArtifact, scenario.task_work_artifact_id)
        drafts = _latest_drafts(session, scenario)
        event = session.exec(
            select(TaskEvent)
            .where(
                TaskEvent.task_id == scenario.task_id,
                TaskEvent.event_type == TaskEventType.TASK_REOPENED,
            )
            .order_by(sql_attr(TaskEvent.occurred_at).desc())
        ).first()

    assert case is not None
    assert case.subset_selected is True
    assert case.subset_locked_at == scenario.subset_locked_at
    assert task is not None
    assert task.assignee_user_id == scenario.owner_user_id
    assert task.status == TaskStatus.TASK_IN_PROGRESS
    assert artifact is not None
    assert artifact.task_step == TaskStep.UPDATED_PLAN
    assert artifact.draft_version == 2
    assert artifact.updated_plan_completed_at is None
    assert artifact.questionnaire_started_at is None
    assert artifact.chat_ehr_chart_review_completed_at is not None
    assert artifact.initial_plan_completed_at is not None
    assert artifact.plan_completed_at == artifact.initial_plan_completed_at
    assert artifact.manual_chart_review_completed_at is not None
    assert "updated_plan_completed" not in artifact.milestone_timings_json
    assert "questionnaire_started" not in artifact.milestone_timings_json
    assert artifact.milestone_timings_json["chat_ehr_chart_review_completed"] == {"at": "chat"}
    assert artifact.milestone_timings_json["unrelated_timer"] == {"at": "keep"}
    assert [draft.draft_version for draft in drafts] == [1, 2]
    assert drafts[1].plan_text == drafts[0].plan_text
    assert drafts[1].form_json == drafts[0].form_json
    assert drafts[1].questionnaire_json == drafts[0].questionnaire_json
    assert event is not None
    assert event.actor_user_id is not None
    assert event.payload_json["source"] == "admin_task_workspace_step_reopen"
    assert event.payload_json["from_step"] == TaskStep.UTILITY_QUESTIONNAIRE.value
    assert event.payload_json["target_step"] == TaskStep.UPDATED_PLAN.value
    assert event.payload_json["previous_draft_version"] == 1
    assert event.payload_json["new_draft_version"] == 2


def test_admin_reopen_to_manual_chart_review_clears_all_downstream_milestones(
    app_client,
) -> None:
    app, client, _settings = app_client
    scenario = _setup_active_anes_a_scenario(
        app,
        public_id_root=940103,
        current_step=TaskStep.UTILITY_QUESTIONNAIRE,
        subset_selected=True,
    )

    response = _post_reopen(client, scenario, target_step=TaskStep.MANUAL_CHART_REVIEW)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["target_step"] == TaskStep.MANUAL_CHART_REVIEW.value
    assert body["cleared_milestones"] == [
        "manual_chart_review_completed",
        "initial_plan_completed",
        "chat_ehr_chart_review_completed",
        "updated_plan_completed",
        "questionnaire_started",
    ]
    with app.state.session_factory() as session:
        artifact = session.get(TaskWorkArtifact, scenario.task_work_artifact_id)
        drafts = _latest_drafts(session, scenario)
    assert artifact is not None
    assert artifact.task_step == TaskStep.MANUAL_CHART_REVIEW
    assert artifact.manual_chart_review_completed_at is None
    assert artifact.initial_plan_completed_at is None
    assert artifact.chat_ehr_chart_review_completed_at is None
    assert artifact.updated_plan_completed_at is None
    assert artifact.plan_completed_at is None
    assert artifact.questionnaire_started_at is None
    assert artifact.milestone_timings_json == {"unrelated_timer": {"at": "keep"}}
    assert drafts[1].form_json == drafts[0].form_json
    assert drafts[1].questionnaire_json == drafts[0].questionnaire_json


def test_admin_reopen_rejects_submitted_or_locked_tasks(app_client) -> None:
    app, client, _settings = app_client
    scenario = _setup_active_anes_a_scenario(
        app,
        public_id_root=940104,
        current_step=TaskStep.UTILITY_QUESTIONNAIRE,
        subset_selected=True,
    )
    with app.state.session_factory() as session:
        owner = session.get(User, scenario.owner_user_id)
        task = session.get(Task, scenario.task_id)
        artifact = session.get(TaskWorkArtifact, scenario.task_work_artifact_id)
        assert owner is not None and task is not None and artifact is not None
        task.status = TaskStatus.TASK_LOCKED
        artifact.status = TaskWorkArtifactStatus.LOCKED
        artifact.submitted_at = datetime(2030, 4, 8, 13, 0, tzinfo=UTC)
        artifact.locked_at = datetime(2030, 4, 8, 13, 1, tzinfo=UTC)
        artifact.final_version = 1
        session.add(
            TaskFinal(
                task_id=task.id,
                task_work_artifact_id=artifact.id,
                final_version=1,
                submitted_by_user_id=owner.id,
                plan_text="Submitted plan.",
                form_json={},
                questionnaire_json={},
            )
        )
        session.add(task)
        session.add(artifact)
        session.commit()

    preview = _post_preview(client, scenario)
    assert preview.status_code == 200, preview.text
    assert preview.json()["eligible"] is False
    assert "correction flow" in " ".join(preview.json()["blocking_reasons"])

    reopen = _post_reopen(client, scenario, target_step=TaskStep.UPDATED_PLAN)
    assert reopen.status_code == 409, reopen.text
    assert "correction flow" in reopen.json()["detail"]


def test_admin_reopen_rejects_downstream_secondary_work(app_client) -> None:
    app, client, _settings = app_client
    scenario = _setup_active_anes_a_scenario(
        app,
        public_id_root=940105,
        current_step=TaskStep.UTILITY_QUESTIONNAIRE,
        subset_selected=True,
    )
    with app.state.session_factory() as session:
        session.add(
            Task(
                case_id=scenario.case_id,
                role=StudyRole.B,
                status=TaskStatus.TASK_ASSIGNED,
            )
        )
        session.commit()

    response = _post_reopen(client, scenario, target_step=TaskStep.UPDATED_PLAN)

    assert response.status_code == 409, response.text
    assert "downstream B/C/D work exists" in response.json()["detail"]


def test_admin_reopen_rejects_active_edit_lease(app_client) -> None:
    app, client, _settings = app_client
    scenario = _setup_active_anes_a_scenario(
        app,
        public_id_root=940106,
        current_step=TaskStep.UTILITY_QUESTIONNAIRE,
        subset_selected=True,
    )
    now = datetime(2030, 4, 8, 12, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        session.add(
            TaskWorkEditLease(
                task_id=scenario.task_id,
                task_work_artifact_id=scenario.task_work_artifact_id,
                owner_user_id=scenario.owner_user_id,
                client_device_id="pytest-device",
                client_session_id="pytest-session",
                tab_instance_id="pytest-tab",
                lease_generation=1,
                acquired_at=now,
                renewed_at=now,
                expires_at=now + timedelta(days=3650),
            )
        )
        session.commit()

    response = _post_reopen(client, scenario, target_step=TaskStep.UPDATED_PLAN)

    assert response.status_code == 409, response.text
    assert "active edit session" in response.json()["detail"]


def test_admin_reopen_rejects_stale_expected_artifact_or_draft(app_client) -> None:
    app, client, _settings = app_client
    scenario = _setup_active_anes_a_scenario(
        app,
        public_id_root=940107,
        current_step=TaskStep.UTILITY_QUESTIONNAIRE,
        subset_selected=True,
    )

    stale_artifact_response = _post_reopen(
        client,
        scenario,
        target_step=TaskStep.UPDATED_PLAN,
        expected_task_work_artifact_id=uuid4(),
    )
    stale_draft_response = _post_reopen(
        client,
        scenario,
        target_step=TaskStep.UPDATED_PLAN,
        expected_draft_version=0,
    )

    assert stale_artifact_response.status_code == 409, stale_artifact_response.text
    assert "artifact has changed" in stale_artifact_response.json()["detail"]
    assert stale_draft_response.status_code == 409, stale_draft_response.text
    assert "Draft version has changed" in stale_draft_response.json()["detail"]


def test_non_subset_active_chat_step_can_only_reopen_to_manual_review_without_subset_change(
    app_client,
) -> None:
    app, client, _settings = app_client
    scenario = _setup_active_anes_a_scenario(
        app,
        public_id_root=940108,
        current_step=TaskStep.CHAT_EHR_CHART_REVIEW,
        subset_selected=False,
    )

    preview = _post_preview(client, scenario)
    reopen = _post_reopen(
        client,
        scenario,
        target_step=TaskStep.MANUAL_CHART_REVIEW,
    )

    assert preview.status_code == 200, preview.text
    preview_body = preview.json()
    assert preview_body["eligible"] is True
    assert [target["target_step"] for target in preview_body["targets"]] == [
        TaskStep.MANUAL_CHART_REVIEW.value
    ]
    assert reopen.status_code == 200, reopen.text
    with app.state.session_factory() as session:
        case = session.get(Case, scenario.case_id)
        artifact = session.get(TaskWorkArtifact, scenario.task_work_artifact_id)
    assert case is not None
    assert case.subset_selected is False
    assert artifact is not None
    assert artifact.task_step == TaskStep.MANUAL_CHART_REVIEW
