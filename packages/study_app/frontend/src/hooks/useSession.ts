import { useEffect, useRef } from "react";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { clearAdminPageSessionState } from "../pages/admin/workspace/searchState";
import { ApiError } from "../api/client";
import { queryKeys } from "../api/queryKeys";
import { clearAppViewMode } from "../appViewMode";
import {
  UserSummary,
  changePassword as changePasswordRequest,
  forgotPassword as forgotPasswordRequest,
  getMe,
  login,
  logout,
  refreshSession,
  resetPasswordWithToken as resetPasswordWithTokenRequest,
  updateMyPreferences as updateMyPreferencesRequest,
} from "../api/authSession";
import { clearSidebarDisplayMode, clearSidebarWidth } from "../sidebarLayout";
import { stableJsonEqual } from "../stableJson";
import {
  clearClientSessionId,
  ensureClientIdentity,
  setAuthenticatedClientUserId,
  startNewClientIdentitySession,
} from "../stores/clientIdentity";
import { flushTaskTimerEventQueue } from "../stores/taskTimerEventQueue";
import {
  drainDurableWorkflowSyncQueues,
  type WorkflowSyncDrainReason,
} from "../stores/workflowSyncQueue";
import { clearWorkflowNotice } from "../workflowNotices";
import { clearAllWorkflowUiState } from "../pages/workflows/components/shared/workflowUiState";

const SESSION_REFRESH_THRESHOLD_MS = 120 * 60 * 1000;
const SESSION_REFRESH_COOLDOWN_MS = 60 * 1000;
let sessionRefreshInFlight: Promise<UserSummary | null> | null = null;
let lastSessionRefreshAtMs = 0;

export function resetSessionRefreshPolicyForTests() {
  sessionRefreshInFlight = null;
  lastSessionRefreshAtMs = 0;
}

async function drainDurableSync(reason: WorkflowSyncDrainReason) {
  const clientIdentity = ensureClientIdentity();
  return drainDurableWorkflowSyncQueues({
    clientIdentity,
    flushTimerQueue: flushTaskTimerEventQueue,
    mode: "background",
    reason,
  });
}

async function getVerifiedSessionUser() {
  try {
    const user = await getMe();
    setAuthenticatedClientUserId(user.id);
    void drainDurableSync("session-verified").catch(() => undefined);
    return user;
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      clearClientSessionId({ preserveAuthenticatedUserId: true });
      return null;
    }
    throw error;
  }
}

async function refreshVerifiedSessionUser() {
  try {
    const user = await refreshSession();
    setAuthenticatedClientUserId(user.id);
    void drainDurableSync("session-verified").catch(() => undefined);
    return user;
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      clearClientSessionId({ preserveAuthenticatedUserId: true });
      return null;
    }
    throw error;
  }
}

function sessionExpiresAtMs(user: UserSummary | null | undefined) {
  const rawExpiresAt = user?.session_expires_at;
  if (!rawExpiresAt) {
    return null;
  }
  const expiresAt = Date.parse(rawExpiresAt);
  return Number.isFinite(expiresAt) ? expiresAt : null;
}

function shouldRefreshSession(user: UserSummary | null | undefined) {
  const expiresAt = sessionExpiresAtMs(user);
  return expiresAt !== null && expiresAt - Date.now() <= SESSION_REFRESH_THRESHOLD_MS;
}

function setAuthQueryDataIfChanged(
  queryClient: ReturnType<typeof useQueryClient>,
  user: UserSummary | null,
) {
  queryClient.setQueryData<UserSummary | null>(
    queryKeys.auth.me(),
    (current) => (stableJsonEqual(current, user) ? current : user),
  );
}

export function useMe(options?: { enabled?: boolean; subscribed?: boolean }) {
  return useQuery<UserSummary | null>({
    queryKey: queryKeys.auth.me(),
    queryFn: getVerifiedSessionUser,
    retry: false,
    enabled: options?.enabled ?? true,
    subscribed: options?.subscribed,
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
    staleTime: 60_000,
  });
}

export type RequireAuthStatus =
  | "loading"
  | "authenticated"
  | "unauthorized"
  | "error";

