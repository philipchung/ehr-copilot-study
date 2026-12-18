from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
import study_app.services.task_edit_leases as task_edit_leases
from sqlmodel import select
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    AssignmentOwnershipEndReason,
    StudyRole,
    Task,
    TaskWorkArtifact,
    TaskWorkEditLease,
    User,
)
from study_app.schemas_workflow import TaskEditLeaseIdentity
from study_app.services.task_ownership import close_task_ownership

from .api_helpers import (
    _anes_task,
    _case_create_payload,
    _login,
    _manual_chart_review_payload,
    _post_task_workflow_command,
    _task_draft_version_for_case_role,
    _task_public_id_for,
    _workflow_command_payload,
)


def _identity(
    *,
    device: str = "device-1",
    session: str = "session-1",
    tab: str = "tab-1",
    task_work_artifact_id: str = "00000000-0000-0000-0000-000000000001",
) -> dict[str, str]:
    return {
        "client_device_id": device,
        "client_session_id": session,
        "tab_instance_id": tab,
        "task_work_artifact_id": task_work_artifact_id,
    }


def _with_generation(identity: dict[str, str], response) -> dict:
    lease = response.json()["lease"]
    return {**identity, "lease_generation": lease["lease_generation"]}


def _create_anes_a_task(app, client, *, mrn: str = "LEASE-1") -> str:
    _login(client, username="rater1", password="rater-password")
    response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn=mrn,
            procedure_date="2026-05-12",
            surgical_specialty="General Surgery",
            procedure_name=f"Lease test {mrn}",
        ),
    )
    assert response.status_code == 201, response.text
    case_id = response.json()["id"]
    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        return _task_public_id_for(session, task)


def _create_anes_a_case(app, client, *, mrn: str) -> tuple[str, str]:
    _login(client, username="rater1", password="rater-password")
    response = client.post(
        "/api/cases",
        json=_case_create_payload(
            patient_mrn=mrn,
            procedure_date="2026-05-12",
            surgical_specialty="General Surgery",
            procedure_name=f"Lease test {mrn}",
        ),
    )
    assert response.status_code == 201, response.text
    case_id = response.json()["id"]
    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, StudyRole.A)
        return case_id, _task_public_id_for(session, task)


def _current_artifact_id(app) -> str:
    with app.state.session_factory() as session:
        task = session.exec(select(Task)).first()
        assert task is not None
        assert task.current_work_artifact_id is not None
        return str(task.current_work_artifact_id)


def _case_role_artifact_id(app, *, case_id: str, role: StudyRole) -> str:
    with app.state.session_factory() as session:
        task = _anes_task(session, case_id, role)
        assert task.current_work_artifact_id is not None
        return str(task.current_work_artifact_id)


def _current_artifact_versions(app) -> tuple[int, int]:
    with app.state.session_factory() as session:
        task = session.exec(select(Task)).first()
        assert task is not None
        assert task.current_work_artifact_id is not None
        artifact = session.get(TaskWorkArtifact, task.current_work_artifact_id)
        assert artifact is not None
        return artifact.draft_version, artifact.final_version


def _draft_payload(app, lease_identity: dict[str, str]) -> dict:
    draft_version, final_version = _current_artifact_versions(app)
    return {
        "lease_identity": lease_identity,
        "draft_version": draft_version,
        "base_final_version": final_version,
        "plan_text": "Lease guarded draft",
        "form_json": {"manual_chart_review": {"sections": []}},
        "questionnaire_json": {},
    }


def _activity_payload(lease_identity: dict[str, str]) -> dict:
    event_id = str(uuid4())
    client_timestamp = datetime.now(UTC).isoformat()
    return {
        "lease_identity": lease_identity,
        "event_type": "TASK_STARTED",
        "task_work_artifact_id": lease_identity["task_work_artifact_id"],
        "raw_elapsed_seconds": 1,
        "system_active_seconds": 1,
        "activity_id": event_id,
        "client_event_id": event_id,
        "client_id": lease_identity["client_device_id"],
        "client_occurred_at": client_timestamp,
        "client_sent_at": client_timestamp,
        "client_sequence": 1,
        "client_session_id": lease_identity["client_session_id"],
        "metadata": {"timer_event": "started"},
    }


