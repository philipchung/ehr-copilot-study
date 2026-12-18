"""Unified admin operations feed helpers."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal
from typing import cast as typing_cast
from uuid import UUID

from sqlalchemy import (
    String,
    case,
    cast,
    desc,
    func,
    literal,
    or_,
    union_all,
)
from sqlalchemy import (
    select as sa_select,
)
from sqlalchemy.engine import Row
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.selectable import Subquery
from sqlmodel import Session, select
from sqlmodel.sql.expression import Select as SQLModelSelect
from study_app.models import BackgroundJob, ExportRun, ExportRunStatus, JobStatus
from study_app.schemas_operations import (
    OperationsFeedFilterOptions,
    OperationsFeedItem,
    OperationsFeedOutput,
    OperationsFeedOutputStatus,
    OperationsFeedStatus,
)
from study_app.sqltypes import sql_attr

_KIND_JOB = "job"
_KIND_LEGACY_EXPORT = "legacy_export"
_CandidateKind = Literal["job", "legacy_export"]
_CandidateRow = tuple[_CandidateKind, UUID, str, str, str, datetime, str | None]


@dataclass(frozen=True)
class _FeedCandidate:
    row_kind: _CandidateKind
    row_id: UUID
    row_key: str
    job_type: str
    status: OperationsFeedStatus
    occurred_at: datetime
    source: str | None


def _status_value(status: object) -> OperationsFeedStatus:
    raw_status = str(getattr(status, "value", status))
    if raw_status == JobStatus.PENDING.value:
        return "pending"
    if raw_status == JobStatus.RUNNING.value:
        return "running"
    if raw_status == JobStatus.SUCCEEDED.value:
        return "succeeded"
    if raw_status == ExportRunStatus.SKIPPED.value:
        return "skipped"
    if raw_status == ExportRunStatus.FAILED.value:
        return "failed"
    raise ValueError(f"Unsupported operations feed status: {raw_status}")


def _output_status_value(status: ExportRunStatus | str) -> OperationsFeedOutputStatus:
    raw_status = str(getattr(status, "value", status))
    if raw_status == ExportRunStatus.CREATED.value:
        return "succeeded"
    if raw_status == ExportRunStatus.SKIPPED.value:
        return "skipped"
    if raw_status == ExportRunStatus.FAILED.value:
        return "failed"
    raise ValueError(f"Unsupported export run status: {raw_status}")


def _output_label(output: OperationsFeedOutput) -> str | None:
    if output.artifact_path:
        return str(Path(output.artifact_path).name)
    return output.output_type or None


def _output_summary(outputs: list[OperationsFeedOutput]) -> str | None:
    if not outputs:
        return None
    latest_label = _output_label(outputs[0])
    if len(outputs) == 1:
        return latest_label
    failed_count = sum(1 for output in outputs if output.status == "failed")
    summary = f"{len(outputs)} output(s)"
    if failed_count:
        summary = f"{summary} ({failed_count} failed)"
    return f"{summary} · {latest_label}" if latest_label else summary


def _uuid_value(value: object) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _like_pattern(search: str | None) -> str | None:
    normalized = (search or "").strip().lower()
    if not normalized:
        return None
    return f"%{_escape_like(normalized)}%"


def _contains_ci(column: object, pattern: str) -> ColumnElement[bool]:
    return func.lower(func.coalesce(sql_attr(column), "")).like(pattern, escape="\\")


def _legacy_job_type_expr() -> ColumnElement[str]:
    return case(
        (sql_attr(ExportRun.export_type) == "pg_dump_backup", literal("pg_dump_backup")),
        else_=literal("exports"),
    )


def _legacy_status_expr() -> ColumnElement[str]:
    return case(
        (sql_attr(ExportRun.status) == ExportRunStatus.CREATED.value, literal("succeeded")),
        else_=sql_attr(ExportRun.status),
    )


def _export_run_search_expr(pattern: str) -> ColumnElement[bool]:
    return or_(
        _contains_ci(ExportRun.export_type, pattern),
        _contains_ci(ExportRun.artifact_path, pattern),
        _contains_ci(ExportRun.content_hash, pattern),
        _contains_ci(ExportRun.error_text, pattern),
    )


def _job_search_expr(pattern: str) -> ColumnElement[bool]:
    output_match = (
        sa_select(literal(1))
        .select_from(ExportRun)
        .where(
            sql_attr(ExportRun.background_job_id) == sql_attr(BackgroundJob.id),
            _export_run_search_expr(pattern),
        )
        .exists()
    )
    return or_(
        _contains_ci(BackgroundJob.job_type, pattern),
        _contains_ci(BackgroundJob.source, pattern),
        _contains_ci(BackgroundJob.error_text, pattern),
        output_match,
    )


def _legacy_search_expr(pattern: str) -> ColumnElement[bool]:
    return or_(
        _contains_ci(_legacy_job_type_expr(), pattern),
        _contains_ci(literal("legacy"), pattern),
        _export_run_search_expr(pattern),
    )


def _candidate_subquery(
    *,
    job_type: str | None,
    status: str | None,
    source: str | None,
    search: str | None,
) -> Subquery:
    pattern = _like_pattern(search)
    job_row_key = literal("job:") + cast(sql_attr(BackgroundJob.id), String)
    legacy_row_key = literal("export_run:") + cast(sql_attr(ExportRun.id), String)

    job_query = sa_select(
        literal(_KIND_JOB).label("row_kind"),
        sql_attr(BackgroundJob.id).label("row_id"),
        job_row_key.label("row_key"),
        sql_attr(BackgroundJob.job_type).label("job_type"),
        sql_attr(BackgroundJob.status).label("status"),
        sql_attr(BackgroundJob.scheduled_at).label("occurred_at"),
        sql_attr(BackgroundJob.source).label("source"),
    ).select_from(BackgroundJob)
    legacy_query = (
        sa_select(
            literal(_KIND_LEGACY_EXPORT).label("row_kind"),
            sql_attr(ExportRun.id).label("row_id"),
            legacy_row_key.label("row_key"),
            _legacy_job_type_expr().label("job_type"),
            _legacy_status_expr().label("status"),
            sql_attr(ExportRun.created_at).label("occurred_at"),
            literal("legacy").label("source"),
        )
        .select_from(ExportRun)
        .where(sql_attr(ExportRun.background_job_id).is_(None))
    )

    if job_type:
        job_query = job_query.where(sql_attr(BackgroundJob.job_type) == job_type)
        legacy_query = legacy_query.where(_legacy_job_type_expr() == job_type)
    if status:
        job_query = job_query.where(sql_attr(BackgroundJob.status) == status)
        legacy_query = legacy_query.where(_legacy_status_expr() == status)
    if source:
        job_query = job_query.where(sql_attr(BackgroundJob.source) == source)
        legacy_query = legacy_query.where(literal("legacy") == source)
    if pattern:
        job_query = job_query.where(_job_search_expr(pattern))
        legacy_query = legacy_query.where(_legacy_search_expr(pattern))

    return union_all(job_query, legacy_query).subquery()


def _ordered_candidate_statement(
    candidate_subquery: Subquery,
) -> SQLModelSelect[_CandidateRow]:
    candidates = sql_attr(candidate_subquery).c
    return sa_select(
        candidates.row_kind,
        candidates.row_id,
        candidates.row_key,
        candidates.job_type,
        candidates.status,
        candidates.occurred_at,
        candidates.source,
    ).order_by(desc(candidates.occurred_at), desc(candidates.row_key))


def _candidate_from_row(row: Row[_CandidateRow]) -> _FeedCandidate:
    values = sql_attr(row)._mapping
    return _FeedCandidate(
        row_kind=values["row_kind"],
        row_id=_uuid_value(values["row_id"]),
        row_key=values["row_key"],
        job_type=values["job_type"],
        status=_status_value(values["status"]),
        occurred_at=values["occurred_at"],
        source=values["source"],
    )


def _fetch_jobs_by_id(session: Session, job_ids: Sequence[UUID]) -> dict[UUID, BackgroundJob]:
    if not job_ids:
        return {}
    jobs = session.exec(
        select(BackgroundJob).where(sql_attr(BackgroundJob.id).in_(list(job_ids)))
    ).all()
    return {job.id: job for job in jobs}


def _filter_options_for_candidates(
    session: Session,
    candidate_subquery: Subquery,
) -> OperationsFeedFilterOptions:
    candidates = sql_attr(candidate_subquery).c
    job_types = session.exec(
        sa_select(candidates.job_type).distinct().order_by(candidates.job_type)
    ).all()
    raw_statuses = session.exec(
        sa_select(candidates.status).distinct().order_by(candidates.status)
    ).all()
    sources = session.exec(
        sa_select(candidates.source)
        .where(candidates.source.is_not(None))
        .distinct()
        .order_by(candidates.source)
    ).all()

    return OperationsFeedFilterOptions(
        job_types=[row[0] for row in job_types],
        statuses=sorted(_status_value(row[0]) for row in raw_statuses),
        sources=[row[0] for row in sources],
    )


def _feed_output(export_run: ExportRun) -> OperationsFeedOutput:
    return OperationsFeedOutput(
        id=export_run.id,
        output_type=export_run.export_type,
        status=_output_status_value(export_run.status),
        persistence_target=export_run.persistence_target,
        artifact_path=export_run.artifact_path,
        content_hash=export_run.content_hash or None,
        size_bytes=export_run.size_bytes,
        previous_output_id=export_run.previous_export_run_id,
        error_text=export_run.error_text,
    )


def _job_feed_item(
    job: BackgroundJob,
    *,
    outputs: list[OperationsFeedOutput],
) -> OperationsFeedItem:
    return OperationsFeedItem(
        row_key=f"job:{job.id}",
        id=job.id,
        job_type=job.job_type,
        status=_status_value(job.status),
        occurred_at=job.scheduled_at,
        scheduled_at=job.scheduled_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        source=job.source,
        error_text=job.error_text,
        payload_json=job.payload_json,
        outputs=outputs,
        output_count=len(outputs),
        output_summary=_output_summary(outputs),
        is_legacy=False,
    )


def _legacy_job_type(export_run: ExportRun) -> str:
    return "pg_dump_backup" if export_run.export_type == "pg_dump_backup" else "exports"


def _legacy_export_feed_item(export_run: ExportRun) -> OperationsFeedItem:
    output = _feed_output(export_run)
    occurred_at = export_run.created_at
    return OperationsFeedItem(
        row_key=f"export_run:{export_run.id}",
        id=export_run.id,
        job_type=_legacy_job_type(export_run),
        status=_output_status_value(export_run.status),
        occurred_at=occurred_at,
        scheduled_at=occurred_at,
        started_at=occurred_at,
        finished_at=occurred_at,
        source="legacy",
        error_text=export_run.error_text,
        payload_json=None,
        outputs=[output],
        output_count=1,
        output_summary=_output_summary([output]),
        is_legacy=True,
    )


def _feed_items_for_candidates(
    session: Session,
    candidates: Sequence[_FeedCandidate],
) -> list[OperationsFeedItem]:
    job_ids = [candidate.row_id for candidate in candidates if candidate.row_kind == _KIND_JOB]
    legacy_export_ids = [
        candidate.row_id for candidate in candidates if candidate.row_kind == _KIND_LEGACY_EXPORT
    ]
    jobs_by_id = _fetch_jobs_by_id(session, job_ids)

    outputs_by_job_id: dict[UUID, list[OperationsFeedOutput]] = defaultdict(list)
    if job_ids:
        export_runs = session.exec(
            select(ExportRun)
            .where(sql_attr(ExportRun.background_job_id).in_(job_ids))
            .order_by(sql_attr(ExportRun.created_at).desc())
        ).all()
        for export_run in export_runs:
            if export_run.background_job_id is not None:
                outputs_by_job_id[export_run.background_job_id].append(_feed_output(export_run))

    legacy_exports_by_id: dict[UUID, ExportRun] = {}
    if legacy_export_ids:
        legacy_exports = session.exec(
            select(ExportRun).where(sql_attr(ExportRun.id).in_(legacy_export_ids))
        ).all()
        legacy_exports_by_id = {export_run.id: export_run for export_run in legacy_exports}

    items: list[OperationsFeedItem] = []
    for candidate in candidates:
        if candidate.row_kind == _KIND_JOB:
            job = jobs_by_id.get(candidate.row_id)
            if job is not None:
                items.append(
                    _job_feed_item(job, outputs=outputs_by_job_id.get(candidate.row_id, []))
                )
            continue
        export_run = legacy_exports_by_id.get(candidate.row_id)
        if export_run is not None:
            items.append(_legacy_export_feed_item(export_run))
    return items


def list_operations_feed_page(
    session: Session,
    *,
    job_type: str | None = None,
    status: str | None = None,
    source: str | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[OperationsFeedItem], int, OperationsFeedFilterOptions]:
    candidate_subquery = _candidate_subquery(
        job_type=job_type,
        status=status,
        source=source,
        search=search,
    )

    total_row = session.exec(sa_select(func.count()).select_from(candidate_subquery)).one()
    total = int(total_row[0])
    offset = max(0, (page - 1) * page_size)
    candidates = [
        _candidate_from_row(typing_cast(Row[_CandidateRow], row))
        for row in session.exec(
            _ordered_candidate_statement(candidate_subquery).offset(offset).limit(page_size)
        ).all()
    ]
    return (
        _feed_items_for_candidates(session, candidates),
        total,
        _filter_options_for_candidates(session, candidate_subquery),
    )