export function useRequireAuth(options?: { enabled?: boolean; subscribed?: boolean }) {
  const enabled = options?.enabled ?? true;
  const query = useMe(options);
  const queryClient = useQueryClient();
  const hasUser = Boolean(query.data);
  const hasVerifiedSessionRef = useRef(false);

  useEffect(() => {
    if (!enabled) {
      hasVerifiedSessionRef.current = false;
      return;
    }
    if (query.isSuccess && query.data) {
      hasVerifiedSessionRef.current = true;
      return;
    }
    if (query.isSuccess && query.data === null) {
      hasVerifiedSessionRef.current = false;
    }
  }, [enabled, query.data, query.isSuccess]);

  const isInitialSessionCheckInFlight =
    enabled &&
    query.isFetching &&
    hasUser &&
    !query.isFetchedAfterMount &&
    !hasVerifiedSessionRef.current;

  let status: RequireAuthStatus;
  if (!enabled) {
    status = "unauthorized";
  } else if (query.isLoading || isInitialSessionCheckInFlight) {
    status = "loading";
  } else if (query.isSuccess && query.data) {
    status = "authenticated";
  } else if (query.isSuccess && query.data === null) {
    status = "unauthorized";
  } else if (query.isError) {
    status =
      hasVerifiedSessionRef.current && hasUser ? "authenticated" : "error";
  } else if (hasVerifiedSessionRef.current && hasUser) {
    status = "authenticated";
  } else {
    status = "loading";
  }

  const isLoading = status === "loading";
  const isAuthenticated = status === "authenticated";
  const isUnauthorized = status === "unauthorized";
  const isError = status === "error";

  useEffect(() => {
    if (!enabled || !isAuthenticated || !query.data) {
      return;
    }

    const maybeRefreshSession = (reason: WorkflowSyncDrainReason = "manual") => {
      if (typeof navigator !== "undefined" && navigator.onLine === false) {
        return;
      }
      void drainDurableSync(reason).catch(() => undefined);
      if (!shouldRefreshSession(query.data)) {
        return;
      }
      const now = Date.now();
      if (now - lastSessionRefreshAtMs < SESSION_REFRESH_COOLDOWN_MS) {
        return;
      }
      if (!sessionRefreshInFlight) {
        lastSessionRefreshAtMs = now;
        sessionRefreshInFlight = refreshVerifiedSessionUser().finally(() => {
          sessionRefreshInFlight = null;
        });
      }
      void sessionRefreshInFlight
        .then((user) => {
          setAuthQueryDataIfChanged(queryClient, user);
        })
        .catch(() => {
          // Keep the verified user and local draft stores intact on transient refresh failures.
        });
    };

    const maybeRefreshWhenVisible = () => {
      if (document.visibilityState === "visible") {
        maybeRefreshSession("visible");
      }
    };
    const drainOnFocus = () => {
      maybeRefreshSession("focus");
    };
    const drainOnOnline = () => {
      maybeRefreshSession("online");
    };
    const drainOnPageShow = () => {
      maybeRefreshSession("pageshow");
    };

    maybeRefreshSession();
    window.addEventListener("focus", drainOnFocus);
    window.addEventListener("online", drainOnOnline);
    window.addEventListener("pageshow", drainOnPageShow);
    document.addEventListener("visibilitychange", maybeRefreshWhenVisible);
    return () => {
      window.removeEventListener("focus", drainOnFocus);
      window.removeEventListener("online", drainOnOnline);
      window.removeEventListener("pageshow", drainOnPageShow);
      document.removeEventListener("visibilitychange", maybeRefreshWhenVisible);
    };
  }, [enabled, isAuthenticated, query.data, queryClient]);

  return {
    ...query,
    status,
    isLoading,
    isAuthenticated,
    isUnauthorized,
    isError,
  };
}

export function useLogin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ username, password }: { username: string; password: string }) =>
      login(username, password),
    onSuccess: (user) => {
      removeNonSessionQueries(queryClient);
      const clientIdentity = startNewClientIdentitySession(user.id);
      void drainDurableWorkflowSyncQueues({
        clientIdentity,
        flushTimerQueue: flushTaskTimerEventQueue,
        mode: "background",
        reason: "login",
      }).catch(() => undefined);
      setAuthQueryDataIfChanged(queryClient, user);
    },
  });
}

export function useChangePassword() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (payload: { currentPassword: string; newPassword: string }) => {
      await changePasswordRequest({
        current_password: payload.currentPassword,
        new_password: payload.newPassword,
      });
      return getMe();
    },
    onSuccess: (user) => {
      setAuthQueryDataIfChanged(queryClient, user);
    },
  });
}

export function useUpdateMyPreferences() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: { display_timezone: string | null }) =>
      updateMyPreferencesRequest(payload),
    onSuccess: (user) => {
      setAuthQueryDataIfChanged(queryClient, user);
    },
  });
}

export function useForgotPassword() {
  return useMutation({
    mutationFn: (payload: { identifier: string }) =>
      forgotPasswordRequest({ identifier: payload.identifier }),
  });
}

export function useResetPasswordWithToken() {
  return useMutation({
    mutationFn: (payload: {
      token: string;
      newPassword: string;
      confirmPassword: string;
    }) =>
      resetPasswordWithTokenRequest(
        {
          token: payload.token,
          new_password: payload.newPassword,
          confirm_password: payload.confirmPassword,
        },
      ),
  });
}

async function clearClientSessionState() {
  clearClientSessionId();
  clearAdminPageSessionState();
  clearAppViewMode();
  clearSidebarDisplayMode();
  clearSidebarWidth();
  clearWorkflowNotice();
  clearAllWorkflowUiState();
}

function removeNonSessionQueries(queryClient: ReturnType<typeof useQueryClient>) {
  queryClient.removeQueries({
    predicate: (query) => {
      const [rootKey] = query.queryKey;
      return rootKey !== "me";
    },
  });
}

export function useLogout() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: logout,
    onMutate: async () => {
      await queryClient.cancelQueries();
      queryClient.setQueryData(queryKeys.auth.me(), null);
    },
    onSettled: clearClientSessionState,
  });
}
