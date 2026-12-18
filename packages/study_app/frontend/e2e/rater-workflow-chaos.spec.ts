import { expect, test } from "./fixtures";

import {
  closeStudyActors,
  completeOpenAnesAWorkflow,
  createCaseAndOpenWorkflow,
  createStudyActor,
  finalizeAdminDispatch,
  getActivePhase1Block,
  getAssignedReviewerUsernames,
  getCaseSummary,
  getTaskContext,
  openAdminPreview,
  resetStudySimDatabase,
  setClockToBlockClose,
  startReviewerTask,
  type StudyActorSession,
} from "./studySimUtils";
import { completeReviewerTaskUi } from "./studyWorkflowTransitions";
import {
  confirmPlanLock,
  ensurePlanDrawerExpanded,
  expectPlanLockConfirmation,
  fillVisibleTextareas,
  prepareManualChartReviewSubmit,
} from "./testUtils";
import {
  countQueuedTaskTimerEvents,
  expectDraftConflict,
  expectEditableWorkflowAfterLeaseRecovery,
  expectSameUrlAfter,
  expectServerSynced,
  expectWorkflowActionBlocked,
  getQueuedTaskTimerEvents,
  installApiOutageFault,
  installStatusFault,
  installTaskActivityFault,
  installTaskDraftSaveFault,
  installWorkflowCommandCommitThenAbortFault,
  installWorkflowCommandFault,
  saveTaskDraftBehindOpenPage,
  staleOpenWorkflowEditSessionLock,
  syncLocalDraftKeepingLocalCopy,
  triggerTaskTimerActivity,
  triggerTaskTimerQueueFlush,
  useServerCopyForDraftConflict,
  waitForWorkflowTimerActiveSeconds,
} from "./workflowChaosUtils";

test.describe.configure({ mode: "serial" });
test.setTimeout(180_000);

test.beforeEach(() => {
  resetStudySimDatabase();
});

function currentTimerSnapshot(context: Awaited<ReturnType<typeof getTaskContext>>) {
  const artifact = context.current_work_artifact as
    | (NonNullable<typeof context.current_work_artifact> & {
        raw_elapsed_seconds?: number;
        system_active_seconds?: number;
      })
    | null;
  if (
    !artifact ||
    typeof artifact.raw_elapsed_seconds !== "number" ||
    typeof artifact.system_active_seconds !== "number"
  ) {
    throw new Error("Task context did not include a current timer snapshot.");
  }
  return {
    rawElapsedSeconds: artifact.raw_elapsed_seconds,
    systemActiveSeconds: artifact.system_active_seconds,
  };
}

function currentTaskStep(context: Awaited<ReturnType<typeof getTaskContext>>) {
  const artifact = context.current_work_artifact as
    | (NonNullable<typeof context.current_work_artifact> & { task_step?: string })
    | null;
  return artifact?.task_step;
}

async function confirmPlanLockAndAllowPendingFailure(page: StudyActorSession["page"]) {
  const dialog = await expectPlanLockConfirmation(page);
  await dialog.getByTestId("plan-lock-confirm-yes").click();
}

async function retryMissingTerminalCommandFromBlocker(
  page: StudyActorSession["page"],
  blockedDialog = page.getByRole("dialog", { name: "Workflow Action Blocked" }),
) {
  await blockedDialog.getByRole("button", { name: "Refresh status" }).click();
  const retry = blockedDialog.getByRole("button", { name: "Try again" });
  await expect(retry).toBeVisible({ timeout: 30_000 });
  await retry.click();
}

