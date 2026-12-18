# ruff: noqa: F403,F405,I001

from datetime import date
from uuid import uuid4

from .api_helpers import *
from study_app.services.study_goals import reconcile_study_goal_milestones


def _assert_no_case_creation_side_effects(app) -> None:
    with app.state.session_factory() as session:
        assert session.exec(select(Case)).first() is None
        assert session.exec(select(CaseArtifact)).first() is None
        assert session.exec(select(Task)).first() is None
        assert session.exec(select(TaskDraft)).first() is None
        assert session.exec(select(CaseParticipant)).first() is None
        assert session.exec(select(CaseEvent)).first() is None
        assert session.exec(select(TaskEvent)).first() is None


def _set_study_clock_without_reconciliation(app, *, override_utc: datetime) -> None:
    with app.state.session_factory() as session:
        settings = settings_for_session(session)
        runtime = get_or_create_runtime_settings(session, settings=settings)
        admin = session.exec(select(User).where(User.username == "admin")).one()
        runtime.study_time_override_utc = override_utc
        _update_runtime_audit_fields(
            runtime,
            actor_user_id=admin.id,
            occurred_at_real_utc=real_now_utc(),
        )
        session.add(runtime)
        session.commit()


def test_logout_is_idempotent_and_returns_204(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    response = client.post("/api/auth/logout")
    assert response.status_code == 204, response.text

    second_response = client.post("/api/auth/logout")
    assert second_response.status_code == 204, second_response.text


def test_in_progress_anes_a_case_can_be_deleted(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "ERR0001",
                "procedure_date": "2026-03-14",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Erroneous case",
            }
        ),
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["id"]

    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        now = real_now_utc()
        session.add(
            TaskWorkEditLease(
                task_id=task.id,
                task_work_artifact_id=artifact.id,
                owner_user_id=rater.id,
                client_device_id="delete-case-device",
                client_session_id="delete-case-session",
                tab_instance_id="delete-case-tab",
                acquired_at=now,
                renewed_at=now,
                expires_at=now + timedelta(minutes=5),
            )
        )
        session.commit()

    delete_response = client.delete(f"/api/cases/{case_id}")
    assert delete_response.status_code == 204, delete_response.text

    with app.state.session_factory() as session:
        assert resolve_case_by_public_id(session, case_id) is None
        assert session.exec(select(CaseArtifact)).first() is None
        assert session.exec(select(Task)).first() is None
        assert session.exec(select(TaskDraft)).first() is None
        assert session.exec(select(TaskFinal)).first() is None
        assert session.exec(select(TaskWorkArtifact)).first() is None
        assert session.exec(select(TaskWorkEditLease)).first() is None
        assert session.exec(select(CaseEvent)).first() is None
        assert session.exec(select(TaskEvent)).first() is None


def test_create_case_accepts_long_multiline_procedure_name(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    procedure_name = "\n".join(
        [
            "LUMBAR DECOMPRESSION AND FUSION ANTERIOR WITH INSTRUMENTATION; "
            "3-5 LEVELS (Spine Lumbar)",
            "ANTERIOR LUMBAR INTERBODY FUSION L3-S1 WITH CAGES, POSTERIOR SPINAL FUSION "
            "T10-PELVIS WITH INSTRUMENTATION PLUS BONE GRAFT, DECOMPRESSION L3-S1",
            "SPINAL FUSION POSTERIOR WITH INSTRUMENTATION; 6-10 LEVELS (Spine Lumbar)",
            "LUMBAR DECOMPRESSION; 3 LEVELS (Spine Lumbar)",
            "O-ARM SURGICAL IMAGING; SECONDARY PROCEDURE (Spine Lumbar)",
            "ANTERIOR SPINE EXPOSURE; THORACO/ABDOMINAL APPROACH; ADJUNCT",
        ]
    )

    response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "LONG0001",
                "procedure_date": "2026-03-17",
                "surgical_specialty": "Orthopedic Surgery & Podiatry",
                "procedure_name": procedure_name,
            }
        ),
    )

    assert response.status_code == 201, response.text
    assert response.json()["procedure_name"] == procedure_name


def test_create_case_opens_anes_a_task_without_server_authored_timer_start(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "STARTED-A-0001",
                "procedure_date": "2026-03-17",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Started Anes-A task",
            }
        ),
    )

    assert response.status_code == 201, response.text
    case_id = response.json()["id"]
    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        case_events = session.exec(
            select(CaseEvent)
            .where(CaseEvent.case_id == task.case_id)
            .order_by(sql_attr(CaseEvent.occurred_at))
        ).all()
        task_events = session.exec(
            select(TaskEvent)
            .where(TaskEvent.task_id == task.id)
            .order_by(sql_attr(TaskEvent.occurred_at))
        ).all()

    assert artifact.opened_at is not None
    assert artifact.elapsed_timer_anchor_at is not None
    assert artifact.started_at is None
    assert [event.event_type for event in case_events] == [CaseEventType.CASE_CREATED]
    assert [event.event_type for event in task_events] == [TaskEventType.TASK_OPENED]


def test_case_artifact_formats_study_prompt_with_case_procedure_metadata(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    procedure_name = "Laparoscopic Cholecystectomy\nPossible Open Conversion"
    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PROMPT-0001",
                "procedure_date": "2026-03-17",
                "surgical_specialty": "General Surgery",
                "procedure_name": procedure_name,
            }
        ),
    )

    assert create_response.status_code == 201, create_response.text
    case_id = create_response.json()["id"]

    artifact_response = client.get(f"/api/cases/{case_id}/artifact")
    assert artifact_response.status_code == 200, artifact_response.text

    prompt_text = artifact_response.json()["study_prompt_text"]
    assert "[PROCEDURE]" not in prompt_text
    assert "[DATE]" not in prompt_text
    assert f"- Procedure: {procedure_name}" in prompt_text
    assert "- Procedure Date: 2026-03-17" in prompt_text
    assert (
        "scheduled for [Summarize procedure name + retain laterality if stated] on [Date]."
        in prompt_text
    )
    assert 'Format as sub-bullets "[Date] [Context/Location]:' in prompt_text


