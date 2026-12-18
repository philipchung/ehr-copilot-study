import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { expect, type Browser, type BrowserContext, type Locator, type Page } from "@playwright/test";
import type {
  AdminWorkspaceCaseDetail,
  AdminWorkspaceCaseLifecycleSummary,
  AdminWorkspaceCaseListResponse,
  AdminTaskRestrictionMutationResponse,
  AdminAssignmentPlanMutationResponse,
  AdminAssignmentPlanPublishMutationResponse,
  AdminAssignmentPlan,
  CaseCreateRequest,
  CaseSummary as ApiCaseSummary,
  ExportRunPageResponse,
  ExportRunSummary as ApiExportRunSummary,
  JobSummary,
  ReleaseCommandTarget,
  TaskRestrictionConflictResponse,
  TaskContextResponse as ApiTaskContextResponse,
  TaskEditLeaseResponse,
  TerminalWorkflowCommandRequest,
  TerminalWorkflowCommandResponse,
  UserSummary,
} from "../src/api/types";

import {
  advanceStudyClock,
  buildChatEhrRaw,
  ensureDashboard,
  fillCaseIdentity,
  fillNewCaseDates,
  listDashboardTasks,
  login,
  openDashboardTask as openRaterDashboardTask,
  resetE2EDatabaseWithScenario,
  setStudyClock,
} from "./testUtils";
import { CHART_REVIEW_SECTIONS } from "../src/studyConfig";
import studySimFixtureJson from "../../fixtures/study_sim.json" with { type: "json" };
import {
  completeOpenAnesAChatEhrStep,
  completeOpenAnesAInitialPlanStep,
  completeOpenAnesAUpdatedPlanStep,
  completeOpenAnesAUtilityQuestionnaire,
  completeReviewerTaskUi,
  prepareOpenReviewerTask,
} from "./studyWorkflowTransitions";
import { installCrashDetectionOnContext } from "./crashDetection";

export type StudySimUsername =
  | "admin"
  | "rater-a"
  | "rater-b"
  | "rater-c"
  | "rater-d"
  | "rater-e"
  | "rater-f"
  | "rater-g";

export type StudyRoleCode = "B" | "C" | "D";
export type CohortReviewerUsername = Exclude<StudySimUsername, "admin">;
export type CohortRaterUsername = "rater-a" | "rater-b" | "rater-c" | "rater-d";
export type StudyRoleAssignments = Record<StudyRoleCode, CohortReviewerUsername>;

export type CohortCasePlan = {
  label: string;
  creatorUsername: CohortRaterUsername;
  mrn: string;
  procedureName: string;
  reviewersByRole: Record<StudyRoleCode, CohortRaterUsername>;
};

type StudySimFixtureCasePlan = {
  label: string;
  creator_username: CohortRaterUsername;
  mrn: string;
  procedure_name: string;
  reviewers_by_role: Record<StudyRoleCode, CohortRaterUsername>;
};

type StudySimFixture = {
  primary_reviewers_by_role: Record<StudyRoleCode, CohortRaterUsername>;
  cohort_raters: CohortRaterUsername[];
  replacement_reviewers_by_role: Record<StudyRoleCode, CohortReviewerUsername>;
  cohort_block_case_plans: Record<"1" | "2" | "3", StudySimFixtureCasePlan[]>;
};

const studySimFixture = studySimFixtureJson as StudySimFixture;

function toCohortCasePlan(rawPlan: StudySimFixtureCasePlan): CohortCasePlan {
  return {
    label: rawPlan.label,
    creatorUsername: rawPlan.creator_username,
    mrn: rawPlan.mrn,
    procedureName: rawPlan.procedure_name,
    reviewersByRole: rawPlan.reviewers_by_role,
  };
}

export const COHORT_RATERS = studySimFixture.cohort_raters as readonly CohortRaterUsername[];

export const PRIMARY_REVIEWERS_BY_ROLE = studySimFixture.primary_reviewers_by_role;

export const REPLACEMENT_REVIEWERS_BY_ROLE = studySimFixture.replacement_reviewers_by_role;

export const COHORT_BLOCK_CASE_PLANS = {
  1: studySimFixture.cohort_block_case_plans["1"].map(toCohortCasePlan),
  2: studySimFixture.cohort_block_case_plans["2"].map(toCohortCasePlan),
  3: studySimFixture.cohort_block_case_plans["3"].map(toCohortCasePlan),
} satisfies Record<1 | 2 | 3, readonly CohortCasePlan[]>;

type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue };

type ApiOptions = {
  body?: JsonValue;
  method?: "GET" | "POST" | "PUT" | "PATCH";
};

export type StudyBlockSummary = {
  id: string;
  block_id: string;
  display_label: string;
  start_at: string;
  end_at: string;
  close_grace_minutes: number;
  phase: "phase_1_active" | "phase_2_queue" | "phase_2_active" | "complete";
};

type StudyClockResponse = {
  clock: {
    effective_now_utc: string;
  };
  reconciliation: {
    closed_blocks: number;
    created_blocks: number;
  };
};

type RuntimeSettingsResponse = {
  settings: {
    component_1_goal_cases: number;
    component_4_goal_cases: number;
    effective_backup_dir: string;
    effective_secondary_backup_dir: string | null;
    effective_secondary_export_dir: string | null;
    pg_dump_enabled: boolean;
    updated_at: string;
  };
};

type StudyProgressOverview = {
  anes_a_workflow_progress: {
    completed_case_count: number;
  };
  study_component_progress: Array<{
    key: string;
    completed_case_count: number;
  }>;
};

export type ExportRunSummary = ApiExportRunSummary;

export type ListExportRunsOptions = {
  exportType?: string;
  page?: number;
  pageSize?: number;
  status?: ExportRunSummary["status"];
};

export type WaitForExportRunCreatedOptions = ListExportRunsOptions & {
  jobId?: string;
  since?: Date | number | string;
  timeout?: number;
};

type CaseSummaryResponse = {
  id: string;
  case_id: string;
  case_uuid: string;
  block_id: string | null;
  accrual_block_id: string | null;
  assignment_block_id: string | null;
  status: string;
  subset_selected: boolean | null;
  anes_a_workflow_task_id: string | null;
};

type TaskContextResponse = ApiTaskContextResponse;
type WorkflowCommandResponse = TerminalWorkflowCommandResponse;
type WorkflowCommandType = TerminalWorkflowCommandRequest["command_type"];
type E2ETaskLeaseIdentityBase = {
  client_device_id: string;
  client_session_id: string;
  tab_instance_id: string;
  task_work_artifact_id: string;
};
type E2ETaskLeaseIdentity = E2ETaskLeaseIdentityBase & {
  lease_generation: number;
};

export type CreateAnesACaseViaApiArgs = {
  block?: StudyBlockSummary;
  caseClassification?: CaseCreateRequest["case_classification"];
  firstName?: string;
  lastName?: string;
  mrn: string;
  participantUserIds?: string[];
  patientDob?: string;
  procedureDate?: string;
  procedureName: string;
  raterService?: CaseCreateRequest["rater_service"];
  specialty?: string;
};

export type CompleteAnesAWorkflowViaApiOptions = {
  chatEhrPrefix?: string;
  initialPlanText?: string;
  manualChartReviewPrefix?: string;
  questionnairePrefix?: string;
  updatedPlanText?: string;
};

export type CreateAndCompleteAnesACaseViaApiArgs = CreateAnesACaseViaApiArgs &
  CompleteAnesAWorkflowViaApiOptions;

export type CompleteSecondaryReviewerTaskViaApiArgs = {
  adminPage?: Page;
  blockId: string;
  caseId: string;
  planText?: string;
  questionnairePrefix?: string;
  role: StudyRoleCode;
  taskId?: string;
};

export type PublishTaskWorkspacePreviewViaApiOptions = {
  acceptedVersionId?: string | null;
  confirmForceRelease?: boolean;
};

export type WorkspaceItem = {
  assignee_display_name?: string | null;
  assignee_user_id?: string | null;
  case_id: string;
  current?: {
    assignee_display_name?: string | null;
    assignee_user_id?: string | null;
    due_at?: string | null;
    status?: string;
    task_id?: string | null;
  } | null;
  due_at?: string | null;
  role: StudyRoleCode | "A" | null;
  status: string;
  task_id?: string;
  active_assignment_concern_status?: string | null;
};

export type NormalizedLiveTask = {
  assigneeDisplayName: string | null;
  assigneeUserId: string | null;
  assigneeUsername: StudySimUsername | null;
  caseId: string;
  dueAt: string | null;
  role: StudyRoleCode;
  status: string;
  taskId: string;
  workspaceItem: WorkspaceItem;
};

type CaseParticipantsResponse = {
  active_assignment_concerns: Array<{
    response_due_at: string;
    status: string;
    task_id: string;
  }>;
};

type AdminActionFilter =
  | "action_required"
  | "assignment_concern_escalated"
  | "needs_reassignment"
  | "protocol_deviation";

type PreviewDraftSummary = NonNullable<AdminAssignmentPlan["working_draft"]>;
type AcceptedVersionSummary = NonNullable<AdminAssignmentPlan["selected_accepted_version"]>;
type PreviewTaskRow = AdminAssignmentPlan["task_rows"][number];
type AssignmentPreviewResponse = AdminAssignmentPlan;

type CreatePreviewTaskRestrictionArgs = {
  blockId: string;
  conflictResolution?: "block_only" | "release_and_block";
  reasonCode?: "other";
  reasonNote: string;
  restrictedUserId: string;
  taskId: string;
};

type TaskSummaryResponse = {
  assignee_user_id: string | null;
  role: StudyRoleCode | "A";
  status: string;
};

type UserSummaryResponse = UserSummary;

type ApiJsonStatusResponse<T> = {
  body: T | null;
  ok: boolean;
  status: number;
  text: string;
};

export type StudyActorSession = {
  context: BrowserContext;
  page: Page;
  username: StudySimUsername;
};

type PersistentContextLaunchOptions = Parameters<
  ReturnType<Browser["browserType"]>["launchPersistentContext"]
>[1];

export type PersistentStudyActorProfile = {
  createdByHelper: boolean;
  deviceLabel: string;
  userDataDir: string;
};

export type PersistentStudyActorSession = StudyActorSession & {
  persistentProfile: PersistentStudyActorProfile;
  userDataDir: string;
};

export type CreatePersistentStudyActorOptions = {
  baseURL?: string;
  deviceLabel?: string;
  launchOptions?: PersistentContextLaunchOptions;
  userDataDir?: string;
};

export type CreatePersistentStudyActorPairOptions = Omit<
  CreatePersistentStudyActorOptions,
  "deviceLabel" | "userDataDir"
> & {
  deviceLabels?: readonly [string, string];
  userDataDirs?: readonly [string, string];
  usernames: readonly [StudySimUsername, StudySimUsername];
};

export type PersistentStudyActorPair = {
  deviceA: PersistentStudyActorSession;
  deviceB: PersistentStudyActorSession;
  profiles: readonly [PersistentStudyActorProfile, PersistentStudyActorProfile];
};

export type CohortActorSessions = {
  admin: StudyActorSession;
  all: StudyActorSession[];
  raters: Record<CohortRaterUsername, StudyActorSession>;
};

const PASSWORDS: Record<StudySimUsername, string> = {
  admin: "admin-pass",
  "rater-a": "rater-a-pass",
  "rater-b": "rater-b-pass",
  "rater-c": "rater-c-pass",
  "rater-d": "rater-d-pass",
  "rater-e": "rater-e-pass",
  "rater-f": "rater-f-pass",
  "rater-g": "rater-g-pass",
};

const DISPLAY_NAMES: Record<StudySimUsername, string> = {
  admin: "Demo Admin",
  "rater-a": "Avery Chen",
  "rater-b": "Jordan Patel",
  "rater-c": "Maria Gomez",
  "rater-d": "Daniel Brooks",
  "rater-e": "Lena Ortiz",
  "rater-f": "Marcus Lee",
  "rater-g": "Sonia Wright",
};

const DISPLAY_NAME_TO_USERNAME = Object.fromEntries(
  Object.entries(DISPLAY_NAMES).map(([username, displayName]) => [
    displayName,
    username as StudySimUsername,
  ]),
) as Record<string, StudySimUsername>;

const ROLE_REPLACEMENTS: Record<StudyRoleCode, CohortReviewerUsername> =
  REPLACEMENT_REVIEWERS_BY_ROLE;

function buildTaskWorkspaceUrl(args: {
  blockId: string;
  caseId?: string;
  assignmentAttentionState?: string;
  mode: "preview" | "live";
  role?: StudyRoleCode;
  status?: string;
}) {
  const params = new URLSearchParams({
    workspace: args.mode === "preview" ? "planner" : "browse",
    view: "task",
    mode: args.mode,
    block_scope: "block",
    block_id: args.blockId,
  });
  if (args.caseId) {
    params.set("case_id", args.caseId);
    params.set("focus_case_id", args.caseId);
  }
  if (args.role) {
    params.set("role", args.role);
    params.set("focus_role", args.role);
  }
  if (args.status) {
    params.set("live_task_status", args.status);
  }
  if (args.assignmentAttentionState) {
    params.set("assignment_attention_state", args.assignmentAttentionState);
  }
  return `/admin/cases?${params.toString()}`;
}

async function expectAdminPreviewTaskWorkspace(page: Page, args?: {
  blockId?: string;
  caseId?: string;
  role?: StudyRoleCode;
}) {
  await expect(page).toHaveURL((url) => {
    if (url.pathname !== "/admin/cases") {
      return false;
    }
    if (url.searchParams.get("workspace") !== "planner") {
      return false;
    }
    if (url.searchParams.get("view") !== "task") {
      return false;
    }
    if (url.searchParams.get("mode") !== "preview") {
      return false;
    }
    if (args?.blockId && url.searchParams.get("block_id") !== args.blockId) {
      return false;
    }
    if (args?.blockId && url.searchParams.get("block_scope") !== "block") {
      return false;
    }
    if (args?.caseId && url.searchParams.get("case_id") !== args.caseId) {
      return false;
    }
    if (args?.role && url.searchParams.get("role") !== args.role) {
      return false;
    }
    return true;
  });
  await expect(page.getByRole("heading", { name: "Planner Studio · Task View" })).toBeVisible({
    timeout: 20_000,
  });
}

