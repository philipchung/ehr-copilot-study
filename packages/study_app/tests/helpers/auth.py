from __future__ import annotations

from uuid import UUID

from sqlmodel import select
from study_app.models import (
    User,
)


def _login(client, *, username: str, password: str) -> None:
    response = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200, response.text


def _reviewer_password(username: str) -> str:
    return {
        "rater1": "rater-password",
        "rater2": "rater2-password",
        "rater3": "rater3-password",
        "rater4": "rater4-password",
        "rater5": "rater5-password",
    }[username]


def _user_id_for_username(app, username: str) -> UUID:
    with app.state.session_factory() as session:
        user = session.exec(select(User).where(User.username == username)).one()
    return user.id


__all__ = [name for name in globals() if not name.startswith("__")]
