from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from uuid import UUID

import pytest
from sqlmodel import Session, select
from study_app.config import Settings
from study_app.models import (
    AdminNotification,
    BackgroundJob,
    Case,
    CaseClassification,
    CaseStatus,
    JobStatus,
    RaterService,
    RaterStatusEmailDelivery,
    RaterStatusEmailDeliveryStatus,
    RuntimeSettings,
    StudyBlock,
    StudyRole,
    SystemEvent,
    SystemEventType,
    Task,
    TaskStatus,
    TaskStep,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TaskWorkKind,
    User,
    UserNotificationPreference,
)
from study_app.schemas_auth import UserCreateRequest
from study_app.services.devtools_seed_users import load_seed_users_from_file
from study_app.services.email import EmailDeliveryError, EmailSender, InMemoryEmailSender
from study_app.services.jobs import enqueue_due_jobs
from study_app.services.rater_status_email_reports import (
    RATER_STATUS_EMAIL_KIND,
    build_rater_status_email_summary,
    render_rater_status_email,
)
from study_app.services.rater_status_emails import (
    AUTOMATIC_TRIGGER_SOURCE,
    MAX_DELIVERY_ATTEMPTS,
    dispatch_due_rater_status_emails,
    queue_current_week_rater_status_email_deliveries,
    queue_manual_rater_status_email_deliveries,
)
from study_app.services.runtime_settings import JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH
from study_app.services.users import create_user_account
from study_app.workers import runner

EXAMPLE_USERS_FILE = Path(__file__).resolve().parents[1] / "users" / "example.toml"


class FailingEmailSender(EmailSender):
    def send_message(
        self,
        *,
        kind: str,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str | None = None,
    ) -> None:
        del html_body
        raise EmailDeliveryError("smtp unavailable")


def _example_seed_users():
    return load_seed_users_from_file(EXAMPLE_USERS_FILE)


def _login(client, *, username: str = "admin", password: str = "admin-password") -> None:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text


def _seed_example_raters(
    session: Session,
    *,
    settings: Settings,
    opted_in_usernames: set[str] | None = None,
) -> dict[str, User]:
    opted_in_usernames = opted_in_usernames or set()
    users: dict[str, User] = {}
    for seed_user in _example_seed_users():
        if seed_user.username == "admin":
            continue
        existing = session.exec(select(User).where(User.username == seed_user.username)).first()
        if existing is None:
            existing = create_user_account(
                session,
                payload=UserCreateRequest(
                    username=seed_user.username,
                    email=seed_user.email,
                    display_name=seed_user.display_name,
                    password=seed_user.password,
                    roles=list(seed_user.roles),
                    active_secondary_review_pool=seed_user.active_secondary_review_pool,
                    weekly_rater_status_email_enabled=seed_user.username in opted_in_usernames,
                ),
                settings=settings,
            )
        preference = session.exec(
            select(UserNotificationPreference).where(
                UserNotificationPreference.user_id == existing.id
            )
        ).first()
        if preference is None:
            preference = UserNotificationPreference(user_id=existing.id)
        preference.weekly_rater_status_email_enabled = seed_user.username in opted_in_usernames
        session.add(preference)
        users[seed_user.username] = existing
    session.flush()
    return users


def _admin(session: Session) -> User:
    return session.exec(select(User).where(User.username == "admin")).one()


def _runtime(session: Session, *, study_time: datetime | None = None) -> RuntimeSettings:
    runtime = session.exec(select(RuntimeSettings)).first()
    if runtime is None:
        runtime = RuntimeSettings()
    if study_time is not None:
        runtime.study_time_override_utc = study_time
        runtime.study_time_changed_at_real_utc = datetime.now(UTC)
    session.add(runtime)
    session.flush()
    return runtime


def _default_block(session: Session) -> StudyBlock:
    return session.exec(select(StudyBlock).order_by(StudyBlock.start_at)).first()


def _new_case(
    session: Session,
    *,
    block: StudyBlock,
    anes_a_user_id: UUID,
    root: int,
) -> Case:
    case = Case(
        public_id_root=root,
        block_id=block.id,
        accrual_block_id=block.id,
        anes_a_user_id=anes_a_user_id,
        rater_service=RaterService.OR,
        patient_mrn=f"MRN-{root}",
        patient_first_name="Hidden",
        patient_last_name="Patient",
        patient_dob=date(1980, 1, 1),
        index_accrued_at=datetime(2030, 1, 1, tzinfo=UTC),
        procedure_date=date(2030, 1, 2),
        case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
        surgical_specialty="General Surgery",
        procedure_name="Hidden Procedure",
        status=CaseStatus.CASE_PHASE_2_ACTIVE,
    )
    session.add(case)
    session.flush()
    return case


