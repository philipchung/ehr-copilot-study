import { type ReactNode } from "react";

import { HelpTip } from "../../../components/HelpTip";
import {
  buildChartReviewSectionRows,
  ResponsiveChartReviewTable,
  type ChartReviewTableColumn,
  CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
  CHART_REVIEW_ROW_HEADER_WIDTH,
  renderSectionEntryText,
} from "./ChartReviewTable";
import { SectionEntry } from "./workflowTypes";

export function ChartReviewComparisonTable(props: {
  title: string;
  manualSections: SectionEntry[];
  chatSections: SectionEntry[];
  helpText?: string;
  headerContent?: ReactNode;
  tutorialAnchorId?: string;
}) {
  const manualByKey = new Map(props.manualSections.map((section) => [section.key, section]));
  const chatByKey = new Map(props.chatSections.map((section) => [section.key, section]));
  const rows = buildChartReviewSectionRows(props.manualSections);
  const columns: ChartReviewTableColumn<SectionEntry>[] = [
    {
      key: "manual",
      header: "Manual Chart Review",
      mobileLabel: "Manual Chart Review",
      kind: "text",
      width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
      renderDesktopCell: (row) => {
        const manual = manualByKey.get(row.key);
        return (
          <div className={`comparison-cell ${manual?.entry.explicit_blank ? "blank-marked" : ""}`}>
            {renderSectionEntryText(manual)}
          </div>
        );
      },
    },
    {
      key: "chat",
      header: "ChatEHR Chart Review",
      mobileLabel: "ChatEHR Chart Review",
      kind: "text",
      width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
      renderDesktopCell: (row) => {
        const chat = chatByKey.get(row.key);
        return (
          <div className={`comparison-cell ${chat?.entry.explicit_blank ? "blank-marked" : ""}`}>
            {renderSectionEntryText(chat)}
          </div>
        );
      },
    },
  ];

  return (
    <div className="field-stack" data-tutorial-anchor={props.tutorialAnchorId}>
      <h3 className="inline-help">
        <span>{props.title}</span>
        {props.helpText ? <HelpTip text={props.helpText} /> : null}
      </h3>
      {props.headerContent}
      <ResponsiveChartReviewTable
        ariaLabel={props.title}
        className="comparison-table"
        rows={rows}
        columns={columns}
        rowHeaderWidth={CHART_REVIEW_ROW_HEADER_WIDTH}
      />
    </div>
  );
}
