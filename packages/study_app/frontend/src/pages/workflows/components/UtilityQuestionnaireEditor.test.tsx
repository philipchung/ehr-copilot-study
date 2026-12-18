import { useState } from "react";

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CHART_REVIEW_SECTIONS } from "../../../studyConfig";
import { WorkflowDataFocusProvider } from "./shared/workflowDataFocus";
import { buildEmptySections, type UtilityQuestionnaire } from "./workflowTypes";
import { UtilityQuestionnaireEditor } from "./UtilityQuestionnaireEditor";

function buildEmptyUtilityQuestionnaire(): UtilityQuestionnaire {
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

function buildUtilityQuestionnaireWithHelpfulRationale(): UtilityQuestionnaire {
  const value = buildEmptyUtilityQuestionnaire();
  return {
    ...value,
    sections: value.sections.map((section, index) =>
      index === 0
        ? {
            ...section,
            rating: "Helpful",
            rationale: { value: "Helpful rationale", explicit_blank: false },
          }
        : section,
    ),
  };
}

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

describe("UtilityQuestionnaireEditor", () => {
  it("persists utility rating selection in a controlled render and reveals rationale", () => {
    function ControlledEditor() {
      const [value, setValue] = useState(buildEmptyUtilityQuestionnaire());
      return (
        <UtilityQuestionnaireEditor
          value={value}
          onChange={setValue}
          manualSections={buildEmptySections()}
          chatSections={buildEmptySections()}
        />
      );
    }

    render(<ControlledEditor />);

    const helpfulRadio = screen.getByTestId(
      "utility-rating-indication-helpful",
    );
    fireEvent.click(helpfulRadio);

    expect(helpfulRadio).toBeChecked();
    expect(
      screen.getByPlaceholderText(
        "What information in the ChatEHR response made it helpful for clinical decision-making?",
      ),
    ).toBeInTheDocument();
  });

  it("selects focused utility radios with Enter", () => {
    function ControlledEditor() {
      const [value, setValue] = useState(buildEmptyUtilityQuestionnaire());
      return (
        <UtilityQuestionnaireEditor
          value={value}
          onChange={setValue}
          manualSections={buildEmptySections()}
          chatSections={buildEmptySections()}
        />
      );
    }

    render(<ControlledEditor />);

    const harmfulRadio = screen.getByTestId(
      "utility-rating-indication-harmful",
    );
    harmfulRadio.focus();
    fireEvent.keyDown(harmfulRadio, { key: "Enter" });

    expect(harmfulRadio).toBeChecked();
    expect(
      screen.getByPlaceholderText(
        "What was incorrect or unsafe about the ChatEHR response and why could it cause harm?",
      ),
    ).toBeInTheDocument();
  });

  it("selects focused utility questionnaire summary radios with Enter", () => {
    function ControlledEditor() {
      const [value, setValue] = useState(buildEmptyUtilityQuestionnaire());
      return (
        <UtilityQuestionnaireEditor
          value={value}
          onChange={setValue}
          manualSections={buildEmptySections()}
          chatSections={buildEmptySections()}
        />
      );
    }

    render(<ControlledEditor />);

    const nearMissYes = screen.getByRole("radio", { name: "Yes" });
    nearMissYes.focus();
    fireEvent.keyDown(nearMissYes, { key: "Enter" });
    expect(nearMissYes).toBeChecked();

    const changedPlan = screen.getByRole("radio", { name: "Changed Plan" });
    changedPlan.focus();
    fireEvent.keyDown(changedPlan, { key: "Enter" });
    expect(changedPlan).toBeChecked();
  });

  it("shows the updated instructions and no header tooltip", () => {
    const onChange = vi.fn();

    render(
      <UtilityQuestionnaireEditor
        value={buildEmptyUtilityQuestionnaire()}
        onChange={onChange}
        manualSections={buildEmptySections()}
        chatSections={buildEmptySections()}
        retrospectiveReviewNote="Ignore EHR data after the start of the Anesthesia Case when verifying retrospective reviewer context."
      />,
    );

    expect(
      screen.getAllByText(
        'Perform a utility evaluation for each chart review section regarding the question: "Did the ChatEHR Chart Review provide clinical value compared with the Manual Chart Review?"',
      ),
    ).toHaveLength(1);
    expect(
      screen.queryByLabelText(
        "Compare Manual Chart Review and ChatEHR side by side for each section, then rate the incremental utility of ChatEHR for that section.",
      ),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "Ignore EHR data after the start of the Anesthesia Case when verifying retrospective reviewer context.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /Did the ChatEHR Chart Review surface a clinically important issue that may\s+have otherwise been missed\?/,
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Did the ChatEHR Chart Review affect your clinical plan?",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText("Changed Plan explanation"),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText("Refined Plan explanation"),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText("Confirmed Plan explanation"),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("No Impact explanation")).toBeInTheDocument();
    expect(
      screen.getByRole("radio", {
        name: "Changed Plan",
      }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("Changed Plan explanation"));
    expect(onChange).not.toHaveBeenCalled();
  });

  it("renders the utility table in the responsive scroll container with sticky section headers on wide surfaces", async () => {
    mockSurfaceWidth(960);
    render(
      <UtilityQuestionnaireEditor
        value={buildEmptyUtilityQuestionnaire()}
        onChange={vi.fn()}
        manualSections={buildEmptySections()}
        chatSections={buildEmptySections()}
      />,
    );

    await waitFor(() => {
      expect(
        document.querySelector(".workflow-frozen-comparison-header"),
      ).toBeTruthy();
    });

    const table = document.querySelector(".utility-comparison-table");
    expect(table).toBeTruthy();
    expect(table?.className).toContain("workflow-frozen-comparison-table");
    expect(document.querySelector(".chart-review-mobile-card")).toBeNull();
    expect(
      document.querySelector(".workflow-frozen-comparison-body-pane--left"),
    ).toBeTruthy();
    expect(
      document.querySelector(".workflow-frozen-comparison-body-pane--right"),
    ).toBeTruthy();
    expect(
      screen.getByRole("columnheader", { name: "Section" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "Utility rating" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("rowheader", { name: "Patient Info" }),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Utility rating").length).toBeGreaterThan(0);

    const shell = document.querySelector(
      ".workflow-frozen-comparison-shell",
    ) as HTMLDivElement;
    expect(shell.style.getPropertyValue("--workflow-frozen-left-width")).toBe(
      "140px",
    );
  });

  it("renders mobile cards without desktop column headers and uses plain mobile labels", async () => {
    mockSurfaceWidth(600);

    render(
      <UtilityQuestionnaireEditor
        value={buildEmptyUtilityQuestionnaire()}
        onChange={vi.fn()}
        manualSections={buildEmptySections()}
        chatSections={buildEmptySections()}
      />,
    );

    await waitFor(() => {
      expect(document.querySelector(".chart-review-mobile-card")).toBeTruthy();
    });

    const table = document.querySelector(".utility-comparison-table");
    expect(table?.className).toContain("chart-review-table--mobile");
    expect(
      screen.queryByRole("columnheader", { name: "Section" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("columnheader", { name: "Manual Chart Review" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("columnheader", { name: "ChatEHR Chart Review" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("columnheader", { name: "Utility rating" }),
    ).not.toBeInTheDocument();
    expect(screen.getAllByText("Manual Chart Review").length).toBeGreaterThan(
      0,
    );
    expect(screen.getAllByText("ChatEHR Chart Review").length).toBeGreaterThan(
      0,
    );
    expect(screen.getAllByText("Utility rating").length).toBeGreaterThan(0);
    expect(
      screen.queryByLabelText(
        "Helpful means ChatEHR added useful value. Not Helpful means it did not materially help. Harmful means it could mislead or create risk.",
      ),
    ).not.toBeInTheDocument();
  });

  it("keeps utility mobile radios controlled and reveals Helpful and Harmful rationales", async () => {
    mockSurfaceWidth(600);
    const onEngage = vi.fn();

    function ControlledEditor() {
      const [value, setValue] = useState(buildEmptyUtilityQuestionnaire());
      return (
        <UtilityQuestionnaireEditor
          value={value}
          onChange={setValue}
          manualSections={buildEmptySections()}
          chatSections={buildEmptySections()}
          onEngage={onEngage}
        />
      );
    }

    render(<ControlledEditor />);

    await waitFor(() => {
      expect(document.querySelector(".chart-review-mobile-card")).toBeTruthy();
    });

    const helpfulRadio = screen.getByTestId(
      "utility-rating-indication-helpful",
    );
    fireEvent.focus(helpfulRadio);
    fireEvent.click(helpfulRadio);

    expect(onEngage).toHaveBeenCalled();
    expect(helpfulRadio).toBeChecked();
    expect(
      screen.getByPlaceholderText(
        "What information in the ChatEHR response made it helpful for clinical decision-making?",
      ),
    ).toBeInTheDocument();

    const harmfulRadio = screen.getByTestId(
      "utility-rating-indication-harmful",
    );
    fireEvent.click(harmfulRadio);

    expect(harmfulRadio).toBeChecked();
    expect(
      screen.getByPlaceholderText(
        "What was incorrect or unsafe about the ChatEHR response and why could it cause harm?",
      ),
    ).toBeInTheDocument();
  });

  it("preserves disabled and invalid utility radio state on mobile cards", async () => {
    mockSurfaceWidth(600);
    const sectionKey = "indication";

    render(
      <UtilityQuestionnaireEditor
        value={buildEmptyUtilityQuestionnaire()}
        onChange={vi.fn()}
        manualSections={buildEmptySections()}
        chatSections={buildEmptySections()}
        invalidSectionKeys={[sectionKey]}
        disabled
      />,
    );

    await waitFor(() => {
      expect(document.querySelector(".chart-review-mobile-card")).toBeTruthy();
    });

    const helpfulRadio = screen.getByTestId(
      "utility-rating-indication-helpful",
    );
    const fieldset = helpfulRadio.closest("fieldset");
    expect(helpfulRadio).toBeDisabled();
    expect(fieldset).toHaveClass("field-invalid");
    expect(fieldset).toHaveAttribute("aria-invalid", "true");
    expect(fieldset).toHaveAttribute("data-invalid", "true");
    expect(screen.getByTestId(`utility-row-${sectionKey}`)).toHaveClass(
      "field-invalid",
    );
  });

  it("uses vertical arrow keys between utility radios, rationales, and adjacent rows", async () => {
    mockSurfaceWidth(960);

    function ControlledEditor() {
      const [value, setValue] = useState(
        buildUtilityQuestionnaireWithHelpfulRationale(),
      );
      return (
        <UtilityQuestionnaireEditor
          value={value}
          onChange={setValue}
          manualSections={buildEmptySections()}
          chatSections={buildEmptySections()}
        />
      );
    }

    render(<ControlledEditor />);

    await waitFor(() => {
      expect(
        document.querySelector(".workflow-frozen-comparison-header"),
      ).toBeTruthy();
    });

    const patientInfoHelpful = screen.getByTestId(
      "utility-rating-patient_info-helpful",
    );
    const patientInfoRationale = screen.getByTestId(
      "utility-rationale-patient_info",
    ) as HTMLTextAreaElement;
    const indicationHelpful = screen.getByTestId(
      "utility-rating-indication-helpful",
    );

    patientInfoHelpful.focus();
    fireEvent.keyDown(patientInfoHelpful, { key: "ArrowDown" });
    expect(document.activeElement).toBe(patientInfoRationale);

    patientInfoRationale.setSelectionRange(0, 0);
    fireEvent.keyDown(patientInfoRationale, { key: "ArrowUp" });
    expect(document.activeElement).toBe(patientInfoHelpful);

    patientInfoRationale.focus();
    patientInfoRationale.setSelectionRange(
      patientInfoRationale.value.length,
      patientInfoRationale.value.length,
    );
    fireEvent.keyDown(patientInfoRationale, { key: "ArrowDown" });
    expect(document.activeElement).toBe(indicationHelpful);
  });

  it("uses Tab to follow registered utility workflow fields", async () => {
    mockSurfaceWidth(960);

    function ControlledEditor() {
      const [value, setValue] = useState(buildEmptyUtilityQuestionnaire());
      return (
        <WorkflowDataFocusProvider
          scope={{
            surface: "task-detail",
            entityId: "TASK-1",
            view: "utility_questionnaire",
          }}
        >
          <UtilityQuestionnaireEditor
            value={value}
            onChange={setValue}
            manualSections={buildEmptySections()}
            chatSections={buildEmptySections()}
            dataFocusFieldPrefix="utility_questionnaire"
          />
        </WorkflowDataFocusProvider>
      );
    }

    render(<ControlledEditor />);

    await waitFor(() => {
      expect(
        document.querySelector(".workflow-frozen-comparison-header"),
      ).toBeTruthy();
    });

    const helpfulRadio = screen.getByTestId(
      "utility-rating-patient_info-helpful",
    );
    fireEvent.click(helpfulRadio);
    helpfulRadio.focus();
    const rationale = await screen.findByTestId(
      "utility-rationale-patient_info",
    );

    expect(fireEvent.keyDown(helpfulRadio, { key: "Tab" })).toBe(false);
    await waitFor(() => {
      expect(rationale).toHaveFocus();
    });

    expect(fireEvent.keyDown(rationale, { key: "Tab", shiftKey: true })).toBe(
      false,
    );
    await waitFor(() => {
      expect(helpfulRadio).toHaveFocus();
    });
  });
});
