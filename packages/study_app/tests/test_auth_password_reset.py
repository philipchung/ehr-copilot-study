from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

from sqlmodel import select
from study_app.auth.security import hash_password_reset_token, verify_password
from study_app.models import PasswordResetToken, User
from study_app.services.email import EmailDeliveryError, EmailSender


def _login(client, *, username: str, password: str) -> None:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text


def _reset_link(client, *, email: str) -> str:
    response = client.get("/api/dev/email-outbox/password-reset-link", params={"email": email})
    assert response.status_code == 200, response.text
    return response.json()["link"]


def _reset_token(client, *, email: str) -> str:
    link = _reset_link(client, email=email)
    parsed = urlparse(link)
    fragment = parsed.fragment
    token = parse_qs(fragment).get("token", [fragment])[0]
    assert token
    return token


def test_forgot_password_flow_unknown_identifier_returns_generic_success(app_client) -> None:
    app, client, _settings = app_client

    response = client.post("/api/auth/forgot-password", json={"identifier": "unknown-user"})

    assert response.status_code == 204, response.text
    outbox_response = client.get(
        "/api/dev/email-outbox/password-reset-link",
        params={"email": "unknown@example.test"},
    )
    assert outbox_response.status_code == 404, outbox_response.text
    assert client.app.state.email_outbox == []


def test_forgot_password_accepts_username_and_email(app_client) -> None:
    _app, client, _settings = app_client

    username_response = client.post(
        "/api/auth/forgot-password",
        json={"identifier": "rater1"},
    )
    assert username_response.status_code == 204, username_response.text
    assert _reset_link(client, email="demo+rater1@example.org")

    client.post("/api/dev/email-outbox/clear")
    email_response = client.post(
        "/api/auth/forgot-password",
        json={"identifier": "demo+rater1@example.org"},
    )
    assert email_response.status_code == 204, email_response.text
    assert _reset_link(client, email="demo+rater1@example.org")


def test_reset_token_expiry_60_min(app_client) -> None:
    app, client, _settings = app_client
    client.post("/api/auth/forgot-password", json={"identifier": "rater1"})
    token = _reset_token(client, email="demo+rater1@example.org")

    valid_response = client.post("/api/auth/reset-password/validate", json={"token": token})
    assert valid_response.status_code == 200, valid_response.text
    assert valid_response.json() == {"valid": True}

    with app.state.session_factory() as session:
        token_row = session.exec(
            select(PasswordResetToken).where(
                PasswordResetToken.token_hash == hash_password_reset_token(token)
            )
        ).one()
        token_row.expires_at = datetime.now(UTC) + timedelta(minutes=59)
        session.add(token_row)
        session.commit()

    accepted_response = client.post(
        "/api/auth/reset-password",
        json={
            "token": token,
            "new_password": "replacement-pass",
            "confirm_password": "replacement-pass",
        },
    )
    assert accepted_response.status_code == 204, accepted_response.text

    client.post("/api/auth/forgot-password", json={"identifier": "rater1"})
    expired_token = _reset_token(client, email="demo+rater1@example.org")
    with app.state.session_factory() as session:
        token_row = session.exec(
            select(PasswordResetToken).where(
                PasswordResetToken.token_hash == hash_password_reset_token(expired_token)
            )
        ).one()
        token_row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        session.add(token_row)
        session.commit()

    expired_status = client.post(
        "/api/auth/reset-password/validate",
        json={"token": expired_token},
    )
    assert expired_status.status_code == 200, expired_status.text
    assert expired_status.json() == {"valid": False}

    expired_reset = client.post(
        "/api/auth/reset-password",
        json={
            "token": expired_token,
            "new_password": "replacement-pass-2",
            "confirm_password": "replacement-pass-2",
        },
    )
    assert expired_reset.status_code == 400, expired_reset.text


def test_reset_token_single_use_and_session_revocation(app_client) -> None:
    _app, client, settings = app_client
    _login(client, username="rater1", password="rater-password")
    stale_session_token = client.cookies.get(settings.session_cookie_name)
    assert stale_session_token

    client.post("/api/auth/forgot-password", json={"identifier": "rater1"})
    token = _reset_token(client, email="demo+rater1@example.org")

    first_response = client.post(
        "/api/auth/reset-password",
        json={
            "token": token,
            "new_password": "reset-once-pass",
            "confirm_password": "reset-once-pass",
        },
    )
    assert first_response.status_code == 204, first_response.text

    second_response = client.post(
        "/api/auth/reset-password",
        json={
            "token": token,
            "new_password": "reset-twice-pass",
            "confirm_password": "reset-twice-pass",
        },
    )
    assert second_response.status_code == 400, second_response.text

    client.cookies.set(settings.session_cookie_name, stale_session_token)
    stale_session_response = client.get("/api/me")
    assert stale_session_response.status_code == 401, stale_session_response.text


def test_reset_password_updates_hash_and_allows_reuse(app_client) -> None:
    app, client, settings = app_client
    client.post("/api/auth/forgot-password", json={"identifier": "rater1"})
    first_token = _reset_token(client, email="demo+rater1@example.org")
    first_reset = client.post(
        "/api/auth/reset-password",
        json={
            "token": first_token,
            "new_password": "replacement-pass",
            "confirm_password": "replacement-pass",
        },
    )
    assert first_reset.status_code == 204, first_reset.text

    client.post("/api/auth/forgot-password", json={"identifier": "rater1"})
    second_token = _reset_token(client, email="demo+rater1@example.org")
    second_reset = client.post(
        "/api/auth/reset-password",
        json={
            "token": second_token,
            "new_password": "rater-password",
            "confirm_password": "rater-password",
        },
    )
    assert second_reset.status_code == 204, second_reset.text

    with app.state.session_factory() as session:
        user = session.exec(select(User).where(User.username == "rater1")).one()
    assert verify_password("rater-password", user.password_hash, settings=settings)


