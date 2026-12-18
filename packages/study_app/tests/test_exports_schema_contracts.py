from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlmodel import select
from study_app.constants import CHART_REVIEW_SECTIONS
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
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.services.exports import (
    _cases_parquet_artifact,
    _study_component_4_timing_parquet_artifact,
    _task_timing_summaries_parquet_artifact,
    _utility_questionnaire_responses_parquet_artifact,
)


def _utility_questionnaire_for_export_test() -> dict[str, object]:
    sections: list[dict[str, object]] = []
    for index, section in enumerate(CHART_REVIEW_SECTIONS):
        rating = "Not Helpful"
        rationale: dict[str, object] = {"value": "", "explicit_blank": True}
        section_payload: dict[str, object] = {
            "key": section.key,
            "rating": rating,
            "rationale": rationale,
        }
        if index == 0:
            section_payload["rating"] = "Helpful"
            section_payload.update(harm_severity=0, operational_consequence=1)
            section_payload["rationale"] = {
                "value": "Helpful patient context rationale",
                "explicit_blank": False,
            }
            section_payload["comment"] = {
                "value": "Helpful patient context comment",
                "explicit_blank": False,
            }
        elif index == 1:
            section_payload["rating"] = "Harmful"
            section_payload.update(harm_severity=3, operational_consequence=2)
            section_payload["rationale"] = {
                "value": "Harmful indication rationale",
                "explicit_blank": False,
            }
            section_payload["comment"] = "Harmful indication comment"
        sections.append(section_payload)
    return {
        "sections": sections,
        "near_miss": True,
        "near_miss_harm_severity": 2,
        "near_miss_operational_consequence": 0,
        "near_miss_rationale": {
            "value": "Near-miss rationale",
            "explicit_blank": False,
        },
        "clinical_impact": "Changed Plan",
        "clinical_impact_harm_severity": 1,
        "clinical_impact_operational_consequence": 2,
        "clinical_impact_rationale": {
            "value": "Clinical impact rationale",
            "explicit_blank": False,
        },
    }


def _client_timer_metadata(sequence: int, occurred_at: datetime) -> dict[str, object]:
    return {
        "activity_id": uuid4(),
        "client_event_id": f"parquet-timer-event-{sequence}",
        "client_id": "browser-client-1",
        "client_session_id": "timer-session-1",
        "client_sequence": sequence,
        "client_occurred_at": occurred_at,
        "client_sent_at": occurred_at + timedelta(milliseconds=250),
    }


def test_study_critical_parquet_exports_match_row_builder_contracts(app_client) -> None:
    pytest.importorskip("pyarrow")
    import pyarrow.parquet as pq

    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        created_at = datetime(2030, 4, 11, 13, 0, tzinfo=UTC)
        case = Case(
            created_at=created_at,
            updated_at=created_at,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-PARQUET-STUDY",
            patient_first_name="Parquet",
            patient_last_name="Study",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=created_at,
            procedure_date=created_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Parquet study exports",
            subset_selected=True,
        )
        session.add(case)
        session.flush()

        tasks_by_role: dict[StudyRole, Task] = {}
        artifacts_by_role: dict[StudyRole, TaskWorkArtifact] = {}
        for role, step in (
            (StudyRole.A, TaskStep.UTILITY_QUESTIONNAIRE),
            (StudyRole.B, TaskStep.UTILITY_QUESTIONNAIRE),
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
                task_step=step,
                timer_state=TaskTimerState.PAUSED,
                opened_at=created_at,
                started_at=created_at,
                submitted_at=created_at + timedelta(minutes=3),
                locked_at=created_at + timedelta(minutes=3),
            )
            session.add(artifact)
            session.flush()
            task.current_work_artifact_id = artifact.id
            session.add(task)
            tasks_by_role[role] = task
            artifacts_by_role[role] = artifact

        session.add_all(
            [
                TaskFinal(
                    task_id=tasks_by_role[StudyRole.B].id,
                    task_work_artifact_id=artifacts_by_role[StudyRole.B].id,
                    final_version=1,
                    submitted_by_user_id=rater.id,
                    plan_text="B final plan",
                    form_json={},
                    questionnaire_json=_utility_questionnaire_for_export_test(),
                    submitted_at=created_at + timedelta(minutes=3),
                ),
                TaskEvent(
                    task_id=tasks_by_role[StudyRole.A].id,
                    task_work_artifact_id=artifacts_by_role[StudyRole.A].id,
                    event_type=TaskEventType.TASK_STARTED,
                    actor_user_id=rater.id,
                    **_client_timer_metadata(1, created_at),
                    occurred_at=created_at,
                    server_received_at=created_at,
                    payload_json={},
                ),
                TaskEvent(
                    task_id=tasks_by_role[StudyRole.A].id,
                    task_work_artifact_id=artifacts_by_role[StudyRole.A].id,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    actor_user_id=rater.id,
                    occurred_at=created_at + timedelta(seconds=60),
                    server_received_at=created_at + timedelta(seconds=60),
                    payload_json={"phase": "initial_plan"},
                ),
                TaskEvent(
                    task_id=tasks_by_role[StudyRole.D].id,
                    task_work_artifact_id=artifacts_by_role[StudyRole.D].id,
                    event_type=TaskEventType.TASK_STARTED,
                    actor_user_id=rater.id,
                    **_client_timer_metadata(2, created_at),
                    occurred_at=created_at,
                    server_received_at=created_at,
                    payload_json={},
                ),
                TaskEvent(
                    task_id=tasks_by_role[StudyRole.D].id,
                    task_work_artifact_id=artifacts_by_role[StudyRole.D].id,
                    event_type=TaskEventType.PLAN_COMPLETED,
                    actor_user_id=rater.id,
                    occurred_at=created_at + timedelta(seconds=90),
                    server_received_at=created_at + timedelta(seconds=90),
                    payload_json={"phase": "task_plan"},
                ),
            ]
        )
        case_id = str(case.id)
        session.commit()

        parquet_artifacts = [
            _cases_parquet_artifact(session),
            _utility_questionnaire_responses_parquet_artifact(session),
            _task_timing_summaries_parquet_artifact(session),
            _study_component_4_timing_parquet_artifact(session),
        ]

    rows_by_export_type = {
        artifact.export_type: pq.read_table(io.BytesIO(artifact.content)).to_pylist()
        for artifact in parquet_artifacts
    }
    assert any(row["case_uuid"] == case_id for row in rows_by_export_type["cases_parquet"])
    assert any(
        row["case_uuid"] == case_id and row["role"] == "B"
        for row in rows_by_export_type["task_final_utility_questionnaire_responses_parquet"]
    )
    assert any(
        row["case_uuid"] == case_id and row["role"] == "D"
        for row in rows_by_export_type["task_timing_summaries_parquet"]
    )
    graded = next(
        row
        for row in rows_by_export_type["task_final_utility_questionnaire_responses_parquet"]
        if row["case_uuid"] == case_id and row["role"] == "B"
    )
    assert graded["patient_info_harm_severity"] == 0
    assert graded["recent_events_harm_severity"] is None
    assert graded["near_miss_operational_consequence"] == 0
    assert graded["clinical_impact_operational_consequence"] == 2
    component_4_row = next(
        row
        for row in rows_by_export_type["study_component_4_timing_parquet"]
        if row["case_uuid"] == case_id
    )
    assert component_4_row["analysis_ready"] is True
    assert component_4_row["anes_d_minus_anes_a_actual_seconds"] == 30


