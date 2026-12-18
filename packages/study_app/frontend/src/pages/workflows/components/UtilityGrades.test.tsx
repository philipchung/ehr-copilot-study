import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import codebook from "../../../../../src/study_app/services/reviews/data/codebook.v3.json";
import scales from "./utilityScales.json";
import { UtilityQuestionnaireEditor } from "./UtilityQuestionnaireEditor";
import { utilityValidationFeedback } from "./workflowValidation";
import { normalizeUtilityQuestionnaire } from "./workflowTypes";

function Editor() {
  const [value, setValue] = useState(normalizeUtilityQuestionnaire({}));
  return (
    <>
      <UtilityQuestionnaireEditor
        value={value}
        onChange={setValue}
        manualSections={[]}
        chatSections={[]}
      />
      <output>{JSON.stringify(value)}</output>
    </>
  );
}

describe("Utility grades", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("uses the approved scales and polarity descriptions", () => {
    expect(scales).toEqual({
      severity: codebook.severity,
      operational: codebook.operational,
      polarity_help: codebook.ui.polarity_help,
    });
  });
  it("requires two grades on applicable items and preserves zero after loading", () => {
    const draft = normalizeUtilityQuestionnaire({
      sections: [{ key: "patient_info", rating: "Helpful", harm_severity: 0 }],
      near_miss: true,
      clinical_impact: "Confirmed Plan",
    });
    expect(draft.sections[0].harm_severity).toBe(0);
    expect(utilityValidationFeedback(draft).controlKeys).toEqual(
      expect.arrayContaining([
        "patient_info_operational_consequence",
        "near_miss_harm_severity",
        "clinical_impact_operational_consequence",
      ]),
    );
    expect(utilityValidationFeedback(draft).controlKeys).not.toContain(
      "patient_info_harm_severity",
    );
  });
  it("clears grades on polarity changes and inapplicable answers", () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(960);
    render(<Editor />);
    fireEvent.click(screen.getByTestId("utility-rating-indication-helpful"));
    const select = screen.getByTestId("indication_harm_severity");
    fireEvent.change(select, { target: { value: "0" } });
    expect(select).toHaveValue("0");
    fireEvent.click(screen.getByTestId("utility-rating-indication-harmful"));
    expect(select).toHaveValue("");
    fireEvent.click(
      screen.getByTestId("utility-rating-indication-not-helpful"),
    );
    expect(screen.queryByTestId("indication_harm_severity")).toBeNull();
    for (const [name, yes, no, prefix] of [
      ["near-miss", "true", "false", "near_miss"],
      ["clinical-impact", "Changed Plan", "No Impact", "clinical_impact"],
    ]) {
      const radio = (v: string) =>
        document.querySelector(
          'input[name="' + name + '"][value="' + v + '"]',
        )!;
      fireEvent.click(radio(yes));
      fireEvent.change(screen.getByTestId(prefix + "_harm_severity"), {
        target: { value: "2" },
      });
      fireEvent.click(radio(no));
      expect(
        JSON.parse(screen.getByRole("status").textContent!)[
          prefix + "_harm_severity"
        ],
      ).toBeNull();
    }
  });
});
