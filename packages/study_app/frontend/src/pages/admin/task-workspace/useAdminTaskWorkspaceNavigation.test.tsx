import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { useAdminTaskWorkspaceNavigation } from "./useAdminTaskWorkspaceNavigation";

describe("useAdminTaskWorkspaceNavigation", () => {
  it("keeps live focused case params when the case is absent from filtered live rows", () => {
    const navigateToWorkspace = vi.fn().mockResolvedValue(undefined);

    renderHook(() =>
      useAdminTaskWorkspaceNavigation({
        filteredPreviewRows: [],
        filteredLiveRows: [],
        liveCurrentPage: 1,
        mode: "live",
        navigateToWorkspace,
        search: {
          block_id: "block-1",
          focus_case_id: "CASE-404",
          mode: "live",
          view: "task",
        },
        selectionReady: true,
        selectedLiveTask: null,
        selectedPreviewRow: null,
        visibleLiveRows: [],
      }),
    );

    expect(navigateToWorkspace).not.toHaveBeenCalled();
  });

  it("clears stale focused preview case params after the selection finishes loading without a match", async () => {
    const navigateToWorkspace = vi.fn().mockResolvedValue(undefined);

    renderHook(() =>
      useAdminTaskWorkspaceNavigation({
        filteredPreviewRows: [],
        filteredLiveRows: [],
        liveCurrentPage: 1,
        mode: "preview",
        navigateToWorkspace,
        search: {
          block_id: "block-1",
          focus_case_id: "CASE-404",
          mode: "preview",
          view: "task",
        },
        selectionReady: true,
        selectedLiveTask: null,
        selectedPreviewRow: null,
        visibleLiveRows: [],
      }),
    );

    await waitFor(() => expect(navigateToWorkspace).toHaveBeenCalledTimes(1));

    const [updateSearch, replace] = navigateToWorkspace.mock.calls[0] ?? [];
    expect(replace).toBe(true);
    expect(
      updateSearch({
        block_id: "block-1",
        focus_case_id: "CASE-404",
        mode: "preview",
        view: "task",
      }),
    ).toMatchObject({
      focus_case_id: undefined,
      focus_task_id: undefined,
    });
  });

  it("does not clear focus params before the current selection is ready", () => {
    const navigateToWorkspace = vi.fn().mockResolvedValue(undefined);

    renderHook(() =>
      useAdminTaskWorkspaceNavigation({
        filteredPreviewRows: [],
        filteredLiveRows: [],
        liveCurrentPage: 1,
        mode: "live",
        navigateToWorkspace,
        search: {
          block_id: "block-1",
          focus_case_id: "CASE-404",
          mode: "live",
          view: "task",
        },
        selectionReady: false,
        selectedLiveTask: null,
        selectedPreviewRow: null,
        visibleLiveRows: [],
      }),
    );

    expect(navigateToWorkspace).not.toHaveBeenCalled();
  });

  it("backfills live task focus case and role from selected task detail", async () => {
    const navigateToWorkspace = vi.fn().mockResolvedValue(undefined);

    renderHook(() =>
      useAdminTaskWorkspaceNavigation({
        filteredPreviewRows: [],
        filteredLiveRows: [],
        liveCurrentPage: 1,
        mode: "live",
        navigateToWorkspace,
        search: {
          block_id: "block-1",
          focus_task_id: "TASK-B",
          mode: "live",
          view: "task",
        },
        selectionReady: true,
        selectedLiveTask: null,
        selectedPreviewRow: null,
        selectedTaskDetail: {
          case: { case_id: "CASE001" },
          role: "B",
        } as never,
        visibleLiveRows: [],
      }),
    );

    await waitFor(() => expect(navigateToWorkspace).toHaveBeenCalledTimes(1));

    const [updateSearch, replace] = navigateToWorkspace.mock.calls[0] ?? [];
    expect(replace).toBe(true);
    expect(
      updateSearch({
        block_id: "block-1",
        focus_task_id: "TASK-B",
        mode: "live",
        view: "task",
      }),
    ).toMatchObject({
      focus_case_id: "CASE001",
      focus_role: "B",
      focus_task_id: "TASK-B",
    });
  });
});
