import { describe, expect, it } from "vitest";

import type { UserSummary } from "../../../api/admin";
import {
  buildEditableUserRowState,
  compareUserSummary,
  normalizeEditableUserRowState,
  upsertUserSummary,
  userCreateDefaults,
} from "./shared";

function buildUser(overrides: Partial<UserSummary> = {}): UserSummary {
  return {
    active_secondary_review_pool: true,
    display_name: "User",
    email: "user@example.test",
    force_password_reset: false,
    id: "user-1",
    is_active: true,
    roles: ["rater"],
    session_expires_at: null,
    display_timezone: null,
    study_clock_active: false,
    study_clock_available: false,
    study_clock_effective_now_utc: null,
    study_clock_real_now_utc: null,
    study_timezone: "America/Los_Angeles",
    username: "user-1",
    weekly_rater_status_email_enabled: false,
    ...overrides,
  };
}

describe("users shared ordering", () => {
  it("defaults new rater accounts into weekly status emails", () => {
    expect(userCreateDefaults.weekly_rater_status_email_enabled).toBe(true);
  });

  it("sorts by trimmed display name, then username, then id", () => {
    const users = [
      buildUser({ id: "user-3", display_name: " Zebra", username: "zebra" }),
      buildUser({ id: "user-2", display_name: "alpha", username: "beta" }),
      buildUser({ id: "user-1", display_name: "Alpha ", username: "alpha" }),
    ];

    expect([...users].sort(compareUserSummary).map((user) => user.id)).toEqual([
      "user-1",
      "user-2",
      "user-3",
    ]);
  });

  it("inserts new users into canonical order", () => {
    const current = [
      buildUser({ id: "user-2", display_name: "Bravo", username: "bravo" }),
      buildUser({ id: "user-3", display_name: "Charlie", username: "charlie" }),
    ];

    const next = upsertUserSummary(
      current,
      buildUser({ id: "user-1", display_name: "Alpha", username: "alpha" }),
    );

    expect(next.map((user) => user.id)).toEqual(["user-1", "user-2", "user-3"]);
  });

  it("reorders updated users after a display name change", () => {
    const current = [
      buildUser({ id: "user-1", display_name: "Bravo", username: "bravo" }),
      buildUser({ id: "user-2", display_name: "Charlie", username: "charlie" }),
    ];

    const next = upsertUserSummary(
      current,
      buildUser({ id: "user-2", display_name: "Alpha", username: "charlie" }),
    );

    expect(next.map((user) => user.id)).toEqual(["user-2", "user-1"]);
  });

  it("keeps weekly status email opt-in rater-only", () => {
    expect(
      buildEditableUserRowState(
        buildUser({
          roles: ["rater"],
          weekly_rater_status_email_enabled: true,
        }),
      ).weekly_rater_status_email_enabled,
    ).toBe(true);

    expect(
      normalizeEditableUserRowState({
        email: "admin@example.test",
        display_name: "Admin",
        is_active: true,
        roles: ["admin"],
        active_secondary_review_pool: true,
        weekly_rater_status_email_enabled: true,
      }),
    ).toMatchObject({
      active_secondary_review_pool: false,
      weekly_rater_status_email_enabled: false,
    });
  });
});
