import { useMemo } from "react";

import { useQuery } from "@tanstack/react-query";

import { getRuntimeSettings } from "../../../api/admin";
import { queryKeys } from "../../../api/queryKeys";
import { buildRaterCorrectionTaskCardActions } from "../raterCorrectionActions";
import { useRaterCorrectionController } from "../useRaterCorrectionController";
import { useAdminCasesBrowseController } from "./useAdminCasesBrowseController";
import { useAdminCasesPlannerController } from "./useAdminCasesPlannerController";
import { useAdminCasesShellController } from "./useAdminCasesShellController";

export function useAdminCasesPageController() {
  const shell = useAdminCasesShellController();
  const browse = useAdminCasesBrowseController({
    shell: {
      pageState: shell.pageState,
      search: shell.search,
      view: shell.view,
      workspace: shell.workspace,
    },
  });
  const planner = useAdminCasesPlannerController({
    shell: {
      pageState: shell.pageState,
      search: shell.search,
      workspace: shell.workspace,
    },
  });
  const runtimeSettingsQuery = useQuery({
    queryKey: queryKeys.admin.runtimeSettings(),
    queryFn: getRuntimeSettings,
    enabled:
      shell.auth.isAuthenticated &&
      shell.auth.hasRequiredRole &&
      shell.workspaceMode === "live",
  });
  const raterCorrectionController = useRaterCorrectionController();
  const raterCorrectionUiEnabled =
    shell.workspaceMode === "live" &&
    Boolean(runtimeSettingsQuery.data?.settings.rater_correction_ui_enabled);
  const raterCorrectionOpenEnabled =
    raterCorrectionUiEnabled &&
    Boolean(runtimeSettingsQuery.data?.settings.rater_correction_open_enabled);
  const raterCorrectionTaskCardActionsByRole = useMemo(
    () =>
      buildRaterCorrectionTaskCardActions({
        mode: shell.workspaceMode,
        onOpenRaterCorrection: raterCorrectionController.open,
        openEnabled: raterCorrectionOpenEnabled,
        selectedCase: browse.selectedCase,
        uiEnabled: raterCorrectionUiEnabled,
      }),
    [
      browse.selectedCase,
      raterCorrectionController.open,
      raterCorrectionOpenEnabled,
      raterCorrectionUiEnabled,
      shell.workspaceMode,
    ],
  );

  return {
    auth: shell.auth,
    page: shell.page,
    search: shell.search,
    toolbar: shell.toolbar,
    view: shell.view,
    workspace: shell.workspace,
    workspaceKey: shell.workspaceKey,
    workspaceMode: shell.workspaceMode,
    draftPreview: {
      activeDraftIssueScope: planner.activeDraftIssueScope,
      clearDraftIssueFocus: planner.clearDraftIssueFocus,
    },
    explorer: {
      casesQuery: browse.casesQuery,
      casesSessionState: browse.casesSessionState,
      data: browse.explorer,
      filters: browse.filters,
      selectedBlockLabel: browse.selectedBlockLabel,
      selectedBlockPhaseLabel: browse.selectedBlockPhaseLabel,
      selectedBlockRange: browse.selectedBlockRange,
    },
    corrections: {
      dialog: raterCorrectionController.dialog,
      openEnabled: raterCorrectionOpenEnabled,
      runtimeSettingsQuery,
      taskCardActionsByRole: raterCorrectionTaskCardActionsByRole,
      uiEnabled: raterCorrectionUiEnabled,
    },
    modals: {
      blockPickerOpen: shell.pageState.blockPickerOpen,
      blockPickerQuery: shell.pageState.blockPickerQuery,
      draftIssuesModalOpen: planner.draftIssuesModalOpen,
      editorOpen: shell.pageState.editorOpen,
      editorTargetLabel: shell.pageState.editorTargetLabel,
      editorValues: shell.pageState.editorValues,
      headerSelectedBlock: planner.headerSelectedBlock,
      headerSelectedBlockLabel: planner.headerSelectedBlockLabel,
      openSelectedBlockHistory: () =>
        shell.pageState.setSelectedBlockIntakeHistoryTarget(planner.headerSelectedBlock),
      openBlockPicker: () => shell.pageState.setBlockPickerOpen(true),
      openDraftIssues: planner.openDraftIssues,
      plannerWorkspace: planner.plannerWorkspace,
      plannerReviewFocusRequestKey: planner.plannerReviewFocusRequestKey,
      plannerReviewTrayOpen: planner.plannerReviewTrayOpen,
      requestPlannerReviewFocus: planner.requestPlannerReviewFocus,
      setActiveDraftIssueScope: planner.setActiveDraftIssueScope,
      setBlockPickerOpen: shell.pageState.setBlockPickerOpen,
      setBlockPickerQuery: shell.pageState.setBlockPickerQuery,
      setDraftIssuesModalOpen: planner.setDraftIssuesModalOpen,
      setPlannerReviewTrayOpen: planner.setPlannerReviewTrayOpen,
      setEditorOpen: shell.pageState.setEditorOpen,
      setEditorTargetLabel: shell.pageState.setEditorTargetLabel,
      setEditorValues: shell.pageState.setEditorValues,
      selectedBlockIntakeHistoryTarget: shell.pageState.selectedBlockIntakeHistoryTarget,
      setSelectedBlockIntakeHistoryTarget: shell.pageState.setSelectedBlockIntakeHistoryTarget,
    },
    selection: {
      closeSelectedCase: () =>
        void shell.workspace.navigateToWorkspace((current) => ({
          ...current,
          focus_case_id: undefined,
          focus_role: undefined,
          focus_task_id: undefined,
        })),
      highlightedCaseId: shell.pageState.highlightedCaseId,
      inspectorBreadcrumbs: browse.inspectorBreadcrumbs,
      rowRefs: shell.pageState.rowRefs,
      selectedCase: browse.selectedCase,
      setHighlightedCaseId: shell.pageState.setHighlightedCaseId,
    },
    timeline: {
      close: () => shell.pageState.setTimelineTarget(null),
      open: (target: { caseDisplayName: string; caseId: string }) =>
        shell.pageState.setTimelineTarget(target),
      query: browse.timelineQuery,
      target: shell.pageState.timelineTarget,
    },
    planner,
  };
}

export type AdminCasesPageController = ReturnType<typeof useAdminCasesPageController>;
