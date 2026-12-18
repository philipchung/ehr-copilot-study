import { expect, test } from "./fixtures";

import { login, openHeaderFilter, openToolbarFilter, resetE2EDatabase } from "./testUtils";

test.describe.configure({ mode: "serial" });

test.beforeEach(() => {
  resetE2EDatabase();
});

test("admin can edit users and reset a password", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/users");
  await page.getByTestId("user-card-rater-b").click();
  await page.getByLabel("Display name for rater-b").fill("Jordan Patel Updated");
  await page.getByTestId("save-user-rater-b").click();
  await page.getByTestId("set-user-temporary-password-rater-b").click();
  await page.getByPlaceholder("New password", { exact: true }).fill("updated-rater-b-pass");
  await page.getByPlaceholder("Confirm new password", { exact: true }).fill("updated-rater-b-pass");
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Set temporary password", exact: true })
    .click();
  await expect(page.getByRole("dialog")).not.toBeVisible();
});

test("admin can create a user and sees duplicate username validation", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/users");
  await page.getByTestId("users-toolbar-add-button").click();
  const addUserModal = page.getByRole("dialog", { name: "Add User" });
  await addUserModal.getByPlaceholder("Username", { exact: true }).fill("demo-c");
  await addUserModal.getByPlaceholder("Email", { exact: true }).fill("demo-c@example.test");
  await addUserModal.getByPlaceholder("Display name", { exact: true }).fill("Demo Clinician");
  await addUserModal.getByPlaceholder("Temporary password", { exact: true }).fill("temporary-pass");
  await addUserModal.getByRole("button", { name: "Create rater" }).click();
  await expect(page.getByTestId("user-card-demo-c")).toBeVisible();

  await page.getByTestId("users-toolbar-add-button").click();
  const duplicateModal = page.getByRole("dialog", { name: "Add User" });
  await duplicateModal.getByPlaceholder("Username", { exact: true }).fill("demo-c");
  await duplicateModal.getByPlaceholder("Email", { exact: true }).fill("duplicate-demo-c@example.test");
  await duplicateModal.getByPlaceholder("Display name", { exact: true }).fill("Duplicate Demo Clinician");
  await duplicateModal.getByPlaceholder("Temporary password", { exact: true }).fill("temporary-pass");
  await duplicateModal.getByRole("button", { name: "Create rater" }).click();
  await expect(duplicateModal.getByText("Username already exists.")).toBeVisible();
});

test("admin users page supports toolbar and column header filters", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/users");
  await expect(page.getByTestId("users-toolbar-add-button")).toBeVisible();
  await (await openToolbarFilter(page, ".users-table-toolbar", "Role"))
    .getByRole("combobox", { name: "Filter users by role" })
    .selectOption("admin");
  await expect(page).toHaveURL(/role=admin/);
  await expect(page.getByTestId("user-card-admin")).toBeVisible();
  await expect(page.getByTestId("user-card-rater-b")).toHaveCount(0);

  await (await openHeaderFilter(page, "Username"))
    .getByRole("textbox", { name: "Filter users by username, email, or display name" })
    .fill("dual");
  await expect(page).toHaveURL(/search=dual/);
  await expect(page.getByTestId("user-card-dual")).toBeVisible();
  await expect(page.getByTestId("user-card-admin")).toHaveCount(0);
});

