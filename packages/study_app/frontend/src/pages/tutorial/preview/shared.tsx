import { type ReactNode, useMemo } from "react";

import type { ActiveRaterOption, WorkflowStepDescriptor } from "../../../api/workflows";
import { SURGICAL_SPECIALTY_OPTIONS } from "../../../studyConfig";
import type { TutorialSectionId, TutorialStepDefinition, TutorialStepId } from "../../../tutorialGuidance";

export type TutorialPreviewProps = {
  sectionId: TutorialSectionId;
  step: TutorialStepDefinition;
  onNavigate: (sectionId: TutorialSectionId, stepId: TutorialStepId) => void;
};

export type ReviewerTutorialSectionId = Extract<TutorialSectionId, "anes_b" | "anes_c" | "anes_d">;

export function TutorialHeaderNote(props: { note?: string }) {
  if (!props.note) {
    return null;
  }

  return (
    <div className="tutorial-step-note-card" role="note" aria-label="Tutorial note">
      <div className="tutorial-step-note-eyebrow">Note</div>
      <p>{props.note}</p>
    </div>
  );
}

export function TutorialPreviewPanel(props: { note?: string; children: ReactNode }) {
  return (
    <div className="tutorial-preview-panel-with-note">
      {props.children}
      <TutorialHeaderNote note={props.note} />
    </div>
  );
}

export function buildWorkflowStepDescriptors(
  keys: Array<{ key: string; label: string }>,
  activeKey: string,
): WorkflowStepDescriptor[] {
  const activeIndex = keys.findIndex((item) => item.key === activeKey);
  return keys.map((item, index) => ({
    key: item.key as WorkflowStepDescriptor["key"],
    label: item.label,
    can_edit: item.key === activeKey,
    can_view: index <= Math.max(activeIndex, 0),
    is_complete: index < activeIndex,
    is_current: item.key === activeKey,
    workflow_step_id: `tutorial-step-${item.key}`,
    workstream_id: "tutorial-workstream",
  }));
}

export function useTutorialActiveRaters() {
  return useMemo<ActiveRaterOption[]>(
    () => [
      {
        id: "tutorial-rater-a",
        username: "rater-a",
        display_name: "Avery Chen",
      },
      {
        id: "tutorial-rater-b",
        username: "rater-b",
        display_name: "Jordan Patel",
      },
      {
        id: "tutorial-rater-c",
        username: "rater-c",
        display_name: "Morgan Diaz",
      },
    ],
    [],
  );
}

export function useTutorialSpecialtyCounts() {
  return useMemo(
    () =>
      Object.fromEntries(
        SURGICAL_SPECIALTY_OPTIONS.map((option, index) => [
          option.value,
          option.value === "General Surgery" ? 12 : index % 3 === 0 ? 4 : 2,
        ]),
      ),
    [],
  );
}
