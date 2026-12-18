import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AppShell } from "./router";

const navigateMock = vi.fn().mockResolvedValue(undefined);
const logoutMutateAsyncMock = vi.fn().mockResolvedValue(undefined);
const getNewCaseContextMock = vi.fn();
const updateMyPreferencesMutateAsyncMock = vi.fn(
  async (payload: { display_timezone: string | null }) => {
    authState.data = authState.data
      ? {
          ...authState.data,
          display_timezone: payload.display_timezone,
        }
      : null;
    return authState.data;
  },
);
const mockLocation = {
  pathname: "/",
  search: {},
  href: "/",
  state: {},
};
const authState: {
  isError: boolean;
  isLoading: boolean;
  isAuthenticated: boolean;
  isUnauthorized: boolean;
  refetch: () => Promise<void>;
  status: "loading" | "authenticated" | "unauthorized" | "error";
  data:
    | {
        id: string;
        username: string;
        display_name: string;
        roles: string[];
        display_timezone: string | null;
        study_clock_available: boolean;
        study_clock_active: boolean;
        study_timezone: string;
        force_password_reset: boolean;
      }
    | null;
} = {
  isError: false,
  isLoading: false,
  isAuthenticated: true,
  isUnauthorized: false,
  refetch: vi.fn().mockResolvedValue(undefined),
  status: "authenticated",
  data: {
    id: "user-1",
    username: "tester",
    display_name: "Test User",
    roles: ["rater"],
    display_timezone: null,
    study_clock_available: false,
    study_clock_active: false,
    study_timezone: "America/Los_Angeles",
    force_password_reset: false,
  },
};
let workflowOutletMountCount = 0;

function compactRailMiddleTestIds() {
  const rail = screen.getByLabelText("Compact sidebar");
  const middle = rail.querySelector(".compact-rail-middle");
  if (!middle) {
    throw new Error("Expected compact rail middle cluster.");
  }
  return Array.from(middle.querySelectorAll<HTMLElement>("[data-testid]"))
    .map((element) => element.dataset.testid ?? null)
    .filter((value): value is string => Boolean(value));
}

function getIdentityCard() {
  const card = screen.getByText("User Identity").closest(".sidebar-identity-card");
  if (!card) {
    throw new Error("Expected sidebar identity card.");
  }
  return card as HTMLElement;
}

function serializeLinkState(state: unknown) {
  if (typeof state === "function") {
    return JSON.stringify(state({}));
  }
  return state ? JSON.stringify(state) : undefined;
}

