import { expect, type Page, type Response } from "@playwright/test";

import {
  attestEligibilityReview,
  buildChatEhrRaw,
  confirmPlanLock,
  completeUtilityQuestionnaire,
  ensureDashboardAfterWorkflowSubmit,
  ensurePlanDrawerExpanded,
  fillVisibleTextareas,
  leaveUnsavedChangesIfPresent,
  prepareManualChartReviewSubmit,
  resolveDraftConflictIfVisible,
} from "./testUtils";
import { localSyncAttentionHasOnlyDraftIssues } from "./localSyncAttention";

export type StudyRoleCode = "B" | "C" | "D";

export const INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE =
  "Submitting your Manual Chart Review & Plan is final and you will no longer be able to edit the Manual Chart Review or Anesthetic Plan before ChatEHR Chart Review.";

export const UPDATED_PLAN_LOCK_CONFIRMATION_MESSAGE =
  "Submitting your Updated Anesthetic Plan is final and you will no longer be able to edit this workflow step and prior steps.";

export const TASK_PLAN_LOCK_CONFIRMATION_MESSAGE =
  "Submitting your Anesthetic Plan is final and you will no longer be able to edit the Anesthetic Plan.";

function currentTaskId(page: Page) {
  const taskId = page.url().match(/\/tasks\/([0-9A-F]{8})/)?.[1];
  if (!taskId) {
    throw new Error("Unable to extract the task ID from the current workflow URL.");
  }
  return taskId;
}

async function resolveRecoverableDraftConflictAndWaitForSync(page: Page, timeout = 20_000) {
  let resolved = await resolveDraftConflictIfVisible(page, {
    resolution: "recoverable",
    timeout: 250,
  });
  const deadline = Date.now() + timeout;
  while (resolved && Date.now() < deadline) {
    const badge = page.getByTestId("sync-status-badge");
    const label = (await badge.textContent())?.trim() ?? "";
    if (label === "Server Synced") {
      return true;
    }
    if (/Conflict: local and server drafts differ/.test(label)) {
      if (await badge.evaluate((node) => node instanceof HTMLButtonElement).catch(() => false)) {
        await badge.click({ timeout: 1_000 }).catch(() => undefined);
      }
      resolved = await resolveDraftConflictIfVisible(page, {
        resolution: "recoverable",
        timeout: 2_000,
      });
      continue;
    }
    await page.waitForTimeout(250);
    resolved =
      (await resolveDraftConflictIfVisible(page, {
        resolution: "recoverable",
        timeout: 250,
      })) || resolved;
  }
  if (resolved) {
    await expect(page.getByTestId("sync-status-badge")).toHaveText("Server Synced", { timeout: 1 });
  }
  return resolved;
}

async function closeExpiredWorkflowConfirmationIfVisible(page: Page) {
  const dialog = page.getByRole("dialog", { name: "Workflow Action Blocked" });
  const visible = await dialog
    .waitFor({ state: "visible", timeout: 250 })
    .then(() => true)
    .catch(() => false);
  if (!visible) {
    return false;
  }
  const expired = await dialog
    .getByText("Confirmation expired")
    .isVisible()
    .catch(() => false);
  if (!expired) {
    return false;
  }
  await dialog.getByRole("button", { name: "Close" }).click();
  await expect(dialog).toHaveCount(0);
  return true;
}

async function waitForChatEhrStep(page: Page, timeout = 10_000) {
  return page
    .getByTestId("open-chat-ehr-modal")
    .waitFor({ state: "visible", timeout })
    .then(() => true)
    .catch(() => false);
}

function isWorkflowCommandResponse(response: Response) {
  const url = response.url();
  return (
    response.request().method() === "POST" &&
    url.includes("/api/tasks/") &&
    url.includes("/workflow-command") &&
    response.status() === 200
  );
}

async function fillReviewerPlanAndWaitForDraft(
  page: Page,
  taskId: string,
  planText: string,
) {
  const planTextarea = page.getByTestId("task-plan-textarea");
  const draftResponse = page
    .waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        response.url().includes(`/api/tasks/${taskId}/draft`) &&
        response.status() === 200,
      { timeout: 5_000 },
    )
    .catch(() => null);
  await planTextarea.fill(planText);
  await expect(planTextarea).toHaveValue(planText);
  await draftResponse;
}

