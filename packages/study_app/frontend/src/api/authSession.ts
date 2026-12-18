export type * from "./types";

import { apiFetch } from "./client";
import type {
  ChangePasswordRequest,
  ForgotPasswordRequest,
  ResetPasswordTokenStatus,
  ResetPasswordTokenValidationRequest,
  ResetPasswordWithTokenRequest,
  UserSummary,
} from "./types";

export async function login(username: string, password: string) {
  return apiFetch<UserSummary>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
}

export async function logout() {
  return apiFetch<void>("/api/auth/logout", { method: "POST" });
}

export async function refreshSession() {
  return apiFetch<UserSummary>("/api/auth/refresh", { method: "POST" });
}

export async function getMe() {
  return apiFetch<UserSummary>("/api/me");
}

export async function updateMyPreferences(payload: {
  display_timezone: string | null;
}) {
  return apiFetch<UserSummary>("/api/me/preferences", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function changePassword(payload: ChangePasswordRequest) {
  return apiFetch<void>("/api/auth/change-password", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function forgotPassword(payload: ForgotPasswordRequest) {
  return apiFetch<void>("/api/auth/forgot-password", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function validateResetPasswordToken(
  payload: ResetPasswordTokenValidationRequest,
) {
  return apiFetch<ResetPasswordTokenStatus>("/api/auth/reset-password/validate", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function resetPasswordWithToken(payload: ResetPasswordWithTokenRequest) {
  return apiFetch<void>("/api/auth/reset-password", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
