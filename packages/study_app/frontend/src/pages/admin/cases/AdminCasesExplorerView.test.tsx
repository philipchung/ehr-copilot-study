import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AdminCasesExplorerView } from "./AdminCasesExplorerView";

const scrollIntoViewMock = vi.fn();

vi.mock("../../../components/common/PageScaffold", () => ({
  ErrorState: (props: { message: string }) => <div>{props.message}</div>,
  LoadingState: (props: { label?: string }) => <div>Loading {props.label ?? "..."}</div>,
  PageLayout: (props: {
    children?: ReactNode;
    stickyHeaderContent?: ReactNode;
    title: string;
  }) => (
    <section>
      <h1>{props.title}</h1>
      <div data-testid="page-layout-header">{props.stickyHeaderContent}</div>
      {props.children}
    </section>
  ),
}));

vi.mock("../components/AdminCasesWorkspaceFrame", () => ({
  AdminCasesWorkspaceFrame: (props: {
    children?: ReactNode;
    hasInspector: boolean;
    inspector?: ReactNode;
  }) => (
    <div data-testid="workspace-frame" data-has-inspector={String(props.hasInspector)}>
      <div data-testid="workspace-main">{props.children}</div>
      <div data-testid="workspace-inspector">{props.inspector}</div>
    </div>
  ),
}));

vi.mock("../components/AdminCasesWorkspaceToolbar", () => ({
  AdminCasesWorkspaceToolbar: (props: { trailingContent?: ReactNode }) => (
    <div data-testid="workspace-toolbar">{props.trailingContent}</div>
  ),
}));

vi.mock("../../../components/tables/TablePagination", () => ({
  TablePagination: () => <div data-testid="table-pagination">Pagination</div>,
}));

vi.mock("./AdminCasesExplorerTable", () => ({
  AdminCasesExplorerTable: (props: {
    renderToolbar?: ReactNode;
    rowRefs: { current: Record<string, HTMLElement | null> };
    search: { focus_case_id?: string };
  }) => {
    if (props.search.focus_case_id) {
      props.rowRefs.current[props.search.focus_case_id] = {
        scrollIntoView: scrollIntoViewMock,
      } as unknown as HTMLElement;
    }
    return (
      <div data-testid="explorer-table">
        {props.renderToolbar}
        <div>Explorer table</div>
      </div>
    );
  },
}));

vi.mock("../components/AdminWorkspaceHeader", () => ({
  AdminWorkspaceHeader: (props: {
    blockButtonTestId?: string;
    workspace: string;
    view: string;
  }) => (
    <div data-testid="workspace-header">
      <span>{props.view}</span>
      <span>{props.workspace}</span>
      {props.blockButtonTestId ? <span>{props.blockButtonTestId}</span> : null}
    </div>
  ),
}));

vi.mock("../components/AdminWorkspaceDraftActionStrip", () => ({
  AdminWorkspaceDraftActionStrip: (props: {
    onOpenDraftIssues: () => void;
    onOpenPlannerReview: () => void;
    onRecomputePreview: () => void | Promise<void>;
    previewActionsEnabled?: boolean;
    recomputePending: boolean;
    search: { block_id?: string };
  }) => {
    const previewActionsEnabled = props.previewActionsEnabled ?? true;

    return (
      <div
        data-testid="draft-action-strip"
        data-preview-actions-enabled={String(previewActionsEnabled)}
      >
        <button
          type="button"
          aria-label="Recompute Assignment Plan from draft strip"
          disabled={!props.search.block_id || props.recomputePending}
          onClick={() => {
            void props.onRecomputePreview();
          }}
        >
          Recompute
        </button>
        <button
          type="button"
          aria-label="Review and Apply"
          disabled={!previewActionsEnabled}
          onClick={props.onOpenPlannerReview}
        >
          Review & Apply
        </button>
        {previewActionsEnabled ? (
          <button
            type="button"
            data-testid="draft-publish-status-chip"
            onClick={props.onOpenDraftIssues}
          >
            Publish status
          </button>
        ) : (
          <span data-testid="draft-publish-status-chip">Publish status</span>
        )}
      </div>
    );
  },
}));

