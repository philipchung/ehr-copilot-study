from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import Session, select
from study_app.auth.deps import PASSWORD_CHANGE_REQUIRED_DETAIL
from study_app.auth.security import (
    generate_session_token,
    hash_session_token,
    verify_password,
)
from study_app.auth.session_service import (
    admin_reset_user_password,
    change_user_password,
    create_login_session,
    persist_session_touch,
    resolve_auth_context,
)
from study_app.config import build_settings
from study_app.models import AuthLoginAttempt, SessionToken, User, utcnow


def _login(client, *, username: str, password: str) -> None:
    response = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200, response.text


def _user(session: Session, username: str) -> User:
    return session.exec(select(User).where(User.username == username)).one()


def _active_sessions(session: Session, user_id) -> list[SessionToken]:
    return list(
        session.exec(
            select(SessionToken).where(
                SessionToken.user_id == user_id,
                SessionToken.revoked_at.is_(None),
            )
        ).all()
    )


def test_build_settings_rejects_wildcard_origins(tmp_path) -> None:
    with pytest.raises(ValueError, match="allowed_origins"):
        build_settings(
            environment="test",
            database_url="postgresql+psycopg://study_app:pw@127.0.0.1:55432/study_app",
            allowed_origins=("*",),
            exports_dir=tmp_path / "exports",
            backup_dir=tmp_path / "backups",
            password_salt="test-salt",
        )


def test_build_settings_rejects_default_salt_in_production(tmp_path) -> None:
    with pytest.raises(ValueError, match="password_salt"):
        build_settings(
            environment="production",
            debug=False,
            database_url="postgresql+psycopg://study_app:pw@127.0.0.1:55432/study_app",
            allowed_origins=("https://study.example.org",),
            session_cookie_secure=True,
            exports_dir=tmp_path / "exports",
            backup_dir=tmp_path / "backups",
        )


def test_build_settings_prioritizes_default_salt_error_before_localhost_url_in_production(
    tmp_path,
) -> None:
    with pytest.raises(ValueError, match="password_salt"):
        build_settings(
            environment="production",
            debug=False,
            database_url="postgresql+psycopg://study_app:pw@127.0.0.1:55432/study_app",
            allowed_origins=("https://study.example.org",),
            session_cookie_secure=True,
            public_app_base_url="http://127.0.0.1:5174",
            smtp_host="smtp.example.test",
            exports_dir=tmp_path / "exports",
            backup_dir=tmp_path / "backups",
        )


def test_create_login_session_revokes_prior_sessions(app_client) -> None:
    app, _client, settings = app_client

    with app.state.session_factory() as session:
        user = _user(session, "rater1")
        first_token = create_login_session(session, user=user, settings=settings)
        session.commit()

        first_session = session.exec(
            select(SessionToken).where(
                SessionToken.user_id == user.id,
                SessionToken.token_hash == hash_session_token(first_token),
            )
        ).one()
        assert first_session.revoked_at is None

        second_token = create_login_session(session, user=user, settings=settings)
        session.commit()

        second_session = session.exec(
            select(SessionToken).where(
                SessionToken.user_id == user.id,
                SessionToken.token_hash == hash_session_token(second_token),
            )
        ).one()
        session.refresh(first_session)

        assert second_session.revoked_at is None
        assert first_session.revoked_at is not None
        assert len(_active_sessions(session, user.id)) == 1


def test_refresh_session_extends_current_session_in_place(app_client) -> None:
    app, client, settings = app_client
    _login(client, username="rater1", password="rater-password")
    original_token = client.cookies.get(settings.session_cookie_name)
    assert original_token is not None

    with app.state.session_factory() as session:
        original_session = session.exec(
            select(SessionToken).where(
                SessionToken.token_hash == hash_session_token(original_token)
            )
        ).one()
        original_session.expires_at = datetime.now(UTC) + timedelta(minutes=90)
        session.add(original_session)
        session.commit()
        original_session_id = original_session.id
        original_expires_at = original_session.expires_at

    response = client.post("/api/auth/refresh")

    assert response.status_code == 200, response.text
    refreshed_token = client.cookies.get(settings.session_cookie_name)
    assert refreshed_token is not None
    assert refreshed_token == original_token
    refreshed_expires_at = datetime.fromisoformat(response.json()["session_expires_at"])
    assert refreshed_expires_at > original_expires_at

    with app.state.session_factory() as session:
        refreshed_session = session.get(SessionToken, original_session_id)
        assert refreshed_session is not None
        all_sessions = session.exec(
            select(SessionToken).where(SessionToken.user_id == refreshed_session.user_id)
        ).all()

    assert refreshed_session.revoked_at is None
    assert refreshed_session.expires_at > original_expires_at
    assert len(all_sessions) == 1

    client.cookies.set(settings.session_cookie_name, original_token)
    old_cookie_response = client.get("/api/me")
    assert old_cookie_response.status_code == 200, old_cookie_response.text


def test_refresh_session_requires_valid_session(app_client) -> None:
    _app, client, _settings = app_client

    response = client.post("/api/auth/refresh")

    assert response.status_code == 401, response.text


