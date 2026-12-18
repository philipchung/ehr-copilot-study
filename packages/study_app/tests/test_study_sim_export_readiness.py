from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any

from sqlmodel import select
from study_app.constants import CHART_REVIEW_SECTIONS
from study_app.models import (
    BackgroundJob,
    ExportRun,
    ExportRunPersistenceTarget,
    ExportRunStatus,
    JobStatus,
    StudyRole,
)
from study_app.services.exports import export_configured_archives
from study_app.services.runtime_settings import get_or_create_runtime_settings

from .study_sim_helpers import (
    PRIMARY_REVIEWERS_BY_ROLE,
    active_phase_1_block,
    advance_study_clock_as_admin,
    advance_to_block_close,
    anchor_clock_within_block,
    assert_case_has_no_open_assignment_concerns,
    assert_no_remaining_admin_action_tasks,
    complete_case_reviewers,
    create_and_complete_anes_a_case,
    login_study_sim_user,
    publish_assignments_for_case,
)

REQUIRED_EXPORT_FILENAMES = {
    "archive.json",
    "archive.jsonl",
    "cases.csv",
    "task-final-utility-questionnaire-responses.csv",
    "task-timing-summaries.csv",
    "study-component-4-timing.csv",
    "rater-role-case-counts-cumulative.csv",
    "rater-role-case-counts-weekly.csv",
    "rater-role-case-counts-by-block.csv",
}


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _csv_bool(value: str | None) -> bool:
    return (value or "").strip().lower() == "true"


def _csv_int(value: str | None) -> int:
    return int((value or "0").strip() or "0")


def _complete_fresh_simulated_trial(app: Any, client: Any) -> list[str]:
    initial_block = active_phase_1_block(app)
    anchor_clock_within_block(
        client,
        app,
        block_id=initial_block.id,
        reason="study_sim_export_anchor",
    )

    completed_case_ids: list[str] = []
    pending_review_case = None
    for block_number in range(1, 5):
        current_block = active_phase_1_block(app)
        sim_case = create_and_complete_anes_a_case(
            client,
            app,
            block_id=current_block.id,
            mrn=f"EXPORT-B{block_number}-001",
            procedure_name=f"Export validation block {block_number}",
        )
        completed_case_ids.append(sim_case.case_id)

        if pending_review_case is not None:
            complete_case_reviewers(
                client,
                app,
                case_id=pending_review_case.case_id,
                reviewers_by_role=PRIMARY_REVIEWERS_BY_ROLE,
            )
            assert_case_has_no_open_assignment_concerns(
                app,
                case_id=pending_review_case.case_id,
            )

        advance_to_block_close(
            client,
            app,
            block_id=current_block.id,
            reason=f"study_sim_export_close_block_{block_number}",
        )
        publish_assignments_for_case(
            client,
            app,
            block_id=current_block.id,
            case_id=sim_case.case_id,
            reviewers_by_role=PRIMARY_REVIEWERS_BY_ROLE,
        )
        pending_review_case = sim_case

    assert pending_review_case is not None
    complete_case_reviewers(
        client,
        app,
        case_id=pending_review_case.case_id,
        reviewers_by_role=PRIMARY_REVIEWERS_BY_ROLE,
    )
    assert_case_has_no_open_assignment_concerns(app, case_id=pending_review_case.case_id)
    advance_study_clock_as_admin(client, minutes=1, reason="study_sim_export_finalize")
    assert_no_remaining_admin_action_tasks(app)
    return completed_case_ids


def _assert_progress_ready_for_components(client: Any) -> None:
    login_study_sim_user(client, "admin")
    response = client.get("/api/admin/dashboard/progress")
    assert response.status_code == 200, response.text
    overview = response.json()

    component_completed = {
        row["key"]: row["completed_case_count"] for row in overview["study_component_progress"]
    }
    assert overview["anes_a_workflow_progress"]["completed_case_count"] >= 4
    assert component_completed["study_component_1"] >= 4
    assert component_completed["study_component_2"] >= 4
    assert component_completed["study_component_3"] >= 4
    assert component_completed["study_component_4"] >= 4


