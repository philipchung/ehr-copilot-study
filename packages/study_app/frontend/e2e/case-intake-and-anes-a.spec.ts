import { expect, test, type Page } from "./fixtures";

import {
  buildChatEhrRaw,
  cancelPlanLock,
  confirmPlanLock,
  completeUtilityQuestionnaire,
  ensurePlanDrawerExpanded,
  ensureDashboard,
  ensureDashboardAfterWorkflowSubmit,
  fillCaseIdentity,
  fillNewCaseDates,
  fillVisibleTextareas,
  login,
  prepareManualChartReviewSubmit,
  resetE2EDatabase,
} from "./testUtils";
import { setRuntimeGoalCounts } from "./studySimUtils";

test.describe.configure({ mode: "serial" });

const INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE =
  "Submitting your Manual Chart Review & Plan is final and you will no longer be able to edit the Manual Chart Review or Anesthetic Plan before ChatEHR Chart Review.";

const UPDATED_PLAN_LOCK_CONFIRMATION_MESSAGE =
  "Submitting your Updated Anesthetic Plan is final and you will no longer be able to edit this workflow step and prior steps.";

async function expectAnesAWorkflow(page: Page) {
  const workflowBreadcrumb = page.getByTestId("page-path-segment-2");
  if (await workflowBreadcrumb.count()) {
    await expect(workflowBreadcrumb).toHaveText(/Anes-A (Workflow|Manual Chart Review & Plan)/);
    return;
  }
  await expect(page.getByText("Manual Chart Review & Plan", { exact: true })).toBeVisible();
}

async function createAnesACase(
  page: Page,
  options: {
    mrn: string;
    procedureName: string;
    specialty?: string;
  },
) {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, options.mrn);
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", {
      name: options.specialty ?? "Cardiothoracic & Vascular Surgery",
      exact: true,
    })
    .check();
  await page.getByTestId("create-case-procedure-name").fill(options.procedureName);
  await page.getByTestId("create-case-submit").click();
  await expectAnesAWorkflow(page);
}

async function forceSubsetSelectionForCreatedCases(page: Page) {
  await login(page, "admin", "admin-pass");
  await setRuntimeGoalCounts(page, {
    component1GoalCases: 1000,
    component4GoalCases: 1000,
    reason: "e2e_force_subset_path",
  });
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL(/\/login$/);
}

async function openManualChartReviewPlanLock(page: Page) {
  const dialog = page.getByRole("dialog", { name: "Submit Anesthetic Plan" });
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const submitButton = await prepareManualChartReviewSubmit(page);
    await page.waitForTimeout(750);
    await expect(page.getByTestId("sync-status-badge")).toHaveText("Server Synced", {
      timeout: 20_000,
    });
    await expect(submitButton).toBeEnabled({ timeout: 20_000 });
    await submitButton.click();
    if (
      await dialog
        .waitFor({ state: "visible", timeout: 3_000 })
        .then(() => true)
        .catch(() => false)
    ) {
      return;
    }
  }
  await expect(dialog).toBeVisible();
}

test.beforeEach(() => {
  resetE2EDatabase();
});