async function recoverEditSessionIfBlocked(page: Page) {
  const lockNotice = page.getByTestId("workflow-edit-session-lock-notice");
  const visible = await lockNotice
    .waitFor({ state: "visible", timeout: 500 })
    .then(() => true)
    .catch(() => false);
  if (!visible) {
    return false;
  }
  const takeOverEditing = lockNotice.getByRole("button", {
    name: /^(Take over editing|Request editing here)$/,
  });
  if (!(await takeOverEditing.isVisible().catch(() => false))) {
    return false;
  }
  await takeOverEditing.click();
  await expect(lockNotice).toHaveCount(0, { timeout: 20_000 });
  return true;
}

async function acceptServerDraftAndRestorePlanIfConflictVisible(
  page: Page,
  taskId: string,
  planText: string,
  timeout = 1_000,
) {
  const accepted = await resolveDraftConflictIfVisible(page, {
    resolution: "use-server",
    timeout,
  });
  if (!accepted) {
    return false;
  }
  await fillReviewerPlanAndWaitForDraft(page, taskId, planText);
  return true;
}

async function clearDraftOnlyLocalCopyAndRestorePlanIfAllowed(
  page: Page,
  dialog: ReturnType<Page["getByRole"]>,
  taskId: string,
  planText: string,
  allowClearLocalCopy: boolean,
) {
  return clearDraftOnlyLocalCopyAndRestoreIfAllowed(page, dialog, allowClearLocalCopy, () =>
    fillReviewerPlanAndWaitForDraft(page, taskId, planText),
  );
}

async function clearDraftOnlyLocalCopyAndRestoreIfAllowed(
  page: Page,
  dialog: ReturnType<Page["getByRole"]>,
  allowClearLocalCopy: boolean,
  restore: () => Promise<void>,
) {
  // Only clear explicitly opt-in draft-only issues: this helper restores plan text,
  // or questionnaire content, not timer/local-storage work.
  if (!allowClearLocalCopy || !(await localSyncAttentionHasOnlyDraftIssues(dialog))) {
    return false;
  }

  const clearLocalCopy = dialog
    .getByRole("button", {
      name: /Clear local copy|Use server version/,
    })
    .first();
  if (!(await clearLocalCopy.isVisible().catch(() => false))) {
    return false;
  }

  const confirmDialog = page
    .waitForEvent("dialog", { timeout: 1_000 })
    .then((confirmation) => confirmation.accept())
    .catch(() => undefined);
  await clearLocalCopy.click();
  await confirmDialog;
  await expect(dialog).toHaveCount(0, { timeout: 10_000 });
  await recoverEditSessionIfBlocked(page);
  await restore();
  return true;
}

async function resolveLocalSyncAttentionAndRestorePlanIfVisible(
  page: Page,
  taskId: string,
  planText: string,
  timeout = 1_000,
  options: { preferClearLocalCopy?: boolean } = {},
) {
  const dialog = page.getByRole("dialog", { name: "Local Sync Needs Attention" });
  let visible = await dialog
    .waitFor({ state: "visible", timeout })
    .then(() => true)
    .catch(() => false);
  if (!visible) {
    await page.getByTestId("sync-status-badge").click({ timeout: 1_000 }).catch(() => undefined);
    visible = await dialog
      .waitFor({ state: "visible", timeout })
      .then(() => true)
      .catch(() => false);
  }
  if (!visible) {
    return false;
  }

  if (
    await clearDraftOnlyLocalCopyAndRestorePlanIfAllowed(
      page,
      dialog,
      taskId,
      planText,
      options.preferClearLocalCopy === true,
    )
  ) {
    return true;
  }

  const retrySync = dialog.getByRole("button", {
    name: /Try again|Refresh and retry sync|Retry sync/,
  });
  if (await retrySync.isVisible().catch(() => false)) {
    await retrySync.click();
    await expect(dialog).toHaveCount(0, { timeout: 10_000 }).catch(() => undefined);
    await page.waitForTimeout(1_000);
  }
  if (!(await dialog.isVisible().catch(() => false))) {
    return true;
  }

  return clearDraftOnlyLocalCopyAndRestorePlanIfAllowed(
    page,
    dialog,
    taskId,
    planText,
    options.preferClearLocalCopy === true,
  );
}