def _add_task(
    session: Session,
    *,
    case: Case,
    block: StudyBlock,
    user: User,
    role: StudyRole,
    root: int,
    completed: bool,
    correction: bool = False,
) -> Task:
    del root
    completed_at = datetime(2030, 6, 15, 18, 0, tzinfo=UTC)
    task = Task(
        case_id=case.id,
        role=role,
        assignee_user_id=user.id,
        status=TaskStatus.TASK_LOCKED if completed else TaskStatus.TASK_ASSIGNED,
    )
    session.add(task)
    session.flush()
    artifact = TaskWorkArtifact(
        task_id=task.id,
        case_id=case.id,
        role=role,
        owner_user_id=user.id,
        status=TaskWorkArtifactStatus.LOCKED if completed else TaskWorkArtifactStatus.ACTIVE,
        work_kind=TaskWorkKind.RATER_CORRECTION if correction else TaskWorkKind.STANDARD,
        attribution_block_id=block.id,
        task_step=TaskStep.SUBMITTED if completed else TaskStep.TASK_STARTED,
        submitted_at=completed_at if completed else None,
        locked_at=completed_at if completed else None,
    )
    session.add(artifact)
    session.flush()
    task.current_work_artifact_id = artifact.id
    session.add(task)
    session.flush()
    return task


def _add_rater_counts_fixture(session: Session, *, user: User) -> None:
    block = _default_block(session)
    assert block is not None
    for index, (role, completed, correction) in enumerate(
        (
            (StudyRole.A, False, False),
            (StudyRole.B, False, False),
            (StudyRole.A, True, False),
            (StudyRole.B, True, False),
            (StudyRole.C, True, True),
        ),
        start=1,
    ):
        case = _new_case(
            session,
            block=block,
            anes_a_user_id=user.id,
            root=90_000 + index,
        )
        _add_task(
            session,
            case=case,
            block=block,
            user=user,
            role=role,
            root=90_000 + index,
            completed=completed,
            correction=correction,
        )


def _delivery(session: Session, user: User) -> RaterStatusEmailDelivery:
    return session.exec(
        select(RaterStatusEmailDelivery).where(RaterStatusEmailDelivery.user_id == user.id)
    ).one()


def test_example_users_file_contains_requested_rater_accounts() -> None:
    usernames = {seed_user.username for seed_user in _example_seed_users()}

    assert {"rater-a", "rater-b", "dual"}.issubset(usernames)


def test_rater_status_email_body_uses_current_aggregate_counts(app_client) -> None:
    app, _client, settings = app_client
    generated_at = datetime(2030, 6, 15, 20, 30, tzinfo=UTC)

    with app.state.session_factory() as session:
        users = _seed_example_raters(session, settings=settings)
        rater = users["rater-a"]
        _add_rater_counts_fixture(session, user=rater)
        session.commit()

    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater-a")).one()
        summary = build_rater_status_email_summary(
            session,
            user_id=rater.id,
            settings=settings,
            generated_at=generated_at,
        )
        subject, body, html_body = render_rater_status_email(summary)

    assert subject == "Your ChatEHR Preop rater status"
    assert "2030-06-15 13:30 PDT" in body
    assert "https://study.example.org" in body
    assert "Anes-A | 1 | 1" in body
    assert "Anes-B | 1 | 1" in body
    assert "Anes-C | 0 | 0" in body
    assert "Anes-D | 0 | 0" in body
    assert "Total | 2 | 2" in body
    assert "Completed totals are cumulative" not in body
    assert "Hidden" not in body
    assert "MRN-" not in body
    assert "<table" in html_body
    assert '<th scope="col"' in html_body
    assert "Anes-A" in html_body
    assert "Total" in html_body
    assert "Hidden" not in html_body
    assert "MRN-" not in html_body


