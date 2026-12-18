from __future__ import annotations

import csv
import json
import warnings
from datetime import UTC, datetime, timedelta

from sqlmodel import select
from study_app.constants import CHART_REVIEW_SECTIONS
from study_app.models import (
    AssignmentDecision,
    Case,
    CaseArtifact,
    StudyBlock,
    StudyRole,
    Task,
    TaskFinal,
    TaskStatus,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.schemas_shared import (
    DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD,
    DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD,
)
from study_app.services.exports import (
    _case_artifact_rows,
    _case_rows,
    _cases_csv_artifact,
    _json_archive_artifact,
    _utility_questionnaire_responses_csv_artifact,
)


def _json_datetime(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def test_case_artifact_rows_canonicalize_legacy_airway_labels(app_client) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater_one = session.exec(select(User).where(User.username == "rater1")).one()
        created_at = datetime(2030, 4, 5, 18, 0, tzinfo=UTC)
        case = Case(
            created_at=created_at,
            updated_at=created_at,
            anes_a_user_id=rater_one.id,
            rater_service="OR",
            patient_mrn="EXPORT-AIRWAY-LABEL-0001",
            patient_first_name="Legacy",
            patient_last_name="Export",
            index_accrued_at=created_at,
            procedure_date=created_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Export canonicalization case",
        )
        session.add(case)
        session.flush()

        manual_payload = DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD.model_dump()
        next(section for section in manual_payload["sections"] if section["key"] == "airway")[
            "label"
        ] = "Airway"
        chat_payload = DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD.model_dump()
        next(section for section in chat_payload["sections"] if section["key"] == "airway")[
            "label"
        ] = "Airway"
        artifact = CaseArtifact(
            case_id=case.id,
            manual_chart_review_json=manual_payload,
            chat_ehr_chart_review_structured_json={
                **chat_payload,
                "parsed_headers": [],
                "auto_parsed_sections": {},
                "missing_keys": [],
            },
            study_prompt_text="Prompt",
        )
        session.add(artifact)
        session.commit()

        rows = _case_artifact_rows(session)

    row = next(row for row in rows if row["case_uuid"] == str(case.id))
    assert (
        next(
            section
            for section in row["manual_chart_review_json"]["sections"]
            if section["key"] == "airway"
        )["label"]
        == "Airway & Lines"
    )
    assert (
        next(
            section
            for section in row["chat_ehr_chart_review_structured_json"]["sections"]
            if section["key"] == "airway"
        )["label"]
        == "Airway & Lines"
    )


def test_cases_csv_includes_ascii_display_names_assignments_and_completion_timestamps(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        users = {
            user.username: user
            for user in session.exec(select(User).where(User.username != "admin")).all()
        }
        rater_one = users["rater1"]
        rater_two = users["rater2"]
        block = session.exec(select(StudyBlock)).first()
        assert block is not None

        subset_created_at = datetime(2030, 4, 1, 12, 0, tzinfo=UTC)
        subset_chat_ehr_completed_at = datetime(2030, 4, 1, 18, 30, tzinfo=UTC)
        subset_a_questionnaire_completed_at = datetime(2030, 4, 1, 19, 0, tzinfo=UTC)
        subset_b_questionnaire_completed_at = datetime(2030, 4, 2, 15, 0, tzinfo=UTC)

        subset_case = Case(
            created_at=subset_created_at,
            updated_at=subset_a_questionnaire_completed_at,
            anes_a_user_id=rater_one.id,
            rater_service="OR",
            patient_mrn="CASE-SUBSET",
            patient_first_name="Taylor",
            patient_last_name="Chen",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=subset_created_at,
            procedure_date=datetime(2030, 4, 1, 17, 0, tzinfo=UTC).date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Subset Case",
            subset_selected=True,
        )
        session.add(subset_case)
        session.flush()
        subset_a_task = Task(
            case_id=subset_case.id,
            role=StudyRole.A,
            assignee_user_id=rater_one.id,
            status=TaskStatus.TASK_LOCKED,
        )
        subset_b_task = Task(
            case_id=subset_case.id,
            role=StudyRole.B,
            assignee_user_id=rater_two.id,
            status=TaskStatus.TASK_LOCKED,
        )
        subset_c_task = Task(
            case_id=subset_case.id,
            role=StudyRole.C,
            assignee_user_id=rater_one.id,
            status=TaskStatus.TASK_ASSIGNED,
        )
        subset_d_task = Task(
            case_id=subset_case.id,
            role=StudyRole.D,
            assignee_user_id=None,
            status=TaskStatus.TASK_NEEDS_REASSIGNMENT,
        )
        session.add_all([subset_a_task, subset_b_task, subset_c_task, subset_d_task])
        session.flush()
        subset_a_artifact = TaskWorkArtifact(
            task_id=subset_a_task.id,
            case_id=subset_case.id,
            role=StudyRole.A,
            owner_user_id=rater_one.id,
            status=TaskWorkArtifactStatus.LOCKED,
            attribution_block_id=block.id,
            chat_ehr_chart_review_completed_at=subset_chat_ehr_completed_at,
            updated_plan_completed_at=subset_a_questionnaire_completed_at,
            submitted_at=subset_a_questionnaire_completed_at,
            locked_at=subset_a_questionnaire_completed_at,
        )
        subset_b_artifact = TaskWorkArtifact(
            task_id=subset_b_task.id,
            case_id=subset_case.id,
            role=StudyRole.B,
            owner_user_id=rater_two.id,
            status=TaskWorkArtifactStatus.LOCKED,
            attribution_block_id=block.id,
            submitted_at=subset_b_questionnaire_completed_at,
            locked_at=subset_b_questionnaire_completed_at,
        )
        subset_c_artifact = TaskWorkArtifact(
            task_id=subset_c_task.id,
            case_id=subset_case.id,
            role=StudyRole.C,
            owner_user_id=rater_one.id,
            attribution_block_id=block.id,
        )
        session.add_all([subset_a_artifact, subset_b_artifact, subset_c_artifact])
        session.flush()
        subset_a_task.current_work_artifact_id = subset_a_artifact.id
        subset_b_task.current_work_artifact_id = subset_b_artifact.id
        subset_c_task.current_work_artifact_id = subset_c_artifact.id
        session.add_all([subset_a_task, subset_b_task, subset_c_task])
        session.add_all(
            [
                AssignmentDecision(
                    case_id=subset_case.id,
                    role=StudyRole.B,
                    assigned_user_id=rater_two.id,
                    task_id=subset_b_task.id,
                    task_work_artifact_id=subset_b_artifact.id,
                    assignment_block_id=block.id,
                ),
                AssignmentDecision(
                    case_id=subset_case.id,
                    role=StudyRole.C,
                    assigned_user_id=rater_one.id,
                    task_id=subset_c_task.id,
                    task_work_artifact_id=subset_c_artifact.id,
                    assignment_block_id=block.id,
                ),
            ]
        )

        non_subset_created_at = datetime(2030, 4, 3, 12, 0, tzinfo=UTC)
        non_subset_submitted_at = datetime(2030, 4, 3, 17, 45, tzinfo=UTC)
        non_subset_case = Case(
            created_at=non_subset_created_at,
            updated_at=non_subset_submitted_at,
            anes_a_user_id=rater_one.id,
            rater_service="OR",
            patient_mrn="CASE-NONSUBSET",
            patient_first_name="Olivia",
            patient_last_name="Brown",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=non_subset_created_at,
            procedure_date=datetime(2030, 4, 3, 16, 0, tzinfo=UTC).date(),
            case_classification="inpatient_urgent",
            surgical_specialty="Cardiothoracic & Vascular Surgery",
            procedure_name="Non Subset Case",
            subset_selected=False,
        )
        session.add(non_subset_case)
        session.flush()
        non_subset_a_task = Task(
            case_id=non_subset_case.id,
            role=StudyRole.A,
            assignee_user_id=rater_one.id,
            status=TaskStatus.TASK_LOCKED,
        )
        session.add(non_subset_a_task)
        session.flush()
        session.add(
            TaskWorkArtifact(
                task_id=non_subset_a_task.id,
                case_id=non_subset_case.id,
                role=StudyRole.A,
                owner_user_id=rater_one.id,
                status=TaskWorkArtifactStatus.LOCKED,
                attribution_block_id=block.id,
                chat_ehr_chart_review_completed_at=non_subset_submitted_at,
                submitted_at=non_subset_submitted_at,
                locked_at=non_subset_submitted_at,
            )
        )
        session.flush()
        non_subset_a_artifact = session.exec(
            select(TaskWorkArtifact).where(TaskWorkArtifact.task_id == non_subset_a_task.id)
        ).one()
        non_subset_a_task.current_work_artifact_id = non_subset_a_artifact.id
        session.add(non_subset_a_task)
        session.commit()

        cases_csv_rows = list(
            csv.DictReader(_cases_csv_artifact(session).content.decode("utf-8").splitlines())
        )
        case_export_rows = _case_rows(session)

    rows_by_mrn = {row["patient_mrn"]: row for row in cases_csv_rows}
    export_rows_by_mrn = {row["patient_mrn"]: row for row in case_export_rows}
    assert export_rows_by_mrn["CASE-SUBSET"]["case_classification"] == "outpatient_elective"
    assert export_rows_by_mrn["CASE-NONSUBSET"]["case_classification"] == "inpatient_urgent"

    assert rows_by_mrn["CASE-SUBSET"] == {
        "case_uuid": str(subset_case.id),
        "case_id": rows_by_mrn["CASE-SUBSET"]["case_id"],
        "case_display_name": "TC | 2030-04-01 | General Surgery",
        "anes_a_username": "rater1",
        "anes_b_username": "rater2",
        "anes_c_username": "rater1",
        "anes_d_username": "",
        "anes_a_task_status": "task_locked",
        "anes_b_task_status": "task_locked",
        "anes_c_task_status": "task_assigned",
        "anes_d_task_status": "task_needs_reassignment",
        "anes_a_case_created_at": _json_datetime(subset_created_at),
        "anes_a_manual_preop_chat_ehr_completed_at": _json_datetime(
            subset_a_questionnaire_completed_at
        ),
        "anes_a_questionnaire_completed_at": _json_datetime(subset_a_questionnaire_completed_at),
        "anes_b_questionnaire_completed_at": _json_datetime(subset_b_questionnaire_completed_at),
        "anes_c_questionnaire_completed_at": "",
        "anes_d_questionnaire_completed_at": "",
        "accrual_block_id": str(block.id),
        "assignment_block_id": str(block.id),
        "rater_service": "OR",
        "patient_mrn": "CASE-SUBSET",
        "index_accrued_at": _json_datetime(subset_created_at),
        "patient_age_years_at_accrual": "",
        "procedure_date": "2030-04-01",
        "case_classification": "outpatient_elective",
        "surgical_specialty": "General Surgery",
        "procedure_name": "Subset Case",
        "status": "case_phase_1_active",
        "subset_selected": "True",
    }
    assert rows_by_mrn["CASE-NONSUBSET"] == {
        "case_uuid": str(non_subset_case.id),
        "case_id": rows_by_mrn["CASE-NONSUBSET"]["case_id"],
        "case_display_name": "OB | 2030-04-03 | Cardiothoracic & Vascular Surgery",
        "anes_a_username": "rater1",
        "anes_b_username": "",
        "anes_c_username": "",
        "anes_d_username": "",
        "anes_a_task_status": "task_locked",
        "anes_b_task_status": "",
        "anes_c_task_status": "",
        "anes_d_task_status": "",
        "anes_a_case_created_at": _json_datetime(non_subset_created_at),
        "anes_a_manual_preop_chat_ehr_completed_at": _json_datetime(non_subset_submitted_at),
        "anes_a_questionnaire_completed_at": "",
        "anes_b_questionnaire_completed_at": "",
        "anes_c_questionnaire_completed_at": "",
        "anes_d_questionnaire_completed_at": "",
        "accrual_block_id": str(block.id),
        "assignment_block_id": str(block.id),
        "rater_service": "OR",
        "patient_mrn": "CASE-NONSUBSET",
        "index_accrued_at": _json_datetime(non_subset_created_at),
        "patient_age_years_at_accrual": "",
        "procedure_date": "2030-04-03",
        "case_classification": "inpatient_urgent",
        "surgical_specialty": "Cardiothoracic & Vascular Surgery",
        "procedure_name": "Non Subset Case",
        "status": "case_phase_1_active",
        "subset_selected": "False",
    }


def test_case_export_completion_timestamps_ignore_released_artifacts(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        released_owner = session.exec(select(User).where(User.username == "rater2")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        created_at = datetime(2030, 4, 6, 12, 0, tzinfo=UTC)
        stale_completed_at = datetime(2030, 4, 6, 18, 0, tzinfo=UTC)
        case = Case(
            created_at=created_at,
            updated_at=created_at,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-STALE-PROJECTION",
            patient_first_name="Stale",
            patient_last_name="Projection",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=created_at,
            procedure_date=created_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Stale projection export",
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
        active_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.A,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.ACTIVE,
            attribution_block_id=block.id,
        )
        released_artifact = TaskWorkArtifact(
            task_id=task.id,
            case_id=case.id,
            role=StudyRole.A,
            owner_user_id=released_owner.id,
            status=TaskWorkArtifactStatus.RELEASED,
            attribution_block_id=block.id,
            chat_ehr_chart_review_completed_at=stale_completed_at,
            updated_plan_completed_at=stale_completed_at,
            submitted_at=stale_completed_at,
            locked_at=stale_completed_at,
        )
        session.add_all([active_artifact, released_artifact])
        session.flush()
        task.current_work_artifact_id = active_artifact.id
        session.add(task)
        session.commit()

        row = next(row for row in _case_rows(session) if row["patient_mrn"] == case.patient_mrn)

    assert row["anes_a_manual_preop_chat_ehr_completed_at"] is None
    assert row["anes_a_questionnaire_completed_at"] is None


def test_case_export_rows_do_not_warn_when_case_enum_columns_are_loaded_as_strings(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        case = Case(
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-ENUM-WARN",
            patient_first_name="Enum",
            patient_last_name="Warn",
            procedure_date=datetime(2030, 4, 3, tzinfo=UTC).date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Enum warning regression",
        )
        session.add(case)
        session.commit()

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            row = next(row for row in _case_rows(session) if row["patient_mrn"] == "CASE-ENUM-WARN")

    assert row["rater_service"] == "OR"
    assert row["case_classification"] == "outpatient_elective"
    assert not [
        warning for warning in caught if "Pydantic serializer warnings" in str(warning.message)
    ]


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


def test_utility_questionnaire_csv_flattens_task_final_responses_for_roles_a_b_c_only(
    app_client,
) -> None:
    app, _client, _settings = app_client
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).first()
        assert block is not None
        submitted_at = datetime(2030, 4, 9, 12, 0, tzinfo=UTC)
        case = Case(
            created_at=submitted_at,
            updated_at=submitted_at,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-UTILITY-CSV",
            patient_first_name="Utility",
            patient_last_name="Csv",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=submitted_at,
            procedure_date=submitted_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Utility CSV export",
            subset_selected=True,
        )
        session.add(case)
        session.flush()
        non_subset_case = Case(
            created_at=submitted_at + timedelta(minutes=1),
            updated_at=submitted_at + timedelta(minutes=1),
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn="CASE-UTILITY-CSV-NON-SUBSET",
            patient_first_name="Utility",
            patient_last_name="NonSubset",
            block_id=block.id,
            accrual_block_id=block.id,
            index_accrued_at=submitted_at,
            procedure_date=submitted_at.date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Utility CSV non-subset export",
            subset_selected=False,
        )
        session.add(non_subset_case)
        session.flush()
        tasks_by_role: dict[StudyRole, Task] = {}
        artifacts_by_role: dict[StudyRole, TaskWorkArtifact] = {}
        for role in (StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D):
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
                task_step=(
                    TaskStep.EFFICIENCY_QUESTIONNAIRE
                    if role == StudyRole.D
                    else TaskStep.UTILITY_QUESTIONNAIRE
                ),
                submitted_at=submitted_at,
                locked_at=submitted_at,
            )
            session.add(artifact)
            session.flush()
            task.current_work_artifact_id = artifact.id
            session.add(task)
            tasks_by_role[role] = task
            artifacts_by_role[role] = artifact
        non_subset_task = Task(
            case_id=non_subset_case.id,
            role=StudyRole.A,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_LOCKED,
        )
        session.add(non_subset_task)
        session.flush()
        non_subset_artifact = TaskWorkArtifact(
            task_id=non_subset_task.id,
            case_id=non_subset_case.id,
            role=StudyRole.A,
            owner_user_id=rater.id,
            status=TaskWorkArtifactStatus.LOCKED,
            attribution_block_id=block.id,
            task_step=TaskStep.UTILITY_QUESTIONNAIRE,
            submitted_at=submitted_at,
            locked_at=submitted_at,
        )
        session.add(non_subset_artifact)
        session.flush()
        non_subset_task.current_work_artifact_id = non_subset_artifact.id
        session.add(non_subset_task)
        session.add_all(
            [
                TaskFinal(
                    task_id=tasks_by_role[StudyRole.A].id,
                    task_work_artifact_id=artifacts_by_role[StudyRole.A].id,
                    final_version=1,
                    submitted_by_user_id=rater.id,
                    plan_text="A final plan",
                    form_json={},
                    questionnaire_json=_utility_questionnaire_for_export_test(),
                    submitted_at=submitted_at,
                ),
                TaskFinal(
                    task_id=tasks_by_role[StudyRole.B].id,
                    task_work_artifact_id=artifacts_by_role[StudyRole.B].id,
                    final_version=1,
                    submitted_by_user_id=rater.id,
                    plan_text="B final plan",
                    form_json={},
                    questionnaire_json=_utility_questionnaire_for_export_test(),
                    submitted_at=submitted_at,
                ),
                TaskFinal(
                    task_id=tasks_by_role[StudyRole.C].id,
                    task_work_artifact_id=artifacts_by_role[StudyRole.C].id,
                    final_version=1,
                    submitted_by_user_id=rater.id,
                    plan_text="C final plan",
                    form_json={},
                    questionnaire_json=_utility_questionnaire_for_export_test(),
                    submitted_at=submitted_at,
                ),
                TaskFinal(
                    task_id=tasks_by_role[StudyRole.D].id,
                    task_work_artifact_id=artifacts_by_role[StudyRole.D].id,
                    final_version=1,
                    submitted_by_user_id=rater.id,
                    plan_text="D final plan",
                    form_json={},
                    questionnaire_json={"additional_manual_chart_review": False},
                    submitted_at=submitted_at,
                ),
                TaskFinal(
                    task_id=non_subset_task.id,
                    task_work_artifact_id=non_subset_artifact.id,
                    final_version=1,
                    submitted_by_user_id=rater.id,
                    plan_text="Non-subset A final plan",
                    form_json={},
                    questionnaire_json=_utility_questionnaire_for_export_test(),
                    submitted_at=submitted_at,
                ),
            ]
        )
        non_subset_case_id = str(non_subset_case.id)
        session.commit()

        rows = list(
            csv.DictReader(
                _utility_questionnaire_responses_csv_artifact(session)
                .content.decode("utf-8")
                .splitlines()
            )
        )
        archive_payload = json.loads(_json_archive_artifact(session).content.decode("utf-8"))

    assert {row["role"] for row in rows} == {"A", "B", "C"}
    row = next(row for row in rows if row["role"] == "B")
    non_subset_row = next(row for row in rows if row["case_uuid"] == non_subset_case_id)
    assert row["role"] == "B"
    assert row["subset_selected"] == "True"
    assert non_subset_row["role"] == "A"
    assert non_subset_row["subset_selected"] == "False"
    assert row["questionnaire_type"] == "utility_questionnaire"
    assert row["workflow_step"] == "utility_questionnaire"
    assert row["patient_info_rating"] == "Helpful"
    assert row["patient_info_harm_severity"] == "0"
    assert row["indication_operational_consequence"] == "2"
    assert row["recent_events_harm_severity"] == ""
    assert row["near_miss_operational_consequence"] == "0"
    assert row["clinical_impact_harm_severity"] == "1"
    assert row["patient_info_rationale"] == "Helpful patient context rationale"
    assert row["patient_info_comment"] == "Helpful patient context comment"
    assert row["indication_rating"] == "Harmful"
    assert row["indication_rationale"] == "Harmful indication rationale"
    assert row["indication_comment"] == "Harmful indication comment"
    assert row["recent_events_rating"] == "Not Helpful"
    assert row["recent_events_rationale"] == ""
    assert row["recent_events_comment"] == ""
    assert row["near_miss"] == "True"
    assert row["near_miss_rationale"] == "Near-miss rationale"
    assert row["changed_plan"] == "True"
    assert row["clinical_impact"] == "Changed Plan"
    assert row["clinical_impact_rationale"] == "Clinical impact rationale"
    assert {f"{section.key}_rating" for section in CHART_REVIEW_SECTIONS} <= set(row)
    assert "utility_questionnaire_responses" not in archive_payload
