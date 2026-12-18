import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { type ReactNode, useRef } from "react";

import { StudyAppTabScopeProvider } from "../../../../../components/focus/StudyAppTabScope";
import {
  clearAllWorkflowDataFocusState,
  type WorkflowDataFocusScope,
  WorkflowDataFocusProvider,
  WorkflowDataFocusTabEntryPoint,
  useWorkflowDataFocus,
  useWorkflowDataFocusField,
} from "../workflowDataFocus";

const DEFAULT_SCOPE: WorkflowDataFocusScope = {
  surface: "task-detail",
  entityId: "TASK-1",
  view: "review",
};

function TestProvider({
  children,
  scope = DEFAULT_SCOPE,
}: {
  children: ReactNode;
  scope?: WorkflowDataFocusScope;
}) {
  return (
    <StudyAppTabScopeProvider
      collectPageRegionStops={false}
      scopeId="workflow-data-focus-test"
    >
      <WorkflowDataFocusProvider scope={scope}>
        {children}
      </WorkflowDataFocusProvider>
    </StudyAppTabScopeProvider>
  );
}

function FocusField({
  fieldId,
  fallbackOrder,
}: {
  fieldId: string;
  fallbackOrder: number;
}) {
  const ref = useRef<HTMLInputElement | null>(null);
  const { focusProps } = useWorkflowDataFocusField({
    elementRef: ref,
    fallbackOrder,
    fieldId,
  });

  return (
    <input
      aria-label={fieldId}
      ref={ref}
      onBlur={focusProps.onBlur}
      onChange={focusProps.onChange}
      onFocus={focusProps.onFocus}
      onKeyDown={focusProps.onKeyDown}
    />
  );
}

function TabOnlyFocusField({
  fieldId,
  fallbackOrder,
}: {
  fieldId: string;
  fallbackOrder: number;
}) {
  const ref = useRef<HTMLInputElement | null>(null);
  const { focusProps } = useWorkflowDataFocusField({
    elementRef: ref,
    fallbackOrder,
    fieldId,
  });

  return (
    <input
      aria-label={fieldId}
      ref={ref}
      onChange={focusProps.onChange}
      onFocus={focusProps.onFocus}
      onKeyDown={focusProps.onTabKeyDown}
    />
  );
}

function FocusControls() {
  const { focusFirst, focusLastEditedOrFirst, getLastEditedFieldId } =
    useWorkflowDataFocus();

  return (
    <>
      <button type="button" onClick={() => void focusLastEditedOrFirst()}>
        Focus next
      </button>
      <button type="button" onClick={() => void focusFirst()}>
        Focus first
      </button>
      <output aria-label="last-edited">{getLastEditedFieldId() ?? ""}</output>
    </>
  );
}

afterEach(() => {
  clearAllWorkflowDataFocusState();
});

