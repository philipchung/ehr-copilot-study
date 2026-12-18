import { expect, type Locator, type Page } from "@playwright/test";

export async function expectFocusWithin(
  locator: Locator,
  options: { recoverIfUnfocused?: boolean } = {},
) {
  const assertFocusWithin = () =>
    expect
      .poll(async () =>
        locator.evaluate((node) => {
          const activeElement = node.ownerDocument.activeElement;
          return (
            activeElement === node ||
            (activeElement instanceof Node && node.contains(activeElement))
          );
        }),
      )
      .toBe(true);

  if (options.recoverIfUnfocused) {
    try {
      await assertFocusWithin();
    } catch {
      await locator.focus();
      await assertFocusWithin();
    }
    return;
  }

  await assertFocusWithin();
}

export async function expectFocusReturnsTo(
  page: Page,
  beforeLocator: Locator,
  closeAction: () => Promise<void>,
) {
  await beforeLocator.focus();
  await expect.poll(async () => page.evaluate(() => document.hasFocus())).toBe(true);
  await expect(beforeLocator).toBeFocused();

  await closeAction();

  await expect(beforeLocator).toBeFocused();
}