def test_list_cases_rejects_invalid_case_status_filter(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    response = client.get("/api/cases", params={"status_filter": "invalid_status"})

    assert response.status_code == 422, response.text
    assert "status_filter" in response.text


def test_create_case_rejects_noncanonical_surgical_specialty(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    for index, specialty in enumerate(
        [
            "Cardiac",
            "Neurosurgery & Interventional Neurology",
            "Cardiothoracic Surgery",
            "Non-Operating Room Anesthesia",
        ],
        start=1,
    ):
        response = client.post(
            "/api/cases",
            json=_case_create_payload(
                **{
                    "patient_mrn": f"BAD-SPECIALTY-{index:03d}",
                    "procedure_date": "2026-03-17",
                    "surgical_specialty": specialty,
                    "procedure_name": "Invalid specialty case",
                }
            ),
        )

        assert response.status_code == 422, response.text
        assert (
            "Surgical specialty must be one of the 8 study specialty categories." in response.text
        )


def test_create_case_accepts_renamed_canonical_surgical_specialties(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    for index, specialty in enumerate(
        [
            "Neurosurgery",
            "Cardiothoracic & Vascular Surgery",
            "Procedural Services (NORA)",
        ],
        start=1,
    ):
        response = client.post(
            "/api/cases",
            json=_case_create_payload(
                **{
                    "patient_mrn": f"GOOD-SPECIALTY-{index:03d}",
                    "procedure_date": "2026-03-17",
                    "surgical_specialty": specialty,
                    "procedure_name": "Renamed specialty case",
                }
            ),
        )

        assert response.status_code == 201, response.text
        assert response.json()["surgical_specialty"] == specialty


def test_case_creation_seeds_case_participants(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")
    rater_two_id = _user_id_for_username(app, "rater2")

    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PARTICIPANT-0001",
                "procedure_date": "2026-03-18",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Participant seed case",
                "participant_user_ids": [str(rater_two_id)],
            }
        ),
    )
    assert create_response.status_code == 201, create_response.text
    case_id = create_response.json()["id"]

    participants_response = client.get(f"/api/cases/{case_id}/participants")
    assert participants_response.status_code == 200, participants_response.text
    participant_user_ids = {
        UUID(participant["user_id"]) for participant in participants_response.json()["participants"]
    }
    assert participant_user_ids == {
        _user_id_for_username(app, "rater1"),
        rater_two_id,
    }

    with app.state.session_factory() as session:
        case_uuid = _case_uuid(session, case_id)
        stored_participants = session.exec(
            select(CaseParticipant).where(CaseParticipant.case_id == case_uuid)
        ).all()

    assert {participant.user_id for participant in stored_participants} == participant_user_ids


def test_case_creation_rejects_missing_seeded_participant_ids(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PARTICIPANT-MISSING-0001",
                "procedure_date": "2026-03-18",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Missing participant case",
                "participant_user_ids": [str(uuid4())],
            }
        ),
    )

    assert create_response.status_code == 404, create_response.text
    assert "Case participant users not found" in create_response.json()["detail"]
    _assert_no_case_creation_side_effects(app)


def test_case_creation_rejects_inactive_seeded_participants(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")
    rater_two_id = _user_id_for_username(app, "rater2")

    with app.state.session_factory() as session:
        rater_two = session.get(User, rater_two_id)
        assert rater_two is not None
        rater_two.is_active = False
        session.add(rater_two)
        session.commit()

    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PARTICIPANT-INACTIVE-0001",
                "procedure_date": "2026-03-18",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Inactive participant case",
                "participant_user_ids": [str(rater_two_id)],
            }
        ),
    )

    assert create_response.status_code == 409, create_response.text
    assert (
        "Only active study raters may be added as anesthetists on case."
        in create_response.json()["detail"]
    )
    _assert_no_case_creation_side_effects(app)


def test_case_creation_rejects_non_rater_seeded_participants(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")
    admin_id = _user_id_for_username(app, "admin")

    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PARTICIPANT-NONRATER-0001",
                "procedure_date": "2026-03-18",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Non-rater participant case",
                "participant_user_ids": [str(admin_id)],
            }
        ),
    )

    assert create_response.status_code == 409, create_response.text
    assert (
        "Only active study raters may be added as anesthetists on case."
        in create_response.json()["detail"]
    )
    _assert_no_case_creation_side_effects(app)


def test_case_creation_rejects_mixed_valid_and_invalid_seeded_participants(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")
    rater_two_id = _user_id_for_username(app, "rater2")
    missing_user_id = uuid4()

    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PARTICIPANT-MIXED-0001",
                "procedure_date": "2026-03-18",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Mixed participant case",
                "participant_user_ids": [str(rater_two_id), str(missing_user_id)],
            }
        ),
    )

    assert create_response.status_code == 404, create_response.text
    assert str(missing_user_id) in create_response.json()["detail"]
    _assert_no_case_creation_side_effects(app)


def test_case_creation_deduplicates_seeded_participants_and_ignores_creator_id(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")
    rater_one_id = _user_id_for_username(app, "rater1")
    rater_two_id = _user_id_for_username(app, "rater2")

    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "PARTICIPANT-DEDUPE-0001",
                "procedure_date": "2026-03-18",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Deduped participant case",
                "participant_user_ids": [
                    str(rater_two_id),
                    str(rater_two_id),
                    str(rater_one_id),
                ],
            }
        ),
    )
    assert create_response.status_code == 201, create_response.text
    case_id = create_response.json()["id"]

    participants_response = client.get(f"/api/cases/{case_id}/participants")
    assert participants_response.status_code == 200, participants_response.text
    participant_user_ids = [
        UUID(participant["user_id"]) for participant in participants_response.json()["participants"]
    ]
    assert sorted(participant_user_ids) == sorted([rater_one_id, rater_two_id])

    with app.state.session_factory() as session:
        case_uuid = _case_uuid(session, case_id)
        stored_participants = session.exec(
            select(CaseParticipant).where(CaseParticipant.case_id == case_uuid)
        ).all()

    assert sorted(participant.user_id for participant in stored_participants) == sorted(
        [rater_one_id, rater_two_id]
    )


def test_create_case_blocks_when_no_intake_enabled_block_covers_now(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    with app.state.session_factory() as session:
        retired_start = datetime(2000, 1, 1, tzinfo=UTC)
        for index, block in enumerate(session.exec(select(StudyBlock)).all()):
            block.start_at = retired_start + timedelta(days=index * 8)
            block.end_at = block.start_at + timedelta(days=7)
            block.intake_enabled = False
            block.phase = BlockStatus.COMPLETE
            session.add(block)
        session.commit()
        assert all(not block.intake_enabled for block in session.exec(select(StudyBlock)).all())

    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "INTAKE-CLOSED-0001",
                "procedure_date": "2026-03-18",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Blocked intake case",
            }
        ),
    )

    assert create_response.status_code == 409, create_response.text
    payload = create_response.json()
    assert payload["code"] == "anes_a_intake_closed"
    assert payload["intake"]["is_open"] is False
    assert payload["intake"]["current_block"] is None
    _assert_no_case_creation_side_effects(app)

    with app.state.session_factory() as session:
        assert all(not block.intake_enabled for block in session.exec(select(StudyBlock)).all())


