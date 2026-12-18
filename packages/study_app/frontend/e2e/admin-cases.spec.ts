import { expect, test } from "./fixtures";

import {
  CASE_STATUS_FILTER_HELP,
  ASSIGNMENT_ATTENTION_STATE_HELP,
  SUBSET_SELECTED_HELP,
  TASK_STATUS_FILTER_HELP,
  TASK_STAGE_HELP,
  helpForBlockPhase,
} from "../src/lifecycleHelp";
import {
  createPreviewTaskRestriction,
  finalizeAdminDispatch,
  getPreviewPayload,
  openPlannerReviewPanel,
} from "./studySimUtils";
import {
  expectTooltipFromFocus,
  expectTooltipFromHover,
  login,
  openHeaderFilter,
  resetE2EDatabase,
  selectToolbarBlock,
} from "./testUtils";

test.describe.configure({ mode: "serial" });

const tableRows = (page: import("@playwright/test").Page, selector: string) =>
  page.locator(`${selector} [data-admin-table-row='true']`);

test.beforeEach(() => {
  resetE2EDatabase();
});

async function recomputeAndSaveAssignmentPlan(page: import("@playwright/test").Page) {
  const [, saveResponse] = await Promise.all([
    page.waitForResponse(
      (entry) =>
        entry.url().includes("/api/admin/task-workspace/preview/blocks/") &&
        entry.url().includes("/working-draft/recompute") &&
        entry.status() === 200,
    ),
    page.waitForResponse(
      (entry) =>
        entry.url().includes("/api/admin/task-workspace/preview/blocks/") &&
        entry.url().includes("/versions") &&
        entry.request().method() === "POST" &&
        entry.status() === 200,
    ),
    page
      .getByTestId("draft-command-actions-row")
      .getByRole("button", { name: "Recompute Assignment Plan" })
      .click(),
  ]);
  const saved = await saveResponse.json();
  const savedVersionNumber = saved.assignment_plan?.selected_accepted_version?.version_number;
  expect(savedVersionNumber).toBeTruthy();
  await expect(page.getByRole("combobox", { name: "Saved assignment plan" })).toContainText(
    `v${savedVersionNumber}`,
  );
  return savedVersionNumber;
}

async function applySelectedAssignmentPlan(page: import("@playwright/test").Page) {
  const reviewPanel = await openPlannerReviewPanel(page);
  const [publishResponse] = await Promise.all([
    page.waitForResponse(
      (entry) =>
        entry.url().includes("/api/admin/task-workspace/preview/blocks/") &&
        entry.url().includes("/publish"),
    ),
    reviewPanel.getByRole("button", { name: "Apply Plan" }).click(),
  ]);
  expect(publishResponse.status()).toBe(200);
  await page.waitForURL(
    (url) =>
      url.pathname === "/admin/cases" &&
      url.searchParams.get("workspace") === "browse" &&
      url.searchParams.get("view") === "task" &&
      url.searchParams.get("mode") === "live",
  );
  await expect(
    page.getByRole("heading", {
      name: /All-block Live Tasks|Phase 2 Active Tasks|Completed Tasks/,
    }),
  ).toBeVisible();
}

