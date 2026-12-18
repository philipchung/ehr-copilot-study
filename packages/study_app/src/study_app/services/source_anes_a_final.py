"""Frozen Anes-A source-final helpers for downstream B/C/D tasks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import desc
from sqlmodel import Session, select
from study_app.domain_errors import DomainConflictError
from study_app.models import CaseArtifact, StudyRole, Task, TaskFinal
from study_app.schemas_workflow import CaseArtifactSummary
from study_app.services.parsing import parse_chat_ehr_markdown
from study_app.services.workflow_payloads import (
    canonicalize_chart_review_payload,
    normalize_chat_ehr_chart_review_payload,
    normalize_manual_chart_review_payload,
)
from study_app.sqltypes import sql_attr

SOURCE_STATUS_NOT_APPLICABLE = "not_applicable"
SOURCE_STATUS_FROZEN_FINAL = "frozen_final"
SOURCE_STATUS_LEGACY_FALLBACK = "legacy_fallback"
SOURCE_STATUS_MISSING = "missing"
SOURCE_STATUS_INVALID_ROLE = "invalid_role"

SECONDARY_SOURCE_ROLES = {StudyRole.B, StudyRole.C, StudyRole.D}


@dataclass(frozen=True)
class SourceAnesAFinalResolution:
    status: str
    final: TaskFinal | None = None
    case_artifact: CaseArtifactSummary | None = None

    @property
    def source_final_id(self) -> UUID | None:
        return self.final.id if self.final is not None else None

    @property
    def source_submitted_at(self) -> datetime | None:
        return self.final.submitted_at if self.final is not None else None


def _object_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _summary_from_case_artifact(
    *,
    artifact: CaseArtifact,
    viewer_role: StudyRole | None,
    is_admin: bool,
) -> CaseArtifactSummary:
    hide_manual_chart_review = not is_admin and viewer_role == StudyRole.D
    return CaseArtifactSummary(
        manual_chart_review=(
            None
            if hide_manual_chart_review
            else canonicalize_chart_review_payload(artifact.manual_chart_review_json)
        ),
        chat_ehr_chart_review_raw_text=artifact.chat_ehr_chart_review_raw_text,
        chat_ehr_chart_review_structured=(
            canonicalize_chart_review_payload(artifact.chat_ehr_chart_review_structured_json) or {}
        ),
        study_prompt_text=artifact.study_prompt_text,
    )


def case_artifact_summary_from_anes_a_final(
    *,
    final: TaskFinal,
    fallback_artifact: CaseArtifact | None,
    viewer_role: StudyRole | None,
    is_admin: bool,
) -> CaseArtifactSummary:
    form_json = _object_dict(final.form_json)
    manual_payload = normalize_manual_chart_review_payload(
        _object_dict(form_json.get("manual_chart_review"))
    ).model_dump()
    chat_payload = normalize_chat_ehr_chart_review_payload(
        _object_dict(form_json.get("chat_ehr_chart_review"))
    ).model_dump()
    raw_text = str(chat_payload.get("raw_text") or "")
    parsed = parse_chat_ehr_markdown(raw_text)
    chat_structured = {
        "lookback": chat_payload.get("lookback"),
        "sections": chat_payload.get("sections", []),
        "parsed_headers": list(parsed.parsed_headers),
        "auto_parsed_sections": parsed.sections,
        "missing_keys": list(parsed.missing_keys),
    }
    hide_manual_chart_review = not is_admin and viewer_role == StudyRole.D
    return CaseArtifactSummary(
        manual_chart_review=(
            None if hide_manual_chart_review else canonicalize_chart_review_payload(manual_payload)
        ),
        chat_ehr_chart_review_raw_text=raw_text,
        chat_ehr_chart_review_structured=canonicalize_chart_review_payload(chat_structured) or {},
        study_prompt_text=(
            fallback_artifact.study_prompt_text if fallback_artifact is not None else ""
        ),
    )


def resolve_source_anes_a_final_for_task(
    session: Session,
    *,
    task: Task,
    fallback_case_artifact: CaseArtifact | None,
    is_admin: bool,
) -> SourceAnesAFinalResolution:
    role = StudyRole(str(task.role))
    if role == StudyRole.A:
        return SourceAnesAFinalResolution(status=SOURCE_STATUS_NOT_APPLICABLE)
    if role not in SECONDARY_SOURCE_ROLES:
        return SourceAnesAFinalResolution(status=SOURCE_STATUS_INVALID_ROLE)

    source_final_id = getattr(task, "source_anes_a_final_id", None)
    if source_final_id is None:
        return SourceAnesAFinalResolution(
            status=SOURCE_STATUS_LEGACY_FALLBACK,
            case_artifact=(
                _summary_from_case_artifact(
                    artifact=fallback_case_artifact,
                    viewer_role=role,
                    is_admin=is_admin,
                )
                if fallback_case_artifact is not None
                else None
            ),
        )

    final = session.get(TaskFinal, source_final_id)
    if final is None:
        return SourceAnesAFinalResolution(status=SOURCE_STATUS_MISSING)
    anes_a_task = session.exec(
        select(Task).where(Task.id == final.task_id, Task.case_id == task.case_id)
    ).first()
    if anes_a_task is None or StudyRole(str(anes_a_task.role)) != StudyRole.A:
        return SourceAnesAFinalResolution(status=SOURCE_STATUS_MISSING)

    return SourceAnesAFinalResolution(
        status=SOURCE_STATUS_FROZEN_FINAL,
        final=final,
        case_artifact=case_artifact_summary_from_anes_a_final(
            final=final,
            fallback_artifact=fallback_case_artifact,
            viewer_role=role,
            is_admin=is_admin,
        ),
    )


def source_final_stamping_enabled(session: Session) -> bool:
    settings = getattr(session, "info", {}).get("settings") if hasattr(session, "info") else None
    return bool(getattr(settings, "source_final_stamping_enabled", False))


def latest_anes_a_final_for_case(session: Session, *, case_id: UUID) -> TaskFinal | None:
    return session.exec(
        select(TaskFinal)
        .join(Task, sql_attr(TaskFinal.task_id) == sql_attr(Task.id))
        .where(Task.case_id == case_id, Task.role == StudyRole.A)
        .order_by(
            desc(sql_attr(TaskFinal.submitted_at)),
            desc(sql_attr(TaskFinal.created_at)),
            desc(sql_attr(TaskFinal.final_version)),
            desc(sql_attr(TaskFinal.id)),
        )
    ).first()


def stamp_source_anes_a_final_if_enabled(
    session: Session,
    *,
    task: Task,
) -> Task:
    if not source_final_stamping_enabled(session):
        return task
    role = StudyRole(str(task.role))
    if role not in SECONDARY_SOURCE_ROLES:
        return task
    if task.source_anes_a_final_id is not None:
        return task
    final = latest_anes_a_final_for_case(session, case_id=task.case_id)
    if final is None:
        raise DomainConflictError("Cannot create downstream task without a submitted Anes-A final.")
    task.source_anes_a_final_id = final.id
    session.add(task)
    return task
