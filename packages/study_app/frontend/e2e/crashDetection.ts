import type { BrowserContext, ConsoleMessage, Page } from "@playwright/test";

const ERROR_BOUNDARY_SENTINEL = "[e2e:error-boundary]";
const installedContexts = new WeakSet<BrowserContext>();
const installedPages = new WeakSet<Page>();

type CrashDetectionOptions = {
  label: string;
};

export type BrowserCrashEvent = {
  location?: string;
  message: string;
  source: "console" | "error-boundary-ui" | "pageerror";
  stack?: string;
  url?: string;
};

export function isFatalBrowserConsoleMessage(text: string) {
  return (
    text.includes(ERROR_BOUNDARY_SENTINEL) ||
    text.includes("Rendered more hooks than during the previous render") ||
    text.includes("Rendered fewer hooks than expected") ||
    text.includes("Uncaught Error") ||
    text.includes("Uncaught TypeError") ||
    text.includes("Uncaught ReferenceError") ||
    text.includes("The above error occurred in")
  );
}

export function formatBrowserCrash(label: string, event: BrowserCrashEvent) {
  return [
    `[${label}] Browser runtime crash detected via ${event.source}.`,
    event.url ? `URL: ${event.url}` : null,
    event.location ? `Location: ${event.location}` : null,
    `Message: ${event.message}`,
    event.stack ? `Stack:\n${event.stack}` : null,
  ]
    .filter(Boolean)
    .join("\n");
}

function consoleLocation(message: ConsoleMessage) {
  const location = message.location();
  return [location.url, location.lineNumber, location.columnNumber]
    .filter((part) => part !== undefined && part !== "")
    .join(":");
}

function throwBrowserCrash(label: string, event: BrowserCrashEvent): never {
  throw new Error(formatBrowserCrash(label, event));
}

async function installBoundaryObserver(page: Page) {
  await page
    .evaluate((sentinel) => {
      let emitted = false;
      const emitIfBoundaryVisible = () => {
        if (emitted) {
          return;
        }
        const bodyText = document.body?.innerText ?? "";
        if (!bodyText.includes("Something went wrong!")) {
          return;
        }
        emitted = true;
        const snippet = bodyText.replace(/\s+/g, " ").trim().slice(0, 800);
        console.error(`${sentinel} ${snippet}`);
      };

      emitIfBoundaryVisible();
      const root = document.documentElement;
      if (!root) {
        return;
      }
      const observer = new MutationObserver(emitIfBoundaryVisible);
      observer.observe(root, {
        childList: true,
        subtree: true,
        characterData: true,
      });
    }, ERROR_BOUNDARY_SENTINEL)
    .catch(() => undefined);
}

export async function installCrashDetectionOnPage(
  page: Page,
  options: CrashDetectionOptions,
) {
  if (installedPages.has(page)) {
    return;
  }
  installedPages.add(page);

  page.on("pageerror", (error) => {
    throwBrowserCrash(options.label, {
      message: error.message,
      source: "pageerror",
      stack: error.stack,
      url: page.url(),
    });
  });

  page.on("console", (message) => {
    if (message.type() !== "error") {
      return;
    }
    const text = message.text();
    if (!isFatalBrowserConsoleMessage(text)) {
      return;
    }
    throwBrowserCrash(options.label, {
      location: consoleLocation(message),
      message: text,
      source: text.includes(ERROR_BOUNDARY_SENTINEL) ? "error-boundary-ui" : "console",
      url: page.url(),
    });
  });

  await installBoundaryObserver(page);
}

export async function installCrashDetectionOnContext(
  context: BrowserContext,
  options: CrashDetectionOptions,
) {
  if (!installedContexts.has(context)) {
    installedContexts.add(context);
    await context.addInitScript((sentinel) => {
      let emitted = false;
      const emitIfBoundaryVisible = () => {
        if (emitted) {
          return;
        }
        const bodyText = document.body?.innerText ?? "";
        if (!bodyText.includes("Something went wrong!")) {
          return;
        }
        emitted = true;
        const snippet = bodyText.replace(/\s+/g, " ").trim().slice(0, 800);
        console.error(`${sentinel} ${snippet}`);
      };

      if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", emitIfBoundaryVisible, { once: true });
      } else {
        emitIfBoundaryVisible();
      }
      const root = document.documentElement;
      if (!root) {
        return;
      }
      const observer = new MutationObserver(emitIfBoundaryVisible);
      observer.observe(root, {
        childList: true,
        subtree: true,
        characterData: true,
      });
    }, ERROR_BOUNDARY_SENTINEL);
    context.on("page", (page) => {
      void installCrashDetectionOnPage(page, options);
    });
  }

  await Promise.all(
    context.pages().map((page) => installCrashDetectionOnPage(page, options)),
  );
}