async function createBlockedAcceptedVersion(page: import("@playwright/test").Page, blockId: string) {
  const preview = await getPreviewPayload(page, blockId);
  const targetRow = preview.task_rows.find(
    (row: any) =>
      ["B", "C", "D"].includes(String(row.role)) &&
      row.task_id &&
      (row.candidate_users?.length ?? 0) > 0,
  );
  if (!targetRow) {
    throw new Error("No mutable preview row with eligible candidates was available.");
  }

  for (const candidate of targetRow.candidate_users ?? []) {
    await createPreviewTaskRestriction(page, {
      blockId,
      reasonNote: "E2E unassignable preview setup",
      restrictedUserId: candidate.user_id,
      taskId: targetRow.task_id,
    });
  }

  const result = await page.evaluate(async ({ currentBlockId, target }) => {
    const headers = {
      "Content-Type": "application/json",
      "X-Study-App-CSRF": "1",
    };
    const restrictedPreviewResponse = await fetch(
      `/api/admin/task-workspace/preview/blocks/${currentBlockId}/working-draft/recompute`,
      {
        method: "POST",
        credentials: "include",
        headers,
      },
    );
    if (!restrictedPreviewResponse.ok) {
      throw new Error(await restrictedPreviewResponse.text());
    }
    const restrictedPreview = (await restrictedPreviewResponse.json()).assignment_plan;
    const restrictedRow = restrictedPreview.task_rows.find(
      (row: any) =>
        row.case_id === target.caseId &&
        row.role === target.role &&
        row.task_id === target.taskId,
    );
    if (!restrictedRow) {
      throw new Error("Restricted preview did not include the intended task row.");
    }
    if (restrictedRow.is_unassignable !== true) {
      throw new Error("Intended task row did not become unassignable.");
    }

    if (!restrictedPreview.working_draft?.id || !restrictedPreview.working_draft?.review_token) {
      throw new Error("No reviewable working draft was available.");
    }
    const acceptResponse = await fetch(
      `/api/admin/task-workspace/preview/blocks/${currentBlockId}/versions`,
      {
        method: "POST",
        credentials: "include",
        headers,
        body: JSON.stringify({
          reviewed_working_draft_id: restrictedPreview.working_draft.id,
          reviewed_working_draft_token: restrictedPreview.working_draft.review_token,
        }),
      },
    );
    if (!acceptResponse.ok) {
      throw new Error(await acceptResponse.text());
    }
    const accepted = (await acceptResponse.json()).assignment_plan;
    const unassignableIssue = accepted.publish_preview?.issues?.find(
      (issue: any) => issue.code === "unassignable_evaluator_rows",
    );
    const affectedRows = unassignableIssue?.affected_rows ?? [];
    const affectedIntendedRow = affectedRows.some(
      (row: any) =>
        row.case_id === target.caseId &&
        row.role === target.role &&
        row.task_id === target.taskId,
    );
    if (!affectedIntendedRow) {
      throw new Error("Unassignable issue did not reference the intended task row.");
    }
    return {
      issueCode: unassignableIssue?.code ?? null,
    };
  }, {
    currentBlockId: blockId,
    target: {
      caseId: targetRow.case_id,
      role: targetRow.role,
      taskId: targetRow.task_id,
    },
  });
  return {
    affectedCaseId: targetRow.case_id,
    issueCode: result.issueCode,
  };
}

test("admin lifecycle help tips explain dashboard phases and admin filters", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin");

  await expectTooltipFromHover(
    page,
    page.getByLabel("Phase 1 active help"),
    helpForBlockPhase("phase_1_active"),
  );
  await expectTooltipFromFocus(
    page,
    page.getByLabel("Phase 2 queue help"),
    helpForBlockPhase("phase_2_queue"),
  );

  await page.goto("/admin/cases?view=cases");
  const caseStatusFilter = await openHeaderFilter(page, "Case status");
  await expectTooltipFromFocus(
    page,
    caseStatusFilter.locator(".field-label .help-tip-wrap").first(),
    CASE_STATUS_FILTER_HELP,
  );
  const subsetFilter = await openHeaderFilter(page, "Subset");
  await expectTooltipFromHover(
    page,
    subsetFilter.locator(".field-label .help-tip-wrap").first(),
    SUBSET_SELECTED_HELP,
  );

  await page.goto("/admin/cases?view=task&mode=live");
  await selectToolbarBlock(page, {
    buttonTestId: "assignments-toolbar-block-button",
    blockLabel: "Block 2",
  });
  const statusFilter = await openHeaderFilter(page, "Status");
  await expectTooltipFromFocus(
    page,
    statusFilter.locator(".field-label .help-tip-wrap").first(),
    TASK_STATUS_FILTER_HELP,
  );
  const attentionFilter = await openHeaderFilter(page, "Assignment attention");
  await expectTooltipFromHover(
    page,
    attentionFilter.locator(".field-label .help-tip-wrap").first(),
    ASSIGNMENT_ATTENTION_STATE_HELP,
  );
  const taskStageFilter = await openHeaderFilter(page, "Task stage");
  await expectTooltipFromFocus(
    page,
    taskStageFilter.locator(".field-label .help-tip-wrap").first(),
    TASK_STAGE_HELP,
  );
});


