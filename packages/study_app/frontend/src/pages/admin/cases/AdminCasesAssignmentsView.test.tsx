import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AdminCasesAssignmentsView } from "./AdminCasesAssignmentsView";

vi.mock("../../../components/common/PageScaffold", () => ({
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

vi.mock("./AdminCasesStickyHeader", () => ({
  AdminCasesStickyHeader: () => <div data-testid="sticky-header">Sticky header</div>,
}));

vi.mock("../AdminTaskWorkspacePane", () => ({
  AdminTaskWorkspacePane: (props: {
    activeDraftIssueScope: unknown;
  }) => (
    <div data-testid="task-workspace-pane">
      {JSON.stringify({
        activeDraftIssueScope: props.activeDraftIssueScope,
      })}
    </div>
  ),
}));

vi.mock("./AdminCasesWorkspaceModals", () => ({
  AdminCasesWorkspaceModals: () => <div data-testid="workspace-modals">Workspace modals</div>,
}));

function createController(overrides: Record<string, unknown> = {}) {
  return {
    page: {
      breadcrumbs: [],
      description: "Admin cases page",
      title: "Cases",
    },
    auth: {
      data: {
        study_timezone: "America/Los_Angeles",
      },
    },
    search: {
      block_id: "block-1",
    },
    view: "task",
    workspaceMode: "preview",
    workspace: {
      navigateToWorkspace: vi.fn(),
      selectWorkspaceMode: vi.fn(),
      selectWorkspaceView: vi.fn(),
    },
    explorer: {
      data: {
        filter_options: {
          block_phases: [],
        },
      },
    },
    draftPreview: {
      activeDraftIssueScope: { code: "warning" },
      clearDraftIssueFocus: vi.fn(),
    },
    modals: {
      blockPickerOpen: false,
      blockPickerQuery: "",
      draftIssuesModalOpen: false,
      editorOpen: false,
      editorTargetLabel: null,
      editorValues: null,
      headerSelectedBlock: null,
      headerSelectedBlockLabel: "All blocks",
      plannerWorkspace: {},
      plannerReviewFocusRequestKey: 0,
      setActiveDraftIssueScope: vi.fn(),
      setBlockPickerOpen: vi.fn(),
      setBlockPickerQuery: vi.fn(),
      setDraftIssuesModalOpen: vi.fn(),
      setEditorOpen: vi.fn(),
      setEditorTargetLabel: vi.fn(),
      setEditorValues: vi.fn(),
      requestPlannerReviewFocus: vi.fn(),
    },
    ...overrides,
  };
}

describe("AdminCasesAssignmentsView", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders the sticky header, task workspace pane, and shared modals", () => {
    render(<AdminCasesAssignmentsView controller={createController() as never} />);

    expect(screen.getByTestId("sticky-header")).toBeInTheDocument();
    expect(screen.getByTestId("task-workspace-pane")).toHaveTextContent("warning");
    expect(screen.getByTestId("workspace-modals")).toBeInTheDocument();
  });
});