def _manual_chart_review_step_payload(app, case_id: str, lease_identity: dict[str, str]) -> dict:
    return {
        "lease_identity": lease_identity,
        "draft_version": _task_draft_version_for_case_role(
            app,
            case_id=case_id,
            role=StudyRole.A,
        ),
        "base_final_version": 0,
        "form_json": _manual_chart_review_payload(),
    }


def _initial_plan_step_payload(app, case_id: str, lease_identity: dict[str, str]) -> dict:
    return {
        **_manual_chart_review_step_payload(app, case_id, lease_identity),
        "form_json": {"manual_chart_review": _manual_chart_review_payload()},
        "plan_text": "Initial anesthetic plan",
    }


def _initial_plan_command_payload(
    app,
    client,
    task_id: str,
    case_id: str,
    lease_identity: dict[str, str],
) -> dict:
    step_payload = _initial_plan_step_payload(app, case_id, lease_identity)
    return _workflow_command_payload(
        client,
        app,
        task_id,
        command_id=f"lease-initial-plan-{uuid4()}",
        command_type="ANES_A_INITIAL_PLAN_COMPLETE",
        expected_draft_version=step_payload["draft_version"],
        form_json=step_payload["form_json"],
        lease_identity=lease_identity,
        plan_text=step_payload["plan_text"],
    )


def test_task_edit_lease_acquire_renew_and_release(app_client) -> None:
    app, client, _settings = app_client
    task_id = _create_anes_a_task(app, client, mrn="LEASE-LIFECYCLE")
    artifact_id = _current_artifact_id(app)
    owner = _identity(task_work_artifact_id=artifact_id)

    acquire_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=owner)
    assert acquire_response.status_code == 200, acquire_response.text
    acquired = acquire_response.json()
    assert acquired["ttl_seconds"] == 60
    assert acquired["lease"]["is_current_owner"] is True
    assert acquired["lease"]["is_expired"] is False
    assert acquired["lease"]["client_device_id"] == owner["client_device_id"]
    assert acquired["lease"]["lease_generation"] == 1

    same_owner_acquire_response = client.post(
        f"/api/tasks/{task_id}/edit-lease/acquire",
        json=owner,
    )
    assert same_owner_acquire_response.status_code == 200, same_owner_acquire_response.text
    same_owner_lease = same_owner_acquire_response.json()["lease"]
    assert same_owner_lease["id"] == acquired["lease"]["id"]
    assert same_owner_lease["is_current_owner"] is True
    assert same_owner_lease["takeover_count"] == 0
    assert same_owner_lease["lease_generation"] == 1
    owner_authority = _with_generation(owner, same_owner_acquire_response)

    same_owner_generated_acquire_response = client.post(
        f"/api/tasks/{task_id}/edit-lease/acquire",
        json=owner_authority,
    )
    assert same_owner_generated_acquire_response.status_code == 200, (
        same_owner_generated_acquire_response.text
    )
    assert same_owner_generated_acquire_response.json()["lease"]["is_current_owner"] is True
    assert same_owner_generated_acquire_response.json()["lease"]["lease_generation"] == 1

    get_response = client.get(f"/api/tasks/{task_id}/edit-lease")
    assert get_response.status_code == 200, get_response.text
    assert get_response.json()["lease"]["id"] == acquired["lease"]["id"]
    assert get_response.json()["lease"]["is_current_owner"] is False

    check_response = client.post(f"/api/tasks/{task_id}/edit-lease/check", json=owner)
    assert check_response.status_code == 200, check_response.text
    assert check_response.json()["lease"]["id"] == acquired["lease"]["id"]
    assert check_response.json()["lease"]["is_current_owner"] is True

    non_owner_check_response = client.post(
        f"/api/tasks/{task_id}/edit-lease/check",
        json=_identity(tab="tab-other", task_work_artifact_id=artifact_id),
    )
    assert non_owner_check_response.status_code == 200, non_owner_check_response.text
    assert non_owner_check_response.json()["lease"]["is_current_owner"] is False

    renew_response = client.post(f"/api/tasks/{task_id}/edit-lease/renew", json=owner_authority)
    assert renew_response.status_code == 200, renew_response.text
    assert renew_response.json()["lease"]["is_current_owner"] is True
    renewed_authority = _with_generation(owner, renew_response)

    release_response = client.post(
        f"/api/tasks/{task_id}/edit-lease/release",
        json=renewed_authority,
    )
    assert release_response.status_code == 200, release_response.text
    assert release_response.json()["lease"]["is_expired"] is True
    assert release_response.json()["lease"]["is_current_owner"] is False

    expired_renew_response = client.post(
        f"/api/tasks/{task_id}/edit-lease/renew",
        json=renewed_authority,
    )
    assert expired_renew_response.status_code == 409, expired_renew_response.text
    assert expired_renew_response.json()["detail"] == "Task edit lease has expired."


