import { useState } from "react";

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { EfficiencyQuestionnaireEditor } from "./EfficiencyQuestionnaireEditor";
import { WorkflowDataFocusProvider } from "./shared/workflowDataFocus";
import type { EfficiencyQuestionnaire } from "./workflowTypes";

describe("EfficiencyQuestionnaireEditor", () => {
  it("renders without the header tooltip", () => {
    render(
      <EfficiencyQuestionnaireEditor
        value={{
          additional_manual_chart_review: null,
          reason: { value: "", explicit_blank: false },
        }}
        onChange={vi.fn()}
        retrospectiveReviewNote="Ignore EHR data after the start of the Anesthesia Case when deciding whether extra chart review was needed."
      />,
    );

    expect(
      screen.queryByLabelText(
        "Used for Anes-D to record whether ChatEHR alone was sufficient or whether additional chart review was needed.",
      ),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "Ignore EHR data after the start of the Anesthesia Case when deciding whether extra chart review was needed.",
      ),
    ).toBeInTheDocument();
  });

  it("selects focused efficiency radios with Enter", () => {
    function ControlledEditor() {
      const [value, setValue] = useState<EfficiencyQuestionnaire>({
        additional_manual_chart_review: null,
        reason: { value: "", explicit_blank: false },
      });
      return (
        <EfficiencyQuestionnaireEditor value={value} onChange={setValue} />
      );
    }

    render(<ControlledEditor />);

    const yesRadio = screen.getByRole("radio", { name: "Yes" });
    yesRadio.focus();
    fireEvent.keyDown(yesRadio, { key: "Enter" });

    expect(yesRadio).toBeChecked();
    expect(
      screen.getByPlaceholderText(
        "What was missing or why was extra review required?",
      ),
    ).toBeInTheDocument();

    const noRadio = screen.getByRole("radio", { name: "No" });
    noRadio.focus();
    fireEvent.keyDown(noRadio, { key: "Enter" });

    expect(noRadio).toBeChecked();
    expect(
      screen.queryByPlaceholderText(
        "What was missing or why was extra review required?",
      ),
    ).not.toBeInTheDocument();
  });

  it("uses Tab to move from the selected answer to the conditional reason field", async () => {
    function ControlledEditor() {
      const [value, setValue] = useState<EfficiencyQuestionnaire>({
        additional_manual_chart_review: true,
        reason: { value: "", explicit_blank: false },
      });
      return (
        <WorkflowDataFocusProvider
          scope={{
            surface: "task-detail",
            entityId: "TASK-1",
            view: "efficiency_questionnaire",
          }}
        >
          <EfficiencyQuestionnaireEditor
            value={value}
            onChange={setValue}
            dataFocusFieldPrefix="efficiency_questionnaire"
          />
        </WorkflowDataFocusProvider>
      );
    }

    render(<ControlledEditor />);

    const yesRadio = screen.getByRole("radio", { name: "Yes" });
    const reason = screen.getByPlaceholderText(
      "What was missing or why was extra review required?",
    );

    yesRadio.focus();
    expect(fireEvent.keyDown(yesRadio, { key: "Tab" })).toBe(false);
    await waitFor(() => {
      expect(reason).toHaveFocus();
    });

    expect(fireEvent.keyDown(reason, { key: "Tab", shiftKey: true })).toBe(
      false,
    );
    await waitFor(() => {
      expect(yesRadio).toHaveFocus();
    });
  });
});
