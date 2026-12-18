import {
  type CSSProperties,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
  type WheelEvent as ReactWheelEvent,
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { localBrowserStorage } from "../../browserStorage";
import { startPointerResizeSession } from "./pointerResizeSession";

type ResizeEvent = ReactPointerEvent<HTMLButtonElement>;

type Align = "start" | "center" | "end";

export type FrozenSplitColumn<T> = {
  key: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  initialWidthPx: number;
  minWidthPx: number;
  maxWidthPx?: number;
  pinned?: boolean;
  align?: Align;
  headerClassName?: string;
  cellClassName?: string | ((row: T) => string | undefined);
  resizeLabel?: string;
};

export type AdminFrozenSplitTableProps<T> = {
  ariaLabel: string;
  columns: FrozenSplitColumn<T>[];
  rows: T[];
  getRowKey: (row: T) => string;
  storageKey: string;
  className?: string;
  desktopMinWidth?: number;
  emptyState?: ReactNode;
  highlightedRowKey?: string | null;
  onRowClick?: (row: T) => void;
  renderToolbar?: ReactNode;
  rowClassName?: (row: T) => string | undefined;
  selectedRowKey?: string | null;
  setRowRef?: (rowKey: string, node: HTMLElement | null) => void;
};

type RowFragmentRefs = {
  left: HTMLElement | null;
  right: HTMLElement | null;
  single: HTMLElement | null;
};

type BodyCellRenderer<T> = (
  column: FrozenSplitColumn<T>,
  row: T,
  rowKey: string,
) => ReactNode;

const DEFAULT_DESKTOP_MIN_WIDTH = 1100;
const RESIZE_KEYBOARD_DELTA_PX = 24;

export function AdminFrozenSplitTable<T>(props: AdminFrozenSplitTableProps<T>) {
  const desktopMinWidth = props.desktopMinWidth ?? DEFAULT_DESKTOP_MIN_WIDTH;
  const rowKeys = useMemo(() => props.rows.map((row) => props.getRowKey(row)), [props.rows, props.getRowKey]);
  const columnsSignature = useMemo(
    () =>
      props.columns
        .map((column) =>
          [
            column.key,
            column.initialWidthPx,
            column.minWidthPx,
            column.maxWidthPx ?? "",
            column.pinned ? "1" : "0",
          ].join(":"),
        )
        .join("|"),
    [props.columns],
  );
  const initialWidths = useMemo(
    () =>
      props.columns.map((column) =>
        clampWidth(column.initialWidthPx, column.minWidthPx, column.maxWidthPx),
      ),
    [columnsSignature, props.columns],
  );
  const [columnWidths, setColumnWidths] = useState<number[]>(() =>
    readStoredWidths(props.storageKey, initialWidths, props.columns),
  );
  const [rowHeights, setRowHeights] = useState<Record<string, number>>({});
  const [isDesktopWidth, setIsDesktopWidth] = useState(() =>
    typeof window === "undefined" ? true : window.innerWidth >= desktopMinWidth,
  );

  const splitHeaderScrollRef = useRef<HTMLDivElement | null>(null);
  const singleHeaderScrollRef = useRef<HTMLDivElement | null>(null);
  const leftBodyRef = useRef<HTMLDivElement | null>(null);
  const rightBodyRef = useRef<HTMLDivElement | null>(null);
  const singleBodyRef = useRef<HTMLDivElement | null>(null);
  const scrollPositionRef = useRef({ left: 0, top: 0 });
  const rowFragmentRefs = useRef<Record<string, RowFragmentRefs>>({});
  const fragmentRefCallbacks = useRef<
    Record<string, Partial<Record<keyof RowFragmentRefs, (node: HTMLElement | null) => void>>>
  >({});
  const measureFrameRef = useRef<number | null>(null);
  const rowKeySignature = rowKeys.join("|");

  useEffect(() => {
    setColumnWidths((current) => {
      const next = readStoredWidths(props.storageKey, initialWidths, props.columns);
      return samePixelWidths(current, next) ? current : next;
    });
  }, [columnsSignature, initialWidths, props.columns, props.storageKey]);

  useEffect(() => {
    if (typeof window === "undefined") {
      return;
    }
    const updateLayoutMode = () => {
      setIsDesktopWidth(window.innerWidth >= desktopMinWidth);
    };
    updateLayoutMode();
    window.addEventListener("resize", updateLayoutMode);
    return () => window.removeEventListener("resize", updateLayoutMode);
  }, [desktopMinWidth]);

  const orderedColumns = props.columns;
  const getRowKey = props.getRowKey;
  const setExternalRowRef = props.setRowRef;
  const onRowClick = props.onRowClick;
  const rowClassName = props.rowClassName;
  const highlightedRowKey = props.highlightedRowKey;
  const selectedRowKey = props.selectedRowKey;
  const pinnedColumns = useMemo(
    () => orderedColumns.filter((column) => column.pinned),
    [orderedColumns],
  );
  const scrollColumns = useMemo(
    () => orderedColumns.filter((column) => !column.pinned),
    [orderedColumns],
  );
  const pinnedColumnCount = pinnedColumns.length;
  const pinnedWidths = columnWidths.slice(0, pinnedColumnCount);
  const scrollWidths = columnWidths.slice(pinnedColumnCount);
  const pinnedTemplate = toGridTemplate(pinnedWidths);
  const scrollTemplate = toGridTemplate(scrollWidths);
  const singleTemplate = toGridTemplate(columnWidths);
  const pinnedWidthPx = Math.round(pinnedWidths.reduce((sum, value) => sum + value, 0));
  const scrollWidthPx = Math.round(scrollWidths.reduce((sum, value) => sum + value, 0));
  const singleWidthPx = Math.round(columnWidths.reduce((sum, value) => sum + value, 0));
  const splitMode = isDesktopWidth && pinnedColumnCount > 0;

  const persistWidths = useCallback(
    (next: number[]) => {
      setColumnWidths(next);
      localBrowserStorage.setJson(props.storageKey, next);
    },
    [props.storageKey],
  );

  const applyDelta = useCallback(
    (index: number, deltaPx: number, baseline = columnWidths) => {
      const column = orderedColumns[index];
      if (!column || !orderedColumns[index + 1]) {
        return;
      }

      const minWidth = column.minWidthPx;
      const maxWidth = column.maxWidthPx;
      const startWidth = baseline[index] ?? minWidth;
      const nextWidth = clampWidth(startWidth + deltaPx, minWidth, maxWidth);
      const next = baseline.map((value, currentIndex) => (currentIndex === index ? nextWidth : value));
      persistWidths(next);
    },
    [columnWidths, orderedColumns, persistWidths],
  );

  const startResize = useCallback(
    (index: number, event: ResizeEvent) => {
      const startX = event.clientX;
      const baseline = [...columnWidths];
      startPointerResizeSession(event, {
        onMove: (moveEvent) => {
          applyDelta(index, moveEvent.clientX - startX, baseline);
        },
      });
    },
    [applyDelta, columnWidths],
  );

  const resizeWithKeyboard = useCallback(
    (index: number, direction: "left" | "right") => {
      applyDelta(index, direction === "right" ? RESIZE_KEYBOARD_DELTA_PX : -RESIZE_KEYBOARD_DELTA_PX);
    },
    [applyDelta],
  );

  const measureRowHeights = useCallback(() => {
    if (!splitMode) {
      setRowHeights((current) => (Object.keys(current).length ? {} : current));
      return;
    }
    const next: Record<string, number> = {};
    for (const rowKey of rowKeys) {
      const fragments = rowFragmentRefs.current[rowKey];
      next[rowKey] = Math.round(
        Math.max(
          fragments?.left?.getBoundingClientRect().height ?? 0,
          fragments?.right?.getBoundingClientRect().height ?? 0,
          0,
        ),
      );
    }
    setRowHeights((current) => (sameRowHeights(current, next) ? current : next));
  }, [rowKeys, splitMode]);

  const queueMeasureRowHeights = useCallback(() => {
    if (typeof window === "undefined") {
      measureRowHeights();
      return;
    }
    if (measureFrameRef.current !== null) {
      window.cancelAnimationFrame(measureFrameRef.current);
    }
    measureFrameRef.current = window.requestAnimationFrame(() => {
      measureFrameRef.current = null;
      measureRowHeights();
    });
  }, [measureRowHeights]);

  const setFragmentRef = useCallback(
    (rowKey: string, side: keyof RowFragmentRefs) => {
      const existing = fragmentRefCallbacks.current[rowKey]?.[side];
      if (existing) {
        return existing;
      }
      const callback = (node: HTMLElement | null) => {
        const current = rowFragmentRefs.current[rowKey] ?? {
          left: null,
          right: null,
          single: null,
        };
        if (current[side] === node) {
          return;
        }
        current[side] = node;
        if (side === "right" || side === "single") {
          setExternalRowRef?.(rowKey, node);
        }
        if (!current.left && !current.right && !current.single) {
          delete rowFragmentRefs.current[rowKey];
          delete fragmentRefCallbacks.current[rowKey];
        } else {
          rowFragmentRefs.current[rowKey] = current;
        }
        queueMeasureRowHeights();
      };
      fragmentRefCallbacks.current[rowKey] ??= {};
      fragmentRefCallbacks.current[rowKey]![side] = callback;
      return callback;
    },
    [queueMeasureRowHeights, setExternalRowRef],
  );

  useLayoutEffect(() => {
    queueMeasureRowHeights();
  }, [queueMeasureRowHeights, rowKeySignature]);

  useEffect(() => {
    const activeRowKeys = new Set(rowKeys);
    for (const rowKey of Object.keys(rowFragmentRefs.current)) {
      if (!activeRowKeys.has(rowKey)) {
        delete rowFragmentRefs.current[rowKey];
      }
    }
    for (const rowKey of Object.keys(fragmentRefCallbacks.current)) {
      if (!activeRowKeys.has(rowKey)) {
        delete fragmentRefCallbacks.current[rowKey];
      }
    }
  }, [rowKeys, rowKeySignature]);

  useEffect(() => {
    return () => {
      if (measureFrameRef.current !== null && typeof window !== "undefined") {
        window.cancelAnimationFrame(measureFrameRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (typeof ResizeObserver === "undefined") {
      return;
    }
    const observer = new ResizeObserver(() => {
      queueMeasureRowHeights();
    });
    const observed = new Set<Element>();
    for (const rowKey of rowKeys) {
      const fragments = rowFragmentRefs.current[rowKey];
      for (const node of [fragments?.left, fragments?.right, fragments?.single]) {
        if (node && !observed.has(node)) {
          observer.observe(node);
          observed.add(node);
        }
      }
    }
    return () => observer.disconnect();
  }, [queueMeasureRowHeights, rowKeySignature, splitMode]);

  const syncHeaderScroll = useCallback((nextScrollLeft: number) => {
    const headerPane = splitMode ? splitHeaderScrollRef.current : singleHeaderScrollRef.current;
    if (headerPane && headerPane.scrollLeft !== nextScrollLeft) {
      headerPane.scrollLeft = nextScrollLeft;
    }
  }, [splitMode]);

  const handleRightPaneScroll = useCallback(() => {
    const element = rightBodyRef.current;
    if (!element) {
      return;
    }
    scrollPositionRef.current = {
      left: element.scrollLeft,
      top: element.scrollTop,
    };
    syncHeaderScroll(element.scrollLeft);
    if (leftBodyRef.current && leftBodyRef.current.scrollTop !== element.scrollTop) {
      leftBodyRef.current.scrollTop = element.scrollTop;
    }
  }, [syncHeaderScroll]);

  const handleSinglePaneScroll = useCallback(() => {
    const element = singleBodyRef.current;
    if (!element) {
      return;
    }
    scrollPositionRef.current = {
      left: element.scrollLeft,
      top: element.scrollTop,
    };
    syncHeaderScroll(element.scrollLeft);
  }, [syncHeaderScroll]);

  const forwardFrozenPaneWheel = useCallback(
    (event: ReactWheelEvent<HTMLDivElement>) => {
      const scrollTarget = splitMode ? rightBodyRef.current : singleBodyRef.current;
      if (!scrollTarget) {
        return;
      }
      if (event.deltaX === 0 && event.deltaY === 0) {
        return;
      }
      const nextScrollTop = clampScrollPosition(
        scrollTarget.scrollTop + event.deltaY,
        scrollTarget.scrollHeight - scrollTarget.clientHeight,
      );
      const nextScrollLeft = clampScrollPosition(
        scrollTarget.scrollLeft + event.deltaX,
        scrollTarget.scrollWidth - scrollTarget.clientWidth,
      );
      if (
        nextScrollTop === scrollTarget.scrollTop &&
        nextScrollLeft === scrollTarget.scrollLeft
      ) {
        return;
      }
      event.preventDefault();
      if (nextScrollTop !== scrollTarget.scrollTop) {
        scrollTarget.scrollTop = nextScrollTop;
      }
      if (nextScrollLeft !== scrollTarget.scrollLeft) {
        scrollTarget.scrollLeft = nextScrollLeft;
      }
    },
    [splitMode],
  );

  useLayoutEffect(() => {
    const { left, top } = scrollPositionRef.current;

    if (splitMode) {
      if (rightBodyRef.current) {
        if (rightBodyRef.current.scrollLeft !== left) {
          rightBodyRef.current.scrollLeft = left;
        }
        if (rightBodyRef.current.scrollTop !== top) {
          rightBodyRef.current.scrollTop = top;
        }
      }
      if (leftBodyRef.current && leftBodyRef.current.scrollTop !== top) {
        leftBodyRef.current.scrollTop = top;
      }
    } else if (singleBodyRef.current) {
      if (singleBodyRef.current.scrollLeft !== left) {
        singleBodyRef.current.scrollLeft = left;
      }
      if (singleBodyRef.current.scrollTop !== top) {
        singleBodyRef.current.scrollTop = top;
      }
    }

    syncHeaderScroll(left);
  }, [pinnedWidthPx, scrollWidthPx, singleWidthPx, splitMode, syncHeaderScroll]);

  const renderHeaderCell = useCallback(
    (column: FrozenSplitColumn<T>, absoluteIndex: number) => {
      const nextColumn = orderedColumns[absoluteIndex + 1];
      return (
        <div
          key={`header-${column.key}`}
          role="columnheader"
          data-column-key={column.key}
          className={[
            "admin-frozen-table-cell",
            "admin-frozen-table-header-cell",
            alignClassName(column.align),
            column.headerClassName ?? "",
          ]
            .filter(Boolean)
            .join(" ")}
        >
          <div className="resizable-header">
            <span>{column.header}</span>
            {nextColumn ? (
              <button
                type="button"
                className="column-resize-handle"
                aria-label={`Resize ${
                  column.resizeLabel ?? stringifyLabel(column.header, column.key)
                } column`}
                onPointerDown={(event) => startResize(absoluteIndex, event)}
                onKeyDown={(event) => handleResizeKeyDown(event, absoluteIndex, resizeWithKeyboard)}
              />
            ) : null}
          </div>
        </div>
      );
    },
    [orderedColumns, resizeWithKeyboard, startResize],
  );

  const renderBodyCell = useCallback(
    (column: FrozenSplitColumn<T>, row: T, rowKey: string) => (
      <div
        key={`${rowKey}:${column.key}`}
        role="cell"
        data-column-key={column.key}
        className={[
          "admin-frozen-table-cell",
          "admin-frozen-table-body-cell",
          alignClassName(column.align),
          typeof column.cellClassName === "function"
            ? column.cellClassName(row) ?? ""
            : column.cellClassName ?? "",
        ]
          .filter(Boolean)
          .join(" ")}
      >
        {column.cell(row)}
      </div>
    ),
    [],
  );

  const splitRows = useMemo(
    () =>
      props.rows.map((row) => {
        const rowKey = getRowKey(row);
        const rowClasses = [
          "admin-frozen-table-row",
          "admin-frozen-table-body-row",
          highlightedRowKey === rowKey ? "table-row-highlight" : "",
          selectedRowKey === rowKey ? "selected-case-row" : "",
          rowClassName?.(row) ?? "",
        ]
          .filter(Boolean)
          .join(" ");
        const rowHeight = rowHeights[rowKey] ? `${rowHeights[rowKey]}px` : undefined;
        const isSelected = selectedRowKey === rowKey;

        return {
          left: (
            <MemoizedSplitFrozenRow
              key={`${rowKey}:left`}
              columns={pinnedColumns}
              isSelected={isSelected}
              onRowClick={onRowClick}
              renderBodyCell={renderBodyCell}
              row={row}
              rowClasses={rowClasses}
              rowHeight={rowHeight}
              rowKey={rowKey}
              setFragmentRef={setFragmentRef}
              side="left"
              template={pinnedTemplate}
            />
          ),
          right: (
            <MemoizedSplitFrozenRow
              key={`${rowKey}:right`}
              columns={scrollColumns}
              isSelected={isSelected}
              onRowClick={onRowClick}
              renderBodyCell={renderBodyCell}
              row={row}
              rowClasses={rowClasses}
              rowHeight={rowHeight}
              rowKey={rowKey}
              setFragmentRef={setFragmentRef}
              side="right"
              template={scrollTemplate}
            />
          ),
        };
      }),
    [
      getRowKey,
      highlightedRowKey,
      onRowClick,
      pinnedColumns,
      pinnedTemplate,
      props.rows,
      renderBodyCell,
      rowHeights,
      rowClassName,
      scrollColumns,
      scrollTemplate,
      selectedRowKey,
      setFragmentRef,
    ],
  );

  const singleRows = useMemo(
    () =>
      props.rows.map((row) => {
        const rowKey = getRowKey(row);
        const rowClasses = [
          "admin-frozen-table-row",
          "admin-frozen-table-body-row",
          highlightedRowKey === rowKey ? "table-row-highlight" : "",
          selectedRowKey === rowKey ? "selected-case-row" : "",
          rowClassName?.(row) ?? "",
        ]
          .filter(Boolean)
          .join(" ");

        return (
          <MemoizedSingleFrozenRow
            key={`${rowKey}:single`}
            columns={orderedColumns}
            isSelected={selectedRowKey === rowKey}
            onRowClick={onRowClick}
            renderBodyCell={renderBodyCell}
            row={row}
            rowClasses={rowClasses}
            rowKey={rowKey}
            setFragmentRef={setFragmentRef}
            template={singleTemplate}
          />
        );
      }),
    [
      getRowKey,
      highlightedRowKey,
      onRowClick,
      orderedColumns,
      props.rows,
      renderBodyCell,
      rowClassName,
      selectedRowKey,
      setFragmentRef,
      singleTemplate,
    ],
  );

  return (
    <div
      className={[
        "admin-frozen-table",
        splitMode ? "is-split" : "is-single",
        props.className ?? "",
      ]
        .filter(Boolean)
        .join(" ")}
      role="table"
      aria-label={props.ariaLabel}
    >
      {props.renderToolbar ? (
        <div className="admin-frozen-table-toolbar">{props.renderToolbar}</div>
      ) : null}
      <div className="admin-frozen-table-shell">
        {splitMode ? (
          <>
            <div
              className="admin-frozen-table-header"
              style={{ "--admin-frozen-pinned-width": `${pinnedWidthPx}px` } as CSSProperties}
              role="rowgroup"
            >
              <div
                className="admin-frozen-table-header-pane admin-frozen-table-header-pane--pinned"
                onWheel={forwardFrozenPaneWheel}
              >
                <div
                  className="admin-frozen-table-grid-row admin-frozen-table-header-row"
                  role="row"
                  style={{ gridTemplateColumns: pinnedTemplate } as CSSProperties}
                >
                  {pinnedColumns.map((column, index) => renderHeaderCell(column, index))}
                </div>
              </div>
              <div
                ref={splitHeaderScrollRef}
                className="admin-frozen-table-header-pane admin-frozen-table-header-pane--scroll"
              >
                <div
                  className="admin-frozen-table-header-track"
                  style={{
                    width: `${scrollWidthPx}px`,
                    gridTemplateColumns: scrollTemplate,
                  } as CSSProperties}
                  role="row"
                >
                  {scrollColumns.map((column, index) =>
                    renderHeaderCell(column, pinnedColumnCount + index),
                  )}
                </div>
              </div>
            </div>
            <div
              className="admin-frozen-table-body"
              style={{ "--admin-frozen-pinned-width": `${pinnedWidthPx}px` } as CSSProperties}
            >
              <div
                ref={leftBodyRef}
                className="admin-frozen-table-body-pane admin-frozen-table-body-pane--pinned"
                role="rowgroup"
                onWheel={forwardFrozenPaneWheel}
              >
                {props.rows.length ? (
                  pinnedColumns.length ? splitRows.map((row) => row.left) : null
                ) : (
                  <div className="admin-frozen-table-empty">{props.emptyState ?? "No rows."}</div>
                )}
              </div>
              <div
                ref={rightBodyRef}
                className="admin-frozen-table-body-pane admin-frozen-table-body-pane--scroll"
                role="rowgroup"
                onScroll={handleRightPaneScroll}
              >
                <div
                  className="admin-frozen-table-body-track"
                  style={{ width: `${scrollWidthPx}px` } as CSSProperties}
                >
                  {props.rows.length ? splitRows.map((row) => row.right) : null}
                </div>
              </div>
            </div>
          </>
        ) : (
          <>
            <div className="admin-frozen-table-header admin-frozen-table-header--single" role="rowgroup">
              <div
                ref={singleHeaderScrollRef}
                className="admin-frozen-table-header-pane admin-frozen-table-header-pane--single"
              >
                <div
                  className="admin-frozen-table-header-track"
                  style={{
                    width: `${singleWidthPx}px`,
                    gridTemplateColumns: singleTemplate,
                  } as CSSProperties}
                  role="row"
                >
                  {orderedColumns.map((column, index) => renderHeaderCell(column, index))}
                </div>
              </div>
            </div>
            <div
              ref={singleBodyRef}
              className="admin-frozen-table-body-pane admin-frozen-table-body-pane--single"
              role="rowgroup"
              onScroll={handleSinglePaneScroll}
            >
              {props.rows.length ? (
                <div
                  className="admin-frozen-table-body-track"
                  style={{ width: `${singleWidthPx}px` } as CSSProperties}
                >
                  {singleRows}
                </div>
              ) : (
                <div className="admin-frozen-table-empty">{props.emptyState ?? "No rows."}</div>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

type SplitFrozenRowProps<T> = {
  columns: FrozenSplitColumn<T>[];
  isSelected: boolean;
  onRowClick?: (row: T) => void;
  renderBodyCell: BodyCellRenderer<T>;
  row: T;
  rowClasses: string;
  rowHeight?: string;
  rowKey: string;
  setFragmentRef: (rowKey: string, side: keyof RowFragmentRefs) => (node: HTMLElement | null) => void;
  side: "left" | "right";
  template: string;
};

function SplitFrozenRowInner<T>(props: SplitFrozenRowProps<T>) {
  const handleActivate = props.onRowClick ? () => props.onRowClick?.(props.row) : undefined;
  const handleRowClick = handleActivate
    ? (event: ReactMouseEvent<HTMLElement>) => handleRowClickEvent(event, handleActivate)
    : undefined;
  const isKeyboardInteractive = props.side === "left" && Boolean(handleActivate);

  return (
    <div
      ref={props.setFragmentRef(props.rowKey, props.side)}
      role="row"
      aria-selected={props.isSelected}
      className={`${props.rowClasses} ${
        props.side === "left" ? "admin-frozen-table-left-row" : "admin-frozen-table-right-row"
      }`}
      style={{ gridTemplateColumns: props.template, height: props.rowHeight } as CSSProperties}
      onClick={handleRowClick}
      onKeyDown={
        isKeyboardInteractive
          ? (event) => handleRowKeyDown(event, handleActivate)
          : undefined
      }
      tabIndex={isKeyboardInteractive ? 0 : undefined}
      data-row-key={props.rowKey}
      data-admin-table-row={props.side === "left" ? "true" : undefined}
    >
      {props.columns.map((column) => props.renderBodyCell(column, props.row, props.rowKey))}
    </div>
  );
}

function areSplitFrozenRowPropsEqual(
  left: SplitFrozenRowProps<unknown>,
  right: SplitFrozenRowProps<unknown>,
) {
  return (
    left.columns === right.columns &&
    left.isSelected === right.isSelected &&
    left.onRowClick === right.onRowClick &&
    left.renderBodyCell === right.renderBodyCell &&
    left.row === right.row &&
    left.rowClasses === right.rowClasses &&
    left.rowHeight === right.rowHeight &&
    left.rowKey === right.rowKey &&
    left.setFragmentRef === right.setFragmentRef &&
    left.side === right.side &&
    left.template === right.template
  );
}

const MemoizedSplitFrozenRow = memo(
  SplitFrozenRowInner,
  areSplitFrozenRowPropsEqual,
) as typeof SplitFrozenRowInner;

type SingleFrozenRowProps<T> = {
  columns: FrozenSplitColumn<T>[];
  isSelected: boolean;
  onRowClick?: (row: T) => void;
  renderBodyCell: BodyCellRenderer<T>;
  row: T;
  rowClasses: string;
  rowKey: string;
  setFragmentRef: (rowKey: string, side: keyof RowFragmentRefs) => (node: HTMLElement | null) => void;
  template: string;
};

function SingleFrozenRowInner<T>(props: SingleFrozenRowProps<T>) {
  const handleActivate = props.onRowClick ? () => props.onRowClick?.(props.row) : undefined;
  const handleRowClick = handleActivate
    ? (event: ReactMouseEvent<HTMLElement>) => handleRowClickEvent(event, handleActivate)
    : undefined;

  return (
    <div
      ref={props.setFragmentRef(props.rowKey, "single")}
      role="row"
      aria-selected={props.isSelected}
      className={props.rowClasses}
      style={{ gridTemplateColumns: props.template } as CSSProperties}
      onClick={handleRowClick}
      onKeyDown={(event) => handleRowKeyDown(event, handleActivate)}
      tabIndex={handleActivate ? 0 : undefined}
      data-row-key={props.rowKey}
      data-admin-table-row="true"
    >
      {props.columns.map((column) => props.renderBodyCell(column, props.row, props.rowKey))}
    </div>
  );
}

function areSingleFrozenRowPropsEqual(
  left: SingleFrozenRowProps<unknown>,
  right: SingleFrozenRowProps<unknown>,
) {
  return (
    left.columns === right.columns &&
    left.isSelected === right.isSelected &&
    left.onRowClick === right.onRowClick &&
    left.renderBodyCell === right.renderBodyCell &&
    left.row === right.row &&
    left.rowClasses === right.rowClasses &&
    left.rowKey === right.rowKey &&
    left.setFragmentRef === right.setFragmentRef &&
    left.template === right.template
  );
}

const MemoizedSingleFrozenRow = memo(
  SingleFrozenRowInner,
  areSingleFrozenRowPropsEqual,
) as typeof SingleFrozenRowInner;

function clampWidth(value: number, minWidth: number, maxWidth?: number) {
  const min = Math.max(48, Math.round(minWidth));
  const max = maxWidth ? Math.max(min, Math.round(maxWidth)) : Number.POSITIVE_INFINITY;
  return Math.max(min, Math.min(max, Math.round(value)));
}

function clampScrollPosition(value: number, maxValue: number) {
  return Math.max(0, Math.min(Math.max(0, maxValue), value));
}

function readStoredWidths<T>(
  storageKey: string,
  fallback: number[],
  columns: FrozenSplitColumn<T>[],
) {
  const parsed = localBrowserStorage.getJson<unknown>(storageKey);
  if (!Array.isArray(parsed) || parsed.length !== columns.length) {
    return fallback;
  }
  return parsed.map((value, index) =>
    clampWidth(
      Number(value) || fallback[index] || columns[index]!.minWidthPx,
      columns[index]!.minWidthPx,
      columns[index]!.maxWidthPx,
    ),
  );
}

function samePixelWidths(left: number[], right: number[]) {
  return left.length === right.length && left.every((value, index) => value === right[index]);
}

function sameRowHeights(left: Record<string, number>, right: Record<string, number>) {
  const leftKeys = Object.keys(left);
  const rightKeys = Object.keys(right);
  return (
    leftKeys.length === rightKeys.length &&
    leftKeys.every((key) => left[key] === right[key])
  );
}

function toGridTemplate(widths: number[]) {
  return widths.map((value) => `${Math.max(48, Math.round(value))}px`).join(" ");
}

function alignClassName(align: Align | undefined) {
  if (align === "center") {
    return "align-center";
  }
  if (align === "end") {
    return "align-end";
  }
  return "align-start";
}

function handleResizeKeyDown(
  event: ReactKeyboardEvent<HTMLButtonElement>,
  index: number,
  resizeWithKeyboard: (index: number, direction: "left" | "right") => void,
) {
  if (event.key === "ArrowLeft") {
    event.preventDefault();
    resizeWithKeyboard(index, "left");
  }
  if (event.key === "ArrowRight") {
    event.preventDefault();
    resizeWithKeyboard(index, "right");
  }
}

function handleRowKeyDown(event: ReactKeyboardEvent<HTMLElement>, onActivate: (() => void) | undefined) {
  if (!onActivate) {
    return;
  }
  if (
    event.defaultPrevented ||
    shouldIgnoreRowActivationEvent(event.target, event.currentTarget)
  ) {
    return;
  }
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    onActivate();
  }
}

function handleRowClickEvent(
  event: ReactMouseEvent<HTMLElement>,
  onActivate: (() => void) | undefined,
) {
  if (!onActivate || event.defaultPrevented) {
    return;
  }
  if (shouldIgnoreRowActivationEvent(event.target, event.currentTarget)) {
    return;
  }
  onActivate();
}

function shouldIgnoreRowActivationEvent(target: EventTarget | null, currentTarget: EventTarget | null) {
  if (!(target instanceof HTMLElement) || !(currentTarget instanceof HTMLElement)) {
    return true;
  }
  if (target === currentTarget) {
    return false;
  }
  const interactiveAncestor = target.closest(
    [
      "a",
      "button",
      "input",
      "select",
      "textarea",
      "summary",
      "[role='button']",
      "[role='checkbox']",
      "[role='link']",
      "[role='menuitem']",
      "[contenteditable='true']",
      "[data-row-click-suppress='true']",
    ].join(", "),
  );
  return Boolean(interactiveAncestor && currentTarget.contains(interactiveAncestor));
}

function stringifyLabel(label: ReactNode, fallback: string) {
  return typeof label === "string" ? label : fallback;
}