def test_task_edit_lease_release_requires_generation(app_client) -> None:
    app, client, _settings = app_client
    task_id = _create_anes_a_task(app, client, mrn="LEASE-RELEASE-GENERATION")
    artifact_id = _current_artifact_id(app)
    owner = _identity(task_work_artifact_id=artifact_id)

    acquire_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=owner)
    assert acquire_response.status_code == 200, acquire_response.text

    release_response = client.post(f"/api/tasks/{task_id}/edit-lease/release", json=owner)
    assert release_response.status_code == 409, release_response.text
    assert release_response.json()["detail"] == "Task edit lease generation is required."


def test_task_edit_lease_stale_same_owner_release_does_not_expire_fresh_generation(
    app_client,
) -> None:
    app, client, _settings = app_client
    task_id = _create_anes_a_task(app, client, mrn="LEASE-STALE-RELEASE")
    artifact_id = _current_artifact_id(app)
    owner = _identity(task_work_artifact_id=artifact_id)

    acquire_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=owner)
    assert acquire_response.status_code == 200, acquire_response.text
    stale_authority = _with_generation(owner, acquire_response)
    stale_acquired_at = "2026-05-11T00:00:00Z"
    with app.state.session_factory() as session:
        lease = session.exec(select(TaskWorkEditLease)).one()
        lease.acquired_at = datetime(2026, 5, 11, tzinfo=UTC)
        session.add(lease)
        session.commit()

    same_owner_acquire_response = client.post(
        f"/api/tasks/{task_id}/edit-lease/acquire",
        json=owner,
    )
    assert same_owner_acquire_response.status_code == 200, same_owner_acquire_response.text
    fresh_lease = same_owner_acquire_response.json()["lease"]
    assert fresh_lease["acquired_at"] != stale_acquired_at
    assert fresh_lease["lease_generation"] == stale_authority["lease_generation"]
    assert fresh_lease["is_expired"] is False

    stale_release_response = client.post(
        f"/api/tasks/{task_id}/edit-lease/release",
        json={**stale_authority, "lease_acquired_at": stale_acquired_at},
    )
    assert stale_release_response.status_code == 409, stale_release_response.text
    assert (
        stale_release_response.json()["detail"]
        == "Task edit lease acquisition timestamp does not match."
    )

    check_response = client.post(f"/api/tasks/{task_id}/edit-lease/check", json=owner)
    assert check_response.status_code == 200, check_response.text
    assert check_response.json()["lease"]["acquired_at"] == fresh_lease["acquired_at"]
    assert check_response.json()["lease"]["is_current_owner"] is True
    assert check_response.json()["lease"]["is_expired"] is False


def test_task_edit_lease_blocks_competing_session_and_audits_takeover(app_client) -> None:
    app, client, _settings = app_client
    task_id = _create_anes_a_task(app, client, mrn="LEASE-TAKEOVER")
    artifact_id = _current_artifact_id(app)
    first_owner = _identity(tab="tab-1", task_work_artifact_id=artifact_id)
    next_owner = _identity(tab="tab-2", task_work_artifact_id=artifact_id)

    acquire_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=first_owner)
    assert acquire_response.status_code == 200, acquire_response.text
    acquired_generation = acquire_response.json()["lease"]["lease_generation"]

    competing_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=next_owner)
    assert competing_response.status_code == 409, competing_response.text
    assert competing_response.json()["detail"] == (
        "Task edit lease is currently held by another session."
    )

    takeover_response = client.post(
        f"/api/tasks/{task_id}/edit-lease/takeover",
        json={
            **next_owner,
            "lease_generation": acquired_generation,
            "takeover_reason": "Opened from another tab",
        },
    )
    assert takeover_response.status_code == 200, takeover_response.text
    lease = takeover_response.json()["lease"]
    assert lease["is_current_owner"] is True
    assert lease["lease_generation"] == acquired_generation + 1
    assert lease["takeover_count"] == 1
    assert lease["last_takeover_from_tab_instance_id"] == "tab-1"
    assert lease["last_takeover_reason"] == "Opened from another tab"

    old_owner_renew_response = client.post(
        f"/api/tasks/{task_id}/edit-lease/renew",
        json=first_owner,
    )
    assert old_owner_renew_response.status_code == 409, old_owner_renew_response.text
    assert old_owner_renew_response.json()["detail"] == (
        "Task edit lease is held by another session."
    )


