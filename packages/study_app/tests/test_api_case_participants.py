# ruff: noqa: F403,F405

from .api_helpers import *


def _create_case_in_block(
    client,
    *,
    block_slug: str,
    patient_mrn: str,
    procedure_name: str,
    participant_user_ids: list[str] | None = None,
) -> tuple[UUID, str]:
    block_start = datetime(2031, 1, 6, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id=block_slug,
        start=block_start,
        end=block_start + timedelta(days=7) - timedelta(minutes=1),
        intake_enabled=True,
    )
    _anchor_clock_within_block(client, start=block_start, reason=f"{block_slug}_anchor")

    _login(client, username="rater1", password="rater-password")
    payload = _case_create_payload(
        patient_mrn=patient_mrn,
        procedure_date=(block_start + timedelta(days=1)).date().isoformat(),
        surgical_specialty="General Surgery",
        procedure_name=procedure_name,
    )
    if participant_user_ids is not None:
        payload["participant_user_ids"] = participant_user_ids
    response = client.post(
        "/api/cases",
        json=payload,
    )
    assert response.status_code == 201, response.text
    return block_id, response.json()["id"]


def _complete_anes_a_setup(client, app, *, case_id: str) -> None:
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


def _active_case_participant_user_ids(app, *, case_id: str) -> set[UUID]:
    with app.state.session_factory() as session:
        case_uuid = _case_uuid(session, case_id)
        participants = session.exec(
            select(CaseParticipant).where(
                CaseParticipant.case_id == case_uuid,
                sql_attr(CaseParticipant.removed_at).is_(None),
            )
        ).all()
    return {participant.user_id for participant in participants}


