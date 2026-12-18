import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SessionVerificationErrorState } from "./SessionVerificationErrorState";

const mocks = vi.hoisted(() => ({
  isPending: false,
  logout: vi.fn(),
  navigate: vi.fn(),
}));

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => mocks.navigate,
}));

vi.mock("../../hooks/useSession", () => ({
  useLogout: () => ({
    isPending: mocks.isPending,
    mutateAsync: mocks.logout,
  }),
}));

describe("SessionVerificationErrorState", () => {
  beforeEach(() => {
    mocks.isPending = false;
    mocks.logout.mockReset();
    mocks.logout.mockResolvedValue(undefined);
    mocks.navigate.mockReset();
    mocks.navigate.mockResolvedValue(undefined);
  });

  it("retries session verification", () => {
    const onRetry = vi.fn();

    render(<SessionVerificationErrorState onRetry={onRetry} />);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("logs out and navigates to the login page", async () => {
    render(<SessionVerificationErrorState />);
    fireEvent.click(screen.getByRole("button", { name: "Log Out" }));

    await waitFor(() => {
      expect(mocks.logout).toHaveBeenCalledTimes(1);
      expect(mocks.navigate).toHaveBeenCalledWith({ to: "/login", replace: true });
    });
  });

  it("still navigates to login when logout cannot verify the existing session", async () => {
    mocks.logout.mockRejectedValueOnce(new Error("session expired"));

    render(<SessionVerificationErrorState />);
    fireEvent.click(screen.getByRole("button", { name: "Log Out" }));

    await waitFor(() => {
      expect(mocks.logout).toHaveBeenCalledTimes(1);
      expect(mocks.navigate).toHaveBeenCalledWith({ to: "/login", replace: true });
    });
  });

  it("disables the logout action while logout is pending", () => {
    mocks.isPending = true;

    render(<SessionVerificationErrorState />);

    expect(screen.getByRole("button", { name: "Logging Out..." })).toBeDisabled();
  });
});