def test_create_case_blocks_when_disabled_current_block_overlaps_enabled_block(
    app_client,
) -> None:
    app, client, _settings = app_client
    enabled_start = datetime(2030, 3, 17, 0, 0, tzinfo=UTC)
    _create_block(
        client,
        block_id="intake-overlapping-enabled-block",
        start=enabled_start,
        end=datetime(2030, 3, 24, 0, 0, tzinfo=UTC),
        intake_enabled=True,
    )
    disabled_start = datetime(2030, 3, 18, 0, 0, tzinfo=UTC)
    block_id = _create_block(
        client,
        block_id="intake-disabled-current-block",
        start=disabled_start,
        end=datetime(2030, 3, 25, 0, 0, tzinfo=UTC),
        intake_enabled=False,
    )
    _set_study_clock_without_reconciliation(
        app,
        override_utc=disabled_start + timedelta(hours=6),
    )

    _login(client, username="rater1", password="rater-password")
    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "INTAKE-CLOSED-0002",
                "procedure_date": "2030-03-18",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Disabled intake window case",
            }
        ),
    )

    assert create_response.status_code == 409, create_response.text
    payload = create_response.json()
    assert payload["code"] == "anes_a_intake_closed"
    assert payload["intake"]["is_open"] is False
    assert payload["intake"]["current_block"]["id"] == str(block_id)
    assert payload["intake"]["current_block"]["intake_enabled"] is False
    _assert_no_case_creation_side_effects(app)


def test_admin_anes_a_intake_control_pauses_opens_and_is_idempotent(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    runtime_settings_response = client.get("/api/admin/operations/runtime-settings")
    assert runtime_settings_response.status_code == 200, runtime_settings_response.text
    assert (
        "future_auto_created_blocks_intake_enabled"
        not in runtime_settings_response.json()["settings"]
    )

    initial_get_response = client.get("/api/admin/operations/anes-a-intake")
    assert initial_get_response.status_code == 200, initial_get_response.text
    initial_get_payload = initial_get_response.json()
    assert initial_get_payload["intake_enabled"] is True
    assert initial_get_payload["future_auto_created_blocks_intake_enabled"] is True
    assert initial_get_payload["anes_a_intake"]["is_open"] is True

    pause_response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": False,
            "reason": "Pause intake for focused backend test.",
        },
    )
    assert pause_response.status_code == 200, pause_response.text
    pause_payload = pause_response.json()
    assert pause_payload["intake_enabled"] is False
    assert pause_payload["current_block"]["intake_enabled"] is False
    assert pause_payload["anes_a_intake"]["is_open"] is False
    assert pause_payload["future_auto_created_blocks_intake_enabled"] is False
    block_id = UUID(pause_payload["current_block"]["id"])

    paused_get_response = client.get("/api/admin/operations/anes-a-intake")
    assert paused_get_response.status_code == 200, paused_get_response.text
    paused_get_payload = paused_get_response.json()
    assert paused_get_payload["intake_enabled"] is False
    assert paused_get_payload["current_block"]["id"] == str(block_id)
    assert paused_get_payload["current_block"]["intake_enabled"] is False
    assert paused_get_payload["anes_a_intake"]["is_open"] is False
    assert paused_get_payload["future_auto_created_blocks_intake_enabled"] is False

    with app.state.session_factory() as session:
        runtime = session.exec(select(RuntimeSettings)).one()
        block = session.get(StudyBlock, block_id)
        assert runtime.future_auto_created_blocks_intake_enabled is False
        assert block is not None
        assert block.intake_enabled is False
        block_events_after_pause = session.exec(
            select(SystemEvent).where(
                SystemEvent.block_id == block_id,
                SystemEvent.event_type == SystemEventType.BLOCK_INTAKE_CLOSED,
            )
        ).all()
        runtime_events_after_pause = session.exec(
            select(SystemEvent).where(
                SystemEvent.event_type == SystemEventType.RUNTIME_SETTINGS_UPDATED
            )
        ).all()
    assert len(block_events_after_pause) == 1
    assert block_events_after_pause[0].payload_json["source"] == "study_wide_admin_action"
    assert block_events_after_pause[0].payload_json["reason"] == (
        "Pause intake for focused backend test."
    )
    assert len(runtime_events_after_pause) == 1
    assert runtime_events_after_pause[0].payload_json["updated_fields"] == [
        "future_auto_created_blocks_intake_enabled"
    ]

    repeated_pause_response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": False,
            "reason": "Repeat pause should be idempotent.",
        },
    )
    assert repeated_pause_response.status_code == 200, repeated_pause_response.text
    assert repeated_pause_response.json()["current_block"]["intake_enabled"] is False

    with app.state.session_factory() as session:
        assert (
            len(
                session.exec(
                    select(SystemEvent).where(
                        SystemEvent.block_id == block_id,
                        SystemEvent.event_type == SystemEventType.BLOCK_INTAKE_CLOSED,
                    )
                ).all()
            )
            == 1
        )
        assert (
            len(
                session.exec(
                    select(SystemEvent).where(
                        SystemEvent.event_type == SystemEventType.RUNTIME_SETTINGS_UPDATED
                    )
                ).all()
            )
            == 1
        )

    open_response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": True,
            "reason": "Reopen intake for focused backend test.",
        },
    )
    assert open_response.status_code == 200, open_response.text
    open_payload = open_response.json()
    assert open_payload["intake_enabled"] is True
    assert open_payload["current_block"]["intake_enabled"] is True
    assert open_payload["anes_a_intake"]["is_open"] is True
    assert open_payload["future_auto_created_blocks_intake_enabled"] is True

    with app.state.session_factory() as session:
        runtime = session.exec(select(RuntimeSettings)).one()
        block = session.get(StudyBlock, block_id)
        assert runtime.future_auto_created_blocks_intake_enabled is True
        assert block is not None
        assert block.intake_enabled is True
        open_event = session.exec(
            select(SystemEvent).where(
                SystemEvent.block_id == block_id,
                SystemEvent.event_type == SystemEventType.BLOCK_INTAKE_OPENED,
            )
        ).one()
        runtime_events = session.exec(
            select(SystemEvent).where(
                SystemEvent.event_type == SystemEventType.RUNTIME_SETTINGS_UPDATED
            )
        ).all()
    assert open_event.payload_json["source"] == "study_wide_admin_action"
    assert open_event.payload_json["reason"] == "Reopen intake for focused backend test."
    assert len(runtime_events) == 2


