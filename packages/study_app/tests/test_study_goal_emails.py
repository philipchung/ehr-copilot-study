from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from threading import Barrier

from sqlmodel import Session, select
from study_app.models import (
    AdminNotification,
    BackgroundJob,
    Case,
    CaseClassification,
    CaseStatus,
    JobStatus,
    RaterService,
    RuntimeSettings,
    StudyBlock,
    StudyGoalEmailDelivery,
    StudyGoalEmailDeliveryStatus,
    StudyGoalMilestone,
    StudyRole,
    User,
    utcnow,
)
from study_app.services.email import (
    EmailDeliveryError,
    EmailSender,
    InMemoryEmailSender,
)
from study_app.services.jobs import enqueue_due_jobs
from study_app.services.runtime_settings import (
    JOB_TYPE_STUDY_GOAL_EMAIL_DISPATCH,
    get_or_create_runtime_settings_for_update,
)
from study_app.services.study_goal_emails import (
    dispatch_due_study_goal_emails,
    reconcile_study_goal_milestones,
    render_study_goal_email,
)
from study_app.services.study_goals import (
    StudyGoalSnapshot,
    build_study_goal_snapshots,
    reconcile_study_goals_at_startup,
)


class AlwaysFailingEmailSender(EmailSender):
    def send_message(
        self,
        *,
        kind: str,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str | None = None,
        message_id: str | None = None,
    ) -> None:
        raise EmailDeliveryError("SMTP is unavailable.")


class TransactionInspectingEmailSender(InMemoryEmailSender):
    def __init__(self, session: Session, outbox: list) -> None:
        super().__init__(outbox)
        self._session = session

    def send_message(
        self,
        *,
        kind: str,
        to_email: str,
        subject: str,
        text_body: str,
        html_body: str | None = None,
        message_id: str | None = None,
    ) -> None:
        assert not self._session.in_transaction()
        super().send_message(
            kind=kind,
            to_email=to_email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            message_id=message_id,
        )


def _seed_completed_anes_a_case(session: Session) -> RuntimeSettings:
    runtime = get_or_create_runtime_settings_for_update(session)
    runtime.component_1_goal_cases = 1
    runtime.component_2_goal_cases = 10
    runtime.component_3_goal_cases = 10
    runtime.component_4_goal_cases = 10
    session.add(runtime)

    block = session.exec(select(StudyBlock).order_by(StudyBlock.start_at)).first()
    assert block is not None
    rater = session.exec(select(User).where(User.username == "rater1")).one()
    session.add(
        Case(
            public_id_root=9_900_001,
            block_id=block.id,
            accrual_block_id=block.id,
            anes_a_user_id=rater.id,
            rater_service=RaterService.OR,
            patient_mrn="PHI-MRN-1",
            patient_first_name="Hidden",
            patient_last_name="Patient",
            patient_dob=date(1980, 1, 1),
            index_accrued_at=datetime.now(UTC),
            procedure_date=date.today(),
            case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
            surgical_specialty="General Surgery",
            procedure_name="Hidden procedure",
            status=CaseStatus.CASE_PHASE_1_READY,
        )
    )
    session.flush()
    return runtime


