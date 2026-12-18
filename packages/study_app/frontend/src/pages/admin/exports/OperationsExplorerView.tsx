import { useMemo, useRef, useState, type CSSProperties } from "react";

import { useElementHeight } from "../../../hooks/useElementHeight";
import { buildAdminReturnHref } from "../adminPageHelpers";
import { AdminCasesWorkspaceFrame } from "../components/AdminCasesWorkspaceFrame";
import { OperationsExplorerTable } from "./OperationsExplorerTable";
import { OperationsInspectorPanel } from "./OperationsInspectorPanel";
import { humanizeOperationsJobType } from "./operationsDisplay";
import type { AdminOperationsExplorerState } from "./useAdminOperationsExplorerState";
import { useAdminOperationsExplorerFocus } from "./useAdminOperationsExplorerFocus";

export function OperationsExplorerView(props: {
  displayTimeZone: string;
  state: AdminOperationsExplorerState;
  studyTimezone: string;
}) {
  const selectedRow = props.state.selectedRow;
  const toolbar = useElementHeight<HTMLDivElement>();
  const [highlightedRowKey, setHighlightedRowKey] = useState<string | null>(null);
  const rowRefs = useRef<Record<string, HTMLElement | null>>({});
  const focusRowKey = props.state.search.focus_row ?? null;

  useAdminOperationsExplorerFocus({
    focusRowKey,
    rowRefs,
    setHighlightedRowKey,
  });

  const inspectorBreadcrumbs = useMemo(
    () =>
      props.state.selectedRow
        ? [
            {
              label: "Operations",
              href: buildAdminReturnHref("/admin/exports", {
                ...props.state.search,
                focus_row: undefined,
              }),
            },
            {
              label: humanizeOperationsJobType(props.state.selectedRow),
            },
          ]
        : [],
    [props.state.search, props.state.selectedRow],
  );

  return (
    <AdminCasesWorkspaceFrame
      hasInspector={Boolean(props.state.selectedRow)}
      inspector={
        selectedRow ? (
          <OperationsInspectorPanel
            breadcrumbs={inspectorBreadcrumbs}
            displayTimeZone={props.displayTimeZone}
            row={selectedRow}
            studyTimezone={props.studyTimezone}
            onClose={() => props.state.toggleFocusedRow(selectedRow)}
          />
        ) : null
      }
    >
      <div
        className="page-card page-card-fill compact-panel field-stack admin-table-card-with-toolbar admin-operations-table-card"
        style={{ "--admin-table-toolbar-height": `${toolbar.height}px` } as CSSProperties}
      >
        <div className="table-scroll">
          <OperationsExplorerTable
            activeFilterEntries={props.state.activeFilterEntries}
            feed={props.state.feed}
            hasActiveFilters={props.state.hasActiveFilters}
            highlightedRowKey={highlightedRowKey}
            onApplyFilter={props.state.applyFilter}
            onClearAllFilters={props.state.clearAllFilters}
            onNavigatePage={props.state.navigatePage}
            onToggleFocusedRow={props.state.toggleFocusedRow}
            rowRefs={rowRefs}
            search={props.state.search}
            selectedRowKey={selectedRow?.row_key ?? null}
            toolbarRef={toolbar.ref}
          />
        </div>
      </div>
    </AdminCasesWorkspaceFrame>
  );
}
