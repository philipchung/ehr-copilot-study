import { describe, expect, it } from "vitest";

import {
  formatBrowserCrash,
  isFatalBrowserConsoleMessage,
} from "../../e2e/crashDetection";

describe("E2E browser crash detection classifiers", () => {
  it("treats React hook-order errors as fatal browser crashes", () => {
    expect(
      isFatalBrowserConsoleMessage("Rendered more hooks than during the previous render."),
    ).toBe(true);
    expect(isFatalBrowserConsoleMessage("Rendered fewer hooks than expected.")).toBe(true);
  });

  it("treats error-boundary sentinel messages as fatal browser crashes", () => {
    expect(
      isFatalBrowserConsoleMessage("[e2e:error-boundary] Something went wrong! Rendered more hooks"),
    ).toBe(true);
  });

  it("does not fail expected recoverable resource console noise", () => {
    expect(
      isFatalBrowserConsoleMessage(
        "Failed to load resource: the server responded with a status of 409",
      ),
    ).toBe(false);
    expect(isFatalBrowserConsoleMessage("Task timer event queue flush failed.")).toBe(false);
  });

  it("formats browser crash details with label, source, URL, and stack", () => {
    expect(
      formatBrowserCrash("rater-a", {
        message: "Rendered more hooks than during the previous render.",
        source: "pageerror",
        stack: "stack line",
        url: "http://127.0.0.1:4174/",
      }),
    ).toContain("[rater-a] Browser runtime crash detected via pageerror.");
    expect(
      formatBrowserCrash("rater-a", {
        message: "Rendered more hooks than during the previous render.",
        source: "pageerror",
        stack: "stack line",
        url: "http://127.0.0.1:4174/",
      }),
    ).toContain("URL: http://127.0.0.1:4174/");
  });
});
