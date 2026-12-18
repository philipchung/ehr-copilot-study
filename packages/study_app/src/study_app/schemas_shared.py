"""Shared schema primitives and defaults."""

from __future__ import annotations

import re
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from study_app.constants import CHART_REVIEW_SECTIONS
from study_app.utility_scales import HarmSeverity, OperationalConsequence


class APIModel(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        use_enum_values=True,
        json_schema_mode_override="serialization",
        json_schema_serialization_defaults_required=True,
    )


USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


def _strip_string(value: Any) -> Any:
    return value.strip() if isinstance(value, str) else value


def normalize_optional_reason(value: Any) -> Any:
    stripped = _strip_string(value)
    if isinstance(stripped, str) and not stripped:
        return None
    return stripped


def normalize_required_reason(value: Any) -> Any:
    normalized = normalize_optional_reason(value)
    if normalized is None:
        raise ValueError("Reason is required.")
    return normalized


def normalize_username(value: Any) -> Any:
    stripped = _strip_string(value)
    return stripped.lower() if isinstance(stripped, str) else stripped


OptionalReason = Annotated[str | None, BeforeValidator(normalize_optional_reason)]
RequiredReason = Annotated[str, BeforeValidator(normalize_required_reason)]


class TextEntry(BaseModel):
    value: str = ""
    explicit_blank: bool = False

    def resolved(self) -> bool:
        return bool(self.value.strip()) or self.explicit_blank


class SectionEntry(BaseModel):
    key: str
    label: str
    entry: TextEntry


class ManualChartReviewPayload(BaseModel):
    sections: list[SectionEntry]


class ChatEHRLookbackPayload(BaseModel):
    option: str | None = None
    custom_start_date: str | None = None
    custom_end_date: str | None = None


class ChatEHRChartReviewPayload(BaseModel):
    raw_text: str = ""
    lookback: ChatEHRLookbackPayload = Field(default_factory=ChatEHRLookbackPayload)
    sections: list[SectionEntry]


class UtilitySectionResponse(BaseModel):
    key: str
    rating: str | None = Field(default=None)
    rationale: TextEntry = Field(default_factory=TextEntry)
    harm_severity: HarmSeverity | None = None
    operational_consequence: OperationalConsequence | None = None


class UtilityQuestionnairePayload(BaseModel):
    sections: list[UtilitySectionResponse]
    near_miss: bool | None = None
    near_miss_rationale: TextEntry = Field(default_factory=TextEntry)
    near_miss_harm_severity: HarmSeverity | None = None
    near_miss_operational_consequence: OperationalConsequence | None = None
    clinical_impact: str | None = Field(default=None)
    clinical_impact_rationale: TextEntry = Field(default_factory=TextEntry)
    clinical_impact_harm_severity: HarmSeverity | None = None
    clinical_impact_operational_consequence: OperationalConsequence | None = None


class EfficiencyQuestionnairePayload(BaseModel):
    additional_manual_chart_review: bool | None = None
    reason: TextEntry = Field(default_factory=TextEntry)


DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD = ManualChartReviewPayload(
    sections=[
        SectionEntry(key=section.key, label=section.label, entry=TextEntry())
        for section in CHART_REVIEW_SECTIONS
    ]
)
DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD = ChatEHRChartReviewPayload(
    raw_text="",
    sections=[
        SectionEntry(key=section.key, label=section.label, entry=TextEntry())
        for section in CHART_REVIEW_SECTIONS
    ],
)

DEFAULT_UTILITY_QUESTIONNAIRE = UtilityQuestionnairePayload(
    sections=[UtilitySectionResponse(key=section.key) for section in CHART_REVIEW_SECTIONS],
)

DEFAULT_EFFICIENCY_QUESTIONNAIRE = EfficiencyQuestionnairePayload()


__all__ = [
    "APIModel",
    "ChatEHRLookbackPayload",
    "ChatEHRChartReviewPayload",
    "DEFAULT_CHAT_EHR_CHART_REVIEW_PAYLOAD",
    "DEFAULT_EFFICIENCY_QUESTIONNAIRE",
    "DEFAULT_MANUAL_CHART_REVIEW_PAYLOAD",
    "DEFAULT_UTILITY_QUESTIONNAIRE",
    "EfficiencyQuestionnairePayload",
    "ManualChartReviewPayload",
    "normalize_username",
    "normalize_optional_reason",
    "normalize_required_reason",
    "OptionalReason",
    "RequiredReason",
    "SectionEntry",
    "TextEntry",
    "USERNAME_PATTERN",
    "UtilityQuestionnairePayload",
    "UtilitySectionResponse",
]
