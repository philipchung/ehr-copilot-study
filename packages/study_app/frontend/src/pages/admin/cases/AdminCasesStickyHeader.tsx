import { AdminWorkspaceDraftActionStrip } from "../components/AdminWorkspaceDraftActionStrip";
import { AdminWorkspaceHeader } from "../components/AdminWorkspaceHeader";
import type { AdminCasesPageController } from "./useAdminCasesPageController";
import {
  previewSurfaceCanMutate,
  previewSurfaceCanRead,
  previewSurfaceCanRecover,
} from "../useAdminCasesWorkspace";

export function AdminCasesStickyHeader(
  props: Pick<
    AdminCasesPageController,
    "modals" | "search" | "view" | "workspace" | "workspaceKey" | "workspaceMode"
  > & {
    blockButtonTestId: string;
  },
  ) {
  const { modals, search, view, workspace, workspaceKey, workspaceMode } = props;
  const { plannerWorkspace } = modals;
  const preview = previewSurfaceCanRead(workspace.previewSurface)
    ? workspace.previewSurface.assignmentPlanState
    : null;
  const previewSurfaceIsStale = workspace.previewSurface.state === "stale";
  const previewActionsEnabled = previewSurfaceCanMutate(workspace.previewSurface);
  const previewRecoveryActionsEnabled = previewSurfaceCanRecover(workspace.previewSurface);
  const previewBlockId = workspace.resolvedBlockId ?? search.block_id;
  const runPreviewSurfaceAction = async (action: typeof workspace.previewSurface.actions[number]) => {
    if (action.kind === "recompute_working_draft") {
      if (previewBlockId) {
        await plannerWorkspace.recomputePreviewMutation.mutateAsync(previewBlockId);
      }
      return;
    }
    if ("run" in action) {
      await action.run();
    }
  };

  return (
    <>
      <AdminWorkspaceHeader
        blockButtonTestId={props.blockButtonTestId}
        onOpenBlockPicker={modals.openBlockPicker}
        onOpenSelectedBlockHistory={modals.openSelectedBlockHistory}
        search={search}
        selectedBlock={modals.headerSelectedBlock}
        selectedBlockLabel={modals.headerSelectedBlockLabel}
        selectWorkspace={workspace.selectWorkspace}
        selectWorkspaceView={workspace.selectWorkspaceView}
        view={view}
        workspace={workspaceKey}
      />
      {workspaceKey === "planner" && previewSurfaceIsStale ? (
        <div className="page-card page-card-fill compact-panel field-stack" role="alert">
          <strong>{workspace.previewSurface.title}</strong>
          <div className="field-error">{workspace.previewSurface.message}</div>
          {workspace.previewSurface.actions.length ? (
            <div className="button-row">
              {workspace.previewSurface.actions.map((action) => (
                <button
                  key={action.kind}
                  type="button"
                  className="ghost-button"
                  disabled={
                    action.kind === "recompute_working_draft" &&
                    plannerWorkspace.recomputePreviewMutation.isPending
                  }
                  onClick={() => {
                    void runPreviewSurfaceAction(action);
                  }}
                >
                  {action.label}
                </button>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
      {workspaceKey === "planner" &&
      preview &&
      previewRecoveryActionsEnabled &&
      previewBlockId &&
      Boolean(modals.headerSelectedBlock?.draft_view_available) ? (
        <div className="page-card page-card-fill compact-panel field-stack admin-workspace-draft-card">
          <AdminWorkspaceDraftActionStrip
            onOpenDraftIssues={modals.openDraftIssues}
            onRecomputePreview={async () => {
              if (!previewBlockId) {
                return;
              }
              if (previewSurfaceIsStale) {
                await plannerWorkspace.recomputePreviewMutation.mutateAsync(previewBlockId);
                return;
              }
              await plannerWorkspace.recomputeAndSavePreviewMutation.mutateAsync(previewBlockId);
            }}
            onSelectAssignmentPlan={(selection) => {
              void workspace.navigateToWorkspace(
                (current) => ({
                  ...current,
                  accepted_version_id:
                    selection.planSelection === "accepted_version"
                      ? selection.acceptedVersionId
                      : undefined,
                  plan_selection: selection.planSelection,
                  page: 1,
                }),
                true,
              );
            }}
            preview={preview}
            publishPending={plannerWorkspace.publishPreviewMutation.isPending}
            recomputePending={
              plannerWorkspace.recomputeAndSavePreviewMutation.isPending ||
              plannerWorkspace.recomputePreviewMutation.isPending
            }
            previewActionsEnabled={previewActionsEnabled}
            search={search}
            onOpenPlannerReview={modals.requestPlannerReviewFocus}
          />
        </div>
      ) : null}
    </>
  );
}
