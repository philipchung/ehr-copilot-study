"""Preview row builders for block planner responses."""

from __future__ import annotations

from typing import cast
from uuid import UUID

from sqlmodel import Session
from study_app.models import StudyRole, Task, TaskWorkArtifact, User
from study_app.schemas_admin import AssignmentPreviewCandidateUser, AssignmentPreviewTaskRow
from study_app.services.block_planner_candidates import _current_assignee_user_id
from study_app.services.block_planner_context import BlockPlannerContext
from study_app.services.block_planner_shared import (
    TASK_LABELS,
    WORKSTREAM_KEY_BY_TASK_KEY,
    _as_uuid,
    _assignee_display_name,
    _informational_a_status,
    _task_cell_status,
    _user_display_map,
    case_role_slot,
)
from study_app.services.public_ids import (
    case_identity_fields,
    require_case_public_root,
    task_identity_fields,
    workstream_public_id_from_root,
)
from study_app.services.task_restrictions import (
    active_task_restriction_map,
    build_task_restriction_summaries,
)
from study_app.services.task_state_helpers import (
    current_work_artifact_for_task_read,
    task_is_locked_or_submitted,
    task_stage_for_task_read,
    task_step_for_task_read,
)


def _planner_task_row(
    *,
    session: Session,
    case,
    task_key: str,
    role: StudyRole | None,
    task: Task | None,
    current_assignee_user_id: UUID | None,
    planned_assignee_user_id: UUID | None,
    status: str,
    user_by_id: dict[UUID, User],
    immutable: bool,
    informational_only: bool,
    candidate_users: list[AssignmentPreviewCandidateUser] | None = None,
    excluded_user_ids: list[UUID] | None = None,
    active_restrictions=None,
    artifact: TaskWorkArtifact | None = None,
) -> AssignmentPreviewTaskRow:
    candidates = candidate_users or []
    excluded = excluded_user_ids or []
    case_root = require_case_public_root(case)
    case_identity = case_identity_fields(session, case=case)
    task_identity = (
        task_identity_fields(session, case=case, task=task) if task is not None else None
    )
    task_step = (
        task_step_for_task_read(session, task=task, artifact=artifact) if task is not None else None
    )
    task_stage = (
        task_stage_for_task_read(task_status=status, task_step=task_step)
        if task_step is not None or status in {"assigned", "task_assigned"}
        else None
    )
    return AssignmentPreviewTaskRow(
        case_id=case_identity["case_id"],
        case_uuid=case.id,
        case_display_name=case_identity["case_display_name"],
        procedure_date=case.procedure_date,
        surgical_specialty=case.surgical_specialty,
        procedure_name=case.procedure_name,
        case_status=case.status,
        subset_selected=case.subset_selected,
        task_key=task_key,
        label=TASK_LABELS[task_key],
        role=role,
        task_id=task_identity["task_id"] if task_identity else None,
        task_uuid=task.id if task else None,
        workstream_id=(
            task_identity["workstream_id"]
            if task_identity
            else workstream_public_id_from_root(case_root, key=WORKSTREAM_KEY_BY_TASK_KEY[task_key])
        ),
        workflow_step_id=task_identity["workflow_step_id"] if task_identity else None,
        current_assignee_user_id=current_assignee_user_id,
        current_assignee_display_name=_assignee_display_name(user_by_id, current_assignee_user_id),
        planned_assignee_user_id=planned_assignee_user_id,
        planned_assignee_display_name=_assignee_display_name(user_by_id, planned_assignee_user_id),
        status=status,
        task_stage=task_stage,
        task_step=task_step,
        due_at=task.due_at if task else None,
        submitted_at=artifact.submitted_at if artifact else None,
        locked_at=artifact.locked_at if artifact else None,
        immutable=immutable,
        informational_only=informational_only,
        is_changed_from_current=current_assignee_user_id != planned_assignee_user_id,
        is_unassignable=(
            not immutable
            and not informational_only
            and status != "not_applicable"
            and planned_assignee_user_id is None
        ),
        candidate_count=len(candidates),
        candidate_users=candidates,
        restriction_blocked_user_ids=excluded,
        active_restrictions=active_restrictions or [],
        active_restriction_count=len(active_restrictions or []),
    )


