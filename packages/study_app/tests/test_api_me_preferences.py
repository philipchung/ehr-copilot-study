# ruff: noqa: F403,F405,I001

from .api_helpers import *


def test_admin_can_update_and_clear_display_timezone_preference(app_client) -> None:
    app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    update_response = client.patch(
        "/api/me/preferences",
        json={"display_timezone": "America/New_York"},
    )
    assert update_response.status_code == 200, update_response.text
    assert update_response.json()["display_timezone"] == "America/New_York"
    assert update_response.json()["study_timezone"] == "America/Los_Angeles"

    me_response = client.get("/api/me")
    assert me_response.status_code == 200, me_response.text
    assert me_response.json()["display_timezone"] == "America/New_York"

    with app.state.session_factory() as session:
        admin = session.exec(select(User).where(User.username == "admin")).one()
        assert admin.display_timezone == "America/New_York"
        events = session.exec(
            select(SystemEvent)
            .where(SystemEvent.actor_user_id == admin.id)
            .where(SystemEvent.event_type == SystemEventType.USER_UPDATED)
        ).all()
        assert any(event.payload_json.get("source") == "user_preferences" for event in events)

    clear_response = client.patch(
        "/api/me/preferences",
        json={"display_timezone": None},
    )
    assert clear_response.status_code == 200, clear_response.text
    assert clear_response.json()["display_timezone"] is None


def test_user_preferences_reject_invalid_timezone_and_allow_non_admin_access(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    invalid_response = client.patch(
        "/api/me/preferences",
        json={"display_timezone": "Mars/Olympus_Mons"},
    )
    assert invalid_response.status_code == 422, invalid_response.text
    assert "timezone" in invalid_response.text.lower()

    _login(client, username="rater1", password="rater-password")
    allowed_response = client.patch(
        "/api/me/preferences",
        json={"display_timezone": "UTC"},
    )
    assert allowed_response.status_code == 200, allowed_response.text
    assert allowed_response.json()["display_timezone"] == "UTC"
