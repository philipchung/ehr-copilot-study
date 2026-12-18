import { type KeyboardEvent, useRef } from "react";

import { UtilityGrades } from "./UtilityGrades";
import { HelpTip } from "../../../components/HelpTip";
import { FieldLabel } from "../../../components/common/PageScaffold";
import {
  CLINICAL_IMPACT_OPTIONS,
  CHART_REVIEW_SECTIONS,
  UTILITY_RATINGS,
} from "../../../studyConfig";
import {
  ResponsiveChartReviewTable,
  type ChartReviewTableColumn,
  type ChartReviewTableRow,
  CHART_REVIEW_ROW_HEADER_WIDTH,
  CHART_REVIEW_UTILITY_RATING_COLUMN_WIDTH,
  CHART_REVIEW_UTILITY_TEXT_COLUMN_WIDTH,
  handleChartReviewCellNavigationKeyDown,
  renderSectionEntryText,
} from "./ChartReviewTable";
import { useOptionalWorkflowDataFocusField } from "./shared/workflowDataFocus";
import { SectionEntry, UtilityQuestionnaire } from "./workflowTypes";

const CLINICAL_IMPACT_TOOLTIPS: Record<
  (typeof CLINICAL_IMPACT_OPTIONS)[number],
  string
> = {
  "Changed Plan":
    "ChatEHR Chart Review produced information that made major structural changes to your clinical plan.",
  "Refined Plan":
    "ChatEHR Chart Review produced information that made minor changes to your clinical plan.",
  "Confirmed Plan":
    "ChatEHR Chart Review did not change your clinical plan, but increased your confidence in your existing plan.",
  "No Impact": "ChatEHR Chart Review did not affect your clinical plan.",
};

function clinicalImpactOptionId(
  option: (typeof CLINICAL_IMPACT_OPTIONS)[number],
) {
  return `clinical-impact-${option.toLowerCase().replace(/\s+/g, "-")}`;
}

function utilityRatingTestId(
  sectionKey: string,
  rating: (typeof UTILITY_RATINGS)[number],
) {
  return `utility-rating-${sectionKey}-${rating.toLowerCase().replace(/\s+/g, "-")}`;
}

