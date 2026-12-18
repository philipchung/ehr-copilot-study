import { type ReactNode, useMemo, useRef } from "react";

import { HelpTip } from "../../../components/HelpTip";
import {
  buildChartReviewSectionRows,
  ResponsiveChartReviewTable,
  type ChartReviewTableColumn,
  CHART_REVIEW_BLANK_ACTION_COLUMN_WIDTH,
  CHART_REVIEW_EDITOR_COLUMN_WIDTH,
} from "./ChartReviewTable";
import { useOptionalWorkflowDataFocusField } from "./shared/workflowDataFocus";
import { type SectionEntry } from "./workflowTypes";

export function SectionEditor(props: {
  title: string;
  valueColumnLabel?: string;
  sections: SectionEntry[];
  onChange: (nextSections: SectionEntry[]) => void;
  disabled?: boolean;
  onEngage?: () => void;
  helpText?: string;
  headerContent?: ReactNode;
  invalidKeys?: string[];
  tutorialAnchorId?: string;
  valueColumnTutorialAnchorId?: string;
  dataFocusFieldPrefix?: string;
  dataFocusFallbackOrderBase?: number;
}) {
  const rows = useMemo(
    () =>
      buildChartReviewSectionRows(props.sections, {
        invalidKeys: props.invalidKeys,
      }),
    [props.invalidKeys, props.sections],
  );
  const rowOrderByKey = useMemo(
    () => new Map(rows.map((row, index) => [row.key, index])),
    [rows],
  );

  const toggleExplicitBlank = (sectionKey: string) => {
    props.onEngage?.();
    const nextSections = props.sections.map((candidate) => {
      if (candidate.key !== sectionKey) {
        return candidate;
      }
      if (candidate.entry.explicit_blank) {
        return {
          ...candidate,
          entry: {
            ...candidate.entry,
            explicit_blank: false,
            value:
              candidate.entry.cached_value &&
              candidate.entry.cached_value.trim()
                ? candidate.entry.cached_value
                : "",
          },
        };
      }
      const cachedValue =
        candidate.entry.value.trim() &&
        candidate.entry.value.trim() !== "Intentionally Blank"
          ? candidate.entry.value
          : (candidate.entry.cached_value ?? "");
      return {
        ...candidate,
        entry: {
          ...candidate.entry,
          explicit_blank: true,
          cached_value: cachedValue,
          value: "Intentionally Blank",
        },
      };
    });
    props.onChange(nextSections);
  };

  const renderBlankToggle = (section: SectionEntry, isInvalid: boolean) => {
    const rowOrder = rowOrderByKey.get(section.key) ?? 0;
    return (
      <SectionEditorBlankToggle
        dataFocusFieldId={
          props.dataFocusFieldPrefix
            ? `${props.dataFocusFieldPrefix}.${section.key}.blank`
            : undefined
        }
        dataFocusFallbackOrder={
          (props.dataFocusFallbackOrderBase ?? 0) + rowOrder * 2 + 1
        }
        explicitBlank={section.entry.explicit_blank}
        invalid={isInvalid}
        sectionKey={section.key}
        onToggle={toggleExplicitBlank}
      />
    );
  };

  const columns = useMemo<ChartReviewTableColumn<SectionEntry>[]>(() => {
    const nextColumns: ChartReviewTableColumn<SectionEntry>[] = [
      {
        key: "value",
        header: props.valueColumnLabel ?? props.title,
        kind: "text",
        width: CHART_REVIEW_EDITOR_COLUMN_WIDTH,
        grow: 1,
        mobileLabel: null,
        renderDesktopCell: (row) => {
          const section = row.data;
          if (props.disabled) {
            return (
              <div
                className={`section-entry readonly ${section.entry.explicit_blank ? "blank-marked" : ""}`}
              >
                {section.entry.explicit_blank
                  ? "Intentionally Blank"
                  : section.entry.value.trim().length
                    ? section.entry.value
                    : "No content recorded."}
              </div>
            );
          }
          return (
            <SectionEditorTextarea
              dataFocusFieldId={
                props.dataFocusFieldPrefix
                  ? `${props.dataFocusFieldPrefix}.${section.key}.value`
                  : undefined
              }
              dataFocusFallbackOrder={
                (props.dataFocusFallbackOrderBase ?? 0) +
                (rowOrderByKey.get(section.key) ?? 0) * 2
              }
              disabled={props.disabled || section.entry.explicit_blank}
              explicitBlank={section.entry.explicit_blank}
              invalid={Boolean(row.invalid)}
              sectionKey={section.key}
              value={section.entry.value}
              onFocus={props.onEngage}
              onChange={(nextValue) => {
                const nextSections = props.sections.map((candidate) =>
                  candidate.key === section.key
                    ? {
                        ...candidate,
                        entry: {
                          ...candidate.entry,
                          value: nextValue,
                          cached_value: nextValue,
                          explicit_blank:
                            nextValue.trim().length > 0
                              ? false
                              : candidate.entry.explicit_blank,
                        },
                      }
                    : candidate,
                );
                props.onChange(nextSections);
              }}
            />
          );
        },
      },
    ];

    if (!props.disabled) {
      nextColumns.push({
        key: "blank",
        header: "Blank",
        kind: "action",
        width: CHART_REVIEW_BLANK_ACTION_COLUMN_WIDTH,
        resizeLabel: "Blank",
        mobileLabel: null,
        mobilePlacement: "header",
        cellClassName: (row) => (row.invalid ? "field-invalid" : undefined),
        renderDesktopCell: (row) => (
          <div data-testid={`section-editor-blank-cell-${row.key}`}>
            {renderBlankToggle(row.data, Boolean(row.invalid))}
          </div>
        ),
        renderMobileCell: (row) =>
          renderBlankToggle(row.data, Boolean(row.invalid)),
      });
    }

    return nextColumns;
  }, [
    props.disabled,
    props.onChange,
    props.onEngage,
    props.sections,
    props.title,
    props.valueColumnLabel,
    props.dataFocusFallbackOrderBase,
    props.dataFocusFieldPrefix,
    rowOrderByKey,
  ]);

  return (
    <div className="field-stack" data-tutorial-anchor={props.tutorialAnchorId}>
      <h3 className="inline-help">
        <span>{props.title}</span>
        {props.helpText ? <HelpTip text={props.helpText} /> : null}
      </h3>
      {props.headerContent}
      <ResponsiveChartReviewTable
        ariaLabel={props.title}
        className="section-editor-table"
        rows={rows}
        columns={columns}
        testId={
          props.disabled
            ? "section-editor-readonly"
            : "section-editor-editable"
        }
        columnHighlightAnchorId={props.valueColumnTutorialAnchorId}
        columnHighlightColumnKey="value"
      />
    </div>
  );
}

