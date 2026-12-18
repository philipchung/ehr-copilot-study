import { HeaderFilterMenu } from "../../../components/tables/HeaderFilterMenu";
import { HelpTip } from "../../../components/HelpTip";
import { ResizableDataTable } from "../../../components/tables/ResizableDataTable";
import { type AdminUsersSearch } from "../workspace";
import { type UserSummary } from "../../../api/admin";
import type { MutableRefObject } from "react";
import { requirePersistedUserEmail } from "./shared";

type AdminUsersTableProps = {
  users: UserSummary[];
  search: AdminUsersSearch;
  onApplyFilter: (next: Partial<AdminUsersSearch>) => void;
  onToggleFocusedUser: (userId: string) => void;
  selectedUserId?: string;
  highlightedUserId: string | null;
  rowRefs: MutableRefObject<Record<string, HTMLElement | null>>;
};

export function AdminUsersTable(props: AdminUsersTableProps) {
  const rowClassName = (user: UserSummary) =>
    [
      "admin-user-row",
      props.highlightedUserId === user.id ? "table-row-highlight" : "",
      props.selectedUserId === user.id ? "selected-case-row" : "",
    ]
      .filter(Boolean)
      .join(" ");

  const renderSearchFilterControl = (ariaLabel: string) => (
    <label className="field-stack">
      <span className="panel-context-label">Search by username, email, or display name</span>
      <input
        aria-label={ariaLabel}
        value={props.search.search ?? ""}
        onChange={(event) =>
          props.onApplyFilter({
            search: event.target.value || undefined,
          })
        }
        placeholder="Search username, email, or display name"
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
    <ResizableDataTable
      className="summary-table admin-review-table assignment-detail-table admin-users-table"
      initialWidths={[16, 22, 20, 10, 16, 12]}
      storageKey="study-app:table-widths:admin-users"
      columns={[
        {
          key: "username",
          label: (
            <HeaderFilterMenu label="Username" active={Boolean(props.search.search)}>
              {renderSearchFilterControl("Filter users by username, email, or display name")}
            </HeaderFilterMenu>
          ),
        },
        { key: "email", label: "Email" },
        { key: "display_name", label: "Display Name" },
        {
          key: "active",
          label: (
            <HeaderFilterMenu
              label="Active"
              active={Boolean(props.search.active && props.search.active !== "all")}
            >
              {renderActiveFilterControl("Filter users by active state")}
            </HeaderFilterMenu>
          ),
        },
        {
          key: "roles",
          label: (
            <HeaderFilterMenu
              label="Roles"
              active={Boolean(props.search.role && props.search.role !== "all")}
            >
              {renderRoleFilterControl("Filter users by role")}
            </HeaderFilterMenu>
          ),
        },
        {
          key: "pool",
          label: (
            <span className="inline-help">
              <span>Pool</span>
              <HelpTip
                text="Controls whether this rater can receive new Anes-B/C/D assignments."
                label="Pool help"
              />
            </span>
          ),
        },
      ]}
    >
      {props.users.length ? (
        props.users.map((user) => (
          <tr
            key={user.id}
            data-testid={`user-card-${user.username}`}
            role="row"
            tabIndex={0}
            data-row-id={user.id}
            className={rowClassName(user)}
            ref={(node) => {
              props.rowRefs.current[user.id] = node;
            }}
            onClick={() => props.onToggleFocusedUser(user.id)}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                props.onToggleFocusedUser(user.id);
              }
            }}
          >
            <td className="user-table-username-cell">
              <strong>{user.username}</strong>
            </td>
            <td>{requirePersistedUserEmail(user)}</td>
            <td>{user.display_name}</td>
            <td className="user-table-checkbox-cell">
              {user.is_active ? "Active" : "Inactive"}
            </td>
            <td>{user.roles.join(", ")}</td>
            <td>
              {user.roles.includes("rater")
                ? user.active_secondary_review_pool
                  ? "Included"
                  : "Excluded"
                : "N/A"}
            </td>
          </tr>
        ))
      ) : (
        <tr>
          <td colSpan={6}>
            <span className="panel-context-label">No users match the current filters.</span>
          </td>
        </tr>
      )}
    </ResizableDataTable>
  );
}
