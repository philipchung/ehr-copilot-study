import type { QueryClient } from "@tanstack/react-query";

import { ApiError } from "../../api/client";
import { invalidateRuntimeSettingsGraph } from "../../api/queryInvalidation";
import { queryKeys } from "../../api/queryKeys";
import {
  type RuntimeSettingsResponse,
  updateRuntimeSettings,
} from "../../api/admin";
import type { UpdateRuntimeSettingsPayload } from "../../api/requestTypes";

type ValidationIssue = {
  field: string | null;
  message: string;
};

export type OperationsPathTarget = "primary" | "secondary" | "backup" | "secondaryBackup";
export type OperationsSettingsDraft = {
  scheduler_enabled: boolean;
  auto_overdue_scan_enabled: boolean;
  auto_nightly_exports_enabled: boolean;
  auto_pg_dump_enabled: boolean;
  auto_rater_status_emails_enabled: boolean;
  overdue_scan_interval_minutes: string;
  nightly_exports_time_local: string;
  nightly_pg_dump_time_local: string;
  primary_export_dir: string;
  secondary_export_dir: string;
  backup_dir: string;
  secondary_backup_dir: string;
  json_export_enabled: boolean;
  jsonl_export_enabled: boolean;
  csv_export_enabled: boolean;
  parquet_export_enabled: boolean;
  pg_dump_enabled: boolean;
};

export type OperationsSettingsField =
  | "overdue_scan_interval_minutes"
  | "nightly_exports_time_local"
  | "nightly_pg_dump_time_local"
  | "primary_export_dir"
  | "secondary_export_dir"
  | "backup_dir"
  | "secondary_backup_dir";

export type OperationsSettingsFieldErrors = Partial<
  Record<OperationsSettingsField, string>
>;

const OPERATIONS_SETTINGS_TIME_PATTERN = /^([01]\d|2[0-3]):([0-5]\d)$/;
const OPERATIONS_SETTINGS_MIN_SCAN_INTERVAL_MINUTES = 5;
const OPERATIONS_SETTINGS_EDITABLE_FIELDS = [
  "scheduler_enabled",
  "auto_overdue_scan_enabled",
  "auto_nightly_exports_enabled",
  "auto_pg_dump_enabled",
  "auto_rater_status_emails_enabled",
  "overdue_scan_interval_minutes",
  "nightly_exports_time_local",
  "nightly_pg_dump_time_local",
  "primary_export_dir",
  "secondary_export_dir",
  "backup_dir",
  "secondary_backup_dir",
  "json_export_enabled",
  "jsonl_export_enabled",
  "csv_export_enabled",
  "parquet_export_enabled",
  "pg_dump_enabled",
] as const satisfies ReadonlyArray<keyof OperationsSettingsDraft>;
const OPERATIONS_SETTINGS_PATH_TARGET_TO_FIELD = {
  primary: "primary_export_dir",
  secondary: "secondary_export_dir",
  backup: "backup_dir",
  secondaryBackup: "secondary_backup_dir",
} as const satisfies Record<OperationsPathTarget, OperationsSettingsField>;

export const OPERATIONS_SETTINGS_FIELD_LABELS: Record<
  OperationsSettingsField,
  string
> = {
  overdue_scan_interval_minutes: "Overdue scan cadence",
  nightly_exports_time_local: "Nightly export time",
  nightly_pg_dump_time_local: "Nightly pg_dump time",
  primary_export_dir: "Primary export directory",
  secondary_export_dir: "Secondary export directory",
  backup_dir: "Backup directory",
  secondary_backup_dir: "Secondary backup directory",
};

const STALE_PERSONAL_GOAL_MESSAGE =
  "Backend is running older code. Restart the API to enable Personal Goal = 0.";
const PERSONAL_GOAL_FIELDS = new Set([
  "personal_goal_anes_a_cases",
  "personal_goal_anes_b_cases",
  "personal_goal_anes_c_cases",
  "personal_goal_anes_d_cases",
]);

type ValidationErrorEntry = {
  loc?: unknown;
  msg?: unknown;
};

function isValidationErrorEntry(value: unknown): value is ValidationErrorEntry {
  return Boolean(value) && typeof value === "object";
}

function coerceFieldName(loc: unknown): string | null {
  if (!Array.isArray(loc)) {
    return null;
  }
  const bodyIndex = loc.findIndex((part) => part === "body");
  const field = loc[bodyIndex >= 0 ? bodyIndex + 1 : 0];
  return typeof field === "string" ? field : null;
}

