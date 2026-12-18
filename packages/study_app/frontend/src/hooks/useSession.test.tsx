import { type ReactNode } from "react";

import { QueryClientProvider, type QueryClient, useQuery } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { queryKeys } from "../api/queryKeys";
import type { UserSummary } from "../api/types";
import { localBrowserStorage } from "../browserStorage";
import { SIDEBAR_DISPLAY_MODE_STORAGE_KEY, SIDEBAR_WIDTH_STORAGE_KEY } from "../sidebarLayout";
import { clearAllDraftCaches } from "../stores/draftCache";
import { createTestQueryClient } from "../test/queryClient";
import {
  resetSessionRefreshPolicyForTests,
  useLogin,
  useLogout,
  useRequireAuth,
} from "./useSession";

const clearClientSessionIdMock = vi.fn();
const setAuthenticatedClientUserIdMock = vi.fn();
const ensureClientIdentityMock = vi.fn(() => ({
  clientDeviceId: "device-test",
  clientSessionId: "session-test",
  authenticatedUserId: "00000000-0000-0000-0000-000000000001",
}));
const startNewClientIdentitySessionMock = vi.fn((_userId?: string | null) => ({
  clientDeviceId: "device-test",
  clientSessionId: "session-login",
  authenticatedUserId: "00000000-0000-0000-0000-000000000001",
}));
const drainDurableWorkflowSyncQueuesMock = vi.fn(async (_options?: unknown) => ({
  status: "idle",
}));
const flushTaskTimerEventQueueMock = vi.fn(async () => undefined);

vi.mock("../stores/clientIdentity", () => ({
  clearClientSessionId: (options?: { preserveAuthenticatedUserId?: boolean }) =>
    clearClientSessionIdMock(options),
  ensureClientIdentity: () => ensureClientIdentityMock(),
  setAuthenticatedClientUserId: (userId: string) => setAuthenticatedClientUserIdMock(userId),
  startNewClientIdentitySession: (userId?: string | null) =>
    startNewClientIdentitySessionMock(userId),
}));

vi.mock("../stores/workflowSyncQueue", () => ({
  drainDurableWorkflowSyncQueues: (options: unknown) =>
    drainDurableWorkflowSyncQueuesMock(options),
}));

vi.mock("../stores/taskTimerEventQueue", () => ({
  flushTaskTimerEventQueue: () => flushTaskTimerEventQueueMock(),
}));

vi.mock("../stores/draftCache", () => ({
  clearAllDraftCaches: vi.fn(async () => undefined),
}));

const cachedUser: UserSummary = {
  active_secondary_review_pool: false,
  display_name: "Rater A",
  email: "rater-a@example.test",
  force_password_reset: false,
  id: "00000000-0000-0000-0000-000000000001",
  is_active: true,
  roles: ["rater"],
  session_expires_at: null,
  display_timezone: null,
  study_clock_active: false,
  study_clock_available: false,
  study_clock_effective_now_utc: null,
  study_clock_real_now_utc: null,
  study_timezone: "America/Los_Angeles",
  username: "rater-a",
  weekly_rater_status_email_enabled: false,
};

function userWithSessionExpiry(expiresInMs: number): UserSummary {
  return {
    ...cachedUser,
    session_expires_at: new Date(Date.now() + expiresInMs).toISOString(),
  };
}

function createQueryClient() {
  return createTestQueryClient();
}

function createWrapper(queryClient: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  };
}

function useProtectedProbe(protectedQueryFn: () => Promise<string>) {
  const auth = useRequireAuth();
  const protectedQuery = useQuery({
    queryKey: ["protected-probe"],
    queryFn: protectedQueryFn,
    enabled: auth.isAuthenticated,
    retry: false,
  });
  return { auth, protectedQuery };
}

