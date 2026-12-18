import { asOneOf, asString } from "./lib/routeSearch";

export const TUTORIAL_SECTION_IDS = [
  "dashboard",
  "anes_a",
  "anes_b",
  "anes_c",
  "anes_d",
] as const;

export type TutorialSectionId = (typeof TUTORIAL_SECTION_IDS)[number];

export const TUTORIAL_STEP_IDS = [
  "dashboard_overview",
  "dashboard_task_lists",
  "dashboard_create_case",
  "anes_a_new_case",
  "anes_a_manual_chart_review",
  "anes_a_chat_ehr_chart_review",
  "anes_a_updated_plan",
  "anes_a_utility_questionnaire",
  "reviewer_eligibility",
  "reviewer_plan",
  "reviewer_utility_questionnaire",
  "reviewer_efficiency_questionnaire",
] as const;

export type TutorialStepId = (typeof TUTORIAL_STEP_IDS)[number];

export const HELP_SURFACE_IDS = [
  "dashboard",
  "anes_a.new_case",
  "anes_a.manual_chart_review",
  "anes_a.chat_ehr_chart_review",
  "anes_a.updated_plan",
  "anes_a.utility_questionnaire",
  "task.plan",
  "task.utility_questionnaire",
  "task.efficiency_questionnaire",
  "task.submitted_utility",
  "task.submitted_efficiency",
] as const;

export type HelpSurfaceId = (typeof HELP_SURFACE_IDS)[number];

export type TutorialStepDefinition = {
  id: TutorialStepId;
  title: string;
  summary: string;
  helpLead?: string;
  tutorialLead?: string;
  tutorialNote?: string;
  instructions: string[];
  tutorialInstructions?: string[];
  anchorId: string;
  highlightAnchorId?: string;
  scrollAnchorId?: string;
  scrollBlock?: ScrollLogicalPosition;
  annotationPlacement?:
    | "auto"
    | "top-center"
    | "left-center"
    | "right-center"
    | "bottom-center"
    | "bottom-preview-center";
  annotationDefaultTarget?: {
    basis?: "preview" | "anchor";
    x: number;
    y: number;
  };
};

export type TutorialSectionDefinition = {
  id: TutorialSectionId;
  label: string;
  title: string;
  summary: string;
  steps: TutorialStepDefinition[];
};

type HelpSurfaceDefinition = {
  id: HelpSurfaceId;
  title: string;
  summary: string;
  stepIds: TutorialStepId[];
};

const RETROSPECTIVE_MANUAL_AND_CHAT_REVIEW_INSTRUCTION =
  "During any manual EHR review, ignore notes, labs, tests, and other data after the Anesthesia Case start. Use only information that would have been available to the anesthetist who completed the Manual Chart Review or generated the ChatEHR Chart Review.";

const RETROSPECTIVE_CHAT_ONLY_REVIEW_INSTRUCTION =
  "During any manual EHR review, ignore notes, labs, tests, and other data after the Anesthesia Case start. Use only information that would have been available when the ChatEHR Chart Review was generated.";

const REVIEWER_ELIGIBILITY_INSTRUCTIONS = [
  "The Eligibility Review Required modal appears before the reviewer plan workspace. Continue only if you have never taken care of this patient and have adequate clinical expertise for the case.",
  'Use "Skip Case" if you participated in prior care or the case is outside your scope. In the live workflow, skipping requires a justification and requests reassignment.',
  "In Tutorial mode, either continuing or confirming the skip branch records the eligibility gate and moves you to the reviewer plan step.",
];

function defineTutorialStep(
  id: TutorialStepId,
  title: string,
  summary: string,
  anchorId: string,
  instructions: string[],
  helpLead?: string,
  tutorialInstructions?: string[],
  tutorialLead?: string,
  annotationPlacement?: TutorialStepDefinition["annotationPlacement"],
  annotationDefaultTarget?: TutorialStepDefinition["annotationDefaultTarget"],
  highlightAnchorId?: string,
  tutorialNote?: string,
  scrollAnchorId?: string,
  scrollBlock?: TutorialStepDefinition["scrollBlock"],
): TutorialStepDefinition {
  return {
    id,
    title,
    summary,
    helpLead,
    tutorialLead,
    tutorialNote,
    anchorId,
    highlightAnchorId,
    scrollAnchorId,
    scrollBlock,
    instructions,
    tutorialInstructions,
    annotationPlacement,
    annotationDefaultTarget,
  };
}

