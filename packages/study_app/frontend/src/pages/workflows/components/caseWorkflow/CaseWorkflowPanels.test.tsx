import { render, screen } from "@testing-library/react";
import type { ComponentProps } from "react";
import { describe, expect, it, vi } from "vitest";

import { CaseWorkflowPanels } from "./CaseWorkflowPanels";

vi.mock("../ChatEhrLookbackField", () => ({
  ChatEhrLookbackField: () => <div data-testid="chat-ehr-lookback" />,
}));

vi.mock("../SectionEditor", () => ({
  SectionEditor: () => <div data-testid="section-editor" />,
}));

vi.mock("../ChartReviewComparisonTable", () => ({
  ChartReviewComparisonTable: () => <div data-testid="comparison-table" />,
}));

vi.mock("../SubmittedReadOnlyLayout", () => ({
  SubmittedReadOnlyLayout: () => <div data-testid="submitted-layout" />,
}));

vi.mock("../UtilityQuestionnaireEditor", () => ({
  UtilityQuestionnaireEditor: () => <div data-testid="utility-questionnaire" />,
}));

function baseProps(
  overrides: Partial<ComponentProps<typeof CaseWorkflowPanels>> = {},
): ComponentProps<typeof CaseWorkflowPanels> {
  return {
    activeView: "chat_ehr_chart_review",
    canEditActiveStep: true,
    chatLookback: { option: "1_year", custom_start_date: "", custom_end_date: "" },
    chatRawText: "ChatEHR response",
    chatSections: [],
    currentStep: "chat_ehr_chart_review",
    engage: vi.fn(async () => undefined),
    finalPlanText: "",
    initialPlanSnapshot: "",
    lockedChatLookback: { option: "1_year", custom_start_date: "", custom_end_date: "" },
    lockedChatSections: [],
    lockedManualSections: [],
    lockedUtilityQuestionnaire: {
      clinical_impact: null,
      clinical_impact_rationale: { explicit_blank: false, value: "" },
      near_miss: null,
      near_miss_rationale: { explicit_blank: false, value: "" },
      sections: [],
    },
    manualSections: [],
    onChatComplete: vi.fn(async () => undefined),
    onChatLookbackChange: vi.fn(),
    onChatRawOpen: vi.fn(),
    onChatSectionsChange: vi.fn(),
    onInitialPlanComplete: vi.fn(async () => undefined),
    onManualChartReviewComplete: vi.fn(async () => undefined),
    onManualSectionsChange: vi.fn(),
    onPromptOpen: vi.fn(),
    onSubmitQuestionnaire: vi.fn(async () => undefined),
    onUpdatedPlanComplete: vi.fn(async () => undefined),
    onUtilityQuestionnaireChange: vi.fn(),
    onViewChatRaw: vi.fn(),
    planText: "",
    subsetSelected: false,
    subsetWaitState: "idle",
    updatedPlanSnapshot: "",
    utilityQuestionnaire: {
      clinical_impact: null,
      clinical_impact_rationale: { explicit_blank: false, value: "" },
      near_miss: null,
      near_miss_rationale: { explicit_blank: false, value: "" },
      sections: [],
    },
    validation: {
      controlKeys: [],
      items: [],
      message: null,
      sectionKeys: [],
    },
    ...overrides,
  };
}

describe("CaseWorkflowPanels", () => {
  it("shows a disabled determining-next-step button while subset routing is in flight", () => {
    render(<CaseWorkflowPanels {...baseProps({ subsetWaitState: "waiting" })} />);

    const button = screen.getByRole("button", { name: "Determining next step..." });

    expect(button).toBeDisabled();
    expect(screen.getByTestId("subset-wait-state")).toBeInTheDocument();
  });
});