async function resolveLocalSyncAttentionAndRestoreUtilityIfVisible(
  page: Page,
  restore: () => Promise<void>,
  timeout = 1_000,
  options: { preferClearLocalCopy?: boolean } = {},
) {
  const dialog = page.getByRole("dialog", { name: "Local Sync Needs Attention" });
  let visible = await dialog
    .waitFor({ state: "visible", timeout })
    .then(() => true)
    .catch(() => false);
  if (!visible) {
    await page.getByTestId("sync-status-badge").click({ timeout: 1_000 }).catch(() => undefined);
    visible = await dialog
      .waitFor({ state: "visible", timeout })
      .then(() => true)
      .catch(() => false);
  }
  if (!visible) {
    return false;
  }

  if (
    await clearDraftOnlyLocalCopyAndRestoreIfAllowed(
      page,
      dialog,
      options.preferClearLocalCopy === true,
      restore,
    )
  ) {
    return true;
  }

  const retrySync = dialog.getByRole("button", {
    name: /Try again|Refresh and retry sync|Retry sync/,
  });
  if (await retrySync.isVisible().catch(() => false)) {
    await retrySync.click();
    await expect(dialog).toHaveCount(0, { timeout: 10_000 }).catch(() => undefined);
    await page.waitForTimeout(1_000);
    return true;
  }

  return clearDraftOnlyLocalCopyAndRestoreIfAllowed(
    page,
    dialog,
    options.preferClearLocalCopy === true,
    restore,
  );
}

async function waitForReviewerPlanSubmitReady(page: Page, taskId: string, planText: string) {
  const submitButton = page.getByTestId("task-plan-complete");
  const deadline = Date.now() + 20_000;
  while (Date.now() < deadline) {
    if (await acceptServerDraftAndRestorePlanIfConflictVisible(page, taskId, planText, 250)) {
      continue;
    }
    if (await resolveLocalSyncAttentionAndRestorePlanIfVisible(page, taskId, planText, 250)) {
      continue;
    }
    if (await submitButton.isEnabled().catch(() => false)) {
      return;
    }
    await page.waitForTimeout(250);
  }
  await expect(submitButton).toBeEnabled({ timeout: 1 });
}

async function syncReviewerDraftKeepingLocalCopy(page: Page, taskId: string, planText: string) {
  const syncBadge = page.getByTestId("sync-status-badge");
  const submitButton = page.getByTestId("task-plan-complete");
  for (let attempt = 0; attempt < 12; attempt += 1) {
    await recoverEditSessionIfBlocked(page);
    if (await acceptServerDraftAndRestorePlanIfConflictVisible(page, taskId, planText, 250)) {
      await page.waitForTimeout(250);
      continue;
    }
    if (
      await resolveLocalSyncAttentionAndRestorePlanIfVisible(page, taskId, planText, 250, {
        preferClearLocalCopy: attempt >= 4,
      })
    ) {
      await page.waitForTimeout(250);
      continue;
    }

    const label = (await syncBadge.textContent({ timeout: 1_000 }).catch(() => null))?.trim();
    if (label === "Server Synced") {
      return;
    }
    if (await submitButton.isEnabled().catch(() => false)) {
      return;
    }

    const canRetryFromBadge = await syncBadge
      .evaluate((node) => node instanceof HTMLButtonElement)
      .catch(() => false);
    if (canRetryFromBadge) {
      await syncBadge.click({ timeout: 1_000 }).catch(() => undefined);
    }
    await page.waitForTimeout(500);
  }

  await acceptServerDraftAndRestorePlanIfConflictVisible(page, taskId, planText, 250);
  await resolveLocalSyncAttentionAndRestorePlanIfVisible(page, taskId, planText, 250, {
    preferClearLocalCopy: true,
  });
  await expect(submitButton).toBeEnabled({ timeout: 20_000 });
}

async function waitForReviewerUtilitySubmitReady(
  page: Page,
  taskId: string,
  caseId: string,
) {
  const submitButton = page.getByTestId("submit-utility-questionnaire");
  const restore = () => completeUtilityQuestionnaire(page, caseId);
  const deadline = Date.now() + 20_000;
  while (Date.now() < deadline) {
    if (await recoverEditSessionIfBlocked(page)) {
      await restore();
      continue;
    }
    if (
      await resolveDraftConflictIfVisible(page, {
        resolution: "recoverable",
        timeout: 250,
      })
    ) {
      await restore();
      continue;
    }
    if (
      await resolveLocalSyncAttentionAndRestoreUtilityIfVisible(page, restore, 250, {
        preferClearLocalCopy: Date.now() > deadline - 8_000,
      })
    ) {
      continue;
    }
    if (await submitButton.isEnabled().catch(() => false)) {
      return;
    }
    await page.waitForTimeout(250);
  }
  await expect(
    submitButton,
    `Reviewer utility questionnaire submit for task ${taskId} should be available`,
  ).toBeEnabled({ timeout: 1 });
}

