import { readFile, stat } from "node:fs/promises";

import { expect, test, type Browser, type Page } from "./fixtures";

import {
  completeUtilityQuestionnaire,
  confirmPlanLock,
  ensureDashboard,
  ensurePlanDrawerExpanded,
  expectPlanLockConfirmation,
  fillCaseIdentity,
  fillNewCaseDates,
  fillVisibleTextareas,
  leaveUnsavedChangesIfPresent,
  listDashboardTasks,
  prepareManualChartReviewSubmit,
} from "./testUtils";
import { localSyncAttentionHasOnlyDraftIssues } from "./localSyncAttention";
import {
  advanceClockMinutesAsAdmin,
  apiJson,
  closeStudyActors,
  cleanupPersistentStudyActors,
  completeOpenAnesAWorkflow,
  createCaseAndOpenWorkflow,
  createPersistentStudyActor,
  createStudyActor,
  expireCurrentAuthSession,
  finalizeAdminDispatch,
  forcePreviewReviewerAssignment,
  getActivePhase1Block,
  getAssignedReviewerUsernames,
  getCaseSummary,
  getProgressOverview,
  getRuntimeSettings,
  getTaskContext,
  getWorkspaceItems,
  listExportRuns,
  openAdminPreview,
  resetStudySimDatabase,
  runManualExports,
  runManualPgDumpBackup,
  runPendingJobs,
  setClockToBlockClose,
  setRuntimeGoalCounts,
  startReviewerTask,
  type ExportRunSummary,
  type PersistentStudyActorSession,
  type StudyActorSession,
  type StudyRoleCode,
  type StudySimUsername,
} from "./studySimUtils";
import {
  completeOpenAnesAChatEhrStep,
  completeOpenAnesAInitialPlanStep,
  INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE,
  TASK_PLAN_LOCK_CONFIRMATION_MESSAGE,
  UPDATED_PLAN_LOCK_CONFIRMATION_MESSAGE,
} from "./studyWorkflowTransitions";
import {
  countDurableWorkflowSyncBatches,
  countMalformedDurableWorkflowSyncRecords,
  countQueuedTaskTimerEvents,
  buildLargePayloadText,
  clearStudyAppStorage,
  expectReadOnlyWorkflowBlocked,
  expectServerSynced,
  getDurableWorkflowSyncRecordSummary,
  getClientIdentitySnapshot,
  injectMalformedDurableWorkflowSyncBatchRecord,
  installApiOutageFault,
  installDelayedRoute,
  installStatusFault,
  installTaskActivityFault,
  keepLocalCopyForDraftConflictIfPresent,
  openSameUrlInContext,
  syncLocalDraftKeepingLocalCopy,
  spamAction,
  triggerDurableWorkflowSyncScan,
  triggerTaskTimerActivity,
  triggerTaskTimerQueueFlush,
  waitForWorkflowTimerActiveSeconds,
} from "./workflowChaosUtils";

test.describe.configure({ mode: "serial" });
test.setTimeout(300_000);

const includeDeepChaosSpecs =
  (globalThis as { process?: { env?: Record<string, string | undefined> } }).process?.env
    ?.PLAYWRIGHT_INCLUDE_DEEP_CHAOS === "1";

test.skip(
  !includeDeepChaosSpecs,
  "Study deep chaos suite is opt-in. Run npm run test:e2e:study-deep-chaos.",
);

type DiagnosticEvent = {
  label: string;
  message?: string;
  method?: string;
  status?: number;
  text?: string;
  timestamp: string;
  url?: string;
};

type DeepChaosDiagnostics = {
  consoleErrors: DiagnosticEvent[];
  failedRequests: DiagnosticEvent[];
  failedResponses: DiagnosticEvent[];
  startedAt: string;
};

type ProgressCompletedCounts = {
  anesAWorkflow: number;
  studyComponent1: number;
  studyComponent2: number;
  studyComponent3: number;
  studyComponent4: number;
};

type TaskTimingSnapshot = {
  locked_at?: unknown;
  raw_elapsed_seconds?: unknown;
  system_active_seconds?: unknown;
};

type LiveWorkspaceItem = Awaited<ReturnType<typeof getWorkspaceItems>>[number];

type ArchivePayload = {
  cases?: Array<Record<string, unknown>>;
  task_finals?: Array<Record<string, unknown>>;
  task_timer_events?: Array<Record<string, unknown>>;
  task_timing_summaries?: Array<Record<string, unknown>>;
  tasks?: Array<Record<string, unknown>>;
};

type RaterUsername = Exclude<StudySimUsername, "admin">;
type ArchiveQuestionnaireKind = "efficiency" | "utility";
type ArchiveTaskInvariant = {
  caseId: string;
  expectedQuestionnaire?: ArchiveQuestionnaireKind | false;
  role?: "A" | StudyRoleCode;
  taskId: string;
};

const DISPLAY_NAME_TO_STUDY_USERNAME: Record<string, RaterUsername> = {
  "Avery Chen": "rater-a",
  "Daniel Brooks": "rater-d",
  "Jordan Patel": "rater-b",
  "Lena Ortiz": "rater-e",
  "Maria Gomez": "rater-c",
  "Marcus Lee": "rater-f",
  "Sonia Wright": "rater-g",
};

let diagnostics: DeepChaosDiagnostics;

test.beforeEach(() => {
  diagnostics = {
    consoleErrors: [],
    failedRequests: [],
    failedResponses: [],
    startedAt: new Date().toISOString(),
  };
  resetStudySimDatabase();
});

test.afterEach(async ({}, testInfo) => {
  await testInfo.attach("study-deep-chaos-summary.json", {
    body: JSON.stringify(
      {
        ...diagnostics,
        endedAt: new Date().toISOString(),
        status: testInfo.status,
        title: testInfo.title,
      },
      null,
      2,
    ),
    contentType: "application/json",
  });
});

function watchPageDiagnostics(page: Page, label: string) {
  page.on("console", (message) => {
    if (message.type() !== "error") {
      return;
    }
    diagnostics.consoleErrors.push({
      label,
      text: message.text(),
      timestamp: new Date().toISOString(),
      url: page.url(),
    });
  });
  page.on("requestfailed", (request) => {
    diagnostics.failedRequests.push({
      label,
      message: request.failure()?.errorText,
      method: request.method(),
      timestamp: new Date().toISOString(),
      url: request.url(),
    });
  });
  page.on("response", (response) => {
    if (response.status() < 400) {
      return;
    }
    diagnostics.failedResponses.push({
      label,
      method: response.request().method(),
      status: response.status(),
      timestamp: new Date().toISOString(),
      url: response.url(),
    });
  });
}

async function createWatchedStudyActor(
  browser: Browser,
  username: Parameters<typeof createStudyActor>[1],
) {
  const actor = await createStudyActor(browser, username);
  watchPageDiagnostics(actor.page, username);
  return actor;
}

function isExpectedRecoverableTaskConflict(event: DiagnosticEvent) {
  if (event.status !== 409 || !event.url?.includes("/api/tasks/")) {
    return false;
  }
  return (
    event.url.includes("/edit-lease/acquire") ||
    event.url.includes("/edit-lease/renew") ||
    event.url.includes("/edit-lease/release") ||
    event.url.endsWith("/draft") ||
    event.url.endsWith("/activity")
  );
}

type ExpectedUnauthorizedDiagnostic = {
  label?: string;
  urlIncludes?: string;
};

type ExpectedStatusDiagnostic = ExpectedUnauthorizedDiagnostic & {
  status: number;
};

function isExpectedUnauthorizedDiagnostic(
  event: DiagnosticEvent,
  rules: ExpectedUnauthorizedDiagnostic[] | undefined,
) {
  if (!rules?.length) {
    return false;
  }
  return rules.some((rule) => {
    if (rule.label && event.label !== rule.label) {
      return false;
    }
    if (rule.urlIncludes && !event.url?.includes(rule.urlIncludes)) {
      return false;
    }
    return true;
  });
}

function isExpectedStatusDiagnostic(
  event: DiagnosticEvent,
  rules: ExpectedStatusDiagnostic[] | undefined,
) {
  if (!rules?.length) {
    return false;
  }
  return rules.some((rule) => {
    if (event.status !== undefined && event.status !== rule.status) {
      return false;
    }
    if (event.status === undefined && !event.text?.includes(`status of ${rule.status}`)) {
      return false;
    }
    if (rule.label && event.label !== rule.label) {
      return false;
    }
    if (rule.urlIncludes && !event.url?.includes(rule.urlIncludes)) {
      return false;
    }
    return true;
  });
}

function expectNoUnexpectedDiagnostics(options?: {
  expectedStatusDiagnostics?: ExpectedStatusDiagnostic[];
  expectedUnauthorizedDiagnostics?: ExpectedUnauthorizedDiagnostic[];
}) {
  const unexpectedConsoleErrors = diagnostics.consoleErrors.filter(
    (event) =>
      !event.text?.includes("Failed to load resource: the server responded with a status of 409") &&
      !(
        isExpectedUnauthorizedDiagnostic(event, options?.expectedUnauthorizedDiagnostics) &&
        event.text?.includes("Failed to load resource: the server responded with a status of 401")
      ) &&
      !isExpectedStatusDiagnostic(event, options?.expectedStatusDiagnostics) &&
      !event.text?.includes("Failed to load resource: net::ERR_FAILED") &&
      !event.text?.includes("Failed to load resource: net::ERR_INTERNET_DISCONNECTED"),
  );
  const unexpectedFailedResponses = diagnostics.failedResponses.filter(
    (event) =>
      !isExpectedRecoverableTaskConflict(event) &&
      !isExpectedStatusDiagnostic(event, options?.expectedStatusDiagnostics) &&
      !(
        event.status === 401 &&
        isExpectedUnauthorizedDiagnostic(event, options?.expectedUnauthorizedDiagnostics)
      ),
  );
  const unexpectedFailedRequests = diagnostics.failedRequests.filter(
    (event) =>
      ![
        "net::ERR_ABORTED",
        "net::ERR_FAILED",
        "net::ERR_INTERNET_DISCONNECTED",
      ].includes(event.message ?? ""),
  );
  expect(unexpectedConsoleErrors, "No unexpected browser console errors should occur.").toEqual([]);
  expect(unexpectedFailedRequests, "No unexpected browser requests should fail.").toEqual([]);
  expect(unexpectedFailedResponses, "No unexpected browser responses should fail.").toEqual([]);
}

async function expectProgressCompletedCounts(page: Page, expected: ProgressCompletedCounts) {
  const overview = await getProgressOverview(page);
  const componentCompleted = Object.fromEntries(
    overview.study_component_progress.map((row) => [row.key, row.completed_case_count]),
  );
  expect(overview.anes_a_workflow_progress.completed_case_count).toBe(expected.anesAWorkflow);
  expect(componentCompleted.study_component_1).toBe(expected.studyComponent1);
  expect(componentCompleted.study_component_2).toBe(expected.studyComponent2);
  expect(componentCompleted.study_component_3).toBe(expected.studyComponent3);
  expect(componentCompleted.study_component_4).toBe(expected.studyComponent4);
  return { componentCompleted, overview };
}

async function expectLockedTaskServerState(
  page: Page,
  taskId: string,
  options: { expectRecordedTiming?: boolean } = {},
) {
  await expect
    .poll(async () => (await getTaskContext(page, taskId)).task.status, {
      timeout: 20_000,
    })
    .toBe("task_locked");
  const context = await getTaskContext(page, taskId);
  expect(context.task.status).toBe("task_locked");
  const artifact = context.current_work_artifact as
    | (NonNullable<typeof context.current_work_artifact> & TaskTimingSnapshot)
    | null;
  expect(artifact).toBeTruthy();
  expect(artifact?.locked_at).toEqual(expect.any(String));
  expect(typeof artifact?.raw_elapsed_seconds).toBe("number");
  expect(typeof artifact?.system_active_seconds).toBe("number");
  expect(artifact?.raw_elapsed_seconds as number).toBeGreaterThanOrEqual(0);
  expect(artifact?.system_active_seconds as number).toBeGreaterThanOrEqual(0);
  expect(artifact?.system_active_seconds as number).toBeLessThanOrEqual(
    artifact?.raw_elapsed_seconds as number,
  );
  if (options.expectRecordedTiming) {
    expect(artifact?.raw_elapsed_seconds as number).toBeGreaterThan(0);
  }
  return context;
}

async function expectCaseServerState(
  page: Page,
  args: {
    caseId: string;
    status: string;
    subsetSelected: boolean;
  },
) {
  const summary = await getCaseSummary(page, args.caseId);
  expect(summary.status).toBe(args.status);
  expect(summary.subset_selected).toBe(args.subsetSelected);
  expect(summary.anes_a_workflow_task_id).toBeTruthy();
  return summary;
}

async function forceRuntimeSubsetDecision(
  page: Page,
  args: {
    reason: string;
    subsetSelected: boolean;
  },
) {
  await setRuntimeGoalCounts(page, {
    component1GoalCases: args.subsetSelected ? 1 : 1000,
    component4GoalCases: 1,
    reason: args.reason,
  });
}

async function dispatchCaseWithAssignments(
  admin: StudyActorSession,
  args: {
    assignments?: Partial<Record<StudyRoleCode, RaterUsername>>;
    blockId: string;
    caseId: string;
  },
) {
  await openAdminPreview(admin.page, {
    blockId: args.blockId,
    caseId: args.caseId,
  });
  if (args.assignments) {
    for (const [role, username] of Object.entries(args.assignments) as Array<
      [StudyRoleCode, RaterUsername]
    >) {
      await forcePreviewReviewerAssignment(admin.page, {
        blockId: args.blockId,
        caseId: args.caseId,
        role,
        username,
      });
    }
  }
  const autoPublishedRows = await getWorkspaceItems(admin.page, {
    blockId: args.blockId,
    caseId: args.caseId,
  });
  if (autoPublishedRows.length > 0) {
    for (const [role, username] of Object.entries(args.assignments ?? {}) as Array<
      [StudyRoleCode, RaterUsername]
    >) {
      const row = autoPublishedRows.find((entry) => entry.role === role);
      const actualUsername = row ? reviewerUsernameFromLiveRow(row) : null;
      expect(actualUsername, `Auto-published Anes-${role} assignment should match the forced reviewer`).toBe(
        username,
      );
    }
    return;
  }
  await finalizeAdminDispatch(admin.page, { recompute: !args.assignments });
}

