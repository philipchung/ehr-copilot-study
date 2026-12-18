from __future__ import annotations

import json
from pathlib import Path

import pytest
from study_app.constants import SECTION_KEYS
from study_app.models import StudyRole, TaskStep
from study_app.services.workflow_payloads import (
    normalize_chat_ehr_chart_review_payload,
    normalize_efficiency_questionnaire_payload,
    normalize_manual_chart_review_payload,
    normalize_utility_questionnaire_payload,
    normalize_workflow_owned_write_payload,
    validate_chat_ehr_chart_review_result,
    validate_efficiency_questionnaire,
    validate_efficiency_questionnaire_result,
    validate_manual_chart_review_payload,
    validate_manual_chart_review_result,
    validate_utility_questionnaire,
    validate_utility_questionnaire_result,
    validate_workflow_completion_payload,
)

from study_app import utility_scales

from .api_helpers import (
    _chat_ehr_payload,
    _manual_chart_review_payload,
    _utility_questionnaire_payload,
)


def test_manual_chart_review_explicit_blank_counts_as_resolved() -> None:
    payload = {
        "sections": [
            {
                "key": key,
                "entry": {"value": "", "explicit_blank": True},
            }
            for key in SECTION_KEYS
        ]
    }

    normalized = normalize_manual_chart_review_payload(payload)
    result = validate_manual_chart_review_result(payload)

    assert [section.key for section in normalized.sections] == list(SECTION_KEYS)
    assert result.is_valid
    assert validate_manual_chart_review_payload(payload) == []


def test_manual_chart_review_reports_malformed_entry_separately_from_missing_sections() -> None:
    payload = {
        "sections": [
            {
                "key": SECTION_KEYS[0],
                "entry": "not-an-object",
            }
        ]
    }

    result = validate_manual_chart_review_result(payload)

    assert not result.is_valid
    assert any(issue.code == "invalid_shape" for issue in result.issues)
    assert validate_manual_chart_review_payload(payload) == list(SECTION_KEYS[1:])


def test_manual_chart_review_rejects_malformed_section_shapes() -> None:
    payload = {
        "sections": [
            {
                "key": SECTION_KEYS[0],
                "entry": {"value": "Resolved", "explicit_blank": False},
            },
            "bad-section",
        ]
    }

    result = validate_manual_chart_review_result(payload)

    assert not result.is_valid
    assert any(issue.message == "Section entries must be objects." for issue in result.issues)


def test_chat_ehr_normalizes_missing_lookback_to_default_payload() -> None:
    payload = {
        "raw_text": "Header\nBody",
        "sections": [
            {
                "key": key,
                "entry": {"value": f"ChatEHR {key}", "explicit_blank": False},
            }
            for key in SECTION_KEYS
        ],
    }

    normalized = normalize_chat_ehr_chart_review_payload(payload)
    result = validate_chat_ehr_chart_review_result(payload)

    assert result.is_valid
    assert normalized.lookback.option is None
    assert normalized.lookback.custom_start_date is None
    assert normalized.lookback.custom_end_date is None
    assert [section.key for section in normalized.sections] == list(SECTION_KEYS)


def test_chat_ehr_rejects_malformed_lookback_shape() -> None:
    payload = {
        "raw_text": "Header\nBody",
        "lookback": "bad",
        "sections": [
            {
                "key": key,
                "entry": {"value": f"ChatEHR {key}", "explicit_blank": False},
            }
            for key in SECTION_KEYS
        ],
    }

    result = validate_chat_ehr_chart_review_result(payload)

    assert not result.is_valid
    assert any(
        issue.message == "ChatEHR lookback payload must be an object." for issue in result.issues
    )


def test_chat_ehr_rejects_invalid_lookback_option() -> None:
    payload = {
        "raw_text": "Header\nBody",
        "lookback": {"option": "bad-option"},
        "sections": [
            {
                "key": key,
                "entry": {"value": f"ChatEHR {key}", "explicit_blank": False},
            }
            for key in SECTION_KEYS
        ],
    }

    result = validate_chat_ehr_chart_review_result(payload)

    assert not result.is_valid
    assert any(issue.code == "invalid_value" for issue in result.issues)


