import { render, screen } from "@testing-library/react";
import type { ComponentProps } from "react";
import { describe, expect, it } from "vitest";

import { TaskSourceMaterialPanels } from "./TaskSourceMaterialPanels";
import { buildEmptySections } from "../workflowTypes";

function renderPanels(
  props: Partial<ComponentProps<typeof TaskSourceMaterialPanels>> = {},
) {
  return render(
    <TaskSourceMaterialPanels
      activeView="plan"
      chatSections={buildEmptySections()}
      manualSections={buildEmptySections()}
      questionnaireKind="utility"
      sourcePanels={["manual_chart_review", "chat_ehr_chart_review"]}
      {...props}
    />,
  );
}

describe("TaskSourceMaterialPanels", () => {
  it("renders the live comparison source presentation for plan review with both sources", () => {
    renderPanels();

    expect(
      screen.getByRole("heading", {
        name: "Manual Chart Review vs ChatEHR Chart Review",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Review and compare the Manual Chart Review and ChatEHR Chart Review/),
    ).toBeInTheDocument();
  });

  it("hides standalone source panels on utility questionnaire review", () => {
    renderPanels({ activeView: "utility_questionnaire" });

    expect(screen.queryByText("Manual Chart Review")).not.toBeInTheDocument();
    expect(screen.queryByText("ChatEHR Chart Review")).not.toBeInTheDocument();
  });

  it("renders chat-only plan source material with the live retrospective note", () => {
    renderPanels({
      questionnaireKind: "efficiency",
      sourcePanels: ["chat_ehr_chart_review"],
    });

    expect(
      screen.getByRole("heading", { name: "ChatEHR Chart Review" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Only use information that would have been available when the ChatEHR Chart Review was generated/),
    ).toBeInTheDocument();
  });
});