export function runtimeSettingsValidationIssues(error: unknown): ValidationIssue[] {
  if (!(error instanceof ApiError) || !error.body || typeof error.body !== "object") {
    return [];
  }
  const detail = (error.body as { detail?: unknown }).detail;
  if (!Array.isArray(detail)) {
    return [];
  }
  return detail
    .filter(isValidationErrorEntry)
    .map((entry) => ({
      field: coerceFieldName(entry.loc),
      message: typeof entry.msg === "string" ? entry.msg : "Invalid value.",
    }));
}

function payloadIncludesDisabledPersonalGoal(payload: UpdateRuntimeSettingsPayload): boolean {
  return Array.from(PERSONAL_GOAL_FIELDS).some(
    (field) => payload[field as keyof UpdateRuntimeSettingsPayload] === 0,
  );
}

function isLegacyMinimumOneError(issue: ValidationIssue): boolean {
  if (!issue.field || !PERSONAL_GOAL_FIELDS.has(issue.field)) {
    return false;
  }
  return issue.message.toLowerCase().includes("greater than or equal to 1");
}

function normalizeOptionalPath(value: string | null | undefined): string | null {
  const trimmed = (value ?? "").trim();
  return trimmed ? trimmed : null;
}

function isAbsolutePath(value: string) {
  return value.startsWith("/") || value === "~" || value.startsWith("~/");
}

function normalizeRequiredTime(
  value: string | null | undefined,
  field: "nightly_exports_time_local" | "nightly_pg_dump_time_local",
  fieldErrors: OperationsSettingsFieldErrors,
): string | null {
  const trimmed = (value ?? "").trim();
  if (!trimmed) {
    fieldErrors[field] = `${OPERATIONS_SETTINGS_FIELD_LABELS[field]} is required.`;
    return null;
  }
  if (!OPERATIONS_SETTINGS_TIME_PATTERN.test(trimmed)) {
    fieldErrors[field] = `${OPERATIONS_SETTINGS_FIELD_LABELS[field]} must use HH:MM (24-hour) format.`;
    return null;
  }
  return trimmed;
}

function normalizeRequiredScanInterval(
  value: string | null | undefined,
  fieldErrors: OperationsSettingsFieldErrors,
): number | null {
  const trimmed = (value ?? "").trim();
  if (!trimmed) {
    fieldErrors.overdue_scan_interval_minutes = `${OPERATIONS_SETTINGS_FIELD_LABELS.overdue_scan_interval_minutes} is required.`;
    return null;
  }
  if (!/^\d+$/.test(trimmed)) {
    fieldErrors.overdue_scan_interval_minutes = `${OPERATIONS_SETTINGS_FIELD_LABELS.overdue_scan_interval_minutes} must be a whole number that is 5 or greater.`;
    return null;
  }
  const parsed = Number(trimmed);
  if (!Number.isInteger(parsed) || parsed < OPERATIONS_SETTINGS_MIN_SCAN_INTERVAL_MINUTES) {
    fieldErrors.overdue_scan_interval_minutes = `${OPERATIONS_SETTINGS_FIELD_LABELS.overdue_scan_interval_minutes} must be a whole number that is 5 or greater.`;
    return null;
  }
  return parsed;
}

function normalizePathField(
  value: string | null | undefined,
  field: Extract<
    OperationsSettingsField,
    "primary_export_dir" | "secondary_export_dir" | "backup_dir" | "secondary_backup_dir"
  >,
  fieldErrors: OperationsSettingsFieldErrors,
): string | null {
  const normalized = normalizeOptionalPath(value);
  if (!normalized) {
    return null;
  }
  if (!isAbsolutePath(normalized)) {
    fieldErrors[field] = `${OPERATIONS_SETTINGS_FIELD_LABELS[field]} must be an absolute path.`;
    return null;
  }
  return normalized;
}

