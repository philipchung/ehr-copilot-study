import { useRef } from "react";

import { HelpTip } from "../../../../components/HelpTip";
import {
  ActionButton,
  ValidationFeedback,
  ValidationSummary,
} from "../../../../components/common/PageScaffold";
import { SUBSET_SELECTED_HELP } from "../../../../lifecycleHelp";
import { CHART_REVIEW_SECTIONS } from "../../../../studyConfig";
import type { CaseWorkflowView } from "../../../../workflowViews";
import { ChatEhrLookbackField } from "../ChatEhrLookbackField";
import { ChartReviewComparisonTable } from "../ChartReviewComparisonTable";
import { SectionEditor } from "../SectionEditor";
import { SubmittedReadOnlyLayout } from "../SubmittedReadOnlyLayout";
import { UtilityQuestionnaireEditor } from "../UtilityQuestionnaireEditor";
import {
  type ChatEhrLookback,
  type SectionEntry,
  type UtilityQuestionnaire,
} from "../workflowTypes";
import type { WorkflowActionAvailability } from "../shared/workflowActionAvailability";
import { useOptionalWorkflowDataFocusField } from "../shared/workflowDataFocus";

type CaseWorkflowPanelsProps = {
  activeView: CaseWorkflowView;
  canEditActiveStep: boolean;
  chatLookback: ChatEhrLookback;
  chatCompleteActionHelp?: string;
  chatCompleteActionLabel?: string;
  chatCompleteActionTestId?: string;
  chatRawText: string;
  chatSections: SectionEntry[];
  currentStep: string;
  engage: () => Promise<void>;
  finalPlanText: string;
  initialPlanSnapshot: string;
  lockedChatLookback: ChatEhrLookback;
  lockedChatSections: SectionEntry[];
  lockedManualSections: SectionEntry[];
  lockedUtilityQuestionnaire: UtilityQuestionnaire;
  manualSections: SectionEntry[];
  onChatComplete: () => Promise<void>;
  onChatLookbackChange: (value: ChatEhrLookback) => void;
  onChatRawOpen: () => void;
  onChatSectionsChange: (value: SectionEntry[]) => void;
  onInitialPlanComplete: () => Promise<void>;
  onManualChartReviewComplete?: () => Promise<void>;
  onManualSectionsChange: (value: SectionEntry[]) => void;
  onPromptOpen: () => void;
  onSubmitQuestionnaire: () => Promise<void>;
  onUpdatedPlanComplete: () => Promise<void>;
  onUtilityQuestionnaireChange: (value: UtilityQuestionnaire) => void;
  onViewChatRaw: () => void;
  planText: string;
  showChatCompleteAction?: boolean;
  subsetSelected: boolean;
  subsetWaitState: "idle" | "waiting" | "pending";
  updatedPlanSnapshot: string;
  utilityQuestionnaire: UtilityQuestionnaire;
  validation: ValidationFeedback;
  workflowActionAvailability?: WorkflowActionAvailability;
  manualChartReviewValueColumnTutorialAnchorId?: string;
};

const ACTIONS_AVAILABLE: WorkflowActionAvailability = {
  available: true,
  blockers: [],
  primaryBlocker: null,
};

function DataFocusActionButton(props: {
  dataFocusFallbackOrder: number;
  dataFocusFieldId: string;
  disabled?: boolean;
  help: string;
  label: string;
  onClick: () => void | Promise<void>;
  onEngage: () => void;
  testId?: string;
}) {
  const ref = useRef<HTMLButtonElement | null>(null);
  const dataFocus = useOptionalWorkflowDataFocusField({
    enabled: !props.disabled,
    elementRef: ref,
    fallbackOrder: props.dataFocusFallbackOrder,
    fieldId: props.dataFocusFieldId,
  });

  return (
    <ActionButton
      buttonRef={ref}
      label={props.label}
      help={props.help}
      testId={props.testId}
      disabled={props.disabled}
      onEngage={props.onEngage}
      onFocus={dataFocus.focusProps.onFocus}
      onKeyDown={dataFocus.focusProps.onKeyDown}
      onClick={props.onClick}
    />
  );
}

