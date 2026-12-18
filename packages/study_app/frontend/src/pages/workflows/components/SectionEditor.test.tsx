import { useState } from "react";

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SectionEditor } from "./SectionEditor";
import { WorkflowDataFocusProvider } from "./shared/workflowDataFocus";
import { buildEmptySections } from "./workflowTypes";

const originalInnerWidth = window.innerWidth;
let surfaceWidth = 960;

function mockSurfaceWidth(width: number) {
  surfaceWidth = width;
}

function buildSections(initialValue = "") {
  const [firstSection] = buildEmptySections();
  return [
    {
      ...firstSection,
      entry: {
        value: initialValue,
        explicit_blank: false,
      },
    },
  ];
}

function ControlledSectionEditor(props: {
  dataFocusFieldPrefix?: string;
  initialValue?: string;
  invalidKeys?: string[];
}) {
  const [sections, setSections] = useState(() =>
    buildSections(props.initialValue),
  );

  return (
    <SectionEditor
      title="Manual Chart Review"
      sections={sections}
      onChange={setSections}
      invalidKeys={props.invalidKeys}
      dataFocusFieldPrefix={props.dataFocusFieldPrefix}
    />
  );
}

beforeEach(() => {
  surfaceWidth = 960;
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(
    function (this: HTMLElement) {
      return this.classList.contains("chart-review-table-responsive-boundary")
        ? surfaceWidth
        : 0;
    },
  );
});

afterEach(() => {
  Object.defineProperty(window, "innerWidth", {
    configurable: true,
    writable: true,
    value: originalInnerWidth,
  });
  vi.restoreAllMocks();
});

