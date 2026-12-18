import { renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useUnsavedChangesGuard } from "./useUnsavedChangesGuard";

let blockerOptions:
  | {
      shouldBlockFn: (args: {
        current: { pathname: string; search: Record<string, unknown> };
        next: { pathname: string; search: Record<string, unknown> };
      }) => boolean;
    }
  | undefined;

vi.mock("@tanstack/react-router", () => ({
  useBlocker: (options: typeof blockerOptions) => {
    blockerOptions = options;
    return { status: "idle" };
  },
}));

describe("useUnsavedChangesGuard", () => {
  afterEach(() => {
    blockerOptions = undefined;
    vi.clearAllMocks();
  });

  it("does not block when search params only differ by object key order", () => {
    renderHook(() =>
      useUnsavedChangesGuard({
        enabled: true,
        hasPendingSync: true,
        hasConflict: false,
      }),
    );

    expect(
      blockerOptions?.shouldBlockFn({
        current: {
          pathname: "/cases/CASE-1",
          search: {
            mode: "preview",
            block_id: "block-1",
          },
        },
        next: {
          pathname: "/cases/CASE-1",
          search: {
            block_id: "block-1",
            mode: "preview",
          },
        },
      }),
    ).toBe(false);
  });
});