def test_goal_snapshots_and_reconciliation_are_canonical_and_idempotent(app_client) -> None:
    app, _client, settings = app_client
    with app.state.session_factory() as session:
        runtime = _seed_completed_anes_a_case(session)

        snapshots = build_study_goal_snapshots(session, settings=settings)
        assert [snapshot.key for snapshot in snapshots] == [
            "anes_a_accrual",
            "component_1_anes_b",
            "component_2_anes_a",
            "component_3_anes_c",
            "component_4_anes_d",
        ]
        assert snapshots[0].completed_count == 1
        assert snapshots[0].goal_count == 1
        assert snapshots[1].completed_count == 0

        first = reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="test_completion",
        )
        latch_updated_at = runtime.updated_at
        second = reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="test_repeat",
        )
        session.flush()

        assert first.milestone_created_count == 1
        assert first.delivery_created_count == 2
        assert first.dispatch_job is not None
        assert second.milestone_created_count == 0
        assert second.delivery_created_count == 0
        assert runtime.anes_a_goal_pause_goal_cases == 1
        assert runtime.updated_at == latch_updated_at
        assert len(session.exec(select(StudyGoalMilestone)).all()) == 1
        deliveries = session.exec(select(StudyGoalEmailDelivery)).all()
        assert len(deliveries) == 2
        assert len({delivery.normalized_recipient_email for delivery in deliveries}) == 2
        assert (
            len(
                session.exec(
                    select(BackgroundJob).where(
                        BackgroundJob.job_type == JOB_TYPE_STUDY_GOAL_EMAIL_DISPATCH
                    )
                ).all()
            )
            == 1
        )

        milestone = session.exec(select(StudyGoalMilestone)).one()
        persisted_json = json.dumps(milestone.progress_snapshot_json)
        rendered_text = "\n".join(delivery.text_body for delivery in deliveries)
        assert "PHI-MRN-1" not in persisted_json
        assert "Hidden procedure" not in persisted_json
        assert "PHI-MRN-1" not in rendered_text
        assert "Anes-A intake is paused" in rendered_text
        assert (
            "raise the Component 1 goal above the current completed count, then resume "
            "Anes-A intake in Admin."
        ) in rendered_text
        assert {delivery.subject for delivery in deliveries} == {
            "[ChatEHR Preop] Anes-A accrual goal reached: 1/1"
        }

        runtime.component_1_goal_cases = 2
        session.add(runtime)
        raised = reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="goal_raised",
        )
        assert raised.milestone_created_count == 0
        assert runtime.anes_a_goal_pause_goal_cases == 1

        block = session.exec(select(StudyBlock).order_by(StudyBlock.start_at)).first()
        assert block is not None
        rater = session.exec(select(User).where(User.username == "rater1")).one()
        session.add(
            Case(
                public_id_root=9_900_002,
                block_id=block.id,
                accrual_block_id=block.id,
                anes_a_user_id=rater.id,
                rater_service=RaterService.OR,
                patient_mrn="PHI-MRN-2",
                patient_first_name="Another",
                patient_last_name="Hidden",
                patient_dob=date(1980, 1, 1),
                index_accrued_at=datetime.now(UTC),
                procedure_date=date.today(),
                case_classification=CaseClassification.OUTPATIENT_ELECTIVE,
                surgical_specialty="General Surgery",
                procedure_name="Another hidden procedure",
                status=CaseStatus.CASE_PHASE_1_READY,
            )
        )
        session.flush()
        newly_reached = reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="increased_goal_reached",
        )
        session.flush()

        assert newly_reached.milestone_created_count == 1
        assert newly_reached.delivery_created_count == 2
        assert runtime.anes_a_goal_pause_goal_cases == 2
        assert len(session.exec(select(StudyGoalMilestone)).all()) == 2
        assert len(session.exec(select(StudyGoalEmailDelivery)).all()) == 4
        assert {
            delivery.subject for delivery in session.exec(select(StudyGoalEmailDelivery)).all()
        } == {
            "[ChatEHR Preop] Anes-A accrual goal reached: 1/1",
            "[ChatEHR Preop] Anes-A accrual goal reached: 2/2",
        }


