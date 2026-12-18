import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createTestQueryClient } from "../../../test/queryClient";
import { AdminCasesWorkspaceModals } from "./AdminCasesWorkspaceModals";

vi.mock("./AdminCasesBlockPickerModal", () => ({
  AdminCasesBlockPickerModal: (props: {
    isOpen: boolean;
    onViewIntakeHistory: (block: { id: string; display_label: string }) => void;
  }) => (
    <div data-testid="block-picker-modal">
      {props.isOpen ? (
        <button
          type="button"
          onClick={() =>
            props.onViewIntakeHistory({
              id: "older-block",
              display_label: "Older Block",
            })
          }
        >
          Open history
        </button>
      ) : null}
    </div>
  ),
}));

vi.mock("./AdminCasesBlockEditorModal", () => ({
  AdminCasesBlockEditorModal: (props: {
    onSaveSuccess: (saved: { id: string; display_label: string }) => void;
  }) => (
    <div data-testid="block-editor-modal">
      <button
        type="button"
        onClick={() =>
          props.onSaveSuccess({
            id: "saved-block",
            display_label: "Saved Block",
          })
        }
      >
        Complete save
      </button>
    </div>
  ),
}));

vi.mock("../task-workspace/TaskWorkspaceDraftIssuesModal", () => ({
  TaskWorkspaceDraftIssuesModal: () => <div data-testid="draft-issues-modal">Draft issues</div>,
}));

const getBlockIntakeHistoryMock = vi.fn();

vi.mock("../../../api/admin", async () => {
  const actual = await vi.importActual<typeof import("../../../api/admin")>("../../../api/admin");
  return {
    ...actual,
    getBlockIntakeHistory: (...args: unknown[]) => getBlockIntakeHistoryMock(...args),
  };
});

type WorkspaceModalsProps = Parameters<typeof AdminCasesWorkspaceModals>[0];

beforeEach(() => {
  vi.clearAllMocks();
});

function createQueryClient() {
  return createTestQueryClient();
}

function renderWithQueryClient(children: ReactNode) {
  return render(<QueryClientProvider client={createQueryClient()}>{children}</QueryClientProvider>);
}

function buildProps(): WorkspaceModalsProps {
  return {
    blockPickerOpen: false,
    blockPickerQuery: "",
    draftIssuesModalOpen: true,
    editorOpen: false,
    editorTargetLabel: null,
    editorValues: null,
    explorer: {
      filter_options: { block_phases: [] },
    } as never,
    headerSelectedBlock: null,
    headerSelectedBlockLabel: "Preview Block",
    plannerWorkspace: {
      publishedPreviewSyncError: null,
      publishPreviewMutation: { isPending: false, mutateAsync: vi.fn() },
      recomputePreviewMutation: { isPending: false, mutateAsync: vi.fn() },
      retryPublishSync: vi.fn(),
      retryPublishSyncPending: false,
      saveBlockMutation: {} as never,
    } as never,
    requestPlannerReviewFocus: vi.fn(),
    search: {
      block_id: "preview-block",
    } as never,
    studyTimezone: "America/Los_Angeles",
    setActiveDraftIssueScope: vi.fn(),
    setBlockPickerOpen: vi.fn(),
    setBlockPickerQuery: vi.fn(),
    setDraftIssuesModalOpen: vi.fn(),
    setEditorOpen: vi.fn(),
    setEditorTargetLabel: vi.fn(),
    setEditorValues: vi.fn(),
    setSelectedBlockIntakeHistoryTarget: vi.fn(),
    selectedBlockIntakeHistoryTarget: null,
    workspace: {
      blocks: [],
      mode: "preview",
      workspace: "planner",
      navigateToWorkspace: vi.fn(),
      selectBlock: vi.fn(),
      previewSurface: {
        actions: [],
        kind: "idle",
        message: "",
        title: "",
        state: "ready",
        assignmentPlanState: {
          publish_preview: {
            blocker_count: 0,
            blockers: [],
            issues: [{ code: "warning" }],
            warning_count: 1,
            warnings: ["warning"],
          },
        },
        isActionable: true,
        isRefreshing: false,
        errorMessage: null,
        retry: vi.fn(),
      },
    } as unknown as WorkspaceModalsProps["workspace"],
  } as unknown as WorkspaceModalsProps;
}

