"""Job inspection routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import desc
from sqlmodel import Session, select

from study_app.auth.deps import require_role
from study_app.config import Settings
from study_app.dependencies import get_app_settings, get_session
from study_app.models import BackgroundJob, User, UserRole
from study_app.schemas_operations import JobSummary
from study_app.services.jobs import enqueue_active_job_once
from study_app.services.runtime_settings import JOB_TYPE_OVERDUE_SCAN
from study_app.sqltypes import sql_attr
from study_app.workers.runner import run_pending_jobs

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", response_model=list[JobSummary])
def list_jobs(
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> list[JobSummary]:
    jobs = list(
        session.exec(select(BackgroundJob).order_by(desc(sql_attr(BackgroundJob.created_at)))).all()
    )
    return [JobSummary.model_validate(job) for job in jobs]


@router.post("/overdue-scan", status_code=202)
def queue_overdue_scan(
    _: User = Depends(require_role(UserRole.ADMIN)),
    session: Session = Depends(get_session),
) -> dict[str, str]:
    enqueue_active_job_once(session, job_type=JOB_TYPE_OVERDUE_SCAN, payload={})
    session.commit()
    return {"status": "queued"}


@router.post("/run-pending")
def run_pending(
    _: User = Depends(require_role(UserRole.ADMIN)),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, int]:
    return {"processed": run_pending_jobs(settings=settings)}