def test_task_edit_lease_stale_acquisition_reuses_key_without_takeover(app_client) -> None:
    app, client, _settings = app_client
    task_id = _create_anes_a_task(app, client, mrn="LEASE-STALE")
    artifact_id = _current_artifact_id(app)
    first_owner = _identity(tab="tab-stale", task_work_artifact_id=artifact_id)
    next_owner = _identity(tab="tab-fresh", task_work_artifact_id=artifact_id)

    acquire_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=first_owner)
    assert acquire_response.status_code == 200, acquire_response.text
    lease_id = acquire_response.json()["lease"]["id"]

    with app.state.session_factory() as session:
        lease = session.exec(select(TaskWorkEditLease)).one()
        lease.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.add(lease)
        session.commit()

    stale_acquire_response = client.post(
        f"/api/tasks/{task_id}/edit-lease/acquire",
        json=next_owner,
    )
    assert stale_acquire_response.status_code == 200, stale_acquire_response.text
    lease = stale_acquire_response.json()["lease"]
    assert lease["id"] == lease_id
    assert lease["is_current_owner"] is True
    assert lease["tab_instance_id"] == "tab-fresh"
    assert lease["takeover_count"] == 0


def test_task_edit_lease_same_owner_stale_generation_rejected_after_epoch_advance(
    app_client,
) -> None:
    app, client, _settings = app_client
    task_id = _create_anes_a_task(app, client, mrn="LEASE-SAME-OWNER-STALE-GEN")
    artifact_id = _current_artifact_id(app)
    owner = _identity(task_work_artifact_id=artifact_id)

    acquire_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=owner)
    assert acquire_response.status_code == 200, acquire_response.text
    stale_owner = _with_generation(owner, acquire_response)

    with app.state.session_factory() as session:
        lease = session.exec(select(TaskWorkEditLease)).one()
        lease.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.add(lease)
        session.commit()

    reacquire_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=owner)
    assert reacquire_response.status_code == 200, reacquire_response.text
    current_owner = _with_generation(owner, reacquire_response)
    assert current_owner["lease_generation"] == stale_owner["lease_generation"] + 1

    stale_renew_response = client.post(
        f"/api/tasks/{task_id}/edit-lease/renew",
        json=stale_owner,
    )
    assert stale_renew_response.status_code == 409, stale_renew_response.text
    assert stale_renew_response.json()["detail"] == "Task edit lease generation does not match."

    current_renew_response = client.post(
        f"/api/tasks/{task_id}/edit-lease/renew",
        json=current_owner,
    )
    assert current_renew_response.status_code == 200, current_renew_response.text
    assert current_renew_response.json()["lease"]["is_current_owner"] is True


def test_ownership_closeout_expires_active_edit_lease(app_client) -> None:
    app, client, _settings = app_client
    task_id = _create_anes_a_task(app, client, mrn="LEASE-CLOSEOUT")
    artifact_id = _current_artifact_id(app)
    owner = _identity(task_work_artifact_id=artifact_id)

    acquire_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=owner)
    assert acquire_response.status_code == 200, acquire_response.text
    lease_id = acquire_response.json()["lease"]["id"]
    before_closeout = datetime.now(UTC)
    occurred_at = before_closeout + timedelta(days=365)

    with app.state.session_factory() as session:
        task = session.exec(select(Task)).one()
        close_task_ownership(
            session,
            task=task,
            end_reason=AssignmentOwnershipEndReason.LOCKED,
            timer_snapshot=None,
            occurred_at=occurred_at,
            actor_user_id=task.assignee_user_id,
        )
        session.commit()

    with app.state.session_factory() as session:
        lease = session.get(TaskWorkEditLease, UUID(lease_id))
        assert lease is not None
        expires_at = lease.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        assert before_closeout <= expires_at <= datetime.now(UTC)


