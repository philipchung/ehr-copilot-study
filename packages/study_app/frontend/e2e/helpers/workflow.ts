import { expect, type Locator, type Page } from "@playwright/test";

import { CHART_REVIEW_SECTIONS } from "../../src/studyConfig";

export type DraftConflictResolution = "recoverable" | "keep-local" | "use-server";

export async function ensurePlanDrawerExpanded(
  page: Page,
  options?: { drawerIndex?: number; textareaTestId?: string },
) {
  const drawerToggle = page.locator(".bottom-drawer-toggle").nth(options?.drawerIndex ?? 0);
  await expect(drawerToggle).toBeVisible({ timeout: 20_000 });
  if ((await drawerToggle.getAttribute("aria-expanded")) !== "true") {
    await drawerToggle.click();
  }
  await expect(drawerToggle).toHaveAttribute("aria-expanded", "true");
  const drawerRoot = drawerToggle.locator("xpath=ancestor::*[contains(@class,'plan-drawer')][1]");
  const textarea = drawerRoot.getByTestId(options?.textareaTestId ?? "task-plan-textarea");
  if (await textarea.count()) {
    await expect(textarea).toBeVisible();
    return;
  }
  await expect(drawerRoot.locator(".plan-drawer-readonly")).toBeVisible();
}

export async function prepareManualChartReviewSubmit(page: Page) {
  await ensurePlanDrawerExpanded(page, { textareaTestId: "initial-plan-textarea" });
  const submitButton = page.getByTestId("manual-chart-review-complete");
  await submitButton.scrollIntoViewIfNeeded();
  await expect(submitButton).toBeVisible({ timeout: 20_000 });
  return submitButton;
}

export async function expectPlanLockConfirmation(page: Page, expectedText?: string) {
  const dialog = page.getByRole("dialog", { name: "Submit Anesthetic Plan" });
  await expect(dialog).toBeVisible();
  if (expectedText) {
    await expect(dialog).toContainText(expectedText);
  }
  return dialog;
}

async function clickPlanLockAction(dialog: Locator, testId: string) {
  const button = dialog.getByTestId(testId);
  for (let attempt = 0; attempt < 3; attempt += 1) {
    await expect(button).toBeVisible({ timeout: 5_000 });
    await expect(button).toBeEnabled({ timeout: 5_000 });
    try {
      await button.click({ timeout: 5_000 });
      return;
    } catch (error) {
      if (!(await dialog.isVisible().catch(() => false))) {
        return;
      }
      if (attempt === 2) {
        throw error;
      }
    }
  }
}

async function expectPlanLockDialogHidden(dialog: Locator) {
  await expect(dialog).toBeHidden({ timeout: 35_000 });
}

export async function confirmPlanLock(page: Page, expectedText?: string) {
  const dialog = await expectPlanLockConfirmation(page, expectedText);
  await clickPlanLockAction(dialog, "plan-lock-confirm-yes");
  await expectPlanLockDialogHidden(dialog);
}

export async function confirmPlanLockIfPresent(page: Page, expectedText?: string) {
  const dialog = page.getByRole("dialog", { name: "Submit Anesthetic Plan" });
  const visible = await dialog
    .waitFor({ state: "visible", timeout: 2_000 })
    .then(() => true)
    .catch(() => false);
  if (!visible) {
    return false;
  }
  if (expectedText) {
    await expect(dialog).toContainText(expectedText);
  }
  await clickPlanLockAction(dialog, "plan-lock-confirm-yes");
  await expectPlanLockDialogHidden(dialog);
  return true;
}

export async function cancelPlanLock(page: Page, expectedText?: string) {
  const dialog = await expectPlanLockConfirmation(page, expectedText);
  await clickPlanLockAction(dialog, "plan-lock-confirm-no");
  await expectPlanLockDialogHidden(dialog);
}

export async function leaveUnsavedChangesIfPresent(page: Page) {
  const dialog = page.getByRole("dialog", { name: "Unsaved changes" });
  if (!(await dialog.isVisible({ timeout: 1_000 }).catch(() => false))) {
    return;
  }
  await dialog.getByRole("button", { name: "Leave anyway" }).click();
  await expect(dialog).toHaveCount(0);
}

export async function resolveDraftConflictIfVisible(
  page: Page,
  options: { resolution?: DraftConflictResolution; timeout?: number } = {},
) {
  const dialog = page.getByRole("dialog", { name: "Resolve draft conflict" });
  const visible = await dialog
    .waitFor({ state: "visible", timeout: options.timeout ?? 1_000 })
    .then(() => true)
    .catch(() => false);
  if (!visible) {
    return false;
  }

  let buttonName: "Keep local copy" | "Use server version";
  if (options.resolution === "use-server") {
    buttonName = "Use server version";
  } else if (options.resolution === "keep-local") {
    buttonName = "Keep local copy";
  } else {
    const noContentDifferences = await dialog
      .getByText("No content differences were found.")
      .isVisible()
      .catch(() => false);
    buttonName = noContentDifferences ? "Use server version" : "Keep local copy";
  }

  const resolutionButton = dialog.getByRole("button", { name: buttonName });
  await expect(resolutionButton).toBeVisible({ timeout: 5_000 });
  await expect(resolutionButton).toBeEnabled({ timeout: 5_000 });
  await resolutionButton.click();
  await expect(dialog).toHaveCount(0);
  return true;
}

export function buildChatEhrRaw(prefix: string, options?: { omitLastSection?: boolean }) {
  const omitLastSection = options?.omitLastSection ?? false;
  const sections = omitLastSection ? CHART_REVIEW_SECTIONS.slice(0, -1) : CHART_REVIEW_SECTIONS;
  return sections
    .map((section, index) => `${section.markdownHeader}\n${prefix} ${index + 1}\n`)
    .join("\n");
}