function reviewerUsernameFromLiveRow(row: Awaited<ReturnType<typeof getWorkspaceItems>>[number]) {
  const displayName = row.current?.assignee_display_name ?? row.assignee_display_name;
  if (!displayName) {
    throw new Error(`Live task row is missing an assignee display name: ${JSON.stringify(row)}`);
  }
  const username = DISPLAY_NAME_TO_STUDY_USERNAME[displayName];
  if (!username) {
    throw new Error(`Unknown study reviewer display name "${displayName}".`);
  }
  return username;
}

function raterUsername(username: StudySimUsername): RaterUsername {
  if (username === "admin") {
    throw new Error("Admin cannot be used as a reviewer actor.");
  }
  return username;
}

function activeRaterActors(actorsByUsername: Partial<Record<RaterUsername, StudyActorSession>>) {
  return Object.values(actorsByUsername).filter(
    (actor): actor is StudyActorSession => actor !== undefined,
  );
}

function isTaskWorkflowCommandResponse(page: Page, taskId: string) {
  return page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      response.url().includes(`/api/tasks/${taskId}/workflow-command`) &&
      response.status() === 200,
    { timeout: 20_000 },
  );
}

async function getOrCreateRaterActor(
  browser: Browser,
  actorsByUsername: Partial<Record<RaterUsername, StudyActorSession>>,
  username: RaterUsername,
) {
  const existing = actorsByUsername[username];
  if (existing) {
    return existing;
  }
  const actor = await createWatchedStudyActor(browser, username);
  actorsByUsername[username] = actor;
  return actor;
}

async function createPhase1ReadyCase(
  admin: StudyActorSession,
  raterA: StudyActorSession,
  args: {
    block: Awaited<ReturnType<typeof getActivePhase1Block>>;
    mrn: string;
    procedureName: string;
    reason: string;
    specialty: string;
    subsetSelected: boolean;
  },
) {
  await forceRuntimeSubsetDecision(admin.page, {
    reason: args.reason,
    subsetSelected: args.subsetSelected,
  });
  const caseId = await createCaseAndOpenWorkflow(raterA.page, {
    block: args.block,
    mrn: args.mrn,
    procedureName: args.procedureName,
    specialty: args.specialty,
  });
  await waitForWorkflowTimerActiveSeconds(raterA.page);
  await completeOpenAnesAWorkflow(raterA.page, caseId);
  const summary = await expectCaseServerState(admin.page, {
    caseId,
    status: "case_phase_1_ready",
    subsetSelected: args.subsetSelected,
  });
  await expectLockedTaskServerState(admin.page, summary.anes_a_workflow_task_id!, {
    expectRecordedTiming: true,
  });
  return caseId;
}

function liveRowsByRole(rows: LiveWorkspaceItem[]) {
  return Object.fromEntries(rows.map((row) => [row.role, row])) as Partial<
    Record<StudyRoleCode, LiveWorkspaceItem>
  >;
}

function liveTaskId(row: LiveWorkspaceItem | undefined, label: string) {
  const taskId = row?.current?.task_id ?? row?.task_id;
  if (!taskId) {
    throw new Error(`Missing live task id for ${label}: ${JSON.stringify(row)}`);
  }
  return taskId;
}

async function submitTaskPlanResolvingDraftConflicts(page: Page, taskId: string) {
  for (let attempt = 0; attempt < 4; attempt += 1) {
    if (await keepLocalCopyForDraftConflictIfPresent(page)) {
      continue;
    }
    await expect(page.getByTestId("task-plan-complete")).toBeEnabled({ timeout: 20_000 });
    const workflowCommandResponse = isTaskWorkflowCommandResponse(page, taskId).catch(() => null);
    await page.getByTestId("task-plan-complete").click();

    if (await keepLocalCopyForDraftConflictIfPresent(page)) {
      continue;
    }

    const submitDialog = page.getByRole("dialog", { name: "Submit Anesthetic Plan" });
    const submitDialogVisible = await submitDialog
      .waitFor({ state: "visible", timeout: 5_000 })
      .then(() => true)
      .catch(() => false);
    if (submitDialogVisible) {
      await confirmPlanLock(page, TASK_PLAN_LOCK_CONFIRMATION_MESSAGE);
      const response = await workflowCommandResponse;
      if (response) {
        return;
      }
    }

    if (await keepLocalCopyForDraftConflictIfPresent(page)) {
      continue;
    }

    const response = await workflowCommandResponse;
    if (response) {
      return;
    }
  }
  throw new Error("Task plan submit did not complete after resolving draft conflicts.");
}

async function completeOpenReviewerTaskResolvingConflict(
  page: Page,
  taskId: string,
  args: {
    caseId: string;
    role: StudyRoleCode;
  },
) {
  await ensurePlanDrawerExpanded(page);
  await page
    .getByTestId("task-plan-textarea")
    .fill(`${args.role} anesthetic plan for ${args.caseId}`);
  await syncLocalDraftKeepingLocalCopy(page);
  for (let attempt = 0; attempt < 5; attempt += 1) {
    if (await keepLocalCopyForDraftConflictIfPresent(page)) {
      await syncLocalDraftKeepingLocalCopy(page);
      break;
    }
    await page.waitForTimeout(250);
  }
  await submitTaskPlanResolvingRecoverableBlockers(page, taskId);
  await leaveUnsavedChangesIfPresent(page);

  if (args.role === "D") {
    await expect(page.getByRole("heading", { name: "Efficiency Questionnaire" })).toBeVisible();
    await leaveUnsavedChangesIfPresent(page);
    const yesOption = page.locator("label.radio-option").filter({ hasText: "Yes" }).first();
    await expect(yesOption).toBeVisible();
    await yesOption.click();
    const yesRadio = yesOption.locator(
      'input[name="efficiency-additional-manual-chart-review"][value="true"]',
    );
    await expect.poll(() => yesRadio.isChecked(), { timeout: 10_000 }).toBe(true);
    await page
      .getByLabel("What was missing or why was extra review required?")
      .fill(`Additional chart review was needed for ${args.caseId}.`);
    await Promise.all([
      page.waitForResponse(
        (response) =>
          response.request().method() === "POST" &&
          response.url().includes(`/api/tasks/${taskId}/workflow-command`) &&
          response.status() === 200,
      ),
      page.getByTestId("submit-efficiency-questionnaire").click(),
    ]);
  } else {
    await expect(page.getByRole("heading", { name: "Utility Questionnaire" })).toBeVisible();
    await completeUtilityQuestionnaire(page, args.caseId);
    await Promise.all([
      page.waitForResponse(
        (response) =>
          response.request().method() === "POST" &&
          response.url().includes(`/api/tasks/${taskId}/workflow-command`) &&
          response.status() === 200,
      ),
      page.getByTestId("submit-utility-questionnaire").click(),
    ]);
  }

  await expect(page.getByRole("heading", { name: "Task Dashboard", exact: true })).toBeVisible({
    timeout: 20_000,
  });
}

async function completeReviewerQuestionnaireIfStillOpen(
  page: Page,
  taskId: string,
  args: {
    caseId: string;
  },
) {
  const utilityHeading = page.getByRole("heading", { name: "Utility Questionnaire" });
  const dashboardHeading = page.getByRole("heading", { name: "Task Dashboard", exact: true });
  const getNextState = async () => {
    if (await utilityHeading.isVisible().catch(() => false)) {
      return "utility";
    }
    if (new URL(page.url()).pathname === "/") {
      return "dashboard";
    }
    const context = await getTaskContext(page, taskId).catch(() => null);
    if (context?.task.status === "task_locked") {
      return "locked";
    }
    return "waiting";
  };
  await expect.poll(getNextState, { timeout: 20_000 }).not.toBe("waiting");
  const nextState = await getNextState();
  if (nextState !== "utility") {
    return;
  }
  await completeUtilityQuestionnaire(page, args.caseId);
  await Promise.all([
    page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        response.url().includes(`/api/tasks/${taskId}/workflow-command`) &&
        response.status() === 200,
    ),
    page.getByTestId("submit-utility-questionnaire").click(),
  ]);
  await expect(dashboardHeading).toBeVisible({ timeout: 20_000 });
}

async function recoverExpiredLeaseBlockerIfPresent(page: Page) {
  const blocker = page.getByRole("dialog", { name: "Workflow Action Blocked" });
  const visible = await blocker
    .waitFor({ state: "visible", timeout: 5_000 })
    .then(() => true)
    .catch(() => false);
  if (!visible) {
    return false;
  }
  await expect(blocker).toContainText(/lease has expired|Workflow action did not complete/i);
  await blocker.getByRole("button", { name: /Close|OK/ }).click();
  await expect(blocker).toHaveCount(0);
  await page.reload({ waitUntil: "domcontentloaded" });
  await ensurePlanDrawerExpanded(page);
  await syncLocalDraftKeepingLocalCopy(page);
  return true;
}

async function resolveLocalSyncAttentionIfPresent(
  page: Page,
  options: { allowDraftOnlyLocalCopyClear?: boolean; timeout?: number } = {},
) {
  const attentionDialog = page.getByRole("dialog", { name: "Local Sync Needs Attention" });
  const visible = await attentionDialog
    .waitFor({ state: "visible", timeout: options.timeout ?? 3_000 })
    .then(() => true)
    .catch(() => false);
  if (!visible) {
    return false;
  }

  const retrySync = attentionDialog.getByRole("button", {
    name: /Refresh and retry sync|Retry sync/,
  });
  if (await retrySync.isVisible().catch(() => false)) {
    await retrySync.click();
    await triggerTaskTimerQueueFlush(page);
    await triggerDurableWorkflowSyncScan(page);
    await page.waitForTimeout(1_000);
  }
  if (await attentionDialog.isVisible().catch(() => false)) {
    const discardLocal = attentionDialog.getByRole("button", {
      name: /Clear local copy|Discard local copy|Use server version/,
    });
    if (
      options.allowDraftOnlyLocalCopyClear === true &&
      (await localSyncAttentionHasOnlyDraftIssues(attentionDialog)) &&
      (await discardLocal.isVisible().catch(() => false))
    ) {
      const confirmDialog = page
        .waitForEvent("dialog", { timeout: 1_000 })
        .then((dialog) => dialog.accept())
        .catch(() => undefined);
      await discardLocal.click();
      await confirmDialog;
    } else {
      await attentionDialog.getByRole("button", { name: /Close|OK/ }).click();
    }
  }
  await expect(attentionDialog).toHaveCount(0, { timeout: 10_000 });
  return true;
}

async function submitTaskPlanResolvingRecoverableBlockers(page: Page, taskId: string) {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    await submitTaskPlanResolvingDraftConflicts(page, taskId);
    if (!(await recoverExpiredLeaseBlockerIfPresent(page))) {
      return;
    }
  }
  throw new Error("Task plan submit did not recover from repeated workflow blockers.");
}

async function completeReviewerTaskWithTiming(
  actor: StudyActorSession,
  args: {
    blockLabel: string;
    caseId: string;
    role: StudyRoleCode;
  },
) {
  const taskId = await startReviewerTask(actor.page, args);
  await waitForWorkflowTimerActiveSeconds(actor.page);
  await completeOpenReviewerTaskResolvingConflict(actor.page, taskId, args);
  await expectLockedTaskServerState(actor.page, taskId, { expectRecordedTiming: true });
  return taskId;
}

async function createDispatchedCaseWithReviewer(
  browser: Browser,
  args: {
    assignments?: Partial<Record<StudyRoleCode, RaterUsername>>;
    mrn: string;
    procedureName: string;
    role: StudyRoleCode;
    subsetSelected?: boolean;
  },
) {
  const admin = await createWatchedStudyActor(browser, "admin");
  const raterA = await createWatchedStudyActor(browser, "rater-a");
  let reviewer: StudyActorSession | null = null;

  try {
    await forceRuntimeSubsetDecision(admin.page, {
      reason: `playwright_deep_chaos_pass_2_${args.mrn}`,
      subsetSelected: args.subsetSelected ?? false,
    });
    const activeBlock = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block: activeBlock,
      mrn: args.mrn,
      procedureName: args.procedureName,
      specialty: "General Surgery",
    });
    await waitForWorkflowTimerActiveSeconds(raterA.page);
    await completeOpenAnesAWorkflow(raterA.page, caseId);
    await setClockToBlockClose(admin.page, activeBlock, `${args.mrn}_close`);
    await dispatchCaseWithAssignments(admin, {
      assignments: args.assignments,
      blockId: activeBlock.id,
      caseId,
    });
    const liveRows = await getWorkspaceItems(admin.page, {
      blockId: activeBlock.id,
      caseId,
      role: args.role,
    });
    const reviewerUsername = reviewerUsernameFromLiveRow(liveRows[0]);
    if (!reviewerUsername) {
      throw new Error(`No reviewer assignment was available for role ${args.role}.`);
    }
    reviewer = await createWatchedStudyActor(browser, reviewerUsername);
    return {
      activeBlock,
      admin,
      caseId,
      raterA,
      reviewer,
    };
  } catch (error) {
    await closeStudyActors(admin, raterA, ...(reviewer ? [reviewer] : []));
    throw error;
  }
}

