from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from sqlmodel import select
from study_app.cli import app as cli_app
from study_app.models import (
    Case,
    CaseClassification,
    ExportRun,
    RaterService,
    StudyBlock,
    StudyRole,
    Task,
    TaskEvent,
    TaskEventType,
    TaskStatus,
    TaskTimingEvidenceContract,
    TaskTimingEvidenceIssue,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TerminalWorkflowCommand,
    TerminalWorkflowCommandStatus,
    User,
)
from study_app.services.timing_recovery_audit import build_timing_recovery_audit
from typer.testing import CliRunner


def _seed_case_task_artifact(
    session,
    *,
    public_id_root: int,
    owner: User,
    block: StudyBlock,
    contract: TaskTimingEvidenceContract = TaskTimingEvidenceContract.STRICT,
    task_status: TaskStatus = TaskStatus.TASK_IN_PROGRESS,
    artifact_status: TaskWorkArtifactStatus = TaskWorkArtifactStatus.ACTIVE,
) -> tuple[Task, TaskWorkArtifact]:
    case = Case(
        public_id_root=public_id_root,
        block_id=block.id,
        accrual_block_id=block.id,
        anes_a_user_id=owner.id,
        rater_service=RaterService.OR,
        patient_mrn=f"AUDIT-{public_id_root}",
        procedure_date=date(2026, 1, 1),
        case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
        surgical_specialty="general",
        procedure_name="Audit data shape procedure",
    )
    session.add(case)
    session.flush()
    task = Task(
        case_id=case.id,
        role=StudyRole.A,
        assignee_user_id=owner.id,
        status=task_status,
    )
    session.add(task)
    session.flush()
    artifact = TaskWorkArtifact(
        task_id=task.id,
        case_id=case.id,
        role=StudyRole.A,
        owner_user_id=owner.id,
        attribution_block_id=block.id,
        status=artifact_status,
        timing_evidence_contract=contract,
    )
    session.add(artifact)
    session.flush()
    task.current_work_artifact_id = artifact.id
    session.add(task)
    return task, artifact


