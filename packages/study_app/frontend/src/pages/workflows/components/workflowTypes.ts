import { ValidationFeedback } from "../../../components/common/PageScaffold";
import {
  CLINICAL_IMPACT_OPTIONS,
  CHART_REVIEW_SECTIONS,
  UTILITY_RATINGS,
} from "../../../studyConfig";

export type TextEntry = {
  value: string;
  explicit_blank: boolean;
  cached_value?: string;
};

export type SectionEntry = {
  key: string;
  label: string;
  entry: TextEntry;
};

export type ChatEhrLookbackOption =
  | "1_year"
  | "6_months"
  | "3_months"
  | "1_month"
  | "7_days"
  | "3_days"
  | "1_day"
  | "custom";

export type ChatEhrLookback = {
  option: ChatEhrLookbackOption | null;
  custom_start_date: string;
  custom_end_date: string;
};

export type UtilityQuestionnaire = {
  sections: Array<{
    key: string;
    rating: (typeof UTILITY_RATINGS)[number] | null;
    harm_severity?: number | null;
    operational_consequence?: number | null;
    rationale: TextEntry;
  }>;
  near_miss: boolean | null;
  near_miss_harm_severity?: number | null;
  near_miss_operational_consequence?: number | null;
  near_miss_rationale: TextEntry;
  clinical_impact: (typeof CLINICAL_IMPACT_OPTIONS)[number] | null;
  clinical_impact_harm_severity?: number | null;
  clinical_impact_operational_consequence?: number | null;
  clinical_impact_rationale: TextEntry;
};

export type EfficiencyQuestionnaire = {
  additional_manual_chart_review: boolean | null;
  reason: TextEntry;
};

export type DraftState = {
  draftVersion: number;
  baseFinalVersion: number;
  planText: string;
  formJson: Record<string, unknown>;
  questionnaireJson: Record<string, unknown>;
};

export const CHAT_EHR_LOOKBACK_OPTIONS: Array<{
  value: ChatEhrLookbackOption;
  label: string;
}> = [
  { value: "1_year", label: "1 year" },
  { value: "6_months", label: "6 months" },
  { value: "3_months", label: "3 months" },
  { value: "1_month", label: "1 month" },
  { value: "7_days", label: "7 days" },
  { value: "3_days", label: "3 days" },
  { value: "1_day", label: "1 day" },
  { value: "custom", label: "Custom period" },
];

export function buildEmptySections(): SectionEntry[] {
  return CHART_REVIEW_SECTIONS.map((section) => ({
    key: section.key,
    label: section.label,
    entry: { value: "", explicit_blank: false },
  }));
}

function canonicalSectionLabel(sectionKey: string): string {
  return (
    CHART_REVIEW_SECTIONS.find((item) => item.key === sectionKey)?.label ??
    sectionKey
  );
}

export function emptyChatEhrLookback(): ChatEhrLookback {
  return {
    option: null,
    custom_start_date: "",
    custom_end_date: "",
  };
}

export function emptyValidationFeedback(): ValidationFeedback {
  return {
    message: null,
    items: [],
    sectionKeys: [],
    controlKeys: [],
  };
}