def test_scheduled_delivery_coalesces_to_one_row_per_user_week(app_client) -> None:
    app, _client, settings = app_client
    now = datetime(2030, 6, 15, 20, 30, tzinfo=UTC)

    with app.state.session_factory() as session:
        runtime = _runtime(session, study_time=now)
        runtime.auto_rater_status_emails_enabled = True
        session.add(runtime)
        _seed_example_raters(session, settings=settings, opted_in_usernames={"rater-a", "dual"})
        first = queue_current_week_rater_status_email_deliveries(
            session,
            settings=settings,
            source=AUTOMATIC_TRIGGER_SOURCE,
            metadata={"publish": "1"},
        )
        second = queue_current_week_rater_status_email_deliveries(
            session,
            settings=settings,
            source=AUTOMATIC_TRIGGER_SOURCE,
            metadata={"publish": "2"},
        )
        session.commit()

    with app.state.session_factory() as session:
        deliveries = session.exec(select(RaterStatusEmailDelivery)).all()

    assert first.delivery_count == 2
    assert second.delivery_count == 0
    assert second.existing_count == 2
    assert len(deliveries) == 2
    assert all(
        delivery.period_start_local == date(2030, 6, 9)
        and delivery.period_end_local_exclusive == date(2030, 6, 16)
        for delivery in deliveries
    )
    assert all(len(delivery.trigger_sources_json) == 2 for delivery in deliveries)


def test_manual_delivery_sends_even_when_automation_is_disabled(app_client) -> None:
    app, _client, settings = app_client
    now = datetime(2030, 6, 15, 20, 30, tzinfo=UTC)
    outbox = []

    with app.state.session_factory() as session:
        users = _seed_example_raters(session, settings=settings, opted_in_usernames={"rater-a"})
        rater = users["rater-a"]
        _add_rater_counts_fixture(session, user=rater)
        runtime = _runtime(session, study_time=now)
        runtime.auto_rater_status_emails_enabled = False
        session.add(runtime)
        queue_manual_rater_status_email_deliveries(
            session,
            settings=settings,
            actor_user_id=_admin(session).id,
        )
        result = dispatch_due_rater_status_emails(
            session,
            settings=settings,
            email_sender=InMemoryEmailSender(outbox),
        )
        session.commit()

    assert result.sent_count == 1
    assert len(outbox) == 1
    assert outbox[0].kind == RATER_STATUS_EMAIL_KIND
    assert outbox[0].to_email == "demo+ratera@example.org"
    assert "Anes-A | 1 | 1" in outbox[0].text_body
    assert outbox[0].html_body is not None
    assert "<table" in outbox[0].html_body
    assert "<td" in outbox[0].html_body

    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater-a")).one()
        delivery = _delivery(session, rater)
        assert delivery.status == RaterStatusEmailDeliveryStatus.SENT
        assert delivery.sent_at is not None
        assert delivery.subject == "Your ChatEHR Preop rater status"
        assert delivery.text_body is not None
        assert "2030-06-15 13:30 PDT" in delivery.text_body


def test_admin_route_queues_manual_rater_status_email_job(app_client) -> None:
    app, client, settings = app_client
    _login(client)

    with app.state.session_factory() as session:
        _seed_example_raters(session, settings=settings, opted_in_usernames={"rater-a"})
        session.commit()

    response = client.post("/api/admin/operations/rater-status-emails/send")

    assert response.status_code == 202, response.text
    payload = response.json()
    assert payload["delivery_count"] == 1
    assert payload["created_count"] == 1
    assert payload["job"]["job_type"] == JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH

    with app.state.session_factory() as session:
        assert len(session.exec(select(RaterStatusEmailDelivery)).all()) == 1
        job = session.exec(
            select(BackgroundJob).where(
                BackgroundJob.job_type == JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH
            )
        ).one()
        assert str(getattr(job.status, "value", job.status)) == "pending"


def test_automatic_delivery_is_skipped_when_global_setting_is_disabled(app_client) -> None:
    app, _client, settings = app_client
    now = datetime(2030, 6, 15, 20, 30, tzinfo=UTC)
    outbox = []

    with app.state.session_factory() as session:
        runtime = _runtime(session, study_time=now)
        runtime.auto_rater_status_emails_enabled = True
        session.add(runtime)
        users = _seed_example_raters(session, settings=settings, opted_in_usernames={"rater-a"})
        rater = users["rater-a"]
        queue_current_week_rater_status_email_deliveries(
            session,
            settings=settings,
            source=AUTOMATIC_TRIGGER_SOURCE,
            metadata={"publish": "1"},
        )
        delivery = _delivery(session, rater)
        delivery.not_before = datetime(2020, 1, 1, tzinfo=UTC)
        delivery.next_attempt_at = datetime(2020, 1, 1, tzinfo=UTC)
        runtime.auto_rater_status_emails_enabled = False
        result = dispatch_due_rater_status_emails(
            session,
            settings=settings,
            email_sender=InMemoryEmailSender(outbox),
        )
        session.commit()

    assert result.skipped_count == 1
    assert outbox == []

    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater-a")).one()
        delivery = _delivery(session, rater)
        assert delivery.status == RaterStatusEmailDeliveryStatus.SKIPPED
        assert delivery.error_text == "Automated rater status emails are disabled."