test("admin cases page supports filtering and opens a case", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases?view=cases");
  await expect(page.locator(".table-toolbar-filter-button").first()).toBeVisible();
  await expect(page.getByRole("button", { name: /Save view/i })).toHaveCount(0);
  await tableRows(page, ".admin-case-table").first().click();
  await expect(page.getByTestId(/case-cell-chart-review-plan-/).first()).toBeVisible();
  await page.getByTestId(/case-cell-chart-review-plan-/).first().click();
  await expect(page).toHaveURL(/persona=admin/);
  await expect(page.getByTestId("page-path-segment-0")).toHaveText("Admin Dashboard");
  await expect(page.getByTestId("page-path-segment-1")).toHaveText("Cases");
  await expect(page.getByTestId("page-path-segment-3")).toHaveText("Anes-A Workflow");
  await expect(page.locator(".status-chip").filter({ hasText: "Read-only" }).first()).toBeVisible();
});

test("admin cases restores the saved cases workspace on blank route", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin");
  await page.getByRole("button", { name: "Open Phase 2" }).click();
  await expect(page.getByRole("combobox", { name: "Workspace view" })).toBeVisible();

  await page.getByRole("combobox", { name: "Workspace view" }).selectOption("cases");
  await expect(page).toHaveURL(/view=cases/);
  await expect(tableRows(page, ".admin-case-table").first()).toBeVisible();
  await tableRows(page, ".admin-case-table").first().click();
  await expect(page.locator(".admin-cases-workspace-inspector")).toBeVisible();

  await page.goto("/admin/cases");
  await expect(page).toHaveURL(/view=cases/);
  await expect(page.getByRole("combobox", { name: "Workspace view" })).toBeVisible();
  await expect(page.locator(".admin-case-table")).toBeVisible();
});

test("admin workspace header uses phase-aware Browse and Planner Studio entrypoints", async ({
  page,
}) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases?view=cases");

  const browseButton = page.getByRole("button", { name: "Browse" });
  const plannerButton = page.getByRole("button", { name: "Planner Studio" });

  await selectToolbarBlock(page, {
    buttonTestId: "cases-toolbar-block-button",
    blockLabel: "Block 1",
  });
  await expect(page).toHaveURL(/mode=live/);
  await expect(browseButton).toHaveAttribute("aria-pressed", "true");

  await selectToolbarBlock(page, {
    buttonTestId: "cases-toolbar-block-button",
    blockLabel: "Block 3",
  });
  await expect(page).toHaveURL(/mode=preview/);
  await expect(plannerButton).toHaveAttribute("aria-pressed", "true");

  await browseButton.click();
  await expect(page).toHaveURL(/workspace=browse/);
  await expect(page).toHaveURL(/mode=live/);
  await expect(page).toHaveURL(/block_scope=all/);
  await expect(browseButton).toHaveAttribute("aria-pressed", "true");

  await selectToolbarBlock(page, {
    buttonTestId: "cases-toolbar-block-button",
    blockLabel: "Block 2",
  });
  await expect(page).toHaveURL(/mode=live/);
  await expect(browseButton).toHaveAttribute("aria-pressed", "true");

  await plannerButton.click();
  await expect(page).toHaveURL(/mode=preview/);
  await expect(page.getByTestId("draft-command-summary-row")).toBeVisible();
  await expect(page.getByTestId("draft-command-actions-row")).toBeVisible();

  await page.getByRole("combobox", { name: "Workspace view" }).selectOption("matrix");
  await expect(page).toHaveURL(/view=matrix/);
  await expect(plannerButton).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("button", { name: "Review and Apply" })).toBeVisible();
});

test("publishing the first accepted version switches the workspace into Live View", async ({
  page,
}) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases?view=cases&mode=preview");
  await selectToolbarBlock(page, {
    buttonTestId: "cases-toolbar-block-button",
    blockLabel: "Block 3",
  });

  await finalizeAdminDispatch(page);

  await expect(page).toHaveURL(/mode=live/);
  await expect(page.getByRole("button", { name: "Browse" })).toHaveAttribute("aria-pressed", "true");
  await expect(page).toHaveURL(/view=task/);
  await expect(
    page.getByRole("heading", { name: /All-block Live Tasks|Phase 2 Active Tasks|Completed Tasks/ }),
  ).toBeVisible();
});

