from __future__ import annotations

from study_app.services.parsing import parse_chat_ehr_markdown


def test_parse_chat_ehr_markdown_partial_success() -> None:
    raw_text = "\n".join(
        [
            "## Patient Info",
            "Patient details",
            "## Indication",
            "Procedure reason",
        ]
    )

    result = parse_chat_ehr_markdown(raw_text)

    assert result.sections["patient_info"] == "Patient details"
    assert result.sections["indication"] == "Procedure reason"
    assert "allergies" in result.missing_keys
    assert len(result.missing_keys) == 13


def test_parse_chat_ehr_markdown_accepts_common_header_variants() -> None:
    raw_text = "\n".join(
        [
            "### Patient Info:",
            "Patient details",
            "2. Indication",
            "Procedure reason",
            "**Recent Events**",
            "Recent event summary",
        ]
    )

    result = parse_chat_ehr_markdown(raw_text)

    assert result.sections["patient_info"] == "Patient details"
    assert result.sections["indication"] == "Procedure reason"
    assert result.sections["recent_events"] == "Recent event summary"


def test_parse_chat_ehr_markdown_ignores_top_level_wrappers_and_trailing_sections() -> None:
    raw_text = "\n".join(
        [
            "Preamble text that should be ignored",
            "# OVERVIEW",
            "## Patient Info",
            "Patient details",
            "## Allergies",
            "Latex",
            "# DETAILS",
            "## Airway",
            "Mallampati II",
            "## Other Considerations",
            "Pregnancy Status: NA",
            "# Summary",
            "This should not be captured",
        ]
    )

    result = parse_chat_ehr_markdown(raw_text)

    assert result.sections["patient_info"] == "Patient details"
    assert result.sections["allergies"] == "Latex"
    assert result.sections["airway"] == "Mallampati II"
    assert result.sections["other_considerations"] == "Pregnancy Status: NA"
    assert "# DETAILS" not in result.sections["allergies"]
    assert "Summary" not in result.sections["other_considerations"]


def test_parse_chat_ehr_markdown_accepts_airway_and_lines_header() -> None:
    raw_text = "\n".join(
        [
            "# DETAILS",
            "## Airway & Lines",
            "Mallampati II, right forearm PIV",
        ]
    )

    result = parse_chat_ehr_markdown(raw_text)

    assert result.sections["airway"] == "Mallampati II, right forearm PIV"
