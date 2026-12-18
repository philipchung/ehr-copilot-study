import { TablePagination } from "../../../components/tables/TablePagination";
import { PageLayout } from "../../../components/common/PageScaffold";
import { BLOCK_MEMBERSHIP_HELP } from "../../../lifecycleHelp";
import { AdminCasesWorkspaceFrame } from "../components/AdminCasesWorkspaceFrame";
import { AdminCasesWorkspaceToolbar } from "../components/AdminCasesWorkspaceToolbar";
import { AdminCasesInspector } from "./AdminCasesInspector";
import { AdminCasesExplorerTable } from "./AdminCasesExplorerTable";
import { AdminCasesStickyHeader } from "./AdminCasesStickyHeader";
import { AdminCasesTimelineModal } from "./AdminCasesTimelineModal";
import { AdminCasesWorkspaceModals } from "./AdminCasesWorkspaceModals";
import { useAdminCasesExplorerFocus } from "./useAdminCasesExplorerFocus";
import type { AdminCasesPageController } from "./useAdminCasesPageController";

export function AdminCasesExplorerView(props: { controller: AdminCasesPageController }) {
  const { controller } = props;
  const studyTimezone = controller.auth.data!.study_timezone;
  const inspector = (
    <AdminCasesInspector
      casesSessionState={controller.explorer.casesSessionState}
      inspectorBreadcrumbs={controller.selection.inspectorBreadcrumbs}
      onClose={controller.selection.closeSelectedCase}
      onOpenTimeline={controller.timeline.open}
      search={controller.search}
      selectedCase={controller.selection.selectedCase}
      taskCardActionsByRole={controller.corrections.taskCardActionsByRole}
      workspace={controller.workspace}
      workspaceMode={controller.workspaceMode}
    />
  );

  useAdminCasesExplorerFocus({
    focusCaseId: controller.search.focus_case_id,
    items: controller.explorer.data.items,
    rowRefs: controller.selection.rowRefs,
    setHighlightedCaseId: controller.selection.setHighlightedCaseId,
  });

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
          blockButtonTestId="cases-toolbar-block-button"
          modals={controller.modals}
          search={controller.search}
          view={controller.view}
          workspace={controller.workspace}
          workspaceKey={controller.workspaceKey}
          workspaceMode={controller.workspaceMode}
        />
      }
    >
      <AdminCasesWorkspaceFrame
        hasInspector={Boolean(controller.search.focus_case_id)}
        inspector={inspector}
      >
        <div className="page-card page-card-fill compact-panel field-stack assignment-detail-card admin-case-table-card">
          <AdminCasesExplorerTable
            search={controller.search}
            mode={controller.workspaceMode}
            explorer={controller.explorer.data}
            casesSessionState={controller.explorer.casesSessionState}
            highlightedCaseId={controller.selection.highlightedCaseId}
            selectedCaseId={controller.search.focus_case_id}
            rowRefs={controller.selection.rowRefs}
            renderToolbar={
              <AdminCasesWorkspaceToolbar
                toolbarRef={controller.toolbar.ref}
                view="cases"
                selectedBlockLabel={controller.explorer.selectedBlockLabel}
                selectedBlockRange={controller.explorer.selectedBlockRange}
                selectedBlockStatusLabel={controller.explorer.selectedBlockPhaseLabel}
                blockHelp={BLOCK_MEMBERSHIP_HELP}
                blockHelpLabel="Case table block help"
                blockButtonAriaLabel="Select Block"
                blockButtonTestId="cases-toolbar-block-button"
                hideBlockButton
                hideViewSelect
                summaryChips={[
                  {
                    key: "total",
                    label: "Total cases",
                    value: controller.explorer.data.summary.total_cases,
                  },
                  {
                    key: "subset",
                    label: "Subset cases",
                    value: controller.explorer.data.summary.subset_cases,
                  },
                ]}
                activeFilterEntries={controller.explorer.filters.activeFilterEntries}
                onSelectView={(nextView) => void controller.workspace.selectWorkspaceView(nextView)}
                onOpenBlockPicker={controller.modals.openBlockPicker}
                onApplyFilterClear={controller.explorer.filters.applyCaseFilter}
                clearActions={[
                  {
                    key: "clear-block",
                    label: "Clear Filters in Current Scope",
                    disabled: !controller.explorer.filters.canClearFiltersInBlock,
                    onClick: controller.explorer.filters.clearFiltersInBlock,
                  },
                  {
                    key: "clear-all",
                    label: "Clear All Filters",
                    disabled: !controller.explorer.filters.canClearAllFilters,
                    onClick: controller.explorer.filters.clearAllFilters,
                  },
                ]}
                trailingContent={
                  <TablePagination
                    compact
                    currentPage={controller.explorer.data.page}
                    pageSize={controller.explorer.data.page_size}
                    totalItems={controller.explorer.data.total}
                    onPrevious={() =>
                      void controller.workspace.navigateToWorkspace((current) => ({
                        ...current,
                        page: Math.max(1, (current.page ?? 1) - 1),
                      }))
                    }
                    onNext={() =>
                      void controller.workspace.navigateToWorkspace((current) => ({
                        ...current,
                        page: Math.min(
                          Math.max(
                            1,
                            Math.ceil(
                              controller.explorer.data.total / controller.explorer.data.page_size,
                            ),
                          ),
                          (current.page ?? 1) + 1,
                        ),
                      }))
                    }
                  />
                }
              />
            }
            onToggleSort={controller.explorer.filters.toggleSort}
            onApplyFilter={controller.explorer.filters.applyCaseFilter}
            onToggleFocusedCase={controller.explorer.filters.toggleFocusedCase}
          />
        </div>
      </AdminCasesWorkspaceFrame>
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
      <AdminCasesTimelineModal timeline={controller.timeline} />
      {controller.corrections.dialog}
    </PageLayout>
  );
}
