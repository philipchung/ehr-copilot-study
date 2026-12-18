import { FilterIcon, XCircleIcon } from "../../../components/Icons";
import { HeaderFilterMenu } from "../../../components/tables/HeaderFilterMenu";
import { type AdminUsersSearch } from "../workspace";
import {
  activeFilterLabel,
  roleFilterLabel,
  type UsersActiveFilterEntry,
} from "./shared";

type AdminUsersToolbarProps = {
  toolbarRef: (node: HTMLDivElement | null) => void;
  search: AdminUsersSearch;
  totalUsers: number;
  filteredCount: number;
  activeFilterEntries: UsersActiveFilterEntry[];
  onApplyFilter: (next: Partial<AdminUsersSearch>) => void;
  onClearAllFilters: () => void;
  onOpenAddUserModal: () => void;
};

export function AdminUsersToolbar(props: AdminUsersToolbarProps) {
  const renderSearchFilterControl = (ariaLabel: string) => (
    <label className="field-stack">
      <span className="panel-context-label">Search by username or display name</span>
      <input
        aria-label={ariaLabel}
        value={props.search.search ?? ""}
        onChange={(event) =>
          props.onApplyFilter({
            search: event.target.value || undefined,
          })
        }
        placeholder="Search username or display name"
      />
    </label>
  );

  const renderRoleFilterControl = (ariaLabel: string) => (
    <label className="field-stack">
      <span className="panel-context-label">Role</span>
      <select
        aria-label={ariaLabel}
        value={props.search.role ?? "all"}
        onChange={(event) =>
          props.onApplyFilter({
            role:
              event.target.value === "all"
                ? undefined
                : (event.target.value as AdminUsersSearch["role"]),
          })
        }
      >
        <option value="all">All roles</option>
        <option value="admin">Admin</option>
        <option value="rater">Rater</option>
      </select>
    </label>
  );

  const renderActiveFilterControl = (ariaLabel: string) => (
    <label className="field-stack">
      <span className="panel-context-label">Active state</span>
      <select
        aria-label={ariaLabel}
        value={props.search.active ?? "all"}
        onChange={(event) =>
          props.onApplyFilter({
            active:
              event.target.value === "all"
                ? undefined
                : (event.target.value as AdminUsersSearch["active"]),
          })
        }
      >
        <option value="all">All users</option>
        <option value="active">Active</option>
        <option value="inactive">Inactive</option>
      </select>
    </label>
  );

  return (
    <div ref={props.toolbarRef} className="admin-table-toolbar admin-sticky-table-toolbar users-table-toolbar">
      <div className="admin-table-toolbar-primary">
        <div className="table-summary-chip">
          <span className="panel-context-label">Users</span>
          <strong>
            {props.filteredCount === props.totalUsers
              ? `${props.filteredCount}`
              : `${props.filteredCount} of ${props.totalUsers}`}
          </strong>
        </div>
        <HeaderFilterMenu
          label="Search"
          active={Boolean(props.search.search)}
          align="start"
          triggerClassName="users-toolbar-filter-chip"
          triggerContent={
            <>
              <span className="panel-context-label">Search</span>
              <strong>{props.search.search?.trim() || "All users"}</strong>
            </>
          }
        >
          {renderSearchFilterControl("Filter users by username or display name")}
        </HeaderFilterMenu>
        <HeaderFilterMenu
          label="Roles"
          active={Boolean(props.search.role && props.search.role !== "all")}
          align="start"
          triggerClassName="users-toolbar-filter-chip"
          triggerContent={
            <>
              <span className="panel-context-label">Role</span>
              <strong>{roleFilterLabel(props.search.role)}</strong>
            </>
          }
        >
          {renderRoleFilterControl("Filter users by role")}
        </HeaderFilterMenu>
        <HeaderFilterMenu
          label="Active"
          active={Boolean(props.search.active && props.search.active !== "all")}
          align="start"
          triggerClassName="users-toolbar-filter-chip"
          triggerContent={
            <>
              <span className="panel-context-label">State</span>
              <strong>{activeFilterLabel(props.search.active)}</strong>
            </>
          }
        >
          {renderActiveFilterControl("Filter users by active state")}
        </HeaderFilterMenu>
        <HeaderFilterMenu
          label="Applied Filters"
          active={Boolean(props.activeFilterEntries.length)}
          align="end"
          hideChevron
          triggerAriaLabel="Applied Filters"
          triggerTitle="Applied Filters"
          triggerClassName="table-toolbar-filter-button"
          triggerContent={
            <>
              <FilterIcon className="table-toolbar-filter-icon" />
              {props.activeFilterEntries.length ? (
                <span className="table-toolbar-filter-count">{props.activeFilterEntries.length}</span>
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
                      onClick={() => props.onApplyFilter(filter.clear)}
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
                disabled={!props.activeFilterEntries.length}
                onClick={props.onClearAllFilters}
              >
                Clear All Filters
              </button>
            </div>
          </div>
        </HeaderFilterMenu>
      </div>
      <div className="table-actions users-table-toolbar-actions">
        <button
          type="button"
          className="ghost-button"
          data-testid="users-toolbar-add-button"
          onClick={props.onOpenAddUserModal}
        >
          Add User
        </button>
      </div>
    </div>
  );
}