test("manual chart review row-header typography matches the comparison table", async ({ page }) => {
  await createAnesACase(page, {
    mrn: "TEST9040",
    procedureName: "Typography parity browser test",
  });

  await expect(page.getByRole("heading", { name: "Manual Chart Review", exact: true })).toBeVisible();
  const manualRowHeader = page
    .locator(".section-editor-table .workflow-frozen-comparison-row-header-cell")
    .first();
  await expect(manualRowHeader).toBeVisible();
  const manualFontSize = await manualRowHeader.evaluate((element) =>
    window.getComputedStyle(element).fontSize,
  );

  await fillVisibleTextareas(page, "Typography manual");
  await ensurePlanDrawerExpanded(page, { textareaTestId: "initial-plan-textarea" });
  await page.getByTestId("initial-plan-textarea").fill("Typography parity initial plan");
  await openManualChartReviewPlanLock(page);
  await confirmPlanLock(page, INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE);

  await page.getByTestId("open-chat-ehr-modal").click();
  await page.getByTestId("chat-ehr-raw-text").fill(buildChatEhrRaw("Typography ChatEHR output"));
  await page.getByRole("button", { name: "Auto-parse ChatEHR" }).click();
  await expect(page.locator(".app-toast").first()).toContainText("ChatEHR draft auto-parsed.");
  await page.getByTestId("chat-ehr-lookback-3_months").check();
  await page.getByTestId("chat-ehr-chart-review-complete").click();

  await expect(
    page.getByRole("heading", { name: "Manual Chart Review vs ChatEHR Chart Review" }),
  ).toBeVisible();
  const comparisonRowHeader = page
    .locator(".comparison-table .workflow-frozen-comparison-row-header-cell")
    .first();
  await expect(comparisonRowHeader).toBeVisible();
  const comparisonFontSize = await comparisonRowHeader.evaluate((element) =>
    window.getComputedStyle(element).fontSize,
  );

  expect(comparisonFontSize).toBe(manualFontSize);
});

test("expanded Anes-A manual plan drawer stretches the textarea to the drawer width", async ({ page }) => {
  await createAnesACase(page, {
    mrn: "TEST9042",
    procedureName: "Drawer width browser test",
  });

  await expect(page.getByRole("heading", { name: "Manual Chart Review", exact: true })).toBeVisible();
  const drawerToggle = page.locator(".bottom-drawer-toggle").first();
  await drawerToggle.click();

  const textarea = page.getByTestId("initial-plan-textarea");
  const scrollBody = page.locator(".plan-drawer-scroll-body").first();
  await expect(textarea).toBeVisible();
  await expect(scrollBody).toBeVisible();

  const widths = await Promise.all([
    textarea.evaluate((element) => Math.round(element.getBoundingClientRect().width)),
    scrollBody.evaluate((element) => Math.round(element.getBoundingClientRect().width)),
  ]);
  const [textareaWidth, scrollBodyWidth] = widths;

  expect(textareaWidth).toBeGreaterThan(400);
  expect(textareaWidth / scrollBodyWidth).toBeGreaterThan(0.9);
  expect(Math.abs(scrollBodyWidth - textareaWidth)).toBeLessThanOrEqual(40);
});

test("editable Anes-A workflow auto-starts the active timer on load", async ({ page }) => {
  await createAnesACase(page, {
    mrn: "TEST9043",
    procedureName: "Anes-A timer auto-start browser test",
  });

  const timerButton = page.getByRole("button", { name: /active timer/i });
  await expect(timerButton).toHaveAttribute("aria-label", "Pause active timer");
});

test.describe("mobile manual chart review", () => {
  test.use({ viewport: { width: 430, height: 932 } });

  test("renders the shared mobile card editor with inline blank actions", async ({ page }) => {
    await createAnesACase(page, {
      mrn: "TEST9041",
      procedureName: "Mobile manual editor browser test",
    });

    await expect(page.getByRole("heading", { name: "Manual Chart Review", exact: true })).toBeVisible();
    await expect(page.locator(".chart-review-mobile-card").first()).toBeVisible();
    await expect(page.getByRole("columnheader", { name: "Section" })).toHaveCount(0);
    await expect(page.getByRole("columnheader", { name: "Manual Chart Review" })).toHaveCount(0);
    await expect(page.getByTestId("section-editor-blank-toggle-patient_info")).toBeVisible();
    await expect(page.getByTestId("section-editor-textarea-patient_info")).toBeVisible();
  });
});

