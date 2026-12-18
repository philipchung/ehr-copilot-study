import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../api/client";
import { queryKeys } from "../../api/queryKeys";
import { createTestQueryClient } from "../../test/queryClient";
import {
  buildOperationsSettingsDraft,
  diffOperationsSettingsPatch,
  persistRuntimeSettings,
  RuntimeSettingsConflictError,
  RuntimeSettingsContractMismatchError,
  runtimeSettingsValidationIssues,
  validateOperationsSettingsDraft,
  writeLatestRuntimeSettingsQueryData,
} from "./runtimeSettingsHelpers";

const updateRuntimeSettingsMock = vi.fn();

vi.mock("../../api/admin", async () => {
  const actual = await vi.importActual<typeof import("../../api/admin")>("../../api/admin");
  return {
    ...actual,
    updateRuntimeSettings: (...args: unknown[]) => updateRuntimeSettingsMock(...args),
  };
});

function createQueryClient() {
  return createTestQueryClient();
}

function buildRuntimeSettingsResponse(overrides: Record<string, unknown> = {}) {
  return {
    operations: [],
    settings: {
      anes_a_goal_pause_goal_cases: null,
      auto_nightly_exports_enabled: true,
      auto_overdue_scan_enabled: true,
      auto_pg_dump_enabled: true,
      auto_rater_status_emails_enabled: false,
      backup_dir: null,
      component_1_goal_cases: 250,
      component_2_goal_cases: 250,
      component_3_goal_cases: 250,
      component_4_goal_cases: 250,
      csv_export_enabled: true,
      effective_backup_dir: "/tmp/backups",
      effective_primary_export_dir: "/tmp/exports",
      effective_secondary_backup_dir: null,
      effective_secondary_export_dir: null,
      future_auto_created_blocks_intake_enabled: false,
      id: "00000000-0000-0000-0000-000000000001",
      json_export_enabled: true,
      jsonl_export_enabled: true,
      nightly_exports_time_local: "02:00",
      nightly_pg_dump_time_local: "02:15",
      overdue_scan_interval_minutes: 60,
      parquet_export_enabled: true,
      personal_goal_anes_a_cases: 8,
      personal_goal_anes_b_cases: 8,
      personal_goal_anes_c_cases: 2,
      personal_goal_anes_d_cases: 2,
      pg_dump_enabled: true,
      primary_export_dir: null,
      rater_correction_open_enabled: false,
      rater_correction_ui_enabled: false,
      scheduler_enabled: true,
      secondary_backup_dir: null,
      secondary_export_dir: null,
      study_goal_email_notifications_enabled: true,
      updated_at: "2030-05-01T12:00:00Z",
      ...overrides,
    },
  };
}