export const TUTORIAL_SECTIONS: Record<
  TutorialSectionId,
  TutorialSectionDefinition
> = {
  dashboard: {
    id: "dashboard",
    label: "Task Dashboard",
    title: "Task Dashboard Tutorial",
    summary:
      "Learn how the Dashboard organizes work by block and by task state.",
    steps: [
      defineTutorialStep(
        "dashboard_overview",
        "Dashboard Overview",
        "",
        "dashboard-blocks-panel",
        [
          "Select a row in the Blocks table to switch the working block in focus. This changes the Pending Tasks and Completed Tasks panels.",
          "The overall ratios show completed versus remaining work for Anes-A through Anes-D.",
          "The highlighted block drives the Pending Tasks and Completed Tasks panes below.",
        ],
        undefined,
        [
          "Select a row to focus a block. Pending Tasks and Completed Tasks update to that block only.",
          "Table fractions show Completed / Total for each Anes-A/B/C/D task type.",
        ],
        undefined,
        "bottom-preview-center",
        undefined,
        undefined,
        "Use the top rail to move between tutorial steps.",
      ),
      defineTutorialStep(
        "dashboard_task_lists",
        "Pending and Completed Tasks",
        "Task lists show what still needs work (left) and what has already been completed (right).",
        "dashboard-task-lists",
        [
          "Pending Tasks contain assignments that are assigned or already in progress.",
          "Completed Tasks provide read-only access to finished work for review.",
          "Use the Anes-A through Anes-D role buttons in each panel to switch which role's tasks or empty state is shown.",
          "Each task card shows the case identity, task identity, status, and current task stage.",
        ],
        undefined,
        [
          "Left task list shows work still pending. Use the role buttons to choose Anes-A/B/C/D, then select a task to resume it.",
          "Right task list shows completed work. Use the role buttons to choose Anes-A/B/C/D, then select a task to review it.",
        ],
        undefined,
        "top-center",
      ),
      defineTutorialStep(
        "dashboard_create_case",
        "Create a New Anes-A Case",
        "Enter a new case into the study and begin the Anes-A workflow.",
        "dashboard-create-case-link",
        [
          "Use Create new Anes-A case to open the case intake form when a current intake-enabled block is available.",
          "Case intake captures the study metadata needed to start Anes-A and downstream reviewer matching.",
          "If intake is paused or there is no current intake-enabled block, the action appears dimmed and opens a warning instead of creating a case.",
          "In Tutorial mode, this launches a sandbox preview rather than a live study case.",
        ],
        undefined,
        [],
        "New Case can also be opened from the left sidebar navigation, with the same paused-intake warning behavior.",
        "left-center",
      ),
    ],
  },
  anes_a: {
    id: "anes_a",
    label: "Anes-A",
    title: "Anes-A Tutorial",
    summary:
      "Walk through case intake, manual review, ChatEHR review, and the utility questionnaire.",
    steps: [
      defineTutorialStep(
        "anes_a_new_case",
        "New Case Creation",
        "Record case details and select the associated surgical specialty category.",
        "tutorial-new-case-form",
        [
          'If you provided care in an OR or procedural area, select "OR" as Anesthetist Service. If you evaluated the patient on the Inpatient Pre-op Service, select "Inpatient Pre-op Service".',
          "Enter the patient's MRN, first and last name, date of birth, and procedure date. PHI can be entered in this application. Patients under 18 are excluded and cannot proceed.",
          'Choose Surgical Specialty from the primary surgeon\'s specialty on the case booking, including joint cases. Use the "?" help text for specialty examples, then choose the specialty that best matches the scheduled procedure.',
          "Copy and paste the Procedure Name exactly from the EHR, including all lines when the name wraps. Find it in the Pre-op tab or by hovering over the procedure name in the left sidebar.",
          'Select the Case classification as "Outpatient / Elective" or "Inpatient / Urgent". This required study metadata is separate from Surgical Specialty.',
          "In Anesthetists Involved in This Case, your Anes-A assignment is added automatically and marked Required. Add any other active study anesthetists who saw the patient or participated in care; they will be blocked from Anes-B/C/D evaluator matching. You can add more later if the case is handed off.",
        ],
      ),
      defineTutorialStep(
        "anes_a_manual_chart_review",
        "Anes-A: Manual Chart Review & Plan",
        "Use the combined baseline workspace to complete the Manual Chart Review while developing the Anesthetic Plan in parallel.",
        "anes-a-manual-sections-editor",
        [
          "Perform manual chart review and data gathering using your typical approach for pre-operative evaluation.",
          "Enter synthesized notes in all 15 Manual Chart Review sections. Avoid direct copy/paste from the chart when possible; summarize clinically relevant information that affects perioperative risk assessment and anesthetic planning.",
          'If a section is irrelevant or not part of your routine review for this patient, use "Mark Blank" so the app knows it is intentionally empty.',
          "Use the bottom Anesthetic Plan drawer to draft the plan in parallel with the Manual Chart Review. The drawer can be opened or collapsed, resized from its top edge, and maximized or restored from the upper-right drawer control.",
          'Click "Submit Manual Chart Review & Plan" when all 15 sections and the Anesthetic Plan are complete. Confirm submission to finalize the baseline step; you cannot edit it again before ChatEHR Chart Review.',
        ],
        "This combined baseline workspace must be completed before ChatEHR Chart Review becomes available.",
        undefined,
        undefined,
        "left-center",
        { basis: "preview", x: 0.78, y: 0.4 },
        "anes-a-manual-chart-review-value-column",
        undefined,
        undefined,
        "start",
      ),
      defineTutorialStep(
        "anes_a_chat_ehr_chart_review",
        "Anes-A: ChatEHR Chart Review",
        "Use the prompt to generate the ChatEHR Chart Review.",
        "anes-a-chat-sections-editor",
        [
          'Click "Show Prompt" to open the study prompt with the case procedure name and procedure date inserted automatically. In ChatEHR, select All for Data Sources and start with a 1-year Time Lookback.',
          'If ChatEHR cannot generate output with a 1-year lookback, progressively fall back to 6 months, 3 months, 1 month, etc. Record the actual lookback in "Time Lookback Period".',
          'Use "Input ChatEHR Response" to paste the copied ChatEHR response. Click "Auto-parse ChatEHR" to split it into the 15 chart review sections; if parsing fails, manually copy the corresponding content into each section.',
          'Review all 15 ChatEHR Chart Review sections for correctness and completeness, then click "Complete ChatEHR Chart Review". The app routes subset-selected cases to Updated Plan and Questionnaire; most Anes-A cases finish after this step.',
        ],
        undefined,
        undefined,
        undefined,
        "left-center",
        { basis: "preview", x: 0.78, y: 0.38 },
        "anes-a-chat-instructions-panel",
        undefined,
        "anes-a-chat-instructions-panel",
      ),
      defineTutorialStep(
        "anes_a_updated_plan",
        "Anes-A: Updated Anesthetic Plan",
        "Review the Manual Chart Review and ChatEHR Chart Review, update the anesthetic plan if warranted, and finalize the updated plan.",
        "anes-a-updated-plan-drawer",
        [
          "Review and compare the Manual Chart Review and ChatEHR Chart Review.",
          "Use the Updated Anesthetic Plan drawer to revise the baseline Anesthetic Plan if the ChatEHR Chart Review provides new information that warrants a plan update.",
          'Click "Submit Updated Anesthetic Plan" when the updated plan is complete. Confirm submission to finalize both the ChatEHR Chart Review and Updated Anesthetic Plan steps.',
        ],
        undefined,
        undefined,
        undefined,
        "top-center",
        undefined,
        undefined,
        "This step is only performed for a subset of Anes-A cases. Most Anes-A cases end after the ChatEHR Chart Review step.",
      ),
      defineTutorialStep(
        "anes_a_utility_questionnaire",
        "Anes-A: Utility Questionnaire",
        "Compare ChatEHR Chart Review with Manual Chart Review section by section, explain key ratings, and submit the questionnaire.",
        "anes-a-utility-questionnaire-editor",
        [
          "For each of the 15 chart review sections, compare ChatEHR Chart Review with Manual Chart Review. Rate ChatEHR utility as Helpful, Not Helpful, or Harmful.",
          "Helpful and Harmful ratings require a rationale for that section.",
          "At the bottom of the questionnaire, answer Near Miss and Clinical Impact. Clinical Impact choices are Changed Plan, Refined Plan, Confirmed Plan, or No Impact; any choice other than No Impact requires an explanation.",
          '"Submit Questionnaire" completes the task for this case.',
        ],
        undefined,
        undefined,
        undefined,
        "left-center",
        { basis: "anchor", x: 0.42, y: 0.58 },
        undefined,
        "This step is only performed for a subset of Anes-A cases. Most Anes-A cases end after the ChatEHR Chart Review step.",
        "anes-a-utility-questionnaire-panel",
        "start",
      ),
    ],
  },
  anes_b: {
    id: "anes_b",
    label: "Anes-B",
    title: "Anes-B Tutorial",
    summary: "Review the paired evaluation workflow for Anes-B tasks.",
    steps: [
      defineTutorialStep(
        "reviewer_eligibility",
        "Anes-B: Eligibility Review",
        "Confirm that you are eligible to review the case before entering the plan workspace.",
        "workflow-status-panel",
        REVIEWER_ELIGIBILITY_INSTRUCTIONS,
        undefined,
        undefined,
        undefined,
        "top-center",
      ),
      defineTutorialStep(
        "reviewer_plan",
        "Anes-B: Anesthetic Plan",
        "Create an anesthetic plan after reviewing the Manual Chart Review and ChatEHR Chart Review from another clinician.",
        "reviewer-plan-drawer",
        [
          "Review and compare the Manual Chart Review and ChatEHR Chart Review created by another clinician who took care of this patient.",
          RETROSPECTIVE_MANUAL_AND_CHAT_REVIEW_INSTRUCTION,
          "Use the bottom Anesthetic Plan drawer to create your plan from the available source material. The drawer can be opened, collapsed, resized, and maximized or restored while you work.",
          'Click "Submit Anesthetic Plan" when the plan is complete. Confirm submission to lock the plan and advance to the questionnaire.',
        ],
        undefined,
        undefined,
        undefined,
        "top-center",
        { basis: "preview", x: 0.8, y: 0.24 },
      ),
      defineTutorialStep(
        "reviewer_utility_questionnaire",
        "Anes-B: Utility Questionnaire",
        "Independent utility evaluation of Manual Chart Review vs. ChatEHR Chart Review from another clinician.",
        "reviewer-utility-questionnaire-panel",
        [
          "For each of the 15 chart review sections, compare ChatEHR Chart Review with Manual Chart Review. Rate ChatEHR utility as Helpful, Not Helpful, or Harmful.",
          "If you manually review the EHR to verify context, ignore notes, labs, tests, and other data after the Anesthesia Case start so the comparison stays anchored to the original pre-op timepoint.",
          "Helpful and Harmful ratings require a rationale for that section.",
          "At the bottom of the questionnaire, answer Near Miss and Clinical Impact. Clinical Impact choices are Changed Plan, Refined Plan, Confirmed Plan, or No Impact; any choice other than No Impact requires an explanation.",
          '"Submit Utility Questionnaire" completes the task for this case.',
        ],
        undefined,
        undefined,
        undefined,
        "left-center",
        { basis: "anchor", x: 0.42, y: 0.58 },
      ),
    ],
  },
  anes_c: {
    id: "anes_c",
    label: "Anes-C",
    title: "Anes-C Tutorial",
    summary: "Review the paired evaluation workflow for Anes-C tasks.",
    steps: [
      defineTutorialStep(
        "reviewer_eligibility",
        "Anes-C: Eligibility Review",
        "Confirm that you are eligible to review the case before entering the plan workspace.",
        "workflow-status-panel",
        REVIEWER_ELIGIBILITY_INSTRUCTIONS,
        undefined,
        undefined,
        undefined,
        "top-center",
      ),
      defineTutorialStep(
        "reviewer_plan",
        "Anes-C: Anesthetic Plan",
        "Create an anesthetic plan after reviewing the Manual Chart Review and ChatEHR Chart Review from another clinician.",
        "reviewer-plan-drawer",
        [
          "Review and compare the Manual Chart Review and ChatEHR Chart Review created by another clinician who took care of this patient.",
          RETROSPECTIVE_MANUAL_AND_CHAT_REVIEW_INSTRUCTION,
          "Use the bottom Anesthetic Plan drawer to create your plan from the available source material. The drawer can be opened, collapsed, resized, and maximized or restored while you work.",
          'Click "Submit Anesthetic Plan" when the plan is complete. Confirm submission to lock the plan and advance to the questionnaire.',
        ],
        undefined,
        undefined,
        undefined,
        "top-center",
        { basis: "preview", x: 0.8, y: 0.24 },
      ),
      defineTutorialStep(
        "reviewer_utility_questionnaire",
        "Anes-C: Utility Questionnaire",
        "Independent utility evaluation of Manual Chart Review vs. ChatEHR Chart Review from another clinician, repeated for inter-rater agreement.",
        "reviewer-utility-questionnaire-panel",
        [
          "For each of the 15 chart review sections, compare ChatEHR Chart Review with Manual Chart Review. Rate ChatEHR utility as Helpful, Not Helpful, or Harmful.",
          "If you manually review the EHR to verify context, ignore notes, labs, tests, and other data after the Anesthesia Case start so the comparison stays anchored to the original pre-op timepoint.",
          "Helpful and Harmful ratings require a rationale for that section.",
          "At the bottom of the questionnaire, answer Near Miss and Clinical Impact. Clinical Impact choices are Changed Plan, Refined Plan, Confirmed Plan, or No Impact; any choice other than No Impact requires an explanation.",
          '"Submit Utility Questionnaire" completes the task for this case.',
        ],
        undefined,
        undefined,
        undefined,
        "left-center",
        { basis: "anchor", x: 0.42, y: 0.58 },
        undefined,
        undefined,
        undefined,
        "start",
      ),
    ],
  },
  anes_d: {
    id: "anes_d",
    label: "Anes-D",
    title: "Anes-D Tutorial",
    summary:
      "Review the reviewer plan flow and efficiency questionnaire used for Anes-D tasks.",
    steps: [
      defineTutorialStep(
        "reviewer_eligibility",
        "Anes-D: Eligibility Review",
        "Confirm that you are eligible to review the case before entering the plan workspace.",
        "workflow-status-panel",
        REVIEWER_ELIGIBILITY_INSTRUCTIONS,
        undefined,
        undefined,
        undefined,
        "top-center",
      ),
      defineTutorialStep(
        "reviewer_plan",
        "Anes-D: Anesthetic Plan",
        "Create an anesthetic plan after reviewing the ChatEHR Chart Review. Additional chart review is optional.",
        "reviewer-plan-drawer",
        [
          "Review the ChatEHR Chart Review generated by another clinician who took care of this patient.",
          RETROSPECTIVE_CHAT_ONLY_REVIEW_INSTRUCTION,
          "Use the bottom Anesthetic Plan drawer to create your plan from the ChatEHR material. Additional manual chart review is allowed if needed, but apply the retrospective cutoff.",
          'Click "Submit Anesthetic Plan" when the plan is complete. Confirm submission to lock the plan and advance to the Efficiency Questionnaire.',
        ],
        undefined,
        undefined,
        undefined,
        "top-center",
        { basis: "preview", x: 0.8, y: 0.24 },
      ),
      defineTutorialStep(
        "reviewer_efficiency_questionnaire",
        "Anes-D: Efficiency Questionnaire",
        "Report whether additional manual chart review was needed beyond the ChatEHR Chart Review.",
        "reviewer-efficiency-questionnaire-panel",
        [
          "Review the ChatEHR Chart Review and the submitted Anesthetic Plan.",
          "If you open the EHR for additional chart review, ignore notes, labs, tests, and other data after the Anesthesia Case start. Count only review that would have been available when the ChatEHR Chart Review was generated.",
          'Answer "Was any manual chart review required in addition to reviewing the ChatEHR Chart Review?" If yes, explain what was missing, unclear, or needed verification.',
          '"Submit Questionnaire" completes the task for this case.',
        ],
        undefined,
        undefined,
        undefined,
        "left-center",
        { basis: "preview", x: 0.42, y: 0.44 },
        "reviewer-efficiency-questionnaire-editor",
      ),
    ],
  },
};