test("duplicate case creation is blocked and can open the existing case", async ({ page }) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "TEST9020", "Morgan", "Duplicate");
  await fillNewCaseDates(page);
  await page.getByRole("radio", { name: "General Surgery", exact: true }).check();
  await page.getByTestId("create-case-procedure-name").fill("Initial duplicate target");
  await page.getByTestId("create-case-submit").click();
  await expectAnesAWorkflow(page);

  await page.goto("/");
  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("inpatient_preop_service");
  await fillCaseIdentity(page, "TEST9020", "Morgan", "Duplicate");
  await fillNewCaseDates(page);
  await page.getByRole("radio", { name: "General Surgery", exact: true }).check();
  await page.getByTestId("create-case-procedure-name").fill("Changed procedure wording");
  await page.getByTestId("create-case-submit").click();

  const reminderDialog = page.getByRole("dialog", { name: "Anes-A Case Entry Reminder" });
  await expect(reminderDialog).toBeVisible();
  await reminderDialog.getByRole("button", { name: "Proceed with Case Creation" }).click();

  const duplicateDialog = page.getByRole("dialog", { name: "Possible Duplicate Case" });
  await expect(duplicateDialog).toBeVisible();
  await expect(
    duplicateDialog.getByText(
      "A case with the same MRN, specialty, and procedure date already exists.",
    ),
  ).toBeVisible();
  await expect(duplicateDialog.getByRole("button", { name: "Open Existing Case" })).toBeVisible();
  await duplicateDialog.getByRole("button", { name: "Open Existing Case" }).click();
  await expectAnesAWorkflow(page);
});

test("rater can create a case and complete the Anes-A workflow", async ({ page }) => {
  test.setTimeout(180_000);
  await forceSubsetSelectionForCreatedCases(page);
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await expect(page.getByTestId("page-path-segment-0")).toHaveText("Task Dashboard");
  await expect(page.getByTestId("page-nav-back")).toBeDisabled();

  await page.getByTestId("create-case-link").click();
  await expect(page.getByTestId("page-path-segment-0")).toHaveText("Task Dashboard");
  await expect(page.getByTestId("page-path-segment-1")).toHaveText("New Case");
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "TEST9001");
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill("Carotid Endarterectomy");
  await page.getByTestId("create-case-submit").click();

  await expectAnesAWorkflow(page);
  const createdCaseId = page.url().match(/\/cases\/([0-9A-F]{8})/)?.[1];
  expect(createdCaseId).toBeTruthy();
  await expect(page.getByText("Test Patient")).toBeVisible();
  await expect(page.getByTestId("page-path-segment-0")).toHaveText("Task Dashboard");
  await expect(page.getByTestId("page-path-segment-2")).toHaveText(
    /Anes-A (Workflow|Manual Chart Review & Plan)/,
  );
  await expect(page.getByTestId("workflow-step-manual_chart_review")).toBeVisible();
  await expect(
    page.getByText(
      "15-Section Manual Chart Review: Follow your typical chart review and data gathering practice",
      { exact: false },
    ),
  ).toBeVisible();
  await expect(
    page.getByRole("button", {
      name: /Enter the chart-derived content for each Manual Chart Review section/i,
    }),
  ).toHaveCount(0);
  await expect(page.getByLabel("Patient Info section help")).toBeVisible();
  await fillVisibleTextareas(page, "Manual section");
  await ensurePlanDrawerExpanded(page, { textareaTestId: "initial-plan-textarea" });

  await page.getByTestId("initial-plan-textarea").fill("Initial anesthetic plan for browser test");
  await page.getByRole("button", { name: "Maximize Anesthetic Plan drawer height" }).click();
  await openManualChartReviewPlanLock(page);
  await cancelPlanLock(page, INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE);
  await expect(page.getByTestId("initial-plan-textarea")).toBeVisible();
  await openManualChartReviewPlanLock(page);
  await confirmPlanLock(page, INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE);

  await page.getByTestId("open-chat-ehr-modal").click();
  await page.getByTestId("chat-ehr-raw-text").fill(buildChatEhrRaw("Auto parsed browser output"));
  await page.getByRole("button", { name: "Auto-parse ChatEHR" }).click();
  await expect(page.locator(".app-toast").first()).toContainText("ChatEHR draft auto-parsed.");
  await page.getByTestId("chat-ehr-lookback-3_months").check();
  await expect(page.getByTestId("chat-ehr-chart-review-complete")).toBeVisible();
  await page.getByTestId("chat-ehr-chart-review-complete").click();

  await ensurePlanDrawerExpanded(page, { textareaTestId: "updated-plan-textarea" });
  await expect(page.getByLabel("Red Flags section help")).toBeVisible();
  await page.getByTestId("updated-plan-textarea").fill("Updated anesthetic plan for subset-selected case");
  await page.getByTestId("updated-plan-complete").click();
  await confirmPlanLock(page, UPDATED_PLAN_LOCK_CONFIRMATION_MESSAGE);

  await completeUtilityQuestionnaire(page, "Subset");
  await expect(page.getByLabel("Medications section help")).toBeVisible();
  await Promise.all([
    page.waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        response.url().includes("/workflow-command") &&
        response.status() === 200,
    ),
    page.getByTestId("submit-anes-a-questionnaire").click(),
  ]);
  await ensureDashboardAfterWorkflowSubmit(page);
  await expect(page.getByRole("link", { name: new RegExp(createdCaseId!) })).toBeVisible();
});

