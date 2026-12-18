# ruff: noqa: F403,F405,I001,F401


from .api_helpers import *
from datetime import UTC, datetime, timedelta
from uuid import uuid4
import pytest
from study_app.domain_errors import DomainConflictError
from study_app.models import (
    AssignmentDecision,
    AssignmentQueueItem,
    AssignmentQueueReason,
    AssignmentQueueStatus,
    BlockPlanningAcceptedVersion,
    BlockStatus,
    ReviewerAssignmentConcern,
    ReviewerAssignmentConcernStatus,
    SecondaryWorkflowQuerySummary,
    StudyRole,
    SystemEventType,
    TaskAssignmentExposureOverrideMode,
    TaskStatus,
    TaskWorkArtifact,
    TaskWorkArtifactStatus,
    TaskAssignmentRestriction,
    TaskRestrictionReasonCode,
    TaskRestrictionSource,
    TaskRestrictionStatus,
    UserNotificationPreference,
)
from study_app.models import TaskStep
from study_app.services.block_planner_context import BlockPlannerContext
from study_app.services.planner_publish_executor import execute_planner_publish_plan
from study_app.services.planner_publish_plan import (
    PlannerPublishAssignmentDelta,
    PlannerPublishPlan,
    PlannerPublishQueueDisposition,
    PlannerPublishReviewerConstraints,
    PlannerPublishRowDecision,
    PlannerPublishRowSubject,
    PlannerPublishTaskState,
    PublishAssignmentAction,
)
from study_app.services.public_ids import case_public_id, persist_case_with_public_root
from study_app.services.rater_completion_reports import completed_task_rows, pending_task_rows
from study_app.services.secondary_workflow_lifecycle import (
    refresh_secondary_workflow_query_summary_for_tasks,
)
from study_app.services.admin.task_workspace.detail import build_preview_task_detail
from study_app.services.admin_workspace_projections import (
    COMPLETED_EXPOSURE_OVERRIDE_DISABLED_REASON,
    build_exposure_blocked_evaluators,
)
from study_app.services.task_assignment_exposure_overrides import (
    create_task_assignment_exposure_override,
)
from study_app.services.task_state_helpers import task_stage_for_task_read
from study_app.sqltypes import sql_attr


