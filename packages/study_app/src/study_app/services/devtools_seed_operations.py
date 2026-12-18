"""Devtools helpers for seeding export/job operational data."""

from __future__ import annotations

from datetime import timedelta

from sqlmodel import Session
from study_app.config import Settings
from study_app.models import BackgroundJob, ExportRun, ExportRunStatus, JobStatus, utcnow
from study_app.services.runtime_settings import JOB_TYPE_OVERDUE_SCAN


def seed_operations_artifacts(session: Session, *, settings: Settings) -> None:
    export_job = BackgroundJob(
        job_type="nightly_exports",
        status=JobStatus.SUCCEEDED,
        source="seed",
        payload_json={"source": "seed"},
        started_at=utcnow() - timedelta(minutes=4),
        finished_at=utcnow() - timedelta(minutes=3),
    )
    session.add(export_job)
    session.add(
        ExportRun(
            export_type="json_archive",
            status=ExportRunStatus.CREATED,
            artifact_path=str(settings.exports_dir / "seed-demo-archive.json"),
            content_hash="seed-demo-hash",
            size_bytes=128,
            background_job_id=export_job.id,
        )
    )
    session.add(
        BackgroundJob(
            job_type=JOB_TYPE_OVERDUE_SCAN,
            status=JobStatus.SUCCEEDED,
            source="seed",
            payload_json={"source": "seed"},
            started_at=utcnow() - timedelta(minutes=2),
            finished_at=utcnow() - timedelta(minutes=1),
        )
    )
