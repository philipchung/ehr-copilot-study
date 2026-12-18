import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { CHART_REVIEW_SECTIONS } from "../../../../studyConfig";
import { TaskDetailPanels } from "./TaskDetailPanels";
import { buildEmptySections } from "../workflowTypes";

vi.mock("@tanstack/react-router", () => ({
  Link: (props: { to: string; children: ReactNode; className?: string }) => (
    <a href={props.to} className={props.className}>
      {props.children}
    </a>
  ),
}));

function buildUtilityQuestionnaire() {
  return {
    sections: CHART_REVIEW_SECTIONS.map((section) => ({
      key: section.key,
      rating: null,
      rationale: { value: "", explicit_blank: false },
    })),
    near_miss: null,
    near_miss_rationale: { value: "", explicit_blank: false },
    clinical_impact: null,
    clinical_impact_rationale: { value: "", explicit_blank: false },
  };
}

function buildEfficiencyQuestionnaire() {
  return {
    additional_manual_chart_review: false,
    reason: { value: "", explicit_blank: false },
  };
}

function buildProps() {
  return {
    activeView: "submitted" as const,
    caseArtifactChatSections: buildEmptySections(),
    caseArtifactManualSections: buildEmptySections(),
    canEditActiveStep: false,
    displayedEfficiencyQuestionnaire: buildEfficiencyQuestionnaire(),
    displayedUtilityQuestionnaire: buildUtilityQuestionnaire(),
    engage: vi.fn(async () => undefined),
    latestEfficiencyQuestionnaire: buildEfficiencyQuestionnaire(),
    latestPlanText: "Final submitted anesthetic plan",
    latestUtilityQuestionnaire: buildUtilityQuestionnaire(),
    onEfficiencyQuestionnaireChange: vi.fn(),
    onSubmitEfficiencyQuestionnaire: vi.fn(async () => undefined),
    onSubmitUtilityQuestionnaire: vi.fn(async () => undefined),
    onUtilityQuestionnaireChange: vi.fn(),
    onViewChatRaw: vi.fn(),
    planText: "",
    showEfficiencyReview: false,
    showUtilityReview: false,
    submittedSourcePanels: [] as Array<"manual_chart_review" | "chat_ehr_chart_review">,
    validation: {
      message: null,
      items: [],
      sectionKeys: [],
      controlKeys: [],
    },
  };
}

describe("TaskDetailPanels", () => {

  it("renders the utility questionnaire before the final anesthetic plan on submitted utility tasks", () => {
    render(
      <TaskDetailPanels
        {...buildProps()}
        showUtilityReview
      />,
    );

    const headings = screen
      .getAllByRole("heading", { level: 3 })
      .map((heading) => heading.textContent);

    expect(headings).toEqual(["Utility Questionnaire", "Anesthetic Plan"]);
    expect(screen.queryByLabelText("Anesthetic Plan help")).not.toBeInTheDocument();
  });

  it("renders submitted efficiency tasks with source content, questionnaire, then the final anesthetic plan", () => {
    render(
      <TaskDetailPanels
        {...buildProps()}
        showEfficiencyReview
        submittedSourcePanels={["chat_ehr_chart_review"]}
      />,
    );

    const headings = screen
      .getAllByRole("heading", { level: 3 })
      .map((heading) => heading.textContent ?? "");

    expect(headings).toHaveLength(3);
    expect(headings[0]).toContain("ChatEHR Chart Review");
    expect(headings[1]).toBe("Efficiency Questionnaire");
    expect(headings[2]).toBe("Anesthetic Plan");
    expect(screen.queryByLabelText("Anesthetic Plan help")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "View ChatEHR Raw Data" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to Task Dashboard" })).toHaveAttribute(
      "href",
      "/",
    );
  });

  it("uses the simplified submit label for editable efficiency questionnaires", () => {
    render(
      <TaskDetailPanels
        {...buildProps()}
        activeView="efficiency_questionnaire"
        canEditActiveStep
      />,
    );

    expect(screen.getByRole("button", { name: "Submit Questionnaire" })).toBeInTheDocument();
  });
});
