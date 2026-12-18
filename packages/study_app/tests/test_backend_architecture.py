from __future__ import annotations

import ast
import importlib
import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError
from study_app.app import create_app
from study_app.config import Settings
from study_app.models import Task, TaskWorkArtifact
from study_app.schemas_workflow import (
    TaskEditLeaseIdentity,
    TaskSubmitRequest,
    TaskSummary,
    TaskWorkArtifactSummary,
    TerminalWorkflowCommandRequest,
)

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PACKAGE_ROOT / "src" / "study_app"
MIGRATED_SERVICE_MODULES = [
    "services/admin/analytics.py",
    "services/admin/blocks.py",
    "services/admin/case_explorer.py",
    "services/admin/cases.py",
    "services/admin/dashboard.py",
    "services/admin/operations/study_clock.py",
    "services/admin/shared.py",
    "services/admin/task_workspace/page.py",
    "services/admin/task_workspace/live.py",
    "services/admin/task_workspace/preview.py",
    "services/admin/timeline.py",
    "services/admin_corrections.py",
    "services/block_planner.py",
    "services/block_planner_publish.py",
    "services/block_planner_versions.py",
    "services/blocks.py",
    "services/assignment_exposure.py",
    "services/planner_publish_executor.py",
    "services/planner_publish_plan.py",
    "services/public_ids.py",
    "services/runtime_settings.py",
    "services/selection.py",
    "services/study_clock.py",
    "services/transitions/admin_release.py",
    "services/transitions/anes_a_workflow.py",
    "services/transitions/common.py",
    "services/transitions/reviewer_assignment_eligibility.py",
    "services/transitions/task_progression.py",
    "services/case_commands.py",
    "services/users.py",
    "services/workflow_common.py",
    "services/workflow_context.py",
    "services/workflow_drafts.py",
]
MIGRATED_ROUTE_MODULES = [
    "routes/_helpers.py",
    "routes/admin/cases.py",
    "routes/admin/operations.py",
    "routes/admin/task_workspace.py",
    "routes/admin/task_workspace_preview.py",
    "routes/cases.py",
    "routes/tasks.py",
    "routes/users.py",
]
TASK_MUTABLE_WORK_FIELD_NAMES = {
    "task_step",
    "timer_state",
    "opened_at",
    "started_at",
    "plan_completed_at",
    "manual_chart_review_completed_at",
    "initial_plan_completed_at",
    "chat_ehr_chart_review_completed_at",
    "updated_plan_completed_at",
    "questionnaire_started_at",
    "submitted_at",
    "locked_at",
    "draft_version",
    "final_version",
    "raw_elapsed_seconds",
    "system_active_seconds",
    "self_reported_inactive_seconds",
    "adjusted_active_seconds",
    "milestone_timings_json",
    "initial_plan_raw_elapsed_seconds",
    "initial_plan_active_seconds",
    "plan_completion_raw_elapsed_seconds",
    "plan_completion_active_seconds",
}
TASK_WORK_FIELD_GATE_ROOTS = [
    SOURCE_ROOT / "services",
    SOURCE_ROOT / "routes",
]
TASK_WORK_FIELD_GATE_EXEMPT_PATHS = {
    "models.py",
}
TASK_WORK_FIELD_GATE_EXEMPT_DIRS = {
    "alembic",
}
PROJECTION_SYNC_HELPER_NAMES = {
    "_copy_task_state_to_artifact",
    "_copy_artifact_state_to_task",
    "clear_task_work_state",
    "sync_task_from_current_artifact",
    "project_task_from_artifact",
    "sync_current_artifact_from_task",
    "task_projection_has_started_work",
}
TIMING_RELEVANT_TASK_EVENT_TYPE_NAMES = {
    "TASK_STARTED",
    "TASK_RESUMED",
    "TASK_HEARTBEAT",
    "QUESTIONNAIRE_STARTED",
    "TASK_PAUSED",
    "PLAN_COMPLETED",
    "TASK_LOCKED",
    "TASK_RELEASED",
}


def _function_source(path: Path, function_name: str) -> str:
    contents = path.read_text(encoding="utf-8")
    tree = ast.parse(contents)
    lines = contents.splitlines()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == function_name:
            assert node.end_lineno is not None
            return "\n".join(lines[node.lineno - 1 : node.end_lineno])
    raise AssertionError(f"Function {function_name} not found in {path}")


def _production_python_paths() -> list[Path]:
    paths: list[Path] = []
    for root in TASK_WORK_FIELD_GATE_ROOTS:
        paths.extend(root.rglob("*.py"))
    return sorted(
        path
        for path in paths
        if path.relative_to(SOURCE_ROOT).parts[0] not in TASK_WORK_FIELD_GATE_EXEMPT_DIRS
        and path.relative_to(SOURCE_ROOT).as_posix() not in TASK_WORK_FIELD_GATE_EXEMPT_PATHS
    )


