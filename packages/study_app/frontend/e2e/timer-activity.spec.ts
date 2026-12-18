import { expect, test, type Browser, type Page } from "./fixtures";

import {
  attestEligibilityReview,
  ensurePlanDrawerExpanded,
} from "./testUtils";
import {
  closeStudyActors,
  createAndCompleteAnesACase,
  createCaseAndOpenWorkflow,
  createStudyActor,
  finalizeAdminDispatch,
  getActivePhase1Block,
  getAssignedReviewerUsernames,
  openAdminPreview,
  openTaskFromDashboard,
  resetStudySimDatabase,
  setClockToBlockClose,
} from "./studySimUtils";

test.describe.configure({ mode: "serial" });
test.setTimeout(150_000);

test.beforeEach(() => {
  resetStudySimDatabase();
});

function timerToggle(page: Page) {
  return page.locator(".timer-panel .timer-icon-button:visible").first();
}

async function expectTimerRunning(page: Page) {
  await expect(timerToggle(page)).toHaveAttribute("aria-label", "Pause active timer");
}

async function expectTimerPaused(page: Page) {
  await expect(timerToggle(page)).toHaveAttribute("aria-label", "Resume active timer");
}

async function waitForIdlePause(page: Page) {
  await expect
    .poll(async () => timerToggle(page).getAttribute("aria-label"), {
      timeout: 40_000,
      intervals: [1_000],
    })
    .toBe("Resume active timer");
}

async function clearEligibilityReviewGate(page: Page) {
  const dialog = page.getByRole("dialog", { name: "Eligibility Review Required" });
  const planTextarea = page.getByTestId("task-plan-textarea");
  await Promise.race([
    dialog.waitFor({ state: "visible", timeout: 5_000 }).catch(() => undefined),
    planTextarea.waitFor({ state: "visible", timeout: 5_000 }).catch(() => undefined),
  ]);
  if (await dialog.isVisible().catch(() => false)) {
    await attestEligibilityReview(page);
  }
  await ensurePlanDrawerExpanded(page);
}

async function createPublishedReviewerTask(browser: Browser, role: "B" | "C" | "D" = "B") {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block = await getActivePhase1Block(admin.page);
    const caseId = await createAndCompleteAnesACase(raterA.page, {
      block,
      mrn: `TIMER-${role}-001`,
      procedureName: `Timer reviewer ${role} coverage`,
    });
    await setClockToBlockClose(admin.page, block, `playwright_timer_${role.toLowerCase()}_close`);
    await openAdminPreview(admin.page, {
      blockId: block.id,
      caseId,
    });
    await finalizeAdminDispatch(admin.page);
    const assignments = await getAssignedReviewerUsernames(admin.page, {
      blockId: block.id,
      caseId,
    });
    const reviewer = await createStudyActor(browser, assignments[role]);
    return {
      admin,
      block,
      caseId,
      raterA,
      reviewer,
    };
  } catch (error) {
    await closeStudyActors(admin, raterA);
    throw error;
  }
}

test("reviewer task inactivity pauses the timer and textarea interaction resumes it", async ({
  browser,
}) => {
  const { admin, block, caseId, raterA, reviewer } = await createPublishedReviewerTask(browser, "B");

  try {
    await openTaskFromDashboard(reviewer.page, block.display_label, caseId);
    await clearEligibilityReviewGate(reviewer.page);

    const planTextarea = reviewer.page.getByTestId("task-plan-textarea");
    await expect(planTextarea).toBeVisible();

    await planTextarea.click();
    await expectTimerRunning(reviewer.page);

    await waitForIdlePause(reviewer.page);
    await expectTimerPaused(reviewer.page);

    await planTextarea.click();
    await expectTimerRunning(reviewer.page);
  } finally {
    await closeStudyActors(admin, raterA, reviewer);
  }
});

test("wheel scrolling on a workflow page resumes the timer after idle auto-pause", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");

  try {
    const block = await getActivePhase1Block(admin.page);
    await createCaseAndOpenWorkflow(raterA.page, {
      block,
      mrn: "TIMER-A-WHEEL-001",
      procedureName: "Timer wheel resume coverage",
    });

    const firstTextarea = raterA.page.locator("textarea:visible").first();
    await expect(firstTextarea).toBeVisible();
    await expectTimerRunning(raterA.page);

    await waitForIdlePause(raterA.page);
    await expectTimerPaused(raterA.page);

    await firstTextarea.hover();
    await raterA.page.mouse.wheel(0, 500);
    await expectTimerRunning(raterA.page);
  } finally {
    await closeStudyActors(admin, raterA);
  }
});

test("responsive shell transitions do not pause an active workflow timer", async ({
  browser,
}) => {
  const admin = await createStudyActor(browser, "admin");
  const raterA = await createStudyActor(browser, "rater-a");
  const activityRequests: Array<{
    eventType: string | null;
    metadata: Record<string, unknown> | null;
  }> = [];

  raterA.page.on("request", (request) => {
    if (
      request.method() !== "POST" ||
      !/\/api\/tasks\/[^/]+\/activity$/.test(request.url())
    ) {
      return;
    }
    try {
      const payload = request.postDataJSON() as {
        event_type?: string;
        metadata?: Record<string, unknown>;
      };
      activityRequests.push({
        eventType: payload.event_type ?? null,
        metadata: payload.metadata ?? null,
      });
    } catch {
      activityRequests.push({
        eventType: null,
        metadata: null,
      });
    }
  });

  try {
    await raterA.page.setViewportSize({ width: 1280, height: 900 });

    const block = await getActivePhase1Block(admin.page);
    await createCaseAndOpenWorkflow(raterA.page, {
      block,
      mrn: "TIMER-A-RESPONSIVE-001",
      procedureName: "Timer responsive shell continuity coverage",
    });

    const firstTextarea = raterA.page.locator("textarea:visible").first();
    await expect(firstTextarea).toBeVisible();
    await expectTimerRunning(raterA.page);

    const baselineActivityCount = activityRequests.length;

    await raterA.page.setViewportSize({ width: 560, height: 900 });
    await expect(raterA.page.getByTestId("mobile-top-rail")).toBeVisible();
    await raterA.page.getByTestId("mobile-top-rail-navigation").click();
    await expectTimerRunning(raterA.page);

    await raterA.page.setViewportSize({ width: 1280, height: 900 });
    await expect(raterA.page.getByTestId("mobile-top-rail")).toHaveCount(0);
    await expectTimerRunning(raterA.page);

    const transitionActivity = activityRequests.slice(baselineActivityCount);

    expect(
      transitionActivity.some(
        (request) => request.metadata?.reason === "view_unmounted",
      ),
      "responsive shell transitions should not emit a view_unmounted pause",
    ).toBe(false);
    expect(
      transitionActivity.some(
        (request) =>
          request.eventType === "TASK_PAUSED" || request.eventType === "TASK_RESUMED",
      ),
      "responsive shell transitions should not emit pause/resume churn",
    ).toBe(false);
  } finally {
    await closeStudyActors(admin, raterA);
  }
});
