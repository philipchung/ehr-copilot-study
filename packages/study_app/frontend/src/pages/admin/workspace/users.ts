import { asOneOf, asString } from "./shared";

export type UserRoleFilter = "all" | "admin" | "rater";
export type UserActiveFilter = "all" | "active" | "inactive";

export type AdminUsersSearch = {
  search?: string;
  role?: UserRoleFilter;
  active?: UserActiveFilter;
  focus_user_id?: string;
};

export function sanitizeAdminUsersSearch(
  search: Record<string, unknown>,
): AdminUsersSearch {
  return {
    search: asString(search.search),
    role: asOneOf(["all", "admin", "rater"], search.role),
    active: asOneOf(["all", "active", "inactive"], search.active),
    focus_user_id: asString(search.focus_user_id),
  };
}
