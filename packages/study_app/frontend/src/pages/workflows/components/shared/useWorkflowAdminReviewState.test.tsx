import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { useWorkflowAdminReviewState } from "./useWorkflowAdminReviewState";

describe("useWorkflowAdminReviewState", () => {
  it("resets correction state when the workflow scope changes", () => {
    const setAdminDetailsDrawerOpen = vi.fn();
    const { result, rerender } = renderHook(
      (props: { initialCorrectionPlan: string; resetKey: string }) =>
        useWorkflowAdminReviewState({
          isAdminDetailsDrawerOpen: false,
          setAdminDetailsDrawerOpen,
          initialCorrectionPlan: props.initialCorrectionPlan,
          resetKey: props.resetKey,
        }),
      {
        initialProps: {
          initialCorrectionPlan: "Initial plan",
          resetKey: "TASK-1",
        },
      },
    );

    act(() => {
      result.current.setCorrectionReason("Custom correction reason");
      result.current.setCorrectionPlan("Modified correction plan");
    });

    expect(result.current.correctionReason).toBe("Custom correction reason");
    expect(result.current.correctionPlan).toBe("Modified correction plan");

    rerender({
      initialCorrectionPlan: "Refreshed same-task plan",
      resetKey: "TASK-1",
    });

    expect(result.current.correctionReason).toBe("Custom correction reason");
    expect(result.current.correctionPlan).toBe("Refreshed same-task plan");

    rerender({
      initialCorrectionPlan: "Next plan",
      resetKey: "TASK-2",
    });

    expect(result.current.correctionReason).toBe("Admin correction");
    expect(result.current.correctionPlan).toBe("Next plan");
  });

  it("submits the current correction payload", async () => {
    const setAdminDetailsDrawerOpen = vi.fn();
    const submitter = vi.fn(async () => undefined);
    const { result } = renderHook(() =>
      useWorkflowAdminReviewState({
        isAdminDetailsDrawerOpen: false,
        setAdminDetailsDrawerOpen,
        initialCorrectionPlan: "Initial plan",
        resetKey: "TASK-1",
      }),
    );

    act(() => {
      result.current.setCorrectionReason("Corrected after review");
      result.current.setCorrectionPlan("Updated final plan");
    });

    await act(async () => {
      await result.current.submitCorrection(submitter);
    });

    expect(submitter).toHaveBeenCalledWith({
      reason: "Corrected after review",
      planText: "Updated final plan",
    });
  });

  it("toggles the admin details drawer", () => {
    const setAdminDetailsDrawerOpen = vi.fn();
    const { result } = renderHook(() =>
      useWorkflowAdminReviewState({
        isAdminDetailsDrawerOpen: false,
        setAdminDetailsDrawerOpen,
        initialCorrectionPlan: "Initial plan",
        resetKey: "TASK-1",
      }),
    );

    act(() => {
      result.current.toggleAdminDetailsDrawer();
    });

    expect(setAdminDetailsDrawerOpen).toHaveBeenCalledWith(expect.any(Function));
    const updater = setAdminDetailsDrawerOpen.mock.calls[0]?.[0] as
      | ((current: boolean) => boolean)
      | undefined;
    expect(updater?.(false)).toBe(true);
    expect(updater?.(true)).toBe(false);
  });
});
