import { createContext, useContext, useEffect, useMemo, useState } from "react";

import { useLocation } from "@tanstack/react-router";

import { sessionBrowserStorage } from "./browserStorage";

type NavigationHistoryValue = {
  canGoBack: boolean;
  canGoForward: boolean;
  goBack: () => void;
  goForward: () => void;
  resetBaseline: () => void;
};

const NavigationHistoryContext = createContext<NavigationHistoryValue | null>(null);
const NAVIGATION_HISTORY_STORAGE_KEY = "study-app-navigation-history";

export function NavigationHistoryProvider(props: { children: React.ReactNode }) {
  const location = useLocation({
    select: (current) => ({
      href: current.href,
      index: readLocationIndex(current.state),
    }),
  });
  const persistedState = readPersistedState();
  const historyIndex = readWindowHistoryIndex();
  const [baselineIndex, setBaselineIndex] = useState(
    () => persistedState?.baselineIndex ?? historyIndex,
  );
  const [currentIndex, setCurrentIndex] = useState(
    () => persistedState?.currentIndex ?? historyIndex,
  );
  const [maxIndexSeen, setMaxIndexSeen] = useState(
    () => Math.max(persistedState?.maxIndexSeen ?? historyIndex, historyIndex),
  );

  useEffect(() => {
    setCurrentIndex(location.index);
    setMaxIndexSeen((current) => Math.max(current, location.index));
  }, [location.href, location.index]);

  useEffect(() => {
    persistState({ baselineIndex, currentIndex, maxIndexSeen });
  }, [baselineIndex, currentIndex, maxIndexSeen]);

  const value = useMemo<NavigationHistoryValue>(
    () => ({
      canGoBack: currentIndex > baselineIndex,
      canGoForward: currentIndex < maxIndexSeen,
      goBack: () => {
        if (currentIndex > baselineIndex) {
          window.history.back();
        }
      },
      goForward: () => {
        if (currentIndex < maxIndexSeen) {
          window.history.forward();
        }
      },
      resetBaseline: () => {
        const nextIndex = readWindowHistoryIndex();
        setBaselineIndex(nextIndex);
        setCurrentIndex(nextIndex);
        setMaxIndexSeen(nextIndex);
      },
    }),
    [baselineIndex, currentIndex, maxIndexSeen],
  );

  return (
    <NavigationHistoryContext.Provider value={value}>
      {props.children}
    </NavigationHistoryContext.Provider>
  );
}

export function useNavigationHistory() {
  const value = useContext(NavigationHistoryContext);
  if (!value) {
    throw new Error("useNavigationHistory must be used inside NavigationHistoryProvider.");
  }
  return value;
}

function readWindowHistoryIndex() {
  if (typeof window === "undefined") {
    return 0;
  }
  return readLocationIndex(window.history.state);
}

function readPersistedState():
  | { baselineIndex: number; currentIndex: number; maxIndexSeen: number }
  | null {
  const parsed = sessionBrowserStorage.getJson<Partial<{
    baselineIndex: number;
    currentIndex: number;
    maxIndexSeen: number;
  }>>(NAVIGATION_HISTORY_STORAGE_KEY);
  if (!parsed) {
    return null;
  }
  if (
    typeof parsed.baselineIndex === "number" &&
    typeof parsed.currentIndex === "number" &&
    typeof parsed.maxIndexSeen === "number"
  ) {
    return {
      baselineIndex: parsed.baselineIndex,
      currentIndex: parsed.currentIndex,
      maxIndexSeen: parsed.maxIndexSeen,
    };
  }
  return null;
}

function persistState(state: {
  baselineIndex: number;
  currentIndex: number;
  maxIndexSeen: number;
}) {
  sessionBrowserStorage.setJson(NAVIGATION_HISTORY_STORAGE_KEY, state);
}

function readLocationIndex(state: unknown) {
  if (!state || typeof state !== "object") {
    return 0;
  }
  const candidate = (state as { __TSR_index?: unknown }).__TSR_index;
  return typeof candidate === "number" ? candidate : 0;
}
