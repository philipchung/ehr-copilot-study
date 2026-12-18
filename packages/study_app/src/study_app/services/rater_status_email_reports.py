"""Aggregate rater status email report rendering."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
from typing import Any, cast
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlmodel import Session
from study_app.auth.policies import has_user_role
from study_app.config import Settings
from study_app.domain_errors import DomainConflictError, DomainNotFoundError
from study_app.models import StudyRole, User, UserRole
from study_app.services.rater_completion_reports import (
    completed_cases_by_rater_rows,
    pending_cases_by_rater_rows,
)

RATER_STATUS_EMAIL_KIND = "rater_status"
RATER_STATUS_EMAIL_SUBJECT = "Your ChatEHR Preop rater status"
REPORT_ROLES = (StudyRole.A, StudyRole.B, StudyRole.C, StudyRole.D)
EMAIL_BODY_STYLE = (
    "margin: 0; padding: 0; background: #ffffff; color: #24292f; "
    "font-family: Arial, Helvetica, sans-serif; font-size: 15px; line-height: 1.45;"
)
EMAIL_TABLE_STYLE = (
    "border-collapse: collapse; width: 100%; max-width: 520px; margin: 0 0 20px; "
    "border-bottom: 1px solid #d8dee4;"
)
EMAIL_TABLE_HEAD_LEFT_STYLE = (
    "border-bottom: 2px solid #8c959f; padding: 8px 10px; text-align: left;"
)
EMAIL_TABLE_HEAD_RIGHT_STYLE = (
    "border-bottom: 2px solid #8c959f; padding: 8px 10px; text-align: right;"
)


@dataclass(frozen=True, slots=True)
class RaterStatusRoleCounts:
    role: StudyRole
    pending_case_count: int
    completed_case_count: int


@dataclass(frozen=True, slots=True)
class RaterStatusEmailSummary:
    user_id: UUID
    username: str
    display_name: str
    generated_at: datetime
    generated_at_label: str
    timezone: str
    app_url: str
    roles: tuple[RaterStatusRoleCounts, ...]

    @property
    def total_pending_case_count(self) -> int:
        return sum(role.pending_case_count for role in self.roles)

    @property
    def total_completed_case_count(self) -> int:
        return sum(role.completed_case_count for role in self.roles)


def _aware_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _display_timezone(user: User, settings: Settings) -> ZoneInfo:
    return ZoneInfo(user.display_timezone or settings.default_timezone)


def _app_url(settings: Settings) -> str:
    configured_url = getattr(settings, "rater_status_email_app_url", "") or ""
    if configured_url.strip():
        return configured_url.strip().rstrip("/")
    return settings.public_app_base_url.strip().rstrip("/")


def _row_for_user(rows: list[dict[str, object]], user_id: UUID) -> dict[str, object] | None:
    user_id_text = str(user_id)
    return next((row for row in rows if str(row.get("user_id")) == user_id_text), None)


def _int_field(row: dict[str, object] | None, key: str) -> int:
    if row is None:
        return 0
    value = row.get(key, 0)
    return int(cast(Any, value or 0))


def _role_counts(
    *,
    completed_row: dict[str, object] | None,
    pending_row: dict[str, object] | None,
) -> tuple[RaterStatusRoleCounts, ...]:
    counts: list[RaterStatusRoleCounts] = []
    for role in REPORT_ROLES:
        role_key = role.value.lower()
        counts.append(
            RaterStatusRoleCounts(
                role=role,
                pending_case_count=_int_field(pending_row, f"anes_{role_key}_pending_case_count"),
                completed_case_count=_int_field(
                    completed_row,
                    f"anes_{role_key}_completed_case_count",
                ),
            )
        )
    return tuple(counts)


def build_rater_status_email_summary(
    session: Session,
    *,
    user_id: UUID,
    settings: Settings,
    generated_at: datetime | None = None,
) -> RaterStatusEmailSummary:
    user = session.get(User, user_id)
    if user is None:
        raise DomainNotFoundError("User not found")
    if not user.is_active:
        raise DomainConflictError("Inactive users cannot receive rater status emails")
    if not has_user_role(session, user.id, UserRole.RATER):
        raise DomainConflictError("Only raters can receive rater status emails")

    now = _aware_utc(generated_at or datetime.now(UTC))
    display_tz = _display_timezone(user, settings)
    local_now = now.astimezone(display_tz)
    completed_row = _row_for_user(completed_cases_by_rater_rows(session), user.id)
    pending_row = _row_for_user(pending_cases_by_rater_rows(session), user.id)
    return RaterStatusEmailSummary(
        user_id=user.id,
        username=user.username,
        display_name=user.display_name,
        generated_at=now,
        generated_at_label=local_now.strftime("%Y-%m-%d %H:%M %Z"),
        timezone=str(display_tz),
        app_url=_app_url(settings),
        roles=_role_counts(completed_row=completed_row, pending_row=pending_row),
    )


def render_rater_status_email(
    summary: RaterStatusEmailSummary,
) -> tuple[str, str, str]:
    lines = [
        f"Hello {summary.display_name},",
        "",
        f"These are your current ChatEHR Preop task counts as of {summary.generated_at_label}.",
        "",
        "Task type | Pending | Completed total",
        f"Anes-A | {summary.roles[0].pending_case_count} | {summary.roles[0].completed_case_count}",
        f"Anes-B | {summary.roles[1].pending_case_count} | {summary.roles[1].completed_case_count}",
        f"Anes-C | {summary.roles[2].pending_case_count} | {summary.roles[2].completed_case_count}",
        f"Anes-D | {summary.roles[3].pending_case_count} | {summary.roles[3].completed_case_count}",
        f"Total | {summary.total_pending_case_count} | {summary.total_completed_case_count}",
        "",
        "Log in to continue tasks:",
        summary.app_url,
    ]
    return RATER_STATUS_EMAIL_SUBJECT, "\n".join(lines), render_rater_status_email_html(summary)


def _role_label(role: StudyRole) -> str:
    return f"Anes-{role.value}"


def _table_row(label: str, pending_count: int, completed_count: int, *, total: bool = False) -> str:
    label_cell = "th" if total else "td"
    label_scope = ' scope="row"' if total else ""
    font_weight = "font-weight: 700;" if total else ""
    return (
        "<tr>"
        f'<{label_cell}{label_scope} style="border-top: 1px solid #d8dee4; '
        f'padding: 8px 10px; text-align: left; {font_weight}">'
        f"{escape(label)}</{label_cell}>"
        f'<td style="border-top: 1px solid #d8dee4; padding: 8px 10px; '
        f'text-align: right; {font_weight}">{pending_count}</td>'
        f'<td style="border-top: 1px solid #d8dee4; padding: 8px 10px; '
        f'text-align: right; {font_weight}">{completed_count}</td>'
        "</tr>"
    )


def render_rater_status_email_html(summary: RaterStatusEmailSummary) -> str:
    role_rows = "\n".join(
        _table_row(
            _role_label(role_counts.role),
            role_counts.pending_case_count,
            role_counts.completed_case_count,
        )
        for role_counts in summary.roles
    )
    total_row = _table_row(
        "Total",
        summary.total_pending_case_count,
        summary.total_completed_case_count,
        total=True,
    )
    escaped_name = escape(summary.display_name)
    escaped_generated_at = escape(summary.generated_at_label)
    escaped_app_url = escape(summary.app_url, quote=True)
    return "\n".join(
        [
            "<!doctype html>",
            "<html>",
            f'  <body style="{EMAIL_BODY_STYLE}">',
            '    <div style="max-width: 560px; padding: 24px;">',
            f'      <p style="margin: 0 0 16px;">Hello {escaped_name},</p>',
            (
                '      <p style="margin: 0 0 18px;">These are your current '
                f"ChatEHR Preop task counts as of {escaped_generated_at}.</p>"
            ),
            (f'      <table cellpadding="0" cellspacing="0" style="{EMAIL_TABLE_STYLE}">'),
            "        <thead>",
            "          <tr>",
            (f'            <th scope="col" style="{EMAIL_TABLE_HEAD_LEFT_STYLE}">Task type</th>'),
            (f'            <th scope="col" style="{EMAIL_TABLE_HEAD_RIGHT_STYLE}">Pending</th>'),
            (
                f'            <th scope="col" style="{EMAIL_TABLE_HEAD_RIGHT_STYLE}">'
                "Completed total</th>"
            ),
            "          </tr>",
            "        </thead>",
            "        <tbody>",
            f"          {role_rows}",
            f"          {total_row}",
            "        </tbody>",
            "      </table>",
            '      <p style="margin: 0 0 6px;">Log in to continue tasks:</p>',
            (
                f'      <p style="margin: 0;"><a href="{escaped_app_url}" '
                f'style="color: #0969da;">{escaped_app_url}</a></p>'
            ),
            "    </div>",
            "  </body>",
            "</html>",
        ]
    )


__all__ = [
    "RATER_STATUS_EMAIL_KIND",
    "RATER_STATUS_EMAIL_SUBJECT",
    "RaterStatusEmailSummary",
    "RaterStatusRoleCounts",
    "build_rater_status_email_summary",
    "render_rater_status_email",
    "render_rater_status_email_html",
]