function taskExpectedQuestionnaire(task: ArchiveTaskInvariant) {
  if (task.expectedQuestionnaire !== undefined) {
    return task.expectedQuestionnaire;
  }
  if (task.role === "D") {
    return "efficiency";
  }
  if (task.role === "B" || task.role === "C") {
    return "utility";
  }
  return false;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function expectExportNumber(value: unknown, label: string) {
  expect(typeof value, label).toBe("number");
  expect(value as number, label).toBeGreaterThanOrEqual(0);
  return value as number;
}

function expectArchiveTaskTimingRow(
  archive: ArchivePayload,
  task: ArchiveTaskInvariant,
) {
  const timingRow = archive.task_timing_summaries?.find((row) => row.task_id === task.taskId);
  expect(timingRow, `archive should include timing summary for ${task.taskId}`).toBeTruthy();
  expect(timingRow?.locked_at, `timing row for ${task.taskId} should be locked`).toEqual(
    expect.any(String),
  );
  const rawElapsedSeconds = expectExportNumber(
    timingRow?.raw_elapsed_seconds,
    `timing row for ${task.taskId} should include raw seconds`,
  );
  const systemActiveSeconds = expectExportNumber(
    timingRow?.system_active_seconds,
    `timing row for ${task.taskId} should include active seconds`,
  );
  expect(
    systemActiveSeconds,
    `timing row for ${task.taskId} should not have active seconds greater than raw seconds`,
  ).toBeLessThanOrEqual(rawElapsedSeconds);
}

function expectArchiveUtilityFinal(
  finalRow: Record<string, unknown>,
  taskId: string,
) {
  const questionnaire = finalRow.questionnaire_json;
  expect(isRecord(questionnaire), `utility final for ${taskId} should have questionnaire_json`).toBe(
    true,
  );
  const questionnaireRecord = isRecord(questionnaire) ? questionnaire : {};
  const sections = questionnaireRecord.sections;
  expect(Array.isArray(sections), `utility final for ${taskId} should include section ratings`).toBe(
    true,
  );
  expect((sections as unknown[]).length, `utility final for ${taskId} should include sections`).toBeGreaterThan(
    0,
  );
  for (const section of sections as unknown[]) {
    expect(isRecord(section), `utility final section for ${taskId} should be an object`).toBe(
      true,
    );
    expect(
      (section as Record<string, unknown>).rating,
      `utility final section for ${taskId} should include a rating`,
    ).toEqual(expect.any(String));
  }
  expect(
    questionnaireRecord.near_miss,
    `utility final for ${taskId} should include near miss response`,
  ).toEqual(expect.any(Boolean));
  expect(
    questionnaireRecord.clinical_impact,
    `utility final for ${taskId} should include clinical impact response`,
  ).toEqual(expect.any(String));
}

function expectArchiveEfficiencyFinal(
  finalRow: Record<string, unknown>,
  taskId: string,
) {
  const questionnaire = finalRow.questionnaire_json;
  expect(
    isRecord(questionnaire),
    `efficiency final for ${taskId} should have questionnaire_json`,
  ).toBe(true);
  const questionnaireRecord = isRecord(questionnaire) ? questionnaire : {};
  expect(
    questionnaireRecord.additional_manual_chart_review,
    `efficiency final for ${taskId} should include manual chart review response`,
  ).toEqual(expect.any(Boolean));
  expect(
    isRecord(questionnaireRecord.reason),
    `efficiency final for ${taskId} should include reason entry`,
  ).toBe(true);
}

function expectArchiveTaskRows(
  archive: ArchivePayload,
  tasks: ArchiveTaskInvariant[],
) {
  for (const task of tasks) {
    const taskRow = archive.tasks?.find((row) => row.task_id === task.taskId);
    expect(taskRow, `archive should include task ${task.taskId}`).toBeTruthy();
    expect(taskRow?.case_id, `archive task ${task.taskId} should belong to ${task.caseId}`).toBe(
      task.caseId,
    );
    expect(taskRow?.status, `archive task ${task.taskId} should be locked`).toBe("task_locked");
    if (task.role) {
      expect(taskRow?.role, `archive task ${task.taskId} should have role ${task.role}`).toBe(
        task.role,
      );
    }
    expectArchiveTaskTimingRow(archive, task);
    expect(
      archive.task_timer_events?.some((row) => row.task_id === task.taskId),
      `archive should include timer events for ${task.taskId}`,
    ).toBe(true);

    const finalRows = archive.task_finals?.filter((row) => row.task_id === task.taskId) ?? [];
    expect(finalRows.length, `archive should include final response for ${task.taskId}`).toBeGreaterThan(
      0,
    );
    const latestFinal = finalRows[finalRows.length - 1];
    expect(
      latestFinal.submitted_by_username,
      `archive final for ${task.taskId} should expose submitted_by_username`,
    ).toEqual(expect.any(String));
    const questionnaireKind = taskExpectedQuestionnaire(task);
    if (questionnaireKind === "utility") {
      expectArchiveUtilityFinal(latestFinal, task.taskId);
    } else if (questionnaireKind === "efficiency") {
      expectArchiveEfficiencyFinal(latestFinal, task.taskId);
    }
  }
}

function expectArchiveRaterCountsDerivable(
  archive: ArchivePayload,
  tasks: ArchiveTaskInvariant[],
) {
  const countsByUsername = new Map<string, number>();
  for (const task of tasks) {
    const finalRows = archive.task_finals?.filter((row) => row.task_id === task.taskId) ?? [];
    const latestFinal = finalRows[finalRows.length - 1];
    const username = latestFinal?.submitted_by_username;
    expect(typeof username, `task ${task.taskId} final should have rater username`).toBe("string");
    countsByUsername.set(username as string, (countsByUsername.get(username as string) ?? 0) + 1);
  }
  const completedFinalCount = [...countsByUsername.values()].reduce((sum, count) => sum + count, 0);
  expect(completedFinalCount, "archive rater counts should cover all specified finals").toBe(
    tasks.length,
  );
  return countsByUsername;
}

function exportRunCreatedAtMs(run: ExportRunSummary) {
  const createdAtMs = new Date(run.created_at).getTime();
  return Number.isFinite(createdAtMs) ? createdAtMs : 0;
}

function manualJsonExportJobRuns(
  runs: ExportRunSummary[],
  jobId: string,
  options: { since?: number } = {},
) {
  return runs.filter(
    (run) =>
      run.export_type === "json_archive" &&
      (run.artifact_path?.includes(jobId) ||
        (options.since !== undefined &&
          run.persistence_target === "mirror" &&
          exportRunCreatedAtMs(run) >= options.since)),
  );
}

async function waitForManualJsonArchiveRuns(
  page: Page,
  jobId: string,
  options: { expectMirror?: boolean; since?: number } = {},
) {
  const deadline = Date.now() + 45_000;
  let runs: ExportRunSummary[] = [];
  while (Date.now() <= deadline) {
    runs = manualJsonExportJobRuns(
      await listExportRuns(page, {
        exportType: "json_archive",
        pageSize: 50,
      }),
      jobId,
      { since: options.since },
    );
    if (
      runs.some(
        (run) =>
          run.persistence_target === "primary" &&
          run.status === "created" &&
          Boolean(run.artifact_path),
      ) &&
      (!options.expectMirror || runs.some((run) => run.persistence_target === "mirror"))
    ) {
      return runs;
    }
    await page.waitForTimeout(500);
  }
  throw new Error(`Timed out waiting for manual json archive runs for job ${jobId}.`);
}

async function readJsonArchive(run: ExportRunSummary) {
  expect(
    run.artifact_path,
    `${run.persistence_target} json archive should record a path`,
  ).toBeTruthy();
  return JSON.parse(await readFile(run.artifact_path!, "utf8")) as ArchivePayload;
}

async function expectJsonArchivePrimaryMirrorConsistency(
  runs: ExportRunSummary[],
  options: { requireMirror?: boolean } = {},
) {
  const primaryRun = runs.find(
    (run) => run.persistence_target === "primary" && run.status === "created",
  );
  expect(primaryRun, "manual export should create a primary json archive").toBeTruthy();
  if (!primaryRun) {
    throw new Error(`Manual export did not create a primary json archive: ${JSON.stringify(runs)}`);
  }
  const primaryArchive = await readJsonArchive(primaryRun);
  const mirrorRuns = runs.filter((run) => run.persistence_target === "mirror");
  const mirrorRun =
    mirrorRuns.find((run) => run.status === "created" && Boolean(run.artifact_path)) ??
    mirrorRuns[0];
  if (options.requireMirror || mirrorRun) {
    expect(
      mirrorRun,
      "configured secondary export should create a mirror json archive run",
    ).toBeTruthy();
    if (!mirrorRun) {
      throw new Error(`Manual export did not create a mirror json archive: ${JSON.stringify(runs)}`);
    }
    expect(
      mirrorRun.status,
      `mirror json archive should be created: ${JSON.stringify(mirrorRuns)}`,
    ).toBe("created");
    expect(
      mirrorRun.artifact_path,
      "mirror json archive should record a path",
    ).toBeTruthy();
    expect(mirrorRun.content_hash, "mirror json archive should match primary hash").toBe(
      primaryRun.content_hash,
    );
    expect(mirrorRun.size_bytes, "mirror json archive should match primary size").toBe(
      primaryRun.size_bytes,
    );
    expect(await readJsonArchive(mirrorRun), "mirror archive payload should match primary").toEqual(
      primaryArchive,
    );
  }
  return { archive: primaryArchive, primaryRun };
}

async function manualJsonArchiveMirrorConfigured(page: Page) {
  const settings = (await getRuntimeSettings(page)).settings;
  return Boolean(settings.effective_secondary_export_dir?.trim());
}

async function assertManualJsonExportInvariants(
  page: Page,
  args: {
    caseIds: string[];
    tasks: ArchiveTaskInvariant[];
  },
) {
  const mirrorConfigured = await manualJsonArchiveMirrorConfigured(page);
  const since = Date.now() - 5_000;
  const job = await runManualExports(page);
  await runPendingJobs(page);
  const runs = await waitForManualJsonArchiveRuns(page, job.id, {
    expectMirror: mirrorConfigured,
    since,
  });
  const { archive, primaryRun } = await expectJsonArchivePrimaryMirrorConsistency(runs, {
    requireMirror: mirrorConfigured,
  });

  for (const caseId of args.caseIds) {
    expect(
      archive.cases?.some((row) => row.case_id === caseId),
      `archive ${primaryRun.artifact_path} should include case ${caseId}`,
    ).toBe(true);
  }
  expectArchiveTaskRows(archive, args.tasks);
  expectArchiveRaterCountsDerivable(archive, args.tasks);
  expect(runs).toContainEqual(expect.objectContaining({ id: primaryRun.id }));
  expect(job.id).toBeTruthy();
  return { archive, primaryRun, runs };
}

async function assertManualJsonExportContainsTask(
  page: Page,
  args: {
    caseId: string;
    role?: "A" | StudyRoleCode;
    taskId: string;
  },
) {
  return assertManualJsonExportInvariants(page, {
    caseIds: [args.caseId],
    tasks: [
      {
        caseId: args.caseId,
        role: args.role,
        taskId: args.taskId,
      },
    ],
  });
}

function manualPgDumpJobRuns(runs: ExportRunSummary[], jobId: string) {
  return runs.filter(
    (run) =>
      (run.export_type === "pg_dump_backup" ||
        run.export_type === "pg_dump_custom_backup") &&
      run.artifact_path?.includes(jobId),
  );
}

async function waitForManualPgDumpRuns(page: Page, jobId: string) {
  const deadline = Date.now() + 60_000;
  let runs: ExportRunSummary[] = [];
  const settings = (await getRuntimeSettings(page)).settings;
  const expectMirror = Boolean(settings.effective_secondary_backup_dir?.trim());
  while (Date.now() <= deadline) {
    runs = manualPgDumpJobRuns(
      await listExportRuns(page, {
        pageSize: 50,
      }),
      jobId,
    );
    const hasCreatedRun = (exportType: string, persistenceTarget: "mirror" | "primary") =>
      runs.some(
        (run) =>
          run.export_type === exportType &&
          run.persistence_target === persistenceTarget &&
          run.status === "created" &&
          Boolean(run.artifact_path),
      );
    const hasCompleteType = (exportType: string) =>
      hasCreatedRun(exportType, "primary") && (!expectMirror || hasCreatedRun(exportType, "mirror"));
    if (hasCompleteType("pg_dump_backup") && hasCompleteType("pg_dump_custom_backup")) {
      return runs;
    }
    if (runs.some((run) => run.status === "failed")) {
      return runs;
    }
    await page.waitForTimeout(500);
  }
  throw new Error(`Timed out waiting for manual pg_dump backup runs for job ${jobId}.`);
}

async function assertManualPgDumpBackupRuns(page: Page) {
  const settings = (await getRuntimeSettings(page)).settings;
  expect(settings.pg_dump_enabled, "pg_dump backups should be enabled for the drill").toBe(true);
  const job = await runManualPgDumpBackup(page);
  await runPendingJobs(page);
  const runs = await waitForManualPgDumpRuns(page, job.id);
  const failedRuns = runs.filter((run) => run.status === "failed");
  expect(failedRuns, `pg_dump backup runs should not fail: ${JSON.stringify(runs)}`).toEqual([]);
  for (const exportType of ["pg_dump_backup", "pg_dump_custom_backup"]) {
    const primaryRun = runs.find(
      (run) =>
        run.export_type === exportType &&
        run.persistence_target === "primary" &&
        run.status === "created",
    );
    expect(primaryRun, `manual ${exportType} should create a primary artifact`).toBeTruthy();
    expect(primaryRun?.artifact_path, `manual ${exportType} should record a path`).toBeTruthy();
    expect(primaryRun?.content_hash, `manual ${exportType} should record a hash`).toEqual(
      expect.any(String),
    );
    expect(primaryRun?.size_bytes, `manual ${exportType} should record a non-empty size`).toBeGreaterThan(
      0,
    );
    if (primaryRun?.artifact_path) {
      expect((await stat(primaryRun.artifact_path)).size).toBe(primaryRun.size_bytes);
    }
    const mirrorRun = runs.find(
      (run) =>
        run.export_type === exportType &&
        run.persistence_target === "mirror" &&
        run.status === "created",
    );
    if (settings.effective_secondary_backup_dir?.trim()) {
      expect(
        mirrorRun,
        `manual ${exportType} should create a configured secondary mirror artifact`,
      ).toBeTruthy();
      expect(mirrorRun?.content_hash).toBe(primaryRun?.content_hash);
      expect(mirrorRun?.size_bytes).toBe(primaryRun?.size_bytes);
      if (mirrorRun?.artifact_path) {
        expect((await stat(mirrorRun.artifact_path)).size).toBe(mirrorRun.size_bytes);
      }
    }
  }
}

async function assertNoPendingDashboardTasks(actors: StudyActorSession[]) {
  for (const actor of actors) {
    await ensureDashboard(actor.page);
    const pendingTasks = (await listDashboardTasks(actor.page)).filter((task) => !task.completed);
    expect(pendingTasks, `${actor.username} should not have pending pass 1 tasks`).toEqual([]);
  }
}

async function completeOpenAnesAWorkflowWithoutDashboardExpectation(
  page: Page,
  caseId: string,
) {
  await completeOpenAnesAInitialPlanStep(page, caseId);
  await completeOpenAnesAChatEhrStep(page, caseId);
}

async function expectExactlyOneTaskFinal(page: Page, taskId: string) {
  const context = await getTaskContext(page, taskId);
  expect(context.task.status).toBe("task_locked");
  expect(context.final_history, `task ${taskId} should have exactly one final`).toHaveLength(1);
  expect(context.latest_final?.task_id).toBe(taskId);
  expect(context.latest_final?.final_version).toBe(1);
  expect(context.final_history[0].id).toBe(context.latest_final?.id);
  return context;
}

function dateInputWithinDeepChaosBlock(block: Awaited<ReturnType<typeof getActivePhase1Block>>) {
  const value = new Date(block.start_at);
  value.setUTCDate(value.getUTCDate() + 1);
  return value.toISOString().slice(0, 10);
}

async function spamPlanLockConfirmation(page: Page, expectedText: string) {
  const dialog = await expectPlanLockConfirmation(page, expectedText);
  await spamAction(dialog.getByTestId("plan-lock-confirm-yes"), {
    attempts: 4,
    enterTimeoutMs: 250,
    requireSuccess: true,
    stopWhen: async () => !(await dialog.isVisible().catch(() => false)),
  });
  await expect(dialog).toBeHidden({ timeout: 20_000 });
}

test("pass 1 rapid create-case submits create one case and one Anes-A workflow", async ({
  browser,
}) => {
  const admin = await createWatchedStudyActor(browser, "admin");
  const raterA = await createWatchedStudyActor(browser, "rater-a");
  const mrn = "DEEP-P1-CREATE-SPAM-001";

  try {
    await forceRuntimeSubsetDecision(admin.page, {
      reason: "playwright_deep_chaos_pass_1_create_case_spam_non_subset",
      subsetSelected: false,
    });
    const activeBlock = await getActivePhase1Block(admin.page);
    await ensureDashboard(raterA.page);
    await raterA.page.getByTestId("create-case-link").click();
    await raterA.page.getByTestId("create-case-service-select").selectOption("OR");
    await fillCaseIdentity(raterA.page, mrn, "Create", "Spam");
    await fillNewCaseDates(raterA.page, {
      caseClassification: "outpatient_elective",
      patientDob: "1980-01-01",
      procedureDate: dateInputWithinDeepChaosBlock(activeBlock),
    });
    await raterA.page
      .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
      .check();
    await raterA.page
      .getByTestId("create-case-procedure-name")
      .fill("Deep chaos pass 1 create case spam");

    const createResponse = raterA.page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        response.url().endsWith("/api/cases") &&
        response.status() === 201,
      { timeout: 20_000 },
    );
    await spamAction(raterA.page.getByTestId("create-case-submit"), {
      attempts: 4,
      enterTimeoutMs: 250,
      requireSuccess: true,
      stopWhen: async () =>
        /\/cases\/[0-9A-F]{8}(?:$|[?#])/.test(new URL(raterA.page.url()).pathname) ||
        (await raterA.page
          .getByRole("dialog", { name: "Anes-A Case Entry Reminder" })
          .isVisible()
          .catch(() => false)),
    });
    const reminder = raterA.page.getByRole("dialog", { name: "Anes-A Case Entry Reminder" });
    if (await reminder.isVisible({ timeout: 2_000 }).catch(() => false)) {
      await reminder.getByRole("button", { name: "Proceed With Case Creation" }).click();
    }
    await createResponse;
    await expect(raterA.page.getByTestId("page-path-segment-2")).toHaveText(
      /Anes-A (Workflow|Manual Chart Review & Plan)/,
      { timeout: 20_000 },
    );
    const caseId = raterA.page.url().match(/\/cases\/([0-9A-F]{8})/)?.[1];
    expect(caseId, "created case id should be present in URL").toEqual(expect.any(String));
    const summary = await getCaseSummary(admin.page, caseId!);
    expect(summary.status).toBe("case_phase_1_active");
    expect(summary.anes_a_workflow_task_id).toBeTruthy();
    const adminCases = await apiJson<{ items: Array<Record<string, unknown>>; total: number }>(
      admin.page,
      `/api/admin/cases?page=1&page_size=50&search=${encodeURIComponent(mrn)}`,
    );
    expect(adminCases.total, "rapid create submit should create exactly one matching case").toBe(1);
    expect(adminCases.items).toHaveLength(1);
    expectNoUnexpectedDiagnostics({
      expectedStatusDiagnostics: [
        { label: "rater-a", status: 409, urlIncludes: "/api/cases" },
      ],
    });
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("pass 1 non-subset baseline completes Anes-A and Anes-B with server-owned state", async ({
  browser,
}) => {
  const admin = await createWatchedStudyActor(browser, "admin");
  const raterA = await createWatchedStudyActor(browser, "rater-a");
  const raterActors: Partial<Record<RaterUsername, StudyActorSession>> = {
    "rater-a": raterA,
  };

  try {
    await forceRuntimeSubsetDecision(admin.page, {
      reason: "playwright_deep_chaos_pass_1_force_non_subset",
      subsetSelected: false,
    });

    const activeBlock = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block: activeBlock,
      mrn: "DEEP-P1-NON-SUBSET-001",
      procedureName: "Deep chaos pass 1 non-subset baseline",
      specialty: "Orthopedic Surgery & Podiatry",
    });
    await waitForWorkflowTimerActiveSeconds(raterA.page);
    await completeOpenAnesAWorkflow(raterA.page, caseId);

    const phase1Summary = await expectCaseServerState(admin.page, {
      caseId,
      status: "case_phase_1_ready",
      subsetSelected: false,
    });
    await expectLockedTaskServerState(admin.page, phase1Summary.anes_a_workflow_task_id!, {
      expectRecordedTiming: true,
    });
    await expectProgressCompletedCounts(admin.page, {
      anesAWorkflow: 1,
      studyComponent1: 0,
      studyComponent2: 0,
      studyComponent3: 0,
      studyComponent4: 0,
    });

    await setClockToBlockClose(
      admin.page,
      activeBlock,
      "playwright_deep_chaos_pass_1_non_subset_close",
    );
    await dispatchCaseWithAssignments(admin, {
      blockId: activeBlock.id,
      caseId,
    });

    const liveRows = await getWorkspaceItems(admin.page, {
      blockId: activeBlock.id,
      caseId,
    });
    expect(liveRows).toHaveLength(1);
    expect(liveRows[0].role).toBe("B");
    expect(liveRows[0].current?.task_id ?? liveRows[0].task_id).toBeTruthy();
    const reviewer = await getOrCreateRaterActor(
      browser,
      raterActors,
      reviewerUsernameFromLiveRow(liveRows[0]),
    );

    const bTaskId = await completeReviewerTaskWithTiming(reviewer, {
      blockLabel: activeBlock.display_label,
      caseId,
      role: "B",
    });
    await expectLockedTaskServerState(admin.page, bTaskId, { expectRecordedTiming: true });
    await advanceClockMinutesAsAdmin(
      admin.page,
      1,
      "playwright_deep_chaos_pass_1_non_subset_finalize",
    );
    await expect
      .poll(async () => (await getCaseSummary(admin.page, caseId)).status, {
        timeout: 20_000,
      })
      .toBe("case_complete");
    await expectCaseServerState(admin.page, {
      caseId,
      status: "case_complete",
      subsetSelected: false,
    });
    await expectProgressCompletedCounts(admin.page, {
      anesAWorkflow: 1,
      studyComponent1: 1,
      studyComponent2: 0,
      studyComponent3: 0,
      studyComponent4: 0,
    });
    await assertNoPendingDashboardTasks(activeRaterActors(raterActors));
    expectNoUnexpectedDiagnostics();
  } finally {
    await closeStudyActors(admin, ...activeRaterActors(raterActors));
  }
});

test("pass 1 subset baseline completes Anes-A utility and all reviewer roles with server-owned state", async ({
  browser,
}) => {
  const admin = await createWatchedStudyActor(browser, "admin");
  const raterA = await createWatchedStudyActor(browser, "rater-a");
  const reviewerActors: StudyActorSession[] = [];

  try {
    await forceRuntimeSubsetDecision(admin.page, {
      reason: "playwright_deep_chaos_pass_1_force_subset",
      subsetSelected: true,
    });

    const activeBlock = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block: activeBlock,
      mrn: "DEEP-P1-SUBSET-001",
      procedureName: "Deep chaos pass 1 subset baseline",
      specialty: "General Surgery",
    });
    await waitForWorkflowTimerActiveSeconds(raterA.page);
    await completeOpenAnesAWorkflow(raterA.page, caseId);

    const phase1Summary = await expectCaseServerState(admin.page, {
      caseId,
      status: "case_phase_1_ready",
      subsetSelected: true,
    });
    await expectLockedTaskServerState(admin.page, phase1Summary.anes_a_workflow_task_id!, {
      expectRecordedTiming: true,
    });
    await expectProgressCompletedCounts(admin.page, {
      anesAWorkflow: 1,
      studyComponent1: 0,
      studyComponent2: 1,
      studyComponent3: 0,
      studyComponent4: 0,
    });

    await setClockToBlockClose(
      admin.page,
      activeBlock,
      "playwright_deep_chaos_pass_1_subset_close",
    );
    await dispatchCaseWithAssignments(admin, {
      blockId: activeBlock.id,
      caseId,
    });

    const liveRows = await getWorkspaceItems(admin.page, {
      blockId: activeBlock.id,
      caseId,
    });
    expect(liveRows.map((row) => row.role).sort()).toEqual(["B", "C", "D"]);
    for (const row of liveRows) {
      expect(row.current?.task_id ?? row.task_id).toBeTruthy();
    }
    const assignments = await getAssignedReviewerUsernames(admin.page, {
      blockId: activeBlock.id,
      caseId,
    });
    const reviewerB = await createWatchedStudyActor(browser, raterUsername(assignments.B));
    const reviewerC = await createWatchedStudyActor(browser, raterUsername(assignments.C));
    const reviewerD = await createWatchedStudyActor(browser, raterUsername(assignments.D));
    reviewerActors.push(reviewerB, reviewerC, reviewerD);

    const reviewerTaskIds = {
      B: await completeReviewerTaskWithTiming(reviewerB, {
        blockLabel: activeBlock.display_label,
        caseId,
        role: "B",
      }),
      C: await completeReviewerTaskWithTiming(reviewerC, {
        blockLabel: activeBlock.display_label,
        caseId,
        role: "C",
      }),
      D: await completeReviewerTaskWithTiming(reviewerD, {
        blockLabel: activeBlock.display_label,
        caseId,
        role: "D",
      }),
    };

    for (const taskId of Object.values(reviewerTaskIds)) {
      await expectLockedTaskServerState(admin.page, taskId, { expectRecordedTiming: true });
    }
    await advanceClockMinutesAsAdmin(
      admin.page,
      1,
      "playwright_deep_chaos_pass_1_subset_finalize",
    );
    await expect
      .poll(async () => (await getCaseSummary(admin.page, caseId)).status, {
        timeout: 20_000,
      })
      .toBe("case_complete");
    await expectCaseServerState(admin.page, {
      caseId,
      status: "case_complete",
      subsetSelected: true,
    });
    await expectProgressCompletedCounts(admin.page, {
      anesAWorkflow: 1,
      studyComponent1: 1,
      studyComponent2: 1,
      studyComponent3: 1,
      studyComponent4: 1,
    });
    await assertNoPendingDashboardTasks([raterA, ...reviewerActors]);
    expectNoUnexpectedDiagnostics();
  } finally {
    await closeStudyActors(admin, raterA, ...reviewerActors);
  }
});

test("pass 1 open Anes-A workflow remains recoverable when Study Clock rolls past block close", async ({
  browser,
}) => {
  const admin = await createWatchedStudyActor(browser, "admin");
  const raterA = await createWatchedStudyActor(browser, "rater-a");

  try {
    await forceRuntimeSubsetDecision(admin.page, {
      reason: "playwright_deep_chaos_pass_1_open_anes_a_rollover_non_subset",
      subsetSelected: false,
    });
    const activeBlock = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block: activeBlock,
      mrn: "DEEP-P1-OPEN-A-ROLLOVER-001",
      procedureName: "Deep chaos pass 1 open Anes-A rollover",
      specialty: "General Surgery",
    });
    await waitForWorkflowTimerActiveSeconds(raterA.page);

    await setClockToBlockClose(
      admin.page,
      activeBlock,
      "playwright_deep_chaos_pass_1_open_anes_a_rollover_close",
    );
    await advanceClockMinutesAsAdmin(
      admin.page,
      1,
      "playwright_deep_chaos_pass_1_open_anes_a_rollover_past_close",
    );

    await completeOpenAnesAWorkflowWithoutDashboardExpectation(raterA.page, caseId);
    const summary = await expectCaseServerState(admin.page, {
      caseId,
      status: "case_phase_1_ready",
      subsetSelected: false,
    });
    await expectLockedTaskServerState(admin.page, summary.anes_a_workflow_task_id!, {
      expectRecordedTiming: true,
    });
    await expectProgressCompletedCounts(admin.page, {
      anesAWorkflow: 1,
      studyComponent1: 0,
      studyComponent2: 0,
      studyComponent3: 0,
      studyComponent4: 0,
    });
    expectNoUnexpectedDiagnostics();
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("pass 1 open reviewer workflow remains recoverable when Study Clock rolls past block close", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    assignments: { B: "rater-b" },
    mrn: "DEEP-P1-OPEN-B-ROLLOVER-001",
    procedureName: "Deep chaos pass 1 open reviewer rollover",
    role: "B",
    subsetSelected: false,
  });

  try {
    const taskId = await startReviewerTask(cohort.reviewer.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    await waitForWorkflowTimerActiveSeconds(cohort.reviewer.page);
    await advanceClockMinutesAsAdmin(
      cohort.admin.page,
      1,
      "playwright_deep_chaos_pass_1_open_reviewer_rollover_past_close",
    );

    await completeOpenReviewerTaskResolvingConflict(cohort.reviewer.page, taskId, {
      caseId: cohort.caseId,
      role: "B",
    });
    await expectLockedTaskServerState(cohort.admin.page, taskId, { expectRecordedTiming: true });
    await expect
      .poll(async () => (await getCaseSummary(cohort.admin.page, cohort.caseId)).status, {
        timeout: 20_000,
      })
      .toBe("case_complete");
    await expectProgressCompletedCounts(cohort.admin.page, {
      anesAWorkflow: 1,
      studyComponent1: 1,
      studyComponent2: 0,
      studyComponent3: 0,
      studyComponent4: 0,
    });
    expectNoUnexpectedDiagnostics();
  } finally {
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});

test("pass 1 rapid Anes-A initial and updated plan submits do not duplicate terminal state", async ({
  browser,
}) => {
  const admin = await createWatchedStudyActor(browser, "admin");
  const raterA = await createWatchedStudyActor(browser, "rater-a");

  try {
    await forceRuntimeSubsetDecision(admin.page, {
      reason: "playwright_deep_chaos_pass_1_anes_a_submit_spam_subset",
      subsetSelected: true,
    });
    const activeBlock = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block: activeBlock,
      mrn: "DEEP-P1-ANES-A-SUBMIT-SPAM-001",
      procedureName: "Deep chaos pass 1 Anes-A submit spam",
      specialty: "General Surgery",
    });
    const summary = await getCaseSummary(admin.page, caseId);
    const taskId = summary.anes_a_workflow_task_id;
    if (!taskId) {
      throw new Error(`Created Anes-A case ${caseId} is missing its workflow task id.`);
    }

    await waitForWorkflowTimerActiveSeconds(raterA.page);
    await fillVisibleTextareas(raterA.page, `Manual submit spam ${caseId}`);
    await ensurePlanDrawerExpanded(raterA.page, { textareaTestId: "initial-plan-textarea" });
    await raterA.page
      .getByTestId("initial-plan-textarea")
      .fill(`Initial submit spam plan for ${caseId}`);
    await syncLocalDraftKeepingLocalCopy(raterA.page);
    const initialCommandResponse = isTaskWorkflowCommandResponse(raterA.page, taskId);
    await spamAction(await prepareManualChartReviewSubmit(raterA.page), {
      attempts: 3,
      enterTimeoutMs: 250,
      requireSuccess: true,
      stopWhen: async () =>
        await raterA.page
          .getByRole("dialog", { name: "Submit Anesthetic Plan" })
          .isVisible()
          .catch(() => false),
    });
    await spamPlanLockConfirmation(raterA.page, INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE);
    await initialCommandResponse;
    await expect(
      raterA.page.getByRole("heading", { name: "ChatEHR Chart Review" }),
    ).toBeVisible({ timeout: 20_000 });

    await completeOpenAnesAChatEhrStep(raterA.page, caseId);
    await ensurePlanDrawerExpanded(raterA.page, { textareaTestId: "updated-plan-textarea" });
    await raterA.page
      .getByTestId("updated-plan-textarea")
      .fill(`Updated submit spam plan for ${caseId}`);
    await syncLocalDraftKeepingLocalCopy(raterA.page);
    const updatedCommandResponse = isTaskWorkflowCommandResponse(raterA.page, taskId);
    await spamAction(raterA.page.getByTestId("updated-plan-complete"), {
      attempts: 3,
      enterTimeoutMs: 250,
      requireSuccess: true,
      stopWhen: async () =>
        await raterA.page
          .getByRole("dialog", { name: "Submit Anesthetic Plan" })
          .isVisible()
          .catch(() => false),
    });
    await spamPlanLockConfirmation(raterA.page, UPDATED_PLAN_LOCK_CONFIRMATION_MESSAGE);
    await updatedCommandResponse;
    await expect(raterA.page.getByTestId("submit-anes-a-questionnaire")).toBeVisible({
      timeout: 20_000,
    });

    await completeUtilityQuestionnaire(raterA.page, caseId);
    await spamAction(raterA.page.getByTestId("submit-anes-a-questionnaire"), {
      attempts: 3,
      enterTimeoutMs: 250,
      requireSuccess: true,
      stopWhen: async () => new URL(raterA.page.url()).pathname === "/",
    });
    await expect(
      raterA.page.getByRole("heading", { name: "Task Dashboard", exact: true }),
    ).toBeVisible({ timeout: 20_000 });
    await expectExactlyOneTaskFinal(admin.page, taskId);
    await expectLockedTaskServerState(admin.page, taskId, { expectRecordedTiming: true });
    await expectCaseServerState(admin.page, {
      caseId,
      status: "case_phase_1_ready",
      subsetSelected: true,
    });
    expectNoUnexpectedDiagnostics({
      expectedStatusDiagnostics: [
        {
          label: "rater-a",
          status: 409,
          urlIncludes: `/api/tasks/${taskId}/workflow-command`,
        },
      ],
    });
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("pass 1 rapid terminal plan and questionnaire submits do not duplicate finals or stick", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    assignments: { B: "rater-b" },
    mrn: "DEEP-P1-SUBMIT-SPAM-001",
    procedureName: "Deep chaos pass 1 terminal submit spam",
    role: "B",
    subsetSelected: false,
  });

  try {
    const taskId = await startReviewerTask(cohort.reviewer.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    await waitForWorkflowTimerActiveSeconds(cohort.reviewer.page);
    await ensurePlanDrawerExpanded(cohort.reviewer.page);
    await cohort.reviewer.page
      .getByTestId("task-plan-textarea")
      .fill(`Submit spam B plan for ${cohort.caseId}`);
    await syncLocalDraftKeepingLocalCopy(cohort.reviewer.page);

    await spamAction(cohort.reviewer.page.getByTestId("task-plan-complete"), {
      attempts: 2,
      enterTimeoutMs: 250,
      requireSuccess: true,
    });
    await confirmPlanLock(cohort.reviewer.page, TASK_PLAN_LOCK_CONFIRMATION_MESSAGE);
    if (await recoverExpiredLeaseBlockerIfPresent(cohort.reviewer.page)) {
      await submitTaskPlanResolvingRecoverableBlockers(cohort.reviewer.page, taskId);
    }
    await expect(
      cohort.reviewer.page.getByRole("heading", { name: "Utility Questionnaire" }),
    ).toBeVisible({ timeout: 20_000 });

    await completeUtilityQuestionnaire(cohort.reviewer.page, cohort.caseId);
    await spamAction(cohort.reviewer.page.getByTestId("submit-utility-questionnaire"), {
      attempts: 3,
      enterTimeoutMs: 250,
      requireSuccess: true,
    });
    await expect(
      cohort.reviewer.page.getByRole("heading", { name: "Task Dashboard", exact: true }),
    ).toBeVisible({ timeout: 20_000 });
    await expectExactlyOneTaskFinal(cohort.admin.page, taskId);
    await ensureDashboard(cohort.reviewer.page);
    await assertNoPendingDashboardTasks([cohort.reviewer]);
    expectNoUnexpectedDiagnostics({
      expectedStatusDiagnostics: [
        {
          label: cohort.reviewer.username,
          status: 409,
          urlIncludes: `/api/tasks/${taskId}/workflow-command`,
        },
      ],
    });
  } finally {
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});

test("pass 1 rapid Anes-D efficiency questionnaire submits do not duplicate finals or stick", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    assignments: { D: "rater-d" },
    mrn: "DEEP-P1-D-EFFICIENCY-SPAM-001",
    procedureName: "Deep chaos pass 1 Anes-D efficiency submit spam",
    role: "D",
    subsetSelected: true,
  });

  try {
    const taskId = await startReviewerTask(cohort.reviewer.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "D",
    });
    await waitForWorkflowTimerActiveSeconds(cohort.reviewer.page);
    await ensurePlanDrawerExpanded(cohort.reviewer.page);
    await cohort.reviewer.page
      .getByTestId("task-plan-textarea")
      .fill(`Submit spam D plan for ${cohort.caseId}`);
    await syncLocalDraftKeepingLocalCopy(cohort.reviewer.page);
    await submitTaskPlanResolvingRecoverableBlockers(cohort.reviewer.page, taskId);
    await expect(
      cohort.reviewer.page.getByRole("heading", { name: "Efficiency Questionnaire" }),
    ).toBeVisible({ timeout: 20_000 });

    await leaveUnsavedChangesIfPresent(cohort.reviewer.page);
    const yesOption = cohort.reviewer.page
      .locator("label.radio-option")
      .filter({ hasText: "Yes" })
      .first();
    await expect(yesOption).toBeVisible();
    await yesOption.click();
    const yesRadio = yesOption.locator(
      'input[name="efficiency-additional-manual-chart-review"][value="true"]',
    );
    await expect.poll(() => yesRadio.isChecked(), { timeout: 10_000 }).toBe(true);
    await cohort.reviewer.page
      .getByLabel("What was missing or why was extra review required?")
      .fill(`Efficiency submit spam rationale for ${cohort.caseId}.`);

    await spamAction(cohort.reviewer.page.getByTestId("submit-efficiency-questionnaire"), {
      attempts: 4,
      enterTimeoutMs: 250,
      requireSuccess: true,
      stopWhen: async () => new URL(cohort.reviewer.page.url()).pathname === "/",
    });
    await expect(
      cohort.reviewer.page.getByRole("heading", { name: "Task Dashboard", exact: true }),
    ).toBeVisible({ timeout: 20_000 });
    await expectExactlyOneTaskFinal(cohort.admin.page, taskId);
    await assertNoPendingDashboardTasks([cohort.reviewer]);
    expectNoUnexpectedDiagnostics({
      expectedStatusDiagnostics: [
        {
          label: cohort.reviewer.username,
          status: 409,
          urlIncludes: `/api/tasks/${taskId}/workflow-command`,
        },
      ],
    });
  } finally {
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});

