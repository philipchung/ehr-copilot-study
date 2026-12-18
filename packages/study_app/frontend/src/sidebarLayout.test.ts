import { afterEach, describe, expect, it } from "vitest";

import {
  clearSidebarDisplayMode,
  clearSidebarWidth,
  getCompactModeTriggerWidth,
  getCompactRailWidth,
  loadSidebarDisplayMode,
  loadSidebarWidth,
  saveSidebarDisplayMode,
  saveSidebarWidth,
  shouldCollapseSidebarForWidth,
  shouldExpandSidebarForWidth,
  shouldUseCompactRail,
} from "./sidebarLayout";

describe("sidebarLayout", () => {
  afterEach(() => {
    clearSidebarWidth();
    clearSidebarDisplayMode();
  });

  it("persists sidebar display mode in session storage", () => {
    expect(loadSidebarDisplayMode()).toBe("full");
    saveSidebarDisplayMode("compact");
    expect(loadSidebarDisplayMode()).toBe("compact");
    clearSidebarDisplayMode();
    expect(loadSidebarDisplayMode()).toBe("full");
  });

  it("persists full sidebar width separately from display mode", () => {
    saveSidebarWidth(320);
    saveSidebarDisplayMode("compact");

    expect(loadSidebarWidth()).toBe(320);
    expect(loadSidebarDisplayMode()).toBe("compact");
  });

  it("uses the compact trigger threshold consistently", () => {
    const threshold = getCompactModeTriggerWidth();
    expect(shouldCollapseSidebarForWidth(threshold - 1)).toBe(true);
    expect(shouldCollapseSidebarForWidth(threshold)).toBe(false);
    expect(shouldExpandSidebarForWidth(threshold)).toBe(true);
    expect(shouldExpandSidebarForWidth(threshold - 1)).toBe(false);
  });

  it("uses a fixed compact rail width", () => {
    expect(getCompactRailWidth()).toBe(72);
  });

  it("only enables the compact rail above the mobile breakpoint", () => {
    expect(shouldUseCompactRail(600)).toBe(false);
    expect(shouldUseCompactRail(601)).toBe(true);
  });
});
