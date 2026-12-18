import { expect, test, type Locator, type Page } from "./fixtures";

import {
  attestEligibilityReview,
  ensureDashboard,
  fillCaseIdentity,
  fillNewCaseDates,
  findDashboardTask,
  login,
  openDashboardTask,
  resetE2EDatabase,
} from "./testUtils";

test.describe.configure({ mode: "serial" });
test.use({ viewport: { width: 1280, height: 900 } });

test.beforeEach(() => {
  resetE2EDatabase();
});

async function workflowScrollBody(page: Page) {
  const body = page.locator(".page-layout-body").first();
  await expect(body).toBeVisible();
  return body;
}

async function createInteractiveAnesACase(page: Page) {
  await login(page, "rater-a", "rater-a-pass");
  await ensureDashboard(page);
  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "TEST9050");
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", {
      name: "Cardiothoracic & Vascular Surgery",
      exact: true,
    })
    .check();
  await page.getByTestId("create-case-procedure-name").fill("Responsive header preservation browser test");
  await page.getByTestId("create-case-submit").click();
}

async function setBodyScrollTop(body: Locator, top: number) {
  await body.evaluate((element, nextTop) => {
    element.scrollTop = nextTop;
    element.dispatchEvent(new Event("scroll"));
  }, top);
}

async function assertWorkflowHeaderCycle(page: Page, label: string) {
  const body = await workflowScrollBody(page);

  await expect(page.getByTestId("page-header-expanded"), `${label}: header should start expanded`).toBeVisible();

  await setBodyScrollTop(body, 120);
  await expect(page.getByTestId("page-header-compact"), `${label}: header should collapse after body scroll`).toBeVisible();

  await page.getByTestId("page-header-details-button").click();
  await expect(page.getByTestId("page-header-expanded"), `${label}: Details should re-expand header`).toBeVisible();

  await setBodyScrollTop(body, 132);
  await expect(page.getByTestId("page-header-compact"), `${label}: further scroll should re-collapse header`).toBeVisible();

  await setBodyScrollTop(body, 0);
  await expect(page.getByTestId("page-header-expanded"), `${label}: header should expand again near top`).toBeVisible();
}

async function assertDrawerForcesCompact(page: Page, label: string) {
  const body = await workflowScrollBody(page);
  const drawerToggle = page.locator(".bottom-drawer-toggle").first();

  await setBodyScrollTop(body, 0);
  await expect(page.getByTestId("page-header-expanded"), `${label}: header should be expanded before drawer toggle`).toBeVisible();
  await expect(drawerToggle).toHaveAttribute("aria-expanded", "false");

  await drawerToggle.click();
  await expect(drawerToggle).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByTestId("page-header-compact"), `${label}: opening drawer should force compact mode`).toBeVisible();

  await page.getByTestId("page-header-details-button").click();
  await expect(page.getByTestId("page-header-expanded"), `${label}: Details should expand even while drawer stays open`).toBeVisible();

  await setBodyScrollTop(body, 18);
  await expect(page.getByTestId("page-header-compact"), `${label}: moving back into the task body should re-collapse the header`).toBeVisible();

  await setBodyScrollTop(body, 0);
  await expect(page.getByTestId("page-header-expanded"), `${label}: returning to the top should expand the header again while the drawer stays open`).toBeVisible();
}

async function assertResponsiveTransitionPreservesWorkflowUi(page: Page, label: string) {
  const drawerToggle = page.locator(".bottom-drawer-toggle").first();

  await expect(drawerToggle, `${label}: drawer toggle should be visible before resize`).toBeVisible();
  await expect(drawerToggle).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByTestId("page-header-expanded"), `${label}: header should be expanded by user before resize`).toBeVisible();

  await page.setViewportSize({ width: 560, height: 900 });
  await expect(page.getByTestId("mobile-top-rail"), `${label}: mobile shell should appear after shrinking viewport`).toBeVisible();
  await expect(drawerToggle, `${label}: drawer should remain open in mobile shell`).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByTestId("page-header-expanded"), `${label}: expanded header should persist in mobile shell`).toBeVisible();

  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(page.getByTestId("mobile-top-rail")).toHaveCount(0);
  await expect(drawerToggle, `${label}: drawer should remain open after returning to desktop`).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByTestId("page-header-expanded"), `${label}: expanded header should persist after returning to desktop`).toBeVisible();
}

test("desktop Anes-A workflow uses the two-stage header and drawer-forced compact mode", async ({ page }) => {
  await createInteractiveAnesACase(page);
  await expect(page.getByRole("heading", { name: "Manual Chart Review", exact: true })).toBeVisible();

  await assertWorkflowHeaderCycle(page, "desktop anes-a workflow");
  await assertDrawerForcesCompact(page, "desktop anes-a workflow");
  await assertResponsiveTransitionPreservesWorkflowUi(page, "desktop anes-a workflow");
});

test("desktop reviewer workflow uses the two-stage header and drawer-forced compact mode", async ({ page }) => {
  await login(page, "rater-b", "rater-b-pass");
  await openDashboardTask(page, await findDashboardTask(page, { completed: false, role: "B" }));
  await expect(page.getByRole("dialog", { name: "Eligibility Review Required" })).toBeVisible();
  await attestEligibilityReview(page);
  await expect(page.locator(".bottom-drawer-toggle").first()).toHaveAttribute("aria-expanded", "false");

  await assertWorkflowHeaderCycle(page, "desktop reviewer workflow");
  await assertDrawerForcesCompact(page, "desktop reviewer workflow");
  await assertResponsiveTransitionPreservesWorkflowUi(page, "desktop reviewer workflow");
});
