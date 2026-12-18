import { expect, test } from "./fixtures";

import { ensureDashboard } from "./testUtils";
import {
  advanceClockMinutesAsAdmin,
  anchorClockWithinBlock,
  assertNoAdminActionArtifacts,
  closeStudyActors,
  completeSecondaryReviewerTaskViaApi,
  createAndCompleteAnesACaseViaApi,
  createStudyActor,
  finalizeAdminDispatch,
  getActivePhase1Block,
  getAssignedReviewerUsernames,
  getBlocks,
  getProgressOverview,
  openAdminPreview,
  resetStudySimDatabase,
  setClockToBlockClose,
} from "./studySimUtils";

test.describe.configure({ mode: "serial" });
test.setTimeout(600_000);

test.beforeEach(() => {
  resetStudySimDatabase();
});

test("study happy path simulates overlapping blocks end to end", async ({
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
    let pendingReview:
      | {
          assignments: Record<"B" | "C" | "D", "rater-b" | "rater-c" | "rater-d" | "rater-e" | "rater-f" | "rater-g">;
          blockId: string;
          caseId: string;
        }
      | null = null;

    const initialBlock = await getActivePhase1Block(admin.page);
    await anchorClockWithinBlock(
      admin.page,
      initialBlock,
      "playwright_study_happy_anchor",
    );

    for (let blockNumber = 1; blockNumber <= 2; blockNumber += 1) {
      const activeBlock = await getActivePhase1Block(admin.page);
      const caseId = await createAndCompleteAnesACaseViaApi(raterA.page, {
        block: activeBlock,
        mrn: `SIM-B${blockNumber}-001`,
        procedureName: `Study simulation block ${blockNumber}`,
      });

      if (pendingReview) {
        await completeSecondaryReviewerTaskViaApi(reviewers[pendingReview.assignments.B].page, {
          adminPage: admin.page,
          blockId: pendingReview.blockId,
          caseId: pendingReview.caseId,
          role: "B",
        });
        await completeSecondaryReviewerTaskViaApi(reviewers[pendingReview.assignments.C].page, {
          adminPage: admin.page,
          blockId: pendingReview.blockId,
          caseId: pendingReview.caseId,
          role: "C",
        });
        await completeSecondaryReviewerTaskViaApi(reviewers[pendingReview.assignments.D].page, {
          adminPage: admin.page,
          blockId: pendingReview.blockId,
          caseId: pendingReview.caseId,
          role: "D",
        });
      }

      await setClockToBlockClose(
        admin.page,
        activeBlock,
        `playwright_study_happy_close_block_${blockNumber}`,
      );
      await openAdminPreview(admin.page, {
        blockId: activeBlock.id,
        caseId,
      });
      await finalizeAdminDispatch(admin.page);
      const assignments = await getAssignedReviewerUsernames(admin.page, {
        blockId: activeBlock.id,
        caseId,
      });
      pendingReview = {
        assignments,
        blockId: activeBlock.id,
        caseId,
      };
    }

    expect(pendingReview).not.toBeNull();
    await completeSecondaryReviewerTaskViaApi(reviewers[pendingReview!.assignments.B].page, {
      adminPage: admin.page,
      blockId: pendingReview!.blockId,
      caseId: pendingReview!.caseId,
      role: "B",
    });
    await completeSecondaryReviewerTaskViaApi(reviewers[pendingReview!.assignments.C].page, {
      adminPage: admin.page,
      blockId: pendingReview!.blockId,
      caseId: pendingReview!.caseId,
      role: "C",
    });
    await completeSecondaryReviewerTaskViaApi(reviewers[pendingReview!.assignments.D].page, {
      adminPage: admin.page,
      blockId: pendingReview!.blockId,
      caseId: pendingReview!.caseId,
      role: "D",
    });
    await advanceClockMinutesAsAdmin(admin.page, 1, "playwright_study_happy_finalize");

    const blocks = await getBlocks(admin.page);
    const blocksByLabel = Object.fromEntries(blocks.map((block) => [block.display_label, block]));
    expect(blocksByLabel["Block 1"]?.phase).toBe("complete");
    expect(blocksByLabel["Block 2"]?.phase).toBe("complete");
    expect(blocksByLabel["Block 3"]?.phase).toBe("phase_1_active");

    await assertNoAdminActionArtifacts(admin.page, blocksByLabel["Block 1"].id);
    await assertNoAdminActionArtifacts(admin.page, blocksByLabel["Block 2"].id);

    const overview = await getProgressOverview(admin.page);
    const componentCompleted = Object.fromEntries(
      overview.study_component_progress.map((row) => [row.key, row.completed_case_count]),
    );
    expect(overview.anes_a_workflow_progress.completed_case_count).toBeGreaterThanOrEqual(2);
    expect(componentCompleted.study_component_1).toBeGreaterThanOrEqual(2);
    expect(componentCompleted.study_component_2).toBeGreaterThanOrEqual(2);
    expect(componentCompleted.study_component_3).toBeGreaterThanOrEqual(2);
    expect(componentCompleted.study_component_4).toBeGreaterThanOrEqual(2);

    await ensureDashboard(raterA.page);
    await expect(raterA.page.getByTestId("create-case-link")).toBeVisible();
  } finally {
    await closeStudyActors(admin, raterA, raterB, raterC, raterD, raterE, raterF, raterG);
  }
});