test("admin can update operations settings and run exports", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/exports");
  await expect(page.getByTestId("operations-status-chip-nightly_exports")).toBeVisible();
  await expect(page.getByRole("button", { name: "Run exports now", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Run pending jobs", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Run pg_dump now", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Queue overdue scan", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Show Operations Settings" }).click();
  const drawer = page.getByRole("complementary", { name: "Operations Settings" });
  await expect(drawer).toBeVisible();
  const schedulerRow = drawer.locator("label.user-setting-row", { hasText: "Scheduler enabled" });
  const jsonExportRow = drawer.locator("label.user-setting-row", { hasText: "JSON export enabled" });
  await expect(schedulerRow).toBeVisible();
  await expect(jsonExportRow).toBeVisible();
  await expect(schedulerRow.getByTestId("help-tip-trigger")).toBeVisible();
  await expect(jsonExportRow.getByTestId("help-tip-trigger")).toBeVisible();
  const drawerBounds = await drawer.boundingBox();
  const schedulerBounds = await schedulerRow.boundingBox();
  const jsonExportBounds = await jsonExportRow.boundingBox();
  expect(drawerBounds).not.toBeNull();
  expect(schedulerBounds).not.toBeNull();
  expect(jsonExportBounds).not.toBeNull();
  expect((schedulerBounds?.x ?? 0) + (schedulerBounds?.width ?? 0)).toBeLessThanOrEqual(
    (drawerBounds?.x ?? 0) + (drawerBounds?.width ?? 0) + 1,
  );
  expect((jsonExportBounds?.x ?? 0) + (jsonExportBounds?.width ?? 0)).toBeLessThanOrEqual(
    (drawerBounds?.x ?? 0) + (drawerBounds?.width ?? 0) + 1,
  );
  const settingsSave = page.waitForResponse(
    (response) =>
      response.url().includes("/api/admin/operations/runtime-settings") &&
      response.request().method() === "PATCH" &&
      response.ok(),
  );
  await page.getByLabel("Nightly export time").fill("03:00");
  await page.getByLabel("Nightly pg_dump time").fill("03:15");
  await settingsSave;
  await expect(drawer.getByText("Changes save automatically.")).toBeVisible();
  await drawer.getByRole("button", { name: "Close Operations Settings" }).click();
  await expect(page.locator(".admin-operations-table")).toBeVisible();
  await (await openHeaderFilter(page, "Job"))
    .getByRole("combobox", { name: "Filter operations by job type" })
    .selectOption("nightly_exports");
  await expect(page).toHaveURL(/job_type=nightly_exports/);
  await page.locator(".admin-operations-table tbody tr").first().click();
  await expect(page).toHaveURL(/focus_row=/);
  await expect(page.locator(".admin-cases-workspace-inspector")).toBeVisible();
  await expect(page.locator(".admin-case-inspector-panel")).toContainText("Nightly Export Job");
  await page.getByRole("button", { name: "Run exports now", exact: true }).click();
  await expect(page.locator(".admin-operations-table")).toBeVisible();
});


test("admin progress page shows shared analytics and editable study goals", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin");

  await expect(page.getByRole("heading", { name: "Completed Tasks Over Time" })).toHaveCount(0);
  await page.getByRole("link", { name: "Progress", exact: true }).click();
  await expect(page).toHaveURL(/\/admin\/progress$/);
  const studySnapshot = page.getByRole("img", { name: /Study snapshot\./ });
  await expect(page.getByRole("heading", { name: "Study Snapshot" })).toBeVisible();
  await expect(page.getByText(/Outer ring/)).toBeVisible();
  await expect(page.getByText(/Inner ring/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Case Scope" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Study Component Completion" })).toBeVisible();
  await expect(page.getByText("All anesthetist raters selected.")).toBeVisible();
  await page
    .getByRole("combobox", { name: "Add anesthetist rater" })
    .selectOption({ label: "Avery Chen (rater-a)" });
  await expect(page.getByText("@rater-a")).toBeVisible();
  await expect
    .poll(async () => await studySnapshot.getAttribute("aria-label"))
    .not.toContain("Total cases 0");
  await page.getByRole("button", { name: "Remove rater-a from case scope" }).click();
  await expect
    .poll(async () => await studySnapshot.getAttribute("aria-label"))
    .toContain("Total cases 0");
  await page.getByRole("button", { name: "Hide Case Scope" }).click();
  await expect(page.getByRole("combobox", { name: "Add anesthetist rater" })).toHaveCount(0);
  await page.getByRole("button", { name: "Show Case Scope" }).click();
  await expect(page.getByRole("combobox", { name: "Add anesthetist rater" })).toBeVisible();
  await page
    .getByRole("combobox", { name: "Add anesthetist rater" })
    .selectOption({ label: "All Anesthetist Raters" });
  await expect(page.getByText("All anesthetist raters selected.")).toBeVisible();

  await page.getByRole("button", { name: "Show Progress Settings" }).click();
  const drawer = page.getByRole("complementary", { name: "Progress Settings" });
  await expect(drawer).toBeVisible();
  const component1Input = drawer.getByLabel("Component 1 goal");
  await component1Input.fill("210");
  await drawer.getByRole("button", { name: "Save study goals" }).click();
  await expect(page.getByText(/\/ 210$/).first()).toBeVisible();
});
