import { expect, test } from "./fixtures";

import { apiJson, finalizeAdminDispatch } from "./studySimUtils";
import { login, openHeaderFilter, resetE2EDatabase, selectToolbarBlock } from "./testUtils";

test.describe.configure({ mode: "serial" });

const taskRows = (page: import("@playwright/test").Page) =>
  page.locator(".assignment-detail-table [data-admin-table-row='true']");

type ReleaseActionBase = {
  assignee_user_id?: string | null;
  assignment_decision_id?: string | null;
  authority_key?: string | null;
  role?: string | null;
  task_id?: string | null;
  task_uuid?: string | null;
};

type EnabledReleaseAction = ReleaseActionBase & {
  kind: "enabled";
  task_work_artifact_id: string;
};

type DisabledReleaseAction = ReleaseActionBase & {
  kind: "disabled" | "no_target" | "not_applicable";
  task_work_artifact_id?: string | null;
};

type ReleaseEligibleLiveTask = {
  assignment_block_id?: string | null;
  block_id?: string | null;
  case_id: string;
  current: {
    status?: string | null;
    task_id?: string | null;
    task_uuid?: string | null;
  };
  lifecycle?: {
    release_action?: EnabledReleaseAction | DisabledReleaseAction | null;
  } | null;
  role: string | null;
};

function releaseCommandTargetFor(task: ReleaseEligibleLiveTask) {
  const action = task.lifecycle?.release_action;
  const target = {
    assignee_user_id: action?.assignee_user_id,
    assignment_decision_id: action?.assignment_decision_id,
    authority_key: action?.authority_key,
    role: action?.role,
    task_id: action?.task_id,
    task_uuid: action?.task_uuid,
    task_work_artifact_id: action?.task_work_artifact_id,
  };
  const missingKeys = Object.entries(target)
    .filter(([, value]) => !value)
    .map(([key]) => key);
  if (missingKeys.length > 0) {
    throw new Error(
      `Release-eligible task is missing lifecycle command target fields ${missingKeys.join(
        ", ",
      )}: ${JSON.stringify(task)}`,
    );
  }
  return target;
}

async function findReleaseEligibleAnesBTask(page: import("@playwright/test").Page) {
  const response = await apiJson<{ items: ReleaseEligibleLiveTask[] }>(
    page,
    "/api/admin/task-workspace/live/tasks?role=B&page_size=50",
  );
  const task = response.items.find(
    (item) =>
      item.role === "B" &&
      item.lifecycle?.release_action?.kind === "enabled" &&
      item.lifecycle.release_action.role === "B" &&
      Boolean(item.lifecycle.release_action.assignee_user_id) &&
      Boolean(item.lifecycle.release_action.assignment_decision_id) &&
      Boolean(item.lifecycle.release_action.authority_key) &&
      Boolean(item.lifecycle.release_action.task_uuid) &&
      Boolean(item.lifecycle.release_action.task_id) &&
      Boolean(item.lifecycle.release_action.task_work_artifact_id) &&
      Boolean(item.assignment_block_id ?? item.block_id),
  );
  if (!task) {
    throw new Error(
      `No release-eligible Anes-B live task was found. Candidates: ${JSON.stringify(
        response.items.map((item) => ({
          block_id: item.assignment_block_id ?? item.block_id,
          case_id: item.case_id,
          kind: item.lifecycle?.release_action?.kind,
          reason: item.lifecycle?.release_action,
          role: item.role,
          status: item.current.status,
          task_id: item.current.task_id,
        })),
      )}`,
    );
  }
  return task;
}

function liveTaskWorkspaceUrlFor(task: ReleaseEligibleLiveTask) {
  const blockId = task.assignment_block_id ?? task.block_id;
  const taskId = task.lifecycle?.release_action?.task_id;
  if (!blockId || !taskId) {
    throw new Error(`Cannot focus release-eligible task without block and task ids: ${JSON.stringify(task)}`);
  }
  const params = new URLSearchParams({
    block_id: blockId,
    block_scope: "block",
    case_id: task.case_id,
    focus_case_id: task.case_id,
    focus_role: "B",
    focus_task_id: taskId,
    mode: "live",
    role: "B",
    view: "task",
    workspace: "browse",
  });
  if (task.current.status) {
    params.set("live_task_status", task.current.status);
  }
  return `/admin/cases?${params.toString()}`;
}

