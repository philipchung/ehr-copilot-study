# ruff: noqa: F403,F405,I001

from uuid import uuid4

from .api_helpers import *


def _create_atomic_baseline_case(client) -> str:
    _login(client, username="rater1", password="rater-password")
    response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": str(uuid4()),
                "procedure_date": "2026-03-14",
                "surgical_specialty": "Orthopedic Surgery & Podiatry",
                "procedure_name": "Atomic baseline test",
            }
        ),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _payload_with_marker(marker: str) -> dict[str, object]:
    payload = _manual_chart_review_payload()
    sections = list(payload["sections"])
    first = dict(sections[0])
    entry = dict(first["entry"])
    entry["value"] = marker
    first["entry"] = entry
    sections[0] = first
    payload["sections"] = sections
    return payload


def _post_anes_a_workflow_command(
    app,
    client,
    *,
    case_id: str,
    command_type: str,
    payload: dict,
    expect_completed: bool = True,
):
    task_id = _case_role_task_public_id(app, case_id=case_id, role=StudyRole.A)
    return _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type=command_type,
        command_id=f"chart-atomic-{uuid4()}",
        expected_draft_version=payload.get("draft_version"),
        form_json=payload.get("form_json", {}),
        plan_text=payload.get("plan_text", ""),
        timer_snapshot=payload.get("timer_snapshot"),
        expect_completed=expect_completed,
    )


def _draft_work_context(session, task):
    from study_app.models import User
    from study_app.services.task_work_context import require_task_work_context

    actor = session.get(User, task.assignee_user_id)
    assert actor is not None
    return require_task_work_context(
        session,
        task=task,
        actor=actor,
        permission_message="Only the assignee may edit this task.",
        locked_message="Locked tasks may not be edited.",
    )


def test_initial_plan_complete_prefers_request_chart_review_payload(app_client) -> None:
    from sqlmodel import select
    from study_app.models import CaseArtifact, StudyRole
    from study_app.services.workflow_drafts import ensure_task_draft

    app, client, _settings = app_client
    case_id = _create_atomic_baseline_case(client)

    request_payload = _payload_with_marker("request")
    draft_payload = _payload_with_marker("draft")
    artifact_payload = _payload_with_marker("artifact")

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).one()
        artifact.manual_chart_review_json = artifact_payload
        draft = ensure_task_draft(session, work=_draft_work_context(session, task))
        draft_version = draft.draft_version
        next_form_json = dict(draft.form_json or {})
        next_form_json["manual_chart_review"] = draft_payload
        draft.form_json = next_form_json
        session.add_all([artifact, draft])
        session.commit()

    response = _post_anes_a_workflow_command(
        app,
        client,
        case_id=case_id,
        command_type="ANES_A_INITIAL_PLAN_COMPLETE",
        payload={
            "draft_version": draft_version,
            "form_json": {"manual_chart_review": request_payload},
            "plan_text": "Atomic plan",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).one()
        work_artifact = _task_work_artifact_record(session, task)
        assert artifact.manual_chart_review_json["sections"][0]["entry"]["value"] == "request"
        assert work_artifact.task_step == "chat_ehr_chart_review"


def test_initial_plan_complete_rejects_missing_request_chart_review_payload(app_client) -> None:
    from sqlmodel import select
    from study_app.models import CaseArtifact, StudyRole
    from study_app.services.workflow_drafts import ensure_task_draft

    app, client, _settings = app_client
    case_id = _create_atomic_baseline_case(client)

    draft_payload = _payload_with_marker("draft")
    artifact_payload = _payload_with_marker("artifact")

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).one()
        artifact.manual_chart_review_json = artifact_payload
        draft = ensure_task_draft(session, work=_draft_work_context(session, task))
        draft_version = draft.draft_version
        next_form_json = dict(draft.form_json or {})
        next_form_json["manual_chart_review"] = draft_payload
        draft.form_json = next_form_json
        session.add_all([artifact, draft])
        session.commit()

    response = _post_anes_a_workflow_command(
        app,
        client,
        case_id=case_id,
        command_type="ANES_A_INITIAL_PLAN_COMPLETE",
        payload={"draft_version": draft_version, "plan_text": "Atomic plan"},
        expect_completed=False,
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "rejected"
    assert response.json()["error_message"] == "Manual Chart Review payload is required."

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).one()
        work_artifact = _task_work_artifact_record(session, task)
        assert artifact.manual_chart_review_json["sections"][0]["entry"]["value"] == "artifact"
        assert work_artifact.task_step == "manual_chart_review"


def test_initial_plan_complete_does_not_fall_back_to_artifact_chart_review(app_client) -> None:
    from sqlmodel import select
    from study_app.models import CaseArtifact, StudyRole
    from study_app.services.workflow_drafts import ensure_task_draft

    app, client, _settings = app_client
    case_id = _create_atomic_baseline_case(client)

    artifact_payload = _payload_with_marker("artifact")

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).one()
        artifact.manual_chart_review_json = artifact_payload
        draft = ensure_task_draft(session, work=_draft_work_context(session, task))
        draft_version = draft.draft_version
        next_form_json = dict(draft.form_json or {})
        next_form_json.pop("manual_chart_review", None)
        draft.form_json = next_form_json
        session.add_all([artifact, draft])
        session.commit()

    response = _post_anes_a_workflow_command(
        app,
        client,
        case_id=case_id,
        command_type="ANES_A_INITIAL_PLAN_COMPLETE",
        payload={"draft_version": draft_version, "plan_text": "Atomic plan"},
        expect_completed=False,
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "rejected"
    assert response.json()["error_message"] == "Manual Chart Review payload is required."

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).one()
        work_artifact = _task_work_artifact_record(session, task)
        assert artifact.manual_chart_review_json["sections"][0]["entry"]["value"] == "artifact"
        assert work_artifact.task_step == "manual_chart_review"


