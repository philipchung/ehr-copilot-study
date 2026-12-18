import { sessionBrowserStorage } from "./browserStorage";

const DEFAULT_SIDEBAR_WIDTH = 280;
const MIN_SIDEBAR_WIDTH = 240;
const MAX_SIDEBAR_WIDTH = 460;
const COMPACT_RAIL_WIDTH = 72;
const COMPACT_MODE_TRIGGER_WIDTH = 200;
// Keep split-screen laptop windows in the desktop shell; reserve the
// one-column/mobile shell for genuinely narrow screens.
const COMPACT_RAIL_MAX_VIEWPORT_WIDTH = 600;

export const SIDEBAR_WIDTH_STORAGE_KEY = "study-app:sidebar-width";
export const SIDEBAR_DISPLAY_MODE_STORAGE_KEY = "study-app:sidebar-display-mode";

export type SidebarDisplayMode = "full" | "compact";

export function clampSidebarWidth(width: number) {
  if (typeof window === "undefined") {
    return Math.min(Math.max(width, MIN_SIDEBAR_WIDTH), MAX_SIDEBAR_WIDTH);
  }
  const viewportMax = Math.max(MIN_SIDEBAR_WIDTH, Math.floor(window.innerWidth * 0.45));
  return Math.min(Math.max(width, MIN_SIDEBAR_WIDTH), Math.min(MAX_SIDEBAR_WIDTH, viewportMax));
}

export function getDefaultSidebarWidth() {
  return DEFAULT_SIDEBAR_WIDTH;
}

export function getSidebarWidthBounds() {
  return {
    min: MIN_SIDEBAR_WIDTH,
    max: MAX_SIDEBAR_WIDTH,
  };
}

export function getCompactRailWidth() {
  return COMPACT_RAIL_WIDTH;
}

export function getCompactModeTriggerWidth() {
  return COMPACT_MODE_TRIGGER_WIDTH;
}

export function loadSidebarDisplayMode(): SidebarDisplayMode {
  return sessionBrowserStorage.getString(SIDEBAR_DISPLAY_MODE_STORAGE_KEY) === "compact"
    ? "compact"
    : "full";
}

export function saveSidebarDisplayMode(mode: SidebarDisplayMode) {
  sessionBrowserStorage.setString(SIDEBAR_DISPLAY_MODE_STORAGE_KEY, mode);
}

export function clearSidebarDisplayMode() {
  sessionBrowserStorage.remove(SIDEBAR_DISPLAY_MODE_STORAGE_KEY);
}

export function shouldUseCompactRail(viewportWidth: number) {
  return viewportWidth > COMPACT_RAIL_MAX_VIEWPORT_WIDTH;
}

export function shouldCollapseSidebarForWidth(width: number) {
  return width < COMPACT_MODE_TRIGGER_WIDTH;
}

export function shouldExpandSidebarForWidth(width: number) {
  return width >= COMPACT_MODE_TRIGGER_WIDTH;
}

export function loadSidebarWidth() {
  const storedWidth = Number(sessionBrowserStorage.getString(SIDEBAR_WIDTH_STORAGE_KEY));
  return Number.isFinite(storedWidth) && storedWidth > 0
    ? clampSidebarWidth(storedWidth)
    : DEFAULT_SIDEBAR_WIDTH;
}

export function saveSidebarWidth(width: number) {
  sessionBrowserStorage.setString(SIDEBAR_WIDTH_STORAGE_KEY, String(width));
}

export function clearSidebarWidth() {
  sessionBrowserStorage.remove(SIDEBAR_WIDTH_STORAGE_KEY);
}
