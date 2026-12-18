import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { StudyAppTabScopeProvider } from "../../../components/focus/StudyAppTabScope";
import { SubmittedReadOnlyLayout } from "./SubmittedReadOnlyLayout";
import {
  WorkflowDataFocusProvider,
  WorkflowDataFocusTabEntryPoint,
} from "./shared/workflowDataFocus";

vi.mock("@tanstack/react-router", () => ({
  Link: (props: { to: string; children: ReactNode; className?: string }) => (
    <a href={props.to} className={props.className}>
      {props.children}
    </a>
  ),
}));

describe("SubmittedReadOnlyLayout", () => {
  it("places the success-styled task dashboard link above the raw data control", () => {
    render(
      <SubmittedReadOnlyLayout
        onViewChatRaw={vi.fn()}
        planText="Final submitted anesthetic plan"
        rawDataHelp="Shows the submitted raw ChatEHR data."
      />,
    );

    const dashboardLink = screen.getByRole("link", { name: "Back to Task Dashboard" });
    const rawDataButton = screen.getByRole("button", { name: "View ChatEHR Raw Data" });

    expect(dashboardLink).toHaveAttribute("href", "/");
    expect(dashboardLink).toHaveClass("readonly-toolbar-dashboard-link");
    expect(
      dashboardLink.compareDocumentPosition(rawDataButton) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("enters submitted read-only content on the dashboard link before the structural wrapper", async () => {
    render(
      <StudyAppTabScopeProvider scopeId="submitted-read-only">
        <WorkflowDataFocusProvider
          scope={{
            entityId: "task-1",
            surface: "task",
            view: "submitted",
          }}
        >
          <WorkflowDataFocusTabEntryPoint />
          <section data-study-app-tab-region="page">
            <button type="button">Header Action</button>
            <div data-workflow-main-content="true">
              <div data-workflow-tab-entry="true" tabIndex={-1}>
                <SubmittedReadOnlyLayout
                  onViewChatRaw={vi.fn()}
                  planText="Final submitted anesthetic plan"
                  rawDataHelp="Shows the submitted raw ChatEHR data."
                />
              </div>
            </div>
          </section>
        </WorkflowDataFocusProvider>
      </StudyAppTabScopeProvider>,
    );

    fireEvent.keyDown(document, { key: "Tab" });

    await waitFor(() =>
      expect(
        screen.getByRole("link", { name: "Back to Task Dashboard" }),
      ).toHaveFocus(),
    );
  });
});
