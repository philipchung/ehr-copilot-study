import { expect, test } from "./fixtures";

import { ensureDashboard } from "./testUtils";
import {
  advanceClockMinutesAsAdmin,
  closeStudyActors,
  createAndCompleteAnesACase,
  createStudyActor,
  finalizeAdminDispatch,
  getActivePhase1Block,
  getBlocks,
  getAssignedReviewerUsernames,
  openAdminPreview,
  resetStudySimDatabase,
  setClockToBlockClose,
  completeReviewerTask,
} from "./studySimUtils";

test.describe.configure({ mode: "serial" });

test.beforeEach(() => {
  resetStudySimDatabase();
});

test("study smoke covers one full A/B/C/D case lifecycle in the browser", async ({
  browser,
}) => {
  test.setTimeout(600_000);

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
    const block1 = await getActivePhase1Block(admin.page);
    const caseId = await createAndCompleteAnesACase(raterA.page, {
      block: block1,
      mrn: "SIM-SMOKE-001",
      procedureName: "Study smoke block 1",
    });

    await setClockToBlockClose(admin.page, block1, "playwright_study_smoke_close_block_1");
    const closedBlock1 = (await getBlocks(admin.page)).find((block) => block.id === block1.id);
    if (closedBlock1?.phase !== "phase_2_active") {
      await openAdminPreview(admin.page, {
        blockId: block1.id,
        caseId,
      });
      await finalizeAdminDispatch(admin.page);
    }

    const assignments = await getAssignedReviewerUsernames(admin.page, {
      blockId: block1.id,
      caseId,
    });

    await completeReviewerTask(reviewers[assignments.B].page, {
      blockLabel: block1.display_label,
      caseId,
      role: "B",
    });
    await completeReviewerTask(reviewers[assignments.C].page, {
      blockLabel: block1.display_label,
      caseId,
      role: "C",
    });
    await completeReviewerTask(reviewers[assignments.D].page, {
      blockLabel: block1.display_label,
      caseId,
      role: "D",
    });

    await advanceClockMinutesAsAdmin(admin.page, 1, "playwright_study_smoke_finalize");
    const block2 = await getActivePhase1Block(admin.page);
    expect(block2.display_label).toBe("Block 2");
    await ensureDashboard(raterA.page);
    await expect(raterA.page.getByTestId("create-case-link")).toBeVisible();
  } finally {
    await closeStudyActors(admin, raterA, raterB, raterC, raterD, raterE, raterF, raterG);
  }
});
