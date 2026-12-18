import { ValidationFeedback } from "../../../components/common/PageScaffold";
import { CHART_REVIEW_SECTIONS } from "../../../studyConfig";
import {
  ChatEhrLookback,
  EfficiencyQuestionnaire,
  SectionEntry,
  UtilityQuestionnaire,
} from "./workflowTypes";

export function actionErrorFeedback(error: unknown, fallback: string) {
  const message =
    error instanceof Error && error.message.trim().length > 0
      ? error.message
      : fallback;
  return {
    message,
    items: [],
    sectionKeys: [],
    controlKeys: [],
  };
}

export function resolvedSectionLabels(sections: SectionEntry[]) {
  return sections
    .filter(
      (section) => !section.entry.value.trim() && !section.entry.explicit_blank,
    )
    .map((section) => section.label);
}

export function utilityValidationFeedback(value: UtilityQuestionnaire) {
  const controlKeys: string[] = [];
  const missingGrades: string[] = [];
  function checkGrades(
    key: string,
    label: string,
    severity?: number | null,
    consequence?: number | null,
  ) {
    if (severity == null) {
      controlKeys.push(key + "_harm_severity");
      missingGrades.push(label + ": harm severity");
    }
    if (consequence == null) {
      controlKeys.push(key + "_operational_consequence");
      missingGrades.push(label + ": operational consequence");
    }
  }
  const missingRatings: string[] = [];
  const missingRationales: string[] = [];
  const invalidSectionKeys: string[] = [];
  for (const section of value.sections) {
    const label =
      CHART_REVIEW_SECTIONS.find((candidate) => candidate.key === section.key)
        ?.label ?? section.key;
    if (section.rating === "Helpful" || section.rating === "Harmful") {
      checkGrades(
        section.key,
        label,
        section.harm_severity,
        section.operational_consequence,
      );
    }
    if (!section.rating) {
      missingRatings.push(label);
      invalidSectionKeys.push(section.key);
      continue;
    }
    if (
      (section.rating === "Helpful" || section.rating === "Harmful") &&
      !section.rationale.value.trim()
    ) {
      missingRationales.push(label);
      invalidSectionKeys.push(section.key);
    }
  }

  const messages: string[] = [];
  if (value.near_miss)
    checkGrades(
      "near_miss",
      "Near Miss",
      value.near_miss_harm_severity,
      value.near_miss_operational_consequence,
    );
  if (value.clinical_impact && value.clinical_impact !== "No Impact")
    checkGrades(
      "clinical_impact",
      "Clinical Impact",
      value.clinical_impact_harm_severity,
      value.clinical_impact_operational_consequence,
    );
  if (missingGrades.length) messages.push("Select all required grades.");
  if (missingRatings.length) {
    messages.push(`Choose utility ratings for: ${missingRatings.join(", ")}`);
  }
  if (missingRationales.length) {
    messages.push(`Add rationale for: ${missingRationales.join(", ")}`);
  }
  if (value.near_miss === null) {
    controlKeys.push("near_miss");
    messages.push("Choose a Near Miss response.");
  } else if (value.near_miss && !value.near_miss_rationale.value.trim()) {
    controlKeys.push("near_miss_rationale");
    messages.push("Explain the Near Miss selection.");
  }
  if (!value.clinical_impact) {
    controlKeys.push("clinical_impact");
    messages.push("Choose a Clinical Impact response.");
  } else if (
    value.clinical_impact !== "No Impact" &&
    !value.clinical_impact_rationale.value.trim()
  ) {
    controlKeys.push("clinical_impact_rationale");
    messages.push("Explain the Clinical Impact selection.");
  }
  return {
    message: messages.length ? messages.join(" ") : null,
    items: [
      ...missingGrades,
      ...missingRatings.map((label) => `${label}: utility rating`),
      ...missingRationales.map((label) => `${label}: rationale`),
      ...(value.near_miss === null
        ? ["Near Miss"]
        : value.near_miss && !value.near_miss_rationale.value.trim()
          ? ["Near Miss rationale"]
          : []),
      ...(!value.clinical_impact
        ? ["Clinical Impact"]
        : value.clinical_impact !== "No Impact" &&
            !value.clinical_impact_rationale.value.trim()
          ? ["Clinical Impact rationale"]
          : []),
    ],
    sectionKeys: invalidSectionKeys,
    controlKeys,
  };
}

