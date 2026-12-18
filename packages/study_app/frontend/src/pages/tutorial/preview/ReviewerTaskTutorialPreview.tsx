import { useLayoutEffect, useMemo, useState } from "react";

import { PageLayout } from "../../../components/common/PageScaffold";
import { PlanLockConfirmationModal } from "../../../components/workflows/PlanLockConfirmationModal";
import { AnestheticPlanDrawer } from "../../workflows/components/AnestheticPlanDrawer";
import {
  ReviewerEligibilityModal,
  ReviewerSkipCaseModal,
  type ReviewerDeclineDecision,
} from "../../workflows/components/taskDetail/TaskDetailModals";
import { TaskDetailPanels } from "../../workflows/components/taskDetail/TaskDetailPanels";
import {
  RETROSPECTIVE_CHAT_ONLY_REVIEW_NOTE,
  RETROSPECTIVE_MANUAL_AND_CHAT_REVIEW_NOTE,
  TaskSourceMaterialPanels,
  type ReviewerSourcePanel,
} from "../../workflows/components/taskDetail/TaskSourceMaterialPanels";
import { WorkflowStatusPanel } from "../../workflows/components/WorkflowStatusPanel";
import { usePlanDrawerLayoutPreferences } from "../../workflows/components/workflowPersistence";
import {
  TUTORIAL_CREATE_CASE_VALUES,
  TUTORIAL_REVIEWER_CASES,
  TUTORIAL_REVIEWER_PLAN_TEXT,
  buildTutorialChatSections,
  buildTutorialEfficiencyQuestionnaire,
  buildTutorialManualSections,
  buildTutorialUtilityQuestionnaire,
} from "../tutorialScenario";
import type { useTutorialWorkflowController } from "../useTutorialWorkflowController";
import { buildWorkflowStepDescriptors, type ReviewerTutorialSectionId, type TutorialPreviewProps } from "./shared";

