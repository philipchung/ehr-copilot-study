import { describe, expect, it } from "vitest";

import { buildSelectedTaskState } from "./taskWorkspaceViewModelShared";

describe("buildSelectedTaskState", () => {
  it("carries matching live task state through preview selections", () => {
    const previewRow = {
      case_id: "CASE001",
      role: "B",
      task_id: "task-1",
    } as never;
    const liveRow = {
      case_id: "CASE001",
      role: "B",
      current: {
        task_id: "task-1",
      },
    } as never;

    const result = buildSelectedTaskState({
      filteredLiveRows: [liveRow],
      filteredPreviewRows: [previewRow],
      live: { items: [], page: 1, page_size: 50, total: 0 } as never,
      mode: "preview",
      previewRaterSummaries: [],
      search: {
        block_id: "block-1",
        focus_case_id: "CASE001",
        focus_role: "B",
        focus_task_id: "task-1",
        mode: "preview",
        view: "task",
      },
      view: "task",
    });

    expect(result.selectedPreviewRow).toBe(previewRow);
    expect(result.selectedLiveTask).toBe(liveRow);
    expect(result.selectedInspectorRole).toBe("B");
    expect(result.selectedFocus).toMatchObject({
      caseId: "CASE001",
      hasTaskFocus: true,
      role: "B",
      taskId: "task-1",
    });
  });

  it("keeps Anes-A as a valid live inspector role", () => {
    const liveRow = {
      case_id: "CASE002",
      role: "A",
      current: {
        task_id: "task-a",
      },
    } as never;

    const result = buildSelectedTaskState({
      filteredLiveRows: [liveRow],
      filteredPreviewRows: [],
      live: { items: [], page: 1, page_size: 50, total: 0 } as never,
      mode: "live",
      previewRaterSummaries: [],
      search: {
        focus_case_id: "CASE002",
        focus_role: "A",
        focus_task_id: "task-a",
        mode: "live",
        view: "task",
      },
      view: "task",
    });

    expect(result.selectedLiveTask).toBe(liveRow);
    expect(result.selectedInspectorRole).toBe("A");
    expect(result.selectedFocus).toMatchObject({
      caseId: "CASE002",
      hasTaskFocus: true,
      role: "A",
      taskId: "task-a",
    });
  });

  it("uses selected task detail focus when the focused live task is absent from filtered rows", () => {
    const result = buildSelectedTaskState({
      filteredLiveRows: [],
      filteredPreviewRows: [],
      live: { items: [], page: 1, page_size: 50, total: 0 } as never,
      mode: "live",
      previewRaterSummaries: [],
      search: {
        focus_case_id: "CASE003",
        focus_task_id: "task-b",
        mode: "live",
        view: "task",
      },
      selectedTaskDetail: {
        case: {
          case_id: "CASE003",
        },
        role: "B",
      } as never,
      view: "task",
    });

    expect(result.selectedLiveTask).toBeNull();
    expect(result.selectedInspectorRole).toBe("B");
    expect(result.selectedFocus).toMatchObject({
      caseId: "CASE003",
      hasTaskFocus: true,
      role: "B",
      taskId: "task-b",
    });
  });
});