test("Anes-A initial plan submit 500 preserves local work without server-unreachable copy", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block,
      mrn: "CHAOS-A-COMMAND-001",
      procedureName: "Anes-A workflow command recovery",
    });
    const taskId = (await getCaseSummary(raterA.page, caseId)).anes_a_workflow_task_id;
    if (!taskId) {
      throw new Error(`Case ${caseId} is missing an Anes-A task ID.`);
    }

    const manualText = "Anes-A manual review preserved across command failure";
    const patientInfoText = `${manualText} 1`;
    const planText = "Initial anesthetic plan preserved across command failure";
    await fillVisibleTextareas(raterA.page, manualText);
    await ensurePlanDrawerExpanded(raterA.page, { textareaTestId: "initial-plan-textarea" });
    await raterA.page.getByTestId("initial-plan-textarea").fill(planText);
    await expectServerSynced(raterA.page);

    const beforeSubmit = await getTaskContext(raterA.page, taskId);
    const commandFault = await installStatusFault(
      raterA.page,
      "**/api/tasks/*/workflow-command",
      500,
      { detail: "Injected workflow submit failure." },
      { maxHits: 1, method: "POST" },
    );
    await (await prepareManualChartReviewSubmit(raterA.page)).click();
    await confirmPlanLockAndAllowPendingFailure(raterA.page);
    await expect.poll(() => commandFault.hitCount(), { timeout: 10_000 }).toBe(1);
    const blockedDialog = await expectWorkflowActionBlocked(raterA.page, [
      "Study App has not confirmed local workflow changes on the server",
    ]);
    await expect(blockedDialog).not.toContainText("Study App server unreachable");
    await expect(blockedDialog).not.toContainText("cannot reach the server from this browser");
    await expect
      .poll(async () => {
        const context = await getTaskContext(raterA.page, taskId);
        return {
          finalVersion: context.current_work_artifact?.final_version,
          status: context.task.status,
          step: currentTaskStep(context),
        };
      })
      .toEqual({
        finalVersion: beforeSubmit.current_work_artifact?.final_version,
        status: beforeSubmit.task.status,
        step: currentTaskStep(beforeSubmit),
      });
    await expect(raterA.page.getByTestId("section-editor-textarea-patient_info")).toHaveValue(
      patientInfoText,
    );
    await ensurePlanDrawerExpanded(raterA.page, { textareaTestId: "initial-plan-textarea" });
    await expect(raterA.page.getByTestId("initial-plan-textarea")).toHaveValue(planText);

    await commandFault.stop();
    await Promise.all([
      raterA.page.waitForResponse(
        (response) =>
          response.request().method() === "POST" &&
          response.url().includes(`/api/tasks/${taskId}/workflow-command`) &&
          response.status() === 200,
      ),
      (async () => {
        await retryMissingTerminalCommandFromBlocker(raterA.page, blockedDialog);
        await confirmPlanLock(raterA.page);
      })(),
    ]);
    await expect(raterA.page.getByTestId("open-chat-ehr-modal")).toBeVisible({
      timeout: 20_000,
    });
    await expect
      .poll(async () => currentTaskStep(await getTaskContext(raterA.page, taskId)), {
        timeout: 20_000,
      })
      .toBe("chat_ehr_chart_review");
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("Anes-A initial plan transport abort preserves local work without server-unreachable copy", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block,
      mrn: "CHAOS-A-COMMAND-ABORT-001",
      procedureName: "Anes-A workflow command abort recovery",
    });
    const taskId = (await getCaseSummary(raterA.page, caseId)).anes_a_workflow_task_id;
    if (!taskId) {
      throw new Error(`Case ${caseId} is missing an Anes-A task ID.`);
    }

    const manualText = "Anes-A manual review preserved across aborted command";
    const planText = "Initial anesthetic plan preserved across aborted command";
    await fillVisibleTextareas(raterA.page, manualText);
    await ensurePlanDrawerExpanded(raterA.page, { textareaTestId: "initial-plan-textarea" });
    await raterA.page.getByTestId("initial-plan-textarea").fill(planText);
    await expectServerSynced(raterA.page);

    const beforeSubmit = await getTaskContext(admin.page, taskId);
    const commandFault = await installWorkflowCommandFault(raterA.page, { maxFailures: 1 });
    await (await prepareManualChartReviewSubmit(raterA.page)).click();
    await confirmPlanLockAndAllowPendingFailure(raterA.page);
    await expect.poll(() => commandFault.failureCount(), { timeout: 10_000 }).toBe(1);

    const blockedDialog = raterA.page.getByRole("dialog", {
      name: "Workflow Action Blocked",
    });
    await expect(blockedDialog).toBeVisible({ timeout: 20_000 });
    await expect(blockedDialog).toContainText(
      "Study App has not confirmed local workflow changes on the server",
    );
    await expect(blockedDialog.getByRole("button", { name: "Refresh status" })).toBeVisible();
    await expect(blockedDialog).not.toContainText("Study App server unreachable");
    await expect(blockedDialog).not.toContainText("cannot reach the server from this browser");
    await expect
      .poll(async () => {
        const context = await getTaskContext(admin.page, taskId);
        return {
          finalVersion: context.current_work_artifact?.final_version,
          status: context.task.status,
          step: currentTaskStep(context),
        };
      })
      .toEqual({
        finalVersion: beforeSubmit.current_work_artifact?.final_version,
        status: beforeSubmit.task.status,
        step: currentTaskStep(beforeSubmit),
      });
    await ensurePlanDrawerExpanded(raterA.page, { textareaTestId: "initial-plan-textarea" });
    await expect(raterA.page.getByTestId("initial-plan-textarea")).toHaveValue(planText);

    await commandFault.stop();
    await Promise.all([
      raterA.page.waitForResponse(
        (response) =>
          response.request().method() === "POST" &&
          response.url().includes(`/api/tasks/${taskId}/workflow-command`) &&
          response.status() === 200,
      ),
      (async () => {
        await retryMissingTerminalCommandFromBlocker(raterA.page, blockedDialog);
        await confirmPlanLock(raterA.page);
      })(),
    ]);
    await expect
      .poll(async () => currentTaskStep(await getTaskContext(admin.page, taskId)), {
        timeout: 20_000,
      })
      .toBe("chat_ehr_chart_review");
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("Anes-A initial plan lost response after server commit recovers with Refresh status", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block,
      mrn: "CHAOS-A-COMMAND-LOST-001",
      procedureName: "Anes-A workflow command lost response recovery",
    });
    const taskId = (await getCaseSummary(raterA.page, caseId)).anes_a_workflow_task_id;
    if (!taskId) {
      throw new Error(`Case ${caseId} is missing an Anes-A task ID.`);
    }

    await fillVisibleTextareas(raterA.page, "Anes-A manual review committed before lost response");
    await ensurePlanDrawerExpanded(raterA.page, { textareaTestId: "initial-plan-textarea" });
    await raterA.page
      .getByTestId("initial-plan-textarea")
      .fill("Initial anesthetic plan committed before lost response");
    await expectServerSynced(raterA.page);

    const commandStatusFault = await installApiOutageFault(
      raterA.page,
      [
        {
          label: "workflow-command-status",
          method: "GET",
          pattern: "**/api/tasks/*/workflow-command/*",
        },
      ],
      { abortCode: "failed" },
    );
    const lostResponse = await installWorkflowCommandCommitThenAbortFault(raterA.page, {
      maxFailures: 1,
    });

    await (await prepareManualChartReviewSubmit(raterA.page)).click();
    await confirmPlanLockAndAllowPendingFailure(raterA.page);
    await expect.poll(() => lostResponse.failureCount(), { timeout: 10_000 }).toBe(1);
    await expect
      .poll(async () => currentTaskStep(await getTaskContext(admin.page, taskId)), {
        timeout: 20_000,
      })
      .toBe("chat_ehr_chart_review");

    const blockedDialog = raterA.page.getByRole("dialog", {
      name: "Workflow Action Blocked",
    });
    await expect(blockedDialog).toBeVisible({ timeout: 20_000 });
    await expect(blockedDialog).toContainText(
      "Study App has not confirmed local workflow changes on the server",
    );

    await commandStatusFault.stop();
    await blockedDialog.getByRole("button", { name: "Refresh status" }).click();
    await expect(blockedDialog).toHaveCount(0, { timeout: 20_000 });
    await expect(raterA.page.getByTestId("open-chat-ehr-modal")).toBeVisible({
      timeout: 20_000,
    });
    expect(lostResponse.postCount()).toBe(1);
    await lostResponse.stop();
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("Anes-A draft save failure survives reload and recovers before workflow completion", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block,
      mrn: "CHAOS-A-REPLAY-001",
      procedureName: "Anes-A deterministic draft replay",
    });

    const draftFault = await installTaskDraftSaveFault(raterA.page);
    await raterA.page
      .getByTestId("section-editor-textarea-patient_info")
      .fill("Anes-A local draft held during deterministic route fault");
    await expect(raterA.page.getByTestId("sync-status-badge")).toHaveText(
      /Server unavailable; sync unconfirmed|Saved Locally|Local sync failed|Server unreachable; saved locally|Sync delayed; server unconfirmed|Sync slow; saved locally/,
      { timeout: 10_000 },
    );
    await expect.poll(() => draftFault.failureCount(), { timeout: 10_000 }).toBeGreaterThan(0);

    await expectSameUrlAfter(raterA.page, async () => {
      await raterA.page.reload({ waitUntil: "domcontentloaded" });
    });
    await expect(raterA.page.getByTestId("section-editor-textarea-patient_info")).toHaveValue(
      "Anes-A local draft held during deterministic route fault",
    );

    await draftFault.stop();
    await syncLocalDraftKeepingLocalCopy(raterA.page);
    await expectSameUrlAfter(raterA.page, async () => {
      await raterA.page.reload({ waitUntil: "domcontentloaded" });
    });
    await expectServerSynced(raterA.page);

    await completeOpenAnesAWorkflow(raterA.page, caseId);
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("Anes-A stale same-user edit ownership recovery preserves draft and editability", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block,
      mrn: "CHAOS-A-STALE-LEASE-001",
      procedureName: "Anes-A stale same-user edit ownership recovery",
    });
    const taskId = (await getCaseSummary(raterA.page, caseId)).anes_a_workflow_task_id;
    if (!taskId) {
      throw new Error(`Case ${caseId} is missing an Anes-A task ID.`);
    }

    const patientInfoText = `Stale same-user edit recovery patient info for ${caseId}`;
    const planText = `Stale same-user edit recovery plan for ${caseId}`;
    await raterA.page.getByTestId("section-editor-textarea-patient_info").fill(patientInfoText);
    await ensurePlanDrawerExpanded(raterA.page, { textareaTestId: "initial-plan-textarea" });
    await raterA.page.getByTestId("initial-plan-textarea").fill(planText);
    await syncLocalDraftKeepingLocalCopy(raterA.page);
    await expectServerSynced(raterA.page, 20_000);

    const context = await getTaskContext(raterA.page, taskId);
    const taskWorkArtifactId = context.current_work_artifact?.id;
    if (!taskWorkArtifactId) {
      throw new Error(`Task ${taskId} is missing a current work artifact.`);
    }
    const staleLock = await staleOpenWorkflowEditSessionLock(
      raterA.page,
      taskId,
      taskWorkArtifactId,
    );
    expect(staleLock.tabInstanceId).not.toBe(staleLock.previousTabInstanceId);
    expect(staleLock.heartbeatAt).toBeLessThan(staleLock.previousHeartbeatAt);

    const workflowUrl = raterA.page.url();
    await raterA.page.close();
    raterA.page = await raterA.context.newPage();
    await raterA.page.goto(workflowUrl, { waitUntil: "domcontentloaded" });

    await expectEditableWorkflowAfterLeaseRecovery(
      raterA.page,
      "section-editor-textarea-patient_info",
    );
    await expect(raterA.page.getByTestId("section-editor-textarea-patient_info")).toHaveValue(
      patientInfoText,
    );
    await ensurePlanDrawerExpanded(raterA.page, { textareaTestId: "initial-plan-textarea" });
    await expect(raterA.page.getByTestId("initial-plan-textarea")).toHaveValue(planText);
    await syncLocalDraftKeepingLocalCopy(raterA.page);
    await expectServerSynced(raterA.page, 20_000);

    await completeOpenAnesAWorkflow(raterA.page, caseId);
    await expect
      .poll(async () => (await getTaskContext(admin.page, taskId)).task.status, {
        timeout: 20_000,
      })
      .toBe("task_locked");
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("Anes-A task timer activity queues through reload and drains after recovery", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block,
      mrn: "CHAOS-A-TIMER-001",
      procedureName: "Anes-A durable timer activity replay",
    });
    const caseSummary = await getCaseSummary(raterA.page, caseId);
    if (!caseSummary.anes_a_workflow_task_id) {
      throw new Error(`Case ${caseId} is missing its Anes-A workflow task id.`);
    }
    const taskId = caseSummary.anes_a_workflow_task_id;

    await waitForWorkflowTimerActiveSeconds(raterA.page);
    const activityFault = await installTaskActivityFault(raterA.page);

    await triggerTaskTimerActivity(raterA.page);
    await expect.poll(() => activityFault.failureCount(), { timeout: 10_000 }).toBeGreaterThan(0);
    await expect
      .poll(() => countQueuedTaskTimerEvents(raterA.page, { taskId }), {
        timeout: 10_000,
      })
      .toBeGreaterThan(0);
    const queuedBeforeReload = await getQueuedTaskTimerEvents(raterA.page, { taskId });
    expect(queuedBeforeReload.length).toBeGreaterThan(0);

    await expectSameUrlAfter(raterA.page, async () => {
      await raterA.page.reload({ waitUntil: "domcontentloaded" });
    });
    await expect
      .poll(() => countQueuedTaskTimerEvents(raterA.page, { taskId }), {
        timeout: 10_000,
      })
      .toBeGreaterThan(0);
    const queuedAfterReload = await getQueuedTaskTimerEvents(raterA.page, { taskId });
    const reloadedQueueIds = new Set(queuedAfterReload.map((event) => event.id));
    for (const event of queuedBeforeReload) {
      expect(reloadedQueueIds.has(event.id)).toBe(true);
    }

    await activityFault.stop();
    await triggerTaskTimerQueueFlush(raterA.page);
    await expect
      .poll(() => countQueuedTaskTimerEvents(raterA.page, { taskId }), {
        timeout: 20_000,
      })
      .toBe(0);

    const timerSnapshot = currentTimerSnapshot(await getTaskContext(raterA.page, taskId));
    expect(timerSnapshot.systemActiveSeconds).toBeGreaterThan(0);
    expect(timerSnapshot.systemActiveSeconds).toBeLessThanOrEqual(
      timerSnapshot.rawElapsedSeconds,
    );
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("Anes-A manual timer pause and resume work while offline", async ({ browser }) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block,
      mrn: "CHAOS-A-OFFLINE-TIMER-001",
      procedureName: "Anes-A offline timer controls",
    });
    const caseSummary = await getCaseSummary(raterA.page, caseId);
    if (!caseSummary.anes_a_workflow_task_id) {
      throw new Error(`Case ${caseId} is missing its Anes-A workflow task id.`);
    }
    const taskId = caseSummary.anes_a_workflow_task_id;

    await waitForWorkflowTimerActiveSeconds(raterA.page);
    await expectServerSynced(raterA.page, 20_000);
    await raterA.page.context().setOffline(true);

    await triggerTaskTimerActivity(raterA.page);
    await expect
      .poll(() => countQueuedTaskTimerEvents(raterA.page, { taskId }), {
        timeout: 10_000,
      })
      .toBeGreaterThanOrEqual(1);
    await expect
      .poll(
        async () => {
          const events = await getQueuedTaskTimerEvents(raterA.page, { taskId });
          return events.some((event) => event.payload.event_type === "TASK_PAUSED");
        },
        { timeout: 10_000 },
      )
      .toBe(true);
    await expect(
      raterA.page.locator(".timer-panel .timer-icon-button:visible").first(),
    ).toHaveAttribute("aria-label", "Resume active timer");

    await triggerTaskTimerActivity(raterA.page);
    await expect
      .poll(() => countQueuedTaskTimerEvents(raterA.page, { taskId }), {
        timeout: 10_000,
      })
      .toBeGreaterThanOrEqual(2);
    await expect
      .poll(
        async () => {
          const eventTypes = (await getQueuedTaskTimerEvents(raterA.page, { taskId })).map(
            (event) => event.payload.event_type,
          );
          return eventTypes.includes("TASK_PAUSED") && eventTypes.includes("TASK_RESUMED");
        },
        { timeout: 10_000 },
      )
      .toBe(true);
    await expect(
      raterA.page.locator(".timer-panel .timer-icon-button:visible").first(),
    ).toHaveAttribute("aria-label", "Pause active timer");

    await raterA.page.context().setOffline(false);
    await triggerTaskTimerQueueFlush(raterA.page);
    await expect
      .poll(() => countQueuedTaskTimerEvents(raterA.page, { taskId }), {
        timeout: 20_000,
      })
      .toBe(0);

    const timerSnapshot = currentTimerSnapshot(await getTaskContext(raterA.page, taskId));
    expect(timerSnapshot.systemActiveSeconds).toBeGreaterThan(0);
    expect(timerSnapshot.systemActiveSeconds).toBeLessThanOrEqual(
      timerSnapshot.rawElapsedSeconds,
    );
  } finally {
    await raterA.page.context().setOffline(false).catch(() => undefined);
    await closeStudyActors(admin, raterA);
  }
});