def test_anes_a_goal_blocks_creation_until_goal_is_raised_and_intake_resumed(
    app_client,
) -> None:
    app, client, settings = app_client
    _login(client, username="rater1", password="rater-password")
    first_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="GOAL-INTAKE-0001",
            procedure_date="2026-03-18",
            surgical_specialty="General Surgery",
            procedure_name="Goal threshold seed case",
        ),
    )
    assert first_response.status_code == 201, first_response.text

    with app.state.session_factory() as session:
        runtime = session.exec(select(RuntimeSettings)).one()
        runtime.component_1_goal_cases = 1
        case = _case_record(session, first_response.json()["id"])
        case.status = CaseStatus.CASE_PHASE_1_READY
        session.add_all([runtime, case])
        reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="goal_intake_integration_test",
        )
        session.commit()
        assert runtime.anes_a_goal_pause_goal_cases == 1

    blocked_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="GOAL-INTAKE-0002",
            procedure_date="2026-03-19",
            surgical_specialty="General Surgery",
            procedure_name="Blocked at goal",
        ),
    )
    assert blocked_response.status_code == 409, blocked_response.text
    blocked = blocked_response.json()
    assert blocked["code"] == "anes_a_goal_reached"
    assert blocked["intake"]["reason"] == "goal_reached"
    assert blocked["intake"]["completed_case_count"] == 1
    assert blocked["intake"]["goal_case_count"] == 1
    assert blocked["intake"]["resume_allowed"] is False

    _login(client, username="admin", password="admin-password")
    with app.state.session_factory() as session:
        case = _case_record(session, first_response.json()["id"])
        case.status = CaseStatus.CASE_VOID
        session.add(case)
        session.commit()

    dropped_count_status = client.get("/api/admin/operations/anes-a-intake")
    assert dropped_count_status.status_code == 200, dropped_count_status.text
    assert dropped_count_status.json()["anes_a_intake"]["completed_case_count"] == 0
    assert dropped_count_status.json()["anes_a_intake"]["resume_allowed"] is False
    premature_resume = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": True,
            "reason": "Attempt resume before increasing the goal.",
        },
    )
    assert premature_resume.status_code == 409, premature_resume.text
    assert "goal is increased above the paused goal" in premature_resume.json()["detail"]

    with app.state.session_factory() as session:
        case = _case_record(session, first_response.json()["id"])
        case.status = CaseStatus.CASE_PHASE_1_READY
        session.add(case)
        session.commit()

    settings_response = client.get("/api/admin/operations/runtime-settings")
    assert settings_response.status_code == 200, settings_response.text
    raise_goal_response = client.patch(
        "/api/admin/operations/runtime-settings",
        json={
            "component_1_goal_cases": 2,
            "expected_updated_at": settings_response.json()["settings"]["updated_at"],
            "reason": "Raise the Anes-A accrual goal for intake test.",
        },
    )
    assert raise_goal_response.status_code == 200, raise_goal_response.text

    paused_response = client.get("/api/admin/operations/anes-a-intake")
    assert paused_response.status_code == 200, paused_response.text
    paused = paused_response.json()["anes_a_intake"]
    assert paused["is_open"] is False
    assert paused["reason"] == "awaiting_admin_resume"
    assert paused["completed_case_count"] == 1
    assert paused["goal_case_count"] == 2
    assert paused["goal_pause_goal_case_count"] == 1
    assert paused["resume_allowed"] is True

    resume_response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": True,
            "reason": "Resume after increasing the Anes-A accrual goal.",
        },
    )
    assert resume_response.status_code == 200, resume_response.text
    assert resume_response.json()["anes_a_intake"]["is_open"] is True
    assert resume_response.json()["anes_a_intake"]["reason"] == "open"

    _login(client, username="rater1", password="rater-password")
    admitted_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="GOAL-INTAKE-0002",
            procedure_date="2026-03-19",
            surgical_specialty="General Surgery",
            procedure_name="Admitted after explicit resume",
        ),
    )
    assert admitted_response.status_code == 201, admitted_response.text


def test_admin_anes_a_intake_control_updates_future_default_without_current_block(
    app_client,
) -> None:
    app, client, _settings = app_client
    with app.state.session_factory() as session:
        for block in session.exec(select(StudyBlock)).all():
            block.start_at = datetime(2000, 1, 1, tzinfo=UTC)
            block.end_at = datetime(2000, 1, 8, tzinfo=UTC)
            block.phase = BlockStatus.COMPLETE
            block.intake_enabled = False
            session.add(block)
        session.commit()

    _login(client, username="admin", password="admin-password")
    response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": False,
            "reason": "Pause future intake when no current block exists.",
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["intake_enabled"] is False
    assert payload["current_block"] is None
    assert payload["anes_a_intake"]["is_open"] is False
    assert payload["anes_a_intake"]["current_block"] is None
    assert payload["future_auto_created_blocks_intake_enabled"] is False

    with app.state.session_factory() as session:
        runtime = session.exec(select(RuntimeSettings)).one()
        assert runtime.future_auto_created_blocks_intake_enabled is False
        assert (
            session.exec(
                select(SystemEvent).where(
                    SystemEvent.event_type == SystemEventType.BLOCK_INTAKE_CLOSED
                )
            ).first()
            is None
        )
        runtime_event = session.exec(
            select(SystemEvent).where(
                SystemEvent.event_type == SystemEventType.RUNTIME_SETTINGS_UPDATED
            )
        ).one()
    assert runtime_event.payload_json["source"] == "study_wide_admin_action"


def test_admin_anes_a_intake_control_rejects_open_when_block_window_overlaps(
    app_client,
) -> None:
    _app, client, _settings = app_client
    disabled_start = datetime(2030, 6, 1, 0, 0, tzinfo=UTC)
    disabled_block_id = _create_block(
        client,
        block_id="unified-intake-disabled-current",
        start=disabled_start,
        end=datetime(2030, 6, 8, 0, 0, tzinfo=UTC),
        intake_enabled=False,
    )
    _create_block(
        client,
        block_id="unified-intake-overlapping-enabled",
        start=datetime(2030, 6, 4, 0, 0, tzinfo=UTC),
        end=datetime(2030, 6, 11, 0, 0, tzinfo=UTC),
        intake_enabled=True,
    )
    _login(client, username="admin", password="admin-password")
    pause_future_default_response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": False,
            "reason": "Keep auto-created blocks closed for overlap validation.",
        },
    )
    assert pause_future_default_response.status_code == 200, pause_future_default_response.text
    _anchor_clock_within_block(
        client,
        start=disabled_start,
        hours_after_start=12,
        reason="anchor_disabled_overlapping_intake_block",
    )

    _login(client, username="admin", password="admin-password")
    response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": True,
            "reason": "Try to open overlapping disabled block.",
        },
    )

    assert response.status_code == 409, response.text
    assert "may not overlap" in response.json()["detail"]
    with client.app.state.session_factory() as session:
        disabled_block = session.get(StudyBlock, disabled_block_id)
        assert disabled_block is not None
        assert disabled_block.intake_enabled is False


