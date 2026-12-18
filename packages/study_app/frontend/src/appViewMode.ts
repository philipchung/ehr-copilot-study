import { sessionBrowserStorage } from "./browserStorage";

export type AppViewMode = "rater" | "admin";

const APP_VIEW_MODE_STORAGE_KEY = "study-app:app-view-mode";

function hasRole(roles: readonly string[] | undefined, role: "admin" | "rater") {
  return Boolean(roles?.includes(role));
}

export function loadAppViewMode(): AppViewMode | null {
  const stored = sessionBrowserStorage.getString(APP_VIEW_MODE_STORAGE_KEY);
  return stored === "admin" || stored === "rater" ? stored : null;
}

export function saveAppViewMode(mode: AppViewMode) {
  sessionBrowserStorage.setString(APP_VIEW_MODE_STORAGE_KEY, mode);
}

export function clearAppViewMode() {
  sessionBrowserStorage.remove(APP_VIEW_MODE_STORAGE_KEY);
}

export function isDualRoleUser(roles: readonly string[] | undefined) {
  return hasRole(roles, "admin") && hasRole(roles, "rater");
}

export function resolveAppViewMode(args: {
  roles: readonly string[] | undefined;
  storedMode?: AppViewMode | null;
}): AppViewMode | null {
  if (hasRole(args.roles, "rater") && !hasRole(args.roles, "admin")) {
    return "rater";
  }
  if (hasRole(args.roles, "admin") && !hasRole(args.roles, "rater")) {
    return "admin";
  }
  if (isDualRoleUser(args.roles)) {
    return args.storedMode ?? "rater";
  }
  return null;
}

export function resolveHomePath(args: {
  roles: readonly string[] | undefined;
  storedMode?: AppViewMode | null;
}): "/" | "/admin" | null {
  const mode = resolveAppViewMode(args);
  if (mode == "admin") {
    return "/admin";
  }
  if (mode == "rater") {
    return "/";
  }
  return null;
}
