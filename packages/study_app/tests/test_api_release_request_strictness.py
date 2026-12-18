# ruff: noqa: F403,F405

from .api_helpers import *


def _assert_extra_field_rejected(response, *, field_name: str) -> None:
    assert response.status_code == 422, response.text
    assert any(
        error.get("type") == "extra_forbidden"
        and tuple(error.get("loc", ())) == ("body", field_name)
        for error in response.json()["detail"]
    )


def _assert_required_field_missing(response, *, field_name: str) -> None:
    assert response.status_code == 422, response.text
    assert any(
        error.get("type") == "missing" and tuple(error.get("loc", ())) == ("body", field_name)
        for error in response.json()["detail"]
    )


def _release_identity_target() -> dict[str, str]:
    return {
        "task_id": "0BAD0404",
        "task_uuid": "00000000-0000-0000-0000-000000000001",
        "role": "B",
        "assignment_decision_id": "00000000-0000-0000-0000-000000000002",
        "task_work_artifact_id": "00000000-0000-0000-0000-000000000003",
        "assignee_user_id": "00000000-0000-0000-0000-000000000004",
    }


def _assert_nested_field_error(response, *, loc: tuple[object, ...], error_type: str) -> None:
    assert response.status_code == 422, response.text
    assert any(
        error.get("type") == error_type and tuple(error.get("loc", ())) == loc
        for error in response.json()["detail"]
    )


def _restriction_context_query() -> str:
    return (
        "?mode=preview"
        "&block_id=00000000-0000-0000-0000-000000000010"
        "&working_draft=true"
        "&working_draft_id=00000000-0000-0000-0000-000000000011"
        "&working_draft_token=strict-token"
    )


def _legacy_planner_query_params() -> list[str]:
    return [
        "planner_snapshot=accepted",
        "snapshot_selection=latest_saved",
        "AdminPlannerSelection=latest_saved",
        "adminPlannerSelection=latest_saved",
    ]


