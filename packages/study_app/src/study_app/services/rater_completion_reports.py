"""Task reporting by rater and study role."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlmodel import Session, select
from study_app.auth.policies import has_user_role
from study_app.config import Settings
from study_app.models import (
    StudyBlock,
    StudyRole,
    Task,
    TaskWorkArtifact,
    TaskWorkKind,
    User,
    UserRole,
    UserRoleEligibility,
)
from study_app.services.block_timing import study_block_window, study_timezone, study_week_window
from study_app.services.study_clock import now as study_now
from study_app.services.task_state_helpers import (
    current_work_artifact_for_task_read,
)
from study_app.services.task_work_artifact_read_policy import (
    latest_terminal_completion_task_work_artifact_exists_condition,
    task_work_artifact_completion_datetime,
    task_work_artifact_completion_datetime_expression,
    task_work_artifact_terminal_completion_predicate,
)
from study_app.sqltypes import sql_attr

REPORT_ROLES = (StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D)


@dataclass(frozen=True, slots=True)
class ReportPeriod:
    start_local: str
    end_local_exclusive: str


def _role_value(role: StudyRole | str) -> str:
    return role.value if isinstance(role, StudyRole) else str(role)


def _active_rater_users(session: Session) -> dict[UUID, User]:
    users = {
        user.id: user
        for user in session.exec(
            select(User)
            .where(sql_attr(User.is_active).is_(True))
            .order_by(sql_attr(User.display_name), sql_attr(User.username))
        ).all()
        if has_user_role(session, user.id, UserRole.RATER)
    }
    return users


def _active_secondary_pool_user_ids(session: Session) -> set[UUID]:
    return {
        user_id
        for user_id in session.exec(
            select(UserRoleEligibility.user_id).where(
                sql_attr(UserRoleEligibility.active_secondary_review_pool).is_(True)
            )
        ).all()
    }


def _reportable_rater_role_keys(
    session: Session,
    *,
    users: dict[UUID, User],
    activity_rows: list[dict[str, Any]],
) -> set[tuple[str, str]]:
    secondary_pool_user_ids = _active_secondary_pool_user_ids(session)
    keys: set[tuple[str, str]] = set()
    for user_id in users:
        keys.add((str(user_id), StudyRole.A.value))
        if user_id in secondary_pool_user_ids:
            for role in (StudyRole.B, StudyRole.C, StudyRole.D):
                keys.add((str(user_id), role.value))
    for row in activity_rows:
        keys.add((row["user_id"], row["role"]))
    return keys


def _user_fields(users: dict[UUID, User], user_id: str) -> dict[str, Any]:
    user = users.get(UUID(user_id))
    return {
        "user_id": user_id,
        "username": user.username if user is not None else None,
        "display_name": user.display_name if user is not None else None,
    }


def _all_users_by_id(session: Session) -> dict[UUID, User]:
    return {
        user.id: user
        for user in session.exec(
            select(User).order_by(sql_attr(User.display_name), sql_attr(User.username))
        ).all()
    }


def _task_identity_fields(
    *,
    task: Task,
    user: User | None,
    user_id: UUID | None = None,
) -> dict[str, Any]:
    resolved_user_id = user_id or task.assignee_user_id
    return {
        "task_id": str(task.id),
        "case_id": str(task.case_id),
        "user_id": str(resolved_user_id),
        "username": user.username if user is not None else None,
        "display_name": user.display_name if user is not None else None,
        "role": _role_value(task.role),
    }


def completed_task_rows(session: Session) -> list[dict[str, Any]]:
    users = _all_users_by_id(session)
    blocks = {block.id: block for block in session.exec(select(StudyBlock)).all()}
    rows: list[dict[str, Any]] = []
    completion_at = task_work_artifact_completion_datetime_expression()
    for task, artifact in session.exec(
        select(Task, TaskWorkArtifact)
        .where(
            TaskWorkArtifact.task_id == Task.id,
            task_work_artifact_terminal_completion_predicate(),
        )
        .order_by(completion_at, sql_attr(Task.created_at))
    ).all():
        if artifact.owner_user_id is None:
            continue
        user = users.get(artifact.owner_user_id)
        completed_at = task_work_artifact_completion_datetime(artifact)
        if completed_at is None:
            continue
        attribution_block = (
            blocks.get(artifact.attribution_block_id)
            if artifact.attribution_block_id is not None
            else None
        )
        rows.append(
            {
                **_task_identity_fields(task=task, user=user, user_id=artifact.owner_user_id),
                "attribution_block_id": (
                    str(artifact.attribution_block_id)
                    if artifact.attribution_block_id is not None
                    else None
                ),
                "attribution_block_start_at": (
                    attribution_block.start_at if attribution_block is not None else None
                ),
                "attribution_block_end_at": (
                    attribution_block.end_at if attribution_block is not None else None
                ),
                "completed_at": completed_at,
                "locked_at": artifact.locked_at,
                "work_kind": (
                    artifact.work_kind.value
                    if hasattr(artifact.work_kind, "value")
                    else str(artifact.work_kind)
                ),
                "is_rater_correction": (
                    str(artifact.work_kind) == TaskWorkKind.RATER_CORRECTION.value
                ),
            }
        )
    return rows


def pending_task_rows(session: Session) -> list[dict[str, Any]]:
    users = _all_users_by_id(session)
    rows: list[dict[str, Any]] = []
    for task in session.exec(
        select(Task)
        .where(~latest_terminal_completion_task_work_artifact_exists_condition(task=Task))
        .order_by(sql_attr(Task.created_at))
    ).all():
        if task.assignee_user_id is None:
            continue
        artifact = current_work_artifact_for_task_read(session, task=task)
        user = users.get(task.assignee_user_id)
        rows.append(
            {
                **_task_identity_fields(task=task, user=user),
                "status": str(getattr(task.status, "value", task.status)),
                "created_at": task.created_at,
                "started_at": artifact.started_at if artifact is not None else None,
            }
        )
    return rows


def rater_role_cumulative_report_rows(session: Session) -> list[dict[str, Any]]:
    completed_rows = completed_task_rows(session)
    users = _active_rater_users(session)
    counts: dict[tuple[str, str], int] = defaultdict(int)
    correction_counts: dict[tuple[str, str], int] = defaultdict(int)
    for row in completed_rows:
        key = (row["user_id"], row["role"])
        if row["is_rater_correction"]:
            correction_counts[key] += 1
        else:
            counts[key] += 1

    report_rows: list[dict[str, Any]] = []
    for user_id, role in _reportable_rater_role_keys(
        session,
        users=users,
        activity_rows=completed_rows,
    ):
        user_fields = _user_fields(users, user_id)
        matching_completed_row = next(
            (row for row in completed_rows if row["user_id"] == user_id and row["role"] == role),
            None,
        )
        if user_fields["username"] is None and matching_completed_row is not None:
            user_fields["username"] = matching_completed_row["username"]
            user_fields["display_name"] = matching_completed_row["display_name"]
        report_rows.append(
            {
                **user_fields,
                "role": role,
                "completed_case_count": counts.get((user_id, role), 0),
                "correction_count": correction_counts.get((user_id, role), 0),
            }
        )
    return sorted(
        report_rows,
        key=lambda row: (
            str(row["display_name"] or ""),
            str(row["username"] or ""),
            str(row["role"]),
            str(row["user_id"]),
        ),
    )


def completed_cases_by_rater_rows(session: Session) -> list[dict[str, Any]]:
    cumulative_rows = rater_role_cumulative_report_rows(session)
    rows_by_user: dict[str, dict[str, Any]] = {}
    for row in cumulative_rows:
        user_id = row["user_id"]
        if user_id not in rows_by_user:
            rows_by_user[user_id] = {
                "user_id": user_id,
                "username": row["username"],
                "display_name": row["display_name"],
                "anes_a_completed_case_count": 0,
                "anes_b_completed_case_count": 0,
                "anes_c_completed_case_count": 0,
                "anes_d_completed_case_count": 0,
                "total_completed_case_count": 0,
                "anes_a_correction_count": 0,
                "anes_b_correction_count": 0,
                "anes_c_correction_count": 0,
                "anes_d_correction_count": 0,
                "total_correction_count": 0,
            }
        role_key = f"anes_{str(row['role']).lower()}_completed_case_count"
        correction_role_key = f"anes_{str(row['role']).lower()}_correction_count"
        count = int(row["completed_case_count"])
        correction_count = int(row.get("correction_count", 0))
        rows_by_user[user_id][role_key] = count
        rows_by_user[user_id]["total_completed_case_count"] += count
        rows_by_user[user_id][correction_role_key] = correction_count
        rows_by_user[user_id]["total_correction_count"] += correction_count
    return sorted(
        rows_by_user.values(),
        key=lambda row: (
            str(row["display_name"] or ""),
            str(row["username"] or ""),
            str(row["user_id"]),
        ),
    )


def pending_cases_by_rater_rows(session: Session) -> list[dict[str, Any]]:
    pending_rows = pending_task_rows(session)
    users = _active_rater_users(session)
    counts: dict[tuple[str, str], int] = defaultdict(int)
    for row in pending_rows:
        counts[(row["user_id"], row["role"])] += 1

    rows_by_user: dict[str, dict[str, Any]] = {}
    for user_id, role in _reportable_rater_role_keys(
        session,
        users=users,
        activity_rows=pending_rows,
    ):
        user_fields = _user_fields(users, user_id)
        matching_pending_row = next(
            (row for row in pending_rows if row["user_id"] == user_id and row["role"] == role),
            None,
        )
        if user_fields["username"] is None and matching_pending_row is not None:
            user_fields["username"] = matching_pending_row["username"]
            user_fields["display_name"] = matching_pending_row["display_name"]
        if user_id not in rows_by_user:
            rows_by_user[user_id] = {
                **user_fields,
                "anes_a_pending_case_count": 0,
                "anes_b_pending_case_count": 0,
                "anes_c_pending_case_count": 0,
                "anes_d_pending_case_count": 0,
                "total_pending_case_count": 0,
            }
        role_key = f"anes_{role.lower()}_pending_case_count"
        count = counts.get((user_id, role), 0)
        rows_by_user[user_id][role_key] = count
        rows_by_user[user_id]["total_pending_case_count"] += count
    return sorted(
        rows_by_user.values(),
        key=lambda row: (
            str(row["display_name"] or ""),
            str(row["username"] or ""),
            str(row["user_id"]),
        ),
    )


def _period_key_for_completed_row(
    row: dict[str, Any],
    *,
    settings: Settings,
    period: str,
) -> ReportPeriod:
    tz = study_timezone(settings)
    if period == "week":
        start, end = study_week_window(row["completed_at"], settings=settings)
    elif row.get("attribution_block_start_at") is not None:
        start = row["attribution_block_start_at"]
        end = row["attribution_block_end_at"]
    else:
        start, end = study_block_window(row["completed_at"], settings=settings)
    return ReportPeriod(
        start_local=start.astimezone(tz).date().isoformat(),
        end_local_exclusive=end.astimezone(tz).date().isoformat(),
    )


def _weekly_periods(
    session: Session,
    *,
    settings: Settings,
    completed_rows: list[dict[str, Any]],
) -> list[ReportPeriod]:
    tz = study_timezone(settings)
    if not completed_rows:
        start, end = study_week_window(study_now(session, settings=settings), settings=settings)
        return [
            ReportPeriod(
                start_local=start.astimezone(tz).date().isoformat(),
                end_local_exclusive=end.astimezone(tz).date().isoformat(),
            )
        ]
    starts = [
        study_week_window(row["completed_at"], settings=settings)[0] for row in completed_rows
    ]
    current_start = min(starts)
    final_start = max(starts)
    periods: list[ReportPeriod] = []
    while current_start <= final_start:
        end = current_start + timedelta(days=7)
        periods.append(
            ReportPeriod(
                start_local=current_start.astimezone(tz).date().isoformat(),
                end_local_exclusive=end.astimezone(tz).date().isoformat(),
            )
        )
        current_start = end
    return periods


def _block_periods(
    *,
    session: Session,
    settings: Settings,
    completed_rows: list[dict[str, Any]],
) -> list[ReportPeriod]:
    tz = study_timezone(settings)
    seen: dict[str, ReportPeriod] = {}
    blocks = list(session.exec(select(StudyBlock).order_by(sql_attr(StudyBlock.start_at))).all())
    for block in blocks:
        period = ReportPeriod(
            start_local=block.start_at.astimezone(tz).date().isoformat(),
            end_local_exclusive=block.end_at.astimezone(tz).date().isoformat(),
        )
        seen.setdefault(period.start_local, period)
    for row in completed_rows:
        period = _period_key_for_completed_row(row, settings=settings, period="block")
        seen.setdefault(period.start_local, period)
    return [seen[key] for key in sorted(seen)]


def _period_report_rows(
    session: Session,
    *,
    settings: Settings,
    period: str,
) -> list[dict[str, Any]]:
    completed_rows = sorted(
        completed_task_rows(session),
        key=lambda row: (
            row["completed_at"],
            str(row["display_name"] or ""),
            str(row["username"] or ""),
            str(row["role"]),
            str(row["user_id"]),
        ),
    )
    users = _active_rater_users(session)
    rater_role_keys = sorted(
        _reportable_rater_role_keys(session, users=users, activity_rows=completed_rows),
        key=lambda key: (
            str(_user_fields(users, key[0])["display_name"] or ""),
            str(_user_fields(users, key[0])["username"] or ""),
            key[1],
            key[0],
        ),
    )
    periods = (
        _weekly_periods(session, settings=settings, completed_rows=completed_rows)
        if period == "week"
        else _block_periods(session=session, settings=settings, completed_rows=completed_rows)
    )
    period_counts: dict[tuple[str, str, str], int] = defaultdict(int)
    period_correction_counts: dict[tuple[str, str, str], int] = defaultdict(int)
    completed_row_lookup: dict[tuple[str, str], dict[str, Any]] = {}
    for row in completed_rows:
        report_period = _period_key_for_completed_row(row, settings=settings, period=period)
        key = (report_period.start_local, row["user_id"], row["role"])
        if row["is_rater_correction"]:
            period_correction_counts[key] += 1
        else:
            period_counts[key] += 1
        completed_row_lookup.setdefault((row["user_id"], row["role"]), row)

    cumulative_counts: dict[tuple[str, str], int] = defaultdict(int)
    cumulative_correction_counts: dict[tuple[str, str], int] = defaultdict(int)
    report_rows: list[dict[str, Any]] = []
    timezone = settings.default_timezone
    for report_period in periods:
        for user_id, role in rater_role_keys:
            count = period_counts.get((report_period.start_local, user_id, role), 0)
            correction_count = period_correction_counts.get(
                (report_period.start_local, user_id, role),
                0,
            )
            cumulative_counts[(user_id, role)] += count
            cumulative_correction_counts[(user_id, role)] += correction_count
            user_fields = _user_fields(users, user_id)
            matching_completed_row = completed_row_lookup.get((user_id, role))
            if user_fields["username"] is None and matching_completed_row is not None:
                user_fields["username"] = matching_completed_row["username"]
                user_fields["display_name"] = matching_completed_row["display_name"]
            if period == "week":
                period_fields = {
                    "week_start_local": report_period.start_local,
                    "week_end_local_exclusive": report_period.end_local_exclusive,
                }
            else:
                period_fields = {
                    "block_start_local": report_period.start_local,
                    "block_end_local_exclusive": report_period.end_local_exclusive,
                }
            report_rows.append(
                {
                    **period_fields,
                    "timezone": timezone,
                    **user_fields,
                    "role": role,
                    "completed_case_count": count,
                    "cumulative_completed_case_count": cumulative_counts[(user_id, role)],
                    "correction_count": correction_count,
                    "cumulative_correction_count": cumulative_correction_counts[(user_id, role)],
                }
            )
    return report_rows


def rater_role_weekly_report_rows(session: Session, *, settings: Settings) -> list[dict[str, Any]]:
    return _period_report_rows(session, settings=settings, period="week")


def rater_role_block_report_rows(session: Session, *, settings: Settings) -> list[dict[str, Any]]:
    return _period_report_rows(session, settings=settings, period="block")