def _is_task_like_name(name: str) -> bool:
    return name == "task" or name.endswith("_task") or name.endswith("Task")


def _annotation_names(annotation: ast.AST | None) -> set[str]:
    if annotation is None:
        return set()
    if isinstance(annotation, ast.Name):
        return {annotation.id}
    if isinstance(annotation, ast.Attribute):
        return {annotation.attr}
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        try:
            return _annotation_names(ast.parse(annotation.value, mode="eval").body)
        except SyntaxError:
            return {annotation.value}
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        return _annotation_names(annotation.left) | _annotation_names(annotation.right)
    if isinstance(annotation, ast.Subscript):
        return _annotation_names(annotation.value) | _annotation_names(annotation.slice)
    if isinstance(annotation, ast.Tuple):
        names: set[str] = set()
        for element in annotation.elts:
            names |= _annotation_names(element)
        return names
    return set()


def _is_task_model_arg(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == "Task"


def _is_task_fetch_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call) or not node.args:
        return False
    if not _is_task_model_arg(node.args[0]):
        return False
    if isinstance(node.func, ast.Attribute):
        return node.func.attr in {"get", "get_one", "get_optional"}
    return False


def _call_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _keyword_value(call: ast.Call, keyword_name: str) -> ast.AST | None:
    for keyword in call.keywords:
        if keyword.arg == keyword_name:
            return keyword.value
    return None


def _task_event_type_name(node: ast.AST | None) -> str | None:
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "TaskEventType"
    ):
        return node.attr
    return None


def _assigned_name(target: ast.AST) -> str | None:
    return target.id if isinstance(target, ast.Name) else None


class _TimingRelevantTaskEventVisitor(ast.NodeVisitor):
    def __init__(self, *, relative_path: str) -> None:
        self.relative_path = relative_path
        self.offenders: list[str] = []
        self._scopes: list[dict[str, str]] = [{}]

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._scopes.append({})
        self.generic_visit(node)
        self._scopes.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._scopes.append({})
        self.generic_visit(node)
        self._scopes.pop()

    def visit_Assign(self, node: ast.Assign) -> None:
        event_type_name = _task_event_type_name(node.value)
        for target in node.targets:
            name = _assigned_name(target)
            if name is None:
                continue
            if event_type_name is None:
                self._scopes[-1].pop(name, None)
            else:
                self._scopes[-1][name] = event_type_name
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        name = _assigned_name(node.target)
        if name is not None:
            event_type_name = _task_event_type_name(node.value)
            if event_type_name is None:
                self._scopes[-1].pop(name, None)
            else:
                self._scopes[-1][name] = event_type_name
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if _call_name(node.func) == "log_task_event":
            event_type_name = self._resolve_event_type_name(_keyword_value(node, "event_type"))
            if event_type_name in TIMING_RELEVANT_TASK_EVENT_TYPE_NAMES:
                self.offenders.append(f"{self.relative_path}:{node.lineno}:{event_type_name}")
        self.generic_visit(node)

    def _resolve_event_type_name(self, node: ast.AST | None) -> str | None:
        direct_name = _task_event_type_name(node)
        if direct_name is not None:
            return direct_name
        if isinstance(node, ast.Name):
            for scope in reversed(self._scopes):
                if node.id in scope:
                    return scope[node.id]
        return None


def _timing_relevant_task_event_offenders(
    contents: str,
    *,
    relative_path: str,
) -> list[str]:
    visitor = _TimingRelevantTaskEventVisitor(relative_path=relative_path)
    visitor.visit(ast.parse(contents))
    return visitor.offenders


def _task_typed_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for arg in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]:
                if "Task" in _annotation_names(arg.annotation):
                    names.add(arg.arg)
            if node.args.vararg is not None and "Task" in _annotation_names(
                node.args.vararg.annotation
            ):
                names.add(node.args.vararg.arg)
            if node.args.kwarg is not None and "Task" in _annotation_names(
                node.args.kwarg.annotation
            ):
                names.add(node.args.kwarg.arg)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and "Task" in _annotation_names(node.annotation):
                names.add(node.target.id)
        elif isinstance(node, ast.Assign) and _is_task_fetch_call(node.value):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
    return names


def _is_task_instance_name(name: str, typed_task_names: set[str]) -> bool:
    return name in typed_task_names or _is_task_like_name(name)


def test_services_do_not_depend_on_fastapi_http_exceptions() -> None:
    offenders: list[str] = []
    for path in sorted((SOURCE_ROOT / "services").rglob("*.py")):
        contents = path.read_text(encoding="utf-8")
        if "HTTPException" in contents:
            offenders.append(path.relative_to(PACKAGE_ROOT).as_posix())
    assert offenders == []


