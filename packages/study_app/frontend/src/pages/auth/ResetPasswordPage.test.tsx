import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ResetPasswordPage } from "./ResetPasswordPage";

const useQueryMock = vi.fn();
const resetPasswordMutateAsyncMock = vi.fn();

const resetPasswordMutationState = {
  error: null as Error | null,
  isError: false,
  isPending: false,
  mutateAsync: (...args: unknown[]) => resetPasswordMutateAsyncMock(...args),
};

vi.mock("@tanstack/react-query", () => ({
  useQuery: (options: unknown) => useQueryMock(options),
}));

vi.mock("@tanstack/react-router", () => ({
  Link: (props: { children?: ReactNode; className?: string }) => (
    <a className={props.className}>{props.children}</a>
  ),
}));

vi.mock("../../hooks/useSession", () => ({
  useResetPasswordWithToken: () => resetPasswordMutationState,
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

describe("ResetPasswordPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.history.replaceState({}, "", "/reset-password#token=reset-token");
    useQueryMock.mockReturnValue({
      data: {
        valid: true,
      },
      isError: false,
      isLoading: false,
      refetch: vi.fn(),
    });
    resetPasswordMutationState.error = null;
    resetPasswordMutationState.isError = false;
    resetPasswordMutationState.isPending = false;
  });

  it("toggles both reset-password fields together with one control", () => {
    render(<ResetPasswordPage />);

    const newPasswordInput = screen.getByPlaceholderText("New password");
    const confirmPasswordInput = screen.getByPlaceholderText("Confirm new password");

    expect(newPasswordInput).toHaveAttribute("type", "password");
    expect(confirmPasswordInput).toHaveAttribute("type", "password");

    fireEvent.click(screen.getByRole("button", { name: "Show passwords" }));

    expect(newPasswordInput).toHaveAttribute("type", "text");
    expect(confirmPasswordInput).toHaveAttribute("type", "text");

    fireEvent.click(screen.getByRole("button", { name: "Hide passwords" }));

    expect(newPasswordInput).toHaveAttribute("type", "password");
    expect(confirmPasswordInput).toHaveAttribute("type", "password");
  });

  it("strips the token hash from the visible URL immediately", () => {
    render(<ResetPasswordPage />);

    expect(window.location.pathname).toBe("/reset-password");
    expect(window.location.hash).toBe("");
  });

  it("shows invalid state when the reset token is missing", () => {
    window.history.replaceState({}, "", "/reset-password");

    render(<ResetPasswordPage />);

    expect(screen.getByText("Invalid or expired reset link.")).toBeInTheDocument();
    expect(useQueryMock).toHaveBeenCalledWith(
      expect.objectContaining({
        enabled: false,
        queryKey: ["auth", "reset-password-token", "missing", 0],
      }),
    );
  });
});
