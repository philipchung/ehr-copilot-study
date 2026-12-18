import { type ReactNode } from "react";

import { TaskSummary } from "./api/workflows";
import { SUBSET_SELECTED_HELP } from "./lifecycleHelp";

export const ADMIN_TASK_BUCKET_KEYS = [
  "chart_review_plan_creation",
  "anes_a_eval",
  "anes_b_eval",
  "anes_c_eval",
  "anes_d_eval",
] as const;

export const NEEDS_ASSIGNMENT_LABEL = "Needs Assignment";

export type AdminTaskBucketKey = (typeof ADMIN_TASK_BUCKET_KEYS)[number];

export function humanizeCaseStatus(status: string) {
  const normalized = status.replace(/^case_/, "").replace(/^task_/, "");
  return normalized
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

export type LocalSyncStatusHint = "server_unreachable" | "sync_slow";

export function syncStatusLabel(args: {
  hasPendingSync: boolean;
  isSyncing: boolean;
  hasConflict: boolean;
  isOnline: boolean;
  durableSyncStatus?: "idle" | "pending" | "failed" | "blocked" | "scan_failed" | null;
  localSyncStatusHint?: LocalSyncStatusHint | null;
}) {
  if (args.hasConflict) {
    return "Conflict: local and server drafts differ";
  }
  if (args.durableSyncStatus === "scan_failed") {
    return "Local sync check failed";
  }
  if (args.durableSyncStatus === "blocked") {
    if (args.localSyncStatusHint === "server_unreachable") {
      return "Server unavailable; saved locally";
    }
    if (args.localSyncStatusHint === "sync_slow") {
      return "Sync delayed; saved locally";
    }
    return "Local sync blocked";
  }
  if (args.durableSyncStatus === "failed") {
    if (args.localSyncStatusHint === "server_unreachable") {
      return "Server unavailable; saved locally";
    }
    if (args.localSyncStatusHint === "sync_slow") {
      return "Sync delayed; saved locally";
    }
    return "Local sync failed";
  }
  if (args.durableSyncStatus === "pending" && !args.isOnline) {
    return "Saved locally; waiting for connection";
  }
  if (args.hasPendingSync && !args.isOnline) {
    return "Saved locally; waiting for connection";
  }
  if (args.isSyncing) {
    return "Syncing to server";
  }
  if (args.durableSyncStatus === "pending") {
    return "Saved Locally";
  }
  if (args.hasPendingSync) {
    return "Saved Locally";
  }
  if (!args.isOnline) {
    return "Offline; last synced copy loaded";
  }
  return "Server Synced";
}

export function humanizeTaskStatus(status: string) {
  return (
    {
      task_locked: "Completed",
      task_needs_assignment: NEEDS_ASSIGNMENT_LABEL,
      task_needs_reassignment: NEEDS_ASSIGNMENT_LABEL,
    }[status] ?? humanizeCaseStatus(status)
  );
}

export function humanizeAdminTaskStatus(status: string) {
  return (
    {
      task_assigned: "Assigned",
      task_in_progress: "In Progress",
      task_overdue_warning: "Overdue Warning",
      task_overdue_escalated: "Overdue Escalated",
      task_needs_assignment: NEEDS_ASSIGNMENT_LABEL,
      task_needs_reassignment: NEEDS_ASSIGNMENT_LABEL,
      task_locked: "Locked",
      task_superseded: "Superseded",
    }[status] ?? humanizeTaskStatus(status)
  );
}

export function humanizeBlockStatus(status: string) {
  return (
    {
      phase_1_active: "Anes-A Window",
      phase_2_queue: "Phase 2 Queue",
      phase_2_active: "Phase 2 Active",
      complete: "Complete",
    }[status] ?? humanizeCaseStatus(status)
  );
}

export type AdminBlockPhase =
  | "phase_1_active"
  | "phase_2_queue"
  | "phase_2_active"
  | "complete";

export function resolveAdminBlockPhase(args: {
  phase: string | null | undefined;
}): AdminBlockPhase {
  if (
    args.phase === "phase_1_active" ||
    args.phase === "phase_2_queue" ||
    args.phase === "phase_2_active" ||
    args.phase === "complete"
  ) {
    return args.phase;
  }
  return "phase_1_active";
}

export function humanizeAdminBlockPhase(
  phaseOrArgs:
    | AdminBlockPhase
    | {
        phase: string | null | undefined;
      },
) {
  const phase =
    typeof phaseOrArgs === "string" ? phaseOrArgs : resolveAdminBlockPhase(phaseOrArgs);
  return (
    {
      phase_1_active: "Phase 1 - Anes-A Window",
      phase_2_queue: "Phase 2 - Queue",
      phase_2_active: "Phase 2 - Active",
      complete: "Complete",
    }[phase] ?? humanizeCaseStatus(phase)
  );
}

export function formatPatientName(firstName: string | null | undefined, lastName: string | null | undefined) {
  const parts = [firstName ?? "", lastName ?? ""].map((value) => value.trim()).filter(Boolean);
  return parts.length ? parts.join(" ") : "—";
}

export type CompactInfoRow = {
  label: ReactNode;
  value: ReactNode;
  help?: string;
};

export type DateTimeDisplayOptions = {
  includeTimeZone?: boolean;
  timeZone?: string;
};

export type DateDisplayOptions = {
  timeZone?: string;
};

export type TimeReferenceDetails = {
  display: string;
  local: string;
  utc: string;
  study: string | null;
  displayMatchesStudy: boolean;
};

const FALLBACK_BROWSER_TIME_ZONE = "UTC";
let adminDisplayTimeZoneOverride: string | null = null;

function browserLocale() {
  return undefined;
}

export function detectBrowserTimeZone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || FALLBACK_BROWSER_TIME_ZONE;
  } catch {
    return FALLBACK_BROWSER_TIME_ZONE;
  }
}

