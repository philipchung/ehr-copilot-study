"""Current-rater dashboard summary helpers."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import desc
from sqlmodel import Session, select
from study_app.constants import (
    DEFAULT_PERSONAL_GOAL_ANES_A_CASES,
    DEFAULT_PERSONAL_GOAL_ANES_B_CASES,
    DEFAULT_PERSONAL_GOAL_ANES_C_CASES,
    DEFAULT_PERSONAL_GOAL_ANES_D_CASES,
)
from study_app.models import (
    AssignmentDecision,
    Case,
    RuntimeSettings,
    StudyBlock,
    StudyRole,
    Task,
    TaskStatus,
    TaskWorkArtifact,
    TaskWorkKind,
)
from study_app.schemas_operations import (
    RaterDashboardBlockRow,
    RaterDashboardCount,
    RaterDashboardCountSet,
    RaterDashboardResponse,
    RaterDashboardTaskItem,
    RaterPersonalGoalProgressItem,
    RaterPersonalGoalProgressSummary,
)
from study_app.services.blocks import build_anes_a_intake_status
from study_app.services.public_ids import task_identity_fields
from study_app.services.task_state_helpers import task_step_for_task_read
from study_app.services.task_work_artifact_read_policy import (
    PRESERVED_TASK_WORK_ARTIFACT_STATUSES,
    load_task_work_artifacts_for_tasks,
    select_current_active_work_artifact,
    select_current_or_latest_preserved_work_artifact,
    select_latest_terminal_completion_work_artifact_for_owner,
    terminal_completion_datetime_for_owner,
)
from study_app.sqltypes import sql_attr

DEFAULT_PERSONAL_GOAL_CASE_COUNTS: dict[StudyRole, int] = {
    StudyRole.A: DEFAULT_PERSONAL_GOAL_ANES_A_CASES,
    StudyRole.B: DEFAULT_PERSONAL_GOAL_ANES_B_CASES,
    StudyRole.C: DEFAULT_PERSONAL_GOAL_ANES_C_CASES,
    StudyRole.D: DEFAULT_PERSONAL_GOAL_ANES_D_CASES,
}
PERSONAL_GOAL_ROLES = (StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D)


def _count_bucket(*, completed: int = 0, pending: int = 0, overdue: int = 0) -> RaterDashboardCount:
    return RaterDashboardCount(completed=completed, pending=pending, overdue=overdue)


def _count_set() -> RaterDashboardCountSet:
    return RaterDashboardCountSet(
        A=_count_bucket(),
        B=_count_bucket(),
        C=_count_bucket(),
        D=_count_bucket(),
        total=_count_bucket(),
    )


def _update_count_set(
    counts: RaterDashboardCountSet,
    *,
    role: StudyRole,
    status: TaskStatus,
) -> None:
    role_key = role.value
    role_bucket = getattr(counts, role_key)
    target_buckets = (role_bucket, counts.total)
    for bucket in target_buckets:
        if status == TaskStatus.TASK_LOCKED:
            bucket.completed += 1
        else:
            bucket.pending += 1
        if status in {
            TaskStatus.TASK_OVERDUE_WARNING,
            TaskStatus.TASK_OVERDUE_ESCALATED,
        }:
            bucket.overdue += 1


def _personal_goal_case_counts(runtime: RuntimeSettings | None) -> dict[StudyRole, int]:
    if runtime is None:
        return DEFAULT_PERSONAL_GOAL_CASE_COUNTS
    return {
        StudyRole.A: runtime.personal_goal_anes_a_cases,
        StudyRole.B: runtime.personal_goal_anes_b_cases,
        StudyRole.C: runtime.personal_goal_anes_c_cases,
        StudyRole.D: runtime.personal_goal_anes_d_cases,
    }


def _latest_completion_at_for_user(
    *,
    task: Task,
    user_id: UUID,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]],
):
    return terminal_completion_datetime_for_owner(
        task,
        artifacts_by_task_id,
        owner_user_id=user_id,
    )


def _latest_terminal_artifact_for_user(
    *,
    task: Task,
    user_id: UUID,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]],
) -> TaskWorkArtifact | None:
    return select_latest_terminal_completion_work_artifact_for_owner(
        task,
        artifacts_by_task_id,
        owner_user_id=user_id,
    )


def _artifact_work_kind(artifact: TaskWorkArtifact | None) -> str:
    if artifact is None:
        return "standard"
    return (
        artifact.work_kind.value
        if hasattr(artifact.work_kind, "value")
        else str(artifact.work_kind)
    )


def _current_active_artifact_for_user(
    *,
    task: Task,
    user_id: UUID,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]],
) -> TaskWorkArtifact | None:
    artifact = select_current_active_work_artifact(task, artifacts_by_task_id)
    if artifact is None or artifact.owner_user_id != user_id:
        return None
    return artifact


def _task_is_pending_for_user(
    *,
    task: Task,
    user_id: UUID,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]],
) -> bool:
    if task.assignee_user_id != user_id:
        return False
    if TaskStatus(str(task.status)) == TaskStatus.TASK_LOCKED:
        return False
    if (
        _current_active_artifact_for_user(
            task=task,
            user_id=user_id,
            artifacts_by_task_id=artifacts_by_task_id,
        )
        is not None
    ):
        return True
    return (
        _latest_completion_at_for_user(
            task=task,
            user_id=user_id,
            artifacts_by_task_id=artifacts_by_task_id,
        )
        is None
    )


def _fallback_case_block_id(case: Case | None) -> UUID | None:
    return case.block_id if case is not None else None


def _completed_task_block_id(
    *,
    task: Task,
    user_id: UUID,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]],
    case: Case | None,
) -> UUID | None:
    artifact = _latest_terminal_artifact_for_user(
        task=task,
        user_id=user_id,
        artifacts_by_task_id=artifacts_by_task_id,
    )
    if artifact is not None and artifact.attribution_block_id is not None:
        return artifact.attribution_block_id
    return _fallback_case_block_id(case)


def _pending_task_block_id(
    *,
    task: Task,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]],
    assignments_by_id: dict[UUID, AssignmentDecision],
    case: Case | None,
) -> UUID | None:
    artifact = select_current_or_latest_preserved_work_artifact(task, artifacts_by_task_id)
    if artifact is not None and artifact.attribution_block_id is not None:
        return artifact.attribution_block_id
    assignment_id = (
        artifact.current_assignment_id
        if artifact is not None
        else task.current_assignment_decision_id
    )
    if assignment_id is None:
        assignment_id = task.current_assignment_decision_id
    assignment = assignments_by_id.get(assignment_id) if assignment_id is not None else None
    if assignment is not None and assignment.assignment_block_id is not None:
        return assignment.assignment_block_id
    return _fallback_case_block_id(case)


def _dashboard_task_block_id(
    *,
    task: Task,
    user_id: UUID,
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]],
    assignments_by_id: dict[UUID, AssignmentDecision],
    case: Case | None,
) -> UUID | None:
    if (
        _current_active_artifact_for_user(
            task=task,
            user_id=user_id,
            artifacts_by_task_id=artifacts_by_task_id,
        )
        is not None
    ):
        return _pending_task_block_id(
            task=task,
            artifacts_by_task_id=artifacts_by_task_id,
            assignments_by_id=assignments_by_id,
            case=case,
        )
    if (
        _latest_completion_at_for_user(
            task=task,
            user_id=user_id,
            artifacts_by_task_id=artifacts_by_task_id,
        )
        is not None
    ):
        return _completed_task_block_id(
            task=task,
            user_id=user_id,
            artifacts_by_task_id=artifacts_by_task_id,
            case=case,
        )
    if task.assignee_user_id != user_id:
        return None
    return _pending_task_block_id(
        task=task,
        artifacts_by_task_id=artifacts_by_task_id,
        assignments_by_id=assignments_by_id,
        case=case,
    )


def _build_personal_goal_progress(
    tasks: list[Task],
    *,
    user_id: UUID,
    goal_case_counts: dict[StudyRole, int],
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]],
) -> RaterPersonalGoalProgressSummary:
    completed_case_ids_by_role: dict[StudyRole, set[object]] = {
        role: set() for role in PERSONAL_GOAL_ROLES
    }
    for task in tasks:
        if (
            _current_active_artifact_for_user(
                task=task,
                user_id=user_id,
                artifacts_by_task_id=artifacts_by_task_id,
            )
            is not None
        ):
            continue
        if (
            _latest_completion_at_for_user(
                task=task,
                user_id=user_id,
                artifacts_by_task_id=artifacts_by_task_id,
            )
            is None
        ):
            continue
        role = StudyRole(str(task.role))
        if role not in completed_case_ids_by_role:
            continue
        completed_case_ids_by_role[role].add(task.case_id)

    role_items: list[RaterPersonalGoalProgressItem] = []
    total_completed_case_count = 0
    total_goal_case_count = 0
    for role in PERSONAL_GOAL_ROLES:
        completed_case_count = len(completed_case_ids_by_role[role])
        goal_case_count = goal_case_counts[role]
        is_disabled = goal_case_count == 0
        if not is_disabled:
            total_completed_case_count += completed_case_count
            total_goal_case_count += goal_case_count
        role_items.append(
            RaterPersonalGoalProgressItem(
                workflow_role=role,
                label=f"Anes-{role.value}",
                completed_case_count=completed_case_count,
                goal_case_count=goal_case_count,
                remaining_case_count=max(goal_case_count - completed_case_count, 0)
                if not is_disabled
                else 0,
                goal_met=completed_case_count >= goal_case_count if not is_disabled else False,
                is_disabled=is_disabled,
            )
        )

    return RaterPersonalGoalProgressSummary(
        roles=role_items,
        total_completed_case_count=total_completed_case_count,
        total_goal_case_count=total_goal_case_count,
        total_remaining_case_count=max(total_goal_case_count - total_completed_case_count, 0),
        total_goal_met=(
            total_goal_case_count > 0 and total_completed_case_count >= total_goal_case_count
        ),
    )


def build_rater_dashboard(
    session: Session,
    *,
    user_id: UUID,
    selected_block_id: UUID | None = None,
) -> RaterDashboardResponse:
    runtime = session.exec(
        select(RuntimeSettings).where(RuntimeSettings.settings_key == "default")
    ).first()
    personal_goal_case_counts = _personal_goal_case_counts(runtime)
    tasks = list(
        session.exec(
            select(Task)
            .where(Task.assignee_user_id == user_id)
            .order_by(desc(sql_attr(Task.updated_at)))
        ).all()
    )
    artifact_task_ids = set(
        session.exec(
            select(TaskWorkArtifact.task_id).where(TaskWorkArtifact.owner_user_id == user_id)
        ).all()
    )
    existing_task_ids = {task.id for task in tasks}
    missing_artifact_task_ids = artifact_task_ids - existing_task_ids
    if missing_artifact_task_ids:
        tasks.extend(
            session.exec(
                select(Task)
                .where(sql_attr(Task.id).in_(tuple(missing_artifact_task_ids)))
                .order_by(desc(sql_attr(Task.updated_at)))
            ).all()
        )
    artifacts_by_task_id = load_task_work_artifacts_for_tasks(
        session,
        tasks=tasks,
        statuses=PRESERVED_TASK_WORK_ARTIFACT_STATUSES,
    )
    current_assignment_ids: set[UUID] = {
        task.current_assignment_decision_id
        for task in tasks
        if task.current_assignment_decision_id is not None
    }
    for task in tasks:
        artifact = select_current_or_latest_preserved_work_artifact(task, artifacts_by_task_id)
        if artifact is not None and artifact.current_assignment_id is not None:
            current_assignment_ids.add(artifact.current_assignment_id)
    assignments_by_id = (
        {
            assignment.id: assignment
            for assignment in session.exec(
                select(AssignmentDecision).where(
                    sql_attr(AssignmentDecision.id).in_(tuple(current_assignment_ids))
                )
            ).all()
        }
        if current_assignment_ids
        else {}
    )
    case_ids = {task.case_id for task in tasks}
    case_by_id = (
        {
            case.id: case
            for case in session.exec(
                select(Case).where(sql_attr(Case.id).in_(tuple(case_ids)))
            ).all()
        }
        if case_ids
        else {}
    )
    blocks = list(
        session.exec(select(StudyBlock).order_by(desc(sql_attr(StudyBlock.start_at)))).all()
    )
    current_phase_1_block = next(
        (block for block in blocks if block.phase == "phase_1_active"),
        None,
    )
    task_block_ids = {
        block_id
        for task in tasks
        for case in [case_by_id.get(task.case_id)]
        for block_id in [
            _dashboard_task_block_id(
                task=task,
                user_id=user_id,
                artifacts_by_task_id=artifacts_by_task_id,
                assignments_by_id=assignments_by_id,
                case=case,
            )
        ]
        if block_id is not None
    }
    visible_blocks = sorted(
        [
            block
            for block in blocks
            if block.id in task_block_ids or block.id == getattr(current_phase_1_block, "id", None)
        ],
        key=lambda block: block.start_at,
        reverse=True,
    )
    default_block = current_phase_1_block or (visible_blocks[0] if visible_blocks else None)
    resolved_selected_block_id = (
        selected_block_id
        if selected_block_id is not None
        and any(block.id == selected_block_id for block in visible_blocks)
        else getattr(default_block, "id", None)
    )

    block_counts: dict[UUID, RaterDashboardCountSet] = {
        block.id: _count_set() for block in visible_blocks
    }
    block_pending_correction_counts: dict[UUID, int] = {block.id: 0 for block in visible_blocks}
    overall_totals = _count_set()
    for task in tasks:
        case = case_by_id.get(task.case_id)
        if case is None:
            continue
        block_id = _dashboard_task_block_id(
            task=task,
            user_id=user_id,
            artifacts_by_task_id=artifacts_by_task_id,
            assignments_by_id=assignments_by_id,
            case=case,
        )
        if block_id is None:
            continue
        current_active_artifact = _current_active_artifact_for_user(
            task=task,
            user_id=user_id,
            artifacts_by_task_id=artifacts_by_task_id,
        )
        if (
            current_active_artifact is None
            and _latest_completion_at_for_user(
                task=task,
                user_id=user_id,
                artifacts_by_task_id=artifacts_by_task_id,
            )
            is not None
        ):
            status = TaskStatus.TASK_LOCKED
        elif task.assignee_user_id != user_id:
            continue
        else:
            status = TaskStatus(str(task.status))
        role = StudyRole(str(task.role))
        if block_id in block_counts:
            _update_count_set(block_counts[block_id], role=role, status=status)
            if status != TaskStatus.TASK_LOCKED:
                pending_artifact = (
                    current_active_artifact
                    or select_current_or_latest_preserved_work_artifact(
                        task,
                        artifacts_by_task_id,
                    )
                )
                if _artifact_work_kind(pending_artifact) == TaskWorkKind.RATER_CORRECTION.value:
                    block_pending_correction_counts[block_id] += 1
        _update_count_set(overall_totals, role=role, status=status)

    selected_block_tasks = [
        task
        for task in tasks
        if resolved_selected_block_id is not None
        and case_by_id.get(task.case_id) is not None
        and _dashboard_task_block_id(
            task=task,
            user_id=user_id,
            artifacts_by_task_id=artifacts_by_task_id,
            assignments_by_id=assignments_by_id,
            case=case_by_id[task.case_id],
        )
        == resolved_selected_block_id
    ]
    pending_tasks = [
        RaterDashboardTaskItem(
            task_uuid=task.id,
            case_uuid=task.case_id,
            subset_selected=case_by_id[task.case_id].subset_selected,
            **task_identity_fields(session, case=case_by_id[task.case_id], task=task),
            role=StudyRole(str(task.role)),
            status=task.status,
            task_step=task_step_for_task_read(
                session,
                task=task,
                artifact=artifact,
            ),
            work_kind=_artifact_work_kind(artifact),
            correction_request_id=artifact.correction_request_id if artifact is not None else None,
        )
        for task in selected_block_tasks
        for artifact in [
            _current_active_artifact_for_user(
                task=task,
                user_id=user_id,
                artifacts_by_task_id=artifacts_by_task_id,
            )
            or select_current_or_latest_preserved_work_artifact(task, artifacts_by_task_id)
        ]
        if _task_is_pending_for_user(
            task=task,
            user_id=user_id,
            artifacts_by_task_id=artifacts_by_task_id,
        )
    ]
    completed_tasks = [
        RaterDashboardTaskItem(
            task_uuid=task.id,
            case_uuid=task.case_id,
            subset_selected=case_by_id[task.case_id].subset_selected,
            **task_identity_fields(session, case=case_by_id[task.case_id], task=task),
            role=StudyRole(str(task.role)),
            status=task.status,
            task_step=task_step_for_task_read(
                session,
                task=task,
                artifact=artifact,
            ),
            work_kind=_artifact_work_kind(artifact),
            correction_request_id=artifact.correction_request_id if artifact is not None else None,
        )
        for task in selected_block_tasks
        for artifact in [
            select_latest_terminal_completion_work_artifact_for_owner(
                task,
                artifacts_by_task_id,
                owner_user_id=user_id,
            )
        ]
        if _current_active_artifact_for_user(
            task=task,
            user_id=user_id,
            artifacts_by_task_id=artifacts_by_task_id,
        )
        is None
        and _latest_completion_at_for_user(
            task=task,
            user_id=user_id,
            artifacts_by_task_id=artifacts_by_task_id,
        )
        is not None
    ]

    return RaterDashboardResponse(
        anes_a_intake=build_anes_a_intake_status(session),
        selected_block_id=resolved_selected_block_id,
        personal_goal_progress=_build_personal_goal_progress(
            tasks,
            user_id=user_id,
            goal_case_counts=personal_goal_case_counts,
            artifacts_by_task_id=artifacts_by_task_id,
        ),
        blocks=[
            RaterDashboardBlockRow(
                id=block.id,
                block_id=block.block_id,
                display_label=block.display_label,
                start_at=block.start_at,
                end_at=block.end_at,
                intake_enabled=block.intake_enabled,
                phase=block.phase,
                is_current_block=block.id == getattr(current_phase_1_block, "id", None),
                pending_correction_count=block_pending_correction_counts.get(block.id, 0),
                counts=block_counts.get(block.id, _count_set()),
            )
            for block in visible_blocks
        ],
        overall_totals=overall_totals,
        pending_tasks=pending_tasks,
        completed_tasks=completed_tasks,
    )