def test_repeated_initial_plan_completion_rejects_without_mutating(app_client) -> None:
    from sqlmodel import select
    from study_app.models import CaseArtifact, StudyRole, TaskDraft

    app, client, _settings = app_client
    case_id = _create_atomic_baseline_case(client)

    initial_draft_version = _task_draft_version_for_case_role(
        app,
        case_id=case_id,
        role=StudyRole.A,
    )
    response = _post_anes_a_workflow_command(
        app,
        client,
        case_id=case_id,
        command_type="ANES_A_INITIAL_PLAN_COMPLETE",
        payload={
            "draft_version": initial_draft_version,
            "form_json": {"manual_chart_review": _manual_chart_review_payload()},
            "plan_text": "Atomic plan",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        draft_rows_before = session.exec(
            select(TaskDraft).where(TaskDraft.task_id == task.id)
        ).all()
        artifact_before = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).one()
        original_manual_chart_review = artifact_before.manual_chart_review_json

    stale_response = _post_anes_a_workflow_command(
        app,
        client,
        case_id=case_id,
        command_type="ANES_A_INITIAL_PLAN_COMPLETE",
        payload={
            "draft_version": initial_draft_version,
            "form_json": {"manual_chart_review": _payload_with_marker("stale")},
            "plan_text": "Stale atomic plan",
        },
        expect_completed=False,
    )
    assert stale_response.status_code == 200, stale_response.text
    assert stale_response.json()["status"] == "rejected"
    assert (
        stale_response.json()["error_message"]
        == "Initial plan can only be completed after the Manual Chart Review step."
    )

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        draft_rows_after = session.exec(select(TaskDraft).where(TaskDraft.task_id == task.id)).all()
        artifact_after = session.exec(
            select(CaseArtifact).where(CaseArtifact.case_id == task.case_id)
        ).one()

    assert len(draft_rows_after) == len(draft_rows_before)
    assert artifact_after.manual_chart_review_json == original_manual_chart_review


def test_draft_save_rejects_stale_base_final_version_before_mutating(app_client) -> None:
    from sqlmodel import select
    from study_app.models import StudyRole, TaskDraft

    app, client, _settings = app_client
    case_id = _create_atomic_baseline_case(client)
    task_id = _case_role_task_public_id(app, case_id=case_id, role=StudyRole.A)

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = _task_work_artifact_record(session, task)
        artifact.final_version = 1
        original_draft_version = artifact.draft_version
        session.add(artifact)
        session.commit()
        draft_rows_before = session.exec(
            select(TaskDraft).where(TaskDraft.task_id == task.id)
        ).all()

    response = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            payload={
                "draft_version": original_draft_version,
                "base_final_version": 0,
                "plan_text": "Stale draft save.",
                "form_json": {"manual_chart_review": _manual_chart_review_payload()},
                "questionnaire_json": {},
            },
        ),
    )
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "Base final version conflict."

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = _task_work_artifact_record(session, task)
        draft_rows = session.exec(select(TaskDraft).where(TaskDraft.task_id == task.id)).all()

    assert artifact.final_version == 1
    assert artifact.draft_version == original_draft_version
    assert len(draft_rows) == len(draft_rows_before)


def test_draft_save_accepts_authoritative_base_final_version(app_client) -> None:
    from study_app.models import StudyRole

    app, client, _settings = app_client
    case_id = _create_atomic_baseline_case(client)
    task_id = _case_role_task_public_id(app, case_id=case_id, role=StudyRole.A)

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = _task_work_artifact_record(session, task)
        artifact.final_version = 2
        draft_version = artifact.draft_version
        session.add(artifact)
        session.commit()

    response = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_with_task_edit_lease(
            client,
            app,
            task_id,
            payload={
                "draft_version": draft_version,
                "base_final_version": 2,
                "plan_text": "Authoritative draft save.",
                "form_json": {"manual_chart_review": _manual_chart_review_payload()},
                "questionnaire_json": {},
            },
        ),
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["draft"]["base_final_version"] == 2
    assert payload["current_work_artifact"]["final_version"] == 2
    assert payload["current_work_artifact"]["draft_version"] == draft_version + 1


def test_internal_draft_replacement_uses_current_artifact_final_version(app_client) -> None:
    from study_app.models import StudyRole
    from study_app.services.workflow_drafts import ensure_task_draft, replace_task_draft

    app, client, _settings = app_client
    case_id = _create_atomic_baseline_case(client)

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        work = _draft_work_context(session, task)
        original_draft = ensure_task_draft(session, work=work)
        artifact = work.artifact
        artifact.final_version = original_draft.base_final_version + 3
        session.add(artifact)
        replacement = replace_task_draft(
            session,
            work=work,
            plan_text="Replacement draft uses live final version.",
            form_json={"manual_chart_review": _manual_chart_review_payload()},
            questionnaire_json={},
        )
        replacement_base_final_version = replacement.base_final_version
        artifact_final_version = artifact.final_version
        session.commit()

    assert replacement_base_final_version == artifact_final_version