export function listSupportedTimeZones() {
  const intlWithSupportedValues = Intl as typeof Intl & {
    supportedValuesOf?: (key: string) => string[];
  };
  const fallback = [
    detectBrowserTimeZone(),
    "America/Los_Angeles",
    "America/New_York",
    "UTC",
  ];
  const values = intlWithSupportedValues.supportedValuesOf?.("timeZone") ?? fallback;
  return [...new Set(values)].sort((left, right) => left.localeCompare(right));
}

export function resolveAdminDisplayTimeZone(value: string | null | undefined) {
  return value?.trim() || detectBrowserTimeZone();
}

export function setAdminDateTimeDisplayContext(options: {
  enabled: boolean;
  timeZone: string | null | undefined;
}) {
  adminDisplayTimeZoneOverride = options.enabled ? options.timeZone?.trim() || null : null;
}

function effectiveDisplayTimeZone(timeZone?: string | null) {
  return timeZone?.trim() || adminDisplayTimeZoneOverride || detectBrowserTimeZone();
}

function parseDateValue(value: string | null | undefined) {
  if (!value) {
    return null;
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return null;
  }
  return date;
}

function parseCivilDateOnlyValue(value: string | null | undefined) {
  const match = value?.trim().match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) {
    return null;
  }
  const [, yearValue, monthValue, dayValue] = match;
  const year = Number(yearValue);
  const month = Number(monthValue);
  const day = Number(dayValue);
  const date = new Date(year, month - 1, day, 12);
  if (
    date.getFullYear() !== year ||
    date.getMonth() !== month - 1 ||
    date.getDate() !== day
  ) {
    return null;
  }
  return date;
}

function formatDateParts(
  date: Date,
  {
    timeZone,
  }: {
    timeZone?: string;
  } = {},
) {
  return new Intl.DateTimeFormat(browserLocale(), {
    year: "numeric",
    month: "numeric",
    day: "numeric",
    ...(timeZone ? { timeZone } : {}),
  }).format(date);
}

function formatMonthDayParts(
  date: Date,
  {
    timeZone,
  }: {
    timeZone?: string;
  } = {},
) {
  return new Intl.DateTimeFormat(browserLocale(), {
    month: "numeric",
    day: "numeric",
    ...(timeZone ? { timeZone } : {}),
  }).format(date);
}

function formatDateTimeParts(
  date: Date,
  {
    timeZone,
    includeTimeZone,
  }: {
    includeTimeZone: boolean;
    timeZone?: string;
  },
) {
  return new Intl.DateTimeFormat(browserLocale(), {
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    ...(includeTimeZone ? { timeZoneName: "short" } : {}),
    ...(timeZone ? { timeZone } : {}),
  }).format(date);
}

export function formatCompactDateLabel(
  value: string | null | undefined,
  options?: DateDisplayOptions,
) {
  const civilDate = parseCivilDateOnlyValue(value);
  if (civilDate) {
    return formatMonthDayParts(civilDate);
  }
  const date = parseDateValue(value);
  if (!date) {
    return null;
  }
  return formatMonthDayParts(date, {
    timeZone: effectiveDisplayTimeZone(options?.timeZone),
  });
}

export function buildCompactCaseLabel(args: {
  caseDisplayName: string;
  procedureDate: string | null | undefined;
  surgicalSpecialty: string | null | undefined;
}) {
  const identity = args.caseDisplayName.split("·")[0]?.trim() || args.caseDisplayName.trim();
  const dateLabel = formatCompactDateLabel(args.procedureDate) ?? args.procedureDate?.trim() ?? "";
  const specialty = args.surgicalSpecialty?.trim() ?? "";
  return [identity, dateLabel, specialty].filter(Boolean).join(" · ");
}

