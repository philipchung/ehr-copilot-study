import { useState } from "react";

import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  ChartReviewTable,
  ResponsiveChartReviewTable,
  type ChartReviewTableColumn,
  type ChartReviewTableRow,
  CHART_REVIEW_BLANK_ACTION_COLUMN_WIDTH,
  CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
  CHART_REVIEW_ROW_HEADER_WIDTH,
} from "./ChartReviewTable";

type DemoRow = {
  manual: string;
  chat: string;
  blankLabel: string;
};

const rows: ChartReviewTableRow<DemoRow>[] = [
  {
    key: "patient_info",
    label: "Patient Info",
    helpText: "Patient info help",
    data: {
      manual: "Manual patient summary",
      chat: "Chat patient summary",
      blankLabel: "Blank",
    },
  },
  {
    key: "indication",
    label: "Indication",
    helpText: "Indication help",
    data: {
      manual: "Manual indication summary",
      chat: "Chat indication summary",
      blankLabel: "Blank",
    },
  },
];

const columns: ChartReviewTableColumn<DemoRow>[] = [
  {
    key: "manual",
    header: "Manual Chart Review",
    kind: "text",
    width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
    renderDesktopCell: (row) => row.data.manual,
  },
  {
    key: "chat",
    header: "ChatEHR Chart Review",
    kind: "text",
    width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
    renderDesktopCell: (row) => row.data.chat,
  },
];

class ResizeObserverMock {
  static instances: ResizeObserverMock[] = [];

  constructor(public readonly callback: ResizeObserverCallback) {
    ResizeObserverMock.instances.push(this);
  }

  observe = vi.fn();
  disconnect = vi.fn();
}

function emitBoundaryResize(boundary: Element, width: number) {
  const observer = ResizeObserverMock.instances.find((candidate) =>
    candidate.observe.mock.calls.some(([target]) => target === boundary),
  );
  if (!observer) {
    throw new Error("Missing responsive boundary observer");
  }
  const entry = {
    target: boundary,
    contentBoxSize: [{ blockSize: 0, inlineSize: width }],
    contentRect: rect(0, 0, width, 0),
  } as unknown as ResizeObserverEntry;
  act(() => {
    observer.callback([entry], observer as unknown as ResizeObserver);
  });
}

const originalResizeObserver = globalThis.ResizeObserver;

function rect(x: number, y: number, width: number, height: number) {
  return {
    x,
    y,
    width,
    height,
    top: y,
    left: x,
    right: x + width,
    bottom: y + height,
    toJSON() {
      return {};
    },
  } as DOMRect;
}

function getPointerListener(
  spy: { mock: { calls: unknown[][] } },
  type: "pointermove" | "pointerup",
) {
  const listener = spy.mock.calls.find(
    ([eventType]) => eventType === type,
  )?.[1];
  if (typeof listener !== "function") {
    throw new Error(`Missing ${type} listener`);
  }
  return listener as (event: PointerEvent) => void;
}