vi.mock("@tanstack/react-router", async () => {
  const React = await vi.importActual<typeof import("react")>("react");
  const { useContext, useEffect, useState } = React;
  const { SidebarShellContext } =
    await vi.importActual<typeof import("./sidebarShellContext")>("./sidebarShellContext");
  const { SidebarPortal } =
    await vi.importActual<typeof import("./components/SidebarPortal")>("./components/SidebarPortal");
  const { useCaseWorkflowUiState } =
    await vi.importActual<
      typeof import("./pages/workflows/components/shared/workflowUiState")
    >("./pages/workflows/components/shared/workflowUiState");

  return {
    Link: (props: {
      to: string;
      children: ReactNode;
      className?: string;
      title?: string;
      onClick?: () => void;
      state?: unknown;
      "aria-current"?: boolean | "true" | "false" | "page" | "location" | "step" | "date" | "time";
      "aria-label"?: string;
    }) => (
      <a
        href={props.to}
        className={props.className}
        title={props.title}
        aria-current={props["aria-current"]}
        aria-label={props["aria-label"]}
        data-state={serializeLinkState(props.state)}
        onClick={props.onClick}
      >
        {props.children}
      </a>
    ),
    Outlet: () => {
      const pathname = mockLocation.pathname;
      const sidebarShell = useContext(SidebarShellContext);
      const workflowUiState = useCaseWorkflowUiState("CASE-1");
      const [mountCount, setMountCount] = useState(0);

      useEffect(() => {
        if (pathname !== "/cases/CASE-1") {
          return;
        }
        workflowOutletMountCount += 1;
        setMountCount(workflowOutletMountCount);
      }, []);

      useEffect(() => {
        if (pathname !== "/cases/CASE-1" || sidebarShell.mode !== "compact") {
          sidebarShell.setCompactRailPanels({});
          return;
        }
        sidebarShell.setCompactRailPanels({
          caseInfo: <div data-testid="workflow-case-info-panel">Case info panel</div>,
          timer: <div data-testid="workflow-timer-panel">Timer panel</div>,
        });
        return () => sidebarShell.setCompactRailPanels({});
      }, [pathname, sidebarShell.mode, sidebarShell.setCompactRailPanels]);

      if (pathname === "/login") {
        return (
          <form data-testid="login-form">
            <input data-testid="login-username" />
            <button data-testid="login-submit" type="submit">
              Sign in
            </button>
          </form>
        );
      }

      if (pathname === "/change-password") {
        return (
          <form data-testid="change-password-form">
            <input data-testid="change-password-current" />
            <button type="submit">Update password</button>
          </form>
        );
      }

      if (pathname === "/forgot-password") {
        return (
          <form data-testid="forgot-password-form">
            <input data-testid="forgot-password-identifier" />
            <button type="submit">Send reset link</button>
          </form>
        );
      }

      if (pathname === "/reset-password") {
        return (
          <form data-testid="reset-password-form">
            <input data-testid="reset-password-new" />
            <button type="submit">Set new password</button>
          </form>
        );
      }

      if (pathname === "/cases/CASE-1") {
        return (
          <>
            {sidebarShell.mode === "full" ? (
              <SidebarPortal>
                <div data-testid="workflow-case-info-sidebar">Case info panel</div>
                <div data-testid="workflow-timer-sidebar">Timer panel</div>
              </SidebarPortal>
            ) : null}
            <button
              type="button"
              data-testid="workflow-fake-drawer-toggle"
              aria-expanded={workflowUiState.editablePlanDrawerExpanded ? "true" : "false"}
              onClick={() =>
                workflowUiState.setEditablePlanDrawerExpanded((current) => !current)
              }
            >
              Toggle fake workflow drawer
            </button>
            <button
              type="button"
              data-testid="workflow-fake-header-details"
              onClick={() => workflowUiState.setWorkflowHeaderMode("expanded-by-user")}
            >
              Expand fake workflow header
            </button>
            <div data-testid="workflow-fake-header-mode">
              {workflowUiState.workflowHeaderMode}
            </div>
            <div data-testid="workflow-fake-mount-count">{mountCount}</div>
            <div data-testid="app-shell-outlet">Workflow outlet</div>
          </>
        );
      }

      return <div data-testid="app-shell-outlet">Outlet</div>;
    },
    createRootRoute: () => ({
      addChildren: (children: unknown) => children,
    }),
    createRoute: () => ({}),
    createRouter: () => ({}),
    useLocation: () => mockLocation,
    useNavigate: () => navigateMock,
  };
});

vi.mock("./hooks/useOnlineStatus", () => ({
  useOnlineStatus: () => true,
}));

vi.mock("./hooks/useSession", () => ({
  useRequireAuth: () => authState,
  useLogout: () => ({
    mutateAsync: (...args: unknown[]) => logoutMutateAsyncMock(...args),
  }),
  useUpdateMyPreferences: () => ({
    isPending: false,
    mutateAsync: (payload: { display_timezone: string | null }) =>
      updateMyPreferencesMutateAsyncMock(payload),
  }),
}));

vi.mock("./navigationHistory", () => ({
  NavigationHistoryProvider: (props: { children: ReactNode }) => <>{props.children}</>,
}));

vi.mock("./components/OfflineBanner", () => ({
  OfflineBanner: () => null,
}));

vi.mock("./components/common/ToastProvider", () => ({
  ToastProvider: (props: { children: ReactNode }) => <>{props.children}</>,
}));

vi.mock("./api/workflows", async () => {
  const actual = await vi.importActual<typeof import("./api/workflows")>("./api/workflows");
  return {
    ...actual,
    getNewCaseContext: (...args: unknown[]) => getNewCaseContextMock(...args),
  };
});