test("pass 2 keeps same-user secondary tabs read-only while the owning tab completes", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    mrn: "DEEP-P2-TAB-LOCK-001",
    procedureName: "Deep chaos pass 2 same-user tab lock",
    role: "B",
  });
  let secondPage: Page | null = null;

  try {
    const taskId = await startReviewerTask(cohort.reviewer.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    await waitForWorkflowTimerActiveSeconds(cohort.reviewer.page);
    secondPage = await openSameUrlInContext(cohort.reviewer.context, cohort.reviewer.page);
    watchPageDiagnostics(secondPage, "rater-b-second-tab");
    const blockedDialog = secondPage.getByRole("dialog", { name: "Workflow Action Blocked" });
    if (await blockedDialog.isVisible({ timeout: 10_000 }).catch(() => false)) {
      await expect(blockedDialog).toContainText(/another tab|read-only/i);
      await blockedDialog.getByRole("button", { name: /OK|Close/ }).click();
    } else {
      const planTextarea = secondPage.getByTestId("task-plan-textarea");
      const submitButton = secondPage.getByTestId("task-plan-complete");
      const planTextareaCount = await planTextarea.count();
      const submitButtonCount = await submitButton.count();
      if (planTextareaCount > 0) {
        await expect(planTextarea).toBeDisabled();
      }
      if (submitButtonCount > 0) {
        await expect(submitButton).toBeDisabled();
      }
      expect(planTextareaCount + submitButtonCount).toBeLessThanOrEqual(2);
    }

    await completeOpenReviewerTaskResolvingConflict(cohort.reviewer.page, taskId, {
      caseId: cohort.caseId,
      role: "B",
    });
    await expectLockedTaskServerState(cohort.admin.page, taskId, { expectRecordedTiming: true });
    expectNoUnexpectedDiagnostics();
  } finally {
    await secondPage?.close().catch(() => undefined);
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});

