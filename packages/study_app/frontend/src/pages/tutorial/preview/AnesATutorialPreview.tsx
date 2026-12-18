import { useEffect, useLayoutEffect, useState } from "react";

import { getStudyPromptTemplate } from "../../../api/workflows";
import { CHART_REVIEW_SECTIONS, parseChatEhrMarkdown } from "../../../studyConfig";
import { PageLayout } from "../../../components/common/PageScaffold";
import { useToast } from "../../../components/common/ToastProvider";
import { PlanLockConfirmationModal } from "../../../components/workflows/PlanLockConfirmationModal";
import { usePlanDrawerLayoutPreferences } from "../../workflows/components/workflowPersistence";
import { WorkflowStatusPanel } from "../../workflows/components/WorkflowStatusPanel";
import {
  AnesAPlanDrawerPresentation,
  ChatEhrRawDataModal,
  StudyPromptModal,
} from "../../workflows/components/caseWorkflow/AnesAWorkflowPresentation";
import { CaseWorkflowPanels } from "../../workflows/components/caseWorkflow/CaseWorkflowPanels";
import { emptyChatEhrLookback, type ChatEhrLookback } from "../../workflows/components/workflowTypes";
import {
  TUTORIAL_ANES_A_CASE,
  TUTORIAL_INITIAL_PLAN_TEXT,
  TUTORIAL_UPDATED_PLAN_TEXT,
  buildTutorialChatEhrRawText,
  buildTutorialChatSections,
  buildTutorialStudyPromptText,
  buildTutorialManualSections,
  buildTutorialUtilityQuestionnaire,
} from "../tutorialScenario";
import type { useTutorialWorkflowController } from "../useTutorialWorkflowController";
import { TutorialNewCasePreview } from "./TutorialNewCasePreview";
import { buildWorkflowStepDescriptors, TutorialPreviewPanel, type TutorialPreviewProps } from "./shared";

