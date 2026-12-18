import {
  type CSSProperties,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
  useEffect,
  useMemo,
  useState,
} from "react";

import { localBrowserStorage } from "../../browserStorage";
import { startPointerResizeSession } from "./pointerResizeSession";

type ResizableColumn = {
  key: string;
  label: ReactNode;
  className?: string;
};

type ResizeEvent = ReactPointerEvent<HTMLButtonElement>;

const MIN_COLUMN_WIDTH = 8;
const DEFAULT_TABLE_WIDTH_PERCENT = 100;

type UseResizableColumnsOptions = {
  initialWidths: number[];
  storageKey?: string;
  minWidthsPercent?: number[];
  minWidthsPx?: number[];
};

export function useResizableColumns(
  initialWidths: number[],
  storageKey?: string,
): ReturnType<typeof useResizableColumnsInternal>;
export function useResizableColumns(
  options: UseResizableColumnsOptions,
): ReturnType<typeof useResizableColumnsInternal>;
export function useResizableColumns(
  initialWidthsOrOptions: number[] | UseResizableColumnsOptions,
  storageKey?: string,
) {
  const options = Array.isArray(initialWidthsOrOptions)
    ? { initialWidths: initialWidthsOrOptions, storageKey }
    : initialWidthsOrOptions;
  return useResizableColumnsInternal(options);
}

function useResizableColumnsInternal(options: UseResizableColumnsOptions) {
  const initialWidthsSignature = options.initialWidths.join(",");
  const minWidthsSignature = options.minWidthsPercent?.join(",");
  const minimums = useMemo(() => options.minWidthsPercent, [minWidthsSignature]);
  const validatedInitialWidths = useMemo(
    () => normalizeWidths(options.initialWidths, minimums),
    [initialWidthsSignature, minimums],
  );
  const [widths, setWidths] = useState<number[]>(() =>
    readStoredWidths(options.storageKey, validatedInitialWidths, minimums),
  );

  useEffect(() => {
    setWidths((current) => {
      const next = readStoredWidths(options.storageKey, validatedInitialWidths, minimums);
      return sameWidths(current, next) ? current : next;
    });
  }, [options.storageKey, validatedInitialWidths, minimums]);

  const persistAndSetWidths = (next: number[]) => {
    setWidths(next);
    if (!options.storageKey) {
      return;
    }
    localBrowserStorage.setJson(options.storageKey, next);
  };

  const applyDelta = (
    index: number,
    tableElement: HTMLTableElement | null,
    deltaPercent: number,
    baseline = widths,
  ) => {
    if (!tableElement) {
      return;
    }
    const tableWidth = tableElement.getBoundingClientRect().width || 1;
    const tableWidthPercent = resolveTableWidthPercent(baseline);
    const leftMin = resolveMinimumWidthPercent(index, tableWidth, tableWidthPercent, options);
    const left = Math.max(leftMin, baseline[index] + deltaPercent);
    const next = baseline.map((value, currentIndex) => {
      if (currentIndex === index) {
        return left;
      }
      return value;
    });
    persistAndSetWidths(sanitizeWidths(next, minimums));
  };

  const startResize = (index: number, tableElement: HTMLTableElement | null, event: ResizeEvent) => {
    if (!tableElement) {
      return;
    }
    const startX = "clientX" in event ? event.clientX : 0;
    const tableWidth = tableElement.getBoundingClientRect().width || 1;
    const baseline = [...widths];
    const baseTableWidth = resolveBaseTableWidth(tableWidth, baseline);
    startPointerResizeSession(event, {
      onMove: (moveEvent) => {
        const deltaPercent = ((moveEvent.clientX - startX) / baseTableWidth) * 100;
        applyDelta(index, tableElement, deltaPercent, baseline);
      },
    });
  };

  const resizeWithKeyboard = (
    index: number,
    tableElement: HTMLTableElement | null,
    direction: "left" | "right",
  ) => {
    const tableWidth = tableElement?.getBoundingClientRect().width || 1;
    const pixelDelta = direction === "right" ? 24 : -24;
    const deltaPercent = (pixelDelta / resolveBaseTableWidth(tableWidth, widths)) * 100;
    applyDelta(index, tableElement, deltaPercent);
  };

  return {
    widths,
    tableWidthPercent: resolveTableWidthPercent(widths),
    startResize,
    resizeWithKeyboard,
    setWidths: persistAndSetWidths,
  };
}

