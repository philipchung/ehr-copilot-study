import { createContext, useContext } from "react";

import type { useRequireAuth } from "../hooks/useSession";

export type AppShellAuthState = ReturnType<typeof useRequireAuth>;

export const AppShellAuthContext = createContext<AppShellAuthState | null>(null);

export function useAppShellAuth(): AppShellAuthState {
  const auth = useContext(AppShellAuthContext);
  if (!auth) {
    throw new Error("useAppShellAuth must be used within AppShellAuthContext.");
  }
  return auth;
}
