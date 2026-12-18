import { PageLayout } from "../../../components/common/PageScaffold";
import { AdminTaskWorkspacePane } from "../AdminTaskWorkspacePane";
import { AdminCasesStickyHeader } from "./AdminCasesStickyHeader";
import { AdminCasesWorkspaceModals } from "./AdminCasesWorkspaceModals";
import type { AdminCasesPageController } from "./useAdminCasesPageController";

export function AdminCasesAssignmentsView(props: { controller: AdminCasesPageController }) {
  const { controller } = props;
  const studyTimezone = controller.auth.data!.study_timezone;

  return (
    <PageLayout
      title={controller.page.title}
      description={undefined}
      titleHelp={controller.page.description}
      breadcrumbs={controller.page.breadcrumbs}
      wide
      boundedScroll
      stickyHeaderContent={
        <AdminCasesStickyHeader
          blockButtonTestId="assignments-toolbar-block-button"
          modals={controller.modals}
          search={controller.search}
          view={controller.view}
          workspace={controller.workspace}
          workspaceKey={controller.workspaceKey}
          workspaceMode={controller.workspaceMode}
        />
      }
    >
      <>
        <AdminTaskWorkspacePane
          activeDraftIssueScope={controller.draftPreview.activeDraftIssueScope}
          clearDraftIssueFocus={controller.draftPreview.clearDraftIssueFocus}
          onOpenDraftIssues={controller.modals.openDraftIssues}
          plannerReviewFocusRequestKey={controller.modals.plannerReviewFocusRequestKey}
          plannerReviewTrayOpen={controller.modals.plannerReviewTrayOpen}
          plannerWorkspace={controller.modals.plannerWorkspace}
          setPlannerReviewTrayOpen={controller.modals.setPlannerReviewTrayOpen}
          workspace={controller.workspace}
        />
        <AdminCasesWorkspaceModals
          blockPickerOpen={controller.modals.blockPickerOpen}
          blockPickerQuery={controller.modals.blockPickerQuery}
          draftIssuesModalOpen={controller.modals.draftIssuesModalOpen}
          editorOpen={controller.modals.editorOpen}
          editorTargetLabel={controller.modals.editorTargetLabel}
          editorValues={controller.modals.editorValues}
          explorer={controller.explorer.data}
        headerSelectedBlock={controller.modals.headerSelectedBlock}
        headerSelectedBlockLabel={controller.modals.headerSelectedBlockLabel}
        plannerWorkspace={controller.modals.plannerWorkspace}
        requestPlannerReviewFocus={controller.modals.requestPlannerReviewFocus}
        search={controller.search}
        studyTimezone={studyTimezone}
          setActiveDraftIssueScope={controller.modals.setActiveDraftIssueScope}
          setBlockPickerOpen={controller.modals.setBlockPickerOpen}
          setBlockPickerQuery={controller.modals.setBlockPickerQuery}
          setDraftIssuesModalOpen={controller.modals.setDraftIssuesModalOpen}
          setEditorOpen={controller.modals.setEditorOpen}
          setEditorTargetLabel={controller.modals.setEditorTargetLabel}
          setEditorValues={controller.modals.setEditorValues}
          setSelectedBlockIntakeHistoryTarget={controller.modals.setSelectedBlockIntakeHistoryTarget}
          selectedBlockIntakeHistoryTarget={controller.modals.selectedBlockIntakeHistoryTarget}
          workspace={controller.workspace}
        />
      </>
    </PageLayout>
  );
}