def test_concurrent_goal_reconciliation_creates_one_milestone_and_recipient_set(
    app_client,
) -> None:
    app, _client, settings = app_client
    with app.state.session_factory() as session:
        _seed_completed_anes_a_case(session)
        session.commit()

    barrier = Barrier(2)

    def reconcile_in_session(source: str) -> tuple[int, int]:
        with app.state.session_factory() as session:
            barrier.wait()
            result = reconcile_study_goal_milestones(
                session,
                settings=settings,
                source=source,
            )
            session.commit()
            return result.milestone_created_count, result.delivery_created_count

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                reconcile_in_session,
                ("concurrent_completion_1", "concurrent_completion_2"),
            )
        )

    assert sum(result[0] for result in results) == 1
    assert sum(result[1] for result in results) == 2
    with app.state.session_factory() as session:
        assert len(session.exec(select(StudyGoalMilestone)).all()) == 1
        assert len(session.exec(select(StudyGoalEmailDelivery)).all()) == 2
        active_jobs = session.exec(
            select(BackgroundJob).where(
                BackgroundJob.job_type == JOB_TYPE_STUDY_GOAL_EMAIL_DISPATCH,
            )
        ).all()
        assert len(active_jobs) == 1


def test_startup_reconciliation_detects_preexisting_reached_goal(app_client) -> None:
    app, _client, settings = app_client
    with app.state.session_factory() as session:
        _seed_completed_anes_a_case(session)
        session.commit()

    reconcile_study_goals_at_startup(app.state.session_factory, settings=settings)

    with app.state.session_factory() as session:
        runtime = session.exec(select(RuntimeSettings)).one()
        milestone = session.exec(select(StudyGoalMilestone)).one()
        deliveries = session.exec(select(StudyGoalEmailDelivery)).all()
        assert runtime.anes_a_goal_pause_goal_cases == 1
        assert milestone.goal_key == "anes_a_accrual"
        assert milestone.goal_value == 1
        assert len(deliveries) == 2


def test_disabled_notifications_backfill_deliveries_when_reenabled(app_client) -> None:
    app, _client, settings = app_client
    with app.state.session_factory() as session:
        runtime = _seed_completed_anes_a_case(session)
        runtime.study_goal_email_notifications_enabled = False
        session.add(runtime)

        disabled = reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="notifications_disabled",
        )
        session.flush()
        assert disabled.milestone_created_count == 1
        assert disabled.delivery_created_count == 2
        assert disabled.dispatch_job is None
        assert len(session.exec(select(StudyGoalEmailDelivery)).all()) == 2

        runtime.study_goal_email_notifications_enabled = True
        session.add(runtime)
        enabled = reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="notifications_reenabled",
        )
        session.flush()
        assert enabled.milestone_created_count == 0
        assert enabled.delivery_created_count == 0
        assert enabled.dispatch_job is not None


def test_all_role_component_milestones_queue_notifications(app_client, monkeypatch) -> None:
    app, _client, settings = app_client
    snapshots = (
        StudyGoalSnapshot("anes_a_accrual", "Anes-A accrual", None, StudyRole.A, 10, 10),
        StudyGoalSnapshot(
            "component_1_anes_b",
            "Component 1: Anes-B evaluation",
            1,
            StudyRole.B,
            10,
            10,
        ),
        StudyGoalSnapshot(
            "component_2_anes_a",
            "Component 2: Anes-A evaluation",
            2,
            StudyRole.A,
            5,
            5,
        ),
        StudyGoalSnapshot(
            "component_3_anes_c",
            "Component 3: Anes-C evaluation",
            3,
            StudyRole.C,
            5,
            5,
        ),
        StudyGoalSnapshot(
            "component_4_anes_d",
            "Component 4: Anes-D evaluation",
            4,
            StudyRole.D,
            5,
            5,
        ),
    )
    monkeypatch.setattr(
        "study_app.services.study_goal_emails.build_study_goal_snapshots",
        lambda session, settings=None: snapshots,
    )

    with app.state.session_factory() as session:
        result = reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="all_component_test",
        )
        session.flush()

        assert result.milestone_created_count == 5
        assert result.delivery_created_count == 10
        assert {row.goal_key for row in session.exec(select(StudyGoalMilestone)).all()} == {
            "anes_a_accrual",
            "component_1_anes_b",
            "component_2_anes_a",
            "component_3_anes_c",
            "component_4_anes_d",
        }