def test_admin_anes_a_intake_control_targets_disabled_current_context_block(
    app_client,
) -> None:
    app, client, _settings = app_client
    enabled_start = datetime(2030, 6, 1, 0, 0, tzinfo=UTC)
    _create_block(
        client,
        block_id="unified-intake-older-enabled",
        start=enabled_start,
        end=datetime(2030, 6, 8, 0, 0, tzinfo=UTC),
        intake_enabled=True,
    )
    disabled_start = datetime(2030, 6, 4, 0, 0, tzinfo=UTC)
    disabled_block_id = _create_block(
        client,
        block_id="unified-intake-disabled-current-later",
        start=disabled_start,
        end=datetime(2030, 6, 11, 0, 0, tzinfo=UTC),
        intake_enabled=False,
    )
    _set_study_clock_without_reconciliation(
        app,
        override_utc=disabled_start + timedelta(hours=12),
    )

    _login(client, username="admin", password="admin-password")
    response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": True,
            "reason": "Try to open later disabled current block.",
        },
    )

    assert response.status_code == 409, response.text
    assert "may not overlap" in response.json()["detail"]
    with app.state.session_factory() as session:
        disabled_block = session.get(StudyBlock, disabled_block_id)
        assert disabled_block is not None
        assert disabled_block.intake_enabled is False


def test_new_case_context_returns_conflict_for_intake_overlap(app_client) -> None:
    app, client, _settings = app_client
    overlap_start = datetime(2030, 7, 1, 0, 0, tzinfo=UTC)
    with app.state.session_factory() as session:
        session.connection().exec_driver_sql(
            "ALTER TABLE study_blocks "
            "DROP CONSTRAINT IF EXISTS ex_study_blocks_intake_enabled_no_overlap"
        )
        session.add(
            StudyBlock(
                block_id="dirty-context-intake-overlap-1",
                display_label="dirty-context-intake-overlap-1",
                start_at=overlap_start,
                end_at=datetime(2030, 7, 8, 0, 0, tzinfo=UTC),
                intake_enabled=True,
                phase=BlockStatus.PHASE_1_ACTIVE,
            )
        )
        session.add(
            StudyBlock(
                block_id="dirty-context-intake-overlap-2",
                display_label="dirty-context-intake-overlap-2",
                start_at=datetime(2030, 7, 3, 0, 0, tzinfo=UTC),
                end_at=datetime(2030, 7, 10, 0, 0, tzinfo=UTC),
                intake_enabled=True,
                phase=BlockStatus.PHASE_1_ACTIVE,
            )
        )
        session.commit()

    _set_study_clock_without_reconciliation(
        app,
        override_utc=overlap_start + timedelta(hours=72),
    )

    conflict_client = client.__class__(
        client.app,
        base_url=str(client.base_url),
        raise_server_exceptions=False,
    )
    try:
        _login(conflict_client, username="rater1", password="rater-password")
        response = conflict_client.get("/api/me/new-case-context")
        create_response = conflict_client.post(
            "/api/cases",
            json=_case_create_payload(
                **{
                    "patient_mrn": "DIRTY-INTAKE-OVERLAP-CASE",
                    "procedure_date": "2030-07-04",
                    "surgical_specialty": "General Surgery",
                    "procedure_name": "Dirty intake overlap case",
                }
            ),
        )
    finally:
        conflict_client.close()

    assert response.status_code == 409, response.text
    assert "may not overlap" in response.json()["detail"]
    assert create_response.status_code == 409, create_response.text
    assert "may not overlap" in create_response.json()["detail"]


def test_admin_blocks_create_closed_and_reject_deprecated_intake_request_field(
    app_client,
) -> None:
    app, client, _settings = app_client
    start_at = datetime(2030, 3, 20, 0, 0, tzinfo=UTC)
    end_at = datetime(2030, 3, 26, 0, 0, tzinfo=UTC)

    _login(client, username="admin", password="admin-password")
    block_request_schema = app.openapi()["components"]["schemas"]["BlockCreateOrUpdateRequest"]
    assert "intake_enabled" not in block_request_schema["properties"]

    omitted_response = client.post(
        "/api/admin/blocks",
        json={
            "block_id": "manual-closed-omitted",
            "display_label": "manual-closed-omitted",
            "start_at": start_at.isoformat().replace("+00:00", "Z"),
            "end_at": end_at.isoformat().replace("+00:00", "Z"),
            "close_grace_minutes": DEFAULT_BLOCK_CLOSE_GRACE_MINUTES,
        },
    )
    assert omitted_response.status_code == 201, omitted_response.text
    assert omitted_response.json()["intake_enabled"] is False

    deprecated_false_response = client.post(
        "/api/admin/blocks",
        json={
            "block_id": "manual-closed-false",
            "display_label": "manual-closed-false",
            "start_at": (start_at + timedelta(days=10)).isoformat().replace("+00:00", "Z"),
            "end_at": (end_at + timedelta(days=10)).isoformat().replace("+00:00", "Z"),
            "intake_enabled": False,
            "close_grace_minutes": DEFAULT_BLOCK_CLOSE_GRACE_MINUTES,
        },
    )
    assert deprecated_false_response.status_code == 422, deprecated_false_response.text

    deprecated_true_response = client.post(
        "/api/admin/blocks",
        json={
            "block_id": "manual-open-rejected",
            "display_label": "manual-open-rejected",
            "start_at": (start_at + timedelta(days=20)).isoformat().replace("+00:00", "Z"),
            "end_at": (end_at + timedelta(days=20)).isoformat().replace("+00:00", "Z"),
            "intake_enabled": True,
            "close_grace_minutes": DEFAULT_BLOCK_CLOSE_GRACE_MINUTES,
        },
    )
    assert deprecated_true_response.status_code == 422, deprecated_true_response.text


