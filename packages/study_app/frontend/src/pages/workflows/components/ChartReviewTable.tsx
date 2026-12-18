import {
  type CSSProperties,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { startPointerResizeSession } from "../../../components/tables/pointerResizeSession";
import { CHART_REVIEW_SECTIONS } from "../../../studyConfig";
import type { SectionEntry } from "./workflowTypes";
import { ChartReviewSectionLabel } from "./ChartReviewSectionLabel";

type ResizeEvent = ReactPointerEvent<HTMLButtonElement>;

export type ChartReviewTableWidth = {
  initialPx: number;
  minPx: number;
  maxPx?: number;
};

export type ChartReviewTableRenderer = "desktop-frozen" | "mobile-cards";

export type ChartReviewTableRow<T> = {
  key: string;
  label: string;
  helpText?: string;
  invalid?: boolean;
  testId?: string;
  className?: string;
  data: T;
};

export type ChartReviewTableColumn<T> = {
  key: string;
  header: ReactNode;
  kind?: "text" | "action" | "custom";
  width: ChartReviewTableWidth;
  grow?: number;
  headerClassName?: string;
  cellClassName?:
    | string
    | ((row: ChartReviewTableRow<T>) => string | undefined);
  resizeLabel?: string;
  mobileLabel?: ReactNode | null;
  mobilePlacement?: "body" | "header";
  renderDesktopCell: (row: ChartReviewTableRow<T>) => ReactNode;
  renderMobileCell?: (row: ChartReviewTableRow<T>) => ReactNode;
};

type ChartReviewTableProps<T> = {
  ariaLabel: string;
  className?: string;
  rows: ChartReviewTableRow<T>[];
  columns: ChartReviewTableColumn<T>[];
  renderer?: ChartReviewTableRenderer;
  rowHeaderLabel?: ReactNode;
  rowHeaderWidth?: ChartReviewTableWidth;
  renderRowHeader?: (row: ChartReviewTableRow<T>) => ReactNode;
  columnHighlightAnchorId?: string;
  columnHighlightColumnKey?: string;
  availableWidthPx?: number | null;
  testId?: string;
};

export type ResponsiveChartReviewTableProps<T> = Omit<
  ChartReviewTableProps<T>,
  "availableWidthPx" | "renderer"
> & {
  boundaryClassName?: string;
};

type RowFragmentRefs = {
  left: HTMLDivElement | null;
  right: HTMLDivElement | null;
};

type ColumnLayoutConfig = {
  key: string;
  width: ChartReviewTableWidth;
  grow?: number;
};

type WidthModelState = {
  layoutSignature: string;
  widths: number[];
  mode: "auto" | "manual";
};

const CHART_REVIEW_NAV_CELL_SELECTOR =
  "[data-chart-review-nav-row][data-chart-review-nav-col]";
const CHART_REVIEW_NAV_FOCUSABLE_SELECTOR = [
  "textarea:not([disabled])",
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  '[tabindex]:not([tabindex="-1"])',
].join(",");
const RESIZE_KEYBOARD_DELTA_PX = 24;
export const CHART_REVIEW_TABLE_MOBILE_THRESHOLD_PX = 720;
export const CHART_REVIEW_ROW_HEADER_WIDTH: ChartReviewTableWidth = {
  initialPx: 140,
  minPx: 96,
  maxPx: 180,
};
export const CHART_REVIEW_EDITOR_COLUMN_WIDTH: ChartReviewTableWidth = {
  initialPx: 440,
  minPx: 320,
};
export const CHART_REVIEW_COMPARISON_COLUMN_WIDTH: ChartReviewTableWidth = {
  initialPx: 440,
  minPx: 280,
};
export const CHART_REVIEW_UTILITY_TEXT_COLUMN_WIDTH: ChartReviewTableWidth = {
  initialPx: 330,
  minPx: 240,
};
export const CHART_REVIEW_UTILITY_RATING_COLUMN_WIDTH: ChartReviewTableWidth = {
  initialPx: 380,
  minPx: 300,
};
export const CHART_REVIEW_BLANK_ACTION_COLUMN_WIDTH: ChartReviewTableWidth = {
  initialPx: 88,
  minPx: 88,
  maxPx: 160,
};

export function buildChartReviewSectionRows(
  sections: SectionEntry[],
  options?: {
    invalidKeys?: string[];
    testIdPrefix?: string;
  },
): ChartReviewTableRow<SectionEntry>[] {
  const byKey = new Map(sections.map((section) => [section.key, section]));
  return CHART_REVIEW_SECTIONS.map((definition) => {
    const section = byKey.get(definition.key) ?? {
      key: definition.key,
      label: definition.label,
      entry: { value: "", explicit_blank: false },
    };
    return {
      key: definition.key,
      label: definition.label,
      helpText: definition.tooltip,
      invalid: Boolean(options?.invalidKeys?.includes(definition.key)),
      testId: options?.testIdPrefix
        ? `${options.testIdPrefix}-${definition.key}`
        : undefined,
      data: section,
    };
  });
}

export function renderSectionEntryText(
  section: SectionEntry | undefined | null,
  fallback = "No content recorded.",
) {
  if (section?.entry.explicit_blank) {
    return "Intentionally Blank";
  }
  return section?.entry.value.trim() || fallback;
}

type ResponsiveRestoreState = {
  focusKey: string | null;
  focusViewportOffsetLeft: number | null;
  focusViewportOffsetTop: number | null;
  selectionDirection: "backward" | "forward" | "none" | null;
  selectionEnd: number | null;
  selectionStart: number | null;
  scrollLeft: number;
  scrollTop: number;
};

export function ResponsiveChartReviewTable<T>(
  props: ResponsiveChartReviewTableProps<T>,
) {
  const { boundaryClassName, ...tableProps } = props;
  const [boundaryElement, setBoundaryElement] =
    useState<HTMLDivElement | null>(null);
  const [surfaceWidth, setSurfaceWidth] = useState<number | null>(null);
  const surfaceWidthRef = useRef<number | null>(null);
  const restoreStateRef = useRef<ResponsiveRestoreState | null>(null);
  const renderer = rendererForWidth(surfaceWidth);

  useLayoutEffect(() => {
    if (!boundaryElement) {
      surfaceWidthRef.current = null;
      setSurfaceWidth(null);
      return;
    }

    const updateWidth = (nextWidth: number) => {
      const validWidth =
        Number.isFinite(nextWidth) && nextWidth > 0 ? nextWidth : null;
      if (validWidth === null || validWidth === surfaceWidthRef.current) {
        return;
      }

      const currentRenderer = rendererForWidth(surfaceWidthRef.current);
      const nextRenderer = rendererForWidth(validWidth);
      if (currentRenderer !== null && currentRenderer !== nextRenderer) {
        restoreStateRef.current =
          captureResponsiveRestoreState(boundaryElement);
      }

      surfaceWidthRef.current = validWidth;
      setSurfaceWidth(validWidth);
    };

    if (typeof ResizeObserver === "undefined") {
      updateWidth(boundaryElement.clientWidth);
      const handleResize = () => updateWidth(boundaryElement.clientWidth);
      window.addEventListener("resize", handleResize);
      return () => window.removeEventListener("resize", handleResize);
    }

    const observer = new ResizeObserver((entries) => {
      const entry = entries.find(
        (candidate) => candidate.target === boundaryElement,
      );
      if (!entry) {
        return;
      }
      updateWidth(readResizeObserverContentWidth(entry));
    });
    observer.observe(boundaryElement, { box: "content-box" });
    return () => observer.disconnect();
  }, [boundaryElement]);

  useLayoutEffect(() => {
    if (!boundaryElement || renderer === null || !restoreStateRef.current) {
      return;
    }
    restoreResponsiveState(boundaryElement, restoreStateRef.current);
    restoreStateRef.current = null;
  }, [boundaryElement, renderer]);

  return (
    <div
      ref={setBoundaryElement}
      className={[
        "chart-review-table-responsive-boundary",
        boundaryClassName ?? "",
      ]
        .filter(Boolean)
        .join(" ")}
      data-chart-review-renderer={renderer ?? "pending"}
    >
      {renderer === null ? (
        <div className="chart-review-table-pending" aria-hidden="true" />
      ) : (
        <ChartReviewTable
          {...tableProps}
          renderer={renderer}
          availableWidthPx={
            renderer === "desktop-frozen" ? surfaceWidth : null
          }
        />
      )}
    </div>
  );
}

function rendererForWidth(
  width: number | null,
): ChartReviewTableRenderer | null {
  if (width === null) {
    return null;
  }
  return width < CHART_REVIEW_TABLE_MOBILE_THRESHOLD_PX
    ? "mobile-cards"
    : "desktop-frozen";
}

function readResizeObserverContentWidth(entry: ResizeObserverEntry) {
  const contentBoxSize = entry.contentBoxSize;
  const box = Array.isArray(contentBoxSize)
    ? contentBoxSize[0]
    : contentBoxSize;
  return box?.inlineSize ?? entry.contentRect.width;
}

function captureResponsiveRestoreState(
  boundaryElement: HTMLDivElement,
): ResponsiveRestoreState {
  const activeElement = document.activeElement;
  const focusElement =
    activeElement instanceof HTMLElement &&
    boundaryElement.contains(activeElement)
      ? activeElement
      : null;
  const scrollElement = findResponsiveScrollElement(boundaryElement);
  const selection = readControlSelection(focusElement);
  return {
    focusKey:
      focusElement
        ?.closest<HTMLElement>("[data-chart-review-focus-key]")
        ?.dataset.chartReviewFocusKey ?? null,
    focusViewportOffsetLeft: focusElement
      ? focusElement.getBoundingClientRect().left -
        getScrollViewportLeft(scrollElement)
      : null,
    focusViewportOffsetTop: focusElement
      ? focusElement.getBoundingClientRect().top -
        getScrollViewportTop(scrollElement)
      : null,
    selectionDirection: selection?.direction ?? null,
    selectionEnd: selection?.end ?? null,
    selectionStart: selection?.start ?? null,
    scrollLeft: scrollElement?.scrollLeft ?? window.scrollX,
    scrollTop: scrollElement?.scrollTop ?? window.scrollY,
  };
}

function restoreResponsiveState(
  boundaryElement: HTMLDivElement,
  restoreState: ResponsiveRestoreState,
) {
  const scrollElement = findResponsiveScrollElement(boundaryElement);
  restoreScrollPosition(
    scrollElement,
    restoreState.scrollLeft,
    restoreState.scrollTop,
  );

  let focusElement: HTMLElement | null | undefined;
  if (restoreState.focusKey) {
    const focusScope = Array.from(
      boundaryElement.querySelectorAll<HTMLElement>(
        "[data-chart-review-focus-key]",
      ),
    ).find(
      (candidate) =>
        candidate.dataset.chartReviewFocusKey === restoreState.focusKey,
    );
    focusElement = focusScope && isChartReviewNavigationTarget(focusScope)
      ? focusScope
      : focusScope
        ? focusableTargetsForCell(focusScope)[0]
        : null;
    focusElement?.focus({ preventScroll: true });
    restoreControlSelection(focusElement, restoreState);
  }

  if (
    focusElement &&
    restoreState.focusViewportOffsetLeft !== null &&
    restoreState.focusViewportOffsetTop !== null
  ) {
    const currentOffsetLeft =
      focusElement.getBoundingClientRect().left -
      getScrollViewportLeft(scrollElement);
    const currentOffset =
      focusElement.getBoundingClientRect().top -
      getScrollViewportTop(scrollElement);
    const currentScrollLeft = scrollElement?.scrollLeft ?? window.scrollX;
    const currentScrollTop = scrollElement?.scrollTop ?? window.scrollY;
    restoreScrollPosition(
      scrollElement,
      currentScrollLeft +
        currentOffsetLeft -
        restoreState.focusViewportOffsetLeft,
      currentScrollTop +
        currentOffset -
        restoreState.focusViewportOffsetTop,
    );
  }
}

function getScrollViewportLeft(scrollElement: HTMLElement | null) {
  return scrollElement?.getBoundingClientRect().left ?? 0;
}

function getScrollViewportTop(scrollElement: HTMLElement | null) {
  return scrollElement?.getBoundingClientRect().top ?? 0;
}

function restoreScrollPosition(
  scrollElement: HTMLElement | null,
  scrollLeft: number,
  scrollTop: number,
) {
  if (scrollElement) {
    scrollElement.scrollLeft = clampScrollPosition(
      scrollLeft,
      scrollElement.scrollWidth,
      scrollElement.clientWidth,
    );
    scrollElement.scrollTop = clampScrollPosition(
      scrollTop,
      scrollElement.scrollHeight,
      scrollElement.clientHeight,
    );
    return;
  }

  const documentElement = document.documentElement;
  const maxScrollWidth = Math.max(
    documentElement.scrollWidth,
    document.body.scrollWidth,
  );
  const maxScrollHeight = Math.max(
    documentElement.scrollHeight,
    document.body.scrollHeight,
  );
  const nextLeft = clampScrollPosition(
    scrollLeft,
    maxScrollWidth,
    window.innerWidth,
  );
  const nextTop = clampScrollPosition(
    scrollTop,
    maxScrollHeight,
    window.innerHeight,
  );
  if (window.scrollX !== nextLeft || window.scrollY !== nextTop) {
    window.scrollTo(nextLeft, nextTop);
  }
}

function clampScrollPosition(
  value: number,
  scrollSize: number,
  viewportSize: number,
) {
  const nonNegativeValue = Math.max(value, 0);
  if (scrollSize <= 0 || viewportSize <= 0) {
    return nonNegativeValue;
  }
  return Math.min(nonNegativeValue, Math.max(scrollSize - viewportSize, 0));
}

function findResponsiveScrollElement(boundaryElement: HTMLElement) {
  let candidate = boundaryElement.parentElement;
  while (candidate) {
    const style = window.getComputedStyle(candidate);
    if (
      /(auto|overlay|scroll)/.test(
        `${style.overflow} ${style.overflowX} ${style.overflowY}`,
      )
    ) {
      return candidate;
    }
    candidate = candidate.parentElement;
  }
  return null;
}

function readControlSelection(element: HTMLElement | null) {
  if (
    !(
      element instanceof HTMLInputElement ||
      element instanceof HTMLTextAreaElement
    )
  ) {
    return null;
  }
  try {
    return {
      direction: element.selectionDirection,
      end: element.selectionEnd,
      start: element.selectionStart,
    };
  } catch {
    return null;
  }
}

function restoreControlSelection(
  element: HTMLElement | null | undefined,
  restoreState: ResponsiveRestoreState,
) {
  if (
    !(
      element instanceof HTMLInputElement ||
      element instanceof HTMLTextAreaElement
    ) ||
    restoreState.selectionStart === null ||
    restoreState.selectionEnd === null
  ) {
    return;
  }
  try {
    element.setSelectionRange(
      restoreState.selectionStart,
      restoreState.selectionEnd,
      restoreState.selectionDirection ?? undefined,
    );
  } catch {
    // Some input types do not expose a text selection.
  }
}

export function ChartReviewTable<T>(props: ChartReviewTableProps<T>) {
  if (props.renderer === "mobile-cards") {
    return <ChartReviewMobileCards {...props} />;
  }
  return <ChartReviewDesktopTable {...props} />;
}

function ChartReviewDesktopTable<T>(props: ChartReviewTableProps<T>) {
  const accessibilityId = useId();
  const rowHeaderColumn = useMemo(
    () => ({
      key: "__row_header__",
      header: props.rowHeaderLabel ?? "Section",
      width: props.rowHeaderWidth ?? CHART_REVIEW_ROW_HEADER_WIDTH,
      grow: 0,
      resizeLabel: "Section",
    }),
    [props.rowHeaderLabel, props.rowHeaderWidth],
  );
  const allColumns = useMemo(
    () => [rowHeaderColumn, ...props.columns],
    [props.columns, rowHeaderColumn],
  );
  const columnsSignature = useMemo(
    () => buildColumnLayoutSignature(allColumns),
    [allColumns],
  );
  const initialWidths = useMemo(
    () =>
      allColumns.map((column) =>
        clampWidth(
          column.width.initialPx,
          column.width.minPx,
          column.width.maxPx,
        ),
      ),
    [allColumns, columnsSignature],
  );
  const [widthModelState, setWidthModelState] = useState<WidthModelState>(
    () => ({
      layoutSignature: columnsSignature,
      widths: initialWidths,
      mode: "auto",
    }),
  );
  const [rowHeights, setRowHeights] = useState<Record<string, number>>({});

  const rowFragmentRefs = useRef<Record<string, RowFragmentRefs>>({});
  const fragmentRefCallbacks = useRef<
    Record<
      string,
      Partial<
        Record<keyof RowFragmentRefs, (node: HTMLDivElement | null) => void>
      >
    >
  >({});
  const measureFrameRef = useRef<number | null>(null);
  const rowKeySignature = props.rows.map((row) => row.key).join("|");

  useEffect(() => {
    if (widthModelState.layoutSignature === columnsSignature) {
      return;
    }
    setWidthModelState({
      layoutSignature: columnsSignature,
      widths: initialWidths,
      mode: "auto",
    });
  }, [columnsSignature, initialWidths, widthModelState.layoutSignature]);

  const columnWidths =
    widthModelState.layoutSignature === columnsSignature
      ? widthModelState.widths
      : initialWidths;
  const isManualWidthMode =
    widthModelState.layoutSignature === columnsSignature &&
    widthModelState.mode === "manual";

  const leftWidthPx = columnWidths[0] ?? rowHeaderColumn.width.initialPx;
  const rightWidths = columnWidths.slice(1);
  const availableRightWidthPx = useMemo(() => {
    if (
      isManualWidthMode ||
      props.availableWidthPx === null ||
      props.availableWidthPx === undefined
    ) {
      return null;
    }
    return props.availableWidthPx - leftWidthPx;
  }, [isManualWidthMode, leftWidthPx, props.availableWidthPx]);
  const resolvedRightWidths = useMemo(
    () =>
      distributeExtraWidth(rightWidths, props.columns, availableRightWidthPx),
    [availableRightWidthPx, props.columns, rightWidths],
  );
  const rightTemplate = toGridTemplate(resolvedRightWidths);
  const rightWidthPx = Math.round(
    resolvedRightWidths.reduce((sum, value) => sum + value, 0),
  );
  const effectiveColumnWidths = useMemo(
    () => [leftWidthPx, ...resolvedRightWidths],
    [leftWidthPx, resolvedRightWidths],
  );
  const tableContentWidthPx = useMemo(
    () =>
      Math.round(effectiveColumnWidths.reduce((sum, value) => sum + value, 0)),
    [effectiveColumnWidths],
  );
  const renderedTableWidthPx = useMemo(
    () =>
      isManualWidthMode
        ? tableContentWidthPx
        : Math.max(
            Math.round(props.availableWidthPx ?? 0),
            tableContentWidthPx,
          ),
    [isManualWidthMode, props.availableWidthPx, tableContentWidthPx],
  );
  const frozenTableStyle = useMemo(
    () =>
      ({
        "--workflow-frozen-left-width": `${leftWidthPx}px`,
        "--workflow-frozen-table-width": `${renderedTableWidthPx}px`,
      }) as CSSProperties,
    [leftWidthPx, renderedTableWidthPx],
  );

  const applyDelta = useCallback(
    (index: number, deltaPx: number, baseline = columnWidths) => {
      const column = allColumns[index];
      if (!column) {
        return;
      }

      const minWidth = column.width.minPx;
      const maxWidth = column.width.maxPx;
      const startWidth = baseline[index] ?? minWidth;
      const nextWidth = clampWidth(startWidth + deltaPx, minWidth, maxWidth);
      const nextWidths = baseline.map((value, currentIndex) =>
        currentIndex === index ? nextWidth : value,
      );
      setWidthModelState({
        layoutSignature: columnsSignature,
        widths: nextWidths,
        mode: "manual",
      });
    },
    [allColumns, columnWidths, columnsSignature],
  );

  const startResize = useCallback(
    (index: number, event: ResizeEvent) => {
      const startX = event.clientX;
      const baseline = [...effectiveColumnWidths];
      startPointerResizeSession(event, {
        onMove: (moveEvent) => {
          applyDelta(index, moveEvent.clientX - startX, baseline);
        },
      });
    },
    [applyDelta, effectiveColumnWidths],
  );

  const resizeWithKeyboard = useCallback(
    (index: number, direction: "left" | "right") => {
      applyDelta(
        index,
        direction === "right"
          ? RESIZE_KEYBOARD_DELTA_PX
          : -RESIZE_KEYBOARD_DELTA_PX,
        effectiveColumnWidths,
      );
    },
    [applyDelta, effectiveColumnWidths],
  );

  const measureRowHeights = useCallback(() => {
    const next: Record<string, number> = {};
    for (const row of props.rows) {
      const fragments = rowFragmentRefs.current[row.key];
      next[row.key] = Math.ceil(
        Math.max(
          measureRowFragmentHeight(fragments?.left),
          measureRowFragmentHeight(fragments?.right),
          0,
        ),
      );
    }
    setRowHeights((current) =>
      sameRowHeights(current, next) ? current : next,
    );
  }, [props.rows]);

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
      const callback = (node: HTMLDivElement | null) => {
        const current = rowFragmentRefs.current[rowKey] ?? {
          left: null,
          right: null,
        };
        if (current[side] === node) {
          return;
        }
        current[side] = node;
        rowFragmentRefs.current[rowKey] = current;
        queueMeasureRowHeights();
      };
      fragmentRefCallbacks.current[rowKey] ??= {};
      fragmentRefCallbacks.current[rowKey]![side] = callback;
      return callback;
    },
    [queueMeasureRowHeights],
  );

  useLayoutEffect(() => {
    queueMeasureRowHeights();
  }, [props.rows, queueMeasureRowHeights, rowKeySignature, rightTemplate]);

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
    for (const row of props.rows) {
      const fragments = rowFragmentRefs.current[row.key];
      for (const node of [fragments?.left, fragments?.right]) {
        if (!node) {
          continue;
        }
        for (const textarea of node.querySelectorAll("textarea")) {
          if (!observed.has(textarea)) {
            observer.observe(textarea);
            observed.add(textarea);
          }
        }
      }
    }
    return () => observer.disconnect();
  }, [props.rows, queueMeasureRowHeights, rowKeySignature]);

  const highlightStyle = useMemo<CSSProperties | undefined>(() => {
    if (!props.columnHighlightAnchorId || !props.columnHighlightColumnKey) {
      return undefined;
    }
    const highlightIndex = allColumns.findIndex(
      (column) => column.key === props.columnHighlightColumnKey,
    );
    if (highlightIndex < 1) {
      return undefined;
    }
    const left = effectiveColumnWidths
      .slice(0, highlightIndex)
      .reduce((sum, width) => sum + width, 0);
    const width = effectiveColumnWidths[highlightIndex];
    if (!width) {
      return undefined;
    }
    return {
      left: `${left + 6}px`,
      width: `${Math.max(width - 12, 0)}px`,
    };
  }, [
    allColumns,
    effectiveColumnWidths,
    props.columnHighlightAnchorId,
    props.columnHighlightColumnKey,
  ]);

  const renderHeaderCell = useCallback(
    (
      column: {
        key: string;
        header: ReactNode;
        headerClassName?: string;
        resizeLabel?: string;
        width: ChartReviewTableWidth;
      },
      absoluteIndex: number,
      isRowHeader = false,
      id?: string,
    ) => {
      const canResize = isFlexibleWidth(column.width);
      const isTerminalColumn = absoluteIndex === allColumns.length - 1;
      const handleClassName = [
        "column-resize-handle",
        isRowHeader ? "column-resize-handle-boundary" : "",
        isTerminalColumn ? "column-resize-handle-terminal" : "",
      ]
        .filter(Boolean)
        .join(" ");
      return (
        <div
          key={`header-${column.key}`}
          id={id}
          role="columnheader"
          data-column-key={column.key}
          className={[
            "workflow-frozen-comparison-header-cell",
            isRowHeader
              ? "workflow-frozen-comparison-header-cell--row-header"
              : "",
            canResize
              ? "workflow-frozen-comparison-header-cell--resizable"
              : "",
            column.headerClassName ?? "",
          ]
            .filter(Boolean)
            .join(" ")}
        >
          <div className="resizable-header">
            <span>{column.header}</span>
            {canResize ? (
              <button
                type="button"
                className={handleClassName}
                aria-label={`Resize ${
                  column.resizeLabel ??
                  stringifyLabel(column.header, column.key)
                } column`}
                tabIndex={-1}
                onPointerDown={(event) => startResize(absoluteIndex, event)}
                onKeyDown={(event) =>
                  handleResizeKeyDown(event, absoluteIndex, resizeWithKeyboard)
                }
              />
            ) : null}
          </div>
        </div>
      );
    },
    [allColumns, resizeWithKeyboard, startResize],
  );

  return (
    <div
      className={[
        "chart-review-table",
        "chart-review-table--desktop",
        "workflow-frozen-comparison-table",
        props.className ?? "",
      ]
        .filter(Boolean)
        .join(" ")}
      role="table"
      aria-label={props.ariaLabel}
      data-testid={props.testId}
      style={frozenTableStyle}
      onKeyDownCapture={handleChartReviewCellNavigationKeyDown}
    >
      <div className="workflow-frozen-comparison-scroll-frame">
        <div
          className="workflow-frozen-comparison-shell chart-review-table-shell"
          style={frozenTableStyle}
        >
          {props.columnHighlightAnchorId && highlightStyle ? (
            <div
              aria-hidden="true"
              className="section-table-column-highlight-anchor"
              data-tutorial-anchor={props.columnHighlightAnchorId}
              style={highlightStyle}
            />
          ) : null}
          <div className="workflow-frozen-comparison-header" role="rowgroup">
            <div className="workflow-frozen-comparison-header-pane workflow-frozen-comparison-header-pane--left">
              <div
                className="workflow-frozen-comparison-header-row workflow-frozen-comparison-header-row--left"
                role="row"
                aria-owns={props.columns
                  .map(
                    (_, columnIndex) =>
                      `${accessibilityId}-header-${columnIndex}`,
                  )
                  .join(" ")}
                style={
                  { gridTemplateColumns: `${leftWidthPx}px` } as CSSProperties
                }
              >
                {renderHeaderCell(rowHeaderColumn, 0, true)}
              </div>
            </div>
            <div className="workflow-frozen-comparison-header-pane workflow-frozen-comparison-header-pane--right">
              <div
                className="workflow-frozen-comparison-header-track"
                style={
                  {
                    width: `${rightWidthPx}px`,
                    gridTemplateColumns: rightTemplate,
                  } as CSSProperties
                }
              >
                {props.columns.map((column, index) =>
                  renderHeaderCell(
                    column,
                    index + 1,
                    false,
                    `${accessibilityId}-header-${index}`,
                  ),
                )}
              </div>
            </div>
          </div>
          <div className="workflow-frozen-comparison-body" role="rowgroup">
            <div className="workflow-frozen-comparison-body-pane workflow-frozen-comparison-body-pane--left">
              {props.rows.map((row, rowIndex) => {
                const rowHeight = rowHeights[row.key]
                  ? `${rowHeights[row.key]}px`
                  : undefined;
                return (
                  <div
                    key={`${row.key}:left`}
                    ref={setFragmentRef(row.key, "left")}
                    role="row"
                    aria-owns={props.columns
                      .map(
                        (_, columnIndex) =>
                          `${accessibilityId}-cell-${rowIndex}-${columnIndex}`,
                      )
                      .join(" ")}
                    className={[
                      "workflow-frozen-comparison-row",
                      row.invalid ? "section-invalid" : "",
                      row.className ?? "",
                    ]
                      .filter(Boolean)
                      .join(" ")}
                    style={{ height: rowHeight } as CSSProperties}
                  >
                    <div
                      role="rowheader"
                      className="workflow-frozen-comparison-row-header-cell"
                    >
                      {props.renderRowHeader ? (
                        props.renderRowHeader(row)
                      ) : (
                        <ChartReviewSectionLabel
                          sectionKey={row.key}
                          fallbackLabel={row.label}
                          helpText={row.helpText}
                          focusKey={`rows.${row.key}.section-help`}
                        />
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
            <div className="workflow-frozen-comparison-body-pane workflow-frozen-comparison-body-pane--right">
              <div
                className="workflow-frozen-comparison-body-track"
                style={{ width: `${rightWidthPx}px` } as CSSProperties}
              >
                {props.rows.map((row, rowIndex) => {
                  const rowHeight = rowHeights[row.key]
                    ? `${rowHeights[row.key]}px`
                    : undefined;
                  return (
                    <div
                      key={`${row.key}:right`}
                      ref={setFragmentRef(row.key, "right")}
                      data-testid={row.testId}
                      className={[
                        "workflow-frozen-comparison-row",
                        row.invalid ? "section-invalid" : "",
                        row.className ?? "",
                      ]
                        .filter(Boolean)
                        .join(" ")}
                      style={
                        {
                          gridTemplateColumns: rightTemplate,
                          height: rowHeight,
                        } as CSSProperties
                      }
                    >
                      {props.columns.map((column, columnIndex) => (
                        <div
                          key={`${row.key}:${column.key}`}
                          id={`${accessibilityId}-cell-${rowIndex}-${columnIndex}`}
                          role="cell"
                          data-column-key={column.key}
                          data-chart-review-nav-row={rowIndex}
                          data-chart-review-nav-col={columnIndex}
                          onKeyDownCapture={
                            handleChartReviewCellNavigationKeyDown
                          }
                          className={[
                            "workflow-frozen-comparison-cell",
                            typeof column.cellClassName === "function"
                              ? (column.cellClassName(row) ?? "")
                              : (column.cellClassName ?? ""),
                          ]
                            .filter(Boolean)
                            .join(" ")}
                        >
                          {column.renderDesktopCell(row)}
                        </div>
                      ))}
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function ChartReviewMobileCards<T>(props: ChartReviewTableProps<T>) {
  const headerColumns = props.columns.filter(
    (column) =>
      column.kind === "action" &&
      (column.mobilePlacement ?? "header") === "header",
  );
  const bodyColumns = props.columns.filter(
    (column) => !headerColumns.includes(column),
  );

  return (
    <div
      className={[
        "chart-review-table",
        "chart-review-table--mobile",
        "chart-review-mobile-cards",
        props.className ?? "",
      ]
        .filter(Boolean)
        .join(" ")}
      aria-label={props.ariaLabel}
      data-testid={props.testId}
      onKeyDownCapture={handleChartReviewCellNavigationKeyDown}
    >
      {props.rows.map((row, rowIndex) => (
        <div
          key={row.key}
          className={[
            "chart-review-mobile-card",
            row.invalid ? "field-invalid" : "",
            row.className ?? "",
          ]
            .filter(Boolean)
            .join(" ")}
          data-testid={row.testId}
        >
          <div className="chart-review-mobile-card-header">
            <div className="chart-review-mobile-card-title">
              {props.renderRowHeader ? (
                props.renderRowHeader(row)
              ) : (
                <ChartReviewSectionLabel
                  sectionKey={row.key}
                  fallbackLabel={row.label}
                  helpText={row.helpText}
                  focusKey={`rows.${row.key}.section-help`}
                />
              )}
            </div>
            {headerColumns.length ? (
              <div className="chart-review-mobile-card-actions">
                {headerColumns.map((column) => (
                  <div
                    key={`${row.key}:${column.key}:header`}
                    data-chart-review-nav-row={rowIndex}
                    data-chart-review-nav-col={props.columns.indexOf(column)}
                    onKeyDownCapture={handleChartReviewCellNavigationKeyDown}
                    className={[
                      "chart-review-mobile-card-action",
                      typeof column.cellClassName === "function"
                        ? (column.cellClassName(row) ?? "")
                        : (column.cellClassName ?? ""),
                    ]
                      .filter(Boolean)
                      .join(" ")}
                  >
                    {(column.renderMobileCell ?? column.renderDesktopCell)(row)}
                  </div>
                ))}
              </div>
            ) : null}
          </div>
          <div className="chart-review-mobile-card-body">
            {bodyColumns.map((column) => {
              const label =
                column.mobileLabel === undefined
                  ? column.header
                  : column.mobileLabel;
              return (
                <div
                  key={`${row.key}:${column.key}:body`}
                  data-chart-review-nav-row={rowIndex}
                  data-chart-review-nav-col={props.columns.indexOf(column)}
                  onKeyDownCapture={handleChartReviewCellNavigationKeyDown}
                  className={[
                    "chart-review-mobile-card-field",
                    typeof column.cellClassName === "function"
                      ? (column.cellClassName(row) ?? "")
                      : (column.cellClassName ?? ""),
                  ]
                    .filter(Boolean)
                    .join(" ")}
                >
                  {label !== null ? (
                    <div className="chart-review-mobile-card-field-label">
                      {label}
                    </div>
                  ) : null}
                  <div className="chart-review-mobile-card-field-value">
                    {(column.renderMobileCell ?? column.renderDesktopCell)(row)}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}

function buildColumnLayoutSignature(columns: ColumnLayoutConfig[]) {
  return columns
    .map((column) =>
      [
        column.key,
        column.width.initialPx,
        column.width.minPx,
        column.width.maxPx ?? "",
        column.grow ?? 0,
      ].join(":"),
    )
    .join("|");
}

function clampWidth(value: number, minWidth: number, maxWidth?: number) {
  const min = Math.max(48, Math.round(minWidth));
  const max =
    maxWidth === undefined
      ? Number.POSITIVE_INFINITY
      : Math.max(min, Math.round(maxWidth));
  return Math.max(min, Math.min(max, Math.round(value)));
}

function distributeExtraWidth<T>(
  widths: number[],
  columns: ChartReviewTableColumn<T>[],
  availableWidthPx: number | null,
) {
  if (availableWidthPx === null) {
    return widths;
  }
  const totalWidth = widths.reduce((sum, width) => sum + width, 0);
  const extraWidth = Math.max(Math.round(availableWidthPx) - totalWidth, 0);
  if (extraWidth === 0) {
    return widths;
  }

  let growColumns = columns
    .map((column, index) => ({
      index,
      grow: column.grow ?? 0,
      maxWidth: column.width.maxPx,
    }))
    .filter(
      (column) =>
        column.grow > 0 &&
        getGrowCapacity(widths[column.index] ?? 0, column.maxWidth) > 0,
    );
  if (!growColumns.length) {
    return widths;
  }

  const nextWidths = [...widths];
  let remainingExtra = extraWidth;
  while (remainingExtra > 0 && growColumns.length > 0) {
    const totalGrow = growColumns.reduce((sum, column) => sum + column.grow, 0);
    let allocationRemainder = remainingExtra;
    let distributed = 0;

    for (const [growIndex, growColumn] of growColumns.entries()) {
      const isLastGrowColumn = growIndex === growColumns.length - 1;
      const share = isLastGrowColumn
        ? allocationRemainder
        : Math.floor((remainingExtra * growColumn.grow) / totalGrow);
      allocationRemainder -= share;

      const capacity = getGrowCapacity(
        nextWidths[growColumn.index] ?? 0,
        growColumn.maxWidth,
      );
      const applied = Math.min(share, capacity);
      nextWidths[growColumn.index] =
        (nextWidths[growColumn.index] ?? 0) + applied;
      distributed += applied;
    }

    if (distributed === 0) {
      break;
    }
    remainingExtra -= distributed;
    growColumns = growColumns.filter(
      (column) =>
        getGrowCapacity(nextWidths[column.index] ?? 0, column.maxWidth) > 0,
    );
  }

  return nextWidths;
}

function getGrowCapacity(width: number, maxWidth: number | undefined) {
  if (maxWidth === undefined) {
    return Number.POSITIVE_INFINITY;
  }
  return Math.max(Math.round(maxWidth) - width, 0);
}

function sameRowHeights(
  left: Record<string, number>,
  right: Record<string, number>,
) {
  const leftKeys = Object.keys(left);
  const rightKeys = Object.keys(right);
  return (
    leftKeys.length === rightKeys.length &&
    leftKeys.every((key) => left[key] === right[key])
  );
}

function measureRowFragmentHeight(node: HTMLDivElement | null | undefined) {
  if (!node) {
    return 0;
  }

  const previousHeight = node.style.height;
  node.style.height = "";
  try {
    const rowRect = node.getBoundingClientRect();
    let height = Math.max(rowRect.height, node.scrollHeight);

    for (const child of Array.from(node.children)) {
      if (!(child instanceof HTMLElement)) {
        continue;
      }
      const childRect = child.getBoundingClientRect();
      height = Math.max(height, childRect.bottom - rowRect.top);
    }

    for (const textarea of node.querySelectorAll("textarea")) {
      const textareaRect = textarea.getBoundingClientRect();
      const cell = textarea.closest(".workflow-frozen-comparison-cell");
      const cellPaddingBottom =
        cell instanceof HTMLElement && typeof window !== "undefined"
          ? parseCssPx(window.getComputedStyle(cell).paddingBottom)
          : 0;
      height = Math.max(
        height,
        textareaRect.bottom - rowRect.top + cellPaddingBottom,
      );
    }

    return height;
  } finally {
    node.style.height = previousHeight;
  }
}

function parseCssPx(value: string) {
  const parsed = Number.parseFloat(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function toGridTemplate(widths: number[]) {
  return widths
    .map((value) => `${Math.max(48, Math.round(value))}px`)
    .join(" ");
}

function isFlexibleWidth(width: ChartReviewTableWidth) {
  return width.maxPx === undefined || width.maxPx > width.minPx;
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

export function handleChartReviewCellNavigationKeyDown(
  event: ReactKeyboardEvent<HTMLElement>,
) {
  const direction = navigationDirectionForKey(event.key);
  if (!direction) {
    return;
  }

  const target = event.target;
  if (!(target instanceof HTMLElement)) {
    return;
  }
  // Custom assessment controls can retain native arrow-key behavior.
  if (target.closest('[data-chart-review-native-keys="true"]')) {
    return;
  }
  if (!shouldNavigateFromTarget(target, direction)) {
    return;
  }

  const currentCell = target.closest(CHART_REVIEW_NAV_CELL_SELECTOR);
  const eventRoot = event.currentTarget;
  const table = eventRoot.closest(".chart-review-table") ?? eventRoot;
  if (
    !(currentCell instanceof HTMLElement) ||
    !(table instanceof HTMLElement)
  ) {
    return;
  }
  const currentRow = Number(currentCell.dataset.chartReviewNavRow);
  const currentColumn = Number(currentCell.dataset.chartReviewNavCol);
  if (!Number.isInteger(currentRow) || !Number.isInteger(currentColumn)) {
    return;
  }

  const currentCellTarget =
    direction === "up" || direction === "down"
      ? findVerticalTargetWithinCell(currentCell, target, direction)
      : null;
  const nextTarget = findChartReviewNavigationTarget(
    table,
    currentRow,
    currentColumn,
    direction,
  );
  const targetToFocus = currentCellTarget ?? nextTarget;
  if (!targetToFocus) {
    return;
  }

  event.preventDefault();
  event.stopPropagation();
  targetToFocus.focus();
}

function navigationDirectionForKey(key: string) {
  if (key === "ArrowUp") {
    return "up";
  }
  if (key === "ArrowDown") {
    return "down";
  }
  if (key === "ArrowLeft") {
    return "left";
  }
  if (key === "ArrowRight") {
    return "right";
  }
  return null;
}

type ChartReviewNavigationDirection = NonNullable<
  ReturnType<typeof navigationDirectionForKey>
>;

function shouldNavigateFromTarget(
  target: HTMLElement,
  direction: ChartReviewNavigationDirection,
) {
  if (target instanceof HTMLTextAreaElement || isTextEntryInput(target)) {
    return isTextEntryAtNavigationBoundary(target, direction);
  }
  return true;
}

function isTextEntryInput(target: HTMLElement): target is HTMLInputElement {
  return (
    target instanceof HTMLInputElement &&
    ![
      "button",
      "checkbox",
      "color",
      "file",
      "hidden",
      "image",
      "radio",
      "range",
      "reset",
      "submit",
    ].includes(target.type)
  );
}

function isTextEntryAtNavigationBoundary(
  target: HTMLTextAreaElement | HTMLInputElement,
  direction: ChartReviewNavigationDirection,
) {
  const selectionStart = target.selectionStart;
  const selectionEnd = target.selectionEnd;
  if (
    selectionStart === null ||
    selectionEnd === null ||
    selectionStart !== selectionEnd
  ) {
    return false;
  }

  if (direction === "left") {
    return selectionStart === 0;
  }
  if (direction === "right") {
    return selectionEnd === target.value.length;
  }
  if (direction === "up") {
    return !target.value.slice(0, selectionStart).includes("\n");
  }
  return !target.value.slice(selectionEnd).includes("\n");
}

function findChartReviewNavigationTarget(
  table: HTMLElement,
  currentRow: number,
  currentColumn: number,
  direction: ChartReviewNavigationDirection,
) {
  const candidates = Array.from(
    table.querySelectorAll<HTMLElement>(CHART_REVIEW_NAV_CELL_SELECTOR),
  )
    .map((cell) => ({
      cell,
      focusTarget: focusableTargetsForCell(cell)[0] ?? null,
      row: Number(cell.dataset.chartReviewNavRow),
      column: Number(cell.dataset.chartReviewNavCol),
    }))
    .filter(
      (candidate) =>
        candidate.focusTarget !== null &&
        Number.isInteger(candidate.row) &&
        Number.isInteger(candidate.column),
    );

  const nextCandidate =
    direction === "right"
      ? candidates
          .filter(
            (candidate) =>
              candidate.row === currentRow && candidate.column > currentColumn,
          )
          .sort((left, right) => left.column - right.column)[0]
      : direction === "left"
        ? candidates
            .filter(
              (candidate) =>
                candidate.row === currentRow &&
                candidate.column < currentColumn,
            )
            .sort((left, right) => right.column - left.column)[0]
        : direction === "down"
          ? findClosestColumnCell(candidates, currentRow, currentColumn, "down")
          : findClosestColumnCell(candidates, currentRow, currentColumn, "up");

  return nextCandidate ? preferredFocusTargetForCell(nextCandidate.cell) : null;
}

function focusableTargetsForCell(cell: HTMLElement) {
  return Array.from(
    cell.querySelectorAll<HTMLElement>(CHART_REVIEW_NAV_FOCUSABLE_SELECTOR),
  ).filter(isChartReviewNavigationTarget);
}

function isChartReviewNavigationTarget(target: HTMLElement) {
  // Tab visits native selects. Arrow navigation must not enter a select
  // and turn the next row-navigation keystroke into a grade change.
  if (target.closest('[data-chart-review-native-keys="true"]')) {
    return false;
  }
  if (!target.matches(CHART_REVIEW_NAV_FOCUSABLE_SELECTOR)) {
    return false;
  }
  if (
    target instanceof HTMLButtonElement ||
    target instanceof HTMLInputElement ||
    target instanceof HTMLSelectElement ||
    target instanceof HTMLTextAreaElement
  ) {
    return !target.disabled && !isDisabledByFieldset(target);
  }
  return true;
}

function isDisabledByFieldset(target: HTMLElement) {
  let fieldset = target.closest<HTMLFieldSetElement>("fieldset[disabled]");
  while (fieldset) {
    const firstLegend = Array.from(fieldset.children).find(
      (child): child is HTMLLegendElement => child instanceof HTMLLegendElement,
    );
    if (!firstLegend?.contains(target)) {
      return true;
    }
    fieldset = fieldset.parentElement?.closest<HTMLFieldSetElement>(
      "fieldset[disabled]",
    ) ?? null;
  }
  return false;
}

function preferredFocusTargetForCell(cell: HTMLElement) {
  const focusables = focusableTargetsForCell(cell);
  const checkedRadio = focusables.find(
    (candidate): candidate is HTMLInputElement =>
      candidate instanceof HTMLInputElement &&
      candidate.type === "radio" &&
      candidate.checked,
  );
  return checkedRadio ?? focusables[0] ?? null;
}

function findVerticalTargetWithinCell(
  cell: HTMLElement,
  target: HTMLElement,
  direction: "up" | "down",
) {
  const focusables = focusableTargetsForCell(cell);
  const currentIndex = focusables.findIndex(
    (candidate) => candidate === target || candidate.contains(target),
  );
  if (currentIndex < 0) {
    return null;
  }

  if (target instanceof HTMLInputElement && target.type === "radio") {
    const fieldset = target.closest("fieldset");
    const candidates =
      direction === "down"
        ? focusables.slice(currentIndex + 1)
        : focusables.slice(0, currentIndex).reverse();
    return (
      candidates.find((candidate) => !fieldset?.contains(candidate)) ?? null
    );
  }

  const candidates =
    direction === "down"
      ? focusables.slice(currentIndex + 1)
      : focusables.slice(0, currentIndex).reverse();
  const candidate = candidates[0];
  if (!candidate) {
    return null;
  }
  const candidateFieldset = candidate.closest("fieldset");
  if (candidateFieldset) {
    return preferredFocusTargetForCell(candidateFieldset) ?? candidate;
  }
  return candidate;
}

function findClosestColumnCell(
  candidates: Array<{
    cell: HTMLElement;
    focusTarget: HTMLElement | null;
    row: number;
    column: number;
  }>,
  currentRow: number,
  currentColumn: number,
  direction: "up" | "down",
) {
  const rowCandidates = candidates.filter((candidate) =>
    direction === "down"
      ? candidate.row > currentRow
      : candidate.row < currentRow,
  );
  const nextRow = rowCandidates
    .map((candidate) => candidate.row)
    .sort((left, right) =>
      direction === "down" ? left - right : right - left,
    )[0];
  if (nextRow === undefined) {
    return null;
  }
  return (
    rowCandidates
      .filter((candidate) => candidate.row === nextRow)
      .sort(
        (left, right) =>
          Math.abs(left.column - currentColumn) -
          Math.abs(right.column - currentColumn),
      )[0] ?? null
  );
}

function stringifyLabel(label: ReactNode, fallback: string) {
  return typeof label === "string" ? label : fallback;
}