def test_timing_recovery_audit_reports_risky_production_shapes(app_client) -> None:
    app, _client, settings = app_client
    now = datetime(2026, 5, 28, 12, tzinfo=UTC)
    with app.state.session_factory() as session:
        owner = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).one()
        legacy_task, legacy_artifact = _seed_case_task_artifact(
            session,
            public_id_root=910001,
            owner=owner,
            block=block,
            contract=TaskTimingEvidenceContract.LEGACY_EXPORTED_SERVER_START_V1,
            task_status=TaskStatus.TASK_LOCKED,
            artifact_status=TaskWorkArtifactStatus.SUBMITTED,
        )
        _legacy_fields_task, legacy_fields_artifact = _seed_case_task_artifact(
            session,
            public_id_root=910004,
            owner=owner,
            block=block,
            contract=TaskTimingEvidenceContract.LEGACY_EXPORTED_SERVER_START_V1,
            task_status=TaskStatus.TASK_LOCKED,
            artifact_status=TaskWorkArtifactStatus.SUBMITTED,
        )
        export_run = ExportRun(
            export_type="audit_test",
            content_hash=f"audit-{uuid4()}",
        )
        session.add(export_run)
        session.flush()
        legacy_fields_artifact.legacy_timing_export_run_id = export_run.id
        legacy_fields_artifact.legacy_timing_exported_at = now - timedelta(minutes=10)
        degraded_task, degraded_artifact = _seed_case_task_artifact(
            session,
            public_id_root=910002,
            owner=owner,
            block=block,
            task_status=TaskStatus.TASK_LOCKED,
            artifact_status=TaskWorkArtifactStatus.SUBMITTED,
        )
        session.add(
            TaskEvent(
                task_id=legacy_task.id,
                task_work_artifact_id=legacy_artifact.id,
                event_type=TaskEventType.TASK_STARTED,
                actor_user_id=owner.id,
                server_received_at=now - timedelta(minutes=30),
                occurred_at=now - timedelta(minutes=30),
            )
        )
        session.add(
            TaskTimingEvidenceIssue(
                task_id=degraded_task.id,
                task_work_artifact_id=degraded_artifact.id,
                actor_user_id=owner.id,
                command_id="audit-degraded-command",
                command_type="TASK_SUBMIT",
                timing_phase="initial_plan",
                reason="malformed_timer_diagnostics",
            )
        )
        session.add(
            TerminalWorkflowCommand(
                task_id=legacy_task.id,
                actor_user_id=owner.id,
                command_id=f"audit-stale-running-{uuid4()}",
                command_type="TASK_SUBMIT",
                request_material_json={"timing_evidence_degraded": True},
                request_fingerprint="audit-stale-running",
                status=TerminalWorkflowCommandStatus.RUNNING,
                lease_identity_json={},
                expected_task_work_artifact_id=legacy_artifact.id,
                expected_final_version=0,
                received_at=now - timedelta(minutes=20),
                started_at=now - timedelta(minutes=20),
                lease_validated_at=now - timedelta(minutes=20),
            )
        )
        session.add(
            TerminalWorkflowCommand(
                task_id=degraded_task.id,
                actor_user_id=owner.id,
                command_id=f"audit-stale-conflict-{uuid4()}",
                command_type="TASK_SUBMIT",
                request_material_json={
                    "_server_source_preconditions": {
                        "task_work_artifact_id": str(degraded_artifact.id),
                        "task_step": "initial_plan",
                        "draft_version": 0,
                        "final_version": 0,
                    }
                },
                request_fingerprint="audit-stale-conflict",
                status=TerminalWorkflowCommandStatus.REJECTED,
                lease_identity_json={},
                expected_task_work_artifact_id=degraded_artifact.id,
                expected_final_version=0,
                error_code="stale_state_conflict",
                completed_at=now - timedelta(minutes=5),
            )
        )
        session.add(
            TerminalWorkflowCommand(
                task_id=degraded_task.id,
                actor_user_id=owner.id,
                command_id=f"audit-malformed-preconditions-{uuid4()}",
                command_type="TASK_SUBMIT",
                request_material_json={"_server_source_preconditions": {}},
                request_fingerprint="audit-malformed-preconditions",
                status=TerminalWorkflowCommandStatus.COMPLETED,
                lease_identity_json={},
                expected_task_work_artifact_id=degraded_artifact.id,
                expected_final_version=0,
                lease_validated_at=now - timedelta(minutes=4),
                completed_at=now - timedelta(minutes=3),
            )
        )
        session.commit()

        payload = build_timing_recovery_audit(
            session,
            settings=settings,
            include_examples=True,
            now=now,
            sample_limit=5,
        )

    assert payload["ok"] is False
    assert payload["examples_included"] is True
    assert payload["analysis_readiness"]["evaluated_artifact_count"] == 3
    assert payload["analysis_readiness"]["analysis_eligible_artifact_count"] == 3
    assert payload["analysis_readiness"]["not_yet_analysis_eligible_count"] == 0
    assert payload["analysis_readiness"]["analysis_not_ready_count"] == 3
    assert payload["analysis_readiness"]["by_status"] == {
        "degraded": 1,
        "missing": 2,
    }
    assert payload["analysis_readiness"]["by_reason_code"]["legacy_server_start_unproven"] == 1
    assert payload["data_shape"]["task_work_artifacts"]["legacy_contract_unproven_count"] == 2
    assert payload["data_shape"]["task_work_artifacts"]["legacy_contract_proven_count"] == 0
    assert (
        payload["data_shape"]["task_work_artifacts"]["legacy_contract_proven_fields_present_count"]
        == 1
    )
    assert (
        payload["data_shape"]["task_work_artifacts"][
            "legacy_contract_proven_fields_without_server_start_count"
        ]
        == 1
    )
    assert payload["data_shape"]["task_timing_evidence_issues"]["total"] == 1
    terminal_shape = payload["data_shape"]["terminal_workflow_commands"]
    assert terminal_shape["degraded_timing_request_count"] == 1
    assert terminal_shape["stale_running_count"] == 1
    assert terminal_shape["admitted_without_source_preconditions_count"] == 1
    assert terminal_shape["source_preconditions_malformed_count"] == 1
    assert terminal_shape["admitted_without_valid_source_preconditions_count"] == 2
    finding_codes = {finding["code"] for finding in payload["findings"]}
    assert "analysis_timing_evidence_not_ready" in finding_codes
    assert "legacy_timing_contract_unproven" in finding_codes
    assert "legacy_timing_contract_policy_unsatisfied" in finding_codes
    assert "stale_terminal_commands_present" in finding_codes
    assert "stale_state_conflicts_recorded" in finding_codes
    assert "admitted_commands_with_malformed_source_preconditions" in finding_codes


def test_audit_timing_recovery_cli_emits_machine_readable_json(app_client) -> None:
    app, _client, settings = app_client
    with app.state.session_factory() as session:
        owner = session.exec(select(User).where(User.username == "rater1")).one()
        block = session.exec(select(StudyBlock)).one()
        _seed_case_task_artifact(
            session,
            public_id_root=910003,
            owner=owner,
            block=block,
        )
        session.commit()

    result = CliRunner().invoke(
        cli_app,
        [
            "audit-timing-recovery",
            "--json",
            "--include-examples",
            "--sample-limit",
            "2",
            "--database-url",
            settings.database_url,
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["ok"] is True
    assert payload["findings"] == []
    assert payload["examples_included"] is True
    assert payload["data_shape"]["task_work_artifacts"]["total"] == 1
    assert payload["analysis_readiness"]["evaluated_artifact_count"] == 1
    assert payload["analysis_readiness"]["analysis_eligible_artifact_count"] == 0
    assert payload["analysis_readiness"]["not_yet_analysis_eligible_count"] == 1
    assert payload["analysis_readiness"]["not_yet_analysis_eligible_by_status"] == {"active": 1}
    assert payload["analysis_readiness"]["analysis_not_ready_count"] == 0
