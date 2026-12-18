from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from typer.testing import CliRunner

from simulation import cli

runner = CliRunner()


def _write_json(path: Path, payload: dict[str, object]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_anes_matching_cli_default_stdout_is_compact(tmp_path, monkeypatch) -> None:
    manifest = _write_json(tmp_path / "manifest.json", {"ok": True})
    run_status = _write_json(
        tmp_path / "run_status.json",
        {"passed": True, "validation_mode": "strict", "acceptance_summary": {}},
    )
    acceptance = tmp_path / "scenario_acceptance.csv"
    acceptance.write_text("scenario,passed\nbalanced,True\n", encoding="utf-8")
    summary = tmp_path / "scenario_summary.csv"
    summary.write_text("scenario,metric,mean\nbalanced,x,1\n", encoding="utf-8")

    def fake_run_anes_matching_study(**kwargs):
        assert kwargs["validation_mode"] == "strict"
        return {
            "manifest": manifest,
            "run_status": run_status,
            "scenario_acceptance": acceptance,
            "scenario_summary": summary,
            "run_summary_rows": [{"noisy": True}],
            "scenario_summary_rows": [{"noisy": True}],
        }

    monkeypatch.setattr(cli, "scenarios_for_study_weeks", lambda *, weeks: {"balanced": object()})
    monkeypatch.setattr(cli, "config_for_study_weeks", lambda *, weeks: object())
    monkeypatch.setattr(cli, "run_anes_matching_study", fake_run_anes_matching_study)
    result = runner.invoke(cli.app, ["anes-matching", "--study-weeks", "4", "--no-write-traces"])

    assert result.exit_code == 0
    assert "Anes matching study complete." in result.stdout
    assert "Validation: strict; passed=True" in result.stdout
    assert "run_summary_rows" not in result.stdout
    assert "scenario_summary_rows" not in result.stdout


def test_anes_matching_cli_json_output_contract(tmp_path, monkeypatch) -> None:
    manifest = _write_json(tmp_path / "manifest.json", {"ok": True})
    run_status = _write_json(
        tmp_path / "run_status.json",
        {"passed": False, "validation_mode": "record_only", "acceptance_summary": {}},
    )
    acceptance = tmp_path / "scenario_acceptance.csv"
    acceptance.write_text("scenario,passed\nbalanced,False\n", encoding="utf-8")
    summary = tmp_path / "scenario_summary.csv"
    summary.write_text("scenario,metric,mean\nbalanced,x,1\n", encoding="utf-8")

    monkeypatch.setattr(
        cli,
        "run_anes_matching_study",
        lambda **_: {
            "manifest": manifest,
            "run_status": run_status,
            "scenario_acceptance": acceptance,
            "scenario_summary": summary,
        },
    )
    monkeypatch.setattr(cli, "scenarios_for_study_weeks", lambda *, weeks: {"balanced": object()})
    monkeypatch.setattr(cli, "config_for_study_weeks", lambda *, weeks: object())
    result = runner.invoke(
        cli.app,
        ["anes-matching", "--study-weeks", "4", "--json", "--validation-mode", "record_only"],
    )

    payload = json.loads(result.stdout)
    assert result.exit_code == 0
    assert payload["manifest"] == str(manifest)
    assert payload["run_status"]["validation_mode"] == "record_only"
    assert payload["scenario_acceptance"] == str(acceptance)


def test_hyperparameter_search_cli_default_stdout_is_compact(tmp_path, monkeypatch) -> None:
    manifest = _write_json(
        tmp_path / "manifest.json",
        {"execution": {"resolved_backend": "serial"}},
    )
    search_summary = _write_json(
        tmp_path / "search_summary.json",
        {
            "shared_cache_dir": str(tmp_path / "_cache"),
            "requested_backend": "auto",
            "resolved_backend": "serial",
            "selected_setting": {"setting_key": "x1-y1"},
            "expected_prefix_setting_count": 0,
            "shared_setting_cache_hits": 0,
            "fresh_setting_evaluations": 1,
        },
    )

    monkeypatch.setattr(
        cli,
        "run_hyperparameter_search",
        lambda **_: {"manifest": manifest, "search_summary": search_summary},
    )
    result = runner.invoke(cli.app, ["anes-matching-hyperparameter-search", "--sample-count", "4"])

    assert result.exit_code == 0
    assert "Anes matching hyperparameter search complete." in result.stdout
    assert "Backend: serial; selected=x1-y1" in result.stdout
    assert "run_summary_rows" not in result.stdout


def test_hyperparameter_search_cli_json_output_contract(tmp_path, monkeypatch) -> None:
    manifest = _write_json(
        tmp_path / "manifest.json",
        {"execution": {"resolved_backend": "process"}},
    )
    search_summary = _write_json(
        tmp_path / "search_summary.json",
        {
            "shared_cache_dir": str(tmp_path / "_cache"),
            "requested_backend": "auto",
            "resolved_backend": "process",
            "selected_setting": {"setting_key": "picked"},
            "expected_prefix_setting_count": 4,
            "shared_setting_cache_hits": 7,
            "fresh_setting_evaluations": 12,
        },
    )

    monkeypatch.setattr(
        cli,
        "run_hyperparameter_search",
        lambda **_: {"manifest": manifest, "search_summary": search_summary},
    )
    result = runner.invoke(
        cli.app,
        ["anes-matching-hyperparameter-search", "--sample-count", "4", "--json"],
    )

    payload = json.loads(result.stdout)
    assert result.exit_code == 0
    assert payload["manifest"] == str(manifest)
    assert payload["search_summary"] == str(search_summary)
    assert payload["resolved_backend"] == "process"
    assert payload["selected_setting_key"] == "picked"


def test_hyperparameter_search_cli_accepts_execution_backend_and_shared_cache_dir(
    tmp_path, monkeypatch
) -> None:
    captured: dict[str, object] = {}
    manifest = _write_json(
        tmp_path / "manifest.json",
        {"execution": {"resolved_backend": "serial"}},
    )
    search_summary = _write_json(
        tmp_path / "search_summary.json",
        {
            "shared_cache_dir": str(tmp_path / "_cache"),
            "requested_backend": "serial",
            "resolved_backend": "serial",
            "selected_setting": {"setting_key": "picked"},
            "expected_prefix_setting_count": 0,
            "shared_setting_cache_hits": 0,
            "fresh_setting_evaluations": 1,
        },
    )

    def fake_run_hyperparameter_search(*, output_dir=None, config=None):
        captured["output_dir"] = output_dir
        captured["config"] = config
        return {"manifest": manifest, "search_summary": search_summary}

    monkeypatch.setattr(cli, "run_hyperparameter_search", fake_run_hyperparameter_search)
    shared_cache_dir = tmp_path / "shared-cache"
    result = runner.invoke(
        cli.app,
        [
            "anes-matching-hyperparameter-search",
            "--sample-count",
            "4",
            "--execution-backend",
            "serial",
            "--shared-cache-dir",
            str(shared_cache_dir),
        ],
    )

    assert result.exit_code == 0
    assert captured["config"].execution_backend == "serial"
    assert captured["config"].shared_cache_dir == str(shared_cache_dir)


def test_hyperparameter_search_cli_help_describes_generic_prefix_expansion() -> None:
    result = runner.invoke(cli.app, ["anes-matching-hyperparameter-search", "--help"])

    assert result.exit_code == 0
    assert "2048 is the supported expansion path" not in result.stdout
    assert "larger runs can reuse a" in result.stdout
    assert "smaller run to a larger" in result.stdout
    assert "exact prefix settings" in result.stdout


def test_hyperparameter_search_visualize_cli_json_output_contract(
    tmp_path, monkeypatch
) -> None:
    output_dir = tmp_path / "viz"
    index = output_dir / "index.html"
    manifest = output_dir / "manifest.json"
    files = {"subset_ternary": output_dir / "subset.svg", "readme": output_dir / "README.md"}

    monkeypatch.setattr(
        cli,
        "generate_hyperparameter_search_visualizations",
        lambda **_: SimpleNamespace(
            output_dir=output_dir,
            index=index,
            manifest=manifest,
            files=files,
        ),
    )
    result = runner.invoke(
        cli.app,
        [
            "anes-matching-hyperparameter-search-visualize",
            "--run-dir",
            str(tmp_path / "run"),
            "--json",
            "--verbose",
        ],
    )

    payload = json.loads(result.stdout)
    assert result.exit_code == 0
    assert payload["output_dir"] == str(output_dir)
    assert payload["index"] == str(index)
    assert payload["manifest"] == str(manifest)
    assert payload["paths"]["subset_ternary"] == str(files["subset_ternary"])
