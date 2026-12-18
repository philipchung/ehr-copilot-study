"""Admin cases explorer SQL query builders."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import String, and_, cast, false, func, literal, or_, union_all
from sqlalchemy import case as sql_case
from sqlalchemy import select as sa_select
from sqlalchemy.orm import aliased
from sqlmodel import Session, select
from study_app.models import (
    BlockStatus,
    Case,
    CaseStatus,
    SecondaryWorkflowQuerySummary,
    StudyBlock,
    StudyRole,
    Task,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    User,
)
from study_app.schemas_admin import (
    AdminCaseExplorerFilterOptions,
    AdminCaseExplorerPageResponse,
    AdminCaseExplorerSummary,
    AdminCaseRow,
    AdminFilterOption,
)
from study_app.services.admin.case_action_summary import (
    apply_case_admin_action_filter,
    case_action_subqueries,
)
from study_app.services.admin.shared import (
    MAX_ADMIN_PAGE_SIZE,
    ROLE_SEQUENCE,
    case_block_context,
    enum_value,
    humanize,
    normalize_page_size,
    role_task_cell,
    sort_direction_desc,
)
from study_app.services.admin_case_explorer_policy import (
    build_admin_case_explorer_summary,
    build_admin_case_explorer_summary_from_counts,
)
from study_app.services.protocol_deviations import case_level_protocol_deviation_case_ids_for_cases
from study_app.services.public_ids import case_identity_fields, parse_public_id
from study_app.services.secondary_workflow_lifecycle import (
    SECONDARY_ROLES,
    normalize_admin_action_filter,
)
from study_app.services.secondary_workflow_lifecycle.query_summary import (
    repair_secondary_workflow_query_summary_for_task_id_statement_if_needed,
    select_secondary_workflow_query_summary,
    task_missing_current_secondary_workflow_query_summary,
)
from study_app.services.task_work_artifact_read_policy import (
    current_live_task_work_artifact_join_condition,
    latest_terminal_completion_task_work_artifact_exists_condition,
    load_preserved_task_work_artifacts_for_tasks,
    select_current_or_latest_preserved_work_artifact,
    select_latest_terminal_completion_work_artifact,
    task_work_artifact_matches_task_predicate,
)
from study_app.services.workflow_common import calculate_age_years_at
from study_app.sqltypes import sql_attr

BLOCK_PHASE_FILTER_OPTIONS = [
    AdminFilterOption(value="phase_1_active", label="Phase 1 - Anes-A Window"),
    AdminFilterOption(value="phase_2_queue", label="Phase 2 - Queue"),
    AdminFilterOption(value="phase_2_active", label="Phase 2 - Active"),
    AdminFilterOption(value="complete", label="Complete"),
]


@dataclass(frozen=True)
class AdminCaseExplorerRows:
    rows: list[AdminCaseRow]
    summaries_by_case_role: dict[tuple[UUID, str], SecondaryWorkflowQuerySummary]
    case_level_protocol_case_ids: set[UUID]


@dataclass(frozen=True)
class AdminCaseExplorerBuildResult:
    response: AdminCaseExplorerPageResponse
    summaries_by_case_role: dict[tuple[UUID, str], SecondaryWorkflowQuerySummary]
    case_level_protocol_case_ids: set[UUID]


PLANNER_MUTABLE_ROLES = {"B", "C", "D"}
PLANNER_ROLE_SORT_KEYS = {
    "anes_b_eval": "B",
    "anes_c_eval": "C",
    "anes_d_eval": "D",
}
LIVE_TO_PLANNED_STATUS = {
    "task_assigned": "assigned",
    "task_locked": "locked",
}
PLANNED_TO_FILTER_STATUS = {
    "assigned": "task_assigned",
    "locked": "task_locked",
    "unassigned": "unassigned",
    "not_applicable": "not_applicable",
}


def _task_aliases():
    return {
        role.value: (
            aliased(Task, name=f"task_{role.value.lower()}"),
            aliased(User, name=f"task_{role.value.lower()}_user"),
            aliased(TaskWorkArtifact, name=f"task_{role.value.lower()}_artifact"),
        )
        for role in ROLE_SEQUENCE
    }


def _base_statement():
    block_alias = aliased(StudyBlock, name="case_block")
    owner_alias = aliased(User, name="case_owner")
    task_aliases = _task_aliases()
    statement = (
        select(Case.id)
        .join(block_alias, sql_attr(Case.block_id) == sql_attr(block_alias.id), isouter=True)
        .join(owner_alias, sql_attr(Case.anes_a_user_id) == sql_attr(owner_alias.id), isouter=True)
    )
    for role_value, (task_alias, user_alias, artifact_alias) in task_aliases.items():
        statement = (
            statement.join(
                task_alias,
                and_(
                    sql_attr(task_alias.case_id) == sql_attr(Case.id),
                    sql_attr(task_alias.role) == StudyRole(role_value),
                ),
                isouter=True,
            )
            .join(
                user_alias,
                sql_attr(task_alias.assignee_user_id) == sql_attr(user_alias.id),
                isouter=True,
            )
            .join(
                artifact_alias,
                current_live_task_work_artifact_join_condition(
                    task=task_alias,
                    artifact=artifact_alias,
                ),
                isouter=True,
            )
        )
    return statement, block_alias, owner_alias, task_aliases


def _block_phase_value(
    *,
    block_phase: BlockStatus | str | None,
) -> str | None:
    return enum_value(block_phase) if block_phase is not None else None


def _block_phase_label(phase_key: str | None) -> str:
    return {
        "phase_1_active": "Phase 1 - Anes-A Window",
        "phase_2_queue": "Phase 2 - Queue",
        "phase_2_active": "Phase 2 - Active",
        "complete": "Complete",
    }.get(phase_key or "", "Mixed")


def _apply_filters(
    statement,
    *,
    case_id: str | None,
    constrained_case_uuids: set[UUID] | None,
    block_id: UUID | None,
    block_phase: str | None,
    admin_action: str | None,
    search: str | None,
    subset_state: str | None,
    case_status: str | None,
    specialty: str | None,
    role_task_statuses: dict[str, str],
    role_assignees: dict[str, str],
    workflow_role: str | None,
    workflow_progress: str | None,
    task_aliases,
    block_alias,
    action_subqueries,
):
    admin_action = normalize_admin_action_filter(admin_action)
    if constrained_case_uuids is not None:
        if not constrained_case_uuids:
            return statement.where(false())
        statement = statement.where(sql_attr(Case.id).in_(constrained_case_uuids))
    if case_id:
        try:
            root, suffix = parse_public_id(case_id)
        except ValueError:
            return statement.where(false())
        if suffix != 0x00:
            return statement.where(false())
        statement = statement.where(Case.public_id_root == root)
    if search:
        normalized = f"%{search.strip().lower()}%"
        public_case_root: int | None = None
        try:
            root, suffix = parse_public_id(search.strip())
            if suffix == 0x00:
                public_case_root = root
        except ValueError:
            public_case_root = None
        search_clauses = [
            func.lower(Case.patient_mrn).like(normalized),
            func.lower(Case.patient_first_name).like(normalized),
            func.lower(Case.patient_last_name).like(normalized),
            func.lower(Case.surgical_specialty).like(normalized),
            func.lower(Case.procedure_name).like(normalized),
        ]
        if public_case_root is not None:
            search_clauses.insert(0, Case.public_id_root == public_case_root)
        statement = statement.where(or_(*search_clauses))
    if block_id:
        statement = statement.where(Case.block_id == block_id)
    elif block_phase:
        if block_phase == "phase_1_active":
            statement = statement.where(block_alias.phase == BlockStatus.PHASE_1_ACTIVE)
        elif block_phase == "phase_2_queue":
            statement = statement.where(block_alias.phase == BlockStatus.PHASE_2_QUEUE)
        elif block_phase == "phase_2_active":
            statement = statement.where(block_alias.phase == BlockStatus.PHASE_2_ACTIVE)
        elif block_phase == "complete":
            statement = statement.where(block_alias.phase == BlockStatus.COMPLETE)
    statement = apply_case_admin_action_filter(
        statement,
        case_id_column=sql_attr(Case.id),
        admin_action=admin_action,
        action_subqueries=action_subqueries,
    )
    if subset_state == "pending":
        statement = statement.where(sql_attr(Case.subset_selected).is_(None))
    elif subset_state == "yes":
        statement = statement.where(sql_attr(Case.subset_selected).is_(True))
    elif subset_state == "no":
        statement = statement.where(sql_attr(Case.subset_selected).is_(False))
    if case_status:
        statement = statement.where(Case.status == case_status)
    if specialty:
        statement = statement.where(Case.surgical_specialty == specialty)
    for role_value, required_status in role_task_statuses.items():
        if required_status and required_status != "all":
            task_alias, _user_alias, _artifact_alias = task_aliases[role_value]
            if role_value == StudyRole.A.value and required_status == "not_applicable":
                statement = statement.where(sql_attr(Case.subset_selected).is_(False))
            elif required_status == "unassigned":
                statement = statement.where(
                    or_(
                        sql_attr(task_alias.id).is_(None),
                        sql_attr(task_alias.assignee_user_id).is_(None),
                    )
                )
            else:
                statement = statement.where(task_alias.status == required_status)
    for role_value, assignee_value in role_assignees.items():
        if not assignee_value or assignee_value == "all":
            continue
        task_alias, _user_alias, _artifact_alias = task_aliases[role_value]
        if assignee_value == "unassigned":
            statement = statement.where(sql_attr(task_alias.assignee_user_id).is_(None))
        else:
            statement = statement.where(
                sql_attr(task_alias.assignee_user_id) == UUID(assignee_value)
            )
    if workflow_role and workflow_progress:
        _task_alias, _user_alias, _artifact_alias = task_aliases[workflow_role]
        if workflow_progress == "assigned":
            task_alias, _user_alias, _artifact_alias = task_aliases[workflow_role]
            statement = statement.where(sql_attr(task_alias.assignee_user_id).is_not(None))
        elif workflow_progress == "completed":
            statement = statement.where(
                latest_terminal_completion_task_work_artifact_exists_condition(
                    task=_task_alias,
                )
            )
    return statement


def _sort_columns(sort_key: str, *, block_alias, owner_alias, task_aliases):
    pending_sort = sql_case(
        (sql_attr(Case.subset_selected).is_(None), "pending"),
        (sql_attr(Case.subset_selected).is_(True), "yes"),
        else_="no",
    )
    if sort_key == "case_id":
        return [Case.public_id_root]
    if sort_key == "block_label":
        return [func.coalesce(block_alias.display_label, "")]
    if sort_key == "procedure_date":
        return [Case.procedure_date, Case.public_id_root]
    if sort_key == "surgical_specialty":
        return [Case.surgical_specialty]
    if sort_key == "procedure_name":
        return [Case.procedure_name]
    if sort_key == "case_status":
        return [Case.status]
    if sort_key == "subset_selected":
        return [pending_sort]
    if sort_key == "anes_a_display_name":
        return [func.coalesce(owner_alias.display_name, "")]
    if sort_key in {"chart_review_plan_creation", "anes_a_eval"}:
        task_alias, user_alias, artifact_alias = task_aliases["A"]
        if sort_key == "chart_review_plan_creation":
            workflow_completed_at = func.coalesce(
                artifact_alias.updated_plan_completed_at,
                artifact_alias.chat_ehr_chart_review_completed_at,
                artifact_alias.initial_plan_completed_at,
                artifact_alias.manual_chart_review_completed_at,
                task_alias.created_at,
            )
            return [
                workflow_completed_at,
                func.coalesce(user_alias.display_name, ""),
                func.coalesce(artifact_alias.task_step, ""),
            ]
        return [
            func.coalesce(
                artifact_alias.locked_at,
                artifact_alias.submitted_at,
                artifact_alias.questionnaire_started_at,
            ),
            func.coalesce(user_alias.display_name, ""),
            func.coalesce(task_alias.status, ""),
            func.coalesce(artifact_alias.task_step, ""),
        ]
    if sort_key in {
        "anes_b_eval",
        "anes_c_eval",
        "anes_d_eval",
    }:
        role_key = sort_key.split("_")[1].upper()
        task_alias, user_alias, artifact_alias = task_aliases[role_key]
        return [
            func.coalesce(user_alias.display_name, ""),
            func.coalesce(task_alias.status, ""),
            func.coalesce(artifact_alias.task_step, ""),
        ]
    return [Case.procedure_date, Case.public_id_root]


def _planned_status_filter_value(status: str) -> str:
    return LIVE_TO_PLANNED_STATUS.get(status, status)


def _active_filter_value(value: str | None) -> bool:
    return bool(value and value != "all")


def _draft_role_filter_case_uuids(
    *,
    draft_task_rows_by_case_role: dict[tuple[UUID, str], object],
    role_task_statuses: dict[str, str],
    role_assignees: dict[str, str],
) -> set[UUID] | None:
    matching_case_uuids: set[UUID] | None = None
    for role_value in PLANNER_MUTABLE_ROLES:
        required_status = role_task_statuses.get(role_value)
        assignee_value = role_assignees.get(role_value)
        if not _active_filter_value(required_status) and not _active_filter_value(assignee_value):
            continue
        role_matches: set[UUID] = set()
        for (case_uuid, draft_role), draft_row in draft_task_rows_by_case_role.items():
            if draft_role != role_value:
                continue
            if _active_filter_value(required_status):
                planned_status = _planned_status_filter_value(str(required_status))
                if getattr(draft_row, "status", None) != planned_status:
                    continue
            if _active_filter_value(assignee_value):
                planned_assignee_user_id = getattr(draft_row, "planned_assignee_user_id", None)
                if assignee_value == "unassigned":
                    if (
                        planned_assignee_user_id is not None
                        or getattr(draft_row, "status", None) != "unassigned"
                    ):
                        continue
                elif str(planned_assignee_user_id) != assignee_value:
                    continue
            role_matches.add(case_uuid)
        matching_case_uuids = (
            role_matches
            if matching_case_uuids is None
            else matching_case_uuids.intersection(role_matches)
        )
    return matching_case_uuids


def _with_draft_role_filters_neutralized(
    values: dict[str, str],
) -> dict[str, str]:
    return {
        role_value: ("all" if role_value in PLANNER_MUTABLE_ROLES else value)
        for role_value, value in values.items()
    }


def _case_uuid_filter_intersection(
    left: set[UUID] | None,
    right: set[UUID] | None,
) -> set[UUID] | None:
    if right is None:
        return left
    if left is None:
        return right
    return left.intersection(right)


def _repair_case_query_summaries_for_statement(
    session: Session,
    statement,
) -> tuple[UUID, ...]:
    filtered_cases = statement.subquery("query_summary_repair_cases")
    return repair_secondary_workflow_query_summary_for_task_id_statement_if_needed(
        session,
        sql_attr(
            sa_select(sql_attr(Task.id))
            .join(filtered_cases, sql_attr(Task.case_id) == sql_attr(filtered_cases.c.id))
            .where(
                sql_attr(Task.role).in_(SECONDARY_ROLES),
                task_missing_current_secondary_workflow_query_summary(sql_attr(Task.id)),
            )
            .distinct()
        ),
    )


def _draft_role_sort_rank_subquery(
    *,
    role_value: str,
    draft_task_rows_by_case_role: dict[tuple[UUID, str], object],
):
    select_rows = []
    for (case_uuid, draft_role), draft_row in draft_task_rows_by_case_role.items():
        if draft_role != role_value:
            continue
        planned_assignee = str(
            getattr(draft_row, "planned_assignee_display_name", None) or ""
        ).casefold()
        status = str(getattr(draft_row, "status", None) or "").casefold()
        task_step = str(getattr(draft_row, "task_step", None) or "").casefold()
        select_rows.append(
            sa_select(
                literal(case_uuid).label("case_id"),
                literal(1 if planned_assignee else 0).label("planned_assignee_present"),
                literal(planned_assignee).label("planned_assignee_sort"),
                literal(1 if status else 0).label("status_present"),
                literal(status).label("status_sort"),
                literal(1 if task_step else 0).label("task_step_present"),
                literal(task_step).label("task_step_sort"),
            )
        )
    if not select_rows:
        return (
            sa_select(
                sql_attr(Case.id).label("case_id"),
                literal(0).label("planned_assignee_present"),
                literal("").label("planned_assignee_sort"),
                literal(0).label("status_present"),
                literal("").label("status_sort"),
                literal(0).label("task_step_present"),
                literal("").label("task_step_sort"),
            )
            .where(false())
            .subquery("draft_role_sort_rank")
        )
    return union_all(*select_rows).subquery("draft_role_sort_rank")


def _apply_draft_role_sort(
    statement,
    *,
    role_value: str,
    draft_task_rows_by_case_role: dict[tuple[UUID, str], object],
    desc: bool,
):
    rank_subquery = _draft_role_sort_rank_subquery(
        role_value=role_value,
        draft_task_rows_by_case_role=draft_task_rows_by_case_role,
    )
    ordered_statement = statement.join(
        rank_subquery,
        sql_attr(rank_subquery.c.case_id) == sql_attr(Case.id),
        isouter=True,
    )
    for present_column, sort_column in (
        (rank_subquery.c.planned_assignee_present, rank_subquery.c.planned_assignee_sort),
        (rank_subquery.c.status_present, rank_subquery.c.status_sort),
        (rank_subquery.c.task_step_present, rank_subquery.c.task_step_sort),
    ):
        ordered_statement = ordered_statement.order_by(
            func.coalesce(sql_attr(present_column), 0).desc()
        )
        sort_expression = func.coalesce(sql_attr(sort_column), "")
        ordered_statement = ordered_statement.order_by(
            sort_expression.desc() if desc else sort_expression.asc()
        )
    return ordered_statement.order_by(cast(sql_attr(Case.id), String).asc())


def _load_case_context(
    session: Session,
    *,
    case_ids: list[UUID],
) -> tuple[
    list[Case],
    dict[UUID, StudyBlock],
    dict[tuple[UUID, str], Task],
    dict[UUID, User],
    dict[tuple[UUID, str], SecondaryWorkflowQuerySummary],
    set[UUID],
]:
    if not case_ids:
        return [], {}, {}, {}, {}, set()
    cases = list(session.exec(select(Case).where(sql_attr(Case.id).in_(case_ids))).all())
    block_ids = {
        block_id
        for case in cases
        for block_id in (case.block_id, case.accrual_block_id)
        if block_id is not None
    }
    blocks = {
        block.id: block
        for block in (
            session.exec(select(StudyBlock).where(sql_attr(StudyBlock.id).in_(block_ids))).all()
            if block_ids
            else []
        )
    }
    tasks = list(session.exec(select(Task).where(sql_attr(Task.case_id).in_(case_ids))).all())
    user_ids = {case.anes_a_user_id for case in cases}
    user_ids |= {task.assignee_user_id for task in tasks if task.assignee_user_id is not None}
    users = {
        user.id: user
        for user in (
            session.exec(select(User).where(sql_attr(User.id).in_(user_ids))).all()
            if user_ids
            else []
        )
    }
    tasks_by_case_role = {(task.case_id, enum_value(task.role)): task for task in tasks}
    summary_rows = list(
        session.exec(select_secondary_workflow_query_summary(case_ids=case_ids)).all()
    )
    summaries_by_case_role = {(row.case_id, enum_value(row.role)): row for row in summary_rows}
    case_level_protocol_case_ids = case_level_protocol_deviation_case_ids_for_cases(
        session,
        case_ids=case_ids,
    )
    return (
        cases,
        blocks,
        tasks_by_case_role,
        users,
        summaries_by_case_role,
        case_level_protocol_case_ids,
    )


def _admin_case_row(
    *,
    session: Session,
    case: Case,
    block: StudyBlock | None,
    blocks: dict[UUID, StudyBlock],
    owner: User | None,
    users: dict[UUID, User],
    tasks_by_case_role: dict[tuple[UUID, str], Task],
    draft_task_rows_by_case_role: dict[tuple[UUID, str], object],
    artifacts_by_task_id: dict[object, list[TaskWorkArtifact]],
    completed_workflow_role: str | None,
) -> AdminCaseRow:
    identity = case_identity_fields(session, case=case)
    a_task = tasks_by_case_role.get((case.id, StudyRole.A.value))
    b_task = tasks_by_case_role.get((case.id, StudyRole.B.value))
    c_task = tasks_by_case_role.get((case.id, StudyRole.C.value))
    d_task = tasks_by_case_role.get((case.id, StudyRole.D.value))

    def row_artifact(role: StudyRole, task: Task | None) -> TaskWorkArtifact | None:
        if role.value == completed_workflow_role:
            completed_artifact = select_latest_terminal_completion_work_artifact(
                task,
                artifacts_by_task_id,
            )
            if completed_artifact is not None:
                return completed_artifact
        return select_current_or_latest_preserved_work_artifact(
            task,
            artifacts_by_task_id,
        )

    return AdminCaseRow(
        case_id=identity["case_id"],
        case_uuid=case.id,
        case_display_name=identity["case_display_name"],
        **case_block_context(
            case=case,
            assignment_block=block,
            accrual_block=(
                blocks.get(case.accrual_block_id) if case.accrual_block_id is not None else None
            ),
        ),
        patient_mrn=case.patient_mrn,
        patient_age_years_at_accrual=(
            calculate_age_years_at(
                patient_dob=case.patient_dob,
                accrued_at=case.index_accrued_at,
            )
            if case.patient_dob is not None
            else None
        ),
        procedure_date=case.procedure_date,
        surgical_specialty=case.surgical_specialty,
        procedure_name=case.procedure_name,
        case_status=case.status,
        subset_selected=case.subset_selected,
        subset_locked_at=case.subset_locked_at,
        anes_a_user_id=case.anes_a_user_id,
        anes_a_display_name=owner.display_name if owner is not None else None,
        anes_a_workflow=role_task_cell(
            session=session,
            role=StudyRole.A,
            case=case,
            task=a_task,
            user_by_id=users,
            artifact=row_artifact(StudyRole.A, a_task),
        ),
        anes_b_evaluation=role_task_cell(
            session=session,
            role=StudyRole.B,
            case=case,
            task=b_task,
            user_by_id=users,
            draft_task=draft_task_rows_by_case_role.get((case.id, StudyRole.B.value)),
            artifact=row_artifact(StudyRole.B, b_task),
        ),
        anes_c_evaluation=role_task_cell(
            session=session,
            role=StudyRole.C,
            case=case,
            task=c_task,
            user_by_id=users,
            draft_task=draft_task_rows_by_case_role.get((case.id, StudyRole.C.value)),
            artifact=row_artifact(StudyRole.C, c_task),
        ),
        anes_d_evaluation=role_task_cell(
            session=session,
            role=StudyRole.D,
            case=case,
            task=d_task,
            user_by_id=users,
            draft_task=draft_task_rows_by_case_role.get((case.id, StudyRole.D.value)),
            artifact=row_artifact(StudyRole.D, d_task),
        ),
    )


def _fetch_case_rows(
    session: Session,
    *,
    case_ids: list[UUID],
    draft_task_rows_by_case_role: dict[tuple[UUID, str], object] | None = None,
    completed_workflow_role: str | None = None,
) -> list[AdminCaseRow]:
    explorer_rows = _fetch_case_rows_with_rollups(
        session,
        case_ids=case_ids,
        draft_task_rows_by_case_role=draft_task_rows_by_case_role,
        completed_workflow_role=completed_workflow_role,
    )
    return explorer_rows.rows


def _fetch_case_rows_with_rollups(
    session: Session,
    *,
    case_ids: list[UUID],
    draft_task_rows_by_case_role: dict[tuple[UUID, str], object] | None = None,
    completed_workflow_role: str | None = None,
) -> AdminCaseExplorerRows:
    if not case_ids:
        return AdminCaseExplorerRows(
            rows=[],
            summaries_by_case_role={},
            case_level_protocol_case_ids=set(),
        )
    draft_task_rows_by_case_role = draft_task_rows_by_case_role or {}
    (
        cases,
        blocks,
        tasks_by_case_role,
        users,
        summaries_by_case_role,
        protocol_case_ids,
    ) = _load_case_context(session, case_ids=case_ids)
    artifacts_by_task_id = load_preserved_task_work_artifacts_for_tasks(
        session,
        tasks=list(tasks_by_case_role.values()),
    )
    order = {case_id: index for index, case_id in enumerate(case_ids)}
    rows = [
        (
            case,
            blocks.get(case.block_id) if case.block_id is not None else None,
            users.get(case.anes_a_user_id),
        )
        for case in cases
    ]
    return_rows = [
        _admin_case_row(
            session=session,
            case=case,
            block=block,
            blocks=blocks,
            owner=owner,
            users=users,
            tasks_by_case_role=tasks_by_case_role,
            draft_task_rows_by_case_role=draft_task_rows_by_case_role,
            artifacts_by_task_id=artifacts_by_task_id,
            completed_workflow_role=completed_workflow_role,
        )
        for case, block, owner in rows
    ]
    return_rows.sort(key=lambda row: order[row.case_uuid])
    return AdminCaseExplorerRows(
        rows=return_rows,
        summaries_by_case_role=summaries_by_case_role,
        case_level_protocol_case_ids=protocol_case_ids,
    )


def _build_summary(
    *,
    total: int,
    cases: list[Case],
    tasks_by_case_role: dict[tuple[UUID, str], Task],
    selected_block: StudyBlock | None,
) -> AdminCaseExplorerSummary:
    return build_admin_case_explorer_summary(
        total=total,
        cases=cases,
        tasks_by_case_role=tasks_by_case_role,
        selected_block=selected_block,
    )


def _artifact_exists_condition(task_alias, artifact_alias, *conditions):
    return (
        sa_select(sql_attr(artifact_alias.id))
        .where(
            task_work_artifact_matches_task_predicate(
                task=task_alias,
                artifact=artifact_alias,
            ),
            sql_attr(artifact_alias.status).in_(
                [
                    TaskWorkArtifactStatus.ACTIVE,
                    TaskWorkArtifactStatus.RELEASED,
                    TaskWorkArtifactStatus.SUBMITTED,
                    TaskWorkArtifactStatus.LOCKED,
                ]
            ),
            *conditions,
        )
        .exists()
    )


def _artifact_has_any_field_condition(task_alias, *field_names: str):
    artifact_alias = aliased(TaskWorkArtifact)
    return _artifact_exists_condition(
        task_alias,
        artifact_alias,
        or_(
            *(
                sql_attr(getattr(artifact_alias, field_name)).is_not(None)
                for field_name in field_names
            )
        ),
    )


def _artifact_has_any_step_condition(task_alias, *steps: TaskStep):
    artifact_alias = aliased(TaskWorkArtifact)
    return _artifact_exists_condition(
        task_alias,
        artifact_alias,
        sql_attr(artifact_alias.task_step).in_(steps),
    )


def _stage_count_rows_for_role(
    session: Session,
    *,
    filtered_cases_subquery,
    role: StudyRole,
) -> list[tuple[str, int]]:
    task_alias = aliased(Task)
    terminal_exists = latest_terminal_completion_task_work_artifact_exists_condition(
        task=task_alias,
    )
    if role == StudyRole.A:
        questionnaire_work_exists = or_(
            _artifact_has_any_field_condition(task_alias, "questionnaire_started_at"),
            _artifact_has_any_step_condition(
                task_alias,
                TaskStep.UTILITY_QUESTIONNAIRE,
                TaskStep.EFFICIENCY_QUESTIONNAIRE,
            ),
        )
        a_workflow_started_exists = _artifact_has_any_field_condition(
            task_alias,
            "started_at",
            "manual_chart_review_completed_at",
            "initial_plan_completed_at",
        )
        a_workflow_or_plan_exists = _artifact_has_any_field_condition(
            task_alias,
            "started_at",
            "manual_chart_review_completed_at",
            "initial_plan_completed_at",
            "chat_ehr_chart_review_completed_at",
            "updated_plan_completed_at",
        )
        a_case_complete_by_status = sql_attr(Case.status).in_(
            [
                CaseStatus.CASE_PHASE_1_READY,
                CaseStatus.CASE_PHASE_2_ACTIVE,
                CaseStatus.CASE_COMPLETE,
            ]
        )
        stage_expression = sql_case(
            (
                and_(sql_attr(Case.subset_selected).is_(True), terminal_exists),
                "anes_a_complete",
            ),
            (
                and_(sql_attr(Case.subset_selected).is_(True), questionnaire_work_exists),
                "anes_a_eval_in_progress",
            ),
            (
                and_(sql_attr(Case.subset_selected).is_(True), a_workflow_or_plan_exists),
                "anes_a_workflow_in_progress",
            ),
            (
                and_(
                    sql_attr(Case.subset_selected).is_(False),
                    or_(
                        _artifact_has_any_field_condition(
                            task_alias,
                            "updated_plan_completed_at",
                            "chat_ehr_chart_review_completed_at",
                        ),
                        a_case_complete_by_status,
                    ),
                ),
                "anes_a_complete",
            ),
            (
                and_(sql_attr(Case.subset_selected).is_(False), a_workflow_started_exists),
                "anes_a_workflow_in_progress",
            ),
            (a_workflow_started_exists, "anes_a_workflow_in_progress"),
            else_="anes_a_assigned",
        ).label("stage")
    else:
        prefix = f"anes_{role.value.lower()}"
        stage_expression = sql_case(
            (terminal_exists, f"{prefix}_complete"),
            (
                _artifact_has_any_field_condition(task_alias, "started_at"),
                f"{prefix}_eval_in_progress",
            ),
            else_=f"{prefix}_assigned",
        ).label("stage")

    return [
        (str(stage), int(count))
        for stage, count in session.exec(
            sql_attr(
                sa_select(stage_expression, func.count())
                .select_from(filtered_cases_subquery)
                .join(Case, sql_attr(Case.id) == sql_attr(filtered_cases_subquery.c.id))
                .join(
                    task_alias,
                    and_(
                        sql_attr(task_alias.case_id) == sql_attr(Case.id),
                        sql_attr(task_alias.role) == role,
                    ),
                )
                .where(sql_attr(task_alias.assignee_user_id).is_not(None))
                .group_by(stage_expression)
            )
        ).all()
        if stage is not None
    ]


def _build_summary_from_filtered_cases(
    session: Session,
    *,
    total: int,
    filtered_cases_subquery,
    selected_block: StudyBlock | None,
) -> AdminCaseExplorerSummary:
    subset_row = session.exec(
        sql_attr(
            sa_select(func.count())
            .select_from(filtered_cases_subquery)
            .join(Case, sql_attr(Case.id) == sql_attr(filtered_cases_subquery.c.id))
            .where(sql_attr(Case.subset_selected).is_(True))
        )
    ).one()
    subset_cases = int(subset_row[0] if hasattr(subset_row, "__getitem__") else subset_row)
    stage_counts: Counter[str] = Counter()
    for role in ROLE_SEQUENCE:
        for stage, count in _stage_count_rows_for_role(
            session,
            filtered_cases_subquery=filtered_cases_subquery,
            role=role,
        ):
            stage_counts[stage] += count
    return build_admin_case_explorer_summary_from_counts(
        total=total,
        subset_cases=subset_cases,
        stage_counts=stage_counts,
        selected_block=selected_block,
    )


def _draft_role_filter_options(
    *,
    draft_task_rows_by_case_role: dict[tuple[UUID, str], object],
    constrained_case_uuids: set[UUID] | None = None,
) -> tuple[dict[str, list[AdminFilterOption]], dict[str, list[AdminFilterOption]]]:
    status_values_by_role: dict[str, set[str]] = defaultdict(set)
    assignee_labels_by_role: dict[str, dict[str, str]] = defaultdict(dict)
    for (_case_uuid, role_value), draft_row in draft_task_rows_by_case_role.items():
        if constrained_case_uuids is not None and _case_uuid not in constrained_case_uuids:
            continue
        if role_value not in PLANNER_MUTABLE_ROLES:
            continue
        planned_status = str(getattr(draft_row, "status", "") or "")
        filter_status = PLANNED_TO_FILTER_STATUS.get(planned_status)
        if filter_status:
            status_values_by_role[role_value].add(filter_status)
        planned_assignee_user_id = getattr(draft_row, "planned_assignee_user_id", None)
        if planned_assignee_user_id is None:
            continue
        assignee_labels_by_role[role_value][str(planned_assignee_user_id)] = str(
            getattr(draft_row, "planned_assignee_display_name", None) or planned_assignee_user_id
        )

    task_statuses_by_role = {
        role_value: [
            AdminFilterOption(value=status, label=humanize(status))
            for status in sorted(status_values, key=humanize)
        ]
        for role_value, status_values in status_values_by_role.items()
    }
    assignees_by_role = {
        role_value: [
            AdminFilterOption(value=user_id, label=display_name)
            for user_id, display_name in sorted(
                labels_by_user_id.items(),
                key=lambda item: (item[1].casefold(), item[0]),
            )
        ]
        for role_value, labels_by_user_id in assignee_labels_by_role.items()
    }
    return task_statuses_by_role, assignees_by_role


def _case_scope_filter(constrained_case_uuids: set[UUID] | None):
    if constrained_case_uuids is None:
        return None
    if not constrained_case_uuids:
        return false()
    return sql_attr(Case.id).in_(tuple(constrained_case_uuids))


def _preview_block_options(
    session: Session,
    *,
    selected_block_id: UUID | None,
    constrained_case_uuids: set[UUID] | None,
) -> tuple[list[StudyBlock], list[AdminFilterOption]]:
    if constrained_case_uuids is not None and not constrained_case_uuids:
        return [], []
    if selected_block_id is not None:
        block = session.get(StudyBlock, selected_block_id)
        if block is None:
            return [], []
        phase_option_by_value = {option.value: option for option in BLOCK_PHASE_FILTER_OPTIONS}
        phase_option = phase_option_by_value.get(enum_value(block.phase))
        return [block], ([phase_option] if phase_option is not None else [])
    statement = select(StudyBlock).join(Case, sql_attr(Case.block_id) == sql_attr(StudyBlock.id))
    case_scope = _case_scope_filter(constrained_case_uuids)
    if case_scope is not None:
        statement = statement.where(case_scope)
    blocks = list(
        session.exec(statement.distinct().order_by(sql_attr(StudyBlock.display_label))).all()
    )
    phase_option_by_value = {option.value: option for option in BLOCK_PHASE_FILTER_OPTIONS}
    phase_options = [
        phase_option_by_value[phase_value]
        for phase_value in sorted({enum_value(block.phase) for block in blocks})
        if phase_value in phase_option_by_value
    ]
    return blocks, phase_options


def _filter_options(
    session: Session,
    *,
    draft_task_rows_by_case_role: dict[tuple[UUID, str], object] | None = None,
    constrained_case_uuids: set[UUID] | None = None,
    selected_block_id: UUID | None = None,
    include_a_not_applicable_filter_option: bool = False,
    use_draft_role_options: bool = False,
) -> AdminCaseExplorerFilterOptions:
    case_scope = _case_scope_filter(constrained_case_uuids)
    if constrained_case_uuids is None:
        blocks = list(session.exec(select(StudyBlock).order_by(StudyBlock.display_label)).all())
        block_phase_options = BLOCK_PHASE_FILTER_OPTIONS
    else:
        blocks, block_phase_options = _preview_block_options(
            session,
            selected_block_id=selected_block_id,
            constrained_case_uuids=constrained_case_uuids,
        )
    specialties_statement = (
        sa_select(sql_attr(Case.surgical_specialty))
        .distinct()
        .order_by(sql_attr(Case.surgical_specialty))
    )
    case_statuses_statement = (
        sa_select(sql_attr(Case.status)).distinct().order_by(sql_attr(Case.status))
    )
    task_status_statement = (
        sa_select(sql_attr(Task.role), sql_attr(Task.status))
        .distinct()
        .order_by(sql_attr(Task.role), sql_attr(Task.status))
    )
    assignee_statement = (
        sa_select(sql_attr(Task.role), sql_attr(User.id), sql_attr(User.display_name))
        .join(User, sql_attr(Task.assignee_user_id) == sql_attr(User.id))
        .distinct()
        .order_by(sql_attr(Task.role), sql_attr(User.display_name))
    )
    if case_scope is not None:
        specialties_statement = specialties_statement.where(case_scope)
        case_statuses_statement = case_statuses_statement.where(case_scope)
        task_case_scope = (
            sql_attr(Task.case_id).in_(tuple(constrained_case_uuids))
            if constrained_case_uuids
            else false()
        )
        task_status_statement = task_status_statement.where(task_case_scope)
        assignee_statement = assignee_statement.where(task_case_scope)
    specialties = list(session.exec(sql_attr(specialties_statement)).all())
    case_statuses = list(session.exec(sql_attr(case_statuses_statement)).all())
    task_status_rows = list(session.exec(sql_attr(task_status_statement)).all())
    assignee_rows = list(session.exec(sql_attr(assignee_statement)).all())
    task_statuses_by_role: dict[str, list[AdminFilterOption]] = defaultdict(list)
    for role, status in task_status_rows:
        task_statuses_by_role[enum_value(role)].append(
            AdminFilterOption(value=enum_value(status), label=humanize(status))
        )
    assignees_by_role: dict[str, list[AdminFilterOption]] = defaultdict(list)
    for role, user_id, display_name in assignee_rows:
        assignees_by_role[enum_value(role)].append(
            AdminFilterOption(value=str(user_id), label=display_name)
        )
    if use_draft_role_options:
        draft_statuses_by_role, draft_assignees_by_role = _draft_role_filter_options(
            draft_task_rows_by_case_role=draft_task_rows_by_case_role or {},
            constrained_case_uuids=constrained_case_uuids,
        )
        for role_value in PLANNER_MUTABLE_ROLES:
            task_statuses_by_role[role_value] = draft_statuses_by_role.get(role_value, [])
            assignees_by_role[role_value] = draft_assignees_by_role.get(role_value, [])
    if include_a_not_applicable_filter_option:
        existing_a_statuses = {option.value for option in task_statuses_by_role[StudyRole.A.value]}
        if "not_applicable" not in existing_a_statuses:
            task_statuses_by_role[StudyRole.A.value].append(
                AdminFilterOption(value="not_applicable", label=humanize("not_applicable"))
            )
    return AdminCaseExplorerFilterOptions(
        blocks=[
            AdminFilterOption(value=str(block.id), label=block.display_label) for block in blocks
        ],
        block_phases=block_phase_options,
        specialties=[
            AdminFilterOption(
                value=value[0] if hasattr(value, "__getitem__") else value,
                label=value[0] if hasattr(value, "__getitem__") else value,
            )
            for value in specialties
        ],
        case_statuses=[
            AdminFilterOption(
                value=enum_value(value[0] if hasattr(value, "__getitem__") else value),
                label=humanize(value[0] if hasattr(value, "__getitem__") else value),
            )
            for value in case_statuses
        ],
        task_statuses_by_role=dict(task_statuses_by_role),
        assignees_by_role=dict(assignees_by_role),
    )


def build_admin_cases_explorer_result(
    session: Session,
    *,
    page: int = 1,
    page_size: int = MAX_ADMIN_PAGE_SIZE,
    case_id: str | None = None,
    search: str | None = None,
    block_id: UUID | None = None,
    block_phase: str | None = None,
    admin_action: str | None = None,
    subset_state: str | None = None,
    case_status: str | None = None,
    specialty: str | None = None,
    role_task_statuses: dict[str, str] | None = None,
    role_assignees: dict[str, str] | None = None,
    sort_key: str = "procedure_date",
    sort_direction: str = "desc",
    workflow_role: str | None = None,
    workflow_progress: str | None = None,
    draft_task_rows_by_case_role: dict[tuple[UUID, str], object] | None = None,
    constrained_case_uuids: set[UUID] | None = None,
    selected_block_id: UUID | None = None,
    use_draft_role_filters: bool = False,
    use_draft_role_sorts: bool = False,
    include_a_not_applicable_filter_option: bool = False,
) -> AdminCaseExplorerBuildResult:
    role_task_statuses = role_task_statuses or {}
    role_assignees = role_assignees or {}
    draft_task_rows_by_case_role = draft_task_rows_by_case_role or {}
    effective_constrained_case_uuids = constrained_case_uuids
    if use_draft_role_filters:
        draft_filter_case_uuids = _draft_role_filter_case_uuids(
            draft_task_rows_by_case_role=draft_task_rows_by_case_role,
            role_task_statuses=role_task_statuses,
            role_assignees=role_assignees,
        )
        effective_constrained_case_uuids = _case_uuid_filter_intersection(
            constrained_case_uuids,
            draft_filter_case_uuids,
        )
        role_task_statuses = _with_draft_role_filters_neutralized(role_task_statuses)
        role_assignees = _with_draft_role_filters_neutralized(role_assignees)
    normalized_page = max(1, page)
    normalized_page_size = normalize_page_size(page_size)
    summary_block_id = selected_block_id if selected_block_id is not None else block_id
    selected_block = session.get(StudyBlock, summary_block_id) if summary_block_id else None
    statement, block_alias, owner_alias, task_aliases = _base_statement()
    pre_action_statement = _apply_filters(
        statement,
        case_id=case_id,
        constrained_case_uuids=effective_constrained_case_uuids,
        block_id=block_id,
        block_phase=block_phase,
        admin_action=None,
        search=search,
        subset_state=subset_state,
        case_status=case_status,
        specialty=specialty,
        role_task_statuses=role_task_statuses,
        role_assignees=role_assignees,
        workflow_role=workflow_role,
        workflow_progress=workflow_progress,
        task_aliases=task_aliases,
        block_alias=block_alias,
        action_subqueries=case_action_subqueries(),
    )
    if normalize_admin_action_filter(admin_action) not in {None, "", "all"}:
        _repair_case_query_summaries_for_statement(session, pre_action_statement)

    action_subqueries = case_action_subqueries()
    filtered_statement = _apply_filters(
        statement,
        case_id=case_id,
        constrained_case_uuids=effective_constrained_case_uuids,
        block_id=block_id,
        block_phase=block_phase,
        admin_action=admin_action,
        search=search,
        subset_state=subset_state,
        case_status=case_status,
        specialty=specialty,
        role_task_statuses=role_task_statuses,
        role_assignees=role_assignees,
        workflow_role=workflow_role,
        workflow_progress=workflow_progress,
        task_aliases=task_aliases,
        block_alias=block_alias,
        action_subqueries=action_subqueries,
    )
    filtered_subquery = filtered_statement.subquery()
    total_row = session.exec(sa_select(func.count()).select_from(filtered_subquery)).one()
    total = int(total_row[0] if hasattr(total_row, "__getitem__") else total_row)

    draft_sort_role = PLANNER_ROLE_SORT_KEYS.get(sort_key) if use_draft_role_sorts else None
    if draft_sort_role is not None:
        ordered_statement = _apply_draft_role_sort(
            filtered_statement,
            role_value=draft_sort_role,
            draft_task_rows_by_case_role=draft_task_rows_by_case_role,
            desc=sort_direction_desc(sort_direction),
        )
        paged_case_ids = list(
            session.exec(
                ordered_statement.offset((normalized_page - 1) * normalized_page_size).limit(
                    normalized_page_size
                )
            ).all()
        )
    else:
        ordered_statement = filtered_statement
        for column in _sort_columns(
            sort_key, block_alias=block_alias, owner_alias=owner_alias, task_aliases=task_aliases
        ):
            ordered_statement = ordered_statement.order_by(
                column.asc() if not sort_direction_desc(sort_direction) else column.desc()
            )
        ordered_statement = ordered_statement.order_by(sql_attr(Case.id).asc())
        paged_case_ids = list(
            session.exec(
                ordered_statement.offset((normalized_page - 1) * normalized_page_size).limit(
                    normalized_page_size
                )
            ).all()
        )
    if paged_case_ids:
        page_cases_subquery = (
            sa_select(sql_attr(Case.id).label("id"))
            .where(sql_attr(Case.id).in_(tuple(paged_case_ids)))
            .subquery("paged_case_summary_repair")
        )
        _repair_case_query_summaries_for_statement(
            session,
            sa_select(sql_attr(page_cases_subquery.c.id).label("id")),
        )
    explorer_rows = _fetch_case_rows_with_rollups(
        session,
        case_ids=paged_case_ids,
        draft_task_rows_by_case_role=draft_task_rows_by_case_role,
        completed_workflow_role=(workflow_role if workflow_progress == "completed" else None),
    )
    response = AdminCaseExplorerPageResponse(
        items=explorer_rows.rows,
        total=total,
        page=normalized_page,
        page_size=normalized_page_size,
        summary=_build_summary_from_filtered_cases(
            session,
            total=total,
            filtered_cases_subquery=filtered_subquery,
            selected_block=selected_block,
        ),
        filter_options=_filter_options(
            session,
            draft_task_rows_by_case_role=draft_task_rows_by_case_role,
            constrained_case_uuids=constrained_case_uuids if use_draft_role_filters else None,
            selected_block_id=selected_block_id,
            include_a_not_applicable_filter_option=include_a_not_applicable_filter_option,
            use_draft_role_options=use_draft_role_filters,
        ),
    )
    return AdminCaseExplorerBuildResult(
        response=response,
        summaries_by_case_role=explorer_rows.summaries_by_case_role,
        case_level_protocol_case_ids=explorer_rows.case_level_protocol_case_ids,
    )


def build_admin_cases_explorer_page(
    session: Session,
    **kwargs: Any,
) -> AdminCaseExplorerPageResponse:
    return build_admin_cases_explorer_result(session, **kwargs).response
