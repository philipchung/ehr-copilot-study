import { asOneOf } from "./shared";

export const ADMIN_PROGRESS_VIEW_VALUES = ["overview", "completed", "pending"] as const;
export type AdminProgressView = (typeof ADMIN_PROGRESS_VIEW_VALUES)[number];

export type AdminProgressSearch = {
  view?: AdminProgressView;
};

export function sanitizeAdminProgressSearch(
  search: Record<string, unknown>,
): AdminProgressSearch {
  return {
    view: asOneOf(ADMIN_PROGRESS_VIEW_VALUES, search.view),
  };
}