describe("AdminCasesWorkspaceModals", () => {
  it("renders preview action modals when the preview surface is actionable", () => {
    renderWithQueryClient(<AdminCasesWorkspaceModals {...buildProps()} />);

    expect(screen.getByTestId("draft-issues-modal")).toBeInTheDocument();
  });

  it("suppresses preview action modals when the preview surface is stale", () => {
    const actionableProps = buildProps();
    if (actionableProps.workspace.previewSurface.state !== "ready") {
      throw new Error("Expected actionable test props to provide a ready preview surface.");
    }
    const props: WorkspaceModalsProps = {
      ...actionableProps,
      workspace: {
        ...actionableProps.workspace,
        previewSurface: {
          actions: [],
          kind: "refresh_failed",
          message: "Preview refresh failed. refresh failed",
          title: "Preview refresh failed",
          state: "stale",
          assignmentPlanState: actionableProps.workspace.previewSurface.assignmentPlanState,
          error: new Error("refresh failed"),
          errorMessage: "Preview refresh failed. refresh failed",
          isActionable: false,
          retry: vi.fn(),
        },
      },
    };

    renderWithQueryClient(<AdminCasesWorkspaceModals {...props} />);

    expect(screen.queryByTestId("draft-issues-modal")).not.toBeInTheDocument();
  });

  it("routes block editor saves through canonical block selection", () => {
    const props = {
      ...buildProps(),
      editorOpen: true,
      editorValues: {} as never,
    };

    renderWithQueryClient(<AdminCasesWorkspaceModals {...props} />);

    fireEvent.click(screen.getByRole("button", { name: "Complete save" }));

    expect(props.workspace.selectBlock).toHaveBeenCalledWith(
      "saved-block",
      expect.objectContaining({
        id: "saved-block",
        display_label: "Saved Block",
      }),
    );
    expect(props.workspace.navigateToWorkspace).not.toHaveBeenCalled();
    expect(props.setEditorOpen).toHaveBeenCalledWith(false);
  });

  it("loads intake history for an older block from the workspace picker", async () => {
    getBlockIntakeHistoryMock.mockResolvedValue({
      block: {
        id: "older-block",
        block_id: "OLDER-BLOCK",
        display_label: "Older Block",
      },
      items: [
        {
          id: "evt-older-1",
          occurred_at: "2030-03-24T08:00:00Z",
          event_type: "BLOCK_INTAKE_CLOSED",
          intake_enabled: false,
          source: "admin_action",
          reason: "Closed after rollover.",
          actor_display_name: "Admin User",
        },
      ],
    });

    function ControlledModalHarness() {
      const [selectedBlockIntakeHistoryTarget, setSelectedBlockIntakeHistoryTarget] = useState<{
        id: string;
        display_label: string;
      } | null>(null);

      return (
        <AdminCasesWorkspaceModals
          {...buildProps()}
          blockPickerOpen
          selectedBlockIntakeHistoryTarget={selectedBlockIntakeHistoryTarget as never}
          setSelectedBlockIntakeHistoryTarget={setSelectedBlockIntakeHistoryTarget as never}
        />
      );
    }

    renderWithQueryClient(<ControlledModalHarness />);

    fireEvent.click(screen.getByRole("button", { name: "Open history" }));

    await waitFor(() => {
      expect(getBlockIntakeHistoryMock).toHaveBeenCalledWith("older-block");
    });
    expect(await screen.findByText("Closed after rollover.")).toBeInTheDocument();
    expect(screen.getByText("Admin User")).toBeInTheDocument();
  });
});
