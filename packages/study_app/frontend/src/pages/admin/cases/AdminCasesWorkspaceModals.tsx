import { useQuery } from "@tanstack/react-query";

import { getBlockIntakeHistory, type BlockSummary } from "../../../api/admin";
import { queryKeys } from "../../../api/queryKeys";
import { AdminBlockIntakeHistoryModal } from "../AdminBlockIntakeHistoryModal";
import { TaskWorkspaceDraftIssuesModal } from "../task-workspace/TaskWorkspaceDraftIssuesModal";
import { nextTaskWorkspaceStateForView } from "../task-workspace/derivedData";
import { AdminCasesBlockEditorModal } from "./AdminCasesBlockEditorModal";
import { AdminCasesBlockPickerModal } from "./AdminCasesBlockPickerModal";
import { blockToForm } from "./blockForms";
import type { useAdminCasesExplorer } from "./useAdminCasesExplorer";
import type { useAdminCasesPlannerWorkspace } from "../useAdminCasesPlannerWorkspace";
import {
  previewSurfaceCanMutate,
  previewSurfaceCanRead,
  type useAdminCasesWorkspaceState,
} from "../useAdminCasesWorkspace";
import type { useAdminCasesPageState } from "../useAdminCasesPageState";
import { buildAdminCasesBrowseSearch } from "../workspace";

