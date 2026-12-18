import { useRef } from "react";
import { HelpTip } from "../../../components/HelpTip";
import { useOptionalWorkflowDataFocusField } from "./shared/workflowDataFocus";
import scales from "./utilityScales.json";

const fields = [
  ["harm_severity", "Harm Severity", scales.severity],
  ["operational_consequence", "Operational Consequence", scales.operational],
] as const;

type GradeProps = {
  item: string;
  severity?: number | null;
  consequence?: number | null;
  harmful?: boolean;
  invalidControlKeys?: string[];
  disabled?: boolean;
  onEngage?: () => void;
  fieldPrefix?: string;
  order: number;
  onChange: (severity: number | null, consequence: number | null) => void;
};

export function UtilityGrades(props: GradeProps) {
  return (
    <div className="utility-grades" data-chart-review-native-keys="true">
      {fields.map(([key, label, options], index) => (
        <GradeSelect
          key={key}
          {...props}
          field={key}
          label={label}
          options={options}
          order={props.order + index}
        />
      ))}
    </div>
  );
}

function GradeSelect(
  props: GradeProps & {
    field: (typeof fields)[number][0];
    label: string;
    options: typeof scales.severity;
  },
) {
  const ref = useRef<HTMLSelectElement | null>(null);
  const id = props.item + "_" + props.field;
  const fieldId = props.fieldPrefix ? props.fieldPrefix + "." + id : id;
  const focus = useOptionalWorkflowDataFocusField({
    enabled: !!props.fieldPrefix && !props.disabled,
    fieldId,
    elementRef: ref,
    fallbackOrder: props.order,
  });
  const severity = props.field === "harm_severity";
  const grade = severity ? props.severity : props.consequence;
  const polarity = props.harmful ? "harm" : "helpful";
  const invalid = grade == null && !!props.invalidControlKeys?.includes(id);
  return (
    <div>
      <strong>{props.label}</strong>
      <div className="inline-help">
        {props.harmful ? "Caused" : "Averted"}
        <HelpTip
          icon="info"
          label={props.label + " scale"}
          wide
          text={scales.polarity_help[polarity]}
          content={
            <>
              {scales.polarity_help[polarity]}
              {props.options.map((o) => (
                <div key={o.value}>
                  <strong>
                    {o.value} – {o.label}.
                  </strong>{" "}
                  {o[polarity]}
                </div>
              ))}
            </>
          }
        />
      </div>
      <select
        aria-label={props.label}
        data-testid={id}
        data-chart-review-focus-key={fieldId}
        ref={ref}
        disabled={props.disabled}
        aria-required="true"
        aria-invalid={invalid}
        className={invalid ? "field-invalid" : undefined}
        data-invalid={invalid ? "true" : undefined}
        value={grade ?? ""}
        onFocus={() => {
          focus.focusProps.onFocus();
          props.onEngage?.();
        }}
        onKeyDown={focus.focusProps.onTabKeyDown}
        onChange={(event) => {
          focus.focusProps.onChange();
          const next =
            event.target.value === "" ? null : Number(event.target.value);
          props.onChange(
            severity ? next : (props.severity ?? null),
            severity ? (props.consequence ?? null) : next,
          );
        }}
      >
        <option value="">Select a grade</option>
        {props.options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.value} – {o.label}
          </option>
        ))}
      </select>
    </div>
  );
}
