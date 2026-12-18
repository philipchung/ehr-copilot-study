import { describe, expect, it } from "vitest";

import { queryHasHardError } from "./taskWorkspaceQueryState";

describe("queryHasHardError", () => {
  it("treats errors with cached data as refresh failures instead of hard failures", () => {
    expect(queryHasHardError({ data: { items: [] }, isError: true })).toBe(false);
  });

  it("treats errors without cached data as hard failures", () => {
    expect(queryHasHardError({ data: undefined, isError: true })).toBe(true);
  });
});