def test_reset_clears_force_password_reset(app_client) -> None:
    app, client, _settings = app_client
    with app.state.session_factory() as session:
        user = session.exec(select(User).where(User.username == "rater1")).one()
        user.force_password_reset = True
        session.add(user)
        session.commit()

    client.post("/api/auth/forgot-password", json={"identifier": "rater1"})
    token = _reset_token(client, email="demo+rater1@example.org")
    response = client.post(
        "/api/auth/reset-password",
        json={
            "token": token,
            "new_password": "new-rater-password",
            "confirm_password": "new-rater-password",
        },
    )
    assert response.status_code == 204, response.text

    with app.state.session_factory() as session:
        user = session.exec(select(User).where(User.username == "rater1")).one()
    assert user.force_password_reset is False


def test_admin_trigger_reset_emits_email_without_setting_force_password_reset(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    user = next(
        candidate
        for candidate in client.get("/api/admin/users").json()
        if candidate["username"] == "rater1"
    )

    response = client.post(f"/api/admin/users/{user['id']}/trigger-password-reset")
    assert response.status_code == 204, response.text
    assert _reset_link(client, email=user["email"])

    with app.state.session_factory() as session:
        refreshed_user = session.exec(select(User).where(User.id == user["id"])).one()
    assert refreshed_user.force_password_reset is False


def test_admin_trigger_reset_rejects_inactive_users(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    with app.state.session_factory() as session:
        user = session.exec(select(User).where(User.username == "rater1")).one()
        user.is_active = False
        session.add(user)
        session.commit()
        user_id = user.id

    response = client.post(f"/api/admin/users/{user_id}/trigger-password-reset")
    assert response.status_code == 409, response.text


def test_password_reset_invalid_token(app_client) -> None:
    _app, client, _settings = app_client

    status_response = client.post(
        "/api/auth/reset-password/validate",
        json={"token": "not-a-real-token"},
    )
    assert status_response.status_code == 200, status_response.text
    assert status_response.json() == {"valid": False}

    reset_response = client.post(
        "/api/auth/reset-password",
        json={
            "token": "not-a-real-token",
            "new_password": "new-password-1",
            "confirm_password": "new-password-1",
        },
    )
    assert reset_response.status_code == 400, reset_response.text


def test_password_reset_legacy_get_route_removed(app_client) -> None:
    _app, client, _settings = app_client

    response = client.get("/api/auth/reset-password/not-a-real-token")

    assert response.status_code == 404, response.text


def test_forgot_password_rate_limit_returns_generic_success(app_client) -> None:
    app, client, settings = app_client

    for _ in range(settings.auth_rate_limit_max_attempts + 1):
        response = client.post("/api/auth/forgot-password", json={"identifier": "rater1"})
        assert response.status_code == 204, response.text

    assert len(client.app.state.email_outbox) == settings.auth_rate_limit_max_attempts


def test_forgot_password_send_failure_does_not_persist_reset_token(app_client) -> None:
    app, client, _settings = app_client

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
            raise EmailDeliveryError("SMTP unavailable")

    app.state.email_sender = FailingEmailSender()

    response = client.post("/api/auth/forgot-password", json={"identifier": "rater1"})
    assert response.status_code == 204, response.text
    with app.state.session_factory() as session:
        tokens = session.exec(select(PasswordResetToken)).all()
    assert tokens == []


def test_admin_trigger_send_failure_does_not_persist_reset_token(app_client) -> None:
    app, client, _settings = app_client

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
            raise EmailDeliveryError("SMTP unavailable")

    _login(client, username="admin", password="admin-password")
    user = next(
        candidate
        for candidate in client.get("/api/admin/users").json()
        if candidate["username"] == "rater1"
    )
    app.state.email_sender = FailingEmailSender()

    response = client.post(f"/api/admin/users/{user['id']}/trigger-password-reset")
    assert response.status_code == 503, response.text
    assert response.json() == {
        "detail": (
            "Password reset email could not be sent right now. Verify SMTP settings and try again."
        )
    }
    with app.state.session_factory() as session:
        tokens = session.exec(select(PasswordResetToken)).all()
    assert tokens == []


def test_email_uniqueness_and_required(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    missing_email_response = client.post(
        "/api/admin/users",
        json={
            "username": "new-rater",
            "display_name": "New Rater",
            "password": "temporary-pass",
            "roles": ["rater"],
            "active_secondary_review_pool": True,
        },
    )
    assert missing_email_response.status_code == 422, missing_email_response.text

    duplicate_email_response = client.post(
        "/api/admin/users",
        json={
            "username": "new-rater",
            "email": "demo+RATER1@example.org",
            "display_name": "New Rater",
            "password": "temporary-pass",
            "roles": ["rater"],
            "active_secondary_review_pool": True,
        },
    )
    assert duplicate_email_response.status_code == 409, duplicate_email_response.text
