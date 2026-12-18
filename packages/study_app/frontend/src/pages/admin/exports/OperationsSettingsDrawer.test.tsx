import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { OperationsSettingsDrawer } from "./OperationsSettingsDrawer";

function buildSettings() {
  return {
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
    personal_goal_anes_a_cases: 8,
    personal_goal_anes_b_cases: 8,
    personal_goal_anes_c_cases: 2,
    personal_goal_anes_d_cases: 2,
    csv_export_enabled: true,
    effective_backup_dir: "/tmp/backups",
    effective_primary_export_dir: "/tmp/exports",
    effective_secondary_backup_dir: "/tmp/secondary-backups",
    effective_secondary_export_dir: "/tmp/secondary-exports",
    future_auto_created_blocks_intake_enabled: false,
    id: "00000000-0000-0000-0000-000000000001",
    json_export_enabled: true,
    jsonl_export_enabled: true,
    nightly_exports_time_local: "02:00",
    nightly_pg_dump_time_local: "02:15",
    overdue_scan_interval_minutes: 60,
    parquet_export_enabled: true,
    pg_dump_enabled: true,
    primary_export_dir: null,
    rater_correction_open_enabled: false,
    rater_correction_ui_enabled: false,
    scheduler_enabled: true,
    secondary_backup_dir: null,
    secondary_export_dir: null,
    study_goal_email_notifications_enabled: true,
    updated_at: "2030-05-01T12:00:00Z",
  };
}

function buildDrawerProps(overrides: Record<string, unknown> = {}) {
  const settingsSource = buildSettings();
  return {
    hasUnsavedSettingsChanges: false,
    isDrawerOpen: true,
    isSettingsSavePending: false,
    onSaveSettings: vi.fn(),
    onTestWriteAccess: vi.fn(),
    pathTestResults: {
      backup: null,
      primary: null,
      secondary: null,
      secondaryBackup: null,
    },
    settingsFieldErrors: {},
    settingsForm: {
      auto_nightly_exports_enabled: settingsSource.auto_nightly_exports_enabled,
      auto_overdue_scan_enabled: settingsSource.auto_overdue_scan_enabled,
      auto_pg_dump_enabled: settingsSource.auto_pg_dump_enabled,
      auto_rater_status_emails_enabled:
        settingsSource.auto_rater_status_emails_enabled,
      backup_dir: settingsSource.backup_dir ?? "",
      csv_export_enabled: settingsSource.csv_export_enabled,
      json_export_enabled: settingsSource.json_export_enabled,
      jsonl_export_enabled: settingsSource.jsonl_export_enabled,
      nightly_exports_time_local: settingsSource.nightly_exports_time_local,
      nightly_pg_dump_time_local: settingsSource.nightly_pg_dump_time_local,
      overdue_scan_interval_minutes: String(settingsSource.overdue_scan_interval_minutes),
      parquet_export_enabled: settingsSource.parquet_export_enabled,
      pg_dump_enabled: settingsSource.pg_dump_enabled,
      primary_export_dir: settingsSource.primary_export_dir ?? "",
      scheduler_enabled: settingsSource.scheduler_enabled,
      secondary_backup_dir: settingsSource.secondary_backup_dir ?? "",
      secondary_export_dir: settingsSource.secondary_export_dir ?? "",
    },
    settingsSource,
    settingsSaveError: null,
    settingsValidationMessages: [],
    setIsDrawerOpen: vi.fn(),
    setSettingsForm: vi.fn(),
    ...overrides,
  };
}

describe("OperationsSettingsDrawer", () => {

  it("uses a labeled settings tab when the drawer is closed", () => {
    render(<OperationsSettingsDrawer {...buildDrawerProps({ isDrawerOpen: false })} />);

    expect(screen.getByRole("button", { name: "Show Operations Settings" })).toBeInTheDocument();
    expect(screen.getByText("Settings")).toBeInTheDocument();
  });

  it("renders stable checkbox rows with visible labels and help triggers", () => {
    render(<OperationsSettingsDrawer {...buildDrawerProps()} />);

    const drawer = screen.getByRole("complementary", { name: "Operations Settings" });
    expect(drawer).toHaveClass("operations-settings-drawer-panel");

    const schedulerRow = screen.getByText("Scheduler enabled").closest("label");
    const raterStatusEmailRow = screen.getByText("Auto rater status emails").closest("label");
    const exportRow = screen.getByText("JSON export enabled").closest("label");
    expect(schedulerRow).toHaveClass("user-setting-row", "operations-settings-checkbox-row");
    expect(raterStatusEmailRow).toHaveClass(
      "user-setting-row",
      "operations-settings-checkbox-row",
    );
    expect(exportRow).toHaveClass("user-setting-row", "operations-settings-checkbox-row");

    expect(within(schedulerRow as HTMLElement).getByTestId("help-tip-trigger")).toBeInTheDocument();
    expect(
      within(raterStatusEmailRow as HTMLElement).getByTestId("help-tip-trigger"),
    ).toBeInTheDocument();
    expect(within(exportRow as HTMLElement).getByTestId("help-tip-trigger")).toBeInTheDocument();
    expect(
      screen.queryByText("Future auto-created blocks start with Anes-A intake open"),
    ).not.toBeInTheDocument();
    expect(screen.getByDisplayValue("02:00")).toBeInTheDocument();
    expect(screen.getByText("Changes save automatically.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save settings" })).not.toBeInTheDocument();
  });

  it("shows inline validation feedback and save status copy", () => {
    render(
      <OperationsSettingsDrawer
        {...buildDrawerProps({
          hasUnsavedSettingsChanges: true,
          isSettingsSavePending: true,
          settingsFieldErrors: {
            nightly_exports_time_local:
              "Nightly export time must use HH:MM (24-hour) format.",
          },
          settingsSaveError: "Resolve the highlighted settings errors before closing the drawer.",
          settingsValidationMessages: [
            "Nightly export time must use HH:MM (24-hour) format.",
          ],
        })}
      />,
    );

    expect(
      screen.getAllByText("Nightly export time must use HH:MM (24-hour) format.").length,
    ).toBeGreaterThan(0);
    expect(screen.getByLabelText("Nightly export time")).toHaveClass("field-invalid");
    expect(screen.getByText("Saving changes...")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry save" })).not.toBeInTheDocument();
  });

  it("shows a retry affordance after a failed autosave without restoring the old save button", () => {
    render(
      <OperationsSettingsDrawer
        {...buildDrawerProps({
          hasUnsavedSettingsChanges: true,
          settingsSaveError: "Failed to save operations settings.",
        })}
      />,
    );

    expect(screen.getByRole("button", { name: "Retry save" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save settings" })).not.toBeInTheDocument();
  });

  it("prioritizes pending-save state over stale retry state", () => {
    render(
      <OperationsSettingsDrawer
        {...buildDrawerProps({
          hasUnsavedSettingsChanges: true,
          isSettingsSavePending: true,
          settingsSaveError: "Failed to save operations settings.",
        })}
      />,
    );

    expect(screen.getByText("Saving changes...")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry save" })).not.toBeInTheDocument();
  });
});