def test_release_preview_rejects_extra_fields(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    response = client.post(
        "/api/admin/task-workspace/live/tasks/0BAD0404/release/preview",
        json={
            "create_restriction": False,
            "unexpected_field": "reject me",
        },
    )

    _assert_extra_field_rejected(response, field_name="unexpected_field")
    _assert_extra_field_rejected(response, field_name="create_restriction")
    _assert_required_field_missing(response, field_name="target")


def test_release_preview_accepts_identity_target_without_authority_key(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    response = client.post(
        "/api/admin/task-workspace/live/tasks/0BAD0404/release/preview",
        json={"target": _release_identity_target()},
    )

    assert response.status_code == 409, response.text
    assert "task not found" in response.json()["detail"].lower()


def test_release_submit_rejects_extra_fields(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    response = client.post(
        "/api/admin/task-workspace/live/tasks/0BAD0404/release",
        json={
            "reason": "Release strictness test",
            "create_restriction": False,
            "unexpected_field": "reject me",
        },
    )

    _assert_extra_field_rejected(response, field_name="unexpected_field")
    _assert_extra_field_rejected(response, field_name="create_restriction")
    _assert_required_field_missing(response, field_name="target")


def test_release_submit_requires_command_authority_key(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    target = _release_identity_target()

    missing_response = client.post(
        "/api/admin/task-workspace/live/tasks/0BAD0404/release",
        json={"target": target, "reason": "Release strictness test"},
    )
    _assert_nested_field_error(
        missing_response,
        loc=("body", "target", "authority_key"),
        error_type="missing",
    )

    null_response = client.post(
        "/api/admin/task-workspace/live/tasks/0BAD0404/release",
        json={"target": {**target, "authority_key": None}, "reason": "Release strictness test"},
    )
    _assert_nested_field_error(
        null_response,
        loc=("body", "target", "authority_key"),
        error_type="string_type",
    )


def test_bulk_release_preview_rejects_extra_fields(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    response = client.post(
        "/api/admin/task-workspace/live/tasks/release/preview",
        json={
            "task_ids": [],
            "create_restriction": False,
            "unexpected_field": "reject me",
        },
    )

    _assert_extra_field_rejected(response, field_name="unexpected_field")
    _assert_extra_field_rejected(response, field_name="task_ids")
    _assert_extra_field_rejected(response, field_name="create_restriction")
    _assert_required_field_missing(response, field_name="targets")


def test_bulk_release_preview_accepts_identity_targets_without_authority_key(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    response = client.post(
        "/api/admin/task-workspace/live/tasks/release/preview",
        json={"targets": [_release_identity_target()]},
    )

    assert response.status_code == 409, response.text
    assert "task not found" in response.json()["detail"].lower()


def test_bulk_release_submit_rejects_extra_fields(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    response = client.post(
        "/api/admin/task-workspace/live/tasks/release",
        json={
            "task_ids": [],
            "reason": "Bulk release strictness test",
            "create_restriction": False,
            "unexpected_field": "reject me",
        },
    )

    _assert_extra_field_rejected(response, field_name="unexpected_field")
    _assert_extra_field_rejected(response, field_name="task_ids")
    _assert_extra_field_rejected(response, field_name="create_restriction")
    _assert_required_field_missing(response, field_name="targets")


def test_bulk_release_submit_requires_command_authority_key(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")
    target = _release_identity_target()

    missing_response = client.post(
        "/api/admin/task-workspace/live/tasks/release",
        json={"targets": [target], "reason": "Bulk release strictness test"},
    )
    _assert_nested_field_error(
        missing_response,
        loc=("body", "targets", 0, "authority_key"),
        error_type="missing",
    )

    null_response = client.post(
        "/api/admin/task-workspace/live/tasks/release",
        json={
            "targets": [{**target, "authority_key": None}],
            "reason": "Bulk release strictness test",
        },
    )
    _assert_nested_field_error(
        null_response,
        loc=("body", "targets", 0, "authority_key"),
        error_type="string_type",
    )


def test_assignment_concern_admin_resolve_rejects_create_restriction(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    response = client.post(
        "/api/admin/task-workspace/live/tasks/0BAD0404/assignment-concerns/current/resolve",
        json={
            "decision": "release",
            "reason": "Release strictness test",
            "create_restriction": False,
        },
    )

    _assert_extra_field_rejected(response, field_name="create_restriction")


def test_task_restriction_create_rejects_legacy_and_unknown_fields(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    for field_name in [
        "additional_assignment_exclusions",
        "planner_snapshot",
        "release_eligibility",
        "snapshot_selection",
        "unexpected_field",
    ]:
        response = client.post(
            f"/api/admin/task-workspace/live/tasks/0BAD0404/restrictions"
            f"{_restriction_context_query()}",
            json={
                "restricted_user_id": "00000000-0000-0000-0000-000000000004",
                "reason_code": "other",
                field_name: "reject me",
            },
        )

        _assert_extra_field_rejected(response, field_name=field_name)


def test_task_restriction_create_rejects_legacy_planner_query_params(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    for query_param in _legacy_planner_query_params():
        response = client.post(
            f"/api/admin/task-workspace/live/tasks/0BAD0404/restrictions"
            f"{_restriction_context_query()}&{query_param}",
            json={
                "restricted_user_id": "00000000-0000-0000-0000-000000000004",
                "reason_code": "other",
            },
        )

        assert response.status_code == 422, response.text
        assert "Unsupported legacy planner query parameter" in response.json()["detail"]


def test_task_restriction_resolve_rejects_legacy_and_unknown_fields(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    for field_name in [
        "additional_assignment_exclusions",
        "planner_snapshot",
        "release_eligibility",
        "snapshot_selection",
        "unexpected_field",
    ]:
        response = client.post(
            "/api/admin/task-workspace/live/tasks/0BAD0404/restrictions/"
            "00000000-0000-0000-0000-000000000012/resolve"
            f"{_restriction_context_query()}",
            json={
                "resolution_note": "Strictness test",
                field_name: "reject me",
            },
        )

        _assert_extra_field_rejected(response, field_name=field_name)


def test_task_restriction_resolve_rejects_legacy_planner_query_params(app_client) -> None:
    _app, client, _settings = app_client
    _login(client, username="admin", password="admin-password")

    for query_param in _legacy_planner_query_params():
        response = client.post(
            "/api/admin/task-workspace/live/tasks/0BAD0404/restrictions/"
            "00000000-0000-0000-0000-000000000012/resolve"
            f"{_restriction_context_query()}&{query_param}",
            json={"resolution_note": "Strictness test"},
        )

        assert response.status_code == 422, response.text
        assert "Unsupported legacy planner query parameter" in response.json()["detail"]
