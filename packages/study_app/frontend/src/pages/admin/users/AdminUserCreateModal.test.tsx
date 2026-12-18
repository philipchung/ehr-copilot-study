import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createTestQueryClient } from "../../../test/queryClient";
import { AdminUserCreateModal } from "./AdminUserCreateModal";

const createUserMock = vi.fn();
const toastSuccessMock = vi.fn();

vi.mock("../../../api/admin", async () => {
  const actual = await vi.importActual<typeof import("../../../api/admin")>(
    "../../../api/admin",
  );
  return {
    ...actual,
    createUser: (...args: unknown[]) => createUserMock(...args),
  };
});

vi.mock("../../../components/common/ToastProvider", () => ({
  useToast: () => ({
    success: toastSuccessMock,
  }),
}));

vi.mock("../../../components/common/PageScaffold", () => ({
  FieldLabel: (props: { label: string }) => <span>{props.label}</span>,
}));

vi.mock("../../../components/common/Modal", () => ({
  Modal: (props: { children?: ReactNode }) => <>{props.children}</>,
}));

vi.mock("../../../components/HelpTip", () => ({
  HelpTip: () => null,
}));

vi.mock("../../../components/Icons", () => ({
  EyeClosedIcon: () => null,
  EyeOpenIcon: () => null,
}));

function createQueryClient() {
  return createTestQueryClient();
}

describe("AdminUserCreateModal", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("keeps the modal open and shows the existing error state when creation fails", async () => {
    createUserMock.mockRejectedValue(new Error("Username already exists on server"));

    render(
      <QueryClientProvider client={createQueryClient()}>
        <AdminUserCreateModal
          isOpen
          users={[]}
          showPassword={false}
          onClose={vi.fn()}
          onShowPasswordChange={vi.fn()}
          onUserCreated={vi.fn()}
        />
      </QueryClientProvider>,
    );

    fireEvent.change(screen.getByPlaceholderText("Username"), {
      target: { value: "alex" },
    });
    fireEvent.change(screen.getByPlaceholderText("Email"), {
      target: { value: "alex@example.test" },
    });
    fireEvent.change(screen.getByPlaceholderText("Display name"), {
      target: { value: "Alex Example" },
    });
    fireEvent.change(screen.getByPlaceholderText("Temporary password"), {
      target: { value: "temporary-password-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create rater" }));

    expect(
      await screen.findByText("Username already exists on server"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create rater" })).toBeInTheDocument();
    expect(toastSuccessMock).not.toHaveBeenCalled();
  });

  it("submits the weekly rater status email preference for new raters", async () => {
    createUserMock.mockResolvedValue({
      active_secondary_review_pool: true,
      display_name: "Alex Example",
      email: "alex@example.test",
      force_password_reset: true,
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
      username: "alex",
      weekly_rater_status_email_enabled: true,
    });

    render(
      <QueryClientProvider client={createQueryClient()}>
        <AdminUserCreateModal
          isOpen
          users={[]}
          showPassword={false}
          onClose={vi.fn()}
          onShowPasswordChange={vi.fn()}
          onUserCreated={vi.fn()}
        />
      </QueryClientProvider>,
    );

    fireEvent.change(screen.getByPlaceholderText("Username"), {
      target: { value: "alex" },
    });
    fireEvent.change(screen.getByPlaceholderText("Email"), {
      target: { value: "alex@example.test" },
    });
    fireEvent.change(screen.getByPlaceholderText("Display name"), {
      target: { value: "Alex Example" },
    });
    fireEvent.change(screen.getByPlaceholderText("Temporary password"), {
      target: { value: "temporary-password-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create rater" }));

    await waitFor(() => {
      expect(createUserMock).toHaveBeenCalled();
    });
    expect(createUserMock.mock.calls[0]?.[0]).toEqual(
      expect.objectContaining({
        active_secondary_review_pool: true,
        weekly_rater_status_email_enabled: true,
        roles: ["rater"],
      }),
    );
  });
});