test("publishing a newer accepted version for an active block closes the modal and refreshes Live View", async ({
  page,
}) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases?view=cases");
  await selectToolbarBlock(page, {
    buttonTestId: "cases-toolbar-block-button",
    blockLabel: "Block 2",
  });

  await page.getByRole("button", { name: "Planner Studio" }).click();
  await expect(page).toHaveURL(/mode=preview/);

  const savedVersionNumber = await recomputeAndSaveAssignmentPlan(page);
  expect(savedVersionNumber).toBe(2);
  await applySelectedAssignmentPlan(page);

  await expect(page).toHaveURL(/mode=live/);
  await expect(page.getByRole("button", { name: "Browse" })).toHaveAttribute("aria-pressed", "true");

  await page.getByRole("button", { name: "Planner Studio" }).click();
  await expect(page).toHaveURL(/mode=preview/);
  await expect(page.getByTestId("draft-command-summary-row")).toContainText("Live Plan v2");
});

test("planner saved plan selector switches between latest and live plans", async ({
  page,
}) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases?view=cases");
  await selectToolbarBlock(page, {
    buttonTestId: "cases-toolbar-block-button",
    blockLabel: "Block 2",
  });

  await page.getByRole("button", { name: "Planner Studio" }).click();
  await expect(page).toHaveURL(/mode=preview/);

  const savedVersionNumber = await recomputeAndSaveAssignmentPlan(page);
  expect(savedVersionNumber).toBe(2);

  const planSelect = page.getByRole("combobox", { name: "Saved assignment plan" });
  const livePlanOption = planSelect.locator("option", { hasText: /v1 .* Live/ }).first();
  const livePlanValue = await livePlanOption.getAttribute("value");
  expect(livePlanValue).toBeTruthy();

  await planSelect.selectOption(livePlanValue!);
  await expect(page).toHaveURL(/accepted_version_id=/);
  await expect(planSelect).toHaveValue(livePlanValue!);
  await expect(page.getByTestId("draft-command-summary-row")).toContainText("Live Plan v1");

  await planSelect.selectOption("__working_draft__");
  await expect(page).not.toHaveURL(/accepted_version_id=/);
  await expect(planSelect).toHaveValue("__working_draft__");
});

test("recomputing an unchanged plan does not create a new version and shows a toast", async ({
  page,
}) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases?view=cases");
  await selectToolbarBlock(page, {
    buttonTestId: "cases-toolbar-block-button",
    blockLabel: "Block 2",
  });

  await page.getByRole("button", { name: "Planner Studio" }).click();
  await expect(page).toHaveURL(/mode=preview/);

  const savedVersionNumber = await recomputeAndSaveAssignmentPlan(page);
  expect(savedVersionNumber).toBe(2);

  await page.getByRole("button", { name: "Recompute Assignment Plan" }).click();
  await expect(page.locator(".app-toast").first()).toContainText(
    "No differences from the latest saved plan. A new plan was not created.",
  );
  await expect(page.getByRole("combobox", { name: "Saved assignment plan" })).toContainText("v2");
});