describe("useRequireAuth", () => {
  beforeEach(() => {
    clearClientSessionIdMock.mockClear();
    setAuthenticatedClientUserIdMock.mockClear();
    ensureClientIdentityMock.mockClear();
    startNewClientIdentitySessionMock.mockClear();
    drainDurableWorkflowSyncQueuesMock.mockClear();
    flushTaskTimerEventQueueMock.mockClear();
    vi.mocked(clearAllDraftCaches).mockClear();
    resetSessionRefreshPolicyForTests();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("clears stale cached auth on a 401 before protected queries can run", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ detail: "Unauthorized" }), {
        status: 401,
        headers: {
          "Content-Type": "application/json",
        },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const queryClient = createQueryClient();
    queryClient.setQueryData(queryKeys.auth.me(), cachedUser);
    const protectedQueryFn = vi.fn(async () => "ok");

    const { result } = renderHook(() => useProtectedProbe(protectedQueryFn), {
      wrapper: createWrapper(queryClient),
    });

    expect(result.current.auth.isLoading).toBe(true);
    expect(result.current.auth.isAuthenticated).toBe(false);

    await waitFor(() => {
      expect(result.current.auth.isLoading).toBe(false);
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(result.current.auth.isAuthenticated).toBe(false);
    expect(result.current.auth.isUnauthorized).toBe(true);
    expect(protectedQueryFn).not.toHaveBeenCalled();
    expect(clearClientSessionIdMock).toHaveBeenCalledWith({
      preserveAuthenticatedUserId: true,
    });
    expect(clearAllDraftCaches).not.toHaveBeenCalled();
  });

  it("re-enables protected queries after the first post-mount session check succeeds", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify(cachedUser), {
        status: 200,
        headers: {
          "Content-Type": "application/json",
        },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const queryClient = createQueryClient();
    queryClient.setQueryData(queryKeys.auth.me(), cachedUser);
    const protectedQueryFn = vi.fn(async () => "ok");

    const { result } = renderHook(() => useProtectedProbe(protectedQueryFn), {
      wrapper: createWrapper(queryClient),
    });

    expect(result.current.auth.isLoading).toBe(true);
    expect(result.current.auth.isAuthenticated).toBe(false);

    await waitFor(() => {
      expect(result.current.auth.isAuthenticated).toBe(true);
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(result.current.auth.isUnauthorized).toBe(false);
    expect(ensureClientIdentityMock).toHaveBeenCalled();
    expect(drainDurableWorkflowSyncQueuesMock).toHaveBeenCalledWith({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-test",
        authenticatedUserId: "00000000-0000-0000-0000-000000000001",
      },
      flushTimerQueue: expect.any(Function),
      mode: "background",
      reason: "session-verified",
    });
    await waitFor(() => {
      expect(protectedQueryFn).toHaveBeenCalledTimes(1);
    });
  });

  it("refreshes the session when visible and the absolute expiry is within 120 minutes", async () => {
    const nearExpiryUser = userWithSessionExpiry(119 * 60 * 1000);
    const refreshedUser = userWithSessionExpiry(12 * 60 * 60 * 1000);
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify(nearExpiryUser), {
          status: 200,
          headers: {
            "Content-Type": "application/json",
          },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify(refreshedUser), {
          status: 200,
          headers: {
            "Content-Type": "application/json",
          },
        }),
      );
    vi.stubGlobal("fetch", fetchMock);

    const queryClient = createQueryClient();
    renderHook(() => useRequireAuth(), {
      wrapper: createWrapper(queryClient),
    });

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(2);
    });

    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/auth/refresh",
      expect.objectContaining({ method: "POST" }),
    );
    expect(queryClient.getQueryData(queryKeys.auth.me())).toEqual(refreshedUser);
  });

  it("does not immediately refresh again when the refreshed expiry remains inside the threshold", async () => {
    const nearExpiryUser = userWithSessionExpiry(119 * 60 * 1000);
    const refreshedNearExpiryUser = {
      ...nearExpiryUser,
      display_name: "Recently Refreshed Rater",
    };
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify(nearExpiryUser), {
          status: 200,
          headers: {
            "Content-Type": "application/json",
          },
        }),
      )
      .mockResolvedValue(
        new Response(JSON.stringify(refreshedNearExpiryUser), {
          status: 200,
          headers: {
            "Content-Type": "application/json",
          },
        }),
      );
    vi.stubGlobal("fetch", fetchMock);

    const queryClient = createQueryClient();
    renderHook(() => useRequireAuth(), {
      wrapper: createWrapper(queryClient),
    });

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(2);
    });

    await new Promise((resolve) => window.setTimeout(resolve, 50));

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(queryClient.getQueryData(queryKeys.auth.me())).toEqual(refreshedNearExpiryUser);
  });

  it("does not refresh while the absolute expiry remains outside the 120 minute window", async () => {
    const farExpiryUser = userWithSessionExpiry(121 * 60 * 1000);
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify(farExpiryUser), {
        status: 200,
        headers: {
          "Content-Type": "application/json",
        },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const queryClient = createQueryClient();
    renderHook(() => useRequireAuth(), {
      wrapper: createWrapper(queryClient),
    });

    await waitFor(() => {
      expect(queryClient.getQueryData(queryKeys.auth.me())).toEqual(farExpiryUser);
    });

    window.dispatchEvent(new Event("focus"));

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("marks auth unauthorized on refresh 401 without clearing IndexedDB draft caches", async () => {
    const nearExpiryUser = userWithSessionExpiry(119 * 60 * 1000);
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify(nearExpiryUser), {
          status: 200,
          headers: {
            "Content-Type": "application/json",
          },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Authentication required" }), {
          status: 401,
          headers: {
            "Content-Type": "application/json",
          },
        }),
      );
    vi.stubGlobal("fetch", fetchMock);

    const queryClient = createQueryClient();
    const { result } = renderHook(() => useRequireAuth(), {
      wrapper: createWrapper(queryClient),
    });

    await waitFor(() => {
      expect(result.current.isUnauthorized).toBe(true);
    });

    expect(queryClient.getQueryData(queryKeys.auth.me())).toBeNull();
    expect(clearClientSessionIdMock).toHaveBeenCalledWith({
      preserveAuthenticatedUserId: true,
    });
    expect(clearAllDraftCaches).not.toHaveBeenCalled();
  });
});