vi.mock("../adminPageHelpers", async () => {
  const actual =
    await vi.importActual<typeof import("../adminPageHelpers")>("../adminPageHelpers");
  return {
    ...actual,
    AdminCaseInspectorPanel: (props: {
      caseItem: { case_display_name: string };
      onClose: () => void;
      toolsLauncher?: ReactNode;
    }) => (
      <div data-testid="case-inspector">
        <div>{props.caseItem.case_display_name}</div>
        {props.toolsLauncher}
        <button type="button" onClick={props.onClose}>
          Close inspector
        </button>
      </div>
    ),
  };
});

vi.mock("./AdminCasesWorkspaceModals", () => ({
  AdminCasesWorkspaceModals: () => <div data-testid="workspace-modals">Modals</div>,
}));

vi.mock("../../../components/common/Modal", () => ({
  Modal: (props: { children?: ReactNode; onClose: () => void; title: string }) => (
    <div data-testid="timeline-modal">
      <div>{props.title}</div>
      <button type="button" onClick={props.onClose}>
        Close modal
      </button>
      {props.children}
    </div>
  ),
}));

vi.mock("../../../components/admin/CaseTimelinePanel", () => ({
  CaseTimelinePanel: (props: { loading: boolean; timeline: unknown }) => (
    <div data-testid="timeline-panel">
      {props.loading ? "loading" : props.timeline ? "timeline" : "empty"}
    </div>
  ),
}));

function createController(overrides: Record<string, unknown> = {}) {
  return {
    page: {
      breadcrumbs: [],
      description: "Admin cases page",
      title: "Cases",
    },
    search: {
      accepted_version_id: "accepted-version-1",
      block_id: "block-1",
      focus_case_id: undefined,
      focus_role: undefined,
    },
    view: "cases",
    workspaceKey: "browse",
    workspaceMode: "live",
    auth: {
      data: {
        display_timezone: null,
        study_timezone: "America/Los_Angeles",
      },
    },
    toolbar: {
      ref: vi.fn(),
    },
    workspace: {
      navigateToWorkspace: vi.fn(),
      workspace: "browse",
      previewSurface: {
        actions: [],
        errorMessage: null,
        isActionable: true,
        kind: "idle",
        message: "",
        state: "ready",
        assignmentPlanState: {
          publish_preview: { issues: [] },
          working_draft: {},
        } as never,
        isRefreshing: false,
        retry: vi.fn(),
        title: "",
      },
      selectWorkspaceMode: vi.fn(),
      selectWorkspaceView: vi.fn(),
      selectedCaseQuery: {
        isLoading: false,
      },
    },
    explorer: {
      casesQuery: {
        data: { items: [] },
        isError: false,
        isLoading: false,
      },
      casesSessionState: {},
      data: {
        filter_options: {
          block_phases: [],
        },
        items: [],
        page: 1,
        page_size: 50,
        summary: {
          subset_cases: 3,
          total_cases: 12,
        },
        total: 12,
      },
      filters: {
        activeFilterEntries: [],
        applyCaseFilter: vi.fn(),
        canClearAllFilters: false,
        canClearFiltersInBlock: false,
        clearAllFilters: vi.fn(),
        clearFiltersInBlock: vi.fn(),
        toggleFocusedCase: vi.fn(),
        toggleSort: vi.fn(),
      },
      selectedBlockLabel: "Block 1",
      selectedBlockPhaseLabel: "Phase 1",
      selectedBlockRange: "Apr 1 - Apr 7",
    },
    corrections: {
      dialog: null,
      openEnabled: false,
      runtimeSettingsQuery: {
        data: undefined,
        isError: false,
        isLoading: false,
      },
      taskCardActionsByRole: undefined,
      uiEnabled: false,
    },
    modals: {
      blockPickerOpen: false,
      blockPickerQuery: "",
      draftIssuesModalOpen: false,
      editorOpen: false,
      editorTargetLabel: null,
      editorValues: null,
      headerSelectedBlock: {
        display_label: "Block 1",
        draft_view_available: true,
      },
      headerSelectedBlockLabel: "Block 1",
      openBlockPicker: vi.fn(),
      openDraftIssues: vi.fn(),
      plannerWorkspace: {
        acceptPreviewMutation: { isPending: false },
        maybeAcceptLatestPreviewVersion: vi.fn(),
        publishPreviewMutation: { isPending: false },
        recomputeAndSavePreviewMutation: { isPending: false, mutateAsync: vi.fn() },
        recomputePreviewMutation: { isPending: false, mutateAsync: vi.fn() },
        resetPreviewMutation: { isPending: false, mutateAsync: vi.fn() },
        revertAcceptedVersionMutation: { isPending: false, mutateAsync: vi.fn() },
      },
      plannerReviewFocusRequestKey: 0,
      requestPlannerReviewFocus: vi.fn(),
      setActiveDraftIssueScope: vi.fn(),
      setBlockPickerOpen: vi.fn(),
      setBlockPickerQuery: vi.fn(),
      setDraftIssuesModalOpen: vi.fn(),
      setEditorOpen: vi.fn(),
      setEditorTargetLabel: vi.fn(),
      setEditorValues: vi.fn(),
    },
    selection: {
      closeSelectedCase: vi.fn(),
      highlightedCaseId: null,
      inspectorBreadcrumbs: [],
      rowRefs: { current: {} },
      selectedCase: null,
      setHighlightedCaseId: vi.fn(),
    },
    timeline: {
      close: vi.fn(),
      open: vi.fn(),
      query: {
        data: { timeline: { events: [] } },
        isError: false,
        isLoading: false,
      },
      target: null,
    },
    ...overrides,
  };
}

