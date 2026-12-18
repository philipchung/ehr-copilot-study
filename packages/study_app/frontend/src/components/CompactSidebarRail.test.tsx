import { fireEvent, render, screen } from "@testing-library/react";
import type { ComponentProps, ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { CompactSidebarRail } from "./CompactSidebarRail";
import { ConnectivityProvider } from "../connectivityContext";
import type { ConnectivityQuality, ConnectivityQualityState } from "../hooks/useConnectivityQuality";

vi.mock("@tanstack/react-router", () => ({
  Link: (props: {
    to: string;
    children: ReactNode;
    className?: string;
    title?: string;
    onClick?: () => void;
    state?: unknown;
    "aria-current"?: boolean | "true" | "false" | "page" | "location" | "step" | "date" | "time";
  }) => (
    <a
      href={props.to}
      className={props.className}
      title={props.title}
      aria-current={props["aria-current"]}
      onClick={props.onClick}
    >
      {props.children}
    </a>
  ),
}));

const navigationItems = [
  {
    id: "dashboard",
    label: "Task Dashboard",
    to: "/",
    matches: (pathname: string) => pathname === "/",
    children: [
      {
        id: "new-case",
        label: "New Case",
        to: "/cases/new",
        matches: (pathname: string) => pathname === "/cases/new",
      },
    ],
  },
];

const identityRows = [
  { label: "Name", value: "Test User" },
  { label: "Username", value: "tester" },
];

function connectivityState(
  quality: ConnectivityQuality,
  overrides: Partial<ConnectivityQualityState> = {},
): ConnectivityQualityState {
  const copy = {
    unknown: {
      label: "Checking",
      description: "Checking connection to the study server.",
      browserOnline: true,
      apiReachable: null,
    },
    online: {
      label: "Online",
      description: "Connected to the study server.",
      browserOnline: true,
      apiReachable: true,
    },
    degraded: {
      label: "Slow connection",
      description: "Connected to the study server, but recent checks are slow or unreliable.",
      browserOnline: true,
      apiReachable: true,
    },
    server_unreachable: {
      label: "Server unreachable",
      description: "Your browser is online, but the study server cannot be reached.",
      browserOnline: true,
      apiReachable: false,
    },
    offline: {
      label: "Offline",
      description: "Your browser reports no internet connection.",
      browserOnline: false,
      apiReachable: false,
    },
  }[quality];
  const base: ConnectivityQualityState = {
    quality,
    ...copy,
    lastProbeAt: null,
    lastSuccessfulProbeAt: null,
    lastLatencyMs: null,
    recentFailureCount: 0,
    recentProbeCount: 0,
    refresh: vi.fn(),
    probe: vi.fn(),
    status: quality,
    serverReachable: copy.apiReachable,
    consecutiveFailures: 0,
    recentProbes: [],
  };
  return { ...base, ...overrides };
}

function TestCompactSidebarRail({
  connectivity = connectivityState("online"),
  ...props
}: ComponentProps<typeof CompactSidebarRail> & {
  connectivity?: ConnectivityQualityState;
}) {
  return (
    <ConnectivityProvider value={connectivity}>
      <CompactSidebarRail {...props} />
    </ConnectivityProvider>
  );
}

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

describe("CompactSidebarRail", () => {
  it.each([
    ["unknown", "Checking", "is-checking"],
    ["online", "Online", "is-online"],
    ["degraded", "Slow connection", "is-degraded"],
    ["server_unreachable", "Server unreachable", "is-server-unreachable"],
    ["offline", "Offline", "is-offline"],
  ] as const)("renders %s connectivity status on the compact rail", (quality, label, className) => {
    render(
      <TestCompactSidebarRail
        brandTo="/"
        connectivity={connectivityState(quality)}
        navigationItems={navigationItems}
        pathname="/"
        identityRows={identityRows}
        theme="dark"
        onToggleTheme={vi.fn()}
        onChangePassword={vi.fn()}
        onSignOut={vi.fn()}
        onExpand={vi.fn()}
        workflowPanels={{}}
      />,
    );

    const status = screen.getByLabelText(new RegExp(`Connectivity status: ${label}`));
    expect(status).toHaveClass(className);
    expect(status).toHaveAttribute("title", connectivityState(quality).description);
  });

  it("shows workflow icons only when workflow panels are available", () => {
    const onExpand = vi.fn();
    const onChangePassword = vi.fn();
    const onSignOut = vi.fn();
    const onToggleTheme = vi.fn();
    const { rerender } = render(
      <TestCompactSidebarRail
        brandTo="/"
        connectivity={connectivityState("online")}
        navigationItems={navigationItems}
        pathname="/"
        identityRows={identityRows}
        theme="dark"
        onToggleTheme={onToggleTheme}
        onChangePassword={onChangePassword}
        onSignOut={onSignOut}
        onExpand={onExpand}
        workflowPanels={{}}
      />,
    );

    expect(screen.getByTestId("compact-rail-navigation")).toBeInTheDocument();
    expect(screen.getByTestId("compact-rail-account")).toBeInTheDocument();
    expect(screen.queryByTestId("compact-rail-case-info")).not.toBeInTheDocument();
    expect(screen.queryByTestId("compact-rail-timer")).not.toBeInTheDocument();
    expect(compactRailMiddleTestIds()).toEqual([
      "compact-rail-account",
      "compact-rail-navigation",
    ]);

    rerender(
      <TestCompactSidebarRail
        brandTo="/"
        connectivity={connectivityState("online")}
        navigationItems={navigationItems}
        pathname="/cases/CASE-1"
        identityRows={identityRows}
        theme="dark"
        onToggleTheme={onToggleTheme}
        onChangePassword={onChangePassword}
        onSignOut={onSignOut}
        onExpand={onExpand}
        workflowPanels={{
          caseInfo: <div>Case info panel</div>,
          timer: <div>Timer panel</div>,
        }}
      />,
    );

    expect(screen.getByTestId("compact-rail-case-info")).toBeInTheDocument();
    expect(screen.getByTestId("compact-rail-timer")).toBeInTheDocument();
    expect(compactRailMiddleTestIds()).toEqual([
      "compact-rail-account",
      "compact-rail-case-info",
      "compact-rail-timer",
      "compact-rail-navigation",
    ]);
  });

  it("keeps theme and sign-out actions directly accessible", () => {
    const onExpand = vi.fn();
    const onChangePassword = vi.fn();
    const onSignOut = vi.fn();
    const onToggleTheme = vi.fn();
    render(
      <TestCompactSidebarRail
        brandTo="/"
        connectivity={connectivityState("online")}
        navigationItems={navigationItems}
        pathname="/"
        identityRows={identityRows}
        theme="dark"
        onToggleTheme={onToggleTheme}
        onChangePassword={onChangePassword}
        onSignOut={onSignOut}
        onExpand={onExpand}
        workflowPanels={{}}
      />,
    );

    fireEvent.click(screen.getByTestId("compact-rail-theme-button"));
    fireEvent.click(screen.getByTestId("compact-rail-change-password"));
    fireEvent.click(screen.getByTestId("compact-rail-sign-out"));
    fireEvent.click(screen.getByTestId("compact-rail-expand-button"));

    expect(onToggleTheme).toHaveBeenCalledTimes(1);
    expect(onChangePassword).toHaveBeenCalledTimes(1);
    expect(onSignOut).toHaveBeenCalledTimes(1);
    expect(onExpand).toHaveBeenCalledTimes(1);
  });

  it("uses a dedicated scoped account card inside the compact rail popover", () => {
    const onExpand = vi.fn();
    const onChangePassword = vi.fn();
    const onSignOut = vi.fn();
    const onToggleTheme = vi.fn();
    render(
      <TestCompactSidebarRail
        brandTo="/"
        connectivity={connectivityState("online")}
        navigationItems={navigationItems}
        pathname="/"
        identityRows={identityRows}
        theme="dark"
        onToggleTheme={onToggleTheme}
        onChangePassword={onChangePassword}
        onSignOut={onSignOut}
        onExpand={onExpand}
        workflowPanels={{}}
      />,
    );

    fireEvent.click(screen.getByTestId("compact-rail-account"));
    expect(screen.getByText("User Identity").closest(".compact-rail-account-card")).toBeInTheDocument();
  });

  it("clears workflow popovers when workflow surfaces disappear or the route changes", () => {
    const onExpand = vi.fn();
    const onChangePassword = vi.fn();
    const onSignOut = vi.fn();
    const onToggleTheme = vi.fn();
    const { rerender } = render(
      <TestCompactSidebarRail
        brandTo="/"
        connectivity={connectivityState("online")}
        navigationItems={navigationItems}
        pathname="/cases/CASE-1"
        identityRows={identityRows}
        theme="dark"
        onToggleTheme={onToggleTheme}
        onChangePassword={onChangePassword}
        onSignOut={onSignOut}
        onExpand={onExpand}
        workflowPanels={{
          caseInfo: <div>Case info panel</div>,
          timer: <div>Timer panel</div>,
        }}
      />,
    );

    fireEvent.click(screen.getByTestId("compact-rail-case-info"));
    expect(screen.getByRole("dialog", { name: "Case info" })).toBeInTheDocument();

    rerender(
      <TestCompactSidebarRail
        brandTo="/"
        connectivity={connectivityState("online")}
        navigationItems={navigationItems}
        pathname="/"
        identityRows={identityRows}
        theme="dark"
        onToggleTheme={onToggleTheme}
        onChangePassword={onChangePassword}
        onSignOut={onSignOut}
        onExpand={onExpand}
        workflowPanels={{}}
      />,
    );

    expect(screen.queryByRole("dialog", { name: "Case info" })).not.toBeInTheDocument();
    expect(screen.queryByTestId("compact-rail-case-info")).not.toBeInTheDocument();
    expect(screen.queryByTestId("compact-rail-timer")).not.toBeInTheDocument();
  });

  it("closes navigation when a nav link is activated", () => {
    const onExpand = vi.fn();
    const onChangePassword = vi.fn();
    const onSignOut = vi.fn();
    const onToggleTheme = vi.fn();
    render(
      <TestCompactSidebarRail
        brandTo="/"
        connectivity={connectivityState("online")}
        navigationItems={navigationItems}
        pathname="/"
        identityRows={identityRows}
        theme="dark"
        onToggleTheme={onToggleTheme}
        onChangePassword={onChangePassword}
        onSignOut={onSignOut}
        onExpand={onExpand}
        workflowPanels={{}}
      />,
    );

    fireEvent.click(screen.getByTestId("compact-rail-navigation"));
    expect(screen.getByRole("dialog", { name: "Navigation" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("link", { name: "Task Dashboard" }));
    expect(screen.queryByRole("dialog", { name: "Navigation" })).not.toBeInTheDocument();
  });

  it("renders disabled navigation items as buttons and forwards their click handlers", () => {
    const onSelect = vi.fn();
    render(
      <TestCompactSidebarRail
        brandTo="/"
        connectivity={connectivityState("online")}
        navigationItems={[
          {
            ...navigationItems[0],
            children: [
              {
                id: "new-case",
                label: "New Case",
                to: "/cases/new",
                disabled: true,
                onSelect,
                matches: (pathname: string) => pathname === "/cases/new",
              },
            ],
          },
        ]}
        pathname="/"
        identityRows={identityRows}
        theme="dark"
        onToggleTheme={vi.fn()}
        onChangePassword={vi.fn()}
        onSignOut={vi.fn()}
        onExpand={vi.fn()}
        workflowPanels={{}}
      />,
    );

    fireEvent.click(screen.getByTestId("compact-rail-navigation"));
    fireEvent.click(screen.getByRole("button", { name: "New Case" }));

    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog", { name: "Navigation" })).not.toBeInTheDocument();
  });

  it("links the brand icon to the dashboard for the active context", () => {
    const onExpand = vi.fn();
    const onChangePassword = vi.fn();
    const onSignOut = vi.fn();
    const onToggleTheme = vi.fn();
    render(
      <TestCompactSidebarRail
        brandTo="/admin"
        connectivity={connectivityState("online")}
        navigationItems={navigationItems}
        pathname="/admin/cases"
        identityRows={identityRows}
        theme="dark"
        onToggleTheme={onToggleTheme}
        onChangePassword={onChangePassword}
        onSignOut={onSignOut}
        onExpand={onExpand}
        workflowPanels={{}}
      />,
    );

    expect(screen.getByRole("link", { name: "ChatEHR Pre-op" })).toHaveAttribute("href", "/admin");
  });
});