describe("workflowDataFocus", () => {
  it("uses the first editable workflow field as the tab entry point", async () => {
    render(
      <TestProvider>
        <WorkflowDataFocusTabEntryPoint />
        <FocusField fieldId="Initial workflow field" fallbackOrder={10} />
      </TestProvider>,
    );

    fireEvent.keyDown(document, { key: "Tab" });

    await waitFor(() =>
      expect(screen.getByLabelText("Initial workflow field")).toHaveFocus(),
    );
  });

  it("uses the first workflow content action when no editable field is registered", async () => {
    render(
      <StudyAppTabScopeProvider scopeId="workflow-explicit-entry-fallback">
        <WorkflowDataFocusProvider scope={DEFAULT_SCOPE}>
          <WorkflowDataFocusTabEntryPoint />
          <section data-study-app-tab-region="page">
            <button type="button">Header Action</button>
            <div data-workflow-main-content="true">
              <div
                aria-label="Workflow body entry"
                data-workflow-tab-entry="true"
                tabIndex={-1}
              />
              <button type="button">Workflow Content Action</button>
            </div>
          </section>
        </WorkflowDataFocusProvider>
      </StudyAppTabScopeProvider>,
    );

    fireEvent.keyDown(document, { key: "Tab" });

    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Workflow Content Action" }),
      ).toHaveFocus(),
    );
  });

  it("uses an explicit workflow tab entry target when main content has no action", async () => {
    render(
      <StudyAppTabScopeProvider scopeId="workflow-explicit-entry-no-action-fallback">
        <WorkflowDataFocusProvider scope={DEFAULT_SCOPE}>
          <WorkflowDataFocusTabEntryPoint />
          <section data-study-app-tab-region="page">
            <button type="button">Header Action</button>
            <div data-workflow-main-content="true">
              <div
                aria-label="Workflow body entry"
                data-workflow-tab-entry="true"
                tabIndex={-1}
              >
                Read-only body copy.
              </div>
            </div>
          </section>
        </WorkflowDataFocusProvider>
      </StudyAppTabScopeProvider>,
    );

    fireEvent.keyDown(document, { key: "Tab" });

    await waitFor(() =>
      expect(screen.getByLabelText("Workflow body entry")).toHaveFocus(),
    );
  });

  it("uses workflow body content as the tab entry fallback when no explicit entry exists", async () => {
    render(
      <StudyAppTabScopeProvider scopeId="workflow-entry-fallback">
        <WorkflowDataFocusProvider scope={DEFAULT_SCOPE}>
          <WorkflowDataFocusTabEntryPoint />
          <section data-study-app-tab-region="page">
            <button type="button">Header Action</button>
            <div data-workflow-main-content="true">
              <button
                type="button"
                className="plan-drawer-resize-handle"
              >
                Resize
              </button>
              <button type="button" tabIndex={-1}>
                Hidden Skip
              </button>
              <button type="button">Workflow Content Action</button>
            </div>
          </section>
        </WorkflowDataFocusProvider>
      </StudyAppTabScopeProvider>,
    );

    fireEvent.keyDown(document, { key: "Tab" });

    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Workflow Content Action" }),
      ).toHaveFocus(),
    );
  });

  it("focuses the first registered field by fallback order when no field was edited", async () => {
    render(
      <TestProvider>
        <FocusField fieldId="plan" fallbackOrder={20} />
        <FocusField fieldId="history" fallbackOrder={10} />
        <FocusControls />
      </TestProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Focus next" }));

    await waitFor(() => {
      expect(screen.getByLabelText("history")).toHaveFocus();
    });
  });

  it("persists and restores the last edited field for the same surface entity and view", async () => {
    const { unmount } = render(
      <TestProvider>
        <FocusField fieldId="plan" fallbackOrder={20} />
        <FocusField fieldId="history" fallbackOrder={10} />
      </TestProvider>,
    );

    fireEvent.change(screen.getByLabelText("plan"), {
      target: { value: "Updated plan" },
    });
    unmount();

    render(
      <TestProvider>
        <FocusField fieldId="plan" fallbackOrder={20} />
        <FocusField fieldId="history" fallbackOrder={10} />
        <FocusControls />
      </TestProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Focus next" }));

    await waitFor(() => {
      expect(screen.getByLabelText("plan")).toHaveFocus();
    });
  });

  it("can explicitly focus the first registered field even when a later field was edited", async () => {
    const { unmount } = render(
      <TestProvider>
        <FocusField fieldId="first" fallbackOrder={10} />
        <FocusField fieldId="last-edited" fallbackOrder={20} />
      </TestProvider>,
    );

    fireEvent.change(screen.getByLabelText("last-edited"), {
      target: { value: "Updated" },
    });
    unmount();

    render(
      <TestProvider>
        <FocusField fieldId="first" fallbackOrder={10} />
        <FocusField fieldId="last-edited" fallbackOrder={20} />
        <FocusControls />
      </TestProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Focus first" }));

    await waitFor(() => {
      expect(screen.getByLabelText("first")).toHaveFocus();
    });
  });

  it("moves between registered fields with arrow keys in fallback order", async () => {
    render(
      <TestProvider>
        <FocusField fieldId="show-prompt" fallbackOrder={-300} />
        <FocusField fieldId="lookback" fallbackOrder={-200} />
        <FocusField fieldId="section" fallbackOrder={0} />
      </TestProvider>,
    );

    const showPrompt = screen.getByLabelText("show-prompt");
    showPrompt.focus();
    fireEvent.keyDown(showPrompt, { key: "ArrowDown" });

    await waitFor(() => {
      expect(screen.getByLabelText("lookback")).toHaveFocus();
    });

    fireEvent.keyDown(screen.getByLabelText("lookback"), { key: "ArrowRight" });

    await waitFor(() => {
      expect(screen.getByLabelText("section")).toHaveFocus();
    });

    fireEvent.keyDown(screen.getByLabelText("section"), { key: "ArrowLeft" });

    await waitFor(() => {
      expect(screen.getByLabelText("lookback")).toHaveFocus();
    });
  });

  it("moves to the next registered field with Tab", async () => {
    render(
      <TestProvider>
        <FocusField fieldId="preop-section-15" fallbackOrder={1500} />
        <FocusField fieldId="anesthetic-plan" fallbackOrder={1600} />
      </TestProvider>,
    );

    const preopSection = screen.getByLabelText("preop-section-15");
    preopSection.focus();
    const eventWasNotCanceled = fireEvent.keyDown(preopSection, { key: "Tab" });

    expect(eventWasNotCanceled).toBe(false);
    await waitFor(() => {
      expect(screen.getByLabelText("anesthetic-plan")).toHaveFocus();
    });
  });

  it("moves to the previous registered field with Shift+Tab", async () => {
    render(
      <TestProvider>
        <FocusField fieldId="preop-section-15" fallbackOrder={1500} />
        <FocusField fieldId="anesthetic-plan" fallbackOrder={1600} />
      </TestProvider>,
    );

    const anestheticPlan = screen.getByLabelText("anesthetic-plan");
    anestheticPlan.focus();
    const eventWasNotCanceled = fireEvent.keyDown(anestheticPlan, {
      key: "Tab",
      shiftKey: true,
    });

    expect(eventWasNotCanceled).toBe(false);
    await waitFor(() => {
      expect(screen.getByLabelText("preop-section-15")).toHaveFocus();
    });
  });

  it("wraps Tab at the last registered field through the shared tab scope", async () => {
    render(
      <TestProvider>
        <FocusField fieldId="preop-section-15" fallbackOrder={1500} />
        <FocusField fieldId="anesthetic-plan" fallbackOrder={1600} />
      </TestProvider>,
    );

    const anestheticPlan = screen.getByLabelText("anesthetic-plan");
    anestheticPlan.focus();
    const eventWasNotCanceled = fireEvent.keyDown(anestheticPlan, {
      key: "Tab",
    });

    expect(eventWasNotCanceled).toBe(false);
    await waitFor(() => {
      expect(screen.getByLabelText("preop-section-15")).toHaveFocus();
    });
  });

  it("wraps Shift+Tab at the first registered field through the shared tab scope", async () => {
    render(
      <TestProvider>
        <FocusField fieldId="preop-section-15" fallbackOrder={1500} />
        <FocusField fieldId="anesthetic-plan" fallbackOrder={1600} />
      </TestProvider>,
    );

    const preopSection = screen.getByLabelText("preop-section-15");
    preopSection.focus();
    const eventWasNotCanceled = fireEvent.keyDown(preopSection, {
      key: "Tab",
      shiftKey: true,
    });

    expect(eventWasNotCanceled).toBe(false);
    await waitFor(() => {
      expect(screen.getByLabelText("anesthetic-plan")).toHaveFocus();
    });
  });

  it("supports Tab-only ordered navigation without intercepting arrow keys", async () => {
    render(
      <TestProvider>
        <TabOnlyFocusField fieldId="first-text" fallbackOrder={10} />
        <TabOnlyFocusField fieldId="second-text" fallbackOrder={20} />
      </TestProvider>,
    );

    const firstText = screen.getByLabelText("first-text");
    firstText.focus();

    expect(fireEvent.keyDown(firstText, { key: "ArrowDown" })).toBe(true);
    expect(firstText).toHaveFocus();

    expect(fireEvent.keyDown(firstText, { key: "Tab" })).toBe(false);
    await waitFor(() => {
      expect(screen.getByLabelText("second-text")).toHaveFocus();
    });
  });

  it("invokes a custom focus action when Tab reaches a custom registration", async () => {
    const focusAction = vi.fn(() => true);

    function CustomFocusField() {
      useWorkflowDataFocusField({
        fallbackOrder: 1600,
        fieldId: "anesthetic-plan-drawer",
        focus: focusAction,
      });
      return null;
    }

    render(
      <TestProvider>
        <FocusField fieldId="preop-section-15" fallbackOrder={1500} />
        <CustomFocusField />
      </TestProvider>,
    );

    const preopSection = screen.getByLabelText("preop-section-15");
    preopSection.focus();
    fireEvent.keyDown(preopSection, { key: "Tab" });

    await waitFor(() => {
      expect(focusAction).toHaveBeenCalledTimes(1);
    });
  });

  it("cancels Tab synchronously when reaching an async custom focus registration", async () => {
    const focusAction = vi.fn(async () => true);

    function AsyncCustomFocusField() {
      useWorkflowDataFocusField({
        fallbackOrder: 1600,
        fieldId: "async-anesthetic-plan-drawer",
        focus: focusAction,
      });
      return null;
    }

    render(
      <TestProvider>
        <FocusField fieldId="preop-section-15" fallbackOrder={1500} />
        <AsyncCustomFocusField />
      </TestProvider>,
    );

    const preopSection = screen.getByLabelText("preop-section-15");
    preopSection.focus();
    const eventWasNotCanceled = fireEvent.keyDown(preopSection, { key: "Tab" });

    expect(eventWasNotCanceled).toBe(false);
    await waitFor(() => {
      expect(focusAction).toHaveBeenCalledTimes(1);
    });
  });

  it("scopes last edited field by view", async () => {
    const reviewScope = DEFAULT_SCOPE;
    const submitScope = { ...DEFAULT_SCOPE, view: "submit" };
    const { unmount } = render(
      <TestProvider scope={reviewScope}>
        <FocusField fieldId="plan" fallbackOrder={20} />
      </TestProvider>,
    );

    fireEvent.change(screen.getByLabelText("plan"), {
      target: { value: "Review plan" },
    });
    unmount();

    render(
      <TestProvider scope={submitScope}>
        <FocusField fieldId="plan" fallbackOrder={20} />
        <FocusControls />
      </TestProvider>,
    );

    expect(screen.getByLabelText("last-edited")).toHaveTextContent("");
  });

  it("keeps newly registered fields available when the same provider changes scope", async () => {
    const reviewScope = DEFAULT_SCOPE;
    const submitScope = { ...DEFAULT_SCOPE, view: "submit" };
    const { rerender } = render(
      <TestProvider scope={reviewScope}>
        <FocusField fieldId="review-plan" fallbackOrder={10} />
        <FocusControls />
      </TestProvider>,
    );

    rerender(
      <TestProvider scope={submitScope}>
        <FocusField fieldId="submit-plan" fallbackOrder={10} />
        <FocusControls />
      </TestProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Focus next" }));

    await waitFor(() => {
      expect(screen.getByLabelText("submit-plan")).toHaveFocus();
    });
  });

  it("falls back when the persisted field is stale or unmounted", async () => {
    function MarkStaleField() {
      const { markLastEdited } = useWorkflowDataFocus();
      return (
        <button type="button" onClick={() => markLastEdited("missing-field")}>
          Mark stale
        </button>
      );
    }

    const { unmount } = render(
      <TestProvider>
        <MarkStaleField />
      </TestProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Mark stale" }));
    unmount();

    render(
      <TestProvider>
        <FocusField fieldId="first-mounted" fallbackOrder={10} />
        <FocusControls />
      </TestProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Focus next" }));

    await waitFor(() => {
      expect(screen.getByLabelText("first-mounted")).toHaveFocus();
    });
  });

  it("uses custom focus actions before falling back to normal element focus", async () => {
    const focusAction = vi.fn(async () => true);

    function CustomFocusField() {
      useWorkflowDataFocusField({
        fallbackOrder: 5,
        fieldId: "drawer-plan",
        focus: focusAction,
      });
      return null;
    }

    render(
      <TestProvider>
        <CustomFocusField />
        <FocusField fieldId="fallback" fallbackOrder={10} />
        <FocusControls />
      </TestProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Focus next" }));

    await waitFor(() => {
      expect(focusAction).toHaveBeenCalledTimes(1);
    });
    expect(screen.getByLabelText("fallback")).not.toHaveFocus();
  });

  it("falls through when a custom focus action reports that focus did not happen", async () => {
    const focusAction = vi.fn(async () => false);

    function UnsuccessfulCustomFocusField() {
      useWorkflowDataFocusField({
        fallbackOrder: 5,
        fieldId: "closed-drawer-plan",
        focus: focusAction,
      });
      return null;
    }

    render(
      <TestProvider>
        <UnsuccessfulCustomFocusField />
        <FocusField fieldId="fallback" fallbackOrder={10} />
        <FocusControls />
      </TestProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Focus next" }));

    await waitFor(() => {
      expect(screen.getByLabelText("fallback")).toHaveFocus();
    });
  });

  it("does not remove a newer registration when an older duplicate unmounts", async () => {
    function DuplicateField({ label }: { label: string }) {
      const ref = useRef<HTMLInputElement | null>(null);
      useWorkflowDataFocusField({
        elementRef: ref,
        fallbackOrder: 10,
        fieldId: "duplicate",
      });
      return <input aria-label={label} ref={ref} />;
    }

    const { rerender } = render(
      <TestProvider>
        <DuplicateField key="old" label="old duplicate" />
        <DuplicateField key="new" label="new duplicate" />
        <FocusControls key="controls" />
      </TestProvider>,
    );

    rerender(
      <TestProvider>
        <DuplicateField key="new" label="new duplicate" />
        <FocusControls key="controls" />
      </TestProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Focus next" }));

    await waitFor(() => {
      expect(screen.getByLabelText("new duplicate")).toHaveFocus();
    });
  });
});
