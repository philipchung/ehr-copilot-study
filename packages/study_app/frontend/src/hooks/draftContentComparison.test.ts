import { describe, expect, it } from "vitest";

import type { DraftState } from "../pages/workflows/components/workflowTypes";
import {
  classifyDraftContentConflict,
  draftHasAuthoredContent,
  sameDraftContent,
} from "./draftContentComparison";

function buildDraft(overrides: Partial<DraftState> = {}): DraftState {
  return {
    draftVersion: overrides.draftVersion ?? 1,
    baseFinalVersion: overrides.baseFinalVersion ?? 0,
    planText: overrides.planText ?? "",
    formJson: overrides.formJson ?? {},
    questionnaireJson: overrides.questionnaireJson ?? {},
  };
}

describe("draftContentComparison", () => {
  it("treats labels, metadata, cached text, and default false blank flags as non-content", () => {
    const localDraft = buildDraft({
      planText: "Same authored plan",
      formJson: {
        manual_chart_review: {
          sections: [
            {
              key: "allergies",
              entry: {
                value: "NKDA",
                explicit_blank: false,
                cached_value: "Previous cached display",
              },
            },
          ],
        },
        renderer_metadata: { local: true },
      },
      questionnaireJson: {
        sections: [
          {
            key: "patient_info",
            rating: "Helpful",
            rationale: { value: "Same rationale", explicit_blank: false },
          },
        ],
      },
    });
    const serverDraft = buildDraft({
      planText: "Same authored plan",
      formJson: {
        manual_chart_review: {
          display_label: "Manual chart review",
          sections: [
            {
              key: "allergies",
              label: "Allergies",
              entry: {
                label: "Allergy notes",
                value: "NKDA",
                explicit_blank: false,
                cached_value: "",
              },
            },
          ],
        },
        renderer_metadata: { server: true },
      },
      questionnaireJson: {
        sections: [
          {
            key: "patient_info",
            label: "Patient Info",
            rating: "Helpful",
            rationale: {
              label: "Rationale",
              value: "Same rationale",
              explicit_blank: false,
              cached_value: "Old rationale",
            },
          },
        ],
      },
    });

    expect(sameDraftContent(localDraft, serverDraft)).toBe(true);
    expect(classifyDraftContentConflict(localDraft, serverDraft)).toEqual({
      kind: "same_content_metadata_drift",
      resolution: "adopt_server",
    });
  });

  it("does not treat empty questionnaire scaffolding as authored content", () => {
    const draft = buildDraft({
      questionnaireJson: {
        title: "Utility questionnaire",
        sections: [
          {
            key: "patient_info",
            label: "Patient Info",
            rating: null,
            rationale: {
              label: "Rationale",
              value: "",
              explicit_blank: false,
              cached_value: "",
            },
          },
        ],
        near_miss: null,
        near_miss_rationale: { value: "", explicit_blank: false },
        clinical_impact: null,
        clinical_impact_rationale: { value: "", explicit_blank: false },
      },
    });

    expect(draftHasAuthoredContent(draft)).toBe(false);
    expect(classifyDraftContentConflict(draft, buildDraft())).toEqual({
      kind: "no_content_metadata_drift",
      resolution: "adopt_server",
    });
  });

  it("compares uniquely keyed section arrays without depending on order", () => {
    const localDraft = buildDraft({
      formJson: {
        manual_chart_review: {
          sections: [
            {
              key: "patient_info",
              entry: { value: "Patient note", explicit_blank: false },
            },
            {
              key: "allergies",
              entry: { value: "NKDA", explicit_blank: false },
            },
          ],
        },
      },
    });
    const serverDraft = buildDraft({
      formJson: {
        manual_chart_review: {
          sections: [
            {
              key: "allergies",
              label: "Allergies",
              entry: { value: "NKDA", explicit_blank: false },
            },
            {
              key: "patient_info",
              label: "Patient Info",
              entry: { value: "Patient note", explicit_blank: false },
            },
          ],
        },
      },
    });

    expect(sameDraftContent(localDraft, serverDraft)).toBe(true);
    expect(classifyDraftContentConflict(localDraft, serverDraft).resolution).toBe(
      "adopt_server",
    );
  });

  it("keeps authored value differences as manual conflicts", () => {
    const localDraft = buildDraft({
      questionnaireJson: {
        sections: [
          {
            key: "patient_info",
            rating: "Helpful",
            rationale: { value: "Local rationale", explicit_blank: false },
          },
        ],
      },
    });
    const serverDraft = buildDraft({
      questionnaireJson: {
        sections: [
          {
            key: "patient_info",
            label: "Patient Info",
            rating: "Helpful",
            rationale: { value: "Server rationale", explicit_blank: false },
          },
        ],
      },
    });

    expect(classifyDraftContentConflict(localDraft, serverDraft)).toEqual({
      kind: "content_conflict",
      resolution: "manual_conflict",
    });
  });
});
