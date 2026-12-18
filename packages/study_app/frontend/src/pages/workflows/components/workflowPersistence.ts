import { useState } from "react";

import { localBrowserStorage } from "../../../browserStorage";

const PLAN_DRAWER_HEIGHT_RATIO_KEY_PREFIX = "study-app-plan-drawer-height-ratio:";
const PLAN_DRAWER_RESTORE_RATIO_KEY_PREFIX = "study-app-plan-drawer-restore-height-ratio:";
const PLAN_DRAWER_SHORTCUT_STATE_KEY_PREFIX = "study-app-plan-drawer-shortcut-state:";
const PLAN_DRAWER_SHORTCUT_MAXIMIZED = "maximized";

export const MIN_PLAN_DRAWER_HEIGHT_RATIO = 0.25;
export const MAX_PLAN_DRAWER_HEIGHT_RATIO = 0.5;
export const DEFAULT_PLAN_DRAWER_HEIGHT_RATIO = 0.25;

function heightRatioKey(storageKey: string) {
  return `${PLAN_DRAWER_HEIGHT_RATIO_KEY_PREFIX}${storageKey}`;
}

function restoreRatioKey(storageKey: string) {
  return `${PLAN_DRAWER_RESTORE_RATIO_KEY_PREFIX}${storageKey}`;
}

function shortcutStateKey(storageKey: string) {
  return `${PLAN_DRAWER_SHORTCUT_STATE_KEY_PREFIX}${storageKey}`;
}

export function clampPlanDrawerHeightRatio(candidate: number) {
  return Math.min(
    MAX_PLAN_DRAWER_HEIGHT_RATIO,
    Math.max(MIN_PLAN_DRAWER_HEIGHT_RATIO, candidate),
  );
}

function readStoredRatio(key: string, fallback: number | null) {
  const stored = localBrowserStorage.getString(key);
  if (stored === null) {
    return fallback;
  }
  const parsed = Number(stored);
  if (!Number.isFinite(parsed)) {
    return fallback;
  }
  return clampPlanDrawerHeightRatio(parsed);
}

export function readPlanDrawerHeightRatio(storageKey: string) {
  return (
    readStoredRatio(heightRatioKey(storageKey), DEFAULT_PLAN_DRAWER_HEIGHT_RATIO) ??
    DEFAULT_PLAN_DRAWER_HEIGHT_RATIO
  );
}

function clearPlanDrawerHeightShortcutState(storageKey: string) {
  localBrowserStorage.remove(restoreRatioKey(storageKey));
  localBrowserStorage.remove(shortcutStateKey(storageKey));
}

function persistRawPlanDrawerHeightRatio(storageKey: string, ratio: number) {
  const nextRatio = clampPlanDrawerHeightRatio(ratio);
  localBrowserStorage.setString(heightRatioKey(storageKey), String(nextRatio));
  return nextRatio;
}

export function persistPlanDrawerHeightRatio(storageKey: string, ratio: number) {
  clearPlanDrawerHeightShortcutState(storageKey);
  return persistRawPlanDrawerHeightRatio(storageKey, ratio);
}

export function readPlanDrawerShortcutMaximized(storageKey: string) {
  return localBrowserStorage.getString(shortcutStateKey(storageKey)) === PLAN_DRAWER_SHORTCUT_MAXIMIZED;
}

export function togglePlanDrawerHeightPreset(storageKey: string) {
  const currentRatio = readPlanDrawerHeightRatio(storageKey);
  if (currentRatio === MAX_PLAN_DRAWER_HEIGHT_RATIO) {
    const restoreRatio = readPlanDrawerShortcutMaximized(storageKey)
      ? readStoredRatio(restoreRatioKey(storageKey), null)
      : null;
    clearPlanDrawerHeightShortcutState(storageKey);
    return persistRawPlanDrawerHeightRatio(
      storageKey,
      restoreRatio ?? MIN_PLAN_DRAWER_HEIGHT_RATIO,
    );
  }
  localBrowserStorage.setString(
    restoreRatioKey(storageKey),
    String(currentRatio),
  );
  localBrowserStorage.setString(
    shortcutStateKey(storageKey),
    PLAN_DRAWER_SHORTCUT_MAXIMIZED,
  );
  return persistRawPlanDrawerHeightRatio(storageKey, MAX_PLAN_DRAWER_HEIGHT_RATIO);
}

export function usePlanDrawerLayoutPreferences(storageKey: string) {
  const [currentRatio, setCurrentRatioState] = useState(() =>
    readPlanDrawerHeightRatio(storageKey),
  );
  const [shortcutMaximized, setShortcutMaximized] = useState(() =>
    readPlanDrawerShortcutMaximized(storageKey),
  );

  const setCurrentRatio = (nextRatio: number) => {
    const persistedRatio = persistPlanDrawerHeightRatio(storageKey, nextRatio);
    setCurrentRatioState(persistedRatio);
    setShortcutMaximized(false);
  };

  const togglePreset = () => {
    const nextRatio = togglePlanDrawerHeightPreset(storageKey);
    setCurrentRatioState(nextRatio);
    setShortcutMaximized(nextRatio === MAX_PLAN_DRAWER_HEIGHT_RATIO);
  };

  return {
    currentRatio,
    shortcutMaximized,
    setCurrentRatio,
    togglePreset,
  };
}
