import { expect, test, type Page } from "./fixtures";

import {
  ensureDashboard,
  fillCaseIdentity,
  fillNewCaseDates,
  login,
  resetE2EDatabase,
} from "./testUtils";

test.describe.configure({ mode: "serial" });
test.use({ viewport: { width: 390, height: 844 } });

test.beforeEach(() => {
  resetE2EDatabase();
});

type ScrollMetrics = {
  documentClientHeight: number;
  documentScrollHeight: number;
  shellClientHeight: number | null;
  shellOverflowY: string | null;
  windowInnerHeight: number;
  windowScrollY: number;
};

type DesktopBoundedScrollMetrics = {
  bodyClientHeight: number;
  bodyOverflowY: string;
  bodyScrollHeight: number;
  bodyScrollTop: number;
  bottomProbeInsideBoundedLayout: boolean;
  contentBottom: number;
  contentClientHeight: number;
  contentOverflowY: string;
  contentScrollHeight: number;
  contentScrollTop: number;
  shellBottom: number;
  shellClientHeight: number;
  shellOverflowY: string;
  shellScrollHeight: number;
  windowScrollY: number;
};

type DesktopNormalScrollMetrics = {
  contentClientHeight: number;
  contentOverflowY: string;
  contentScrollHeight: number;
  contentScrollTop: number;
  hasBoundedBody: boolean;
  hasBoundedShell: boolean;
};

async function readScrollMetrics(page: Page): Promise<ScrollMetrics> {
  return page.evaluate(() => {
    const root = document.documentElement;
    const shell = document.querySelector<HTMLElement>(".app-shell-mobile");
    return {
      documentClientHeight: root.clientHeight,
      documentScrollHeight: root.scrollHeight,
      shellClientHeight: shell?.clientHeight ?? null,
      shellOverflowY: shell ? getComputedStyle(shell).overflowY : null,
      windowInnerHeight: window.innerHeight,
      windowScrollY: window.scrollY,
    };
  });
}

async function readDesktopBoundedScrollMetrics(page: Page): Promise<DesktopBoundedScrollMetrics> {
  return page.evaluate(() => {
    const content = document.querySelector<HTMLElement>(".content-scroll-region");
    const shell = document.querySelector<HTMLElement>(".page-layout-shell");
    const body = document.querySelector<HTMLElement>(".page-layout-body");
    if (!content || !shell || !body) {
      throw new Error("Expected a bounded PageLayout inside the app content scroll region.");
    }

    const contentStyle = getComputedStyle(content);
    const shellStyle = getComputedStyle(shell);
    const bodyStyle = getComputedStyle(body);
    const contentRect = content.getBoundingClientRect();
    const shellRect = shell.getBoundingClientRect();
    const probeX = Math.max(0, Math.min(window.innerWidth - 1, contentRect.left + contentRect.width / 2));
    const probeY = Math.max(0, Math.min(window.innerHeight - 1, contentRect.bottom - 8));
    const elementAtProbe = document.elementFromPoint(probeX, probeY);

    return {
      bodyClientHeight: body.clientHeight,
      bodyOverflowY: bodyStyle.overflowY,
      bodyScrollHeight: body.scrollHeight,
      bodyScrollTop: body.scrollTop,
      bottomProbeInsideBoundedLayout: Boolean(elementAtProbe?.closest(".page-layout-shell")),
      contentBottom: contentRect.bottom,
      contentClientHeight: content.clientHeight,
      contentOverflowY: contentStyle.overflowY,
      contentScrollHeight: content.scrollHeight,
      contentScrollTop: content.scrollTop,
      shellBottom: shellRect.bottom,
      shellClientHeight: shell.clientHeight,
      shellOverflowY: shellStyle.overflowY,
      shellScrollHeight: shell.scrollHeight,
      windowScrollY: window.scrollY,
    };
  });
}

async function readDesktopNormalScrollMetrics(page: Page): Promise<DesktopNormalScrollMetrics> {
  return page.evaluate(() => {
    const content = document.querySelector<HTMLElement>(".content-scroll-region");
    if (!content) {
      throw new Error("Expected the app content scroll region.");
    }
    const contentStyle = getComputedStyle(content);
    return {
      contentClientHeight: content.clientHeight,
      contentOverflowY: contentStyle.overflowY,
      contentScrollHeight: content.scrollHeight,
      contentScrollTop: content.scrollTop,
      hasBoundedBody: Boolean(document.querySelector(".page-layout-body")),
      hasBoundedShell: Boolean(document.querySelector(".page-layout-shell")),
    };
  });
}