def test_lower_goal_never_weakens_existing_anes_a_pause_latch(app_client, monkeypatch) -> None:
    app, _client, settings = app_client
    current_goal = {"value": 200}

    def snapshots_for_current_goal(session, settings=None):
        goal = current_goal["value"]
        return (
            StudyGoalSnapshot(
                "anes_a_accrual",
                "Anes-A accrual",
                None,
                StudyRole.A,
                goal,
                goal,
            ),
            StudyGoalSnapshot(
                "component_1_anes_b",
                "Component 1: Anes-B evaluation",
                1,
                StudyRole.B,
                0,
                250,
            ),
            StudyGoalSnapshot(
                "component_2_anes_a",
                "Component 2: Anes-A evaluation",
                2,
                StudyRole.A,
                0,
                60,
            ),
            StudyGoalSnapshot(
                "component_3_anes_c",
                "Component 3: Anes-C evaluation",
                3,
                StudyRole.C,
                0,
                60,
            ),
            StudyGoalSnapshot(
                "component_4_anes_d",
                "Component 4: Anes-D evaluation",
                4,
                StudyRole.D,
                0,
                60,
            ),
        )

    monkeypatch.setattr(
        "study_app.services.study_goal_emails.build_study_goal_snapshots",
        snapshots_for_current_goal,
    )
    with app.state.session_factory() as session:
        runtime = get_or_create_runtime_settings_for_update(session)
        runtime.anes_a_goal_pause_goal_cases = 250
        session.add(runtime)

        reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="lower_goal_test",
        )
        assert runtime.anes_a_goal_pause_goal_cases == 250

        current_goal["value"] = 225
        reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="partial_raise_test",
        )
        assert runtime.anes_a_goal_pause_goal_cases == 250


def test_goal_email_retry_is_queued_when_global_scheduler_is_disabled(app_client) -> None:
    app, _client, settings = app_client
    with app.state.session_factory() as session:
        runtime = _seed_completed_anes_a_case(session)
        reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="scheduler_disabled_retry_test",
        )
        active_job = session.exec(
            select(BackgroundJob).where(
                BackgroundJob.job_type == JOB_TYPE_STUDY_GOAL_EMAIL_DISPATCH
            )
        ).one()
        active_job.status = JobStatus.SUCCEEDED
        runtime.scheduler_enabled = False
        session.add_all([active_job, runtime])
        session.commit()

        dispatch_due_study_goal_emails(
            session,
            settings=settings,
            email_sender=AlwaysFailingEmailSender(),
        )
        failed_delivery = session.exec(
            select(StudyGoalEmailDelivery).where(
                StudyGoalEmailDelivery.status == StudyGoalEmailDeliveryStatus.FAILED
            )
        ).first()
        assert failed_delivery is not None
        failed_delivery.next_attempt_at = utcnow()
        session.add(failed_delivery)
        session.commit()

        queued = enqueue_due_jobs(session, settings=settings)
        session.flush()
        assert [job.job_type for job in queued] == [JOB_TYPE_STUDY_GOAL_EMAIL_DISPATCH]


def test_dispatch_sends_rendered_deliveries(app_client) -> None:
    app, _client, settings = app_client
    outbox = []
    with app.state.session_factory() as session:
        _seed_completed_anes_a_case(session)
        reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="dispatch_test",
        )
        session.commit()

        result = dispatch_due_study_goal_emails(
            session,
            settings=settings,
            email_sender=TransactionInspectingEmailSender(session, outbox),
            commit_before_send=True,
        )
        session.commit()

        assert result.attempted_count == 2
        assert result.sent_count == 2
        assert result.failed_count == 0
        assert len(outbox) == 2
        assert all(message.kind == "study_goal_milestone" for message in outbox)
        assert {message.subject for message in outbox} == {
            "[ChatEHR Preop] Anes-A accrual goal reached: 1/1"
        }
        assert len({message.message_id for message in outbox}) == 2
        assert all(
            message.message_id is not None and message.message_id.startswith("<study-goal-")
            for message in outbox
        )
        assert all(
            "Aggregate study progress at detection" in message.text_body for message in outbox
        )
        assert all(
            "raise the Component 1 goal above the current completed count, then resume "
            "Anes-A intake in Admin." in message.text_body
            for message in outbox
        )
        deliveries = session.exec(select(StudyGoalEmailDelivery)).all()
        assert all(delivery.status == StudyGoalEmailDeliveryStatus.SENT for delivery in deliveries)


