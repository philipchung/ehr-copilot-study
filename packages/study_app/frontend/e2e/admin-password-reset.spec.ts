import { expect, test } from "./fixtures";

import {
  getPasswordResetLink,
  login,
  resetE2EDatabase,
} from "./testUtils";

const RATER_A_EMAIL = "demo+rater.a@example.org";

test.describe.configure({ mode: "serial" });

test.beforeEach(() => {
  resetE2EDatabase();
});

test("admin can send reset link and keep direct temporary-password flow", async ({ page }) => {
  await login(page, "admin", "admin-pass");
  await page.goto("/admin/users");
  await page.getByTestId("user-card-rater-a").click();
  await page.getByTestId("send-user-reset-link-rater-a").click();
  await page
    .getByLabel("Send reset link to rater-a")
    .getByRole("button", { name: "Send reset link" })
    .click();
  await expect(page.getByText(/Send a single-use reset link to/)).toHaveCount(0);

  const resetLink = await getPasswordResetLink(page, RATER_A_EMAIL);
  await page.goto(resetLink);
  await page.locator('input[name="new_password"]').fill("mail-reset-pass");
  await page.locator('input[name="confirm_password"]').fill("mail-reset-pass");
  await page.getByRole("button", { name: "Set new password" }).click();
  await expect(page.getByText(/Your password has been updated/)).toBeVisible();

  await page.goto("/admin/users");
  await page.getByTestId("user-card-rater-a").click();
  await page.getByTestId("set-user-temporary-password-rater-a").click();
  await page.locator('input[name="new_password"]').fill("temp-admin-pass");
  await page.locator('input[name="confirm_password"]').fill("temp-admin-pass");
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Set temporary password" })
    .click();

  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL((url) => url.pathname === "/login");
  await login(page, "rater-a", "temp-admin-pass");
  await page.waitForURL((url) => url.pathname === "/change-password");
  await page.locator('input[name="current_password"]').fill("temp-admin-pass");
  await page.locator('input[name="new_password"]').fill("final-rater-a-pass");
  await page.locator('input[name="confirm_password"]').fill("final-rater-a-pass");
  await page.getByRole("button", { name: "Update password" }).click();
  await page.waitForURL((url) => url.pathname === "/");
  await expect(page.getByRole("heading", { name: "Task Dashboard", exact: true })).toBeVisible();
});