test("reviewer same-task draft conflict can take server version and complete workflow", async ({
  browser,
}) => {
  test.setTimeout(240_000);

  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");
  let reviewer: StudyActorSession | null = null;

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block,
      mrn: "CHAOS-B-CONFLICT-001",
      procedureName: "Reviewer deterministic draft conflict",
    });
    await completeOpenAnesAWorkflow(raterA.page, caseId);

    await setClockToBlockClose(admin.page, block, "playwright_chaos_conflict_close");
    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
    });
    await finalizeAdminDispatch(admin.page);

    const assignments = await getAssignedReviewerUsernames(admin.page, {
      blockId: block.id,
      caseId,
    });
    reviewer = await createStudyActor(browser, assignments.B);
    const taskId = await startReviewerTask(reviewer.page, {
      blockLabel: block.display_label,
      caseId,
      role: "B",
    });

    await saveTaskDraftBehindOpenPage(reviewer.page, taskId, {
      planText: "Server copy from deterministic same-task conflict",
    });

    await reviewer.page
      .getByTestId("task-plan-textarea")
      .fill("Local copy that should lose conflict resolution");
    await expectDraftConflict(reviewer.page, [
      "Server copy from deterministic same-task conflict",
      "Local copy that should lose conflict resolution",
    ]);
    await useServerCopyForDraftConflict(reviewer.page);
    await expect(reviewer.page.getByTestId("task-plan-textarea")).toHaveValue(
      "Server copy from deterministic same-task conflict",
    );

    await completeReviewerTaskUi(reviewer.page, {
      caseId,
      role: "B",
    });
    await expect
      .poll(async () => (await getTaskContext(admin.page, taskId)).task.status, {
        timeout: 20_000,
      })
      .toBe("task_locked");
  } finally {
    const actors = [admin, raterA];
    if (reviewer) {
      actors.push(reviewer);
    }
    await closeStudyActors(...actors);
  }
});

