import { describe, expect, it } from "vitest";

import { validateChatEhrCompletion } from "./workflowValidation";

describe("validateChatEhrCompletion", () => {
  it("returns shared feedback for a missing lookback selection", () => {
    const feedback = validateChatEhrCompletion({
      chatLookback: {
        option: null,
        custom_end_date: "",
        custom_start_date: "",
      },
      chatRawText: "## Patient Info\nDetails",
      chatSections: [
        {
          entry: { explicit_blank: false, value: "Resolved" },
          key: "patient_info",
          label: "Patient Info",
        },
      ],
    });

    expect(feedback).toEqual({
      controlKeys: ["chat_lookback_option"],
      items: ["Time Lookback Period"],
      message: "Choose the ChatEHR time lookback period.",
      sectionKeys: [],
    });
  });
});
