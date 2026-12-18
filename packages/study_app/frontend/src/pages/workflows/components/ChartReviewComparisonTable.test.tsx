import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { buildEmptySections } from "./workflowTypes";
import { ChartReviewComparisonTable } from "./ChartReviewComparisonTable";

let surfaceWidth = 960;

function mockSurfaceWidth(width: number) {
  surfaceWidth = width;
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
  vi.restoreAllMocks();
});

describe("ChartReviewComparisonTable", () => {
  it("renders inside the responsive overflow frame with a sticky section column on wide surfaces", async () => {
    mockSurfaceWidth(960);
    const manualSections = buildEmptySections();
    const chatSections = buildEmptySections();
    manualSections[0] = {
      ...manualSections[0],
      entry: { value: "Manual indication", explicit_blank: false },
    };
    chatSections[0] = {
      ...chatSections[0],
      entry: { value: "ChatEHR indication", explicit_blank: false },
    };

    render(
      <ChartReviewComparisonTable
        title="Manual Chart Review vs ChatEHR Chart Review"
        manualSections={manualSections}
        chatSections={chatSections}
      />,
    );

    await waitFor(() => {
      expect(document.querySelector(".workflow-frozen-comparison-header")).toBeTruthy();
    });

    const table = document.querySelector(".comparison-table");
    expect(table).toBeTruthy();
    expect(table?.className).toContain("workflow-frozen-comparison-table");
    expect(document.querySelector(".chart-review-mobile-card")).toBeNull();
    expect(document.querySelector(".workflow-frozen-comparison-scroll-frame")).toBeTruthy();
    expect(document.querySelector(".workflow-frozen-comparison-body-pane--left")).toBeTruthy();
    expect(document.querySelector(".workflow-frozen-comparison-body-pane--right")).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Section" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Manual Chart Review" })).toBeInTheDocument();
    expect(screen.getByRole("rowheader", { name: "Patient Info" })).toBeInTheDocument();
    expect(screen.getByText("Manual indication")).toBeInTheDocument();
    expect(screen.getByText("ChatEHR indication")).toBeInTheDocument();

    const shell = document.querySelector(".workflow-frozen-comparison-shell") as HTMLDivElement;
    expect(shell.style.getPropertyValue("--workflow-frozen-left-width")).toBe("140px");
  });

  it("renders mobile cards without desktop column headers on narrow surfaces", async () => {
    mockSurfaceWidth(600);
    const manualSections = buildEmptySections();
    const chatSections = buildEmptySections();
    manualSections[0] = {
      ...manualSections[0],
      entry: { value: "Manual indication", explicit_blank: false },
    };
    chatSections[0] = {
      ...chatSections[0],
      entry: { value: "ChatEHR indication", explicit_blank: false },
    };

    render(
      <ChartReviewComparisonTable
        title="Manual Chart Review vs ChatEHR Chart Review"
        manualSections={manualSections}
        chatSections={chatSections}
      />,
    );

    await waitFor(() => {
      expect(document.querySelector(".chart-review-mobile-card")).toBeTruthy();
    });

    const table = document.querySelector(".comparison-table");
    expect(table?.className).toContain("chart-review-table--mobile");
    expect(screen.queryByRole("columnheader", { name: "Section" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Manual Chart Review" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "ChatEHR Chart Review" })).not.toBeInTheDocument();
    expect(screen.getByText("Patient Info")).toBeInTheDocument();
    expect(screen.getAllByText("Manual Chart Review").length).toBeGreaterThan(0);
    expect(screen.getAllByText("ChatEHR Chart Review").length).toBeGreaterThan(0);
    expect(screen.getByText("Manual indication")).toBeInTheDocument();
    expect(screen.getByText("ChatEHR indication")).toBeInTheDocument();
  });
});
