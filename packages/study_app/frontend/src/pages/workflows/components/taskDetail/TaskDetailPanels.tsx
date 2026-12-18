import { useRef } from "react";

import {
  ActionButton,
  ValidationFeedback,
  ValidationSummary,
} from "../../../../components/common/PageScaffold";
import type { TaskWorkflowView } from "../../../../workflowViews";
import { EfficiencyQuestionnaireEditor } from "../EfficiencyQuestionnaireEditor";
import { ChartReviewComparisonTable } from "../ChartReviewComparisonTable";
import { SectionEditor } from "../SectionEditor";
import { SubmittedReadOnlyLayout } from "../SubmittedReadOnlyLayout";
import { UtilityQuestionnaireEditor } from "../UtilityQuestionnaireEditor";
import type {
  EfficiencyQuestionnaire,
  SectionEntry,
  UtilityQuestionnaire,
} from "../workflowTypes";
import type { WorkflowActionAvailability } from "../shared/workflowActionAvailability";
import { useOptionalWorkflowDataFocusField } from "../shared/workflowDataFocus";

type TaskDetailPanelsProps = {
  activeView: TaskWorkflowView;
  caseArtifactChatSections: SectionEntry[];
  caseArtifactManualSections: SectionEntry[];
  canEditActiveStep: boolean;
  displayedEfficiencyQuestionnaire: EfficiencyQuestionnaire;
  displayedUtilityQuestionnaire: UtilityQuestionnaire;
  engage: () => Promise<void>;
  latestEfficiencyQuestionnaire: EfficiencyQuestionnaire;
  latestPlanText: string;
  latestUtilityQuestionnaire: UtilityQuestionnaire;
  onEfficiencyQuestionnaireChange: (value: EfficiencyQuestionnaire) => void;
  onSubmitEfficiencyQuestionnaire: () => Promise<void>;
  onSubmitUtilityQuestionnaire: () => Promise<void>;
  onUtilityQuestionnaireChange: (value: UtilityQuestionnaire) => void;
  onViewChatRaw: () => void;
  planText: string;
  retrospectiveEfficiencyReviewNote?: string;
  retrospectiveUtilityReviewNote?: string;
  showEfficiencyReview: boolean;
  submittedSourcePanels: Array<"manual_chart_review" | "chat_ehr_chart_review">;
  showUtilityReview: boolean;
  validation: ValidationFeedback;
  workflowActionAvailability?: WorkflowActionAvailability;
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

export function TaskDetailPanels(props: TaskDetailPanelsProps) {
  const workflowActionAvailability =
    props.workflowActionAvailability ?? ACTIONS_AVAILABLE;
  return (
    <>
      {props.activeView === "utility_questionnaire" ? (
        <div
          className="page-grid"
          data-tutorial-anchor="reviewer-utility-questionnaire-panel"
        >
          <UtilityQuestionnaireEditor
            value={
              props.canEditActiveStep
                ? props.displayedUtilityQuestionnaire
                : props.latestUtilityQuestionnaire
            }
            manualSections={props.caseArtifactManualSections}
            chatSections={props.caseArtifactChatSections}
            retrospectiveReviewNote={props.retrospectiveUtilityReviewNote}
            tutorialAnchorId="reviewer-utility-questionnaire-editor"
            invalidSectionKeys={props.validation.sectionKeys}
            invalidControlKeys={props.validation.controlKeys}
            disabled={!props.canEditActiveStep}
            dataFocusFieldPrefix="utility_questionnaire"
            dataFocusFallbackOrderBase={0}
            onChange={props.onUtilityQuestionnaireChange}
            onEngage={() => void props.engage()}
          />
          {props.canEditActiveStep ? (
            <div data-tutorial-anchor="reviewer-utility-submit-action">
              <DataFocusActionButton
                label="Submit Utility Questionnaire"
                help="Submission finalizes this task. All steps will no longer be editable."
                dataFocusFieldId="utility_questionnaire.action.submit"
                dataFocusFallbackOrder={2000}
                testId="submit-utility-questionnaire"
                disabled={!workflowActionAvailability.available}
                onEngage={() => void props.engage()}
                onClick={props.onSubmitUtilityQuestionnaire}
              />
            </div>
          ) : null}
          <ValidationSummary feedback={props.validation} />
        </div>
      ) : null}

      {props.activeView === "efficiency_questionnaire" ? (
        <div
          className="page-grid"
          data-tutorial-anchor="reviewer-efficiency-questionnaire-panel"
        >
          <EfficiencyQuestionnaireEditor
            value={
              props.canEditActiveStep
                ? props.displayedEfficiencyQuestionnaire
                : props.latestEfficiencyQuestionnaire
            }
            retrospectiveReviewNote={props.retrospectiveEfficiencyReviewNote}
            tutorialAnchorId="reviewer-efficiency-questionnaire-editor"
            invalidControlKeys={props.validation.controlKeys}
            disabled={!props.canEditActiveStep}
            dataFocusFieldPrefix="efficiency_questionnaire"
            dataFocusFallbackOrderBase={0}
            onChange={props.onEfficiencyQuestionnaireChange}
            onEngage={() => void props.engage()}
          />
          {props.canEditActiveStep ? (
            <div data-tutorial-anchor="reviewer-efficiency-submit-action">
              <DataFocusActionButton
                label="Submit Questionnaire"
                help="Submission finalizes this task. All steps will no longer be editable."
                dataFocusFieldId="efficiency_questionnaire.action.submit"
                dataFocusFallbackOrder={2000}
                testId="submit-efficiency-questionnaire"
                disabled={!workflowActionAvailability.available}
                onEngage={() => void props.engage()}
                onClick={props.onSubmitEfficiencyQuestionnaire}
              />
            </div>
          ) : null}
          <ValidationSummary feedback={props.validation} />
        </div>
      ) : null}

      {props.activeView === "submitted" ? (
        <SubmittedReadOnlyLayout
          onViewChatRaw={props.onViewChatRaw}
          planText={props.latestPlanText || props.planText}
          rawDataHelp="Open the full raw ChatEHR output for this completed task in a read-only modal."
        >
          {props.submittedSourcePanels.length === 2 ? (
            <ChartReviewComparisonTable
              title="Manual Chart Review vs ChatEHR Chart Review"
              manualSections={props.caseArtifactManualSections}
              chatSections={props.caseArtifactChatSections}
              tutorialAnchorId="reviewer-comparison-table"
              helpText="Review the completed source material side by side."
            />
          ) : null}
          {props.submittedSourcePanels.length === 1 &&
          props.submittedSourcePanels[0] === "manual_chart_review" ? (
            <SectionEditor
              title="Manual Chart Review"
              valueColumnLabel="Manual Chart Review"
              sections={props.caseArtifactManualSections}
              onChange={() => undefined}
              disabled
              helpText="Completed Manual Chart Review source content for this task."
            />
          ) : null}
          {props.submittedSourcePanels.length === 1 &&
          props.submittedSourcePanels[0] === "chat_ehr_chart_review" ? (
            <SectionEditor
              title="ChatEHR Chart Review"
              valueColumnLabel="ChatEHR Chart Review"
              sections={props.caseArtifactChatSections}
              onChange={() => undefined}
              disabled
              helpText="Completed structured ChatEHR chart review content for this task."
            />
          ) : null}
          {props.showUtilityReview ? (
            <UtilityQuestionnaireEditor
              value={props.latestUtilityQuestionnaire}
              manualSections={props.caseArtifactManualSections}
              chatSections={props.caseArtifactChatSections}
              retrospectiveReviewNote={props.retrospectiveUtilityReviewNote}
              onChange={() => undefined}
              disabled
            />
          ) : null}
          {props.showEfficiencyReview ? (
            <EfficiencyQuestionnaireEditor
              value={props.latestEfficiencyQuestionnaire}
              retrospectiveReviewNote={props.retrospectiveEfficiencyReviewNote}
              onChange={() => undefined}
              disabled
            />
          ) : null}
        </SubmittedReadOnlyLayout>
      ) : null}
    </>
  );
}
