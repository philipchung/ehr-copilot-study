import { fireEvent, render, screen } from "@testing-library/react";
import type { ComponentProps, ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { MobileTopRail } from "./MobileTopRail";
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
    "aria-label"?: string;
  }) => (
    <a
      href={props.to}
      className={props.className}
      title={props.title}
      aria-current={props["aria-current"]}
      aria-label={props["aria-label"]}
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

function TestMobileTopRail({
  connectivity = connectivityState("online"),
  ...props
}: ComponentProps<typeof MobileTopRail> & {
  connectivity?: ConnectivityQualityState;
}) {
  return (
    <ConnectivityProvider value={connectivity}>
      <MobileTopRail {...props} />
    </ConnectivityProvider>
  );
}

describe("MobileTopRail", () => {
  it.each([
    ["unknown", "Checking", "is-checking"],
    ["online", "Online", "is-online"],
    ["degraded", "Slow connection", "is-degraded"],
    ["server_unreachable", "Server unreachable", "is-server-unreachable"],
    ["offline", "Offline", "is-offline"],
  ] as const)("renders %s connectivity status in the top rail", (quality, label, className) => {
    render(
      <TestMobileTopRail
        brandTitle="Open Task Dashboard"
        brandTo="/"
        connectivity={connectivityState(quality)}
        identityRows={identityRows}
        navigationItems={navigationItems}
        onChangePassword={vi.fn()}
        onSignOut={vi.fn()}
        onToggleTheme={vi.fn()}
        pathname="/"
        theme="dark"
        workflowPanels={{}}
      />,
    );

    const status = screen.getByLabelText(new RegExp(`Connectivity status: ${label}`));
    expect(status).toHaveTextContent(label);
    expect(status).toHaveClass(className);
    expect(status).toHaveAttribute("title", connectivityState(quality).description);
  });

  it("renders the requested three-item top rail and opens navigation from the centered menu", () => {
    render(
      <TestMobileTopRail
        brandTitle="Open Task Dashboard"
        brandTo="/"
        identityRows={identityRows}
        navigationItems={navigationItems}
        onChangePassword={vi.fn()}
        onSignOut={vi.fn()}
        onToggleTheme={vi.fn()}
        pathname="/"
        theme="dark"
        workflowPanels={{}}
      />,
    );

    expect(screen.getByTestId("mobile-top-rail")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "ChatEHR Pre-op" })).toHaveAttribute("href", "/");
    expect(screen.getByText("Online")).toBeInTheDocument();
    expect(screen.getByTestId("mobile-top-rail-navigation")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("mobile-top-rail-navigation"));

    expect(screen.getByRole("dialog", { name: "Open navigation menu" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Task Dashboard" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "New Case" })).toBeInTheDocument();
    expect(screen.getByText("User Identity")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /switch to light mode/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /reset password/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /sign out/i })).toBeInTheDocument();
  });

  it("shows workflow panels inside the menu and closes the menu when the route changes", () => {
    const { rerender } = render(
      <TestMobileTopRail
        brandTitle="Open Task Dashboard"
        brandTo="/"
        identityRows={identityRows}
        navigationItems={navigationItems}
        onChangePassword={vi.fn()}
        onSignOut={vi.fn()}
        onToggleTheme={vi.fn()}
        pathname="/cases/CASE-1"
        theme="light"
        workflowPanels={{
          caseInfo: <div>Case info panel</div>,
          timer: <div>Timer panel</div>,
        }}
      />,
    );

    fireEvent.click(screen.getByTestId("mobile-top-rail-navigation"));
    expect(screen.getByText("Case info panel")).toBeInTheDocument();
    expect(screen.getByText("Timer panel")).toBeInTheDocument();

    rerender(
      <TestMobileTopRail
        brandTitle="Open Task Dashboard"
        brandTo="/"
        identityRows={identityRows}
        navigationItems={navigationItems}
        onChangePassword={vi.fn()}
        onSignOut={vi.fn()}
        onToggleTheme={vi.fn()}
        pathname="/"
        theme="light"
        workflowPanels={{}}
      />,
    );

    expect(screen.queryByRole("dialog", { name: "Open navigation menu" })).not.toBeInTheDocument();
  });

  it("renders disabled navigation items as buttons and forwards their click handlers", () => {
    const onSelect = vi.fn();
    render(
      <TestMobileTopRail
        brandTitle="Open Task Dashboard"
        brandTo="/"
        identityRows={identityRows}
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
        onChangePassword={vi.fn()}
        onSignOut={vi.fn()}
        onToggleTheme={vi.fn()}
        pathname="/"
        theme="light"
        workflowPanels={{}}
      />,
    );

    fireEvent.click(screen.getByTestId("mobile-top-rail-navigation"));
    fireEvent.click(screen.getByRole("button", { name: "New Case" }));

    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog", { name: "Open navigation menu" })).not.toBeInTheDocument();
  });
});