describe("ChartReviewTable", () => {
  beforeEach(() => {
    ResizeObserverMock.instances = [];
    vi.stubGlobal("ResizeObserver", ResizeObserverMock);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    if (originalResizeObserver) {
      vi.stubGlobal("ResizeObserver", originalResizeObserver);
    } else {
      vi.unstubAllGlobals();
    }
  });

  it("keeps the responsive renderer pending before a valid width exists", () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(0);

    const { container } = render(
      <ResponsiveChartReviewTable
        ariaLabel="Responsive comparison"
        rows={rows}
        columns={columns}
      />,
    );

    expect(
      container.querySelector("[data-chart-review-renderer='pending']"),
    ).toBeInTheDocument();
    expect(
      screen.queryByLabelText("Responsive comparison"),
    ).not.toBeInTheDocument();
  });

  it.each([
    [719, "mobile-cards"],
    [720, "desktop-frozen"],
    [721, "desktop-frozen"],
  ] as const)("selects %s pixels as %s", (width, expectedRenderer) => {
    const { container } = render(
      <ResponsiveChartReviewTable
        ariaLabel="Responsive comparison"
        rows={rows}
        columns={columns}
      />,
    );
    const boundary = container.querySelector(
      ".chart-review-table-responsive-boundary",
    ) as HTMLDivElement;
    emitBoundaryResize(boundary, width);

    expect(
      container.querySelector(
        `[data-chart-review-renderer='${expectedRenderer}']`,
      ),
    ).toBeInTheDocument();
    expect(Boolean(container.querySelector(".chart-review-mobile-card"))).toBe(
      width < 720,
    );
  });

  it("stays in mobile-card mode after controlled field edits at 430 pixels", () => {
    function ControlledResponsiveTable() {
      const [value, setValue] = useState("Initial value");
      const editableRows: ChartReviewTableRow<{ value: string }>[] = [
        {
          key: "patient_info",
          label: "Patient Info",
          data: { value },
        },
      ];
      const editableColumns: ChartReviewTableColumn<{ value: string }>[] = [
        {
          key: "value",
          header: "Value",
          width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
          renderDesktopCell: (row) => (
            <textarea
              aria-label="Patient information"
              data-chart-review-focus-key="sections.patient_info.value"
              value={row.data.value}
              onChange={(event) => setValue(event.target.value)}
            />
          ),
        },
      ];
      return (
        <ResponsiveChartReviewTable
          ariaLabel="Responsive editor"
          rows={editableRows}
          columns={editableColumns}
        />
      );
    }

    const { container } = render(<ControlledResponsiveTable />);
    const boundary = container.querySelector(
      ".chart-review-table-responsive-boundary",
    ) as HTMLDivElement;
    emitBoundaryResize(boundary, 430);
    fireEvent.change(screen.getByLabelText("Patient information"), {
      target: { value: "Updated value" },
    });
    emitBoundaryResize(boundary, 430);

    expect(screen.getByLabelText("Patient information")).toHaveValue(
      "Updated value",
    );
    expect(
      container.querySelector("[data-chart-review-renderer='mobile-cards']"),
    ).toBeInTheDocument();
    expect(container.querySelector(".chart-review-table--desktop")).toBeNull();
  });

  it("restores exact focus, selection, and scroll after a renderer switch", () => {
    const focusRows: ChartReviewTableRow<{ value: string }>[] = [
      {
        key: "patient_info",
        label: "Patient Info",
        data: { value: "Selection value" },
      },
    ];
    const focusColumns: ChartReviewTableColumn<{ value: string }>[] = [
      {
        key: "value",
        header: "Value",
        width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
        renderDesktopCell: (row) => (
          <textarea
            aria-label="Focused value"
            data-chart-review-focus-key="sections.patient_info.value"
            defaultValue={row.data.value}
          />
        ),
      },
    ];

    const { container } = render(
      <div style={{ overflow: "auto" }}>
        <ResponsiveChartReviewTable
          ariaLabel="Responsive focus editor"
          rows={focusRows}
          columns={focusColumns}
        />
      </div>,
    );
    const scrollElement = container.firstElementChild as HTMLDivElement;
    const boundary = container.querySelector(
      ".chart-review-table-responsive-boundary",
    ) as HTMLDivElement;
    emitBoundaryResize(boundary, 721);
    scrollElement.scrollTop = 126;
    scrollElement.scrollLeft = 18;
    const originalTextarea = screen.getByLabelText(
      "Focused value",
    ) as HTMLTextAreaElement;
    originalTextarea.focus();
    originalTextarea.setSelectionRange(2, 9, "backward");

    emitBoundaryResize(boundary, 719);

    const restoredTextarea = screen.getByLabelText(
      "Focused value",
    ) as HTMLTextAreaElement;
    expect(restoredTextarea).not.toBe(originalTextarea);
    expect(restoredTextarea).toHaveFocus();
    expect(restoredTextarea.selectionStart).toBe(2);
    expect(restoredTextarea.selectionEnd).toBe(9);
    expect(restoredTextarea.selectionDirection).toBe("backward");
    expect(scrollElement.scrollTop).toBe(126);
    expect(scrollElement.scrollLeft).toBe(18);
    expect(boundary).toHaveAttribute(
      "data-chart-review-renderer",
      "mobile-cards",
    );
  });

  it("restores focus to the same section help control after a renderer switch", () => {
    const { container } = render(
      <ResponsiveChartReviewTable
        ariaLabel="Responsive help table"
        rows={rows}
        columns={columns}
      />,
    );
    const boundary = container.querySelector(
      ".chart-review-table-responsive-boundary",
    ) as HTMLDivElement;
    emitBoundaryResize(boundary, 721);
    const originalHelp = screen.getByRole("button", {
      name: "Patient Info section help",
    });
    originalHelp.focus();

    emitBoundaryResize(boundary, 719);

    const restoredHelp = screen.getByRole("button", {
      name: "Patient Info section help",
    });
    expect(restoredHelp).not.toBe(originalHelp);
    expect(restoredHelp).toHaveFocus();
    expect(restoredHelp.closest("[data-chart-review-focus-key]")).toHaveAttribute(
      "data-chart-review-focus-key",
      "rows.patient_info.section-help",
    );
  });

  it("keeps a focused control at its visible offset in a many-row and many-column switch", () => {
    const manyRows: ChartReviewTableRow<{ value: string }>[] = Array.from(
      { length: 12 },
      (_, index) => ({
        key: `section_${index}`,
        label: `Section ${index}`,
        data: { value: `Value ${index}` },
      }),
    );
    const manyColumns: ChartReviewTableColumn<{ value: string }>[] = Array.from(
      { length: 3 },
      (_, columnIndex) => ({
        key: `value_${columnIndex}`,
        header: `Value ${columnIndex}`,
        width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
        renderDesktopCell: (row) => (
          <textarea
            aria-label={`Notes ${row.key} column_${columnIndex}`}
            data-chart-review-focus-key={`rows.${row.key}.notes.${columnIndex}`}
            defaultValue={row.data.value}
          />
        ),
      }),
    );
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      function (this: HTMLElement) {
        if (this.classList.contains("responsive-scroll-test")) {
          return rect(0, 20, 700, 200);
        }
        if (this.getAttribute("aria-label") === "Notes section_10 column_2") {
          const scrollElement = this.closest(
            ".responsive-scroll-test",
          ) as HTMLDivElement;
          const contentTop = this.closest(".chart-review-table--mobile")
            ? 226
            : 700;
          const contentLeft = this.closest(".chart-review-table--mobile")
            ? 360
            : 580;
          return rect(
            contentLeft - scrollElement.scrollLeft,
            20 + contentTop - scrollElement.scrollTop,
            300,
            40,
          );
        }
        return rect(0, 0, 0, 0);
      },
    );

    const { container } = render(
      <div className="responsive-scroll-test" style={{ overflow: "auto" }}>
        <ResponsiveChartReviewTable
          ariaLabel="Many-row responsive table"
          rows={manyRows}
          columns={manyColumns}
        />
      </div>,
    );
    const scrollElement = container.firstElementChild as HTMLDivElement;
    Object.defineProperties(scrollElement, {
      clientWidth: { configurable: true, value: 700 },
      clientHeight: { configurable: true, value: 200 },
      scrollWidth: { configurable: true, value: 1_000 },
      scrollHeight: { configurable: true, value: 1_000 },
    });
    const boundary = container.querySelector(
      ".chart-review-table-responsive-boundary",
    ) as HTMLDivElement;
    emitBoundaryResize(boundary, 719);
    scrollElement.scrollTop = 126;
    scrollElement.scrollLeft = 40;
    const originalControl = screen.getByLabelText(
      "Notes section_10 column_2",
    );
    originalControl.focus();
    expect(originalControl.getBoundingClientRect().top - 20).toBe(100);
    expect(originalControl.getBoundingClientRect().left).toBe(320);

    emitBoundaryResize(boundary, 721);

    const restoredControl = screen.getByLabelText(
      "Notes section_10 column_2",
    );
    expect(restoredControl).toHaveFocus();
    expect(scrollElement.scrollTop).toBe(600);
    expect(scrollElement.scrollLeft).toBe(260);
    expect(restoredControl.getBoundingClientRect().top - 20).toBe(100);
    expect(restoredControl.getBoundingClientRect().left).toBe(320);
  });

  it.each(["desktop-frozen", "mobile-cards"] as const)(
    "preserves native assessment keys only when opted out in %s",
    (renderer) => {
      const renderControls = (native: boolean) => (
        <ChartReviewTable
          ariaLabel="Keyboard assessment"
          rows={rows.slice(0, 1)}
          renderer={renderer}
          columns={[
            {
              key: "assessment", header: "Assessment", width: { initialPx: 360, minPx: 300 },
              renderDesktopCell: () => <div data-chart-review-native-keys={native ? "true" : undefined}>
                <select aria-label="Grade" defaultValue="0"><option value="0">Zero</option><option value="1">One</option></select>
                <input type="radio" aria-label="Helpful" name="assessment" />
              </div>,
            },
            {
              key: "next", header: "Next", width: { initialPx: 300, minPx: 200 },
              renderDesktopCell: () => <button>Next cell</button>,
            },
          ]}
        />
      );
      const { rerender } = render(renderControls(true));
      for (const control of [screen.getByRole("combobox"), screen.getByRole("radio")]) {
        control.focus();
        expect(fireEvent.keyDown(control, { key: "ArrowRight" })).toBe(true);
        expect(control).toHaveFocus();
      }
      rerender(renderControls(false));
      const grade = screen.getByRole("combobox");
      grade.focus();
      expect(fireEvent.keyDown(grade, { key: "ArrowRight" })).toBe(false);
      expect(screen.getByRole("button", { name: "Next cell" })).toHaveFocus();
    },
  );

  it("renders the shared desktop frozen-table contract with section labels and resize handles", () => {
    render(
      <ChartReviewTable
        ariaLabel="Manual Chart Review vs ChatEHR Chart Review"
        className="comparison-table"
        rows={rows}
        columns={columns}
        rowHeaderWidth={CHART_REVIEW_ROW_HEADER_WIDTH}
        renderer="desktop-frozen"
      />,
    );

    expect(
      screen.getByRole("table", {
        name: "Manual Chart Review vs ChatEHR Chart Review",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "Section" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "Manual Chart Review" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("rowheader", { name: "Patient Info" }),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText("Patient Info section help"),
    ).toBeInTheDocument();
    expect(screen.getByText("Manual patient summary")).toBeInTheDocument();

    const table = document.querySelector(
      ".workflow-frozen-comparison-table",
    ) as HTMLDivElement;
    const shell = document.querySelector(
      ".workflow-frozen-comparison-shell",
    ) as HTMLDivElement;
    expect(table.style.getPropertyValue("--workflow-frozen-table-width")).toBe(
      "1020px",
    );
    expect(shell.style.getPropertyValue("--workflow-frozen-table-width")).toBe(
      "1020px",
    );

    const boundaryHandle = screen.getByLabelText("Resize Section column");
    expect(boundaryHandle).toBeInTheDocument();
    expect(boundaryHandle).toHaveAttribute("tabindex", "-1");
    expect(
      screen.getByLabelText("Resize ChatEHR Chart Review column"),
    ).toHaveAttribute("tabindex", "-1");
  });

  it("exposes one accessible row for each logical desktop row", () => {
    render(
      <ChartReviewTable
        ariaLabel="Accessible comparison"
        rows={rows}
        columns={columns}
        renderer="desktop-frozen"
      />,
    );

    screen.getByRole("table", { name: "Accessible comparison" });
    const accessibleRows = screen.getAllByRole("row");
    expect(accessibleRows).toHaveLength(3);

    const headerRow = accessibleRows[0] as HTMLElement;
    const ownedHeaderIds = headerRow.getAttribute("aria-owns")?.split(" ") ?? [];
    expect(ownedHeaderIds).toHaveLength(columns.length);
    expect(
      ownedHeaderIds.map((id) => document.getElementById(id)?.textContent),
    ).toEqual(["Manual Chart Review", "ChatEHR Chart Review"]);

    for (const [rowIndex, row] of rows.entries()) {
      const rowHeader = screen.getByRole("rowheader", { name: row.label });
      const logicalRow = rowHeader.closest('[role="row"]') as HTMLElement;
      expect(logicalRow).toBe(accessibleRows[rowIndex + 1]);
      expect(rowHeader).toContainElement(
        screen.getByRole("button", { name: `${row.label} section help` }),
      );

      const ownedCellIds = logicalRow.getAttribute("aria-owns")?.split(" ") ?? [];
      expect(ownedCellIds).toHaveLength(columns.length);
      expect(
        ownedCellIds.map((id) =>
          document.getElementById(id)?.getAttribute("role"),
        ),
      ).toEqual(["cell", "cell"]);
    }
  });

  it("skips fieldset-disabled controls and preserves an arrow key without a target", () => {
    const navigationColumns = (
      includeEnabledTarget: boolean,
    ): ChartReviewTableColumn<DemoRow>[] => [
      {
        key: "start",
        header: "Start",
        width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
        renderDesktopCell: () => <button type="button">Start control</button>,
      },
      {
        key: "disabled",
        header: "Disabled",
        width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
        renderDesktopCell: () => (
          <fieldset disabled>
            <button type="button">Disabled target</button>
          </fieldset>
        ),
      },
      ...(includeEnabledTarget
        ? [
            {
              key: "enabled",
              header: "Enabled",
              width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
              renderDesktopCell: () => (
                <button type="button">Enabled target</button>
              ),
            } satisfies ChartReviewTableColumn<DemoRow>,
          ]
        : []),
    ];
    const renderTable = (includeEnabledTarget: boolean) => (
      <ChartReviewTable
        ariaLabel="Disabled navigation"
        rows={rows.slice(0, 1)}
        columns={navigationColumns(includeEnabledTarget)}
        renderer="desktop-frozen"
      />
    );
    const { rerender } = render(renderTable(true));
    const startControl = screen.getByRole("button", { name: "Start control" });

    startControl.focus();
    expect(fireEvent.keyDown(startControl, { key: "ArrowRight" })).toBe(false);
    expect(screen.getByRole("button", { name: "Enabled target" })).toHaveFocus();
    expect(
      screen.getByRole("button", { name: "Disabled target" }),
    ).not.toHaveFocus();

    rerender(renderTable(false));
    const remainingStartControl = screen.getByRole("button", {
      name: "Start control",
    });
    remainingStartControl.focus();
    expect(
      fireEvent.keyDown(remainingStartControl, { key: "ArrowRight" }),
    ).toBe(true);
    expect(remainingStartControl).toHaveFocus();
  });

  it("keeps a disabled fieldset's first legend control in keyboard navigation", () => {
    const legendColumns: ChartReviewTableColumn<DemoRow>[] = [
      {
        key: "start",
        header: "Start",
        width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
        renderDesktopCell: () => <button type="button">Start control</button>,
      },
      {
        key: "fieldset",
        header: "Fieldset",
        width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
        renderDesktopCell: () => (
          <fieldset disabled>
            <legend>
              Scale <button type="button">Scale help</button>
            </legend>
            <button type="button">Disabled grade</button>
          </fieldset>
        ),
      },
    ];
    render(
      <ChartReviewTable
        ariaLabel="Legend navigation"
        rows={rows.slice(0, 1)}
        columns={legendColumns}
        renderer="desktop-frozen"
      />,
    );
    const startControl = screen.getByRole("button", { name: "Start control" });

    startControl.focus();
    fireEvent.keyDown(startControl, { key: "ArrowRight" });

    expect(screen.getByRole("button", { name: "Scale help" })).toHaveFocus();
    expect(screen.getByRole("button", { name: "Disabled grade" })).toBeDisabled();
  });

  it("applies an outer disabled fieldset to an inner legend control", () => {
    const nestedColumns: ChartReviewTableColumn<DemoRow>[] = [
      {
        key: "start",
        header: "Start",
        width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
        renderDesktopCell: () => <button type="button">Start control</button>,
      },
      {
        key: "nested",
        header: "Nested fieldsets",
        width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
        renderDesktopCell: () => (
          <fieldset disabled>
            <legend>Outer scale</legend>
            <fieldset disabled>
              <legend>
                Inner scale <button type="button">Inner scale help</button>
              </legend>
            </fieldset>
          </fieldset>
        ),
      },
      {
        key: "enabled",
        header: "Enabled",
        width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
        renderDesktopCell: () => <button type="button">Enabled target</button>,
      },
    ];
    render(
      <ChartReviewTable
        ariaLabel="Nested fieldset navigation"
        rows={rows.slice(0, 1)}
        columns={nestedColumns}
        renderer="desktop-frozen"
      />,
    );
    const startControl = screen.getByRole("button", { name: "Start control" });

    startControl.focus();
    fireEvent.keyDown(startControl, { key: "ArrowRight" });

    expect(screen.getByRole("button", { name: "Inner scale help" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Enabled target" })).toHaveFocus();
  });

  it("resizes only the column before a dragged spreadsheet boundary", () => {
    const { container } = render(
      <ChartReviewTable
        ariaLabel="Manual Chart Review vs ChatEHR Chart Review"
        rows={rows}
        columns={columns}
        rowHeaderWidth={CHART_REVIEW_ROW_HEADER_WIDTH}
        renderer="desktop-frozen"
      />,
    );
    const addEventListenerSpy = vi.spyOn(window, "addEventListener");

    fireEvent.pointerDown(
      screen.getByLabelText("Resize Manual Chart Review column"),
      {
        clientX: 100,
        pointerId: 7,
      },
    );
    act(() => {
      getPointerListener(
        addEventListenerSpy,
        "pointermove",
      )({
        clientX: 160,
        pointerId: 7,
      } as PointerEvent);
    });

    const rightHeaderTrack = container.querySelector(
      ".workflow-frozen-comparison-header-track",
    ) as HTMLDivElement;
    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("500px 440px");
    expect(rightHeaderTrack.style.width).toBe("940px");
  });

  it("keeps a manual resize when parent rerenders recreate equivalent column definitions", () => {
    const buildColumns = (): ChartReviewTableColumn<DemoRow>[] =>
      columns.map((column) => ({ ...column }));
    const { container, rerender } = render(
      <ChartReviewTable
        ariaLabel="Manual Chart Review vs ChatEHR Chart Review"
        rows={rows}
        columns={buildColumns()}
        rowHeaderWidth={CHART_REVIEW_ROW_HEADER_WIDTH}
        renderer="desktop-frozen"
      />,
    );

    const manualResizeHandle = screen.getByLabelText(
      "Resize Manual Chart Review column",
    );
    manualResizeHandle.focus();
    expect(manualResizeHandle).toHaveFocus();
    fireEvent.keyDown(manualResizeHandle, {
      key: "ArrowRight",
    });

    const rightHeaderTrack = container.querySelector(
      ".workflow-frozen-comparison-header-track",
    ) as HTMLDivElement;
    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("464px 440px");

    rerender(
      <ChartReviewTable
        ariaLabel="Manual Chart Review vs ChatEHR Chart Review"
        rows={rows}
        columns={buildColumns()}
        rowHeaderWidth={CHART_REVIEW_ROW_HEADER_WIDTH}
        renderer="desktop-frozen"
      />,
    );

    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("464px 440px");
  });

  it("resets manual grow widths when column grow factors change", () => {
    const buildColumns = (
      manualGrow: number,
    ): ChartReviewTableColumn<DemoRow>[] => [
      {
        ...columns[0],
        grow: manualGrow,
      },
      {
        ...columns[1],
        grow: 1,
      },
    ];
    const { container, rerender } = render(
      <ChartReviewTable
        ariaLabel="Manual Chart Review vs ChatEHR Chart Review"
        rows={rows}
        columns={buildColumns(1)}
        rowHeaderWidth={CHART_REVIEW_ROW_HEADER_WIDTH}
        renderer="desktop-frozen"
        availableWidthPx={1200}
      />,
    );

    const rightHeaderTrack = container.querySelector(
      ".workflow-frozen-comparison-header-track",
    ) as HTMLDivElement;
    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("530px 530px");

    fireEvent.keyDown(
      screen.getByLabelText("Resize Manual Chart Review column"),
      {
        key: "ArrowRight",
      },
    );
    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("554px 530px");

    rerender(
      <ChartReviewTable
        ariaLabel="Manual Chart Review vs ChatEHR Chart Review"
        rows={rows}
        columns={buildColumns(2)}
        rowHeaderWidth={CHART_REVIEW_ROW_HEADER_WIDTH}
        renderer="desktop-frozen"
        availableWidthPx={1200}
      />,
    );

    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("560px 500px");
  });

  it("distributes grow width without exceeding column maxPx", () => {
    const cappedComparisonWidth = {
      ...CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
      maxPx: 500,
    };
    const { container } = render(
      <ChartReviewTable
        ariaLabel="Manual Chart Review vs ChatEHR Chart Review"
        rows={rows}
        columns={[
          {
            ...columns[0],
            width: cappedComparisonWidth,
            grow: 1,
          },
          {
            ...columns[1],
            grow: 1,
          },
        ]}
        rowHeaderWidth={CHART_REVIEW_ROW_HEADER_WIDTH}
        renderer="desktop-frozen"
        availableWidthPx={1200}
      />,
    );

    const rightHeaderTrack = container.querySelector(
      ".workflow-frozen-comparison-header-track",
    ) as HTMLDivElement;
    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("500px 560px");
    expect(rightHeaderTrack.style.width).toBe("1060px");
  });

  it("resizes from rendered grow widths without changing later columns", () => {
    const { container } = render(
      <ChartReviewTable
        ariaLabel="Manual Chart Review"
        rows={rows}
        columns={[
          {
            key: "manual",
            header: "Manual Chart Review",
            kind: "text",
            width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
            grow: 1,
            renderDesktopCell: (row) => row.data.manual,
          },
          {
            key: "blank",
            header: "Blank",
            kind: "action",
            width: CHART_REVIEW_BLANK_ACTION_COLUMN_WIDTH,
            renderDesktopCell: (row) => row.data.blankLabel,
          },
        ]}
        rowHeaderWidth={CHART_REVIEW_ROW_HEADER_WIDTH}
        renderer="desktop-frozen"
        availableWidthPx={1000}
      />,
    );
    const rightHeaderTrack = container.querySelector(
      ".workflow-frozen-comparison-header-track",
    ) as HTMLDivElement;
    const shell = container.querySelector(
      ".workflow-frozen-comparison-shell",
    ) as HTMLDivElement;
    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("772px 88px");

    const addEventListenerSpy = vi.spyOn(window, "addEventListener");
    fireEvent.pointerDown(
      screen.getByLabelText("Resize Manual Chart Review column"),
      {
        clientX: 100,
        pointerId: 8,
      },
    );
    act(() => {
      getPointerListener(
        addEventListenerSpy,
        "pointermove",
      )({
        clientX: 40,
        pointerId: 8,
      } as PointerEvent);
    });

    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("712px 88px");
    expect(rightHeaderTrack.style.width).toBe("800px");
    expect(shell.style.getPropertyValue("--workflow-frozen-table-width")).toBe(
      "940px",
    );
    expect(screen.getByLabelText("Resize Blank column")).toHaveClass(
      "column-resize-handle-terminal",
    );
  });

  it("freezes manual widths instead of refilling when available width changes", () => {
    const buildTable = (availableWidthPx: number) => (
      <ChartReviewTable
        ariaLabel="Manual Chart Review"
        rows={rows}
        columns={[
          {
            key: "manual",
            header: "Manual Chart Review",
            kind: "text",
            width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
            grow: 1,
            renderDesktopCell: (row) => row.data.manual,
          },
          {
            key: "blank",
            header: "Blank",
            kind: "action",
            width: CHART_REVIEW_BLANK_ACTION_COLUMN_WIDTH,
            renderDesktopCell: (row) => row.data.blankLabel,
          },
        ]}
        rowHeaderWidth={CHART_REVIEW_ROW_HEADER_WIDTH}
        renderer="desktop-frozen"
        availableWidthPx={availableWidthPx}
      />
    );
    const { container, rerender } = render(buildTable(1000));
    const rightHeaderTrack = container.querySelector(
      ".workflow-frozen-comparison-header-track",
    ) as HTMLDivElement;
    const shell = container.querySelector(
      ".workflow-frozen-comparison-shell",
    ) as HTMLDivElement;

    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("772px 88px");
    expect(shell.style.getPropertyValue("--workflow-frozen-table-width")).toBe(
      "1000px",
    );

    fireEvent.keyDown(
      screen.getByLabelText("Resize Manual Chart Review column"),
      {
        key: "ArrowLeft",
      },
    );

    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("748px 88px");
    expect(rightHeaderTrack.style.width).toBe("836px");
    expect(shell.style.getPropertyValue("--workflow-frozen-table-width")).toBe(
      "976px",
    );

    rerender(buildTable(1300));

    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("748px 88px");
    expect(rightHeaderTrack.style.width).toBe("836px");
    expect(shell.style.getPropertyValue("--workflow-frozen-table-width")).toBe(
      "976px",
    );
  });

  it("resizes the compact Blank terminal column without changing earlier columns", () => {
    const { container } = render(
      <ChartReviewTable
        ariaLabel="Manual Chart Review"
        rows={rows}
        columns={[
          {
            key: "manual",
            header: "Manual Chart Review",
            kind: "text",
            width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
            grow: 1,
            renderDesktopCell: (row) => row.data.manual,
          },
          {
            key: "blank",
            header: "Blank",
            kind: "action",
            width: CHART_REVIEW_BLANK_ACTION_COLUMN_WIDTH,
            renderDesktopCell: (row) => row.data.blankLabel,
          },
        ]}
        rowHeaderWidth={CHART_REVIEW_ROW_HEADER_WIDTH}
        renderer="desktop-frozen"
        availableWidthPx={1000}
      />,
    );
    const addEventListenerSpy = vi.spyOn(window, "addEventListener");
    const rightHeaderTrack = container.querySelector(
      ".workflow-frozen-comparison-header-track",
    ) as HTMLDivElement;
    const shell = container.querySelector(
      ".workflow-frozen-comparison-shell",
    ) as HTMLDivElement;
    const blankHandle = screen.getByLabelText("Resize Blank column");

    expect(blankHandle).toHaveClass("column-resize-handle-terminal");
    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("772px 88px");

    fireEvent.pointerDown(blankHandle, {
      clientX: 100,
      pointerId: 10,
    });
    act(() => {
      getPointerListener(
        addEventListenerSpy,
        "pointermove",
      )({
        clientX: 210,
        pointerId: 10,
      } as PointerEvent);
    });

    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("772px 160px");
    expect(rightHeaderTrack.style.width).toBe("932px");
    expect(shell.style.getPropertyValue("--workflow-frozen-table-width")).toBe(
      "1072px",
    );
  });

  it("grows the frozen shell when a flexible column is widened past the measured surface", () => {
    const { container } = render(
      <ChartReviewTable
        ariaLabel="Manual Chart Review"
        rows={rows}
        columns={[
          {
            key: "manual",
            header: "Manual Chart Review",
            kind: "text",
            width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
            grow: 1,
            renderDesktopCell: (row) => row.data.manual,
          },
          {
            key: "blank",
            header: "Blank",
            kind: "action",
            width: CHART_REVIEW_BLANK_ACTION_COLUMN_WIDTH,
            renderDesktopCell: (row) => row.data.blankLabel,
          },
        ]}
        rowHeaderWidth={CHART_REVIEW_ROW_HEADER_WIDTH}
        renderer="desktop-frozen"
        availableWidthPx={1000}
      />,
    );

    const scrollFrame = container.querySelector(
      ".workflow-frozen-comparison-scroll-frame",
    ) as HTMLDivElement;
    const shell = container.querySelector(
      ".workflow-frozen-comparison-shell",
    ) as HTMLDivElement;
    const rightHeaderTrack = container.querySelector(
      ".workflow-frozen-comparison-header-track",
    ) as HTMLDivElement;
    const rightBodyTrack = container.querySelector(
      ".workflow-frozen-comparison-body-track",
    ) as HTMLDivElement;

    expect(scrollFrame).toBeTruthy();
    expect(shell.style.getPropertyValue("--workflow-frozen-table-width")).toBe(
      "1000px",
    );

    fireEvent.keyDown(
      screen.getByLabelText("Resize Manual Chart Review column"),
      {
        key: "ArrowRight",
      },
    );

    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("796px 88px");
    expect(rightHeaderTrack.style.width).toBe("884px");
    expect(rightBodyTrack.style.width).toBe("884px");
    expect(shell.style.getPropertyValue("--workflow-frozen-table-width")).toBe(
      "1024px",
    );
  });

  it("resizes the rightmost flexible column from its terminal boundary", () => {
    const { container } = render(
      <ChartReviewTable
        ariaLabel="Manual Chart Review vs ChatEHR Chart Review"
        rows={rows}
        columns={columns}
        rowHeaderWidth={CHART_REVIEW_ROW_HEADER_WIDTH}
        renderer="desktop-frozen"
      />,
    );
    const addEventListenerSpy = vi.spyOn(window, "addEventListener");
    const terminalHandle = screen.getByLabelText(
      "Resize ChatEHR Chart Review column",
    );

    expect(terminalHandle).toHaveClass("column-resize-handle-terminal");
    fireEvent.pointerDown(terminalHandle, {
      clientX: 100,
      pointerId: 9,
    });
    act(() => {
      getPointerListener(
        addEventListenerSpy,
        "pointermove",
      )({
        clientX: 130,
        pointerId: 9,
      } as PointerEvent);
    });

    const rightHeaderTrack = container.querySelector(
      ".workflow-frozen-comparison-header-track",
    ) as HTMLDivElement;
    expect(rightHeaderTrack.style.gridTemplateColumns).toBe("440px 470px");
    expect(rightHeaderTrack.style.width).toBe("910px");
  });

  it("synchronizes row heights in the shared desktop renderer", async () => {
    const originalGetBoundingClientRect =
      HTMLElement.prototype.getBoundingClientRect;
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      function (this: HTMLElement) {
        if (this.classList.contains("workflow-frozen-comparison-row")) {
          if (
            this.closest(".workflow-frozen-comparison-body-pane--left") &&
            this.textContent?.includes("Patient Info")
          ) {
            return {
              x: 0,
              y: 0,
              width: 180,
              height: 40,
              top: 0,
              left: 0,
              right: 180,
              bottom: 40,
              toJSON() {
                return {};
              },
            } as DOMRect;
          }
          if (
            this.closest(".workflow-frozen-comparison-body-pane--right") &&
            this.textContent?.includes("Manual patient summary")
          ) {
            return {
              x: 0,
              y: 0,
              width: 880,
              height: 96,
              top: 0,
              left: 0,
              right: 880,
              bottom: 96,
              toJSON() {
                return {};
              },
            } as DOMRect;
          }
        }
        return originalGetBoundingClientRect.call(this);
      },
    );

    render(
      <ChartReviewTable
        ariaLabel="Manual Chart Review vs ChatEHR Chart Review"
        rows={rows}
        columns={columns}
        renderer="desktop-frozen"
      />,
    );

    const observer = ResizeObserverMock.instances.at(-1);
    observer?.callback([], observer as unknown as ResizeObserver);

    const leftRow = document.querySelector(
      ".workflow-frozen-comparison-body-pane--left .workflow-frozen-comparison-row",
    ) as HTMLDivElement;
    const rightRow = document.querySelector(
      ".workflow-frozen-comparison-body-pane--right .workflow-frozen-comparison-row",
    ) as HTMLDivElement;

    await waitFor(() => {
      expect(leftRow.style.height).toBe("96px");
      expect(rightRow.style.height).toBe("96px");
    });
  });

  it("allows synchronized row heights to shrink after wider columns reduce wrapping", async () => {
    let rightRowHeight = 160;
    const originalGetBoundingClientRect =
      HTMLElement.prototype.getBoundingClientRect;
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      function (this: HTMLElement) {
        if (this.classList.contains("workflow-frozen-comparison-row")) {
          if (this.closest(".workflow-frozen-comparison-body-pane--left")) {
            return rect(0, 0, 180, 40);
          }
          if (this.closest(".workflow-frozen-comparison-body-pane--right")) {
            return rect(0, 0, 880, rightRowHeight);
          }
        }
        return originalGetBoundingClientRect.call(this);
      },
    );

    render(
      <ChartReviewTable
        ariaLabel="Manual Chart Review vs ChatEHR Chart Review"
        rows={rows}
        columns={columns}
        renderer="desktop-frozen"
      />,
    );

    const observer = ResizeObserverMock.instances.at(-1);
    observer?.callback([], observer as unknown as ResizeObserver);

    const leftRow = document.querySelector(
      ".workflow-frozen-comparison-body-pane--left .workflow-frozen-comparison-row",
    ) as HTMLDivElement;
    const rightRow = document.querySelector(
      ".workflow-frozen-comparison-body-pane--right .workflow-frozen-comparison-row",
    ) as HTMLDivElement;

    await waitFor(() => {
      expect(leftRow.style.height).toBe("160px");
      expect(rightRow.style.height).toBe("160px");
    });

    rightRowHeight = 84;
    fireEvent.keyDown(
      screen.getByLabelText("Resize Manual Chart Review column"),
      {
        key: "ArrowRight",
      },
    );

    await waitFor(() => {
      expect(leftRow.style.height).toBe("84px");
      expect(rightRow.style.height).toBe("84px");
    });
  });

  it("remeasures synchronized row heights when same-key row content grows", async () => {
    const originalGetBoundingClientRect =
      HTMLElement.prototype.getBoundingClientRect;
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      function (this: HTMLElement) {
        if (this.classList.contains("workflow-frozen-comparison-row")) {
          if (this.closest(".workflow-frozen-comparison-body-pane--left")) {
            return {
              x: 0,
              y: 0,
              width: 180,
              height: 40,
              top: 0,
              left: 0,
              right: 180,
              bottom: 40,
              toJSON() {
                return {};
              },
            } as DOMRect;
          }
          if (this.closest(".workflow-frozen-comparison-body-pane--right")) {
            const height = this.textContent?.includes("Expanded rationale")
              ? 152
              : 72;
            return {
              x: 0,
              y: 0,
              width: 880,
              height,
              top: 0,
              left: 0,
              right: 880,
              bottom: height,
              toJSON() {
                return {};
              },
            } as DOMRect;
          }
        }
        return originalGetBoundingClientRect.call(this);
      },
    );

    const { rerender } = render(
      <ChartReviewTable
        ariaLabel="Manual Chart Review vs ChatEHR Chart Review"
        rows={rows}
        columns={columns}
        renderer="desktop-frozen"
      />,
    );

    const observer = ResizeObserverMock.instances.at(-1);
    observer?.callback([], observer as unknown as ResizeObserver);

    const rightRow = document.querySelector(
      ".workflow-frozen-comparison-body-pane--right .workflow-frozen-comparison-row",
    ) as HTMLDivElement;

    await waitFor(() => {
      expect(rightRow.style.height).toBe("72px");
    });

    rerender(
      <ChartReviewTable
        ariaLabel="Manual Chart Review vs ChatEHR Chart Review"
        rows={[
          {
            ...rows[0],
            data: {
              ...rows[0].data,
              manual: "Expanded rationale",
            },
          },
          rows[1],
        ]}
        columns={columns}
        renderer="desktop-frozen"
      />,
    );

    await waitFor(() => {
      expect(rightRow.style.height).toBe("152px");
    });
  });

  it("remeasures synchronized row heights when a textarea is manually resized", async () => {
    const originalGetBoundingClientRect =
      HTMLElement.prototype.getBoundingClientRect;
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      function (this: HTMLElement) {
        if (this.tagName === "TEXTAREA") {
          const height = Number.parseFloat(this.style.height) || 56;
          return rect(0, 8, 360, height);
        }
        if (this.classList.contains("workflow-frozen-comparison-row")) {
          if (this.closest(".workflow-frozen-comparison-body-pane--left")) {
            return rect(0, 0, 180, 40);
          }
          if (this.closest(".workflow-frozen-comparison-body-pane--right")) {
            return rect(0, 0, 880, Number.parseFloat(this.style.height) || 80);
          }
        }
        return originalGetBoundingClientRect.call(this);
      },
    );

    render(
      <ChartReviewTable
        ariaLabel="Manual Chart Review"
        rows={rows}
        columns={[
          {
            key: "manual",
            header: "Manual Chart Review",
            kind: "text",
            width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
            renderDesktopCell: (row) => (
              <textarea
                aria-label={`Notes for ${row.label}`}
                defaultValue={row.data.manual}
                style={{ height: "56px" }}
              />
            ),
          },
        ]}
        renderer="desktop-frozen"
      />,
    );

    const observer = ResizeObserverMock.instances.at(-1);
    observer?.callback([], observer as unknown as ResizeObserver);

    const textarea = screen.getByLabelText(
      "Notes for Patient Info",
    ) as HTMLTextAreaElement;
    const leftRow = document.querySelector(
      ".workflow-frozen-comparison-body-pane--left .workflow-frozen-comparison-row",
    ) as HTMLDivElement;
    const rightRow = document.querySelector(
      ".workflow-frozen-comparison-body-pane--right .workflow-frozen-comparison-row",
    ) as HTMLDivElement;

    await waitFor(() => {
      expect(leftRow.style.height).toBe("80px");
      expect(rightRow.style.height).toBe("80px");
    });

    act(() => {
      textarea.style.height = "160px";
      observer?.callback([], observer as unknown as ResizeObserver);
    });

    await waitFor(() => {
      expect(leftRow.style.height).toBe("168px");
      expect(rightRow.style.height).toBe("168px");
    });
  });

  it("renders mobile cards from the same row and column model", () => {
    render(
      <ChartReviewTable
        ariaLabel="Manual Chart Review"
        className="section-editor-table"
        rows={rows}
        columns={[
          {
            key: "manual",
            header: "Manual Chart Review",
            kind: "text",
            width: CHART_REVIEW_COMPARISON_COLUMN_WIDTH,
            mobileLabel: null,
            renderDesktopCell: (row) => row.data.manual,
          },
          {
            key: "blank",
            header: "Blank",
            kind: "action",
            width: CHART_REVIEW_BLANK_ACTION_COLUMN_WIDTH,
            mobileLabel: null,
            renderDesktopCell: (row) => row.data.blankLabel,
            renderMobileCell: (row) => (
              <button type="button" data-testid={`blank-${row.key}`}>
                {row.data.blankLabel}
              </button>
            ),
          },
        ]}
        renderer="mobile-cards"
      />,
    );

    expect(
      screen.queryByRole("table", { name: "Manual Chart Review" }),
    ).not.toBeInTheDocument();
    expect(document.querySelector(".chart-review-mobile-card")).toBeTruthy();
    expect(screen.getByTestId("blank-patient_info")).toBeInTheDocument();
    expect(screen.getByText("Manual patient summary")).toBeInTheDocument();
  });
});
