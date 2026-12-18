import { asOneOf } from "./shared";

export type DashboardCompletionResolution = "daily" | "block";

export type AdminDashboardSearch = {
  completion_resolution?: DashboardCompletionResolution;
};

export function sanitizeAdminDashboardSearch(
  search: Record<string, unknown>,
): AdminDashboardSearch {
  return {
    completion_resolution: asOneOf(
      ["daily", "block"],
      search.completion_resolution,
    ),
  };
}
