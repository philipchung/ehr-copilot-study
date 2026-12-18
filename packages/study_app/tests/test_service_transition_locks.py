from __future__ import annotations

import time
from contextlib import contextmanager
from datetime import UTC, datetime
from threading import Event, Thread
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlmodel import select
from study_app.domain_errors import DomainConflictError
from study_app.models import StudyRole, User
from study_app.schemas_operations import (
    AnesAIntakeControlUpdateRequest,
    StudyClockReconciliationSummary,
)
from study_app.schemas_workflow import TaskEditLeaseIdentity
from study_app.services import study_clock
from study_app.services.admin.blocks import set_anes_a_intake_control
from study_app.services.intake_lifecycle_lock import intake_lifecycle_lock
from study_app.services.runtime_settings import get_or_create_runtime_settings
from study_app.services.transitions import anes_a_workflow, task_progression


def test_submit_task_uses_intake_lifecycle_lock_for_anes_a(monkeypatch) -> None:
    session = object()
    actor = object()
    payload = object()
    task = SimpleNamespace(role=StudyRole.A)
    expected = object()
    events: list[str] = []
    held = False

    @contextmanager
    def recording_lock(lock_session):
        nonlocal held
        assert lock_session is session
        events.append("enter")
        held = True
        try:
            yield
        finally:
            held = False
            events.append("exit")

    def submit_inside_lock(call_session, *, task, actor, payload):
        assert call_session is session
        assert task.role == StudyRole.A
        assert held is True
        return expected

    monkeypatch.setattr(task_progression, "intake_lifecycle_lock", recording_lock)
    monkeypatch.setattr(task_progression, "_submit_task", submit_inside_lock)

    result = task_progression.submit_task(
        session,
        task=task,
        actor=actor,
        payload=payload,
    )

    assert result is expected
    assert events == ["enter", "exit"]


def test_submit_task_skips_intake_lifecycle_lock_for_secondary_roles(monkeypatch) -> None:
    session = object()
    actor = object()
    payload = object()
    task = SimpleNamespace(role=StudyRole.B)
    expected = object()

    def fail_lock(_session):
        raise AssertionError("secondary submit should not take the intake lifecycle lock")

    def submit_without_lock(call_session, *, task, actor, payload):
        assert call_session is session
        assert task.role == StudyRole.B
        return expected

    monkeypatch.setattr(task_progression, "intake_lifecycle_lock", fail_lock)
    monkeypatch.setattr(task_progression, "_submit_task", submit_without_lock)

    result = task_progression.submit_task(
        session,
        task=task,
        actor=actor,
        payload=payload,
    )

    assert result is expected


def test_complete_chat_ehr_chart_review_uses_intake_lifecycle_lock(monkeypatch) -> None:
    session = object()
    settings = object()
    actor = object()
    form_payload: dict[str, object] = {}
    task = SimpleNamespace(role=StudyRole.A)
    expected_lease_identity = TaskEditLeaseIdentity(
        client_device_id="device-test",
        client_session_id="session-test",
        tab_instance_id="tab-test",
        task_work_artifact_id=uuid4(),
    )
    expected = (True, False)
    events: list[str] = []
    held = False

    @contextmanager
    def recording_lock(lock_session):
        nonlocal held
        assert lock_session is session
        events.append("enter")
        held = True
        try:
            yield
        finally:
            held = False
            events.append("exit")

    def complete_inside_lock(
        call_session,
        *,
        settings,
        task,
        actor,
        form_payload,
        lease_identity,
        expected_draft_version=None,
        expected_base_final_version,
        timer_snapshot=None,
        lease_validation_mode="live",
    ):
        assert call_session is session
        assert task.role == StudyRole.A
        assert held is True
        assert expected_draft_version == 3
        assert expected_base_final_version == 0
        assert lease_identity == expected_lease_identity
        assert timer_snapshot is None
        assert lease_validation_mode == "live"
        return expected

    monkeypatch.setattr(anes_a_workflow, "intake_lifecycle_lock", recording_lock)
    monkeypatch.setattr(
        anes_a_workflow,
        "_complete_chat_ehr_chart_review",
        complete_inside_lock,
    )

    result = anes_a_workflow.complete_chat_ehr_chart_review(
        session,
        settings=settings,
        task=task,
        actor=actor,
        form_payload=form_payload,
        lease_identity=expected_lease_identity,
        expected_draft_version=3,
        expected_base_final_version=0,
    )

    assert result == expected
    assert events == ["enter", "exit"]


def test_complete_chat_ehr_chart_review_rejects_non_anes_a_without_lock(monkeypatch) -> None:
    session = object()
    task = SimpleNamespace(role=StudyRole.B)

    def fail_lock(_session):
        raise AssertionError("non-Anes-A ChatEHR completion should not lock")

    def fail_complete(*args, **kwargs):
        raise AssertionError("non-Anes-A ChatEHR completion should not run")

    monkeypatch.setattr(anes_a_workflow, "intake_lifecycle_lock", fail_lock)
    monkeypatch.setattr(anes_a_workflow, "_complete_chat_ehr_chart_review", fail_complete)

    with pytest.raises(DomainConflictError):
        anes_a_workflow.complete_chat_ehr_chart_review(
            session,
            settings=object(),
            task=task,
            actor=object(),
            form_payload={},
            lease_identity=TaskEditLeaseIdentity(
                client_device_id="device-test",
                client_session_id="session-test",
                tab_instance_id="tab-test",
                task_work_artifact_id=uuid4(),
            ),
            expected_base_final_version=0,
        )