async function assertMobileWindowScroll(
  page: Page,
  label: string,
  options?: { requireVisibleShellOverflow?: boolean },
) {
  await page.waitForFunction(() => document.readyState === "complete");
  await page.evaluate(() => window.scrollTo({ top: 0, left: 0, behavior: "auto" }));

  const before = await readScrollMetrics(page);
  if (options?.requireVisibleShellOverflow ?? true) {
    expect(before.shellOverflowY, `${label}: mobile shell should not clip overflow`).toBe("visible");
  }
  expect(
    before.documentScrollHeight,
    `${label}: document should exceed the mobile viewport`,
  ).toBeGreaterThan(before.documentClientHeight);
  expect(
    before.shellClientHeight,
    `${label}: mobile shell should grow beyond the viewport on tall pages`,
  ).not.toBeNull();
  expect(
    before.shellClientHeight ?? 0,
    `${label}: mobile shell should not stay pinned to 100vh`,
  ).toBeGreaterThan(before.windowInnerHeight);

  await page.mouse.move(195, 200);
  await page.mouse.wheel(0, 960);
  const windowScrollAfterWheel = await page.evaluate(() => window.scrollY);
  if (windowScrollAfterWheel === 0) {
    await page.evaluate(() => {
      if (document.activeElement instanceof HTMLElement) {
        document.activeElement.blur();
      }
    });
    await page.keyboard.press("PageDown");
  }

  await expect
    .poll(
      async () => {
        const after = await readScrollMetrics(page);
        return after.windowScrollY;
      },
      {
        message: `${label}: wheel scrolling should move the window scroll position`,
      },
    )
    .toBeGreaterThan(0);
}

async function assertDesktopBoundedInnerScroll(page: Page, label: string) {
  await page.waitForFunction(() => document.readyState === "complete");
  await expect(page.locator(".page-layout-shell"), `${label}: bounded shell should render`).toBeVisible();
  await expect(page.locator(".page-layout-body"), `${label}: bounded body should render`).toBeVisible();
  await page.evaluate(() => {
    window.scrollTo({ top: 0, left: 0, behavior: "auto" });
    const content = document.querySelector<HTMLElement>(".content-scroll-region");
    const body = document.querySelector<HTMLElement>(".page-layout-body");
    if (content) {
      content.scrollTop = 0;
    }
    if (body) {
      body.scrollTop = 0;
    }
  });

  const before = await readDesktopBoundedScrollMetrics(page);
  expect(before.contentOverflowY, `${label}: outer content region should clip bounded pages`).toBe("hidden");
  expect(before.shellOverflowY, `${label}: bounded shell should clip its outer surface`).toBe("hidden");
  expect(before.bodyOverflowY, `${label}: bounded body should own vertical scrolling`).toMatch(/auto|scroll/);
  expect(
    before.contentScrollHeight,
    `${label}: bounded page should not make the outer content region scrollable`,
  ).toBeLessThanOrEqual(before.contentClientHeight + 1);
  expect(before.bodyScrollHeight, `${label}: bounded body should have scrollable task content`).toBeGreaterThan(
    before.bodyClientHeight + 1,
  );
  expect(before.shellBottom, `${label}: bounded shell should cover the content region bottom`).toBeGreaterThanOrEqual(
    before.contentBottom - 1,
  );
  expect(before.bottomProbeInsideBoundedLayout, `${label}: bottom viewport probe should still hit bounded layout`).toBe(
    true,
  );

  const bodyBox = await page.locator(".page-layout-body").boundingBox();
  if (!bodyBox) {
    throw new Error(`${label}: unable to read bounded body box.`);
  }
  await page.mouse.move(bodyBox.x + bodyBox.width / 2, bodyBox.y + Math.min(bodyBox.height / 2, bodyBox.height - 8));
  await page.mouse.wheel(0, 1000);

  await expect
    .poll(
      async () => {
        const after = await readDesktopBoundedScrollMetrics(page);
        return after.bodyScrollTop;
      },
      { message: `${label}: wheel input should scroll the bounded body` },
    )
    .toBeGreaterThan(0);

  const after = await readDesktopBoundedScrollMetrics(page);
  expect(after.contentScrollTop, `${label}: outer content region should not scroll`).toBe(0);
  expect(after.windowScrollY, `${label}: window should not scroll behind the bounded shell`).toBe(0);
  expect(after.bottomProbeInsideBoundedLayout, `${label}: scrolling should not expose blank app background`).toBe(true);
}

async function assertDesktopNormalOuterScroll(page: Page, label: string) {
  await page.waitForFunction(() => document.readyState === "complete");
  await expect(page.locator(".content-scroll-region"), `${label}: content scroll region should render`).toBeVisible();
  await page.evaluate(() => {
    window.scrollTo({ top: 0, left: 0, behavior: "auto" });
    const content = document.querySelector<HTMLElement>(".content-scroll-region");
    if (content) {
      content.scrollTop = 0;
    }
  });

  const before = await readDesktopNormalScrollMetrics(page);
  expect(before.hasBoundedShell, `${label}: normal pages should not opt into bounded shell`).toBe(false);
  expect(before.hasBoundedBody, `${label}: normal pages should not render a bounded body`).toBe(false);
  expect(before.contentOverflowY, `${label}: normal pages should keep the outer content scroller`).toMatch(/auto|scroll/);
  expect(before.contentScrollHeight, `${label}: normal page fixture should have scrollable content`).toBeGreaterThan(
    before.contentClientHeight + 1,
  );

  const contentBox = await page.locator(".content-scroll-region").boundingBox();
  if (!contentBox) {
    throw new Error(`${label}: unable to read content scroll region box.`);
  }
  await page.mouse.move(
    contentBox.x + contentBox.width / 2,
    contentBox.y + Math.min(contentBox.height / 2, contentBox.height - 8),
  );
  await page.mouse.wheel(0, 1000);

  await expect
    .poll(
      async () => {
        const after = await readDesktopNormalScrollMetrics(page);
        return after.contentScrollTop;
      },
      { message: `${label}: wheel input should scroll the normal page outer region` },
    )
    .toBeGreaterThan(0);
}