def test_task_edit_lease_acquire_recovers_insert_race_as_domain_conflict(
    app_client,
    monkeypatch,
) -> None:
    app, client, _settings = app_client
    task_id = _create_anes_a_task(app, client, mrn="LEASE-INSERT-RACE")
    artifact_id = _current_artifact_id(app)
    first_owner = _identity(tab="tab-race-owner", task_work_artifact_id=artifact_id)
    next_owner = _identity(tab="tab-race-contender", task_work_artifact_id=artifact_id)

    acquire_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=first_owner)
    assert acquire_response.status_code == 200, acquire_response.text

    real_current_lease = task_edit_leases._current_lease
    current_lease_calls = 0

    def stale_first_current_lease(*args, **kwargs):
        nonlocal current_lease_calls
        current_lease_calls += 1
        if current_lease_calls == 1:
            return None
        return real_current_lease(*args, **kwargs)

    monkeypatch.setattr(task_edit_leases, "_current_lease", stale_first_current_lease)

    with app.state.session_factory() as session:
        task = session.exec(select(Task)).one()
        actor = session.exec(select(User).where(User.username == "rater1")).one()
        with pytest.raises(DomainConflictError) as exc_info:
            task_edit_leases.acquire_task_edit_lease(
                session,
                task=task,
                actor=actor,
                identity=TaskEditLeaseIdentity.model_validate(next_owner),
            )

    assert str(exc_info.value) == "Task edit lease is currently held by another session."
    assert current_lease_calls >= 2


def test_task_edit_lease_requires_current_assignee_not_admin(app_client) -> None:
    app, client, _settings = app_client
    task_id = _create_anes_a_task(app, client, mrn="LEASE-ASSIGNEE")

    _login(client, username="admin", password="admin-password")
    response = client.post(
        f"/api/tasks/{task_id}/edit-lease/acquire",
        json=_identity(task_work_artifact_id=_current_artifact_id(app)),
    )
    assert response.status_code == 403, response.text
    assert response.json()["detail"] == "Only the current assignee may edit this task."


def test_task_draft_save_rejects_missing_wrong_expired_and_non_owner_lease(
    app_client,
) -> None:
    app, client, _settings = app_client
    task_id = _create_anes_a_task(app, client, mrn="LEASE-DRAFT-CONTRACT")
    artifact_id = _current_artifact_id(app)
    owner = _identity(task_work_artifact_id=artifact_id)

    missing_response = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_draft_payload(app, owner),
    )
    assert missing_response.status_code == 409, missing_response.text
    assert missing_response.json()["detail"] == "Task edit lease is not held."

    wrong_artifact_response = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_draft_payload(
            app,
            _identity(task_work_artifact_id=str(uuid4())),
        ),
    )
    assert wrong_artifact_response.status_code == 409, wrong_artifact_response.text
    assert (
        wrong_artifact_response.json()["detail"]
        == "Task edit lease does not match the active work artifact."
    )

    acquire_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=owner)
    assert acquire_response.status_code == 200, acquire_response.text
    owner_authority = _with_generation(owner, acquire_response)
    non_owner = _identity(tab="tab-other", task_work_artifact_id=artifact_id)
    non_owner_response = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_draft_payload(app, non_owner),
    )
    assert non_owner_response.status_code == 409, non_owner_response.text
    assert non_owner_response.json()["detail"] == "Task edit lease is held by another session."

    with app.state.session_factory() as session:
        lease = session.exec(select(TaskWorkEditLease)).one()
        lease.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.add(lease)
        session.commit()

    expired_response = client.post(
        f"/api/tasks/{task_id}/draft",
        json=_draft_payload(app, owner_authority),
    )
    assert expired_response.status_code == 409, expired_response.text
    assert expired_response.json()["detail"] == "Task edit lease has expired."


