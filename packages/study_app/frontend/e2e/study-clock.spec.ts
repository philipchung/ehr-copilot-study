import { expect, test } from "./fixtures";

import {
  advanceStudyClock,
  expectTooltipFromFocus,
  expectTooltipFromHover,
  login,
  resetE2EDatabase,
} from "./testUtils";
import { getActivePhase1Block, setClockToBlockClose } from "./studySimUtils";

test.describe.configure({ mode: "serial" });

test.beforeEach(() => {
  resetE2EDatabase();
});

test("admin can control Study Clock from its dedicated page", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin");
  await expect(page.getByRole("link", { name: "Study Clock" })).toBeVisible();

  await page.goto("/admin/study-clock");
  await expect(page.getByRole("heading", { name: "Study Clock", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "+1 hour" }).click();

  await expect(page.getByText("Simulated Time Active")).toBeVisible();

  await page.getByTestId("study-clock-reset-button").click();
  await expect(page.locator(".status-chip").filter({ hasText: "Real Time" })).toBeVisible();
});

test("study clock changes are global for admin and rater shells", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await advanceStudyClock(page, 60, "Global shell indicator test");
  await page.goto("/admin");
  await expect(page.getByTestId("study-clock-banner")).toBeVisible();

  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL((url) => url.pathname === "/login");
  await login(page, "rater-a", "rater-a-pass");
  await expect(page.getByTestId("study-clock-banner")).toBeVisible();
  await expect(page.getByTestId("study-clock-banner")).toContainText("Simulated study time active");
});

test("advancing the study clock rolls the active block forward", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/study-clock");
  const activeBlock = await getActivePhase1Block(page);
  const response = await setClockToBlockClose(page, activeBlock, "Block rollover counter test");
  expect(response.reconciliation.closed_blocks).toBeGreaterThan(0);
  expect(response.reconciliation.created_blocks).toBeGreaterThan(0);
  await page.goto("/admin/study-clock");
  await expect(page.getByText("Simulated Time Active")).toBeVisible();
});

test("study clock reconciliation counters explain overdue and assignment concern transitions", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/study-clock");

  await expectTooltipFromFocus(
    page,
    page.getByRole("button", { name: "Warned tasks help", exact: true }),
    "overdue-warning threshold",
  );

  await expectTooltipFromFocus(
    page,
    page.getByRole("button", { name: "Escalated tasks help", exact: true }),
    "escalation threshold",
  );

  await expectTooltipFromHover(
    page,
    page.getByRole("button", { name: "Escalated assignment concern help", exact: true }),
    "Assignment concerns that escalated to admin",
  );
});