function resolveMinimumWidthPercent(
  index: number,
  tableWidth: number,
  tableWidthPercent: number,
  options: UseResizableColumnsOptions,
) {
  const minPercent = options.minWidthsPercent?.[index] ?? MIN_COLUMN_WIDTH;
  const minWidthPx = options.minWidthsPx?.[index];
  if (!minWidthPx || tableWidth <= 0) {
    return minPercent;
  }
  const baseTableWidth = (tableWidth / tableWidthPercent) * DEFAULT_TABLE_WIDTH_PERCENT;
  return Math.max(minPercent, (minWidthPx / baseTableWidth) * 100);
}

function resolveTableWidthPercent(widths: number[]) {
  return sumWidths(widths) || DEFAULT_TABLE_WIDTH_PERCENT;
}

function resolveBaseTableWidth(tableWidth: number, widths: number[]) {
  const tableWidthPercent = resolveTableWidthPercent(widths);
  return tableWidth / (tableWidthPercent / DEFAULT_TABLE_WIDTH_PERCENT) || 1;
}

export function ResizableTableHeaderRow(props: {
  columns: ResizableColumn[];
  widths: number[];
  tableElement: HTMLTableElement | null;
  stickyColumnCount?: number;
  startResize: (index: number, tableElement: HTMLTableElement | null, event: ResizeEvent) => void;
  resizeWithKeyboard?: (
    index: number,
    tableElement: HTMLTableElement | null,
    direction: "left" | "right",
  ) => void;
  resizeHandleTabIndex?: number;
}) {
  const tableWidthPercent = resolveTableWidthPercent(props.widths);

  return (
    <>
      <colgroup>
        {props.widths.map((width, index) => {
          return (
            <col
              key={`${props.columns[index]?.key ?? index}-col`}
              style={{ width: `${(width / tableWidthPercent) * 100}%` }}
            />
          );
        })}
      </colgroup>
      <thead>
        <tr>
          {props.columns.map((column, index) => (
            <th
              key={column.key}
              className={[
                column.className,
                index < (props.stickyColumnCount ?? 0)
                  ? `sticky-pinned-column sticky-pinned-column-${index}`
                  : "",
              ]
                .filter(Boolean)
                .join(" ")}
            >
              <div className="resizable-header">
                <span>{column.label}</span>
                {index < props.columns.length - 1 ? (
                  <button
                    type="button"
                    className="column-resize-handle"
                    aria-label={`Resize ${stringifyLabel(column.label)} column`}
                    tabIndex={props.resizeHandleTabIndex}
                    onPointerDown={(event) => props.startResize(index, props.tableElement, event)}
                    onKeyDown={(event) => {
                      if (!props.resizeWithKeyboard) {
                        return;
                      }
                      if (event.key === "ArrowLeft") {
                        event.preventDefault();
                        props.resizeWithKeyboard(index, props.tableElement, "left");
                      }
                      if (event.key === "ArrowRight") {
                        event.preventDefault();
                        props.resizeWithKeyboard(index, props.tableElement, "right");
                      }
                    }}
                  />
                ) : null}
              </div>
            </th>
          ))}
        </tr>
      </thead>
    </>
  );
}

