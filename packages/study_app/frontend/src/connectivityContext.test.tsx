import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ConnectivityProvider, useConnectivity } from "./connectivityContext";

describe("ConnectivityProvider", () => {
  const originalFetch = globalThis.fetch;

  const setNavigatorOnline = (value: boolean) => {
    Object.defineProperty(navigator, "onLine", {
      configurable: true,
      value,
    });
  };

  beforeEach(() => {
    vi.useFakeTimers();
    globalThis.fetch = vi.fn();
    setNavigatorOnline(true);
  });

  afterEach(() => {
    vi.useRealTimers();
    globalThis.fetch = originalFetch;
    setNavigatorOnline(true);
  });

  it("provides connectivity quality state to descendants", () => {
    const wrapper = ({ children }: { children: ReactNode }) => (
      <ConnectivityProvider options={{ enabled: false }}>{children}</ConnectivityProvider>
    );

    const { result, unmount } = renderHook(() => useConnectivity(), { wrapper });

    expect(result.current.status).toBe("unknown");
    expect(result.current.browserOnline).toBe(true);
    expect(result.current.refresh).toEqual(expect.any(Function));
    expect(globalThis.fetch).not.toHaveBeenCalled();

    unmount();
  });

  it("requires useConnectivity to be rendered under ConnectivityProvider", () => {
    expect(() => renderHook(() => useConnectivity())).toThrow(
      "useConnectivity must be used within a ConnectivityProvider.",
    );
  });
});