test("Anes-A owners can add and remove participants from the case workflow", async ({ page }) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "TEST9011");
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill("Participant manager browser test");
  const createParticipantsCard = page.locator(".page-card").filter({
    has: page.getByText("Anesthetists involved in this case"),
  }).first();
  await expect(createParticipantsCard.getByText("Avery Chen")).toBeVisible();
  await expect(createParticipantsCard.getByText("Anes-A assignee")).toBeVisible();
  await expect(
    createParticipantsCard.locator(".assignment-preview-status-badge", {
      hasText: "Required",
    }),
  ).toBeVisible();
  await createParticipantsCard.getByTestId("create-case-participant-picker").selectOption(
    "Jordan Patel (rater-b)",
  );
  const createJordanToken = createParticipantsCard.locator(".selected-rater-token").filter({
    hasText: "Jordan Patel",
  });
  await expect(createJordanToken).toHaveCount(1);
  await createParticipantsCard.getByRole("button", { name: "Remove Jordan Patel" }).click();
  await expect(createJordanToken).toHaveCount(0);
  await page.getByTestId("create-case-submit").click();

  await page.getByTestId("workflow-anesthetists-button").click();
  const participantsDialog = page.getByRole("dialog", { name: "Anesthetists on Case" });
  await expect(participantsDialog.getByText("Anes-A assignee")).toBeVisible();
  await expect(page.locator(".app-toast").first()).toContainText("Created case");

  await participantsDialog.getByTestId("workflow-anesthetists-picker").selectOption(
    "Jordan Patel (rater-b)",
  );
  await expect(participantsDialog.getByText("Jordan Patel")).toBeVisible();
  await expect(page.locator(".app-toast").first()).toContainText(
    "Added Jordan Patel to the case anesthetist list.",
  );

  const jordanRow = participantsDialog.locator(".selected-rater-token").filter({
    hasText: "Jordan Patel",
  });
  await jordanRow.getByRole("button", { name: "Remove Jordan Patel" }).click();
  await page.getByPlaceholder("Removal reason").fill(
    "Browser test removal after confirming owner controls.",
  );
  await page.getByRole("button", { name: "Remove Anesthetist" }).click();
  await expect(jordanRow).toHaveCount(0);
  await expect(page.locator(".app-toast").first()).toContainText(
    "Removed Jordan Patel from the case anesthetist list.",
  );
  await expect(participantsDialog.getByText("Anes-A assignee")).toBeVisible();
});

