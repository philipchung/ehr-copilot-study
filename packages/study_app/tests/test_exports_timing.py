from __future__ import annotations

import csv
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlmodel import select
from study_app.models import (
    Case,
    StudyBlock,
    StudyRole,
    Task,
    TaskEvent,
    TaskEventType,
    TaskFinal,
    TaskStatus,
    TaskStep,
    TaskTimerState,
    TaskTimingEvidenceContract,
    TaskTimingEvidenceIssue,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TaskWorkKind,
    User,
)
from study_app.services.exports import (
    _json_archive_artifact,
    _jsonl_archive_artifact,
    _study_component_4_timing_csv_artifact,
    _study_component_4_timing_rows_from_sources,
    _task_timing_summaries_csv_artifact,
)


def _json_datetime(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _client_timer_metadata(sequence: int, occurred_at: datetime) -> dict[str, object]:
    return {
        "activity_id": uuid4(),
        "client_event_id": f"timer-event-{sequence}",
        "client_id": "browser-client-1",
        "client_session_id": "timer-session-1",
        "client_sequence": sequence,
        "client_occurred_at": occurred_at,
        "client_sent_at": occurred_at + timedelta(milliseconds=250),
    }


def test_archive_exports_include_timing_audit_data_with_bounded_active_seconds(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        opened_at = datetime(2030, 4, 8, 12, 0, tzinfo=UTC)
        case = Case(
            created_at=opened_at,
            updated_at=opened_at,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-TIMING-AUDIT",
            patient_first_name="Timing",
            patient_last_name="Audit",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=opened_at,
            procedure_date=opened_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Timing audit export",
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_IN_PROGRESS,
        )
        session.add(task)
        session.flush()
        artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.B,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.ACTIVE,
            attribution_block_id=block.id,
            task_step=TaskStep.PLAN,
            timer_state=TaskTimerState.PAUSED,
            opened_at=opened_at,
            started_at=opened_at,
            raw_elapsed_seconds=10,
            system_active_seconds=8,
            adjusted_active_seconds=7,
            initial_plan_raw_elapsed_seconds=5,
            initial_plan_active_seconds=4,
            plan_completion_raw_elapsed_seconds=9,
            plan_completion_active_seconds=8,
            milestone_timings_json={
                "plan_completed": {
                    "occurred_at": _json_datetime(opened_at + timedelta(seconds=9)),
                    "raw_elapsed_seconds": 9,
                    "system_active_seconds": 8,
                }
            },
        )
        session.add(artifact)
        session.flush()
        task.current_work_artifact_id = artifact.id
        session.add(task)
        start_activity_id = UUID("00000000-0000-0000-0000-000000000101")
        pause_activity_id = UUID("00000000-0000-0000-0000-000000000102")
        session.add_all(
            [
                TaskTimingEvidenceIssue(
                    task_id=task.id,
                    task_work_artifact_id=artifact.id,
                    actor_user_id=rater.id,
                    command_id="degraded-command-1",
                    command_type="TASK_PLAN_COMPLETE",
                    timing_phase="task_plan",
                    reason="phase_interval_repaired",
                    diagnostic_counts_json={"invalid_event_count": 1},
                    diagnostics_json=[{"detail": "not exported"}],
                    created_at=opened_at + timedelta(seconds=10),
                ),
                TaskEvent(
                    task_id=task.id,
                    task_work_artifact_id=artifact.id,
                    event_type=TaskEventType.TASK_STARTED,
                    actor_user_id=rater.id,
                    activity_id=start_activity_id,
                    client_event_id="timer-start-0001",
                    client_id="browser-client-1",
                    client_session_id="timer-session-1",
                    client_sequence=1,
                    client_occurred_at=opened_at,
                    client_sent_at=opened_at + timedelta(milliseconds=250),
                    occurred_at=opened_at,
                    server_received_at=opened_at,
                    payload_json={
                        "raw_elapsed_seconds": 0,
                        "system_active_seconds": 0,
                        "metadata": {"reason": "manual_start"},
                    },
                ),
                TaskEvent(
                    task_id=task.id,
                    task_work_artifact_id=artifact.id,
                    event_type=TaskEventType.TASK_PAUSED,
                    actor_user_id=rater.id,
                    activity_id=pause_activity_id,
                    client_event_id="timer-pause-0002",
                    client_id="browser-client-1",
                    client_session_id="timer-session-1",
                    client_sequence=2,
                    client_sent_at=opened_at + timedelta(seconds=6, milliseconds=250),
                    occurred_at=opened_at + timedelta(seconds=6),
                    server_received_at=opened_at + timedelta(seconds=6),
                    payload_json={
                        "raw_elapsed_seconds": 4,
                        "system_active_seconds": 6,
                        "metadata": {"reason": "manual_pause"},
                    },
                ),
            ]
        )
        task_id = task.id
        artifact_id = artifact.id
        session.commit()

        archive_payload = json.loads(_json_archive_artifact(session).content.decode("utf-8"))
        jsonl_records = [
            json.loads(line)
            for line in _jsonl_archive_artifact(session).content.decode("utf-8").splitlines()
        ]

    summary = next(
        row for row in archive_payload["task_timing_summaries"] if row["task_uuid"] == str(task_id)
    )
    diagnostic = next(
        row
        for row in archive_payload["task_timing_diagnostics"]
        if row["task_uuid"] == str(task_id)
    )
    issue = next(
        row
        for row in archive_payload["task_timing_evidence_issues"]
        if row["task_uuid"] == str(task_id)
    )
    timer_events = [
        row for row in archive_payload["task_timer_events"] if row["task_uuid"] == str(task_id)
    ]
    artifact_row = next(
        row
        for row in archive_payload["task_work_artifacts"]
        if row["task_work_artifact_uuid"] == str(artifact_id)
    )

    assert summary["task_work_artifact_uuid"] == str(artifact_id)
    assert summary["raw_elapsed_seconds"] == 6
    assert summary["system_active_seconds"] == 6
    assert summary["persisted_raw_elapsed_seconds"] == 10
    assert summary["persisted_system_active_seconds"] == 8
    assert summary["timing_evidence_status"] == "degraded"
    assert (
        summary["timing_evidence_degradation_issue_id"] == issue["task_timing_evidence_issue_uuid"]
    )
    assert summary["timing_evidence_degradation_command_id"] == "degraded-command-1"
    assert summary["degraded_timing_issue_count"] == 1
    assert summary["degraded_timing_phases_json"] == ["task_plan"]
    assert summary["degraded_timing_issue_codes_json"] == ["phase_interval_repaired"]
    assert summary["task_plan_timing_degraded"] is True
    assert issue["phase"] == "task_plan"
    assert issue["issue_code"] == "phase_interval_repaired"
    assert issue["command_id"] == "degraded-command-1"
    assert issue["diagnostic_counts_json"] == {"invalid_event_count": 1}
    assert "diagnostics_json" not in issue
    assert "milestone_timings_json" not in summary
    assert summary["client_reported_milestone_timings_json"] == {
        "plan_completed": {
            "occurred_at": _json_datetime(opened_at + timedelta(seconds=9)),
            "raw_elapsed_seconds": 9,
            "system_active_seconds": 8,
        }
    }
    assert "milestone_timings_json" not in artifact_row
    assert (
        artifact_row["client_reported_milestone_timings_json"]
        == (summary["client_reported_milestone_timings_json"])
    )
    assert summary["system_active_seconds"] <= summary["raw_elapsed_seconds"]
    assert (
        summary["plan_completion_active_seconds"] <= summary["plan_completion_raw_elapsed_seconds"]
    )
    assert diagnostic["event_count"] == 2
    assert diagnostic["client_activity_id_count"] == 2
    assert diagnostic["client_event_id_count"] == 2
    assert diagnostic["client_timer_identity_count"] == 2
    assert diagnostic["client_timestamp_count"] == 1
    assert diagnostic["reconstructed_client_timestamp_count"] == 1
    assert diagnostic["recomputed_timing_source"] == "task_events"
    assert diagnostic["recomputed_system_active_seconds"] == 6
    assert diagnostic["client_reported_active_exceeded_raw"] is True
    assert (
        diagnostic["canonical_system_active_seconds"] <= diagnostic["canonical_raw_elapsed_seconds"]
    )
    assert summary["canonical_timing_source"] == "task_events"
    assert summary["raw_elapsed_seconds"] == 6
    assert summary["system_active_seconds"] == 6
    assert summary["client_reported_terminal_snapshot_source"] == (
        "task_work_artifact.milestone_timings_json"
    )
    assert summary["persisted_timing_source"] == "task_work_artifact"
    assert {event["activity_id"] for event in timer_events} == {
        str(start_activity_id),
        str(pause_activity_id),
    }
    assert {event["task_work_artifact_uuid"] for event in timer_events} == {str(artifact_id)}
    assert all(event["event_occurred_at"] for event in timer_events)
    assert all("server_occurred_at" not in event for event in timer_events)
    assert {event["event_occurred_at_source"] for event in timer_events} == {
        "client_occurred_at",
        "task_event.occurred_at",
    }
    assert all(event["server_received_at"] for event in timer_events)
    assert {event["client_event_id"] for event in timer_events} == {
        "timer-start-0001",
        "timer-pause-0002",
    }
    assert {event["client_id"] for event in timer_events} == {"browser-client-1"}
    assert {event["client_session_id"] for event in timer_events} == {"timer-session-1"}
    assert {event["client_sequence"] for event in timer_events} == {1, 2}
    assert any(event["client_occurred_at"] for event in timer_events)
    assert any(event["reconstructed_client_occurred_at"] for event in timer_events)
    assert all(
        event["system_active_seconds"] <= event["raw_elapsed_seconds"] for event in timer_events
    )
    assert any(record["record_type"] == "task_timing_summary" for record in jsonl_records)
    assert any(record["record_type"] == "task_timing_diagnostic" for record in jsonl_records)
    assert any(record["record_type"] == "task_timing_evidence_issue" for record in jsonl_records)
    assert any(record["record_type"] == "task_timer_event" for record in jsonl_records)


def test_task_timing_summary_exports_accepted_legacy_metadata(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        opened_at = datetime(2030, 4, 9, 12, 0, tzinfo=UTC)
        accepted_at = opened_at + timedelta(minutes=10)
        case = Case(
            created_at=opened_at,
            updated_at=opened_at,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-ACCEPTED-LEGACY-TIMING",
            patient_first_name="Accepted",
            patient_last_name="Legacy",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=opened_at,
            procedure_date=opened_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Accepted legacy timing export",
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.D,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_LOCKED,
        )
        session.add(task)
        session.flush()
        artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.D,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.LOCKED,
            attribution_block_id=block.id,
            task_step=TaskStep.EFFICIENCY_QUESTIONNAIRE,
            timer_state=TaskTimerState.PAUSED,
            timing_evidence_contract=(TaskTimingEvidenceContract.LEGACY_SERVER_START_ACCEPTED_V1),
            reason="legacy_server_start_accepted",
            legacy_timing_accepted_at=accepted_at,
            legacy_timing_accepted_by_user_id=None,
            legacy_timing_acceptance_source="migration",
            legacy_timing_acceptance_reason=(
                "legacy_server_start_accepted_by_compatibility_policy"
            ),
            opened_at=opened_at,
            started_at=opened_at,
            submitted_at=opened_at + timedelta(minutes=3),
            locked_at=opened_at + timedelta(minutes=3),
            plan_completion_raw_elapsed_seconds=180,
            plan_completion_active_seconds=120,
        )
        session.add(artifact)
        session.flush()
        task.current_work_artifact_id = artifact.id
        session.add(task)
        session.add_all(
            [
                TaskEvent(
                    task_id=task.id,
                    task_work_artifact_id=artifact.id,
                    event_type=TaskEventType.TASK_STARTED,
                    actor_user_id=rater.id,
                    occurred_at=opened_at,
                    server_received_at=opened_at,
                    payload_json={},
                ),
                TaskEvent(
                    task_id=task.id,
                    task_work_artifact_id=artifact.id,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    actor_user_id=rater.id,
                    occurred_at=opened_at + timedelta(minutes=3),
                    server_received_at=opened_at + timedelta(minutes=3),
                    payload_json={"phase": "task_plan"},
                ),
            ]
        )
        task_id = task.id
        session.commit()

        archive_payload = json.loads(_json_archive_artifact(session).content.decode("utf-8"))

    summary = next(
        row for row in archive_payload["task_timing_summaries"] if row["task_uuid"] == str(task_id)
    )
    assert summary["timing_evidence_contract"] == "legacy_server_start_accepted_v1"
    assert summary["timing_evidence_status"] == "satisfied"
    assert summary["timing_evidence_source"] == "legacy_server_start_accepted_v1"
    assert summary["has_client_authored_task_started"] is False
    assert summary["legacy_timing_accepted_at"] == _json_datetime(accepted_at)
    assert summary["legacy_timing_accepted_by_user_id"] is None
    assert summary["legacy_timing_acceptance_source"] == "migration"
    assert (
        summary["legacy_timing_acceptance_reason"]
        == "legacy_server_start_accepted_by_compatibility_policy"
    )


def test_task_timing_summaries_csv_exposes_component_4_timing(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        opened_at = datetime(2030, 4, 9, 13, 0, tzinfo=UTC)
        case = Case(
            created_at=opened_at,
            updated_at=opened_at,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-COMPONENT-4-TIMING-CSV",
            patient_first_name="Component",
            patient_last_name="Four",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=opened_at,
            procedure_date=opened_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Component 4 timing CSV export",
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.D,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_LOCKED,
        )
        session.add(task)
        session.flush()
        artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.D,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.LOCKED,
            attribution_block_id=block.id,
            task_step=TaskStep.EFFICIENCY_QUESTIONNAIRE,
            timer_state=TaskTimerState.PAUSED,
            opened_at=opened_at,
            started_at=opened_at,
            questionnaire_started_at=opened_at + timedelta(minutes=4),
            submitted_at=opened_at + timedelta(minutes=6),
            locked_at=opened_at + timedelta(minutes=6),
            self_reported_inactive_seconds=5,
        )
        session.add(artifact)
        session.flush()
        task.current_work_artifact_id = artifact.id
        session.add(task)
        session.add_all(
            [
                TaskEvent(
                    task_id=task.id,
                    task_work_artifact_id=artifact.id,
                    event_type=TaskEventType.TASK_STARTED,
                    actor_user_id=rater.id,
                    occurred_at=opened_at,
                    server_received_at=opened_at,
                    payload_json={"raw_elapsed_seconds": 0, "system_active_seconds": 0},
                ),
                TaskEvent(
                    task_id=task.id,
                    task_work_artifact_id=artifact.id,
                    event_type=TaskEventType.TASK_PAUSED,
                    actor_user_id=rater.id,
                    occurred_at=opened_at + timedelta(seconds=90),
                    server_received_at=opened_at + timedelta(seconds=90),
                    payload_json={"raw_elapsed_seconds": 120, "system_active_seconds": 90},
                ),
            ]
        )
        task_id = str(task.id)
        artifact_id = str(artifact.id)
        session.commit()

        rows = list(
            csv.DictReader(
                _task_timing_summaries_csv_artifact(session).content.decode("utf-8").splitlines()
            )
        )

    row = next(row for row in rows if row["task_uuid"] == task_id)
    assert row["role"] == "D"
    assert row["task_work_artifact_uuid"] == artifact_id
    assert row["canonical_timing_source"] == "task_events"
    assert row["raw_elapsed_seconds"] == "90"
    assert row["system_active_seconds"] == "30"
    assert row["adjusted_active_seconds"] == "25"
    assert row["questionnaire_started_at"] == _json_datetime(opened_at + timedelta(minutes=4))


def test_task_timing_summaries_csv_exposes_anes_a_correction_step_timing(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        opened_at = datetime(2030, 4, 9, 14, 0, tzinfo=UTC)
        case = Case(
            created_at=opened_at,
            updated_at=opened_at,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-ANES-A-CORRECTION-STEP-TIMING",
            patient_first_name="Correction",
            patient_last_name="StepTiming",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=opened_at,
            procedure_date=opened_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Anes-A correction step timing CSV export",
            subset_selected=True,
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.A,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_LOCKED,
        )
        session.add(task)
        session.flush()
        artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.A,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.LOCKED,
            work_kind=TaskWorkKind.RATER_CORRECTION,
            attribution_block_id=block.id,
            task_step=TaskStep.SUBMITTED,
            timer_state=TaskTimerState.PAUSED,
            opened_at=opened_at,
            started_at=opened_at,
            submitted_at=opened_at + timedelta(seconds=50),
            locked_at=opened_at + timedelta(seconds=50),
        )
        session.add(artifact)
        session.flush()
        task.current_work_artifact_id = artifact.id
        session.add(task)
        session.add_all(
            [
                TaskEvent(
                    task_id=task.id,
                    task_work_artifact_id=artifact.id,
                    event_type=TaskEventType.TASK_STARTED,
                    actor_user_id=rater.id,
                    occurred_at=opened_at,
                    server_received_at=opened_at,
                    payload_json={"metadata": {"timing_step_key": "manual_chart_review"}},
                    **_client_timer_metadata(1, opened_at),
                ),
                TaskEvent(
                    task_id=task.id,
                    task_work_artifact_id=artifact.id,
                    event_type=TaskEventType.TASK_HEARTBEAT,
                    actor_user_id=rater.id,
                    occurred_at=opened_at + timedelta(seconds=20),
                    server_received_at=opened_at + timedelta(seconds=20),
                    payload_json={
                        "metadata": {
                            "timing_step_key": "manual_chart_review",
                            "next_timing_step_key": "chat_ehr_chart_review",
                        }
                    },
                    **_client_timer_metadata(2, opened_at + timedelta(seconds=20)),
                ),
                TaskEvent(
                    task_id=task.id,
                    task_work_artifact_id=artifact.id,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    actor_user_id=rater.id,
                    occurred_at=opened_at + timedelta(seconds=50),
                    server_received_at=opened_at + timedelta(seconds=50),
                    payload_json={"phase": "initial_plan"},
                ),
            ]
        )
        task_id = str(task.id)
        artifact_id = str(artifact.id)
        session.commit()

        rows = list(
            csv.DictReader(
                _task_timing_summaries_csv_artifact(session).content.decode("utf-8").splitlines()
            )
        )

    row = next(row for row in rows if row["task_uuid"] == task_id)
    assert row["role"] == "A"
    assert row["task_work_artifact_uuid"] == artifact_id
    assert row["work_kind"] == "rater_correction"
    assert row["raw_elapsed_seconds"] == "50"
    assert row["system_active_seconds"] == "50"
    assert row["initial_plan_raw_elapsed_seconds"] == "50"
    assert row["step_timing_status"] == "satisfied"
    assert row["step_timing_missing_reason"] == ""
    assert row["step_manual_chart_review_raw_elapsed_seconds"] == "20"
    assert row["step_manual_chart_review_system_active_seconds"] == "20"
    assert row["step_chat_ehr_preop_raw_elapsed_seconds"] == "30"
    assert row["step_chat_ehr_preop_system_active_seconds"] == "30"
    assert row["step_unattributed_raw_elapsed_seconds"] == "0"
    assert row["step_unattributed_system_active_seconds"] == "0"


def test_study_component_4_timing_csv_rejects_legacy_anes_a_correction_step_timing(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        opened_at = datetime(2030, 4, 9, 15, 0, tzinfo=UTC)
        case = Case(
            created_at=opened_at,
            updated_at=opened_at,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-LEGACY-ANES-A-CORRECTION-STEP-TIMING",
            patient_first_name="Legacy",
            patient_last_name="CorrectionStep",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=opened_at,
            procedure_date=opened_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Legacy Anes-A correction step timing",
            subset_selected=True,
        )
        session.add(case)
        session.flush()
        a_task = Task(
            case_id=case.id,
            role=StudyRole.A,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_LOCKED,
        )
        d_task = Task(
            case_id=case.id,
            role=StudyRole.D,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_LOCKED,
        )
        session.add_all([a_task, d_task])
        session.flush()
        a_standard = TaskWorkArtifact(
            task_id=a_task.id,
            case_id=case.id,
            role=StudyRole.A,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.LOCKED,
            work_kind=TaskWorkKind.STANDARD,
            attribution_block_id=block.id,
            task_step=TaskStep.SUBMITTED,
            timer_state=TaskTimerState.PAUSED,
            opened_at=opened_at,
            started_at=opened_at,
            submitted_at=opened_at + timedelta(seconds=120),
            locked_at=opened_at + timedelta(seconds=120),
            final_version=1,
        )
        a_correction = TaskWorkArtifact(
            task_id=a_task.id,
            case_id=case.id,
            role=StudyRole.A,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.LOCKED,
            work_kind=TaskWorkKind.RATER_CORRECTION,
            attribution_block_id=block.id,
            task_step=TaskStep.SUBMITTED,
            timer_state=TaskTimerState.PAUSED,
            opened_at=opened_at + timedelta(minutes=5),
            started_at=opened_at + timedelta(minutes=5),
            submitted_at=opened_at + timedelta(minutes=5, seconds=20),
            locked_at=opened_at + timedelta(minutes=5, seconds=20),
            final_version=2,
        )
        d_artifact = TaskWorkArtifact(
            task_id=d_task.id,
            case_id=case.id,
            role=StudyRole.D,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.LOCKED,
            work_kind=TaskWorkKind.STANDARD,
            attribution_block_id=block.id,
            task_step=TaskStep.SUBMITTED,
            timer_state=TaskTimerState.PAUSED,
            opened_at=opened_at + timedelta(minutes=10),
            started_at=opened_at + timedelta(minutes=10),
            submitted_at=opened_at + timedelta(minutes=13),
            locked_at=opened_at + timedelta(minutes=13),
            final_version=1,
        )
        session.add_all([a_standard, a_correction, d_artifact])
        session.flush()
        a_task.current_work_artifact_id = a_correction.id
        d_task.current_work_artifact_id = d_artifact.id
        session.add_all([a_task, d_task])

        a_standard_started_at = opened_at
        a_standard_completed_at = opened_at + timedelta(seconds=120)
        a_correction_started_at = opened_at + timedelta(minutes=5)
        a_correction_completed_at = opened_at + timedelta(minutes=5, seconds=20)
        d_started_at = opened_at + timedelta(minutes=10)
        d_completed_at = opened_at + timedelta(minutes=13)
        session.add_all(
            [
                TaskEvent(
                    task_id=a_task.id,
                    task_work_artifact_id=a_standard.id,
                    event_type=TaskEventType.TASK_STARTED,
                    actor_user_id=rater.id,
                    occurred_at=a_standard_started_at,
                    server_received_at=a_standard_started_at,
                    payload_json={},
                    **_client_timer_metadata(1, a_standard_started_at),
                ),
                TaskEvent(
                    task_id=a_task.id,
                    task_work_artifact_id=a_standard.id,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    actor_user_id=rater.id,
                    occurred_at=a_standard_completed_at,
                    server_received_at=a_standard_completed_at,
                    payload_json={"phase": "initial_plan"},
                    **_client_timer_metadata(2, a_standard_completed_at),
                ),
                TaskEvent(
                    task_id=a_task.id,
                    task_work_artifact_id=a_correction.id,
                    event_type=TaskEventType.TASK_STARTED,
                    actor_user_id=rater.id,
                    occurred_at=a_correction_started_at,
                    server_received_at=a_correction_started_at,
                    payload_json={},
                    **_client_timer_metadata(3, a_correction_started_at),
                ),
                TaskEvent(
                    task_id=a_task.id,
                    task_work_artifact_id=a_correction.id,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    actor_user_id=rater.id,
                    occurred_at=a_correction_completed_at,
                    server_received_at=a_correction_completed_at,
                    payload_json={"phase": "initial_plan"},
                    **_client_timer_metadata(4, a_correction_completed_at),
                ),
                TaskEvent(
                    task_id=d_task.id,
                    task_work_artifact_id=d_artifact.id,
                    event_type=TaskEventType.TASK_STARTED,
                    actor_user_id=rater.id,
                    occurred_at=d_started_at,
                    server_received_at=d_started_at,
                    payload_json={},
                    **_client_timer_metadata(5, d_started_at),
                ),
                TaskEvent(
                    task_id=d_task.id,
                    task_work_artifact_id=d_artifact.id,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    actor_user_id=rater.id,
                    occurred_at=d_completed_at,
                    server_received_at=d_completed_at,
                    payload_json={"phase": "task_plan"},
                    **_client_timer_metadata(6, d_completed_at),
                ),
            ]
        )
        base_final = TaskFinal(
            task_id=a_task.id,
            task_work_artifact_id=a_standard.id,
            final_version=1,
            submitted_by_user_id=rater.id,
            submitted_at=a_standard_completed_at,
        )
        session.add(base_final)
        session.flush()
        session.add_all(
            [
                TaskFinal(
                    task_id=a_task.id,
                    task_work_artifact_id=a_correction.id,
                    final_version=2,
                    supersedes_final_id=base_final.id,
                    submitted_by_user_id=rater.id,
                    submitted_at=a_correction_completed_at,
                ),
                TaskFinal(
                    task_id=d_task.id,
                    task_work_artifact_id=d_artifact.id,
                    final_version=1,
                    submitted_by_user_id=rater.id,
                    submitted_at=d_completed_at,
                ),
            ]
        )
        case_uuid = str(case.id)
        session.commit()

        timing_summary_rows = list(
            csv.DictReader(
                _task_timing_summaries_csv_artifact(session).content.decode("utf-8").splitlines()
            )
        )
        component_rows = list(
            csv.DictReader(
                _study_component_4_timing_csv_artifact(session).content.decode("utf-8").splitlines()
            )
        )

    correction_summary = next(
        row for row in timing_summary_rows if row["task_work_artifact_uuid"] == str(a_correction.id)
    )
    component_row = next(row for row in component_rows if row["case_uuid"] == case_uuid)

    assert correction_summary["step_timing_status"] == "legacy_unattributed"
    assert (
        correction_summary["step_timing_missing_reason"]
        == "legacy_unattributed_anes_a_correction_step_timing"
    )
    assert correction_summary["step_unattributed_raw_elapsed_seconds"] == "20"
    assert correction_summary["step_unattributed_system_active_seconds"] == "20"
    assert component_row["analysis_ready"] == "False"
    assert "anes_a_correction_step_timing_unattributed" in component_row["missing_reason"]
    assert component_row["anes_a_actual_seconds_to_anesthetic_plan"] == "140"
    assert component_row["anes_a_correction_step_timing_status"] == "legacy_unattributed"


def test_study_component_4_timing_csv_pairs_anes_a_and_d_canonical_milestones(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        opened_at = datetime(2030, 4, 10, 13, 0, tzinfo=UTC)
        case = Case(
            created_at=opened_at,
            updated_at=opened_at,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-COMPONENT-4-PAIR",
            patient_first_name="Component",
            patient_last_name="Pair",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=opened_at,
            procedure_date=opened_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Component 4 paired export",
            subset_selected=True,
        )
        incomplete_case = Case(
            created_at=opened_at + timedelta(minutes=1),
            updated_at=opened_at + timedelta(minutes=1),
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-COMPONENT-4-INCOMPLETE",
            patient_first_name="Component",
            patient_last_name="Incomplete",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=opened_at,
            procedure_date=opened_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Component 4 incomplete export",
            subset_selected=True,
        )
        d_only_case = Case(
            created_at=opened_at + timedelta(minutes=2),
            updated_at=opened_at + timedelta(minutes=2),
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-COMPONENT-4-D-ONLY",
            patient_first_name="Component",
            patient_last_name="DOnly",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=opened_at,
            procedure_date=opened_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Component 4 D-only export",
            subset_selected=True,
        )
        session.add_all([case, incomplete_case, d_only_case])
        session.flush()

        task_artifacts: dict[StudyRole, tuple[Task, TaskWorkArtifact]] = {}
        for role, task_step in (
            (StudyRole.A, TaskStep.UTILITY_QUESTIONNAIRE),
            (StudyRole.D, TaskStep.EFFICIENCY_QUESTIONNAIRE),
        ):
            task = Task(
                case_id=case.id,
                role=role,
                assignee_user_id=rater.id,
                status=TaskStatus.TASK_LOCKED,
            )
            session.add(task)
            session.flush()
            artifact = TaskWorkArtifact(
                task_id=task.id,
                case_id=case.id,
                role=role,
                owner_user_id=rater.id,
                status=TaskWorkArtifactStatus.LOCKED,
                attribution_block_id=block.id,
                task_step=task_step,
                timer_state=TaskTimerState.PAUSED,
                opened_at=opened_at,
                started_at=opened_at,
                questionnaire_started_at=opened_at + timedelta(minutes=5),
                submitted_at=opened_at + timedelta(minutes=10),
                locked_at=opened_at + timedelta(minutes=10),
            )
            session.add(artifact)
            session.flush()
            task.current_work_artifact_id = artifact.id
            session.add(task)
            task_artifacts[role] = (task, artifact)

        incomplete_task = Task(
            case_id=incomplete_case.id,
            role=StudyRole.A,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_LOCKED,
        )
        session.add(incomplete_task)
        session.flush()
        incomplete_artifact = TaskWorkArtifact(
            task_id=incomplete_task.id,
            case_id=incomplete_case.id,
            role=StudyRole.A,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.LOCKED,
            attribution_block_id=block.id,
            task_step=TaskStep.UTILITY_QUESTIONNAIRE,
            timer_state=TaskTimerState.PAUSED,
            opened_at=opened_at,
            started_at=opened_at,
            submitted_at=opened_at + timedelta(minutes=2),
            locked_at=opened_at + timedelta(minutes=2),
        )
        session.add(incomplete_artifact)
        session.flush()
        incomplete_task.current_work_artifact_id = incomplete_artifact.id
        session.add(incomplete_task)

        d_only_task = Task(
            case_id=d_only_case.id,
            role=StudyRole.D,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_LOCKED,
        )
        session.add(d_only_task)
        session.flush()
        d_only_artifact = TaskWorkArtifact(
            task_id=d_only_task.id,
            case_id=d_only_case.id,
            role=StudyRole.D,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.LOCKED,
            attribution_block_id=block.id,
            task_step=TaskStep.EFFICIENCY_QUESTIONNAIRE,
            timer_state=TaskTimerState.PAUSED,
            opened_at=opened_at,
            started_at=opened_at,
            submitted_at=opened_at + timedelta(minutes=3),
            locked_at=opened_at + timedelta(minutes=3),
        )
        session.add(d_only_artifact)
        session.flush()
        d_only_task.current_work_artifact_id = d_only_artifact.id
        session.add(d_only_task)

        anes_a_task, anes_a_artifact = task_artifacts[StudyRole.A]
        anes_d_task, anes_d_artifact = task_artifacts[StudyRole.D]
        session.add_all(
            [
                TaskEvent(
                    task_id=anes_a_task.id,
                    task_work_artifact_id=anes_a_artifact.id,
                    event_type=TaskEventType.TASK_STARTED,
                    actor_user_id=rater.id,
                    **_client_timer_metadata(1, opened_at),
                    occurred_at=opened_at,
                    server_received_at=opened_at,
                    payload_json={},
                ),
                TaskEvent(
                    task_id=anes_a_task.id,
                    task_work_artifact_id=anes_a_artifact.id,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    actor_user_id=rater.id,
                    occurred_at=opened_at + timedelta(seconds=120),
                    server_received_at=opened_at + timedelta(seconds=120),
                    payload_json={"phase": "initial_plan"},
                ),
                TaskEvent(
                    task_id=anes_d_task.id,
                    task_work_artifact_id=anes_d_artifact.id,
                    event_type=TaskEventType.TASK_STARTED,
                    actor_user_id=rater.id,
                    **_client_timer_metadata(2, opened_at),
                    occurred_at=opened_at,
                    server_received_at=opened_at,
                    payload_json={},
                ),
                TaskEvent(
                    task_id=anes_d_task.id,
                    task_work_artifact_id=anes_d_artifact.id,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    actor_user_id=rater.id,
                    occurred_at=opened_at + timedelta(seconds=180),
                    server_received_at=opened_at + timedelta(seconds=180),
                    payload_json={"phase": "task_plan"},
                ),
                TaskEvent(
                    task_id=anes_d_task.id,
                    task_work_artifact_id=anes_d_artifact.id,
                    event_type=TaskEventType.QUESTIONNAIRE_STARTED,
                    actor_user_id=rater.id,
                    occurred_at=opened_at + timedelta(seconds=300),
                    server_received_at=opened_at + timedelta(seconds=300),
                    payload_json={},
                ),
                TaskEvent(
                    task_id=anes_d_task.id,
                    task_work_artifact_id=anes_d_artifact.id,
                    event_type=TaskEventType.TASK_LOCKED,
                    actor_user_id=rater.id,
                    occurred_at=opened_at + timedelta(seconds=600),
                    server_received_at=opened_at + timedelta(seconds=600),
                    payload_json={},
                ),
                TaskEvent(
                    task_id=d_only_task.id,
                    task_work_artifact_id=d_only_artifact.id,
                    event_type=TaskEventType.TASK_STARTED,
                    actor_user_id=rater.id,
                    **_client_timer_metadata(3, opened_at),
                    occurred_at=opened_at,
                    server_received_at=opened_at,
                    payload_json={},
                ),
                TaskEvent(
                    task_id=d_only_task.id,
                    task_work_artifact_id=d_only_artifact.id,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    actor_user_id=rater.id,
                    occurred_at=opened_at + timedelta(seconds=100),
                    server_received_at=opened_at + timedelta(seconds=100),
                    payload_json={"phase": "task_plan"},
                ),
            ]
        )
        paired_case_id = str(case.id)
        incomplete_case_id = str(incomplete_case.id)
        d_only_case_id = str(d_only_case.id)
        session.commit()

        rows = list(
            csv.DictReader(
                _study_component_4_timing_csv_artifact(session).content.decode("utf-8").splitlines()
            )
        )

    paired_row = next(row for row in rows if row["case_uuid"] == paired_case_id)
    assert paired_row["subset_selected"] == "True"
    assert paired_row["analysis_ready"] == "True"
    assert paired_row["missing_reason"] == ""
    assert paired_row["anes_a_actual_seconds_to_anesthetic_plan"] == "120"
    assert paired_row["anes_a_active_seconds_to_anesthetic_plan"] == "30"
    assert paired_row["anes_d_actual_seconds_to_anesthetic_plan"] == "180"
    assert paired_row["anes_d_active_seconds_to_anesthetic_plan"] == "30"
    assert paired_row["anes_d_minus_anes_a_actual_seconds"] == "60"
    assert paired_row["anes_d_minus_anes_a_active_seconds"] == "0"
    assert paired_row["canonical_timing_source"] == "task_events"

    assert not any(row["case_uuid"] == incomplete_case_id for row in rows)

    d_only_row = next(row for row in rows if row["case_uuid"] == d_only_case_id)
    assert d_only_row["analysis_ready"] == "False"
    assert "missing_anes_a_timing" in d_only_row["missing_reason"]
    assert "missing_anes_a_actual_seconds_to_anesthetic_plan" in d_only_row["missing_reason"]
    assert "missing_anes_d_timing" not in d_only_row["missing_reason"]


def test_study_component_4_timing_rows_add_submitted_correction_timing(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        case = Case(
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-COMPONENT-4-CORRECTION",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=datetime(2030, 4, 10, 13, 0, tzinfo=UTC),
            procedure_date=datetime(2030, 4, 10, tzinfo=UTC).date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Component 4 correction aggregation",
            subset_selected=True,
        )
        session.add(case)
        session.flush()
        a_task = Task(case_id=case.id, role=StudyRole.A, status=TaskStatus.TASK_LOCKED)
        d_task = Task(case_id=case.id, role=StudyRole.D, status=TaskStatus.TASK_LOCKED)
        session.add_all([a_task, d_task])
        session.flush()

        def summary(
            *,
            task: Task,
            role: StudyRole,
            artifact_uuid: str,
            work_kind: str,
            opened_at: str,
            initial_actual: int = 0,
            initial_active: int = 0,
            plan_actual: int = 0,
            plan_active: int = 0,
            step_timing_status: str = "not_applicable",
            step_timing_missing_reason: str | None = None,
            step_manual_actual: int = 0,
            step_manual_active: int = 0,
            step_chat_actual: int = 0,
            step_chat_active: int = 0,
        ) -> dict:
            return {
                "case_uuid": str(case.id),
                "case_id": "CASE-1",
                "case_display_name": "CASE-1",
                "task_uuid": str(task.id),
                "task_id": f"CASE-1-{role.value}",
                "workstream_id": f"CASE-1-{role.value}",
                "workflow_step_id": role.value,
                "role": role.value,
                "task_work_artifact_uuid": artifact_uuid,
                "artifact_status": "locked",
                "work_kind": work_kind,
                "opened_at": opened_at,
                "submitted_at": opened_at,
                "locked_at": opened_at,
                "timing_evidence_status": "satisfied",
                "timing_evidence_source": "task_events",
                "timing_evidence_contract": "strict",
                "timing_evidence_degradation_issue_id": None,
                "timing_evidence_degradation_command_id": None,
                "legacy_timing_accepted_at": None,
                "legacy_timing_accepted_by_user_id": None,
                "legacy_timing_acceptance_source": None,
                "legacy_timing_acceptance_reason": None,
                "initial_plan_timing_degraded": False,
                "task_plan_timing_degraded": False,
                "degraded_timing_issue_count": 0,
                "degraded_timing_phases_json": [],
                "degraded_timing_issue_codes_json": [],
                "initial_plan_raw_elapsed_seconds": initial_actual,
                "initial_plan_active_seconds": initial_active,
                "plan_completion_raw_elapsed_seconds": plan_actual,
                "plan_completion_active_seconds": plan_active,
                "step_timing_status": step_timing_status,
                "step_timing_missing_reason": step_timing_missing_reason,
                "step_manual_chart_review_raw_elapsed_seconds": step_manual_actual,
                "step_manual_chart_review_system_active_seconds": step_manual_active,
                "step_chat_ehr_preop_raw_elapsed_seconds": step_chat_actual,
                "step_chat_ehr_preop_system_active_seconds": step_chat_active,
                "step_updated_plan_raw_elapsed_seconds": 0,
                "step_updated_plan_system_active_seconds": 0,
                "step_utility_questionnaire_raw_elapsed_seconds": 0,
                "step_utility_questionnaire_system_active_seconds": 0,
                "step_unattributed_raw_elapsed_seconds": 0,
                "step_unattributed_system_active_seconds": 0,
                "raw_elapsed_seconds": initial_actual + plan_actual,
                "system_active_seconds": initial_active + plan_active,
                "adjusted_active_seconds": initial_active + plan_active,
            }

        rows = _study_component_4_timing_rows_from_sources(
            session,
            case_rows=[
                {
                    "case_uuid": str(case.id),
                    "case_id": "CASE-1",
                    "case_display_name": "CASE-1",
                }
            ],
            timing_summary_rows=[
                summary(
                    task=a_task,
                    role=StudyRole.A,
                    artifact_uuid=str(uuid4()),
                    work_kind="standard",
                    opened_at="2030-04-10T13:00:00Z",
                    initial_actual=120,
                    initial_active=30,
                ),
                summary(
                    task=a_task,
                    role=StudyRole.A,
                    artifact_uuid=str(uuid4()),
                    work_kind="rater_correction",
                    opened_at="2030-04-10T15:00:00Z",
                    initial_actual=20,
                    initial_active=10,
                    step_timing_status="satisfied",
                    step_manual_actual=8,
                    step_manual_active=4,
                    step_chat_actual=12,
                    step_chat_active=6,
                ),
                summary(
                    task=d_task,
                    role=StudyRole.D,
                    artifact_uuid=str(uuid4()),
                    work_kind="standard",
                    opened_at="2030-04-10T16:00:00Z",
                    plan_actual=180,
                    plan_active=30,
                ),
            ],
        )

    row = rows[0]
    assert row["analysis_ready"] is True
    assert row["anes_a_actual_seconds_to_anesthetic_plan"] == 140
    assert row["anes_a_active_seconds_to_anesthetic_plan"] == 40
    assert row["anes_a_correction_step_timing_status"] == "satisfied"
    assert row["anes_a_manual_chart_review_correction_raw_seconds"] == 8
    assert row["anes_a_manual_chart_review_correction_active_seconds"] == 4
    assert row["anes_a_chat_ehr_preop_correction_raw_seconds"] == 12
    assert row["anes_a_chat_ehr_preop_correction_active_seconds"] == 6
    assert row["anes_d_actual_seconds_to_anesthetic_plan"] == 180
    assert row["anes_d_minus_anes_a_actual_seconds"] == 40
    assert row["anes_d_minus_anes_a_active_seconds"] == -10


def test_study_component_4_timing_rows_reject_legacy_anes_a_correction_step_timing(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        case = Case(
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-COMPONENT-4-LEGACY-CORRECTION-STEP",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=datetime(2030, 4, 10, 13, 0, tzinfo=UTC),
            procedure_date=datetime(2030, 4, 10, tzinfo=UTC).date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Component 4 legacy correction step timing",
            subset_selected=True,
        )
        session.add(case)
        session.flush()
        a_task = Task(case_id=case.id, role=StudyRole.A, status=TaskStatus.TASK_LOCKED)
        d_task = Task(case_id=case.id, role=StudyRole.D, status=TaskStatus.TASK_LOCKED)
        session.add_all([a_task, d_task])
        session.flush()

        def summary(
            *,
            task: Task,
            role: StudyRole,
            work_kind: str,
            initial_actual: int = 0,
            initial_active: int = 0,
            plan_actual: int = 0,
            plan_active: int = 0,
            step_timing_status: str = "not_applicable",
            step_timing_missing_reason: str | None = None,
        ) -> dict:
            return {
                "case_uuid": str(case.id),
                "case_id": "CASE-1",
                "case_display_name": "CASE-1",
                "task_uuid": str(task.id),
                "task_id": f"CASE-1-{role.value}",
                "workstream_id": f"CASE-1-{role.value}",
                "workflow_step_id": role.value,
                "role": role.value,
                "task_work_artifact_uuid": str(uuid4()),
                "artifact_status": "locked",
                "work_kind": work_kind,
                "opened_at": "2030-04-10T13:00:00Z",
                "submitted_at": "2030-04-10T13:00:00Z",
                "locked_at": "2030-04-10T13:00:00Z",
                "timing_evidence_status": "satisfied",
                "timing_evidence_source": "task_events",
                "timing_evidence_contract": "strict",
                "timing_evidence_degradation_issue_id": None,
                "timing_evidence_degradation_command_id": None,
                "legacy_timing_accepted_at": None,
                "legacy_timing_accepted_by_user_id": None,
                "legacy_timing_acceptance_source": None,
                "legacy_timing_acceptance_reason": None,
                "initial_plan_timing_degraded": False,
                "task_plan_timing_degraded": False,
                "degraded_timing_issue_count": 0,
                "degraded_timing_phases_json": [],
                "degraded_timing_issue_codes_json": [],
                "initial_plan_raw_elapsed_seconds": initial_actual,
                "initial_plan_active_seconds": initial_active,
                "plan_completion_raw_elapsed_seconds": plan_actual,
                "plan_completion_active_seconds": plan_active,
                "step_timing_status": step_timing_status,
                "step_timing_missing_reason": step_timing_missing_reason,
                "step_manual_chart_review_raw_elapsed_seconds": 0,
                "step_manual_chart_review_system_active_seconds": 0,
                "step_chat_ehr_preop_raw_elapsed_seconds": 0,
                "step_chat_ehr_preop_system_active_seconds": 0,
                "step_updated_plan_raw_elapsed_seconds": 0,
                "step_updated_plan_system_active_seconds": 0,
                "step_utility_questionnaire_raw_elapsed_seconds": 0,
                "step_utility_questionnaire_system_active_seconds": 0,
                "step_unattributed_raw_elapsed_seconds": initial_actual,
                "step_unattributed_system_active_seconds": initial_active,
                "raw_elapsed_seconds": initial_actual + plan_actual,
                "system_active_seconds": initial_active + plan_active,
                "adjusted_active_seconds": initial_active + plan_active,
            }

        rows = _study_component_4_timing_rows_from_sources(
            session,
            case_rows=[
                {
                    "case_uuid": str(case.id),
                    "case_id": "CASE-1",
                    "case_display_name": "CASE-1",
                }
            ],
            timing_summary_rows=[
                summary(
                    task=a_task,
                    role=StudyRole.A,
                    work_kind="standard",
                    initial_actual=120,
                    initial_active=30,
                ),
                summary(
                    task=a_task,
                    role=StudyRole.A,
                    work_kind="rater_correction",
                    initial_actual=20,
                    initial_active=10,
                    step_timing_status="legacy_unattributed",
                    step_timing_missing_reason=(
                        "legacy_unattributed_anes_a_correction_step_timing"
                    ),
                ),
                summary(
                    task=d_task,
                    role=StudyRole.D,
                    work_kind="standard",
                    plan_actual=180,
                    plan_active=30,
                ),
            ],
        )

    row = rows[0]
    assert row["analysis_ready"] is False
    assert "anes_a_correction_step_timing_unattributed" in row["missing_reason"]
    assert row["anes_a_actual_seconds_to_anesthetic_plan"] == 140
    assert row["anes_a_correction_step_timing_status"] == "legacy_unattributed"


def test_study_component_4_timing_rows_use_canonical_final_chain(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        case = Case(
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-COMPONENT-4-CANONICAL-CHAIN",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=datetime(2030, 4, 10, 13, 0, tzinfo=UTC),
            procedure_date=datetime(2030, 4, 10, tzinfo=UTC).date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Component 4 canonical timing aggregation",
            subset_selected=True,
        )
        session.add(case)
        session.flush()
        a_task = Task(case_id=case.id, role=StudyRole.A, status=TaskStatus.TASK_LOCKED)
        d_task = Task(case_id=case.id, role=StudyRole.D, status=TaskStatus.TASK_LOCKED)
        session.add_all([a_task, d_task])
        session.flush()
        standard_artifact_id = uuid4()
        correction_artifact_id = uuid4()
        stray_artifact_id = uuid4()
        d_artifact_id = uuid4()
        for artifact_id, task, role in (
            (standard_artifact_id, a_task, StudyRole.A),
            (correction_artifact_id, a_task, StudyRole.A),
            (stray_artifact_id, a_task, StudyRole.A),
            (d_artifact_id, d_task, StudyRole.D),
        ):
            session.add(
                TaskWorkArtifact(
                    id=artifact_id,
                    task_id=task.id,
                    case_id=case.id,
                    role=role,
                    owner_user_id=rater.id,
                    status=TaskWorkArtifactStatus.LOCKED,
                    attribution_block_id=block.id,
                    task_step=TaskStep.SUBMITTED,
                    submitted_at=datetime(2030, 4, 10, 14, 0, tzinfo=UTC),
                    locked_at=datetime(2030, 4, 10, 14, 0, tzinfo=UTC),
                    final_version=1,
                )
            )
        session.flush()
        a_task.current_work_artifact_id = correction_artifact_id
        d_task.current_work_artifact_id = d_artifact_id
        base_final = TaskFinal(
            task_id=a_task.id,
            task_work_artifact_id=standard_artifact_id,
            final_version=1,
            submitted_by_user_id=rater.id,
            submitted_at=datetime(2030, 4, 10, 14, 0, tzinfo=UTC),
        )
        session.add(base_final)
        session.flush()
        session.add_all(
            [
                TaskFinal(
                    task_id=a_task.id,
                    task_work_artifact_id=correction_artifact_id,
                    final_version=2,
                    supersedes_final_id=base_final.id,
                    submitted_by_user_id=rater.id,
                    submitted_at=datetime(2030, 4, 10, 15, 0, tzinfo=UTC),
                ),
                TaskFinal(
                    task_id=d_task.id,
                    task_work_artifact_id=d_artifact_id,
                    final_version=1,
                    submitted_by_user_id=rater.id,
                    submitted_at=datetime(2030, 4, 10, 16, 0, tzinfo=UTC),
                ),
                a_task,
                d_task,
            ]
        )
        session.flush()

        def summary(
            *,
            task: Task,
            role: StudyRole,
            artifact_uuid,
            initial_actual: int = 0,
            initial_active: int = 0,
            plan_actual: int = 0,
            plan_active: int = 0,
        ) -> dict:
            return {
                "case_uuid": str(case.id),
                "case_id": "CASE-1",
                "case_display_name": "CASE-1",
                "task_uuid": str(task.id),
                "task_id": f"CASE-1-{role.value}",
                "workstream_id": f"CASE-1-{role.value}",
                "workflow_step_id": role.value,
                "role": role.value,
                "task_work_artifact_uuid": str(artifact_uuid),
                "artifact_status": "locked",
                "work_kind": "standard",
                "opened_at": "2030-04-10T13:00:00Z",
                "submitted_at": "2030-04-10T14:00:00Z",
                "locked_at": "2030-04-10T14:00:00Z",
                "timing_evidence_status": "satisfied",
                "timing_evidence_source": "task_events",
                "timing_evidence_contract": "strict",
                "timing_evidence_degradation_issue_id": None,
                "timing_evidence_degradation_command_id": None,
                "legacy_timing_accepted_at": None,
                "legacy_timing_accepted_by_user_id": None,
                "legacy_timing_acceptance_source": None,
                "legacy_timing_acceptance_reason": None,
                "initial_plan_timing_degraded": False,
                "task_plan_timing_degraded": False,
                "degraded_timing_issue_count": 0,
                "degraded_timing_phases_json": [],
                "degraded_timing_issue_codes_json": [],
                "initial_plan_raw_elapsed_seconds": initial_actual,
                "initial_plan_active_seconds": initial_active,
                "plan_completion_raw_elapsed_seconds": plan_actual,
                "plan_completion_active_seconds": plan_active,
                "raw_elapsed_seconds": initial_actual + plan_actual,
                "system_active_seconds": initial_active + plan_active,
                "adjusted_active_seconds": initial_active + plan_active,
            }

        rows = _study_component_4_timing_rows_from_sources(
            session,
            case_rows=[
                {
                    "case_uuid": str(case.id),
                    "case_id": "CASE-1",
                    "case_display_name": "CASE-1",
                }
            ],
            timing_summary_rows=[
                summary(
                    task=a_task,
                    role=StudyRole.A,
                    artifact_uuid=standard_artifact_id,
                    initial_actual=120,
                    initial_active=30,
                ),
                summary(
                    task=a_task,
                    role=StudyRole.A,
                    artifact_uuid=correction_artifact_id,
                    initial_actual=20,
                    initial_active=10,
                ),
                summary(
                    task=a_task,
                    role=StudyRole.A,
                    artifact_uuid=stray_artifact_id,
                    initial_actual=900,
                    initial_active=900,
                ),
                summary(
                    task=d_task,
                    role=StudyRole.D,
                    artifact_uuid=d_artifact_id,
                    plan_actual=180,
                    plan_active=30,
                ),
            ],
        )

    row = rows[0]
    assert row["analysis_ready"] is True
    assert row["anes_a_actual_seconds_to_anesthetic_plan"] == 140
    assert row["anes_a_active_seconds_to_anesthetic_plan"] == 40
    assert row["anes_d_minus_anes_a_actual_seconds"] == 40


def test_study_component_4_timing_rows_reject_phase_degraded_timing_evidence(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        opened_at = datetime(2030, 4, 12, 13, 0, tzinfo=UTC)
        case = Case(
            created_at=opened_at,
            updated_at=opened_at,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-COMPONENT-4-DEGRADED",
            patient_first_name="Component",
            patient_last_name="Degraded",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=opened_at,
            procedure_date=opened_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Component 4 degraded timing export",
        )
        session.add(case)
        session.flush()
        task_ids: dict[StudyRole, str] = {}
        for role in (StudyRole.A, StudyRole.D):
            task = Task(
                case_id=case.id,
                role=role,
                assignee_user_id=rater.id,
                status=TaskStatus.TASK_LOCKED,
            )
            session.add(task)
            session.flush()
            task_ids[role] = str(task.id)
        case_uuid = str(case.id)
        session.commit()

        base_summary_rows = [
            {
                "task_uuid": task_ids[StudyRole.A],
                "case_uuid": case_uuid,
                "task_id": "anes-a-initial-plan-1",
                "case_id": "case-component-4-degraded",
                "case_display_name": "C D | 2030-04-12 | General Surgery",
                "workstream_id": "case-component-4-degraded",
                "workflow_step_id": "anes-a-initial-plan-1",
                "role": "A",
                "task_work_artifact_uuid": str(uuid4()),
                "artifact_status": "locked",
                "submitted_at": _json_datetime(opened_at + timedelta(minutes=3)),
                "locked_at": _json_datetime(opened_at + timedelta(minutes=3)),
                "timing_evidence_contract": "strict",
                "timing_evidence_status": "satisfied",
                "timing_evidence_source": "strict",
                "degraded_timing_issue_count": 0,
                "degraded_timing_phases_json": [],
                "degraded_timing_issue_codes_json": [],
                "initial_plan_timing_degraded": False,
                "task_plan_timing_degraded": False,
                "initial_plan_raw_elapsed_seconds": 120,
                "initial_plan_active_seconds": 30,
                "plan_completion_raw_elapsed_seconds": 120,
                "plan_completion_active_seconds": 30,
            },
            {
                "task_uuid": task_ids[StudyRole.D],
                "case_uuid": case_uuid,
                "task_id": "anes-d-plan-1",
                "case_id": "case-component-4-degraded",
                "case_display_name": "C D | 2030-04-12 | General Surgery",
                "workstream_id": "case-component-4-degraded",
                "workflow_step_id": "anes-d-plan-1",
                "role": "D",
                "task_work_artifact_uuid": str(uuid4()),
                "artifact_status": "locked",
                "submitted_at": _json_datetime(opened_at + timedelta(minutes=5)),
                "locked_at": _json_datetime(opened_at + timedelta(minutes=5)),
                "timing_evidence_contract": "strict",
                "timing_evidence_status": "satisfied",
                "timing_evidence_source": "strict",
                "degraded_timing_issue_count": 0,
                "degraded_timing_phases_json": [],
                "degraded_timing_issue_codes_json": [],
                "initial_plan_timing_degraded": False,
                "task_plan_timing_degraded": False,
                "initial_plan_raw_elapsed_seconds": 180,
                "initial_plan_active_seconds": 40,
                "plan_completion_raw_elapsed_seconds": 180,
                "plan_completion_active_seconds": 40,
            },
        ]
        case_rows = [
            {
                "case_uuid": case_uuid,
                "case_id": "case-component-4-degraded",
                "case_display_name": "C D | 2030-04-12 | General Surgery",
            }
        ]

        anes_a_degraded_rows = [dict(row) for row in base_summary_rows]
        anes_a_degraded_rows[0].update(
            {
                "timing_evidence_status": "degraded",
                "timing_evidence_source": "degraded_issue",
                "degraded_timing_issue_count": 1,
                "degraded_timing_phases_json": ["initial_plan"],
                "degraded_timing_issue_codes_json": ["phase_interval_repaired"],
                "initial_plan_timing_degraded": True,
            }
        )
        anes_d_degraded_rows = [dict(row) for row in base_summary_rows]
        anes_d_degraded_rows[1].update(
            {
                "timing_evidence_status": "degraded",
                "timing_evidence_source": "degraded_issue",
                "degraded_timing_issue_count": 1,
                "degraded_timing_phases_json": ["task_plan"],
                "degraded_timing_issue_codes_json": ["phase_interval_repaired"],
                "task_plan_timing_degraded": True,
            }
        )

        anes_a_degraded = _study_component_4_timing_rows_from_sources(
            session,
            case_rows=case_rows,
            timing_summary_rows=anes_a_degraded_rows,
        )[0]
        anes_d_degraded = _study_component_4_timing_rows_from_sources(
            session,
            case_rows=case_rows,
            timing_summary_rows=anes_d_degraded_rows,
        )[0]

    assert anes_a_degraded["analysis_ready"] is False
    assert "degraded_anes_a_timing_evidence" in anes_a_degraded["missing_reason"]
    assert "degraded_anes_a_initial_plan_timing_evidence" in anes_a_degraded["missing_reason"]
    assert anes_a_degraded["anes_a_timing_evidence_status"] == "degraded"
    assert anes_a_degraded["anes_a_initial_plan_timing_degraded"] is True
    assert anes_a_degraded["anes_d_minus_anes_a_actual_seconds"] is None

    assert anes_d_degraded["analysis_ready"] is False
    assert "degraded_anes_d_timing_evidence" in anes_d_degraded["missing_reason"]
    assert "degraded_anes_d_task_plan_timing_evidence" in anes_d_degraded["missing_reason"]
    assert anes_d_degraded["anes_d_timing_evidence_status"] == "degraded"
    assert anes_d_degraded["anes_d_task_plan_timing_degraded"] is True
    assert anes_d_degraded["anes_d_minus_anes_a_actual_seconds"] is None


def test_study_component_4_timing_rows_label_accepted_legacy_as_analysis_ready(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        opened_at = datetime(2030, 4, 13, 13, 0, tzinfo=UTC)
        case = Case(
            created_at=opened_at,
            updated_at=opened_at,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-COMPONENT-4-ACCEPTED-LEGACY",
            patient_first_name="Component",
            patient_last_name="Accepted",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=opened_at,
            procedure_date=opened_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Component 4 accepted legacy timing export",
        )
        session.add(case)
        session.flush()
        task_ids: dict[StudyRole, str] = {}
        for role in (StudyRole.A, StudyRole.D):
            task = Task(
                case_id=case.id,
                role=role,
                assignee_user_id=rater.id,
                status=TaskStatus.TASK_LOCKED,
            )
            session.add(task)
            session.flush()
            task_ids[role] = str(task.id)
        case_uuid = str(case.id)
        session.commit()

        accepted_at = _json_datetime(opened_at + timedelta(minutes=7))
        accepted_source = "legacy_server_start_accepted_v1"
        summary_rows = [
            {
                "task_uuid": task_ids[StudyRole.A],
                "case_uuid": case_uuid,
                "task_id": "anes-a-initial-plan-accepted-legacy",
                "case_id": "case-component-4-accepted-legacy",
                "case_display_name": "C A | 2030-04-13 | General Surgery",
                "workstream_id": "case-component-4-accepted-legacy",
                "workflow_step_id": "anes-a-initial-plan-accepted-legacy",
                "role": "A",
                "task_work_artifact_uuid": str(uuid4()),
                "artifact_status": "locked",
                "submitted_at": _json_datetime(opened_at + timedelta(minutes=3)),
                "locked_at": _json_datetime(opened_at + timedelta(minutes=3)),
                "timing_evidence_contract": accepted_source,
                "timing_evidence_status": "satisfied",
                "timing_evidence_source": accepted_source,
                "has_client_authored_task_started": False,
                "legacy_timing_accepted_at": accepted_at,
                "legacy_timing_accepted_by_user_id": None,
                "legacy_timing_acceptance_source": "migration",
                "legacy_timing_acceptance_reason": (
                    "legacy_server_start_accepted_by_compatibility_policy"
                ),
                "degraded_timing_issue_count": 0,
                "degraded_timing_phases_json": [],
                "degraded_timing_issue_codes_json": [],
                "initial_plan_timing_degraded": False,
                "task_plan_timing_degraded": False,
                "initial_plan_raw_elapsed_seconds": 120,
                "initial_plan_active_seconds": 30,
                "plan_completion_raw_elapsed_seconds": 120,
                "plan_completion_active_seconds": 30,
            },
            {
                "task_uuid": task_ids[StudyRole.D],
                "case_uuid": case_uuid,
                "task_id": "anes-d-plan-strict",
                "case_id": "case-component-4-accepted-legacy",
                "case_display_name": "C A | 2030-04-13 | General Surgery",
                "workstream_id": "case-component-4-accepted-legacy",
                "workflow_step_id": "anes-d-plan-strict",
                "role": "D",
                "task_work_artifact_uuid": str(uuid4()),
                "artifact_status": "locked",
                "submitted_at": _json_datetime(opened_at + timedelta(minutes=5)),
                "locked_at": _json_datetime(opened_at + timedelta(minutes=5)),
                "timing_evidence_contract": "strict",
                "timing_evidence_status": "satisfied",
                "timing_evidence_source": "strict",
                "degraded_timing_issue_count": 0,
                "degraded_timing_phases_json": [],
                "degraded_timing_issue_codes_json": [],
                "initial_plan_timing_degraded": False,
                "task_plan_timing_degraded": False,
                "initial_plan_raw_elapsed_seconds": 180,
                "initial_plan_active_seconds": 40,
                "plan_completion_raw_elapsed_seconds": 180,
                "plan_completion_active_seconds": 40,
            },
        ]
        case_rows = [
            {
                "case_uuid": case_uuid,
                "case_id": "case-component-4-accepted-legacy",
                "case_display_name": "C A | 2030-04-13 | General Surgery",
            }
        ]

        row = _study_component_4_timing_rows_from_sources(
            session,
            case_rows=case_rows,
            timing_summary_rows=summary_rows,
        )[0]

    assert row["analysis_ready"] is True
    assert row["missing_reason"] == ""
    assert row["timing_data_quality"] == "legacy_server_start_accepted_v1"
    assert row["anes_a_timing_evidence_contract"] == "legacy_server_start_accepted_v1"
    assert row["anes_a_timing_evidence_source"] == "legacy_server_start_accepted_v1"
    assert row["anes_a_legacy_timing_accepted_at"] == accepted_at
    assert row["anes_a_legacy_timing_accepted_by_user_id"] is None
    assert row["anes_a_legacy_timing_acceptance_source"] == "migration"
    assert (
        row["anes_a_legacy_timing_acceptance_reason"]
        == "legacy_server_start_accepted_by_compatibility_policy"
    )
    assert row["anes_d_minus_anes_a_actual_seconds"] == 60
    assert row["anes_d_minus_anes_a_active_seconds"] == 10


def test_task_timing_export_replays_events_for_selected_artifact_only(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        anchor = datetime(2030, 4, 8, 12, 0, tzinfo=UTC)
        case = Case(
            created_at=anchor,
            updated_at=anchor,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-TWO-TIMER-ARTIFACTS",
            patient_first_name="Two",
            patient_last_name="Artifacts",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=anchor,
            procedure_date=anchor.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Two artifact timing export",
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_IN_PROGRESS,
        )
        session.add(task)
        session.flush()
        released_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.B,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.RELEASED,
            attribution_block_id=block.id,
            task_step=TaskStep.PLAN,
        )
        active_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.B,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.ACTIVE,
            attribution_block_id=block.id,
            task_step=TaskStep.PLAN,
        )
        session.add_all([released_artifact, active_artifact])
        session.flush()
        task.current_work_artifact_id = active_artifact.id
        session.add(task)
        session.add_all(
            [
                TaskEvent(
                    id=uuid4(),
                    task_id=task.id,
                    task_work_artifact_id=released_artifact.id,
                    event_type=TaskEventType.TASK_STARTED,
                    actor_user_id=rater.id,
                    occurred_at=anchor,
                    server_received_at=anchor,
                    payload_json={},
                ),
                TaskEvent(
                    id=uuid4(),
                    task_id=task.id,
                    task_work_artifact_id=released_artifact.id,
                    event_type=TaskEventType.TASK_PAUSED,
                    actor_user_id=rater.id,
                    occurred_at=anchor + timedelta(seconds=900),
                    server_received_at=anchor + timedelta(seconds=900),
                    payload_json={},
                ),
                TaskEvent(
                    id=uuid4(),
                    task_id=task.id,
                    task_work_artifact_id=active_artifact.id,
                    event_type=TaskEventType.TASK_STARTED,
                    actor_user_id=rater.id,
                    occurred_at=anchor + timedelta(hours=1),
                    server_received_at=anchor + timedelta(hours=1),
                    payload_json={},
                ),
                TaskEvent(
                    id=uuid4(),
                    task_id=task.id,
                    task_work_artifact_id=active_artifact.id,
                    event_type=TaskEventType.TASK_PAUSED,
                    actor_user_id=rater.id,
                    occurred_at=anchor + timedelta(hours=1, seconds=12),
                    server_received_at=anchor + timedelta(hours=1, seconds=12),
                    payload_json={},
                ),
            ]
        )
        task_id = task.id
        released_artifact_id = released_artifact.id
        active_artifact_id = active_artifact.id
        session.commit()

        archive_payload = json.loads(_json_archive_artifact(session).content.decode("utf-8"))

    summaries = {
        row["task_work_artifact_uuid"]: row
        for row in archive_payload["task_timing_summaries"]
        if row["task_uuid"] == str(task_id)
    }
    diagnostics = {
        row["task_work_artifact_uuid"]: row
        for row in archive_payload["task_timing_diagnostics"]
        if row["task_uuid"] == str(task_id) and row["diagnostic_kind"] == "artifact_timing"
    }

    assert set(summaries) >= {str(active_artifact_id), str(released_artifact_id)}
    assert summaries[str(active_artifact_id)]["raw_elapsed_seconds"] == 12
    assert summaries[str(released_artifact_id)]["raw_elapsed_seconds"] == 900
    assert diagnostics[str(active_artifact_id)]["event_count"] == 2
    assert diagnostics[str(active_artifact_id)]["reconstructed_raw_elapsed_seconds"] == 12
    assert diagnostics[str(released_artifact_id)]["event_count"] == 2
    assert diagnostics[str(released_artifact_id)]["reconstructed_raw_elapsed_seconds"] == 900


def test_archive_exports_diagnose_unscoped_timer_events(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        anchor = datetime(2030, 4, 9, 12, 0, tzinfo=UTC)
        case = Case(
            created_at=anchor,
            updated_at=anchor,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-UNSCOPED-TIMER",
            patient_first_name="Unscoped",
            patient_last_name="Timer",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=anchor,
            procedure_date=anchor.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Unscoped timing export",
        )
        session.add(case)
        session.flush()
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_IN_PROGRESS,
        )
        session.add(task)
        session.flush()
        artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.B,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.ACTIVE,
            attribution_block_id=block.id,
            task_step=TaskStep.PLAN,
        )
        session.add(artifact)
        session.flush()
        task.current_work_artifact_id = artifact.id
        session.add(task)
        unscoped_event_id = uuid4()
        session.add(
            TaskEvent(
                id=unscoped_event_id,
                task_id=task.id,
                task_work_artifact_id=None,
                event_type=TaskEventType.TASK_HEARTBEAT,
                actor_user_id=rater.id,
                occurred_at=anchor + timedelta(seconds=30),
                server_received_at=anchor + timedelta(seconds=30),
                payload_json={"raw_elapsed_seconds": 30, "system_active_seconds": 30},
            )
        )
        task_id = task.id
        artifact_id = artifact.id
        session.commit()

        archive_payload = json.loads(_json_archive_artifact(session).content.decode("utf-8"))

    summary = next(
        row
        for row in archive_payload["task_timing_summaries"]
        if row["task_uuid"] == str(task_id) and row["task_work_artifact_uuid"] == str(artifact_id)
    )
    timer_event = next(
        row
        for row in archive_payload["task_timer_events"]
        if row["task_timer_event_uuid"] == str(unscoped_event_id)
    )
    diagnostic = next(
        row
        for row in archive_payload["task_timing_diagnostics"]
        if row.get("task_timer_event_uuid") == str(unscoped_event_id)
    )

    assert summary["raw_elapsed_seconds"] == 0
    assert summary["system_active_seconds"] == 0
    assert timer_event["task_work_artifact_uuid"] is None
    assert timer_event["artifact_scope_status"] == "unscoped"
    assert diagnostic["diagnostic_kind"] == "unscoped_or_unknown_timing_event"
    assert diagnostic["artifact_scope_status"] == "unscoped"
    assert diagnostic["client_event_id_count"] == 0
    assert diagnostic["client_timer_identity_count"] == diagnostic["client_activity_id_count"]