describe("SectionEditor", () => {
  it("renders a compact desktop blank column and restores cached text", () => {
    mockSurfaceWidth(960);
    render(<ControlledSectionEditor initialValue="Known details" />);

    const [section] = buildEmptySections();
    expect(
      screen.getByRole("columnheader", { name: "Blank" }),
    ).toBeInTheDocument();
    expect(
      screen.getByTestId(`section-editor-blank-cell-${section.key}`),
    ).toBeInTheDocument();
    expect(document.querySelector(".chart-review-mobile-card")).toBeNull();

    fireEvent.click(
      screen.getByTestId(`section-editor-blank-toggle-${section.key}`),
    );

    expect(
      screen.getByTestId(`section-editor-blank-toggle-${section.key}`),
    ).toHaveTextContent("Restore");
    expect(
      screen.getByTestId(`section-editor-textarea-${section.key}`),
    ).toBeDisabled();
    expect(
      screen.getByTestId(`section-editor-textarea-${section.key}`),
    ).toHaveValue("Intentionally Blank");

    fireEvent.click(
      screen.getByTestId(`section-editor-blank-toggle-${section.key}`),
    );

    expect(
      screen.getByTestId(`section-editor-blank-toggle-${section.key}`),
    ).toHaveTextContent("Blank");
    expect(
      screen.getByTestId(`section-editor-textarea-${section.key}`),
    ).not.toBeDisabled();
    expect(
      screen.getByTestId(`section-editor-textarea-${section.key}`),
    ).toHaveValue("Known details");
  });

  it("renders the blank toggle inline on mobile layouts", () => {
    mockSurfaceWidth(600);
    render(<ControlledSectionEditor initialValue="Known details" />);

    const [section] = buildEmptySections();
    expect(
      screen.queryByRole("columnheader", { name: "Section" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("columnheader", { name: "Manual Chart Review" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId("section-editor-blank-header"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId(`section-editor-blank-cell-${section.key}`),
    ).not.toBeInTheDocument();
    expect(document.querySelector(".chart-review-mobile-card")).toBeTruthy();
    expect(
      screen.getByTestId(`section-editor-blank-toggle-${section.key}`),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByTestId(`section-editor-blank-toggle-${section.key}`),
    );

    expect(
      screen.getByTestId(`section-editor-blank-toggle-${section.key}`),
    ).toHaveTextContent("Restore");
    expect(
      screen.getByTestId(`section-editor-textarea-${section.key}`),
    ).toBeDisabled();
  });

  it("preserves invalid state on the inline mobile blank toggle", () => {
    mockSurfaceWidth(600);
    const [section] = buildEmptySections();
    render(<ControlledSectionEditor invalidKeys={[section.key]} />);

    expect(
      screen.getByTestId(`section-editor-blank-toggle-${section.key}`),
    ).toHaveAttribute("aria-invalid", "true");
    expect(
      screen.getByTestId(`section-editor-textarea-${section.key}`),
    ).toHaveAttribute("aria-invalid", "true");
  });

  it("uses the shared desktop frozen-table renderer instead of percentage columns", async () => {
    mockSurfaceWidth(960);
    render(<ControlledSectionEditor initialValue="Known details" />);

    await waitFor(() => {
      expect(
        document.querySelector(".workflow-frozen-comparison-header"),
      ).toBeTruthy();
    });

    const editor = screen.getByTestId("section-editor-editable");
    expect(editor.querySelectorAll("col")).toHaveLength(0);
    const shell = editor.querySelector(
      ".workflow-frozen-comparison-shell",
    ) as HTMLDivElement;
    expect(shell.style.getPropertyValue("--workflow-frozen-left-width")).toBe(
      "140px",
    );
    expect(shell.style.getPropertyValue("--workflow-frozen-table-width")).toBe(
      "960px",
    );
    const headerTrack = editor.querySelector(
      ".workflow-frozen-comparison-header-track",
    ) as HTMLDivElement;
    expect(headerTrack.style.width).toBe("820px");
    const bodyRow = editor.querySelector(
      ".workflow-frozen-comparison-body-pane--right .workflow-frozen-comparison-row",
    ) as HTMLDivElement;
    expect(bodyRow.style.gridTemplateColumns).toBe("732px 88px");
  });

  it("moves focus between section textboxes and blank toggles with arrow keys", async () => {
    mockSurfaceWidth(960);
    render(<ControlledSectionEditor initialValue="Known details" />);

    const sections = buildEmptySections();
    const firstTextarea = screen.getByTestId(
      `section-editor-textarea-${sections[0].key}`,
    ) as HTMLTextAreaElement;
    const secondTextarea = screen.getByTestId(
      `section-editor-textarea-${sections[1].key}`,
    ) as HTMLTextAreaElement;
    const firstBlankToggle = screen.getByTestId(
      `section-editor-blank-toggle-${sections[0].key}`,
    );
    const secondBlankToggle = screen.getByTestId(
      `section-editor-blank-toggle-${sections[1].key}`,
    );

    firstTextarea.focus();
    firstTextarea.setSelectionRange(
      firstTextarea.value.length,
      firstTextarea.value.length,
    );
    fireEvent.keyDown(firstTextarea, { key: "ArrowRight" });

    await waitFor(() => expect(document.activeElement).toBe(firstBlankToggle));

    fireEvent.keyDown(firstBlankToggle, { key: "ArrowDown" });
    expect(document.activeElement).toBe(secondBlankToggle);

    fireEvent.keyDown(secondBlankToggle, { key: "ArrowLeft" });
    expect(document.activeElement).toBe(secondTextarea);

    fireEvent.keyDown(secondTextarea, { key: "ArrowUp" });
    expect(document.activeElement).toBe(firstTextarea);
  });

  it("keeps arrow keys inside multiline text until the caret reaches a navigation boundary", () => {
    mockSurfaceWidth(960);
    render(<ControlledSectionEditor initialValue={"Line one\nLine two"} />);

    const [section] = buildEmptySections();
    const textarea = screen.getByTestId(
      `section-editor-textarea-${section.key}`,
    ) as HTMLTextAreaElement;
    const blankToggle = screen.getByTestId(
      `section-editor-blank-toggle-${section.key}`,
    );

    textarea.focus();
    textarea.setSelectionRange(2, 2);
    fireEvent.keyDown(textarea, { key: "ArrowRight" });
    expect(document.activeElement).toBe(textarea);

    textarea.setSelectionRange("Line one".length, "Line one".length);
    fireEvent.keyDown(textarea, { key: "ArrowDown" });
    expect(document.activeElement).toBe(textarea);

    textarea.setSelectionRange(textarea.value.length, textarea.value.length);
    fireEvent.keyDown(textarea, { key: "ArrowRight" });
    expect(document.activeElement).toBe(blankToggle);
  });

  it("uses Tab to follow registered workflow field order without stealing text arrow keys", async () => {
    mockSurfaceWidth(960);
    render(
      <WorkflowDataFocusProvider
        scope={{
          surface: "case-workflow",
          entityId: "CASE-1",
          view: "manual_chart_review",
        }}
      >
        <ControlledSectionEditor
          dataFocusFieldPrefix="manual_chart_review.section"
          initialValue="Known details"
        />
      </WorkflowDataFocusProvider>,
    );

    const [section] = buildEmptySections();
    const textarea = screen.getByTestId(
      `section-editor-textarea-${section.key}`,
    ) as HTMLTextAreaElement;
    const blankToggle = screen.getByTestId(
      `section-editor-blank-toggle-${section.key}`,
    );

    textarea.focus();
    textarea.setSelectionRange(2, 2);
    expect(fireEvent.keyDown(textarea, { key: "ArrowRight" })).toBe(true);
    expect(textarea).toHaveFocus();

    expect(fireEvent.keyDown(textarea, { key: "Tab" })).toBe(false);
    await waitFor(() => {
      expect(blankToggle).toHaveFocus();
    });

    expect(fireEvent.keyDown(blankToggle, { key: "Tab", shiftKey: true })).toBe(
      false,
    );
    await waitFor(() => {
      expect(textarea).toHaveFocus();
    });
  });
});