def test_migrated_service_modules_do_not_raise_legacy_value_errors() -> None:
    offenders: list[str] = []
    for relative_path in MIGRATED_SERVICE_MODULES:
        contents = (SOURCE_ROOT / relative_path).read_text(encoding="utf-8")
        if "raise ValueError(" in contents:
            offenders.append(relative_path)
    assert offenders == []


def test_migrated_route_modules_do_not_special_case_legacy_value_errors() -> None:
    offenders: list[str] = []
    for relative_path in MIGRATED_ROUTE_MODULES:
        contents = (SOURCE_ROOT / relative_path).read_text(encoding="utf-8")
        if "ValueError" in contents:
            offenders.append(relative_path)
    assert offenders == []


def test_routes_do_not_expose_assignment_preview_response_model() -> None:
    offenders: list[str] = []
    for path in sorted((SOURCE_ROOT / "routes").rglob("*.py")):
        contents = path.read_text(encoding="utf-8")
        if "response_model=AssignmentPreviewResponse" in contents:
            offenders.append(path.relative_to(PACKAGE_ROOT).as_posix())
    assert offenders == []


def test_legacy_terminal_workflow_routes_stay_removed(tmp_path: Path) -> None:
    settings = Settings(
        environment="test",
        database_url="postgresql+psycopg://study_app:test@127.0.0.1:1/study_app",
        exports_dir=tmp_path / "exports",
        backup_dir=tmp_path / "backups",
        password_salt="test-salt",
    )
    app_route_paths = {getattr(route, "path", "") for route in create_app(settings=settings).routes}
    forbidden_paths = {
        "/api/cases/{case_id}/steps/manual-chart-review-complete",
        "/api/cases/{case_id}/steps/initial-plan-complete",
        "/api/cases/{case_id}/steps/chat-ehr-chart-review-complete",
        "/api/cases/{case_id}/steps/updated-plan-complete",
        "/api/tasks/{task_id}/steps/plan-complete",
        "/api/tasks/{task_id}/submit",
        "/api/tasks/{task_id}/reviewer-eligibility",
        "/api/tasks/{task_id}/assignment-concerns/current/respond",
        "/api/tasks/{task_id}/start",
    }
    assert forbidden_paths.isdisjoint(app_route_paths)


def test_timing_relevant_task_events_use_canonical_timing_recorder() -> None:
    offenders: list[str] = []
    for path in _production_python_paths():
        relative_path = path.relative_to(SOURCE_ROOT).as_posix()
        if relative_path == "services/task_timer_events.py":
            continue
        contents = path.read_text(encoding="utf-8")
        offenders.extend(
            _timing_relevant_task_event_offenders(contents, relative_path=relative_path)
        )
    assert offenders == []


def test_timing_relevant_task_event_guard_catches_indirect_constants() -> None:
    contents = """
from study_app.models import TaskEventType
from study_app.services.events import log_task_event


def bypass(session, task):
    event_type = TaskEventType.TASK_STARTED
    log_task_event(session, task_id=task.id, event_type=event_type)
"""

    assert _timing_relevant_task_event_offenders(
        contents,
        relative_path="services/example.py",
    ) == ["services/example.py:8:TASK_STARTED"]


def test_production_task_events_use_event_logging_helper() -> None:
    offenders: list[str] = []
    for path in _production_python_paths():
        relative_path = path.relative_to(SOURCE_ROOT).as_posix()
        if relative_path == "services/events.py":
            continue
        contents = path.read_text(encoding="utf-8")
        tree = ast.parse(contents)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _call_name(node.func) == "TaskEvent":
                offenders.append(f"{relative_path}:{node.lineno}")
    assert offenders == []


def test_openapi_does_not_expose_phase_7_cutover_names_or_release_mirrors(
    tmp_path: Path,
) -> None:
    settings = Settings(
        environment="test",
        database_url="postgresql+psycopg://study_app:test@127.0.0.1:1/study_app",
        exports_dir=tmp_path / "exports",
        backup_dir=tmp_path / "backups",
        password_salt="test-salt",
    )
    openapi = create_app(settings=settings).openapi()
    schema_text = json.dumps(openapi)

    forbidden_schema_markers = [
        "AdminPlanner",
        "adminPlanner",
        "planner_snapshot",
        "snapshot_selection",
        "release_eligibility",
    ]
    assert [marker for marker in forbidden_schema_markers if marker in schema_text] == []

    migrated_task_surface_schemas = [
        "AdminWorkspaceCaseDetail",
        "AdminWorkspaceCaseListItem",
        "AdminWorkspaceDetailCaseItem",
        "AdminWorkspaceDetailTaskCard",
        "AdminWorkspaceTaskCard",
        "AdminWorkspaceTaskDetail",
        "AdminWorkspaceTaskListItem",
    ]
    schemas = openapi["components"]["schemas"]
    offenders = {
        name: sorted(
            {
                "release_action",
                "release_eligibility",
            }
            & set(schemas[name].get("properties", {}))
        )
        for name in migrated_task_surface_schemas
        if name in schemas
        and {
            "release_action",
            "release_eligibility",
        }
        & set(schemas[name].get("properties", {}))
    }
    assert offenders == {}


