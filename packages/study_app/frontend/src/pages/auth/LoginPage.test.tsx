import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { type Dispatch, type ReactNode, type SetStateAction, useMemo, useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../api/client";
import { createTestQueryClient } from "../../test/queryClient";
import { LoginPage } from "./LoginPage";
import { ThemeModeContext, type ThemeMode } from "../../themeMode";

const navigateMock = vi.fn();
const resetBaselineMock = vi.fn();
const loginMock = vi.fn();

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigateMock,
  Link: (props: { to: string; className?: string; children?: ReactNode }) => (
    <a href={props.to} className={props.className}>
      {props.children}
    </a>
  ),
}));

vi.mock("../../api/authSession", async () => {
  const actual = await vi.importActual<typeof import("../../api/authSession")>("../../api/authSession");
  return {
    ...actual,
    login: (...args: unknown[]) => loginMock(...args),
  };
});

vi.mock("../../navigationHistory", () => ({
  useNavigationHistory: () => ({
    resetBaseline: resetBaselineMock,
  }),
}));

vi.mock("../../components/StudyBrand", () => ({
  StudyBrandLockup: () => <div>Brand</div>,
}));

vi.mock("../../components/common/PageScaffold", () => ({
  PageLayout: (props: {
    title: string;
    description?: string;
    badge?: string | null;
    children?: ReactNode;
    hideHeader?: boolean;
  }) => (
    <div>
      {!props.hideHeader && props.badge ? <span>{props.badge}</span> : null}
      {!props.hideHeader ? <h1>{props.title}</h1> : null}
      {!props.hideHeader && props.description ? <p>{props.description}</p> : null}
      {props.children}
    </div>
  ),
  FieldLabel: (props: { label: string }) => <span>{props.label}</span>,
}));

function TestThemeProvider(props: { children: ReactNode; initialTheme?: ThemeMode }) {
  const [theme, setTheme] = useState<ThemeMode>(props.initialTheme ?? "dark");
  const value = useMemo(
    () => ({
      theme,
      setTheme: setTheme as Dispatch<SetStateAction<ThemeMode>>,
      toggleTheme: () => setTheme((current) => (current === "dark" ? "light" : "dark")),
    }),
    [theme],
  );
  return <ThemeModeContext.Provider value={value}>{props.children}</ThemeModeContext.Provider>;
}

function createQueryClient() {
  return createTestQueryClient();
}

function renderLoginPage() {
  return render(
    <QueryClientProvider client={createQueryClient()}>
      <TestThemeProvider>
        <LoginPage />
      </TestThemeProvider>
    </QueryClientProvider>,
  );
}

describe("LoginPage", () => {
  beforeEach(() => {
    window.history.replaceState({}, "", "/login");
    navigateMock.mockResolvedValue(undefined);
    loginMock.mockResolvedValue({
      roles: ["rater"],
      force_password_reset: false,
    });
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders the theme switch below the Sign In button and omits the old helper copy", () => {
    renderLoginPage();

    expect(screen.getByRole("button", { name: "Sign In" })).toBeInTheDocument();
    expect(screen.getByTestId("login-theme-switch")).toBeInTheDocument();
    expect(screen.getByText("Dark mode")).toBeInTheDocument();
    expect(screen.queryByText("Auth")).not.toBeInTheDocument();
    expect(screen.queryByText("Login")).not.toBeInTheDocument();
    expect(screen.queryByText("Sign in with your app-managed study account.")).not.toBeInTheDocument();
  });

  it("updates the login-page theme label when the switch is toggled", () => {
    renderLoginPage();

    fireEvent.click(screen.getByLabelText("Switch to light mode"));

    expect(screen.getByText("Light mode")).toBeInTheDocument();
    expect(screen.getByLabelText("Switch to dark mode")).not.toBeChecked();
  });

  it("shows the existing error state and does not navigate on login failure", async () => {
    const loginError = new Error("Invalid credentials");
    loginMock.mockRejectedValue(loginError);

    renderLoginPage();

    fireEvent.change(screen.getByTestId("login-username"), {
      target: { value: "alex" },
    });
    fireEvent.change(screen.getByTestId("login-password"), {
      target: { value: "wrong-password" },
    });
    fireEvent.click(screen.getByTestId("login-submit"));

    expect(await screen.findByText("Invalid credentials")).toBeInTheDocument();
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("shows a backend-unavailable message when the API server is not reachable", async () => {
    loginMock.mockRejectedValue(
      new ApiError(0, "Failed to fetch. Ensure the API server is running and reachable."),
    );

    renderLoginPage();

    fireEvent.change(screen.getByTestId("login-username"), {
      target: { value: "rater-a" },
    });
    fireEvent.change(screen.getByTestId("login-password"), {
      target: { value: "rater-a-pass" },
    });
    fireEvent.click(screen.getByTestId("login-submit"));

    expect(
      await screen.findByText(
        "The API server is not running or not reachable. Start the backend on port 8740 and try again.",
      ),
    ).toBeInTheDocument();
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("shows a diagnostic message when redirected after case-creation auth loss", () => {
    window.history.replaceState({}, "", "/login?auth_issue=create_case_auth_required");

    renderLoginPage();

    expect(
      screen.getByText(
        "Your session was no longer authenticated while creating the case. This can happen after a backend restart, user reseed, sign-out in another tab, or session expiry. Please sign in again; your New Case draft remains saved locally.",
      ),
    ).toBeInTheDocument();
  });
});
