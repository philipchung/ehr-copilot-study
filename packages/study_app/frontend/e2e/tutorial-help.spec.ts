import { expect, test, type Page } from "./fixtures";

import {
  ensureDashboard,
  fillCaseIdentity,
  fillNewCaseDates,
  listDashboardTasks,
  login,
  resetE2EDatabase,
} from "./testUtils";

async function expectAnnotationWithinPreview(page: Page, anchorSelector: string) {
  await expect(page.getByTestId("tutorial-annotation-card")).toBeVisible();
  await expect(page.getByTestId("tutorial-preview-surface")).toBeVisible();
  await expect(page.locator(anchorSelector)).toBeVisible();
}

async function expectSelectedTutorialStep(page: Page, value: string) {
  const stepPicker = page.getByTestId("tutorial-top-rail").getByLabel("Tutorial Step");
  await expect(stepPicker).toHaveValue(value);
}

test.describe.configure({ mode: "serial" });

test.beforeEach(() => {
  resetE2EDatabase();
});

test("rater help drawer deep-links into tutorial and tutorial exits without mutating dashboard tasks", async ({
  page,
}) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  const initialPendingTaskCount = (await listDashboardTasks(page)).filter((task) => !task.completed)
    .length;

  await page.getByRole("button", { name: "Show Task Dashboard Help" }).click();
  await expect(
    page.getByRole("button", { name: "Close Task Dashboard Help" }),
  ).toBeVisible();
  await expect(
    page.getByRole("dialog", { name: "Task Dashboard Help" }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Open matching Tutorial section" }).click();

  await page.waitForURL((url) => url.pathname === "/tutorial/dashboard");
  await expect(page.getByTestId("tutorial-top-rail")).toBeVisible();
  await expectSelectedTutorialStep(page, "dashboard:dashboard_overview");
  await expectAnnotationWithinPreview(page, '[data-tutorial-anchor="dashboard-blocks-panel"]');

  await page.getByTestId("tutorial-top-rail").getByRole("button", { name: "Next" }).click({
    force: true,
  });
  await expect(page.getByTestId("tutorial-top-rail")).toBeVisible();
  await expectSelectedTutorialStep(page, "dashboard:dashboard_task_lists");

  await page.getByTestId("tutorial-top-rail").getByLabel("Tutorial Step").selectOption(
    "anes_a:anes_a_new_case",
  );
  await expectSelectedTutorialStep(page, "anes_a:anes_a_new_case");
  await expect(page.getByRole("heading", { name: "Create Case" })).toBeVisible();

  await page.getByTestId("tutorial-top-rail").getByRole("button", { name: "Next" }).click({
    force: true,
  });
  await expect(page.getByTestId("tutorial-top-rail")).toBeVisible();
  await expectSelectedTutorialStep(page, "anes_a:anes_a_manual_chart_review");
  await expect(
    page.getByRole("heading", { name: "MT · 2030-03-07 · General Surgery" }),
  ).toBeVisible();
  await expect(page.locator('[data-tutorial-anchor="workflow-status-panel"]')).toBeVisible();
  await page.setViewportSize({ width: 1080, height: 720 });
  const topRail = page.getByTestId("tutorial-top-rail");
  await expect(topRail).toBeVisible();
  await expect(
    topRail.getByRole("button", { name: "Start from beginning" }),
  ).toBeVisible();
  await expect(
    topRail.getByRole("button", { name: "Start from beginning" }),
  ).toHaveAttribute("title", "Start from beginning");
  await expect(topRail.getByRole("button", { name: "Exit Tutorial" })).toHaveAttribute(
    "title",
    "Exit Tutorial",
  );
  await expect(topRail.getByLabel("Tutorial Step")).toBeVisible();
  await expect(page.getByTestId("workflow-step-submitted")).toBeVisible();
  await expectAnnotationWithinPreview(page, '[data-tutorial-anchor="anes-a-manual-sections-editor"]');

  const manualScrollMetrics = await page
    .locator(".tutorial-preview-surface .page-layout-body")
    .first()
    .evaluate((element) => ({
      clientHeight: element.clientHeight,
      overflowY: getComputedStyle(element).overflowY,
      scrollHeight: element.scrollHeight,
    }));
  expect(manualScrollMetrics.overflowY).toBe("auto");
  expect(manualScrollMetrics.scrollHeight).toBeGreaterThan(manualScrollMetrics.clientHeight);

  await page.getByRole("button", { name: "Maximize Anesthetic Plan drawer height" }).click();
  const tutorialSubmitButton = page
    .getByTestId("tutorial-preview-surface")
    .getByTestId("manual-chart-review-complete");
  await expect(tutorialSubmitButton).toBeVisible();
  const [previewSurfaceBox, tutorialSubmitBox] = await Promise.all([
    page.getByTestId("tutorial-preview-surface").boundingBox(),
    tutorialSubmitButton.boundingBox(),
  ]);
  expect(previewSurfaceBox).not.toBeNull();
  expect(tutorialSubmitBox).not.toBeNull();
  expect((tutorialSubmitBox?.y ?? 0) + (tutorialSubmitBox?.height ?? 0)).toBeLessThanOrEqual(
    (previewSurfaceBox?.y ?? 0) + (previewSurfaceBox?.height ?? 0),
  );

  await page.getByTestId("tutorial-top-rail").getByRole("button", { name: "Next" }).click({
    force: true,
  });
  await expectSelectedTutorialStep(page, "anes_a:anes_a_chat_ehr_chart_review");
  await expectAnnotationWithinPreview(page, '[data-tutorial-anchor="anes-a-chat-sections-editor"]');

  await page.getByRole("button", { name: "Next" }).click();
  await expectSelectedTutorialStep(page, "anes_a:anes_a_updated_plan");
  await expectAnnotationWithinPreview(page, '[data-tutorial-anchor="anes-a-updated-plan-drawer"]');
  await expect(
    page.locator('[data-tutorial-anchor="anes-a-updated-plan-drawer"][data-tutorial-active="true"]'),
  ).toBeVisible();

  await page.getByRole("button", { name: "Next" }).click();
  await expectSelectedTutorialStep(page, "anes_a:anes_a_utility_questionnaire");
  await expectAnnotationWithinPreview(
    page,
    '[data-tutorial-anchor="anes-a-utility-questionnaire-editor"]',
  );
  await expect(page.locator('[data-tutorial-anchor="anes-a-updated-plan-drawer"]')).not.toHaveClass(
    /expanded/,
  );

  await page.getByTestId("tutorial-top-rail").getByLabel("Tutorial Step").selectOption(
    "anes_d:reviewer_plan",
  );
  await expect(page.getByTestId("tutorial-top-rail")).toBeVisible();
  await expectSelectedTutorialStep(page, "anes_d:reviewer_plan");
  await expect(page.locator('[data-tutorial-anchor="workflow-status-panel"]')).toBeVisible();
  await expectAnnotationWithinPreview(page, '[data-tutorial-anchor="reviewer-plan-drawer"]');
  await expect(page.getByTestId("workflow-step-submitted")).toBeVisible();

  await page.getByTestId("tutorial-top-rail").getByLabel("Tutorial Step").selectOption(
    "anes_d:reviewer_efficiency_questionnaire",
  );
  await expectSelectedTutorialStep(page, "anes_d:reviewer_efficiency_questionnaire");

  await page.getByRole("button", { name: "Exit Tutorial" }).click();
  await ensureDashboard(page);
  await expect
    .poll(async () => (await listDashboardTasks(page)).filter((task) => !task.completed).length)
    .toBe(initialPendingTaskCount);
});

test("sidebar tutorial entry returns the user to the same workflow page on exit", async ({
  page,
}) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "TUTORIAL-RETURN-001");
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill("Tutorial return workflow");
  await page.getByTestId("create-case-submit").click();

  await page.waitForURL((url) => url.pathname.startsWith("/cases/"));
  await expect(page.locator('[data-tutorial-anchor="workflow-status-panel"]')).toBeVisible();
  const workflowUrl = page.url();

  await page.getByRole("link", { name: "Tutorial", exact: true }).click();
  await page.waitForURL((url) => url.pathname === "/tutorial/dashboard");
  await expect(page.getByTestId("tutorial-top-rail")).toBeVisible();
  await expectSelectedTutorialStep(page, "dashboard:dashboard_overview");

  await page.getByRole("button", { name: "Exit Tutorial" }).click();
  await expect(page).toHaveURL(workflowUrl);
  await expect(page.locator('[data-tutorial-anchor="workflow-status-panel"]')).toBeVisible();
});
