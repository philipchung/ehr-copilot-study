import { useCallback, useMemo } from "react";

import { useNavigate, useSearch } from "@tanstack/react-router";

import {
  type AdminUsersSearch,
  sanitizeAdminUsersSearch,
} from "../workspace";
import { type UserSummary } from "../../../api/admin";
import {
  activeFilterLabel,
  compareUserSummary,
  requirePersistedUserEmail,
  roleFilterLabel,
  type UsersActiveFilterEntry,
} from "./shared";

type UseAdminUsersFiltersArgs = {
  users: UserSummary[];
};

export function useAdminUsersFilters({ users }: UseAdminUsersFiltersArgs) {
  const navigate = useNavigate();
  const search = useSearch({ from: "/admin/users" });

  const navigateToUsers = useCallback(
    (next: AdminUsersSearch | ((current: AdminUsersSearch) => AdminUsersSearch), replace = false) =>
      navigate({
        to: "/admin/users",
        search: (current) =>
          sanitizeAdminUsersSearch(
            typeof next === "function" ? next(sanitizeAdminUsersSearch(current)) : next,
          ),
        replace,
      }),
    [navigate],
  );

  const applyUserFilter = useCallback(
    (next: Partial<AdminUsersSearch>) =>
      void navigateToUsers(
        (current) => ({
          ...current,
          ...next,
        }),
        true,
      ),
    [navigateToUsers],
  );

  const clearAllFilters = useCallback(
    () =>
      void navigateToUsers(
        {
          search: undefined,
          role: undefined,
          active: undefined,
        },
        true,
      ),
    [navigateToUsers],
  );

  const filteredUsers = useMemo(
    () =>
      [...users]
        .filter((user) => {
          const normalizedSearch = (search.search ?? "").trim().toLowerCase();
          if (normalizedSearch) {
            const haystack = [user.username, requirePersistedUserEmail(user), user.display_name]
              .join(" ")
              .toLowerCase();
            if (!haystack.includes(normalizedSearch)) {
              return false;
            }
          }
          if (search.role && search.role !== "all" && !user.roles.includes(search.role)) {
            return false;
          }
          if (
            search.active &&
            search.active !== "all" &&
            String(user.is_active) !== String(search.active === "active")
          ) {
            return false;
          }
          return true;
        })
        .sort(compareUserSummary),
    [search.active, search.role, search.search, users],
  );

  const activeFilterEntries = useMemo<UsersActiveFilterEntry[]>(() => {
    const entries: UsersActiveFilterEntry[] = [];
    if (search.search) {
      entries.push({
        key: "search",
        display: `Search: ${search.search}`,
        clear: { search: undefined },
      });
    }
    if (search.role && search.role !== "all") {
      entries.push({
        key: "role",
        display: `Role: ${roleFilterLabel(search.role)}`,
        clear: { role: undefined },
      });
    }
    if (search.active && search.active !== "all") {
      entries.push({
        key: "active",
        display: `State: ${activeFilterLabel(search.active)}`,
        clear: { active: undefined },
      });
    }
    return entries;
  }, [search.active, search.role, search.search]);

  const clearFocusedUser = useCallback(
    () =>
      void navigateToUsers((current) => ({
        ...current,
        focus_user_id: undefined,
      })),
    [navigateToUsers],
  );

  const toggleFocusedUser = useCallback(
    (userId: string) =>
      void navigateToUsers((current) => ({
        ...current,
        focus_user_id: current.focus_user_id === userId ? undefined : userId,
      })),
    [navigateToUsers],
  );

  return {
    search,
    filteredUsers,
    activeFilterEntries,
    navigateToUsers,
    applyUserFilter,
    clearAllFilters,
    clearFocusedUser,
    toggleFocusedUser,
  };
}