async function expectAdminLiveTaskWorkspace(page: Page, args?: { blockId?: string }) {
  await expect(page).toHaveURL((url) => {
    if (url.pathname !== "/admin/cases") {
      return false;
    }
    if (url.searchParams.get("workspace") !== "browse") {
      return false;
    }
    if (url.searchParams.get("view") !== "task") {
      return false;
    }
    if (url.searchParams.get("mode") !== "live") {
      return false;
    }
    if (args?.blockId && url.searchParams.get("block_id") !== args.blockId) {
      return false;
    }
    if (args?.blockId && url.searchParams.get("block_scope") !== "block") {
      return false;
    }
    return true;
  });
  await expect(
    page.getByRole("heading", {
      name: /All-block Live Tasks|Phase 2 Active Tasks|Completed Tasks/,
    }),
  ).toBeVisible({ timeout: 20_000 });
}

function dateInputWithinBlock(block: StudyBlockSummary, dayOffset = 1) {
  const value = new Date(block.start_at);
  value.setUTCDate(value.getUTCDate() + dayOffset);
  return value.toISOString().slice(0, 10);
}

function isTransientBrowserFetchError(error: unknown) {
  return (
    error instanceof Error &&
    /Failed to fetch|Load failed|NetworkError when attempting to fetch resource/.test(
      error.message,
    )
  );
}

function canRetryBrowserFetch(options?: ApiOptions) {
  return (options?.method ?? "GET").toUpperCase() === "GET";
}

export async function apiJson<T>(page: Page, path: string, options?: ApiOptions): Promise<T> {
  const maxAttempts = canRetryBrowserFetch(options) ? 3 : 1;
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    try {
      return await page.evaluate(
        async ({ body, method, path }) => {
          const response = await fetch(path, {
            method: method ?? "GET",
            credentials: "include",
            headers: {
              "Content-Type": "application/json",
              "X-Study-App-CSRF": "1",
            },
            body: body === undefined ? undefined : JSON.stringify(body),
          });
          if (!response.ok) {
            throw new Error(await response.text());
          }
          return response.json();
        },
        {
          body: options?.body,
          method: options?.method,
          path,
        },
      );
    } catch (error) {
      if (!isTransientBrowserFetchError(error) || attempt === maxAttempts - 1) {
        throw error;
      }
      await page.waitForTimeout(250 * (attempt + 1));
    }
  }
  throw new Error(`Unable to fetch ${path}.`);
}

async function apiJsonWithStatus<T>(
  page: Page,
  path: string,
  options?: ApiOptions,
): Promise<ApiJsonStatusResponse<T>> {
  const maxAttempts = canRetryBrowserFetch(options) ? 3 : 1;
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    try {
      return await page.evaluate(
        async ({ body, method, path }) => {
          const response = await fetch(path, {
            method: method ?? "GET",
            credentials: "include",
            headers: {
              "Content-Type": "application/json",
              "X-Study-App-CSRF": "1",
            },
            body: body === undefined ? undefined : JSON.stringify(body),
          });
          const text = await response.text();
          let responseBody: T | null = null;
          if (text.trim()) {
            try {
              responseBody = JSON.parse(text) as T;
            } catch {
              responseBody = null;
            }
          }
          return {
            body: responseBody,
            ok: response.ok,
            status: response.status,
            text,
          };
        },
        {
          body: options?.body,
          method: options?.method,
          path,
        },
      );
    } catch (error) {
      if (!isTransientBrowserFetchError(error) || attempt === maxAttempts - 1) {
        throw error;
      }
      await page.waitForTimeout(250 * (attempt + 1));
    }
  }
  throw new Error(`Unable to fetch ${path}.`);
}

export async function listExportRuns(
  page: Page,
  options: ListExportRunsOptions = {},
): Promise<ExportRunSummary[]> {
  const params = new URLSearchParams();
  params.set("page", String(options.page ?? 1));
  params.set("page_size", String(options.pageSize ?? 50));
  if (options.exportType) {
    params.set("export_type", options.exportType);
  }
  if (options.status) {
    params.set("status", options.status);
  }
  const response = await apiJson<ExportRunPageResponse>(
    page,
    `/api/exports?${params.toString()}`,
  );
  return response.items;
}

export async function runManualExports(page: Page): Promise<JobSummary> {
  return apiJson<JobSummary>(page, "/api/exports", { method: "POST" });
}

export async function runManualPgDumpBackup(page: Page): Promise<JobSummary> {
  return apiJson<JobSummary>(page, "/api/exports/pg-dump", { method: "POST" });
}

export async function runPendingJobs(page: Page) {
  return apiJson<{ processed: number }>(page, "/api/jobs/run-pending", { method: "POST" });
}

export async function expireCurrentAuthSession(page: Page) {
  await page.evaluate(async () => {
    const response = await fetch("/api/dev/auth/expire-current-session", {
      credentials: "include",
      headers: { "X-Study-App-CSRF": "1" },
      method: "POST",
    });
    if (!response.ok) {
      throw new Error(await response.text());
    }
  });
}

function exportRunCreatedAtMs(run: ExportRunSummary) {
  return new Date(run.created_at).getTime();
}

function waitForExportSinceMs(since: WaitForExportRunCreatedOptions["since"]) {
  if (since === undefined) {
    return null;
  }
  if (since instanceof Date) {
    return since.getTime();
  }
  if (typeof since === "number") {
    return since;
  }
  return new Date(since).getTime();
}

function exportRunMatchesWaitOptions(
  run: ExportRunSummary,
  options: WaitForExportRunCreatedOptions,
) {
  const sinceMs = waitForExportSinceMs(options.since);
  if (sinceMs !== null && exportRunCreatedAtMs(run) < sinceMs) {
    return false;
  }
  if (
    options.jobId &&
    options.since === undefined &&
    !run.artifact_path?.includes(options.jobId)
  ) {
    return false;
  }
  return true;
}

export async function waitForExportRunCreated(
  page: Page,
  options: WaitForExportRunCreatedOptions = {},
): Promise<ExportRunSummary> {
  const timeout = options.timeout ?? 30_000;
  const deadline = Date.now() + timeout;
  let latestRuns: ExportRunSummary[] = [];

  while (Date.now() <= deadline) {
    latestRuns = await listExportRuns(page, {
      exportType: options.exportType,
      page: options.page,
      pageSize: options.pageSize,
      status: options.status,
    });
    const matchingRun = latestRuns.find((run) => exportRunMatchesWaitOptions(run, options));
    if (matchingRun) {
      return matchingRun;
    }
    await page.waitForTimeout(500);
  }

  throw new Error(
    [
      "Timed out waiting for an export run to be created.",
      `Options: ${JSON.stringify({
        exportType: options.exportType,
        jobId: options.jobId,
        page: options.page,
        pageSize: options.pageSize,
        since: options.since instanceof Date ? options.since.toISOString() : options.since,
        status: options.status,
        timeout,
      })}`,
      `Latest runs: ${JSON.stringify(latestRuns.slice(0, 5))}`,
    ].join("\n"),
  );
}

export function resetStudySimDatabase() {
  resetE2EDatabaseWithScenario("study_sim");
}

function defaultPersistentStudyActorBaseUrl() {
  return (
    (globalThis as { process?: { env?: Record<string, string | undefined> } }).process?.env
      ?.STUDY_APP_E2E_BASE_URL ??
    (globalThis as { process?: { env?: Record<string, string | undefined> } }).process?.env
      ?.STUDY_APP_PUBLIC_APP_BASE_URL ??
    "http://127.0.0.1:4174"
  );
}

function persistentProfilePrefix(username: StudySimUsername, deviceLabel: string) {
  const safeLabel = `${username}-${deviceLabel}`
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return join(tmpdir(), `study-app-e2e-${safeLabel || "device"}-`);
}

async function createPersistentProfileDir(username: StudySimUsername, deviceLabel: string) {
  return mkdtemp(persistentProfilePrefix(username, deviceLabel));
}

async function currentAuthenticatedUsername(page: Page): Promise<string | null> {
  return page.evaluate(async () => {
    const response = await fetch("/api/me", { credentials: "include" });
    if (!response.ok) {
      return null;
    }
    const body = (await response.json()) as { username?: unknown };
    return typeof body.username === "string" ? body.username : null;
  });
}

async function logoutCurrentPersistentUser(page: Page) {
  await page.evaluate(async () => {
    await fetch("/api/auth/logout", {
      credentials: "include",
      headers: { "X-Study-App-CSRF": "1" },
      method: "POST",
    });
  });
}

async function ensurePersistentStudyActorLogin(
  page: Page,
  username: StudySimUsername,
) {
  await page.goto("/", { waitUntil: "domcontentloaded" });
  const currentUsername = await currentAuthenticatedUsername(page);
  if (currentUsername && currentUsername !== username) {
    await logoutCurrentPersistentUser(page);
  }
  if (currentUsername !== username) {
    await login(page, username, PASSWORDS[username]);
  }
  if (username === "admin") {
    await page.goto("/admin");
    await expect(page.getByRole("button", { name: "Open Plan" })).toBeVisible({
      timeout: 20_000,
    });
  } else {
    await ensureDashboard(page);
  }
}

export async function createPersistentStudyActor(
  browser: Browser,
  username: StudySimUsername,
  options: CreatePersistentStudyActorOptions = {},
): Promise<PersistentStudyActorSession> {
  const deviceLabel = options.deviceLabel ?? "device";
  const userDataDir =
    options.userDataDir ?? (await createPersistentProfileDir(username, deviceLabel));
  const context = await browser.browserType().launchPersistentContext(userDataDir, {
    ...options.launchOptions,
    baseURL:
      options.baseURL ??
      options.launchOptions?.baseURL ??
      defaultPersistentStudyActorBaseUrl(),
  });
  await installCrashDetectionOnContext(context, {
    label: `${username}:${deviceLabel}`,
  });
  const page = context.pages()[0] ?? (await context.newPage());
  await ensurePersistentStudyActorLogin(page, username);
  return {
    context,
    page,
    persistentProfile: {
      createdByHelper: options.userDataDir === undefined,
      deviceLabel,
      userDataDir,
    },
    userDataDir,
    username,
  };
}

export async function createPersistentStudyActorPair(
  browser: Browser,
  options: CreatePersistentStudyActorPairOptions,
): Promise<PersistentStudyActorPair> {
  const [firstUsername, secondUsername] = options.usernames;
  const [firstDeviceLabel, secondDeviceLabel] = options.deviceLabels ?? [
    "device-a",
    "device-b",
  ];
  const [firstUserDataDir, secondUserDataDir] = options.userDataDirs ?? [
    undefined,
    undefined,
  ];
  const [deviceA, deviceB] = await Promise.all([
    createPersistentStudyActor(browser, firstUsername, {
      baseURL: options.baseURL,
      deviceLabel: firstDeviceLabel,
      launchOptions: options.launchOptions,
      userDataDir: firstUserDataDir,
    }),
    createPersistentStudyActor(browser, secondUsername, {
      baseURL: options.baseURL,
      deviceLabel: secondDeviceLabel,
      launchOptions: options.launchOptions,
      userDataDir: secondUserDataDir,
    }),
  ]);
  return {
    deviceA,
    deviceB,
    profiles: [deviceA.persistentProfile, deviceB.persistentProfile],
  };
}

export async function createStudyActor(browser: Browser, username: StudySimUsername) {
  const context = await browser.newContext();
  await installCrashDetectionOnContext(context, { label: username });
  const page = await context.newPage();
  await login(page, username, PASSWORDS[username]);
  if (username === "admin") {
    await page.goto("/admin");
    await expect(page.getByRole("button", { name: "Open Plan" })).toBeVisible({
      timeout: 20_000,
    });
  } else {
    await ensureDashboard(page);
  }
  return { context, page, username } satisfies StudyActorSession;
}

export async function createCohortActors(browser: Browser): Promise<CohortActorSessions> {
  const [admin, raterA, raterB, raterC, raterD] = await Promise.all([
    createStudyActor(browser, "admin"),
    createStudyActor(browser, "rater-a"),
    createStudyActor(browser, "rater-b"),
    createStudyActor(browser, "rater-c"),
    createStudyActor(browser, "rater-d"),
  ]);
  const raters = {
    "rater-a": raterA,
    "rater-b": raterB,
    "rater-c": raterC,
    "rater-d": raterD,
  } satisfies Record<CohortRaterUsername, StudyActorSession>;
  return {
    admin,
    raters,
    all: [admin, raterA, raterB, raterC, raterD],
  };
}

export async function closeStudyActors(...actors: StudyActorSession[]) {
  await Promise.allSettled(
    actors.map(async (actor) => {
      try {
        await actor.context.close();
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        if (
          message.includes("Target page, context or browser has been closed") ||
          message.includes("Browser has been closed")
        ) {
          return;
        }
        throw error;
      }
    }),
  );
}

export async function closePersistentStudyActor(actor: PersistentStudyActorSession) {
  await closeStudyActors(actor);
}

export async function removePersistentStudyActorProfile(
  profile: PersistentStudyActorProfile,
) {
  await rm(profile.userDataDir, { force: true, recursive: true });
}

export async function cleanupPersistentStudyActor(actor: PersistentStudyActorSession) {
  await closePersistentStudyActor(actor);
  await removePersistentStudyActorProfile(actor.persistentProfile);
}

export async function cleanupPersistentStudyActors(
  ...actors: PersistentStudyActorSession[]
) {
  await Promise.allSettled(actors.map((actor) => closePersistentStudyActor(actor)));
  await Promise.allSettled(
    actors.map((actor) => removePersistentStudyActorProfile(actor.persistentProfile)),
  );
}

export async function cleanupPersistentStudyActorPair(pair: PersistentStudyActorPair) {
  await cleanupPersistentStudyActors(pair.deviceA, pair.deviceB);
}

export async function getBlocks(page: Page) {
  return apiJson<StudyBlockSummary[]>(page, "/api/admin/blocks");
}

export async function getActivePhase1Block(page: Page) {
  const blocks = await getBlocks(page);
  const active = blocks.find((block) => block.phase === "phase_1_active");
  if (!active) {
    throw new Error("No active Phase 1 block was found.");
  }
  return active;
}

