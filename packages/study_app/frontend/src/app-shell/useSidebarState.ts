import { type PointerEvent as ReactPointerEvent, useCallback, useEffect, useRef, useState } from "react";

import {
  clampSidebarWidth,
  getCompactRailWidth,
  getDefaultSidebarWidth,
  getSidebarWidthBounds,
  loadSidebarDisplayMode,
  loadSidebarWidth,
  saveSidebarDisplayMode,
  saveSidebarWidth,
  shouldCollapseSidebarForWidth,
  shouldExpandSidebarForWidth,
  shouldUseCompactRail,
  type SidebarDisplayMode,
} from "../sidebarLayout";
import type { CompactRailPanels } from "../sidebarShellContext";

export function useSidebarState(options: {
  authResolved: boolean;
  isAuthenticated: boolean;
  workspaceShellActive: boolean;
}) {
  const [sidebarDisplayMode, setSidebarDisplayMode] = useState<SidebarDisplayMode>(() => {
    if (typeof window === "undefined") {
      return "full";
    }
    return loadSidebarDisplayMode();
  });
  const [sidebarWidth, setSidebarWidth] = useState(() => {
    if (typeof window === "undefined") {
      return getDefaultSidebarWidth();
    }
    return loadSidebarWidth();
  });
  const [compactRailPanels, setCompactRailPanelsState] = useState<CompactRailPanels>({});
  const [compactRailAvailable, setCompactRailAvailable] = useState(() => {
    if (typeof window === "undefined") {
      return false;
    }
    return shouldUseCompactRail(window.innerWidth);
  });
  const sidebarResizeRef = useRef<{
    pointerId: number;
    startX: number;
    startWidth: number;
    modeAtStart: SidebarDisplayMode;
  } | null>(null);

  const effectiveSidebarDisplayMode =
    options.workspaceShellActive && options.isAuthenticated && compactRailAvailable
      ? sidebarDisplayMode
      : "full";
  const mobileLayoutActive =
    options.workspaceShellActive && options.isAuthenticated && !compactRailAvailable;

  const setCompactRailPanels = useCallback((panels: CompactRailPanels) => {
    setCompactRailPanelsState((current) =>
      current.caseInfo === panels.caseInfo && current.timer === panels.timer
        ? current
        : panels,
    );
  }, []);

  const clearResizeState = useCallback(() => {
    sidebarResizeRef.current = null;
    document.body.classList.remove("sidebar-resizing");
  }, []);

  useEffect(() => {
    saveSidebarWidth(sidebarWidth);
  }, [sidebarWidth]);

  useEffect(() => {
    saveSidebarDisplayMode(sidebarDisplayMode);
  }, [sidebarDisplayMode]);

  useEffect(() => {
    if (!options.authResolved || options.isAuthenticated) {
      return;
    }
    setSidebarWidth((current) =>
      current === getDefaultSidebarWidth() ? current : getDefaultSidebarWidth(),
    );
    setSidebarDisplayMode((current) => (current === "full" ? current : "full"));
  }, [options.authResolved, options.isAuthenticated]);

  useEffect(() => {
    if (
      !options.workspaceShellActive ||
      (effectiveSidebarDisplayMode !== "compact" && !mobileLayoutActive)
    ) {
      setCompactRailPanelsState((current) => (current.caseInfo || current.timer ? {} : current));
    }
  }, [effectiveSidebarDisplayMode, mobileLayoutActive, options.workspaceShellActive]);

  useEffect(() => {
    if (!options.workspaceShellActive) {
      clearResizeState();
    }
  }, [clearResizeState, options.workspaceShellActive]);

  useEffect(() => {
    const handlePointerMove = (event: PointerEvent) => {
      const resizeState = sidebarResizeRef.current;
      if (!resizeState) {
        return;
      }
      const delta = event.clientX - resizeState.startX;
      const nextWidth = resizeState.startWidth + delta;
      if (resizeState.modeAtStart === "compact") {
        if (!compactRailAvailable || !shouldExpandSidebarForWidth(nextWidth)) {
          return;
        }
        setSidebarWidth(clampSidebarWidth(nextWidth));
        setSidebarDisplayMode("full");
        return;
      }
      if (compactRailAvailable && shouldCollapseSidebarForWidth(nextWidth)) {
        setSidebarDisplayMode("compact");
        return;
      }
      setSidebarWidth(clampSidebarWidth(nextWidth));
    };
    const handlePointerUp = (event: PointerEvent) => {
      if (sidebarResizeRef.current?.pointerId !== event.pointerId) {
        return;
      }
      clearResizeState();
    };
    const handleWindowResize = () => {
      setSidebarWidth((current) => clampSidebarWidth(current));
      setCompactRailAvailable(shouldUseCompactRail(window.innerWidth));
    };

    window.addEventListener("pointermove", handlePointerMove);
    window.addEventListener("pointerup", handlePointerUp);
    window.addEventListener("pointercancel", clearResizeState);
    window.addEventListener("resize", handleWindowResize);
    return () => {
      window.removeEventListener("pointermove", handlePointerMove);
      window.removeEventListener("pointerup", handlePointerUp);
      window.removeEventListener("pointercancel", clearResizeState);
      window.removeEventListener("resize", handleWindowResize);
      clearResizeState();
    };
  }, [clearResizeState, compactRailAvailable]);

  const startSidebarResize = useCallback(
    (event: ReactPointerEvent<HTMLDivElement>) => {
      if (!compactRailAvailable) {
        return;
      }
      sidebarResizeRef.current = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startWidth:
          effectiveSidebarDisplayMode === "compact" ? getCompactRailWidth() : sidebarWidth,
        modeAtStart: effectiveSidebarDisplayMode,
      };
      document.body.classList.add("sidebar-resizing");
      event.preventDefault();
    },
    [compactRailAvailable, effectiveSidebarDisplayMode, sidebarWidth],
  );

  return {
    compactRailAvailable,
    compactRailPanels,
    effectiveSidebarDisplayMode,
    mobileLayoutActive,
    setCompactRailPanels,
    setSidebarDisplayMode,
    sidebarWidth,
    startSidebarResize,
  };
}
