import type { AppViewMode } from "../appViewMode";
import { workflowRouteOwner } from "../workflowRouting";

export type RouteOwner = "admin" | "rater" | "public";

export function routeOwnerForLocation(
  pathname: string,
  search: unknown,
  fallbackMode?: AppViewMode | null,
): RouteOwner {
  if (
    pathname === "/login" ||
    pathname === "/forgot-password" ||
    pathname === "/change-password" ||
    pathname === "/reset-password"
  ) {
    return "public";
  }
  if (
    pathname === "/" ||
    pathname === "/progress" ||
    pathname === "/cases/new" ||
    pathname === "/tutorial" ||
    pathname.startsWith("/tutorial/")
  ) {
    return "rater";
  }
  if (pathname.startsWith("/admin")) {
    return "admin";
  }
  if (pathname.startsWith("/cases/") || pathname.startsWith("/tasks/")) {
    return workflowRouteOwner(search, fallbackMode);
  }
  return "public";
}
