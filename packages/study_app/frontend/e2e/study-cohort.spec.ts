import { expect, test, type Page } from "./fixtures";

import {
  advanceClockMinutesAsAdmin,
  addTaskRestrictionViaSection,
  assertCompletedLiveTaskRowsVisible,
  assertNoAdminActionArtifactsForCompletedCases,
  closeStudyActors,
  COHORT_BLOCK_CASE_PLANS,
  COHORT_RATERS,
  type CohortCasePlan,
  type CohortRaterUsername,
  completeReviewerTask,
  completeSecondaryReviewerTaskViaApi,
  createAndCompleteAnesACaseViaApi,
  createCohortActors,
  forcePreviewReviewerAssignmentsViaApi,
  finalizeAdminDispatch,
  getActivePhase1Block,
  getAssignedReviewerUsernamesFromLiveTable,
  getBlockByLabel,
  getCaseSummary,
  getCompletedTaskCountsByUsername,
  getPreviewDraftUpdatedLabel,
  getPreviewPayload,
  getProgressOverview,
  getTaskRestrictionCandidateUsernames,
  expectPreviewRowHasActiveTaskRestriction,
  expectTaskRestrictionCandidateAlreadyRestricted,
  openPlannerReviewPanel,
  openAdminLive,
  openAdminPreview,
  openTaskRestrictionsSection,
  publishTaskWorkspacePreviewViaApi,
  recomputeAndSavePreviewDraftViaUi,
  resetStudySimDatabase,
  resetTaskWorkspacePreviewViaApi,
  saveTaskWorkspacePreviewVersionViaApi,
  selectBalancedCohortAssignments,
  setClockToBlockClose,
  type StudyBlockSummary,
  type StudyRoleAssignments,
  type StudyRoleCode,
} from "./studySimUtils";

test.describe.configure({ mode: "serial" });
test.setTimeout(600_000);

test.beforeEach(() => {
  resetStudySimDatabase();
});

type ScheduledCase = {
  caseId: string;
  plan: CohortCasePlan;
};

type PlannedBlock = {
  assignmentsByCase: Record<string, StudyRoleAssignments>;
  acceptedVersionId: string;
  block: StudyBlockSummary;
  cases: ScheduledCase[];
};

type ReviewerPages = Record<CohortRaterUsername, Page>;

function zeroSecondaryCounts() {
  return Object.fromEntries(COHORT_RATERS.map((username) => [username, 0])) as Record<
    CohortRaterUsername,
    number
  >;
}

async function createScheduledCasesViaApi(
  block: StudyBlockSummary,
  raterPages: ReviewerPages,
  plans: readonly CohortCasePlan[],
) {
  const cases: ScheduledCase[] = [];
  for (const plan of plans) {
    const caseId = await createAndCompleteAnesACaseViaApi(raterPages[plan.creatorUsername], {
      block,
      mrn: plan.mrn,
      procedureName: plan.procedureName,
    });
    cases.push({ caseId, plan });
  }
  return cases;
}

async function closeBlockAndSaveBalancedPlan(
  adminPage: Page,
  block: StudyBlockSummary,
  cases: ScheduledCase[],
  secondaryCounts: Record<CohortRaterUsername, number>,
  reason: string,
) {
  await setClockToBlockClose(adminPage, block, reason);
  const preview = await getPreviewPayload(adminPage, block.id);
  const caseIds = cases.map((entry) => entry.caseId);
  const assignmentsByCase = selectBalancedCohortAssignments(preview, {
    caseIds,
    secondaryCounts,
  });
  expect(Object.keys(assignmentsByCase).sort()).toEqual(caseIds.sort());
  const savedPlan = await forcePreviewReviewerAssignmentsViaApi(adminPage, {
    blockId: block.id,
    reviewersByCaseId: assignmentsByCase,
  });
  const acceptedVersionId = savedPlan.selected_accepted_version?.id;
  if (!acceptedVersionId) {
    throw new Error(`No accepted Planner Studio version was saved for ${block.display_label}.`);
  }
  return {
    acceptedVersionId,
    assignmentsByCase,
  };
}

async function publishSavedPlanAndOpenLive(
  adminPage: Page,
  block: StudyBlockSummary,
  acceptedVersionId: string,
) {
  const publishResult = await publishTaskWorkspacePreviewViaApi(adminPage, block.id, {
    acceptedVersionId,
  });
  const alreadyLive = publishResult.publish.live_version_id === acceptedVersionId;
  if (publishResult.publish.published_count <= 0 && !alreadyLive) {
    throw new Error(
      `Planner publish produced no live assignments: ${JSON.stringify({
        preview: publishResult.assignment_plan.publish_preview,
        publish: publishResult.publish,
      })}`,
    );
  }
  await openAdminLive(adminPage, { blockId: block.id });
  return publishResult;
}

