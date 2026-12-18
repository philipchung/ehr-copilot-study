import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ChangePasswordPage } from "./ChangePasswordPage";

const navigateMock = vi.fn();
const resetBaselineMock = vi.fn();
const changePasswordMutateAsyncMock = vi.fn();
const toastSuccessMock = vi.fn();
const useProtectedPageMock = vi.fn();

const changePasswordMutationState = {
  error: null as Error | null,
  isError: false,
  isPending: false,
  mutateAsync: (...args: unknown[]) => changePasswordMutateAsyncMock(...args),
};

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigateMock,
}));

vi.mock("../../hooks/useSession", () => ({
  useChangePassword: () => changePasswordMutationState,
}));

vi.mock("../../hooks/useProtectedPage", () => ({
  useProtectedPage: () => useProtectedPageMock(),
}));

vi.mock("../../navigationHistory", () => ({
  useNavigationHistory: () => ({
    resetBaseline: resetBaselineMock,
  }),
}));

vi.mock("../../components/common/ToastProvider", () => ({
  useToast: () => ({
    success: toastSuccessMock,
  }),
}));

vi.mock("../../components/common/PageScaffold", () => ({
  ErrorState: (props: { message: string }) => <div>{props.message}</div>,
  FieldLabel: (props: { label: string }) => <span>{props.label}</span>,
  LoadingState: (props: { label?: string }) => <div>Loading {props.label ?? "..."}</div>,
  PageLayout: (props: { children?: ReactNode; title: string }) => (
    <div>
      <h1>{props.title}</h1>
      {props.children}
    </div>
  ),
}));

vi.mock("../../components/Icons", () => ({
  EyeClosedIcon: () => null,
  EyeOpenIcon: () => null,
}));

describe("ChangePasswordPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    navigateMock.mockResolvedValue(undefined);
    useProtectedPageMock.mockReturnValue({
      data: {
        id: "user-1",
        force_password_reset: true,
        roles: ["rater"],
      },
      hasRequiredRole: true,
      isAuthenticated: true,
      isError: false,
      isForbidden: false,
      isLoading: false,
      refetch: vi.fn(),
    });
    changePasswordMutationState.error = null;
    changePasswordMutationState.isError = false;
    changePasswordMutationState.isPending = false;
  });

  it("shows the existing error state and does not navigate on mutation failure", async () => {
    const updateError = new Error("Incorrect current password");
    changePasswordMutateAsyncMock.mockImplementation(async () => {
      changePasswordMutationState.error = updateError;
      changePasswordMutationState.isError = true;
      throw updateError;
    });

    const view = render(<ChangePasswordPage />);

    fireEvent.change(screen.getByPlaceholderText("Current password"), {
      target: { value: "old-password" },
    });
    fireEvent.change(screen.getByPlaceholderText("New password"), {
      target: { value: "new-password-1" },
    });
    fireEvent.change(screen.getByPlaceholderText("Confirm new password"), {
      target: { value: "new-password-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Update password" }));

    await Promise.resolve();

    view.rerender(<ChangePasswordPage />);

    expect(await screen.findByText("Incorrect current password")).toBeInTheDocument();
    expect(navigateMock).not.toHaveBeenCalled();
    expect(toastSuccessMock).not.toHaveBeenCalled();
  });
});
