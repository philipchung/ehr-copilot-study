import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { UserSummary } from "../../../api/admin";
import { AdminUsersTable } from "./AdminUsersTable";

function buildUser(overrides: Partial<UserSummary>): UserSummary {
  const username = overrides.username ?? "user-1";
  const email = overrides.email ?? `${username}@example.test`;
  return {
    active_secondary_review_pool: true,
    display_name: `${username} User`,
    force_password_reset: false,
    id: overrides.id ?? username,
    is_active: true,
    roles: ["rater"],
    session_expires_at: null,
    display_timezone: null,
    study_clock_active: false,
    study_clock_available: false,
    study_clock_effective_now_utc: null,
    study_clock_real_now_utc: null,
    study_timezone: "America/Los_Angeles",
    username,
    email,
    weekly_rater_status_email_enabled: false,
    ...overrides,
  };
}

describe("AdminUsersTable", () => {
  it("renders users as a selectable row list", () => {
    const users = [buildUser({ id: "a", username: "rater-a" }), buildUser({ id: "b", username: "rater-b" })];
    const rowRefs = { current: {} as Record<string, HTMLElement | null> };
    const onToggleFocusedUser = vi.fn();

    render(
      <AdminUsersTable
        users={users}
        search={{}}
        onApplyFilter={vi.fn()}
        onToggleFocusedUser={onToggleFocusedUser}
        highlightedUserId={null}
        rowRefs={rowRefs}
        selectedUserId="b"
      />,
    );

    expect(screen.getByTestId("user-card-rater-a")).toBeInTheDocument();
    expect(screen.getByTestId("user-card-rater-b")).toBeInTheDocument();
    expect(screen.getByTestId("user-card-rater-b")).toHaveClass("selected-case-row");
    expect(screen.queryByTestId("set-user-temporary-password-rater-a")).not.toBeInTheDocument();
    expect(screen.queryByTestId("send-user-reset-link-rater-a")).not.toBeInTheDocument();
    expect(screen.queryByTestId("save-user-rater-a")).not.toBeInTheDocument();
  });

  it("keeps the Pool header concise and exposes the description through help", () => {
    const users = [buildUser({ id: "a", username: "rater-a" })];
    const rowRefs = { current: {} as Record<string, HTMLElement | null> };

    render(
      <AdminUsersTable
        users={users}
        search={{}}
        onApplyFilter={vi.fn()}
        onToggleFocusedUser={vi.fn()}
        highlightedUserId={null}
        rowRefs={rowRefs}
      />,
    );

    expect(screen.getByRole("columnheader", { name: /Pool/ })).toBeInTheDocument();
    expect(screen.getByLabelText("Pool help")).toBeInTheDocument();
    expect(
      screen.queryByText("Controls whether this rater can receive new Anes-B/C/D assignments."),
    ).not.toBeInTheDocument();
  });

  it("notifies parent when a row is selected", () => {
    const users = [buildUser({ id: "a", username: "rater-a" })];
    const rowRefs = { current: {} as Record<string, HTMLElement | null> };
    const onToggleFocusedUser = vi.fn();

    render(
      <AdminUsersTable
        users={users}
        search={{}}
        onApplyFilter={vi.fn()}
        onToggleFocusedUser={onToggleFocusedUser}
        highlightedUserId={null}
        rowRefs={rowRefs}
      />,
    );

    const row = screen.getByTestId("user-card-rater-a");
    fireEvent.click(row);

    expect(onToggleFocusedUser).toHaveBeenCalledWith("a");
    expect(rowRefs.current.a).toBeInstanceOf(HTMLTableRowElement);
  });

  it("supports row keyboard selection", () => {
    const users = [buildUser({ id: "a", username: "rater-a" })];
    const rowRefs = { current: {} as Record<string, HTMLElement | null> };
    const onToggleFocusedUser = vi.fn();

    render(
      <AdminUsersTable
        users={users}
        search={{}}
        onApplyFilter={vi.fn()}
        onToggleFocusedUser={onToggleFocusedUser}
        highlightedUserId={null}
        rowRefs={rowRefs}
      />,
    );

    const row = screen.getByTestId("user-card-rater-a");
    row.focus();
    fireEvent.keyDown(row, { key: "Enter" });

    expect(onToggleFocusedUser).toHaveBeenCalledWith("a");
  });
});