export function efficiencyValidationFeedback(value: EfficiencyQuestionnaire) {
  const messages: string[] = [];
  const controlKeys: string[] = [];
  const items: string[] = [];
  if (value.additional_manual_chart_review === null) {
    controlKeys.push("additional_manual_chart_review");
    messages.push(
      "Choose whether additional manual chart review was required.",
    );
    items.push("Additional manual chart review");
  } else if (
    value.additional_manual_chart_review &&
    !value.reason.value.trim()
  ) {
    controlKeys.push("efficiency_reason");
    messages.push("Explain what was missing or why extra review was required.");
    items.push("Reason for extra review");
  }
  return {
    message: messages.length ? messages.join(" ") : null,
    items,
    sectionKeys: [],
    controlKeys,
  };
}

export function validateChatEhrCompletion(value: {
  chatRawText: string;
  chatSections: SectionEntry[];
  chatLookback: ChatEhrLookback;
}): ValidationFeedback {
  const missingLabels = resolvedSectionLabels(value.chatSections);
  const controlKeys = value.chatRawText.trim() ? [] : ["chat_raw"];
  const items = [
    ...(!value.chatRawText.trim() ? ["ChatEHR Raw Data"] : []),
    ...missingLabels,
  ];
  const messages = [
    !value.chatRawText.trim()
      ? "Open ChatEHR Raw Data and paste the raw output."
      : null,
    missingLabels.length
      ? `Complete or mark blank: ${missingLabels.join(", ")}`
      : null,
  ];
  if (!value.chatLookback.option) {
    controlKeys.push("chat_lookback_option");
    items.push("Time Lookback Period");
    messages.push("Choose the ChatEHR time lookback period.");
  } else if (value.chatLookback.option === "custom") {
    if (!value.chatLookback.custom_start_date) {
      controlKeys.push("chat_lookback_start");
      items.push("Custom start date");
      messages.push("Enter the custom lookback start date.");
    }
    if (!value.chatLookback.custom_end_date) {
      controlKeys.push("chat_lookback_end");
      items.push("Custom end date");
      messages.push("Enter the custom lookback end date.");
    }
    if (
      value.chatLookback.custom_start_date &&
      value.chatLookback.custom_end_date &&
      value.chatLookback.custom_start_date > value.chatLookback.custom_end_date
    ) {
      controlKeys.push("chat_lookback_start", "chat_lookback_end");
      items.push("Custom lookback date range");
      messages.push(
        "Custom lookback start date must be on or before the end date.",
      );
    }
  }
  return {
    message:
      !value.chatRawText.trim() || missingLabels.length || controlKeys.length
        ? messages.filter(Boolean).join(" ")
        : null,
    items,
    sectionKeys: value.chatSections
      .filter(
        (section) =>
          !section.entry.value.trim() && !section.entry.explicit_blank,
      )
      .map((section) => section.key),
    controlKeys,
  };
}

export function focusFirstInvalidControl() {
  const invalidControl = document.querySelector<HTMLElement>(
    [
      'textarea[data-invalid="true"]',
      'input[data-invalid="true"]',
      'select[data-invalid="true"]',
      'button[data-invalid="true"]',
      'fieldset[data-invalid="true"]',
      '[data-invalid="true"]',
    ].join(", "),
  );
  if (!invalidControl) {
    return;
  }
  invalidControl.scrollIntoView({ behavior: "smooth", block: "center" });
  if (
    invalidControl instanceof HTMLTextAreaElement ||
    invalidControl instanceof HTMLInputElement ||
    invalidControl instanceof HTMLSelectElement ||
    invalidControl instanceof HTMLButtonElement
  ) {
    invalidControl.focus({ preventScroll: true });
  }
}