def test_same_week_automatic_delivery_reactivates_after_skipped_row(app_client) -> None:
    app, _client, settings = app_client
    now = datetime(2030, 6, 15, 20, 30, tzinfo=UTC)

    with app.state.session_factory() as session:
        runtime = _runtime(session, study_time=now)
        runtime.auto_rater_status_emails_enabled = True
        session.add(runtime)
        users = _seed_example_raters(session, settings=settings, opted_in_usernames={"rater-a"})
        rater = users["rater-a"]
        queue_current_week_rater_status_email_deliveries(
            session,
            settings=settings,
            source=AUTOMATIC_TRIGGER_SOURCE,
            metadata={"publish": "1"},
        )
        delivery = _delivery(session, rater)
        delivery.not_before = datetime(2020, 1, 1, tzinfo=UTC)
        delivery.next_attempt_at = datetime(2020, 1, 1, tzinfo=UTC)
        runtime.auto_rater_status_emails_enabled = False
        dispatch_due_rater_status_emails(
            session,
            settings=settings,
            email_sender=InMemoryEmailSender([]),
        )
        assert _delivery(session, rater).status == RaterStatusEmailDeliveryStatus.SKIPPED

        runtime.auto_rater_status_emails_enabled = True
        result = queue_current_week_rater_status_email_deliveries(
            session,
            settings=settings,
            source=AUTOMATIC_TRIGGER_SOURCE,
            metadata={"publish": "2"},
        )
        session.commit()

    assert result.delivery_count == 1
    assert result.reactivated_count == 1
    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater-a")).one()
        delivery = _delivery(session, rater)
        assert delivery.status == RaterStatusEmailDeliveryStatus.PENDING
        assert delivery.attempt_count == 0
        assert delivery.error_text is None


def test_scheduler_retries_manual_delivery_when_automation_disabled(app_client) -> None:
    app, _client, settings = app_client
    now = datetime(2030, 6, 15, 20, 30, tzinfo=UTC)

    with app.state.session_factory() as session:
        runtime = _runtime(session, study_time=now)
        runtime.auto_rater_status_emails_enabled = False
        session.add(runtime)
        users = _seed_example_raters(session, settings=settings, opted_in_usernames={"rater-a"})
        rater = users["rater-a"]
        queue_manual_rater_status_email_deliveries(
            session,
            settings=settings,
            actor_user_id=_admin(session).id,
        )
        result = dispatch_due_rater_status_emails(
            session,
            settings=settings,
            email_sender=FailingEmailSender(),
        )
        assert result.failed_count == 1
        delivery = _delivery(session, rater)
        delivery.next_attempt_at = datetime(2020, 1, 1, tzinfo=UTC)
        session.add(delivery)
        for job in session.exec(select(BackgroundJob)).all():
            job.status = JobStatus.FAILED
            session.add(job)

        jobs = enqueue_due_jobs(session, settings=settings)
        session.commit()

    assert any(job.job_type == JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH for job in jobs)


def test_scheduler_reconciles_delivery_rows_after_assignment_publish_event(app_client) -> None:
    app, _client, settings = app_client
    now = datetime(2030, 6, 15, 20, 30, tzinfo=UTC)

    with app.state.session_factory() as session:
        runtime = _runtime(session, study_time=now)
        runtime.auto_rater_status_emails_enabled = True
        session.add(runtime)
        _seed_example_raters(session, settings=settings, opted_in_usernames={"rater-a"})
        session.add(
            SystemEvent(
                event_type=SystemEventType.ASSIGNMENTS_PUBLISHED,
                actor_user_id=_admin(session).id,
                occurred_at=now,
                payload_json={
                    "assignment_count": 3,
                    "accepted_version_id": "accepted-1",
                },
            )
        )

        jobs = enqueue_due_jobs(session, settings=settings)
        session.commit()

    assert not any(job.job_type == JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH for job in jobs)
    with app.state.session_factory() as session:
        deliveries = session.exec(select(RaterStatusEmailDelivery)).all()
        assert len(deliveries) == 1
        assert deliveries[0].status == RaterStatusEmailDeliveryStatus.PENDING
        assert deliveries[0].trigger_sources_json[0]["metadata"]["source"] == (
            "assignment_publish_event"
        )


