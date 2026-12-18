import { describe, expect, it } from "vitest";

import { CHART_REVIEW_SECTIONS, parseChatEhrMarkdown } from "./studyConfig";

describe("studyConfig chart review sections", () => {
  it("renames the airway section to Airway & Lines", () => {
    expect(CHART_REVIEW_SECTIONS.find((section) => section.key === "airway")).toMatchObject({
      label: "Airway & Lines",
      markdownHeader: "## Airway & Lines",
    });
  });
});

describe("parseChatEhrMarkdown", () => {
  it("parses the Airway & Lines header into the airway section key", () => {
    const result = parseChatEhrMarkdown("# DETAILS\n## Airway & Lines\nMallampati II, right forearm PIV");

    expect(result.sections.airway).toBe("Mallampati II, right forearm PIV");
  });

  it("continues to parse the legacy Airway header into the airway section key", () => {
    const result = parseChatEhrMarkdown("# DETAILS\n## Airway\nMallampati II");

    expect(result.sections.airway).toBe("Mallampati II");
  });
});