describe("useLogin", () => {
  beforeEach(() => {
    clearClientSessionIdMock.mockClear();
    setAuthenticatedClientUserIdMock.mockClear();
    ensureClientIdentityMock.mockClear();
    startNewClientIdentitySessionMock.mockClear();
    drainDurableWorkflowSyncQueuesMock.mockClear();
    flushTaskTimerEventQueueMock.mockClear();
    vi.mocked(clearAllDraftCaches).mockClear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("starts a new client session and scans pending work after login", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify(cachedUser), {
        status: 200,
        headers: {
          "Content-Type": "application/json",
        },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const queryClient = createQueryClient();
    const { result } = renderHook(() => useLogin(), {
      wrapper: createWrapper(queryClient),
    });

    await act(async () => {
      await result.current.mutateAsync({ username: "rater-a", password: "secret" });
    });

    expect(startNewClientIdentitySessionMock).toHaveBeenCalledTimes(1);
    expect(startNewClientIdentitySessionMock).toHaveBeenCalledWith(cachedUser.id);
    expect(drainDurableWorkflowSyncQueuesMock).toHaveBeenCalledWith({
      clientIdentity: {
        clientDeviceId: "device-test",
        clientSessionId: "session-login",
        authenticatedUserId: "00000000-0000-0000-0000-000000000001",
      },
      flushTimerQueue: expect.any(Function),
      mode: "background",
      reason: "login",
    });
    expect(queryClient.getQueryData(queryKeys.auth.me())).toEqual(cachedUser);
    expect(clearAllDraftCaches).not.toHaveBeenCalled();
  });
});

describe("useLogout", () => {
  beforeEach(() => {
    clearClientSessionIdMock.mockClear();
    setAuthenticatedClientUserIdMock.mockClear();
    ensureClientIdentityMock.mockClear();
    startNewClientIdentitySessionMock.mockClear();
    drainDurableWorkflowSyncQueuesMock.mockClear();
    flushTaskTimerEventQueueMock.mockClear();
    vi.mocked(clearAllDraftCaches).mockClear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.mocked(clearAllDraftCaches).mockClear();
    window.sessionStorage.clear();
  });

  it("clears persisted sidebar and workflow session state on logout", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    window.sessionStorage.setItem(SIDEBAR_DISPLAY_MODE_STORAGE_KEY, "compact");
    window.sessionStorage.setItem(SIDEBAR_WIDTH_STORAGE_KEY, "320");
    window.sessionStorage.setItem("study-app:workflow-ui:v1:task-detail:global", '{"helpOpen":true}');
    localBrowserStorage.setJson("study-app:drawer:reviewer-task-help", true);

    const queryClient = createQueryClient();
    const { result } = renderHook(() => useLogout(), {
      wrapper: createWrapper(queryClient),
    });

    await act(async () => {
      await result.current.mutateAsync();
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(window.sessionStorage.getItem(SIDEBAR_DISPLAY_MODE_STORAGE_KEY)).toBeNull();
    expect(window.sessionStorage.getItem(SIDEBAR_WIDTH_STORAGE_KEY)).toBeNull();
    expect(window.sessionStorage.getItem("study-app:workflow-ui:v1:task-detail:global")).toBeNull();
    expect(localBrowserStorage.getJson("study-app:drawer:reviewer-task-help")).toBeNull();
    expect(clearClientSessionIdMock).toHaveBeenCalledWith(undefined);
    expect(clearAllDraftCaches).not.toHaveBeenCalled();
  });
});