def test_frontend_admin_search_contract_does_not_expose_phase_7_route_shims() -> None:
    contract_path = PACKAGE_ROOT / "frontend" / "src" / "api" / "contracts" / "adminSearch.ts"
    contents = contract_path.read_text(encoding="utf-8")

    forbidden_markers = [
        "AdminPlanner",
        "adminPlanner",
        "planner_snapshot",
        "snapshot_selection",
        "release_eligibility",
    ]
    assert [marker for marker in forbidden_markers if marker in contents] == []


def test_openapi_preserves_task_work_and_case_classification_contracts(
    tmp_path: Path,
) -> None:
    settings = Settings(
        environment="test",
        database_url="postgresql+psycopg://study_app:test@127.0.0.1:1/study_app",
        exports_dir=tmp_path / "exports",
        backup_dir=tmp_path / "backups",
        password_salt="test-salt",
    )
    schemas = create_app(settings=settings).openapi()["components"]["schemas"]

    task_summary_properties = set(schemas["TaskSummary"]["properties"])
    artifact_summary_properties = set(schemas["TaskWorkArtifactSummary"]["properties"])
    assert TASK_MUTABLE_WORK_FIELD_NAMES.isdisjoint(task_summary_properties)
    assert TASK_MUTABLE_WORK_FIELD_NAMES <= artifact_summary_properties
    assert {
        "current_work_artifact_id",
        "current_assignment_decision_id",
        "ownership_time_seconds",
    } <= task_summary_properties
    task_context_properties = set(schemas["TaskContextResponse"]["properties"])
    assert {"case_artifact", "current_work_artifact"} <= task_context_properties
    assert "artifact" not in task_context_properties

    assert "case_classification" in schemas["CaseCreateRequest"]["required"]
    assert "case_classification" not in schemas["CaseSummary"]["properties"]


def test_task_summary_schema_keeps_mutable_work_fields_on_artifact_summary() -> None:
    task_summary_fields = set(TaskSummary.model_fields)
    artifact_summary_fields = set(TaskWorkArtifactSummary.model_fields)

    assert TASK_MUTABLE_WORK_FIELD_NAMES.isdisjoint(task_summary_fields)
    assert TASK_MUTABLE_WORK_FIELD_NAMES <= artifact_summary_fields


def test_workflow_inactive_seconds_requests_reject_negative_values() -> None:
    with pytest.raises(ValidationError):
        TaskSubmitRequest(
            draft_version=1,
            plan_text="Plan",
            self_reported_inactive_seconds=-1,
        )

    with pytest.raises(ValidationError):
        TerminalWorkflowCommandRequest(
            command_id="architecture-command",
            command_type="TASK_PLAN_COMPLETE",
            lease_identity=TaskEditLeaseIdentity(
                client_device_id="device",
                client_session_id="session",
                tab_instance_id="tab",
                task_work_artifact_id="00000000-0000-0000-0000-000000000001",
            ),
            expected_task_work_artifact_id="00000000-0000-0000-0000-000000000001",
            expected_final_version=0,
            plan_text="Plan",
            self_reported_inactive_seconds=-1,
        )


def test_openapi_exposes_inactive_seconds_minimum(tmp_path: Path) -> None:
    settings = Settings(
        environment="test",
        database_url="postgresql+psycopg://study_app:test@127.0.0.1:1/study_app",
        exports_dir=tmp_path / "exports",
        backup_dir=tmp_path / "backups",
        password_salt="test-salt",
    )
    schemas = create_app(settings=settings).openapi()["components"]["schemas"]

    terminal_schema = schemas["TerminalWorkflowCommandRequest"]
    assert terminal_schema["properties"]["self_reported_inactive_seconds"]["minimum"] == 0
    assert "timer_snapshot" not in terminal_schema["required"]
    assert "expected_final_version" in terminal_schema["required"]


def test_removed_backend_compatibility_modules_stay_deleted() -> None:
    removed = [
        SOURCE_ROOT / "services" / "admin_views_analytics.py",
        SOURCE_ROOT / "services" / "admin_views_blocks.py",
        SOURCE_ROOT / "services" / "admin_views_cases.py",
        SOURCE_ROOT / "services" / "admin_views.py",
        SOURCE_ROOT / "services" / "admin_views_shared.py",
        SOURCE_ROOT / "services" / "admin_views_task_workspace.py",
        SOURCE_ROOT / "services" / "admin_views_timeline.py",
        SOURCE_ROOT / "services" / "admin_workspace.py",
        SOURCE_ROOT / "routes" / "admin" / "study_clock.py",
    ]
    assert [path.relative_to(PACKAGE_ROOT).as_posix() for path in removed if path.exists()] == []


