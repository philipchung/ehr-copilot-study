"""Canonical workflow payload parsing, normalization, and completion helpers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Generic, TypeVar, cast

from pydantic import ValidationError
from study_app.constants import CHART_REVIEW_SECTIONS, CLINICAL_IMPACT_OPTIONS, UTILITY_RATINGS
from study_app.models import StudyRole, TaskStep
from study_app.schemas_shared import (
    ChatEHRChartReviewPayload,
    ChatEHRLookbackPayload,
    EfficiencyQuestionnairePayload,
    ManualChartReviewPayload,
    SectionEntry,
    TextEntry,
    UtilityQuestionnairePayload,
    UtilitySectionResponse,
)
from study_app.utility_scales import (
    GRADED_PLAN_IMPACTS,
    GRADED_RATINGS,
    MAX_CONSEQUENCE,
    MAX_SEVERITY,
)

TNormalized = TypeVar("TNormalized")
ValidationPath = tuple[str | int, ...]
SECTION_LABEL_BY_KEY = {section.key: section.label for section in CHART_REVIEW_SECTIONS}
CHAT_EHR_LOOKBACK_OPTIONS = (
    "1_year",
    "6_months",
    "3_months",
    "1_month",
    "7_days",
    "3_days",
    "1_day",
    "custom",
)


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    path: ValidationPath
    message: str


@dataclass(frozen=True)
class PayloadValidationResult(Generic[TNormalized]):
    normalized: TNormalized
    issues: list[ValidationIssue]

    @property
    def is_valid(self) -> bool:
        return not self.issues

    def messages(self) -> list[str]:
        return [issue.message for issue in self.issues]


@dataclass(frozen=True)
class WorkflowOwnedWritePayload:
    form_json: dict[str, object]
    questionnaire_json: dict[str, object]


@dataclass(frozen=True)
class WorkflowOwnedWriteResult:
    normalized: WorkflowOwnedWritePayload
    issues: list[ValidationIssue]

    def blocking_messages(self) -> list[str]:
        return blocking_validation_messages(self.issues)


@dataclass(frozen=True)
class WorkflowCompletionResult:
    issues: list[ValidationIssue]

    @property
    def is_valid(self) -> bool:
        return not self.issues

    def messages(self) -> list[str]:
        return [issue.message for issue in self.issues]


@dataclass(frozen=True)
class WorkflowSubtreePolicy:
    key: str
    active: bool
    validator: Callable[[dict[str, object]], PayloadValidationResult[Any]]
    default_factory: Callable[[], dict[str, object]]
    container: str


def _issue(code: str, path: ValidationPath, message: str) -> ValidationIssue:
    return ValidationIssue(code=code, path=path, message=message)


def blocking_validation_messages(issues: list[ValidationIssue]) -> list[str]:
    return [issue.message for issue in issues if issue.code in {"invalid_shape", "invalid_value"}]


def object_dict(value: object) -> dict[str, object] | None:
    return cast(dict[str, object], value) if isinstance(value, dict) else None


def section_dicts(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        return []
    return [cast(dict[str, object], section) for section in value if isinstance(section, dict)]


def canonicalize_chart_review_payload(payload: object) -> dict[str, object] | None:
    if not isinstance(payload, dict):
        return None
    payload = cast(dict[str, object], payload)
    sections = payload.get("sections")
    if not isinstance(sections, list):
        return payload

    normalized_sections: list[object] = []
    for section in sections:
        if not isinstance(section, dict):
            normalized_sections.append(section)
            continue
        section_payload = dict(section)
        canonical_label = SECTION_LABEL_BY_KEY.get(str(section_payload.get("key") or ""))
        if canonical_label is not None:
            section_payload["label"] = canonical_label
        normalized_sections.append(section_payload)

    normalized_payload = dict(payload)
    normalized_payload["sections"] = normalized_sections
    return normalized_payload


def _normalize_text_entry(
    value: object,
    *,
    issues: list[ValidationIssue],
    label: str,
    path: ValidationPath,
) -> tuple[TextEntry, bool]:
    if value is None:
        return TextEntry(), False
    if not isinstance(value, dict):
        issues.append(_issue("invalid_shape", path, f"{label} must be an object."))
        return TextEntry(), True
    try:
        return TextEntry.model_validate(value), False
    except ValidationError:
        issues.append(
            _issue(
                "invalid_shape",
                path,
                f"{label} must include a string value and boolean explicit_blank.",
            )
        )
        return TextEntry(), True


def text_entry_valid(entry: dict[str, object] | TextEntry | None) -> bool:
    if isinstance(entry, TextEntry):
        return entry.resolved()
    if entry is None:
        return False
    normalized_entry, malformed = _normalize_text_entry(
        entry,
        issues=[],
        label="Text entry",
        path=("entry",),
    )
    return not malformed and normalized_entry.resolved()


def _normalize_nullable_bool(
    value: object,
    *,
    issues: list[ValidationIssue],
    label: str,
    path: ValidationPath,
) -> tuple[bool | None, bool]:
    if value is None:
        return None, False
    if isinstance(value, bool):
        return value, False
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized == "true":
            return True, False
        if normalized == "false":
            return False, False
    issues.append(
        _issue(
            "invalid_value",
            path,
            f"{label} must be true, false, or the strings 'true'/'false'.",
        )
    )
    return None, True


def _normalize_utility_rating(
    value: object,
    *,
    issues: list[ValidationIssue],
    path: ValidationPath,
) -> tuple[str | None, bool]:
    if value is None:
        return None, False
    if value in UTILITY_RATINGS:
        return str(value), False
    issues.append(
        _issue(
            "invalid_value",
            path,
            f"Utility rating must be one of: {', '.join(UTILITY_RATINGS)}.",
        )
    )
    return None, True


def _normalize_choice(
    value: object,
    *,
    choices: tuple[str, ...],
    issues: list[ValidationIssue],
    label: str,
    path: ValidationPath,
) -> tuple[str | None, bool]:
    if value is None:
        return None, False
    if value in choices:
        return str(value), False
    issues.append(
        _issue(
            "invalid_value",
            path,
            f"{label} must be one of: {', '.join(choices)}.",
        )
    )
    return None, True


def _normalize_optional_string(
    value: object,
    *,
    issues: list[ValidationIssue],
    label: str,
    path: ValidationPath,
) -> tuple[str | None, bool]:
    if value is None:
        return None, False
    if isinstance(value, str):
        return value, False
    issues.append(_issue("invalid_shape", path, f"{label} must be a string."))
    return None, True


def _section_map(
    value: object,
    *,
    issues: list[ValidationIssue],
    path: ValidationPath,
) -> dict[str, dict[str, object]]:
    if value is None:
        return {}
    if not isinstance(value, list):
        issues.append(_issue("invalid_shape", path, "Sections payload must be a list."))
        return {}
    mapped: dict[str, dict[str, object]] = {}
    for index, raw_section in enumerate(value):
        if not isinstance(raw_section, dict):
            issues.append(
                _issue(
                    "invalid_shape",
                    (*path, index),
                    "Section entries must be objects.",
                )
            )
            continue
        section_payload = cast(dict[str, object], raw_section)
        key = section_payload.get("key")
        if not isinstance(key, str) or not key.strip():
            issues.append(
                _issue(
                    "invalid_shape",
                    (*path, index, "key"),
                    "Section key must be a non-empty string.",
                )
            )
            continue
        mapped[key] = section_payload
    return mapped


def _normalize_chat_ehr_lookback(
    value: object,
    *,
    issues: list[ValidationIssue],
    path: ValidationPath,
) -> tuple[ChatEHRLookbackPayload, bool]:
    if value is None:
        return ChatEHRLookbackPayload(), False
    if not isinstance(value, dict):
        issues.append(_issue("invalid_shape", path, "ChatEHR lookback payload must be an object."))
        return ChatEHRLookbackPayload(), True

    payload = cast(dict[str, object], value)
    option, option_malformed = _normalize_choice(
        payload.get("option"),
        choices=CHAT_EHR_LOOKBACK_OPTIONS,
        issues=issues,
        label="ChatEHR lookback option",
        path=(*path, "option"),
    )
    custom_start_date, start_malformed = _normalize_optional_string(
        payload.get("custom_start_date"),
        issues=issues,
        label="ChatEHR lookback start date",
        path=(*path, "custom_start_date"),
    )
    custom_end_date, end_malformed = _normalize_optional_string(
        payload.get("custom_end_date"),
        issues=issues,
        label="ChatEHR lookback end date",
        path=(*path, "custom_end_date"),
    )

    if option == "custom":
        if not start_malformed and not custom_start_date:
            issues.append(
                _issue(
                    "missing_required",
                    (*path, "custom_start_date"),
                    "Custom ChatEHR lookback start date is required.",
                )
            )
        if not end_malformed and not custom_end_date:
            issues.append(
                _issue(
                    "missing_required",
                    (*path, "custom_end_date"),
                    "Custom ChatEHR lookback end date is required.",
                )
            )
        if (
            not start_malformed
            and not end_malformed
            and custom_start_date
            and custom_end_date
            and custom_start_date > custom_end_date
        ):
            issues.append(
                _issue(
                    "invalid_value",
                    path,
                    "Custom ChatEHR lookback start date must be on or before the end date.",
                )
            )

    if option != "custom":
        custom_start_date = None
        custom_end_date = None

    return (
        ChatEHRLookbackPayload(
            option=option,
            custom_start_date=custom_start_date,
            custom_end_date=custom_end_date,
        ),
        option_malformed or start_malformed or end_malformed,
    )


def validate_chat_ehr_chart_review_result(
    payload: dict[str, object],
) -> PayloadValidationResult[ChatEHRChartReviewPayload]:
    issues: list[ValidationIssue] = []
    raw_text, raw_text_malformed = _normalize_optional_string(
        payload.get("raw_text"),
        issues=issues,
        label="Raw ChatEHR output",
        path=("raw_text",),
    )
    lookback, _lookback_malformed = _normalize_chat_ehr_lookback(
        payload.get("lookback"),
        issues=issues,
        path=("lookback",),
    )
    section_map = _section_map(payload.get("sections"), issues=issues, path=("sections",))
    normalized_sections: list[SectionEntry] = []
    for index, section in enumerate(CHART_REVIEW_SECTIONS):
        section_payload = section_map.get(section.key, {})
        entry, entry_malformed = _normalize_text_entry(
            section_payload.get("entry"),
            issues=issues,
            label=f"{section.label} entry",
            path=("sections", index, "entry"),
        )
        normalized_sections.append(
            SectionEntry(
                key=section.key,
                label=section.label,
                entry=entry,
            )
        )
        if not entry_malformed and not entry.resolved():
            issues.append(
                _issue(
                    "missing_section",
                    ("sections", index, "entry"),
                    section.key,
                )
            )

    normalized_raw_text = raw_text or ""
    if not raw_text_malformed and not normalized_raw_text.strip():
        issues.append(_issue("missing_required", ("raw_text",), "Raw ChatEHR output is required."))

    return PayloadValidationResult(
        normalized=ChatEHRChartReviewPayload(
            raw_text=normalized_raw_text,
            lookback=lookback,
            sections=normalized_sections,
        ),
        issues=issues,
    )


def normalize_chat_ehr_chart_review_payload(
    payload: dict[str, object],
) -> ChatEHRChartReviewPayload:
    return validate_chat_ehr_chart_review_result(payload).normalized


def validate_manual_chart_review_result(
    payload: dict[str, object],
) -> PayloadValidationResult[ManualChartReviewPayload]:
    issues: list[ValidationIssue] = []
    section_map = _section_map(payload.get("sections"), issues=issues, path=("sections",))
    normalized_sections: list[SectionEntry] = []
    for index, section in enumerate(CHART_REVIEW_SECTIONS):
        section_payload = section_map.get(section.key, {})
        entry, entry_malformed = _normalize_text_entry(
            section_payload.get("entry"),
            issues=issues,
            label=f"{section.label} entry",
            path=("sections", index, "entry"),
        )
        normalized_sections.append(
            SectionEntry(
                key=section.key,
                label=section.label,
                entry=entry,
            )
        )
        if not entry_malformed and not entry.resolved():
            issues.append(
                _issue(
                    "missing_section",
                    ("sections", index, "entry"),
                    section.key,
                )
            )
    return PayloadValidationResult(
        normalized=ManualChartReviewPayload(sections=normalized_sections),
        issues=issues,
    )


def normalize_manual_chart_review_payload(payload: dict[str, object]) -> ManualChartReviewPayload:
    return validate_manual_chart_review_result(payload).normalized


def manual_chart_review_missing_section_keys(
    result: PayloadValidationResult[ManualChartReviewPayload],
) -> list[str]:
    return [issue.message for issue in result.issues if issue.code == "missing_section"]


def validate_manual_chart_review_payload(payload: dict[str, object]) -> list[str]:
    return manual_chart_review_missing_section_keys(validate_manual_chart_review_result(payload))


def _utility_grades(
    payload: dict[str, object],
    *,
    required: bool,
    label: str,
    issues: list[ValidationIssue],
    path: ValidationPath = (),
    prefix: str = "",
) -> tuple[int | None, int | None]:
    def grade(field: str, maximum: int) -> int | None:
        key = prefix + field
        value = payload.get(key)
        description = f"{label}: {field.replace('_', ' ')}"
        if value is None:
            if required:
                issues.append(_issue("missing_grade", (*path, key), f"{description} is required."))
            return None
        if type(value) is not int or not 0 <= value <= maximum:
            issues.append(
                _issue(
                    "invalid_value",
                    (*path, key),
                    f"{description} must be an integer from 0 to {maximum}.",
                )
            )
            return None
        return value if required else None

    return grade("harm_severity", MAX_SEVERITY), grade("operational_consequence", MAX_CONSEQUENCE)


def validate_utility_questionnaire_result(
    payload: dict[str, object],
) -> PayloadValidationResult[UtilityQuestionnairePayload]:
    issues: list[ValidationIssue] = []
    section_map = _section_map(payload.get("sections"), issues=issues, path=("sections",))
    normalized_sections: list[UtilitySectionResponse] = []
    for index, section in enumerate(CHART_REVIEW_SECTIONS):
        section_payload = section_map.get(section.key, {})
        rating, rating_malformed = _normalize_utility_rating(
            section_payload.get("rating"),
            issues=issues,
            path=("sections", index, "rating"),
        )
        rationale, rationale_malformed = _normalize_text_entry(
            section_payload.get("rationale"),
            issues=issues,
            label=f"{section.label} rationale",
            path=("sections", index, "rationale"),
        )
        severity, consequence = _utility_grades(
            section_payload,
            required=rating in GRADED_RATINGS,
            label=section.label,
            issues=issues,
            path=("sections", index),
        )
        normalized_sections.append(
            UtilitySectionResponse(
                harm_severity=severity,
                operational_consequence=consequence,
                key=section.key,
                rating=rating,
                rationale=rationale,
            )
        )
        if not rating_malformed and rating is None:
            issues.append(
                _issue(
                    "missing_rating",
                    ("sections", index, "rating"),
                    f"Missing utility responses for: {section.key}",
                )
            )
        if not rationale_malformed and rating in GRADED_RATINGS and not rationale.resolved():
            issues.append(
                _issue(
                    "missing_rationale",
                    ("sections", index, "rationale"),
                    f"Rationale is required for {section.key} when rating is {rating}.",
                )
            )

    near_miss, near_miss_malformed = _normalize_nullable_bool(
        payload.get("near_miss"),
        issues=issues,
        label="Near-miss response",
        path=("near_miss",),
    )
    near_miss_rationale, near_miss_rationale_malformed = _normalize_text_entry(
        payload.get("near_miss_rationale"),
        issues=issues,
        label="Near-miss rationale",
        path=("near_miss_rationale",),
    )
    clinical_impact, clinical_impact_malformed = _normalize_choice(
        payload.get("clinical_impact"),
        choices=tuple(CLINICAL_IMPACT_OPTIONS),
        issues=issues,
        label="Clinical impact",
        path=("clinical_impact",),
    )
    clinical_impact_rationale, clinical_impact_rationale_malformed = _normalize_text_entry(
        payload.get("clinical_impact_rationale"),
        issues=issues,
        label="Clinical impact rationale",
        path=("clinical_impact_rationale",),
    )

    missing_section_keys = [
        issue.message.removeprefix("Missing utility responses for: ")
        for issue in issues
        if issue.code == "missing_rating"
    ]
    if missing_section_keys:
        first_issue = next(issue for issue in issues if issue.code == "missing_rating")
        issues = [issue for issue in issues if issue.code != "missing_rating"]
        issues.insert(
            0,
            _issue(
                "missing_rating",
                first_issue.path,
                f"Missing utility responses for: {', '.join(missing_section_keys)}",
            ),
        )

    if not near_miss_malformed and near_miss is None:
        issues.append(_issue("missing_required", ("near_miss",), "Near-miss response is required."))
    elif near_miss and not near_miss_rationale_malformed and not near_miss_rationale.resolved():
        issues.append(
            _issue(
                "missing_rationale",
                ("near_miss_rationale",),
                "Near-miss rationale is required when near-miss is true.",
            )
        )

    if not clinical_impact_malformed and clinical_impact is None:
        issues.append(
            _issue(
                "missing_required",
                ("clinical_impact",),
                "Clinical impact selection is required.",
            )
        )
    elif (
        clinical_impact != "No Impact"
        and clinical_impact is not None
        and not clinical_impact_rationale_malformed
        and not clinical_impact_rationale.resolved()
    ):
        issues.append(
            _issue(
                "missing_rationale",
                ("clinical_impact_rationale",),
                "Clinical impact rationale is required unless the selection is No Impact.",
            )
        )

    near_severity, near_consequence = _utility_grades(
        payload,
        required=near_miss is True,
        label="Near Miss",
        prefix="near_miss_",
        issues=issues,
    )
    impact_severity, impact_consequence = _utility_grades(
        payload,
        required=clinical_impact in GRADED_PLAN_IMPACTS,
        label="Plan Impact",
        prefix="clinical_impact_",
        issues=issues,
    )
    return PayloadValidationResult(
        normalized=UtilityQuestionnairePayload(
            near_miss_harm_severity=near_severity,
            near_miss_operational_consequence=near_consequence,
            clinical_impact_harm_severity=impact_severity,
            clinical_impact_operational_consequence=impact_consequence,
            sections=normalized_sections,
            near_miss=near_miss,
            near_miss_rationale=near_miss_rationale,
            clinical_impact=clinical_impact,
            clinical_impact_rationale=clinical_impact_rationale,
        ),
        issues=issues,
    )


def normalize_utility_questionnaire_payload(
    payload: dict[str, object],
) -> UtilityQuestionnairePayload:
    return validate_utility_questionnaire_result(payload).normalized


def validate_utility_questionnaire(payload: dict[str, object]) -> list[str]:
    return validate_utility_questionnaire_result(payload).messages()


def validate_efficiency_questionnaire_result(
    payload: dict[str, object],
) -> PayloadValidationResult[EfficiencyQuestionnairePayload]:
    issues: list[ValidationIssue] = []
    additional_manual_chart_review, additional_manual_chart_review_malformed = (
        _normalize_nullable_bool(
            payload.get("additional_manual_chart_review"),
            issues=issues,
            label="Additional manual chart review response",
            path=("additional_manual_chart_review",),
        )
    )
    reason, reason_malformed = _normalize_text_entry(
        payload.get("reason"),
        issues=issues,
        label="Additional manual chart review rationale",
        path=("reason",),
    )
    if not additional_manual_chart_review_malformed and additional_manual_chart_review is None:
        issues.append(
            _issue(
                "missing_required",
                ("additional_manual_chart_review",),
                "Additional manual chart review response is required.",
            )
        )
    elif additional_manual_chart_review and not reason_malformed and not reason.resolved():
        issues.append(
            _issue(
                "missing_rationale",
                ("reason",),
                "A reason is required when additional manual chart review is needed.",
            )
        )
    return PayloadValidationResult(
        normalized=EfficiencyQuestionnairePayload(
            additional_manual_chart_review=additional_manual_chart_review,
            reason=reason,
        ),
        issues=issues,
    )


def normalize_efficiency_questionnaire_payload(
    payload: dict[str, object],
) -> EfficiencyQuestionnairePayload:
    return validate_efficiency_questionnaire_result(payload).normalized


def validate_efficiency_questionnaire(payload: dict[str, object]) -> list[str]:
    return validate_efficiency_questionnaire_result(payload).messages()


def _normalize_workflow_owned_form_json(
    *,
    role: StudyRole,
    task_step: TaskStep,
    form_json: dict[str, object],
    issues: list[ValidationIssue],
) -> dict[str, object]:
    next_form_json = dict(form_json)
    for subtree_key in ("manual_chart_review", "chat_ehr_chart_review"):
        policy = workflow_subtree_policy(role=role, task_step=task_step, subtree_key=subtree_key)
        if subtree_key not in next_form_json:
            continue
        raw_payload = next_form_json[subtree_key]
        if not policy.active:
            next_form_json.pop(subtree_key, None)
            continue
        next_form_json[subtree_key] = _normalize_workflow_subtree(
            raw_payload,
            policy=policy,
            issues=issues,
        )
    return next_form_json


def _normalize_workflow_subtree(
    raw_payload: object,
    *,
    policy: WorkflowSubtreePolicy,
    issues: list[ValidationIssue],
) -> dict[str, object]:
    path = (policy.container,) if policy.container == policy.key else (policy.container, policy.key)
    if not isinstance(raw_payload, dict):
        label = (
            "Manual chart review payload"
            if policy.key == "manual_chart_review"
            else "ChatEHR chart review payload"
            if policy.key == "chat_ehr_chart_review"
            else "Questionnaire payload"
        )
        issues.append(_issue("invalid_shape", path, f"{label} must be an object."))
        return policy.default_factory()
    result = policy.validator(cast(dict[str, object], raw_payload))
    issues.extend(result.issues)
    return cast(dict[str, object], result.normalized.model_dump())


def _normalize_workflow_owned_questionnaire_json(
    *,
    role: StudyRole,
    task_step: TaskStep,
    questionnaire_json: dict[str, object],
    issues: list[ValidationIssue],
) -> dict[str, object]:
    policy = workflow_subtree_policy(
        role=role,
        task_step=task_step,
        subtree_key="questionnaire_json",
    )
    if not policy.active:
        return {}
    return _normalize_workflow_subtree(questionnaire_json, policy=policy, issues=issues)


def _manual_chart_review_default_payload() -> dict[str, object]:
    return cast(dict[str, object], normalize_manual_chart_review_payload({}).model_dump())


def _chat_ehr_chart_review_default_payload() -> dict[str, object]:
    return cast(dict[str, object], normalize_chat_ehr_chart_review_payload({}).model_dump())


def _utility_questionnaire_default_payload() -> dict[str, object]:
    return cast(dict[str, object], normalize_utility_questionnaire_payload({}).model_dump())


def _efficiency_questionnaire_default_payload() -> dict[str, object]:
    return cast(dict[str, object], normalize_efficiency_questionnaire_payload({}).model_dump())


def workflow_subtree_policy(
    *,
    role: StudyRole | str,
    task_step: TaskStep | str,
    subtree_key: str,
) -> WorkflowSubtreePolicy:
    normalized_role = role if isinstance(role, StudyRole) else StudyRole(str(role))
    normalized_step = task_step if isinstance(task_step, TaskStep) else TaskStep(str(task_step))
    if subtree_key == "manual_chart_review":
        return WorkflowSubtreePolicy(
            key=subtree_key,
            active=normalized_role == StudyRole.A
            and normalized_step
            in {
                TaskStep.MANUAL_CHART_REVIEW,
                TaskStep.INITIAL_PLAN,
                TaskStep.CHAT_EHR_CHART_REVIEW,
                TaskStep.UPDATED_PLAN,
                TaskStep.UTILITY_QUESTIONNAIRE,
                TaskStep.SUBMITTED,
            },
            validator=validate_manual_chart_review_result,
            default_factory=_manual_chart_review_default_payload,
            container="form_json",
        )
    if subtree_key == "chat_ehr_chart_review":
        return WorkflowSubtreePolicy(
            key=subtree_key,
            active=normalized_role == StudyRole.A
            and normalized_step
            in {
                TaskStep.CHAT_EHR_CHART_REVIEW,
                TaskStep.UPDATED_PLAN,
                TaskStep.UTILITY_QUESTIONNAIRE,
                TaskStep.SUBMITTED,
            },
            validator=validate_chat_ehr_chart_review_result,
            default_factory=_chat_ehr_chart_review_default_payload,
            container="form_json",
        )
    if subtree_key == "questionnaire_json":
        if normalized_role == StudyRole.D:
            return WorkflowSubtreePolicy(
                key=subtree_key,
                active=True,
                validator=validate_efficiency_questionnaire_result,
                default_factory=_efficiency_questionnaire_default_payload,
                container="questionnaire_json",
            )
        if normalized_role in {StudyRole.B, StudyRole.C}:
            return WorkflowSubtreePolicy(
                key=subtree_key,
                active=True,
                validator=validate_utility_questionnaire_result,
                default_factory=_utility_questionnaire_default_payload,
                container="questionnaire_json",
            )
        return WorkflowSubtreePolicy(
            key=subtree_key,
            active=normalized_role == StudyRole.A
            and normalized_step in {TaskStep.UTILITY_QUESTIONNAIRE, TaskStep.SUBMITTED},
            validator=validate_utility_questionnaire_result,
            default_factory=_utility_questionnaire_default_payload,
            container="questionnaire_json",
        )
    raise ValueError(f"Unsupported workflow subtree: {subtree_key}")


def normalize_workflow_owned_write_payload(
    *,
    role: StudyRole | str,
    task_step: TaskStep | str,
    form_json: dict[str, object],
    questionnaire_json: dict[str, object],
) -> WorkflowOwnedWriteResult:
    normalized_role = role if isinstance(role, StudyRole) else StudyRole(str(role))
    normalized_step = task_step if isinstance(task_step, TaskStep) else TaskStep(str(task_step))
    issues: list[ValidationIssue] = []
    normalized_form_json = _normalize_workflow_owned_form_json(
        role=normalized_role,
        task_step=normalized_step,
        form_json=form_json,
        issues=issues,
    )
    normalized_questionnaire_json = _normalize_workflow_owned_questionnaire_json(
        role=normalized_role,
        task_step=normalized_step,
        questionnaire_json=questionnaire_json,
        issues=issues,
    )
    return WorkflowOwnedWriteResult(
        normalized=WorkflowOwnedWritePayload(
            form_json=normalized_form_json,
            questionnaire_json=normalized_questionnaire_json,
        ),
        issues=issues,
    )


def validate_workflow_completion_payload(
    *,
    role: StudyRole | str,
    task_step: TaskStep | str,
    questionnaire_json: dict[str, object],
) -> WorkflowCompletionResult:
    normalized_role = role if isinstance(role, StudyRole) else StudyRole(str(role))
    normalized_step = task_step if isinstance(task_step, TaskStep) else TaskStep(str(task_step))
    if normalized_role == StudyRole.D and normalized_step == TaskStep.EFFICIENCY_QUESTIONNAIRE:
        return WorkflowCompletionResult(
            issues=validate_efficiency_questionnaire_result(questionnaire_json).issues
        )
    if (
        normalized_role in {StudyRole.A, StudyRole.B, StudyRole.C}
        and normalized_step == TaskStep.UTILITY_QUESTIONNAIRE
    ):
        return WorkflowCompletionResult(
            issues=validate_utility_questionnaire_result(questionnaire_json).issues
        )
    return WorkflowCompletionResult(issues=[])


__all__ = [
    "CHAT_EHR_LOOKBACK_OPTIONS",
    "PayloadValidationResult",
    "ValidationIssue",
    "WorkflowCompletionResult",
    "WorkflowOwnedWritePayload",
    "WorkflowOwnedWriteResult",
    "WorkflowSubtreePolicy",
    "blocking_validation_messages",
    "manual_chart_review_missing_section_keys",
    "normalize_workflow_owned_write_payload",
    "normalize_chat_ehr_chart_review_payload",
    "normalize_efficiency_questionnaire_payload",
    "normalize_manual_chart_review_payload",
    "normalize_utility_questionnaire_payload",
    "object_dict",
    "section_dicts",
    "text_entry_valid",
    "validate_workflow_completion_payload",
    "validate_chat_ehr_chart_review_result",
    "validate_efficiency_questionnaire",
    "validate_efficiency_questionnaire_result",
    "validate_manual_chart_review_payload",
    "validate_manual_chart_review_result",
    "validate_utility_questionnaire",
    "validate_utility_questionnaire_result",
    "workflow_subtree_policy",
]
