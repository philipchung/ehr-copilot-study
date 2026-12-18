import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { useWorkflowViewNavigation } from "../useWorkflowViewNavigation";

describe("useWorkflowViewNavigation", () => {
  it("normalizes invalid requested views back to the active step", async () => {
    const navigateToView = vi.fn(async () => undefined);

    renderHook(() =>
      useWorkflowViewNavigation({
        activeView: "plan",
        requestedView: "unknown" as "plan",
        serverWorkflowStep: "plan",
        workflowSteps: [
          {
            key: "plan",
            can_view: true,
            can_edit: true,
            is_complete: false,
            is_current: true,
            label: "Plan",
            workflow_step_id: "plan",
            workstream_id: "task",
          },
        ],
        navigateToView,
      }),
    );

    await waitFor(() => {
      expect(navigateToView).toHaveBeenCalledWith("plan", true);
    });
  });

  it("follows server step changes when the viewer is on the previous step", async () => {
    const navigateToView = vi.fn(async () => undefined);
    type ViewProps = {
      activeView: "plan" | "submitted";
      serverWorkflowStep: "plan" | "submitted";
    };
    const { rerender } = renderHook(
      (props: ViewProps) =>
        useWorkflowViewNavigation<"plan" | "submitted">({
          activeView: props.activeView,
          requestedView: "plan",
          serverWorkflowStep: props.serverWorkflowStep,
          workflowSteps: [
            {
              key: "plan",
              can_view: true,
              can_edit: true,
              is_complete: false,
              is_current: props.serverWorkflowStep === "plan",
              label: "Plan",
              workflow_step_id: "plan",
              workstream_id: "task",
            },
            {
              key: "submitted",
              can_view: true,
              can_edit: false,
              is_complete: props.serverWorkflowStep === "submitted",
              is_current: props.serverWorkflowStep === "submitted",
              label: "Submitted",
              workflow_step_id: "submitted",
              workstream_id: "task",
            },
          ],
          navigateToView,
        }),
      {
        initialProps: {
          activeView: "plan" as const,
          serverWorkflowStep: "plan" as const,
        } as ViewProps,
      },
    );

    rerender({
      activeView: "submitted",
      serverWorkflowStep: "submitted",
    } as ViewProps);

    await waitFor(() => {
      expect(navigateToView).toHaveBeenCalledWith("submitted", true);
    });
  });

  it("keeps goToView stable when only the options object identity changes", () => {
    const navigateToView = vi.fn(async () => undefined);
    const workflowSteps = [
      {
        key: "plan",
        can_view: true,
        can_edit: true,
        is_complete: false,
        is_current: true,
        label: "Plan",
        workflow_step_id: "plan",
        workstream_id: "task",
      },
    ];
    const { result, rerender } = renderHook(() =>
      useWorkflowViewNavigation({
        activeView: "plan",
        requestedView: "plan",
        serverWorkflowStep: "plan",
        workflowSteps,
        navigateToView,
      }),
    );
    const initialGoToView = result.current.goToView;

    rerender();

    expect(result.current.goToView).toBe(initialGoToView);
  });
});