async function planCurrentBlock(
  adminPage: Page,
  raterPages: ReviewerPages,
  args: {
    casePlans: readonly CohortCasePlan[];
    closeReason: string;
    secondaryCounts: Record<CohortRaterUsername, number>;
  },
): Promise<PlannedBlock> {
  const block = await getActivePhase1Block(adminPage);
  const cases = await createScheduledCasesViaApi(block, raterPages, args.casePlans);
  const { acceptedVersionId, assignmentsByCase } = await closeBlockAndSaveBalancedPlan(
    adminPage,
    block,
    cases,
    args.secondaryCounts,
    args.closeReason,
  );
  return { acceptedVersionId, assignmentsByCase, block, cases };
}

async function completeCaseSecondaryRolesViaApi(
  adminPage: Page,
  raterPages: ReviewerPages,
  block: StudyBlockSummary,
  caseId: string,
  assignments: StudyRoleAssignments,
  roles: readonly StudyRoleCode[],
) {
  for (const role of roles) {
    await completeSecondaryReviewerTaskViaApi(raterPages[assignments[role]], {
      adminPage,
      blockId: block.id,
      caseId,
      role,
    });
  }
}

test("Planner Studio draft management recomputes, resets, saves, and publishes", async ({
  browser,
}) => {
  const cohort = await createCohortActors(browser);
  const { admin, raters } = cohort;

  try {
    const activeBlock = await getActivePhase1Block(admin.page);
    expect(activeBlock.display_label).toBe("Block 1");
    const cases = await createScheduledCasesViaApi(
      activeBlock,
      {
        "rater-a": raters["rater-a"].page,
        "rater-b": raters["rater-b"].page,
        "rater-c": raters["rater-c"].page,
        "rater-d": raters["rater-d"].page,
      },
      COHORT_BLOCK_CASE_PLANS[1].slice(0, 2),
    );

    await setClockToBlockClose(
      admin.page,
      activeBlock,
      "playwright_study_cohort_planner_close_block_1",
    );
    await openAdminPreview(admin.page, {
      blockId: activeBlock.id,
      caseId: cases[0].caseId,
    });
    await expect(admin.page.getByTestId("draft-command-summary-row")).toBeVisible();
    const initialDraftUpdatedLabel = await getPreviewDraftUpdatedLabel(admin.page);

    await advanceClockMinutesAsAdmin(
      admin.page,
      1,
      "playwright_study_cohort_planner_recompute",
    );
    const savedPlan = await recomputeAndSavePreviewDraftViaUi(admin.page);
    expect(savedPlan.working_draft?.generated_at).not.toBe(initialDraftUpdatedLabel);
    const savedVersionId = savedPlan.selected_accepted_version?.id;
    if (!savedVersionId) {
      throw new Error("Planner Studio UI recompute did not save an accepted version.");
    }
    await expect(admin.page.getByRole("combobox", { name: "Saved assignment plan" })).toHaveValue(
      savedVersionId,
    );

    const resetPlan = await resetTaskWorkspacePreviewViaApi(admin.page, activeBlock.id);
    expect(resetPlan.working_draft?.generated_at).toBeTruthy();
    await openAdminPreview(admin.page, {
      blockId: activeBlock.id,
      caseId: cases[0].caseId,
    });
    const savedPlanSelector = admin.page.getByRole("combobox", { name: "Saved assignment plan" });
    await savedPlanSelector.selectOption("__latest_saved__");
    await expect(savedPlanSelector).toHaveValue("__latest_saved__");

    const reviewPanel = await openPlannerReviewPanel(admin.page);
    await expect(reviewPanel.getByText(/Selected plan/)).toBeVisible();
    const [publishRequest] = await Promise.all([
      admin.page.waitForRequest(
        (entry) =>
          entry.method() === "POST" &&
          entry.url().includes("/api/admin/task-workspace/preview/blocks/") &&
          entry.url().includes("/publish"),
      ),
      finalizeAdminDispatch(admin.page, { recompute: false }),
    ]);
    const publishBody = publishRequest.postDataJSON() as {
      confirmed_force_release_confirmation_keys?: unknown;
    };
    expect(Array.isArray(publishBody.confirmed_force_release_confirmation_keys)).toBe(true);

    await expect(
      admin.page
        .locator(".assignment-detail-table [data-admin-table-row='true']")
        .filter({ hasText: cases[0].caseId })
        .first(),
    ).toBeVisible();
    const liveAssignments = await getAssignedReviewerUsernamesFromLiveTable(admin.page, {
      caseId: cases[0].caseId,
    });
    expect(Object.keys(liveAssignments).sort()).toEqual(["B", "C", "D"]);
  } finally {
    await closeStudyActors(...cohort.all);
  }
});

