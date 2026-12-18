from __future__ import annotations

import json
from pathlib import Path

from study_app.app import create_app
from study_app.cli import app as cli_app
from study_app.config import Settings
from study_app.schemas_admin import AdminCaseRow
from study_app.schemas_admin_workspace import (
    AdminTaskScopedRestrictionCreateRequest,
    TaskRestrictionConflictPreview,
)
from typer.testing import CliRunner


def _schema_settings(tmp_path: Path) -> Settings:
    return Settings(
        environment="test",
        database_url="postgresql+psycopg://study_app:test@127.0.0.1:1/study_app",
        data_dir=tmp_path / "data",
        exports_dir=tmp_path / "exports",
        backup_dir=tmp_path / "backups",
        password_salt="test-salt",
    )


def _resolve_schema_ref(schema: dict, ref_schema: dict) -> dict:
    ref = ref_schema.get("$ref")
    if ref is None:
        return ref_schema
    prefix = "#/components/schemas/"
    assert ref.startswith(prefix)
    return schema["components"]["schemas"][ref.removeprefix(prefix)]


def test_create_app_can_generate_schema_without_dev_routes_or_runtime_dirs(
    tmp_path: Path,
) -> None:
    settings = _schema_settings(tmp_path)

    schema = create_app(
        settings=settings,
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()

    assert not any(path.startswith("/api/dev") for path in schema["paths"])
    assert not settings.data_dir.exists()
    assert not settings.exports_dir.exists()
    assert not settings.backup_dir.exists()


def test_create_app_keeps_existing_test_environment_dev_route_behavior(
    tmp_path: Path,
) -> None:
    schema = create_app(settings=_schema_settings(tmp_path)).openapi()

    assert "/api/dev/reset-demo-data" in schema["paths"]


def test_task_activity_request_event_type_is_client_timer_only(tmp_path: Path) -> None:
    schema = create_app(
        settings=_schema_settings(tmp_path),
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()

    event_type_schema = schema["components"]["schemas"]["TaskActivityRequest"]["properties"][
        "event_type"
    ]

    assert event_type_schema["enum"] == [
        "TASK_STARTED",
        "TASK_RESUMED",
        "TASK_PAUSED",
        "TASK_HEARTBEAT",
        "QUESTIONNAIRE_STARTED",
    ]


def test_terminal_workflow_abandon_contract_is_in_openapi(tmp_path: Path) -> None:
    schema = create_app(
        settings=_schema_settings(tmp_path),
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()

    assert "/api/tasks/{task_id}/workflow-command/{command_id}/abandon" in schema["paths"]
    assert "TerminalWorkflowCommandAbandonRequest" in schema["components"]["schemas"]
    assert "abandoned" in schema["components"]["schemas"]["TerminalWorkflowCommandStatus"]["enum"]


def test_task_workspace_conflict_responses_are_documented(tmp_path: Path) -> None:
    schema = create_app(settings=_schema_settings(tmp_path)).openapi()

    assert "GenericErrorResponse" in schema["components"]["schemas"]
    create_path = "/api/admin/task-workspace/live/tasks/{task_id}/restrictions"
    create_response = schema["paths"][create_path]["post"]["responses"]["409"]["content"][
        "application/json"
    ]["schema"]
    assert create_response["anyOf"] == [
        {"$ref": "#/components/schemas/GenericErrorResponse"},
        {"$ref": "#/components/schemas/TaskRestrictionConflictResponse"},
    ]

    generic_conflict_paths = [
        "/api/admin/task-workspace/live/tasks/{task_id}/restrictions/{restriction_id}/resolve",
        "/api/admin/task-workspace/cases/{case_id}/participants",
        "/api/admin/task-workspace/cases/{case_id}/participants/{participant_user_id}/remove",
    ]
    for path in generic_conflict_paths:
        assert schema["paths"][path]["post"]["responses"]["409"]["content"]["application/json"][
            "schema"
        ] == {"$ref": "#/components/schemas/GenericErrorResponse"}

    assert "/api/admin/cases/{case_id}/participants" not in schema["paths"]
    assert (
        "/api/admin/cases/{case_id}/participants/{participant_user_id}/remove"
        not in schema["paths"]
    )


def test_task_workspace_context_sensitive_mutations_require_explicit_mode(
    tmp_path: Path,
) -> None:
    schema = create_app(
        settings=_schema_settings(tmp_path),
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()

    participant_paths = [
        "/api/admin/task-workspace/cases/{case_id}/participants",
        "/api/admin/task-workspace/cases/{case_id}/participants/{participant_user_id}/remove",
    ]
    for path in participant_paths:
        mode_param = next(
            param
            for param in schema["paths"][path]["post"]["parameters"]
            if param["name"] == "mode"
        )
        assert mode_param["required"] is True
        assert mode_param["schema"]["enum"] == ["live", "preview"]
        assert "default" not in mode_param["schema"]

    restriction_paths = [
        "/api/admin/task-workspace/live/tasks/{task_id}/restrictions",
        "/api/admin/task-workspace/live/tasks/{task_id}/restrictions/{restriction_id}/resolve",
    ]
    for path in restriction_paths:
        query_params = [
            param for param in schema["paths"][path]["post"]["parameters"] if param["in"] == "query"
        ]
        assert {param["name"] for param in query_params} == {
            "mode",
            "block_id",
            "working_draft",
            "working_draft_id",
            "working_draft_token",
        }
        assert all(param["required"] is True for param in query_params)

        mode_param = next(param for param in query_params if param["name"] == "mode")
        mode_schema = _resolve_schema_ref(schema, mode_param["schema"])
        assert mode_schema["enum"] == ["preview"]
        assert "default" not in mode_param["schema"]


def test_legacy_task_release_action_schemas_are_not_exposed(tmp_path: Path) -> None:
    schema = create_app(
        settings=_schema_settings(tmp_path),
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()

    assert "TaskReleaseEligibilityReasonCode" not in schema["components"]["schemas"]
    assert "TaskReleaseEligibility" not in schema["components"]["schemas"]
    assert "TaskReleaseAction" not in schema["components"]["schemas"]


def test_task_workspace_sort_key_contract_uses_task_stage_only(tmp_path: Path) -> None:
    schema = create_app(
        settings=_schema_settings(tmp_path),
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()

    sort_key_param = next(
        param
        for param in schema["paths"]["/api/admin/task-workspace/live/tasks"]["get"]["parameters"]
        if param["name"] == "sort_key"
    )
    assert "task_stage" in sort_key_param["schema"]["enum"]
    assert "task_step" not in sort_key_param["schema"]["enum"]


def test_secondary_workflow_detail_contract_replaces_legacy_release_fields(
    tmp_path: Path,
) -> None:
    schema = create_app(
        settings=_schema_settings(tmp_path),
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()

    schemas = schema["components"]["schemas"]
    detail_properties = schemas["AdminWorkspaceTaskDetail"]["properties"]
    assert "lifecycle" in detail_properties
    assert "restriction_blocked_user_ids" in detail_properties
    assert "excluded_user_ids" not in detail_properties
    assert "release_action" not in detail_properties
    assert "release_eligibility" not in detail_properties
    assert detail_properties["case"]["$ref"] == "#/components/schemas/AdminWorkspaceDetailCaseItem"

    case_detail_properties = schemas["AdminWorkspaceCaseDetail"]["properties"]
    assert case_detail_properties["case"]["$ref"] == (
        "#/components/schemas/AdminWorkspaceDetailCaseItem"
    )
    assert "AdminWorkspaceAdditionalRestrictionBlockedEvaluator" in schemas
    assert "AdminWorkspaceAdditionalAssignmentExclusion" not in schemas
    assert "additional_restriction_blocked_evaluators" in case_detail_properties
    assert "additional_assignment_exclusions" not in case_detail_properties
    assert (
        case_detail_properties["additional_restriction_blocked_evaluators"]["items"]["$ref"]
        == "#/components/schemas/AdminWorkspaceAdditionalRestrictionBlockedEvaluator"
    )
    detail_case_task_cards = schemas["AdminWorkspaceDetailCaseItem"]["properties"]["task_cards"]
    assert detail_case_task_cards["items"]["$ref"] == (
        "#/components/schemas/AdminWorkspaceDetailTaskCard"
    )
    detail_case_properties = schemas["AdminWorkspaceDetailCaseItem"]["properties"]
    assert "lifecycle_summary" in detail_case_properties
    assert "admin_action_status" not in detail_case_properties
    assert "needs_admin_action" not in detail_case_properties
    assert "admin_action_reasons" not in detail_case_properties
    detail_card_properties = schemas["AdminWorkspaceDetailTaskCard"]["properties"]
    assert "release_action" not in detail_card_properties
    assert "release_eligibility" not in detail_card_properties

    list_case_task_cards = schemas["AdminWorkspaceCaseListItem"]["properties"]["task_cards"]
    assert list_case_task_cards["items"]["$ref"] == "#/components/schemas/AdminWorkspaceTaskCard"
    list_case_properties = schemas["AdminWorkspaceCaseListItem"]["properties"]
    assert "lifecycle_summary" in list_case_properties
    assert "admin_action_status" not in list_case_properties
    assert "needs_admin_action" not in list_case_properties
    assert "admin_action_reasons" not in list_case_properties
    internal_row_properties = AdminCaseRow.model_fields
    assert "admin_action_status" not in internal_row_properties
    assert "needs_admin_action" not in internal_row_properties
    assert "admin_action_reasons" not in internal_row_properties
    lifecycle_summary_properties = schemas["AdminWorkspaceCaseLifecycleSummary"]["properties"]
    assert "public_action_status" in lifecycle_summary_properties
    assert "public_action_bucket" in lifecycle_summary_properties
    assert "visible_reasons" in lifecycle_summary_properties
    assert "finding_summary" in lifecycle_summary_properties
    assert "has_visible_lifecycle_issue" in lifecycle_summary_properties
    list_card_properties = schemas["AdminWorkspaceTaskCard"]["properties"]
    assert "release_action" not in list_card_properties
    assert "release_eligibility" not in list_card_properties

    task_list_item_properties = schemas["AdminWorkspaceTaskListItem"]["properties"]
    assert "lifecycle" in task_list_item_properties
    assert "release_action" not in task_list_item_properties
    assert "release_eligibility" not in task_list_item_properties
    assert "admin_action_status" not in task_list_item_properties
    assert "needs_admin_action" not in task_list_item_properties

    preview_task_row_properties = schemas["AssignmentPreviewTaskRow"]["properties"]
    assert "restriction_blocked_user_ids" in preview_task_row_properties
    assert "excluded_user_ids" not in preview_task_row_properties

    release_action_properties = schemas["SecondaryWorkflowReleaseAction"]["properties"]
    assert "supports_create_restriction" not in release_action_properties
    assert "restriction_effects" in release_action_properties
    assert "restriction_effects" not in schemas["SecondaryWorkflowReleaseAction"].get(
        "required",
        [],
    )
    assert release_action_properties["restriction_effects"]["$ref"] == (
        "#/components/schemas/SecondaryWorkflowRestrictionEffects"
    )
    assert "anyOf" not in release_action_properties["restriction_effects"]

    summary_status = schemas["SecondaryWorkflowFindingSummary"]["properties"]["status"]
    assert summary_status["enum"] == ["none", "action_required", "blocked"]

    closed_lifecycle_schemas = [
        "SecondaryWorkflowReleaseAction",
        "SecondaryWorkflowRestrictionEffects",
        "SecondaryWorkflowFinding",
        "SecondaryWorkflowFindingSummary",
        "SecondaryWorkflowLifecyclePayload",
    ]
    for schema_name in closed_lifecycle_schemas:
        assert schemas[schema_name]["additionalProperties"] is False


def test_secondary_workflow_lifecycle_payload_required_wire_contract(
    tmp_path: Path,
) -> None:
    schema = create_app(
        settings=_schema_settings(tmp_path),
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()
    schemas = schema["components"]["schemas"]

    assert set(schemas["SecondaryWorkflowLifecyclePayload"]["required"]) == {
        "release_action",
        "findings",
        "finding_summary",
    }
    assert set(schemas["SecondaryWorkflowReleaseAction"]["required"]) == {
        "kind",
        "task_id",
        "task_uuid",
        "role",
        "assignment_decision_id",
        "task_work_artifact_id",
        "assignee_user_id",
        "authority_key",
        "reason_code",
        "reason",
    }
    assert set(schemas["SecondaryWorkflowFindingSummary"]["required"]) == {
        "status",
        "primary_code",
        "categories",
    }
    assert set(schemas["SecondaryWorkflowRestrictionEffects"]["required"]) == {
        "will_ensure_restrictions",
        "ensure_count",
        "create_new_count",
        "reuse_existing_count",
        "restricted_user_ids",
    }
    assert set(schemas["ReleasePreviewTarget"]["required"]) == {
        "task_id",
        "task_uuid",
        "role",
        "assignment_decision_id",
        "task_work_artifact_id",
        "assignee_user_id",
    }
    assert schemas["ReleasePreviewTarget"]["additionalProperties"] is False
    assert set(schemas["ReleasePreviewTarget"]["properties"]["role"]["enum"]) == {"B", "C", "D"}
    assert set(schemas["ReleaseCommandTarget"]["required"]) == {
        "task_id",
        "task_uuid",
        "role",
        "assignment_decision_id",
        "task_work_artifact_id",
        "assignee_user_id",
        "authority_key",
    }
    assert schemas["ReleaseCommandTarget"]["additionalProperties"] is False
    assert set(schemas["ReleaseCommandTarget"]["properties"]["role"]["enum"]) == {"B", "C", "D"}


def test_release_preview_surfaces_expose_lifecycle_release_authority(
    tmp_path: Path,
) -> None:
    schema = create_app(
        settings=_schema_settings(tmp_path),
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()
    schemas = schema["components"]["schemas"]
    release_preview_request_schema = schemas["ReleasePreviewRequest"]
    release_request_schema = schemas["ReleaseTaskRequest"]
    bulk_preview_request_schema = schemas["BulkReleasePreviewRequest"]
    bulk_request_schema = schemas["BulkReleaseRequest"]

    assert "BulkReleaseTaskTarget" not in schemas
    assert "ReleaseTaskTarget" not in schemas
    assert "target" in release_preview_request_schema["required"]
    assert release_preview_request_schema["properties"]["target"] == {
        "$ref": "#/components/schemas/ReleasePreviewTarget"
    }
    assert "target" in release_request_schema["required"]
    assert release_request_schema["properties"]["target"] == {
        "$ref": "#/components/schemas/ReleaseCommandTarget"
    }
    assert "targets" in bulk_preview_request_schema["required"]
    assert "targets" in bulk_request_schema["required"]
    assert "default" not in bulk_preview_request_schema["properties"]["targets"]
    assert "default" not in bulk_request_schema["properties"]["targets"]
    assert bulk_preview_request_schema["properties"]["targets"]["items"] == {
        "$ref": "#/components/schemas/ReleasePreviewTarget"
    }
    assert bulk_request_schema["properties"]["targets"]["items"] == {
        "$ref": "#/components/schemas/ReleaseCommandTarget"
    }
    assert bulk_preview_request_schema["properties"]["targets"]["minItems"] == 1
    assert bulk_request_schema["properties"]["targets"]["minItems"] == 1

    single_preview_schema = schemas["ReleasePreviewResponse"]
    single_preview_properties = single_preview_schema["properties"]
    assert single_preview_properties["release_action"] == {
        "$ref": "#/components/schemas/SecondaryWorkflowReleaseAction"
    }
    assert single_preview_properties["command_target"] == {
        "$ref": "#/components/schemas/ReleaseCommandTarget"
    }
    assert "release_action" in single_preview_schema["required"]
    assert "command_target" in single_preview_schema["required"]

    bulk_preview_schema = schemas["BulkReleasePreviewResponse"]
    bulk_preview_properties = bulk_preview_schema["properties"]
    assert bulk_preview_properties["release_actions"]["items"] == {
        "$ref": "#/components/schemas/SecondaryWorkflowReleaseAction"
    }
    assert bulk_preview_properties["command_targets"]["items"] == {
        "$ref": "#/components/schemas/ReleaseCommandTarget"
    }
    assert "release_actions" in bulk_preview_schema["required"]
    assert "command_targets" in bulk_preview_schema["required"]

    for preview_properties in [single_preview_properties, bulk_preview_properties]:
        assert "release_eligibility" not in preview_properties
        assert "supports_create_restriction" not in preview_properties


def test_assignment_concern_admin_resolve_schema_omits_release_authority(
    tmp_path: Path,
) -> None:
    schema = create_app(
        settings=_schema_settings(tmp_path),
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()
    resolve_request_schema = schema["components"]["schemas"][
        "ReviewerAssignmentConcernAdminResolveRequest"
    ]

    assert resolve_request_schema["additionalProperties"] is False
    assert "create_restriction" not in resolve_request_schema["properties"]
    assert set(resolve_request_schema["required"]) == {"decision", "reason"}


def test_task_restriction_mutation_request_schemas_are_closed(
    tmp_path: Path,
) -> None:
    schema = create_app(
        settings=_schema_settings(tmp_path),
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()
    schemas = schema["components"]["schemas"]

    assert schemas["AdminTaskScopedRestrictionCreateRequest"]["additionalProperties"] is False
    assert schemas["AdminTaskRestrictionResolveRequest"]["additionalProperties"] is False
    choice_schema = schemas["TaskRestrictionConflictPreview"]["properties"]["choices"]["items"]
    assert choice_schema["enum"] == ["block_only", "release_and_block", "cancel"]


def test_task_restriction_release_and_block_schema_guardrails() -> None:
    release_target = {
        "assignee_user_id": "00000000-0000-0000-0000-000000000001",
        "assignment_decision_id": "00000000-0000-0000-0000-000000000002",
        "authority_key": "authority-1",
        "role": "B",
        "task_id": "TASK-1",
        "task_uuid": "00000000-0000-0000-0000-000000000003",
        "task_work_artifact_id": "00000000-0000-0000-0000-000000000004",
    }

    valid_request = AdminTaskScopedRestrictionCreateRequest.model_validate(
        {
            "restricted_user_id": "00000000-0000-0000-0000-000000000001",
            "conflict_resolution": "release_and_block",
            "release_target": release_target,
        }
    )
    assert valid_request.release_target is not None

    try:
        AdminTaskScopedRestrictionCreateRequest.model_validate(
            {
                "restricted_user_id": "00000000-0000-0000-0000-000000000001",
                "conflict_resolution": "release_and_block",
            }
        )
    except ValueError as exc:
        assert "release_target is required for release_and_block" in str(exc)
    else:
        raise AssertionError("release_and_block without release_target should fail validation")

    try:
        AdminTaskScopedRestrictionCreateRequest.model_validate(
            {
                "restricted_user_id": "00000000-0000-0000-0000-000000000001",
                "conflict_resolution": "block_only",
                "release_target": release_target,
            }
        )
    except ValueError as exc:
        assert "release_target is only valid for release_and_block" in str(exc)
    else:
        raise AssertionError("block_only with release_target should fail validation")

    preview_without_target = TaskRestrictionConflictPreview.model_validate(
        {
            "case_uuid": "00000000-0000-0000-0000-000000000010",
            "case_id": "CASE001",
            "task_key": "anes_b_evaluation",
            "restricted_user_id": "00000000-0000-0000-0000-000000000001",
            "detail": "Conflict.",
            "choices": ["block_only", "release_and_block", "cancel"],
            "release_target": None,
        }
    )
    assert preview_without_target.choices == ["block_only", "cancel"]

    preview_default = TaskRestrictionConflictPreview.model_validate(
        {
            "case_uuid": "00000000-0000-0000-0000-000000000010",
            "case_id": "CASE001",
            "task_key": "anes_b_evaluation",
            "restricted_user_id": "00000000-0000-0000-0000-000000000001",
            "detail": "Conflict.",
        }
    )
    assert preview_default.choices == ["block_only", "cancel"]


def test_live_case_status_filter_contract_keeps_not_applicable_a_only(
    tmp_path: Path,
) -> None:
    schema = create_app(
        settings=_schema_settings(tmp_path),
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()
    parameters = schema["paths"]["/api/admin/cases"]["get"]["parameters"]
    status_params = {
        parameter["name"]: parameter["schema"]
        for parameter in parameters
        if parameter["name"] in {"a_status", "b_status", "c_status", "d_status"}
    }

    assert status_params["a_status"]["anyOf"][1]["enum"] == [
        "unassigned",
        "not_applicable",
    ]
    for name in ("b_status", "c_status", "d_status"):
        assert status_params[name]["anyOf"][1] == {
            "const": "unassigned",
            "type": "string",
        }


def test_live_task_role_filter_contract_is_bcd_only(tmp_path: Path) -> None:
    schema = create_app(
        settings=_schema_settings(tmp_path),
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()
    parameters = schema["paths"]["/api/admin/task-workspace/live/tasks"]["get"]["parameters"]
    role_schema = next(
        parameter["schema"] for parameter in parameters if parameter["name"] == "role"
    )

    assert role_schema["anyOf"][0]["enum"] == ["B", "C", "D"]


def test_admin_workspace_route_params_are_schema_constrained(tmp_path: Path) -> None:
    schema = create_app(
        settings=_schema_settings(tmp_path),
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()

    live_detail_params = {
        parameter["name"]: parameter["schema"]
        for parameter in schema["paths"]["/api/admin/task-workspace/live/tasks/{task_id}/detail"][
            "get"
        ]["parameters"]
    }
    assert live_detail_params["task_id"] == {
        "type": "string",
        "maxLength": 8,
        "minLength": 8,
        "pattern": "^[0-9A-Fa-f]{8}$",
        "title": "Task Id",
    }

    preview_detail_params = {
        parameter["name"]: parameter["schema"]
        for parameter in schema["paths"][
            "/api/admin/task-workspace/preview/blocks/{block_id}/cases/{case_id}/tasks/{task_key}"
        ]["get"]["parameters"]
    }
    assert preview_detail_params["case_id"] == {
        "type": "string",
        "maxLength": 8,
        "minLength": 8,
        "pattern": "^[0-9A-Fa-f]{8}$",
        "title": "Case Id",
    }
    assert preview_detail_params["task_key"]["enum"] == [
        "anes_a_workflow",
        "anes_a_evaluation",
        "anes_b_evaluation",
        "anes_c_evaluation",
        "anes_d_evaluation",
    ]


def test_dump_openapi_stable_ignores_env_and_excludes_dev_routes(
    tmp_path: Path,
    monkeypatch,
) -> None:
    env_data_dir = tmp_path / "env-data"
    output = tmp_path / "openapi.json"
    (tmp_path / ".env").write_text(
        "\n".join(
            [
                "STUDY_APP_APP_NAME=Env File Title",
                f"STUDY_APP_DATA_DIR={env_data_dir}",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(
        cli_app,
        ["dump-openapi", "--output", str(output), "--stable"],
        env={"STUDY_APP_APP_NAME": "Process Env Title"},
    )

    assert result.exit_code == 0, result.output
    schema = json.loads(output.read_text(encoding="utf-8"))
    assert schema["info"]["title"] == "ChatEHR Preop"
    assert not any(path.startswith("/api/dev") for path in schema["paths"])
    assert not env_data_dir.exists()


def test_dump_openapi_default_keeps_env_and_dev_route_behavior(
    tmp_path: Path,
    monkeypatch,
) -> None:
    data_dir = tmp_path / "runtime-data"
    output = tmp_path / "openapi.json"
    (tmp_path / ".env").write_text(
        "\n".join(
            [
                "STUDY_APP_APP_NAME=Env File Title",
                f"STUDY_APP_DATA_DIR={data_dir}",
                f"STUDY_APP_EXPORTS_DIR={data_dir / 'exports'}",
                f"STUDY_APP_BACKUP_DIR={data_dir / 'backups'}",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(
        cli_app,
        [
            "dump-openapi",
            "--output",
            str(output),
            "--database-url",
            "postgresql+psycopg://study_app:test@127.0.0.1:1/study_app",
        ],
    )

    assert result.exit_code == 0, result.output
    schema = json.loads(output.read_text(encoding="utf-8"))
    assert schema["info"]["title"] == "Env File Title"
    assert "/api/dev/reset-demo-data" in schema["paths"]
    assert data_dir.exists()


def test_dump_openapi_stable_can_include_dev_routes(tmp_path: Path) -> None:
    output = tmp_path / "openapi.json"

    result = CliRunner().invoke(
        cli_app,
        [
            "dump-openapi",
            "--output",
            str(output),
            "--stable",
            "--include-dev-routes",
        ],
    )

    assert result.exit_code == 0, result.output
    schema = json.loads(output.read_text(encoding="utf-8"))
    assert "/api/dev/reset-demo-data" in schema["paths"]


def test_publish_impact_row_schema_omits_force_release_legacy_alias(
    tmp_path: Path,
) -> None:
    schema = create_app(
        settings=_schema_settings(tmp_path),
        include_dev_routes=False,
        prepare_runtime=False,
    ).openapi()

    properties = schema["components"]["schemas"]["TaskWorkspacePublishImpactRow"]["properties"]
    assert "force_release_required_task_ids" in properties
    assert "force_release_task_ids" not in properties
