import { InlineHelpLabel } from "../../../components/common/PageScaffold";
import { CHART_REVIEW_SECTIONS } from "../../../studyConfig";

export function ChartReviewSectionLabel(props: {
  sectionKey: string;
  fallbackLabel?: string;
  helpText?: string;
  focusKey?: string;
}) {
  const section = CHART_REVIEW_SECTIONS.find((item) => item.key === props.sectionKey);
  const label = section?.label ?? props.fallbackLabel ?? props.sectionKey;
  const helpText = props.helpText ?? section?.tooltip;

  return <span
    className="chart-review-section-label-focus-scope"
    data-chart-review-focus-key={props.focusKey}
  >
    <InlineHelpLabel
      label={label}
      help={helpText}
      helpLabel={`${label} section help`}
    />
  </span>;
}