export function UtilityQuestionnaireEditor(props: {
  title?: string;
  value: UtilityQuestionnaire;
  onChange: (next: UtilityQuestionnaire) => void;
  manualSections: SectionEntry[];
  chatSections: SectionEntry[];
  retrospectiveReviewNote?: string;
  disabled?: boolean;
  onEngage?: () => void;
  invalidSectionKeys?: string[];
  invalidControlKeys?: string[];
  tutorialAnchorId?: string;
  dataFocusFieldPrefix?: string;
  dataFocusFallbackOrderBase?: number;
}) {
  const gradeProps = {
    disabled: props.disabled,
    invalidControlKeys: props.invalidControlKeys,
    fieldPrefix: props.dataFocusFieldPrefix,
    onEngage: props.onEngage,
  };
  const manualByKey = new Map(
    props.manualSections.map((section) => [section.key, section]),
  );
  const chatByKey = new Map(
    props.chatSections.map((section) => [section.key, section]),
  );
  const rows = props.value.sections.map((section) => {
    const definition = CHART_REVIEW_SECTIONS.find(
      (candidate) => candidate.key === section.key,
    );
    return {
      section,
      definition,
      manual: manualByKey.get(section.key),
      chat: chatByKey.get(section.key),
      isInvalid: Boolean(props.invalidSectionKeys?.includes(section.key)),
    };
  });

  const tableRows: ChartReviewTableRow<(typeof rows)[number]>[] = rows.map(
    (row) => ({
      key: row.section.key,
      label: row.definition?.label ?? row.section.key,
      helpText: row.definition?.tooltip,
      invalid: row.isInvalid,
      testId: `utility-row-${row.section.key}`,
      data: row,
    }),
  );

  const columns: ChartReviewTableColumn<(typeof rows)[number]>[] = [
    {
      key: "manual",
      header: "Manual Chart Review",
      mobileLabel: "Manual Chart Review",
      kind: "text",
      width: CHART_REVIEW_UTILITY_TEXT_COLUMN_WIDTH,
      renderDesktopCell: (row) => (
        <div
          className={`comparison-cell ${
            row.data.manual?.entry.explicit_blank ? "blank-marked" : ""
          }`}
        >
          {renderSectionEntryText(row.data.manual)}
        </div>
      ),
    },
    {
      key: "chat",
      header: "ChatEHR Chart Review",
      mobileLabel: "ChatEHR Chart Review",
      kind: "text",
      width: CHART_REVIEW_UTILITY_TEXT_COLUMN_WIDTH,
      renderDesktopCell: (row) => (
        <div
          className={`comparison-cell ${
            row.data.chat?.entry.explicit_blank ? "blank-marked" : ""
          }`}
        >
          {renderSectionEntryText(row.data.chat)}
        </div>
      ),
    },
    {
      key: "utility",
      header: (
        <span className="inline-help">
          <span>Utility rating</span>
          <HelpTip text="Helpful means ChatEHR added useful value. Not Helpful means it did not materially help. Harmful means it could mislead or create risk." />
        </span>
      ),
      mobileLabel: "Utility rating",
      kind: "custom",
      width: CHART_REVIEW_UTILITY_RATING_COLUMN_WIDTH,
      cellClassName: (row) =>
        row.data.isInvalid ? "field-invalid" : undefined,
      renderDesktopCell: (row) => {
        const tableRow = row.data;
        const rowOrder = rows.findIndex(
          (candidate) => candidate.section.key === tableRow.section.key,
        );
        const rationaleRequired =
          tableRow.section.rating === "Helpful" ||
          tableRow.section.rating === "Harmful";
        return (
          <div className="utility-cell">
            <fieldset
              className={`radio-row utility-rating-row ${
                tableRow.isInvalid ? "field-invalid" : ""
              }`.trim()}
              aria-invalid={tableRow.isInvalid}
              data-invalid={tableRow.isInvalid ? "true" : undefined}
              disabled={props.disabled}
            >
              <legend className="sr-only">Utility rating</legend>
              {UTILITY_RATINGS.map((rating, ratingIndex) => (
                <label key={rating} className="radio-option">
                  <UtilityDataFocusInput
                    checked={tableRow.section.rating === rating}
                    dataFocusFallbackOrder={
                      (props.dataFocusFallbackOrderBase ?? 0) + rowOrder * 10
                    }
                    dataFocusFieldId={
                      props.dataFocusFieldPrefix
                        ? `${props.dataFocusFieldPrefix}.sections.${tableRow.section.key}.rating`
                        : undefined
                    }
                    dataFocusRegister={
                      tableRow.section.rating
                        ? tableRow.section.rating === rating
                        : ratingIndex === 0
                    }
                    disabled={props.disabled}
                    name={`utility-rating-${tableRow.section.key}`}
                    testId={utilityRatingTestId(tableRow.section.key, rating)}
                    chartReviewFocusKey={`${props.dataFocusFieldPrefix ?? "utility"}.sections.${tableRow.section.key}.rating.${rating}`}
                    value={rating}
                    onFocus={props.onEngage}
                    onKeyDownCapture={handleChartReviewCellNavigationKeyDown}
                    onChange={() => {
                      props.onChange({
                        ...props.value,
                        sections: props.value.sections.map((candidate) =>
                          candidate.key === tableRow.section.key
                            ? {
                                ...candidate,
                                rating,
                                harm_severity: null,
                                operational_consequence: null,
                              }
                            : candidate,
                        ),
                      });
                    }}
                  />
                  <span>{rating}</span>
                </label>
              ))}
            </fieldset>
            {rationaleRequired ? (
              <>
                <UtilityDataFocusTextarea
                  className={tableRow.isInvalid ? "field-invalid" : ""}
                  aria-invalid={tableRow.isInvalid}
                  data-invalid={tableRow.isInvalid ? "true" : undefined}
                  dataFocusFallbackOrder={
                    (props.dataFocusFallbackOrderBase ?? 0) + rowOrder * 10 + 4
                  }
                  dataFocusFieldId={
                    props.dataFocusFieldPrefix
                      ? `${props.dataFocusFieldPrefix}.sections.${tableRow.section.key}.rationale`
                      : undefined
                  }
                  testId={`utility-rationale-${tableRow.section.key}`}
                  chartReviewFocusKey={`${props.dataFocusFieldPrefix ?? "utility"}.sections.${tableRow.section.key}.rationale`}
                  rows={3}
                  placeholder={
                    tableRow.section.rating === "Helpful"
                      ? "What information in the ChatEHR response made it helpful for clinical decision-making?"
                      : "What was incorrect or unsafe about the ChatEHR response and why could it cause harm?"
                  }
                  value={tableRow.section.rationale.value}
                  disabled={props.disabled}
                  onFocus={props.onEngage}
                  onChange={(nextValue) =>
                    props.onChange({
                      ...props.value,
                      sections: props.value.sections.map((candidate) =>
                        candidate.key === tableRow.section.key
                          ? {
                              ...candidate,
                              rationale: {
                                ...candidate.rationale,
                                value: nextValue,
                              },
                            }
                          : candidate,
                      ),
                    })
                  }
                />
                <UtilityGrades
                  {...gradeProps}
                  item={tableRow.section.key}
                  harmful={tableRow.section.rating === "Harmful"}
                  order={
                    (props.dataFocusFallbackOrderBase ?? 0) + rowOrder * 10 + 5
                  }
                  severity={tableRow.section.harm_severity}
                  consequence={tableRow.section.operational_consequence}
                  onChange={(harm_severity, operational_consequence) =>
                    props.onChange({
                      ...props.value,
                      sections: props.value.sections.map((candidate) =>
                        candidate.key === tableRow.section.key
                          ? {
                              ...candidate,
                              harm_severity,
                              operational_consequence,
                            }
                          : candidate,
                      ),
                    })
                  }
                />
              </>
            ) : null}
          </div>
        );
      },
    },
  ];

  return (
    <div className="field-stack" data-tutorial-anchor={props.tutorialAnchorId}>
      <h3>{props.title ?? "Utility Questionnaire"}</h3>
      <p className="field-hint">
        Perform a utility evaluation for each chart review section regarding the
        question: "Did the ChatEHR Chart Review provide clinical value compared
        with the Manual Chart Review?"
      </p>
      {props.retrospectiveReviewNote ? (
        <p className="field-hint">{props.retrospectiveReviewNote}</p>
      ) : null}
      <ResponsiveChartReviewTable
        ariaLabel={props.title ?? "Utility Questionnaire"}
        className="utility-comparison-table"
        rows={tableRows}
        columns={columns}
        rowHeaderWidth={CHART_REVIEW_ROW_HEADER_WIDTH}
      />
      <div className="page-grid columns-2">
        <div
          className={`page-card field-stack ${
            props.invalidControlKeys?.includes("near_miss") ||
            props.invalidControlKeys?.includes("near_miss_rationale")
              ? "field-invalid"
              : ""
          }`}
          data-invalid={
            props.invalidControlKeys?.includes("near_miss") ||
            props.invalidControlKeys?.includes("near_miss_rationale")
              ? "true"
              : undefined
          }
        >
          <label>
            <FieldLabel label="Near Miss" />
          </label>
          <p className="field-hint">
            Did the ChatEHR Chart Review surface a clinically important issue
            that may have otherwise been missed?
          </p>
          <fieldset className="radio-row" disabled={props.disabled}>
            <legend className="sr-only">Near Miss</legend>
            <label className="radio-option">
              <UtilityDataFocusInput
                checked={props.value.near_miss === true}
                dataFocusFallbackOrder={
                  (props.dataFocusFallbackOrderBase ?? 0) + 1000
                }
                dataFocusFieldId={
                  props.dataFocusFieldPrefix
                    ? `${props.dataFocusFieldPrefix}.near_miss`
                    : undefined
                }
                dataFocusRegister={
                  props.value.near_miss === true ||
                  props.value.near_miss === null
                }
                disabled={props.disabled}
                name="near-miss"
                value="true"
                onFocus={props.onEngage}
                onChange={() => {
                  props.onChange({ ...props.value, near_miss: true });
                }}
              />
              <span>Yes</span>
            </label>
            <label className="radio-option">
              <UtilityDataFocusInput
                checked={props.value.near_miss === false}
                dataFocusFallbackOrder={
                  (props.dataFocusFallbackOrderBase ?? 0) + 1001
                }
                dataFocusFieldId={
                  props.dataFocusFieldPrefix
                    ? `${props.dataFocusFieldPrefix}.near_miss`
                    : undefined
                }
                dataFocusRegister={props.value.near_miss === false}
                disabled={props.disabled}
                name="near-miss"
                value="false"
                onFocus={props.onEngage}
                onChange={() => {
                  props.onChange({
                    ...props.value,
                    near_miss: false,
                    near_miss_harm_severity: null,
                    near_miss_operational_consequence: null,
                  });
                }}
              />
              <span>No</span>
            </label>
          </fieldset>
          {props.value.near_miss ? (
            <>
              <UtilityDataFocusTextarea
                className={
                  props.invalidControlKeys?.includes("near_miss_rationale")
                    ? "field-invalid"
                    : ""
                }
                data-invalid={
                  props.invalidControlKeys?.includes("near_miss_rationale")
                    ? "true"
                    : undefined
                }
                dataFocusFallbackOrder={
                  (props.dataFocusFallbackOrderBase ?? 0) + 1002
                }
                dataFocusFieldId={
                  props.dataFocusFieldPrefix
                    ? `${props.dataFocusFieldPrefix}.near_miss_rationale`
                    : undefined
                }
                rows={3}
                placeholder="What critical issue did ChatEHR detect that was not identified in the Manual Chart Review?"
                value={props.value.near_miss_rationale.value}
                disabled={props.disabled}
                onFocus={props.onEngage}
                onChange={(nextValue) =>
                  props.onChange({
                    ...props.value,
                    near_miss_rationale: {
                      ...props.value.near_miss_rationale,
                      value: nextValue,
                    },
                  })
                }
              />
              <UtilityGrades
                {...gradeProps}
                item="near_miss"
                order={(props.dataFocusFallbackOrderBase ?? 0) + 1003}
                severity={props.value.near_miss_harm_severity}
                consequence={props.value.near_miss_operational_consequence}
                onChange={(
                  near_miss_harm_severity,
                  near_miss_operational_consequence,
                ) =>
                  props.onChange({
                    ...props.value,
                    near_miss_harm_severity,
                    near_miss_operational_consequence,
                  })
                }
              />
            </>
          ) : null}
        </div>
        <div
          className={`page-card field-stack ${
            props.invalidControlKeys?.includes("clinical_impact") ||
            props.invalidControlKeys?.includes("clinical_impact_rationale")
              ? "field-invalid"
              : ""
          }`}
          data-invalid={
            props.invalidControlKeys?.includes("clinical_impact") ||
            props.invalidControlKeys?.includes("clinical_impact_rationale")
              ? "true"
              : undefined
          }
        >
          <FieldLabel label="Clinical Impact" />
          <p className="field-hint">
            Did the ChatEHR Chart Review affect your clinical plan?
          </p>
          <fieldset
            className="radio-stack question-choice-list"
            disabled={props.disabled}
          >
            <legend className="sr-only">Clinical Impact</legend>
            {CLINICAL_IMPACT_OPTIONS.map((option, optionIndex) => {
              const optionId = clinicalImpactOptionId(option);
              return (
                <div key={option} className="radio-option">
                  <UtilityDataFocusInput
                    id={optionId}
                    name="clinical-impact"
                    dataFocusFallbackOrder={
                      (props.dataFocusFallbackOrderBase ?? 0) +
                      1010 +
                      optionIndex
                    }
                    dataFocusFieldId={
                      props.dataFocusFieldPrefix
                        ? `${props.dataFocusFieldPrefix}.clinical_impact`
                        : undefined
                    }
                    dataFocusRegister={
                      props.value.clinical_impact
                        ? props.value.clinical_impact === option
                        : optionIndex === 0
                    }
                    disabled={props.disabled}
                    value={option}
                    checked={props.value.clinical_impact === option}
                    onFocus={props.onEngage}
                    onChange={() =>
                      props.onChange({
                        ...props.value,
                        clinical_impact: option,
                        clinical_impact_harm_severity: null,
                        clinical_impact_operational_consequence: null,
                      })
                    }
                  />
                  <div className="inline-help">
                    <label htmlFor={optionId}>{option}</label>
                    <HelpTip
                      text={CLINICAL_IMPACT_TOOLTIPS[option]}
                      label={`${option} explanation`}
                    />
                  </div>
                </div>
              );
            })}
          </fieldset>
          {props.value.clinical_impact &&
          props.value.clinical_impact !== "No Impact" ? (
            <>
              <UtilityDataFocusTextarea
                className={
                  props.invalidControlKeys?.includes(
                    "clinical_impact_rationale",
                  )
                    ? "field-invalid"
                    : ""
                }
                data-invalid={
                  props.invalidControlKeys?.includes(
                    "clinical_impact_rationale",
                  )
                    ? "true"
                    : undefined
                }
                dataFocusFallbackOrder={
                  (props.dataFocusFallbackOrderBase ?? 0) + 1020
                }
                dataFocusFieldId={
                  props.dataFocusFieldPrefix
                    ? `${props.dataFocusFieldPrefix}.clinical_impact_rationale`
                    : undefined
                }
                rows={3}
                placeholder={
                  props.value.clinical_impact === "Changed Plan"
                    ? "What information from ChatEHR changed the anesthetic plan relative to the Manual Chart Review? What was the change in plan?"
                    : props.value.clinical_impact === "Refined Plan"
                      ? "What information from ChatEHR refined or adjusted the anesthetic plan relative to the Manual Chart Review? What was the refinement in plan?"
                      : "What information from ChatEHR confirmed the anesthetic plan developed from the Manual Chart Review?"
                }
                value={props.value.clinical_impact_rationale.value}
                disabled={props.disabled}
                onFocus={props.onEngage}
                onChange={(nextValue) =>
                  props.onChange({
                    ...props.value,
                    clinical_impact_rationale: {
                      ...props.value.clinical_impact_rationale,
                      value: nextValue,
                    },
                  })
                }
              />
              <UtilityGrades
                {...gradeProps}
                item="clinical_impact"
                order={(props.dataFocusFallbackOrderBase ?? 0) + 1021}
                severity={props.value.clinical_impact_harm_severity}
                consequence={
                  props.value.clinical_impact_operational_consequence
                }
                onChange={(
                  clinical_impact_harm_severity,
                  clinical_impact_operational_consequence,
                ) =>
                  props.onChange({
                    ...props.value,
                    clinical_impact_harm_severity,
                    clinical_impact_operational_consequence,
                  })
                }
              />
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function UtilityDataFocusInput(props: {
  checked: boolean;
  chartReviewFocusKey?: string;
  dataFocusFallbackOrder: number;
  dataFocusFieldId?: string;
  dataFocusRegister?: boolean;
  disabled?: boolean;
  id?: string;
  name: string;
  onChange: () => void;
  onFocus?: () => void;
  onKeyDownCapture?: (event: KeyboardEvent<HTMLElement>) => void;
  testId?: string;
  value: string;
}) {
  const ref = useRef<HTMLInputElement | null>(null);
  const dataFocus = useOptionalWorkflowDataFocusField({
    enabled:
      Boolean(props.dataFocusFieldId) &&
      !props.disabled &&
      (props.dataFocusRegister ?? true),
    elementRef: ref,
    fallbackOrder: props.dataFocusFallbackOrder,
    fieldId: props.dataFocusFieldId ?? "utility.input",
  });
  const selectRadio = () => {
    if (props.disabled || props.checked) {
      return;
    }
    dataFocus.markEdited();
    props.onChange();
  };

  return (
    <input
      ref={ref}
      id={props.id}
      type="radio"
      name={props.name}
      value={props.value}
      data-chart-review-focus-key={props.chartReviewFocusKey}
      data-testid={props.testId}
      checked={props.checked}
      disabled={props.disabled}
      onFocus={() => {
        dataFocus.focusProps.onFocus();
        props.onFocus?.();
      }}
      onKeyDownCapture={props.onKeyDownCapture}
      onKeyDown={(event) => {
        if (event.key === "Tab") {
          dataFocus.focusProps.onTabKeyDown(event);
          return;
        }
        if (event.key !== "Enter" && event.key !== " ") {
          return;
        }
        event.preventDefault();
        event.stopPropagation();
        selectRadio();
      }}
      onChange={selectRadio}
    />
  );
}

function UtilityDataFocusTextarea(props: {
  "aria-invalid"?: boolean;
  className?: string;
  chartReviewFocusKey?: string;
  dataFocusFallbackOrder: number;
  dataFocusFieldId?: string;
  "data-invalid"?: string;
  disabled?: boolean;
  onChange: (nextValue: string) => void;
  onFocus?: () => void;
  placeholder?: string;
  rows: number;
  testId?: string;
  value: string;
}) {
  const ref = useRef<HTMLTextAreaElement | null>(null);
  const dataFocus = useOptionalWorkflowDataFocusField({
    enabled: Boolean(props.dataFocusFieldId) && !props.disabled,
    elementRef: ref,
    fallbackOrder: props.dataFocusFallbackOrder,
    fieldId: props.dataFocusFieldId ?? "utility.textarea",
  });

  return (
    <textarea
      ref={ref}
      className={props.className}
      aria-invalid={props["aria-invalid"]}
      data-invalid={props["data-invalid"]}
      data-chart-review-focus-key={props.chartReviewFocusKey}
      data-testid={props.testId}
      rows={props.rows}
      placeholder={props.placeholder}
      value={props.value}
      disabled={props.disabled}
      onFocus={() => {
        dataFocus.focusProps.onFocus();
        props.onFocus?.();
      }}
      onChange={(event) => {
        dataFocus.focusProps.onChange();
        props.onChange(event.target.value);
      }}
      onKeyDown={dataFocus.focusProps.onTabKeyDown}
    />
  );
}