def test_task_activity_rejects_stale_lease_after_takeover(app_client) -> None:
    app, client, _settings = app_client
    task_id = _create_anes_a_task(app, client, mrn="LEASE-ACTIVITY-TAKEOVER")
    artifact_id = _current_artifact_id(app)
    first_owner = _identity(tab="tab-activity-old", task_work_artifact_id=artifact_id)
    next_owner = _identity(tab="tab-activity-new", task_work_artifact_id=artifact_id)

    acquire_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=first_owner)
    assert acquire_response.status_code == 200, acquire_response.text
    first_owner_authority = _with_generation(first_owner, acquire_response)
    initial_activity_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_activity_payload(first_owner_authority),
    )
    assert initial_activity_response.status_code == 200, initial_activity_response.text

    takeover_response = client.post(
        f"/api/tasks/{task_id}/edit-lease/takeover",
        json={**next_owner, "takeover_reason": "Opened elsewhere"},
    )
    assert takeover_response.status_code == 200, takeover_response.text

    stale_activity_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_activity_payload(first_owner_authority),
    )
    assert stale_activity_response.status_code == 409, stale_activity_response.text
    assert stale_activity_response.json()["detail"] == "Task edit lease is held by another session."


def test_task_activity_start_rejects_bad_or_stale_lease(app_client) -> None:
    app, client, _settings = app_client
    task_id = _create_anes_a_task(app, client, mrn="LEASE-START-CONTRACT")
    artifact_id = _current_artifact_id(app)
    owner = _identity(task_work_artifact_id=artifact_id)

    missing_response = client.post(f"/api/tasks/{task_id}/activity", json={})
    assert missing_response.status_code == 422, missing_response.text

    wrong_artifact_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_activity_payload(_identity(task_work_artifact_id=str(uuid4()))),
    )
    assert wrong_artifact_response.status_code == 409, wrong_artifact_response.text
    assert (
        wrong_artifact_response.json()["detail"]
        == "Task edit lease does not match the active work artifact."
    )

    acquire_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=owner)
    assert acquire_response.status_code == 200, acquire_response.text
    owner_authority = _with_generation(owner, acquire_response)
    non_owner = _identity(tab="tab-start-other", task_work_artifact_id=artifact_id)
    non_owner_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_activity_payload(non_owner),
    )
    assert non_owner_response.status_code == 409, non_owner_response.text
    assert non_owner_response.json()["detail"] == "Task edit lease is held by another session."

    with app.state.session_factory() as session:
        lease = session.exec(select(TaskWorkEditLease)).one()
        lease.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.add(lease)
        session.commit()

    expired_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_activity_payload(owner_authority),
    )
    assert expired_response.status_code == 409, expired_response.text
    assert expired_response.json()["detail"] == "Task edit lease has expired."

    fresh_owner = _identity(tab="tab-start-fresh", task_work_artifact_id=artifact_id)
    fresh_acquire_response = client.post(
        f"/api/tasks/{task_id}/edit-lease/acquire",
        json=fresh_owner,
    )
    assert fresh_acquire_response.status_code == 200, fresh_acquire_response.text
    stale_after_takeover_response = client.post(
        f"/api/tasks/{task_id}/activity",
        json=_activity_payload(owner_authority),
    )
    assert stale_after_takeover_response.status_code == 409, stale_after_takeover_response.text
    assert (
        stale_after_takeover_response.json()["detail"]
        == "Task edit lease is held by another session."
    )


def test_anes_a_initial_plan_command_rejects_missing_and_wrong_lease(app_client) -> None:
    app, client, _settings = app_client
    case_id, task_id = _create_anes_a_case(app, client, mrn="LEASE-ANES-A-MCR")
    payload = _workflow_command_payload(
        client,
        app,
        task_id,
        command_type="ANES_A_INITIAL_PLAN_COMPLETE",
        expected_draft_version="current",
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        plan_text="Initial anesthetic plan",
    )
    payload_without_lease = dict(payload)
    payload_without_lease.pop("lease_identity")

    missing_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=payload_without_lease,
    )
    assert missing_response.status_code == 422, missing_response.text

    current_artifact_id = _case_role_artifact_id(app, case_id=case_id, role=StudyRole.A)
    wrong_identity = _identity(task_work_artifact_id=str(uuid4()))
    wrong_artifact_response = _post_task_workflow_command(
        client,
        app,
        task_id,
        command_type="ANES_A_INITIAL_PLAN_COMPLETE",
        expected_draft_version="current",
        expected_task_work_artifact_id=current_artifact_id,
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        lease_identity=wrong_identity,
        plan_text="Initial anesthetic plan",
        expect_completed=False,
    )
    assert wrong_artifact_response.status_code == 200, wrong_artifact_response.text
    assert wrong_artifact_response.json()["status"] == "rejected"
    assert (
        wrong_artifact_response.json()["error_message"]
        == "Workflow command artifact does not match the active edit lease."
    )