const HELP_SURFACES: Record<HelpSurfaceId, HelpSurfaceDefinition> = {
  dashboard: {
    id: "dashboard",
    title: "Task Dashboard Help",
    summary:
      "Use the Dashboard to select the current block and open work in progress.",
    stepIds: [
      "dashboard_overview",
      "dashboard_task_lists",
      "dashboard_create_case",
    ],
  },
  "anes_a.new_case": {
    id: "anes_a.new_case",
    title: "New Case Help",
    summary: "Create an Anes-A case record and start the rater workflow.",
    stepIds: ["anes_a_new_case"],
  },
  "anes_a.manual_chart_review": {
    id: "anes_a.manual_chart_review",
    title: "Manual Chart Review & Plan Help",
    summary:
      "Complete the Manual Chart Review and draft the Anesthetic Plan within the same baseline workspace before ChatEHR opens. The plan drawer can be resized while you work.",
    stepIds: ["anes_a_manual_chart_review"],
  },
  "anes_a.chat_ehr_chart_review": {
    id: "anes_a.chat_ehr_chart_review",
    title: "ChatEHR Chart Review Help",
    summary:
      "Generate the ChatEHR response, parse it into the 15 sections, review the results, and then finalize the step.",
    stepIds: ["anes_a_chat_ehr_chart_review"],
  },
  "anes_a.updated_plan": {
    id: "anes_a.updated_plan",
    title: "Updated Plan Help",
    summary:
      "Compare Manual and ChatEHR source material before locking the updated plan.",
    stepIds: ["anes_a_updated_plan"],
  },
  "anes_a.utility_questionnaire": {
    id: "anes_a.utility_questionnaire",
    title: "Anes-A Utility Questionnaire Help",
    summary: "Rate ChatEHR utility and submit the final Anes-A questionnaire.",
    stepIds: ["anes_a_utility_questionnaire"],
  },
  "task.plan": {
    id: "task.plan",
    title: "Reviewer Plan Help",
    summary:
      "Confirm reviewer eligibility, review the provided source material, and lock the reviewer plan before the questionnaire.",
    stepIds: ["reviewer_eligibility", "reviewer_plan"],
  },
  "task.utility_questionnaire": {
    id: "task.utility_questionnaire",
    title: "Reviewer Utility Questionnaire Help",
    summary:
      "Complete the reviewer utility questionnaire and then submit the task.",
    stepIds: ["reviewer_utility_questionnaire"],
  },
  "task.efficiency_questionnaire": {
    id: "task.efficiency_questionnaire",
    title: "Efficiency Questionnaire Help",
    summary:
      "Complete the efficiency questionnaire to finalize the Anes-D task.",
    stepIds: ["reviewer_efficiency_questionnaire"],
  },
  "task.submitted_utility": {
    id: "task.submitted_utility",
    title: "Submitted Task Help",
    summary:
      "Review the completed plan, source data, and questionnaire content for this completed task.",
    stepIds: ["reviewer_plan", "reviewer_utility_questionnaire"],
  },
  "task.submitted_efficiency": {
    id: "task.submitted_efficiency",
    title: "Submitted Task Help",
    summary:
      "Review the completed plan, source data, and questionnaire content for this completed task.",
    stepIds: ["reviewer_plan", "reviewer_efficiency_questionnaire"],
  },
};