def test_dispatch_failure_records_retry_metadata_and_notification(app_client) -> None:
    app, _client, settings = app_client
    now = datetime(2030, 6, 15, 20, 30, tzinfo=UTC)

    with app.state.session_factory() as session:
        runtime = _runtime(session, study_time=now)
        runtime.auto_rater_status_emails_enabled = True
        session.add(runtime)
        users = _seed_example_raters(session, settings=settings, opted_in_usernames={"rater-a"})
        rater = users["rater-a"]
        queue_current_week_rater_status_email_deliveries(
            session,
            settings=settings,
            source=AUTOMATIC_TRIGGER_SOURCE,
            metadata={"publish": "1"},
        )
        delivery = _delivery(session, rater)
        delivery.not_before = datetime(2020, 1, 1, tzinfo=UTC)
        delivery.next_attempt_at = datetime(2020, 1, 1, tzinfo=UTC)
        delivery.attempt_count = MAX_DELIVERY_ATTEMPTS - 1
        result = dispatch_due_rater_status_emails(
            session,
            settings=settings,
            email_sender=FailingEmailSender(),
        )
        session.commit()

    assert result.attempted_count == 1
    assert result.failed_count == 1

    with app.state.session_factory() as session:
        rater = session.exec(select(User).where(User.username == "rater-a")).one()
        delivery = _delivery(session, rater)
        assert delivery.status == RaterStatusEmailDeliveryStatus.FAILED
        assert delivery.attempt_count == MAX_DELIVERY_ATTEMPTS
        assert delivery.last_attempt_at is not None
        assert delivery.next_attempt_at is None
        assert delivery.error_text == "smtp unavailable"
        notifications = session.exec(select(AdminNotification)).all()
        assert any(
            notification.category == "rater_status_email"
            and notification.entity_id == str(delivery.id)
            for notification in notifications
        )


def test_worker_processes_rater_status_email_dispatch_job(
    app_client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, _client, settings = app_client
    outbox = []

    with app.state.session_factory() as session:
        _seed_example_raters(session, settings=settings, opted_in_usernames={"rater-a"})
        queue_manual_rater_status_email_deliveries(
            session,
            settings=settings,
            actor_user_id=_admin(session).id,
        )
        session.commit()

    monkeypatch.setattr(
        runner,
        "build_email_sender",
        lambda settings, *, outbox: InMemoryEmailSender(outbox),
    )
    monkeypatch.setattr(
        runner,
        "dispatch_due_rater_status_emails",
        lambda session, *, settings, email_sender: dispatch_due_rater_status_emails(
            session,
            settings=settings,
            email_sender=InMemoryEmailSender(outbox),
        ),
    )

    processed = runner.run_pending_jobs(settings=settings)

    assert processed >= 1
    assert len(outbox) == 1
    with app.state.session_factory() as session:
        jobs = session.exec(
            select(BackgroundJob).where(
                BackgroundJob.job_type == JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH
            )
        ).all()
        assert len(jobs) == 1
        assert str(getattr(jobs[0].status, "value", jobs[0].status)) == "succeeded"
        deliveries = session.exec(select(RaterStatusEmailDelivery)).all()
        assert len(deliveries) == 1
        assert deliveries[0].status == RaterStatusEmailDeliveryStatus.SENT


def test_admin_manual_route_queues_rater_status_email_job(app_client) -> None:
    app, client, settings = app_client

    with app.state.session_factory() as session:
        _seed_example_raters(session, settings=settings, opted_in_usernames={"rater-a"})
        session.commit()

    _login(client, username="admin", password="admin-password")
    response = client.post("/api/admin/operations/rater-status-emails/send")

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["delivery_count"] == 1
    assert body["created_count"] == 1
    assert body["job"]["job_type"] == JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH

    with app.state.session_factory() as session:
        deliveries = session.exec(select(RaterStatusEmailDelivery)).all()
        assert len(deliveries) == 1
        jobs = session.exec(
            select(BackgroundJob).where(
                BackgroundJob.job_type == JOB_TYPE_RATER_STATUS_EMAIL_DISPATCH
            )
        ).all()
        assert len(jobs) == 1
