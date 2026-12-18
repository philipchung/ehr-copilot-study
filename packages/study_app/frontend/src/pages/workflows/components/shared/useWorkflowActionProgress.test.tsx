import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { useWorkflowActionProgress } from "./useWorkflowActionProgress";

describe("useWorkflowActionProgress", () => {
  it("begins and updates a workflow action checklist", () => {
    const { result } = renderHook(() =>
      useWorkflowActionProgress({
        now: () => new Date("2026-05-18T12:00:00.000Z"),
      }),
    );

    act(() => {
      result.current.begin({
        title: "Submit case",
        message: "Preparing submission.",
        steps: [
          { id: "sync", label: "Sync local work", status: "running" },
          { id: "submit", label: "Submit workflow" },
        ],
      });
    });

    expect(result.current.progress.status).toBe("running");
    expect(result.current.progress.title).toBe("Submit case");
    expect(result.current.progress.steps).toEqual([
      {
        id: "sync",
        label: "Sync local work",
        status: "running",
        description: undefined,
        detail: undefined,
      },
      {
        id: "submit",
        label: "Submit workflow",
        status: "pending",
        description: undefined,
        detail: undefined,
      },
    ]);
    expect(result.current.progress.events).toHaveLength(1);
    expect(result.current.progress.events[0]).toMatchObject({
      createdAt: "2026-05-18T12:00:00.000Z",
      label: "Submit case",
      status: "running",
    });

    act(() => {
      result.current.update({
        message: "Submitting workflow.",
        stepId: "sync",
        stepStatus: "completed",
        event: {
          label: "Local work synced",
          status: "running",
          stepId: "sync",
        },
      });
      result.current.update({
        stepId: "submit",
        stepStatus: "running",
      });
    });

    expect(result.current.progress.message).toBe("Submitting workflow.");
    expect(result.current.progress.steps.map((step) => step.status)).toEqual([
      "completed",
      "running",
    ]);
    expect(result.current.progress.events).toHaveLength(2);
  });

  it("completes open steps and can reset", () => {
    const { result } = renderHook(() => useWorkflowActionProgress({ title: "Action" }));

    act(() => {
      result.current.begin({
        title: "Save draft",
        steps: [
          { id: "validate", label: "Validate", status: "completed" },
          { id: "save", label: "Save", status: "running" },
          { id: "refresh", label: "Refresh" },
        ],
      });
      result.current.complete({ message: "Draft saved." });
    });

    expect(result.current.progress.status).toBe("completed");
    expect(result.current.progress.message).toBe("Draft saved.");
    expect(result.current.progress.steps.map((step) => step.status)).toEqual([
      "completed",
      "completed",
      "completed",
    ]);

    act(() => {
      result.current.reset();
    });

    expect(result.current.progress).toMatchObject({
      active: false,
      status: "idle",
      title: "Action",
      steps: [],
      events: [],
    });
  });

  it("marks the failed step and records an error event", () => {
    const { result } = renderHook(() => useWorkflowActionProgress());

    act(() => {
      result.current.begin({
        title: "Complete workflow",
        steps: [
          { id: "sync", label: "Sync" },
          { id: "complete", label: "Complete", status: "running" },
        ],
      });
      result.current.fail({
        message: "Completion request failed.",
        stepId: "complete",
      });
    });

    expect(result.current.progress.status).toBe("failed");
    expect(result.current.progress.error).toBe("Completion request failed.");
    expect(result.current.progress.steps[1]).toMatchObject({
      id: "complete",
      status: "failed",
      detail: "Completion request failed.",
    });
    expect(result.current.progress.events.at(-1)).toMatchObject({
      label: "Action failed",
      message: "Completion request failed.",
      status: "failed",
      stepId: "complete",
    });
  });
});