def test_backend_production_code_does_not_import_removed_compatibility_modules() -> None:
    offenders: dict[str, list[str]] = {}
    forbidden_imports = {
        "study_app.services.admin_views": re.compile(
            r"(?:from|import)\s+study_app\.services\.admin_views(?:\s|$)"
        ),
        "study_app.services.admin_workspace": re.compile(
            r"(?:from|import)\s+study_app\.services\.admin_workspace(?:\s|$)"
        ),
        "study_app.routes.admin.study_clock": re.compile(
            r"(?:from|import)\s+study_app\.routes\.admin\.study_clock(?:\s|$)"
        ),
        "study_app.services.admin_views_analytics": re.compile(
            r"(?:from|import)\s+study_app\.services\.admin_views_analytics(?:\s|$)"
        ),
        "study_app.services.admin_views_blocks": re.compile(
            r"(?:from|import)\s+study_app\.services\.admin_views_blocks(?:\s|$)"
        ),
        "study_app.services.admin_views_cases": re.compile(
            r"(?:from|import)\s+study_app\.services\.admin_views_cases(?:\s|$)"
        ),
        "study_app.services.admin_views_shared": re.compile(
            r"(?:from|import)\s+study_app\.services\.admin_views_shared(?:\s|$)"
        ),
        "study_app.services.admin_views_task_workspace": re.compile(
            r"(?:from|import)\s+study_app\.services\.admin_views_task_workspace(?:\s|$)"
        ),
        "study_app.services.admin_views_timeline": re.compile(
            r"(?:from|import)\s+study_app\.services\.admin_views_timeline(?:\s|$)"
        ),
    }
    for path in sorted(SOURCE_ROOT.rglob("*.py")):
        contents = path.read_text(encoding="utf-8")
        hits = [marker for marker, pattern in forbidden_imports.items() if pattern.search(contents)]
        if hits:
            offenders[path.relative_to(PACKAGE_ROOT).as_posix()] = hits
    assert offenders == {}


def test_secondary_workflow_release_command_authority_stays_quarantined() -> None:
    lifecycle_api = importlib.import_module("study_app.services.secondary_workflow_lifecycle")
    forbidden_public_names = {
        "SecondaryWorkflowReleaseCommandAuthority",
        "release_command_authority_for_facts",
    }
    quarantined_private_names = {
        "_SecondaryWorkflowReleaseCommandAuthority",
        "_release_command_authority_for_facts",
        "_release_command_authority_key",
    }
    command_authority_path = "services/secondary_workflow_lifecycle/command_authority.py"
    quarantine_allowed_paths = {
        command_authority_path,
        "services/secondary_workflow_lifecycle/release_policy.py",
    }

    assert forbidden_public_names.isdisjoint(set(lifecycle_api.__all__))
    assert [name for name in sorted(forbidden_public_names) if hasattr(lifecycle_api, name)] == []

    public_name_offenders: list[str] = []
    private_name_offenders: dict[str, list[str]] = {}
    forbidden_import_modules = {
        "study_app.services.secondary_workflow_lifecycle",
        "study_app.services.secondary_workflow_lifecycle.command_authority",
    }
    for path in _production_python_paths():
        relative_path = path.relative_to(SOURCE_ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        private_hits: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module in forbidden_import_modules:
                imported_names = {alias.name for alias in node.names}
                public_hits = forbidden_public_names & imported_names
                if public_hits and relative_path != command_authority_path:
                    public_name_offenders.append(relative_path)
                private_hits.extend(sorted(quarantined_private_names & imported_names))
            elif isinstance(node, ast.Attribute) and node.attr in forbidden_public_names:
                if relative_path != command_authority_path:
                    public_name_offenders.append(relative_path)
            elif isinstance(node, ast.Attribute) and node.attr in quarantined_private_names:
                private_hits.append(node.attr)
            elif isinstance(node, ast.Name) and node.id in quarantined_private_names:
                private_hits.append(node.id)
        if private_hits and relative_path not in quarantine_allowed_paths:
            private_name_offenders[relative_path] = sorted(set(private_hits))
    assert sorted(set(public_name_offenders)) == []
    assert private_name_offenders == {}


def test_release_and_block_conflict_target_is_not_reexported_from_transitions() -> None:
    helper_name = "release_and_block_conflict_command_target"
    legacy_module_name = "study_app.services.transitions.admin_release"
    allowed_module_name = "study_app.services.secondary_workflow_lifecycle.admin_release_targets"

    legacy_module = importlib.import_module(legacy_module_name)
    allowed_module = importlib.import_module(allowed_module_name)
    assert hasattr(allowed_module, helper_name)
    assert not hasattr(legacy_module, helper_name)

    offenders: dict[str, list[str]] = {}
    for path in _production_python_paths():
        relative_path = path.relative_to(SOURCE_ROOT).as_posix()
        contents = path.read_text(encoding="utf-8")
        tree = ast.parse(contents)
        legacy_module_aliases: set[str] = set()
        hits: list[str] = []

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == legacy_module_name and alias.asname:
                        legacy_module_aliases.add(alias.asname)
            elif isinstance(node, ast.ImportFrom):
                imported_names = {alias.name for alias in node.names}
                if helper_name in imported_names and node.module != allowed_module_name:
                    hits.append(f"line {node.lineno}: from {node.module} import {helper_name}")
                if node.module == legacy_module_name and "*" in imported_names:
                    hits.append(f"line {node.lineno}: from {legacy_module_name} import *")
                if node.module == "study_app.services.transitions":
                    for alias in node.names:
                        if alias.name == "admin_release":
                            legacy_module_aliases.add(alias.asname or alias.name)

        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and node.attr == helper_name
                and isinstance(node.value, ast.Name)
                and node.value.id in legacy_module_aliases
            ):
                hits.append(f"line {node.lineno}: {node.value.id}.{helper_name}")

        if hits:
            offenders[relative_path] = sorted(set(hits))

    assert offenders == {}


