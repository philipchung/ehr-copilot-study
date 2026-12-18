import { expect, test } from "./fixtures";

import {
  advanceClockMinutesAsAdmin,
  advanceAssignmentConcernToEscalation,
  advanceTaskToDueState,
  addParticipantViaApi,
  anchorClockWithinBlock,
  assertNoAdminActionArtifacts,
  closeStudyActors,
  completeSecondaryReviewerTaskViaApi,
  createAndCompleteAnesACase,
  createCaseAndOpenWorkflow,
  createStudyActor,
  declineReviewerTaskViaApi,
  finalizeAdminDispatch,
  forcePreviewReviewerAssignment,
  getActivePhase1Block,
  getAssignedReviewerUsernames,
  getCaseSummary,
  getBlocks,
  getPreviewPayload,
  getProgressOverview,
  getTaskContext,
  getWorkspaceItems,
  openAdminLive,
  openAdminPreview,
  openTaskFromDashboard,
  releaseEscalatedAssignmentConcernViaApi,
  releaseSelectedLiveTask,
  replacementReviewerForRole,
  resetStudySimDatabase,
  resumeAnesAIntake,
  selectSingleLiveTaskRow,
  setRuntimeGoalCounts,
  setClockToBlockClose,
  startReviewerTask,
} from "./studySimUtils";
import { listDashboardTasks } from "./testUtils";

test.describe.configure({ mode: "serial" });
test.setTimeout(360_000);

test.beforeEach(() => {
  resetStudySimDatabase();
});