def test_create_user_trims_input_and_rejects_duplicate_username(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    create_response = client.post(
        "/api/admin/users",
        json={
            "username": "  DeMo-C  ",
            "email": "  Demo.Clinician@Example.Test  ",
            "display_name": "  Demo Clinician  ",
            "password": "temporary-pass",
            "roles": ["rater"],
            "active_secondary_review_pool": True,
        },
    )
    assert create_response.status_code == 201, create_response.text
    assert create_response.json()["username"] == "demo-c"
    assert create_response.json()["email"] == "demo.clinician@example.test"
    assert create_response.json()["display_name"] == "Demo Clinician"
    assert create_response.json()["force_password_reset"] is True
    assert "primary_study_role" not in create_response.json()
    assert create_response.json()["active_secondary_review_pool"] is True
    assert create_response.json()["weekly_rater_status_email_enabled"] is True

    with app.state.session_factory() as session:
        created_user = session.exec(select(User).where(User.username == "demo-c")).one()
        created_preference = session.exec(
            select(UserNotificationPreference).where(
                UserNotificationPreference.user_id == created_user.id
            )
        ).one()

    assert created_user.username == "demo-c"
    assert created_preference.weekly_rater_status_email_enabled is True

    removed_field_response = client.post(
        "/api/admin/users",
        json={
            "username": "legacy-role-user",
            "email": "legacy-role-user@example.test",
            "display_name": "Legacy Role User",
            "password": "temporary-pass",
            "roles": ["rater"],
            "primary_study_role": "A",
            "active_secondary_review_pool": True,
        },
    )
    assert removed_field_response.status_code == 422, removed_field_response.text

    duplicate_response = client.post(
        "/api/admin/users",
        json={
            "username": "DeMo-C",
            "email": "different@example.test",
            "display_name": "Duplicate Demo Clinician",
            "password": "temporary-pass",
            "roles": ["rater"],
            "active_secondary_review_pool": True,
        },
    )
    assert duplicate_response.status_code == 409, duplicate_response.text


def test_users_list_does_not_mutate_runtime_settings(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    runtime_settings_before = _runtime_settings_state(app)

    users_response = client.get("/api/admin/users")

    assert users_response.status_code == 200, users_response.text
    assert _runtime_settings_state(app) == runtime_settings_before


def test_new_user_must_change_password_before_accessing_protected_routes(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    create_response = client.post(
        "/api/admin/users",
        json={
            "username": "force-reset-rater",
            "email": "force-reset-rater@example.test",
            "display_name": "Force Reset Rater",
            "password": "temporary-pass",
            "roles": ["rater"],
            "active_secondary_review_pool": True,
        },
    )
    assert create_response.status_code == 201, create_response.text
    assert create_response.json()["force_password_reset"] is True

    logout_response = client.post("/api/auth/logout")
    assert logout_response.status_code == 204, logout_response.text

    login_response = client.post(
        "/api/auth/login",
        json={"username": "force-reset-rater", "password": "temporary-pass"},
    )
    assert login_response.status_code == 200, login_response.text
    assert login_response.json()["force_password_reset"] is True

    me_response = client.get("/api/me")
    assert me_response.status_code == 200, me_response.text
    assert me_response.json()["force_password_reset"] is True

    new_case_context_response = client.get("/api/me/new-case-context")
    assert new_case_context_response.status_code == 403, new_case_context_response.text
    assert new_case_context_response.json()["detail"] == "Password change required"

    overview_response = client.get("/api/admin/dashboard/progress")
    assert overview_response.status_code == 403, overview_response.text
    assert overview_response.json()["detail"] == "Password change required"

    change_response = client.post(
        "/api/auth/change-password",
        json={
            "current_password": "temporary-pass",
            "new_password": "force-reset-rater-password",
        },
    )
    assert change_response.status_code == 204, change_response.text

    me_after_change_response = client.get("/api/me")
    assert me_after_change_response.status_code == 200, me_after_change_response.text
    assert me_after_change_response.json()["force_password_reset"] is False

    unlocked_new_case_context_response = client.get("/api/me/new-case-context")
    assert unlocked_new_case_context_response.status_code == 200, (
        unlocked_new_case_context_response.text
    )


def test_admin_reset_password_revokes_prior_sessions_and_requires_password_change(
    app_client,
) -> None:
    app, client, settings = app_client
    _login(client, username="rater2", password="rater2-password")
    stale_session_token = client.cookies.get(settings.session_cookie_name)
    assert stale_session_token

    _login(client, username="admin", password="admin-password")
    users_response = client.get("/api/admin/users")
    assert users_response.status_code == 200, users_response.text
    user_id = next(user["id"] for user in users_response.json() if user["username"] == "rater2")

    reset_response = client.post(
        f"/api/admin/users/{user_id}/reset-password",
        json={
            "reason": "admin_reset",
            "new_password": "updated-rater2-password",
        },
    )
    assert reset_response.status_code == 204, reset_response.text

    client.cookies.set(settings.session_cookie_name, stale_session_token)
    stale_session_response = client.get("/api/me")
    assert stale_session_response.status_code == 401, stale_session_response.text
    client.cookies.clear()

    relogin_response = client.post(
        "/api/auth/login",
        json={"username": "rater2", "password": "updated-rater2-password"},
    )
    assert relogin_response.status_code == 200, relogin_response.text
    assert relogin_response.json()["force_password_reset"] is True

    blocked_new_case_context_response = client.get("/api/me/new-case-context")
    assert blocked_new_case_context_response.status_code == 403, (
        blocked_new_case_context_response.text
    )
    assert blocked_new_case_context_response.json()["detail"] == "Password change required"

    change_response = client.post(
        "/api/auth/change-password",
        json={
            "current_password": "updated-rater2-password",
            "new_password": "final-rater2-password",
        },
    )
    assert change_response.status_code == 204, change_response.text

    unlocked_new_case_context_response = client.get("/api/me/new-case-context")
    assert unlocked_new_case_context_response.status_code == 200, (
        unlocked_new_case_context_response.text
    )

    logout_response = client.post("/api/auth/logout")
    assert logout_response.status_code == 204, logout_response.text

    old_password_response = client.post(
        "/api/auth/login",
        json={"username": "rater2", "password": "updated-rater2-password"},
    )
    assert old_password_response.status_code == 401, old_password_response.text

    final_login_response = client.post(
        "/api/auth/login",
        json={"username": "rater2", "password": "final-rater2-password"},
    )
    assert final_login_response.status_code == 200, final_login_response.text
    assert final_login_response.json()["force_password_reset"] is False


def test_admin_reset_password_rejects_blank_reason(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    users_response = client.get("/api/admin/users")
    assert users_response.status_code == 200, users_response.text
    user_id = next(user["id"] for user in users_response.json() if user["username"] == "rater2")

    reset_response = client.post(
        f"/api/admin/users/{user_id}/reset-password",
        json={
            "reason": "   ",
            "new_password": "updated-rater2-password",
        },
    )

    assert reset_response.status_code == 422, reset_response.text


def test_update_user_trims_display_name_and_rejects_blank_or_removed_fields(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    users_response = client.get("/api/admin/users")
    assert users_response.status_code == 200, users_response.text
    user_id = next(user["id"] for user in users_response.json() if user["username"] == "rater2")

    update_response = client.patch(
        f"/api/admin/users/{user_id}",
        json={
            "display_name": "  Rater Two Updated  ",
            "email": "rater2@example.test",
            "reason": "trim_display_name",
        },
    )
    assert update_response.status_code == 200, update_response.text
    assert update_response.json()["display_name"] == "Rater Two Updated"
    assert "primary_study_role" not in update_response.json()

    blank_name_response = client.patch(
        f"/api/admin/users/{user_id}",
        json={
            "display_name": "   ",
            "email": "rater2@example.test",
            "reason": "blank_display_name",
        },
    )
    assert blank_name_response.status_code == 422, blank_name_response.text

    removed_field_response = client.patch(
        f"/api/admin/users/{user_id}",
        json={
            "email": "rater2@example.test",
            "primary_study_role": "B",
            "reason": "legacy_field",
        },
    )
    assert removed_field_response.status_code == 422, removed_field_response.text

    null_email_response = client.patch(
        f"/api/admin/users/{user_id}",
        json={
            "email": None,
            "reason": "null_email",
        },
    )
    assert null_email_response.status_code == 422, null_email_response.text


def test_update_user_normalizes_blank_optional_reason_to_none(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    users_response = client.get("/api/admin/users")
    assert users_response.status_code == 200, users_response.text
    user_id = next(user["id"] for user in users_response.json() if user["username"] == "rater2")

    update_response = client.patch(
        f"/api/admin/users/{user_id}",
        json={"display_name": "Rater Two Audited", "email": "rater2@example.test", "reason": "   "},
    )
    assert update_response.status_code == 200, update_response.text

    with app.state.session_factory() as session:
        event = session.exec(
            select(SystemEvent)
            .where(SystemEvent.event_type == SystemEventType.USER_UPDATED)
            .order_by(sql_attr(SystemEvent.occurred_at).desc())
        ).first()

    assert event is not None
    assert event.payload_json["user_id"] == str(user_id)
    assert event.payload_json["reason"] is None
