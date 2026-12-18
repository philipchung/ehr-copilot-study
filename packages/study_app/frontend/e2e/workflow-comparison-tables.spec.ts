import { expect, test, type Page } from "./fixtures";

import {
  attestEligibilityReview,
  buildChatEhrRaw,
  confirmPlanLock,
  ensureDashboard,
  ensurePlanDrawerExpanded,
  fillCaseIdentity,
  fillNewCaseDates,
  findDashboardTask,
  login,
  openDashboardTask,
  resetE2EDatabase,
} from "./testUtils";
import { completeOpenAnesAInitialPlanStep } from "./studyWorkflowTransitions";

const TASK_PLAN_LOCK_CONFIRMATION_MESSAGE =
  "Submitting your Anesthetic Plan is final and you will no longer be able to edit the Anesthetic Plan.";

test.describe.configure({ mode: "serial" });

async function assertResponsiveWorkflowTable(
  page: Page,
  tableSelector: string,
  options: { mobileText?: string[] } = {},
) {
  const table = page.locator(tableSelector).first();
  const header = table.locator(".workflow-frozen-comparison-header").first();
  const sectionHeader = table.getByRole("columnheader", { name: "Section" }).first();
  const headerRightPane = table.locator(".workflow-frozen-comparison-header-pane--right").first();
  const headerTrack = table.locator(".workflow-frozen-comparison-header-track").first();
  const scrollFrame = table.locator(".workflow-frozen-comparison-scroll-frame").first();
  const rightPane = table.locator(".workflow-frozen-comparison-body-pane--right").first();
  const rowHeader = table.locator(".workflow-frozen-comparison-row-header-cell").first();
  const boundaryHandle = table.locator(".column-resize-handle-boundary").first();
  const boundedBody = page.locator(".page-layout-body").first();
  const contentScrollRegion = page.locator(".content-scroll-region").first();

  await expect(table).toBeVisible();
  await expect(boundedBody).toBeVisible();

  if (await table.evaluate((element) => element.classList.contains("chart-review-table--mobile"))) {
    await expect(table.locator(".chart-review-mobile-card").first()).toBeVisible();
    for (const text of options.mobileText ?? ["Manual Chart Review", "ChatEHR Chart Review"]) {
      await expect(table.getByText(text).first()).toBeVisible();
    }
    await expect(contentScrollRegion).toBeVisible();
    const mobileOverflow = await contentScrollRegion.evaluate((element) => ({
      clientWidth: element.clientWidth,
      scrollWidth: element.scrollWidth,
    }));
    expect(mobileOverflow.scrollWidth).toBeLessThanOrEqual(mobileOverflow.clientWidth + 1);
    return;
  }

  await expect(sectionHeader).toBeVisible();
  await expect(rightPane).toBeVisible();
  await expect(boundaryHandle).toBeVisible();
  await expect(header).toHaveCSS("position", "sticky");

  await boundedBody.evaluate((element, selector) => {
    const target = element.querySelector(selector);
    if (!(target instanceof HTMLElement)) {
      throw new Error(`Unable to locate ${selector} within the bounded workflow body.`);
    }
    element.scrollTop = Math.max(target.offsetTop - 24, 0);
    element.dispatchEvent(new Event("scroll"));
  }, tableSelector);
  await expect
    .poll(async () => {
      const positions = await Promise.all([
        header.evaluate((element) => Math.round(element.getBoundingClientRect().top)),
        table.evaluate((element) => Math.round(element.getBoundingClientRect().top)),
      ]).catch(() => null);
      if (!positions) {
        return Number.POSITIVE_INFINITY;
      }
      const [headerTop, tableTop] = positions;
      return Math.abs(headerTop - tableTop);
    })
    .toBeLessThanOrEqual(4);

  await boundedBody.evaluate((element, selector) => {
    const target = element.querySelector(selector);
    if (!(target instanceof HTMLElement)) {
      throw new Error(`Unable to locate ${selector} within the bounded workflow body.`);
    }
    element.scrollTop = Math.max(target.offsetTop + 180, 0);
    element.dispatchEvent(new Event("scroll"));
  }, tableSelector);
  await expect
    .poll(async () => {
      const positions = await Promise.all([
        header.evaluate((element) => Math.round(element.getBoundingClientRect().top)),
        boundedBody.evaluate((element) => Math.round(element.getBoundingClientRect().top)),
      ]).catch(() => null);
      if (!positions) {
        return Number.POSITIVE_INFINITY;
      }
      const [headerTop, bodyTop] = positions;
      return Math.abs(headerTop - bodyTop);
    })
    .toBeLessThanOrEqual(8);

  const stickyHeaderTop = await header.evaluate((element) =>
    Math.round(element.getBoundingClientRect().top),
  );
  const stickyBodyTop = await boundedBody.evaluate((element) =>
    Math.round(element.getBoundingClientRect().top),
  );

  await boundedBody.evaluate((element, selector) => {
    const target = element.querySelector(selector);
    if (!(target instanceof HTMLElement)) {
      throw new Error(`Unable to locate ${selector} within the bounded workflow body.`);
    }
    element.scrollTop = Math.min(
      Math.max(target.offsetTop + target.offsetHeight + 120, 0),
      element.scrollHeight - element.clientHeight,
    );
    element.dispatchEvent(new Event("scroll"));
  }, tableSelector);
  await expect
    .poll(async () => {
      const headerTop = await header.evaluate((element) =>
        Math.round(element.getBoundingClientRect().top),
      );
      return Math.abs(headerTop - stickyHeaderTop);
    })
    .toBeGreaterThan(12);
  await expect
    .poll(async () => {
      const headerBottom = await header.evaluate((element) =>
        Math.round(element.getBoundingClientRect().bottom),
      );
      const tableBottom = await table.evaluate((element) =>
        Math.round(element.getBoundingClientRect().bottom),
      );
      return Math.abs(headerBottom - tableBottom);
    })
    .toBeLessThanOrEqual(8);
  await expect
    .poll(async () => {
      const headerTop = await header.evaluate((element) =>
        Math.round(element.getBoundingClientRect().top),
      );
      return headerTop - stickyBodyTop;
    })
    .toBeLessThan(-8);

  await boundedBody.evaluate((element, selector) => {
    const target = element.querySelector(selector);
    if (!(target instanceof HTMLElement)) {
      throw new Error(`Unable to locate ${selector} within the bounded workflow body.`);
    }
    element.scrollTop = Math.max(target.offsetTop + 180, 0);
    element.dispatchEvent(new Event("scroll"));
  }, tableSelector);
  await expect
    .poll(async () => {
      const positions = await Promise.all([
        header.evaluate((element) => Math.round(element.getBoundingClientRect().top)),
        boundedBody.evaluate((element) => Math.round(element.getBoundingClientRect().top)),
      ]).catch(() => null);
      if (!positions) {
        return Number.POSITIVE_INFINITY;
      }
      const [headerTop, bodyTop] = positions;
      return Math.abs(headerTop - bodyTop);
    })
    .toBeLessThanOrEqual(8);

  const scrollContract = await Promise.all([
    boundedBody.evaluate((element) => ({
      clientWidth: element.clientWidth,
      overflowX: getComputedStyle(element).overflowX,
      scrollWidth: element.scrollWidth,
    })),
    scrollFrame.evaluate((element) => ({
      overflowX: getComputedStyle(element).overflowX,
    })),
    rightPane.evaluate((element) => ({
      clientWidth: element.clientWidth,
      overflowX: getComputedStyle(element).overflowX,
      scrollWidth: element.scrollWidth,
    })),
    contentScrollRegion.evaluate((element) => ({
      overflowX: getComputedStyle(element).overflowX,
    })),
  ]);
  const [boundedOverflow, frameOverflow, rightPaneOverflow, contentOverflow] = scrollContract;
  expect(boundedOverflow.scrollWidth).toBeGreaterThan(boundedOverflow.clientWidth);
  expect(boundedOverflow.overflowX).toMatch(/auto|scroll/);
  expect(frameOverflow.overflowX).toBe("visible");
  expect(rightPaneOverflow.scrollWidth).toBeLessThanOrEqual(rightPaneOverflow.clientWidth + 1);
  expect(rightPaneOverflow.overflowX).toBe("visible");
  expect(contentOverflow.overflowX).not.toMatch(/auto|scroll/);

  const boundaryAlignmentDelta = await Promise.all([
    boundaryHandle.evaluate((element) => {
      const rect = element.getBoundingClientRect();
      return Math.round(rect.left + rect.width / 2);
    }),
    headerRightPane.evaluate((element) => Math.round(element.getBoundingClientRect().left)),
  ]).then(([handleCenter, rightPaneLeft]) => Math.abs(handleCenter - rightPaneLeft));
  expect(boundaryAlignmentDelta).toBeLessThanOrEqual(3);

  const rowHeaderLeftBefore = await rowHeader.evaluate((element) =>
    Math.round(element.getBoundingClientRect().left),
  );
  await boundedBody.evaluate((element) => {
    element.scrollLeft = Math.min(240, element.scrollWidth - element.clientWidth);
    element.dispatchEvent(new Event("scroll"));
  });
  await expect
    .poll(async () => {
      return boundedBody.evaluate((element) => element.scrollLeft);
    })
    .toBeGreaterThan(0);
  await expect
    .poll(async () => {
      const style = await headerTrack.getAttribute("style");
      return style ?? "";
    })
    .not.toContain("translateX(");
  const rowHeaderLeftAfter = await rowHeader.evaluate((element) =>
    Math.round(element.getBoundingClientRect().left),
  );
  expect(Math.abs(rowHeaderLeftAfter - rowHeaderLeftBefore)).toBeLessThanOrEqual(6);
}