export async function getBlockByLabel(page: Page, label: string) {
  const blocks = await getBlocks(page);
  const block = blocks.find((entry) => entry.display_label === label);
  if (!block) {
    throw new Error(`Block ${label} was not found.`);
  }
  return block;
}

export async function getEffectiveStudyTime(page: Page) {
  const response = await apiJson<StudyClockResponse>(page, "/api/admin/operations/study-clock");
  return new Date(response.clock.effective_now_utc);
}

export async function anchorClockWithinBlock(
  page: Page,
  block: StudyBlockSummary,
  reason: string,
  hoursAfterStart = 12,
) {
  const target = new Date(block.start_at);
  target.setUTCHours(target.getUTCHours() + hoursAfterStart);
  const current = await getEffectiveStudyTime(page);
  if (target.getTime() <= current.getTime()) {
    target.setTime(current.getTime() + 60_000);
  }
  return setStudyClock(page, target.toISOString(), reason);
}

export async function setRuntimeGoalCounts(
  page: Page,
  args: {
    component1GoalCases: number;
    component4GoalCases: number;
    reason: string;
  },
) {
  const current = await getRuntimeSettings(page);
  return apiJson<RuntimeSettingsResponse>(page, "/api/admin/operations/runtime-settings", {
    body: {
      component_1_goal_cases: args.component1GoalCases,
      component_4_goal_cases: args.component4GoalCases,
      expected_updated_at: current.settings.updated_at,
      reason: args.reason,
    },
    method: "PATCH",
  });
}

export async function resumeAnesAIntake(page: Page, reason: string) {
  return apiJson<{ intake_enabled: boolean }>(page, "/api/admin/operations/anes-a-intake", {
    body: {
      intake_enabled: true,
      reason,
    },
    method: "PATCH",
  });
}

export async function setClockToBlockClose(page: Page, block: StudyBlockSummary, reason: string) {
  const target = new Date(block.end_at);
  target.setUTCMinutes(target.getUTCMinutes() + block.close_grace_minutes + 5);
  const current = await getEffectiveStudyTime(page);
  const minutes = Math.ceil((target.getTime() - current.getTime()) / 60_000);
  if (minutes <= 0) {
    throw new Error(
      `Block ${block.display_label} close target ${target.toISOString()} is not after current study time ${current.toISOString()}.`,
    );
  }
  return advanceStudyClock(page, minutes, reason);
}

export async function advanceClockMinutesAsAdmin(page: Page, minutes: number, reason: string) {
  await advanceStudyClock(page, minutes, reason);
}

export async function getProgressOverview(page: Page) {
  return apiJson<StudyProgressOverview>(page, "/api/admin/dashboard/progress");
}

export async function getRuntimeSettings(page: Page) {
  return apiJson<RuntimeSettingsResponse>(page, "/api/admin/operations/runtime-settings");
}

export async function getPreviewPayload(page: Page, blockId: string) {
  const response = await apiJson<AdminAssignmentPlanMutationResponse>(
    page,
    `/api/admin/task-workspace/preview/blocks/${blockId}/working-draft`,
    { method: "PUT" },
  );
  return response.assignment_plan;
}

function previewWorkingDraftContextQuery(blockId: string, workingDraft: PreviewDraftSummary | null | undefined) {
  if (!workingDraft?.id || !workingDraft.review_token) {
    throw new Error("No current Planner Studio working draft was available.");
  }
  return `?${new URLSearchParams({
    block_id: blockId,
    mode: "preview",
    working_draft: "true",
    working_draft_id: workingDraft.id,
    working_draft_token: workingDraft.review_token,
  }).toString()}`;
}

export async function createPreviewTaskRestriction(
  page: Page,
  args: CreatePreviewTaskRestrictionArgs,
) {
  const preview = await getPreviewPayload(page, args.blockId);
  const path = `/api/admin/task-workspace/live/tasks/${args.taskId}/restrictions${previewWorkingDraftContextQuery(
    args.blockId,
    preview.working_draft,
  )}`;
  const body = {
    reason_code: args.reasonCode ?? "other",
    reason_note: args.reasonNote,
    restricted_user_id: args.restrictedUserId,
  };
  if (args.conflictResolution !== "release_and_block") {
    return apiJson<AdminTaskRestrictionMutationResponse>(page, path, {
      body: {
        ...body,
        conflict_resolution: args.conflictResolution ?? "block_only",
      },
      method: "POST",
    });
  }

  const conflictResponse = await apiJsonWithStatus<TaskRestrictionConflictResponse>(
    page,
    path,
    {
      body,
      method: "POST",
    },
  );
  const releaseTarget = conflictResponse.body?.conflict_preview?.release_target;
  if (conflictResponse.status !== 409 || !releaseTarget) {
    throw new Error(
      [
        "Expected release_and_block task restriction to return a conflict preview with release_target.",
        `Status: ${conflictResponse.status}`,
        conflictResponse.text ? `Body: ${conflictResponse.text}` : null,
      ]
        .filter(Boolean)
        .join("\n"),
    );
  }

  return apiJson<AdminTaskRestrictionMutationResponse>(page, path, {
    body: {
      ...body,
      conflict_resolution: "release_and_block",
      release_target: releaseTarget as ReleaseCommandTarget,
    },
    method: "POST",
  });
}

async function savePreviewReviewerAssignment(
  page: Page,
  args: {
    blockId: string;
    caseId: string;
    role: StudyRoleCode;
    username: CohortReviewerUsername;
  },
) {
  const preview = await getPreviewPayload(page, args.blockId);
  const row = preview.task_rows.find(
    (entry) => entry.case_id === args.caseId && entry.role === args.role,
  );
  if (!row) {
    throw new Error(`Unable to find preview row for ${args.caseId} Anes-${args.role}.`);
  }
  const candidate = row.candidate_users.find(
    (entry) => entry.username === args.username,
  );
  if (!candidate) {
    throw new Error(
      `Reviewer "${args.username}" is not an assignment candidate for ${args.caseId} Anes-${args.role}.`,
    );
  }
  if (candidate.excluded) {
    throw new Error(
      `Reviewer "${args.username}" is restricted or otherwise excluded for ${args.caseId} Anes-${args.role}.`,
    );
  }
  if (!row.task_id) {
    throw new Error(`Unable to restrict candidates for ${args.caseId} Anes-${args.role}.`);
  }
  for (const otherCandidate of row.candidate_users) {
    if (otherCandidate.user_id === candidate.user_id || otherCandidate.excluded) {
      continue;
    }
    await createPreviewTaskRestriction(page, {
      blockId: args.blockId,
      reasonNote: `E2E force ${args.username} for ${args.caseId} Anes-${args.role}`,
      restrictedUserId: otherCandidate.user_id,
      taskId: row.task_id,
    });
  }
  const reviewedPreview = await getPreviewPayload(page, args.blockId);
  const reviewedRow = reviewedPreview.task_rows.find(
    (entry) => entry.case_id === args.caseId && entry.role === args.role,
  );
  if (reviewedRow?.planned_assignee_user_id !== candidate.user_id) {
    throw new Error(
      `Server planner did not select "${args.username}" for ${args.caseId} Anes-${args.role}.`,
    );
  }
  if (!reviewedPreview.working_draft?.id || !reviewedPreview.working_draft.review_token) {
    throw new Error("No reviewable working draft was available.");
  }
  const response = await apiJson<AssignmentPlanMutationResponse>(
    page,
    `/api/admin/task-workspace/preview/blocks/${args.blockId}/versions`,
    {
      body: {
        reviewed_working_draft_id: reviewedPreview.working_draft.id,
        reviewed_working_draft_token: reviewedPreview.working_draft.review_token,
      },
      method: "POST",
    },
  );
  return response.assignment_plan;
}

type AssignmentPlanMutationResponse = {
  assignment_plan: AssignmentPreviewResponse;
};

function assignmentPlanFromMutation(payload: AssignmentPlanMutationResponse): AssignmentPreviewResponse {
  return payload.assignment_plan;
}

