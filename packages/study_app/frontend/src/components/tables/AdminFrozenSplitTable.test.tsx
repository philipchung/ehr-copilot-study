import { act, createEvent, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";

import { localBrowserStorage } from "../../browserStorage";
import {
  AdminFrozenSplitTable,
  type FrozenSplitColumn,
} from "./AdminFrozenSplitTable";

type DemoRow = {
  id: string;
  name: string;
  status: string;
  owner: string;
};

const rows: DemoRow[] = [
  { id: "row-1", name: "Alpha", status: "Ready", owner: "Dr. Carter" },
  { id: "row-2", name: "Beta", status: "Frozen", owner: "Dr. Singh" },
];

const originalInnerWidth = window.innerWidth;
const originalResizeObserver = globalThis.ResizeObserver;
const getRowKey = (row: DemoRow) => row.id;

function createColumns(onBodyCellRender?: (cellKey: string) => void): FrozenSplitColumn<DemoRow>[] {
  return [
    {
      key: "name",
      header: "Name",
      cell: (row) => {
        onBodyCellRender?.(`${row.id}:name`);
        return row.name;
      },
      initialWidthPx: 180,
      minWidthPx: 120,
      pinned: true,
    },
    {
      key: "status",
      header: "Status",
      cell: (row) => {
        onBodyCellRender?.(`${row.id}:status`);
        return row.status;
      },
      initialWidthPx: 220,
      minWidthPx: 140,
    },
    {
      key: "owner",
      header: "Owner",
      cell: (row) => {
        onBodyCellRender?.(`${row.id}:owner`);
        return row.owner;
      },
      initialWidthPx: 260,
      minWidthPx: 160,
    },
  ];
}

function setWindowWidth(width: number) {
  Object.defineProperty(window, "innerWidth", {
    configurable: true,
    value: width,
  });
}

function renderSplitTable(onBodyCellRender?: (cellKey: string) => void) {
  return render(
    <AdminFrozenSplitTable
      ariaLabel="Admin frozen split table"
      columns={createColumns(onBodyCellRender)}
      rows={rows}
      getRowKey={getRowKey}
      storageKey="study-app:test-admin-frozen-split-table"
      desktopMinWidth={900}
    />,
  );
}

function scrollHorizontally(element: HTMLDivElement, left: number) {
  fireEvent.scroll(element, {
    target: {
      scrollLeft: left,
      scrollTop: element.scrollTop,
    },
  });
}

function getPointerListener(
  spy: { mock: { calls: unknown[][] } },
  type: "pointermove" | "pointerup",
) {
  const listener = spy.mock.calls.find(([eventType]) => eventType === type)?.[1];
  if (typeof listener !== "function") {
    throw new Error(`Missing ${type} listener`);
  }
  return listener as (event: PointerEvent) => void;
}

describe("AdminFrozenSplitTable", () => {
  beforeEach(() => {
    setWindowWidth(1440);
    globalThis.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback: FrameRequestCallback) => {
      callback(0);
      return 1;
    });
    vi.spyOn(window, "cancelAnimationFrame").mockImplementation(() => undefined);
  });

  afterEach(() => {
    setWindowWidth(originalInnerWidth);
    globalThis.ResizeObserver = originalResizeObserver;
    localBrowserStorage.clear();
    vi.restoreAllMocks();
  });

  it("keeps the scrollable header aligned with the right pane's horizontal scroll", async () => {
    const { container } = renderSplitTable();

    const rightPane = container.querySelector(
      ".admin-frozen-table-body-pane--scroll",
    ) as HTMLDivElement | null;
    const headerPane = container.querySelector(
      ".admin-frozen-table-header-pane--scroll",
    ) as HTMLDivElement | null;

    expect(rightPane).toBeTruthy();
    expect(headerPane).toBeTruthy();

    act(() => {
      if (!rightPane) {
        return;
      }
      scrollHorizontally(rightPane, 96);
    });

    await waitFor(() => {
      expect(headerPane?.scrollLeft).toBe(96);
    });
  });

  it("does not rerender body cells when horizontal scroll sync updates the header offset", async () => {
    const renderedBodyCells: string[] = [];
    const { container } = renderSplitTable((cellKey) => {
      renderedBodyCells.push(cellKey);
    });

    const rightPane = container.querySelector(
      ".admin-frozen-table-body-pane--scroll",
    ) as HTMLDivElement | null;

    expect(rightPane).toBeTruthy();

    const renderCountBeforeScroll = renderedBodyCells.length;

    act(() => {
      if (!rightPane) {
        return;
      }
      scrollHorizontally(rightPane, 48);
    });

    await waitFor(() => {
      expect(renderedBodyCells).toHaveLength(renderCountBeforeScroll);
    });
  });

  it("preserves horizontal scroll position when switching between split and single layouts", async () => {
    const { container } = renderSplitTable();

    const rightPane = container.querySelector(
      ".admin-frozen-table-body-pane--scroll",
    ) as HTMLDivElement | null;

    expect(rightPane).toBeTruthy();

    act(() => {
      if (!rightPane) {
        return;
      }
      scrollHorizontally(rightPane, 72);
    });

    act(() => {
      setWindowWidth(640);
      window.dispatchEvent(new Event("resize"));
    });

    await waitFor(() => {
      const singlePane = container.querySelector(
        ".admin-frozen-table-body-pane--single",
      ) as HTMLDivElement | null;
      expect(singlePane?.scrollLeft).toBe(72);
    });

    act(() => {
      setWindowWidth(1440);
      window.dispatchEvent(new Event("resize"));
    });

    await waitFor(() => {
      const restoredRightPane = container.querySelector(
        ".admin-frozen-table-body-pane--scroll",
      ) as HTMLDivElement | null;
      expect(restoredRightPane?.scrollLeft).toBe(72);
    });
  });

  it("does not rerender body cells on unrelated parent rerenders when row inputs stay stable", async () => {
    const renderedBodyCells: string[] = [];
    const columns = createColumns((cellKey) => {
      renderedBodyCells.push(cellKey);
    });
    const baseProps = {
      ariaLabel: "Admin frozen split table",
      columns,
      rows,
      getRowKey,
      storageKey: "study-app:test-admin-frozen-split-table-rerender",
      desktopMinWidth: 900,
    } as const;
    const { rerender } = render(<AdminFrozenSplitTable {...baseProps} className="first-pass" />);

    const renderCountBeforeRerender = renderedBodyCells.length;

    rerender(<AdminFrozenSplitTable {...baseProps} className="second-pass" />);

    await waitFor(() => {
      expect(renderedBodyCells).toHaveLength(renderCountBeforeRerender);
    });
  });

  it("resizes only the column before a dragged spreadsheet boundary and persists the clamped width", () => {
    const storageKey = "study-app:test-admin-frozen-split-table-resize";
    const { container } = render(
      <AdminFrozenSplitTable
        ariaLabel="Admin frozen split table"
        columns={[
          {
            key: "name",
            header: "Name",
            cell: (row) => row.name,
            initialWidthPx: 180,
            minWidthPx: 120,
            pinned: true,
          },
          {
            key: "status",
            header: "Status",
            cell: (row) => row.status,
            initialWidthPx: 220,
            minWidthPx: 140,
            maxWidthPx: 240,
          },
          {
            key: "owner",
            header: "Owner",
            cell: (row) => row.owner,
            initialWidthPx: 260,
            minWidthPx: 260,
            maxWidthPx: 260,
          },
        ]}
        rows={rows}
        getRowKey={getRowKey}
        storageKey={storageKey}
        desktopMinWidth={900}
      />,
    );
    const addEventListenerSpy = vi.spyOn(window, "addEventListener");

    fireEvent.pointerDown(screen.getByLabelText("Resize Status column"), {
      clientX: 100,
      pointerId: 9,
    });
    act(() => {
      getPointerListener(addEventListenerSpy, "pointermove")({
        clientX: 180,
        pointerId: 9,
      } as PointerEvent);
    });

    const scrollHeaderTrack = container.querySelector(
      ".admin-frozen-table-header-pane--scroll .admin-frozen-table-header-track",
    ) as HTMLDivElement;
    expect(scrollHeaderTrack.style.gridTemplateColumns).toBe("240px 260px");
    expect(scrollHeaderTrack.style.width).toBe("500px");
    expect(localBrowserStorage.getJson(storageKey)).toEqual([180, 240, 260]);
  });

  it("lets wheel events bubble when the forwarded pane cannot scroll further", () => {
    const { container } = renderSplitTable();
    const pinnedPane = container.querySelector(
      ".admin-frozen-table-body-pane--pinned",
    ) as HTMLDivElement | null;
    const rightPane = container.querySelector(
      ".admin-frozen-table-body-pane--scroll",
    ) as HTMLDivElement | null;

    expect(pinnedPane).toBeTruthy();
    expect(rightPane).toBeTruthy();

    if (!rightPane || !pinnedPane) {
      return;
    }

    Object.defineProperties(rightPane, {
      clientWidth: { configurable: true, value: 200 },
      scrollWidth: { configurable: true, value: 200 },
      scrollLeft: { configurable: true, value: 0, writable: true },
    });

    const wheelEvent = createEvent.wheel(pinnedPane, { deltaX: 40 });
    fireEvent(pinnedPane, wheelEvent);

    expect(wheelEvent.defaultPrevented).toBe(false);
    expect(rightPane.scrollLeft).toBe(0);
  });

  it("does not activate the row from nested interactive controls", () => {
    const onRowClick = vi.fn();
    render(
      <AdminFrozenSplitTable
        ariaLabel="Admin frozen split table"
        columns={[
          {
            key: "name",
            header: "Name",
            cell: (row) => row.name,
            initialWidthPx: 180,
            minWidthPx: 120,
            pinned: true,
          },
          {
            key: "action",
            header: "Action",
            cell: (row) => <button type="button">{`Open ${row.id}`}</button>,
            initialWidthPx: 220,
            minWidthPx: 140,
          },
        ]}
        rows={rows}
        getRowKey={getRowKey}
        onRowClick={onRowClick}
        storageKey="study-app:test-admin-frozen-split-table-keyboard"
        desktopMinWidth={900}
      />,
    );

    const nestedButton = screen.getByRole("button", { name: "Open row-1" });

    fireEvent.click(nestedButton);
    fireEvent.keyDown(nestedButton, {
      key: "Enter",
    });

    expect(onRowClick).not.toHaveBeenCalled();
  });
});
