import { describe, expect, it } from "vitest";

import {
  normalizeAdminAssignmentPlanQuerySelection,
  normalizeAdminPreviewSource,
  normalizeAdminPreviewSourceKey,
} from "./previewSource";

describe("preview source normalization", () => {
  it("canonicalizes latest-saved and working-draft render/query keys without accepted-version ids", () => {
    expect(
      normalizeAdminPreviewSourceKey({
        plan_selection: "working_draft",
      }),
    ).toEqual({
      accepted_version_id: null,
      plan_selection: "working_draft",
    });
    expect(
      normalizeAdminPreviewSourceKey({
        plan_selection: "latest_saved",
      }),
    ).toEqual({
      accepted_version_id: null,
      plan_selection: "latest_saved",
    });
  });

  it("keeps invalid non-accepted render/query keys descriptive when accepted-version ids are present", () => {
    expect(
      normalizeAdminPreviewSourceKey({
        accepted_version_id: "accepted-version-3",
        plan_selection: "latest_saved",
      }),
    ).toEqual({
      accepted_version_id: "accepted-version-3",
      invalid_reason: "accepted_version_id requires plan_selection=accepted_version.",
      plan_selection: "invalid",
      requested_plan_selection: "latest_saved",
    });
    expect(
      normalizeAdminPreviewSourceKey({
        accepted_version_id: "accepted-version-4",
        plan_selection: "working_draft",
      }),
    ).toEqual({
      accepted_version_id: "accepted-version-4",
      invalid_reason: "accepted_version_id requires plan_selection=accepted_version.",
      plan_selection: "invalid",
      requested_plan_selection: "working_draft",
    });
  });

  it("preserves accepted-version ids for accepted-version render/query keys", () => {
    expect(
      normalizeAdminPreviewSourceKey({
        accepted_version_id: "accepted-version-3",
        plan_selection: "accepted_version",
      }),
    ).toEqual({
      accepted_version_id: "accepted-version-3",
      plan_selection: "accepted_version",
    });
  });

  it("keeps render/query-key normalization safe for invalid accepted-version state", () => {
    expect(
      normalizeAdminPreviewSourceKey({
        plan_selection: "accepted_version",
      }),
    ).toEqual({
      accepted_version_id: null,
      invalid_reason: "Accepted-version preview source requires accepted_version_id.",
      plan_selection: "invalid",
      requested_plan_selection: "accepted_version",
    });
  });

  it("keeps API parameter normalization fail-closed for invalid accepted-version state", () => {
    expect(() =>
      normalizeAdminPreviewSource({
        plan_selection: "accepted_version",
      }),
    ).toThrow("Accepted-version preview source requires accepted_version_id.");
    expect(() =>
      normalizeAdminAssignmentPlanQuerySelection({
        source: "accepted_version",
      } as never),
    ).toThrow("Accepted-version preview source requires accepted_version_id.");
  });

  it("keeps API parameter normalization fail-closed for accepted ids on non-accepted sources", () => {
    expect(() =>
      normalizeAdminPreviewSource({
        accepted_version_id: "accepted-version-3",
        plan_selection: "latest_saved",
      }),
    ).toThrow("accepted_version_id requires plan_selection=accepted_version.");
    expect(() =>
      normalizeAdminAssignmentPlanQuerySelection({
        acceptedVersionId: "accepted-version-4",
        source: "working_draft",
      } as never),
    ).toThrow("accepted_version_id requires plan_selection=accepted_version.");
  });
});