export function AdminCasesWorkspaceModals(props: {
  blockPickerOpen: boolean;
  blockPickerQuery: string;
  draftIssuesModalOpen: boolean;
  editorOpen: boolean;
  editorTargetLabel: string | null;
  editorValues: ReturnType<typeof blockToForm> | null;
  explorer: ReturnType<typeof useAdminCasesExplorer>["explorer"];
  headerSelectedBlock: BlockSummary | null;
  headerSelectedBlockLabel: string;
  plannerWorkspace: ReturnType<typeof useAdminCasesPlannerWorkspace>;
  requestPlannerReviewFocus: () => void;
  search: ReturnType<typeof useAdminCasesWorkspaceState>["search"];
  studyTimezone: string;
  setActiveDraftIssueScope: ReturnType<typeof useAdminCasesPageState>["setActiveDraftIssueScope"];
  setBlockPickerOpen: ReturnType<typeof useAdminCasesPageState>["setBlockPickerOpen"];
  setBlockPickerQuery: ReturnType<typeof useAdminCasesPageState>["setBlockPickerQuery"];
  setDraftIssuesModalOpen: ReturnType<typeof useAdminCasesPageState>["setDraftIssuesModalOpen"];
  setEditorOpen: ReturnType<typeof useAdminCasesPageState>["setEditorOpen"];
  setEditorTargetLabel: ReturnType<typeof useAdminCasesPageState>["setEditorTargetLabel"];
  setEditorValues: ReturnType<typeof useAdminCasesPageState>["setEditorValues"];
  setSelectedBlockIntakeHistoryTarget: ReturnType<
    typeof useAdminCasesPageState
  >["setSelectedBlockIntakeHistoryTarget"];
  selectedBlockIntakeHistoryTarget: ReturnType<
    typeof useAdminCasesPageState
  >["selectedBlockIntakeHistoryTarget"];
  workspace: ReturnType<typeof useAdminCasesWorkspaceState>;
}) {
  const { recomputePreviewMutation, saveBlockMutation } = props.plannerWorkspace;
  const intakeHistoryQuery = useQuery({
    queryKey: queryKeys.blocks.intakeHistory(props.selectedBlockIntakeHistoryTarget?.id),
    queryFn: async () => {
      if (!props.selectedBlockIntakeHistoryTarget?.id) {
        throw new Error("No block selected.");
      }
      return getBlockIntakeHistory(props.selectedBlockIntakeHistoryTarget.id);
    },
    enabled: Boolean(props.selectedBlockIntakeHistoryTarget?.id),
  });
  const preview = previewSurfaceCanRead(props.workspace.previewSurface)
    ? props.workspace.previewSurface.assignmentPlanState
    : null;
  const previewActionsEnabled = previewSurfaceCanMutate(props.workspace.previewSurface);
  const hasDraftIssueSummary = (preview?.publish_preview?.issues.length ?? 0) > 0;

  const openEditor = (block: BlockSummary | null = props.headerSelectedBlock) => {
    if (!block) {
      return;
    }
    props.setEditorValues(blockToForm(block));
    props.setEditorTargetLabel(block.display_label);
    props.setEditorOpen(true);
  };

  return (
    <>
      <AdminCasesBlockPickerModal
        isOpen={props.blockPickerOpen}
        blocks={props.workspace.blocks}
        search={props.search}
        onClose={() => props.setBlockPickerOpen(false)}
        onNavigateAllBlocks={() => {
          void props.workspace.navigateToWorkspace(
            (current) => buildAdminCasesBrowseSearch({
              ...current,
              blockScope: { kind: "all" },
              focus_case_id: undefined,
              focus_role: undefined,
              focus_task_id: undefined,
              focus_rater_user_id: undefined,
              page: 1,
            }),
            true,
          );
          props.setBlockPickerOpen(false);
        }}
        onNavigatePhase={(phase) => {
          void props.workspace.navigateToWorkspace(
            (current) => buildAdminCasesBrowseSearch({
              ...current,
              view: "cases",
              blockScope: { kind: "phase", phase },
              focus_case_id: undefined,
              focus_role: undefined,
              focus_task_id: undefined,
              focus_rater_user_id: undefined,
              page: 1,
            }),
            true,
          );
          props.setBlockPickerOpen(false);
        }}
        onSelectBlock={(blockId) => {
          void props.workspace.selectBlock(blockId);
          props.setBlockPickerOpen(false);
        }}
        onViewIntakeHistory={(block) => {
          props.setSelectedBlockIntakeHistoryTarget(block);
          props.setBlockPickerOpen(false);
        }}
        onModifyBlock={(block) => {
          openEditor(block);
          props.setBlockPickerOpen(false);
        }}
      />
      {props.editorValues ? (
        <AdminCasesBlockEditorModal
          isOpen={props.editorOpen}
          values={props.editorValues}
          targetLabel={props.editorTargetLabel ?? props.headerSelectedBlockLabel}
          saveMutation={saveBlockMutation}
          studyTimezone={props.studyTimezone}
          onClose={() => props.setEditorOpen(false)}
          onValuesChange={props.setEditorValues}
          onSaveSuccess={(saved) => {
            void props.workspace.selectBlock(saved.id, saved);
            props.setEditorOpen(false);
          }}
        />
      ) : null}
      <AdminBlockIntakeHistoryModal
        blockLabel={props.selectedBlockIntakeHistoryTarget?.display_label ?? null}
        errorMessage={
          intakeHistoryQuery.isError
            ? intakeHistoryQuery.error instanceof Error
              ? intakeHistoryQuery.error.message
              : "Unable to load intake history for this block."
            : null
        }
        isLoading={intakeHistoryQuery.isLoading || intakeHistoryQuery.isFetching}
        isOpen={props.selectedBlockIntakeHistoryTarget !== null}
        items={intakeHistoryQuery.isFetching ? [] : intakeHistoryQuery.data?.items ?? []}
        onClose={() => props.setSelectedBlockIntakeHistoryTarget(null)}
      />
      {props.workspace.workspace === "planner" &&
      props.draftIssuesModalOpen &&
      preview &&
      previewActionsEnabled &&
      hasDraftIssueSummary ? (
        <TaskWorkspaceDraftIssuesModal
          onClose={() => props.setDraftIssuesModalOpen(false)}
          onOpenPublishReview={() => {
            props.setDraftIssuesModalOpen(false);
            props.requestPlannerReviewFocus();
          }}
          onRecomputeAssignments={() => {
            if (!props.search.block_id) {
              return;
            }
            props.setDraftIssuesModalOpen(false);
            void recomputePreviewMutation.mutateAsync(props.search.block_id);
          }}
          onShowAffectedTasks={(issue) => {
            props.setDraftIssuesModalOpen(false);
            props.setActiveDraftIssueScope({
              code: issue.code,
              title: issue.title,
              rowScoped: issue.row_scoped,
              affectedRows: issue.affected_rows,
            });
            void props.workspace.navigateToWorkspace(
              (current) => nextTaskWorkspaceStateForView(current, "task"),
              true,
            );
          }}
          preview={preview}
          selectedBlockLabel={props.headerSelectedBlockLabel}
        />
      ) : null}
    </>
  );
}
