import { DashboardTutorialPreview } from "./preview/DashboardTutorialPreview";
import { AnesATutorialPreview } from "./preview/AnesATutorialPreview";
import { ReviewerTaskTutorialPreview } from "./preview/ReviewerTaskTutorialPreview";
import { type ReviewerTutorialSectionId, type TutorialPreviewProps } from "./preview/shared";
import { useTutorialWorkflowController } from "./useTutorialWorkflowController";

export function TutorialPreview(props: TutorialPreviewProps) {
  const controller = useTutorialWorkflowController({
    sectionId: props.sectionId,
    stepId: props.step.id,
    onNavigate: props.onNavigate,
  });

  if (props.sectionId === "dashboard") {
    return <DashboardTutorialPreview {...props} />;
  }
  if (props.sectionId === "anes_a") {
    return <AnesATutorialPreview {...props} controller={controller} />;
  }
  return (
    <ReviewerTaskTutorialPreview
      {...props}
      controller={controller}
      sectionId={props.sectionId as ReviewerTutorialSectionId}
    />
  );
}
