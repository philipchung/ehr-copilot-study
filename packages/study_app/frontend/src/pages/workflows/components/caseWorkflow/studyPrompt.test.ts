import { describe, expect, it } from "vitest";

import { formatDisplayedStudyPromptText } from "./studyPrompt";

describe("formatDisplayedStudyPromptText", () => {
  it("replaces procedure and date placeholders with case values", () => {
    const formatted = formatDisplayedStudyPromptText({
      promptTemplate:
        "- Procedure: [PROCEDURE]\n- Procedure Date: [DATE]\nScheduled for [Procedure] on [Date].",
      procedureName: "Open Reduction Internal Fixation",
      procedureDate: "2026-03-30",
    });

    expect(formatted).toContain("- Procedure: Open Reduction Internal Fixation");
    expect(formatted).toContain("- Procedure Date: 2026-03-30");
    expect(formatted).toContain(
      "Scheduled for Open Reduction Internal Fixation on 2026-03-30.",
    );
    expect(formatted).not.toContain("[PROCEDURE]");
    expect(formatted).not.toContain("[Procedure]");
    expect(formatted).not.toContain("[DATE]");
    expect(formatted).not.toContain("[Date]");
  });

  it("leaves the prompt unchanged when case metadata is missing", () => {
    const promptTemplate = "- Procedure: [PROCEDURE]\n- Procedure Date: [DATE]";

    expect(
      formatDisplayedStudyPromptText({
        promptTemplate,
        procedureName: "",
        procedureDate: "2026-03-30",
      }),
    ).toBe(promptTemplate);

    expect(
      formatDisplayedStudyPromptText({
        promptTemplate,
        procedureName: "Appendectomy",
        procedureDate: "",
      }),
    ).toBe(promptTemplate);
  });
});
