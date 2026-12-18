import type { TaskWorkflowView } from "../../../../workflowViews";
import { ChartReviewComparisonTable } from "../ChartReviewComparisonTable";
import { SectionEditor } from "../SectionEditor";
import type { SectionEntry } from "../workflowTypes";

export const RETROSPECTIVE_MANUAL_AND_CHAT_REVIEW_NOTE =
  "If you manually review the EHR, disregard notes, labs, tests, or other data that occurred after the start of the Anesthesia Case. Only use information that would have been available to the anesthetist who completed the Manual Chart Review or generated the ChatEHR Chart Review.";

export const RETROSPECTIVE_CHAT_ONLY_REVIEW_NOTE =
  "If you manually review the EHR, disregard notes, labs, tests, or other data that occurred after the start of the Anesthesia Case. Only use information that would have been available when the ChatEHR Chart Review was generated.";

export type ReviewerSourcePanel =
  | "manual_chart_review"
  | "chat_ehr_chart_review";

type TaskSourceMaterialPanelsProps = {
  activeView: TaskWorkflowView;
  chatSections: SectionEntry[];
  manualSections: SectionEntry[];
  questionnaireKind: string;
  sourcePanels: ReviewerSourcePanel[];
};

export function normalizeReviewerSourcePanels(
  sourcePanels: string[],
): ReviewerSourcePanel[] {
  return sourcePanels.filter(
    (panel): panel is ReviewerSourcePanel =>
      panel === "manual_chart_review" || panel === "chat_ehr_chart_review",
  );
}

export function TaskSourceMaterialPanels(props: TaskSourceMaterialPanelsProps) {
  const hideStandaloneSources =
    props.activeView === "submitted" ||
    (props.questionnaireKind === "utility" &&
      props.activeView === "utility_questionnaire");
  const showStandaloneSourceComparison =
    props.activeView === "plan" &&
    props.sourcePanels.includes("manual_chart_review") &&
    props.sourcePanels.includes("chat_ehr_chart_review");
  const showSourceReferencePanels =
    props.sourcePanels.length > 0 &&
    !showStandaloneSourceComparison &&
    !hideStandaloneSources;
  const showSingleSourceReferencePanel =
    showSourceReferencePanels && props.sourcePanels.length === 1;
  const singleSourcePanelKey = showSingleSourceReferencePanel
    ? props.sourcePanels[0]
    : null;
  const chatEhrReferenceHelpText =
    props.activeView === "efficiency_questionnaire"
      ? undefined
      : "Completed structured ChatEHR chart review content for this task.";

  if (showStandaloneSourceComparison) {
    return (
      <ChartReviewComparisonTable
        title="Manual Chart Review vs ChatEHR Chart Review"
        manualSections={props.manualSections}
        chatSections={props.chatSections}
        headerContent={
          <p className="field-hint">
            Review and compare the Manual Chart Review and ChatEHR Chart Review.
            Use the information to create your anesthetic plan.{" "}
            {RETROSPECTIVE_MANUAL_AND_CHAT_REVIEW_NOTE}
          </p>
        }
      />
    );
  }

  if (showSingleSourceReferencePanel) {
    if (singleSourcePanelKey === "manual_chart_review") {
      return (
        <SectionEditor
          title="Manual Chart Review"
          valueColumnLabel="Manual Chart Review"
          sections={props.manualSections}
          onChange={() => undefined}
          disabled
          helpText="Completed Manual Chart Review source content for this task."
        />
      );
    }

    if (singleSourcePanelKey === "chat_ehr_chart_review") {
      return (
        <SectionEditor
          title="ChatEHR Chart Review"
          valueColumnLabel="ChatEHR Chart Review"
          sections={props.chatSections}
          onChange={() => undefined}
          disabled
          headerContent={
            props.activeView === "plan" ? (
              <p className="field-hint">
                Review the ChatEHR Chart Review. Use the information to create
                your anesthetic plan. {RETROSPECTIVE_CHAT_ONLY_REVIEW_NOTE}
              </p>
            ) : undefined
          }
          helpText={
            props.activeView === "plan" ? undefined : chatEhrReferenceHelpText
          }
        />
      );
    }

    return null;
  }

  if (!showSourceReferencePanels) {
    return null;
  }

  return (
    <div className="split-pane">
      {props.sourcePanels.includes("manual_chart_review") ? (
        <SectionEditor
          title="Manual Chart Review"
          valueColumnLabel="Manual Chart Review"
          sections={props.manualSections}
          onChange={() => undefined}
          disabled
          helpText="Completed Manual Chart Review source content for this task."
        />
      ) : null}
      {props.sourcePanels.includes("chat_ehr_chart_review") ? (
        <SectionEditor
          title="ChatEHR Chart Review"
          valueColumnLabel="ChatEHR Chart Review"
          sections={props.chatSections}
          onChange={() => undefined}
          disabled
          headerContent={
            props.activeView === "plan" ? (
              <p className="field-hint">
                Review the ChatEHR Chart Review. Use the information to create
                your anesthetic plan. {RETROSPECTIVE_CHAT_ONLY_REVIEW_NOTE}
              </p>
            ) : undefined
          }
          helpText={
            props.activeView === "plan" ? undefined : chatEhrReferenceHelpText
          }
        />
      ) : null}
    </div>
  );
}