test("pass 2 drains offline draft and timer queues before allowing reviewer completion", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    mrn: "DEEP-P2-OFFLINE-001",
    procedureName: "Deep chaos pass 2 offline queue recovery",
    role: "B",
  });

  try {
    const taskId = await startReviewerTask(cohort.reviewer.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    await waitForWorkflowTimerActiveSeconds(cohort.reviewer.page);
    const activityFault = await installTaskActivityFault(cohort.reviewer.page);
    await triggerTaskTimerActivity(cohort.reviewer.page);
    await expect
      .poll(() => activityFault.failureCount(), { timeout: 10_000 })
      .toBeGreaterThan(0);
    await expect
      .poll(() => countQueuedTaskTimerEvents(cohort.reviewer.page, { taskId }), {
        timeout: 10_000,
      })
      .toBeGreaterThan(0);
    await activityFault.stop();

    await cohort.reviewer.page.context().setOffline(true);
    await cohort.reviewer.page
      .getByTestId("task-plan-textarea")
      .fill(`Offline durable local draft for ${cohort.caseId}`);
    await expect(cohort.reviewer.page.getByTestId("sync-status-badge")).toHaveText(
      /Saved locally; queued for server sync|Saved locally; waiting for connection|Sync pending; waiting for connection|Server unavailable; sync unconfirmed|Local sync failed|Server unreachable; saved locally|Sync delayed; server unconfirmed|Sync slow; saved locally|Syncing to server/,
      { timeout: 10_000 },
    );

    await cohort.reviewer.page.context().setOffline(false);
    await triggerTaskTimerQueueFlush(cohort.reviewer.page);
    await syncLocalDraftKeepingLocalCopy(cohort.reviewer.page);
    await expectServerSynced(cohort.reviewer.page, 20_000);
    await expect
      .poll(() => countQueuedTaskTimerEvents(cohort.reviewer.page, { taskId }), {
        timeout: 20_000,
      })
      .toBe(0);

    await completeOpenReviewerTaskResolvingConflict(cohort.reviewer.page, taskId, {
      caseId: cohort.caseId,
      role: "B",
    });
    await expectLockedTaskServerState(cohort.admin.page, taskId, { expectRecordedTiming: true });
    expectNoUnexpectedDiagnostics();
  } finally {
    await cohort.reviewer.page.context().setOffline(false).catch(() => undefined);
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});

test("pass 2 treats reload during submit confirmation as non-terminal and retryable", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    mrn: "DEEP-P2-CONFIRM-001",
    procedureName: "Deep chaos pass 2 confirmation reload",
    role: "B",
  });

  try {
    const taskId = await startReviewerTask(cohort.reviewer.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    await ensurePlanDrawerExpanded(cohort.reviewer.page);
    const planText = `Confirmation reload plan for ${cohort.caseId}`;
    await cohort.reviewer.page.getByTestId("task-plan-textarea").fill(planText);
    await syncLocalDraftKeepingLocalCopy(cohort.reviewer.page);
    await cohort.reviewer.page.getByTestId("task-plan-complete").click();
    await expect(
      cohort.reviewer.page.getByRole("dialog", { name: "Submit Anesthetic Plan" }),
    ).toBeVisible();
    await cohort.reviewer.page.reload({ waitUntil: "domcontentloaded" });
    await ensurePlanDrawerExpanded(cohort.reviewer.page);
    await expect(cohort.reviewer.page.getByTestId("task-plan-textarea")).toHaveValue(planText);
    await expect
      .poll(async () => (await getTaskContext(cohort.admin.page, taskId)).task.status, {
        timeout: 10_000,
      })
      .not.toBe("task_locked");

    await submitTaskPlanResolvingRecoverableBlockers(cohort.reviewer.page, taskId);
    await completeReviewerQuestionnaireIfStillOpen(cohort.reviewer.page, taskId, {
      caseId: cohort.caseId,
    });
    await expectLockedTaskServerState(cohort.admin.page, taskId, { expectRecordedTiming: true });
    expectNoUnexpectedDiagnostics();
  } finally {
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});