async function submitReviewerPlanWithConflictResolution(
  page: Page,
  taskId: string,
  planText: string,
) {
  const dashboardHeading = page.getByRole("heading", { name: "Task Dashboard", exact: true });
  const workflowCommandResponse = () =>
    page
      .waitForResponse(
        (response) =>
          response.request().method() === "POST" &&
          response.url().includes(`/api/tasks/${taskId}/workflow-command`) &&
          response.status() === 200,
        { timeout: 20_000 },
      )
      .catch(() => null);
  for (let attempt = 0; attempt < 4; attempt += 1) {
    if (await dashboardHeading.isVisible().catch(() => false)) {
      return;
    }
    if (await acceptServerDraftAndRestorePlanIfConflictVisible(page, taskId, planText)) {
      continue;
    }
    await syncReviewerDraftKeepingLocalCopy(page, taskId, planText);
    await waitForReviewerPlanSubmitReady(page, taskId, planText);
    const submitDialog = page.getByRole("dialog", { name: "Submit Anesthetic Plan" });
    if (
      await submitDialog
        .waitFor({ state: "visible", timeout: 250 })
        .then(() => true)
        .catch(() => false)
    ) {
      const responsePromise = workflowCommandResponse();
      await confirmPlanLock(page, TASK_PLAN_LOCK_CONFIRMATION_MESSAGE);
      const response = await responsePromise;
      if (response || (await dashboardHeading.isVisible().catch(() => false))) {
        return;
      }
      continue;
    }

    const responsePromise = workflowCommandResponse();
    try {
      await page.getByTestId("task-plan-complete").click({ timeout: 5_000 });
    } catch (error) {
      if (
        await resolveLocalSyncAttentionAndRestorePlanIfVisible(page, taskId, planText, 250, {
          preferClearLocalCopy: true,
        })
      ) {
        continue;
      }
      if (await acceptServerDraftAndRestorePlanIfConflictVisible(page, taskId, planText, 250)) {
        continue;
      }
      if (await closeExpiredWorkflowConfirmationIfVisible(page)) {
        continue;
      }
      const modalBlockedClick = await submitDialog
        .waitFor({ state: "visible", timeout: 250 })
        .then(() => true)
        .catch(() => false);
      if (!modalBlockedClick) {
        throw error;
      }
      await confirmPlanLock(page, TASK_PLAN_LOCK_CONFIRMATION_MESSAGE);
      const response = await responsePromise;
      if (response || (await dashboardHeading.isVisible().catch(() => false))) {
        return;
      }
      continue;
    }
    if (
      await resolveLocalSyncAttentionAndRestorePlanIfVisible(page, taskId, planText, 250, {
        preferClearLocalCopy: true,
      })
    ) {
      continue;
    }
    if (await acceptServerDraftAndRestorePlanIfConflictVisible(page, taskId, planText)) {
      continue;
    }

    const submitDialogVisible = await submitDialog
      .waitFor({ state: "visible", timeout: 5_000 })
      .then(() => true)
      .catch(() => false);
    if (submitDialogVisible) {
      await confirmPlanLock(page, TASK_PLAN_LOCK_CONFIRMATION_MESSAGE);
      const response = await responsePromise;
      if (response) {
        return;
      }
      if (await dashboardHeading.isVisible().catch(() => false)) {
        return;
      }
      continue;
    }

    const response = await responsePromise;
    if (response) {
      return;
    }
    if (await dashboardHeading.isVisible().catch(() => false)) {
      return;
    }
  }
  throw new Error(`Reviewer plan submit for task ${taskId} did not complete.`);
}

