import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { CompletionTrendChart } from "./AdminDashboardCharts";
import {
  CHART_TOOLTIP_FOCUS_INSET_PX,
  CHART_TOOLTIP_MAX_WIDTH_PX,
  CHART_TOOLTIP_VIEWPORT_PADDING_PX,
  calculateChartTooltipFocusPosition,
  calculateChartTooltipPosition,
} from "./chartTooltipPosition";

describe("calculateChartTooltipPosition", () => {
  it("follows the pointer offset when the plot is wide enough", () => {
    expect(
      calculateChartTooltipPosition({
        bounds: { left: 100, top: 50, width: 500 },
        clientX: 260,
        clientY: 110,
      }),
    ).toEqual({ x: 172, y: 42 });
  });

  it("clamps to the left padding when the plot is narrower than the tooltip", () => {
    expect(
      calculateChartTooltipPosition({
        bounds: { left: 100, top: 50, width: 180 },
        clientX: 160,
        clientY: 110,
      }),
    ).toEqual({ x: CHART_TOOLTIP_VIEWPORT_PADDING_PX, y: 42 });
  });

  it("clamps to the right bound when the pointer is near the edge", () => {
    expect(
      calculateChartTooltipPosition({
        bounds: { left: 100, top: 50, width: 300 },
        clientX: 390,
        clientY: 110,
      }),
    ).toEqual({
      x: 300 - CHART_TOOLTIP_MAX_WIDTH_PX - CHART_TOOLTIP_VIEWPORT_PADDING_PX,
      y: 42,
    });
  });

  it("clamps to the top padding when the pointer is near the top edge", () => {
    expect(
      calculateChartTooltipPosition({
        bounds: { left: 100, top: 100, width: 400 },
        clientX: 200,
        clientY: 105,
      }),
    ).toEqual({ x: 112, y: CHART_TOOLTIP_VIEWPORT_PADDING_PX });
  });

  it("keeps the tooltip aligned to the visible viewport when the plot is horizontally scrolled", () => {
    expect(
      calculateChartTooltipPosition({
        bounds: { left: 100, top: 50, width: 300 },
        clientX: 140,
        clientY: 110,
        scrollLeft: 240,
      }),
    ).toEqual({ x: 292, y: 42 });
  });
});

describe("calculateChartTooltipFocusPosition", () => {
  it("places focus tooltips inside the visible viewport for scrolled plots", () => {
    expect(calculateChartTooltipFocusPosition({ scrollLeft: 240 })).toEqual({
      x: 240 + CHART_TOOLTIP_FOCUS_INSET_PX,
      y: CHART_TOOLTIP_FOCUS_INSET_PX,
    });
  });
});

describe("CompletionTrendChart", () => {
  it("keeps the tooltip visible when the chart plot is narrow", () => {
    render(
      <CompletionTrendChart
        resolution="block"
        onResolutionChange={vi.fn()}
        bars={[
          {
            key: "block-1",
            label: "Block 1",
            tooltipLabel: "Block 1",
            counts: {
              chart_review_plan_creation: 1,
              anes_a_eval: 0,
              anes_b_eval: 0,
              anes_c_eval: 0,
              anes_d_eval: 0,
            },
            total: 1,
          },
        ]}
      />,
    );

    const plot = document.querySelector(".dashboard-chart-plot") as HTMLDivElement | null;
    expect(plot).not.toBeNull();
    Object.defineProperty(plot, "getBoundingClientRect", {
      configurable: true,
      value: () => ({
        left: 100,
        top: 50,
        width: 180,
        height: 240,
        right: 280,
        bottom: 290,
        x: 100,
        y: 50,
        toJSON: () => ({}),
      }),
    });

    fireEvent.mouseEnter(
      screen.getByRole("button", {
        name: "Completed tasks for Block 1. Total 1.",
      }),
      { clientX: 160, clientY: 90 },
    );

    const tooltip = document.querySelector(".dashboard-chart-tooltip") as HTMLDivElement | null;
    expect(tooltip).not.toBeNull();
    expect(tooltip?.style.left).toBe(`${CHART_TOOLTIP_VIEWPORT_PADDING_PX}px`);

    fireEvent.focus(
      screen.getByRole("button", {
        name: "Completed tasks for Block 1. Total 1.",
      }),
    );
    expect(tooltip?.style.left).toBe(`${CHART_TOOLTIP_FOCUS_INSET_PX}px`);
  });

  it("keeps focus tooltips visible after the plot has scrolled", () => {
    render(
      <CompletionTrendChart
        resolution="daily"
        onResolutionChange={vi.fn()}
        bars={[
          {
            key: "day-1",
            label: "Day 1",
            tooltipLabel: "Day 1",
            counts: {
              chart_review_plan_creation: 1,
              anes_a_eval: 0,
              anes_b_eval: 0,
              anes_c_eval: 0,
              anes_d_eval: 0,
            },
            total: 1,
          },
        ]}
      />,
    );

    const plot = document.querySelector(".dashboard-chart-plot") as HTMLDivElement | null;
    expect(plot).not.toBeNull();
    Object.defineProperty(plot, "scrollTo", {
      configurable: true,
      value: vi.fn(),
    });
    Object.defineProperty(plot, "scrollLeft", {
      configurable: true,
      writable: true,
      value: 240,
    });

    fireEvent.focus(
      screen.getByRole("button", {
        name: "Completed tasks for Day 1. Total 1.",
      }),
    );

    const tooltip = document.querySelector(".dashboard-chart-tooltip") as HTMLDivElement | null;
    expect(tooltip).not.toBeNull();
    expect(tooltip?.style.left).toBe(`${240 + CHART_TOOLTIP_FOCUS_INSET_PX}px`);
  });
});