vi.mock("./pageMetadata", async () => {
  const actual = await vi.importActual<typeof import("./pageMetadata")>("./pageMetadata");
  return {
    ...actual,
    navigationItemsForUser: (args: {
      hasAdminAccess: boolean;
      hasRaterAccess: boolean;
      appViewMode?: "admin" | "rater" | null;
    }) => {
      if (args.appViewMode === "admin" && args.hasAdminAccess) {
        return [
          {
            id: "admin-dashboard",
            label: "Admin Dashboard",
            to: "/admin",
            matches: (pathname: string) => pathname === "/admin" || pathname.startsWith("/admin/"),
          },
        ];
      }
      if (args.hasRaterAccess) {
        return [
          {
            id: "dashboard",
            label: "Task Dashboard",
            to: "/",
            matches: (pathname: string) =>
              pathname === "/" ||
              pathname === "/cases/new" ||
              pathname === "/tutorial" ||
              pathname.startsWith("/tutorial/"),
            children: [
              {
                id: "new-case",
                label: "New Case",
                to: "/cases/new",
                matches: (pathname: string) => pathname === "/cases/new",
              },
              {
                id: "tutorial",
                label: "Tutorial",
                to: "/tutorial",
                matches: (pathname: string) =>
                  pathname === "/tutorial" || pathname.startsWith("/tutorial/"),
              },
            ],
          },
        ];
      }
      return [];
    },
  };
});