test("planner issue chip opens Assignment Plan Issues and can open review", async ({
  page,
}) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases?view=cases");
  await selectToolbarBlock(page, {
    buttonTestId: "cases-toolbar-block-button",
    blockLabel: "Block 2",
  });
  await page.getByRole("button", { name: "Planner Studio" }).click();
  await expect(page).toHaveURL(/mode=preview/);

  const blockId = new URL(page.url()).searchParams.get("block_id");
  expect(blockId).not.toBeNull();
  const blockedVersion = await createBlockedAcceptedVersion(page, blockId!);
  expect(blockedVersion.issueCode).toBe("unassignable_evaluator_rows");
  await page.reload();
  await expect(page).toHaveURL(/mode=preview/);
  await page.getByRole("combobox", { name: "Saved assignment plan" }).selectOption("__latest_saved__");
  await expect(page.getByRole("combobox", { name: "Saved assignment plan" })).toHaveValue(
    "__latest_saved__",
  );

  const urlBefore = page.url();
  const issueChip = page.getByRole("button", { name: /(Blocked|Partial|Warnings) \(\d+\)/ });
  await expect(issueChip).toBeVisible();
  await issueChip.click();
  await expect(page).toHaveURL(urlBefore);

  const issuesModal = page.getByRole("dialog", { name: "Assignment Plan Issues" });
  await expect(issuesModal).toBeVisible();
  await expect(
    issuesModal.getByTestId("draft-issue-card-unassignable_evaluator_rows"),
  ).toBeVisible();

  await issuesModal.getByRole("button", { name: /Open Plan Review/i }).click();
  await expect(page.getByTestId("planner-review-panel")).toBeVisible();
});

test("closing the inspector in By Task collapses the panel and reopens from row selection", async ({
  page,
}) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases?view=task&mode=live");
  await selectToolbarBlock(page, {
    buttonTestId: "assignments-toolbar-block-button",
    blockLabel: "Block 2",
  });

  const workspaceFrame = page.locator(".admin-cases-workspace");
  const firstRow = tableRows(page, ".assignment-detail-table").first();
  await firstRow.click();
  await expect(page.locator(".admin-cases-workspace-inspector")).toBeVisible();
  await expect(workspaceFrame).toHaveClass(/with-inspector/);

  await page.getByRole("button", { name: "Close case details" }).click();
  await expect(page.locator(".admin-cases-workspace-inspector")).toHaveCount(0);
  await expect(workspaceFrame).not.toHaveClass(/with-inspector/);

  await firstRow.click();
  await expect(page.locator(".admin-cases-workspace-inspector")).toBeVisible();
  await expect(workspaceFrame).toHaveClass(/with-inspector/);
});

test("admin cases task cells use lifecycle chips without redundant completed wording", async ({
  page,
}) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases?view=cases");

  await (await openHeaderFilter(page, "Assignment Block"))
    .getByRole("combobox", { name: "Filter cases by block" })
    .selectOption({ label: "Block 2" });
  await (await openHeaderFilter(page, "Chart Review & Plan Creation"))
    .getByRole("combobox", { name: "Filter cases by Chart Review & Plan Creation status" })
    .selectOption("task_locked");

  const lockedTaskCell = page
    .locator(".admin-case-table [data-column-key='chart_review_plan_creation'] .admin-case-task-cell")
    .filter({ hasText: "Locked" })
    .filter({ hasText: "Submitted" })
    .first();
  await expect(lockedTaskCell).toBeVisible();
  await expect(lockedTaskCell).not.toContainText("Completed");
  await expect(lockedTaskCell).not.toContainText("Complete");
  await expect(lockedTaskCell.locator(".chip-secondary")).toHaveCount(1);

  await page.goto("/admin");
  await page.getByRole("button", { name: "Open Plan" }).click();
  await page.waitForURL(
    (url) =>
      url.pathname === "/admin/cases" &&
      url.searchParams.get("view") === "task" &&
      url.searchParams.get("mode") === "preview",
  );
  await expect(page.getByRole("heading", { name: /Planner Studio · Task View/i })).toBeVisible();
  await finalizeAdminDispatch(page);
  await page.waitForURL(
    (url) =>
      url.pathname === "/admin/cases" &&
      url.searchParams.get("view") === "task" &&
      url.searchParams.get("mode") === "live",
  );

  await page.goto("/admin/cases?view=cases");
  await (await openHeaderFilter(page, "Assignment Block"))
    .getByRole("combobox", { name: "Filter cases by block" })
    .selectOption({ label: "Block 3" });
  await (await openHeaderFilter(page, "Current Anes-B Evaluation"))
    .getByRole("combobox", { name: "Filter cases by Current Anes-B Evaluation status" })
    .selectOption("task_assigned");
  const assignedSecondaryCell = page
    .locator(".admin-case-table [data-column-key='anes_b_eval'] .admin-case-task-cell")
    .filter({ hasText: "Assigned" })
    .first();
  await expect(assignedSecondaryCell).toBeVisible();
  await expect(assignedSecondaryCell.locator(".chip-secondary")).toHaveCount(0);
  await expect(assignedSecondaryCell).not.toContainText("Task Started");
});