test("reviewer plan submit 500 preserves local work without server-unreachable copy", async ({
  browser,
}) => {
  test.setTimeout(240_000);
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");
  let reviewer: StudyActorSession | null = null;

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block,
      mrn: "CHAOS-B-COMMAND-001",
      procedureName: "Reviewer workflow command recovery",
    });
    await completeOpenAnesAWorkflow(raterA.page, caseId);

    await setClockToBlockClose(admin.page, block, "playwright_chaos_command_close");
    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
    });
    await finalizeAdminDispatch(admin.page);

    const assignments = await getAssignedReviewerUsernames(admin.page, {
      blockId: block.id,
      caseId,
    });
    reviewer = await createStudyActor(browser, assignments.B);
    const taskId = await startReviewerTask(reviewer.page, {
      blockLabel: block.display_label,
      caseId,
      role: "B",
    });

    const planText = `B plan preserved across command failure for ${caseId}`;
    await ensurePlanDrawerExpanded(reviewer.page);
    await reviewer.page.getByTestId("task-plan-textarea").fill(planText);
    await syncLocalDraftKeepingLocalCopy(reviewer.page);
    await expect(reviewer.page.getByTestId("task-plan-textarea")).toHaveValue(planText);

    const beforeSubmit = await getTaskContext(reviewer.page, taskId);
    const commandFault = await installStatusFault(
      reviewer.page,
      "**/api/tasks/*/workflow-command",
      500,
      { detail: "Injected reviewer submit failure." },
      { maxHits: 1, method: "POST" },
    );
    await reviewer.page.getByTestId("task-plan-complete").click();
    await confirmPlanLockAndAllowPendingFailure(reviewer.page);
    await expect.poll(() => commandFault.hitCount(), { timeout: 10_000 }).toBe(1);
    const blockedDialog = await expectWorkflowActionBlocked(reviewer.page, [
      "Study App has not confirmed local workflow changes on the server",
    ]);
    await expect(blockedDialog).not.toContainText("Study App server unreachable");
    await expect(blockedDialog).not.toContainText("cannot reach the server from this browser");
    await expect
      .poll(async () => {
        const context = await getTaskContext(reviewer.page, taskId);
        return {
          finalVersion: context.current_work_artifact?.final_version,
          status: context.task.status,
          step: currentTaskStep(context),
        };
      })
      .toEqual({
        finalVersion: beforeSubmit.current_work_artifact?.final_version,
        status: beforeSubmit.task.status,
        step: currentTaskStep(beforeSubmit),
      });
    await ensurePlanDrawerExpanded(reviewer.page);
    await expect(reviewer.page.getByTestId("task-plan-textarea")).toHaveValue(planText);
    await commandFault.stop();
    await Promise.all([
      reviewer.page.waitForResponse(
        (response) =>
          response.request().method() === "POST" &&
          response.url().includes(`/api/tasks/${taskId}/workflow-command`) &&
          response.status() === 200,
      ),
      (async () => {
        await retryMissingTerminalCommandFromBlocker(reviewer!.page, blockedDialog);
        await confirmPlanLock(reviewer!.page);
      })(),
    ]);
    await expect(
      reviewer.page.getByRole("heading", { name: "Utility Questionnaire" }),
    ).toBeVisible({
      timeout: 20_000,
    });
    await expect
      .poll(async () => {
        const context = await getTaskContext(reviewer!.page, taskId);
        return {
          locked: context.task.status === "task_locked",
          step: currentTaskStep(context),
        };
      })
      .toEqual({
        locked: false,
        step: "utility_questionnaire",
      });
  } finally {
    const actors = [admin, raterA];
    if (reviewer) {
      actors.push(reviewer);
    }
    await closeStudyActors(...actors);
  }
});