def test_dispatch_skips_recipient_who_is_no_longer_an_active_admin(app_client) -> None:
    app, _client, settings = app_client
    outbox = []
    with app.state.session_factory() as session:
        _seed_completed_anes_a_case(session)
        reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="recipient_revalidation_test",
        )
        admin = session.exec(select(User).where(User.username == "admin")).one()
        admin.is_active = False
        session.add(admin)
        session.commit()

        result = dispatch_due_study_goal_emails(
            session,
            settings=settings,
            email_sender=InMemoryEmailSender(outbox),
        )
        session.commit()

        assert result.sent_count == 1
        assert result.skipped_count == 1
        assert len(outbox) == 1
        deliveries = session.exec(select(StudyGoalEmailDelivery)).all()
        assert {delivery.status for delivery in deliveries} == {
            StudyGoalEmailDeliveryStatus.SENT,
            StudyGoalEmailDeliveryStatus.SKIPPED,
        }


def test_component_subject_uses_current_and_goal_counts() -> None:
    milestone = StudyGoalMilestone(
        goal_key="component_3_anes_c",
        goal_value=10,
        reached_count=12,
        progress_snapshot_json={
            "goals": [
                {
                    "key": "component_3_anes_c",
                    "label": "Component 3: Anes-C evaluation",
                    "study_component": 3,
                    "role": "C",
                    "completed_count": 12,
                    "goal_count": 10,
                }
            ]
        },
        trigger_source="test",
    )

    subject, body = render_study_goal_email(milestone)

    assert subject == "[ChatEHR Preop] Component 3 (Anes-C) goal reached: 12/10"
    assert "Component 3: Anes-C evaluation: 12 completed / 10 goal" in body
    assert "resume Anes-A intake" not in body


def test_dispatch_retries_and_creates_critical_notification_on_final_failure(
    app_client,
) -> None:
    app, _client, settings = app_client
    with app.state.session_factory() as session:
        _seed_completed_anes_a_case(session)
        reconcile_study_goal_milestones(
            session,
            settings=settings,
            source="failure_test",
        )
        deliveries = session.exec(
            select(StudyGoalEmailDelivery).order_by(StudyGoalEmailDelivery.recipient_email)
        ).all()
        deliveries[1].status = StudyGoalEmailDeliveryStatus.SENT
        deliveries[1].sent_at = utcnow()
        deliveries[1].next_attempt_at = None
        session.add(deliveries[1])
        session.commit()

        sender = AlwaysFailingEmailSender()
        for expected_attempt in range(1, 4):
            result = dispatch_due_study_goal_emails(
                session,
                settings=settings,
                email_sender=sender,
                commit_before_send=True,
            )
            assert result.failed_count == 1
            delivery = session.get(StudyGoalEmailDelivery, deliveries[0].id)
            assert delivery is not None
            assert delivery.attempt_count == expected_attempt
            if expected_attempt < 3:
                assert result.retry_scheduled_count == 1
                delivery.next_attempt_at = utcnow()
                session.add(delivery)
            else:
                assert result.retry_scheduled_count == 0
                assert delivery.next_attempt_at is None
            session.commit()

        notification = session.exec(
            select(AdminNotification).where(AdminNotification.category == "study_goal_email")
        ).one()
        assert notification.severity == "critical"
        assert notification.entity_type == "study_goal_email_delivery"