test("study sim covers the Anes-A rollover branch in the browser", async ({ browser }) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block1 = await getActivePhase1Block(admin.page);
    await anchorClockWithinBlock(
      admin.page,
      block1,
      "playwright_study_rollover_anchor",
    );
    const caseId = await createCaseAndOpenWorkflow(raterA.page, {
      block: block1,
      mrn: "SIM-A-ROLLOVER-001",
      procedureName: "Study sim Anes-A rollover",
    });

    await setClockToBlockClose(admin.page, block1, "playwright_study_rollover_close_block_1");
    const block2 = await getActivePhase1Block(admin.page);
    expect(block2.display_label).toBe("Block 2");
    const rolledCase = await getCaseSummary(admin.page, caseId);
    expect(rolledCase.block_id).toBe(block2.id);
    expect(rolledCase.accrual_block_id).toBe(block1.id);

    await openTaskFromDashboard(raterA.page, block1.display_label, caseId);
    await expect(raterA.page.getByRole("heading", { name: "Manual Chart Review", exact: true })).toBeVisible();
    await expect(raterA.page.getByText(new RegExp(caseId))).toBeVisible();
    await expect(raterA.page.getByText("Subset selected")).toBeVisible();
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("study sim covers the non-subset path where only Anes-B dispatches in the browser", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block = await getActivePhase1Block(admin.page);
    await setRuntimeGoalCounts(admin.page, {
      component1GoalCases: 1,
      component4GoalCases: 1,
      reason: "playwright_study_a_only_seed_subset_runtime",
    });
    const subsetCaseId = await createAndCompleteAnesACase(raterA.page, {
      block,
      mrn: "SIM-A-ONLY-SUBSET-001",
      procedureName: "Appendectomy",
      specialty: "General Surgery",
    });
    const subsetCaseSummary = await getCaseSummary(admin.page, subsetCaseId);
    expect(subsetCaseSummary.subset_selected).toBe(true);

    await setRuntimeGoalCounts(admin.page, {
      component1GoalCases: 12,
      component4GoalCases: 1,
      reason: "playwright_study_a_only_runtime",
    });
    await resumeAnesAIntake(admin.page, "playwright_study_a_only_resume_intake");
    await raterA.page.reload();
    const caseId = await createAndCompleteAnesACase(raterA.page, {
      block,
      mrn: "SIM-A-ONLY-001",
      procedureName: "Arthroplasty",
      specialty: "Orthopedic Surgery & Podiatry",
    });
    const caseSummary = await getCaseSummary(admin.page, caseId);
    expect(caseSummary.subset_selected).toBe(false);
    expect(caseSummary.status).toBe("case_phase_1_ready");

    await setClockToBlockClose(admin.page, block, "playwright_study_a_only_close");
    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
    });
    const preview = await getPreviewPayload(admin.page, block.id);
    const caseRows = preview.task_rows.filter(
      (row) => row.case_id === caseId && row.role !== "A",
    );
    expect(caseRows).toHaveLength(3);
    const rowsByRole = Object.fromEntries(caseRows.map((row) => [row.role, row]));
    expect(rowsByRole.B?.status).not.toBe("not_applicable");
    expect(rowsByRole.B?.planned_assignee_user_id).toBeTruthy();
    expect(rowsByRole.C?.status).toBe("not_applicable");
    expect(rowsByRole.C?.planned_assignee_user_id ?? null).toBeNull();
    expect(rowsByRole.D?.status).toBe("not_applicable");
    expect(rowsByRole.D?.planned_assignee_user_id ?? null).toBeNull();
    await expect(
      admin.page.locator(".assignment-detail-table [data-admin-table-row='true']").filter({ hasText: caseId }),
    ).toHaveCount(3);

    await finalizeAdminDispatch(admin.page);

    const liveRows = await getWorkspaceItems(admin.page, {
      blockId: block.id,
      caseId,
    });
    expect(liveRows).toHaveLength(1);
    expect(liveRows[0]?.role).toBe("B");

    const progress = await getProgressOverview(admin.page);
    const componentCompleted = Object.fromEntries(
      progress.study_component_progress.map((row) => [row.key, row.completed_case_count]),
    );
    expect(progress.anes_a_workflow_progress.completed_case_count).toBe(2);
    expect(componentCompleted.study_component_3).toBe(0);
    expect(componentCompleted.study_component_4).toBe(0);
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("study sim covers overdue Anes-B release and reassignment in the browser", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");
  const raterB = await createStudyActor(browser, "rater-b");
  const raterC = await createStudyActor(browser, "rater-c");
  const raterD = await createStudyActor(browser, "rater-d");
  const raterE = await createStudyActor(browser, "rater-e");
  const raterF = await createStudyActor(browser, "rater-f");
  const raterG = await createStudyActor(browser, "rater-g");
  const reviewers = {
    "rater-b": raterB,
    "rater-c": raterC,
    "rater-d": raterD,
    "rater-e": raterE,
    "rater-f": raterF,
    "rater-g": raterG,
  };

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createAndCompleteAnesACase(raterA.page, {
      block,
      mrn: "SIM-B-OVERDUE-001",
      procedureName: "Study sim overdue B",
    });

    await setClockToBlockClose(admin.page, block, "playwright_study_b_close");
    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
    });
    await finalizeAdminDispatch(admin.page);
    const initialAssignments = await getAssignedReviewerUsernames(admin.page, {
      blockId: block.id,
      caseId,
    });

    await advanceTaskToDueState(admin.page, {
      blockId: block.id,
      caseId,
      daysAfterDue: 7,
      reason: "playwright_study_b_warning",
      role: "B",
    });
    await openAdminLive(admin.page, {
      blockId: block.id,
      caseId,
      role: "B",
      status: "task_overdue_warning",
    });
    await expect(pageRow(admin.page, caseId)).toBeVisible();

    await advanceTaskToDueState(admin.page, {
      blockId: block.id,
      caseId,
      daysAfterDue: 14,
      reason: "playwright_study_b_escalation",
      role: "B",
    });
    await openAdminLive(admin.page, {
      blockId: block.id,
      caseId,
      role: "B",
      status: "task_overdue_escalated",
    });
    await selectSingleLiveTaskRow(admin.page, caseId);
    await releaseSelectedLiveTask(admin.page, {
      caseId,
      reason: "Playwright study simulation overdue release for replacement assignment.",
    });

    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
    });
    await forcePreviewReviewerAssignment(admin.page, {
      blockId: block.id,
      caseId,
      role: "B",
      username: replacementReviewerForRole("B"),
    });
    await finalizeAdminDispatch(admin.page, { recompute: false });
    const assignments = await getAssignedReviewerUsernames(admin.page, {
      blockId: block.id,
      caseId,
    });
    const [replacementBRow] = await getWorkspaceItems(admin.page, {
      blockId: block.id,
      caseId,
      role: "B",
    });
    const replacementBTaskId = replacementBRow?.current?.task_id ?? replacementBRow?.task_id ?? null;
    expect(replacementBTaskId).toBeTruthy();

    expect(assignments.B).not.toBe(initialAssignments.B);
    await completeSecondaryReviewerTaskViaApi(reviewers[assignments.B].page, {
      adminPage: admin.page,
      blockId: block.id,
      caseId,
      role: "B",
    });
    await completeSecondaryReviewerTaskViaApi(reviewers[assignments.C].page, {
      adminPage: admin.page,
      blockId: block.id,
      caseId,
      role: "C",
    });
    await completeSecondaryReviewerTaskViaApi(reviewers[assignments.D].page, {
      adminPage: admin.page,
      blockId: block.id,
      caseId,
      role: "D",
    });
    await advanceClockMinutesAsAdmin(admin.page, 1, "playwright_study_b_finalize");

    const replacementTaskContext = await getTaskContext(admin.page, replacementBTaskId!);
    expect(replacementTaskContext.task.status).toBe("task_locked");
    await assertNoAdminActionArtifacts(admin.page, block.id);
  } finally {
    await closeStudyActors(admin, raterA, raterB, raterC, raterD, raterE, raterF, raterG);
  }
});

