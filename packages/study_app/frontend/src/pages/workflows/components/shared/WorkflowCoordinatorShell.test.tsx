import { useState } from "react";

import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkflowHeaderMode } from "../../../../components/common/PageScaffold";
import { WorkflowCoordinatorShell } from "./WorkflowCoordinatorShell";
import type { DraftState } from "../workflowTypes";

vi.mock("../../../../components/PageNavBar", () => ({
  PageNavBar: (props: { breadcrumbs: Array<{ label: string }> }) => (
    <div data-testid="mock-page-nav">
      {props.breadcrumbs.map((crumb) => crumb.label).join(" / ")}
    </div>
  ),
}));

class ResizeObserverMock {
  observe = vi.fn();
  disconnect = vi.fn();
}

const originalResizeObserver = globalThis.ResizeObserver;

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverMock);
});

afterEach(() => {
  if (originalResizeObserver) {
    vi.stubGlobal("ResizeObserver", originalResizeObserver);
    return;
  }
  vi.unstubAllGlobals();
});

function ControlledWorkflowShell() {
  const [mode, setMode] = useState<WorkflowHeaderMode>("expanded");

  return (
    <WorkflowCoordinatorShell
      title="Workflow Title"
      bodyContent={<div style={{ height: "1200px" }}>Body</div>}
      onClearPendingModeSwitch={() => undefined}
      stickyHeaderContent={<div>Workflow roadmap</div>}
      unsavedChangesGuard={{ isBlocked: false }}
      workflowCompactHeader={{
        title: "Case 1 · 3/14 · General Surgery",
        statusContent: <div>Plan</div>,
      }}
      workflowHeaderControl={{
        mode,
        onModeChange: setMode,
      }}
    />
  );
}

const draftFixture = (planText: string): DraftState => ({
  baseFinalVersion: 0,
  draftVersion: 1,
  formJson: {},
  planText,
  questionnaireJson: {},
});

describe("WorkflowCoordinatorShell", () => {
  it("passes controlled workflow header state through to PageLayout", () => {
    render(<ControlledWorkflowShell />);

    const body = document.querySelector(".page-layout-body") as HTMLDivElement | null;
    expect(body).not.toBeNull();
    if (!body) {
      return;
    }

    body.scrollTop = 72;
    fireEvent.scroll(body);

    expect(screen.getByTestId("page-header-compact")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("page-header-details-button"));

    expect(screen.getByTestId("page-header-expanded")).toBeInTheDocument();
  });

  it("renders a programmatic workflow tab entry target inside main content", () => {
    render(
      <WorkflowCoordinatorShell
        title="Workflow Title"
        bodyContent={<div data-testid="workflow-body">Body</div>}
        onClearPendingModeSwitch={() => undefined}
        unsavedChangesGuard={{ isBlocked: false }}
      />,
    );

    const mainContent = document.querySelector("[data-workflow-main-content]");
    const tabEntry =
      mainContent?.querySelector<HTMLElement>("[data-workflow-tab-entry='true']") ?? null;

    expect(mainContent).not.toBeNull();
    expect(tabEntry).toContainElement(screen.getByTestId("workflow-body"));
    expect(tabEntry).toHaveAttribute("tabindex", "-1");
  });

  it("renders only the highest priority owned modal", () => {
    render(
      <WorkflowCoordinatorShell
        title="Workflow Title"
        bodyContent={<div>Body</div>}
        onClearPendingModeSwitch={() => undefined}
        unsavedChangesGuard={{ isBlocked: true }}
        draftConflict={{
          localDraft: draftFixture("local"),
          serverDraft: draftFixture("server"),
          onKeepMine: vi.fn(),
          onUseServer: vi.fn(),
        }}
        workflowActionBlocker={{
          blocker: {
            code: "offline",
            title: "Workflow action unavailable offline",
            message: "Reconnect first.",
          },
          onDismiss: vi.fn(),
        }}
        planLock={{
          open: true,
          message: "Submit the plan.",
          pending: false,
          onCancel: vi.fn(),
          onConfirm: vi.fn(),
        }}
        modalContent={<div role="dialog" aria-label="Custom workflow modal">Custom modal</div>}
      />,
    );

    expect(screen.getByRole("dialog", { name: "Resolve draft conflict" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Workflow Action Blocked" })).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Submit Anesthetic Plan" })).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Custom workflow modal" })).not.toBeInTheDocument();
  });

  it("gives workflow blockers ownership over plan-lock and custom modals", () => {
    render(
      <WorkflowCoordinatorShell
        title="Workflow Title"
        bodyContent={<div>Body</div>}
        onClearPendingModeSwitch={() => undefined}
        unsavedChangesGuard={{ isBlocked: false }}
        workflowActionBlocker={{
          blocker: {
            code: "offline",
            title: "Workflow action unavailable offline",
            message: "Reconnect first.",
          },
          onDismiss: vi.fn(),
        }}
        planLock={{
          open: true,
          message: "Submit the plan.",
          pending: false,
          onCancel: vi.fn(),
          onConfirm: vi.fn(),
        }}
        modalContent={<div role="dialog" aria-label="Custom workflow modal">Custom modal</div>}
      />,
    );

    expect(screen.getByRole("dialog", { name: "Workflow Action Blocked" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Submit Anesthetic Plan" })).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Custom workflow modal" })).not.toBeInTheDocument();
  });

  it("keeps workflow blockers ahead of background local sync attention", () => {
    render(
      <WorkflowCoordinatorShell
        title="Workflow Title"
        bodyContent={<div>Body</div>}
        onClearPendingModeSwitch={() => undefined}
        unsavedChangesGuard={{ isBlocked: false }}
        localSyncAttention={{
          diagnosticId: "visible-modal-id-1",
          state: {
            actions: { refreshWorkflow: vi.fn(), retrySync: vi.fn() },
            canDiscardSafeLocalCopy: false,
            canRefresh: true,
            canRetry: true,
            issues: [
              {
                details: ["draft-batch-1: Reason: server_conflict"],
                key: "draft",
                kind: "draft",
                resolutionKind: "refresh_server_wins",
                severity: "attention",
                summary: "This browser has older locally saved draft data than the server.",
                title: "Draft sync did not complete",
              },
            ],
            key: "local-sync",
            message: "Some locally saved work could not sync.",
            primaryAction: "use_server_copy",
            title: "Local Sync Needs Attention",
          },
          onDismiss: vi.fn(),
        }}
        workflowActionBlocker={{
          blocker: {
            code: "offline",
            title: "Workflow action unavailable offline",
            message: "Reconnect first.",
          },
          onDismiss: vi.fn(),
        }}
      />,
    );

    expect(screen.getByRole("dialog", { name: "Workflow Action Blocked" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Local Sync Needs Attention" })).not.toBeInTheDocument();
  });
});