def test_admin_blocks_update_preserves_or_matches_intake_state(app_client) -> None:
    app, client, _settings = app_client
    start_at = datetime(2030, 4, 20, 0, 0, tzinfo=UTC)
    end_at = datetime(2030, 4, 27, 0, 0, tzinfo=UTC)
    block_uuid = _create_block(
        client,
        block_id="manual-update-open-existing",
        start=start_at,
        end=end_at,
        intake_enabled=True,
    )

    _login(client, username="admin", password="admin-password")
    omitted_response = client.post(
        "/api/admin/blocks",
        json={
            "block_id": "manual-update-open-existing",
            "display_label": "manual-update-open-existing edited",
            "start_at": start_at.isoformat().replace("+00:00", "Z"),
            "end_at": end_at.isoformat().replace("+00:00", "Z"),
            "close_grace_minutes": DEFAULT_BLOCK_CLOSE_GRACE_MINUTES,
        },
    )
    assert omitted_response.status_code == 201, omitted_response.text
    assert omitted_response.json()["intake_enabled"] is True

    deprecated_matching_response = client.post(
        "/api/admin/blocks",
        json={
            "block_id": "manual-update-open-existing",
            "display_label": "manual-update-open-existing edited again",
            "start_at": start_at.isoformat().replace("+00:00", "Z"),
            "end_at": end_at.isoformat().replace("+00:00", "Z"),
            "intake_enabled": True,
            "close_grace_minutes": DEFAULT_BLOCK_CLOSE_GRACE_MINUTES,
        },
    )
    assert deprecated_matching_response.status_code == 422, deprecated_matching_response.text

    deprecated_changed_response = client.post(
        "/api/admin/blocks",
        json={
            "block_id": "manual-update-open-existing",
            "display_label": "manual-update-open-existing edited again",
            "start_at": start_at.isoformat().replace("+00:00", "Z"),
            "end_at": end_at.isoformat().replace("+00:00", "Z"),
            "intake_enabled": False,
            "close_grace_minutes": DEFAULT_BLOCK_CLOSE_GRACE_MINUTES,
        },
    )
    assert deprecated_changed_response.status_code == 422, deprecated_changed_response.text

    with app.state.session_factory() as session:
        block = session.exec(select(StudyBlock).where(StudyBlock.id == block_uuid)).one()
        assert block.intake_enabled is True


def test_admin_blocks_reject_enabled_block_metadata_update_that_creates_overlap(
    app_client,
) -> None:
    _app, client, _settings = app_client
    first_start = datetime(2030, 4, 1, 0, 0, tzinfo=UTC)
    first_end = datetime(2030, 4, 8, 0, 0, tzinfo=UTC)
    second_start = datetime(2030, 4, 8, 0, 0, tzinfo=UTC)
    second_end = datetime(2030, 4, 15, 0, 0, tzinfo=UTC)

    _create_block(
        client,
        block_id="manual-update-overlap-existing-1",
        start=first_start,
        end=first_end,
        intake_enabled=True,
    )
    _create_block(
        client,
        block_id="manual-update-overlap-existing-2",
        start=second_start,
        end=second_end,
        intake_enabled=True,
    )

    _login(client, username="admin", password="admin-password")
    overlap_response = client.post(
        "/api/admin/blocks",
        json={
            "block_id": "manual-update-overlap-existing-2",
            "display_label": "manual-update-overlap-existing-2 edited",
            "start_at": (first_end - timedelta(days=1)).isoformat().replace("+00:00", "Z"),
            "end_at": second_end.isoformat().replace("+00:00", "Z"),
            "close_grace_minutes": DEFAULT_BLOCK_CLOSE_GRACE_MINUTES,
        },
    )

    assert overlap_response.status_code == 409, overlap_response.text
    assert "may not overlap" in overlap_response.json()["detail"]


def test_admin_blocks_reject_duplicate_windows_on_different_blocks(app_client) -> None:
    _app, client, _settings = app_client
    start_at = datetime(2030, 3, 27, 0, 0, tzinfo=UTC)
    end_at = datetime(2030, 4, 3, 0, 0, tzinfo=UTC)

    _create_block(
        client,
        block_id="duplicate-window-1",
        start=start_at,
        end=end_at,
        intake_enabled=False,
    )

    _login(client, username="admin", password="admin-password")
    duplicate_response = client.post(
        "/api/admin/blocks",
        json={
            "block_id": "duplicate-window-2",
            "display_label": "duplicate-window-2",
            "start_at": start_at.isoformat().replace("+00:00", "Z"),
            "end_at": end_at.isoformat().replace("+00:00", "Z"),
            "close_grace_minutes": DEFAULT_BLOCK_CLOSE_GRACE_MINUTES,
        },
    )

    assert duplicate_response.status_code == 400, duplicate_response.text
    assert "already uses this start_at/end_at window" in duplicate_response.json()["detail"]


def test_rollover_gap_block_disables_new_intake_after_phase_1_close(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 17, 0, 0, tzinfo=UTC)
    block_1_id = _create_block(
        client,
        block_id="intake-gap-rollover-1",
        start=block_start,
        end=datetime(2030, 3, 23, 23, 59, tzinfo=UTC),
        intake_enabled=True,
    )
    _login(client, username="admin", password="admin-password")
    pause_auto_created_intake_response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": False,
            "reason": "Pause future intake before moving the study clock.",
        },
    )
    assert pause_auto_created_intake_response.status_code == 200, (
        pause_auto_created_intake_response.text
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        hours_after_start=6,
        reason="intake_gap_rollover_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "INTAKE-GAP-0001",
                "procedure_date": "2030-03-18",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Gap rollover case",
            }
        ),
    )
    assert create_response.status_code == 201, create_response.text
    first_case_id = create_response.json()["id"]

    _login(client, username="admin", password="admin-password")
    pause_future_default_response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": False,
            "reason": "Pause future intake before closing Phase 1 block.",
        },
    )
    assert pause_future_default_response.status_code == 200, pause_future_default_response.text

    with app.state.session_factory() as session:
        original_block = session.get(StudyBlock, block_1_id)
        assert original_block is not None
        close_time = original_block.end_at + timedelta(minutes=61)

    _set_study_clock_as_admin(
        client,
        override_utc=close_time,
        reason="close_phase_1_block_into_gap",
    )

    with app.state.session_factory() as session:
        case = _case_record(session, first_case_id)
        assert case.block_id is not None
        assert case.block_id != block_1_id
        rollover_block = session.get(StudyBlock, case.block_id)
        assert rollover_block is not None
        assert rollover_block.intake_enabled is False

    _login(client, username="rater1", password="rater-password")
    blocked_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "INTAKE-GAP-0002",
                "procedure_date": "2030-03-24",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Gap blocked case",
            }
        ),
    )

    assert blocked_response.status_code == 409, blocked_response.text
    payload = blocked_response.json()
    assert payload["code"] == "anes_a_intake_closed"
    assert payload["intake"]["is_open"] is False
    assert payload["intake"]["current_block"]["intake_enabled"] is False