async function visibleTaskRowTexts(page: import("@playwright/test").Page) {
  return page.evaluate(() => {
    const grouped = new Map<string, string[]>();
    for (const row of document.querySelectorAll<HTMLElement>(
      ".assignment-detail-table [data-row-key]",
    )) {
      const key = row.dataset.rowKey;
      if (!key) {
        continue;
      }
      grouped.set(key, [...(grouped.get(key) ?? []), row.innerText || row.textContent || ""]);
    }
    return Array.from(grouped.values()).map((parts) => parts.join(" "));
  });
}

async function expectFilteredTaskRows(
  page: import("@playwright/test").Page,
  args: { roleLabel: string; excludedStatusLabel?: string },
) {
  await expect
    .poll(async () => {
      const rowTexts = await visibleTaskRowTexts(page);
      if (rowTexts.length === 0) {
        return "No rows";
      }
      const mismatches = rowTexts.filter(
        (rowText) =>
          !rowText.includes(args.roleLabel) ||
          Boolean(args.excludedStatusLabel && rowText.includes(args.excludedStatusLabel)),
      );
      return mismatches.length === 0 ? "ok" : mismatches.slice(0, 2).join("\n---\n");
    })
    .toBe("ok");
  const rowTexts = await visibleTaskRowTexts(page);
  for (const rowText of rowTexts) {
    expect(rowText).toContain(args.roleLabel);
    if (args.excludedStatusLabel) {
      expect(rowText).not.toContain(args.excludedStatusLabel);
    }
  }
}

async function openAssignmentControls(page: import("@playwright/test").Page) {
  await page.getByRole("button", { name: "Open assignment controls" }).click();
  const assignmentControlsDialog = page.getByRole("dialog", { name: /Assignment Controls/ });
  await expect(assignmentControlsDialog).toBeVisible();
  await expect(
    assignmentControlsDialog.getByRole("heading", { name: "Assignment History" }).first(),
  ).toBeVisible();
  return assignmentControlsDialog;
}

test.beforeEach(() => {
  resetE2EDatabase();
});

test("admin can preview and publish block assignments", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin");
  await page.getByRole("button", { name: "Open Plan" }).click();
  await page.waitForURL(
    (url) =>
      url.pathname === "/admin/cases" &&
      url.searchParams.get("workspace") === "planner" &&
      url.searchParams.get("view") === "task" &&
      url.searchParams.get("mode") === "preview" &&
      url.searchParams.get("block_scope") === "block" &&
      Boolean(url.searchParams.get("block_id")),
  );
  await expect(page.getByRole("heading", { name: "Cases", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Recompute Assignment Plan" })).toBeVisible();
  await expect(taskRows(page)).toHaveCount(30);
  const draftRow = taskRows(page).first();
  await draftRow.scrollIntoViewIfNeeded();
  await draftRow.click();
  await expect(page.locator(".admin-case-inspector-panel")).toBeVisible();
  await expect(
    page.getByText(
      /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i,
    ),
  ).toHaveCount(0);
  await page.getByRole("combobox", { name: "Workspace view" }).selectOption("matrix");
  await expect(page.getByRole("heading", { name: "Planner Studio Matrix" })).toBeVisible();
  const matrixTable = page.locator(".admin-matrix-table");
  const matrixLabels = (await matrixTable.locator("[data-column-key='evaluator']").allTextContents()).map((value) =>
    value.trim(),
  );
  expect(matrixLabels.filter((value) => value === "Unassigned").length).toBeLessThanOrEqual(1);
  await finalizeAdminDispatch(page);
  await page.waitForURL(
    (url) =>
      url.pathname === "/admin/cases" &&
      url.searchParams.get("workspace") === "browse" &&
      url.searchParams.get("view") === "matrix" &&
      url.searchParams.get("mode") === "live",
  );
  await expect(page.getByRole("heading", { name: /Phase 2 Active Matrix|Live Matrix/ })).toBeVisible();
});


test("admin task workspace filters live tasks by role and status", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases?view=task&mode=live");
  await selectToolbarBlock(page, {
    buttonTestId: "assignments-toolbar-block-button",
    blockLabel: "Block 2",
  });
  await expect(
    page.getByRole("heading", { name: /Phase 2 Active Tasks|Completed Tasks/ }),
  ).toBeVisible();
  await expect(page.getByTestId("assignments-toolbar-block-button")).toBeVisible();
  await expect(page.locator(".table-toolbar-filter-button").first()).toBeVisible();
  await expect(page.getByRole("button", { name: /Save view/i })).toHaveCount(0);
  const taskFilter = await openHeaderFilter(page, "Task");
  await taskFilter.getByRole("combobox", { name: "Filter finalized tasks" }).selectOption("B");
  await page
    .getByRole("heading", { name: /Phase 2 Active Tasks|Completed Tasks/ })
    .click();
  await expect(taskFilter).not.toBeVisible();
  await (await openHeaderFilter(page, "Status"))
    .getByRole("combobox", { name: "Filter finalized statuses" })
    .selectOption("task_in_progress");
  await expect(page).toHaveURL(/role=B/);
  await expect(page).toHaveURL(/live_task_status=task_in_progress/);
  const rows = taskRows(page);
  await expectFilteredTaskRows(page, { roleLabel: "Anes-B", excludedStatusLabel: "Locked" });
  await expect(rows.filter({ hasText: "Locked" })).toHaveCount(0);
  await rows.first().click();
  await openAssignmentControls(page);
});

test("admin can inspect escalated assignment concerns from the live task workspace", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases?view=task&mode=live");
  await selectToolbarBlock(page, {
    buttonTestId: "assignments-toolbar-block-button",
    blockLabel: "Block 2",
  });
  await (await openHeaderFilter(page, "Task")).getByRole("combobox", { name: "Filter finalized tasks" }).selectOption("D");
  await (await openHeaderFilter(page, "Assignment attention")).getByRole("combobox", { name: "Filter assignment attention states" }).selectOption("escalated_to_admin");

  const row = taskRows(page).filter({ hasText: /Assignment concern escalated/i }).first();
  await expect(row).toBeVisible();
  await expect(row.locator(".assignment-preview-status-badge").filter({ hasText: /Assignment concern escalated/i }).first()).toBeVisible();
  await row.click();
  await expect(page.locator(".admin-cases-workspace-inspector")).toContainText("Assignment concern escalated");
  await openAssignmentControls(page);
});

