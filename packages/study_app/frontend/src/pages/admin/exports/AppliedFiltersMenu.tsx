import { FilterIcon, XCircleIcon } from "../../../components/Icons";
import { HeaderFilterMenu } from "../../../components/tables/HeaderFilterMenu";
import type { AdminOperationsSearch } from "../workspace";

export type ActiveFilterEntry = {
  key: string;
  display: string;
  clear: Partial<AdminOperationsSearch>;
};

export function AppliedFiltersMenu(props: {
  active: boolean;
  entries: ActiveFilterEntry[];
  onClearAll: () => void;
  onClearFilter: (next: Partial<AdminOperationsSearch>) => void;
}) {
  return (
    <HeaderFilterMenu
      label="Applied Filters"
      active={props.active}
      align="end"
      hideChevron
      triggerAriaLabel="Applied Filters"
      triggerTitle="Applied Filters"
      triggerClassName="table-toolbar-filter-button"
      triggerContent={
        <>
          <FilterIcon className="table-toolbar-filter-icon" />
          {props.entries.length ? <span className="table-toolbar-filter-count">{props.entries.length}</span> : null}
          <span className="sr-only">Applied Filters</span>
        </>
      }
    >
      <div className="field-stack">
        <div className="table-filter-popover-header-row">
          <strong>Applied Filters</strong>
          <span className="panel-context-label">
            {props.entries.length ? `${props.entries.length} active` : "No active filters"}
          </span>
        </div>
        {props.entries.length ? (
          <div className="applied-filters-list">
            {props.entries.map((filter) => (
              <div key={filter.key} className="applied-filter-row">
                <span className="applied-filter-label">{filter.display}</span>
                <button
                  type="button"
                  className="danger-icon-button"
                  aria-label={`Remove ${filter.display}`}
                  title={`Remove ${filter.display}`}
                  onClick={() => props.onClearFilter(filter.clear)}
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
          <button
            type="button"
            className="ghost-button"
            disabled={!props.active}
            onClick={props.onClearAll}
          >
            Clear All Filters
          </button>
        </div>
      </div>
    </HeaderFilterMenu>
  );
}