def test_admin_can_reopen_gap_rollover_block_and_restore_new_intake(app_client) -> None:
    app, client, _settings = app_client
    block_start = datetime(2030, 3, 17, 0, 0, tzinfo=UTC)
    block_1_id = _create_block(
        client,
        block_id="intake-gap-reopen-1",
        start=block_start,
        end=datetime(2030, 3, 23, 23, 59, tzinfo=UTC),
        intake_enabled=True,
    )
    _login(client, username="admin", password="admin-password")
    pause_auto_created_intake_response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": False,
            "reason": "Pause future intake before moving the study clock.",
        },
    )
    assert pause_auto_created_intake_response.status_code == 200, (
        pause_auto_created_intake_response.text
    )
    _anchor_clock_within_block(
        client,
        start=block_start,
        hours_after_start=6,
        reason="intake_gap_reopen_anchor",
    )

    _login(client, username="rater1", password="rater-password")
    first_case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "INTAKE-REOPEN-0001",
                "procedure_date": "2030-03-18",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Gap reopen seed case",
            }
        ),
    )
    assert first_case_response.status_code == 201, first_case_response.text
    first_case_id = first_case_response.json()["id"]

    _login(client, username="admin", password="admin-password")
    pause_future_default_response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={
            "intake_enabled": False,
            "reason": "Pause future intake before closing Phase 1 block.",
        },
    )
    assert pause_future_default_response.status_code == 200, pause_future_default_response.text

    with app.state.session_factory() as session:
        original_block = session.get(StudyBlock, block_1_id)
        assert original_block is not None
        close_time = original_block.end_at + timedelta(minutes=61)

    _set_study_clock_as_admin(
        client,
        override_utc=close_time,
        reason="close_phase_1_block_into_gap_for_reopen",
    )

    with app.state.session_factory() as session:
        first_case = _case_record(session, first_case_id)
        assert first_case.block_id is not None
        rollover_block = session.get(StudyBlock, first_case.block_id)
        assert rollover_block is not None
        assert rollover_block.id != block_1_id
        assert rollover_block.intake_enabled is False
        rollover_block_id = rollover_block.id
        rollover_block_payload = {
            "block_id": rollover_block.block_id,
            "display_label": rollover_block.display_label,
            "start_at": rollover_block.start_at.isoformat().replace("+00:00", "Z"),
            "end_at": rollover_block.end_at.isoformat().replace("+00:00", "Z"),
            "intake_enabled": True,
            "close_grace_minutes": rollover_block.close_grace_minutes,
        }

    _login(client, username="rater1", password="rater-password")
    blocked_context = client.get("/api/me/new-case-context?client_timezone=America/Los_Angeles")
    assert blocked_context.status_code == 200, blocked_context.text
    assert blocked_context.json()["anes_a_intake"]["is_open"] is False

    blocked_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "INTAKE-REOPEN-0002",
                "procedure_date": "2030-03-24",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Gap blocked before reopen",
            }
        ),
    )
    assert blocked_response.status_code == 409, blocked_response.text

    _login(client, username="admin", password="admin-password")
    upsert_reopen_response = client.post("/api/admin/blocks", json=rollover_block_payload)
    assert upsert_reopen_response.status_code == 422, upsert_reopen_response.text

    retired_per_block_response = client.patch(
        f"/api/admin/blocks/{rollover_block_id}/intake-status",
        json={"intake_enabled": True, "reason": "Old per-block intake write is retired."},
    )
    assert retired_per_block_response.status_code in {404, 405}, retired_per_block_response.text

    reopen_response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={"intake_enabled": True, "reason": "Reopen Anes-A intake for this rollover block."},
    )
    assert reopen_response.status_code == 200, reopen_response.text
    assert reopen_response.json()["intake_enabled"] is True
    assert reopen_response.json()["current_block"]["id"] == str(rollover_block_id)

    intake_history_response = client.get(f"/api/admin/blocks/{rollover_block_id}/intake-history")
    assert intake_history_response.status_code == 200, intake_history_response.text
    intake_history_payload = intake_history_response.json()
    assert intake_history_payload["block"]["id"] == str(rollover_block_id)
    recent_sources = {item["source"] for item in intake_history_payload["items"][:2]}
    assert recent_sources == {"study_wide_admin_action", "auto_created_default"}
    reopen_history_item = next(
        item
        for item in intake_history_payload["items"]
        if item["source"] == "study_wide_admin_action"
    )
    assert reopen_history_item["reason"] == "Reopen Anes-A intake for this rollover block."

    blank_reason_response = client.patch(
        "/api/admin/operations/anes-a-intake",
        json={"intake_enabled": False, "reason": "   "},
    )
    assert blank_reason_response.status_code == 422, blank_reason_response.text

    _login(client, username="rater1", password="rater-password")
    reopened_context = client.get("/api/me/new-case-context?client_timezone=America/Los_Angeles")
    assert reopened_context.status_code == 200, reopened_context.text
    reopened_payload = reopened_context.json()["anes_a_intake"]
    assert reopened_payload["is_open"] is True
    assert reopened_payload["current_block"]["intake_enabled"] is True

    reopened_case_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "INTAKE-REOPEN-0003",
                "procedure_date": "2030-03-24",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Gap reopened case",
            }
        ),
    )
    assert reopened_case_response.status_code == 201, reopened_case_response.text

    with app.state.session_factory() as session:
        reopened_case = _case_record(session, reopened_case_response.json()["id"])
        assert reopened_case.block_id == rollover_block_id
        reopen_event = session.exec(
            select(SystemEvent)
            .where(
                SystemEvent.event_type == SystemEventType.BLOCK_INTAKE_OPENED,
                SystemEvent.block_id == rollover_block_id,
            )
            .order_by(sql_attr(SystemEvent.occurred_at).desc())
        ).first()

    assert reopen_event is not None
    assert reopen_event.payload_json["reason"] == "Reopen Anes-A intake for this rollover block."


def test_new_case_context_reports_same_procedure_date_repeat_case_reminder(app_client) -> None:
    app, client, _settings = app_client
    creation_time = _get_effective_study_clock_utc(client) + timedelta(hours=1)

    _set_study_clock_as_admin(
        client,
        override_utc=creation_time,
        reason="test_repeat_anes_a_case_reminder_same_procedure_date",
    )
    _login(client, username="rater1", password="rater-password")

    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "REMINDER-0001",
                "procedure_date": "2026-03-20",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Reminder context case",
            }
        ),
    )
    assert create_response.status_code == 201, create_response.text
    case_id = create_response.json()["id"]

    with app.state.session_factory() as session:
        stored_index_accrued_at = _case_record(session, case_id).index_accrued_at

    no_procedure_date_context = client.get(
        "/api/me/new-case-context?client_timezone=America/Los_Angeles"
    )
    assert no_procedure_date_context.status_code == 200, no_procedure_date_context.text
    assert no_procedure_date_context.json()["show_repeat_anes_a_case_reminder"] is False

    same_procedure_date_context = client.get(
        "/api/me/new-case-context?client_timezone=America/Los_Angeles&procedure_date=2026-03-20"
    )
    assert same_procedure_date_context.status_code == 200, same_procedure_date_context.text
    same_procedure_date_payload = same_procedure_date_context.json()
    assert (
        datetime.fromisoformat(
            same_procedure_date_payload["last_anes_a_case_created_at"].replace("Z", "+00:00")
        )
        == stored_index_accrued_at
    )
    assert same_procedure_date_payload["last_anes_a_case_created_at_local_display"] is not None
    assert same_procedure_date_payload["show_repeat_anes_a_case_reminder"] is True

    _set_study_clock_as_admin(
        client,
        override_utc=creation_time + timedelta(hours=1),
        reason="test_repeat_anes_a_case_reminder_different_procedure_date",
    )
    _login(client, username="rater1", password="rater-password")

    different_procedure_date_context = client.get(
        "/api/me/new-case-context?client_timezone=America/Los_Angeles&procedure_date=2026-03-21"
    )
    assert different_procedure_date_context.status_code == 200, (
        different_procedure_date_context.text
    )
    different_procedure_date_payload = different_procedure_date_context.json()
    assert different_procedure_date_payload["last_anes_a_case_created_at"] is None
    assert different_procedure_date_payload["show_repeat_anes_a_case_reminder"] is False