test("admin routes use window scrolling in the mobile shell", async ({ page }) => {
  await login(page, "admin", "admin-pass");

  await test.step("admin dashboard scrolls", async () => {
    await page.goto("/admin");
    await expect(page.getByRole("heading", { name: "Admin Dashboard", exact: true })).toBeVisible();
    await assertMobileWindowScroll(page, "admin dashboard");
  });

  await test.step("admin users scrolls", async () => {
    await page.goto("/admin/users");
    await expect(page.getByRole("heading", { name: "Users", exact: true })).toBeVisible();
    await expect(page.getByTestId("users-toolbar-add-button")).toBeVisible();
    await assertMobileWindowScroll(page, "admin users");
  });

  await test.step("admin operations scrolls", async () => {
    await page.goto("/admin/exports");
    await expect(page.getByRole("heading", { name: "Operations", exact: true })).toBeVisible();
    await expect(page.locator(".admin-operations-table")).toBeVisible();
    await page.locator(".admin-operations-table tbody tr").first().click();
    await expect(page.locator(".admin-case-inspector-panel")).toBeVisible();
    await assertMobileWindowScroll(page, "admin operations");
  });

  await test.step("admin cases explorer scrolls", async () => {
    await page.goto("/admin/cases?view=cases");
    await expect(page.getByRole("heading", { name: "Cases", exact: true })).toBeVisible();
    await expect(page.locator(".admin-case-table")).toBeVisible();
    await assertMobileWindowScroll(page, "admin cases explorer");
  });

  await test.step("admin task workspace scrolls", async () => {
    await page.goto("/admin/cases?view=task&mode=live");
    await expect(page.getByRole("heading", { name: "Cases", exact: true })).toBeVisible();
    await expect(page.getByRole("combobox", { name: "Workspace view" })).toBeVisible();
    await expect(page.getByRole("table", { name: "Live task detail table" })).toBeVisible();
    await assertMobileWindowScroll(page, "admin task workspace");
  });
});

async function createMobileAnesAWorkflow(page: Page) {
  await ensureDashboard(page);
  await page.getByTestId("create-case-link").click();
  await page.getByTestId("create-case-service-select").selectOption("OR");
  await fillCaseIdentity(page, "MOBILE9001");
  await fillNewCaseDates(page);
  await page
    .getByRole("radio", { name: "Cardiothoracic & Vascular Surgery", exact: true })
    .check();
  await page.getByTestId("create-case-procedure-name").fill("Mobile scroll Anes-A workflow");
  await page.getByTestId("create-case-submit").click();
}

test("rater routes use window scrolling in the mobile shell", async ({ page }) => {
  await login(page, "rater-a", "rater-a-pass");

  await test.step("task dashboard scrolls", async () => {
    await ensureDashboard(page);
    await assertMobileWindowScroll(page, "task dashboard");
  });

  await test.step("new case scrolls", async () => {
    await page.goto("/cases/new");
    await expect(page.getByRole("heading", { name: "Create Case", exact: true })).toBeVisible();
    await assertMobileWindowScroll(page, "new case");
  });

  await test.step("anes-a workflow scrolls", async () => {
    await createMobileAnesAWorkflow(page);
    await expect(page.getByRole("heading", { name: "Manual Chart Review", exact: true })).toBeVisible();
    await assertMobileWindowScroll(page, "anes-a workflow");
    await page.evaluate(() => window.scrollTo({ top: 0, left: 0, behavior: "auto" }));
    await expect(page.getByRole("heading", { name: "Manual Chart Review", exact: true })).toBeVisible();
  });
});

test.describe("desktop bounded scroll policy", () => {
  test.use({ viewport: { width: 900, height: 640 } });

  test("bounded workflow pages use inner scroll while normal pages keep outer scrolling", async ({ page }) => {
    await login(page, "rater-a", "rater-a-pass");

    await test.step("task dashboard remains an outer-scrolling normal page", async () => {
      await ensureDashboard(page);
      await assertDesktopNormalOuterScroll(page, "task dashboard");
    });

    await test.step("new case remains an outer-scrolling normal page", async () => {
      await page.goto("/cases/new");
      await expect(page.getByRole("heading", { name: "Create Case", exact: true })).toBeVisible();
      await assertDesktopNormalOuterScroll(page, "new case");
    });

    await test.step("workflow page bounds outer scroll and keeps the body scrollable", async () => {
      await createMobileAnesAWorkflow(page);
      await expect(page.getByRole("heading", { name: "Manual Chart Review", exact: true })).toBeVisible();
      await assertDesktopBoundedInnerScroll(page, "anes-a workflow");
    });
  });
});