def test_resolve_auth_context_defers_session_heartbeat_persistence(app_client) -> None:
    app, client, settings = app_client
    _login(client, username="rater1", password="rater-password")
    raw_token = client.cookies.get(settings.session_cookie_name)
    assert raw_token is not None

    with app.state.session_factory() as session:
        session_token = session.exec(
            select(SessionToken).where(SessionToken.token_hash == hash_session_token(raw_token))
        ).one()
        older_last_seen = datetime.now(UTC) - timedelta(minutes=5)
        session_token.last_seen_at = older_last_seen
        session.add(session_token)
        session.commit()

    with app.state.session_factory() as session:
        before = session.exec(
            select(SessionToken).where(SessionToken.token_hash == hash_session_token(raw_token))
        ).one()
        context, touch = resolve_auth_context(session, raw_token=raw_token, settings=settings)
        after = session.exec(
            select(SessionToken).where(SessionToken.token_hash == hash_session_token(raw_token))
        ).one()

        assert context.user.username == "rater1"
        assert touch is not None
        assert touch.update_last_seen_at is not None
        assert after.last_seen_at == before.last_seen_at == older_last_seen

    with app.state.session_factory() as session:
        persist_session_touch(session, touch)
        session.commit()

    with app.state.session_factory() as session:
        persisted = session.exec(
            select(SessionToken).where(SessionToken.token_hash == hash_session_token(raw_token))
        ).one()
        assert persisted.last_seen_at == touch.update_last_seen_at


def test_change_user_password_revokes_other_sessions_but_keeps_current_one(app_client) -> None:
    app, _client, settings = app_client

    with app.state.session_factory() as session:
        user = _user(session, "rater1")
        current_token = create_login_session(session, user=user, settings=settings)
        session.commit()
        current_session = session.exec(
            select(SessionToken).where(SessionToken.token_hash == hash_session_token(current_token))
        ).one()

        extra_token = generate_session_token()
        session.add(
            SessionToken(
                user_id=user.id,
                token_hash=hash_session_token(extra_token),
                expires_at=utcnow() + timedelta(hours=settings.session_ttl_hours),
            )
        )
        session.commit()

        change_user_password(
            session,
            user=user,
            current_password="rater-password",
            new_password="new-rater-password",
            current_session_id=current_session.id,
            settings=settings,
        )
        session.commit()

        refreshed_current = session.get(SessionToken, current_session.id)
        other_sessions = [
            token
            for token in session.exec(
                select(SessionToken).where(SessionToken.user_id == user.id)
            ).all()
            if token.id != current_session.id
        ]

        assert refreshed_current is not None
        assert refreshed_current.revoked_at is None
        assert all(token.revoked_at is not None for token in other_sessions)
        assert user.force_password_reset is False
        assert verify_password("new-rater-password", user.password_hash, settings=settings)


def test_admin_reset_user_password_revokes_all_sessions_and_requires_reset(app_client) -> None:
    app, _client, settings = app_client

    with app.state.session_factory() as session:
        user = _user(session, "rater1")
        create_login_session(session, user=user, settings=settings)
        session.commit()

        extra_token = generate_session_token()
        session.add(
            SessionToken(
                user_id=user.id,
                token_hash=hash_session_token(extra_token),
                expires_at=utcnow() + timedelta(hours=settings.session_ttl_hours),
            )
        )
        session.commit()

        admin_reset_user_password(
            session,
            user=user,
            new_password="admin-reset-password",
            settings=settings,
        )
        session.commit()

        sessions = session.exec(select(SessionToken).where(SessionToken.user_id == user.id)).all()
        assert sessions
        assert all(token.revoked_at is not None for token in sessions)
        assert user.force_password_reset is True
        assert verify_password("admin-reset-password", user.password_hash, settings=settings)


def test_password_change_required_gate_blocks_non_whitelisted_paths(app_client) -> None:
    app, client, _settings = app_client

    with app.state.session_factory() as session:
        user = _user(session, "rater1")
        user.force_password_reset = True
        session.add(user)
        session.commit()

    _login(client, username="rater1", password="rater-password")

    me_response = client.get("/api/me")
    assert me_response.status_code == 200, me_response.text

    tasks_response = client.get("/api/tasks")
    assert tasks_response.status_code == 403, tasks_response.text
    assert tasks_response.json()["detail"] == PASSWORD_CHANGE_REQUIRED_DETAIL


def test_login_is_case_insensitive_for_username(app_client) -> None:
    _app, client, _settings = app_client

    response = client.post(
        "/api/auth/login",
        json={"username": "RaTeR1", "password": "rater-password"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["username"] == "rater1"


def test_login_accepts_case_insensitive_email(app_client) -> None:
    _app, client, _settings = app_client

    response = client.post(
        "/api/auth/login",
        json={"username": "demo+Rater1@example.org", "password": "rater-password"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["username"] == "rater1"


def test_failed_login_persists_auth_attempt(app_client) -> None:
    app, client, _settings = app_client

    response = client.post(
        "/api/auth/login",
        json={"username": "RaTeR1", "password": "wrong-password"},
    )

    assert response.status_code == 401, response.text

    with app.state.session_factory() as session:
        attempts = session.exec(select(AuthLoginAttempt)).all()

    assert len(attempts) == 1
    assert attempts[0].key


def test_failed_login_rate_limit_returns_429_after_threshold(app_client) -> None:
    app, client, settings = app_client

    for _ in range(settings.auth_rate_limit_max_attempts):
        response = client.post(
            "/api/auth/login",
            json={"username": "RaTeR1", "password": "wrong-password"},
        )
        assert response.status_code == 401, response.text

    with app.state.session_factory() as session:
        attempts = session.exec(select(AuthLoginAttempt)).all()

    assert len(attempts) == settings.auth_rate_limit_max_attempts
    assert all(attempt.key for attempt in attempts)

    rate_limited = client.post(
        "/api/auth/login",
        json={"username": "rater1", "password": "wrong-password"},
    )

    assert rate_limited.status_code == 429, rate_limited.text
