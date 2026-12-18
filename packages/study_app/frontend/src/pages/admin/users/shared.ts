import { z } from "zod";

import type { UserSummary } from "../../../api/admin";
import {
  type AdminUsersSearch,
  type UserActiveFilter,
  type UserRoleFilter,
} from "../workspace";

export const usernamePattern = /^[A-Za-z0-9_-]+$/;

const roleSortOrder: Record<"rater" | "admin", number> = {
  rater: 0,
  admin: 1,
};

export const userCreateSchema = z.object({
  username: z
    .string()
    .trim()
    .min(1, "Username is required.")
    .regex(usernamePattern, "Use letters, numbers, underscores, or dashes."),
  email: z.string().trim().min(1, "Email is required.").email("Enter a valid email."),
  display_name: z.string().trim().min(1, "Display name is required."),
  password: z.string().min(8),
  active_secondary_review_pool: z.boolean(),
  weekly_rater_status_email_enabled: z.boolean(),
});

export type UserCreateFormValues = z.infer<typeof userCreateSchema>;

export const userCreateDefaults: UserCreateFormValues = {
  username: "",
  email: "",
  display_name: "",
  password: "",
  active_secondary_review_pool: true,
  weekly_rater_status_email_enabled: true,
};

export const userResetPasswordSchema = z
  .object({
    new_password: z.string().min(8),
    confirm_password: z.string().min(8),
  })
  .refine((value) => value.new_password === value.confirm_password, {
    message: "Passwords must match.",
    path: ["confirm_password"],
  });

export type UserResetPasswordFormValues = z.infer<typeof userResetPasswordSchema>;

export type EditableUserRowState = {
  email: string;
  display_name: string;
  is_active: boolean;
  roles: Array<"rater" | "admin">;
  active_secondary_review_pool: boolean;
  weekly_rater_status_email_enabled: boolean;
};

export type UsersActiveFilterEntry = {
  key: string;
  display: string;
  clear: Partial<AdminUsersSearch>;
};

export function requirePersistedUserEmail(user: Pick<UserSummary, "email" | "username">) {
  if (!user.email) {
    throw new Error(`Expected a persisted email address for ${user.username}.`);
  }
  return user.email;
}

export function normalizeRoles(roles: Array<"rater" | "admin">) {
  return [...roles].sort((left, right) => roleSortOrder[left] - roleSortOrder[right]);
}

export function sameRoles(left: Array<"rater" | "admin">, right: Array<"rater" | "admin">) {
  const normalizedLeft = normalizeRoles(left);
  const normalizedRight = normalizeRoles(right);
  return (
    normalizedLeft.length === normalizedRight.length &&
    normalizedLeft.every((role, index) => role === normalizedRight[index])
  );
}

export function buildEditableUserRowState(user: UserSummary): EditableUserRowState {
  const roles = normalizeRoles(user.roles);
  return {
    email: requirePersistedUserEmail(user),
    display_name: user.display_name,
    is_active: user.is_active,
    roles,
    active_secondary_review_pool: roles.includes("rater")
      ? user.active_secondary_review_pool
      : false,
    weekly_rater_status_email_enabled: roles.includes("rater")
      ? user.weekly_rater_status_email_enabled
      : false,
  };
}

export function normalizeEditableUserRowState(
  state: EditableUserRowState,
): EditableUserRowState {
  const roles = normalizeRoles(state.roles);
  return {
    email: state.email.trim().toLowerCase(),
    display_name: state.display_name.trim(),
    is_active: state.is_active,
    roles,
    active_secondary_review_pool: roles.includes("rater")
      ? state.active_secondary_review_pool
      : false,
    weekly_rater_status_email_enabled: roles.includes("rater")
      ? state.weekly_rater_status_email_enabled
      : false,
  };
}

export function sameEditableUserRowState(
  left: EditableUserRowState | null,
  right: EditableUserRowState | null,
) {
  if (!left || !right) {
    return left === right;
  }
  const normalizedLeft = normalizeEditableUserRowState(left);
  const normalizedRight = normalizeEditableUserRowState(right);
  return (
    normalizedLeft.email === normalizedRight.email &&
    normalizedLeft.display_name === normalizedRight.display_name &&
    normalizedLeft.is_active === normalizedRight.is_active &&
    sameRoles(normalizedLeft.roles, normalizedRight.roles) &&
    normalizedLeft.active_secondary_review_pool ===
      normalizedRight.active_secondary_review_pool &&
    normalizedLeft.weekly_rater_status_email_enabled ===
      normalizedRight.weekly_rater_status_email_enabled
  );
}

export function compareUserSummary(left: UserSummary, right: UserSummary) {
  const displayNameComparison = left.display_name.trim().localeCompare(right.display_name.trim(), undefined, {
    sensitivity: "base",
  });
  if (displayNameComparison !== 0) {
    return displayNameComparison;
  }
  const usernameComparison = left.username.localeCompare(right.username, undefined, {
    sensitivity: "base",
  });
  if (usernameComparison !== 0) {
    return usernameComparison;
  }
  return left.id.localeCompare(right.id, undefined, { sensitivity: "base" });
}

export function upsertUserSummary(
  current: UserSummary[] | undefined,
  nextUser: UserSummary,
) {
  if (!current?.length) {
    return [nextUser];
  }
  const existingIndex = current.findIndex((user) => user.id === nextUser.id);
  if (existingIndex === -1) {
    return [...current, nextUser].sort(compareUserSummary);
  }
  return current
    .map((user) => (user.id === nextUser.id ? nextUser : user))
    .sort(compareUserSummary);
}

export function roleFilterLabel(role?: UserRoleFilter) {
  switch (role) {
    case "admin":
      return "Admin";
    case "rater":
      return "Rater";
    default:
      return "All roles";
  }
}

export function activeFilterLabel(active?: UserActiveFilter) {
  switch (active) {
    case "active":
      return "Active";
    case "inactive":
      return "Inactive";
    default:
      return "All users";
  }
}