def test_chat_ehr_requires_custom_lookback_dates_and_order() -> None:
    missing_dates = validate_chat_ehr_chart_review_result(
        {
            "raw_text": "Header\nBody",
            "lookback": {"option": "custom"},
            "sections": [
                {
                    "key": key,
                    "entry": {"value": f"ChatEHR {key}", "explicit_blank": False},
                }
                for key in SECTION_KEYS
            ],
        }
    )
    reversed_dates = validate_chat_ehr_chart_review_result(
        {
            "raw_text": "Header\nBody",
            "lookback": {
                "option": "custom",
                "custom_start_date": "2030-03-10",
                "custom_end_date": "2030-03-01",
            },
            "sections": [
                {
                    "key": key,
                    "entry": {"value": f"ChatEHR {key}", "explicit_blank": False},
                }
                for key in SECTION_KEYS
            ],
        }
    )

    assert any(
        issue.message == "Custom ChatEHR lookback start date is required."
        for issue in missing_dates.issues
    )
    assert any(
        issue.message == "Custom ChatEHR lookback end date is required."
        for issue in missing_dates.issues
    )
    assert any(
        issue.message == "Custom ChatEHR lookback start date must be on or before the end date."
        for issue in reversed_dates.issues
    )


def test_chat_ehr_rejects_malformed_raw_text_without_blurring_to_missing_only() -> None:
    payload = {
        "raw_text": {"value": "bad"},
        "sections": [
            {
                "key": key,
                "entry": {"value": f"ChatEHR {key}", "explicit_blank": False},
            }
            for key in SECTION_KEYS
        ],
    }

    result = validate_chat_ehr_chart_review_result(payload)

    assert not result.is_valid
    assert any(issue.message == "Raw ChatEHR output must be a string." for issue in result.issues)
    assert all(issue.message != "Raw ChatEHR output is required." for issue in result.issues)


def test_manual_chart_review_canonicalizes_legacy_section_labels() -> None:
    payload = _manual_chart_review_payload()
    airway_section = next(section for section in payload["sections"] if section["key"] == "airway")
    airway_section["label"] = "Airway"

    normalized = normalize_manual_chart_review_payload(payload)

    assert next(section for section in normalized.sections if section.key == "airway").label == (
        "Airway & Lines"
    )


def test_chat_ehr_canonicalizes_legacy_section_labels() -> None:
    payload = _chat_ehr_payload()
    airway_section = next(section for section in payload["sections"] if section["key"] == "airway")
    airway_section["label"] = "Airway"

    normalized = normalize_chat_ehr_chart_review_payload(payload)

    assert next(section for section in normalized.sections if section.key == "airway").label == (
        "Airway & Lines"
    )


def test_utility_questionnaire_normalizes_missing_sections_and_legacy_false_string() -> None:
    payload = {
        "sections": [
            {
                "key": "patient_info",
                "rating": "Helpful",
                "harm_severity": 1,
                "operational_consequence": 0,
                "rationale": {"value": "Useful summary", "explicit_blank": False},
            }
        ],
        "near_miss": "false",
        "clinical_impact": "No Impact",
    }

    normalized = normalize_utility_questionnaire_payload(payload)
    errors = validate_utility_questionnaire(payload)

    assert normalized.near_miss is False
    assert len(normalized.sections) == len(SECTION_KEYS)
    assert "Near-miss rationale is required when near-miss is true." not in errors
    assert errors == [f"Missing utility responses for: {', '.join(SECTION_KEYS[1:])}"]


def test_utility_questionnaire_distinguishes_malformed_sections_shape_from_missing_answers() -> (
    None
):
    malformed_sections = validate_utility_questionnaire_result({"sections": "bad"})
    missing_sections = validate_utility_questionnaire_result({})

    assert any(issue.code == "invalid_shape" for issue in malformed_sections.issues)
    assert not any(issue.code == "invalid_shape" for issue in missing_sections.issues)
    assert missing_sections.messages()[0] == (
        f"Missing utility responses for: {', '.join(SECTION_KEYS)}"
    )


def test_utility_questionnaire_rejects_invalid_rating_as_shape_issue() -> None:
    payload = {
        "sections": [
            {
                "key": SECTION_KEYS[0],
                "rating": "Not a rating",
                "rationale": {"value": "", "explicit_blank": False},
            }
        ],
        "near_miss": False,
        "clinical_impact": "No Impact",
    }

    result = validate_utility_questionnaire_result(payload)

    assert any(issue.code == "invalid_value" for issue in result.issues)
    missing_messages = [issue.message for issue in result.issues if issue.code == "missing_rating"]
    assert missing_messages == [f"Missing utility responses for: {', '.join(SECTION_KEYS[1:])}"]


def test_efficiency_questionnaire_coerces_boolean_strings() -> None:
    false_payload = {
        "additional_manual_chart_review": "false",
        "reason": {"value": "", "explicit_blank": False},
    }
    true_payload = {
        "additional_manual_chart_review": "true",
        "reason": {"value": "", "explicit_blank": False},
    }

    normalized_false = normalize_efficiency_questionnaire_payload(false_payload)

    assert normalized_false.additional_manual_chart_review is False
    assert validate_efficiency_questionnaire(false_payload) == []
    assert validate_efficiency_questionnaire(true_payload) == [
        "A reason is required when additional manual chart review is needed."
    ]


