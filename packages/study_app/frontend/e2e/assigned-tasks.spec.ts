import { CHART_REVIEW_SECTIONS } from "../src/studyConfig";
import { expect, test } from "./fixtures";

import {
  attestEligibilityReview,
  cancelPlanLock,
  confirmPlanLock,
  completeUtilityQuestionnaire,
  ensureDashboardAfterWorkflowSubmit,
  ensurePlanDrawerExpanded,
  findDashboardTask,
  expectTooltipFromFocus,
  login,
  openDashboardTask,
  readUtilityExport,
  resetE2EDatabase,
} from "./testUtils";

test.describe.configure({ mode: "serial" });

const TASK_PLAN_LOCK_CONFIRMATION_MESSAGE =
  "Submitting your Anesthetic Plan is final and you will no longer be able to edit the Anesthetic Plan.";

const SUBSET_SELECTED_TOOLTIP_MESSAGE =
  "Subset-selected cases are automatically determined and involve additional evaluation from Anes-A, Anes-C & Anes-D. All cases are evaluated by Anes-B.";

test.beforeEach(() => {
  resetE2EDatabase();
});

test("Anes-B assignee can complete the utility workflow", async ({ page }) => {
  await login(page, "rater-b", "rater-b-pass");
  const task = await findDashboardTask(page, { completed: false, role: "B" });
  await openDashboardTask(page, task);
  await expect(page.getByTestId("page-path-segment-0")).toHaveText("Task Dashboard");
  await expect(page.getByTestId("page-path-segment-2")).toHaveText("Anes-B Evaluation");
  await attestEligibilityReview(page);
  await expect(page.locator(".app-toast").first()).toContainText(
    "Eligibility confirmed. You can continue this task.",
  );
  await ensurePlanDrawerExpanded(page);
  await page.getByTestId("task-plan-textarea").fill("Completed B-role plan");
  await page.getByTestId("task-plan-complete").click();
  await cancelPlanLock(page, TASK_PLAN_LOCK_CONFIRMATION_MESSAGE);
  await expect(page.getByTestId("task-plan-textarea")).toBeVisible();
  await page.getByTestId("task-plan-complete").click();
  await confirmPlanLock(page, TASK_PLAN_LOCK_CONFIRMATION_MESSAGE);
  await expect(page.getByTestId("submit-utility-questionnaire")).toBeVisible();
  await expect(page.getByText("Task summary")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Manual Chart Review vs ChatEHR Chart Review" })).toHaveCount(0);
  const questionnaireHeading = page.getByRole("heading", { name: "Utility Questionnaire" });
  await expect(questionnaireHeading).toBeVisible();
  await expect(page.getByTestId("workflow-step-plan")).toBeVisible();
  await page.getByTestId("workflow-step-plan").click();
  await ensurePlanDrawerExpanded(page);
  await expect(page.getByTestId("task-plan-textarea")).toHaveCount(0);
  await expect(page.getByText("Completed B-role plan")).toBeVisible();
  await expect(page.getByTestId("task-plan-complete")).toHaveCount(0);
  await page.goBack();
  await expect(questionnaireHeading).toBeVisible();
  await completeUtilityQuestionnaire(page, task.caseId);
  await page.getByTestId("submit-utility-questionnaire").click();
  await ensureDashboardAfterWorkflowSubmit(page);
  await expect(page.locator(".app-toast").first()).toContainText("Task submitted.");
  await expect
    .poll(async () => {
      try {
        return (await findDashboardTask(page, { caseId: task.caseId, completed: true, role: "B" })).taskId;
      } catch {
        return null;
      }
    })
    .toBeTruthy();
});

test("Anes-D assignee can complete the efficiency workflow", async ({ page }) => {
  await login(page, "rater-d", "rater-d-pass");
  const task = await findDashboardTask(page, { completed: false, role: "D" });
  await openDashboardTask(page, task);
  await attestEligibilityReview(page);
  await expect(page.getByRole("heading", { name: "ChatEHR Chart Review" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Manual Chart Review" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Efficiency Questionnaire" })).toHaveCount(0);
  await ensurePlanDrawerExpanded(page);
  await page.getByTestId("task-plan-textarea").fill("Completed D-role plan");
  await page.getByTestId("task-plan-complete").click();
  await confirmPlanLock(page, TASK_PLAN_LOCK_CONFIRMATION_MESSAGE);
  await expect(page.getByRole("heading", { name: "Efficiency Questionnaire" })).toBeVisible();
  await expect(page.getByTestId("section-editor-readonly")).toBeVisible();
  const noRadio = page.locator('input[name="efficiency-additional-manual-chart-review"][value="false"]');
  await noRadio.click({ force: true });
  await expect(noRadio).toBeChecked();
  await expect(page.getByLabel("What was missing or why was extra review required?")).toHaveCount(0);
  await page.getByTestId("submit-efficiency-questionnaire").click();
  await ensureDashboardAfterWorkflowSubmit(page);
  await expect(page.locator(".app-toast").first()).toContainText("Task submitted.");
  await expect
    .poll(async () => {
      try {
        return (await findDashboardTask(page, { caseId: task.caseId, completed: true, role: "D" })).taskId;
      } catch {
        return null;
      }
    })
    .toBeTruthy();
});

test("offline mode shows the banner and blocks authoritative actions", async ({ page, context }) => {
  await login(page, "rater-a", "rater-a-pass");
  await page.getByTestId("create-case-link").click();
  await expect(page.getByTestId("create-case-submit")).toBeVisible();
  await context.setOffline(true);
  await expect(page.getByText("Offline. Your browser reports no internet connection.")).toBeVisible();
  await expect(page.getByTestId("create-case-submit")).toBeDisabled();
});

test("rater sees lifecycle help on the dashboard and case info summary", async ({ page }) => {
  await login(page, "rater-d", "rater-d-pass");

  await expect(page.getByLabel("Task Dashboard help")).toHaveCount(0);

  await expectTooltipFromFocus(
    page,
    page.getByLabel("Personal Goal help"),
    "Number of cases in each Role vs. Personal Target across the entire study.",
  );

  await expectTooltipFromFocus(
    page,
    page.getByLabel("Blocks panel help"),
    'Each block row summarizes number of Cases Completed vs. Remaining for that block.',
  );

  await expectTooltipFromFocus(
    page,
    page.getByLabel("Pending tasks help"),
    "Tasks that have been Assigned or are In-Progress. Click on a task to start or resume.",
  );

  await expectTooltipFromFocus(
    page,
    page.getByLabel("Completed tasks help"),
    "Tasks that have been Completed. Click on a task to review.",
  );

  const task = await findDashboardTask(page, { completed: false, role: "D" });
  await openDashboardTask(page, task);
  await attestEligibilityReview(page);

  const subsetRowHelp = page
    .locator(".compact-info-row")
    .filter({ hasText: "Subset selected" })
    .locator(".help-tip-wrap")
    .first();
  await expectTooltipFromFocus(
    page,
    subsetRowHelp,
    SUBSET_SELECTED_TOOLTIP_MESSAGE,
  );
});

test("required utility grades reach the admin view and CSV export", async ({ page, browser }) => {
  await login(page, "rater-b", "rater-b-pass");
  const task = await findDashboardTask(page, { completed: false, role: "B" });
  await openDashboardTask(page, task);
  await attestEligibilityReview(page);
  await ensurePlanDrawerExpanded(page);
  await page.getByTestId("task-plan-textarea").fill("Plan for a synthetic case");
  await page.getByTestId("task-plan-complete").click();
  await confirmPlanLock(page, TASK_PLAN_LOCK_CONFIRMATION_MESSAGE);
  for (const { key } of CHART_REVIEW_SECTIONS) {
    const rating = key === "patient_info" ? "helpful" : key === "indication" ? "harmful" : "not-helpful";
    const radio = page.getByTestId(`utility-rating-${key}-${rating}`);
    await radio.evaluate((node) => node.scrollIntoView({ block: "center" }));
    await radio.check();
    if (rating !== "not-helpful") {
      await page.getByTestId(`utility-rationale-${key}`).fill("Synthetic " + rating + " rationale");
    }
  }
  await page.locator('input[name="near-miss"][value="true"]').check();
  await page.getByPlaceholder(/What critical issue/).fill("A newly identified risk");
  await page.locator('input[name="clinical-impact"][value="Changed Plan"]').check();
  await page.getByPlaceholder(/changed the anesthetic plan/).fill("Updated plan");
  const grades = {
    patient_info_harm_severity: "0", patient_info_operational_consequence: "0",
    indication_harm_severity: "2", indication_operational_consequence: "1",
    near_miss_harm_severity: "3", near_miss_operational_consequence: "2",
    clinical_impact_harm_severity: "1", clinical_impact_operational_consequence: "1",
  };
  // The demo can start with case-level grades. Exercise all eight empty controls.
  for (const field of Object.keys(grades)) {
    await page.getByTestId(field).selectOption("");
  }
  const submit = page.getByTestId("submit-utility-questionnaire");
  await submit.click();
  await expect(page.locator(".validation-summary li")).toHaveCount(8);
  for (const [field, value] of Object.entries(grades)) {
    await page.getByTestId(field).selectOption(value);
  }
  await submit.click();
  await ensureDashboardAfterWorkflowSubmit(page);
  const admin = await browser.newPage();
  try {
    await login(admin, "admin", "admin-pass");
    await admin.goto(`/tasks/${task.taskId}?origin=cases&persona=admin&view=utility_questionnaire`);
    for (const [field, value] of Object.entries(grades)) {
      await expect(admin.getByTestId(field)).toBeDisabled();
      await expect(admin.getByTestId(field)).toHaveValue(value);
    }
  } finally {
    await admin.close();
  }
  expect(readUtilityExport(task.taskId)).toMatchObject(grades);
});