export function tutorialSections() {
  return TUTORIAL_SECTION_IDS.map((sectionId) => TUTORIAL_SECTIONS[sectionId]);
}

export function isTutorialSectionId(
  candidate: string,
): candidate is TutorialSectionId {
  return TUTORIAL_SECTION_IDS.includes(candidate as TutorialSectionId);
}

export function helpSurface(surfaceId: HelpSurfaceId) {
  return HELP_SURFACES[surfaceId];
}

export function tutorialSection(sectionId: TutorialSectionId) {
  return TUTORIAL_SECTIONS[sectionId];
}

export function tutorialStep(
  sectionId: TutorialSectionId,
  stepId?: TutorialStepId,
): TutorialStepDefinition {
  const section = tutorialSection(sectionId);
  return section.steps.find((step) => step.id === stepId) ?? section.steps[0];
}

export function tutorialStepById(stepId: TutorialStepId) {
  for (const sectionId of TUTORIAL_SECTION_IDS) {
    const section = TUTORIAL_SECTIONS[sectionId];
    const step = section.steps.find((candidate) => candidate.id === stepId);
    if (step) {
      return step;
    }
  }
  return null;
}

export function tutorialStepsForHelpSurface(
  surfaceId: HelpSurfaceId,
  sectionId?: TutorialSectionId,
) {
  const sectionSteps = sectionId ? tutorialSection(sectionId).steps : null;
  return helpSurface(surfaceId)
    .stepIds.map((stepId) => {
      const sectionStep = sectionSteps?.find((step) => step.id === stepId);
      return sectionStep ?? tutorialStepById(stepId);
    })
    .filter((step): step is TutorialStepDefinition => Boolean(step));
}

