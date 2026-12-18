from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlmodel import Session
from study_app.constants import CHART_REVIEW_SECTIONS
from study_app.models import (
    Case,
)
from study_app.schemas_shared import (
    DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD,
    DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD,
    DEFAULT_UTILITY_QUESTIONNAIRE,
)
from study_app.services.public_ids import (
    resolve_case_by_public_id,
)


def _manual_chart_review_payload() -> dict[str, Any]:
    payload = DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD.model_dump()
    for section in payload["sections"]:
        section["entry"]["value"] = f"Manual {section['label']}"
    return payload


def _chat_ehr_payload(*, lookback: Any | None = None) -> dict[str, Any]:
    payload = DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD.model_dump()
    raw_lines: list[str] = []
    for section, section_payload in zip(CHART_REVIEW_SECTIONS, payload["sections"], strict=True):
        section_payload["entry"]["value"] = f"ChatEHR {section.label}"
        raw_lines.extend([section.markdown_header, f"ChatEHR {section.label}", ""])
    payload["raw_text"] = "\n".join(raw_lines)
    if lookback is not None:
        payload["lookback"] = lookback
    return payload


def _utility_questionnaire_payload() -> dict[str, Any]:
    payload = DEFAULT_UTILITY_QUESTIONNAIRE.model_dump()
    for section in payload["sections"]:
        section["rating"] = "Helpful"
        section["harm_severity"] = 1
        section["operational_consequence"] = 0
        section["rationale"] = {
            "value": f"Helpful rationale for {section['key']}",
            "explicit_blank": False,
        }
    payload["near_miss"] = False
    payload["near_miss_rationale"] = {"value": "", "explicit_blank": True}
    payload["clinical_impact"] = "Confirmed Plan"
    payload["clinical_impact_harm_severity"] = 0
    payload["clinical_impact_operational_consequence"] = 0
    payload["clinical_impact_rationale"] = {
        "value": "Confirmed the plan.",
        "explicit_blank": False,
    }
    return payload


def _case_create_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "rater_service": "OR",
        "patient_first_name": "Test",
        "patient_last_name": "Patient",
        "patient_dob": "1980-01-01",
        "case_classification": "outpatient_elective",
    }
    payload.update(overrides)
    return payload


def _case_uuid(session: Session, case_id: str | UUID) -> UUID:
    if isinstance(case_id, UUID):
        return case_id
    case = resolve_case_by_public_id(session, case_id)
    assert case is not None
    return case.id


def _case_record(session: Session, case_id: str | UUID) -> Case:
    case = session.get(Case, _case_uuid(session, case_id))
    assert case is not None
    return case


__all__ = [name for name in globals() if not name.startswith("__")]
