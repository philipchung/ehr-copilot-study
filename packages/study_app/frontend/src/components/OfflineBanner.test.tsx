import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { ConnectivityProvider } from "../connectivityContext";
import type { ConnectivityQuality, ConnectivityQualityState } from "../hooks/useConnectivityQuality";
import { OfflineBanner } from "./OfflineBanner";

function connectivityState(quality: ConnectivityQuality): ConnectivityQualityState {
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

  return {
    quality,
    ...copy,
    consecutiveFailures: 0,
    lastLatencyMs: null,
    lastProbeAt: null,
    lastSuccessfulProbeAt: null,
    probe: vi.fn(),
    recentFailureCount: 0,
    recentProbeCount: 0,
    recentProbes: [],
    refresh: vi.fn(),
    serverReachable: copy.apiReachable,
    status: quality,
  };
}

function renderWithConnectivity(children: ReactNode, quality: ConnectivityQuality) {
  return render(
    <ConnectivityProvider value={connectivityState(quality)}>{children}</ConnectivityProvider>,
  );
}

describe("OfflineBanner", () => {
  it.each(["unknown", "online", "degraded"] as const)(
    "does not render for %s connectivity",
    (quality) => {
      renderWithConnectivity(<OfflineBanner />, quality);

      expect(screen.queryByText(/connection|online|checking/i)).not.toBeInTheDocument();
    },
  );

  it.each([
    ["server_unreachable", "Server unreachable"],
    ["offline", "Offline"],
  ] as const)("renders for %s connectivity", (quality, label) => {
    renderWithConnectivity(<OfflineBanner />, quality);

    expect(screen.getByText(new RegExp(`^${label}\\.`))).toBeInTheDocument();
  });
});