def test_anes_a_owner_can_manage_case_participants_and_owner_stays_active(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id = _create_case_in_block(
        client,
        block_slug="case-participant-owner-manage",
        patient_mrn="CASE-PARTICIPANT-OWNER",
        procedure_name="Owner participant management",
    )
    owner_user_id = _user_id_for_username(app, "rater1")
    participant_user_id = _user_id_for_username(app, "rater2")

    add_response = client.post(
        f"/api/cases/{case_id}/participants",
        json={"user_id": str(participant_user_id)},
    )
    assert add_response.status_code == 200, add_response.text
    assert {participant["user_id"] for participant in add_response.json()["participants"]} == {
        str(owner_user_id),
        str(participant_user_id),
    }

    remove_response = client.post(
        f"/api/cases/{case_id}/participants/{participant_user_id}/remove",
        json={"reason": "Participant entered in error."},
    )
    assert remove_response.status_code == 200, remove_response.text
    assert {participant["user_id"] for participant in remove_response.json()["participants"]} == {
        str(owner_user_id),
    }

    remove_owner_response = client.post(
        f"/api/cases/{case_id}/participants/{owner_user_id}/remove",
        json={"reason": "Owner should remain attached to the case."},
    )
    assert remove_owner_response.status_code == 409, remove_owner_response.text
    assert "Anes-A case owner cannot be removed" in remove_owner_response.json()["detail"]

    participants_response = client.get(f"/api/cases/{case_id}/participants")
    assert participants_response.status_code == 200, participants_response.text
    assert {
        participant["user_id"] for participant in participants_response.json()["participants"]
    } == {
        str(owner_user_id),
    }


def test_admin_cannot_use_rater_case_participant_mutation_endpoint(app_client) -> None:
    app, client, _settings = app_client
    _block_id, case_id = _create_case_in_block(
        client,
        block_slug="case-participant-admin-rater-endpoint",
        patient_mrn="CASE-PARTICIPANT-ADMIN",
        procedure_name="Admin blocked from rater participant endpoint",
    )
    owner_user_id = _user_id_for_username(app, "rater1")
    participant_user_id = _user_id_for_username(app, "rater2")

    _login(client, username="admin", password="admin-password")
    add_response = client.post(
        f"/api/cases/{case_id}/participants",
        json={"user_id": str(participant_user_id)},
    )
    assert add_response.status_code == 403, add_response.text

    remove_response = client.post(
        f"/api/cases/{case_id}/participants/{owner_user_id}/remove",
        json={"reason": "Admins must use admin workspace participant routes."},
    )
    assert remove_response.status_code == 403, remove_response.text
    assert _active_case_participant_user_ids(app, case_id=case_id) == {owner_user_id}


def test_secondary_reviewers_cannot_manage_case_participants(app_client) -> None:
    app, client, _settings = app_client
    owner_user_id = _user_id_for_username(app, "rater1")
    seeded_participant_user_id = _user_id_for_username(app, "rater5")
    expected_participant_user_ids = {owner_user_id, seeded_participant_user_id}
    _block_id, case_id = _create_case_in_block(
        client,
        block_slug="case-participant-reviewer-boundary",
        patient_mrn="CASE-PARTICIPANT-REVIEWER",
        procedure_name="Reviewer participant boundary",
        participant_user_ids=[str(seeded_participant_user_id)],
    )

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        reviewer_usernames = [
            (StudyRole.B.value, "rater2"),
            (StudyRole.C.value, "rater3"),
            (StudyRole.D.value, "rater4"),
        ]
        for role_value, reviewer_username in reviewer_usernames:
            _add_task_with_current_artifact(
                session,
                case_id=case.id,
                role=StudyRole(role_value),
                assignee_user_id=_user_id_for_username(app, reviewer_username),
            )
        session.commit()

    for role_value, reviewer_username in reviewer_usernames:
        attempted_participant_user_id = _user_id_for_username(app, reviewer_username)
        _login(
            client,
            username=reviewer_username,
            password=_reviewer_password(reviewer_username),
        )
        case_response = client.get(f"/api/cases/{case_id}")
        assert case_response.status_code == 200, f"{role_value}: {case_response.text}"

        get_response = client.get(f"/api/cases/{case_id}/participants")
        assert get_response.status_code == 404, f"{role_value}: {get_response.text}"

        add_response = client.post(
            f"/api/cases/{case_id}/participants",
            json={"user_id": str(attempted_participant_user_id)},
        )
        assert add_response.status_code == 404, f"{role_value}: {add_response.text}"

        remove_response = client.post(
            f"/api/cases/{case_id}/participants/{seeded_participant_user_id}/remove",
            json={"reason": "Secondary reviewers cannot manage case participants."},
        )
        assert remove_response.status_code == 404, f"{role_value}: {remove_response.text}"
        assert (
            _active_case_participant_user_ids(app, case_id=case_id) == expected_participant_user_ids
        )


def test_anes_a_owner_participant_add_releases_unstarted_secondary_task(app_client) -> None:
    app, client, _settings = app_client
    block_id, case_id = _create_case_in_block(
        client,
        block_slug="case-participant-owner-release",
        patient_mrn="CASE-PARTICIPANT-RELEASE",
        procedure_name="Owner participant release side effect",
    )
    _complete_anes_a_setup(client, app, case_id=case_id)

    _login(client, username="admin", password="admin-password")
    _publish_assignments_for_block(client, block_id)

    with app.state.session_factory() as session:
        b_task = _anes_task(session, case_id, StudyRole.B)
        assert b_task.assignee_user_id is not None
        assigned_user_id = b_task.assignee_user_id
        b_task_id = b_task.id

    _login(client, username="rater1", password="rater-password")
    add_response = client.post(
        f"/api/cases/{case_id}/participants",
        json={"user_id": str(assigned_user_id)},
    )
    assert add_response.status_code == 200, add_response.text

    with app.state.session_factory() as session:
        refreshed_task = session.get(Task, b_task_id)
        assert refreshed_task is not None
        assignments = session.exec(
            select(AssignmentDecision).where(
                AssignmentDecision.case_id == _case_uuid(session, case_id),
                AssignmentDecision.role == StudyRole.B,
            )
        ).all()

    assert refreshed_task.status == TaskStatus.TASK_NEEDS_REASSIGNMENT
    assert refreshed_task.assignee_user_id is None
    assert any(assignment.released_at is not None for assignment in assignments)


def test_anes_a_owner_participant_add_creates_started_task_assignment_concern(
    app_client,
) -> None:
    app, client, _settings = app_client
    _block_id, case_id, task_id, _reviewer_username = _prepare_started_b_task(
        app,
        client,
        block_slug="case-participant-owner-concern",
        patient_mrn="CASE-PARTICIPANT-CONCERN",
        procedure_name="Owner participant concern side effect",
    )

    with app.state.session_factory() as session:
        task = _task_record(session, task_id)
        reviewer_user_id = task.assignee_user_id
        assert reviewer_user_id is not None

    _login(client, username="rater1", password="rater-password")
    add_response = client.post(
        f"/api/cases/{case_id}/participants",
        json={"user_id": str(reviewer_user_id)},
    )
    assert add_response.status_code == 200, add_response.text
    assert [concern["status"] for concern in add_response.json()["active_assignment_concerns"]] == [
        ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE
    ]

    with app.state.session_factory() as session:
        concern = session.exec(
            select(ReviewerAssignmentConcern).where(
                ReviewerAssignmentConcern.task_id == _task_uuid(session, task_id)
            )
        ).one()

    assert concern.reviewer_user_id == reviewer_user_id
    assert concern.participant_user_id == reviewer_user_id
    assert concern.status == ReviewerAssignmentConcernStatus.PENDING_REVIEWER_RESPONSE