def test_create_case_accepts_procedure_date_and_normalizes_in_study_timezone(
    app_client,
) -> None:
    app, client, settings = app_client
    assert settings.default_timezone == "America/Los_Angeles"
    _login(client, username="rater1", password="rater-password")

    response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "DATE-ONLY-0001",
                "procedure_date": "2026-03-17",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Date-only case",
            }
        ),
    )

    assert response.status_code == 201, response.text
    case_id = response.json()["id"]

    with app.state.session_factory() as session:
        stored_case = _case_record(session, case_id)

    assert stored_case.procedure_date == date(2026, 3, 17)


def test_create_case_requires_case_classification(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")
    payload = _case_create_payload(
        patient_mrn="CLASS-MISSING-0001",
        procedure_date="2026-03-17",
        surgical_specialty="General Surgery",
        procedure_name="Missing classification case",
    )
    payload.pop("case_classification")

    response = client.post("/api/cases", json=payload)

    assert response.status_code == 422, response.text
    _assert_no_case_creation_side_effects(app)


def test_create_case_rejects_invalid_case_classification(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="CLASS-INVALID-0001",
            procedure_date="2026-03-17",
            case_classification="emergency_add_on",
            surgical_specialty="General Surgery",
            procedure_name="Invalid classification case",
        ),
    )

    assert response.status_code == 422, response.text
    _assert_no_case_creation_side_effects(app)


def test_create_case_persists_case_classification_but_omits_response_field(
    app_client,
) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn="CLASS-VALID-0001",
            procedure_date="2026-03-17",
            case_classification="inpatient_urgent",
            surgical_specialty="General Surgery",
            procedure_name="Valid classification case",
        ),
    )

    assert response.status_code == 201, response.text
    payload = response.json()
    assert "case_classification" not in payload

    with app.state.session_factory() as session:
        stored_case = _case_record(session, payload["id"])
    assert stored_case.case_classification == "inpatient_urgent"


def test_create_case_rejects_duplicate_case_by_local_date_and_service(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    original_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "DUPL-0001",
                "patient_first_name": "Alex",
                "patient_last_name": "Patient",
                "procedure_date": "2026-03-17",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Original case",
            }
        ),
    )
    assert original_response.status_code == 201, original_response.text
    original_case = original_response.json()

    duplicate_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "rater_service": "inpatient_preop_service",
                "patient_mrn": "dupl-0001",
                "patient_first_name": "Different",
                "patient_last_name": "Name",
                "procedure_date": "2026-03-17",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Different documented procedure name",
            }
        ),
    )

    assert duplicate_response.status_code == 409, duplicate_response.text
    payload = duplicate_response.json()
    assert payload["code"] == "duplicate_case"
    assert payload["existing_case"]["id"] == original_case["id"]
    assert payload["existing_case"]["case_id"] == original_case["case_id"]
    assert payload["existing_case"]["rater_service"] == "OR"
    assert payload["existing_case"]["surgical_specialty"] == "General Surgery"
    assert payload["existing_case"]["can_open"] is True


def test_duplicate_case_conflict_hides_existing_case_link_for_unrelated_rater(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")
    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "DUPL-0002",
                "patient_first_name": "Avery",
                "patient_last_name": "Patient",
                "procedure_date": "2026-03-17",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Existing case",
            }
        ),
    )
    assert create_response.status_code == 201, create_response.text

    _login(client, username="rater2", password="rater2-password")
    duplicate_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "DUPL-0002",
                "patient_first_name": "Avery",
                "patient_last_name": "Patient",
                "procedure_date": "2026-03-17",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Attempted duplicate",
            }
        ),
    )

    assert duplicate_response.status_code == 409, duplicate_response.text
    assert duplicate_response.json()["existing_case"]["can_open"] is False


def test_create_case_allows_same_mrn_when_date_or_specialty_changes(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    base_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "DUPL-0003",
                "patient_first_name": "Taylor",
                "patient_last_name": "Patient",
                "procedure_date": "2026-03-17",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Base case",
            }
        ),
    )
    assert base_response.status_code == 201, base_response.text

    different_day_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "DUPL-0003",
                "patient_first_name": "Taylor",
                "patient_last_name": "Patient",
                "procedure_date": "2026-03-18",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Next-day case",
            }
        ),
    )
    assert different_day_response.status_code == 201, different_day_response.text

    different_specialty_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "DUPL-0003",
                "patient_first_name": "Taylor",
                "patient_last_name": "Patient",
                "procedure_date": "2026-03-17",
                "surgical_specialty": "Cardiothoracic & Vascular Surgery",
                "procedure_name": "Different specialty case",
            }
        ),
    )
    assert different_specialty_response.status_code == 201, different_specialty_response.text


def test_voided_case_does_not_block_duplicate_signature_reuse(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="rater1", password="rater-password")

    create_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "DUPL-VOID-0001",
                "patient_first_name": "Jordan",
                "patient_last_name": "Patient",
                "procedure_date": "2026-03-20",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Voided case",
            }
        ),
    )
    assert create_response.status_code == 201, create_response.text
    case_id = create_response.json()["id"]

    with app.state.session_factory() as session:
        case = _case_record(session, case_id)
        case.status = CaseStatus.CASE_VOID
        sync_case_identity_key(session, case=case)
        session.add(case)
        session.commit()

    replacement_response = client.post(
        "/api/cases",
        json=_case_create_payload(
            **{
                "patient_mrn": "DUPL-VOID-0001",
                "patient_first_name": "Jordan",
                "patient_last_name": "Patient",
                "procedure_date": "2026-03-20",
                "surgical_specialty": "General Surgery",
                "procedure_name": "Replacement case",
            }
        ),
    )
    assert replacement_response.status_code == 201, replacement_response.text