async function openUtilityQuestionnaireTask(page: Page) {
  await login(page, "rater-b", "rater-b-pass");
  await openDashboardTask(page, await findDashboardTask(page, { completed: false, role: "B" }));
  await attestEligibilityReview(page);
  await ensurePlanDrawerExpanded(page);
  const planTextarea = page.getByTestId("task-plan-textarea");
  const submitPlanButton = page.getByTestId("task-plan-complete");
  await expect(planTextarea).toBeVisible();
  await planTextarea.fill("Responsive utility questionnaire browser test");
  await expect(submitPlanButton).toBeVisible();
  await expect(submitPlanButton).toBeEnabled();
  await submitPlanButton.click();
  await confirmPlanLock(page, TASK_PLAN_LOCK_CONFIRMATION_MESSAGE);
  await expect(page.getByRole("heading", { name: "Utility Questionnaire" })).toBeVisible();
}

async function openManualVsChatEhrComparison(
  page: Page,
  mrn: string,
  options: {
    assertRendererBreakpoints?: boolean;
    assertSectionEditorTable?: boolean;
    expectMobileSectionEditor?: boolean;
  } = {},
) {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, mrn);
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill("Comparison table browser test");
  await page.getByTestId("create-case-submit").click();
  await expect(page.getByRole("heading", { name: "Manual Chart Review", exact: true })).toBeVisible();
  if (options.expectMobileSectionEditor) {
    await expect(page.getByTestId("section-editor-editable")).toHaveClass(
      /chart-review-table--mobile/,
    );
  }
  if (options.assertSectionEditorTable) {
    await assertResponsiveWorkflowTable(page, ".section-editor-table", {
      mobileText: ["Blank"],
    });
  }
  if (options.assertRendererBreakpoints) {
    const sectionEditor = page.getByTestId("section-editor-editable");
    const boundary = page
      .locator(".chart-review-table-responsive-boundary")
      .filter({ has: sectionEditor });
    try {
      for (const [width, renderer] of [
        [719, "mobile-cards"],
        [720, "desktop-frozen"],
        [721, "desktop-frozen"],
      ] as const) {
        await boundary.evaluate((element, exactWidth) => {
          const boundaryElement = element as HTMLElement;
          boundaryElement.style.width = `${exactWidth}px`;
          boundaryElement.style.maxWidth = `${exactWidth}px`;
        }, width);
        await expect.poll(() => boundary.evaluate(element => element.clientWidth))
          .toBe(width);
        await expect(boundary).toHaveAttribute(
          "data-chart-review-renderer",
          renderer,
        );
      }
    } finally {
      await boundary.evaluate((element) => {
        const boundaryElement = element as HTMLElement;
        boundaryElement.style.width = "";
        boundaryElement.style.maxWidth = "";
      });
      // Wait for the renderer to settle on the natural width. The caller fills
      // textareas next, and that helper reads the renderer to decide whether to
      // arm the mobile guard.
      await expect
        .poll(() =>
          boundary.evaluate((element) => {
            const expected =
              element.clientWidth < 720 ? "mobile-cards" : "desktop-frozen";
            return element.getAttribute("data-chart-review-renderer") === expected;
          }),
        )
        .toBe(true);
    }
  }
  await completeOpenAnesAInitialPlanStep(page, mrn);
  await page.getByTestId("open-chat-ehr-modal").click();
  await page.getByTestId("chat-ehr-raw-text").fill(buildChatEhrRaw("Comparison ChatEHR"));
  await page.getByRole("button", { name: "Auto-parse ChatEHR" }).click();
  await page.getByTestId("chat-ehr-lookback-3_months").check();
  await page.getByTestId("chat-ehr-chart-review-complete").click();
  await expect(
    page.getByRole("heading", { name: "Manual Chart Review vs ChatEHR Chart Review" }),
  ).toBeVisible();
}