test("pass 2 tolerates slow draft and command responses and exports final invariants", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    mrn: "DEEP-P2-SLOW-EXPORT-001",
    procedureName: "Deep chaos pass 2 slow server export invariant",
    role: "B",
  });

  try {
    const taskId = await startReviewerTask(cohort.reviewer.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    const draftDelay = await installDelayedRoute(
      cohort.reviewer.page,
      "**/api/tasks/*/draft",
      1_500,
      { maxHits: 1, method: "POST" },
    );
    const commandDelay = await installDelayedRoute(
      cohort.reviewer.page,
      "**/api/tasks/*/workflow-command",
      1_500,
      { maxHits: 1, method: "POST" },
    );

    await ensurePlanDrawerExpanded(cohort.reviewer.page);
    await cohort.reviewer.page
      .getByTestId("task-plan-textarea")
      .fill(`Slow server B plan for ${cohort.caseId}`);
    await syncLocalDraftKeepingLocalCopy(cohort.reviewer.page);
    expect(draftDelay.hitCount()).toBeGreaterThan(0);

    await submitTaskPlanResolvingRecoverableBlockers(cohort.reviewer.page, taskId);
    expect(commandDelay.hitCount()).toBeGreaterThan(0);
    await draftDelay.stop();
    await commandDelay.stop();
    await completeReviewerQuestionnaireIfStillOpen(cohort.reviewer.page, taskId, {
      caseId: cohort.caseId,
    });
    await expectLockedTaskServerState(cohort.admin.page, taskId, { expectRecordedTiming: true });
    await assertManualJsonExportContainsTask(cohort.admin.page, {
      caseId: cohort.caseId,
      role: "B",
      taskId,
    });
    expectNoUnexpectedDiagnostics();
  } finally {
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});

test("pass 2 recovers draft, timer, and command work after a broad backend outage", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    assignments: { B: "rater-b" },
    mrn: "DEEP-P2-BACKEND-OUTAGE-001",
    procedureName: "Deep chaos pass 2 backend outage",
    role: "B",
    subsetSelected: false,
  });

  try {
    const taskId = await startReviewerTask(cohort.reviewer.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    await waitForWorkflowTimerActiveSeconds(cohort.reviewer.page);
    await ensurePlanDrawerExpanded(cohort.reviewer.page);

    const outage = await installApiOutageFault(
      cohort.reviewer.page,
      [
        { label: "draft", maxHits: 2, method: "POST", pattern: "**/api/tasks/*/draft" },
        { label: "activity", maxHits: 2, method: "POST", pattern: "**/api/tasks/*/activity" },
        {
          label: "workflow-command",
          maxHits: 1,
          method: "POST",
          pattern: "**/api/tasks/*/workflow-command",
        },
      ],
      {
        body: { detail: "Injected deep chaos backend outage." },
        mode: "status",
        status: 503,
      },
    );

    await cohort.reviewer.page
      .getByTestId("task-plan-textarea")
      .fill(`Backend outage local draft for ${cohort.caseId}`);
    await triggerDurableWorkflowSyncScan(cohort.reviewer.page);
    await expect
      .poll(() => outage.hitCounts().draft, {
        message: "draft outage route should be exercised by durable sync",
        timeout: 10_000,
      })
      .toBeGreaterThan(0);
    await expect
      .poll(() => countDurableWorkflowSyncBatches(cohort.reviewer.page, { taskId }), {
        timeout: 10_000,
      })
      .toBeGreaterThan(0);
    await triggerTaskTimerActivity(cohort.reviewer.page);
    await expect
      .poll(() => countQueuedTaskTimerEvents(cohort.reviewer.page, { taskId }), {
        timeout: 10_000,
      })
      .toBeGreaterThan(0);
    expect(outage.hitCounts().activity).toBeGreaterThan(0);

    await outage.stop();
    await triggerTaskTimerQueueFlush(cohort.reviewer.page);
    await triggerDurableWorkflowSyncScan(cohort.reviewer.page);
    await resolveLocalSyncAttentionIfPresent(cohort.reviewer.page);
    await syncLocalDraftKeepingLocalCopy(cohort.reviewer.page);
    await expectServerSynced(cohort.reviewer.page, 20_000);
    await expect
      .poll(() => countDurableWorkflowSyncBatches(cohort.reviewer.page, { taskId }), {
        timeout: 20_000,
      })
      .toBe(0);
    await expect
      .poll(() => countQueuedTaskTimerEvents(cohort.reviewer.page, { taskId }), {
        timeout: 20_000,
      })
      .toBe(0);

    const commandOutage = await installApiOutageFault(
      cohort.reviewer.page,
      [
        {
          label: "workflow-command",
          maxHits: 1,
          method: "POST",
          pattern: "**/api/tasks/*/workflow-command",
        },
      ],
      {
        body: { detail: "Injected command outage after recovery." },
        mode: "status",
        status: 503,
      },
    );
    await cohort.reviewer.page.getByTestId("task-plan-complete").click();
    await confirmPlanLock(cohort.reviewer.page, TASK_PLAN_LOCK_CONFIRMATION_MESSAGE);
    await expect.poll(() => commandOutage.hitCount(), { timeout: 10_000 }).toBe(1);
    await commandOutage.stop();
    const commandFailureDialog = cohort.reviewer.page.getByRole("dialog", {
      name: "Workflow Action Blocked",
    });
    if (await commandFailureDialog.isVisible({ timeout: 5_000 }).catch(() => false)) {
      await commandFailureDialog.getByRole("button", { name: /Close|OK/ }).click();
      await expect(commandFailureDialog).toHaveCount(0);
    }

    await submitTaskPlanResolvingRecoverableBlockers(cohort.reviewer.page, taskId);
    await completeReviewerQuestionnaireIfStillOpen(cohort.reviewer.page, taskId, {
      caseId: cohort.caseId,
    });
    await expectLockedTaskServerState(cohort.admin.page, taskId, { expectRecordedTiming: true });
    expectNoUnexpectedDiagnostics({
      expectedStatusDiagnostics: [
        { label: cohort.reviewer.username, status: 503 },
        { label: cohort.reviewer.username, status: 503, urlIncludes: `/api/tasks/${taskId}` },
      ],
    });
  } finally {
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});

test("pass 3 isolates concurrent Anes-B/C/D reviewers on the same subset case", async ({
  browser,
}) => {
  const admin = await createWatchedStudyActor(browser, "admin");
  const raterA = await createWatchedStudyActor(browser, "rater-a");
  const reviewerActors: Partial<Record<RaterUsername, StudyActorSession>> = {
    "rater-a": raterA,
  };

  try {
    const activeBlock = await getActivePhase1Block(admin.page);
    const caseId = await createPhase1ReadyCase(admin, raterA, {
      block: activeBlock,
      mrn: "DEEP-P3-CONCURRENT-SUBSET-001",
      procedureName: "Deep chaos pass 3 concurrent subset reviewers",
      reason: "playwright_deep_chaos_pass_3_concurrent_subset",
      specialty: "General Surgery",
      subsetSelected: true,
    });

    await setClockToBlockClose(
      admin.page,
      activeBlock,
      "playwright_deep_chaos_pass_3_concurrent_subset_close",
    );
    await dispatchCaseWithAssignments(admin, {
      blockId: activeBlock.id,
      caseId,
    });

    const liveRows = await getWorkspaceItems(admin.page, {
      blockId: activeBlock.id,
      caseId,
    });
    expect(liveRows.map((row) => row.role).sort()).toEqual(["B", "C", "D"]);
    const assignedReviewers = await getAssignedReviewerUsernames(admin.page, {
      blockId: activeBlock.id,
      caseId,
    });
    const reviewerB = await getOrCreateRaterActor(
      browser,
      reviewerActors,
      raterUsername(assignedReviewers.B),
    );
    const reviewerC = await getOrCreateRaterActor(
      browser,
      reviewerActors,
      raterUsername(assignedReviewers.C),
    );
    const reviewerD = await getOrCreateRaterActor(
      browser,
      reviewerActors,
      raterUsername(assignedReviewers.D),
    );

    const [bTaskId, cTaskId, dTaskId] = await Promise.all([
      startReviewerTask(reviewerB.page, {
        blockLabel: activeBlock.display_label,
        caseId,
        role: "B",
      }),
      startReviewerTask(reviewerC.page, {
        blockLabel: activeBlock.display_label,
        caseId,
        role: "C",
      }),
      startReviewerTask(reviewerD.page, {
        blockLabel: activeBlock.display_label,
        caseId,
        role: "D",
      }),
    ]);
    const taskIds = { B: bTaskId, C: cTaskId, D: dTaskId };
    expect(new Set(Object.values(taskIds)).size).toBe(3);
    await Promise.all([
      waitForWorkflowTimerActiveSeconds(reviewerB.page),
      waitForWorkflowTimerActiveSeconds(reviewerC.page),
      waitForWorkflowTimerActiveSeconds(reviewerD.page),
    ]);
    for (const taskId of Object.values(taskIds)) {
      expect((await getTaskContext(admin.page, taskId)).task.status).toBe("task_in_progress");
    }

    await Promise.all([
      completeOpenReviewerTaskResolvingConflict(reviewerB.page, bTaskId, {
        caseId,
        role: "B",
      }),
      completeOpenReviewerTaskResolvingConflict(reviewerC.page, cTaskId, {
        caseId,
        role: "C",
      }),
      completeOpenReviewerTaskResolvingConflict(reviewerD.page, dTaskId, {
        caseId,
        role: "D",
      }),
    ]);
    for (const taskId of Object.values(taskIds)) {
      await expectLockedTaskServerState(admin.page, taskId, { expectRecordedTiming: true });
    }

    await advanceClockMinutesAsAdmin(
      admin.page,
      1,
      "playwright_deep_chaos_pass_3_concurrent_subset_finalize",
    );
    await expect
      .poll(async () => (await getCaseSummary(admin.page, caseId)).status, {
        timeout: 20_000,
      })
      .toBe("case_complete");
    await expectProgressCompletedCounts(admin.page, {
      anesAWorkflow: 1,
      studyComponent1: 1,
      studyComponent2: 1,
      studyComponent3: 1,
      studyComponent4: 1,
    });
    await assertNoPendingDashboardTasks(activeRaterActors(reviewerActors));
    expectNoUnexpectedDiagnostics();
  } finally {
    await closeStudyActors(admin, ...activeRaterActors(reviewerActors));
  }
});

