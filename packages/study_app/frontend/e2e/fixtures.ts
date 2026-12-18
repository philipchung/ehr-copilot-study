import {
  expect,
  test as base,
  type Browser,
  type BrowserContext,
  type Locator,
  type Page,
  type Request,
  type Response,
  type Route,
} from "@playwright/test";

import { installCrashDetectionOnContext, installCrashDetectionOnPage } from "./crashDetection";

export const test = base.extend({
  context: async ({ context }, run, testInfo) => {
    await context.setOffline(false);
    await installCrashDetectionOnContext(context, {
      label: `fixture:${testInfo.title}`,
    });
    try {
      await run(context);
    } finally {
      await context.setOffline(false).catch(() => undefined);
    }
  },
  page: async ({ page }, run, testInfo) => {
    await installCrashDetectionOnPage(page, {
      label: `fixture:${testInfo.title}`,
    });
    await run(page);
  },
});

export { expect };
export type { Browser, BrowserContext, Locator, Page, Request, Response, Route };