test("Anes-D final submit lost response recovers via Refresh status and clears bundled timer work", async ({
  browser,
}) => {
  test.setTimeout(260_000);
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");
  let reviewer: StudyActorSession | null = null;

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block,
      mrn: "CHAOS-D-FINAL-LOST-001",
      procedureName: "Anes-D final submit lost response recovery",
      specialty: "General Surgery",
    });
    await completeOpenAnesAWorkflow(raterA.page, caseId);

    await setClockToBlockClose(admin.page, block, "playwright_chaos_d_final_lost_close");
    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
    });
    await finalizeAdminDispatch(admin.page);

    const assignments = await getAssignedReviewerUsernames(admin.page, {
      blockId: block.id,
      caseId,
    });
    if (!assignments.D) {
      throw new Error(`Case ${caseId} did not produce an Anes-D assignment.`);
    }
    reviewer = await createStudyActor(browser, assignments.D);
    const taskId = await startReviewerTask(reviewer.page, {
      blockLabel: block.display_label,
      caseId,
      role: "D",
    });
    await waitForWorkflowTimerActiveSeconds(reviewer.page);

    await ensurePlanDrawerExpanded(reviewer.page);
    const planText = `D plan before final lost response for ${caseId}`;
    await reviewer.page.getByTestId("task-plan-textarea").fill(planText);
    await syncLocalDraftKeepingLocalCopy(reviewer.page);
    await Promise.all([
      reviewer.page.waitForResponse(
        (response) =>
          response.request().method() === "POST" &&
          response.url().includes(`/api/tasks/${taskId}/workflow-command`) &&
          response.status() === 200,
      ),
      (async () => {
        await reviewer.page.getByTestId("task-plan-complete").click();
        await confirmPlanLock(reviewer.page);
      })(),
    ]);
    await expect(
      reviewer.page.getByRole("heading", { name: "Efficiency Questionnaire" }),
    ).toBeVisible({
      timeout: 20_000,
    });

    const activityFault = await installTaskActivityFault(reviewer.page, { maxFailures: 1 });
    await triggerTaskTimerActivity(reviewer.page);
    await expect.poll(() => activityFault.failureCount(), { timeout: 10_000 }).toBe(1);
    await expect
      .poll(() => countQueuedTaskTimerEvents(reviewer!.page, { taskId }), {
        timeout: 10_000,
      })
      .toBeGreaterThan(0);
    await activityFault.stop();

    const yesOption = reviewer.page.locator("label.radio-option").filter({ hasText: "Yes" }).first();
    await expect(yesOption).toBeVisible();
    await yesOption.click();
    await reviewer.page
      .getByLabel("What was missing or why was extra review required?")
      .fill(`Additional chart review was needed for ${caseId}.`);

    const commandStatusFault = await installApiOutageFault(
      reviewer.page,
      [
        {
          label: "workflow-command-status",
          method: "GET",
          pattern: "**/api/tasks/*/workflow-command/*",
        },
      ],
      { abortCode: "failed" },
    );
    const lostResponse = await installWorkflowCommandCommitThenAbortFault(reviewer.page, {
      maxFailures: 1,
    });

    await reviewer.page.getByTestId("submit-efficiency-questionnaire").click();
    await expect.poll(() => lostResponse.failureCount(), { timeout: 10_000 }).toBe(1);
    await expect
      .poll(async () => (await getTaskContext(admin.page, taskId)).task.status, {
        timeout: 20_000,
      })
      .toBe("task_locked");

    const blockedDialog = reviewer.page.getByRole("dialog", {
      name: "Workflow Action Blocked",
    });
    await expect(blockedDialog).toBeVisible({ timeout: 20_000 });
    await expect(blockedDialog).toContainText(
      "Study App has not confirmed local workflow changes on the server",
    );
    await commandStatusFault.stop();
    await blockedDialog.getByRole("button", { name: "Refresh status" }).click();
    await expect(blockedDialog).toHaveCount(0, { timeout: 20_000 });
    const backToDashboard = reviewer.page.getByText("Back to Task Dashboard", { exact: true });
    await expect(backToDashboard).toBeVisible({ timeout: 20_000 });
    await backToDashboard.click();
    await expect(
      reviewer.page.getByRole("heading", { name: "Task Dashboard", exact: true }),
    ).toBeVisible({
      timeout: 20_000,
    });
    await expect
      .poll(() => countQueuedTaskTimerEvents(reviewer!.page, { taskId }), {
        timeout: 20_000,
      })
      .toBe(0);
    expect(lostResponse.postCount()).toBe(1);
    await lostResponse.stop();
  } finally {
    const actors = [admin, raterA];
    if (reviewer) {
      actors.push(reviewer);
    }
    await closeStudyActors(...actors);
  }
});