test("live dispatch hands a published cohort task to a rater", async ({ browser }) => {
  const cohort = await createCohortActors(browser);
  const { admin, raters } = cohort;
  const raterPages = {
    "rater-a": raters["rater-a"].page,
    "rater-b": raters["rater-b"].page,
    "rater-c": raters["rater-c"].page,
    "rater-d": raters["rater-d"].page,
  } satisfies ReviewerPages;

  try {
    const planned = await planCurrentBlock(admin.page, raterPages, {
      casePlans: COHORT_BLOCK_CASE_PLANS[1].slice(0, 1),
      closeReason: "playwright_study_cohort_live_close_block_1",
      secondaryCounts: zeroSecondaryCounts(),
    });
    await publishSavedPlanAndOpenLive(admin.page, planned.block, planned.acceptedVersionId);

    const caseId = planned.cases[0].caseId;
    const liveAssignments = await getAssignedReviewerUsernamesFromLiveTable(admin.page, {
      caseId,
    });
    expect(liveAssignments).toEqual(planned.assignmentsByCase[caseId]);
    const roleBReviewer = planned.assignmentsByCase[caseId].B;

    await openAdminLive(admin.page, {
      blockId: planned.block.id,
      caseId,
      role: "B",
    });
    await expect(
      admin.page
        .locator(".assignment-detail-table [data-admin-table-row='true']")
        .filter({ hasText: caseId })
        .first(),
    ).toBeVisible();
    await expect(admin.page.getByText("Anes-B").first()).toBeVisible();
    await completeReviewerTask(raterPages[roleBReviewer], {
      blockLabel: planned.block.display_label,
      caseId,
      role: "B",
    });
    const completedCounts = await getCompletedTaskCountsByUsername(admin.page, COHORT_RATERS);
    expect(completedCounts[roleBReviewer].B).toBe(1);
  } finally {
    await closeStudyActors(...cohort.all);
  }
});

test("Planner Studio marks restricted candidates unavailable and balanced assignment skips them", async ({
  browser,
}) => {
  const cohort = await createCohortActors(browser);
  const { admin, raters } = cohort;

  try {
    const block = await getActivePhase1Block(admin.page);
    const cases = await createScheduledCasesViaApi(
      block,
      {
        "rater-a": raters["rater-a"].page,
        "rater-b": raters["rater-b"].page,
        "rater-c": raters["rater-c"].page,
        "rater-d": raters["rater-d"].page,
      },
      COHORT_BLOCK_CASE_PLANS[1].slice(0, 1),
    );
    const caseId = cases[0].caseId;

    await setClockToBlockClose(
      admin.page,
      block,
      "playwright_study_cohort_restricted_candidate_close",
    );
    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
    });
    await finalizeAdminDispatch(admin.page);
    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
      role: "B",
    });
    const section = await openTaskRestrictionsSection(admin.page, {
      caseId,
      role: "B",
    });
    const restrictedUsername = (await getTaskRestrictionCandidateUsernames(section)).find(
      (username): username is CohortRaterUsername =>
        COHORT_RATERS.includes(username as CohortRaterUsername),
    );
    expect(restrictedUsername).toBeTruthy();

    await addTaskRestrictionViaSection(section, {
      details: "Playwright verifies Planner Studio excludes this cohort candidate.",
      reasonCode: "coverage_decision",
      username: restrictedUsername,
    });
    await expectTaskRestrictionCandidateAlreadyRestricted(section, restrictedUsername);
    await expectPreviewRowHasActiveTaskRestriction(admin.page, {
      caseId,
      role: "B",
      username: restrictedUsername,
    });

    const restrictedPreview = await getPreviewPayload(admin.page, block.id);
    const favoredRestrictedCounts = Object.fromEntries(
      COHORT_RATERS.map((username) => [username, username === restrictedUsername ? 0 : 10]),
    ) as Record<CohortRaterUsername, number>;
    const assignments = selectBalancedCohortAssignments(restrictedPreview, {
      caseIds: [caseId],
      secondaryCounts: favoredRestrictedCounts,
    });
    expect(assignments[caseId].B).not.toBe(restrictedUsername);
  } finally {
    await closeStudyActors(...cohort.all);
  }
});

