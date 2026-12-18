import { useEffect } from "react";

import { useBlocker } from "@tanstack/react-router";

import { stableJsonEqual } from "../stableJson";

export function useUnsavedChangesGuard(options: {
  enabled: boolean;
  hasPendingSync: boolean;
  hasConflict: boolean;
}) {
  const shouldWarn = options.enabled && (options.hasPendingSync || options.hasConflict);

  useEffect(() => {
    if (!shouldWarn || typeof window === "undefined") {
      return;
    }
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [shouldWarn]);

  const blocker = useBlocker({
    disabled: !shouldWarn,
    enableBeforeUnload: shouldWarn,
    withResolver: true,
    shouldBlockFn: ({ current, next }) =>
      current.pathname !== next.pathname ||
      !stableJsonEqual(current.search, next.search),
  });

  return {
    shouldWarn,
    isBlocked: blocker.status === "blocked",
    proceed: blocker.status === "blocked" ? blocker.proceed : undefined,
    reset: blocker.status === "blocked" ? blocker.reset : undefined,
  };
}
