from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from study_app.models import BlockStatus, StudyBlock
from study_app.services.notifications import build_admin_cases_action_path

ADMIN_CASES_ROUTE_GOLDEN_PATH = (
    Path(__file__).resolve().parents[1]
    / "frontend"
    / "src"
    / "pages"
    / "admin"
    / "workspace"
    / "adminCasesRouteGolden.json"
)


class _ActionPathSession:
    def __init__(self, *, block_phase: BlockStatus | None = None) -> None:
        self.block_phase = block_phase

    def get(self, model, row_id):
        if model is StudyBlock and row_id is not None and self.block_phase is not None:
            return SimpleNamespace(phase=self.block_phase)
        return None


def _query(path: str) -> dict[str, list[str]]:
    parsed = urlparse(path)
    assert parsed.path == "/admin/cases"
    return parse_qs(parsed.query)


def _golden_cases() -> list[dict[str, object]]:
    with ADMIN_CASES_ROUTE_GOLDEN_PATH.open() as fixture:
        cases = json.load(fixture)
    assert isinstance(cases, list)
    return cases


def _block_phase(value: object) -> BlockStatus | None:
    if value is None:
        return None
    return BlockStatus(str(value))


@pytest.mark.parametrize(
    "golden_case",
    _golden_cases(),
    ids=lambda golden_case: str(golden_case["name"]),
)
def test_build_admin_cases_action_path_matches_shared_option_b_route_golden_fixture(
    monkeypatch,
    golden_case: dict[str, object],
) -> None:
    monkeypatch.setattr(
        "study_app.services.notifications.resolve_case_by_public_id",
        lambda session, value: None,
    )
    monkeypatch.setattr(
        "study_app.services.notifications.resolve_task_by_public_id",
        lambda session, value: None,
    )

    backend_args = golden_case["backendArgs"]
    expected_search = golden_case["expectedSearch"]
    assert isinstance(backend_args, dict)
    assert isinstance(expected_search, dict)

    path = build_admin_cases_action_path(
        _ActionPathSession(block_phase=_block_phase(golden_case.get("blockPhase"))),
        **backend_args,
    )
    query = _query(path)

    assert {key: values[0] for key, values in query.items()} == expected_search
    if query["workspace"] == ["planner"]:
        assert query["mode"] == ["preview"]
        assert query["view"] != ["cases"]
        assert "admin_queue" not in query
    else:
        assert query["mode"] == ["live"]
        if query["view"] == ["cases"]:
            assert "admin_queue" not in query


def test_build_admin_cases_action_path_uses_focus_params_without_case_filter() -> None:
    path = build_admin_cases_action_path(
        _ActionPathSession(),
        case_id="CASE-456",
        task_id="CASE-456:anes_c_evaluation",
        role="C",
        mode="live",
        view="cases",
    )
    query = _query(path)

    assert "case_id" not in query
    assert query["focus_case_id"] == ["CASE-456"]
    assert query["focus_task_id"] == ["CASE-456:anes_c_evaluation"]
    assert query["focus_role"] == ["C"]
