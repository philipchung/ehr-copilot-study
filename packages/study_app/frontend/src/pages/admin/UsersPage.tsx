import { useCallback, useMemo, useRef, useState, type CSSProperties } from "react";

import { useQuery, useQueryClient } from "@tanstack/react-query";

import { queryKeys } from "../../api/queryKeys";
import { listUsers } from "../../api/admin";
import {
  ErrorState,
  LoadingState,
  PageLayout,
} from "../../components/common/PageScaffold";
import { SessionVerificationErrorState } from "../../components/common/SessionVerificationErrorState";
import { useElementHeight } from "../../hooks/useElementHeight";
import { useProtectedPage } from "../../hooks/useProtectedPage";
import { adminPageMetadata } from "../../pageMetadata";
import { retryQueries } from "../../retryQueries";
import { buildAdminReturnHref } from "./workspace";
import { AdminCasesWorkspaceFrame } from "./components/AdminCasesWorkspaceFrame";
import { AdminUserCreateModal } from "./users/AdminUserCreateModal";
import { AdminUserInspectorPanel } from "./users/AdminUserInspectorPanel";
import { AdminUsersTable } from "./users/AdminUsersTable";
import { AdminUsersToolbar } from "./users/AdminUsersToolbar";
import { upsertUserSummary } from "./users/shared";
import { useAdminUsersFilters } from "./users/useAdminUsersFilters";
import { useAdminUsersExplorerFocus } from "./users/useAdminUsersExplorerFocus";

export function UsersPage() {
  const page = adminPageMetadata("Users");
  const auth = useProtectedPage({ requiredRole: "admin" });
  const queryClient = useQueryClient();
  const [isAddUserModalOpen, setIsAddUserModalOpen] = useState(false);
  const [showCreatePassword, setShowCreatePassword] = useState(false);
  const [highlightedUserId, setHighlightedUserId] = useState<string | null>(null);
  const [locallyFocusedUserId, setLocallyFocusedUserId] = useState<string | null>(null);
  const toolbar = useElementHeight<HTMLDivElement>();

  const usersQueryEnabled = auth.isAuthenticated && auth.hasRequiredRole;
  const usersQueryOptions = useMemo(
    () => ({
      queryKey: queryKeys.users.all(),
      queryFn: listUsers,
      enabled: usersQueryEnabled,
      refetchOnWindowFocus: false,
      staleTime: 60_000,
    }),
    [usersQueryEnabled],
  );
  const usersQuery = useQuery(usersQueryOptions);
  const users = usersQuery.data ?? [];
  const filters = useAdminUsersFilters({ users });
  const rowRefs = useRef<Record<string, HTMLElement | null>>({});
  const focusedUserId = filters.search.focus_user_id ?? locallyFocusedUserId ?? undefined;
  const selectedUser = users.find((user) => user.id === focusedUserId) ?? null;
  const inspectorBreadcrumbs = useMemo(
    () =>
      selectedUser
        ? [
            {
              label: "Users",
              href: buildAdminReturnHref("/admin/users", {
                ...filters.search,
                focus_user_id: undefined,
              }),
            },
            { label: selectedUser.username },
          ]
        : [],
    [filters.search, selectedUser],
  );
  useAdminUsersExplorerFocus({
    focusUserId: filters.search.focus_user_id ?? undefined,
    users: filters.filteredUsers,
    rowRefs,
    setHighlightedUserId,
  });

  const upsertUser = useCallback((user: Awaited<ReturnType<typeof listUsers>>[number]) => {
    queryClient.setQueryData(queryKeys.users.all(), (current: typeof usersQuery.data) =>
      upsertUserSummary(current, user),
    );
  }, [queryClient]);

  const closeFocusedUser = useCallback(() => {
    setLocallyFocusedUserId(null);
    if (filters.search.focus_user_id) {
      filters.clearFocusedUser();
    }
  }, [filters.clearFocusedUser, filters.search.focus_user_id]);

  const toggleFocusedUser = useCallback(
    (userId: string) => {
      if (focusedUserId === userId) {
        closeFocusedUser();
        return;
      }
      setLocallyFocusedUserId(userId);
    },
    [closeFocusedUser, focusedUserId],
  );

  if (auth.isLoading || usersQuery.isLoading) {
    return <LoadingState label="users" />;
  }
  if (auth.isError) {
    return <SessionVerificationErrorState onRetry={auth.refetch} />;
  }
  if (!auth.isAuthenticated || auth.isForbidden) {
    return null;
  }
  if (usersQuery.isError && !usersQuery.data) {
    return (
      <ErrorState
        message="Unable to load users."
        onRetry={async () => {
          await retryQueries(usersQuery);
        }}
      />
    );
  }

  const closeAddUserModal = () => {
    setIsAddUserModalOpen(false);
    setShowCreatePassword(false);
  };

  const openAddUserModal = () => {
    setShowCreatePassword(false);
    setIsAddUserModalOpen(true);
  };

  return (
    <PageLayout
      title={page.title}
      description={undefined}
      titleHelp={page.description}
      breadcrumbs={page.breadcrumbs}
      wide
      boundedScroll
    >
      <AdminCasesWorkspaceFrame
        hasInspector={Boolean(selectedUser)}
        inspector={
          selectedUser ? (
            <AdminUserInspectorPanel
              key={selectedUser.id}
              user={selectedUser}
              breadcrumbs={inspectorBreadcrumbs}
              onUserSaved={upsertUser}
              onClose={closeFocusedUser}
            />
          ) : null
        }
      >
        <div
          className="page-card page-card-fill compact-panel field-stack assignment-detail-card admin-table-card-with-toolbar admin-users-table-card"
          style={{ "--admin-table-toolbar-height": `${toolbar.height}px` } as CSSProperties}
        >
          <div className="table-scroll admin-users-table-scroll">
            <AdminUsersToolbar
              toolbarRef={toolbar.ref}
              search={filters.search}
              totalUsers={users.length}
              filteredCount={filters.filteredUsers.length}
              activeFilterEntries={filters.activeFilterEntries}
              onApplyFilter={filters.applyUserFilter}
              onClearAllFilters={filters.clearAllFilters}
              onOpenAddUserModal={openAddUserModal}
            />
            <AdminUsersTable
              users={filters.filteredUsers}
              search={filters.search}
              onApplyFilter={filters.applyUserFilter}
              selectedUserId={focusedUserId}
              highlightedUserId={highlightedUserId}
              rowRefs={rowRefs}
              onToggleFocusedUser={toggleFocusedUser}
            />
          </div>
        </div>
      </AdminCasesWorkspaceFrame>
      <AdminUserCreateModal
        isOpen={isAddUserModalOpen}
        users={users}
        showPassword={showCreatePassword}
        onClose={closeAddUserModal}
        onShowPasswordChange={setShowCreatePassword}
        onUserCreated={upsertUser}
      />
    </PageLayout>
  );
}
