"""Export routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session

from study_app.auth.deps import require_role
from study_app.config import Settings
from study_app.dependencies import get_app_settings, get_session
from study_app.models import BackgroundJob, ExportRunStatus, User, UserRole
from study_app.schemas_operations import ExportRunPageResponse, ExportRunSummary, JobSummary
from study_app.services.exports import list_export_runs_page
from study_app.services.jobs import enqueue_active_job_once
from study_app.services.runtime_settings import (
    JOB_TYPE_MANUAL_EXPORTS,
    JOB_TYPE_MANUAL_PG_DUMP_BACKUP,
    get_or_create_runtime_settings,
)
from study_app.workers.runner import dispatch_pending_jobs_in_background

router = APIRouter(prefix="/exports", tags=["exports"])


def _coerce_optional_uuid(raw_value: object) -> UUID | None:
    if raw_value is None:
        return None
    try:
        return UUID(str(raw_value))
    except (TypeError, ValueError):
        return None


def _queue_manual_job(
    session: Session,
    *,
    admin: User,
    job_type: str,
) -> BackgroundJob:
    return enqueue_active_job_once(
        session,
        job_type=job_type,
        payload={
            "source": "manual",
            "requested_by_user_id": str(admin.id),
        },
    )


@router.get("", response_model=ExportRunPageResponse)
def list_exports(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=50),
    export_type: str | None = Query(default=None),
    status: ExportRunStatus | None = Query(default=None),
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> ExportRunPageResponse:
    export_runs, total = list_export_runs_page(
        session,
        page=page,
        page_size=page_size,
        export_type=export_type.strip() if export_type else None,
        status=status,
    )
    return ExportRunPageResponse(
        items=[ExportRunSummary.model_validate(export_run) for export_run in export_runs],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=JobSummary, status_code=202)
def run_exports(
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> JobSummary:
    job = _queue_manual_job(session, admin=admin, job_type=JOB_TYPE_MANUAL_EXPORTS)
    session.commit()
    session.refresh(job)
    dispatch_pending_jobs_in_background(settings=settings)
    return JobSummary.model_validate(job)


@router.post("/pg-dump", response_model=JobSummary, status_code=202)
def run_pg_dump_now(
    admin: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
) -> JobSummary:
    runtime = get_or_create_runtime_settings(session, settings=settings)
    if not runtime.pg_dump_enabled:
        raise HTTPException(
            status_code=409,
            detail="pg_dump backups are disabled in runtime settings.",
        )
    job = _queue_manual_job(session, admin=admin, job_type=JOB_TYPE_MANUAL_PG_DUMP_BACKUP)
    session.commit()
    session.refresh(job)
    dispatch_pending_jobs_in_background(settings=settings)
    return JobSummary.model_validate(job)