test("admin can filter protocol deviation assignments and inspect the panel notice", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases?view=task&mode=live");
  await selectToolbarBlock(page, {
    buttonTestId: "assignments-toolbar-block-button",
    blockLabel: "Block 2",
  });
  await (await openHeaderFilter(page, "Task")).getByRole("combobox", { name: "Filter finalized tasks" }).selectOption("D");
  await (await openHeaderFilter(page, "Assignment attention")).getByRole("combobox", { name: "Filter assignment attention states" }).selectOption("protocol_deviation");

  const row = taskRows(page).filter({ hasText: /protocol deviation/i }).first();
  await expect(row).toBeVisible();
  await expect(
    row
      .locator(".assignment-preview-status-badge")
      .filter({ hasText: /protocol deviation/i })
      .first(),
  ).toBeVisible();
  await row.click();
  await expect(page.locator(".admin-cases-workspace-inspector")).toContainText(
    "Protocol Deviation",
  );
  await openAssignmentControls(page);
});


test("admin task workspace preserves filtered live tasks across reload and history navigation", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/cases?view=task&mode=live");
  await selectToolbarBlock(page, {
    buttonTestId: "assignments-toolbar-block-button",
    blockLabel: "Block 2",
  });
  await (await openHeaderFilter(page, "Task")).getByRole("combobox", { name: "Filter finalized tasks" }).selectOption("B");
  await (await openHeaderFilter(page, "Status")).getByRole("combobox", { name: "Filter finalized statuses" }).selectOption("task_in_progress");
  await expect(page).toHaveURL(/role=B/);
  await expect(page).toHaveURL(/live_task_status=task_in_progress/);
  const filteredUrl = page.url();

  await page.reload();
  await page.waitForURL(filteredUrl);
  await expectFilteredTaskRows(page, { roleLabel: "Anes-B", excludedStatusLabel: "Locked" });

  await page.goto("/admin");
  await page.goBack();
  await page.waitForURL(
    (url) =>
      url.pathname === "/admin/cases" &&
      url.searchParams.get("view") === "task" &&
      url.searchParams.get("role") === "B" &&
      url.searchParams.get("live_task_status") === "task_in_progress" &&
      url.searchParams.get("mode") === "live",
  );
  await expectFilteredTaskRows(page, { roleLabel: "Anes-B", excludedStatusLabel: "Locked" });
});