export function actionErrorFeedback(
  error: unknown,
  fallback: string,
): ValidationFeedback {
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

export function sectionIsResolved(
  section: SectionEntry | undefined | null,
): boolean {
  if (!section) {
    return false;
  }
  return Boolean(section.entry.value.trim()) || section.entry.explicit_blank;
}

export function mergeSections(
  primary: SectionEntry[],
  fallback: SectionEntry[],
): SectionEntry[] {
  const primaryByKey = new Map(
    primary.map((section) => [section.key, section]),
  );
  const fallbackByKey = new Map(
    fallback.map((section) => [section.key, section]),
  );
  return CHART_REVIEW_SECTIONS.map((section) => {
    const chosen = sectionIsResolved(primaryByKey.get(section.key))
      ? primaryByKey.get(section.key)
      : fallbackByKey.get(section.key);
    return (
      chosen ?? {
        key: section.key,
        label: section.label,
        entry: { value: "", explicit_blank: false },
      }
    );
  }).map((section) => ({
    ...section,
    label: canonicalSectionLabel(section.key),
  }));
}

export function normalizeSections(input: unknown): SectionEntry[] {
  if (!input || typeof input !== "object") {
    return buildEmptySections();
  }
  const sections = Array.isArray((input as { sections?: unknown }).sections)
    ? ((input as { sections: unknown[] }).sections as Array<
        Record<string, unknown>
      >)
    : [];
  const byKey = new Map(
    sections.map((section) => [
      String(section.key),
      {
        key: String(section.key),
        label: canonicalSectionLabel(String(section.key)),
        entry: {
          value: String((section.entry as TextEntry | undefined)?.value ?? ""),
          explicit_blank: Boolean(
            (section.entry as TextEntry | undefined)?.explicit_blank ?? false,
          ),
          cached_value:
            typeof (section.entry as TextEntry | undefined)?.cached_value ===
            "string"
              ? String((section.entry as TextEntry | undefined)?.cached_value)
              : undefined,
        },
      },
    ]),
  );
  return CHART_REVIEW_SECTIONS.map(
    (section) =>
      byKey.get(section.key) ?? {
        key: section.key,
        label: section.label,
        entry: { value: "", explicit_blank: false },
      },
  );
}

export function normalizeChatEhrLookback(input: unknown): ChatEhrLookback {
  if (!input || typeof input !== "object") {
    return emptyChatEhrLookback();
  }
  const payload = input as Record<string, unknown>;
  const option = payload.option;
  return {
    option:
      option === "1_year" ||
      option === "6_months" ||
      option === "3_months" ||
      option === "1_month" ||
      option === "7_days" ||
      option === "3_days" ||
      option === "1_day" ||
      option === "custom"
        ? option
        : null,
    custom_start_date:
      typeof payload.custom_start_date === "string"
        ? payload.custom_start_date
        : "",
    custom_end_date:
      typeof payload.custom_end_date === "string"
        ? payload.custom_end_date
        : "",
  };
}

export function hasChatEhrLookbackValue(value: ChatEhrLookback): boolean {
  return Boolean(
    value.option || value.custom_start_date || value.custom_end_date,
  );
}

export function describeChatEhrLookback(value: ChatEhrLookback): string {
  if (value.option === "1_year") {
    return "1 year";
  }
  if (value.option === "6_months") {
    return "6 months";
  }
  if (value.option === "3_months") {
    return "3 months";
  }
  if (value.option === "1_month") {
    return "1 month";
  }
  if (value.option === "7_days") {
    return "7 days";
  }
  if (value.option === "3_days") {
    return "3 days";
  }
  if (value.option === "1_day") {
    return "1 day";
  }
  if (value.option === "custom") {
    const start = value.custom_start_date || "unspecified start";
    const end = value.custom_end_date || "unspecified end";
    return `Custom: ${start} to ${end}`;
  }
  return "Not set";
}

function readGrade(value: unknown, max: number) {
  return typeof value === "number" &&
    Number.isInteger(value) &&
    value >= 0 &&
    value <= max
    ? value
    : null;
}

export function normalizeUtilityQuestionnaire(
  input: unknown,
): UtilityQuestionnaire {
  const payload =
    typeof input === "object" && input
      ? (input as Record<string, unknown>)
      : {};
  const sections = Array.isArray(payload.sections)
    ? (payload.sections as Array<Record<string, unknown>>)
    : [];
  const byKey = new Map(
    sections.map((section) => [String(section.key), section]),
  );
  return {
    sections: CHART_REVIEW_SECTIONS.map((section) => {
      const source = byKey.get(section.key);
      return {
        key: section.key,
        rating:
          (source?.rating as (typeof UTILITY_RATINGS)[number] | null) ?? null,
        harm_severity:
          source?.rating === "Helpful" || source?.rating === "Harmful"
            ? readGrade(source?.harm_severity, 4)
            : null,
        operational_consequence:
          source?.rating === "Helpful" || source?.rating === "Harmful"
            ? readGrade(source?.operational_consequence, 2)
            : null,
        rationale: {
          value: String(
            (source?.rationale as TextEntry | undefined)?.value ?? "",
          ),
          explicit_blank: Boolean(
            (source?.rationale as TextEntry | undefined)?.explicit_blank ??
            false,
          ),
        },
      };
    }),
    near_miss:
      typeof payload.near_miss === "boolean"
        ? (payload.near_miss as boolean)
        : null,
    near_miss_harm_severity:
      payload.near_miss === true
        ? readGrade(payload.near_miss_harm_severity, 4)
        : null,
    near_miss_operational_consequence:
      payload.near_miss === true
        ? readGrade(payload.near_miss_operational_consequence, 2)
        : null,
    near_miss_rationale: {
      value: String(
        (payload.near_miss_rationale as TextEntry | undefined)?.value ?? "",
      ),
      explicit_blank: Boolean(
        (payload.near_miss_rationale as TextEntry | undefined)
          ?.explicit_blank ?? false,
      ),
    },
    clinical_impact:
      (payload.clinical_impact as
        (typeof CLINICAL_IMPACT_OPTIONS)[number] | null) ?? null,
    clinical_impact_harm_severity:
      payload.clinical_impact && payload.clinical_impact !== "No Impact"
        ? readGrade(payload.clinical_impact_harm_severity, 4)
        : null,
    clinical_impact_operational_consequence:
      payload.clinical_impact && payload.clinical_impact !== "No Impact"
        ? readGrade(payload.clinical_impact_operational_consequence, 2)
        : null,
    clinical_impact_rationale: {
      value: String(
        (payload.clinical_impact_rationale as TextEntry | undefined)?.value ??
          "",
      ),
      explicit_blank: Boolean(
        (payload.clinical_impact_rationale as TextEntry | undefined)
          ?.explicit_blank ?? false,
      ),
    },
  };
}

export function normalizeEfficiencyQuestionnaire(
  input: unknown,
): EfficiencyQuestionnaire {
  const payload =
    typeof input === "object" && input
      ? (input as Record<string, unknown>)
      : {};
  const chartReviewValue = payload.additional_manual_chart_review;
  const normalizedChartReview =
    typeof chartReviewValue === "boolean"
      ? chartReviewValue
      : chartReviewValue === "true"
        ? true
        : chartReviewValue === "false"
          ? false
          : null;
  return {
    additional_manual_chart_review: normalizedChartReview,
    reason: {
      value: String((payload.reason as TextEntry | undefined)?.value ?? ""),
      explicit_blank: Boolean(
        (payload.reason as TextEntry | undefined)?.explicit_blank ?? false,
      ),
    },
  };
}

export function snapshotPlanValue(
  payload: Record<string, unknown> | undefined,
  key: "initial_plan_snapshot" | "updated_plan_snapshot",
) {
  return typeof payload?.[key] === "string" ? String(payload[key]) : "";
}