function SectionEditorTextarea(props: {
  dataFocusFallbackOrder: number;
  dataFocusFieldId?: string;
  disabled?: boolean;
  explicitBlank: boolean;
  invalid: boolean;
  onChange: (nextValue: string) => void;
  onFocus?: () => void;
  sectionKey: string;
  value: string;
}) {
  const ref = useRef<HTMLTextAreaElement | null>(null);
  const dataFocus = useOptionalWorkflowDataFocusField({
    enabled: Boolean(props.dataFocusFieldId) && !props.disabled,
    elementRef: ref,
    fallbackOrder: props.dataFocusFallbackOrder,
    fieldId: props.dataFocusFieldId ?? "section.value",
  });

  return (
    <textarea
      ref={ref}
      className={`section-entry ${
        props.explicitBlank ? "blank-marked" : ""
      } ${props.invalid ? "field-invalid" : ""}`.trim()}
      aria-invalid={props.invalid}
      data-invalid={props.invalid ? "true" : undefined}
      data-chart-review-focus-key={
        props.dataFocusFieldId ?? `sections.${props.sectionKey}.value`
      }
      data-testid={`section-editor-textarea-${props.sectionKey}`}
      rows={2}
      value={props.value}
      placeholder={
        props.explicitBlank ? "Intentionally Blank" : "Enter section content"
      }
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

function SectionEditorBlankToggle(props: {
  dataFocusFallbackOrder: number;
  dataFocusFieldId?: string;
  explicitBlank: boolean;
  invalid: boolean;
  onToggle: (sectionKey: string) => void;
  sectionKey: string;
}) {
  const ref = useRef<HTMLButtonElement | null>(null);
  const dataFocus = useOptionalWorkflowDataFocusField({
    enabled: Boolean(props.dataFocusFieldId),
    elementRef: ref,
    fallbackOrder: props.dataFocusFallbackOrder,
    fieldId: props.dataFocusFieldId ?? "section.blank",
  });

  return (
    <button
      ref={ref}
      type="button"
      className={`compact-toggle compact-toggle-blank ${
        props.explicitBlank ? "active" : ""
      } ${props.invalid ? "field-invalid" : ""}`.trim()}
      aria-invalid={props.invalid}
      data-invalid={props.invalid ? "true" : undefined}
      data-chart-review-focus-key={
        props.dataFocusFieldId ?? `sections.${props.sectionKey}.blank`
      }
      data-testid={`section-editor-blank-toggle-${props.sectionKey}`}
      aria-pressed={props.explicitBlank}
      onFocus={dataFocus.focusProps.onFocus}
      onKeyDown={dataFocus.focusProps.onKeyDown}
      onClick={() => {
        dataFocus.markEdited();
        props.onToggle(props.sectionKey);
      }}
    >
      {props.explicitBlank ? "Restore" : "Blank"}
    </button>
  );
}