export function buildTimeReferenceDetails(
  value: string | null | undefined,
  options?: {
    displayTimeZone?: string | null;
    studyTimeZone?: string | null;
  },
): TimeReferenceDetails {
  const date = parseDateValue(value);
  if (!date) {
    return {
      display: "—",
      local: "—",
      utc: "—",
      study: options?.studyTimeZone ? "—" : null,
      displayMatchesStudy: false,
    };
  }
  const display = formatDateTimeParts(date, {
    includeTimeZone: true,
    timeZone: effectiveDisplayTimeZone(options?.displayTimeZone),
  });
  const study = options?.studyTimeZone
    ? formatDateTimeParts(date, {
        includeTimeZone: true,
        timeZone: options.studyTimeZone,
      })
    : null;
  return {
    display,
    local: display,
    utc: formatDateTimeParts(date, {
      includeTimeZone: true,
      timeZone: "UTC",
    }),
    study,
    displayMatchesStudy: Boolean(study && study === display),
  };
}

function browserLocalDateTimeParts(
  date: Date,
  options?: { includeSeconds?: boolean },
) {
  const year = String(date.getFullYear());
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  const hours = String(date.getHours()).padStart(2, "0");
  const minutes = String(date.getMinutes()).padStart(2, "0");
  const seconds = String(date.getSeconds()).padStart(2, "0");
  const dateTime = `${year}-${month}-${day}T${hours}:${minutes}`;
  return options?.includeSeconds ? `${dateTime}:${seconds}` : dateTime;
}

export function parseBrowserLocalDateTimeInputValue(value: string | null | undefined) {
  const date = parseDateValue(value ?? null);
  return date ? date.toISOString() : null;
}

export function formatBrowserLocalDateTimeInputValue(
  value: string | null | undefined,
  options?: { includeSeconds?: boolean },
) {
  const date = parseDateValue(value);
  if (!date) {
    return "";
  }
  return browserLocalDateTimeParts(date, options);
}

export function formatDateLabel(value: string | null | undefined) {
  const civilDate = parseCivilDateOnlyValue(value);
  if (!civilDate) {
    return "—";
  }
  return formatDateParts(civilDate);
}

export function buildCaseInfoRows(args: {
  patientFirstName: string | null | undefined;
  patientLastName: string | null | undefined;
  patientMrn: string | null | undefined;
  procedureName: string | null | undefined;
  procedureDate: string | null | undefined;
  surgicalSpecialty: string | null | undefined;
  subsetSelected: boolean | null | undefined;
}): CompactInfoRow[] {
  const procedureName = args.procedureName?.trim() ? args.procedureName : "—";
  const specialty = args.surgicalSpecialty?.trim() ? args.surgicalSpecialty : "—";
  const mrn = args.patientMrn?.trim() ? args.patientMrn : "—";
  return [
    {
      label: "Patient",
      value: formatPatientName(args.patientFirstName, args.patientLastName),
    },
    { label: "MRN", value: mrn },
    { label: "Procedure", value: procedureName },
    {
      label: "Procedure date",
      value: formatDateLabel(args.procedureDate),
    },
    { label: "Specialty", value: specialty },
    {
      label: "Subset selected",
      value: yesNoPendingLabel(args.subsetSelected),
      help: SUBSET_SELECTED_HELP,
    },
  ];
}

export function humanizeWorkflowStep(step: string) {
  return {
    manual_chart_review: "Manual Chart Review & Plan",
    initial_plan: "Manual Chart Review & Plan",
    chat_ehr_chart_review: "ChatEHR Chart Review",
    updated_plan: "Updated Plan",
    utility_questionnaire: "Questionnaire",
    efficiency_questionnaire: "Questionnaire",
    task_started: "Plan",
    plan: "Plan",
    submitted: "Submitted",
  }[step] ?? humanizeCaseStatus(step);
}

export function humanizeAdminTaskStep(step: string | null | undefined, status?: string | null) {
  if (!step) {
    return null;
  }
  if (step === "task_started") {
    return status === "task_assigned" ? null : "Plan";
  }
  return (
    {
      manual_chart_review: "Manual Chart Review & Plan",
      initial_plan: "Manual Chart Review & Plan",
      chat_ehr_chart_review: "ChatEHR Chart Review",
      updated_plan: "Updated Plan",
      utility_questionnaire: "Utility Questionnaire",
      efficiency_questionnaire: "Efficiency Questionnaire",
      plan: "Plan",
      submitted: "Submitted",
    }[step] ?? humanizeWorkflowStep(step)
  );
}

