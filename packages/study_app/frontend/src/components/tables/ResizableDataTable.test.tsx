import { fireEvent, render, renderHook, screen } from "@testing-library/react";
import { act } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { localBrowserStorage } from "../../browserStorage";
import { ResizableDataTable, useResizableColumns } from "./ResizableDataTable";

describe("useResizableColumns", () => {
  it("honors supplied small minimums for initial and persisted widths", () => {
    const { result, unmount } = renderHook(() => useResizableColumns({
      initialWidths: [5, 95], minWidthsPercent: [2, 8], storageKey: 'small-columns',
    }));
    expect(result.current.widths).toEqual([5, 95]);
    unmount();
    localBrowserStorage.setJson('small-columns', [3, 95]);
    const stored = renderHook(() => useResizableColumns({
      initialWidths: [5, 95], minWidthsPercent: [2, 8], storageKey: 'small-columns',
    }));
    expect(stored.result.current.widths).toEqual([3, 95]);
  });
  afterEach(() => {
    localBrowserStorage.clear();
  });

  it("falls back to the current column widths when stored widths have a stale column count", () => {
    localBrowserStorage.setJson("study-app:test-table-widths", [40, 60]);

    const { result } = renderHook(() =>
      useResizableColumns({
        initialWidths: [20, 30, 50],
        storageKey: "study-app:test-table-widths",
      }),
    );

    expect(result.current.widths).toEqual([20, 30, 50]);
  });

  it("falls back to the current column widths when stored widths are malformed", () => {
    localBrowserStorage.setJson("study-app:test-table-widths", ["20", 0, 80]);

    const { result } = renderHook(() =>
      useResizableColumns({
        initialWidths: [25, 25, 50],
        storageKey: "study-app:test-table-widths",
      }),
    );

    expect(result.current.widths).toEqual([25, 25, 50]);
  });

  it("resizes only the column before the handle and allows the total width to grow or shrink", () => {
    const tableElement = {
      getBoundingClientRect: () =>
        ({
          width: 200,
          height: 120,
          top: 0,
          left: 0,
          bottom: 120,
          right: 200,
          x: 0,
          y: 0,
          toJSON() {
            return {};
          },
        }) as DOMRect,
    } as HTMLTableElement;

    const { result } = renderHook(() =>
      useResizableColumns({
        initialWidths: [30, 30, 40],
      }),
    );

    act(() => {
      result.current.resizeWithKeyboard(0, tableElement, "right");
    });

    expect(result.current.widths[0]).toBeCloseTo(42, 5);
    expect(result.current.widths[1]).toBeCloseTo(30, 5);
    expect(result.current.widths[2]).toBeCloseTo(40, 5);
    expect(result.current.widths.reduce((sum, width) => sum + width, 0)).toBeCloseTo(112, 5);

    const { result: shrinkResult } = renderHook(() =>
      useResizableColumns({
        initialWidths: [30, 30, 40],
      }),
    );

    act(() => {
      shrinkResult.current.resizeWithKeyboard(1, tableElement, "left");
    });

    expect(shrinkResult.current.widths[0]).toBeCloseTo(30, 5);
    expect(shrinkResult.current.widths[1]).toBeCloseTo(18, 5);
    expect(shrinkResult.current.widths[2]).toBeCloseTo(40, 5);
    expect(shrinkResult.current.widths.reduce((sum, width) => sum + width, 0)).toBeCloseTo(88, 5);
  });

  it("renders a scroll container with sticky header and pinned column support", () => {
    render(
      <ResizableDataTable
        className="demo-table"
        initialWidths={[30, 70]}
        columns={[
          { key: "section", label: "Section" },
          { key: "value", label: "Value" },
        ]}
        stickyColumnCount={1}
        stickyHeader
        tableMinWidth={800}
        scrollContainerClassName="resizable-data-table-scroll-frame demo-scroll"
      >
        <tr>
          <th scope="row" className="sticky-pinned-column sticky-pinned-column-0">
            Indication
          </th>
          <td>Manual review value</td>
        </tr>
      </ResizableDataTable>,
    );

    expect(document.querySelector(".demo-scroll")).toBeTruthy();
    const table = document.querySelector(".demo-table") as HTMLTableElement | null;
    expect(table).toBeTruthy();
    expect(table?.className).toContain("resizable-data-table--sticky-header");
    expect(table?.style.minWidth).toBe("800px");
    expect(screen.getByRole("columnheader", { name: "Section" }).className).toContain(
      "sticky-pinned-column-0",
    );
    expect(screen.getByRole("rowheader", { name: "Indication" }).className).toContain(
      "sticky-pinned-column-0",
    );
  });

  it("keeps keyboard resize handles active for configured tables", () => {
    const { container } = render(
      <ResizableDataTable
        className="keyboard-table"
        initialWidths={[30, 70]}
        columns={[
          { key: "section", label: "Section" },
          { key: "value", label: "Value" },
        ]}
      >
        <tr>
          <th scope="row">Indication</th>
          <td>Manual review value</td>
        </tr>
      </ResizableDataTable>,
    );

    const table = document.querySelector(".keyboard-table") as HTMLTableElement;
    table.getBoundingClientRect = () =>
      ({
        width: 240,
        height: 120,
        top: 0,
        left: 0,
        bottom: 120,
        right: 240,
        x: 0,
        y: 0,
        toJSON() {
          return {};
        },
      }) as DOMRect;

    const handle = container.querySelector('[aria-label="Resize Section column"]') as HTMLButtonElement;
    const before = Array.from(table.querySelectorAll("col")).map((col) => col.getAttribute("style"));
    fireEvent.keyDown(handle, { key: "ArrowRight" });
    const after = Array.from(table.querySelectorAll("col")).map((col) => col.getAttribute("style"));

    expect(after).not.toEqual(before);
    expect(table.style.width).toBe("110%");
  });

  it("respects configured pixel minimums during keyboard resizing", () => {
    const { container } = render(
      <ResizableDataTable
        className="min-width-table"
        initialWidths={[30, 70]}
        columns={[
          { key: "section", label: "Section" },
          { key: "value", label: "Value" },
        ]}
        minWidthsPx={[180, 120]}
      >
        <tr>
          <th scope="row">Indication</th>
          <td>Manual review value</td>
        </tr>
      </ResizableDataTable>,
    );

    const table = document.querySelector(".min-width-table") as HTMLTableElement;
    table.getBoundingClientRect = () =>
      ({
        width: 600,
        height: 120,
        top: 0,
        left: 0,
        bottom: 120,
        right: 600,
        x: 0,
        y: 0,
        toJSON() {
          return {};
        },
      }) as DOMRect;

    const handle = container.querySelector('[aria-label="Resize Section column"]') as HTMLButtonElement;
    for (let index = 0; index < 8; index += 1) {
      fireEvent.keyDown(handle, { key: "ArrowLeft" });
    }

    const widths = Array.from(table.querySelectorAll("col")).map((col) =>
      Number.parseFloat(col.style.width),
    );
    expect(widths[0]).toBeCloseTo(30, 5);
    expect(widths[1]).toBeCloseTo(70, 5);
  });
});
