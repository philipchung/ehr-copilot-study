import { renderHook, act } from "@testing-library/react";
import { afterEach } from "vitest";
import { describe, expect, it } from "vitest";

import { localBrowserStorage, sessionBrowserStorage } from "../../../../browserStorage";
import {
  clearAllWorkflowUiState,
  clearCaseWorkflowEntityUiState,
  clearTaskDetailEntityUiState,
  useCaseWorkflowUiState,
  useTaskDetailUiState,
} from "./workflowUiState";

afterEach(() => {
  clearAllWorkflowUiState();
});

describe("workflowUiState", () => {
  it("uses default state for task detail and case workflow slices", () => {
    const { result: taskResult } = renderHook(() => useTaskDetailUiState("TASK-1"));
    const { result: caseResult } = renderHook(() => useCaseWorkflowUiState("CASE-1"));

    expect(taskResult.current.helpOpen).toBe(false);
    expect(taskResult.current.adminDetailsDrawerOpen).toBe(false);
    expect(taskResult.current.workflowHeaderMode).toBe("expanded");
    expect(taskResult.current.planEntryDrawerExpanded).toBe(false);
    expect(taskResult.current.planReferenceDrawerExpanded).toBe(false);

    expect(caseResult.current.helpOpen).toBe(false);
    expect(caseResult.current.adminDetailsDrawerOpen).toBe(false);
    expect(caseResult.current.workflowHeaderMode).toBe("expanded");
    expect(caseResult.current.editablePlanDrawerExpanded).toBe(false);
    expect(caseResult.current.referencePlanDrawerExpanded).toBe(false);
  });

  it("persists task detail entity state across remounts for the same task", () => {
    const { result, unmount } = renderHook(() => useTaskDetailUiState("TASK-1"));

    act(() => {
      result.current.setPlanEntryDrawerExpanded(true);
      result.current.setPlanReferenceDrawerExpanded(true);
      result.current.setWorkflowHeaderMode("expanded-by-user");
    });

    unmount();

    const { result: rerendered } = renderHook(() => useTaskDetailUiState("TASK-1"));
    expect(rerendered.current.planEntryDrawerExpanded).toBe(true);
    expect(rerendered.current.planReferenceDrawerExpanded).toBe(true);
    expect(rerendered.current.workflowHeaderMode).toBe("expanded-by-user");
  });

  it("isolates entity state between different ids", () => {
    const { result: taskResultA } = renderHook(() => useTaskDetailUiState("TASK-1"));
    act(() => {
      taskResultA.current.setPlanEntryDrawerExpanded(true);
    });

    const { result: taskResultB } = renderHook(() => useTaskDetailUiState("TASK-2"));
    expect(taskResultB.current.planEntryDrawerExpanded).toBe(false);

    const { result: caseResultA } = renderHook(() => useCaseWorkflowUiState("CASE-1"));
    act(() => {
      caseResultA.current.setEditablePlanDrawerExpanded(true);
    });

    const { result: caseResultB } = renderHook(() => useCaseWorkflowUiState("CASE-2"));
    expect(caseResultB.current.editablePlanDrawerExpanded).toBe(false);
  });

  it("migrates global help and admin drawer state from legacy local storage keys", () => {
    localBrowserStorage.setJson("study-app:drawer:reviewer-task-help", true);
    localBrowserStorage.setJson("study-app:drawer:task-admin-details", true);
    localBrowserStorage.setJson("study-app:drawer:anes-a-help", true);
    localBrowserStorage.setJson("study-app:drawer:case-admin-details", true);

    const { result: taskResult } = renderHook(() => useTaskDetailUiState("TASK-1"));
    const { result: caseResult } = renderHook(() => useCaseWorkflowUiState("CASE-1"));

    expect(taskResult.current.helpOpen).toBe(true);
    expect(taskResult.current.adminDetailsDrawerOpen).toBe(true);
    expect(caseResult.current.helpOpen).toBe(true);
    expect(caseResult.current.adminDetailsDrawerOpen).toBe(true);
    expect(localBrowserStorage.getJson("study-app:drawer:reviewer-task-help")).toBeNull();
    expect(localBrowserStorage.getJson("study-app:drawer:task-admin-details")).toBeNull();
    expect(localBrowserStorage.getJson("study-app:drawer:anes-a-help")).toBeNull();
    expect(localBrowserStorage.getJson("study-app:drawer:case-admin-details")).toBeNull();
  });

  it("sanitizes malformed session state", () => {
    window.sessionStorage.setItem("study-app:workflow-ui:v1:task-detail:global", "{broken");
    window.sessionStorage.setItem("study-app:workflow-ui:v1:task-detail:TASK-1", "{broken");

    const { result } = renderHook(() => useTaskDetailUiState("TASK-1"));

    expect(result.current.helpOpen).toBe(false);
    expect(result.current.workflowHeaderMode).toBe("expanded");
    expect(result.current.planEntryDrawerExpanded).toBe(false);
  });

  it("clears entity state without affecting global state", () => {
    const { result } = renderHook(() => useCaseWorkflowUiState("CASE-1"));

    act(() => {
      result.current.setHelpOpen(true);
      result.current.setEditablePlanDrawerExpanded(true);
      result.current.clearEntityState();
    });

    expect(result.current.helpOpen).toBe(true);
    expect(result.current.editablePlanDrawerExpanded).toBe(false);
  });

  it("exports entity clear helpers", () => {
    sessionBrowserStorage.setJson("study-app:workflow-ui:v1:task-detail:TASK-1", {
      planEntryDrawerExpanded: true,
      planReferenceDrawerExpanded: true,
    });
    sessionBrowserStorage.setJson("study-app:workflow-ui:v1:case-workflow:CASE-1", {
      editablePlanDrawerExpanded: true,
      referencePlanDrawerExpanded: true,
    });

    clearTaskDetailEntityUiState("TASK-1");
    clearCaseWorkflowEntityUiState("CASE-1");

    expect(sessionBrowserStorage.getJson("study-app:workflow-ui:v1:task-detail:TASK-1")).toBeNull();
    expect(sessionBrowserStorage.getJson("study-app:workflow-ui:v1:case-workflow:CASE-1")).toBeNull();
  });

  it("clears legacy and session workflow ui state together", () => {
    sessionBrowserStorage.setJson("study-app:workflow-ui:v1:task-detail:global", {
      helpOpen: true,
    });
    sessionBrowserStorage.setJson("study-app:workflow-ui:v1:case-workflow:CASE-1", {
      editablePlanDrawerExpanded: true,
    });
    localBrowserStorage.setJson("study-app:drawer:reviewer-task-help", true);

    clearAllWorkflowUiState();

    expect(sessionBrowserStorage.getJson("study-app:workflow-ui:v1:task-detail:global")).toBeNull();
    expect(sessionBrowserStorage.getJson("study-app:workflow-ui:v1:case-workflow:CASE-1")).toBeNull();
    expect(localBrowserStorage.getJson("study-app:drawer:reviewer-task-help")).toBeNull();
  });
});