test("admin can release a task and create a correction revision", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  const eligibleTask = await findReleaseEligibleAnesBTask(page);
  const expectedReleaseTarget = releaseCommandTargetFor(eligibleTask);
  const releaseReason = "Playwright single inspector release for correction revision coverage.";
  await page.goto(liveTaskWorkspaceUrlFor(eligibleTask));
  await expect(page.getByRole("heading", { name: /Phase 2 Active Tasks|Completed Tasks/ })).toBeVisible();
  const releaseCaseRow = taskRows(page).filter({ hasText: eligibleTask.case_id }).first();
  await expect(releaseCaseRow).toBeVisible();
  const releaseInspector = page.locator(".admin-cases-workspace-inspector");
  await expect(releaseInspector).toContainText(eligibleTask.case_id, { timeout: 20_000 });
  const releaseButton = releaseInspector.getByRole("button", { name: "Release Anes-B task" });
  await expect(releaseButton).toBeEnabled();
  const releasePreviewResponsePromise = page.waitForResponse(
    (entry) =>
      entry.url().includes(`/api/admin/task-workspace/live/tasks/${expectedReleaseTarget.task_id}/release/preview`) &&
      entry.request().method() === "POST" &&
      entry.status() === 200,
  );
  await releaseButton.click();
  const releasePreviewResponse = await releasePreviewResponsePromise;
  const releasePreviewPayload = (await releasePreviewResponse.json()) as {
    preview?: { command_target?: Record<string, unknown> };
  };
  const expectedConfirmedTarget = releasePreviewPayload.preview?.command_target;
  expect(expectedConfirmedTarget).toMatchObject({
    ...expectedReleaseTarget,
    authority_key: expect.any(String),
  });
  const releaseDialog = page.getByRole("dialog", { name: /Release Impact · Anes-B/i });
  await expect(releaseDialog).toBeVisible();
  await expect(releaseDialog.getByText("Affected tasks", { exact: true })).toBeVisible();
  await expect(releaseDialog.getByText("Current assignee", { exact: true })).toBeVisible();
  await releaseDialog.locator("textarea").fill(releaseReason);
  const confirmReleaseButton = releaseDialog.getByRole("button", { name: "Confirm release" });
  await expect(confirmReleaseButton).toBeEnabled({ timeout: 20_000 });
  const releaseResponsePromise = page.waitForResponse(
    (entry) =>
      entry.url().includes(`/api/admin/task-workspace/live/tasks/${expectedReleaseTarget.task_id}/release`) &&
      !entry.url().includes("/preview") &&
      entry.request().method() === "POST" &&
      entry.status() === 200,
  );
  await confirmReleaseButton.click();
  const releaseResponse = await releaseResponsePromise;
  const releaseRequestBody = JSON.parse(releaseResponse.request().postData() ?? "{}") as Record<string, unknown>;
  expect(releaseRequestBody).toEqual({
    reason: releaseReason,
    target: expectedConfirmedTarget,
  });
  expect(Object.keys(releaseRequestBody.target as Record<string, unknown>).sort()).toEqual([
    "assignee_user_id",
    "assignment_decision_id",
    "authority_key",
    "role",
    "task_id",
    "task_uuid",
    "task_work_artifact_id",
  ]);
  await expect(releaseDialog).not.toBeVisible();

  await page.goto("/admin/cases?view=task&mode=live");
  await selectToolbarBlock(page, {
    buttonTestId: "assignments-toolbar-block-button",
    blockLabel: "Block 2",
  });
  await (await openHeaderFilter(page, "Task")).getByRole("combobox", { name: "Filter finalized tasks" }).selectOption("B");
  await (await openHeaderFilter(page, "Status")).getByRole("combobox", { name: "Filter finalized statuses" }).selectOption("task_locked");
  await taskRows(page).first().click();
  const reviewDrawerToggle = page.getByRole("button", { name: /Review Details/ });
  await page
    .locator(".admin-case-inspector-panel")
    .getByRole("link", { name: /Open Anes-B evaluation/i })
    .click();
  if ((await reviewDrawerToggle.getAttribute("aria-expanded")) === "false") {
    await reviewDrawerToggle.click();
  }
  const reviewDrawer = page.locator("aside[aria-label='Review Details']");
  await reviewDrawer.getByTestId("create-correction").scrollIntoViewIfNeeded();
  await reviewDrawer.getByTestId("create-correction").click();
  await expect(reviewDrawer.getByRole("heading", { name: "Final Revision History" }).first()).toBeVisible();
});