function buildNormalizedOperationsSettingsPayload(
  draft: OperationsSettingsDraft,
): {
  fieldErrors: OperationsSettingsFieldErrors;
  payload: Omit<UpdateRuntimeSettingsPayload, "expected_updated_at" | "reason"> | null;
} {
  const fieldErrors: OperationsSettingsFieldErrors = {};
  const overdueScanIntervalMinutes = normalizeRequiredScanInterval(
    draft.overdue_scan_interval_minutes,
    fieldErrors,
  );

  const nightlyExportsTimeLocal = normalizeRequiredTime(
    draft.nightly_exports_time_local,
    "nightly_exports_time_local",
    fieldErrors,
  );
  const nightlyPgDumpTimeLocal = normalizeRequiredTime(
    draft.nightly_pg_dump_time_local,
    "nightly_pg_dump_time_local",
    fieldErrors,
  );
  const primaryExportDir = normalizePathField(
    draft.primary_export_dir,
    "primary_export_dir",
    fieldErrors,
  );
  const secondaryExportDir = normalizePathField(
    draft.secondary_export_dir,
    "secondary_export_dir",
    fieldErrors,
  );
  const backupDir = normalizePathField(draft.backup_dir, "backup_dir", fieldErrors);
  const secondaryBackupDir = normalizePathField(
    draft.secondary_backup_dir,
    "secondary_backup_dir",
    fieldErrors,
  );

  if (Object.keys(fieldErrors).length > 0) {
    return {
      fieldErrors,
      payload: null,
    };
  }

  return {
    fieldErrors,
    payload: {
      auto_nightly_exports_enabled: draft.auto_nightly_exports_enabled,
      auto_overdue_scan_enabled: draft.auto_overdue_scan_enabled,
      auto_pg_dump_enabled: draft.auto_pg_dump_enabled,
      auto_rater_status_emails_enabled: draft.auto_rater_status_emails_enabled,
      backup_dir: backupDir,
      csv_export_enabled: draft.csv_export_enabled,
      json_export_enabled: draft.json_export_enabled,
      jsonl_export_enabled: draft.jsonl_export_enabled,
      nightly_exports_time_local: nightlyExportsTimeLocal,
      nightly_pg_dump_time_local: nightlyPgDumpTimeLocal,
      overdue_scan_interval_minutes: overdueScanIntervalMinutes,
      parquet_export_enabled: draft.parquet_export_enabled,
      pg_dump_enabled: draft.pg_dump_enabled,
      primary_export_dir: primaryExportDir,
      scheduler_enabled: draft.scheduler_enabled,
      secondary_backup_dir: secondaryBackupDir,
      secondary_export_dir: secondaryExportDir,
    },
  };
}

export function buildOperationsSettingsDraft(
  settings: RuntimeSettingsResponse["settings"],
): OperationsSettingsDraft {
  return {
    scheduler_enabled: settings.scheduler_enabled,
    auto_overdue_scan_enabled: settings.auto_overdue_scan_enabled,
    auto_nightly_exports_enabled: settings.auto_nightly_exports_enabled,
    auto_pg_dump_enabled: settings.auto_pg_dump_enabled,
    auto_rater_status_emails_enabled: settings.auto_rater_status_emails_enabled,
    overdue_scan_interval_minutes: String(settings.overdue_scan_interval_minutes),
    nightly_exports_time_local: settings.nightly_exports_time_local,
    nightly_pg_dump_time_local: settings.nightly_pg_dump_time_local,
    primary_export_dir: settings.primary_export_dir ?? "",
    secondary_export_dir: settings.secondary_export_dir ?? "",
    backup_dir: settings.backup_dir ?? "",
    secondary_backup_dir: settings.secondary_backup_dir ?? "",
    json_export_enabled: settings.json_export_enabled,
    jsonl_export_enabled: settings.jsonl_export_enabled,
    csv_export_enabled: settings.csv_export_enabled,
    parquet_export_enabled: settings.parquet_export_enabled,
    pg_dump_enabled: settings.pg_dump_enabled,
  };
}

export function validateOperationsSettingsDraft(draft: OperationsSettingsDraft) {
  return buildNormalizedOperationsSettingsPayload(draft);
}