def test_efficiency_questionnaire_rejects_malformed_bool_without_blurring_to_missing_only() -> None:
    payload = {
        "additional_manual_chart_review": {"value": True},
        "reason": {"value": "", "explicit_blank": False},
    }

    result = validate_efficiency_questionnaire_result(payload)

    assert not result.is_valid
    assert any(issue.code == "invalid_value" for issue in result.issues)
    assert all(
        issue.message != "Additional manual chart review response is required."
        for issue in result.issues
    )


def test_workflow_owned_write_payload_canonicalizes_anes_a_subtrees_and_preserves_snapshots() -> (
    None
):
    manual_payload = _manual_chart_review_payload()
    for section in manual_payload["sections"]:
        section.pop("label", None)

    chat_payload = _chat_ehr_payload(
        lookback={
            "option": "custom",
            "custom_start_date": "2030-03-01",
            "custom_end_date": "2030-03-05",
        }
    )
    for section in chat_payload["sections"]:
        section.pop("label", None)

    result = normalize_workflow_owned_write_payload(
        role=StudyRole.A,
        task_step=TaskStep.CHAT_EHR_CHART_REVIEW,
        form_json={
            "manual_chart_review": manual_payload,
            "chat_ehr_chart_review": chat_payload,
            "initial_plan_snapshot": "Initial plan",
            "updated_plan_snapshot": "Updated plan",
        },
        questionnaire_json={
            "sections": [
                {
                    "key": "patient_info",
                    "rating": "Helpful",
                    "rationale": {"value": "Should be ignored pre-step", "explicit_blank": False},
                }
            ]
        },
    )

    assert result.blocking_messages() == []
    assert result.normalized.form_json["initial_plan_snapshot"] == "Initial plan"
    assert result.normalized.form_json["updated_plan_snapshot"] == "Updated plan"
    assert all(
        "label" in section
        for section in result.normalized.form_json["manual_chart_review"]["sections"]
    )
    assert all(
        "label" in section
        for section in result.normalized.form_json["chat_ehr_chart_review"]["sections"]
    )
    assert result.normalized.form_json["chat_ehr_chart_review"]["lookback"] == {
        "option": "custom",
        "custom_start_date": "2030-03-01",
        "custom_end_date": "2030-03-05",
    }
    assert result.normalized.questionnaire_json == {}


def test_workflow_owned_write_payload_gates_anes_a_questionnaire_until_utility_step() -> None:
    partial_questionnaire = {
        "sections": [
            {
                "key": "patient_info",
                "rating": "Helpful",
                "rationale": {"value": "Useful summary", "explicit_blank": False},
            }
        ]
    }

    pre_step_result = normalize_workflow_owned_write_payload(
        role=StudyRole.A,
        task_step=TaskStep.CHAT_EHR_CHART_REVIEW,
        form_json={},
        questionnaire_json=partial_questionnaire,
    )
    active_step_result = normalize_workflow_owned_write_payload(
        role=StudyRole.A,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        form_json={},
        questionnaire_json=partial_questionnaire,
    )

    assert pre_step_result.normalized.questionnaire_json == {}
    assert active_step_result.normalized.questionnaire_json["sections"][0]["rating"] == "Helpful"
    assert len(active_step_result.normalized.questionnaire_json["sections"]) == len(SECTION_KEYS)


def test_workflow_owned_write_payload_reports_blocking_shape_errors_for_invalid_subtrees() -> None:
    result = normalize_workflow_owned_write_payload(
        role=StudyRole.A,
        task_step=TaskStep.CHAT_EHR_CHART_REVIEW,
        form_json={
            "manual_chart_review": "bad",
            "chat_ehr_chart_review": {"raw_text": "Header", "lookback": "bad", "sections": []},
        },
        questionnaire_json={},
    )

    assert result.blocking_messages() == [
        "Manual chart review payload must be an object.",
        "ChatEHR lookback payload must be an object.",
    ]


def test_workflow_owned_write_payload_efficiency_differentiates_incomplete_vs_malformed() -> None:
    incomplete = normalize_workflow_owned_write_payload(
        role=StudyRole.D,
        task_step=TaskStep.EFFICIENCY_QUESTIONNAIRE,
        form_json={},
        questionnaire_json={
            "additional_manual_chart_review": "true",
            "reason": {"value": "", "explicit_blank": False},
        },
    )
    malformed = normalize_workflow_owned_write_payload(
        role=StudyRole.D,
        task_step=TaskStep.EFFICIENCY_QUESTIONNAIRE,
        form_json={},
        questionnaire_json={
            "additional_manual_chart_review": "bad",
            "reason": {"value": "", "explicit_blank": False},
        },
    )

    assert incomplete.blocking_messages() == []
    assert incomplete.normalized.questionnaire_json == {
        "additional_manual_chart_review": True,
        "reason": {"value": "", "explicit_blank": False},
    }
    assert malformed.blocking_messages() == [
        "Additional manual chart review response must be true, false, or the strings "
        "'true'/'false'."
    ]


