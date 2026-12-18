import { useContext, useEffect } from "react";

import { useNavigate } from "@tanstack/react-router";

import { AppShellAuthContext } from "../app-shell/authContext";
import { loadAppViewMode, resolveHomePath } from "../appViewMode";
import { useRequireAuth } from "./useSession";

type ProtectedPageRole = "admin" | "rater";

export function useProtectedPage(options?: { requiredRole?: ProtectedPageRole }) {
  const shellAuth = useContext(AppShellAuthContext);
  const standaloneAuth = useRequireAuth({
    enabled: shellAuth === null,
    subscribed: shellAuth === null,
  });
  const auth = shellAuth ?? standaloneAuth;
  const navigate = useNavigate();
  const requiredRole = options?.requiredRole;
  const hasRequiredRole = !requiredRole || Boolean(auth.data?.roles.includes(requiredRole));
  const isForbidden =
    auth.isAuthenticated &&
    !auth.isLoading &&
    !auth.isError &&
    !hasRequiredRole;
  const homePath =
    resolveHomePath({
      roles: auth.data?.roles,
      storedMode: loadAppViewMode(),
    }) ?? "/";

  useEffect(() => {
    if (auth.status === "unauthorized") {
      void navigate({ to: "/login", replace: true });
    }
  }, [auth.status, navigate]);

  useEffect(() => {
    if (!isForbidden) {
      return;
    }
    void navigate({ to: homePath, replace: true });
  }, [homePath, isForbidden, navigate]);

  return {
    ...auth,
    hasRequiredRole,
    isForbidden,
  };
}