def test_release_command_targets_are_constructed_only_by_lifecycle_boundary() -> None:
    allowed_call_paths = {
        "schemas_admin.py",
        "services/secondary_workflow_lifecycle/admin_release_targets.py",
    }
    offenders: dict[str, list[str]] = {}

    for path in _production_python_paths():
        relative_path = path.relative_to(SOURCE_ROOT).as_posix()
        hits: list[str] = []
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "ReleaseCommandTarget"
                and relative_path not in allowed_call_paths
            ):
                hits.append(f"line {node.lineno}: ReleaseCommandTarget(...)")
        if hits:
            offenders[relative_path] = hits

    assert offenders == {}


def test_restriction_effect_surface_policy_is_not_redeclared_outside_release_policy() -> None:
    release_policy_path = "services/secondary_workflow_lifecycle/release_policy.py"
    surface_names = {
        "release_dialog",
        "bulk_preview",
        "release_and_block_conflict_preview",
    }
    offenders: dict[str, list[str]] = {}

    for path in _production_python_paths():
        relative_path = path.relative_to(SOURCE_ROOT).as_posix()
        if relative_path == release_policy_path:
            continue
        hits: list[str] = []
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
                literal_strings = {
                    element.value
                    for element in node.elts
                    if isinstance(element, ast.Constant) and isinstance(element.value, str)
                }
                if len(surface_names & literal_strings) >= 2:
                    hits.append(f"line {node.lineno}: release-effect surface policy literal")
            elif (
                isinstance(node, ast.Name)
                and node.id == "RESTRICTION_EFFECT_SURFACES"
                and relative_path != release_policy_path
            ):
                hits.append(f"line {node.lineno}: RESTRICTION_EFFECT_SURFACES")
        if hits:
            offenders[relative_path] = sorted(set(hits))

    assert offenders == {}


def test_production_live_work_writes_use_task_work_context_boundary() -> None:
    assert not (SOURCE_ROOT / "services" / "transitions" / "live_task_work.py").exists()

    forbidden_import = re.compile(
        r"(?:from|import)\s+study_app\.services\.transitions\.live_task_work(?:\s|$)"
    )
    offenders: list[str] = []
    for path in sorted(SOURCE_ROOT.rglob("*.py")):
        contents = path.read_text(encoding="utf-8")
        if forbidden_import.search(contents):
            offenders.append(path.relative_to(PACKAGE_ROOT).as_posix())
    assert offenders == []

    draft_helpers = (SOURCE_ROOT / "services" / "workflow_drafts.py").read_text(encoding="utf-8")
    assert "work: TaskWorkContext" in draft_helpers
    assert "require_current_task_work_artifact" not in draft_helpers
    assert "project_task_from_artifact" not in draft_helpers


def test_workflow_current_work_reads_use_task_work_context_boundary() -> None:
    target_paths = [
        SOURCE_ROOT / "services" / "workflow_common.py",
        SOURCE_ROOT / "services" / "workflow_drafts.py",
        SOURCE_ROOT / "services" / "workflow_context.py",
    ]
    forbidden_usage = re.compile(r"\bcurrent_task_work_artifact\b")
    offenders: list[str] = []
    for path in target_paths:
        contents = path.read_text(encoding="utf-8")
        if forbidden_usage.search(contents):
            offenders.append(path.relative_to(PACKAGE_ROOT).as_posix())

    assert offenders == []


def test_production_code_does_not_define_or_import_task_projection_sync_helpers() -> None:
    offenders: dict[str, list[str]] = {}
    for path in _production_python_paths():
        relative_path = path.relative_to(SOURCE_ROOT).as_posix()
        contents = path.read_text(encoding="utf-8")
        tree = ast.parse(contents)
        hits: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in PROJECTION_SYNC_HELPER_NAMES:
                    hits.append(f"def {node.name}")
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name in PROJECTION_SYNC_HELPER_NAMES:
                        hits.append(f"import {alias.name}")
            elif isinstance(node, ast.Attribute) and node.attr in PROJECTION_SYNC_HELPER_NAMES:
                hits.append(node.attr)
        if hits:
            offenders[relative_path] = sorted(set(hits))

    assert offenders == {}


