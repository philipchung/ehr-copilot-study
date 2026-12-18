import { type ReactNode, type Ref } from "react";

import { FilterIcon, XCircleIcon } from "../../../components/Icons";
import { HeaderFilterMenu } from "../../../components/tables/HeaderFilterMenu";
import { AdminCasesSearch } from "../workspace";

export type AdminWorkspaceFilterEntry = {
  key: string;
  display: string;
  clear: Partial<AdminCasesSearch>;
};

export function AdminCasesWorkspaceToolbar(props: {
  toolbarRef?: Ref<HTMLDivElement>;
  className?: string;
  view?: NonNullable<AdminCasesSearch["view"]>;
  selectedBlockLabel: string;
  selectedBlockRange: string;
  selectedBlockStatusLabel: string;
  blockHelp: string;
  blockHelpLabel: string;
  blockButtonAriaLabel: string;
  blockButtonTestId?: string;
  hideBlockButton?: boolean;
  hideViewSelect?: boolean;
  summaryChips?: Array<{ key: string; label: string; value: ReactNode }>;
  activeFilterEntries: AdminWorkspaceFilterEntry[];
  onSelectView?: (view: NonNullable<AdminCasesSearch["view"]>) => void;
  onOpenBlockPicker: () => void;
  onApplyFilterClear: (clear: Partial<AdminCasesSearch>) => void;
  clearActions: Array<{ key: string; label: string; disabled: boolean; onClick: () => void }>;
  trailingContent?: ReactNode;
  extraControls?: ReactNode;
}) {
  const hasActiveFilters = props.activeFilterEntries.length > 0;

  return (
    <div
      ref={props.toolbarRef}
      className={`admin-table-toolbar cases-table-toolbar ${props.className ?? ""}`.trim()}
    >
      <div className="admin-table-toolbar-primary">
        {!props.hideViewSelect && props.view && props.onSelectView ? (
          <div className="assignment-inline-select table-toolbar-view-select">
            <select
              aria-label="Workspace view"
              value={props.view}
              onChange={(event) =>
                props.onSelectView?.(
                  event.target.value as NonNullable<AdminCasesSearch["view"]>,
                )
              }
            >
              <option value="cases">Case View</option>
              <option value="matrix">Matrix</option>
              <option value="rater">Rater View</option>
              <option value="task">Task View</option>
            </select>
          </div>
        ) : null}
        {!props.hideBlockButton ? (
          <button
            type="button"
            className="ghost-button table-summary-chip table-summary-chip-button table-block-chip"
            aria-label={props.blockButtonAriaLabel}
            data-testid={props.blockButtonTestId}
            title={`${props.selectedBlockLabel} • ${props.selectedBlockRange} • ${props.selectedBlockStatusLabel}`}
            onClick={props.onOpenBlockPicker}
          >
            <span className="panel-context-label">Block</span>
            <strong>{`${props.selectedBlockLabel} · ${props.selectedBlockStatusLabel}`}</strong>
          </button>
        ) : null}
        {(props.summaryChips ?? []).map((chip) => (
          <div key={chip.key} className="table-summary-chip">
            <span className="panel-context-label">{chip.label}</span>
            <strong>{chip.value}</strong>
          </div>
        ))}
        <HeaderFilterMenu
          label="Applied Filters"
          active={hasActiveFilters}
          align="end"
          hideChevron
          triggerAriaLabel="Applied Filters"
          triggerTitle="Applied Filters"
          triggerClassName="table-toolbar-filter-button"
          triggerContent={
            <>
              <FilterIcon className="table-toolbar-filter-icon" />
              {props.activeFilterEntries.length ? (
                <span className="table-toolbar-filter-count">
                  {props.activeFilterEntries.length}
                </span>
              ) : null}
              <span className="sr-only">Applied Filters</span>
            </>
          }
        >
          <div className="field-stack">
            <div className="table-filter-popover-header-row">
              <strong>Applied Filters</strong>
              <span className="panel-context-label">
                {props.activeFilterEntries.length
                  ? `${props.activeFilterEntries.length} active`
                  : "No active filters"}
              </span>
            </div>
            {props.activeFilterEntries.length ? (
              <div className="applied-filters-list">
                {props.activeFilterEntries.map((filter) => (
                  <div key={filter.key} className="applied-filter-row">
                    <span className="applied-filter-label">{filter.display}</span>
                    <button
                      type="button"
                      className="danger-icon-button"
                      aria-label={`Remove ${filter.display}`}
                      title={`Remove ${filter.display}`}
                      onClick={() => props.onApplyFilterClear(filter.clear)}
                    >
                      <XCircleIcon />
                    </button>
                  </div>
                ))}
              </div>
            ) : (
              <span className="panel-context-label applied-filters-empty">
                No filters are applied to this table.
              </span>
            )}
            <div className="applied-filters-separator" aria-hidden="true" />
            <div className="field-stack applied-filters-actions">
              {props.clearActions.map((action) => (
                <button
                  key={action.key}
                  type="button"
                  className="ghost-button"
                  disabled={action.disabled}
                  onClick={action.onClick}
                >
                  {action.label}
                </button>
              ))}
            </div>
          </div>
        </HeaderFilterMenu>
        {props.extraControls}
      </div>
      {props.trailingContent ? (
        <div className="admin-table-toolbar-trailing">{props.trailingContent}</div>
      ) : null}
    </div>
  );
}