def test_workflow_owned_write_payload_rejects_present_null_subtrees() -> None:
    result = normalize_workflow_owned_write_payload(
        role=StudyRole.A,
        task_step=TaskStep.CHAT_EHR_CHART_REVIEW,
        form_json={
            "manual_chart_review": None,
            "chat_ehr_chart_review": None,
        },
        questionnaire_json={},
    )

    assert result.blocking_messages() == [
        "Manual chart review payload must be an object.",
        "ChatEHR chart review payload must be an object.",
    ]


def test_workflow_completion_payload_is_separate_from_write_policy() -> None:
    write_result = normalize_workflow_owned_write_payload(
        role=StudyRole.A,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        form_json={"manual_chart_review": _manual_chart_review_payload()},
        questionnaire_json={},
    )
    completion_result = validate_workflow_completion_payload(
        role=StudyRole.A,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        questionnaire_json=write_result.normalized.questionnaire_json,
    )

    assert write_result.blocking_messages() == []
    assert not completion_result.is_valid
    assert completion_result.messages()[0].startswith("Missing utility responses for:")


@pytest.mark.parametrize("role", [StudyRole.A, StudyRole.B, StudyRole.C])
@pytest.mark.parametrize("impact", ["Changed Plan", "Refined Plan", "Confirmed Plan"])
def test_grade_requirements_for_drafts_and_submissions(role: StudyRole, impact: str) -> None:
    payload = _utility_questionnaire_payload()
    payload["sections"][0].update(rating="Harmful", harm_severity=None, operational_consequence=2)
    payload.update(
        near_miss=True, clinical_impact=impact, clinical_impact_operational_consequence=None
    )
    draft = normalize_workflow_owned_write_payload(
        role=role,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        form_json={},
        questionnaire_json=payload,
    )
    assert not draft.blocking_messages()
    result = validate_workflow_completion_payload(
        role=role,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        questionnaire_json=draft.normalized.questionnaire_json,
    )
    assert {issue.path for issue in result.issues if issue.code == "missing_grade"} == {
        ("sections", 0, "harm_severity"),
        ("near_miss_harm_severity",),
        ("near_miss_operational_consequence",),
        ("clinical_impact_operational_consequence",),
    }
    payload["sections"][0]["harm_severity"] = 4
    payload.update(
        near_miss_harm_severity=0,
        near_miss_operational_consequence=0,
        clinical_impact_operational_consequence=1,
    )
    complete = validate_utility_questionnaire_result(payload)
    assert complete.is_valid
    assert complete.normalized.model_dump() == payload
    payload["sections"][0]["rating"] = "Not Helpful"
    payload.update(near_miss=False, clinical_impact="No Impact")
    cleared = validate_utility_questionnaire_result(payload)
    assert cleared.is_valid
    assert cleared.normalized.sections[0].harm_severity is None
    assert cleared.normalized.sections[0].operational_consequence is None
    assert cleared.normalized.near_miss_harm_severity is None
    assert cleared.normalized.near_miss_operational_consequence is None
    assert cleared.normalized.clinical_impact_harm_severity is None
    assert cleared.normalized.clinical_impact_operational_consequence is None


@pytest.mark.parametrize("value", [True, False, 1.0, "2", -1, 5, [], {}])
def test_malformed_grades_block_draft_writes(value: object) -> None:
    payload = _utility_questionnaire_payload()
    payload["sections"][0].update(harm_severity=value, operational_consequence=3)
    payload.update(
        near_miss=True, near_miss_harm_severity=value, clinical_impact_operational_consequence=value
    )
    draft = normalize_workflow_owned_write_payload(
        role=StudyRole.B,
        task_step=TaskStep.UTILITY_QUESTIONNAIRE,
        form_json={},
        questionnaire_json=payload,
    )
    assert len(draft.blocking_messages()) == 4


def test_utility_scales_match_the_source_wording() -> None:
    package = Path(utility_scales.__file__).parent
    source = package / "services" / "reviews" / "data" / "codebook.v3.json"
    codebook = json.loads(source.read_text(encoding="utf-8"))
    assert utility_scales.SEVERITY == codebook["severity"]
    assert utility_scales.OPERATIONAL == codebook["operational"]
    assert utility_scales.POLARITY_HELP == codebook["ui"]["polarity_help"]
