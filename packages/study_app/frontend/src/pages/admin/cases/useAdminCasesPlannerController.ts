import { useEffect, useLayoutEffect, type SetStateAction } from "react";

import { useAdminCasesPlannerWorkspace } from "../useAdminCasesPlannerWorkspace";
import { previewSurfaceCanMutate } from "../useAdminCasesWorkspace";
import { guardedBooleanSetter, type AdminCasesShellController } from "./useAdminCasesShellController";

export function useAdminCasesPlannerController(args: {
  shell: Pick<
    AdminCasesShellController,
    "pageState" | "search" | "workspace"
  >;
}) {
  const { pageState, search, workspace } = args.shell;
  const plannerWorkspace = useAdminCasesPlannerWorkspace({
    onPublishSuccess: () => pageState.setPlannerReviewTrayOpen(false),
    workspace,
  });
  const previewActionsEnabled = previewSurfaceCanMutate(workspace.previewSurface);
  const selectedBlock = workspace.selectedBlockFromList;
  const headerSelectedBlockLabel = selectedBlock?.display_label ?? "All blocks";
  const setDraftIssuesModalOpen = guardedBooleanSetter(
    pageState.setDraftIssuesModalOpen,
    previewActionsEnabled,
    pageState.draftIssuesModalOpen,
  );
  const setPlannerReviewTrayOpen = guardedBooleanSetter(
    pageState.setPlannerReviewTrayOpen,
    previewActionsEnabled,
    pageState.plannerReviewTrayOpen,
  );

  useEffect(() => {
    if (workspace.mode !== "preview" || previewActionsEnabled) {
      return;
    }
    pageState.setDraftIssuesModalOpen(false);
    pageState.setPlannerReviewTrayOpen(false);
  }, [pageState.setDraftIssuesModalOpen, previewActionsEnabled, workspace.mode]);

  useLayoutEffect(() => {
    pageState.setPlannerReviewTrayOpen(false);
  }, [
    pageState.setPlannerReviewTrayOpen,
    search.block_id,
    search.accepted_version_id,
    search.plan_selection,
    workspace.mode,
  ]);

  useEffect(() => {
    if (!plannerWorkspace.publishedPreviewSyncError || !previewActionsEnabled) {
      return;
    }
    setPlannerReviewTrayOpen(true);
  }, [
    plannerWorkspace.publishedPreviewSyncError,
    previewActionsEnabled,
    setPlannerReviewTrayOpen,
  ]);

  const requestPlannerReviewFocus = () => {
    pageState.setPlannerReviewTrayOpen(true);
    pageState.bumpPlannerReviewFocusRequest();
  };

  return {
    activeDraftIssueScope: pageState.activeDraftIssueScope,
    clearDraftIssueFocus: () => pageState.setActiveDraftIssueScope(null),
    draftIssuesModalOpen: pageState.draftIssuesModalOpen,
    headerSelectedBlock: selectedBlock,
    headerSelectedBlockLabel,
    openDraftIssues: () => setDraftIssuesModalOpen(true),
    plannerReviewTrayOpen: pageState.plannerReviewTrayOpen,
    plannerReviewFocusRequestKey: pageState.plannerReviewFocusRequestKey,
    plannerWorkspace,
    requestPlannerReviewFocus,
    search,
    setActiveDraftIssueScope: pageState.setActiveDraftIssueScope,
    setDraftIssuesModalOpen: (value: SetStateAction<boolean>) => setDraftIssuesModalOpen(value),
    setPlannerReviewTrayOpen: (value: SetStateAction<boolean>) => setPlannerReviewTrayOpen(value),
    workspace,
  };
}

export type AdminCasesPlannerController = ReturnType<typeof useAdminCasesPlannerController>;
