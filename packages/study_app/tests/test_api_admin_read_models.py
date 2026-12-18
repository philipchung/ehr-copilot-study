# ruff: noqa: F403,F405,I001,F401


from .api_helpers import *
from datetime import UTC, datetime, timedelta
from uuid import uuid4
import pytest
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    AssignmentDecision,
    AssignmentQueueItem,
    AssignmentQueueReason,
    AssignmentQueueStatus,
    BlockPlanningAcceptedVersion,
    BlockStatus,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    SecondaryWorkflowQuerySummary,
    StudyRole,
    SystemEventType,
    TaskAssignmentExposureOverrideMode,
    TaskStatus,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TaskAssignmentRestriction,
    TaskRestrictionReasonCode,
    TaskRestrictionSource,
    TaskRestrictionStatus,
)
from study_app.models import TaskStep
from study_app.services.block_planner_context import BlockPlannerContext
from study_app.services.planner_publish_executor import execute_planner_publish_plan
from study_app.services.planner_publish_plan import (
    PlannerPublishAssignmentDelta,
    PlannerPublishPlan,
    PlannerPublishQueueDisposition,
    PlannerPublishReviewerConstraints,
    PlannerPublishRowDecision,
    PlannerPublishRowSubject,
    PlannerPublishTaskState,
    PublishAssignmentAction,
)
from study_app.services.public_ids import case_public_id, persist_case_with_public_root
from study_app.services.rater_completion_reports import completed_task_rows, pending_task_rows
from study_app.services.secondary_workflow_lifecycle import (
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.services.admin.task_workspace.detail import build_preview_task_detail
from study_app.services.admin_workspace_projections import (
    COMPLETED_EXPOSURE_OVERRIDE_DISABLED_REASON,
    build_exposure_blocked_evaluators,
)
from study_app.services.task_assignment_exposure_overrides import (
    create_task_assignment_exposure_override,
)
from study_app.services.task_state_helpers import task_stage_for_task_read
from study_app.sqltypes import sql_attr


def _add_assignment_restriction(
    session,
    *,
    case_id,
    block_id,
    role: StudyRole,
    restricted_user_id,
    status: TaskRestrictionStatus = TaskRestrictionStatus.ACTIVE,
) -> None:
    task_key = f"anes_{role.value.lower()}_evaluation"
    session.add(
        TaskAssignmentRestriction(
            case_id=case_id,
            block_id=block_id,
            role=role,
            task_key=task_key,
            restricted_user_id=restricted_user_id,
            status=status,
            source=TaskRestrictionSource.MANUAL_ADMIN,
            reason_code=TaskRestrictionReasonCode.OTHER,
            reason_note=f"Exclude from Anes-{role.value}",
        )
    )


def _release_preview_target_for_task(session, task) -> dict[str, str]:
    # Identity-only target for preview requests; execution must use preview-returned commands.
    role = task.role.value if isinstance(task.role, StudyRole) else str(task.role)
    assert task.current_assignment_decision_id is not None
    assert task.current_work_artifact_id is not None
    assert task.assignee_user_id is not None
    return {
        "task_id": _task_public_id_for(session, task),
        "task_uuid": str(task.id),
        "role": role,
        "assignment_decision_id": str(task.current_assignment_decision_id),
        "task_work_artifact_id": str(task.current_work_artifact_id),
        "assignee_user_id": str(task.assignee_user_id),
    }


def _release_command_target_for_preview(client, *, task_id: str, target: dict[str, str]):
    preview_response = client.post(
        f"/api/admin/task-workspace/live/tasks/{task_id}/release/preview",
        json={"target": target},
    )
    assert preview_response.status_code == 200, preview_response.text
    return preview_response.json()["preview"]["command_target"]


def _bulk_release_command_targets_for_preview(client, *, targets: list[dict[str, str]]):
    preview_response = client.post(
        "/api/admin/task-workspace/live/tasks/release/preview",
        json={"targets": targets},
    )
    assert preview_response.status_code == 200, preview_response.text
    return preview_response.json()["preview"]["command_targets"]


def _add_block_secondary_task_repair_fixture(
    app,
    client,
    *,
    label: str,
    add_case_level_protocol: bool = False,
) -> tuple[UUID, UUID]:
    block_start = datetime(2030, 6, 1, 0, 0, tzinfo=UTC)
    block_uuid = _create_block(
        client,
        block_id=label,
        start=block_start,
        end=block_start + timedelta(days=6, hours=23, minutes=59),
    )
    with app.state.session_factory() as session:
        block = session.get(StudyBlock, block_uuid)
        assert block is not None
        block.phase = BlockStatus.PHASE_2_ACTIVE
        session.add(block)
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        case = Case(
            block_id=block.id,
            accrual_block_id=block.id,
            anes_a_user_id=rater.id,
            rater_service="OR",
            patient_mrn=f"{label}-MRN",
            patient_first_name="Read",
            patient_last_name="Repair",
            index_accrued_at=block_start + timedelta(hours=12),
            procedure_date=(block_start + timedelta(days=1)).date(),
            case_classification="outpatient_elective",
            surgical_specialty="General Surgery",
            procedure_name="Block summary read repair",
            status=CaseStatus.CASE_PHASE_2_ACTIVE,
            subset_selected=True,
        )
        persist_case_with_public_root(session, case=case)
        task = Task(
            case_id=case.id,
            role=StudyRole.B,
            assignee_user_id=rater.id,
            status=TaskStatus.TASK_ASSIGNED,
            created_at=block_start,
            updated_at=block_start,
        )
        session.add(task)
        session.flush()
        if add_case_level_protocol:
            session.add(
                SystemEvent(
                    event_type=SystemEventType.PROTOCOL_DEVIATION_RECORDED,
                    case_id=case.id,
                    task_id=None,
                    block_id=block.id,
                    occurred_at=block_start + timedelta(hours=1),
                    payload_json={"reason": "case-level protocol boundary"},
                )
            )
        task_id = task.id
        session.commit()
    return block_uuid, task_id


def _assert_query_summary_exists(app, *, task_id: UUID) -> None:
    with app.state.session_factory() as session:
        summary = session.exec(
            select(SecondaryWorkflowQuerySummary).where(
                SecondaryWorkflowQuerySummary.task_uuid == task_id
            )
        ).first()
    assert summary is not None


def _assert_query_summary_missing(app, *, task_id: UUID) -> None:
    with app.state.session_factory() as session:
        summary = session.exec(
            select(SecondaryWorkflowQuerySummary).where(
                SecondaryWorkflowQuerySummary.task_uuid == task_id
            )
        ).first()
    assert summary is None


def _assert_accepted_version_exists(app, *, block_id: UUID) -> None:
    with app.state.session_factory() as session:
        accepted_version = session.exec(
            select(BlockPlanningAcceptedVersion).where(
                BlockPlanningAcceptedVersion.block_id == block_id
            )
        ).first()
    assert accepted_version is not None


def _assert_accepted_version_missing(app, *, block_id: UUID) -> None:
    with app.state.session_factory() as session:
        accepted_version = session.exec(
            select(BlockPlanningAcceptedVersion).where(
                BlockPlanningAcceptedVersion.block_id == block_id
            )
        ).first()
    assert accepted_version is None
