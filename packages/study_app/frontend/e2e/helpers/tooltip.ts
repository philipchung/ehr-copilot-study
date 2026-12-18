import { expect, type Locator, type Page } from "@playwright/test";

export async function expectTooltipFromHover(page: Page, trigger: Locator, expectedText: string) {
  const triggerButton = trigger.first();
  await triggerButton.hover();
  const bubble = page.getByTestId("help-tip-bubble").last();
  await expect(bubble).toContainText(expectedText);
  await page.mouse.move(0, 0);
  await expect(bubble).not.toBeVisible();
}

export async function expectTooltipFromFocus(page: Page, trigger: Locator, expectedText: string) {
  const triggerButton = trigger.first();
  await triggerButton.click();
  const bubble = page.getByTestId("help-tip-bubble").last();
  await expect(bubble).toContainText(expectedText);
  await page.keyboard.press("Escape");
  await expect(bubble).not.toBeVisible();
}
