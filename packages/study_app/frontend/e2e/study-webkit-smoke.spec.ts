import { expect, test } from "./fixtures";

import {
  closeStudyActors,
  completeReviewerTask,
  createAndCompleteAnesACase,
  createAndCompleteAnesACaseViaApi,
  createStudyActor,
  finalizeAdminDispatch,
  forcePreviewReviewerAssignmentsViaApi,
  getActivePhase1Block,
  getBlocks,
  getNormalizedLiveTask,
  openAdminPreview,
  publishTaskWorkspacePreviewViaApi,
  resetStudySimDatabase,
  setClockToBlockClose,
} from "./studySimUtils";

test.describe.configure({ mode: "serial" });

test.beforeEach(() => {
  resetStudySimDatabase();
});

test("Anes-A browser workflow UI smoke", async ({ browser }) => {
  test.setTimeout(90_000);

  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createAndCompleteAnesACase(raterA.page, {
      block,
      mrn: "WKIT-A-001",
      procedureName: "WebKit Anes-A workflow",
    });

    await expect(raterA.page.getByRole("link", { name: new RegExp(caseId) })).toBeVisible();
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("admin planner publish UI smoke with an API-seeded completed case", async ({
  browser,
}) => {
  test.setTimeout(75_000);

  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createAndCompleteAnesACaseViaApi(raterA.page, {
      block,
      mrn: "WKIT-PUB-001",
      procedureName: "WebKit planner publish",
    });

    await setClockToBlockClose(admin.page, block, "playwright_webkit_publish_close");
    await openAdminPreview(admin.page, { blockId: block.id, caseId });
    await expect(admin.page.getByText(caseId).first()).toBeVisible();
    await finalizeAdminDispatch(admin.page);

    const closedBlock = (await getBlocks(admin.page)).find((entry) => entry.id === block.id);
    expect(closedBlock?.phase).toBe("phase_2_active");
    await expect(admin.page.getByText(caseId).first()).toBeVisible();
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("reviewer B utility UI smoke with API-published setup", async ({ browser }) => {
  test.setTimeout(90_000);

  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");
  const raterB = await createStudyActor(browser, "rater-b");

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createAndCompleteAnesACaseViaApi(raterA.page, {
      block,
      mrn: "WKIT-B-001",
      procedureName: "WebKit reviewer B utility",
    });

    await setClockToBlockClose(admin.page, block, "playwright_webkit_reviewer_b_close");
    await forcePreviewReviewerAssignmentsViaApi(admin.page, {
      blockId: block.id,
      reviewersByCaseId: {
        [caseId]: {
          B: "rater-b",
        },
      },
    });
    await publishTaskWorkspacePreviewViaApi(admin.page, block.id);
    const liveTask = await getNormalizedLiveTask(admin.page, {
      blockId: block.id,
      caseId,
      role: "B",
    });
    expect(liveTask.assigneeUsername).toBe("rater-b");

    await completeReviewerTask(raterB.page, {
      blockLabel: block.display_label,
      caseId,
      role: "B",
    });
  } finally {
    await closeStudyActors(admin, raterA, raterB);
  }
});
