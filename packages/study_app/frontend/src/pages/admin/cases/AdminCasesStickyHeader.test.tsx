import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AdminCasesStickyHeader } from "./AdminCasesStickyHeader";

vi.mock("../components/AdminWorkspaceHeader", () => ({
  AdminWorkspaceHeader: () => <div data-testid="workspace-header" />,
}));

vi.mock("../components/AdminWorkspaceDraftActionStrip", () => ({
  AdminWorkspaceDraftActionStrip: (props: { onRecomputePreview: () => void }) => (
    <button
      type="button"
      aria-label="Recompute Assignment Plan from strip"
      onClick={props.onRecomputePreview}
    >
      Recompute
    </button>
  ),
}));

describe("AdminCasesStickyHeader", () => {
  it("recomputes stale planner preview against the resolved block instead of the route block", async () => {
    const recomputePreview = vi.fn().mockResolvedValue(undefined);
    const recomputeAndSavePreview = vi.fn().mockResolvedValue(undefined);

    render(
      <AdminCasesStickyHeader
        blockButtonTestId="block-picker"
        modals={{
          headerSelectedBlock: { draft_view_available: true },
          headerSelectedBlockLabel: "Route block",
          openBlockPicker: vi.fn(),
          openDraftIssues: vi.fn(),
          openSelectedBlockHistory: vi.fn(),
          plannerWorkspace: {
            publishPreviewMutation: { isPending: false },
            recomputeAndSavePreviewMutation: {
              isPending: false,
              mutateAsync: recomputeAndSavePreview,
            },
            recomputePreviewMutation: {
              isPending: false,
              mutateAsync: recomputePreview,
            },
          },
          requestPlannerReviewFocus: vi.fn(),
        } as never}
        search={{ block_id: "route-block" } as never}
        view="cases"
        workspace={{
          navigateToWorkspace: vi.fn(),
          previewSurface: {
            actions: [{ kind: "recompute_working_draft", label: "Recompute plan" }],
            assignmentPlanState: {
              accepted_versions: [],
              context: {
                block_id: "resolved-block",
                mode: "preview",
                plan_selection: "working_draft",
                preview_source: "working_draft",
                workspace: "planner",
              },
              live_version: null,
              publish_preview: null,
              selected_accepted_version: null,
            },
            error: new Error("Preview refresh failed."),
            errorMessage: "Preview refresh failed.",
            isActionable: false,
            kind: "refresh_failed",
            message: "Preview refresh failed.",
            retry: vi.fn(),
            state: "stale",
            title: "Preview refresh failed",
          },
          resolvedBlockId: "resolved-block",
          selectWorkspace: vi.fn(),
          selectWorkspaceView: vi.fn(),
        } as never}
        workspaceKey="planner"
        workspaceMode="preview"
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Recompute Assignment Plan from strip" }));
    expect(recomputePreview).toHaveBeenCalledWith("resolved-block");
    expect(recomputeAndSavePreview).not.toHaveBeenCalled();
  });
});
