import { ResizableDataTable } from "../../../components/tables/ResizableDataTable";

export function CorrectionPlanDiff(props: { currentPlanText: string; proposedPlanText: string }) {
  const currentLines = props.currentPlanText.split("\n");
  const proposedLines = props.proposedPlanText.split("\n");
  const maxLines = Math.max(currentLines.length, proposedLines.length, 1);

  return (
    <div className="page-card field-stack">
      <h3>Plan Diff Preview</h3>
      <div className="table-scroll">
        <ResizableDataTable
          className="summary-table admin-review-table diff-table"
          initialWidths={[8, 46, 46]}
          columns={[
            { key: "line", label: "Line" },
            { key: "current", label: "Current completed plan" },
            { key: "proposed", label: "Proposed correction" },
          ]}
        >
          {Array.from({ length: maxLines }, (_value, index) => {
            const currentLine = currentLines[index] ?? "";
            const proposedLine = proposedLines[index] ?? "";
            const changed = currentLine !== proposedLine;
            return (
              <tr key={`plan-diff-${index}`} className={changed ? "diff-row-changed" : ""}>
                <td>{index + 1}</td>
                <td>
                  <pre>{currentLine || " "}</pre>
                </td>
                <td>
                  <pre>{proposedLine || " "}</pre>
                </td>
              </tr>
            );
          })}
        </ResizableDataTable>
      </div>
    </div>
  );
}