test("pass 3 keeps mixed subset and non-subset cases independent in the same block", async ({
  browser,
}) => {
  const admin = await createWatchedStudyActor(browser, "admin");
  const raterA = await createWatchedStudyActor(browser, "rater-a");
  const reviewerActors: Partial<Record<RaterUsername, StudyActorSession>> = {
    "rater-a": raterA,
  };

  try {
    const activeBlock = await getActivePhase1Block(admin.page);
    const subsetCaseId = await createPhase1ReadyCase(admin, raterA, {
      block: activeBlock,
      mrn: "DEEP-P3-MIX-SUBSET-001",
      procedureName: "Deep chaos pass 3 mixed subset case",
      reason: "playwright_deep_chaos_pass_3_mixed_force_subset",
      specialty: "General Surgery",
      subsetSelected: true,
    });
    const nonSubsetCaseId = await createPhase1ReadyCase(admin, raterA, {
      block: activeBlock,
      mrn: "DEEP-P3-MIX-NON-SUBSET-001",
      procedureName: "Deep chaos pass 3 mixed non-subset case",
      reason: "playwright_deep_chaos_pass_3_mixed_force_non_subset",
      specialty: "Orthopedic Surgery & Podiatry",
      subsetSelected: false,
    });

    await setClockToBlockClose(
      admin.page,
      activeBlock,
      "playwright_deep_chaos_pass_3_mixed_close",
    );
    await dispatchCaseWithAssignments(admin, {
      blockId: activeBlock.id,
      caseId: subsetCaseId,
    });

    const subsetRowsByRole = liveRowsByRole(
      await getWorkspaceItems(admin.page, {
        blockId: activeBlock.id,
        caseId: subsetCaseId,
      }),
    );
    expect(Object.keys(subsetRowsByRole).sort()).toEqual(["B", "C", "D"]);
    const nonSubsetRows = await getWorkspaceItems(admin.page, {
      blockId: activeBlock.id,
      caseId: nonSubsetCaseId,
    });
    expect(nonSubsetRows).toHaveLength(1);
    expect(nonSubsetRows[0].role).toBe("B");
    const subsetAssignments = await getAssignedReviewerUsernames(admin.page, {
      blockId: activeBlock.id,
      caseId: subsetCaseId,
    });
    const nonSubsetReviewerUsername = reviewerUsernameFromLiveRow(nonSubsetRows[0]);
    const reviewerB = await getOrCreateRaterActor(
      browser,
      reviewerActors,
      raterUsername(subsetAssignments.B),
    );
    const reviewerC = await getOrCreateRaterActor(
      browser,
      reviewerActors,
      raterUsername(subsetAssignments.C),
    );
    const reviewerD = await getOrCreateRaterActor(
      browser,
      reviewerActors,
      raterUsername(subsetAssignments.D),
    );
    const nonSubsetReviewerB = await getOrCreateRaterActor(
      browser,
      reviewerActors,
      nonSubsetReviewerUsername,
    );
    expect(new Set([reviewerB.username, reviewerC.username, reviewerD.username]).size).toBe(3);

    const subsetBTaskId = liveTaskId(subsetRowsByRole.B, `${subsetCaseId} Anes-B`);
    const nonSubsetBTaskId = liveTaskId(nonSubsetRows[0], `${nonSubsetCaseId} Anes-B`);
    const startSubsetBWithNonSubsetB = reviewerB.username !== nonSubsetReviewerB.username;
    if (startSubsetBWithNonSubsetB) {
      const [startedSubsetBTaskId, startedNonSubsetBTaskId] = await Promise.all([
        startReviewerTask(reviewerB.page, {
          blockLabel: activeBlock.display_label,
          caseId: subsetCaseId,
          role: "B",
        }),
        startReviewerTask(nonSubsetReviewerB.page, {
          blockLabel: activeBlock.display_label,
          caseId: nonSubsetCaseId,
          role: "B",
        }),
      ]);
      expect(startedSubsetBTaskId).toBe(subsetBTaskId);
      expect(startedNonSubsetBTaskId).toBe(nonSubsetBTaskId);
      await Promise.all([
        waitForWorkflowTimerActiveSeconds(reviewerB.page),
        waitForWorkflowTimerActiveSeconds(nonSubsetReviewerB.page),
      ]);
    } else {
      const startedNonSubsetBTaskId = await startReviewerTask(nonSubsetReviewerB.page, {
        blockLabel: activeBlock.display_label,
        caseId: nonSubsetCaseId,
        role: "B",
      });
      expect(startedNonSubsetBTaskId).toBe(nonSubsetBTaskId);
      await waitForWorkflowTimerActiveSeconds(nonSubsetReviewerB.page);
    }

    await completeOpenReviewerTaskResolvingConflict(nonSubsetReviewerB.page, nonSubsetBTaskId, {
      caseId: nonSubsetCaseId,
      role: "B",
    });
    await expectLockedTaskServerState(admin.page, nonSubsetBTaskId, {
      expectRecordedTiming: true,
    });
    expect((await getTaskContext(admin.page, subsetBTaskId)).task.status).toBe(
      "task_in_progress",
    );
    const subsetRowsAfterNonSubsetB = liveRowsByRole(
      await getWorkspaceItems(admin.page, {
        blockId: activeBlock.id,
        caseId: subsetCaseId,
      }),
    );
    for (const role of ["B", "C", "D"] as const) {
      const taskId =
        role === "B"
          ? subsetBTaskId
          : liveTaskId(subsetRowsAfterNonSubsetB[role], `${subsetCaseId} Anes-${role}`);
      expect((await getTaskContext(admin.page, taskId)).task.status).not.toBe("task_locked");
    }
    expect((await getCaseSummary(admin.page, subsetCaseId)).status).not.toBe("case_complete");
    if (!startSubsetBWithNonSubsetB) {
      const startedSubsetBTaskId = await startReviewerTask(reviewerB.page, {
        blockLabel: activeBlock.display_label,
        caseId: subsetCaseId,
        role: "B",
      });
      expect(startedSubsetBTaskId).toBe(subsetBTaskId);
      await waitForWorkflowTimerActiveSeconds(reviewerB.page);
    }

    const [subsetCTaskId, subsetDTaskId] = await Promise.all([
      startReviewerTask(reviewerC.page, {
        blockLabel: activeBlock.display_label,
        caseId: subsetCaseId,
        role: "C",
      }),
      startReviewerTask(reviewerD.page, {
        blockLabel: activeBlock.display_label,
        caseId: subsetCaseId,
        role: "D",
      }),
    ]);
    await Promise.all([
      waitForWorkflowTimerActiveSeconds(reviewerC.page),
      waitForWorkflowTimerActiveSeconds(reviewerD.page),
    ]);
    await Promise.all([
      completeOpenReviewerTaskResolvingConflict(reviewerB.page, subsetBTaskId, {
        caseId: subsetCaseId,
        role: "B",
      }),
      completeOpenReviewerTaskResolvingConflict(reviewerC.page, subsetCTaskId, {
        caseId: subsetCaseId,
        role: "C",
      }),
      completeOpenReviewerTaskResolvingConflict(reviewerD.page, subsetDTaskId, {
        caseId: subsetCaseId,
        role: "D",
      }),
    ]);
    for (const taskId of [subsetBTaskId, subsetCTaskId, subsetDTaskId]) {
      await expectLockedTaskServerState(admin.page, taskId, { expectRecordedTiming: true });
    }

    await advanceClockMinutesAsAdmin(
      admin.page,
      1,
      "playwright_deep_chaos_pass_3_mixed_finalize",
    );
    await expect
      .poll(
        async () => ({
          nonSubset: (await getCaseSummary(admin.page, nonSubsetCaseId)).status,
          subset: (await getCaseSummary(admin.page, subsetCaseId)).status,
        }),
        { timeout: 20_000 },
      )
      .toEqual({
        nonSubset: "case_complete",
        subset: "case_complete",
      });
    await expectProgressCompletedCounts(admin.page, {
      anesAWorkflow: 2,
      studyComponent1: 2,
      studyComponent2: 1,
      studyComponent3: 1,
      studyComponent4: 1,
    });
    const subsetSummary = await getCaseSummary(admin.page, subsetCaseId);
    const nonSubsetSummary = await getCaseSummary(admin.page, nonSubsetCaseId);
    await assertManualJsonExportInvariants(admin.page, {
      caseIds: [subsetCaseId, nonSubsetCaseId],
      tasks: [
        {
          caseId: subsetCaseId,
          expectedQuestionnaire: false,
          role: "A",
          taskId: subsetSummary.anes_a_workflow_task_id!,
        },
        {
          caseId: nonSubsetCaseId,
          expectedQuestionnaire: false,
          role: "A",
          taskId: nonSubsetSummary.anes_a_workflow_task_id!,
        },
        {
          caseId: subsetCaseId,
          role: "B",
          taskId: subsetBTaskId,
        },
        {
          caseId: subsetCaseId,
          role: "C",
          taskId: subsetCTaskId,
        },
        {
          caseId: subsetCaseId,
          role: "D",
          taskId: subsetDTaskId,
        },
        {
          caseId: nonSubsetCaseId,
          role: "B",
          taskId: nonSubsetBTaskId,
        },
      ],
    });
    await assertNoPendingDashboardTasks(activeRaterActors(reviewerActors));
    expectNoUnexpectedDiagnostics();
  } finally {
    await closeStudyActors(admin, ...activeRaterActors(reviewerActors));
  }
});

test("pass 3 prevents cross-context same-user task opens from creating a stale edit path", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    mrn: "DEEP-P3-CROSS-CONTEXT-001",
    procedureName: "Deep chaos pass 3 cross context same user",
    role: "B",
  });
  let secondActor: StudyActorSession | null = null;

  try {
    const taskId = await startReviewerTask(cohort.reviewer.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    await waitForWorkflowTimerActiveSeconds(cohort.reviewer.page);
    await ensurePlanDrawerExpanded(cohort.reviewer.page);
    await cohort.reviewer.page
      .getByTestId("task-plan-textarea")
      .fill(`Primary context owns editable draft for ${cohort.caseId}`);
    await syncLocalDraftKeepingLocalCopy(cohort.reviewer.page);

    const primaryIdentity = await getClientIdentitySnapshot(cohort.reviewer.page);
    expect(primaryIdentity.clientDeviceId).toEqual(expect.any(String));
    expect(primaryIdentity.clientSessionId).toEqual(expect.any(String));

    secondActor = await createWatchedStudyActor(browser, cohort.reviewer.username);
    await secondActor.page.goto(cohort.reviewer.page.url(), { waitUntil: "domcontentloaded" });
    const secondaryIdentity = await getClientIdentitySnapshot(secondActor.page);
    expect(secondaryIdentity.clientDeviceId).not.toBe(primaryIdentity.clientDeviceId);
    expect(secondaryIdentity.clientSessionId).not.toBe(primaryIdentity.clientSessionId);
    const secondaryBlocker = secondActor.page.getByRole("dialog", {
      name: "Workflow Action Blocked",
    });
    const secondaryNotice = secondActor.page.getByTestId("workflow-edit-session-lock-notice");
    if (await secondaryBlocker.isVisible({ timeout: 10_000 }).catch(() => false)) {
      await expect(secondaryBlocker).toContainText(
        /another tab|read-only|edit ownership|Could not verify/i,
      );
    } else {
      await expect(secondaryNotice).toContainText(
        /another active tab|read-only|edit ownership|another session/i,
      );
    }
    const secondaryTextarea = secondActor.page.getByTestId("task-plan-textarea");
    if ((await secondaryTextarea.count()) > 0) {
      await expect
        .poll(
          async () =>
            secondaryTextarea.evaluate((node) => {
              if (!(node instanceof HTMLTextAreaElement)) {
                return false;
              }
              return node.disabled || node.readOnly || node.getAttribute("aria-readonly") === "true";
            }),
          { timeout: 10_000 },
        )
        .toBe(true);
    }
    if (await secondaryBlocker.isVisible().catch(() => false)) {
      await secondaryBlocker.getByRole("button", { name: "Request editing here" }).click();
      await expect(secondaryBlocker).toHaveCount(0, { timeout: 10_000 });
    } else {
      await secondaryNotice.getByRole("button", { name: "Take over editing" }).click();
    }
    await ensurePlanDrawerExpanded(secondActor.page);
    await expect
      .poll(
        async () =>
          secondActor?.page
            .getByTestId("task-plan-textarea")
            .evaluate((node) => {
              if (!(node instanceof HTMLTextAreaElement)) {
                return false;
              }
              return !node.disabled && !node.readOnly && node.getAttribute("aria-readonly") !== "true";
            }),
        { timeout: 10_000 },
      )
      .toBe(true);

    await completeOpenReviewerTaskResolvingConflict(secondActor.page, taskId, {
      caseId: cohort.caseId,
      role: "B",
    });
    await expectLockedTaskServerState(cohort.admin.page, taskId, { expectRecordedTiming: true });
    await expect
      .poll(() => countDurableWorkflowSyncBatches(secondActor!.page, { taskId }), {
        timeout: 10_000,
      })
      .toBe(0);
    expectNoUnexpectedDiagnostics({
      expectedUnauthorizedDiagnostics: [
        { label: cohort.reviewer.username, urlIncludes: `/api/tasks/${taskId}` },
        { label: cohort.reviewer.username, urlIncludes: `/tasks/${taskId}` },
      ],
    });
  } finally {
    await closeStudyActors(
      cohort.admin,
      cohort.raterA,
      cohort.reviewer,
      ...(secondActor ? [secondActor] : []),
    );
  }
});

test("pass 3 preserves and drains reviewer draft work after a transient auth sync interruption", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    mrn: "DEEP-P3-AUTH-QUEUE-001",
    procedureName: "Deep chaos pass 3 transient auth queue",
    role: "B",
  });

  try {
    const taskId = await startReviewerTask(cohort.reviewer.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    await waitForWorkflowTimerActiveSeconds(cohort.reviewer.page);
    await ensurePlanDrawerExpanded(cohort.reviewer.page);

    const authFault = await installStatusFault(
      cohort.reviewer.page,
      "**/api/tasks/*/draft",
      401,
      { detail: "Injected transient auth interruption." },
      { maxHits: 1, method: "POST" },
    );
    const draftText = `Draft preserved across transient auth sync interruption for ${cohort.caseId}`;
    await cohort.reviewer.page.getByTestId("task-plan-textarea").fill(draftText);
    await expect.poll(() => authFault.hitCount(), { timeout: 10_000 }).toBeGreaterThan(0);
    await expect
      .poll(() => countDurableWorkflowSyncBatches(cohort.reviewer.page, { taskId }), {
        timeout: 10_000,
      })
      .toBeGreaterThan(0);
    await authFault.stop();

    await cohort.reviewer.page.context().setOffline(false);
    await cohort.reviewer.page.goto(`/tasks/${taskId}?view=plan`, {
      waitUntil: "domcontentloaded",
    });
    await cohort.reviewer.page.evaluate(() => {
      window.dispatchEvent(new Event("online"));
      window.dispatchEvent(new Event("focus"));
    });
    await expect(cohort.reviewer.page.getByText("Unable to load task context.")).toHaveCount(0, {
      timeout: 20_000,
    });
    await ensurePlanDrawerExpanded(cohort.reviewer.page);
    await expect(cohort.reviewer.page.getByTestId("task-plan-textarea")).toHaveValue(draftText);
    await syncLocalDraftKeepingLocalCopy(cohort.reviewer.page);
    await expectServerSynced(cohort.reviewer.page, 20_000);
    await expect
      .poll(() => countDurableWorkflowSyncBatches(cohort.reviewer.page, { taskId }), {
        timeout: 20_000,
      })
      .toBe(0);

    await completeOpenReviewerTaskResolvingConflict(cohort.reviewer.page, taskId, {
      caseId: cohort.caseId,
      role: "B",
    });
    await expectLockedTaskServerState(cohort.admin.page, taskId, { expectRecordedTiming: true });
    expectNoUnexpectedDiagnostics({
      expectedUnauthorizedDiagnostics: [
        { label: cohort.reviewer.username, urlIncludes: `/api/tasks/${taskId}/draft` },
        { label: cohort.reviewer.username, urlIncludes: `/tasks/${taskId}` },
      ],
    });
  } finally {
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});