export function AnesATutorialPreview(
  props: TutorialPreviewProps & {
    controller: ReturnType<typeof useTutorialWorkflowController>;
  },
) {
  const toast = useToast();
  const [manualSections, setManualSections] = useState(buildTutorialManualSections);
  const [chatSections, setChatSections] = useState(buildTutorialChatSections);
  const [chatLookback, setChatLookback] = useState<ChatEhrLookback>({
    ...emptyChatEhrLookback(),
    option: "1_year",
  });
  const [chatRawText, setChatRawText] = useState(buildTutorialChatEhrRawText);
  const [utilityQuestionnaire, setUtilityQuestionnaire] = useState(buildTutorialUtilityQuestionnaire);
  const [initialPlanText, setInitialPlanText] = useState(TUTORIAL_INITIAL_PLAN_TEXT);
  const [updatedPlanText, setUpdatedPlanText] = useState(TUTORIAL_UPDATED_PLAN_TEXT);
  const [initialPlanDrawerExpanded, setInitialPlanDrawerExpanded] = useState(true);
  const [updatedPlanDrawerExpanded, setUpdatedPlanDrawerExpanded] = useState(true);
  const [updatedPlanReferenceDrawerExpanded, setUpdatedPlanReferenceDrawerExpanded] = useState(false);
  const [promptOpen, setPromptOpen] = useState(false);
  const [rawModalOpen, setRawModalOpen] = useState(false);
  const [tutorialStudyPromptText, setTutorialStudyPromptText] = useState("");
  const [studyPromptState, setStudyPromptState] = useState<"loading" | "ready" | "error">("loading");
  const planDrawerLayout = usePlanDrawerLayoutPreferences("tutorial-anes-a");

  useEffect(() => {
    let canceled = false;
    void getStudyPromptTemplate()
      .then((response) => {
        if (canceled) {
          return;
        }
        setTutorialStudyPromptText(buildTutorialStudyPromptText(response.prompt_template));
        setStudyPromptState("ready");
      })
      .catch(() => {
        if (canceled) {
          return;
        }
        setTutorialStudyPromptText("");
        setStudyPromptState("error");
      });
    return () => {
      canceled = true;
    };
  }, []);

  const applyChatEhrParse = () => {
    const parsed = parseChatEhrMarkdown(chatRawText);
    if (!parsed.parsedHeaders.length) {
      toast.error("Unable to auto-parse ChatEHR text. Paste the structured output with section headings.");
      return;
    }
    const nextSections = CHART_REVIEW_SECTIONS.map((section) => ({
      key: section.key,
      label: section.label,
      entry: {
        value: parsed.sections[section.key] ?? "",
        explicit_blank: false,
        cached_value: parsed.sections[section.key] ?? "",
      },
    }));
    setChatSections(nextSections);
    setRawModalOpen(false);
    toast.success("ChatEHR draft auto-parsed.");
  };

  const activeView =
    props.step.id === "anes_a_new_case"
      ? "manual_chart_review"
      : props.step.id === "anes_a_chat_ehr_chart_review"
          ? "chat_ehr_chart_review"
          : props.step.id === "anes_a_updated_plan"
            ? "updated_plan"
            : props.step.id === "anes_a_utility_questionnaire"
              ? "utility_questionnaire"
              : "manual_chart_review";

  const workflowSteps = buildWorkflowStepDescriptors(
    [
      { key: "manual_chart_review", label: "Manual Chart Review & Plan" },
      { key: "chat_ehr_chart_review", label: "ChatEHR Chart Review" },
      { key: "updated_plan", label: "Updated Plan" },
      { key: "utility_questionnaire", label: "Questionnaire" },
      { key: "submitted", label: "Submitted" },
    ],
    activeView,
  );

  useLayoutEffect(() => {
    if (activeView === "manual_chart_review") {
      setInitialPlanDrawerExpanded(true);
    }
    if (activeView === "updated_plan") {
      setUpdatedPlanDrawerExpanded(true);
    }
    if (activeView === "utility_questionnaire") {
      setUpdatedPlanReferenceDrawerExpanded(false);
    }
  }, [activeView]);

  const promptModalValue =
    studyPromptState === "ready"
      ? tutorialStudyPromptText
      : studyPromptState === "error"
        ? "Unable to load the study prompt."
        : "Loading study prompt...";

  const footerContent =
    activeView === "manual_chart_review" ? (
      <AnesAPlanDrawerPresentation
        mode="initial_plan"
        value={initialPlanText}
        editable
        expanded={initialPlanDrawerExpanded}
        validation={props.controller.anesA.validation}
        onToggle={() => setInitialPlanDrawerExpanded((current) => !current)}
        onChange={(next) => {
          setInitialPlanText(next);
          props.controller.anesA.clearValidation();
        }}
        onAction={() =>
          props.controller.anesA.requestInitialPlanLock(
            manualSections,
            initialPlanText,
            () => setInitialPlanDrawerExpanded(true),
          )
        }
        heightRatio={planDrawerLayout.currentRatio}
        shortcutMaximized={planDrawerLayout.shortcutMaximized}
        onHeightRatioChange={planDrawerLayout.setCurrentRatio}
        onToggleHeightPreset={planDrawerLayout.togglePreset}
      />
    ) : activeView === "updated_plan" ? (
      <AnesAPlanDrawerPresentation
        mode="updated_plan"
        value={updatedPlanText}
        editable
        expanded={updatedPlanDrawerExpanded}
        validation={props.controller.anesA.validation}
        onToggle={() => setUpdatedPlanDrawerExpanded((current) => !current)}
        onChange={(next) => {
          setUpdatedPlanText(next);
          props.controller.anesA.clearValidation();
        }}
        onAction={() =>
          props.controller.anesA.requestUpdatedPlanLock(updatedPlanText, () => setUpdatedPlanDrawerExpanded(true))
        }
        heightRatio={planDrawerLayout.currentRatio}
        shortcutMaximized={planDrawerLayout.shortcutMaximized}
        onHeightRatioChange={planDrawerLayout.setCurrentRatio}
        onToggleHeightPreset={planDrawerLayout.togglePreset}
      />
    ) : activeView === "utility_questionnaire" ? (
      <AnesAPlanDrawerPresentation
        mode="updated_plan_reference"
        value={updatedPlanText}
        expanded={updatedPlanReferenceDrawerExpanded}
        onToggle={() => setUpdatedPlanReferenceDrawerExpanded((current) => !current)}
        heightRatio={planDrawerLayout.currentRatio}
        shortcutMaximized={planDrawerLayout.shortcutMaximized}
        onHeightRatioChange={planDrawerLayout.setCurrentRatio}
        onToggleHeightPreset={planDrawerLayout.togglePreset}
      />
    ) : null;

  if (props.step.id === "anes_a_new_case") {
    return <TutorialNewCasePreview controller={props.controller} />;
  }

  return (
    <>
      <TutorialPreviewPanel note={props.step.tutorialNote}>
        <PageLayout
          title={TUTORIAL_ANES_A_CASE.displayName}
          description={`Anes-A Workflow · Case ID ${TUTORIAL_ANES_A_CASE.caseId} · Task ID ${TUTORIAL_ANES_A_CASE.taskId}`}
          breadcrumbs={[
            { label: "Task Dashboard", href: "/" },
            { label: TUTORIAL_ANES_A_CASE.displayName, href: `/cases/${TUTORIAL_ANES_A_CASE.caseId}` },
            { label: "Anes-A Workflow" },
          ]}
          stickyHeaderContent={
            <WorkflowStatusPanel
              steps={workflowSteps}
              activeStep={activeView}
              tutorialAnchorId="workflow-status-panel"
              onStepSelect={(stepKey) => {
                if (stepKey === "manual_chart_review") {
                  props.onNavigate("anes_a", "anes_a_manual_chart_review");
                } else if (stepKey === "chat_ehr_chart_review") {
                  props.onNavigate("anes_a", "anes_a_chat_ehr_chart_review");
                } else if (stepKey === "updated_plan") {
                  props.onNavigate("anes_a", "anes_a_updated_plan");
                } else if (stepKey === "utility_questionnaire") {
                  props.onNavigate("anes_a", "anes_a_utility_questionnaire");
                }
              }}
            />
          }
          footerContent={footerContent}
          wide
          drawerInset
          boundedScroll
        >
          <CaseWorkflowPanels
            activeView={activeView}
            canEditActiveStep
            chatLookback={chatLookback}
            chatRawText={chatRawText}
            chatSections={chatSections}
            currentStep={activeView}
            engage={async () => undefined}
            finalPlanText={updatedPlanText}
            initialPlanSnapshot={initialPlanText}
            lockedChatLookback={chatLookback}
            lockedChatSections={chatSections}
            lockedManualSections={manualSections}
            lockedUtilityQuestionnaire={utilityQuestionnaire}
            manualChartReviewValueColumnTutorialAnchorId={
              props.step.id === "anes_a_manual_chart_review"
                ? "anes-a-manual-chart-review-value-column"
                : undefined
            }
            manualSections={manualSections}
            onChatComplete={async () =>
              props.controller.anesA.completeChatEhr({
                chatSections,
                chatRawText,
                chatLookback,
              })
            }
            onChatLookbackChange={(next) => {
              setChatLookback(next);
              props.controller.anesA.clearValidation();
            }}
            onChatRawOpen={() => setRawModalOpen(true)}
            onChatSectionsChange={(nextSections) => {
              setChatSections(nextSections);
              props.controller.anesA.clearValidation();
            }}
            onInitialPlanComplete={async () => undefined}
            onManualChartReviewComplete={async () =>
              props.controller.anesA.completeManualChartReview(manualSections)
            }
            onManualSectionsChange={(nextSections) => {
              setManualSections(nextSections);
              props.controller.anesA.clearValidation();
            }}
            onPromptOpen={() => setPromptOpen(true)}
            onSubmitQuestionnaire={async () => props.controller.anesA.submitQuestionnaire(utilityQuestionnaire)}
            onUpdatedPlanComplete={async () => undefined}
            onUtilityQuestionnaireChange={(nextQuestionnaire) => {
              setUtilityQuestionnaire(nextQuestionnaire);
              props.controller.anesA.clearValidation();
            }}
            onViewChatRaw={() => setRawModalOpen(true)}
            planText={activeView === "manual_chart_review" ? initialPlanText : updatedPlanText}
            subsetSelected
            subsetWaitState="idle"
            updatedPlanSnapshot={updatedPlanText}
            utilityQuestionnaire={utilityQuestionnaire}
            validation={props.controller.anesA.validation}
          />
        </PageLayout>
      </TutorialPreviewPanel>
      {props.controller.planLock.state?.kind === "anes_a_initial" || props.controller.planLock.state?.kind === "anes_a_updated" ? (
        <PlanLockConfirmationModal
          message={props.controller.planLock.state.message}
          onCancel={props.controller.planLock.cancel}
          onConfirm={() => {
            if (props.controller.planLock.state?.kind === "anes_a_initial") {
              setInitialPlanDrawerExpanded(false);
            } else {
              setUpdatedPlanDrawerExpanded(false);
              setUpdatedPlanReferenceDrawerExpanded(false);
            }
            props.controller.planLock.confirm();
          }}
        />
      ) : null}
      {promptOpen ? (
        <StudyPromptModal
          onClose={() => setPromptOpen(false)}
          text={promptModalValue}
          copyText={studyPromptState === "ready" ? tutorialStudyPromptText : ""}
          copyAvailable={studyPromptState === "ready"}
          copyUnavailableMessage={
            studyPromptState === "error"
              ? "Unable to load the study prompt."
              : "Study prompt is still loading."
          }
          successMessage="Study prompt copied to the clipboard."
          errorMessage="Unable to copy the study prompt."
        />
      ) : null}
      {rawModalOpen ? (
        <ChatEhrRawDataModal
          canEdit
          rawText={chatRawText}
          onClose={() => setRawModalOpen(false)}
          onApplyChatEhrParse={applyChatEhrParse}
          onRawTextChange={(next) => {
            setChatRawText(next);
            props.controller.anesA.clearValidation();
          }}
        />
      ) : null}
    </>
  );
}
