import { expect, test, type Page } from "./fixtures";

import {
  attestEligibilityReview,
  findDashboardTask,
  login,
  openDashboardTask,
  resetE2EDatabase,
} from "./testUtils";
import {
  createAndCompleteAnesACaseViaApi,
  createCaseAndOpenWorkflow,
  getActivePhase1Block,
} from "./studySimUtils";

test.describe.configure({ mode: "serial" });

test.beforeEach(() => {
  resetE2EDatabase();
});

async function clearFocusedElement(page: Page) {
  await page.evaluate(() => {
    const activeElement = document.activeElement;
    if (activeElement instanceof HTMLElement) {
      activeElement.blur();
    }
  });
}

async function pressInitialWorkflowTab(page: Page) {
  await clearFocusedElement(page);
  await page.keyboard.press("Tab");
}

test("editable Anes-A workflow starts Tab focus in the data-entry content, then cycles through header controls after Help", async ({
  page,
}) => {
  await login(page, "rater-a", "rater-a-pass");
  const block = await getActivePhase1Block(page);
  await createCaseAndOpenWorkflow(page, {
    block,
    mrn: "TABCHAIN-A",
    procedureName: "Workflow tab chain Anes-A",
  });

  const firstChartReviewField = page.getByTestId(
    "section-editor-textarea-patient_info",
  );
  await expect(firstChartReviewField).toBeVisible();

  await pressInitialWorkflowTab(page);

  await expect(firstChartReviewField).toBeFocused();
  await expect(page.getByTestId("page-nav-back")).not.toBeFocused();

  const helpHandle = page.getByRole("button", { name: /Show .*Help/ }).first();
  await helpHandle.focus();
  await expect(helpHandle).toBeFocused();

  await page.keyboard.press("Tab");

  await expect(page.getByTestId("page-nav-back")).toBeFocused();
});

test("reviewer workflow starts Tab focus in the plan drawer and opens it as part of the workflow chain", async ({
  page,
}) => {
  await login(page, "rater-b", "rater-b-pass");
  const task = await findDashboardTask(page, { completed: false, role: "B" });
  await openDashboardTask(page, task);
  await attestEligibilityReview(page);

  await pressInitialWorkflowTab(page);

  await expect(page.getByTestId("task-plan-textarea")).toBeVisible();
  await expect(page.getByTestId("task-plan-textarea")).toBeFocused();
  await expect(page.getByTestId("page-nav-back")).not.toBeFocused();
});

test("read-only workflow pages use the main content tab entry instead of falling back to header navigation", async ({
  page,
}) => {
  await login(page, "rater-a", "rater-a-pass");
  const block = await getActivePhase1Block(page);
  const caseId = await createAndCompleteAnesACaseViaApi(page, {
    block,
    mrn: "TABCHAIN-RO",
    procedureName: "Workflow tab chain read only",
  });
  await page.goto(`/cases/${caseId}?view=manual_chart_review`);
  await expect(
    page.getByRole("heading", { name: "Manual Chart Review", exact: true }),
  ).toBeVisible();

  await pressInitialWorkflowTab(page);

  await expect(page.locator('[data-workflow-tab-entry="true"]')).toBeFocused();
  await expect(page.getByTestId("page-nav-back")).not.toBeFocused();
});