describe("runtimeSettingsHelpers", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("parses FastAPI validation issues into field/message pairs", () => {
    const error = new ApiError(422, "validation failed", {
      detail: [
        {
          loc: ["body", "personal_goal_anes_b_cases"],
          msg: "Input should be greater than or equal to 0",
        },
        {
          loc: ["body", "component_1_goal_cases"],
          msg: "Input should be greater than or equal to 1",
        },
      ],
    });

    expect(runtimeSettingsValidationIssues(error)).toEqual([
      {
        field: "personal_goal_anes_b_cases",
        message: "Input should be greater than or equal to 0",
      },
      {
        field: "component_1_goal_cases",
        message: "Input should be greater than or equal to 1",
      },
    ]);
  });

  it("normalizes optional paths and validates operations text fields before save", () => {
    expect(
      validateOperationsSettingsDraft(
        buildOperationsSettingsDraft(
          buildRuntimeSettingsResponse({
            backup_dir: "  /tmp/backups  ",
            nightly_exports_time_local: " 03:15 ",
            nightly_pg_dump_time_local: "25:00",
            overdue_scan_interval_minutes: 4,
            primary_export_dir: "   ",
            secondary_backup_dir: "",
            secondary_export_dir: " /tmp/secondary ",
          }).settings,
        ),
      ),
    ).toEqual({
      fieldErrors: {
        nightly_pg_dump_time_local: "Nightly pg_dump time must use HH:MM (24-hour) format.",
        overdue_scan_interval_minutes:
          "Overdue scan cadence must be a whole number that is 5 or greater.",
      },
      payload: null,
    });
  });

  it("builds minimal diff payloads with optimistic concurrency metadata", () => {
    const baseline = buildOperationsSettingsDraft(buildRuntimeSettingsResponse().settings);
    const draft = {
      ...baseline,
      auto_rater_status_emails_enabled: true,
      nightly_exports_time_local: "03:15",
      primary_export_dir: "  /tmp/exports/custom  ",
    };

    expect(
      diffOperationsSettingsPatch(baseline, draft, {
        expectedUpdatedAt: "2030-05-01T12:00:00Z",
        reason: "test_runtime_settings_diff",
      }),
    ).toEqual({
      fieldErrors: {},
      payload: {
        expected_updated_at: "2030-05-01T12:00:00Z",
        auto_rater_status_emails_enabled: true,
        nightly_exports_time_local: "03:15",
        primary_export_dir: "/tmp/exports/custom",
        reason: "test_runtime_settings_diff",
      },
    });
  });

  it("persists runtime settings and invalidates runtime, progress, rater, and admin dashboard queries", async () => {
    const queryClient = createQueryClient();
    const invalidateQueriesSpy = vi.spyOn(queryClient, "invalidateQueries");
    const setQueryDataSpy = vi.spyOn(queryClient, "setQueryData");
    const response = {
      operations: [],
      settings: {
        component_1_goal_cases: 250,
      },
    };
    updateRuntimeSettingsMock.mockResolvedValue(response);

    await expect(
      persistRuntimeSettings(queryClient, {
        component_1_goal_cases: 250,
        expected_updated_at: "2030-05-01T12:00:00Z",
        reason: "test_runtime_settings_helper",
      }),
    ).resolves.toEqual(response);

    expect(updateRuntimeSettingsMock).toHaveBeenCalledWith({
      component_1_goal_cases: 250,
      expected_updated_at: "2030-05-01T12:00:00Z",
      reason: "test_runtime_settings_helper",
    });
    expect(setQueryDataSpy).toHaveBeenCalledWith(queryKeys.admin.runtimeSettings(), response);
    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.admin.runtimeSettings(),
    });
    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.progress.overviewRoot(),
    });
    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.tasks.raterDashboardRoot(),
    });
    expect(invalidateQueriesSpy).toHaveBeenCalledWith({
      queryKey: queryKeys.admin.dashboard(),
    });
  });

  it("classifies stale backend validation for disabled personal goals", async () => {
    const queryClient = createQueryClient();
    updateRuntimeSettingsMock.mockRejectedValue(
      new ApiError(422, "validation failed", {
        detail: [
          {
            loc: ["body", "personal_goal_anes_b_cases"],
            msg: "Input should be greater than or equal to 1",
          },
        ],
      }),
    );

    await expect(
      persistRuntimeSettings(queryClient, {
        expected_updated_at: "2030-05-01T12:00:00Z",
        personal_goal_anes_b_cases: 0,
        reason: "test_stale_backend_contract",
      }),
    ).rejects.toMatchObject({
      name: "RuntimeSettingsContractMismatchError",
      message: "Backend is running older code. Restart the API to enable Personal Goal = 0.",
    });
  });

  it("does not classify ordinary component-goal validation errors as stale backend mismatch", async () => {
    const queryClient = createQueryClient();
    const error = new ApiError(422, "validation failed", {
      detail: [
        {
          loc: ["body", "component_1_goal_cases"],
          msg: "Input should be greater than or equal to 1",
        },
      ],
    });
    updateRuntimeSettingsMock.mockRejectedValue(error);

    await expect(
      persistRuntimeSettings(queryClient, {
        component_1_goal_cases: 0,
        expected_updated_at: "2030-05-01T12:00:00Z",
        reason: "test_component_validation",
      }),
    ).rejects.toBe(error);
  });

  it("raises a conflict error when the backend returns latest runtime settings on stale write", async () => {
    const queryClient = createQueryClient();
    const latest = buildRuntimeSettingsResponse({
      nightly_exports_time_local: "03:30",
      updated_at: "2030-05-01T12:05:00Z",
    });
    updateRuntimeSettingsMock.mockRejectedValue(
      new ApiError(409, "stale write", {
        code: "runtime_settings_stale_write",
        detail: "Runtime settings were updated by another request. Refresh and retry.",
        latest,
      }),
    );

    await expect(
      persistRuntimeSettings(queryClient, {
        expected_updated_at: "2030-05-01T12:00:00Z",
        nightly_exports_time_local: "03:45",
        reason: "test_conflict",
      }),
    ).rejects.toMatchObject({
      name: "RuntimeSettingsConflictError",
      latest,
    } satisfies Partial<RuntimeSettingsConflictError>);
  });

  it("keeps the newer cached runtime settings response when an older save resolves later", () => {
    const queryClient = createQueryClient();
    queryClient.setQueryData(
      queryKeys.admin.runtimeSettings(),
      buildRuntimeSettingsResponse({
        component_1_goal_cases: 250,
        updated_at: "2030-05-02T12:00:00Z",
      }),
    );

    writeLatestRuntimeSettingsQueryData(
      queryClient,
      buildRuntimeSettingsResponse({
        component_1_goal_cases: 200,
        updated_at: "2030-05-01T12:00:00Z",
      }),
    );

    expect(queryClient.getQueryData(queryKeys.admin.runtimeSettings())).toEqual(
      buildRuntimeSettingsResponse({
        component_1_goal_cases: 250,
        updated_at: "2030-05-02T12:00:00Z",
      }),
    );
  });
});