export async function fillVisibleTextareas(page: Page, prefix: string) {
  const sectionEditor = page.getByTestId("section-editor-editable");
  await expect(sectionEditor).toBeVisible();
  const startedInMobileMode = await sectionEditor.evaluate((element) =>
    element.classList.contains("chart-review-table--mobile"),
  );
  const responsiveBoundary = page
    .locator(".chart-review-table-responsive-boundary")
    .filter({ has: sectionEditor });
  if (startedInMobileMode) {
    await expect(responsiveBoundary).toHaveCount(1);
    await responsiveBoundary.evaluate((element) => {
      const monitoredElement = element as HTMLElement & {
        chartReviewRendererDeparted?: boolean;
        chartReviewRendererObserver?: MutationObserver;
      };
      monitoredElement.chartReviewRendererDeparted = false;
      monitoredElement.chartReviewRendererObserver = new MutationObserver(
        () => {
          if (element.getAttribute("data-chart-review-renderer") !== "mobile-cards") {
            monitoredElement.chartReviewRendererDeparted = true;
          }
        },
      );
      monitoredElement.chartReviewRendererObserver.observe(element, {
        attributeFilter: ["data-chart-review-renderer"],
        attributes: true,
      });
    });
  }

  try {
    for (const [index, section] of CHART_REVIEW_SECTIONS.entries()) {
      const value = `${prefix} ${index + 1}`;
      const attemptCount = startedInMobileMode ? 1 : 2;
      for (let attempt = 0; attempt < attemptCount; attempt += 1) {
        const textarea = sectionEditor.getByTestId(
          `section-editor-textarea-${section.key}`,
        );
        try {
          await expect(textarea).toBeVisible();
          await expect(textarea).toBeEnabled();
          await textarea.scrollIntoViewIfNeeded();
          await textarea.fill(value);
          await expect(textarea).toHaveValue(value);
          break;
        } catch (error) {
          const nodeDetached =
            error instanceof Error && /detached|not attached/i.test(error.message);
          if (!nodeDetached || attempt === attemptCount - 1) {
            throw error;
          }
        }
      }

      if (startedInMobileMode) {
        await expect(page.getByTestId("section-editor-editable")).toHaveClass(
          /chart-review-table--mobile/,
        );
        const rendererDeparted = await responsiveBoundary.evaluate(
          (element) =>
            Boolean(
              (element as HTMLElement & {
                chartReviewRendererDeparted?: boolean;
              }).chartReviewRendererDeparted,
            ),
        );
        expect(
          rendererDeparted,
          "The mobile section editor changed renderer during an edit.",
        ).toBe(false);
      }
    }
  } finally {
    if (startedInMobileMode) {
      await responsiveBoundary
        .evaluate((element) => {
          const monitoredElement = element as HTMLElement & {
            chartReviewRendererObserver?: MutationObserver;
          };
          monitoredElement.chartReviewRendererObserver?.disconnect();
          delete monitoredElement.chartReviewRendererObserver;
        })
        .catch(() => undefined);
    }
  }
}

async function checkRadioInput(page: Page, radio: Locator) {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    await resolveDraftConflictIfVisible(page, { resolution: "recoverable", timeout: 250 });
    await radio.evaluate((node) => node.scrollIntoView({ block: "center", inline: "nearest" }));
    try {
      await radio.check({ timeout: 2_000 });
      await expect(radio).toBeChecked();
      return;
    } catch (error) {
      if (attempt === 2) {
        throw error;
      }
      await page.waitForTimeout(250);
    }
  }
}

async function waitForWorkflowInputRender(page: Page) {
  await page.evaluate(
    () =>
      new Promise<void>((resolve) => {
        window.requestAnimationFrame(() => {
          window.requestAnimationFrame(() => resolve());
        });
      }),
  );
}

export async function completeUtilityQuestionnaire(page: Page, prefix: string) {
  for (const section of CHART_REVIEW_SECTIONS) {
    await leaveUnsavedChangesIfPresent(page);
    const helpfulRadio = page.getByTestId(`utility-rating-${section.key}-helpful`);
    await checkRadioInput(page, helpfulRadio);
  }
  const rationaleAreas = page.locator(".utility-comparison-table textarea:visible:not([disabled])");
  await expect(rationaleAreas).toHaveCount(CHART_REVIEW_SECTIONS.length);
  const rationaleCount = await rationaleAreas.count();
  for (let index = 0; index < rationaleCount; index += 1) {
    await resolveDraftConflictIfVisible(page, { resolution: "recoverable", timeout: 250 });
    const rationale = `${prefix} rationale ${index + 1}`;
    await rationaleAreas.nth(index).fill(rationale);
    await expect(rationaleAreas.nth(index)).toHaveValue(rationale);
    const key = CHART_REVIEW_SECTIONS[index].key;
    await page.getByTestId(key + "_harm_severity").selectOption("0");
    await page.getByTestId(key + "_operational_consequence").selectOption("0");
  }
  const noNearMissRadio = page.locator('input[name="near-miss"][value="false"]');
  await leaveUnsavedChangesIfPresent(page);
  await checkRadioInput(page, noNearMissRadio);

  const noImpactRadio = page.locator('input[name="clinical-impact"][value="No Impact"]');
  await leaveUnsavedChangesIfPresent(page);
  await checkRadioInput(page, noImpactRadio);
  await waitForWorkflowInputRender(page);
}