test("open Anes-B task released by admin blocks stale continuation and returns the rater to dashboard", async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");
  const raterB = await createStudyActor(browser, "rater-b");

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createAndCompleteAnesACase(raterA.page, {
      block,
      mrn: "SIM-B-OPEN-RELEASE-001",
      procedureName: "Study sim open release B",
    });

    await setClockToBlockClose(admin.page, block, "playwright_study_b_open_release_close");
    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
    });
    await forcePreviewReviewerAssignment(admin.page, {
      blockId: block.id,
      caseId,
      role: "B",
      username: "rater-b",
    });
    await finalizeAdminDispatch(admin.page, { recompute: false });

    const taskId = await startReviewerTask(raterB.page, {
      blockLabel: block.display_label,
      caseId,
      role: "B",
    });
    const openDraft = `Open Anes-B draft before admin release for ${caseId}`;
    await raterB.page.getByTestId("task-plan-textarea").fill(openDraft);
    await expect(raterB.page.getByTestId("task-plan-textarea")).toHaveValue(openDraft);
    await expect(raterB.page.getByTestId("sync-status-badge")).toHaveText("Server Synced", {
      timeout: 20_000,
    });

    await openAdminLive(admin.page, {
      blockId: block.id,
      caseId,
      role: "B",
    });
    await selectSingleLiveTaskRow(admin.page, caseId);
    await releaseSelectedLiveTask(admin.page, {
      caseId,
      reason: "Playwright release while rater has the task open.",
    });
    await expect
      .poll(async () => (await getTaskContext(admin.page, taskId)).task.status, {
        timeout: 20_000,
      })
      .toBe("task_needs_reassignment");

    await raterB.page.goto(`/tasks/${taskId}?view=plan`, { waitUntil: "domcontentloaded" });
    await expect(raterB.page.getByRole("heading", { name: "Task Dashboard", exact: true })).toBeVisible({
      timeout: 20_000,
    });
    await expect(raterB.page.getByText("This case is no longer assigned to you.")).toBeVisible();
    await expect(raterB.page.getByTestId("task-plan-textarea")).toHaveCount(0);
    await expect(raterB.page.getByTestId("task-plan-complete")).toHaveCount(0);
    await expect
      .poll(
        async () =>
          (await listDashboardTasks(raterB.page)).some(
            (task) => task.caseId === caseId && task.role === "B" && !task.completed,
          ),
        { timeout: 20_000 },
      )
      .toBe(false);
  } finally {
    await closeStudyActors(admin, raterA, raterB);
  }
});