export function tutorialHref(
  sectionId: TutorialSectionId,
  stepId?: TutorialStepId,
) {
  const params = new URLSearchParams();
  const resolvedStep = tutorialStep(sectionId, stepId).id;
  params.set("step", resolvedStep);
  return `/tutorial/${sectionId}?${params.toString()}`;
}

export function firstTutorialStepId(sectionId: TutorialSectionId) {
  return tutorialSection(sectionId).steps[0].id;
}

export function tutorialSequence() {
  return TUTORIAL_SECTION_IDS.flatMap((sectionId) =>
    TUTORIAL_SECTIONS[sectionId].steps.map((step) => ({
      sectionId,
      stepId: step.id,
      step,
    })),
  );
}

export function tutorialSequenceLocation(
  sectionId: TutorialSectionId,
  stepId?: TutorialStepId,
) {
  return (
    tutorialSequence().find(
      (candidate) =>
        candidate.sectionId === sectionId &&
        candidate.stepId === tutorialStep(sectionId, stepId).id,
    ) ?? tutorialSequence()[0]
  );
}

export function previousTutorialLocation(
  sectionId: TutorialSectionId,
  stepId?: TutorialStepId,
) {
  const sequence = tutorialSequence();
  const currentIndex = sequence.findIndex(
    (candidate) =>
      candidate.sectionId === sectionId &&
      candidate.stepId === tutorialStep(sectionId, stepId).id,
  );
  return currentIndex > 0 ? sequence[currentIndex - 1] : null;
}

export function nextTutorialLocation(
  sectionId: TutorialSectionId,
  stepId?: TutorialStepId,
) {
  const sequence = tutorialSequence();
  const currentIndex = sequence.findIndex(
    (candidate) =>
      candidate.sectionId === sectionId &&
      candidate.stepId === tutorialStep(sectionId, stepId).id,
  );
  return currentIndex >= 0 && currentIndex < sequence.length - 1
    ? sequence[currentIndex + 1]
    : null;
}

export function sanitizeTutorialSearch(search: Record<string, unknown>): {
  step?: TutorialStepId;
} {
  return {
    step: asOneOf(TUTORIAL_STEP_IDS, asString(search.step)),
  };
}

export function sectionForTaskRole(
  role: "A" | "B" | "C" | "D",
): TutorialSectionId {
  if (role === "A") {
    return "anes_a";
  }
  if (role === "B") {
    return "anes_b";
  }
  if (role === "C") {
    return "anes_c";
  }
  return "anes_d";
}
