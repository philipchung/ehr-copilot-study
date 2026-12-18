import { useRef, type KeyboardEvent } from "react";

import { HelpTip } from "../../../components/HelpTip";
import { FieldLabel } from "../../../components/common/PageScaffold";
import { useOptionalWorkflowDataFocusField } from "./shared/workflowDataFocus";
import {
  CHAT_EHR_LOOKBACK_OPTIONS,
  ChatEhrLookback,
} from "./workflowTypes";

export function ChatEhrLookbackField(props: {
  value: ChatEhrLookback;
  onChange: (next: ChatEhrLookback) => void;
  invalidControlKeys?: string[];
  onEngage?: () => void;
  disabled?: boolean;
  tutorialAnchorId?: string;
  dataFocusFieldPrefix?: string;
  dataFocusFallbackOrderBase?: number;
}) {
  const optionInvalid = Boolean(
    props.invalidControlKeys?.includes("chat_lookback_option"),
  );
  const startInvalid = Boolean(
    props.invalidControlKeys?.includes("chat_lookback_start"),
  );
  const endInvalid = Boolean(
    props.invalidControlKeys?.includes("chat_lookback_end"),
  );

  return (
    <div
      className={`chat-lookback-field field-stack ${
        optionInvalid || startInvalid || endInvalid ? "field-invalid" : ""
      }`}
      data-tutorial-anchor={props.tutorialAnchorId}
      data-invalid={
        optionInvalid || startInvalid || endInvalid ? "true" : undefined
      }
    >
      <h3 className="inline-help">
        <span>Time Lookback Period</span>
        <HelpTip text="Select a 1-year lookback period with All Data Sources. If ChatEHR crashes due to too much data, sequentially fall-back to 6 months, 3 months, 1 month, 7 days, 3 days, and 1 day. Keep the longest lookback period where you are able to get a response from ChatEHR." />
      </h3>
      <div className="lookback-options-list">
        {CHAT_EHR_LOOKBACK_OPTIONS.map((option, index) => (
          <LookbackOption
            key={option.value}
            checked={props.value.option === option.value}
            disabled={props.disabled}
            invalid={optionInvalid && !props.value.option}
            label={option.label}
            testId={`chat-ehr-lookback-${option.value}`}
            dataFocusFieldId={
              props.dataFocusFieldPrefix
                ? `${props.dataFocusFieldPrefix}.option.${option.value}`
                : undefined
            }
            dataFocusFallbackOrder={(props.dataFocusFallbackOrderBase ?? 0) + index}
            onChange={(checked) => {
              props.onEngage?.();
              props.onChange({
                ...props.value,
                option: checked ? option.value : null,
              });
            }}
          />
        ))}
      </div>
      {props.value.option === "custom" ? (
        <div className="page-grid columns-2">
          <label className="field-stack">
            <FieldLabel
              label="Custom start date"
              help="Start date for a custom ChatEHR chart-review lookback period."
            />
            <input
              type="date"
              value={props.value.custom_start_date}
              className={startInvalid ? "field-invalid" : ""}
              data-invalid={startInvalid ? "true" : undefined}
              disabled={props.disabled}
              onFocus={props.onEngage}
              onChange={(event) =>
                props.onChange({
                  ...props.value,
                  custom_start_date: event.target.value,
                })
              }
            />
          </label>
          <label className="field-stack">
            <FieldLabel
              label="Custom end date"
              help="End date for a custom ChatEHR chart-review lookback period."
            />
            <input
              type="date"
              value={props.value.custom_end_date}
              className={endInvalid ? "field-invalid" : ""}
              data-invalid={endInvalid ? "true" : undefined}
              disabled={props.disabled}
              onFocus={props.onEngage}
              onChange={(event) =>
                props.onChange({
                  ...props.value,
                  custom_end_date: event.target.value,
                })
              }
            />
          </label>
        </div>
      ) : null}
    </div>
  );
}

function LookbackOption(props: {
  checked: boolean;
  dataFocusFallbackOrder: number;
  dataFocusFieldId?: string;
  disabled?: boolean;
  invalid: boolean;
  label: string;
  onChange: (checked: boolean) => void;
  testId: string;
}) {
  const ref = useRef<HTMLInputElement | null>(null);
  const dataFocus = useOptionalWorkflowDataFocusField({
    enabled: Boolean(props.dataFocusFieldId) && !props.disabled,
    elementRef: ref,
    fallbackOrder: props.dataFocusFallbackOrder,
    fieldId: props.dataFocusFieldId ?? "chat_ehr_lookback.option",
  });

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter") {
      if (event.currentTarget.disabled) {
        return;
      }
      event.preventDefault();
      event.currentTarget.click();
      return;
    }
    dataFocus.focusProps.onKeyDown(event);
  };

  return (
    <label
      className={`lookback-option-compact ${props.checked ? "selected" : ""} ${
        props.invalid ? "field-invalid" : ""
      }`.trim()}
    >
      <input
        ref={ref}
        type="checkbox"
        checked={props.checked}
        data-testid={props.testId}
        disabled={props.disabled}
        onFocus={dataFocus.focusProps.onFocus}
        onKeyDown={handleKeyDown}
        onChange={(event) => {
          dataFocus.markEdited();
          props.onChange(event.target.checked);
        }}
      />
      <span>{props.label}</span>
    </label>
  );
}