test("ChatEHR manual cleanup fallback is available when parsing misses a section", async ({ page }) => {
  await forceSubsetSelectionForCreatedCases(page);
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "TEST9002");
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill("VATS Lobectomy");
  await page.getByTestId("create-case-submit").click();

  await expectAnesAWorkflow(page);
  await fillVisibleTextareas(page, "Manual fallback");
  await ensurePlanDrawerExpanded(page, { textareaTestId: "initial-plan-textarea" });
  await page.getByTestId("initial-plan-textarea").fill("Initial fallback plan");
  await openManualChartReviewPlanLock(page);
  await confirmPlanLock(page, INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE);

  await page.getByTestId("open-chat-ehr-modal").click();
  await page
    .getByTestId("chat-ehr-raw-text")
    .fill(buildChatEhrRaw("Partial parse browser output", { omitLastSection: true }));
  await page.getByRole("button", { name: "Auto-parse ChatEHR" }).click();
  await page.getByTestId("chat-ehr-lookback-3_months").check();
  await expect(page.getByTestId("chat-ehr-chart-review-complete")).toBeVisible();

  const areas = page.locator("textarea:visible");
  const count = await areas.count();
  for (let index = 0; index < count; index += 1) {
    const current = await areas.nth(index).inputValue();
    if (!current.trim()) {
      await areas.nth(index).fill("Manual cleanup content");
    }
  }

  await page.getByTestId("chat-ehr-chart-review-complete").click();
  await ensurePlanDrawerExpanded(page, { textareaTestId: "updated-plan-textarea" });
});

test("study prompt can be copied to the clipboard from the ChatEHR step", async ({
  page,
  context,
}) => {
  const procedureDate = "2026-03-24";
  const procedureName = "Prompt copy browser test";
  await context.grantPermissions(["clipboard-read", "clipboard-write"], {
    origin: "http://127.0.0.1:4174",
  });
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "TEST9003");
  await fillNewCaseDates(page, { procedureDate });
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill(procedureName);
  await page.getByTestId("create-case-submit").click();

  await expectAnesAWorkflow(page);
  await fillVisibleTextareas(page, "Prompt copy manual");
  await ensurePlanDrawerExpanded(page, { textareaTestId: "initial-plan-textarea" });
  await page.getByTestId("initial-plan-textarea").fill("Initial plan for prompt copy");
  await openManualChartReviewPlanLock(page);
  await confirmPlanLock(page, INITIAL_PLAN_LOCK_CONFIRMATION_MESSAGE);

  await page.getByRole("button", { name: "Show Prompt", exact: true }).click();
  const promptDialog = page.getByRole("dialog", { name: "Study Prompt" });
  await expect(promptDialog).toBeVisible();

  const promptText = await promptDialog.locator("textarea").inputValue();
  expect(promptText.trim().length).toBeGreaterThan(0);
  expect(promptText).toContain(`- Procedure: ${procedureName}`);
  expect(promptText).toContain(`- Procedure Date: ${procedureDate}`);
  expect(promptText).not.toContain("[PROCEDURE]");
  expect(promptText).not.toContain("[Procedure]");
  expect(promptText).not.toContain("[DATE]");
  expect(promptText).not.toContain("[Date]");

  await promptDialog.getByRole("button", { name: "Copy to Clipboard" }).click();
  await expect(page.locator(".app-toast").first()).toContainText(
    "Study prompt copied.",
  );

  const clipboardText = await page.evaluate(() => navigator.clipboard.readText());
  expect(clipboardText).toBe(promptText);
});

test("workflow step navigation supports back-forward history and preserves the in-step anesthetic plan draft", async ({
  page,
}) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "TEST9006");
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill("Workflow revisit");
  await page.getByTestId("create-case-submit").click();

  await expectAnesAWorkflow(page);
  await ensurePlanDrawerExpanded(page, { textareaTestId: "initial-plan-textarea" });
  await fillVisibleTextareas(page, "Manual revisit");
  await page.getByTestId("initial-plan-textarea").fill("Draft initial plan that should stay");
  await expect(page.getByTestId("sync-status-badge")).toHaveText(/Saved Locally|Server Synced/);

  const explicitManualReviewUrl = new URL(page.url());
  explicitManualReviewUrl.searchParams.set("view", "manual_chart_review");
  await page.goto(explicitManualReviewUrl.toString());
  await expect(page.getByTestId("manual-chart-review-complete")).toHaveText("Submit Manual Chart Review & Plan");

  await page.goBack();
  await page.goForward();
  await expect(page.getByTestId("manual-chart-review-complete")).toBeVisible();

  await page.getByTestId("section-editor-textarea-patient_info").fill("Revised manual note");
  await (await prepareManualChartReviewSubmit(page)).click();

  await ensurePlanDrawerExpanded(page, { textareaTestId: "initial-plan-textarea" });
  await expect(page.getByTestId("initial-plan-textarea")).toHaveValue(
    "Draft initial plan that should stay",
  );
});

