export const CHART_TOOLTIP_VIEWPORT_PADDING_PX = 12;
export const CHART_TOOLTIP_POINTER_OFFSET_PX = 12;
export const CHART_TOOLTIP_VERTICAL_OFFSET_PX = 18;
export const CHART_TOOLTIP_MAX_WIDTH_PX = 220;
export const CHART_TOOLTIP_FOCUS_INSET_PX = 16;

export type ChartTooltipPlotBounds = Pick<DOMRect, "left" | "top" | "width">;

export function calculateChartTooltipPosition(args: {
  bounds: ChartTooltipPlotBounds;
  clientX: number;
  clientY: number;
  widthPx?: number;
  scrollLeft?: number;
}) {
  const widthPx = args.widthPx ?? CHART_TOOLTIP_MAX_WIDTH_PX;
  const scrollLeft = args.scrollLeft ?? 0;
  const minX = scrollLeft + CHART_TOOLTIP_VIEWPORT_PADDING_PX;
  const desiredX =
    scrollLeft +
    args.clientX -
    args.bounds.left +
    CHART_TOOLTIP_POINTER_OFFSET_PX;
  const maxX = Math.max(
    minX,
    scrollLeft +
      args.bounds.width -
      widthPx -
      CHART_TOOLTIP_VIEWPORT_PADDING_PX,
  );

  return {
    x: Math.max(
      minX,
      Math.min(desiredX, maxX),
    ),
    y: Math.max(
      CHART_TOOLTIP_VIEWPORT_PADDING_PX,
      args.clientY - args.bounds.top - CHART_TOOLTIP_VERTICAL_OFFSET_PX,
    ),
  };
}

export function calculateChartTooltipFocusPosition(args?: {
  scrollLeft?: number;
}) {
  const scrollLeft = args?.scrollLeft ?? 0;
  return {
    x: scrollLeft + CHART_TOOLTIP_FOCUS_INSET_PX,
    y: CHART_TOOLTIP_FOCUS_INSET_PX,
  };
}

export function resolveChartTooltipPosition(
  plotElement: HTMLElement | null,
  event: Pick<MouseEvent, "clientX" | "clientY">,
  widthPx?: number,
) {
  const bounds = plotElement?.getBoundingClientRect();
  if (!bounds) {
    return null;
  }
  const scrollLeft = plotElement?.scrollLeft ?? 0;
  return calculateChartTooltipPosition({
    bounds,
    clientX: event.clientX,
    clientY: event.clientY,
    widthPx,
    scrollLeft,
  });
}

export function resolveChartTooltipFocusPosition(
  plotElement: HTMLElement | null,
) {
  return calculateChartTooltipFocusPosition({
    scrollLeft: plotElement?.scrollLeft ?? 0,
  });
}