export function ReviewerTaskTutorialPreview(
  props: TutorialPreviewProps & {
    controller: ReturnType<typeof useTutorialWorkflowController>;
    sectionId: ReviewerTutorialSectionId;
  },
) {
  const isEfficiency = props.sectionId === "anes_d";
  const caseIdentity = TUTORIAL_REVIEWER_CASES[props.sectionId];
  const tutorialCaseInfo = {
    patient_first_name: TUTORIAL_CREATE_CASE_VALUES.patient_first_name,
    patient_last_name: TUTORIAL_CREATE_CASE_VALUES.patient_last_name,
    patient_mrn: TUTORIAL_CREATE_CASE_VALUES.patient_mrn,
    procedure_name: TUTORIAL_CREATE_CASE_VALUES.procedure_name,
    procedure_date: TUTORIAL_CREATE_CASE_VALUES.procedure_date,
    surgical_specialty: TUTORIAL_CREATE_CASE_VALUES.surgical_specialty,
    subset_selected: true,
  } as const;
  const [planText, setPlanText] = useState(TUTORIAL_REVIEWER_PLAN_TEXT);
  const [utilityQuestionnaire, setUtilityQuestionnaire] = useState(buildTutorialUtilityQuestionnaire);
  const [efficiencyQuestionnaire, setEfficiencyQuestionnaire] = useState(buildTutorialEfficiencyQuestionnaire);
  const [skipDecision, setSkipDecision] =
    useState<ReviewerDeclineDecision>("declined_prior_care");
  const [skipReason, setSkipReason] = useState("");
  const manualSections = useMemo(buildTutorialManualSections, []);
  const chatSections = useMemo(buildTutorialChatSections, []);
  const activeView =
    props.step.id === "reviewer_efficiency_questionnaire"
      ? "efficiency_questionnaire"
      : props.step.id === "reviewer_utility_questionnaire"
        ? "utility_questionnaire"
        : "plan";
  const workflowSteps = buildWorkflowStepDescriptors(
    [
      { key: "plan", label: "Plan" },
      { key: isEfficiency ? "efficiency_questionnaire" : "utility_questionnaire", label: "Questionnaire" },
      { key: "submitted", label: "Submitted" },
    ],
    activeView,
  );
  const planDrawerLayout = usePlanDrawerLayoutPreferences("tutorial-reviewer");
  const roleLabelText =
    props.sectionId === "anes_b" ? "Anes-B Evaluation" : props.sectionId === "anes_c" ? "Anes-C Evaluation" : "Anes-D Evaluation";
  const [reviewerPlanDrawerExpanded, setReviewerPlanDrawerExpanded] = useState(activeView === "plan");
  const isSubmitted = props.controller.reviewer.isSubmitted(props.sectionId);
  const sourcePanels: ReviewerSourcePanel[] = isEfficiency
    ? ["chat_ehr_chart_review"]
    : ["manual_chart_review", "chat_ehr_chart_review"];

  useLayoutEffect(() => {
    setReviewerPlanDrawerExpanded(activeView === "plan");
  }, [activeView]);

  const returnToTutorialDashboard = () => {
    props.onNavigate("dashboard", "dashboard_overview");
  };

  const openSkipDialog = () => {
    setSkipDecision("declined_prior_care");
    setSkipReason("");
    props.controller.reviewer.openSkipDialog(props.sectionId);
  };

  const cancelSkipDialog = () => {
    setSkipReason("");
    props.controller.reviewer.cancelSkipDialog();
  };

  const confirmSkipDialog = () => {
    props.controller.reviewer.confirmSkipDialog(props.sectionId);
    setSkipReason("");
  };

  const eligibilityTutorialNote = (
    <div className="tutorial-modal-note-row">
      <div
        className="tutorial-modal-note-card"
        role="note"
        aria-label="Tutorial note"
      >
        <div className="tutorial-modal-note-eyebrow">Tutorial</div>
        <p>
          In Tutorial, Continue advances to the plan workspace. In the real
          workflow, Continue records eligibility and opens or returns to the
          task. Use Skip Case for prior care or scope concern.
        </p>
      </div>
    </div>
  );

  const skipTutorialNote = (
    <div className="tutorial-modal-note-row">
      <div
        className="tutorial-modal-note-card"
        role="note"
        aria-label="Tutorial note"
      >
        <div className="tutorial-modal-note-eyebrow">Tutorial</div>
        <p>
          In Tutorial, Skip Case continues the tutorial. In the real workflow,
          Skip Case closes the case and removes it from your tasks. Use Skip
          Case for prior care or scope concern.
        </p>
      </div>
    </div>
  );

  const footerContent =
    activeView === "plan" ? (
      <AnestheticPlanDrawer
        title="Anesthetic Plan"
        value={planText}
        editable={!isSubmitted}
        expanded={reviewerPlanDrawerExpanded}
        validation={props.controller.reviewer.reviewerValidation}
        tutorialAnchorId="reviewer-plan-drawer"
        onToggle={() => setReviewerPlanDrawerExpanded((current) => !current)}
        onChange={(next) => {
          setPlanText(next);
          props.controller.reviewer.clearValidation();
        }}
        actionLabel={!isSubmitted ? "Submit Anesthetic Plan" : undefined}
        onAction={() =>
          props.controller.reviewer.requestPlanLock(props.sectionId, planText, () => setReviewerPlanDrawerExpanded(true))
        }
        heightRatio={planDrawerLayout.currentRatio}
        shortcutMaximized={planDrawerLayout.shortcutMaximized}
        onHeightRatioChange={planDrawerLayout.setCurrentRatio}
        onToggleHeightPreset={planDrawerLayout.togglePreset}
      />
    ) : (
      <AnestheticPlanDrawer
        title="Anesthetic Plan"
        value={planText}
        expanded={reviewerPlanDrawerExpanded}
        tutorialAnchorId="reviewer-plan-drawer"
        onToggle={() => setReviewerPlanDrawerExpanded((current) => !current)}
        heightRatio={planDrawerLayout.currentRatio}
        shortcutMaximized={planDrawerLayout.shortcutMaximized}
        onHeightRatioChange={planDrawerLayout.setCurrentRatio}
        onToggleHeightPreset={planDrawerLayout.togglePreset}
      />
    );

  return (
    <PageLayout
      title={caseIdentity.displayName}
      description={`${roleLabelText} · Case ID ${caseIdentity.caseId} · Task ID ${caseIdentity.taskId}`}
      breadcrumbs={[
        { label: "Task Dashboard", href: "/" },
        { label: caseIdentity.displayName, href: `/tasks/${caseIdentity.taskId}` },
        { label: roleLabelText },
      ]}
      headerActions={
        props.controller.reviewer.canShowSkipCaseAction(props.sectionId) ? (
          <button
            type="button"
            className="ghost-button"
            data-testid="tutorial-skip-case-button"
            onClick={openSkipDialog}
          >
            Skip Case
          </button>
        ) : null
      }
      stickyHeaderContent={
        <WorkflowStatusPanel
          steps={workflowSteps}
          activeStep={activeView}
          tutorialAnchorId="workflow-status-panel"
          onStepSelect={(stepKey) => {
            if (stepKey === "plan") {
              props.onNavigate(props.sectionId, "reviewer_plan");
            } else {
              props.onNavigate(
                props.sectionId,
                isEfficiency ? "reviewer_efficiency_questionnaire" : "reviewer_utility_questionnaire",
              );
            }
          }}
        />
      }
      footerContent={footerContent}
      wide
      boundedScroll
    >
      <TaskSourceMaterialPanels
        activeView={activeView}
        chatSections={chatSections}
        manualSections={manualSections}
        questionnaireKind={isEfficiency ? "efficiency" : "utility"}
        sourcePanels={sourcePanels}
      />
      <TaskDetailPanels
        activeView={activeView}
        caseArtifactChatSections={chatSections}
        caseArtifactManualSections={manualSections}
        canEditActiveStep={!isSubmitted}
        displayedEfficiencyQuestionnaire={efficiencyQuestionnaire}
        displayedUtilityQuestionnaire={utilityQuestionnaire}
        engage={async () => undefined}
        latestEfficiencyQuestionnaire={efficiencyQuestionnaire}
        latestPlanText={planText}
        latestUtilityQuestionnaire={utilityQuestionnaire}
        onEfficiencyQuestionnaireChange={(nextQuestionnaire) => {
          setEfficiencyQuestionnaire(nextQuestionnaire);
          props.controller.reviewer.clearValidation();
        }}
        onSubmitEfficiencyQuestionnaire={async () =>
          props.controller.reviewer.submitEfficiencyQuestionnaire(props.sectionId, efficiencyQuestionnaire)
        }
        onSubmitUtilityQuestionnaire={async () =>
          props.controller.reviewer.submitUtilityQuestionnaire(
            props.sectionId as Exclude<ReviewerTutorialSectionId, "anes_d">,
            utilityQuestionnaire,
          )
        }
        onUtilityQuestionnaireChange={(nextQuestionnaire) => {
          setUtilityQuestionnaire(nextQuestionnaire);
          props.controller.reviewer.clearValidation();
        }}
        onViewChatRaw={() => undefined}
        planText={planText}
        retrospectiveEfficiencyReviewNote={RETROSPECTIVE_CHAT_ONLY_REVIEW_NOTE}
        retrospectiveUtilityReviewNote={
          RETROSPECTIVE_MANUAL_AND_CHAT_REVIEW_NOTE
        }
        showEfficiencyReview={isEfficiency}
        submittedSourcePanels={sourcePanels}
        showUtilityReview={!isEfficiency}
        validation={props.controller.reviewer.reviewerValidation}
      />
      {props.controller.reviewer.eligibilityReviewModalSectionId === props.sectionId ? (
        <ReviewerEligibilityModal
          caseInfo={tutorialCaseInfo}
          onReturnHome={returnToTutorialDashboard}
          onShowSkip={openSkipDialog}
          onSubmitEligibilityReview={() =>
            props.controller.reviewer.acknowledgeEligibilityReview(props.sectionId)
          }
          reviewerAttestationRequired
          tutorialNote={eligibilityTutorialNote}
        />
      ) : null}
      {props.controller.reviewer.skipDialogSectionId === props.sectionId ? (
        <ReviewerSkipCaseModal
          caseInfo={tutorialCaseInfo}
          onCancel={cancelSkipDialog}
          onConfirm={confirmSkipDialog}
          onDecisionChange={setSkipDecision}
          onReasonChange={setSkipReason}
          reason={skipReason}
          skipDecision={skipDecision}
          tutorialNote={skipTutorialNote}
        />
      ) : null}
      {props.controller.planLock.state?.kind === "reviewer" && props.controller.planLock.state.sectionId === props.sectionId ? (
        <PlanLockConfirmationModal
          message={props.controller.planLock.state.message}
          onCancel={props.controller.planLock.cancel}
          onConfirm={() => {
            setReviewerPlanDrawerExpanded(false);
            props.controller.planLock.confirm();
          }}
        />
      ) : null}
    </PageLayout>
  );
}