def _build_planner_task_rows(
    session: Session,
    *,
    context: BlockPlannerContext,
    exclusions_json: dict[str, dict[str, list[str]]],
    planned_assignments_json: dict[str, dict[str, str | None]],
    candidate_map: dict[tuple[UUID, str], list[AssignmentPreviewCandidateUser]],
) -> list[AssignmentPreviewTaskRow]:
    extra_user_ids = {
        candidate.user_id for candidates in candidate_map.values() for candidate in candidates
    }
    extra_user_ids.update(
        user_id
        for task_map in planned_assignments_json.values()
        for user_id in (_as_uuid(value) for value in task_map.values())
        if user_id is not None
    )
    missing_user_ids = extra_user_ids.difference(context.user_by_id)
    user_by_id = (
        {
            **context.user_by_id,
            **_user_display_map(session, missing_user_ids),
        }
        if missing_user_ids
        else context.user_by_id
    )

    rows: list[AssignmentPreviewTaskRow] = []
    restriction_map = active_task_restriction_map(
        session,
        case_ids={case.id for case in context.cases},
    )

    def current_mutable_assignee(
        *,
        case_id: UUID,
        role: StudyRole,
        task: Task | None,
    ) -> UUID | None:
        return _current_assignee_user_id(
            task=task,
            active_assignment=context.active_assignments.get((case_id, role.value)),
        )

    for case in context.cases:
        a_task = context.tasks_by_case_role.get((case.id, StudyRole.A.value))
        workflow_assignee_id = (
            a_task.assignee_user_id
            if a_task and a_task.assignee_user_id is not None
            else case.anes_a_user_id
        )
        a_eval_assignee_id = workflow_assignee_id if case.subset_selected else None
        b_task = context.tasks_by_case_role.get((case.id, StudyRole.B.value))
        c_task = context.tasks_by_case_role.get((case.id, StudyRole.C.value))
        d_task = context.tasks_by_case_role.get((case.id, StudyRole.D.value))

        def mutable_row(
            *,
            case_item,
            task_key: str,
            role: StudyRole,
            task: Task | None,
            applicable: bool,
        ) -> AssignmentPreviewTaskRow:
            current_user_id = current_mutable_assignee(
                case_id=case_item.id,
                role=role,
                task=task,
            )
            planned_user_id = _as_uuid(
                planned_assignments_json.get(str(case_item.id), {}).get(task_key)
            )
            if not applicable:
                planned_user_id = None
            excluded_user_ids = [
                candidate
                for candidate in (
                    _as_uuid(value)
                    for value in exclusions_json.get(str(case_item.id), {}).get(task_key, [])
                )
                if candidate is not None
            ]
            active_restrictions = build_task_restriction_summaries(
                session,
                restrictions=restriction_map.get((case_item.id, task_key), []),
            )
            excluded_user_ids = sorted(
                {
                    *excluded_user_ids,
                    *(
                        restriction.restricted_user_id
                        for restriction in restriction_map.get((case_item.id, task_key), [])
                    ),
                },
                key=str,
            )
            artifact = current_work_artifact_for_task_read(session, task=task)
            immutable = not applicable or task_is_locked_or_submitted(task, artifact=artifact)
            return _planner_task_row(
                session=session,
                case=case_item,
                task_key=task_key,
                role=role,
                task=task,
                current_assignee_user_id=current_user_id,
                planned_assignee_user_id=planned_user_id,
                status=_task_cell_status(
                    applicable=applicable,
                    task=task,
                    planned_assignee_id=planned_user_id if applicable else None,
                ),
                user_by_id=user_by_id,
                immutable=immutable,
                informational_only=False,
                candidate_users=(
                    [] if immutable else candidate_map.get((case_item.id, task_key), [])
                ),
                excluded_user_ids=cast(list[UUID], excluded_user_ids),
                active_restrictions=active_restrictions,
                artifact=artifact,
            )

        rows.extend(
            [
                _planner_task_row(
                    session=session,
                    case=case,
                    task_key="anes_a_workflow",
                    role=StudyRole.A,
                    task=a_task,
                    current_assignee_user_id=workflow_assignee_id,
                    planned_assignee_user_id=workflow_assignee_id,
                    status=_informational_a_status(
                        case,
                        a_task,
                        workflow_segment="workflow",
                    ),
                    user_by_id=user_by_id,
                    immutable=True,
                    informational_only=True,
                    artifact=current_work_artifact_for_task_read(session, task=a_task),
                ),
                _planner_task_row(
                    session=session,
                    case=case,
                    task_key="anes_a_evaluation",
                    role=StudyRole.A,
                    task=a_task,
                    current_assignee_user_id=a_eval_assignee_id,
                    planned_assignee_user_id=a_eval_assignee_id,
                    status=_informational_a_status(
                        case,
                        a_task,
                        workflow_segment="evaluation",
                    ),
                    user_by_id=user_by_id,
                    immutable=True,
                    informational_only=True,
                    artifact=current_work_artifact_for_task_read(session, task=a_task),
                ),
                mutable_row(
                    case_item=case,
                    task_key="anes_b_evaluation",
                    role=StudyRole.B,
                    task=b_task,
                    applicable=case_role_slot(case, StudyRole.B).applicable,
                ),
                mutable_row(
                    case_item=case,
                    task_key="anes_c_evaluation",
                    role=StudyRole.C,
                    task=c_task,
                    applicable=case_role_slot(case, StudyRole.C).applicable,
                ),
                mutable_row(
                    case_item=case,
                    task_key="anes_d_evaluation",
                    role=StudyRole.D,
                    task=d_task,
                    applicable=case_role_slot(case, StudyRole.D).applicable,
                ),
            ]
        )
    task_sort_order = {key: index for index, key in enumerate(TASK_LABELS)}
    rows.sort(
        key=lambda row: (
            row.procedure_date,
            row.case_id,
            task_sort_order.get(row.task_key, 999),
        )
    )
    return rows