def test_production_code_does_not_read_or_write_task_mutable_work_fields() -> None:
    offenders: dict[str, list[str]] = {}
    for path in _production_python_paths():
        relative_path = path.relative_to(SOURCE_ROOT).as_posix()
        contents = path.read_text(encoding="utf-8")
        tree = ast.parse(contents)
        lines = contents.splitlines()
        typed_task_names = _task_typed_names(tree)
        hits: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                if node.attr not in TASK_MUTABLE_WORK_FIELD_NAMES:
                    continue
                if isinstance(node.value, ast.Name):
                    name = node.value.id
                    if name == "Task" or _is_task_instance_name(name, typed_task_names):
                        hits.append(
                            f"{relative_path}:{node.lineno}: {lines[node.lineno - 1].strip()}"
                        )
                continue
            if not isinstance(node, ast.Call):
                continue
            if not isinstance(node.func, ast.Name) or node.func.id not in {"getattr", "setattr"}:
                continue
            if len(node.args) < 2:
                continue
            target, field = node.args[0], node.args[1]
            if not isinstance(target, ast.Name) or not _is_task_instance_name(
                target.id,
                typed_task_names,
            ):
                continue
            if (
                not isinstance(field, ast.Constant)
                or field.value not in TASK_MUTABLE_WORK_FIELD_NAMES
            ):
                continue
            hits.append(f"{relative_path}:{node.lineno}: {lines[node.lineno - 1].strip()}")
        if hits:
            offenders[relative_path] = hits

    assert offenders == {}


def test_task_mutable_work_fields_are_only_modeled_on_task_work_artifacts() -> None:
    task_columns = set(Task.__table__.columns.keys())
    artifact_columns = set(TaskWorkArtifact.__table__.columns.keys())

    assert TASK_MUTABLE_WORK_FIELD_NAMES.isdisjoint(task_columns)
    assert TASK_MUTABLE_WORK_FIELD_NAMES <= artifact_columns
    assert {
        "id",
        "case_id",
        "role",
        "assignee_user_id",
        "current_work_artifact_id",
        "current_assignment_decision_id",
        "status",
        "due_at",
        "created_at",
        "updated_at",
    } <= task_columns


def test_case_and_user_routes_delegate_write_orchestration_to_services() -> None:
    forbidden_markers = {
        "routes/cases.py": [
            "create_case_for_anes_a(",
            "delete_case_for_anes_a(",
            "add_case_participant(",
            "remove_case_participant(",
        ],
        "routes/users.py": [
            "hash_password(",
            "admin_reset_user_password(",
            "create_reset_token(",
            "build_reset_url(",
            "create_notification(",
            "build_password_reset_email(",
        ],
    }
    offenders: dict[str, list[str]] = {}
    for relative_path, markers in forbidden_markers.items():
        contents = (SOURCE_ROOT / relative_path).read_text(encoding="utf-8")
        hits = [marker for marker in markers if marker in contents]
        if hits:
            offenders[relative_path] = hits
    assert offenders == {}


def test_spec_no_longer_claims_auth_has_no_email_dependency() -> None:
    spec_contents = (PACKAGE_ROOT / "SPEC.md").read_text(encoding="utf-8")
    assert "no email dependency" not in spec_contents
    assert "token shown in admin UI" not in spec_contents


def test_user_email_contract_is_non_nullable_across_model_and_schema() -> None:
    models_contents = (SOURCE_ROOT / "models.py").read_text(encoding="utf-8")
    schemas_contents = (SOURCE_ROOT / "schemas_auth.py").read_text(encoding="utf-8")
    assert "email: str = Field(sa_column=Column(String(255), nullable=False))" in models_contents
    assert "class UserSummary(APIModel):" in schemas_contents
    user_summary_section = schemas_contents.split("class UserSummary(APIModel):", maxsplit=1)[1]
    user_summary_section = user_summary_section.split(
        "class ActiveRaterOption(APIModel):",
        maxsplit=1,
    )[0]
    assert "email: str" in user_summary_section
    assert "email: str | None" not in user_summary_section