test("API-backed cohort progression carries overlapping blocks forward", async ({ browser }) => {
  const cohort = await createCohortActors(browser);
  const { admin, raters } = cohort;
  const raterPages = {
    "rater-a": raters["rater-a"].page,
    "rater-b": raters["rater-b"].page,
    "rater-c": raters["rater-c"].page,
    "rater-d": raters["rater-d"].page,
  } satisfies ReviewerPages;
  const secondaryCounts = zeroSecondaryCounts();
  const allCaseIds: string[] = [];

  try {
    const block1 = await planCurrentBlock(admin.page, raterPages, {
      casePlans: COHORT_BLOCK_CASE_PLANS[1].slice(0, 1),
      closeReason: "playwright_study_cohort_api_close_block_1",
      secondaryCounts,
    });
    await publishSavedPlanAndOpenLive(admin.page, block1.block, block1.acceptedVersionId);
    const block1CaseId = block1.cases[0].caseId;
    allCaseIds.push(block1CaseId);
    await completeCaseSecondaryRolesViaApi(
      admin.page,
      raterPages,
      block1.block,
      block1CaseId,
      block1.assignmentsByCase[block1CaseId],
      ["B"],
    );

    const activeBlock2 = await getActivePhase1Block(admin.page);
    expect(activeBlock2.display_label).toBe("Block 2");
    await openAdminLive(admin.page, {
      blockId: block1.block.id,
      caseId: block1CaseId,
      role: "C",
    });
    await expect(
      admin.page
        .locator(".assignment-detail-table [data-admin-table-row='true']")
        .filter({ hasText: block1CaseId })
        .first(),
    ).toBeVisible();
    await expect(admin.page.getByText("Anes-C").first()).toBeVisible();

    const block2Cases = await createScheduledCasesViaApi(
      activeBlock2,
      raterPages,
      COHORT_BLOCK_CASE_PLANS[2].slice(0, 1),
    );
    allCaseIds.push(block2Cases[0].caseId);
    await completeCaseSecondaryRolesViaApi(
      admin.page,
      raterPages,
      block1.block,
      block1CaseId,
      block1.assignmentsByCase[block1CaseId],
      ["C", "D"],
    );
    const { acceptedVersionId: block2AcceptedVersionId, assignmentsByCase: block2Assignments } =
      await closeBlockAndSaveBalancedPlan(
        admin.page,
        activeBlock2,
        block2Cases,
        secondaryCounts,
        "playwright_study_cohort_api_close_block_2",
      );
    await publishSavedPlanAndOpenLive(admin.page, activeBlock2, block2AcceptedVersionId);
    const block2CaseId = block2Cases[0].caseId;
    await completeCaseSecondaryRolesViaApi(
      admin.page,
      raterPages,
      activeBlock2,
      block2CaseId,
      block2Assignments[block2CaseId],
      ["B", "C", "D"],
    );

    await advanceClockMinutesAsAdmin(admin.page, 1, "playwright_study_cohort_api_finalize");

    expect((await getBlockByLabel(admin.page, "Block 1")).phase).toBe("complete");
    expect((await getBlockByLabel(admin.page, "Block 2")).phase).toBe("complete");
    expect((await getBlockByLabel(admin.page, "Block 3")).phase).toBe("phase_1_active");

    for (const caseId of allCaseIds) {
      expect((await getCaseSummary(admin.page, caseId)).status).toBe("case_complete");
    }
    const overview = await getProgressOverview(admin.page);
    const componentCompleted = Object.fromEntries(
      overview.study_component_progress.map((row) => [row.key, row.completed_case_count]),
    );
    expect(overview.anes_a_workflow_progress.completed_case_count).toBe(2);
    expect(componentCompleted.study_component_1).toBe(2);
    expect(componentCompleted.study_component_2).toBe(2);
    expect(componentCompleted.study_component_3).toBe(2);
    expect(componentCompleted.study_component_4).toBe(2);
    await assertCompletedLiveTaskRowsVisible(admin.page, {
      blockId: block1.block.id,
      caseIds: [block1CaseId],
    });
    await assertCompletedLiveTaskRowsVisible(admin.page, {
      blockId: activeBlock2.id,
      caseIds: [block2CaseId],
    });
    await assertNoAdminActionArtifactsForCompletedCases(admin.page, {
      blockIds: [block1.block.id, activeBlock2.id],
      caseIds: allCaseIds,
    });
  } finally {
    await closeStudyActors(...cohort.all);
  }
});
