import { useRef } from "react";

import { FieldLabel } from "../../../components/common/PageScaffold";
import { useOptionalWorkflowDataFocusField } from "./shared/workflowDataFocus";
import { EfficiencyQuestionnaire } from "./workflowTypes";

export function EfficiencyQuestionnaireEditor(props: {
  value: EfficiencyQuestionnaire;
  onChange: (next: EfficiencyQuestionnaire) => void;
  retrospectiveReviewNote?: string;
  disabled?: boolean;
  onEngage?: () => void;
  invalidControlKeys?: string[];
  tutorialAnchorId?: string;
  dataFocusFieldPrefix?: string;
  dataFocusFallbackOrderBase?: number;
}) {
  const chartReviewName = "efficiency-additional-manual-chart-review";
  const reasonFieldId = "efficiency-reason";
  const fallbackOrderBase = props.dataFocusFallbackOrderBase ?? 0;
  return (
    <div className="field-stack" data-tutorial-anchor={props.tutorialAnchorId}>
      <h3>Efficiency Questionnaire</h3>
      {props.retrospectiveReviewNote ? (
        <p className="field-hint">{props.retrospectiveReviewNote}</p>
      ) : null}
      <div
        className={
          props.invalidControlKeys?.includes("additional_manual_chart_review")
            ? "field-invalid"
            : ""
        }
        data-invalid={
          props.invalidControlKeys?.includes("additional_manual_chart_review")
            ? "true"
            : undefined
        }
      >
        <label>
          <FieldLabel
            label="Was any manual chart review required in addition to reviewing the ChatEHR Chart Review?"
            help="Answer yes if ChatEHR alone was not sufficient and you needed to look elsewhere in the chart."
          />
        </label>
        <fieldset className="radio-row" disabled={props.disabled}>
          <legend className="sr-only">
            Was any manual chart review required in addition to reviewing the
            ChatEHR Chart Review?
          </legend>
          <label className="radio-option">
            <EfficiencyDataFocusInput
              name={chartReviewName}
              value="true"
              checked={props.value.additional_manual_chart_review === true}
              dataFocusFieldId={
                props.dataFocusFieldPrefix
                  ? `${props.dataFocusFieldPrefix}.additional_manual_chart_review`
                  : undefined
              }
              dataFocusFallbackOrder={fallbackOrderBase}
              dataFocusRegister={
                props.value.additional_manual_chart_review === true ||
                props.value.additional_manual_chart_review === null
              }
              disabled={props.disabled}
              onFocus={props.onEngage}
              onChange={() =>
                props.onChange({
                  ...props.value,
                  additional_manual_chart_review: true,
                  reason: {
                    ...props.value.reason,
                    value:
                      props.value.reason.value.trim() ||
                      props.value.reason.cached_value ||
                      "",
                  },
                })
              }
            />
            <span>Yes</span>
          </label>
          <label className="radio-option">
            <EfficiencyDataFocusInput
              name={chartReviewName}
              value="false"
              checked={props.value.additional_manual_chart_review === false}
              dataFocusFieldId={
                props.dataFocusFieldPrefix
                  ? `${props.dataFocusFieldPrefix}.additional_manual_chart_review`
                  : undefined
              }
              dataFocusFallbackOrder={fallbackOrderBase}
              dataFocusRegister={
                props.value.additional_manual_chart_review === false
              }
              disabled={props.disabled}
              onFocus={props.onEngage}
              onChange={() =>
                props.onChange({
                  ...props.value,
                  additional_manual_chart_review: false,
                  reason: {
                    ...props.value.reason,
                    cached_value:
                      props.value.reason.value.trim() ||
                      props.value.reason.cached_value,
                    value: "",
                  },
                })
              }
            />
            <span>No</span>
          </label>
        </fieldset>
      </div>
      {props.value.additional_manual_chart_review ? (
        <>
          <label htmlFor={reasonFieldId}>
            <FieldLabel
              label="What was missing or why was extra review required?"
              help="Describe what information was missing, unclear, or required verification."
            />
          </label>
          <EfficiencyDataFocusTextarea
            id={reasonFieldId}
            rows={4}
            className={
              props.invalidControlKeys?.includes("efficiency_reason")
                ? "field-invalid"
                : ""
            }
            data-invalid={
              props.invalidControlKeys?.includes("efficiency_reason")
                ? "true"
                : undefined
            }
            dataFocusFieldId={
              props.dataFocusFieldPrefix
                ? `${props.dataFocusFieldPrefix}.reason`
                : undefined
            }
            dataFocusFallbackOrder={fallbackOrderBase + 2}
            placeholder="What was missing or why was extra review required?"
            value={props.value.reason.value}
            disabled={props.disabled}
            onFocus={props.onEngage}
            onChange={(nextValue) =>
              props.onChange({
                ...props.value,
                reason: {
                  ...props.value.reason,
                  value: nextValue,
                  cached_value: nextValue,
                },
              })
            }
          />
        </>
      ) : null}
    </div>
  );
}

function EfficiencyDataFocusInput(props: {
  checked: boolean;
  dataFocusFallbackOrder: number;
  dataFocusFieldId?: string;
  dataFocusRegister?: boolean;
  disabled?: boolean;
  name: string;
  onChange: () => void;
  onFocus?: () => void;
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
    fieldId: props.dataFocusFieldId ?? "efficiency.input",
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
      type="radio"
      name={props.name}
      value={props.value}
      checked={props.checked}
      disabled={props.disabled}
      onFocus={() => {
        dataFocus.focusProps.onFocus();
        props.onFocus?.();
      }}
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

function EfficiencyDataFocusTextarea(props: {
  className?: string;
  dataFocusFallbackOrder: number;
  dataFocusFieldId?: string;
  "data-invalid"?: string;
  disabled?: boolean;
  id: string;
  onChange: (nextValue: string) => void;
  onFocus?: () => void;
  placeholder?: string;
  rows: number;
  value: string;
}) {
  const ref = useRef<HTMLTextAreaElement | null>(null);
  const dataFocus = useOptionalWorkflowDataFocusField({
    enabled: Boolean(props.dataFocusFieldId) && !props.disabled,
    elementRef: ref,
    fallbackOrder: props.dataFocusFallbackOrder,
    fieldId: props.dataFocusFieldId ?? "efficiency.textarea",
  });

  return (
    <textarea
      ref={ref}
      id={props.id}
      rows={props.rows}
      className={props.className}
      data-invalid={props["data-invalid"]}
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
