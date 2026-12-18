import { useEffect, useMemo } from "react";

import { useLocation, useNavigate } from "@tanstack/react-router";

import { loadAppViewMode, resolveHomePath } from "../appViewMode";
import { ErrorState } from "../components/common/PageScaffold";
import { RouteFallback } from "../components/common/RouteFallback";
import { firstTutorialStepId } from "../tutorialGuidance";
import { tutorialReturnHrefForLocation, tutorialRouteStateUpdater } from "../tutorialNavigation";
import { useAppShellAuth } from "./authContext";

export function LegacyRaterProgressRedirect() {
  const auth = useAppShellAuth();
  const navigate = useNavigate();

  useEffect(() => {
    if (auth.isLoading) {
      return;
    }
    if (auth.isError) {
      return;
    }
    if (!auth.isAuthenticated) {
      void navigate({ to: "/login", replace: true });
      return;
    }
    const targetPath =
      resolveHomePath({
        roles: auth.data?.roles,
        storedMode: loadAppViewMode(),
      }) ?? "/";
    void navigate({ to: targetPath, replace: true });
  }, [auth.data?.roles, auth.isAuthenticated, auth.isError, auth.isLoading, navigate]);

  if (auth.isError) {
    return <ErrorState message="Unable to verify your session." onRetry={auth.refetch} />;
  }

  return <RouteFallback />;
}

export function TutorialEntryRedirect() {
  const auth = useAppShellAuth();
  const navigate = useNavigate();
  const location = useLocation({
    select: (current) => ({
      pathname: current.pathname,
      href: current.href,
      state: current.state,
    }),
  });
  const tutorialReturnHref = tutorialReturnHrefForLocation(location);
  const tutorialState = useMemo(
    () => tutorialRouteStateUpdater(tutorialReturnHref),
    [tutorialReturnHref],
  );

  useEffect(() => {
    if (auth.isLoading) {
      return;
    }
    if (auth.isError) {
      return;
    }
    if (!auth.isAuthenticated) {
      void navigate({ to: "/login", replace: true });
      return;
    }
    void navigate({
      to: "/tutorial/$sectionId",
      params: { sectionId: "dashboard" },
      search: { step: firstTutorialStepId("dashboard") },
      ...(tutorialState ? { state: tutorialState } : {}),
      replace: true,
    });
  }, [auth.isAuthenticated, auth.isError, auth.isLoading, navigate, tutorialState]);

  if (auth.isError) {
    return <ErrorState message="Unable to verify your session." onRetry={auth.refetch} />;
  }

  return <RouteFallback />;
}
