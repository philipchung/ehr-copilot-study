import { expect, type Page } from "@playwright/test";

export async function openHeaderFilter(page: Page, label: string) {
  const menu = page
    .locator(".summary-table .table-filter-menu")
    .filter({ hasText: label })
    .first();
  const trigger = menu.locator("button.table-filter-trigger").first();
  await trigger.scrollIntoViewIfNeeded();
  await trigger.click();
  const popover = page.getByTestId("table-filter-popover").last();
  await expect(popover).toBeVisible();
  return popover;
}

export async function openToolbarFilter(page: Page, scopeSelector: string, label: string) {
  const menu = page.locator(`${scopeSelector} .table-filter-menu`).filter({ hasText: label }).first();
  const trigger = menu.locator("button.table-filter-trigger").first();
  await trigger.scrollIntoViewIfNeeded();
  await trigger.click();
  const popover = page.getByTestId("table-filter-popover").last();
  await expect(popover).toBeVisible();
  return popover;
}

export async function selectToolbarBlock(
  page: Page,
  args: {
    buttonTestId: string;
    blockLabel: string;
  },
) {
  const blockModal = page.getByRole("dialog", { name: "Select Block" });

  for (let attempt = 0; attempt < 3; attempt += 1) {
    const testIdButton = page.getByTestId(args.buttonTestId);
    const blockButton = (await testIdButton.count())
      ? testIdButton
      : page.getByRole("button", { name: "Select Block" });
    await expect(blockButton).toBeVisible();
    try {
      await blockButton.click();
      await expect(blockModal).toBeVisible({ timeout: 5_000 });
      break;
    } catch (error) {
      if (attempt === 2) {
        throw error;
      }
      await page.waitForTimeout(250);
    }
  }

  const selectButton = blockModal
    .locator("button:visible")
    .filter({ hasText: args.blockLabel })
    .first();
  if (await selectButton.count()) {
    await selectButton.click();
  } else {
    await blockModal
      .locator("button:visible")
      .filter({ hasText: args.blockLabel })
      .first()
      .click();
  }
  await expect(blockModal).not.toBeVisible();

  const blockButton = page.getByTestId(args.buttonTestId);
  const selectedBlockButton = (await blockButton.count())
    ? blockButton
    : page.getByRole("button", { name: "Select Block" });
  await expect(selectedBlockButton).toContainText(args.blockLabel);
}