export async function completeOpenAnesAInitialPlanStep(page: Page, caseId: string) {
  await fillVisibleTextareas(page, `Manual ${caseId}`);
  await ensurePlanDrawerExpanded(page, { textareaTestId: "initial-plan-textarea" });
  await page
    .getByTestId("initial-plan-textarea")
    .fill(`Initial anesthetic plan for ${caseId}`);
  for (let attempt = 0; attempt < 6; attempt += 1) {
    if (await closeExpiredWorkflowConfirmationIfVisible(page)) {
      continue;
    }
    await resolveRecoverableDraftConflictAndWaitForSync(page);
    const workflowCommandResponse = page
      .waitForResponse(isWorkflowCommandResponse, { timeout: 20_000 })
      .catch(() => null);
    const submitButton = await prepareManualChartReviewSubmit(page);
    if (!(await submitButton.isEnabled())) {
      if (await resolveRecoverableDraftConflictAndWaitForSync(page)) {
        continue;
      }
      await expect(submitButton).toBeEnabled({ timeout: 5_000 });
    }
    try {
      await submitButton.click({ timeout: 5_000 });
    } catch (error) {
      if (await closeExpiredWorkflowConfirmationIfVisible(page)) {
        continue;
      }
      if (await resolveRecoverableDraftConflictAndWaitForSync(page)) {
        continue;
      }
      throw error;
    }
    if (await resolveRecoverableDraftConflictAndWaitForSync(page)) {
      continue;
    }
    if (await closeExpiredWorkflowConfirmationIfVisible(page)) {
      continue;
    }
    const submitDialog = page.getByRole("dialog", { name: "Submit Anesthetic Plan" });
    const submitDialogVisible = await submitDialog
      .waitFor({ state: "visible", timeout: 5_000 })
      .then(() => true)
      .catch(() => false);
    if (!submitDialogVisible) {
      continue;
    }
    await confirmPlanLock(page, INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE);
    await workflowCommandResponse;
    if (await closeExpiredWorkflowConfirmationIfVisible(page)) {
      continue;
    }
    if (await resolveRecoverableDraftConflictAndWaitForSync(page, 5_000)) {
      continue;
    }
    if (await waitForChatEhrStep(page)) {
      return;
    }
  }
  throw new Error(`Anes-A initial plan submit for case ${caseId} did not complete.`);
}

export async function completeOpenAnesAChatEhrStep(page: Page, caseId: string) {
  await page.getByTestId("open-chat-ehr-modal").click();
  await page.getByTestId("chat-ehr-raw-text").fill(buildChatEhrRaw(`ChatEHR ${caseId}`));
  await page.getByRole("button", { name: "Auto-parse ChatEHR" }).click();
  await page.getByTestId("chat-ehr-lookback-3_months").check();
  await Promise.all([
    page.waitForResponse(
      isWorkflowCommandResponse,
    ),
    page.getByTestId("chat-ehr-chart-review-complete").click(),
  ]);
}

export async function completeOpenAnesAUpdatedPlanStep(page: Page, caseId: string) {
  await ensurePlanDrawerExpanded(page, { textareaTestId: "updated-plan-textarea" });
  await page
    .getByTestId("updated-plan-textarea")
    .fill(`Updated anesthetic plan for ${caseId}`);
  await Promise.all([
    page.waitForResponse(
      isWorkflowCommandResponse,
    ),
    (async () => {
      await page.getByTestId("updated-plan-complete").click();
      await confirmPlanLock(page, UPDATED_PLAN_LOCK_CONFIRMATION_MESSAGE);
    })(),
  ]);
  await expect(page.getByTestId("submit-anes-a-questionnaire")).toBeVisible({ timeout: 20_000 });
}

export async function completeOpenAnesAUtilityQuestionnaire(
  page: Page,
  caseId: string,
  taskId: string,
) {
  const questionnaireSubmit = page.getByTestId("submit-anes-a-questionnaire");
  await expect(questionnaireSubmit).toBeVisible({ timeout: 20_000 });
  await submitTerminalWorkflowCommandWithConflictRecovery(
    page,
    taskId,
    () => questionnaireSubmit.click(),
    "Anes-A utility questionnaire submit",
    () => completeUtilityQuestionnaire(page, caseId),
  );
}

