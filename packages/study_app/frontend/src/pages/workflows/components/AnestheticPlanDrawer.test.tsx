import { useRef, useState } from "react";

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  AnestheticPlanDrawer,
  computeEffectivePlanDrawerContentHeight,
} from "./AnestheticPlanDrawer";
import {
  WorkflowDataFocusProvider,
  useWorkflowDataFocusField,
} from "./shared/workflowDataFocus";

vi.mock("./workflowPersistence", () => ({
  MAX_PLAN_DRAWER_HEIGHT_RATIO: 0.5,
}));

describe("AnestheticPlanDrawer", () => {
  class ResizeObserverMock {
    observe = vi.fn();
    disconnect = vi.fn();
  }

  const originalResizeObserver = globalThis.ResizeObserver;

  beforeEach(() => {
    vi.stubGlobal("ResizeObserver", ResizeObserverMock);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    if (originalResizeObserver) {
      vi.stubGlobal("ResizeObserver", originalResizeObserver);
      return;
    }
    vi.unstubAllGlobals();
  });

  it("renders a header help tip beside the drawer title", () => {
    render(
      <AnestheticPlanDrawer
        title="Anesthetic Plan"
        help="Use the Manual Chart Review to draft an Anesthetic Plan."
        value=""
        expanded={false}
        onToggle={vi.fn()}
        heightRatio={0.4}
        shortcutMaximized={false}
        onHeightRatioChange={vi.fn()}
        onToggleHeightPreset={vi.fn()}
      />,
    );

    expect(screen.getByLabelText("Anesthetic Plan help")).toBeInTheDocument();
  });

  it("uses a single header button to toggle the drawer", () => {
    const onToggle = vi.fn();

    render(
      <AnestheticPlanDrawer
        title="Updated Anesthetic Plan"
        value=""
        expanded={false}
        onToggle={onToggle}
        heightRatio={0.4}
        shortcutMaximized={false}
        onHeightRatioChange={vi.fn()}
        onToggleHeightPreset={vi.fn()}
      />,
    );

    const buttons = screen.getAllByRole("button");

    expect(buttons).toHaveLength(1);

    fireEvent.click(
      screen.getByRole("button", { name: "Updated Anesthetic Plan" }),
    );

    expect(onToggle).toHaveBeenCalledTimes(1);
  });

  it("shows an open-to-submit button only for collapsed editable drawers with an action", () => {
    const defaultProps = {
      title: "Anesthetic Plan",
      value: "Draft plan",
      onToggle: vi.fn(),
      heightRatio: 0.4,
      shortcutMaximized: false,
      onHeightRatioChange: vi.fn(),
      onToggleHeightPreset: vi.fn(),
    };

    const { rerender } = render(
      <AnestheticPlanDrawer
        {...defaultProps}
        expanded={false}
        editable
        actionLabel="Submit Anesthetic Plan"
      />,
    );

    expect(screen.getByText("Open to submit")).toBeInTheDocument();
    expect(
      screen.getByText("Open to submit").closest(".bottom-drawer-header-left"),
    ).not.toBeNull();
    expect(screen.getAllByRole("button")).toHaveLength(2);

    fireEvent.click(screen.getByRole("button", { name: "Open to submit" }));

    expect(defaultProps.onToggle).toHaveBeenCalledTimes(1);

    rerender(
      <AnestheticPlanDrawer
        {...defaultProps}
        expanded
        editable
        actionLabel="Submit Anesthetic Plan"
      />,
    );

    expect(screen.queryByText("Open to submit")).not.toBeInTheDocument();

    rerender(
      <AnestheticPlanDrawer
        {...defaultProps}
        expanded={false}
        actionLabel="Submit Anesthetic Plan"
      />,
    );

    expect(screen.queryByText("Open to submit")).not.toBeInTheDocument();

    rerender(
      <AnestheticPlanDrawer {...defaultProps} expanded={false} editable />,
    );

    expect(screen.queryByText("Open to submit")).not.toBeInTheDocument();
  });

  it("activates the drawer toggle with Enter and Space", () => {
    const onToggle = vi.fn();

    render(
      <AnestheticPlanDrawer
        title="Anesthetic Plan"
        value=""
        expanded={false}
        editable
        actionLabel="Submit Anesthetic Plan"
        onToggle={onToggle}
        heightRatio={0.4}
        shortcutMaximized={false}
        onHeightRatioChange={vi.fn()}
        onToggleHeightPreset={vi.fn()}
      />,
    );

    const toggle = screen.getByRole("button", { name: "Anesthetic Plan" });

    fireEvent.keyDown(toggle, { key: "Enter" });
    fireEvent.keyDown(toggle, { key: " " });

    expect(onToggle).toHaveBeenCalledTimes(2);
  });

  it("shows a max-height shortcut button when expanded", () => {
    render(
      <AnestheticPlanDrawer
        title="Anesthetic Plan"
        value=""
        expanded
        onToggle={vi.fn()}
        heightRatio={0.4}
        shortcutMaximized={false}
        onHeightRatioChange={vi.fn()}
        onToggleHeightPreset={vi.fn()}
      />,
    );

    expect(
      screen.getByRole("button", {
        name: "Maximize Anesthetic Plan drawer height",
      }),
    ).toBeInTheDocument();
  });

  it("uses the compact expanded toggle hit area and renders an action row when expanded", () => {
    render(
      <AnestheticPlanDrawer
        title="Anesthetic Plan"
        value="Draft anesthetic plan"
        expanded
        editable
        actionLabel="Submit Anesthetic Plan"
        actionTestId="task-plan-complete"
        onToggle={vi.fn()}
        heightRatio={0.4}
        shortcutMaximized={false}
        onHeightRatioChange={vi.fn()}
        onToggleHeightPreset={vi.fn()}
      />,
    );

    const toggle = screen.getByRole("button", { name: "Anesthetic Plan" });
    expect(toggle.className).toContain("bottom-drawer-toggle--expanded");

    const footer = document.querySelector(
      ".plan-drawer-footer",
    ) as HTMLDivElement | null;
    expect(footer).toBeTruthy();
    expect(footer?.className).not.toContain("plan-drawer-footer--sticky");
    const actionRow = footer?.querySelector(
      ".plan-drawer-actions",
    ) as HTMLDivElement | null;
    expect(actionRow).toBeTruthy();
    expect(screen.getByTestId("task-plan-complete")).toBeInTheDocument();
  });

  it("shows a pending action label and disables the action button while pending", () => {
    render(
      <AnestheticPlanDrawer
        title="Anesthetic Plan"
        value="Draft anesthetic plan"
        expanded
        editable
        actionLabel="Submit Anesthetic Plan"
        actionPending
        actionPendingLabel="Submitting Anesthetic Plan"
        actionTestId="task-plan-complete"
        onToggle={vi.fn()}
        heightRatio={0.4}
        shortcutMaximized={false}
        onHeightRatioChange={vi.fn()}
        onToggleHeightPreset={vi.fn()}
      />,
    );

    const actionButton = screen.getByTestId("task-plan-complete");

    expect(actionButton).toHaveTextContent("Submitting Anesthetic Plan");
    expect(actionButton).toBeDisabled();
    expect(actionButton.closest(".plan-drawer-actions")).toHaveAttribute(
      "aria-busy",
      "true",
    );
  });

  it("falls back to the action label while disabling pending actions without a pending label", () => {
    render(
      <AnestheticPlanDrawer
        title="Anesthetic Plan"
        value="Draft anesthetic plan"
        expanded
        editable
        actionLabel="Submit Anesthetic Plan"
        actionPending
        actionTestId="task-plan-complete"
        onToggle={vi.fn()}
        heightRatio={0.4}
        shortcutMaximized={false}
        onHeightRatioChange={vi.fn()}
        onToggleHeightPreset={vi.fn()}
      />,
    );

    const actionButton = screen.getByTestId("task-plan-complete");

    expect(actionButton).toHaveTextContent("Submit Anesthetic Plan");
    expect(actionButton).toBeDisabled();
  });

  it("renders expanded editable content inside the shared stretch body contract", () => {
    const { container } = render(
      <AnestheticPlanDrawer
        title="Anesthetic Plan"
        value="Draft anesthetic plan"
        expanded
        editable
        actionLabel="Submit Anesthetic Plan"
        actionTestId="task-plan-complete"
        textareaTestId="task-plan-textarea"
        onToggle={vi.fn()}
        heightRatio={0.4}
        shortcutMaximized={false}
        onHeightRatioChange={vi.fn()}
        onToggleHeightPreset={vi.fn()}
      />,
    );

    const scrollBody = container.querySelector(
      ".plan-drawer-scroll-body",
    ) as HTMLDivElement | null;
    const textarea = screen.getByTestId("task-plan-textarea");

    expect(scrollBody).toBeTruthy();
    expect(textarea).toHaveClass("plan-drawer-textarea");
    expect(scrollBody?.contains(textarea)).toBe(true);
  });

  it("opens through registered workflow focus while keeping native Tab inside the drawer", async () => {
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
      configurable: true,
      value: vi.fn(),
    });

    function PriorWorkflowField() {
      const ref = useRef<HTMLInputElement | null>(null);
      const dataFocus = useWorkflowDataFocusField({
        elementRef: ref,
        fallbackOrder: 0,
        fieldId: "manual.section",
      });
      return (
        <input
          aria-label="Prior workflow field"
          ref={ref}
          onKeyDown={dataFocus.focusProps.onTabKeyDown}
        />
      );
    }

    function DrawerWorkflowHarness() {
      const [expanded, setExpanded] = useState(false);
      return (
        <WorkflowDataFocusProvider
          scope={{
            surface: "case-workflow",
            entityId: "CASE-1",
            view: "manual_chart_review",
          }}
        >
          <PriorWorkflowField />
          <AnestheticPlanDrawer
            title="Anesthetic Plan"
            value="Draft anesthetic plan"
            expanded={expanded}
            editable
            actionLabel="Submit Anesthetic Plan"
            actionTestId="task-plan-complete"
            textareaTestId="task-plan-textarea"
            onToggle={() => setExpanded((current) => !current)}
            dataFocusFieldId="manual_chart_review.plan"
            dataFocusFallbackOrder={10}
            heightRatio={0.4}
            shortcutMaximized={false}
            onHeightRatioChange={vi.fn()}
            onToggleHeightPreset={vi.fn()}
          />
        </WorkflowDataFocusProvider>
      );
    }

    render(<DrawerWorkflowHarness />);

    const priorField = screen.getByLabelText("Prior workflow field");
    priorField.focus();
    expect(fireEvent.keyDown(priorField, { key: "Tab" })).toBe(false);

    const textarea = await screen.findByTestId("task-plan-textarea");
    await waitFor(() => {
      expect(textarea).toHaveFocus();
    });
    expect(
      screen.getByRole("button", { name: "Anesthetic Plan" }),
    ).toHaveAttribute("aria-expanded", "true");

    expect(fireEvent.keyDown(textarea, { key: "Tab" })).toBe(true);
  });

  it("keeps routine local-save status out of the writing surface", () => {
    render(
      <AnestheticPlanDrawer
        title="Anesthetic Plan"
        value="Draft anesthetic plan"
        expanded
        editable
        textareaTestId="task-plan-textarea"
        onToggle={vi.fn()}
        heightRatio={0.4}
        shortcutMaximized={false}
        onHeightRatioChange={vi.fn()}
        onToggleHeightPreset={vi.fn()}
      />,
    );

    expect(screen.queryByTestId("plan-drawer-local-save-status")).not.toBeInTheDocument();
  });

  it("renders expanded readonly content inside the shared stretch body contract", () => {
    const { container } = render(
      <AnestheticPlanDrawer
        title="Anesthetic Plan"
        value="Saved anesthetic plan"
        expanded
        onToggle={vi.fn()}
        heightRatio={0.4}
        shortcutMaximized={false}
        onHeightRatioChange={vi.fn()}
        onToggleHeightPreset={vi.fn()}
      />,
    );

    const scrollBody = container.querySelector(
      ".plan-drawer-scroll-body",
    ) as HTMLDivElement | null;
    const readonlyBlock = container.querySelector(
      ".plan-drawer-readonly",
    ) as HTMLDivElement | null;

    expect(scrollBody).toBeTruthy();
    expect(readonlyBlock).toBeTruthy();
    expect(readonlyBlock?.className).toContain("readonly-block");
    expect(scrollBody?.contains(readonlyBlock)).toBe(true);
  });

  it("clamps the desired viewport height to the available container height", () => {
    expect(
      computeEffectivePlanDrawerContentHeight({
        ratio: 0.5,
        viewportHeight: 800,
        containerBottom: 500,
        drawerTop: 200,
        headerHeight: 20,
      }),
    ).toBe(248);
  });

  it("reclaims page-layout body height when expanding the footer drawer", () => {
    expect(
      computeEffectivePlanDrawerContentHeight({
        ratio: 0.5,
        viewportHeight: 800,
        containerBottom: 500,
        drawerTop: 420,
        headerHeight: 24,
        reclaimableBodyHeight: 240,
      }),
    ).toBe(264);
  });

  it("applies a per-instance effective content height when expanded", () => {
    const originalGetBoundingClientRect =
      HTMLElement.prototype.getBoundingClientRect;
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      function (this: HTMLElement) {
        if (this.classList.contains("page-layout-shell")) {
          return {
            x: 0,
            y: 0,
            width: 900,
            height: 500,
            top: 0,
            right: 900,
            bottom: 500,
            left: 0,
            toJSON: () => undefined,
          };
        }
        if (this.classList.contains("bottom-drawer-header")) {
          return {
            x: 0,
            y: 200,
            width: 900,
            height: 24,
            top: 200,
            right: 900,
            bottom: 224,
            left: 0,
            toJSON: () => undefined,
          };
        }
        if (this.classList.contains("plan-drawer")) {
          return {
            x: 0,
            y: 200,
            width: 900,
            height: 300,
            top: 200,
            right: 900,
            bottom: 500,
            left: 0,
            toJSON: () => undefined,
          };
        }
        return originalGetBoundingClientRect.call(this);
      },
    );

    const { container } = render(
      <div className="page-layout-shell">
        <AnestheticPlanDrawer
          title="Anesthetic Plan"
          value=""
          expanded
          onToggle={vi.fn()}
          heightRatio={0.4}
          shortcutMaximized={false}
          onHeightRatioChange={vi.fn()}
          onToggleHeightPreset={vi.fn()}
        />
      </div>,
    );

    expect(container.querySelector(".plan-drawer")).toHaveStyle({
      "--plan-drawer-effective-content-height": "244px",
    });
  });
});