describe("AppShell compact rail", () => {

  beforeEach(() => {
    vi.clearAllMocks();
    mockLocation.pathname = "/";
    mockLocation.search = {};
    mockLocation.href = "/";
    authState.isLoading = false;
    authState.isAuthenticated = true;
    authState.isError = false;
    authState.isUnauthorized = false;
    authState.status = "authenticated";
    authState.data = {
      id: "user-1",
      username: "tester",
      display_name: "Test User",
      roles: ["rater"],
      display_timezone: null,
      study_clock_available: false,
      study_clock_active: false,
      study_timezone: "America/Los_Angeles",
      force_password_reset: false,
    };
    updateMyPreferencesMutateAsyncMock.mockClear();
    getNewCaseContextMock.mockReset();
    getNewCaseContextMock.mockResolvedValue({
      anes_a_intake: {
        is_open: true,
        current_block: null,
      },
      specialty_counts: {},
      last_anes_a_case_created_at: null,
      last_anes_a_case_created_at_local_display: null,
      show_repeat_anes_a_case_reminder: false,
    });
    workflowOutletMountCount = 0;
    window.sessionStorage.clear();
    Object.defineProperty(window, "localStorage", {
      configurable: true,
      value: {
        getItem: vi.fn(() => null),
        setItem: vi.fn(),
        removeItem: vi.fn(),
      },
    });
    Object.defineProperty(window, "innerWidth", {
      configurable: true,
      writable: true,
      value: 1280,
    });
  });

  it("collapses and expands with the chevron buttons", async () => {
    render(<AppShell />);

    expect(screen.getByText("User Identity").closest(".sidebar-identity-card")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("sidebar-collapse-button"));
    expect(screen.getByTestId("compact-rail-expand-button")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("compact-rail-expand-button"));
    expect(screen.getByTestId("sidebar-collapse-button")).toBeInTheDocument();

    await waitFor(() => {
      expect(window.sessionStorage.getItem("study-app:sidebar-display-mode")).toBe("full");
    });
  });

  it("collapses and expands when dragging past the mode threshold", () => {
    render(<AppShell />);

    const handle = screen.getByTestId("sidebar-resize-handle");
    fireEvent.pointerDown(handle, { pointerId: 1, clientX: 280 });
    fireEvent.pointerMove(window, { pointerId: 1, clientX: 150 });
    fireEvent.pointerUp(window, { pointerId: 1 });

    expect(screen.getByTestId("compact-rail-expand-button")).toBeInTheDocument();

    fireEvent.pointerDown(screen.getByTestId("sidebar-resize-handle"), { pointerId: 2, clientX: 72 });
    fireEvent.pointerMove(window, { pointerId: 2, clientX: 240 });
    fireEvent.pointerUp(window, { pointerId: 2 });

    expect(screen.getByTestId("sidebar-collapse-button")).toBeInTheDocument();
  });

  it("persists compact mode across remounts", async () => {
    const view = render(<AppShell />);
    fireEvent.click(screen.getByTestId("sidebar-collapse-button"));

    await waitFor(() => {
      expect(window.sessionStorage.getItem("study-app:sidebar-display-mode")).toBe("compact");
    });

    view.unmount();
    render(<AppShell />);

    expect(screen.getByTestId("compact-rail-expand-button")).toBeInTheDocument();
  });

  it("falls back to the mobile shell below the narrow breakpoint", () => {
    window.sessionStorage.setItem("study-app:sidebar-display-mode", "compact");
    Object.defineProperty(window, "innerWidth", {
      configurable: true,
      writable: true,
      value: 500,
    });

    render(<AppShell />);

    expect(screen.queryByTestId("compact-rail-expand-button")).not.toBeInTheDocument();
    expect(screen.queryByTestId("sidebar-resize-handle")).not.toBeInTheDocument();
    expect(screen.getByTestId("mobile-top-rail")).toBeInTheDocument();
  });

  it("uses the mobile top rail on genuinely narrow screens", async () => {
    mockLocation.pathname = "/cases/CASE-1";
    mockLocation.href = "/cases/CASE-1";
    Object.defineProperty(window, "innerWidth", {
      configurable: true,
      writable: true,
      value: 500,
    });

    render(<AppShell />);

    expect(screen.getByTestId("mobile-top-rail")).toBeInTheDocument();
    expect(screen.queryByTestId("sidebar-collapse-button")).not.toBeInTheDocument();
    expect(screen.queryByTestId("compact-rail-expand-button")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "ChatEHR Pre-op" })).toHaveAttribute("href", "/");

    fireEvent.click(screen.getByTestId("mobile-top-rail-navigation"));

    expect(screen.getByRole("dialog", { name: "Open navigation menu" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Task Dashboard" })).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByTestId("workflow-case-info-panel")).toBeInTheDocument();
      expect(screen.getByTestId("workflow-timer-panel")).toBeInTheDocument();
    });
  });

  it("greys out New Case in the shell navigation and opens an intake warning when no current study block is open for intake", async () => {
    getNewCaseContextMock.mockResolvedValue({
      anes_a_intake: {
        is_open: false,
        current_block: null,
      },
      specialty_counts: {},
      last_anes_a_case_created_at: null,
      last_anes_a_case_created_at_local_display: null,
      show_repeat_anes_a_case_reminder: false,
    });

    render(<AppShell />);

    const newCaseButton = await screen.findByRole("button", { name: "New Case" });
    expect(newCaseButton).toHaveAttribute("aria-disabled", "true");

    fireEvent.click(newCaseButton);

    expect(
      await screen.findByRole("dialog", { name: "New Cases Creation Blocked" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Admin has blocked the ability to add new cases to the current block. Please reach out to study admin for questions.",
      ),
    ).toBeInTheDocument();
  });

  it("does not render the compact rail on unauthenticated routes", () => {
    mockLocation.pathname = "/login";
    mockLocation.href = "/login";
    authState.isAuthenticated = false;
    authState.data = null;
    window.sessionStorage.setItem("study-app:sidebar-display-mode", "compact");

    render(<AppShell />);

    expect(screen.getByTestId("auth-shell")).toBeInTheDocument();
    expect(screen.getByTestId("login-form")).toBeInTheDocument();
    expect(screen.getByTestId("login-username")).toBeInTheDocument();
    expect(screen.queryByTestId("sidebar-collapse-button")).not.toBeInTheDocument();
    expect(screen.queryByTestId("compact-rail-expand-button")).not.toBeInTheDocument();
    expect(screen.queryByTestId("sidebar-resize-handle")).not.toBeInTheDocument();
    expect(screen.queryByText("Dark mode")).not.toBeInTheDocument();
  });

  it("redirects authenticated users away from the login route", async () => {
    mockLocation.pathname = "/login";
    mockLocation.href = "/login";
    authState.isAuthenticated = true;
    authState.status = "authenticated";
    authState.data = {
      ...authState.data!,
      roles: ["rater"],
      force_password_reset: false,
    };

    render(<AppShell />);

    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalledWith({ to: "/", replace: true });
    });
  });

  it("redirects dual-role users away from the login route using the stored view mode", async () => {
    mockLocation.pathname = "/login";
    mockLocation.href = "/login";
    authState.isAuthenticated = true;
    authState.status = "authenticated";
    authState.data = {
      ...authState.data!,
      roles: ["admin", "rater"],
      force_password_reset: false,
    };
    window.sessionStorage.setItem("study-app:app-view-mode", "admin");

    render(<AppShell />);

    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalledWith({ to: "/admin", replace: true });
    });
  });

  it("redirects password-reset users before applying the login home redirect", async () => {
    mockLocation.pathname = "/login";
    mockLocation.href = "/login";
    authState.isAuthenticated = true;
    authState.status = "authenticated";
    authState.data = {
      ...authState.data!,
      roles: ["rater"],
      force_password_reset: true,
    };

    render(<AppShell />);

    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalledWith({ to: "/change-password", replace: true });
    });
  });

  it("renders the change-password page in the minimal auth shell", () => {
    mockLocation.pathname = "/change-password";
    mockLocation.href = "/change-password";
    authState.isAuthenticated = true;
    authState.data = {
      ...authState.data!,
      force_password_reset: true,
    };

    render(<AppShell />);

    expect(screen.getByTestId("auth-shell")).toBeInTheDocument();
    expect(screen.getByTestId("change-password-form")).toBeInTheDocument();
    expect(screen.queryByTestId("sidebar-collapse-button")).not.toBeInTheDocument();
    expect(screen.queryByTestId("compact-rail-expand-button")).not.toBeInTheDocument();
    expect(screen.queryByTestId("sidebar-resize-handle")).not.toBeInTheDocument();
  });

  it("renders forgot-password and token-reset pages in the minimal auth shell", () => {
    mockLocation.pathname = "/forgot-password";
    mockLocation.href = "/forgot-password";
    authState.isAuthenticated = false;
    authState.data = null;

    const view = render(<AppShell />);

    expect(screen.getByTestId("auth-shell")).toBeInTheDocument();
    expect(screen.getByTestId("forgot-password-form")).toBeInTheDocument();

    mockLocation.pathname = "/reset-password";
    mockLocation.href = "/reset-password#token=test-token";
    view.rerender(<AppShell />);

    expect(screen.getByTestId("auth-shell")).toBeInTheDocument();
    expect(screen.getByTestId("reset-password-form")).toBeInTheDocument();
  });

  it("switches workflow context between the sidebar portal and compact rail", async () => {
    mockLocation.pathname = "/cases/CASE-1";
    mockLocation.href = "/cases/CASE-1";

    const view = render(<AppShell />);

    expect(screen.getByTestId("workflow-case-info-sidebar")).toBeInTheDocument();
    expect(screen.getByTestId("workflow-timer-sidebar")).toBeInTheDocument();
    expect(screen.queryByTestId("compact-rail-case-info")).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId("sidebar-collapse-button"));

    await waitFor(() => {
      expect(screen.getByTestId("compact-rail-case-info")).toBeInTheDocument();
      expect(screen.getByTestId("compact-rail-timer")).toBeInTheDocument();
    });

    expect(compactRailMiddleTestIds()).toEqual([
      "compact-rail-account",
      "compact-rail-case-info",
      "compact-rail-timer",
      "compact-rail-navigation",
    ]);
    expect(screen.queryByTestId("workflow-case-info-sidebar")).not.toBeInTheDocument();

    mockLocation.pathname = "/";
    mockLocation.href = "/";
    view.rerender(<AppShell />);

    await waitFor(() => {
      expect(screen.queryByTestId("compact-rail-case-info")).not.toBeInTheDocument();
      expect(screen.queryByTestId("compact-rail-timer")).not.toBeInTheDocument();
    });
  });

  it("preserves workflow ui state across desktop and mobile shell transitions", async () => {
    mockLocation.pathname = "/cases/CASE-1";
    mockLocation.href = "/cases/CASE-1";

    const view = render(<AppShell />);

    fireEvent.click(screen.getByTestId("workflow-fake-drawer-toggle"));
    fireEvent.click(screen.getByTestId("workflow-fake-header-details"));

    expect(screen.getByTestId("workflow-fake-drawer-toggle")).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByTestId("workflow-fake-header-mode")).toHaveTextContent(
      "expanded-by-user",
    );
    expect(screen.getByTestId("workflow-fake-mount-count")).toHaveTextContent("1");

    Object.defineProperty(window, "innerWidth", {
      configurable: true,
      value: 500,
    });
    fireEvent(window, new Event("resize"));
    view.rerender(<AppShell />);

    await waitFor(() => {
      expect(screen.getByTestId("mobile-top-rail")).toBeInTheDocument();
    });
    expect(screen.getByTestId("workflow-fake-drawer-toggle")).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByTestId("workflow-fake-header-mode")).toHaveTextContent(
      "expanded-by-user",
    );
    expect(screen.getByTestId("workflow-fake-mount-count")).toHaveTextContent("1");

    Object.defineProperty(window, "innerWidth", {
      configurable: true,
      value: 1280,
    });
    fireEvent(window, new Event("resize"));
    view.rerender(<AppShell />);

    await waitFor(() => {
      expect(screen.queryByTestId("mobile-top-rail")).not.toBeInTheDocument();
    });
    expect(screen.getByTestId("workflow-fake-drawer-toggle")).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByTestId("workflow-fake-header-mode")).toHaveTextContent(
      "expanded-by-user",
    );
    expect(screen.getByTestId("workflow-fake-mount-count")).toHaveTextContent("1");
  });

  it("preserves persisted sidebar preferences until auth resolves authenticated", async () => {
    window.sessionStorage.setItem("study-app:sidebar-display-mode", "compact");
    window.sessionStorage.setItem("study-app:sidebar-width", "336");
    authState.isLoading = true;
    authState.isAuthenticated = false;
    authState.status = "loading";
    authState.data = null;

    const view = render(<AppShell />);

    await waitFor(() => {
      expect(window.sessionStorage.getItem("study-app:sidebar-display-mode")).toBe("compact");
      expect(window.sessionStorage.getItem("study-app:sidebar-width")).toBe("336");
    });

    authState.isLoading = false;
    authState.isAuthenticated = true;
    authState.status = "authenticated";
    authState.data = {
      id: "user-1",
      username: "tester",
      display_name: "Test User",
      roles: ["rater"],
      display_timezone: null,
      study_clock_available: false,
      study_clock_active: false,
      study_timezone: "America/Los_Angeles",
      force_password_reset: false,
    };
    view.rerender(<AppShell />);

    await waitFor(() => {
      expect(screen.getByTestId("compact-rail-expand-button")).toBeInTheDocument();
    });
    expect(window.sessionStorage.getItem("study-app:sidebar-display-mode")).toBe("compact");
    expect(window.sessionStorage.getItem("study-app:sidebar-width")).toBe("336");
  });

  it("resets persisted sidebar preferences after auth resolves unauthenticated", async () => {
    mockLocation.pathname = "/login";
    mockLocation.href = "/login";
    authState.isLoading = false;
    authState.isAuthenticated = false;
    authState.status = "unauthorized";
    authState.data = null;
    window.sessionStorage.setItem("study-app:sidebar-display-mode", "compact");
    window.sessionStorage.setItem("study-app:sidebar-width", "336");

    render(<AppShell />);

    await waitFor(() => {
      expect(window.sessionStorage.getItem("study-app:sidebar-display-mode")).toBe("full");
      expect(window.sessionStorage.getItem("study-app:sidebar-width")).toBe("280");
    });
  });

  it("routes the sidebar brand to the rater dashboard in rater views", () => {
    mockLocation.pathname = "/cases/CASE-1";
    mockLocation.href = "/cases/CASE-1";

    render(<AppShell />);

    expect(screen.getByRole("link", { name: "ChatEHR Pre-op" })).toHaveAttribute("href", "/");
  });

  it("routes the sidebar brand to the admin dashboard in admin views", () => {
    mockLocation.pathname = "/cases/CASE-1";
    mockLocation.search = { persona: "admin" };
    mockLocation.href = "/cases/CASE-1?persona=admin";
    authState.data = {
      ...authState.data!,
      roles: ["admin"],
    };

    render(<AppShell />);

    expect(screen.getByRole("link", { name: "ChatEHR Pre-op" })).toHaveAttribute("href", "/admin");
  });

  it("preserves admin workflow deep links when persona is omitted", () => {
    mockLocation.pathname = "/cases/CASE-1";
    mockLocation.search = {};
    mockLocation.href = "/cases/CASE-1";
    authState.data = {
      ...authState.data!,
      roles: ["admin"],
    };

    render(<AppShell />);

    expect(screen.getByRole("link", { name: "ChatEHR Pre-op" })).toHaveAttribute("href", "/admin");
    expect(navigateMock).not.toHaveBeenCalledWith(
      expect.objectContaining({ to: "/admin", replace: true }),
    );
  });

  it("hides the roles row for rater-only users", () => {
    render(<AppShell />);

    const identityCard = within(getIdentityCard());
    expect(identityCard.queryByText("Roles")).not.toBeInTheDocument();
    expect(identityCard.queryByText("View")).not.toBeInTheDocument();
    expect(identityCard.queryByRole("button", { name: "Rater" })).not.toBeInTheDocument();
    expect(identityCard.queryByRole("button", { name: "Admin" })).not.toBeInTheDocument();
  });

  it("renders role controls under the roles row for dual-role users", () => {
    authState.data = {
      ...authState.data!,
      roles: ["admin", "rater"],
    };

    render(<AppShell />);

    const identityCard = within(getIdentityCard());
    expect(identityCard.getByText("Roles")).toBeInTheDocument();
    expect(identityCard.queryByText("View")).not.toBeInTheDocument();
    expect(identityCard.getByRole("button", { name: "Rater" })).toBeInTheDocument();
    expect(identityCard.getByRole("button", { name: "Admin" })).toBeInTheDocument();

    navigateMock.mockClear();
    fireEvent.click(identityCard.getByRole("button", { name: "Admin" }));
    expect(navigateMock).toHaveBeenCalledWith({ to: "/admin" });
  });

  it("shows only the admin role chip for admin-only users", () => {
    mockLocation.pathname = "/admin";
    mockLocation.href = "/admin";
    authState.data = {
      ...authState.data!,
      roles: ["admin"],
    };

    render(<AppShell />);

    const identityCard = within(getIdentityCard());
    expect(identityCard.getByText("Roles")).toBeInTheDocument();
    expect(identityCard.queryByText("View")).not.toBeInTheDocument();
    expect(identityCard.queryByRole("button", { name: "Rater" })).not.toBeInTheDocument();
    expect(identityCard.getByRole("button", { name: "Admin" })).toBeInTheDocument();
  });

  it("lets admins save a pinned display timezone from the account area", async () => {
    authState.data = {
      ...authState.data!,
      roles: ["admin"],
      display_timezone: null,
    };

    render(<AppShell />);

    fireEvent.click(screen.getByRole("button", { name: "Edit admin time display timezone" }));
    fireEvent.click(screen.getByRole("radio", { name: /Pinned admin display timezone/i }));
    fireEvent.change(screen.getByPlaceholderText("Start typing an IANA timezone"), {
      target: { value: "UTC" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save preference" }));

    await waitFor(() => {
      expect(updateMyPreferencesMutateAsyncMock).toHaveBeenCalledWith({
        display_timezone: "UTC",
      });
    });
  });

  it("shows the Tutorial navigation item for rater tutorial routes", () => {
    mockLocation.pathname = "/tutorial/dashboard";
    mockLocation.search = { step: "dashboard_overview" };
    mockLocation.href = "/tutorial/dashboard?step=dashboard_overview";

    render(<AppShell />);

    expect(screen.getByRole("link", { name: "Tutorial" })).toHaveAttribute("href", "/tutorial");
    expect(screen.getByRole("link", { name: "ChatEHR Pre-op" })).toHaveAttribute("href", "/");
  });

  it("preserves the current workflow href on the Tutorial navigation link", () => {
    mockLocation.pathname = "/cases/CASE-1";
    mockLocation.search = { persona: "rater" };
    mockLocation.href = "/cases/CASE-1?persona=rater";
    mockLocation.state = {};

    render(<AppShell />);

    expect(screen.getByRole("link", { name: "Tutorial" })).toHaveAttribute(
      "data-state",
      JSON.stringify({ tutorialReturnHref: "/cases/CASE-1?persona=rater" }),
    );
  });

  it("does not show the Tutorial navigation item in admin mode", () => {
    mockLocation.pathname = "/admin";
    mockLocation.href = "/admin";
    authState.data = {
      ...authState.data!,
      roles: ["admin"],
    };

    render(<AppShell />);

    expect(screen.queryByRole("link", { name: "Tutorial" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "ChatEHR Pre-op" })).toHaveAttribute("href", "/admin");
  });

  it("uses the real sidebar bounds in the resize handle accessibility metadata", () => {
    render(<AppShell />);

    expect(screen.getByTestId("sidebar-resize-handle")).toHaveAttribute("aria-valuemin", "72");
    expect(screen.getByTestId("sidebar-resize-handle")).toHaveAttribute("aria-valuemax", "460");
  });
});
