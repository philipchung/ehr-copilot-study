import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { UserSummary } from "../../../api/admin";
import { useAdminUsersFilters } from "./useAdminUsersFilters";

const navigateMock = vi.fn();
let currentSearch: Record<string, unknown> = {};

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigateMock,
  useSearch: () => currentSearch,
}));

function buildUser(overrides: Partial<UserSummary>): UserSummary {
  return {
    active_secondary_review_pool: true,
    display_name: "User",
    email: "user@example.test",
    force_password_reset: false,
    id: "user-1",
    is_active: true,
    roles: ["rater"],
    session_expires_at: null,
    display_timezone: null,
    study_clock_active: false,
    study_clock_available: false,
    study_clock_effective_now_utc: null,
    study_clock_real_now_utc: null,
    study_timezone: "America/Los_Angeles",
    username: "user-1",
    weekly_rater_status_email_enabled: false,
    ...overrides,
  };
}

describe("useAdminUsersFilters", () => {
  beforeEach(() => {
    currentSearch = {};
    navigateMock.mockReset();
  });

  it("returns filtered users in canonical sorted order", () => {
    const users = [
      buildUser({ id: "user-3", display_name: " zebra", username: "zebra" }),
      buildUser({ id: "user-2", display_name: "Alpha", username: "beta" }),
      buildUser({ id: "user-1", display_name: "alpha ", username: "alpha" }),
    ];

    const { result } = renderHook(() => useAdminUsersFilters({ users }));

    expect(result.current.filteredUsers.map((user) => user.id)).toEqual([
      "user-1",
      "user-2",
      "user-3",
    ]);
  });

  it("keeps canonical ordering after applying search filters", () => {
    currentSearch = { search: "alpha" };
    const users = [
      buildUser({ id: "user-2", display_name: "Alpha", username: "bravo" }),
      buildUser({ id: "user-1", display_name: " alpha ", username: "alpha" }),
      buildUser({ id: "user-3", display_name: "Zebra", username: "zebra" }),
    ];

    const { result } = renderHook(() => useAdminUsersFilters({ users }));

    expect(result.current.filteredUsers.map((user) => user.id)).toEqual([
      "user-1",
      "user-2",
    ]);
  });
});