test("study sim covers API-assisted escalated Anes-C release into the reassignment queue", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");
  const raterB = await createStudyActor(browser, "rater-b");
  const raterC = await createStudyActor(browser, "rater-c");
  const raterD = await createStudyActor(browser, "rater-d");
  const raterE = await createStudyActor(browser, "rater-e");
  const raterF = await createStudyActor(browser, "rater-f");
  const raterG = await createStudyActor(browser, "rater-g");
  const reviewers = {
    "rater-b": raterB,
    "rater-c": raterC,
    "rater-d": raterD,
    "rater-e": raterE,
    "rater-f": raterF,
    "rater-g": raterG,
  };

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createAndCompleteAnesACase(raterA.page, {
      block,
      mrn: "SIM-C-FRESH-001",
      procedureName: "Study sim reviewer concern C",
    });

    await setClockToBlockClose(admin.page, block, "playwright_study_c_close");
    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
    });
    await finalizeAdminDispatch(admin.page);
    const initialAssignments = await getAssignedReviewerUsernames(admin.page, {
      blockId: block.id,
      caseId,
    });
    const [cTaskRow] = await getWorkspaceItems(admin.page, {
      blockId: block.id,
      caseId,
      role: "C",
    });
    const cTaskId = cTaskRow?.current?.task_id ?? cTaskRow?.task_id ?? null;
    expect(cTaskId).toBeTruthy();

    await startReviewerTask(reviewers[initialAssignments.C].page, {
      blockLabel: block.display_label,
      caseId,
      role: "C",
    });
    await reviewers[initialAssignments.C].page
      .getByTestId("task-plan-textarea")
      .fill(`C assignment concern setup for ${caseId}`);
    await expect
      .poll(
        async () => {
          const taskContext = await getTaskContext(admin.page, cTaskId!);
          return taskContext.task.status;
        },
        { timeout: 10_000 },
      )
      .toBe("task_in_progress");

    await openAdminLive(admin.page, {
      blockId: block.id,
      caseId,
      role: "C",
    });
    const participants = await addParticipantViaApi(admin.page, {
      caseId,
      username: initialAssignments.C,
    });
    expect(participants.active_assignment_concerns.length).toBeGreaterThan(0);

    await advanceAssignmentConcernToEscalation(admin.page, {
      caseId,
      reason: "playwright_study_c_escalation",
    });
    await openAdminLive(admin.page, {
      blockId: block.id,
      caseId,
      role: "C",
      assignmentAttentionState: "escalated_to_admin",
    });
    await releaseEscalatedAssignmentConcernViaApi(admin.page, {
      reason: "Playwright study simulation escalated assignment concern release.",
      taskId: cTaskId!,
    });
    await openAdminLive(admin.page, {
      blockId: block.id,
      caseId,
      role: "C",
      status: "task_needs_reassignment",
    });
    await expect(pageRow(admin.page, caseId)).toBeVisible();
    const [releasedCRow] = await getWorkspaceItems(admin.page, {
      blockId: block.id,
      caseId,
      role: "C",
    });
    expect(releasedCRow?.current?.status).toBe("task_needs_reassignment");
    expect(releasedCRow?.current?.assignee_display_name).toBeNull();
  } finally {
    await closeStudyActors(admin, raterA, raterB, raterC, raterD, raterE, raterF, raterG);
  }
});

test("study sim covers API-assisted Anes-D decline into the reassignment queue", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");
  const raterB = await createStudyActor(browser, "rater-b");
  const raterC = await createStudyActor(browser, "rater-c");
  const raterD = await createStudyActor(browser, "rater-d");
  const raterE = await createStudyActor(browser, "rater-e");
  const raterF = await createStudyActor(browser, "rater-f");
  const raterG = await createStudyActor(browser, "rater-g");
  const reviewers = {
    "rater-b": raterB,
    "rater-c": raterC,
    "rater-d": raterD,
    "rater-e": raterE,
    "rater-f": raterF,
    "rater-g": raterG,
  };

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createAndCompleteAnesACase(raterA.page, {
      block,
      mrn: "SIM-D-SKIP-001",
      procedureName: "Study sim skip D",
    });

    await setClockToBlockClose(admin.page, block, "playwright_study_d_close");
    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
    });
    await finalizeAdminDispatch(admin.page);
    const initialAssignments = await getAssignedReviewerUsernames(admin.page, {
      blockId: block.id,
      caseId,
    });
    const [initialDTaskRow] = await getWorkspaceItems(admin.page, {
      blockId: block.id,
      caseId,
      role: "D",
    });
    const initialDTaskId = initialDTaskRow?.current?.task_id ?? initialDTaskRow?.task_id;
    expect(initialDTaskId).toBeTruthy();

    await declineReviewerTaskViaApi(reviewers[initialAssignments.D].page, {
      taskId: initialDTaskId!,
      reason: "Playwright study simulation reassignment request.",
    });
    await openAdminLive(admin.page, {
      blockId: block.id,
      caseId,
      role: "D",
      status: "task_needs_reassignment",
    });
    await expect(pageRow(admin.page, caseId)).toBeVisible();

    const [declinedDRow] = await getWorkspaceItems(admin.page, {
      blockId: block.id,
      caseId,
      role: "D",
    });
    expect(declinedDRow?.current?.status).toBe("task_needs_reassignment");
    expect(declinedDRow?.current?.assignee_display_name).toBeNull();
  } finally {
    await closeStudyActors(admin, raterA, raterB, raterC, raterD, raterE, raterF, raterG);
  }
});

function pageRow(page: Parameters<typeof selectSingleLiveTaskRow>[0], caseId: string) {
  return page
    .locator(".assignment-detail-table [data-admin-table-row='true']")
    .filter({ hasText: caseId })
    .first();
}
