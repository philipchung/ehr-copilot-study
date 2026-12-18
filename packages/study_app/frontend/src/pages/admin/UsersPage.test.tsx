import type { ReactNode } from "react";

import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createTestQueryClient } from "../../test/queryClient";
import { UsersPage } from "./UsersPage";

const listUsersMock = vi.fn();
const useProtectedPageMock = vi.fn();
const useAdminUsersFiltersMock = vi.fn();

vi.mock("../../api/admin", async () => {
  const actual = await vi.importActual<typeof import("../../api/admin")>("../../api/admin");
  return {
    ...actual,
    listUsers: (...args: unknown[]) => listUsersMock(...args),
  };
});

vi.mock("../../hooks/useProtectedPage", () => ({
  useProtectedPage: () => useProtectedPageMock(),
}));

vi.mock("../../components/common/PageScaffold", () => ({
  ErrorState: (props: { message: string }) => <div>{props.message}</div>,
  LoadingState: (props: { label?: string }) => <div>Loading {props.label ?? "..."}</div>,
  PageLayout: (props: { children?: ReactNode }) => <>{props.children}</>,
}));

vi.mock("../../hooks/useElementHeight", () => ({
  useElementHeight: () => ({ height: 0, ref: vi.fn() }),
}));

vi.mock("./users/useAdminUsersFilters", () => ({
  useAdminUsersFilters: () => useAdminUsersFiltersMock(),
}));

vi.mock("./users/AdminUserCreateModal", () => ({
  AdminUserCreateModal: () => null,
}));

vi.mock("./users/AdminUsersTable", () => ({
  AdminUsersTable: () => null,
}));

vi.mock("./users/AdminUsersToolbar", () => ({
  AdminUsersToolbar: () => null,
}));

vi.mock("./users/AdminUserInspectorPanel", () => ({
  AdminUserInspectorPanel: (props: { breadcrumbs?: Array<{ label: string }> }) => (
    <div data-testid="user-inspector">{props.breadcrumbs?.map((crumb) => crumb.label).join(" / ")}</div>
  ),
}));

function createQueryClient() {
  return createTestQueryClient();
}

describe("UsersPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useAdminUsersFiltersMock.mockReturnValue({
      activeFilterEntries: [],
      applyUserFilter: vi.fn(),
      clearAllFilters: vi.fn(),
      filteredUsers: [],
      clearFocusedUser: vi.fn(),
      toggleFocusedUser: vi.fn(),
      search: {},
    });
    useProtectedPageMock.mockReturnValue({
      data: { id: "admin-1", roles: ["admin"] },
      hasRequiredRole: true,
      isAuthenticated: true,
      isError: false,
      isForbidden: false,
      isLoading: false,
      refetch: vi.fn(),
    });
  });

  it("does not start the users query while a forbidden redirect is in progress", () => {
    useProtectedPageMock.mockReturnValue({
      data: { id: "rater-1", roles: ["rater"] },
      hasRequiredRole: false,
      isAuthenticated: true,
      isError: false,
      isForbidden: true,
      isLoading: false,
      refetch: vi.fn(),
    });

    render(
      <QueryClientProvider client={createQueryClient()}>
        <UsersPage />
      </QueryClientProvider>,
    );

    expect(listUsersMock).not.toHaveBeenCalled();
  });

  it("passes users inspector breadcrumbs when a user is focused", async () => {
    listUsersMock.mockResolvedValue([
      {
        active_secondary_review_pool: true,
        display_name: "Demo Inspector",
        email: "inspector@example.test",
        force_password_reset: false,
        id: "user-1",
        is_active: true,
        roles: ["admin"],
        display_timezone: null,
        study_clock_active: false,
        study_clock_available: false,
        study_timezone: "America/Los_Angeles",
        username: "inspector",
        weekly_rater_status_email_enabled: false,
      },
    ]);
    useAdminUsersFiltersMock.mockReturnValue({
      activeFilterEntries: [],
      applyUserFilter: vi.fn(),
      clearAllFilters: vi.fn(),
      filteredUsers: [
        {
          active_secondary_review_pool: true,
          display_name: "Demo Inspector",
          email: "inspector@example.test",
          force_password_reset: false,
          id: "user-1",
          is_active: true,
          roles: ["admin"],
          display_timezone: null,
          study_clock_active: false,
          study_clock_available: false,
          study_timezone: "America/Los_Angeles",
          username: "inspector",
          weekly_rater_status_email_enabled: false,
        },
      ],
      clearFocusedUser: vi.fn(),
      toggleFocusedUser: vi.fn(),
      search: { focus_user_id: "user-1", role: "admin" },
    });

    render(
      <QueryClientProvider client={createQueryClient()}>
        <UsersPage />
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("user-inspector")).toHaveTextContent("Users / inspector");
    });
  });
});
