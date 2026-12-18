import { useCallback, useEffect, useMemo, useState } from "react";

import { type useLocation, useNavigate } from "@tanstack/react-router";

import {
  AppViewMode,
  loadAppViewMode,
  resolveAppViewMode,
  resolveHomePath,
  saveAppViewMode,
} from "../appViewMode";
import { tutorialReturnHrefForLocation, tutorialRouteStateUpdater } from "../tutorialNavigation";
import { routeOwnerForLocation } from "./routeOwner";
import type { AppShellAuthState } from "./authContext";

type AppShellLocation = ReturnType<typeof useLocation>;
type AppShellNavigate = ReturnType<typeof useNavigate>;

export function useAppShellSession(options: {
  auth: AppShellAuthState;
  location: Pick<AppShellLocation, "pathname" | "search" | "href" | "state">;
  navigate: AppShellNavigate;
}) {
  const { auth, location, navigate } = options;
  const pathname = location.pathname;
  const isLoginRoute = pathname === "/login";
  const isForgotPasswordRoute = pathname === "/forgot-password";
  const isPasswordChangeRoute = pathname === "/change-password";
  const isPasswordResetRoute = pathname === "/reset-password";
  const isAuthShellRoute =
    isLoginRoute || isForgotPasswordRoute || isPasswordChangeRoute || isPasswordResetRoute;
  const authData = auth.data;
  const isAuthenticated = auth.isAuthenticated;
  const authIsLoading = auth.isLoading;
  const passwordChangeRequired = Boolean(authData?.force_password_reset);
  const hasAdminAccess = Boolean(authData?.roles.includes("admin"));
  const hasRaterAccess = Boolean(authData?.roles.includes("rater"));
  const [sessionAppViewMode, setSessionAppViewMode] = useState<AppViewMode | null>(() =>
    loadAppViewMode(),
  );
  const [pendingAppViewMode, setPendingAppViewMode] = useState<{
    mode: AppViewMode;
    targetPath: "/" | "/admin";
  } | null>(null);

  const effectiveAppViewMode = resolveAppViewMode({
    roles: authData?.roles,
    storedMode: sessionAppViewMode,
  });
  const currentRouteOwner = routeOwnerForLocation(
    pathname,
    location.search,
    effectiveAppViewMode,
  );
  const tutorialReturnHref = tutorialReturnHrefForLocation(location);
  const tutorialState = useMemo(
    () => tutorialRouteStateUpdater(tutorialReturnHref),
    [tutorialReturnHref],
  );
  const restrictedSession = isAuthenticated && passwordChangeRequired;
  const blockedByPasswordReset =
    restrictedSession &&
    !isPasswordChangeRoute &&
    !isForgotPasswordRoute &&
    !isPasswordResetRoute;
  const workspaceShellActive = !isAuthShellRoute;
  const activeAppViewMode =
    pendingAppViewMode?.targetPath === pathname ? pendingAppViewMode.mode : effectiveAppViewMode;

  useEffect(() => {
    const storedMode = loadAppViewMode();
    if (storedMode === sessionAppViewMode) {
      return;
    }
    setSessionAppViewMode(storedMode);
  }, [authData?.id, isAuthenticated, sessionAppViewMode]);

  useEffect(() => {
    if (!pendingAppViewMode) {
      return;
    }
    if (pathname !== pendingAppViewMode.targetPath) {
      return;
    }
    setSessionAppViewMode(pendingAppViewMode.mode);
    saveAppViewMode(pendingAppViewMode.mode);
    setPendingAppViewMode(null);
  }, [pathname, pendingAppViewMode]);

  useEffect(() => {
    if (isAuthenticated) {
      return;
    }
    setPendingAppViewMode(null);
  }, [isAuthenticated]);

  useEffect(() => {
    if (!blockedByPasswordReset || authIsLoading) {
      return;
    }
    void navigate({
      to: "/change-password",
      replace: true,
    });
  }, [authIsLoading, blockedByPasswordReset, navigate]);

  useEffect(() => {
    if (authIsLoading || !isLoginRoute || !isAuthenticated || passwordChangeRequired) {
      return;
    }
    const targetPath =
      resolveHomePath({
        roles: authData?.roles,
        storedMode: sessionAppViewMode,
      }) ?? "/";
    void navigate({
      to: targetPath,
      replace: true,
    });
  }, [
    authIsLoading,
    authData?.roles,
    isAuthenticated,
    isLoginRoute,
    navigate,
    passwordChangeRequired,
    sessionAppViewMode,
  ]);

  useEffect(() => {
    if (
      !isAuthenticated ||
      authIsLoading ||
      isLoginRoute ||
      restrictedSession ||
      !activeAppViewMode
    ) {
      return;
    }
    if (currentRouteOwner === "public" || currentRouteOwner === activeAppViewMode) {
      return;
    }
    void navigate({
      to: activeAppViewMode === "admin" ? "/admin" : "/",
      replace: true,
    });
  }, [
    activeAppViewMode,
    authIsLoading,
    currentRouteOwner,
    isAuthenticated,
    isLoginRoute,
    navigate,
    restrictedSession,
  ]);

  const requestAppViewMode = useCallback(
    (mode: AppViewMode) => {
      if (mode === activeAppViewMode) {
        return;
      }
      const targetPath = mode === "admin" ? "/admin" : "/";
      setPendingAppViewMode({ mode, targetPath });
      void navigate({ to: targetPath }).catch(() => {
        setPendingAppViewMode(null);
      });
    },
    [activeAppViewMode, navigate],
  );

  return {
    activeAppViewMode,
    authData,
    blockedByPasswordReset,
    clearPendingModeSwitch: () => setPendingAppViewMode(null),
    currentRouteOwner,
    hasAdminAccess,
    hasRaterAccess,
    isAuthenticated,
    isAuthShellRoute,
    passwordChangeRequired,
    requestAppViewMode,
    restrictedSession,
    tutorialState,
    workspaceShellActive,
  };
}
