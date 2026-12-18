import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { useTaskWorkspaceUiState } from "./useTaskWorkspaceUiState";

describe("useTaskWorkspaceUiState", () => {
  it("prunes selected live row UUIDs when the visible page changes", () => {
    const { result, rerender } = renderHook(
      ({ currentPageRowIds }: { currentPageRowIds: string[] }) =>
        useTaskWorkspaceUiState({
          currentPageRowIds,
        }),
      {
        initialProps: {
          currentPageRowIds: ["task-uuid-1", "task-uuid-2", "task-uuid-3"],
        },
      },
    );

    act(() => {
      result.current.setSelectedRowIds(new Set(["task-uuid-1", "task-uuid-2"]));
    });

    rerender({
      currentPageRowIds: ["task-uuid-2", "task-uuid-3"],
    });

    expect(result.current.selectedRowIdList).toEqual(["task-uuid-2"]);

    const selectedRowIds = result.current.selectedRowIds;
    rerender({
      currentPageRowIds: ["task-uuid-2", "task-uuid-3"],
    });
    expect(result.current.selectedRowIds).toBe(selectedRowIds);
  });
});