export function ResizableDataTable(props: {
  className?: string;
  initialWidths: number[];
  minWidthsPercent?: number[];
  minWidthsPx?: number[];
  columns: ResizableColumn[];
  children: ReactNode;
  style?: CSSProperties;
  storageKey?: string;
  stickyColumnCount?: number;
  stickyHeader?: boolean;
  tableMinWidth?: number | string;
  scrollContainerClassName?: string;
}) {
  const { widths, tableWidthPercent, startResize, resizeWithKeyboard } = useResizableColumns({
    initialWidths: props.initialWidths,
    minWidthsPercent: props.minWidthsPercent,
    minWidthsPx: props.minWidthsPx,
    storageKey: props.storageKey,
  });
  const [tableElement, setTableElement] = useState<HTMLTableElement | null>(null);
  const [tableWidth, setTableWidth] = useState(0);

  useEffect(() => {
    if (!tableElement) {
      setTableWidth(0);
      return;
    }

    const measure = () => {
      setTableWidth(tableElement.getBoundingClientRect().width || 0);
    };
    measure();

    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", measure);
      return () => {
        window.removeEventListener("resize", measure);
      };
    }

    const observer = new ResizeObserver(() => {
      measure();
    });
    observer.observe(tableElement);
    return () => {
      observer.disconnect();
    };
  }, [tableElement]);

  const stickyStyle = useMemo(() => {
    const next = { ...(props.style ?? {}) } as CSSProperties & Record<string, string>;
    if (props.tableMinWidth !== undefined) {
      next.minWidth =
        typeof props.tableMinWidth === "number" ? `${props.tableMinWidth}px` : props.tableMinWidth;
    }
    next.width = `${tableWidthPercent}%`;
    if (!props.stickyColumnCount || !tableElement) {
      return next;
    }
    let leftOffsetPx = 0;
    for (let index = 0; index < props.stickyColumnCount; index += 1) {
      next[`--sticky-col-${index}-left`] = `${leftOffsetPx}px`;
      leftOffsetPx += ((widths[index] ?? 0) / tableWidthPercent) * tableWidth;
    }
    return next;
  }, [
    props.stickyColumnCount,
    props.style,
    props.tableMinWidth,
    tableElement,
    tableWidth,
    tableWidthPercent,
    widths,
  ]);

  const tableClassName = [props.className, props.stickyHeader ? "resizable-data-table--sticky-header" : ""]
    .filter(Boolean)
    .join(" ");

  const table = (
    <table ref={setTableElement} className={tableClassName} style={stickyStyle}>
      <ResizableTableHeaderRow
        columns={props.columns}
        widths={widths}
        tableElement={tableElement}
        stickyColumnCount={props.stickyColumnCount}
        startResize={startResize}
        resizeWithKeyboard={resizeWithKeyboard}
      />
      <tbody>{props.children}</tbody>
    </table>
  );

  if (props.scrollContainerClassName) {
    return <div className={props.scrollContainerClassName}>{table}</div>;
  }

  return table;
}

function readStoredWidths(storageKey: string | undefined, fallback: number[], minimums?: number[]) {
  if (!storageKey) {
    return fallback;
  }
  const parsed = localBrowserStorage.getJson<unknown>(storageKey);
  if (
    !Array.isArray(parsed) ||
    parsed.length !== fallback.length ||
    !parsed.every((value) => typeof value === "number" && Number.isFinite(value) && value > 0)
  ) {
    return fallback;
  }
  return sanitizeWidths(parsed, minimums);
}

function normalizeWidths(widths: number[], minimums?: number[]) {
  if (!widths.length) {
    return widths;
  }
  const positive = sanitizeWidths(widths, minimums);
  const total = positive.reduce((sum, value) => sum + value, 0) || 1;
  return positive.map((value) => (value / total) * 100);
}

function sanitizeWidths(widths: number[], minimums?: number[]) {
  return widths.map((value, index) => Math.max(minimums?.[index] ?? MIN_COLUMN_WIDTH, Number(value) || MIN_COLUMN_WIDTH));
}

function sumWidths(widths: number[]) {
  return widths.reduce((sum, value) => sum + value, 0);
}

function sameWidths(left: number[], right: number[]) {
  return left.length === right.length && left.every((value, index) => value === right[index]);
}

function stringifyLabel(label: ReactNode) {
  return typeof label === "string" ? label : "adjacent columns";
}