def test_fallback_ownership_apis_are_audit_only_and_compat_wrappers_removed() -> None:
    path = SOURCE_ROOT / "services" / "assignment_resolution.py"
    module_contents = path.read_text(encoding="utf-8")

    assert "def resolve_current_task_ownership(" not in module_contents
    assert "def resolve_active_secondary_assignment(" not in module_contents

    audit_inspector = _function_source(path, "inspect_current_task_ownership_for_audit")
    assert "_active_assignments_by_task_id(" in audit_inspector
    assert "_resolve_current_artifact_for_ownership(" in audit_inspector

    audit_only_names = [
        "inspect_current_task_ownership_for_audit",
        "inspect_active_secondary_assignment_for_audit",
    ]
    allowed_paths = {
        "services/assignment_resolution.py",
        "services/assignment_integrity.py",
    }
    offenders: dict[str, list[str]] = {}
    for source_path in sorted(SOURCE_ROOT.rglob("*.py")):
        relative_path = source_path.relative_to(SOURCE_ROOT).as_posix()
        if relative_path in allowed_paths:
            continue
        contents = source_path.read_text(encoding="utf-8")
        hits = [name for name in audit_only_names if name in contents]
        if hits:
            offenders[source_path.relative_to(PACKAGE_ROOT).as_posix()] = hits
    assert offenders == {}


def test_live_ownership_resolver_does_not_use_task_id_fallbacks() -> None:
    path = SOURCE_ROOT / "services" / "assignment_resolution.py"
    live_resolver = _function_source(path, "resolve_live_current_task_ownership")
    require_resolver = _function_source(path, "require_current_secondary_task_ownership")

    forbidden_markers = [
        "_resolve_current_artifact_for_ownership(",
        'source="task_id"',
        'source = "task_id"',
    ]
    assert [marker for marker in forbidden_markers if marker in live_resolver] == []
    assert "resolve_current_task_ownership(" not in require_resolver
    assert "resolve_live_current_task_ownership(" in require_resolver


def test_planner_publish_ownership_uses_shared_queue_reset_primitive() -> None:
    path = SOURCE_ROOT / "services" / "transitions" / "planner_publish_ownership.py"
    contents = path.read_text(encoding="utf-8")
    ensure_body = _function_source(path, "ensure_planner_queue_task")

    assert "ensure_task_for_ownership_queue(" in ensure_body
    assert "reset_secondary_task_for_reassignment(session, task=task)" in contents

    forbidden_markers = [
        "task.assignee_user_id = None",
        "task.current_assignment_decision_id = None",
        "task.current_work_artifact_id = None",
        "task.status = TaskStatus.TASK_NEEDS_REASSIGNMENT",
        "task.due_at = None",
        "clear_secondary_task_projection_for_reassignment_compatibility(session, task=task)",
    ]
    assert [marker for marker in forbidden_markers if marker in contents] == []


def test_planner_publish_uses_plan_executor_boundary() -> None:
    facade_path = SOURCE_ROOT / "services" / "block_planner_publish.py"
    executor_path = SOURCE_ROOT / "services" / "planner_publish_executor.py"
    plan_path = SOURCE_ROOT / "services" / "planner_publish_plan.py"

    facade_publish = _function_source(facade_path, "publish_accepted_version_result")
    executor_contents = executor_path.read_text(encoding="utf-8")
    plan_contents = plan_path.read_text(encoding="utf-8")

    assert "build_planner_publish_plan(" in facade_publish
    assert "execute_planner_publish_plan(" in facade_publish
    assert "for role in PLANNER_EVALUATOR_ROLES" not in facade_publish
    assert "publish_planner_assignment_ownership(" not in facade_publish
    assert "upsert_assignment_queue_item(" not in facade_publish

    assert "AssignmentPreviewTaskRow" not in executor_contents
    assert "TaskWorkspacePublishImpactRow" not in executor_contents
    assert "TaskWorkspacePublishPreview" not in executor_contents
    assert ".apply_policy" not in executor_contents
    assert ".policy_reason_code" not in executor_contents
    assert "action.kind" in executor_contents

    assert "AssignmentPreviewResponse" not in plan_contents
    assert "class PlannerPublishPlan" in plan_contents
    assert "class PlannerPublishRowDecision" in plan_contents
    assert "class PlannerPublishRowSubject" in plan_contents
    assert "class PlannerPublishReviewerConstraints" in plan_contents
    assert "PublishAssignmentAction" in plan_contents
    assert "QueueAssignmentAction" in plan_contents


def test_assignment_queue_resolution_uses_case_role_identity_only() -> None:
    path = SOURCE_ROOT / "services" / "assignment_queue.py"
    contents = path.read_text(encoding="utf-8")
    tree = ast.parse(contents)
    function = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "resolve_assignment_queue_items"
    )
    keyword_only_args = [arg.arg for arg in function.args.kwonlyargs]
    body = _function_source(path, "resolve_assignment_queue_items")

    assert "task_id" not in keyword_only_args
    assert "get_open_queue_items_for_case_role(" in body
    assert "get_open_queue_items_for_task(" not in body


def test_no_separate_grading_workspace() -> None:
    forbidden = ("review_" + "round", "Review" + "Round", "review_" + "enabled", "/" + "reviews")
    for path in SOURCE_ROOT.rglob("*.py"):
        source = path.read_text()
        for token in forbidden:
            assert token not in source, (path, token)