test("admin cases page supports block context switching and block editing from the selector", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases");
  await page.getByTestId("cases-toolbar-block-button").click();
  const blockModal = page.getByRole("dialog", { name: "Select Block" });
  await expect(blockModal).toBeVisible();
  await expect(blockModal.getByRole("button", { name: /Edit Block/ }).first()).toBeVisible();
  await blockModal.getByRole("button", { name: "Select Block 2" }).click();
  await expect(blockModal).not.toBeVisible();
  await expect(page).toHaveURL(/block_id=/);
  await page.getByTestId("cases-toolbar-block-button").click();
  await blockModal.getByRole("button", { name: "Edit Block 2" }).waitFor({ state: "visible" });
  await blockModal.getByRole("button", { name: "Edit Block 2" }).click();
  await expect(page.getByRole("dialog", { name: /Edit Block · Block 2/i })).toBeVisible();
});

test("admin cases filters and column resizing persist across reload", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases");
  await (await openHeaderFilter(page, "Assignment Block"))
    .getByRole("combobox", { name: "Filter cases by block" })
    .selectOption({ label: "Block 2" });
  await (await openHeaderFilter(page, "Subset")).getByRole("combobox", { name: "Filter cases by subset state" }).selectOption("yes");
  await expect(page).toHaveURL(/subset_state=yes/);

  const firstHeader = page.locator(
    ".admin-case-table [role='columnheader'][data-column-key='case_id']",
  );
  const beforeWidth = (await firstHeader.boundingBox())?.width ?? null;
  const resizeHandle = page.locator(".admin-case-table .column-resize-handle").first();
  await resizeHandle.focus();
  await resizeHandle.press("ArrowRight");
  await expect
    .poll(async () => (await firstHeader.boundingBox())?.width ?? null)
    .not.toEqual(beforeWidth);
  await expect
    .poll(async () =>
      page.evaluate(() => {
        const raw = window.localStorage.getItem("study-app:table-widths:admin-cases");
        if (!raw) {
          return null;
        }
        const parsed = JSON.parse(raw);
        return Array.isArray(parsed) ? Number(parsed[0]) : null;
      }),
    )
    .not.toBeNull();

  await page.reload();
  await expect(page).toHaveURL(/subset_state=yes/);
  const reloadedWidth = (await firstHeader.boundingBox())?.width ?? null;
  const storedWidthsAfterReload = await page.evaluate(() => {
    const raw = window.localStorage.getItem("study-app:table-widths:admin-cases");
    if (!raw) {
      return null;
    }
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.map((value) => Number(value)) : null;
  });
  expect(reloadedWidth).not.toBeNull();
  expect(storedWidthsAfterReload).not.toBeNull();
  expect(reloadedWidth!).not.toEqual(beforeWidth);
  expect(reloadedWidth!).toBeCloseTo(storedWidthsAfterReload![0], 1);
});

test("admin can select a block from the header and filter merged case rows", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases");
  const blockButton = page.getByTestId("cases-toolbar-block-button");
  await expect(blockButton).toBeVisible();
  await blockButton.click();
  const blockModal = page.getByRole("dialog", { name: "Select Block" });
  await expect(blockModal).toBeVisible();
  await blockModal.getByRole("button", { name: "Select Block 2" }).click();
  await expect(blockModal).not.toBeVisible();
  await (await openHeaderFilter(page, "Subset")).getByRole("combobox", { name: "Filter cases by subset state" }).selectOption("yes");
  await page.locator(".table-toolbar-filter-button").click();
  const appliedFilters = page.getByTestId("table-filter-popover");
  await expect(appliedFilters.getByText("Block: Block 2")).toBeVisible();
  await expect(appliedFilters.getByText("Subset: Yes")).toBeVisible();
  await appliedFilters.getByRole("button", { name: "Clear Filters in Current Scope" }).click();
  await expect(page).not.toHaveURL(/subset_state=yes/);
});