test("editable workflows preserve offline edits and block submission without interrupting", async ({
  page,
  context,
}) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "TEST9007");
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill("Unsaved workflow guard");
  await page.getByTestId("create-case-submit").click();

  await expectAnesAWorkflow(page);
  await fillVisibleTextareas(page, "Guard manual");
  await ensurePlanDrawerExpanded(page, { textareaTestId: "initial-plan-textarea" });
  await context.setOffline(true);
  await page.getByTestId("initial-plan-textarea").fill("Pending local plan content");

  const blockerDialog = page.getByRole("dialog", { name: "Workflow Action Blocked" });
  await expect(blockerDialog).toHaveCount(0);
  await ensurePlanDrawerExpanded(page, { textareaTestId: "initial-plan-textarea" });
  await expect(page.getByTestId("initial-plan-textarea")).toHaveValue(
    "Pending local plan content",
  );
  await expect(page.getByTestId("manual-chart-review-complete")).toBeDisabled();

  await context.setOffline(false);
});

test("missing Manual Chart Review fields are flagged in red before progression", async ({ page }) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "TEST9004");
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill("Mitral Valve Repair");
  await page.getByTestId("create-case-submit").click();

  await ensurePlanDrawerExpanded(page, { textareaTestId: "initial-plan-textarea" });
  await (await prepareManualChartReviewSubmit(page)).click();

  await expect(page.locator(".validation-summary ul").first()).toBeVisible();
  await expect(
    page.locator('textarea[data-invalid="true"]').first(),
  ).toBeVisible();
});

test("in-progress Anes-A tasks reopen the editable case workflow from Task Dashboard", async ({ page }) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "TEST9003");
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill("Open AAA Repair");
  await page.getByTestId("create-case-submit").click();

  await expectAnesAWorkflow(page);
  await page.waitForURL((url) => /^\/cases\/[0-9A-F]{8}$/.test(url.pathname));
  const caseId = page.url().match(/\/cases\/([0-9A-F]{8})/)?.[1] ?? "";
  await fillVisibleTextareas(page, "Manual jump-back");
  await ensurePlanDrawerExpanded(page, { textareaTestId: "initial-plan-textarea" });

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Task Dashboard", exact: true })).toBeVisible();
  await page.getByLabel(new RegExp(caseId)).click();

  await expectAnesAWorkflow(page);
  await expect(page.getByTestId("initial-plan-textarea")).toBeVisible();
});

test("in-progress Anes-A cases can be deleted from Task Dashboard after confirmation", async ({ page }) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "TEST9005");
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill("Erroneous Case");
  await page.getByTestId("create-case-submit").click();

  await page.waitForURL((url) => /^\/cases\/[0-9A-F]{8}$/.test(url.pathname));
  const caseId = page.url().match(/\/cases\/([0-9A-F]{8})/)?.[1] ?? "";
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Task Dashboard", exact: true })).toBeVisible();
  const deleteButton = page.getByTestId(`delete-case-${caseId}`);
  await deleteButton.click();
  await expect(
    page.getByText(new RegExp(`Are you sure you want to delete task for .*\\(${caseId}\\)\\?`)),
  ).toBeVisible();

  await page.locator(".modal-overlay").click({ position: { x: 4, y: 4 } });
  await expect(
    page.getByText(new RegExp(`Are you sure you want to delete task for .*\\(${caseId}\\)\\?`)),
  ).toHaveCount(0);
  await expect(
    page.getByLabel(new RegExp(caseId)),
  ).toBeVisible();

  await deleteButton.click();
  await page.getByRole("button", { name: "Yes" }).click();
  await expect(
    page.getByLabel(new RegExp(caseId)),
  ).toHaveCount(0);
});
