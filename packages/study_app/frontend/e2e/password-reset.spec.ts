import { expect, test } from "./fixtures";

import {
  clearEmailOutbox,
  ensureDashboard,
  expirePasswordResetToken,
  extractPasswordResetToken,
  getPasswordResetLink,
  login,
  resetE2EDatabase,
} from "./testUtils";

const RATER_A_EMAIL = "demo+rater.a@example.org";

test.describe.configure({ mode: "serial" });

test.beforeEach(() => {
  resetE2EDatabase();
});

test("forgot-password accepts username and email with generic success copy", async ({ page }) => {
  await page.goto("/forgot-password");
  await page.getByPlaceholder("Username or email").fill("rater-a");
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByText(/If an active account matches/)).toBeVisible();

  await clearEmailOutbox(page);
  await page.goto("/forgot-password");
  await page.getByPlaceholder("Username or email").fill(RATER_A_EMAIL);
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByText(/If an active account matches/)).toBeVisible();
});

test("reset link supports success, mismatch, reuse, and expiry flows", async ({ page }) => {
  await page.goto("/forgot-password");
  await page.getByPlaceholder("Username or email").fill("rater-a");
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByText(/If an active account matches/)).toBeVisible();
  const mismatchLink = await getPasswordResetLink(page, RATER_A_EMAIL);

  await page.goto(mismatchLink);
  await expect(page).toHaveURL((url) => url.pathname === "/reset-password" && url.hash === "");
  const newPasswordInput = page.locator('input[name="new_password"]');
  const confirmPasswordInput = page.locator('input[name="confirm_password"]');
  await expect(newPasswordInput).toHaveAttribute("type", "password");
  await expect(confirmPasswordInput).toHaveAttribute("type", "password");
  await page.getByRole("button", { name: "Show passwords" }).click();
  await expect(newPasswordInput).toHaveAttribute("type", "text");
  await expect(confirmPasswordInput).toHaveAttribute("type", "text");
  await page.locator('input[name="new_password"]').fill("reset-pass-1");
  await page.locator('input[name="confirm_password"]').fill("reset-pass-2");
  await page.getByRole("button", { name: "Set new password" }).click();
  await expect(page.getByText("Passwords must match.")).toBeVisible();

  await page.goto("/forgot-password");
  await page.getByPlaceholder("Username or email").fill("rater-a");
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByText(/If an active account matches/)).toBeVisible();
  const successLink = await getPasswordResetLink(page, RATER_A_EMAIL);

  await page.goto(successLink);
  await expect(page).toHaveURL((url) => url.pathname === "/reset-password" && url.hash === "");
  await page.locator('input[name="new_password"]').fill("reset-pass-3");
  await page.locator('input[name="confirm_password"]').fill("reset-pass-3");
  await page.getByRole("button", { name: "Set new password" }).click();
  await expect(page.getByText(/Your password has been updated/)).toBeVisible();

  await page.goto(successLink);
  await expect(page.getByText("Invalid or expired reset link.")).toBeVisible();

  await page.goto("/forgot-password");
  await page.getByPlaceholder("Username or email").fill("rater-a");
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByText(/If an active account matches/)).toBeVisible();
  const expiredLink = await getPasswordResetLink(page, RATER_A_EMAIL);
  const expiredToken = extractPasswordResetToken(expiredLink);
  await expirePasswordResetToken(page, expiredToken);

  await page.goto(expiredLink);
  await expect(page).toHaveURL((url) => url.pathname === "/reset-password" && url.hash === "");
  await expect(page.getByText("Invalid or expired reset link.")).toBeVisible();
});

test("authenticated users can open change-password from the sidebar and must provide current password", async ({
  page,
}) => {
  await login(page, "dual", "dual-pass");
  await ensureDashboard(page);
  await page.getByRole("button", { name: "Reset password" }).click();
  const changePasswordModal = page.getByRole("dialog", { name: "Reset password" });
  await expect(changePasswordModal).toBeVisible();

  await page.locator('input[name="current_password"]').fill("wrong-pass");
  await page.locator('input[name="new_password"]').fill("better-pass-1");
  await page.locator('input[name="confirm_password"]').fill("better-pass-1");
  await page.getByRole("button", { name: "Update password" }).click();
  await expect(page.getByText("Invalid password")).toBeVisible();

  await page.locator('input[name="current_password"]').fill("dual-pass");
  await page.locator('input[name="new_password"]').fill("better-pass-2");
  await page.locator('input[name="confirm_password"]').fill("better-pass-2");
  await page.getByRole("button", { name: "Update password" }).click();
  await expect(changePasswordModal).toBeHidden();
  await expect(page.getByRole("heading", { name: "Task Dashboard", exact: true })).toBeVisible();
});