def _export_fresh_trial(app: Any, settings: Any) -> tuple[Path, Path, list[ExportRun]]:
    settings.secondary_export_dir = settings.exports_dir.parent / "secondary-exports"
    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.json_export_enabled = True
        runtime.jsonl_export_enabled = True
        runtime.csv_export_enabled = True
        runtime.parquet_export_enabled = False
        runtime.secondary_export_dir = str(settings.secondary_export_dir)
        job = BackgroundJob(
            job_type="manual_exports",
            status=JobStatus.SUCCEEDED,
            source="study_sim_export_readiness_test",
            payload_json={"source": "study_sim_export_readiness_test"},
        )
        session.add(job)
        session.flush()
        runs = export_configured_archives(
            session,
            settings=settings,
            runtime=runtime,
            background_job_id=job.id,
        )
        session.commit()

        primary_archive_run = next(
            run
            for run in runs
            if run.persistence_target == ExportRunPersistenceTarget.PRIMARY
            and run.artifact_path
            and Path(run.artifact_path).name == "archive.json"
        )
        mirror_archive_run = next(
            run
            for run in runs
            if run.persistence_target == ExportRunPersistenceTarget.MIRROR
            and run.artifact_path
            and Path(run.artifact_path).name == "archive.json"
        )
        return (
            Path(primary_archive_run.artifact_path).parent,
            Path(mirror_archive_run.artifact_path).parent,
            list(runs),
        )


def _assert_required_export_runs(runs: list[ExportRun]) -> None:
    required_by_target = {
        target: {
            Path(run.artifact_path).name: run
            for run in runs
            if run.persistence_target == target and run.artifact_path
        }
        for target in (
            ExportRunPersistenceTarget.PRIMARY,
            ExportRunPersistenceTarget.MIRROR,
        )
    }
    for target, runs_by_filename in required_by_target.items():
        missing = REQUIRED_EXPORT_FILENAMES - set(runs_by_filename)
        assert not missing, f"{target.value} export runs missing files: {sorted(missing)}"
        for filename in REQUIRED_EXPORT_FILENAMES:
            run = runs_by_filename[filename]
            assert run.status == ExportRunStatus.CREATED
            assert run.background_job_id is not None
            assert run.artifact_path
            assert run.size_bytes > 0
            assert run.content_hash


def _assert_export_directories(primary_dir: Path, mirror_dir: Path) -> None:
    for export_dir in (primary_dir, mirror_dir):
        assert export_dir.exists()
        missing = {
            filename
            for filename in REQUIRED_EXPORT_FILENAMES
            if not (export_dir / filename).exists()
        }
        assert not missing, f"{export_dir} missing files: {sorted(missing)}"


def _assert_utility_rows(export_dir: Path, completed_case_ids: list[str]) -> None:
    rows = _read_csv(export_dir / "task-final-utility-questionnaire-responses.csv")
    rows_by_role = Counter(row["role"] for row in rows)
    assert rows_by_role == {"A": 4, "B": 4, "C": 4}
    assert {row["case_id"] for row in rows} == set(completed_case_ids)
    assert not any(row["role"] == StudyRole.D.value for row in rows)

    for row in rows:
        assert _csv_bool(row["subset_selected"])
        assert row["questionnaire_type"] == "utility_questionnaire"
        assert row["near_miss"] == "False"
        assert row["clinical_impact"] == "Confirmed Plan"
        assert row["clinical_impact_rationale"] == "Confirmed the plan."
        assert row["changed_plan"] == "False"
        assert row["task_final_uuid"]
        assert row["task_work_artifact_uuid"]
        for section in CHART_REVIEW_SECTIONS:
            assert row[f"{section.key}_rating"] == "Helpful"
            assert row[f"{section.key}_rationale"] == (f"Helpful rationale for {section.key}")
            assert f"{section.key}_comment" in row


def _assert_case_rows(export_dir: Path, completed_case_ids: list[str]) -> None:
    rows = _read_csv(export_dir / "cases.csv")
    exported_cases = [row for row in rows if row["case_id"] in set(completed_case_ids)]
    assert len(exported_cases) == 4
    for row in exported_cases:
        assert _csv_bool(row["subset_selected"])
        assert row["anes_a_task_status"] == "task_locked"
        assert row["anes_b_task_status"] == "task_locked"
        assert row["anes_c_task_status"] == "task_locked"
        assert row["anes_d_task_status"] == "task_locked"
        assert row["anes_a_questionnaire_completed_at"]
        assert row["anes_b_questionnaire_completed_at"]
        assert row["anes_c_questionnaire_completed_at"]
        assert row["anes_d_questionnaire_completed_at"]