export function humanizeAdminWorkflowProgress(value: string) {
  return (
    {
      assigned: "Assigned",
      completed: "Completed",
    }[value] ?? humanizeCaseStatus(value)
  );
}

export function humanizeExportRunStatus(status: string) {
  return humanizeCaseStatus(status);
}

export function humanizeJobType(jobType: string) {
  return humanizeCaseStatus(jobType);
}

export function humanizeJobStatus(status: string) {
  return humanizeTaskStatus(status);
}

export function formatDuration(totalSeconds: number) {
  const clamped = Math.max(0, Math.floor(totalSeconds));
  const hours = Math.floor(clamped / 3600);
  const minutes = Math.floor((clamped % 3600) / 60);
  const seconds = clamped % 60;
  if (hours > 0) {
    return `${hours}h ${minutes}m ${seconds}s`;
  }
  if (minutes > 0) {
    return `${minutes}m ${seconds}s`;
  }
  return `${seconds}s`;
}

export function roleLabel(role: TaskSummary["role"]) {
  return `Anes-${role}`;
}

export function studyComponentLabel(role: TaskSummary["role"]) {
  return `Study Component ${role}`;
}

export function adminTaskLabel(taskKey: AdminTaskBucketKey) {
  switch (taskKey) {
    case "chart_review_plan_creation":
      return "Chart Review & Plan Creation";
    case "anes_a_eval":
      return "Anes-A Evaluation";
    case "anes_b_eval":
      return "Anes-B Evaluation";
    case "anes_c_eval":
      return "Anes-C Evaluation";
    case "anes_d_eval":
      return "Anes-D Evaluation";
  }
}

export function workflowTaskLabel(role: TaskSummary["role"]) {
  switch (role) {
    case "A":
      return "Anes-A Workflow";
    case "B":
      return "Anes-B Evaluation";
    case "C":
      return "Anes-C Evaluation";
    case "D":
      return "Anes-D Evaluation";
  }
}

export function formatBlockRange(startAt: string, endAt: string) {
  const startDate = parseDateValue(startAt);
  const endDate = parseDateValue(endAt);
  if (!startDate || !endDate) {
    return "—";
  }
  return `${formatDateParts(startDate, { timeZone: detectBrowserTimeZone() })} - ${formatDateParts(endDate, { timeZone: detectBrowserTimeZone() })}`;
}

export function formatCompletionRatio(completed: number, pending: number): string {
  const totalAssigned = completed + pending;
  return `${completed} / ${totalAssigned}`;
}

export function completionTone(
  completed: number,
  pending: number,
): "danger" | "warning" | "default" {
  const totalAssigned = completed + pending;
  if (completed === 0 && totalAssigned > 0) {
    return "danger";
  }
  if (completed < totalAssigned) {
    return "warning";
  }
  return "default";
}

export function completionDetailLabel(args: { completed: number; pending: number; overdue: number }): string {
  const totalAssigned = args.completed + args.pending;
  const percent = totalAssigned > 0 ? Math.round((args.completed / totalAssigned) * 100) : 0;
  return `Completed: ${args.completed}\nAssigned: ${totalAssigned}\nCompletion: ${percent}%\nPending: ${args.pending}\nOverdue: ${args.overdue}`;
}

export function yesNoPendingLabel(value: boolean | null | undefined) {
  if (value === true) {
    return "Yes";
  }
  if (value === false) {
    return "No";
  }
  return "Pending";
}

export function formatDateTimeLabel(value: string | null | undefined) {
  return formatDateTimeLabelWithOptions(value);
}

export function formatDateTimeLabelWithOptions(
  value: string | null | undefined,
  options?: DateTimeDisplayOptions,
) {
  if (!value) {
    return "—";
  }
  const date = parseDateValue(value);
  if (!date) {
    return "—";
  }
  return formatDateTimeParts(date, {
    includeTimeZone: options?.includeTimeZone ?? true,
    timeZone: effectiveDisplayTimeZone(options?.timeZone),
  });
}

export function formatFileSize(bytes: number | null | undefined) {
  if (!bytes || bytes <= 0) {
    return "—";
  }
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  if (bytes < 1024 * 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
}

export function humanizeExportType(value: string) {
  if (value === "pg_dump_backup") {
    return "pg_dump backup";
  }
  if (value === "pg_dump_custom_backup") {
    return "pg_dump custom backup";
  }
  return value
    .split("_")
    .map((part) =>
      part.toUpperCase() === "JSONL"
        ? "JSONL"
        : part.toUpperCase() === "JSON"
          ? "JSON"
          : humanizeCaseStatus(part),
    )
    .join(" ");
}
