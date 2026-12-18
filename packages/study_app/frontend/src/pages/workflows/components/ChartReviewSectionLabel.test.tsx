import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ChartReviewSectionLabel } from "./ChartReviewSectionLabel";

describe("ChartReviewSectionLabel", () => {
  it("keeps the help trigger present inside a narrow frozen row-header cell", () => {
    render(
      <div
        className="workflow-frozen-comparison-row-header-cell"
        style={{ width: "96px" }}
      >
        <ChartReviewSectionLabel sectionKey="recent_events" />
      </div>,
    );

    expect(screen.getByText("Recent Events")).toBeInTheDocument();
    expect(screen.getByLabelText("Recent Events section help")).toBeInTheDocument();
  });
});