def test_empty_study_parquet_exports_preserve_declared_columns(app_client) -> None:
    pytest.importorskip("pyarrow")
    import pyarrow.parquet as pq

    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        artifacts = {
            artifact.export_type: artifact
            for artifact in (
                _cases_parquet_artifact(session),
                _utility_questionnaire_responses_parquet_artifact(session),
                _task_timing_summaries_parquet_artifact(session),
                _study_component_4_timing_parquet_artifact(session),
            )
        }

    import pyarrow as pa

    with app.state.session_factory() as session:
        for rows in ([], [{}]):
            artifact = _utility_questionnaire_responses_parquet_artifact(session, rows=rows)
            schema = pq.read_schema(io.BytesIO(artifact.content))
            grade_fields = [
                f for f in schema if f.name.endswith(("_harm_severity", "_operational_consequence"))
            ]
            assert len(grade_fields) == 2 * (len(CHART_REVIEW_SECTIONS) + 2)
            assert all(f.type == pa.int64() and f.nullable for f in grade_fields)

    schemas = {
        export_type: pq.read_table(io.BytesIO(artifact.content)).schema.names
        for export_type, artifact in artifacts.items()
    }
    assert "case_uuid" in schemas["cases_parquet"]
    assert "subset_selected" in schemas["cases_parquet"]
    assert "subset_selected" in schemas["task_final_utility_questionnaire_responses_parquet"]
    assert "patient_info_rating" in schemas["task_final_utility_questionnaire_responses_parquet"]
    for key in ["near_miss", "clinical_impact", *(s.key for s in CHART_REVIEW_SECTIONS)]:
        for grade in ("harm_severity", "operational_consequence"):
            assert f"{key}_{grade}" in schemas["task_final_utility_questionnaire_responses_parquet"]
    assert "initial_plan_raw_elapsed_seconds" in schemas["task_timing_summaries_parquet"]
    assert "degraded_timing_phases_json" in schemas["task_timing_summaries_parquet"]
    assert "legacy_timing_accepted_at" in schemas["task_timing_summaries_parquet"]
    assert "legacy_timing_acceptance_source" in schemas["task_timing_summaries_parquet"]
    assert "step_timing_status" in schemas["task_timing_summaries_parquet"]
    assert "step_chat_ehr_preop_system_active_seconds" in schemas["task_timing_summaries_parquet"]
    assert "anes_d_minus_anes_a_actual_seconds" in schemas["study_component_4_timing_parquet"]
    assert "anes_d_task_plan_timing_degraded" in schemas["study_component_4_timing_parquet"]
    assert "anes_a_legacy_timing_accepted_at" in schemas["study_component_4_timing_parquet"]
    assert "anes_d_legacy_timing_acceptance_source" in schemas["study_component_4_timing_parquet"]
    assert "anes_a_correction_step_timing_status" in schemas["study_component_4_timing_parquet"]
    assert (
        "anes_a_chat_ehr_preop_correction_active_seconds"
        in schemas["study_component_4_timing_parquet"]
    )