test.describe("mobile workflow comparison tables", () => {
  test.use({ viewport: { width: 430, height: 932 } });

  test.beforeEach(() => {
    resetE2EDatabase();
  });

  test("manual vs ChatEHR comparison renders as mobile cards", async ({ page }) => {
    await openManualVsChatEhrComparison(page, "WCTM9001", {
      assertSectionEditorTable: true,
      expectMobileSectionEditor: true,
    });

    await assertResponsiveWorkflowTable(page, ".comparison-table");
  });

  test("utility questionnaire renders as mobile cards", async ({ page }) => {
    await openUtilityQuestionnaireTask(page);
    await assertResponsiveWorkflowTable(page, ".utility-comparison-table");
  });

});

test.describe("narrow desktop workflow comparison tables", () => {
  test.use({ viewport: { width: 900, height: 900 } });

  test.beforeEach(() => {
    resetE2EDatabase();
  });

  test("manual vs ChatEHR comparison scrolls instead of over-compressing in split-screen widths", async ({
    page,
  }) => {
    await openManualVsChatEhrComparison(page, "WCTD9001", {
      assertRendererBreakpoints: true,
      assertSectionEditorTable: true,
    });

    await assertResponsiveWorkflowTable(page, ".comparison-table");
  });

  test("utility questionnaire scrolls instead of over-compressing in split-screen widths", async ({
    page,
  }) => {
    await openUtilityQuestionnaireTask(page);
    await assertResponsiveWorkflowTable(page, ".utility-comparison-table");
  });

});
