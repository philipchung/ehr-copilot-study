import { afterEach, describe, expect, it } from "vitest";

import { localBrowserStorage } from "../../../browserStorage";
import {
  DEFAULT_PLAN_DRAWER_HEIGHT_RATIO,
  MAX_PLAN_DRAWER_HEIGHT_RATIO,
  MIN_PLAN_DRAWER_HEIGHT_RATIO,
  persistPlanDrawerHeightRatio,
  readPlanDrawerHeightRatio,
  readPlanDrawerShortcutMaximized,
  togglePlanDrawerHeightPreset,
} from "./workflowPersistence";

const TEST_STORAGE_KEY = "workflow-persistence-test";

describe("workflowPersistence", () => {
  afterEach(() => {
    localBrowserStorage.clear();
  });

  it("uses the minimum drawer height as the default when no preference is saved", () => {
    expect(readPlanDrawerHeightRatio(TEST_STORAGE_KEY)).toBe(DEFAULT_PLAN_DRAWER_HEIGHT_RATIO);
    expect(DEFAULT_PLAN_DRAWER_HEIGHT_RATIO).toBe(MIN_PLAN_DRAWER_HEIGHT_RATIO);
  });

  it("restores the prior non-max height after shortcut maximize", () => {
    persistPlanDrawerHeightRatio(TEST_STORAGE_KEY, 0.34);

    expect(togglePlanDrawerHeightPreset(TEST_STORAGE_KEY)).toBe(MAX_PLAN_DRAWER_HEIGHT_RATIO);
    expect(readPlanDrawerShortcutMaximized(TEST_STORAGE_KEY)).toBe(true);

    expect(togglePlanDrawerHeightPreset(TEST_STORAGE_KEY)).toBe(0.34);
    expect(readPlanDrawerShortcutMaximized(TEST_STORAGE_KEY)).toBe(false);
    expect(readPlanDrawerHeightRatio(TEST_STORAGE_KEY)).toBe(0.34);
  });

  it("falls back to the minimum height when leaving a manual max resize", () => {
    persistPlanDrawerHeightRatio(TEST_STORAGE_KEY, MAX_PLAN_DRAWER_HEIGHT_RATIO);

    expect(readPlanDrawerShortcutMaximized(TEST_STORAGE_KEY)).toBe(false);
    expect(togglePlanDrawerHeightPreset(TEST_STORAGE_KEY)).toBe(MIN_PLAN_DRAWER_HEIGHT_RATIO);
    expect(readPlanDrawerHeightRatio(TEST_STORAGE_KEY)).toBe(MIN_PLAN_DRAWER_HEIGHT_RATIO);
  });
});