export function CaseWorkflowPanels(props: CaseWorkflowPanelsProps) {
  const workflowActionAvailability =
    props.workflowActionAvailability ?? ACTIONS_AVAILABLE;
  const manualChartReviewHeaderContent = (
    <ol className="field-hint workflow-instruction-list">
      <li>
        15-Section Manual Chart Review: Follow your typical chart review and
        data gathering practice for pre-operative evaluation as closely as
        possible and simply format your notes from your chart review into the
        sections. Avoid copy and pasting directly from the chart (e.g., past
        surgical history, medications, vitals, labs). Instead, synthesize and
        summarize the most clinically relevant information for each section that
        impacts perioperative risk assessment and anesthetic planning. You may
        leave sections blank if you do not routinely use them or if they are
        irrelevant to the patient case. If you do not routinely chart review
        specific data sections or the patient does not have relevant data for
        that section, use &quot;Mark Blank&quot; to denote it is intentionally
        empty.
      </li>
      <li>
        Anesthetic Plan: Use the bottom drawer textbox to create your anesthetic
        plan for taking care of the patient.
      </li>
      <li>
        Clicking &quot;Submit Manual Chart Review &amp; Plan&quot; will finalize
        entered data and you will no longer be able to make future edits.
      </li>
    </ol>
  );

  return (
    <>
      {props.activeView === "manual_chart_review" ? (
        <div
          className="page-grid"
          data-tutorial-anchor="anes-a-manual-chart-review-panel"
        >
          <SectionEditor
            title="Manual Chart Review"
            valueColumnLabel="Manual Chart Review"
            sections={props.manualSections}
            tutorialAnchorId="anes-a-manual-sections-editor"
            valueColumnTutorialAnchorId={
              props.manualChartReviewValueColumnTutorialAnchorId
            }
            headerContent={manualChartReviewHeaderContent}
            invalidKeys={props.validation.sectionKeys}
            disabled={!props.canEditActiveStep}
            dataFocusFieldPrefix="manual_chart_review.section"
            dataFocusFallbackOrderBase={0}
            onChange={props.onManualSectionsChange}
            onEngage={() => void props.engage()}
          />
          <ValidationSummary feedback={props.validation} />
        </div>
      ) : null}

      {props.activeView === "chat_ehr_chart_review" ? (
        <div className="page-grid" data-tutorial-anchor="anes-a-chat-ehr-panel">
          <div
            className={`page-card field-stack ${props.validation.controlKeys.includes("chat_raw") ? "field-invalid" : ""}`}
            data-invalid={
              props.validation.controlKeys.includes("chat_raw")
                ? "true"
                : undefined
            }
            data-tutorial-anchor="anes-a-chat-instructions-panel"
          >
            <h3>ChatEHR Instructions</h3>
            <ol className="field-hint workflow-instruction-list">
              <li>
                In ChatEHR, select 1-year Time Lookback and Select All for Data
                Sources.
              </li>
              <li>
                Copy the provided prompt to ChatEHR. The procedure name and
                procedure date you provided during case creation are
                automatically inserted.
              </li>
              <li>
                Run ChatEHR prompt. Click the &quot;copy&quot; button at the
                bottom of the ChatEHR response bubble. Paste the ChatEHR
                response exactly as generated into the &quot;Input ChatEHR
                Response&quot; screen and use &quot;Auto-parse ChatEHR&quot;
                button to automatically fill the 15-section Chart Review
                Template. If this fails, you may need to manually copy+paste
                each section into the correct boxes.
              </li>
            </ol>
            <div className="workflow-chat-raw-row">
              <div data-tutorial-anchor="anes-a-chat-prompt-action">
                <DataFocusActionButton
                  label="Show Prompt"
                  help="Prompt for generating a ChatEHR Chart Review with the case procedure and procedure date inserted automatically."
                  dataFocusFieldId="chat_ehr_chart_review.action.show_prompt"
                  dataFocusFallbackOrder={-300}
                  onEngage={() => void props.engage()}
                  onClick={props.onPromptOpen}
                />
              </div>
              <div data-tutorial-anchor="anes-a-chat-raw-action">
                <DataFocusActionButton
                  label="Input ChatEHR Response"
                  help={
                    props.canEditActiveStep
                      ? "Paste the ChatEHR response and auto-parse it into the 15 chart review sections."
                      : "Open the saved raw ChatEHR output in a read-only modal."
                  }
                  dataFocusFieldId="chat_ehr_chart_review.action.input_raw"
                  dataFocusFallbackOrder={-290}
                  testId="open-chat-ehr-modal"
                  onEngage={() => void props.engage()}
                  onClick={props.onChatRawOpen}
                />
              </div>
              <span className="workflow-chat-raw-status">
                {props.chatRawText.trim()
                  ? `Raw ChatEHR captured (${props.chatRawText.split(/\r?\n/).length} lines).`
                  : "No raw ChatEHR text has been entered yet."}
              </span>
            </div>
            <ChatEhrLookbackField
              value={
                props.canEditActiveStep
                  ? props.chatLookback
                  : props.lockedChatLookback
              }
              invalidControlKeys={props.validation.controlKeys}
              onEngage={() => void props.engage()}
              disabled={!props.canEditActiveStep}
              tutorialAnchorId="anes-a-chat-lookback"
              dataFocusFieldPrefix="chat_ehr_chart_review.lookback"
              dataFocusFallbackOrderBase={-200}
              onChange={props.onChatLookbackChange}
            />
          </div>
          <SectionEditor
            title="ChatEHR Chart Review"
            valueColumnLabel="ChatEHR Chart Review"
            sections={
              props.canEditActiveStep
                ? props.chatSections
                : props.lockedChatSections
            }
            tutorialAnchorId="anes-a-chat-sections-editor"
            helpText={
              props.canEditActiveStep
                ? `These ${CHART_REVIEW_SECTIONS.length} structured ChatEHR chart review sections must each be completed or marked blank before this step can be completed.`
                : "Review the saved ChatEHR chart review content. Once the workflow advances past the updated-plan edit window this step becomes read-only."
            }
            invalidKeys={props.validation.sectionKeys}
            disabled={!props.canEditActiveStep}
            dataFocusFieldPrefix="chat_ehr_chart_review.section"
            dataFocusFallbackOrderBase={0}
            onChange={props.onChatSectionsChange}
            onEngage={() => void props.engage()}
          />
          {props.canEditActiveStep && props.showChatCompleteAction !== false ? (
            <div data-tutorial-anchor="anes-a-chat-complete-action">
              <DataFocusActionButton
                label={
                  props.chatCompleteActionLabel
                    ? props.chatCompleteActionLabel
                    : props.subsetWaitState === "waiting"
                    ? "Determining next step..."
                    : props.currentStep === "updated_plan"
                      ? "Save ChatEHR Chart Review Changes"
                      : "Complete ChatEHR Chart Review"
                }
                help={
                  props.chatCompleteActionHelp ??
                  "Each of the 15 chart review sections must contain text or be marked intentionally blank before you can continue."
                }
                dataFocusFieldId="chat_ehr_chart_review.action.complete"
                dataFocusFallbackOrder={1000}
                testId={
                  props.chatCompleteActionTestId ??
                  "chat-ehr-chart-review-complete"
                }
                disabled={
                  !workflowActionAvailability.available ||
                  props.subsetWaitState !== "idle"
                }
                onEngage={() => void props.engage()}
                onClick={props.onChatComplete}
              />
            </div>
          ) : null}
          <ValidationSummary feedback={props.validation} />
          {props.subsetWaitState === "waiting" ? (
            <div data-testid="subset-wait-state" className="inline-help">
              <span title="The server is calculating whether this case enters the shared subset. This usually finishes quickly, but you can safely return later if it remains pending.">
                Determining subset eligibility...
              </span>
              <HelpTip
                text={`${SUBSET_SELECTED_HELP} The app will route you to the next applicable Anes-A step after the decision is recorded.`}
              />
            </div>
          ) : null}
          {props.subsetWaitState === "pending" ? (
            <div data-testid="subset-pending-state" className="inline-help">
              <span>
                Subset decision still processing. You can safely leave and
                return later.
              </span>
              <HelpTip
                text={`${SUBSET_SELECTED_HELP} Once the decision is available, subset-selected cases continue into updated plan and questionnaire work; non-subset cases finish after the ChatEHR Chart Review.`}
              />
            </div>
          ) : null}
        </div>
      ) : null}

      {props.activeView === "updated_plan" ? (
        <div
          className="page-grid"
          data-tutorial-anchor="anes-a-updated-plan-panel"
        >
          <ChartReviewComparisonTable
            title="Manual Chart Review vs ChatEHR Chart Review"
            manualSections={props.manualSections}
            chatSections={props.chatSections}
            tutorialAnchorId="anes-a-comparison-table"
            headerContent={
              <p className="field-hint">
                Review and compare the Manual Chart Review and ChatEHR Chart
                Review. Use the information to update your anesthetic plan.
              </p>
            }
          />
        </div>
      ) : null}

      {props.activeView === "utility_questionnaire" ? (
        <div
          className="page-grid"
          data-tutorial-anchor="anes-a-utility-questionnaire-panel"
        >
          <UtilityQuestionnaireEditor
            value={
              props.canEditActiveStep
                ? props.utilityQuestionnaire
                : props.lockedUtilityQuestionnaire
            }
            manualSections={props.manualSections}
            chatSections={props.chatSections}
            tutorialAnchorId="anes-a-utility-questionnaire-editor"
            invalidSectionKeys={props.validation.sectionKeys}
            invalidControlKeys={props.validation.controlKeys}
            disabled={!props.canEditActiveStep}
            dataFocusFieldPrefix="utility_questionnaire"
            dataFocusFallbackOrderBase={0}
            onChange={props.onUtilityQuestionnaireChange}
            onEngage={() => void props.engage()}
          />
          {props.canEditActiveStep ? (
            <div data-tutorial-anchor="anes-a-questionnaire-submit-action">
              <DataFocusActionButton
                label="Submit Questionnaire"
                help="Submission finalizes this task. All steps will no longer be editable."
                dataFocusFieldId="utility_questionnaire.action.submit"
                dataFocusFallbackOrder={2000}
                testId="submit-anes-a-questionnaire"
                disabled={!workflowActionAvailability.available}
                onEngage={() => void props.engage()}
                onClick={props.onSubmitQuestionnaire}
              />
            </div>
          ) : null}
          <ValidationSummary feedback={props.validation} />
        </div>
      ) : null}

      {props.activeView === "submitted" ? (
        <SubmittedReadOnlyLayout
          onViewChatRaw={props.onViewChatRaw}
          planText={props.finalPlanText}
          rawDataHelp="Open the full raw ChatEHR output for this completed case in a read-only modal."
        >
          {props.subsetSelected ? (
            <UtilityQuestionnaireEditor
              title="Manual Chart Review, ChatEHR Chart Review, and Utility Questionnaire"
              value={props.lockedUtilityQuestionnaire}
              manualSections={props.lockedManualSections}
              chatSections={props.lockedChatSections}
              onChange={() => undefined}
              disabled
            />
          ) : (
            <ChartReviewComparisonTable
              title="Manual Chart Review vs ChatEHR Chart Review"
              manualSections={props.lockedManualSections}
              chatSections={props.lockedChatSections}
              helpText="Review the completed Manual Chart Review and ChatEHR Chart Review sections side by side."
            />
          )}
        </SubmittedReadOnlyLayout>
      ) : null}
    </>
  );
}