def _assert_timing_rows(export_dir: Path, completed_case_ids: list[str]) -> None:
    timing_rows = _read_csv(export_dir / "task-timing-summaries.csv")
    locked_rows = [
        row
        for row in timing_rows
        if row["case_id"] in set(completed_case_ids) and row["artifact_status"] == "submitted"
    ]
    locked_by_role = Counter(row["role"] for row in locked_rows)
    assert locked_by_role == {"A": 4, "B": 4, "C": 4, "D": 4}
    for row in locked_rows:
        raw_elapsed = _csv_int(row["raw_elapsed_seconds"])
        active = _csv_int(row["system_active_seconds"])
        assert raw_elapsed > 0
        assert 0 <= active <= raw_elapsed
        assert row["canonical_timing_source"] == "task_events"
        assert row["task_work_artifact_uuid"]
        if row["role"] == StudyRole.A.value:
            assert _csv_int(row["initial_plan_raw_elapsed_seconds"]) > 0
            assert _csv_int(row["initial_plan_active_seconds"]) > 0
        if row["role"] == StudyRole.D.value:
            assert _csv_int(row["plan_completion_raw_elapsed_seconds"]) > 0
            assert _csv_int(row["plan_completion_active_seconds"]) > 0


def _assert_component_4_rows(export_dir: Path, completed_case_ids: list[str]) -> None:
    rows = _read_csv(export_dir / "study-component-4-timing.csv")
    exported_rows = [row for row in rows if row["case_id"] in set(completed_case_ids)]
    assert len(exported_rows) == 4
    for row in exported_rows:
        assert _csv_bool(row["subset_selected"])
        assert _csv_bool(row["analysis_ready"])
        assert row["missing_reason"] == ""
        assert row["anes_a_task_uuid"]
        assert row["anes_a_task_work_artifact_uuid"]
        assert row["anes_d_task_uuid"]
        assert row["anes_d_task_work_artifact_uuid"]
        anes_a_actual = _csv_int(row["anes_a_actual_seconds_to_anesthetic_plan"])
        anes_a_active = _csv_int(row["anes_a_active_seconds_to_anesthetic_plan"])
        anes_d_actual = _csv_int(row["anes_d_actual_seconds_to_anesthetic_plan"])
        anes_d_active = _csv_int(row["anes_d_active_seconds_to_anesthetic_plan"])
        assert anes_a_actual > 0
        assert anes_d_actual > 0
        assert 0 <= anes_a_active <= anes_a_actual
        assert 0 <= anes_d_active <= anes_d_actual
        assert row["anes_d_minus_anes_a_actual_seconds"] != ""
        assert row["anes_d_minus_anes_a_active_seconds"] != ""
        assert row["canonical_timing_source"] == "task_events"


def _assert_archive_payloads(export_dir: Path) -> None:
    archive_payload = json.loads((export_dir / "archive.json").read_text(encoding="utf-8"))
    assert set(archive_payload) >= {
        "cases",
        "tasks",
        "task_work_artifacts",
        "task_finals",
        "assignment_decisions",
        "task_timing_summaries",
        "task_timer_events",
    }
    assert archive_payload["cases"]
    assert archive_payload["tasks"]
    assert archive_payload["task_work_artifacts"]
    assert archive_payload["task_finals"]
    assert archive_payload["assignment_decisions"]
    assert archive_payload["task_timing_summaries"]
    assert archive_payload["task_timer_events"]

    jsonl_counts: Counter[str] = Counter()
    with (export_dir / "archive.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                jsonl_counts[json.loads(line)["record_type"]] += 1
    assert jsonl_counts["case"] == len(archive_payload["cases"])
    assert jsonl_counts["task"] == len(archive_payload["tasks"])
    assert jsonl_counts["task_work_artifact"] == len(archive_payload["task_work_artifacts"])
    assert jsonl_counts["task_final"] == len(archive_payload["task_finals"])
    assert jsonl_counts["task_timing_summary"] == len(archive_payload["task_timing_summaries"])
    assert jsonl_counts["task_timer_event"] == len(archive_payload["task_timer_events"])


def test_fresh_study_sim_export_contains_component_1_to_4_analysis_data(
    study_sim_app_client,
) -> None:
    app, client, settings = study_sim_app_client

    completed_case_ids = _complete_fresh_simulated_trial(app, client)
    _assert_progress_ready_for_components(client)
    primary_dir, mirror_dir, runs = _export_fresh_trial(app, settings)

    _assert_required_export_runs(runs)
    _assert_export_directories(primary_dir, mirror_dir)
    _assert_case_rows(primary_dir, completed_case_ids)
    _assert_utility_rows(primary_dir, completed_case_ids)
    _assert_timing_rows(primary_dir, completed_case_ids)
    _assert_component_4_rows(primary_dir, completed_case_ids)
    _assert_archive_payloads(primary_dir)

    with app.state.session_factory() as session:
        export_runs = session.exec(select(ExportRun)).all()
        assert len(export_runs) == len(runs)