test("pass 4 keeps stale same-user device work non-authoritative after another device completes", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    mrn: "DEEP-P4-DEVICE-STALE-001",
    procedureName: "Deep chaos pass 4 stale same-user device",
    role: "B",
  });
  const reviewerUsername = cohort.reviewer.username;
  let deviceA: PersistentStudyActorSession | null = null;
  let deviceB: PersistentStudyActorSession | null = null;

  try {
    await closeStudyActors(cohort.reviewer);

    deviceA = await createPersistentStudyActor(browser, reviewerUsername, {
      deviceLabel: "device-a",
    });
    watchPageDiagnostics(deviceA.page, `${reviewerUsername}-device-a`);
    const taskId = await startReviewerTask(deviceA.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    await waitForWorkflowTimerActiveSeconds(deviceA.page);
    await ensurePlanDrawerExpanded(deviceA.page);

    const draftFault = await installStatusFault(
      deviceA.page,
      "**/api/tasks/*/draft",
      503,
      { detail: "Injected stale device draft failure." },
      { maxHits: 2, method: "POST" },
    );
    await deviceA.page
      .getByTestId("task-plan-textarea")
      .fill(`Stale device A draft for ${cohort.caseId}`);
    await expect.poll(() => draftFault.hitCount(), { timeout: 10_000 }).toBeGreaterThan(0);
    await expect
      .poll(() => countDurableWorkflowSyncBatches(deviceA!.page, { taskId }), {
        timeout: 10_000,
      })
      .toBeGreaterThan(0);
    await draftFault.stop();
    const deviceAProfile = deviceA.persistentProfile;
    await deviceA.context.close();
    deviceA = null;

    deviceB = await createPersistentStudyActor(browser, reviewerUsername, {
      deviceLabel: "device-b",
    });
    watchPageDiagnostics(deviceB.page, `${reviewerUsername}-device-b`);
    await deviceB.page.goto(`/tasks/${taskId}?view=plan`, { waitUntil: "domcontentloaded" });
    await completeOpenReviewerTaskResolvingConflict(deviceB.page, taskId, {
      caseId: cohort.caseId,
      role: "B",
    });
    await expectLockedTaskServerState(cohort.admin.page, taskId, { expectRecordedTiming: true });

    deviceA = await createPersistentStudyActor(browser, reviewerUsername, {
      deviceLabel: "device-a-reopen",
      userDataDir: deviceAProfile.userDataDir,
    });
    watchPageDiagnostics(deviceA.page, `${reviewerUsername}-device-a-reopen`);
    await deviceA.page.goto(`/tasks/${taskId}?view=plan`, { waitUntil: "domcontentloaded" });
    await expectLockedTaskServerState(cohort.admin.page, taskId, { expectRecordedTiming: true });

    await resolveLocalSyncAttentionIfPresent(deviceA.page, {
      allowDraftOnlyLocalCopyClear: true,
      timeout: 5_000,
    });
    expectNoUnexpectedDiagnostics({
      expectedStatusDiagnostics: [
        {
          label: `${reviewerUsername}-device-a`,
          status: 503,
          urlIncludes: `/api/tasks/${taskId}/draft`,
        },
        {
          label: `${reviewerUsername}-device-a`,
          status: 503,
          urlIncludes: `/tasks/${taskId}`,
        },
      ],
      expectedUnauthorizedDiagnostics: [
        { label: `${reviewerUsername}-device-a`, urlIncludes: `/api/tasks/${taskId}` },
        { label: `${reviewerUsername}-device-b`, urlIncludes: `/api/tasks/${taskId}` },
        { label: `${reviewerUsername}-device-b`, urlIncludes: `/tasks/${taskId}` },
      ],
    });
  } finally {
    await cleanupPersistentStudyActors(
      ...([deviceA, deviceB].filter(Boolean) as PersistentStudyActorSession[]),
    );
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});

test("pass 4 preserves queued reviewer work across real session expiry and re-login", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    mrn: "DEEP-P4-STALE-AUTH-001",
    procedureName: "Deep chaos pass 4 real stale auth queue",
    role: "B",
  });
  const reviewerUsername = cohort.reviewer.username;
  let device: PersistentStudyActorSession | null = null;

  try {
    await closeStudyActors(cohort.reviewer);
    device = await createPersistentStudyActor(browser, reviewerUsername, {
      deviceLabel: "stale-auth-device",
    });
    watchPageDiagnostics(device.page, `${reviewerUsername}-stale-auth-device`);
    const taskId = await startReviewerTask(device.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    await waitForWorkflowTimerActiveSeconds(device.page);
    await ensurePlanDrawerExpanded(device.page);

    const draftText = `Draft preserved across real session expiry for ${cohort.caseId}`;
    await expireCurrentAuthSession(device.page);
    await device.page.getByTestId("task-plan-textarea").fill(draftText);
    await expect
      .poll(() => countDurableWorkflowSyncBatches(device!.page, { taskId }), {
        timeout: 15_000,
      })
      .toBeGreaterThan(0);

    const profile = device.persistentProfile;
    await device.context.close();
    device = await createPersistentStudyActor(browser, reviewerUsername, {
      deviceLabel: "stale-auth-device-relogin",
      userDataDir: profile.userDataDir,
    });
    watchPageDiagnostics(device.page, `${reviewerUsername}-stale-auth-device-relogin`);
    await device.page.goto(`/tasks/${taskId}?view=plan`, { waitUntil: "domcontentloaded" });
    await ensurePlanDrawerExpanded(device.page);
    const editSessionNotice = device.page.getByTestId("workflow-edit-session-lock-notice");
    if (await editSessionNotice.isVisible().catch(() => false)) {
      await expect(editSessionNotice).toContainText(/another local session|read-only/i);
      await editSessionNotice.getByRole("button", { name: "Take over editing" }).click();
      await expect(editSessionNotice).toHaveCount(0, { timeout: 10_000 });
      await ensurePlanDrawerExpanded(device.page);
    }
    await expect(device.page.getByTestId("task-plan-textarea")).toHaveValue(draftText);
    await syncLocalDraftKeepingLocalCopy(device.page);
    await expectServerSynced(device.page, 20_000);
    await expect
      .poll(() => countDurableWorkflowSyncBatches(device!.page, { taskId }), {
        timeout: 20_000,
      })
      .toBe(0);

    await completeOpenReviewerTaskResolvingConflict(device.page, taskId, {
      caseId: cohort.caseId,
      role: "B",
    });
    await expectLockedTaskServerState(cohort.admin.page, taskId, { expectRecordedTiming: true });
    expectNoUnexpectedDiagnostics({
      expectedUnauthorizedDiagnostics: [
        { label: `${reviewerUsername}-stale-auth-device`, urlIncludes: `/api/tasks/${taskId}` },
        { label: `${reviewerUsername}-stale-auth-device`, urlIncludes: `/tasks/${taskId}` },
      ],
    });
  } finally {
    if (device) {
      await cleanupPersistentStudyActors(device);
    }
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});

test("pass 4 preserves large reviewer payloads through reload, submit, and export", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    assignments: { B: "rater-b" },
    mrn: "DEEP-P4-LARGE-PAYLOAD-001",
    procedureName: "Deep chaos pass 4 large payload",
    role: "B",
    subsetSelected: false,
  });

  try {
    const taskId = await startReviewerTask(cohort.reviewer.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    await waitForWorkflowTimerActiveSeconds(cohort.reviewer.page);
    await ensurePlanDrawerExpanded(cohort.reviewer.page);
    const payload = buildLargePayloadText({
      label: `reviewer-plan-${cohort.caseId}`,
      metadata: { caseId: cohort.caseId, taskId },
      targetBytes: 128 * 1024,
    });
    await cohort.reviewer.page.getByTestId("task-plan-textarea").fill(payload.text);
    await syncLocalDraftKeepingLocalCopy(cohort.reviewer.page);
    await cohort.reviewer.page.reload({ waitUntil: "domcontentloaded" });
    await ensurePlanDrawerExpanded(cohort.reviewer.page);
    await expect
      .poll(
        async () =>
          cohort.reviewer.page.getByTestId("task-plan-textarea").evaluate((node, sentinel) => {
            if (!(node instanceof HTMLTextAreaElement)) {
              return false;
            }
            return (
              node.value.includes(`[[study-app-large-payload:start:${sentinel}]]`) &&
              node.value.includes(`[[study-app-large-payload:end:${sentinel}]]`)
            );
          }, payload.sentinel),
        { timeout: 20_000 },
      )
      .toBe(true);

    await submitTaskPlanResolvingRecoverableBlockers(cohort.reviewer.page, taskId);
    await completeReviewerQuestionnaireIfStillOpen(cohort.reviewer.page, taskId, {
      caseId: cohort.caseId,
    });
    const lockedContext = await expectLockedTaskServerState(cohort.admin.page, taskId, {
      expectRecordedTiming: true,
    });
    expect(lockedContext.latest_final?.plan_text).toContain(
      `[[study-app-large-payload:start:${payload.sentinel}]]`,
    );
    expect(lockedContext.latest_final?.plan_text).toContain(
      `[[study-app-large-payload:end:${payload.sentinel}]]`,
    );
    expect(lockedContext.latest_final?.plan_text.length).toBe(payload.charLength);
    const { archive } = await assertManualJsonExportContainsTask(cohort.admin.page, {
      caseId: cohort.caseId,
      role: "B",
      taskId,
    });
    const exportedFinal = archive.task_finals?.find((row) => row.task_id === taskId);
    expect(exportedFinal?.plan_text).toContain(
      `[[study-app-large-payload:start:${payload.sentinel}]]`,
    );
    expect(exportedFinal?.plan_text).toContain(
      `[[study-app-large-payload:end:${payload.sentinel}]]`,
    );
    expect(String(exportedFinal?.plan_text ?? "").length).toBe(payload.charLength);
    expectNoUnexpectedDiagnostics();
  } finally {
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});

test("pass 4 restores server draft after local workflow storage is cleared", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    assignments: { B: "rater-b" },
    mrn: "DEEP-P4-STORAGE-LOSS-001",
    procedureName: "Deep chaos pass 4 storage loss recovery",
    role: "B",
    subsetSelected: false,
  });

  try {
    const taskId = await startReviewerTask(cohort.reviewer.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    await waitForWorkflowTimerActiveSeconds(cohort.reviewer.page);
    await ensurePlanDrawerExpanded(cohort.reviewer.page);
    const serverDraft = `Server-synced draft before storage loss for ${cohort.caseId}`;
    await cohort.reviewer.page.getByTestId("task-plan-textarea").fill(serverDraft);
    await syncLocalDraftKeepingLocalCopy(cohort.reviewer.page);

    const clearResult = await clearStudyAppStorage(cohort.reviewer.page, {
      indexedDB: true,
      localStorage: true,
      sessionStorage: true,
    });
    expect(clearResult.cookies).toEqual([]);
    expect(clearResult.localStorage.length + clearResult.sessionStorage.length).toBeGreaterThan(0);
    expect(clearResult.indexedDB.errors, "IndexedDB storage clear should not error").toEqual([]);
    expect(clearResult.indexedDB.blocked, "IndexedDB storage clear should not be blocked").toEqual([]);
    expect(clearResult.indexedDB.deleted.sort()).toEqual(clearResult.indexedDB.requested.sort());
    await cohort.reviewer.page.reload({ waitUntil: "domcontentloaded" });
    await ensurePlanDrawerExpanded(cohort.reviewer.page);
    const editBlocker = cohort.reviewer.page.getByRole("dialog", {
      name: "Workflow Action Blocked",
    });
    if (await editBlocker.isVisible({ timeout: 5_000 }).catch(() => false)) {
      const requestEditing = editBlocker.getByRole("button", { name: "Request editing here" });
      if (await requestEditing.isVisible().catch(() => false)) {
        await requestEditing.click();
      } else {
        await editBlocker.getByRole("button", { name: /Close|OK/ }).click();
      }
      await expect(editBlocker).toHaveCount(0, { timeout: 10_000 });
    }
    const editSessionNotice = cohort.reviewer.page.getByTestId("workflow-edit-session-lock-notice");
    if (await editSessionNotice.isVisible().catch(() => false)) {
      await expect(editSessionNotice).toContainText(/another .*session|read-only/i);
      await editSessionNotice.getByRole("button", { name: "Take over editing" }).click();
      await expect(editSessionNotice).toHaveCount(0, { timeout: 10_000 });
    }
    await ensurePlanDrawerExpanded(cohort.reviewer.page);
    await expect(
      cohort.reviewer.page.getByRole("dialog", { name: "Local Sync Needs Attention" }),
    ).toHaveCount(0);
    await expect(cohort.reviewer.page.getByTestId("task-plan-textarea")).toHaveValue(serverDraft);
    const identity = await getClientIdentitySnapshot(cohort.reviewer.page);
    expect(identity.clientDeviceId).toEqual(expect.any(String));
    expect(identity.clientSessionId).toEqual(expect.any(String));

    await submitTaskPlanResolvingRecoverableBlockers(cohort.reviewer.page, taskId);
    await completeReviewerQuestionnaireIfStillOpen(cohort.reviewer.page, taskId, {
      caseId: cohort.caseId,
    });
    await expectLockedTaskServerState(cohort.admin.page, taskId, { expectRecordedTiming: true });
    expectNoUnexpectedDiagnostics();
  } finally {
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});

test("pass 4 creates pg_dump primary artifacts and mirrors when configured", async ({ browser }) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    assignments: { B: "rater-b" },
    mrn: "DEEP-P4-PGDUMP-001",
    procedureName: "Deep chaos pass 4 pg_dump backup",
    role: "B",
    subsetSelected: false,
  });

  try {
    const taskId = await completeReviewerTaskWithTiming(cohort.reviewer, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    await expectLockedTaskServerState(cohort.admin.page, taskId, { expectRecordedTiming: true });
    await assertManualPgDumpBackupRuns(cohort.admin.page);
    expectNoUnexpectedDiagnostics();
  } finally {
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});

test("pass 4 surfaces malformed durable sync records without blocking valid completion", async ({
  browser,
}) => {
  const cohort = await createDispatchedCaseWithReviewer(browser, {
    mrn: "DEEP-P4-MALFORMED-IDB-001",
    procedureName: "Deep chaos pass 4 malformed IndexedDB record",
    role: "B",
  });

  try {
    const taskId = await startReviewerTask(cohort.reviewer.page, {
      blockLabel: cohort.activeBlock.display_label,
      caseId: cohort.caseId,
      role: "B",
    });
    await waitForWorkflowTimerActiveSeconds(cohort.reviewer.page);
    await ensurePlanDrawerExpanded(cohort.reviewer.page);
    const malformed = await injectMalformedDurableWorkflowSyncBatchRecord(
      cohort.reviewer.page,
      {
        overrides: {
          taskId: 123,
        },
      },
    );
    expect(malformed.reasons).toContain("taskId is not a string");
    await expect
      .poll(() => countMalformedDurableWorkflowSyncRecords(cohort.reviewer.page), {
        timeout: 10_000,
      })
      .toBeGreaterThan(0);
    const summary = await getDurableWorkflowSyncRecordSummary(cohort.reviewer.page);
    expect(summary.malformedRecordCount).toBeGreaterThan(0);

    await completeOpenReviewerTaskResolvingConflict(cohort.reviewer.page, taskId, {
      caseId: cohort.caseId,
      role: "B",
    });
    await expectLockedTaskServerState(cohort.admin.page, taskId, { expectRecordedTiming: true });
    expectNoUnexpectedDiagnostics();
  } finally {
    await closeStudyActors(cohort.admin, cohort.raterA, cohort.reviewer);
  }
});