def test_anes_a_initial_plan_route_rejects_stale_lease_and_valid_lease_succeeds(
    app_client,
) -> None:
    app, client, _settings = app_client
    stale_case_id, stale_task_id = _create_anes_a_case(app, client, mrn="LEASE-ANES-A-STALE")
    stale_artifact_id = _case_role_artifact_id(app, case_id=stale_case_id, role=StudyRole.A)
    first_owner = _identity(tab="tab-anes-a-old", task_work_artifact_id=stale_artifact_id)
    next_owner = _identity(tab="tab-anes-a-new", task_work_artifact_id=stale_artifact_id)

    acquire_response = client.post(
        f"/api/tasks/{stale_task_id}/edit-lease/acquire",
        json=first_owner,
    )
    assert acquire_response.status_code == 200, acquire_response.text
    first_owner_authority = _with_generation(first_owner, acquire_response)
    takeover_response = client.post(
        f"/api/tasks/{stale_task_id}/edit-lease/takeover",
        json={**next_owner, "takeover_reason": "Opened from another tab"},
    )
    assert takeover_response.status_code == 200, takeover_response.text

    stale_response = client.post(
        f"/api/tasks/{stale_task_id}/workflow-command",
        json=_initial_plan_command_payload(
            app,
            client,
            stale_task_id,
            stale_case_id,
            first_owner_authority,
        ),
    )
    assert stale_response.status_code == 200, stale_response.text
    assert stale_response.json()["status"] == "rejected"
    assert stale_response.json()["error_code"] == "conflict"
    assert stale_response.json()["error_message"] == "Task edit lease is held by another session."

    valid_case_id, valid_task_id = _create_anes_a_case(app, client, mrn="LEASE-ANES-A-VALID")
    valid_artifact_id = _case_role_artifact_id(app, case_id=valid_case_id, role=StudyRole.A)
    valid_owner = _identity(tab="tab-anes-a-valid", task_work_artifact_id=valid_artifact_id)
    valid_acquire_response = client.post(
        f"/api/tasks/{valid_task_id}/edit-lease/acquire",
        json=valid_owner,
    )
    assert valid_acquire_response.status_code == 200, valid_acquire_response.text
    valid_owner_authority = _with_generation(valid_owner, valid_acquire_response)

    valid_response = client.post(
        f"/api/tasks/{valid_task_id}/workflow-command",
        json=_initial_plan_command_payload(
            app,
            client,
            valid_task_id,
            valid_case_id,
            valid_owner_authority,
        ),
    )
    assert valid_response.status_code == 200, valid_response.text
    assert valid_response.json()["status"] == "completed"


def test_anes_a_initial_plan_command_rejects_same_owner_stale_lease_generation(
    app_client,
) -> None:
    app, client, _settings = app_client
    case_id, task_id = _create_anes_a_case(app, client, mrn="LEASE-ANES-A-STALE-GEN")
    artifact_id = _case_role_artifact_id(app, case_id=case_id, role=StudyRole.A)
    owner = _identity(tab="tab-anes-a-same-owner", task_work_artifact_id=artifact_id)

    acquire_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=owner)
    assert acquire_response.status_code == 200, acquire_response.text
    stale_owner_authority = _with_generation(owner, acquire_response)

    with app.state.session_factory() as session:
        lease = session.exec(select(TaskWorkEditLease)).one()
        lease.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.add(lease)
        session.commit()

    reacquire_response = client.post(f"/api/tasks/{task_id}/edit-lease/acquire", json=owner)
    assert reacquire_response.status_code == 200, reacquire_response.text
    current_owner_authority = _with_generation(owner, reacquire_response)
    assert (
        current_owner_authority["lease_generation"] == stale_owner_authority["lease_generation"] + 1
    )

    stale_response = client.post(
        f"/api/tasks/{task_id}/workflow-command",
        json=_initial_plan_command_payload(
            app,
            client,
            task_id,
            case_id,
            stale_owner_authority,
        ),
    )
    assert stale_response.status_code == 200, stale_response.text
    assert stale_response.json()["status"] == "rejected"
    assert stale_response.json()["error_code"] == "conflict"
    assert stale_response.json()["error_message"] == "Task edit lease generation does not match."