export function diffOperationsSettingsPatch(
  baseline: OperationsSettingsDraft | null,
  draft: OperationsSettingsDraft,
  options?: {
    expectedUpdatedAt?: string | null;
    reason?: string;
  },
): {
  fieldErrors: OperationsSettingsFieldErrors;
  payload: UpdateRuntimeSettingsPayload | null;
} {
  type RuntimeSettingsUpdatePayloadWithConcurrency = Partial<UpdateRuntimeSettingsPayload> & {
    expected_updated_at?: string | null;
  };

  const normalizedDraft = buildNormalizedOperationsSettingsPayload(draft);
  if (!normalizedDraft.payload) {
    return {
      fieldErrors: normalizedDraft.fieldErrors,
      payload: null,
    };
  }
  const normalizedBaseline =
    baseline ? buildNormalizedOperationsSettingsPayload(baseline).payload : null;
  const payload: RuntimeSettingsUpdatePayloadWithConcurrency = {};

  for (const field of OPERATIONS_SETTINGS_EDITABLE_FIELDS) {
    const nextValue = normalizedDraft.payload[field];
    const baselineValue = normalizedBaseline?.[field];
    if (baselineValue !== nextValue) {
      (
        payload as Partial<
          Record<(typeof OPERATIONS_SETTINGS_EDITABLE_FIELDS)[number], typeof nextValue>
        >
      )[field] = nextValue;
    }
  }

  if (Object.keys(payload).length === 0) {
    return {
      fieldErrors: normalizedDraft.fieldErrors,
      payload: null,
    };
  }

  if (!options?.expectedUpdatedAt) {
    return {
      fieldErrors: normalizedDraft.fieldErrors,
      payload: null,
    };
  }
  payload.expected_updated_at = options.expectedUpdatedAt;
  payload.reason = options?.reason ?? "admin_settings_update";

  return {
    fieldErrors: normalizedDraft.fieldErrors,
    payload: payload as UpdateRuntimeSettingsPayload,
  };
}

export function getOperationsSettingsFieldForTarget(
  target: OperationsPathTarget,
): OperationsSettingsField {
  return OPERATIONS_SETTINGS_PATH_TARGET_TO_FIELD[target];
}

function runtimeSettingsUpdatedAtEpoch(
  response: RuntimeSettingsResponse | undefined,
): number {
  if (!response?.settings.updated_at) {
    return Number.NEGATIVE_INFINITY;
  }
  const epoch = Date.parse(response.settings.updated_at);
  return Number.isFinite(epoch) ? epoch : Number.NEGATIVE_INFINITY;
}

export function writeLatestRuntimeSettingsQueryData(
  queryClient: QueryClient,
  response: RuntimeSettingsResponse,
) {
  const cached = queryClient.getQueryData<RuntimeSettingsResponse>(
    queryKeys.admin.runtimeSettings(),
  );
  if (runtimeSettingsUpdatedAtEpoch(cached) > runtimeSettingsUpdatedAtEpoch(response)) {
    return cached;
  }
  queryClient.setQueryData(queryKeys.admin.runtimeSettings(), response);
  return response;
}

function extractRuntimeSettingsConflictLatest(
  error: unknown,
): RuntimeSettingsResponse | null {
  if (!(error instanceof ApiError) || !error.body || typeof error.body !== "object") {
    return null;
  }
  const latest = (error.body as { latest?: unknown }).latest;
  if (!latest || typeof latest !== "object") {
    return null;
  }
  return latest as RuntimeSettingsResponse;
}

export class RuntimeSettingsConflictError extends Error {
  latest: RuntimeSettingsResponse;
  originalError: unknown;

  constructor(message: string, latest: RuntimeSettingsResponse, originalError: unknown) {
    super(message);
    this.name = "RuntimeSettingsConflictError";
    this.latest = latest;
    this.originalError = originalError;
  }
}

export class RuntimeSettingsContractMismatchError extends Error {
  originalError: unknown;

  constructor(message: string, originalError: unknown) {
    super(message);
    this.name = "RuntimeSettingsContractMismatchError";
    this.originalError = originalError;
  }
}

export async function persistRuntimeSettings(
  queryClient: QueryClient,
  payload: UpdateRuntimeSettingsPayload,
): Promise<RuntimeSettingsResponse> {
  try {
    const response = await updateRuntimeSettings(payload);
    writeLatestRuntimeSettingsQueryData(queryClient, response);
    await invalidateRuntimeSettingsGraph(queryClient);
    return response;
  } catch (error) {
    const issues = runtimeSettingsValidationIssues(error);
    const conflictLatest = extractRuntimeSettingsConflictLatest(error);
    if (conflictLatest) {
      throw new RuntimeSettingsConflictError(
        error instanceof ApiError ? error.detail : "Runtime settings were updated elsewhere.",
        conflictLatest,
        error,
      );
    }
    if (
      payloadIncludesDisabledPersonalGoal(payload) &&
      issues.some((issue) => isLegacyMinimumOneError(issue))
    ) {
      throw new RuntimeSettingsContractMismatchError(STALE_PERSONAL_GOAL_MESSAGE, error);
    }
    throw error;
  }
}
