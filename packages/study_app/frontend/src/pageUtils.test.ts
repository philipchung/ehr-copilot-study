import { afterEach, describe, expect, it, vi } from "vitest";

import {
  buildTimeReferenceDetails,
  formatBrowserLocalDateTimeInputValue,
  formatCompactDateLabel,
  formatDateLabel,
  formatDateTimeLabel,
  parseBrowserLocalDateTimeInputValue,
  setAdminDateTimeDisplayContext,
  syncStatusLabel,
} from "./pageUtils";

function mockBrowserTimeZone(timeZone: string) {
  return vi
    .spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions")
    .mockReturnValue({
      calendar: "gregory",
      locale: "en-US",
      numberingSystem: "latn",
      timeZone,
    } as Intl.ResolvedDateTimeFormatOptions);
}

function expectShortZoneLabel(value: string, options: { primary: string; fallbackOffset: string }) {
  expect(value).toMatch(new RegExp(`(${options.primary}|${options.fallbackOffset})`));
}

describe("pageUtils timezone helpers", () => {
  afterEach(() => {
    setAdminDateTimeDisplayContext({ enabled: false, timeZone: null });
    vi.restoreAllMocks();
  });

  it("formats browser-local datetimes with a short timezone label", () => {
    mockBrowserTimeZone("America/New_York");

    const label = formatDateTimeLabel("2030-07-15T18:30:00Z");

    expect(label).toContain("7/15/2030");
    expectShortZoneLabel(label, { primary: "EDT", fallbackOffset: "GMT-4" });
  });

  it("keeps compact date formatting stable across DST boundaries", () => {
    expect(
      formatCompactDateLabel("2030-03-10T09:30:00Z", {
        timeZone: "America/Los_Angeles",
      }),
    ).toBe("3/10");
  });

  it("formats date-only compact labels as civil dates without UTC midnight conversion", () => {
    expect(
      formatCompactDateLabel("2030-03-10", {
        timeZone: "America/Los_Angeles",
      }),
    ).toBe("3/10");
  });

  it("formats full date-only labels without admin timezone conversion", () => {
    setAdminDateTimeDisplayContext({
      enabled: true,
      timeZone: "Pacific/Kiritimati",
    });

    expect(formatDateLabel("2030-03-10")).toBe("3/10/2030");
  });

  it("builds local, utc, and study-time references from one UTC timestamp", () => {
    mockBrowserTimeZone("America/New_York");

    const details = buildTimeReferenceDetails("2030-07-15T18:30:00Z", {
      displayTimeZone: "America/New_York",
      studyTimeZone: "America/Los_Angeles",
    });

    expect(details.display).toBe(details.local);
    expect(details.utc).toContain("UTC");
    expectShortZoneLabel(details.local, { primary: "EDT", fallbackOffset: "GMT-4" });
    expectShortZoneLabel(details.study ?? "", { primary: "PDT", fallbackOffset: "GMT-7" });
    expect(details.displayMatchesStudy).toBe(false);
  });

  it("uses the admin display override for implicit admin-route formatting", () => {
    mockBrowserTimeZone("America/New_York");
    setAdminDateTimeDisplayContext({
      enabled: true,
      timeZone: "America/Los_Angeles",
    });

    const label = formatDateTimeLabel("2030-07-15T18:30:00Z");

    expectShortZoneLabel(label, { primary: "PDT", fallbackOffset: "GMT-7" });
  });

  it("round-trips browser-local datetime-local values through UTC", () => {
    const input = "2030-06-15T08:45";

    const isoValue = parseBrowserLocalDateTimeInputValue(input);

    expect(isoValue).not.toBeNull();
    expect(formatBrowserLocalDateTimeInputValue(isoValue)).toBe(input);
  });
});

describe("syncStatusLabel", () => {
  it("uses compact header copy for locally saved and server-synced states", () => {
    expect(
      syncStatusLabel({
        hasPendingSync: true,
        isSyncing: false,
        hasConflict: false,
        isOnline: true,
      }),
    ).toBe("Saved Locally");

    expect(
      syncStatusLabel({
        hasPendingSync: false,
        isSyncing: false,
        hasConflict: false,
        isOnline: true,
      }),
    ).toBe("Server Synced");
  });

  it.each([
    ["pending", "Saved Locally"],
    ["failed", "Local sync failed"],
    ["blocked", "Local sync blocked"],
    ["scan_failed", "Local sync check failed"],
  ] as const)("accounts for durable %s sync state", (durableSyncStatus, expectedLabel) => {
    expect(
      syncStatusLabel({
        durableSyncStatus,
        hasPendingSync: false,
        isSyncing: false,
        hasConflict: false,
        isOnline: true,
      }),
    ).toBe(expectedLabel);
  });

  it.each([
    ["failed", "server_unreachable", "Server unavailable; saved locally"],
    ["blocked", "server_unreachable", "Server unavailable; saved locally"],
    ["failed", "sync_slow", "Sync delayed; saved locally"],
    ["blocked", "sync_slow", "Sync delayed; saved locally"],
  ] as const)(
    "uses clearer copy for durable %s sync with %s hint",
    (durableSyncStatus, localSyncStatusHint, expectedLabel) => {
      expect(
        syncStatusLabel({
          durableSyncStatus,
          localSyncStatusHint,
          hasPendingSync: false,
          isSyncing: false,
          hasConflict: false,
          isOnline: true,
        }),
      ).toBe(expectedLabel);
    },
  );
});