def test_set_study_clock_locks_before_runtime_write(monkeypatch) -> None:
    session = SimpleNamespace(add=lambda *_args, **_kwargs: None, flush=lambda: None)
    settings = SimpleNamespace(environment="test")
    runtime = SimpleNamespace(study_time_override_utc=None)
    target = datetime(2030, 1, 2, 12, 0, tzinfo=UTC)
    events: list[str] = []
    held = False

    @contextmanager
    def recording_lock(lock_session):
        nonlocal held
        assert lock_session is session
        events.append("lock_enter")
        held = True
        try:
            yield
        finally:
            held = False
            events.append("lock_exit")

    def runtime_for_update(call_session):
        assert call_session is session
        assert held is True
        events.append("runtime")
        return runtime

    def reconcile(call_session, *, settings, actor_user_id):
        assert call_session is session
        assert held is True
        assert actor_user_id is None
        events.append("reconcile")
        return StudyClockReconciliationSummary()

    monkeypatch.setattr(study_clock, "intake_lifecycle_lock", recording_lock)
    monkeypatch.setattr(
        study_clock,
        "get_or_create_runtime_settings_for_update",
        runtime_for_update,
    )
    monkeypatch.setattr(study_clock, "now", lambda *args, **kwargs: target)
    monkeypatch.setattr(study_clock, "real_now_utc", lambda: target)
    monkeypatch.setattr(study_clock, "_reconcile_locked", reconcile)
    monkeypatch.setattr(study_clock, "log_system_event", lambda *args, **kwargs: None)

    study_clock.set_study_clock(
        session,
        override_utc=target,
        actor_user_id=None,
        reason="test",
        settings=settings,
    )

    assert events == ["lock_enter", "runtime", "reconcile", "lock_exit"]


def test_advance_study_clock_reads_current_time_under_lifecycle_lock(monkeypatch) -> None:
    session = SimpleNamespace(add=lambda *_args, **_kwargs: None, flush=lambda: None)
    settings = SimpleNamespace(environment="test")
    current = datetime(2030, 1, 2, 12, 0, tzinfo=UTC)
    events: list[str] = []
    held = False

    @contextmanager
    def recording_lock(lock_session):
        nonlocal held
        assert lock_session is session
        events.append("lock_enter")
        held = True
        try:
            yield
        finally:
            held = False
            events.append("lock_exit")

    def current_time(call_session, *, settings, runtime=None):
        assert call_session is session
        assert held is True
        events.append("now")
        return current if runtime is None else current + time_delta

    time_delta = datetime(2030, 1, 2, 13, 0, tzinfo=UTC) - current
    monkeypatch.setattr(study_clock, "intake_lifecycle_lock", recording_lock)
    monkeypatch.setattr(study_clock, "now", current_time)
    monkeypatch.setattr(
        study_clock,
        "get_or_create_runtime_settings_for_update",
        lambda *args, **kwargs: SimpleNamespace(study_time_override_utc=current),
    )
    monkeypatch.setattr(study_clock, "real_now_utc", lambda: current)
    monkeypatch.setattr(
        study_clock,
        "_reconcile_locked",
        lambda *args, **kwargs: StudyClockReconciliationSummary(),
    )
    monkeypatch.setattr(study_clock, "log_system_event", lambda *args, **kwargs: None)

    study_clock.advance_study_clock(
        session,
        minutes=60,
        actor_user_id=None,
        reason="test",
        settings=settings,
    )

    assert events == ["lock_enter", "now", "now", "lock_exit"]


def test_study_wide_intake_control_waits_for_real_intake_lifecycle_lock(app_client) -> None:
    app, _client, settings = app_client
    session_factory = app.state.session_factory

    with session_factory() as session:
        if session.get_bind().dialect.name != "postgresql":
            pytest.skip("PostgreSQL advisory lock blocking is not available for this dialect.")
        runtime = get_or_create_runtime_settings(session, settings=settings)
        runtime.future_auto_created_blocks_intake_enabled = False
        session.add(runtime)
        session.commit()

    thread_started = Event()
    thread_finished = Event()
    thread_errors: list[Exception] = []

    def open_intake_in_thread() -> None:
        try:
            with session_factory() as thread_session:
                admin = thread_session.exec(select(User).where(User.username == "admin")).one()
                thread_started.set()
                set_anes_a_intake_control(
                    thread_session,
                    payload=AnesAIntakeControlUpdateRequest(
                        intake_enabled=True,
                        reason=f"Open intake from contention test {uuid4()}",
                    ),
                    actor=admin,
                    settings=settings,
                )
                thread_session.commit()
        except Exception as exc:  # pragma: no cover
            thread_errors.append(exc)
        finally:
            thread_finished.set()

    with session_factory() as locked_session:
        with intake_lifecycle_lock(locked_session):
            worker = Thread(
                target=open_intake_in_thread,
                name=f"intake-lock-{uuid4().hex[:8]}",
            )
            worker.start()
            assert thread_started.wait(timeout=1.0)
            time.sleep(0.2)

            with session_factory() as inspect_session:
                runtime = get_or_create_runtime_settings(inspect_session, settings=settings)
                assert runtime.future_auto_created_blocks_intake_enabled is False
            assert not thread_finished.is_set()
            locked_session.commit()

        worker.join(timeout=2.0)

    assert thread_finished.is_set()
    assert thread_errors == []
    with session_factory() as session:
        runtime = get_or_create_runtime_settings(session, settings=settings)
        assert runtime.future_auto_created_blocks_intake_enabled is True