describe("AdminCasesExplorerView", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("renders the live sticky header without the draft action strip", () => {
    render(<AdminCasesExplorerView controller={createController() as never} />);

    expect(screen.getByTestId("workspace-header")).toHaveTextContent("browse");
    expect(screen.queryByTestId("draft-action-strip")).not.toBeInTheDocument();
  });

  it("shows planner draft actions when the explorer header is rendered in planner mode", () => {
    render(
      <AdminCasesExplorerView
        controller={
          createController({
            workspaceKey: "planner",
            workspaceMode: "preview",
            workspace: {
              ...createController().workspace,
              workspace: "planner",
              previewSurface: {
                actions: [],
                errorMessage: null,
                isActionable: true,
                kind: "idle",
                message: "",
                state: "ready",
                assignmentPlanState: {
                  publish_preview: { issues: [] },
                  working_draft: {},
                } as never,
                isRefreshing: false,
                retry: vi.fn(),
                title: "",
              },
            },
          }) as never
        }
      />,
    );

    expect(screen.getByTestId("workspace-header")).toHaveTextContent("planner");
    expect(screen.getByTestId("draft-action-strip")).toBeInTheDocument();
  });

  it("surfaces stale preview with recompute-only recovery and fail-closed draft actions", () => {
    const retry = vi.fn();
    const recomputePreview = vi.fn().mockResolvedValue(undefined);
    const requestPlannerReviewFocus = vi.fn();
    const openDraftIssues = vi.fn();

    render(
      <AdminCasesExplorerView
        controller={
          createController({
            workspaceKey: "planner",
            workspaceMode: "preview",
            workspace: {
              ...createController().workspace,
              workspace: "planner",
              previewSurface: {
                actions: [],
                state: "stale",
                assignmentPlanState: {
                  publish_preview: { issues: [] },
                  working_draft: {},
                } as never,
                error: new Error("refresh failed"),
                errorMessage: "Preview refresh failed. refresh failed",
                isActionable: false,
                kind: "refresh_failed",
                message: "Preview refresh failed. refresh failed",
                retry,
                title: "Preview refresh failed",
              },
            },
            modals: {
              ...createController().modals,
              openDraftIssues,
              plannerWorkspace: {
                ...createController().modals.plannerWorkspace,
                recomputePreviewMutation: {
                  isPending: false,
                  mutateAsync: recomputePreview,
                },
              },
              requestPlannerReviewFocus,
            },
          }) as never
        }
      />,
    );

    expect(screen.getByTestId("workspace-header")).toHaveTextContent("planner");
    expect(screen.getByRole("alert")).toHaveTextContent("Preview refresh failed. refresh failed");
    expect(
      screen.queryByRole("button", { name: "Retry planner refresh" }),
    ).not.toBeInTheDocument();

    const draftActionStrip = screen.getByTestId("draft-action-strip");
    expect(draftActionStrip).toHaveAttribute("data-preview-actions-enabled", "false");

    const stripRecomputeButton = screen.getByRole("button", {
      name: "Recompute Assignment Plan from draft strip",
    });
    expect(stripRecomputeButton).toBeEnabled();
    fireEvent.click(stripRecomputeButton);
    expect(recomputePreview).toHaveBeenCalledWith("block-1");

    const reviewButton = screen.getByRole("button", { name: "Review and Apply" });
    expect(reviewButton).toBeDisabled();
    fireEvent.click(reviewButton);

    expect(screen.getByTestId("draft-publish-status-chip").tagName).toBe("SPAN");
    expect(openDraftIssues).not.toHaveBeenCalled();
    expect(requestPlannerReviewFocus).not.toHaveBeenCalled();
    expect(retry).not.toHaveBeenCalled();
  });

  it("renders loading, error, and success inspector states", () => {
    const loadingController = createController({
      search: {
        accepted_version_id: "accepted-version-1",
        block_id: "block-1",
        focus_case_id: "case-1",
        focus_role: undefined,
      },
      workspace: {
        ...createController().workspace,
        selectedCaseQuery: {
          isLoading: true,
        },
      },
    });
    const errorController = createController({
      search: {
        accepted_version_id: "accepted-version-1",
        block_id: "block-1",
        focus_case_id: "case-1",
        focus_role: undefined,
      },
    });
    const successController = createController({
      search: {
        accepted_version_id: "accepted-version-1",
        block_id: "block-1",
        focus_case_id: "case-1",
        focus_role: undefined,
      },
      selection: {
        ...createController().selection,
        selectedCase: {
          case_display_name: "Case 1",
          case_id: "case-1",
        },
      },
    });

    const view = render(<AdminCasesExplorerView controller={loadingController as never} />);
    expect(screen.getByText("Loading selected case")).toBeInTheDocument();

    view.rerender(<AdminCasesExplorerView controller={errorController as never} />);
    expect(screen.getByText("Unable to load the selected case.")).toBeInTheDocument();

    view.rerender(<AdminCasesExplorerView controller={successController as never} />);
    expect(screen.getByTestId("case-inspector")).toBeInTheDocument();
  });

  it("renders and closes the timeline modal", () => {
    const close = vi.fn();

    render(
      <AdminCasesExplorerView
        controller={
          createController({
            timeline: {
              close,
              open: vi.fn(),
              query: {
                data: { timeline: { events: [] } },
                isError: false,
                isLoading: false,
              },
              target: {
                caseDisplayName: "Case 1",
                caseId: "case-1",
              },
            },
          }) as never
        }
      />,
    );

    expect(screen.getByTestId("timeline-modal")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close modal" }));
    expect(close).toHaveBeenCalledTimes(1);
  });

  it("renders correction controller dialog content when open", () => {
    render(
      <AdminCasesExplorerView
        controller={
          createController({
            corrections: {
              ...createController().corrections,
              dialog: <div data-testid="correction-dialog">Correction dialog</div>,
            },
          }) as never
        }
      />,
    );

    expect(screen.getByTestId("correction-dialog")).toBeInTheDocument();
  });

  it("scrolls and highlights the focused case row", async () => {
    const setHighlightedCaseId = vi.fn();

    render(
      <AdminCasesExplorerView
        controller={
          createController({
            explorer: {
              ...createController().explorer,
              data: {
                ...createController().explorer.data,
                items: [{ case_id: "case-1" }],
              },
            },
            search: {
              accepted_version_id: "accepted-version-1",
              block_id: "block-1",
              focus_case_id: "case-1",
              focus_role: undefined,
            },
            selection: {
              ...createController().selection,
              selectedCase: {
                case_display_name: "Case 1",
                case_id: "case-1",
              },
              setHighlightedCaseId,
            },
          }) as never
        }
      />,
    );

    await Promise.resolve();

    expect(scrollIntoViewMock).toHaveBeenCalledWith({ behavior: "smooth", block: "center" });
    expect(setHighlightedCaseId).toHaveBeenCalledWith("case-1");

    vi.advanceTimersByTime(2800);

    const clearCall = setHighlightedCaseId.mock.calls.at(-1)?.[0];
    expect(typeof clearCall).toBe("function");
    expect(clearCall("case-1")).toBeNull();
  });
});
