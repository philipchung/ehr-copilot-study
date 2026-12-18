import { act, fireEvent, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  CONNECTIVITY_QUALITY_DEFAULTS,
  useConnectivityQuality,
  type ConnectivityQualityStatus,
} from "./useConnectivityQuality";

describe("useConnectivityQuality", () => {
  const originalFetch = globalThis.fetch;

  const setNavigatorOnline = (value: boolean) => {
    Object.defineProperty(navigator, "onLine", {
      configurable: true,
      value,
    });
  };

  const mockFetchResponse = (ok: boolean, status = ok ? 200 : 503) => {
    vi.mocked(globalThis.fetch).mockResolvedValue(
      new Response(JSON.stringify({ status: ok ? "ok" : "unavailable" }), {
        status,
      }),
    );
  };

  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-05-18T12:00:00.000Z"));
    globalThis.fetch = vi.fn();
    setNavigatorOnline(true);
  });

  afterEach(() => {
    vi.useRealTimers();
    globalThis.fetch = originalFetch;
    setNavigatorOnline(true);
  });

  it("starts unknown and records a successful immediate health probe as online", async () => {
    mockFetchResponse(true);

    const { result, unmount } = renderHook(() => useConnectivityQuality());

    expect(result.current.status).toBe("unknown");

    await act(async () => {
      await Promise.resolve();
    });

    expect(globalThis.fetch).toHaveBeenCalledWith("/api/health/readiness", {
      cache: "no-store",
      signal: expect.any(AbortSignal),
    });
    expect(result.current.status).toBe("online");
    expect(result.current.browserOnline).toBe(true);
    expect(result.current.serverReachable).toBe(true);
    expect(result.current.consecutiveFailures).toBe(0);
    expect(result.current.recentProbes).toHaveLength(1);
    expect(result.current.recentProbes[0]?.readinessStatus).toBe("ok");

    unmount();
  });

  it("reports offline from navigator state and skips health probes until the online event", async () => {
    setNavigatorOnline(false);
    mockFetchResponse(true);

    const { result, unmount } = renderHook(() => useConnectivityQuality());

    await act(async () => {
      await Promise.resolve();
    });

    expect(result.current.status).toBe("offline");
    expect(globalThis.fetch).not.toHaveBeenCalled();

    setNavigatorOnline(true);
    await act(async () => {
      fireEvent.online(window);
      await Promise.resolve();
    });

    expect(result.current.status).toBe("online");
    expect(globalThis.fetch).toHaveBeenCalledTimes(1);

    unmount();
  });

  it("classifies intermittent failures as degraded and repeated failures as server unreachable", async () => {
    const statuses: ConnectivityQualityStatus[] = [];
    vi.mocked(globalThis.fetch)
      .mockResolvedValueOnce({ ok: true, status: 200 } as Response)
      .mockRejectedValueOnce(new TypeError("network error"))
      .mockRejectedValueOnce(new TypeError("network error"));

    const { result, unmount } = renderHook(() =>
      useConnectivityQuality({
        intervalMs: 1_000,
        serverUnreachableFailureThreshold: 2,
      }),
    );

    await act(async () => {
      await Promise.resolve();
    });
    statuses.push(result.current.status);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });
    statuses.push(result.current.status);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });
    statuses.push(result.current.status);

    expect(statuses).toEqual(["online", "degraded", "server_unreachable"]);
    expect(result.current.consecutiveFailures).toBe(2);
    expect(result.current.serverReachable).toBe(false);

    unmount();
  });

  it("marks slow successful probes as degraded", async () => {
    vi.mocked(globalThis.fetch).mockImplementation(
      () =>
        new Promise((resolve) => {
          window.setTimeout(() => {
            resolve({ ok: true, status: 200 } as Response);
          }, 200);
        }),
    );

    const { result, unmount } = renderHook(() =>
      useConnectivityQuality({
        slowLatencyMs: 100,
        timeoutMs: 1_000,
      }),
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(200);
    });

    expect(result.current.status).toBe("degraded");
    expect(result.current.serverReachable).toBe(true);
    expect(result.current.lastLatencyMs).toBeGreaterThanOrEqual(100);

    unmount();
  });

  it("marks readiness degraded responses as degraded even when the HTTP request succeeds", async () => {
    vi.mocked(globalThis.fetch).mockResolvedValue(
      new Response(JSON.stringify({ status: "degraded" }), {
        status: 200,
      }),
    );

    const { result, unmount } = renderHook(() => useConnectivityQuality());

    await act(async () => {
      await Promise.resolve();
    });

    expect(result.current.status).toBe("degraded");
    expect(result.current.serverReachable).toBe(true);
    expect(result.current.recentProbes[0]?.readinessStatus).toBe("degraded");

    unmount();
  });

  it("marks readiness unavailable responses as server unreachable without waiting for repeated probes", async () => {
    vi.mocked(globalThis.fetch).mockResolvedValue(
      new Response(JSON.stringify({ status: "unavailable" }), {
        status: 503,
      }),
    );

    const { result, unmount } = renderHook(() => useConnectivityQuality());

    await act(async () => {
      await Promise.resolve();
    });

    expect(result.current.status).toBe("server_unreachable");
    expect(result.current.serverReachable).toBe(false);
    expect(result.current.recentProbes[0]?.readinessStatus).toBe("unavailable");

    unmount();
  });

  it("recovers to online after a fast success with fewer than two recent failures", async () => {
    vi.mocked(globalThis.fetch)
      .mockResolvedValueOnce({ ok: true, status: 200 } as Response)
      .mockRejectedValueOnce(new TypeError("network error"))
      .mockResolvedValueOnce({ ok: true, status: 200 } as Response);

    const { result, unmount } = renderHook(() =>
      useConnectivityQuality({
        intervalMs: 1_000,
        serverUnreachableFailureThreshold: 3,
      }),
    );

    await act(async () => {
      await Promise.resolve();
    });
    expect(result.current.status).toBe("online");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });
    expect(result.current.status).toBe("degraded");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });
    expect(result.current.status).toBe("online");
    expect(result.current.recentFailureCount).toBe(1);

    unmount();
  });

  it("keeps fast successful probes degraded after repeated recent failures", async () => {
    vi.mocked(globalThis.fetch)
      .mockResolvedValueOnce({ ok: true, status: 200 } as Response)
      .mockRejectedValueOnce(new TypeError("network error"))
      .mockResolvedValueOnce({ ok: true, status: 200 } as Response)
      .mockRejectedValueOnce(new TypeError("network error"))
      .mockResolvedValueOnce({ ok: true, status: 200 } as Response);

    const { result, unmount } = renderHook(() =>
      useConnectivityQuality({
        intervalMs: 1_000,
        serverUnreachableFailureThreshold: 3,
      }),
    );

    await act(async () => {
      await Promise.resolve();
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });

    expect(result.current.status).toBe("degraded");
    expect(result.current.serverReachable).toBe(true);
    expect(result.current.recentFailureCount).toBe(
      CONNECTIVITY_QUALITY_DEFAULTS.degradedRecentFailureThreshold,
    );

    unmount();
  });

  it("runs immediate probes on focus and every 30 seconds while enabled", async () => {
    mockFetchResponse(true);

    const { unmount } = renderHook(() => useConnectivityQuality());

    await act(async () => {
      await Promise.resolve();
    });

    expect(globalThis.fetch).toHaveBeenCalledTimes(1);

    await act(async () => {
      fireEvent.focus(window);
      await Promise.resolve();
    });

    expect(globalThis.fetch).toHaveBeenCalledTimes(2);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(CONNECTIVITY_QUALITY_DEFAULTS.intervalMs);
    });

    expect(globalThis.fetch).toHaveBeenCalledTimes(3);

    unmount();
  });

  it("aborts timed out probes and keeps only the configured rolling window", async () => {
    vi.mocked(globalThis.fetch).mockImplementation(
      (_input: RequestInfo | URL, init?: RequestInit) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            reject(new DOMException("Timed out", "AbortError"));
          });
        }),
    );

    const { result, unmount } = renderHook(() =>
      useConnectivityQuality({
        intervalMs: 1_000,
        rollingWindowSize: 2,
        timeoutMs: 250,
      }),
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });

    expect(result.current.recentProbes).toHaveLength(1);
    expect(result.current.recentProbes[0]).toMatchObject({
      ok: false,
      readinessStatus: null,
      statusCode: null,
      timedOut: true,
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
      await vi.advanceTimersByTimeAsync(250);
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
      await vi.advanceTimersByTimeAsync(250);
    });

    expect(result.current.recentProbes).toHaveLength(2);
    expect(result.current.status).toBe("server_unreachable");

    unmount();
  });

  it("aborts an in-flight probe on unmount and ignores the aborted result", async () => {
    let probeSignal: AbortSignal | undefined;
    vi.mocked(globalThis.fetch).mockImplementation(
      (_input: RequestInfo | URL, init?: RequestInit) =>
        new Promise((_resolve, reject) => {
          probeSignal = init?.signal ?? undefined;
          init?.signal?.addEventListener("abort", () => {
            reject(new DOMException("Unmounted", "AbortError"));
          });
        }),
    );

    const { result, unmount } = renderHook(() => useConnectivityQuality());

    await act(async () => {
      await Promise.resolve();
    });

    expect(result.current.recentProbes).toHaveLength(0);
    expect(probeSignal?.aborted).toBe(false);

    unmount();

    await act(async () => {
      await Promise.resolve();
    });

    expect(probeSignal?.aborted).toBe(true);
  });

  it("does not probe while disabled", async () => {
    mockFetchResponse(true);

    const { result, unmount } = renderHook(() => useConnectivityQuality({ enabled: false }));

    await act(async () => {
      await vi.advanceTimersByTimeAsync(CONNECTIVITY_QUALITY_DEFAULTS.intervalMs);
      await result.current.probe();
    });

    expect(result.current.status).toBe("unknown");
    expect(globalThis.fetch).not.toHaveBeenCalled();

    unmount();
  });
});