async function submitTerminalWorkflowCommandWithConflictRecovery(
  page: Page,
  taskId: string,
  submit: () => Promise<void>,
  description: string,
  beforeAttempt?: () => Promise<void>,
) {
  for (let attempt = 0; attempt < 6; attempt += 1) {
    await resolveRecoverableDraftConflictAndWaitForSync(page);
    if (beforeAttempt) {
      await beforeAttempt();
    }
    const commandResponse = page
      .waitForResponse(
        (response) =>
          response.request().method() === "POST" &&
          response.url().includes(`/api/tasks/${taskId}/workflow-command`) &&
          response.status() === 200,
        { timeout: 20_000 },
      )
      .then(() => "submitted" as const)
      .catch(() => undefined);
    const draftConflict = page
      .getByRole("dialog", { name: "Resolve draft conflict" })
      .waitFor({ state: "visible", timeout: 20_000 })
      .then(() => "draft-conflict" as const)
      .catch(() => undefined);
    // A losing Promise.race waiter must not navigate during the next workflow.
    const dashboardReady = page
      .getByRole("heading", { name: "Task Dashboard", exact: true })
      .waitFor({ state: "visible", timeout: 20_000 })
      .then(() => "dashboard" as const)
      .catch(() => undefined);

    try {
      await submit();
    } catch (error) {
      if (await resolveRecoverableDraftConflictAndWaitForSync(page)) {
        continue;
      }
      throw error;
    }
    const result = await Promise.race([commandResponse, draftConflict, dashboardReady]);
    if (result === "draft-conflict") {
      await resolveRecoverableDraftConflictAndWaitForSync(page);
      continue;
    }
    if (result === "submitted" || result === "dashboard") {
      await ensureDashboardAfterWorkflowSubmit(page);
      return;
    }
  }
  throw new Error(`${description} for task ${taskId} did not complete.`);
}

export async function prepareOpenReviewerTask(
  page: Page,
  args: {
    caseId: string;
    role: StudyRoleCode;
    expectEditablePlan?: boolean;
  },
) {
  await expect(page).toHaveURL(/\/tasks\//);
  const eligibilityDialog = page.getByRole("dialog", { name: "Eligibility Review Required" });
  const eligibilityVisible = await eligibilityDialog
    .waitFor({ state: "visible", timeout: 2_000 })
    .then(() => true)
    .catch(() => false);
  if (eligibilityVisible) {
    await attestEligibilityReview(page);
  }
  if (args.expectEditablePlan) {
    await ensurePlanDrawerExpanded(page);
    const planTextarea = page.getByTestId("task-plan-textarea");
    const planTextareaVisible = await planTextarea
      .waitFor({ state: "visible", timeout: 10_000 })
      .then(() => true)
      .catch(() => false);
    if (!planTextareaVisible) {
      const takeOverEditing = page.getByRole("button", {
        name: /^(Take over editing|Request editing here)$/,
      });
      if (await takeOverEditing.isVisible().catch(() => false)) {
        await takeOverEditing.click();
      }
      await expect(planTextarea).toBeVisible({ timeout: 20_000 });
    }
  }
  return currentTaskId(page);
}

export async function completeReviewerTaskUi(
  page: Page,
  args: {
    caseId: string;
    role: StudyRoleCode;
  },
) {
  const taskId = currentTaskId(page);
  await ensurePlanDrawerExpanded(page);
  await resolveDraftConflictIfVisible(page, { resolution: "use-server", timeout: 1_000 });
  const planText = `${args.role} anesthetic plan for ${args.caseId}`;
  await fillReviewerPlanAndWaitForDraft(page, taskId, planText);
  await submitReviewerPlanWithConflictResolution(page, taskId, planText);
  await leaveUnsavedChangesIfPresent(page);

  if (args.role === "D") {
    await expect(page.getByRole("heading", { name: "Efficiency Questionnaire" })).toBeVisible();
    await leaveUnsavedChangesIfPresent(page);
    await resolveDraftConflictIfVisible(page, { resolution: "recoverable", timeout: 250 });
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
    await submitTerminalWorkflowCommandWithConflictRecovery(
      page,
      taskId,
      () => page.getByTestId("submit-efficiency-questionnaire").click(),
      "Reviewer efficiency questionnaire submit",
    );
  } else {
    await expect(page.getByRole("heading", { name: "Utility Questionnaire" })).toBeVisible();
    const submitButton = page.getByTestId("submit-utility-questionnaire");
    await submitTerminalWorkflowCommandWithConflictRecovery(
      page,
      taskId,
      () => submitButton.click(),
      "Reviewer utility questionnaire submit",
      async () => {
        await completeUtilityQuestionnaire(page, args.caseId);
        await waitForReviewerUtilitySubmitReady(page, taskId, args.caseId);
      },
    );
  }
}
