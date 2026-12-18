import { expect, test, type Page, type Response, type Route } from "./fixtures";

import { SURGICAL_SPECIALTY_OPTIONS } from "../src/studyConfig";
import {
  expectTooltipFromFocus,
  ensureDashboard,
  fillCaseIdentity,
  fillNewCaseDates,
  listDashboardTasks,
  login,
  resetE2EDatabase,
} from "./testUtils";

test.describe.configure({ mode: "serial" });

async function expectAnesAWorkflow(page: Page) {
  await expect(page.getByTestId("page-path-segment-2")).toHaveText(
    /Anes-A (Workflow|Manual Chart Review & Plan)/,
  );
}

test.beforeEach(() => {
  resetE2EDatabase();
});

test("rater can log in and view the dashboard", async ({ page }) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await expect(page.getByRole("heading", { name: "Pending Tasks" })).toBeVisible();
  await expect(page.getByTestId("create-case-link")).toBeVisible();
  await expect(page.getByTestId("dashboard-block-overall-total-row")).toContainText(
    /\d+ \/ \d+/,
  );
  await expect(page.locator('[data-testid^="dashboard-block-row-"][aria-selected="true"]')).toHaveCount(1);
  const dashboardTasks = await listDashboardTasks(page);
  expect(dashboardTasks.length).toBeGreaterThan(0);
  await expect(page.getByRole("link", { name: "Progress", exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Admin" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Users" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Operations" })).toHaveCount(0);
});

test("logging out redirects cleanly without stale task, case, or block refetches after the click", async ({ page }) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  const unauthorizedResponses: string[] = [];
  const protectedApiPattern = /\/api\/(tasks(?:\?.*)?|cases(?:\?.*)?|blocks(?:\?.*)?)$/;
  const recordUnauthorizedResponse = (response: Response) => {
    const url = response.url();
    if (response.status() === 401 && protectedApiPattern.test(url)) {
      unauthorizedResponses.push(url);
    }
  };
  page.on("response", recordUnauthorizedResponse);

  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL((url) => url.pathname === "/login");
  await expect(page.getByTestId("login-username")).toBeVisible();
  await page.waitForTimeout(750);

  page.off("response", recordUnauthorizedResponse);
  expect(unauthorizedResponses).toEqual([]);
});

test("dual-role users default to rater mode, use explicit mode switching, and honor unsaved-change prompts", async ({
  page,
}) => {
  await login(page, "dual", "dual-pass");
  await ensureDashboard(page);
  await expect(page.getByRole("button", { name: "Rater", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("button", { name: "Admin", exact: true })).toHaveAttribute("aria-pressed", "false");

  await page.goto("/admin");
  await page.waitForURL((url) => url.pathname === "/");
  await expect(page.getByRole("heading", { name: "Task Dashboard", exact: true })).toBeVisible();

  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "DUAL9001", "Dana", "Rater");
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill("Dual-role navigation test");
  await page.getByTestId("create-case-submit").click();
  await expectAnesAWorkflow(page);

  let releaseDraftSave!: () => void;
  const draftSaveReleased = new Promise<void>((resolve) => {
    releaseDraftSave = resolve;
  });
  let heldDraftSaveCount = 0;
  const holdDraftSave = async (route: Route) => {
    if (route.request().method() !== "POST") {
      await route.continue();
      return;
    }
    heldDraftSaveCount += 1;
    await draftSaveReleased;
    try {
      await route.continue();
    } catch (error) {
      if (error instanceof Error && error.message.includes("Route is already handled")) {
        return;
      }
      throw error;
    }
  };
  await page.route("**/api/tasks/*/draft", holdDraftSave);
  await page.getByTestId("section-editor-textarea-patient_info").fill("Dual-role pending changes");
  await expect.poll(() => heldDraftSaveCount, { timeout: 5_000 }).toBeGreaterThan(0);
  try {
    await page.getByRole("button", { name: "Admin", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "Unsaved changes" })).toBeVisible();
    await page.getByRole("button", { name: "Stay on page" }).click();
    await expect(page).toHaveURL(/\/cases\//);
    await expect(page.getByRole("button", { name: "Rater", exact: true })).toHaveAttribute("aria-pressed", "true");

    await page.getByRole("button", { name: "Admin", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "Unsaved changes" })).toBeVisible();
    await page.getByRole("button", { name: "Leave anyway" }).click();
  } finally {
    releaseDraftSave();
    await page.unroute("**/api/tasks/*/draft", holdDraftSave);
  }
  await page.waitForURL((url) => url.pathname === "/admin");
  await expect(page.getByRole("heading", { name: "Admin Dashboard", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Admin", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("link", { name: "Task Dashboard" })).toHaveCount(0);

  await page.goto("/progress");
  await page.waitForURL((url) => url.pathname === "/admin");

  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL((url) => url.pathname === "/login");
  await login(page, "dual", "dual-pass");
  await page.waitForURL((url) => url.pathname === "/");
  await expect(page.getByRole("button", { name: "Rater", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("button", { name: "Admin", exact: true })).toHaveAttribute("aria-pressed", "false");
});

test("case creation shows canonical surgical specialty labels with per-option tooltips", async ({
  page,
}) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  await page.getByTestId("create-case-link").click();
  await expect(
    page.getByRole("radio", {
      name: SURGICAL_SPECIALTY_OPTIONS[0].label,
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.getByText(/currently in study/i).first()).toBeVisible();

  const specialtyFieldHelp = page.getByRole("button", {
    name: "Select Surgical Specialty based on primary surgeon's surgical specialty.",
  });
  await expectTooltipFromFocus(
    page,
    specialtyFieldHelp,
    "Select Surgical Specialty based on primary surgeon's surgical specialty.",
  );

  for (const option of SURGICAL_SPECIALTY_OPTIONS) {
    await expect(page.getByRole("radio", { name: option.label, exact: true })).toBeVisible();
    const helpTip = page.getByRole("button", {
      name: `Specialty examples for ${option.label}`,
    });
    await expectTooltipFromFocus(page, helpTip, option.tooltip);
  }

  await page.setViewportSize({ width: 960, height: 900 });
  await expect
    .poll(async () =>
      page.locator(".specialty-grid").evaluate((element) =>
        getComputedStyle(element).gridTemplateColumns.trim().split(/\s+/).length,
      ),
    )
    .toBe(1);
  await expect(page.getByText(/currently in study/i).first()).toBeVisible();
});

test("rater progress redirects to the dashboard and admin progress remains available", async ({
  page,
}) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await expect(page.getByRole("link", { name: "Progress", exact: true })).toHaveCount(0);

  await page.goto("/progress");
  await page.waitForURL((url) => url.pathname === "/");
  await expect(page.getByRole("heading", { name: "Task Dashboard", exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL((url) => url.pathname === "/login");

  await login(page, "admin", "admin-pass");
  await page.goto("/admin/progress");
  const studySnapshot = page.getByRole("img", { name: /Study snapshot\./ });
  await expect(page.getByRole("heading", { name: "Case Scope" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Study Snapshot" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Overview" })).toBeVisible();
  await expect(page.getByLabel("Add anesthetist rater")).toBeVisible();
  await page.getByRole("button", { name: "Hide Study Snapshot" }).click();
  await expect(page.getByRole("img", { name: /Study snapshot\./ })).toHaveCount(0);
  await page.getByRole("button", { name: "Show Study Snapshot" }).click();
  await expect(page.getByRole("img", { name: /Study snapshot\./ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Study Component Completion" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Case Surgical Specialty" })).toBeVisible();
  await expect(page.getByRole("button", { name: "All Cases", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Subset Cases" })).toBeVisible();
  await expect(page.getByRole("button", { name: "By Day" })).toBeVisible();
  await expect(page.getByRole("button", { name: "By Block" }).first()).toBeVisible();
});

test("case-intake surfaces show study snapshot guidance", async ({ page }) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  await page.getByTestId("create-case-link").click();
  await expect(
    page.getByRole("radio", { name: /Cardiothoracic & Vascular Surgery/ }),
  ).toBeVisible();
  await expect(page.getByText(/cases currently in study/).first()).toBeVisible();
});

test("sidebar width persists during a session and resets after logout", async ({ page }) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  const sidebar = page.locator(".sidebar");
  const getSidebarWidth = async () => Math.round((await sidebar.boundingBox())?.width ?? 0);
  const initialWidth = await getSidebarWidth();
  const handleBox = await page.getByTestId("sidebar-resize-handle").boundingBox();
  if (!handleBox) {
    throw new Error("Sidebar resize handle was not visible.");
  }

  const handleX = handleBox.x + handleBox.width / 2;
  const handleY = handleBox.y + handleBox.height / 2;
  await page.mouse.move(handleX, handleY);
  await page.mouse.down();
  await page.mouse.move(handleX + 84, handleY, { steps: 8 });
  await page.mouse.up();

  await expect.poll(getSidebarWidth).toBeGreaterThan(initialWidth + 50);
  const resizedWidth = await getSidebarWidth();

  await page.reload();
  await ensureDashboard(page);
  const reloadedWidth = await getSidebarWidth();
  expect(Math.abs(reloadedWidth - resizedWidth)).toBeLessThanOrEqual(8);

  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL((url) => url.pathname === "/login");

  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  const resetWidth = await getSidebarWidth();
  expect(Math.abs(resetWidth - initialWidth)).toBeLessThanOrEqual(8);
});

test("Anes-A workflows redirect to the dashboard if the case disappears", async ({ page }) => {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);

  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "TEST9010");
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill("Lost access redirect");
  await page.getByTestId("create-case-submit").click();

  await expectAnesAWorkflow(page);
  await page.waitForURL((url) => /^\/cases\/[0-9A-F]{8}$/.test(url.pathname));
  const caseId = page.url().match(/\/cases\/([0-9A-F]{8})/)?.[1];
  expect(caseId).toBeTruthy();

  const deleteStatus = await page.evaluate(async (currentCaseId) => {
    const response = await fetch(`/api/cases/${currentCaseId}`, {
      method: "DELETE",
      credentials: "include",
      headers: { "X-Study-App-CSRF": "1" },
    });
    return response.status;
  }, caseId!);
  expect(deleteStatus).toBe(204);

  await page.reload();
  await page.waitForURL((url) => url.pathname === "/");
  await expect(page.getByRole("heading", { name: "Task Dashboard", exact: true })).toBeVisible();
  await expect(page.getByText("This Anes-A workflow is no longer available.")).toBeVisible();
});
