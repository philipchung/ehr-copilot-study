import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { UserSummary } from "../../../api/admin";
import { renderWithQueryClient } from "../../../test/render";
import {
  createModalMock,
  createPageScaffoldMock,
  createToastProviderMock,
} from "../../../test/uiMocks";
import { AdminUserInspectorPanel } from "./AdminUserInspectorPanel";

const updateUserMock = vi.fn();
const resetUserPasswordMock = vi.fn();
const triggerUserPasswordResetMock = vi.fn();

vi.mock("../../../api/admin", async () => {
  const actual = await vi.importActual<typeof import("../../../api/admin")>(
    "../../../api/admin",
  );
  return {
    ...actual,
    triggerUserPasswordReset: (...args: unknown[]) => triggerUserPasswordResetMock(...args),
    updateUser: (...args: unknown[]) => updateUserMock(...args),
    resetUserPassword: (...args: unknown[]) => resetUserPasswordMock(...args),
  };
});

vi.mock("../../../components/common/ToastProvider", () => createToastProviderMock());

vi.mock("../../../components/common/PageScaffold", () => createPageScaffoldMock());

vi.mock("../../../components/common/Modal", () => createModalMock());

vi.mock("../../../components/Icons", () => ({
  EyeClosedIcon: () => null,
  EyeOpenIcon: () => null,
  XCircleIcon: () => null,
}));

function buildUser(overrides: Partial<UserSummary> = {}): UserSummary {
  const username = overrides.username ?? "rater-a";
  const email = overrides.email ?? `${username}@example.test`;
  return {
    active_secondary_review_pool: true,
    display_name: "Rater A",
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
    username,
    email,
    weekly_rater_status_email_enabled: false,
    ...overrides,
  };
}