function stableJson(value: unknown): string {
  if (Array.isArray(value)) {
    return `[${value.map((entry) => stableJson(entry)).join(",")}]`;
  }
  if (value && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>).sort(([left], [right]) =>
      left.localeCompare(right),
    );
    return `{${entries.map(([key, entry]) => `${JSON.stringify(key)}:${stableJson(entry)}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

function latestFreshAcceptedVersion(plan: AssignmentPreviewResponse) {
  const latest = plan.accepted_versions[plan.accepted_versions.length - 1] ?? null;
  if (
    !latest ||
    latest.is_stale === true ||
    latest.has_current_scoring_weights === false
  ) {
    return null;
  }
  return latest;
}

function previewDraftMatchesAcceptedVersion(plan: AssignmentPreviewResponse) {
  const draft = plan.working_draft;
  const acceptedVersion = latestFreshAcceptedVersion(plan);
  if (!draft || !acceptedVersion) {
    return false;
  }
  return (
    stableJson(draft.planner_inputs_json) === stableJson(acceptedVersion.planner_inputs_json) &&
    stableJson(draft.planned_assignments_json) ===
      stableJson(acceptedVersion.planned_assignments_json)
  );
}

async function openLatestSavedPreviewSelection(page: Page) {
  const url = new URL(page.url());
  url.searchParams.set("plan_selection", "latest_saved");
  url.searchParams.delete("accepted_version_id");
  await page.goto(`${url.pathname}?${url.searchParams.toString()}`);
}

export async function getAssignmentPlan(
  page: Page,
  blockId: string,
  acceptedVersionId?: string | null,
) {
  const suffix = acceptedVersionId
    ? `?${new URLSearchParams({
        accepted_version_id: acceptedVersionId,
        plan_selection: "accepted_version",
      }).toString()}`
    : "";
  return apiJson<AssignmentPreviewResponse>(
    page,
    `/api/admin/task-workspace/preview/blocks/${blockId}${suffix}`,
  );
}

export async function ensureTaskWorkspacePreviewViaApi(page: Page, blockId: string) {
  return getPreviewPayload(page, blockId);
}

export async function recomputeTaskWorkspacePreviewViaApi(
  page: Page,
  blockId: string,
) {
  const response = await apiJson<AssignmentPlanMutationResponse>(
    page,
    `/api/admin/task-workspace/preview/blocks/${blockId}/working-draft/recompute`,
    { body: {}, method: "POST" },
  );
  return response.assignment_plan;
}

export async function resetTaskWorkspacePreviewViaApi(page: Page, blockId: string) {
  const response = await apiJson<AssignmentPlanMutationResponse>(
    page,
    `/api/admin/task-workspace/preview/blocks/${blockId}/working-draft/reset`,
    { method: "POST" },
  );
  return response.assignment_plan;
}

export async function saveTaskWorkspacePreviewVersionViaApi(
  page: Page,
  blockId: string,
  plan?: AssignmentPreviewResponse,
) {
  const preview = plan ?? (await getPreviewPayload(page, blockId));
  if (!preview.working_draft?.id || !preview.working_draft.review_token) {
    throw new Error("No reviewable working draft was available.");
  }
  const response = await apiJson<AssignmentPlanMutationResponse>(
    page,
    `/api/admin/task-workspace/preview/blocks/${blockId}/versions`,
    {
      body: {
        reviewed_working_draft_id: preview.working_draft.id,
        reviewed_working_draft_token: preview.working_draft.review_token,
      },
      method: "POST",
    },
  );
  return response.assignment_plan;
}

export async function forcePreviewReviewerAssignmentsViaApi(
  page: Page,
  args: {
    blockId: string;
    reviewersByCaseId: Partial<Record<string, Partial<Record<StudyRoleCode, CohortReviewerUsername>>>>;
  },
) {
  let plan: AssignmentPreviewResponse | null = null;
  for (const [caseId, reviewersByRole] of Object.entries(args.reviewersByCaseId)) {
    for (const [role, username] of Object.entries(reviewersByRole) as Array<
      [StudyRoleCode, CohortReviewerUsername]
    >) {
      plan = await savePreviewReviewerAssignment(page, {
        blockId: args.blockId,
        caseId,
        role,
        username,
      });
    }
  }
  return plan ?? getPreviewPayload(page, args.blockId);
}

function selectedAcceptedVersion(
  plan: AssignmentPreviewResponse,
  acceptedVersionId?: string | null,
): AcceptedVersionSummary {
  const acceptedVersion = acceptedVersionId
    ? plan.accepted_versions.find((version) => version.id === acceptedVersionId)
    : plan.selected_accepted_version ?? latestFreshAcceptedVersion(plan);
  if (!acceptedVersion) {
    throw new Error("No accepted Planner Studio version was available to publish.");
  }
  return acceptedVersion;
}

export async function publishTaskWorkspacePreviewViaApi(
  page: Page,
  blockId: string,
  options: PublishTaskWorkspacePreviewViaApiOptions = {},
) {
  const plan = await getAssignmentPlan(page, blockId, options.acceptedVersionId);
  const acceptedVersion = selectedAcceptedVersion(plan, options.acceptedVersionId);
  const confirmationKeys =
    options.confirmForceRelease === false
      ? []
      : (plan.publish_preview?.force_release_required_confirmation_keys ?? []);
  return apiJson<AdminAssignmentPlanPublishMutationResponse>(
    page,
    `/api/admin/task-workspace/preview/blocks/${blockId}/versions/${acceptedVersion.id}/publish`,
    {
      body: {
        confirmed_force_release_confirmation_keys: confirmationKeys,
      },
      method: "POST",
    },
  );
}

export function selectBalancedCohortAssignments(
  preview: AssignmentPreviewResponse,
  args: {
    caseIds: string[];
    secondaryCounts: Record<CohortRaterUsername, number>;
  },
) {
  const assignmentsByCase = {} as Record<string, StudyRoleAssignments>;
  const usedReviewersByCase = new Map<string, Set<CohortRaterUsername>>();
  const relevantRows = preview.task_rows
    .filter(
      (row): row is PreviewTaskRow & { role: StudyRoleCode } =>
        args.caseIds.includes(row.case_id) &&
        row.role !== null &&
        row.role !== "A",
    )
    .sort((left, right) => {
      if (left.case_id === right.case_id) {
        return left.role.localeCompare(right.role);
      }
      return left.case_id.localeCompare(right.case_id);
    });

  for (const row of relevantRows) {
    const eligibleReviewers = (row.candidate_users ?? [])
      .filter((candidate) => !candidate.excluded)
      .map((candidate) => candidate.username)
      .filter((username): username is CohortRaterUsername =>
        COHORT_RATERS.includes(username as CohortRaterUsername),
      );
    if (eligibleReviewers.length === 0) {
      throw new Error(`No cohort reviewers were eligible for ${row.case_id} ${row.role}.`);
    }
    const caseUsedReviewers = usedReviewersByCase.get(row.case_id) ?? new Set<CohortRaterUsername>();
    const availableReviewers = eligibleReviewers.filter(
      (username) => !caseUsedReviewers.has(username),
    );
    const pool = availableReviewers.length > 0 ? availableReviewers : eligibleReviewers;
    const selectedReviewer = [...pool].sort((left, right) => {
      const countDifference = args.secondaryCounts[left] - args.secondaryCounts[right];
      if (countDifference !== 0) {
        return countDifference;
      }
      return left.localeCompare(right);
    })[0];
    assignmentsByCase[row.case_id] = {
      ...(assignmentsByCase[row.case_id] ?? {}),
      [row.role]: selectedReviewer,
    };
    args.secondaryCounts[selectedReviewer] += 1;
    caseUsedReviewers.add(selectedReviewer);
    usedReviewersByCase.set(row.case_id, caseUsedReviewers);
  }

  for (const caseId of args.caseIds) {
    const assignments = assignmentsByCase[caseId];
    if (!assignments?.B || !assignments?.C || !assignments?.D) {
      throw new Error(`Incomplete cohort reviewer assignments for ${caseId}.`);
    }
  }
  return assignmentsByCase;
}

export async function getCaseSummary(page: Page, caseId: string) {
  return apiJson<CaseSummaryResponse>(page, `/api/cases/${caseId}`);
}

export async function getTaskContext(page: Page, taskId: string) {
  return apiJson<TaskContextResponse>(page, `/api/tasks/${taskId}/context`);
}

function textEntry(value: string) {
  return { explicit_blank: false, value };
}

function buildManualChartReviewPayload(prefix: string) {
  return {
    sections: CHART_REVIEW_SECTIONS.map((section, index) => ({
      entry: textEntry(`${prefix} ${index + 1}`),
      key: section.key,
      label: section.label,
    })),
  };
}

function buildChatEhrChartReviewPayload(prefix: string) {
  return {
    lookback: {
      custom_end_date: null,
      custom_start_date: null,
      option: "3_months",
    },
    raw_text: buildChatEhrRaw(prefix),
    sections: CHART_REVIEW_SECTIONS.map((section, index) => ({
      entry: textEntry(`${prefix} ${index + 1}`),
      key: section.key,
      label: section.label,
    })),
  };
}

function buildUtilityQuestionnairePayload(prefix: string) {
  return {
    clinical_impact: "No Impact",
    clinical_impact_rationale: textEntry(""),
    near_miss: false,
    near_miss_rationale: textEntry(""),
    sections: CHART_REVIEW_SECTIONS.map((section, index) => ({
      key: section.key,
      rationale: textEntry(`${prefix} rationale ${index + 1}`),
      rating: "Helpful",
        harm_severity: 0,
        operational_consequence: 0,
    })),
  };
}

function buildEfficiencyQuestionnairePayload(prefix: string) {
  return {
    additional_manual_chart_review: true,
    reason: textEntry(`${prefix} additional manual chart review rationale`),
  };
}

function commandId(prefix: string) {
  const suffix =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `${prefix}-${suffix}`;
}

function replayableWorkflowTimerEvents(args: {
  commandId: string;
  commandType: WorkflowCommandType;
  taskWorkArtifactId: string;
}) {
  if (
    ![
      "ANES_A_INITIAL_PLAN_COMPLETE",
      "ANES_A_UPDATED_PLAN_COMPLETE",
      "TASK_PLAN_COMPLETE",
      "TASK_SUBMIT",
    ].includes(args.commandType)
  ) {
    return [];
  }
  const anchor = Date.now() - 10_000;
  return [
    {
      client_event_id: `${args.commandId}-started`,
      client_id: "e2e-workflow-command",
      client_occurred_at: new Date(anchor - 10_000).toISOString(),
      client_sent_at: new Date(anchor - 9_000).toISOString(),
      client_sequence: 0,
      client_session_id: "e2e-workflow-command-session",
      event_type: "TASK_STARTED",
      metadata: { source: "playwright-workflow-command-helper" },
      raw_elapsed_seconds: 0,
      system_active_seconds: 0,
      task_work_artifact_id: args.taskWorkArtifactId,
    },
    {
      client_event_id: `${args.commandId}-heartbeat`,
      client_id: "e2e-workflow-command",
      client_occurred_at: new Date(anchor).toISOString(),
      client_sent_at: new Date(anchor + 1_000).toISOString(),
      client_sequence: 1,
      client_session_id: "e2e-workflow-command-session",
      event_type: "TASK_HEARTBEAT",
      metadata: { source: "playwright-workflow-command-helper" },
      raw_elapsed_seconds: 10,
      system_active_seconds: 10,
      task_work_artifact_id: args.taskWorkArtifactId,
    },
  ];
}

export async function postWorkflowCommandViaApi(
  page: Page,
  args: {
    commandType: WorkflowCommandType;
    decision?: string | null;
    formJson?: JsonValue;
    planText?: string;
    questionnaireJson?: JsonValue;
    reason?: string | null;
    taskId: string;
  },
): Promise<WorkflowCommandResponse> {
  const context = await getTaskContext(page, args.taskId);
  const artifact = context.current_work_artifact;
  if (!artifact) {
    throw new Error(`Task ${args.taskId} has no active work artifact.`);
  }
  const leaseIdentity = await acquireE2ETaskLease(page, args.taskId, artifact.id);
  const resolvedCommandId = commandId("e2e-workflow-command");
  const response = await apiJson<WorkflowCommandResponse>(page, `/api/tasks/${args.taskId}/workflow-command`, {
    body: {
      command_id: resolvedCommandId,
      command_type: args.commandType,
      decision: args.decision ?? null,
      expected_final_version: artifact.final_version,
      expected_task_work_artifact_id: artifact.id,
      form_json: args.formJson ?? {},
      lease_identity: leaseIdentity,
      plan_text: args.planText ?? "",
      questionnaire_json: args.questionnaireJson ?? {},
      reason: args.reason ?? null,
      self_reported_inactive_seconds: 0,
      timer_events: replayableWorkflowTimerEvents({
        commandId: resolvedCommandId,
        commandType: args.commandType,
        taskWorkArtifactId: artifact.id,
      }),
      timer_snapshot: {
        raw_elapsed_seconds: 0,
        system_active_seconds: 0,
      },
    },
    method: "POST",
  });
  if (response.status !== "completed") {
    throw new Error(
      `Workflow command ${args.commandType} for task ${args.taskId} was ${response.status}: ${response.error_message ?? "no error message"}`,
    );
  }
  return response;
}

async function startTaskActivityViaApi(page: Page, taskId: string) {
  const context = await getTaskContext(page, taskId);
  const artifact = context.current_work_artifact;
  if (!artifact) {
    throw new Error(`Task ${taskId} has no active work artifact.`);
  }
  const leaseIdentity = await acquireE2ETaskLease(page, taskId, artifact.id);
  const clientTimestamp = new Date().toISOString();
  const eventId = commandId("e2e-task-started");
  return apiJson(page, `/api/tasks/${taskId}/activity`, {
    body: {
      client_event_id: eventId,
      client_id: "e2e-activity-helper",
      client_occurred_at: clientTimestamp,
      client_sent_at: clientTimestamp,
      client_sequence: 0,
      client_session_id: "e2e-activity-helper-session",
      event_type: "TASK_STARTED",
      lease_identity: leaseIdentity,
      metadata: { source: "playwright-api-helper" },
      raw_elapsed_seconds: 0,
      system_active_seconds: 0,
      task_work_artifact_id: artifact.id,
    },
    method: "POST",
  });
}

function isStudyRoleCode(role: WorkspaceItem["role"]): role is StudyRoleCode {
  return role === "B" || role === "C" || role === "D";
}

export function normalizeLiveTaskWorkspaceItem(
  item: WorkspaceItem,
): NormalizedLiveTask | null {
  if (!isStudyRoleCode(item.role)) {
    return null;
  }
  const taskId = item.current?.task_id ?? item.task_id ?? null;
  if (!taskId) {
    return null;
  }
  const assigneeDisplayName =
    item.current?.assignee_display_name ?? item.assignee_display_name ?? null;
  return {
    assigneeDisplayName,
    assigneeUserId: item.current?.assignee_user_id ?? item.assignee_user_id ?? null,
    assigneeUsername: assigneeDisplayName
      ? DISPLAY_NAME_TO_USERNAME[assigneeDisplayName] ?? null
      : null,
    caseId: item.case_id,
    dueAt: item.current?.due_at ?? item.due_at ?? null,
    role: item.role,
    status: item.current?.status ?? item.status,
    taskId,
    workspaceItem: item,
  };
}

export async function listNormalizedLiveTasks(
  page: Page,
  args: {
    blockId: string;
    caseId?: string;
    role?: StudyRoleCode;
    status?: string;
  },
) {
  const items = await getWorkspaceItems(page, args);
  return items.flatMap((item) => {
    const normalized = normalizeLiveTaskWorkspaceItem(item);
    return normalized ? [normalized] : [];
  });
}

export async function getNormalizedLiveTask(
  page: Page,
  args: {
    blockId: string;
    caseId: string;
    role: StudyRoleCode;
    status?: string;
  },
) {
  const tasks = await listNormalizedLiveTasks(page, args);
  const matchingTasks = tasks.filter(
    (task) => task.caseId === args.caseId && task.role === args.role,
  );
  if (matchingTasks.length !== 1) {
    throw new Error(
      `Expected exactly one live task for ${args.caseId} Anes-${args.role} in block ${args.blockId}, found ${matchingTasks.length}. Available tasks: ${JSON.stringify(tasks)}`,
    );
  }
  return matchingTasks[0];
}

function leaseIdentityFromEditLeaseResponse(
  requestIdentity: E2ETaskLeaseIdentityBase,
  response: TaskEditLeaseResponse | null,
  action: "acquire" | "takeover",
  taskId: string,
): E2ETaskLeaseIdentity {
  const leaseGeneration = response?.lease?.lease_generation;
  if (typeof leaseGeneration !== "number" || !Number.isFinite(leaseGeneration)) {
    throw new Error(
      `E2E edit lease ${action} for task ${taskId} did not return lease.lease_generation.`,
    );
  }
  return {
    ...requestIdentity,
    lease_generation: leaseGeneration,
  };
}

async function acquireE2ETaskLease(
  page: Page,
  taskId: string,
  taskWorkArtifactId: string,
): Promise<E2ETaskLeaseIdentity> {
  const suffix =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  const requestIdentity: E2ETaskLeaseIdentityBase = {
    client_device_id: `device-e2e-${suffix}`,
    client_session_id: `session-e2e-${suffix}`,
    tab_instance_id: `tab-e2e-${suffix}`,
    task_work_artifact_id: taskWorkArtifactId,
  };
  const acquire = await apiJsonWithStatus<TaskEditLeaseResponse>(
    page,
    `/api/tasks/${taskId}/edit-lease/acquire`,
    {
      method: "POST",
      body: requestIdentity,
    },
  );
  if (acquire.ok) {
    return leaseIdentityFromEditLeaseResponse(
      requestIdentity,
      acquire.body,
      "acquire",
      taskId,
    );
  }
  const takeover = await apiJson<TaskEditLeaseResponse>(
    page,
    `/api/tasks/${taskId}/edit-lease/takeover`,
    {
      method: "POST",
      body: {
        ...requestIdentity,
        takeover_reason: "E2E terminal workflow helper",
      },
    },
  );
  return leaseIdentityFromEditLeaseResponse(
    requestIdentity,
    takeover,
    "takeover",
    taskId,
  );
}

async function postReviewerEligibilityWorkflowCommand(
  page: Page,
  args: {
    taskId: string;
    decision: "attested_eligible" | "declined_prior_care" | "declined_insufficient_expertise";
    reason?: string;
  },
) {
  const context = await getTaskContext(page, args.taskId);
  const artifact = context.current_work_artifact;
  if (!artifact) {
    throw new Error(`Task ${args.taskId} has no active work artifact.`);
  }
  const leaseIdentity = await acquireE2ETaskLease(page, args.taskId, artifact.id);
  const commandId =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `workflow-command-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return apiJson<{ result_json?: { task_released?: boolean }; task_released?: boolean }>(
    page,
    `/api/tasks/${args.taskId}/workflow-command`,
    {
      method: "POST",
      body: {
        command_id: commandId,
        command_type: `ANES_${context.task.role}_REVIEWER_ELIGIBILITY_DECISION`,
        decision: args.decision,
        expected_final_version: artifact.final_version,
        expected_task_work_artifact_id: artifact.id,
        lease_identity: leaseIdentity,
        reason: args.reason ?? null,
        self_reported_inactive_seconds: 0,
        timer_events: [],
        timer_snapshot: {
          raw_elapsed_seconds: 0,
          system_active_seconds: 0,
        },
      },
    },
  );
}

export async function getWorkspaceItems(
  page: Page,
  args: {
    blockId: string;
    caseId?: string;
    assignmentAttentionState?: string;
    role?: StudyRoleCode;
    status?: string;
  },
) {
  const params = new URLSearchParams({
    page: "1",
    page_size: "50",
    block_id: args.blockId,
  });
  if (args.caseId) {
    params.set("case_id", args.caseId);
  }
  if (args.role) {
    params.set("role", args.role);
  }
  if (args.status) {
    params.set("live_task_status", args.status);
  }
  if (args.assignmentAttentionState) {
    params.set("assignment_attention_state", args.assignmentAttentionState);
  }
  const response = await apiJson<{ items: WorkspaceItem[] }>(
    page,
    `/api/admin/task-workspace/live/tasks?${params.toString()}`,
  );
  return response.items;
}

export async function getAssignedReviewerUsernames(
  page: Page,
  args: {
    blockId: string;
    caseId: string;
  },
) {
  const items = await getWorkspaceItems(page, {
    blockId: args.blockId,
    caseId: args.caseId,
  });
  const assignments = {} as Partial<Record<StudyRoleCode, StudySimUsername>>;
  for (const role of ["B", "C", "D"] as const) {
    const roleItems = items.filter((entry) => entry.role === role);
    const item = roleItems.find(
      (entry) => entry.current?.assignee_display_name || entry.assignee_display_name,
    );
    const assigneeDisplayName =
      item?.current?.assignee_display_name ?? item?.assignee_display_name ?? null;
    if (!assigneeDisplayName) {
      throw new Error(
        `No assignee was found for ${role} on case ${args.caseId}. Available role rows: ${JSON.stringify(roleItems)}`,
      );
    }
    const username = DISPLAY_NAME_TO_USERNAME[assigneeDisplayName];
    if (!username) {
      throw new Error(
        `Unknown study simulation reviewer "${assigneeDisplayName}" for ${role}.`,
      );
    }
    assignments[role] = username;
  }
  return assignments as Record<StudyRoleCode, StudySimUsername>;
}

function reviewerUsernameFromText(text: string): CohortReviewerUsername | null {
  const trimmed = text.trim();
  for (const username of Object.keys(DISPLAY_NAMES) as StudySimUsername[]) {
    if (username === "admin") {
      continue;
    }
    const displayName = DISPLAY_NAMES[username];
    if (
      trimmed === displayName ||
      trimmed === username ||
      trimmed.includes(`(${username})`) ||
      trimmed.includes(displayName) ||
      new RegExp(`\\b${username}\\b`).test(trimmed)
    ) {
      return username;
    }
  }
  return null;
}

export async function getAssignedReviewerUsernamesFromLiveTable(
  page: Page,
  args: {
    caseId: string;
  },
) {
  const url = new URL(page.url());
  const blockId = url.searchParams.get("block_id");
  if (blockId) {
    return getAssignedReviewerUsernames(page, {
      blockId,
      caseId: args.caseId,
    });
  }
  const rows = page
    .locator(".assignment-detail-table [data-admin-table-row='true']")
    .filter({ hasText: args.caseId });
  await expect.poll(async () => rows.count(), { timeout: 20_000 }).toBeGreaterThan(0);
  const rowCount = await rows.count();
  const assignments = {} as Partial<Record<StudyRoleCode, StudySimUsername>>;
  for (let index = 0; index < rowCount; index += 1) {
    const row = rows.nth(index);
    const roleLabel = (await row.locator("[data-column-key='role']").innerText()).trim();
    const roleMatch = roleLabel.match(/Anes-([BCD])/);
    if (!roleMatch) {
      throw new Error(`Unable to resolve reviewer role from "${roleLabel}" for ${args.caseId}.`);
    }
    const role = roleMatch[1] as StudyRoleCode;
    const assigneeText = (await row.locator("[data-column-key='assignee'] strong").first().innerText()).trim();
    const username = reviewerUsernameFromText(assigneeText);
    if (!username) {
      throw new Error(
        `Unable to resolve reviewer username from "${assigneeText}" for ${args.caseId} ${role}.`,
      );
    }
    assignments[role] = username;
  }
  return assignments as Record<StudyRoleCode, StudySimUsername>;
}

export async function getCompletedTaskCountsByUsername(
  page: Page,
  usernames: CohortReviewerUsername[],
) {
  const [tasks, users] = await Promise.all([
    apiJson<TaskSummaryResponse[]>(page, "/api/tasks?all_tasks=true"),
    apiJson<UserSummaryResponse[]>(page, "/api/admin/users"),
  ]);
  const userIdToUsername = new Map(
    users
      .filter((user) => usernames.includes(user.username as CohortReviewerUsername))
      .map((user) => [user.id, user.username as CohortReviewerUsername]),
  );
  const counts = Object.fromEntries(
    usernames.map((username) => [
      username,
      { A: 0, B: 0, C: 0, D: 0, secondary: 0 },
    ]),
  ) as Record<
    CohortReviewerUsername,
    { A: number; B: number; C: number; D: number; secondary: number }
  >;
  for (const task of tasks) {
    if (task.status !== "task_locked" || !task.assignee_user_id) {
      continue;
    }
    const username = userIdToUsername.get(task.assignee_user_id);
    if (!username) {
      continue;
    }
    counts[username][task.role] += 1;
    if (task.role !== "A") {
      counts[username].secondary += 1;
    }
  }
  return counts;
}

export async function getCaseParticipants(page: Page, caseId: string) {
  return apiJson<CaseParticipantsResponse>(page, `/api/cases/${caseId}/participants`);
}

export async function addParticipantViaApi(
  page: Page,
  args: {
    caseId: string;
    username: Exclude<StudySimUsername, "admin">;
  },
) {
  const users = await apiJson<UserSummaryResponse[]>(page, "/api/admin/users");
  const user = users.find((entry) => entry.username === args.username);
  if (!user) {
    throw new Error(`Unable to resolve participant user "${args.username}".`);
  }
  await apiJson(
    page,
    `/api/admin/task-workspace/cases/${args.caseId}/participants?mode=live`,
    {
      body: { user_id: user.id },
      method: "POST",
    },
  );
  return getCaseParticipants(page, args.caseId);
}

export async function assertNoAdminActionArtifacts(page: Page, blockId: string) {
  expect(
    await getWorkspaceItems(page, {
      blockId,
      status: "task_needs_reassignment",
    }),
  ).toEqual([]);
  expect(
    await getWorkspaceItems(page, {
      blockId,
      status: "task_overdue_escalated",
    }),
  ).toEqual([]);
  expect(
    await getWorkspaceItems(page, {
      blockId,
      assignmentAttentionState: "escalated_to_admin",
    }),
  ).toEqual([]);
}

function assertNoCaseLifecycleAdminAction(
  summary: AdminWorkspaceCaseLifecycleSummary,
  label: string,
) {
  expect(summary.public_action_status, label).toBe("none");
  expect(summary.public_action_bucket, label).toBe("no_action");
  expect(summary.visible_reasons, label).toEqual([]);
  expect(summary.has_visible_lifecycle_finding, label).toBe(false);
  expect(summary.has_visible_lifecycle_action, label).toBe(false);
  expect(summary.has_visible_needs_reassignment, label).toBe(false);
  expect(summary.has_visible_assignment_concern_escalated, label).toBe(false);
  expect(summary.has_visible_protocol_deviation, label).toBe(false);
  expect(summary.has_visible_blocking_integrity, label).toBe(false);
  expect(summary.has_visible_lifecycle_issue, label).toBe(false);
  expect(summary.finding_summary.status, label).toBe("none");
  expect(summary.finding_summary.primary_code, label).toBeNull();
  expect(summary.finding_summary.categories, label).toEqual([]);
}

async function expectNoAdminActionCaseListRows(
  page: Page,
  args: {
    blockId: string;
    caseId?: string;
  },
) {
  for (const adminAction of [
    "action_required",
    "assignment_concern_escalated",
    "needs_reassignment",
    "protocol_deviation",
  ] as const satisfies readonly AdminActionFilter[]) {
    const params = new URLSearchParams({
      admin_action: adminAction,
      block_id: args.blockId,
      page: "1",
      page_size: "50",
    });
    if (args.caseId) {
      params.set("case_id", args.caseId);
    }
    const response = await apiJson<AdminWorkspaceCaseListResponse>(
      page,
      `/api/admin/cases?${params.toString()}`,
    );
    expect(
      response.items.map((item) => item.case_id),
      `Unexpected ${adminAction} case rows for ${JSON.stringify(args)}`,
    ).toEqual([]);
    expect(response.total, `Unexpected ${adminAction} case count for ${JSON.stringify(args)}`).toBe(0);
  }
}

export async function assertNoAdminActionArtifactsForCompletedCases(
  page: Page,
  args: {
    blockIds: readonly string[];
    caseIds: readonly string[];
  },
) {
  for (const blockId of args.blockIds) {
    await assertNoAdminActionArtifacts(page, blockId);
    await expectNoAdminActionCaseListRows(page, { blockId });
  }

  for (const blockId of args.blockIds) {
    for (const caseId of args.caseIds) {
      await expectNoAdminActionCaseListRows(page, { blockId, caseId });
    }
  }

  for (const caseId of args.caseIds) {
    const detail = await apiJson<AdminWorkspaceCaseDetail>(
      page,
      `/api/admin/cases/${caseId}`,
    );
    expect(detail.case.case_status, `Expected ${caseId} to be complete`).toBe("case_complete");
    assertNoCaseLifecycleAdminAction(detail.case.lifecycle_summary, `case ${caseId}`);
    for (const taskDetail of detail.task_details) {
      if (taskDetail.role === "B" || taskDetail.role === "C" || taskDetail.role === "D") {
        expect(
          taskDetail.assignment_attention_state,
          `${caseId} Anes-${taskDetail.role} assignment attention`,
        ).toBe("clear");
        expect(
          taskDetail.active_assignment_concern_status,
          `${caseId} Anes-${taskDetail.role} active assignment concern`,
        ).toBeNull();
        expect(
          taskDetail.has_protocol_deviation,
          `${caseId} Anes-${taskDetail.role} protocol deviation`,
        ).toBe(false);
      }
    }
  }
}

export async function assertCompletedLiveTaskRowsVisible(
  page: Page,
  args: {
    blockId: string;
    caseIds: readonly string[];
  },
) {
  await openAdminLive(page, {
    blockId: args.blockId,
    status: "task_locked",
  });
  await expect(page).toHaveURL(/live_task_status=task_locked/);
  await expect(
    page.getByRole("heading", { name: /Completed Tasks|Phase 2 Active Tasks/ }),
  ).toBeVisible();

  const rows = page.locator(".assignment-detail-table [data-admin-table-row='true']");
  await expect.poll(async () => rows.count(), { timeout: 20_000 }).toBeGreaterThanOrEqual(
    args.caseIds.length * 3,
  );

  for (const caseId of args.caseIds) {
    for (const role of ["B", "C", "D"] as const) {
      const task = await getNormalizedLiveTask(page, {
        blockId: args.blockId,
        caseId,
        role,
        status: "task_locked",
      });
      const rowParts = page.locator(
        `.assignment-detail-table [data-row-key="live:${task.taskId}"]`,
      );
      await expect(
        rowParts.locator("[data-column-key='role']").filter({ hasText: `Anes-${role}` }).first(),
        `${caseId} Anes-${role} completed role cell`,
      ).toBeVisible();
      await expect(rowParts.locator("[data-column-key='status']").first()).toContainText("Locked");
      await expect(rowParts.locator("[data-column-key='completion']").first()).toContainText(
        "Completed",
      );
      await expect(rowParts.locator("[data-column-key='completion']").first()).not.toContainText(
        "Pending",
      );
    }
  }
}

export async function createAnesACaseViaApi(
  page: Page,
  args: CreateAnesACaseViaApiArgs,
): Promise<ApiCaseSummary> {
  const procedureDate =
    args.procedureDate ?? (args.block ? dateInputWithinBlock(args.block) : undefined);
  if (!procedureDate) {
    throw new Error("createAnesACaseViaApi requires either procedureDate or block.");
  }
  return apiJson<ApiCaseSummary>(page, "/api/cases", {
    body: {
      case_classification: args.caseClassification ?? "outpatient_elective",
      participant_user_ids: args.participantUserIds ?? [],
      patient_dob: args.patientDob ?? "1980-01-01",
      patient_first_name: args.firstName ?? "Study",
      patient_last_name: args.lastName ?? "Sim",
      patient_mrn: args.mrn,
      procedure_date: procedureDate,
      procedure_name: args.procedureName,
      rater_service: args.raterService ?? "OR",
      surgical_specialty: args.specialty ?? "Cardiothoracic & Vascular Surgery",
    },
    method: "POST",
  });
}

export async function completeAnesAWorkflowViaApi(
  page: Page,
  caseId: string,
  options: CompleteAnesAWorkflowViaApiOptions = {},
) {
  const initialSummary = await getCaseSummary(page, caseId);
  if (!initialSummary.anes_a_workflow_task_id) {
    throw new Error(`Case ${caseId} is missing an Anes-A workflow task id.`);
  }
  const taskId = initialSummary.anes_a_workflow_task_id;
  await startTaskActivityViaApi(page, taskId);
  await postWorkflowCommandViaApi(page, {
    commandType: "ANES_A_INITIAL_PLAN_COMPLETE",
    formJson: {
      manual_chart_review: buildManualChartReviewPayload(
        options.manualChartReviewPrefix ?? `Manual ${caseId}`,
      ),
    },
    planText: options.initialPlanText ?? `Initial anesthetic plan for ${caseId}`,
    taskId,
  });
  await postWorkflowCommandViaApi(page, {
    commandType: "ANES_A_CHAT_EHR_CHART_REVIEW_COMPLETE",
    formJson: buildChatEhrChartReviewPayload(options.chatEhrPrefix ?? `ChatEHR ${caseId}`),
    taskId,
  });

  const afterChatSummary = await getCaseSummary(page, caseId);
  if (afterChatSummary.subset_selected) {
    await postWorkflowCommandViaApi(page, {
      commandType: "ANES_A_UPDATED_PLAN_COMPLETE",
      planText: options.updatedPlanText ?? `Updated anesthetic plan for ${caseId}`,
      taskId,
    });
    await postWorkflowCommandViaApi(page, {
      commandType: "TASK_SUBMIT",
      planText: options.updatedPlanText ?? `Updated anesthetic plan for ${caseId}`,
      questionnaireJson: buildUtilityQuestionnairePayload(
        options.questionnairePrefix ?? caseId,
      ),
      taskId,
    });
  }

  const taskContext = await getTaskContext(page, taskId);
  expect(taskContext.task.status).toBe("task_locked");
  expect(taskContext.case.status).toBe("case_phase_1_ready");
  return taskContext;
}

export async function createAndCompleteAnesACaseViaApi(
  page: Page,
  args: CreateAndCompleteAnesACaseViaApiArgs,
) {
  const caseSummary = await createAnesACaseViaApi(page, args);
  await completeAnesAWorkflowViaApi(page, caseSummary.case_id, args);
  return caseSummary.case_id;
}

export async function createCaseAndOpenWorkflow(
  page: Page,
  args: {
    block: StudyBlockSummary;
    firstName?: string;
    lastName?: string;
    mrn: string;
    procedureName: string;
    caseClassification?: "outpatient_elective" | "inpatient_urgent";
    specialty?: string;
  },
) {
  await ensureDashboard(page);
  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, args.mrn, args.firstName ?? "Study", args.lastName ?? "Sim");
  await fillNewCaseDates(page, {
    patientDob: "1980-01-01",
    procedureDate: dateInputWithinBlock(args.block),
    caseClassification: args.caseClassification ?? "outpatient_elective",
  });
  await page
    .getByRole("radio", {
      name: args.specialty ?? "Cardiothoracic & Vascular Surgery",
      exact: true,
    })
    .check();
  await page.getByTestId("create-case-procedure-name").fill(args.procedureName);
  await page.getByTestId("create-case-submit").click();
  const anesAReminder = page.getByRole("dialog", { name: "Anes-A Case Entry Reminder" });
  const reminderVisible =
    (await anesAReminder.waitFor({ state: "visible", timeout: 2_000 }).then(() => true).catch(() => false));
  if (reminderVisible) {
    await anesAReminder.getByRole("button", { name: "Proceed With Case Creation" }).click();
  }
  await expect(page.getByTestId("page-path-segment-2")).toHaveText(
    /Anes-A (Workflow|Manual Chart Review & Plan)/,
  );
  const caseId = page.url().match(/\/cases\/([0-9A-F]{8})/)?.[1];
  if (!caseId) {
    throw new Error("Unable to extract the created case ID from the URL.");
  }
  return caseId;
}

export async function completeOpenAnesAWorkflow(page: Page, caseId: string) {
  await completeOpenAnesAInitialPlanStep(page, caseId);
  await completeOpenAnesAChatEhrStep(page, caseId);

  const caseSummary = await getCaseSummary(page, caseId);
  const dashboardHeading = page.getByRole("heading", { name: "Task Dashboard", exact: true });
  if (caseSummary.subset_selected) {
    await completeOpenAnesAUpdatedPlanStep(page, caseId);
    const refreshedCaseSummary = await getCaseSummary(page, caseId);
    if (!refreshedCaseSummary.anes_a_workflow_task_id) {
      throw new Error(`Case ${caseId} is missing an Anes-A task id after updated plan.`);
    }
    await completeOpenAnesAUtilityQuestionnaire(
      page,
      caseId,
      refreshedCaseSummary.anes_a_workflow_task_id,
    );
    await expect(dashboardHeading).toBeVisible({ timeout: 20_000 });
  }

  const refreshedCaseSummary = await getCaseSummary(page, caseId);
  expect(refreshedCaseSummary.anes_a_workflow_task_id).toBeTruthy();
  const taskContext = await getTaskContext(page, refreshedCaseSummary.anes_a_workflow_task_id!);
  expect(taskContext.task.status).toBe("task_locked");
  expect(taskContext.case.status).toBe("case_phase_1_ready");

  await page.goto("/");
  await expect(dashboardHeading).toBeVisible();
  await expect(page.getByRole("link", { name: new RegExp(caseId) })).toBeVisible();
}

export async function createAndCompleteAnesACase(
  page: Page,
  args: {
    block: StudyBlockSummary;
    mrn: string;
    procedureName: string;
    specialty?: string;
  },
) {
  const caseId = await createCaseAndOpenWorkflow(page, args);
  await completeOpenAnesAWorkflow(page, caseId);
  return caseId;
}

export async function dispatchCaseWithAssignments(
  page: Page,
  args: {
    assignments?: Partial<Record<StudyRoleCode, CohortReviewerUsername>>;
    blockId: string;
    caseId: string;
    confirmForceRelease?: boolean;
    recompute?: boolean;
  },
) {
  await openAdminPreview(page, {
    blockId: args.blockId,
    caseId: args.caseId,
  });
  if (args.assignments) {
    for (const [role, username] of Object.entries(args.assignments) as Array<
      [StudyRoleCode, CohortReviewerUsername]
    >) {
      await forcePreviewReviewerAssignment(page, {
        blockId: args.blockId,
        caseId: args.caseId,
        role,
        username,
      });
    }
  }
  await finalizeAdminDispatch(page, {
    confirmForceRelease: args.confirmForceRelease,
    recompute: args.recompute ?? !args.assignments,
  });
  return listNormalizedLiveTasks(page, {
    blockId: args.blockId,
    caseId: args.caseId,
  });
}

export async function createAndDispatchAnesACase(
  adminPage: Page,
  creatorPage: Page,
  args: {
    assignments?: Partial<Record<StudyRoleCode, CohortReviewerUsername>>;
    block: StudyBlockSummary;
    caseClassification?: "outpatient_elective" | "inpatient_urgent";
    closeReason?: string;
    firstName?: string;
    lastName?: string;
    mrn: string;
    procedureName: string;
    specialty?: string;
  },
) {
  const caseId = await createCaseAndOpenWorkflow(creatorPage, args);
  await completeOpenAnesAWorkflow(creatorPage, caseId);
  await setClockToBlockClose(
    adminPage,
    args.block,
    args.closeReason ?? `playwright_dispatch_${caseId}`,
  );
  const liveTasks = await dispatchCaseWithAssignments(adminPage, {
    assignments: args.assignments,
    blockId: args.block.id,
    caseId,
  });
  return {
    caseId,
    liveTasks,
  };
}

export async function openTaskFromDashboard(page: Page, blockLabel: string, caseId: string) {
  await page.context().setOffline(false);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Task Dashboard", exact: true })).toBeVisible({
    timeout: 20_000,
  });
  const tasks = await listDashboardTasks(page);
  const task = tasks.find(
    (candidate) =>
      candidate.caseId === caseId &&
      !candidate.completed &&
      candidate.blockLabel === blockLabel,
  );
  if (!task) {
    throw new Error(
      `Unable to find pending task for ${caseId} in ${blockLabel}. Available tasks: ${JSON.stringify(tasks)}`,
    );
  }
  await openRaterDashboardTask(page, task);
  await page.waitForURL((url) => url.pathname.startsWith("/cases/") || url.pathname.startsWith("/tasks/"));
}

export async function startReviewerTask(
  page: Page,
  args: {
    blockLabel: string;
    caseId: string;
    role: StudyRoleCode;
  },
) {
  await page.context().setOffline(false);
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Task Dashboard", exact: true })).toBeVisible({
    timeout: 20_000,
  });
  const tasks = await listDashboardTasks(page);
  const task = tasks.find(
    (candidate) =>
      candidate.caseId === args.caseId &&
      !candidate.completed &&
      candidate.blockLabel === args.blockLabel &&
      candidate.role === args.role,
  );
  if (!task) {
    throw new Error(
      `Unable to find pending ${args.role} task for ${args.caseId} in ${args.blockLabel}. Available tasks: ${JSON.stringify(tasks)}`,
    );
  }
  await openRaterDashboardTask(page, task);
  await page.waitForURL((url) => url.pathname.startsWith("/tasks/"));
  const taskId = await prepareOpenReviewerTask(page, args);
  const taskContext = await getTaskContext(page, taskId);
  const expectedStartedStatus =
    taskContext.task.status === "task_overdue_warning" ||
    taskContext.task.status === "task_overdue_escalated"
      ? taskContext.task.status
      : "task_in_progress";
  if (taskContext.task.status !== "task_in_progress") {
    await expect
      .poll(async () => (await getTaskContext(page, taskId)).task.status, {
        timeout: 10_000,
      })
      .toBe(expectedStartedStatus);
  }
  await page.goto(`/tasks/${taskId}?view=plan`, { waitUntil: "domcontentloaded" });
  await prepareOpenReviewerTask(page, { ...args, expectEditablePlan: true });
  return taskId;
}

export async function completeReviewerTask(
  page: Page,
  args: {
    blockLabel: string;
    caseId: string;
    role: StudyRoleCode;
  },
) {
  const taskId = await startReviewerTask(page, args);
  await completeReviewerTaskUi(page, args);
  await expect
    .poll(async () => (await getTaskContext(page, taskId)).task.status, {
      timeout: 20_000,
    })
    .toBe("task_locked");
}

export async function completeSecondaryReviewerTaskViaApi(
  page: Page,
  args: CompleteSecondaryReviewerTaskViaApiArgs,
) {
  const task =
    args.taskId ??
    (
      await getNormalizedLiveTask(args.adminPage ?? page, {
        blockId: args.blockId,
        caseId: args.caseId,
        role: args.role,
      })
    ).taskId;
  const initialContext = await getTaskContext(page, task);
  const eligibilityStatus = initialContext.workflow.reviewer_eligibility_status ?? null;
  if (eligibilityStatus !== "attested_eligible") {
    await postWorkflowCommandViaApi(page, {
      commandType: `ANES_${args.role}_REVIEWER_ELIGIBILITY_DECISION`,
      decision: "attested_eligible",
      taskId: task,
    });
  }
  await startTaskActivityViaApi(page, task);

  const planText = args.planText ?? `${args.role} anesthetic plan for ${args.caseId}`;
  await postWorkflowCommandViaApi(page, {
    commandType: "TASK_PLAN_COMPLETE",
    planText,
    taskId: task,
  });
  await postWorkflowCommandViaApi(page, {
    commandType: "TASK_SUBMIT",
    planText,
    questionnaireJson:
      args.role === "D"
        ? buildEfficiencyQuestionnairePayload(args.questionnairePrefix ?? args.caseId)
        : buildUtilityQuestionnairePayload(args.questionnairePrefix ?? args.caseId),
    taskId: task,
  });
  await expect
    .poll(async () => (await getTaskContext(page, task)).task.status, {
      timeout: 20_000,
    })
    .toBe("task_locked");
  return getTaskContext(page, task);
}

export async function declineReviewerTaskViaApi(
  page: Page,
  args: {
    taskId: string;
    decision?: "declined_prior_care" | "declined_insufficient_expertise";
    reason: string;
  },
) {
  await postReviewerEligibilityWorkflowCommand(page, {
    taskId: args.taskId,
    decision: args.decision ?? "declined_prior_care",
    reason: args.reason,
  });
}

export async function openAdminPreview(page: Page, args: { blockId: string; caseId?: string; role?: StudyRoleCode }) {
  const expectedUrl = buildTaskWorkspaceUrl({
    mode: "preview",
    blockId: args.blockId,
    caseId: args.caseId,
    role: args.role,
  });
  const sessionErrorText = "Unable to verify your session.";
  const diagnostics: unknown[] = [];
  let retriedSessionError = false;

  const waitForExpectedPreviewUrl = async () => {
    await page.waitForURL((url) => {
      if (url.pathname !== "/admin/cases") {
        return false;
      }
      if (url.searchParams.get("mode") !== "preview") {
        return false;
      }
      if (url.searchParams.get("block_id") !== args.blockId) {
        return false;
      }
      if (url.searchParams.get("block_scope") !== "block") {
        return false;
      }
      if (args.caseId && url.searchParams.get("case_id") !== args.caseId) {
        return false;
      }
      if (args.role && url.searchParams.get("role") !== args.role) {
        return false;
      }
      return true;
    });
  };

  const navigateToExpectedPreviewUrl = async () => {
    await page.goto(expectedUrl);
    await waitForExpectedPreviewUrl();
  };

  const sessionErrorState = () =>
    page.locator(".page-card").filter({ hasText: sessionErrorText }).first();

  const isSessionErrorVisible = async (timeout = 1_000) =>
    sessionErrorState().isVisible({ timeout }).catch(() => false);

  const collectSessionErrorDiagnostics = async (phase: string) => {
    const pageSnapshot = await page.evaluate(() => {
      const visibleHeadings = Array.from(document.querySelectorAll("h1, h2, h3, [role='heading']"))
        .filter((element) => {
          const style = window.getComputedStyle(element);
          const rect = element.getBoundingClientRect();
          return style.display !== "none" && style.visibility !== "hidden" && rect.width > 0 && rect.height > 0;
        })
        .map((element) => element.textContent?.trim().replace(/\s+/g, " ") ?? "")
        .filter(Boolean)
        .slice(0, 10);
      return {
        documentReadyState: document.readyState,
        pageTextSnippet: document.body?.innerText.trim().replace(/\s+/g, " ").slice(0, 500) ?? "",
        visibleHeadings,
      };
    });
    const apiMe = await page
      .evaluate(async () => {
        const response = await fetch("/api/me", { credentials: "include" });
        return {
          body: (await response.text()).slice(0, 500),
          status: response.status,
        };
      })
      .catch((error: unknown) => ({
        error: error instanceof Error ? error.message : String(error),
      }));
    return {
      apiMe,
      currentUrl: page.url(),
      expectedArgs: args,
      expectedUrl,
      phase,
      ...pageSnapshot,
    };
  };

  const retrySessionErrorOnce = async (phase: string) => {
    diagnostics.push(await collectSessionErrorDiagnostics(phase));
    if (retriedSessionError) {
      return false;
    }
    retriedSessionError = true;
    const retryButton = sessionErrorState().getByRole("button", { name: "Retry" });
    if (await retryButton.isVisible({ timeout: 1_000 }).catch(() => false)) {
      await retryButton.click();
      await page.waitForLoadState("networkidle", { timeout: 5_000 }).catch(() => undefined);
      return true;
    }
    await navigateToExpectedPreviewUrl();
    return true;
  };

  const throwSessionErrorDiagnostics = async (message: string, cause?: unknown) => {
    diagnostics.push(await collectSessionErrorDiagnostics("final failure"));
    const causeMessage = cause instanceof Error ? cause.message : cause ? String(cause) : null;
    throw new Error(
      [
        message,
        causeMessage ? `Cause: ${causeMessage}` : null,
        `Diagnostics: ${JSON.stringify(diagnostics, null, 2)}`,
      ]
        .filter(Boolean)
        .join("\n"),
    );
  };

  await navigateToExpectedPreviewUrl();
  if (await isSessionErrorVisible()) {
    await retrySessionErrorOnce("after initial navigation");
  }
  await waitForExpectedPreviewUrl();
  try {
    await expectAdminPreviewTaskWorkspace(page, args);
  } catch (error: unknown) {
    if (!(await isSessionErrorVisible())) {
      throw error;
    }
    await retrySessionErrorOnce("after workspace expectation failure");
    await waitForExpectedPreviewUrl();
    if (await isSessionErrorVisible()) {
      await throwSessionErrorDiagnostics("Admin preview session verification failed after one retry.", error);
    }
    try {
      await expectAdminPreviewTaskWorkspace(page, args);
    } catch (retryError: unknown) {
      await throwSessionErrorDiagnostics("Admin preview did not reach the task workspace after one retry.", retryError);
    }
  }
  if (await isSessionErrorVisible(250)) {
    await throwSessionErrorDiagnostics("Admin preview session verification error remained visible after one retry.");
  }
}

export async function openPlannerReviewPanel(page: Page) {
  const reviewPanel = page.getByTestId("planner-review-panel");
  if (await reviewPanel.isVisible().catch(() => false)) {
    return reviewPanel;
  }
  const applyButton = page
    .getByTestId("draft-command-summary-row")
    .getByRole("button", { name: "Review and Apply" });
  await expect(applyButton).toBeEnabled({ timeout: 20_000 });
  await applyButton.scrollIntoViewIfNeeded();
  await applyButton.click();
  try {
    await expect(reviewPanel).toBeVisible({ timeout: 5_000 });
  } catch {
    if (await reviewPanel.isVisible().catch(() => false)) {
      return reviewPanel;
    }
    await applyButton.focus();
    await page.keyboard.press("Enter");
    await expect(reviewPanel).toBeVisible({ timeout: 20_000 });
  }
  return reviewPanel;
}

export async function finalizeAdminDispatch(
  page: Page,
  options: {
    confirmForceRelease?: boolean;
    recompute?: boolean;
  } = {},
) {
  const previewView = new URL(page.url()).searchParams.get("view");
  const expectedLiveView = previewView === "matrix" ? "matrix" : "task";
  if (options.recompute ?? true) {
    await Promise.all([
      page.waitForResponse(
        (entry) =>
          entry.url().includes("/api/admin/task-workspace/preview/blocks/") &&
          entry.url().includes("/working-draft/recompute") &&
          entry.status() === 200,
      ),
      page.getByRole("button", { name: "Recompute Assignment Plan" }).click(),
    ]);
    await expect(page.locator(".app-toast").filter({ hasText: /Current plan recomputed/ }).first()).toBeVisible({
      timeout: 20_000,
    });
    await expect(page.getByTestId("draft-publish-status-chip")).not.toContainText(/Blocked/, {
      timeout: 20_000,
    });
  }
  const reviewPanel = await openPlannerReviewPanel(page);
  if (options.confirmForceRelease ?? true) {
    const forceReleaseCheckboxes = reviewPanel.locator(
      ".drawer-checkbox-row input[type='checkbox']",
    );
    const checkboxCount = await forceReleaseCheckboxes.count();
    for (let index = 0; index < checkboxCount; index += 1) {
      await forceReleaseCheckboxes.nth(index).check();
    }
  }
  const previewBlockId = new URL(page.url()).searchParams.get("block_id");
  const [publishResponse] = await Promise.all([
    page.waitForResponse(
      (entry) =>
        entry.url().includes("/api/admin/task-workspace/preview/blocks/") &&
        entry.url().includes("/publish"),
    ),
    reviewPanel.getByRole("button", { name: "Apply Plan" }).click(),
  ]);
  expect(publishResponse.status()).toBe(200);
  await page.waitForURL(
    (url) =>
      url.pathname === "/admin/cases" &&
      url.searchParams.get("workspace") === "browse" &&
      url.searchParams.get("view") === expectedLiveView &&
      url.searchParams.get("mode") === "live",
  );
  const liveUrl = new URL(page.url());
  const blockId = liveUrl.searchParams.get("block_id") ?? previewBlockId;
  if (blockId) {
    await expect
      .poll(
        async () => (await getBlocks(page)).find((block) => block.id === blockId)?.phase ?? null,
        { timeout: 20_000 },
      )
      .toBe("phase_2_active");
  }
  if (expectedLiveView === "matrix") {
    await expect(
      page.getByRole("heading", { name: /Phase 2 Active Matrix|Live Matrix/ }),
    ).toBeVisible();
  } else {
    await expect(
      page.getByRole("heading", {
        name: /All-block Live Tasks|Phase 2 Active Tasks|Completed Tasks/,
      }),
    ).toBeVisible();
  }
}

async function openSingleTaskWorkspaceRow(page: Page, caseId: string) {
  const rowKey = await page.evaluate((targetCaseId) => {
    const rows = Array.from(
      document.querySelectorAll<HTMLElement>(".assignment-detail-table [data-row-key]"),
    );
    const grouped = new Map<string, string[]>();
    for (const row of rows) {
      const key = row.dataset.rowKey;
      if (!key) {
        continue;
      }
      grouped.set(key, [...(grouped.get(key) ?? []), row.innerText || row.textContent || ""]);
    }
    for (const [key, texts] of grouped.entries()) {
      if (texts.join(" ").includes(targetCaseId)) {
        return key;
      }
    }
    return null;
  }, caseId);
  if (!rowKey) {
    throw new Error(`Unable to locate live task row for case ${caseId}.`);
  }
  return clickAssignmentDetailRowByKey(page, rowKey);
}

async function openPreviewTaskWorkspaceRow(
  page: Page,
  args: {
    caseId: string;
    role: StudyRoleCode;
  },
) {
  const currentUrl = new URL(page.url());
  if (
    currentUrl.pathname === "/admin/cases" &&
    currentUrl.searchParams.get("mode") === "preview"
  ) {
    if (
      currentUrl.searchParams.get("focus_case_id") === args.caseId &&
      currentUrl.searchParams.get("focus_role") === args.role
    ) {
      return page.locator(".assignment-detail-table").first();
    }

    const rowKey = await page.evaluate(
      ({ caseId, role }) => {
        const rows = Array.from(
          document.querySelectorAll<HTMLElement>(".assignment-detail-table [data-row-key]"),
        );
        const grouped = new Map<string, string[]>();
        for (const row of rows) {
          const key = row.dataset.rowKey;
          if (!key) {
            continue;
          }
          grouped.set(key, [...(grouped.get(key) ?? []), row.innerText || row.textContent || ""]);
        }
        const rolePattern = new RegExp(`Anes-${role}(?: Evaluation)?`);
        let caseOnlyMatch: string | null = null;
        for (const [key, texts] of grouped.entries()) {
          const combined = texts.join(" ");
          if (!combined.includes(caseId)) {
            continue;
          }
          caseOnlyMatch ??= key;
          if (rolePattern.test(combined)) {
            return key;
          }
        }
        return caseOnlyMatch;
      },
      { caseId: args.caseId, role: args.role },
    );

    if (rowKey) {
      return clickAssignmentDetailRowByKey(page, rowKey);
    }
  }

  if (currentUrl.pathname === "/admin/cases") {
    currentUrl.searchParams.set("workspace", "planner");
    currentUrl.searchParams.set("view", "task");
    currentUrl.searchParams.set("mode", "preview");
    currentUrl.searchParams.set("case_id", args.caseId);
    currentUrl.searchParams.set("focus_case_id", args.caseId);
    currentUrl.searchParams.set("role", args.role);
    currentUrl.searchParams.set("focus_role", args.role);
    await page.goto(`${currentUrl.pathname}${currentUrl.search}`);
    await page.waitForURL((url) => {
      if (url.pathname !== "/admin/cases") {
        return false;
      }
      return (
        url.searchParams.get("workspace") === "planner" &&
        url.searchParams.get("view") === "task" &&
        url.searchParams.get("mode") === "preview" &&
        url.searchParams.get("case_id") === args.caseId &&
        url.searchParams.get("focus_case_id") === args.caseId &&
        url.searchParams.get("role") === args.role &&
        url.searchParams.get("focus_role") === args.role
      );
    });
    await expectAdminPreviewTaskWorkspace(page, { caseId: args.caseId, role: args.role });
    return page.locator(".assignment-detail-table").first();
  }

  const rolePattern = new RegExp(`Anes-${args.role}(?: Evaluation)?`);
  const matchingFragments = page
    .locator(".assignment-detail-table [data-row-key]")
    .filter({ hasText: args.caseId });
  await expect(matchingFragments.first()).toBeVisible({ timeout: 20_000 });

  let row: Locator | null = null;
  const fragmentCount = await matchingFragments.count();
  if (fragmentCount === 1) {
    row = matchingFragments.first();
  }
  for (let index = 0; index < fragmentCount; index += 1) {
    if (row) {
      break;
    }
    const fragment = matchingFragments.nth(index);
    const rowKey = await fragment.getAttribute("data-row-key");
    if (!rowKey) {
      continue;
    }
    const rowFragments = page.locator(
      `.assignment-detail-table [data-admin-table-row='true'][data-row-key="${rowKey}"]`,
    );
    const matchingRoleFragment = rowFragments
      .filter({ hasText: rolePattern })
      .first();
    if ((await matchingRoleFragment.count()) > 0) {
      row = fragment;
      break;
    }
  }
  if (!row) {
    throw new Error(
      `Unable to locate draft task row for case ${args.caseId} and role ${args.role}.`,
    );
  }
  await expect(row).toBeVisible({ timeout: 20_000 });
  if (
    currentUrl.pathname === "/admin/cases" &&
    currentUrl.searchParams.get("focus_case_id") === args.caseId &&
    currentUrl.searchParams.get("focus_role") === args.role
  ) {
    return row;
  }
  await Promise.all([
    page.waitForURL((url) => {
      if (url.pathname !== "/admin/cases") {
        return false;
      }
      return (
        url.searchParams.get("focus_case_id") === args.caseId &&
        url.searchParams.get("focus_role") === args.role
      );
    }),
    clickAssignmentDetailRowByKey(page, (await row.getAttribute("data-row-key")) ?? ""),
  ]);
  return row;
}

async function clickAssignmentDetailRowByKey(page: Page, rowKey: string) {
  if (!rowKey) {
    throw new Error("Cannot click assignment detail row without a row key.");
  }
  const rightRow = page.locator(
    `.assignment-detail-table .admin-frozen-table-right-row[data-row-key="${rowKey}"]`,
  );
  const leftRow = page.locator(
    `.assignment-detail-table [data-admin-table-row='true'][data-row-key="${rowKey}"]`,
  );
  const targetRow = (await rightRow.count()) > 0 ? rightRow.first() : leftRow.first();
  await expect(targetRow).toBeVisible({ timeout: 20_000 });
  await targetRow.evaluate((node) =>
    node.scrollIntoView({ block: "center", inline: "nearest" }),
  );
  await expect(targetRow).toBeVisible({ timeout: 20_000 });
  await targetRow.evaluate((node) => {
    node.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
  });
  return targetRow;
}

function taskRestrictionRow(section: Locator, username: CohortReviewerUsername) {
  const displayName = DISPLAY_NAMES[username];
  return section
    .locator(".admin-task-restriction-row")
    .filter({
      hasText: new RegExp(`(${displayName} \\(${username}\\)|${displayName}|${username})`),
    })
    .first();
}

async function taskRestrictionCandidateOptionValue(
  section: Locator,
  username: CohortReviewerUsername,
) {
  const options = section.getByLabel("Add restricted rater").locator("option");
  const count = await options.count();
  for (let index = 0; index < count; index += 1) {
    const option = options.nth(index);
    const text = (await option.textContent()) ?? "";
    if (reviewerUsernameFromText(text) !== username) {
      continue;
    }
    const value = await option.getAttribute("value");
    if (!value) {
      throw new Error(`Task restriction candidate "${username}" does not have an option value.`);
    }
    return value;
  }
  throw new Error(`Unable to find task restriction candidate "${username}".`);
}

async function selectTaskRestrictionCandidate(
  section: Locator,
  username: CohortReviewerUsername,
) {
  await section
    .getByLabel("Add restricted rater")
    .selectOption(await taskRestrictionCandidateOptionValue(section, username));
}

export async function openTaskRestrictionsSection(
  page: Page,
  args: {
    caseId: string;
    role: StudyRoleCode;
  },
) {
  await openPreviewTaskWorkspaceRow(page, args);
  let section = page.locator(".admin-task-restriction-section").first();
  if ((await section.count()) === 0) {
    await page.getByRole("button", { name: "Open assignment controls" }).click();
    section = page.locator(".admin-task-restriction-section").first();
  }
  await expect(section).toBeVisible({ timeout: 20_000 });
  const toggle = section.getByRole("button", {
    name: /Anes-B\/C\/D Task Restrictions/,
  });
  await expect(toggle).toBeVisible({ timeout: 20_000 });
  if ((await toggle.getAttribute("aria-expanded")) !== "true") {
    await toggle.click();
  }
  await expect(section.getByText("Loading task detail and restrictions...")).toHaveCount(0, {
    timeout: 20_000,
  });
  await expect(section.getByLabel("Add restricted rater")).toBeVisible({ timeout: 20_000 });
  await expect(section.getByLabel("Add restricted rater")).toBeEnabled({ timeout: 20_000 });
  return section;
}

export async function getTaskRestrictionCandidateUsernames(section: Locator) {
  const candidateOptions = section.getByLabel("Add restricted rater").locator("option");
  const count = await candidateOptions.count();
  const usernames: CohortReviewerUsername[] = [];
  for (let index = 0; index < count; index += 1) {
    const text = (await candidateOptions.nth(index).textContent()) ?? "";
    if (!text.trim() || text.includes("Add restricted rater")) {
      continue;
    }
    const username = reviewerUsernameFromText(text);
    if (!username) {
      throw new Error(`Unable to resolve task restriction reviewer from "${text.trim()}".`);
    }
    usernames.push(username);
  }
  return usernames;
}

export async function addTaskRestrictionViaSection(
  section: Locator,
  args: {
    details?: string;
    reasonCode?:
      | "assignment_concern_conflict"
      | "prior_care_relationship"
      | "admin_override"
      | "coverage_decision"
      | "other";
    username: CohortReviewerUsername;
  },
) {
  await selectTaskRestrictionCandidate(section, args.username);
  await expectTaskRestrictionCandidateEligible(section, args.username);
  await section.getByLabel("Reason").selectOption(args.reasonCode ?? "other");
  await section
    .getByLabel("Restriction details")
    .fill(args.details ?? `Playwright restriction for ${args.username}`);
  const submitButton = section.getByRole("button", { name: "Submit" });
  await expect(submitButton).toBeEnabled({ timeout: 20_000 });
  const [response] = await Promise.all([
    section.page().waitForResponse(
      (entry) =>
        entry.url().includes("/api/admin/task-workspace/live/tasks/") &&
        entry.url().includes("/restrictions") &&
        entry.request().method() === "POST",
      { timeout: 20_000 },
    ),
    submitButton.click(),
  ]);
  expect(response.status()).toBe(200);
  await expectTaskRestrictionActive(section, args.username);
}

export async function expectTaskRestrictionActive(
  section: Locator,
  username: CohortReviewerUsername,
) {
  await expect(taskRestrictionRow(section, username)).toBeVisible({ timeout: 20_000 });
}

export async function expectTaskRestrictionCandidateEligible(
  section: Locator,
  username: CohortReviewerUsername,
) {
  await selectTaskRestrictionCandidate(section, username);
  await expect(
    section.locator(".admin-task-restriction-selected").getByText("Eligible for restriction"),
  ).toBeVisible();
}

export async function expectTaskRestrictionCandidateAlreadyRestricted(
  section: Locator,
  username: CohortReviewerUsername,
) {
  await selectTaskRestrictionCandidate(section, username);
  await expect(
    section.locator(".admin-task-restriction-selected").getByText("Already restricted"),
  ).toBeVisible();
}

export async function resolveTaskRestrictionViaSection(
  section: Locator,
  username: CohortReviewerUsername,
) {
  const row = taskRestrictionRow(section, username);
  await expect(row).toBeVisible({ timeout: 20_000 });
  await row.getByRole("button", { name: "Resolve" }).click();
  await expect(row).not.toBeVisible({ timeout: 20_000 });
}

export async function forcePreviewReviewerAssignment(
  page: Page,
  args: {
    blockId: string;
    caseId: string;
    role: StudyRoleCode;
    username: CohortReviewerUsername;
  },
) {
  const preview = await savePreviewReviewerAssignment(page, args);
  const row = preview.task_rows.find(
    (entry) => entry.case_id === args.caseId && entry.role === args.role,
  );
  expect(row).toBeTruthy();
  const reviewer = row?.candidate_users.find((candidate) => candidate.username === args.username);
  expect(reviewer).toBeTruthy();
  expect(preview.selected_accepted_version?.planned_assignments_json[row!.case_uuid]?.[row!.task_key]).toBe(
    reviewer?.user_id,
  );
  await openAdminPreview(page, {
    blockId: args.blockId,
    caseId: args.caseId,
    role: args.role,
  });
  await openLatestSavedPreviewSelection(page);
  await expectAdminPreviewTaskWorkspace(page);
}

export async function expectPreviewRowHasActiveTaskRestriction(
  page: Page,
  args: {
    caseId: string;
    role: StudyRoleCode;
    username?: CohortReviewerUsername;
  },
) {
  const blockId = new URL(page.url()).searchParams.get("block_id");
  if (!blockId) {
    throw new Error("Cannot inspect preview row without a block_id in the current URL.");
  }
  const preview = await getPreviewPayload(page, blockId);
  const row = preview.task_rows.find(
    (entry) => entry.case_id === args.caseId && entry.role === args.role,
  );
  expect(row).toBeTruthy();
  expect(row!.active_restriction_count).toBeGreaterThan(0);
  expect(row!.active_restrictions.length).toBeGreaterThan(0);
  if (args.username) {
    const candidate = row!.candidate_users.find((entry) => entry.username === args.username);
    expect(candidate).toBeTruthy();
    expect(candidate!.excluded).toBe(true);
    expect(row!.restriction_blocked_user_ids).toContain(candidate!.user_id);
    expect(
      row!.active_restrictions.some(
        (restriction) =>
          restriction.restricted_username === args.username ||
          restriction.restricted_user_id === candidate!.user_id,
      ),
    ).toBe(true);
  }
}

export async function expectPreviewRowHasNoActiveTaskRestriction(
  page: Page,
  args: {
    caseId: string;
    role: StudyRoleCode;
    username?: CohortReviewerUsername;
  },
) {
  const blockId = new URL(page.url()).searchParams.get("block_id");
  if (!blockId) {
    throw new Error("Cannot inspect preview row without a block_id in the current URL.");
  }
  const preview = await getPreviewPayload(page, blockId);
  const row = preview.task_rows.find(
    (entry) => entry.case_id === args.caseId && entry.role === args.role,
  );
  expect(row).toBeTruthy();
  expect(row!.active_restriction_count).toBe(0);
  expect(row!.active_restrictions).toHaveLength(0);
  if (args.username) {
    const candidate = row!.candidate_users.find((entry) => entry.username === args.username);
    if (candidate) {
      expect(candidate.excluded).toBe(false);
      expect(row!.restriction_blocked_user_ids).not.toContain(candidate.user_id);
    }
  }
}

export async function recomputePreviewDraft(page: Page) {
  const [response] = await Promise.all([
    page.waitForResponse(
      (entry) =>
        entry.url().includes("/api/admin/task-workspace/preview/blocks/") &&
        entry.url().includes("/working-draft/recompute") &&
        entry.status() === 200,
    ),
    page.getByRole("button", { name: /Recompute/ }).first().click(),
  ]);
  const payload = (await response.json()) as AssignmentPlanMutationResponse;
  await expectAdminPreviewTaskWorkspace(page);
  return assignmentPlanFromMutation(payload);
}

export async function recomputeAndSavePreviewDraftViaUi(page: Page) {
  const [recomputeResponse, saveResponse] = await Promise.all([
    page.waitForResponse(
      (entry) =>
        entry.url().includes("/api/admin/task-workspace/preview/blocks/") &&
        entry.url().includes("/working-draft/recompute") &&
        entry.status() === 200,
    ),
    page.waitForResponse(
      (entry) =>
        entry.url().includes("/api/admin/task-workspace/preview/blocks/") &&
        entry.url().includes("/versions") &&
        entry.status() === 200,
    ),
    page.getByRole("button", { name: "Recompute Assignment Plan" }).click(),
  ]);
  expect(recomputeResponse.status()).toBe(200);
  const payload = (await saveResponse.json()) as AssignmentPlanMutationResponse;
  await expect(
    page.locator(".app-toast").filter({ hasText: /Current plan recomputed and saved/ }).first(),
  ).toBeVisible({ timeout: 20_000 });
  await expectAdminPreviewTaskWorkspace(page);
  return assignmentPlanFromMutation(payload);
}

export async function recomputeAndSavePreviewDraft(page: Page) {
  const blockId = new URL(page.url()).searchParams.get("block_id");
  if (!blockId) {
    throw new Error("Cannot recompute preview draft without a block_id in the current URL.");
  }
  const recomputePayload = await apiJson<AssignmentPlanMutationResponse>(
    page,
    `/api/admin/task-workspace/preview/blocks/${blockId}/working-draft/recompute`,
    { method: "POST", body: {} },
  );
  const recomputedPlan = assignmentPlanFromMutation(recomputePayload);
  if (previewDraftMatchesAcceptedVersion(recomputedPlan)) {
    await openLatestSavedPreviewSelection(page);
    await expectAdminPreviewTaskWorkspace(page);
    return recomputedPlan;
  }
  if (!recomputedPlan.working_draft?.id || !recomputedPlan.working_draft.review_token) {
    throw new Error("No reviewable working draft was available after recompute.");
  }
  const payload = await apiJson<AssignmentPlanMutationResponse>(
    page,
    `/api/admin/task-workspace/preview/blocks/${blockId}/versions`,
    {
      body: {
        reviewed_working_draft_id: recomputedPlan.working_draft.id,
        reviewed_working_draft_token: recomputedPlan.working_draft.review_token,
      },
      method: "POST",
    },
  );
  await openLatestSavedPreviewSelection(page);
  await expectAdminPreviewTaskWorkspace(page);
  return assignmentPlanFromMutation(payload);
}

export async function resetPreviewDraft(page: Page) {
  const blockId = new URL(page.url()).searchParams.get("block_id");
  if (!blockId) {
    throw new Error("Cannot reset preview draft without a block_id in the current URL.");
  }
  const payload = await apiJson<AssignmentPlanMutationResponse>(
    page,
    `/api/admin/task-workspace/preview/blocks/${blockId}/working-draft/reset`,
    { method: "POST" },
  );
  await expectAdminPreviewTaskWorkspace(page);
  return assignmentPlanFromMutation(payload);
}

export async function openPublishChecklistModal(page: Page) {
  await page.getByRole("button", { name: "Publish Selected Version" }).click();
  const modal = page.getByRole("dialog", { name: "Planned vs. Live" });
  await expect(modal).toBeVisible({ timeout: 20_000 });
  return modal;
}

export async function closePublishChecklistModal(page: Page, modal: Locator) {
  await page.locator(".modal-overlay").click({ position: { x: 10, y: 10 } });
  await expect(modal).not.toBeVisible();
}

export async function readPublishChecklistValue(
  modal: Locator,
  label: "Working draft updated",
) {
  const item = modal
    .locator(".assignment-preview-checklist-item")
    .filter({ hasText: label })
    .first();
  await expect(item).toBeVisible();
  return (await item.locator("span").last().innerText()).trim();
}

export async function getPreviewDraftUpdatedLabel(page: Page) {
  const blockId = new URL(page.url()).searchParams.get("block_id");
  if (!blockId) {
    throw new Error("Cannot inspect preview draft timestamp without a block_id in the current URL.");
  }
  const preview = await apiJson<AssignmentPreviewResponse>(
    page,
    `/api/admin/task-workspace/preview/blocks/${blockId}?plan_selection=working_draft`,
  );
  const generatedAt = preview.working_draft?.generated_at;
  if (!generatedAt) {
    throw new Error("No current Planner Studio working draft timestamp was available.");
  }
  return generatedAt;
}

export async function openAdminLive(page: Page, args: {
  blockId: string;
  caseId?: string;
  assignmentAttentionState?: string;
  role?: StudyRoleCode;
  status?: string;
}) {
  await page.goto(
    buildTaskWorkspaceUrl({
      mode: "live",
      blockId: args.blockId,
      caseId: args.caseId,
      assignmentAttentionState: args.assignmentAttentionState,
      role: args.role,
      status: args.status,
    }),
  );
  await expectAdminLiveTaskWorkspace(page, { blockId: args.blockId });
}

export async function releaseSelectedLiveTask(page: Page, args: { caseId: string; reason: string }) {
  await expect
    .poll(() => new URL(page.url()).searchParams.get("focus_case_id"), { timeout: 10_000 })
    .toBe(args.caseId);
  const focusedTaskId = new URL(page.url()).searchParams.get("focus_task_id");
  if (!focusedTaskId) {
    throw new Error(`Cannot release ${args.caseId}: no focused live task id in the URL.`);
  }
  const row = page.locator(
    `.assignment-detail-table [data-admin-table-row='true'][data-row-key="live:${focusedTaskId}"]`,
  );
  await expect(row).toBeVisible({ timeout: 20_000 });
  const checkbox = row.locator('input[type="checkbox"]');
  await expect(checkbox).toBeVisible();
  if (!(await checkbox.isChecked())) {
    await checkbox.click({ force: true });
  }
  await expect(checkbox).toBeChecked();
  await page.getByRole("button", { name: "Bulk release" }).click();
  const dialog = page.getByRole("dialog", { name: /Bulk Release Preview/i });
  await expect(dialog).toBeVisible();
  await dialog.locator("textarea").fill(args.reason);
  await expect(dialog.getByText("Loading bulk release impact...")).toHaveCount(0, {
    timeout: 20_000,
  });
  await dialog.getByRole("button", { name: "Confirm bulk release" }).click();
  await expect(dialog).not.toBeVisible();
}

export async function advanceTaskToDueState(
  page: Page,
  args: {
    blockId: string;
    caseId: string;
    daysAfterDue: number;
    reason: string;
    role: StudyRoleCode;
  },
) {
  const [item] = await getWorkspaceItems(page, {
    blockId: args.blockId,
    caseId: args.caseId,
    role: args.role,
  });
  const dueAt = item?.current?.due_at ?? item?.due_at ?? null;
  if (!dueAt) {
    throw new Error(`Task due date missing for ${args.caseId} ${args.role}.`);
  }
  const target = new Date(dueAt);
  target.setUTCDate(target.getUTCDate() + args.daysAfterDue);
  target.setUTCMinutes(target.getUTCMinutes() + 1);
  await setStudyClock(page, target.toISOString(), args.reason);
}

export async function advanceAssignmentConcernToEscalation(
  page: Page,
  args: {
    caseId: string;
    reason: string;
    taskId?: string;
  },
) {
  const participants = await getCaseParticipants(page, args.caseId);
  const concern =
    participants.active_assignment_concerns.find((entry) => !args.taskId || entry.task_id === args.taskId) ??
    participants.active_assignment_concerns[0];
  if (!concern) {
    throw new Error(`No active assignment concern found for ${args.caseId}.`);
  }
  const target = new Date(concern.response_due_at);
  target.setUTCMinutes(target.getUTCMinutes() + 1);
  await setStudyClock(page, target.toISOString(), args.reason);
}

export async function selectSingleLiveTaskRow(page: Page, caseId: string) {
  await openSingleTaskWorkspaceRow(page, caseId);
}

export async function releaseEscalatedAssignmentConcernViaApi(
  page: Page,
  args: {
    reason: string;
    taskId: string;
  },
) {
  await apiJson(
    page,
    `/api/admin/task-workspace/live/tasks/${args.taskId}/assignment-concerns/current/resolve`,
    {
      body: {
        decision: "release",
        reason: args.reason,
      },
      method: "POST",
    },
  );
}

export async function assertBlockActiveOnDashboard(page: Page, label: string) {
  await page.goto("/");
  await ensureDashboard(page);
  const row = page
    .locator('[data-testid^="dashboard-block-row-"], [data-testid^="dashboard-block-card-"]')
    .filter({ hasText: label })
    .first();
  await expect(row).toBeVisible();
  await expect(row.getByText(/active/i)).toBeVisible();
}

export function replacementReviewerForRole(role: StudyRoleCode) {
  return ROLE_REPLACEMENTS[role];
}