describe("AdminUserInspectorPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("persists account identity edits through the Save action", async () => {
    const user = buildUser({ id: "user-a", username: "rater-a", display_name: "Rater A" });
    const savedUser = buildUser({ ...user, display_name: "Rater A Updated", email: "updated@example.test" });
    updateUserMock.mockResolvedValue(savedUser);

    renderWithQueryClient(
      <AdminUserInspectorPanel
        user={user}
        onUserSaved={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    fireEvent.change(screen.getByLabelText("Display name for rater-a"), {
      target: { value: "Rater A Updated" },
    });
    fireEvent.change(screen.getByLabelText("Email for rater-a"), {
      target: { value: "updated@example.test" },
    });
    fireEvent.click(screen.getByTestId("save-user-rater-a"));

    await waitFor(() => {
      expect(updateUserMock).toHaveBeenCalledWith(
        user.id,
        expect.objectContaining({
          display_name: "Rater A Updated",
          email: "updated@example.test",
          active_secondary_review_pool: true,
          weekly_rater_status_email_enabled: false,
          is_active: true,
          roles: ["rater"],
          reason: "admin_edit",
        }),
      );
    });
  });

  it("persists weekly rater status email opt-in changes", async () => {
    const user = buildUser({
      id: "user-email",
      username: "rater-email",
      weekly_rater_status_email_enabled: false,
    });
    const savedUser = buildUser({ ...user, weekly_rater_status_email_enabled: true });
    updateUserMock.mockResolvedValue(savedUser);

    renderWithQueryClient(
      <AdminUserInspectorPanel
        user={user}
        onUserSaved={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByLabelText("Set weekly rater status email opt-in for rater-email"));
    fireEvent.click(screen.getByTestId("save-user-rater-email"));

    await waitFor(() => {
      expect(updateUserMock).toHaveBeenCalledWith(
        user.id,
        expect.objectContaining({
          active_secondary_review_pool: true,
          weekly_rater_status_email_enabled: true,
          roles: ["rater"],
          reason: "admin_edit",
        }),
      );
    });
  });

  it("clears rater-only email preference when the rater role is removed", async () => {
    const user = buildUser({
      id: "user-role",
      username: "former-rater",
      weekly_rater_status_email_enabled: true,
    });
    const savedUser = buildUser({
      ...user,
      active_secondary_review_pool: false,
      roles: ["admin"],
      weekly_rater_status_email_enabled: false,
    });
    updateUserMock.mockResolvedValue(savedUser);

    renderWithQueryClient(
      <AdminUserInspectorPanel
        user={user}
        onUserSaved={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByLabelText("Grant rater role to former-rater"));
    fireEvent.click(screen.getByLabelText("Grant admin role to former-rater"));
    fireEvent.click(screen.getByTestId("save-user-former-rater"));

    await waitFor(() => {
      expect(updateUserMock).toHaveBeenCalledWith(
        user.id,
        expect.objectContaining({
          active_secondary_review_pool: false,
          weekly_rater_status_email_enabled: false,
          roles: ["admin"],
          reason: "admin_edit",
        }),
      );
    });
  });

  it("opens temporary-password modal and submits a new password", async () => {
    const user = buildUser({ id: "user-a", username: "rater-a" });
    resetUserPasswordMock.mockResolvedValue(undefined);

    renderWithQueryClient(
      <AdminUserInspectorPanel
        user={user}
        onUserSaved={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByTestId("set-user-temporary-password-rater-a"));
    fireEvent.change(screen.getByPlaceholderText("New password"), {
      target: { value: "new-password-1" },
    });
    fireEvent.change(screen.getByPlaceholderText("Confirm new password"), {
      target: { value: "new-password-1" },
    });
    fireEvent.click(
      within(screen.getByPlaceholderText("Confirm new password").closest("form")!).getByRole(
        "button",
        { name: "Set temporary password" },
      ),
    );

    await waitFor(() => {
      expect(resetUserPasswordMock).toHaveBeenCalledWith(user.id, {
        reason: "admin_reset",
        new_password: "new-password-1",
      });
    });
  });

  it("opens reset-link modal and calls trigger endpoint", async () => {
    const user = buildUser({ id: "user-b", username: "rater-b" });
    triggerUserPasswordResetMock.mockResolvedValue(undefined);

    renderWithQueryClient(
      <AdminUserInspectorPanel
        user={user}
        onUserSaved={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByTestId("send-user-reset-link-rater-b"));
    fireEvent.click(
      within(
        screen.getByText(/send a single-use reset link/i).closest("div")!,
      ).getByRole("button", { name: "Send reset link" }),
    );

    await waitFor(() => {
      expect(triggerUserPasswordResetMock).toHaveBeenCalledWith(user.id);
    });
  });

  it("keeps password modal open and surfaces an error on failure", async () => {
    const user = buildUser({ id: "user-c", username: "rater-c" });
    resetUserPasswordMock.mockRejectedValue(new Error("Password policy rejected"));

    renderWithQueryClient(
      <AdminUserInspectorPanel
        user={user}
        onUserSaved={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByTestId("set-user-temporary-password-rater-c"));
    fireEvent.change(screen.getByPlaceholderText("New password"), {
      target: { value: "new-password-1" },
    });
    fireEvent.change(screen.getByPlaceholderText("Confirm new password"), {
      target: { value: "new-password-1" },
    });
    fireEvent.click(
      within(screen.getByPlaceholderText("Confirm new password").closest("form")!).getByRole(
        "button",
        { name: "Set temporary password" },
      ),
    );

    expect((await screen.findAllByText("Password policy rejected")).length).toBeGreaterThan(0);
    expect(
      within(screen.getByPlaceholderText("Confirm new password").closest("form")!).getByRole(
        "button",
        { name: "Set temporary password" },
      ),
    ).toBeInTheDocument();
  });

  it("disables the reset-link action until the account is active", () => {
    const user = buildUser({
      id: "user-d",
      username: "rater-d",
      is_active: false,
    });

    renderWithQueryClient(
      <AdminUserInspectorPanel
        user={user}
        onUserSaved={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    expect(screen.getByTestId("send-user-reset-link-rater-d")).toBeDisabled();
    expect(
      screen.getByText("Activate and save the account before sending a reset link."),
    ).toBeInTheDocument();
  });

  it("renders an icon-only close control and omits the old subtitle copy", () => {
    const user = buildUser({ id: "user-e", username: "rater-e" });

    renderWithQueryClient(
      <AdminUserInspectorPanel
        user={user}
        onUserSaved={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    expect(screen.queryByText(/manage identity, roles, and password actions/i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Close details for rater-e" })).toBeInTheDocument();
  });
});
