import { useEffect, useMemo, type SetStateAction } from "react";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type {
  AdminAssignmentPlan,
  AdminWorkspaceContextParams,
  AdminWorkspaceTaskListResponse,
} from "../../../api/admin";
import {
  getRuntimeSettings,
  recomputeAdminAssignmentPlanWorkingDraft,
} from "../../../api/admin";
import { queryKeys } from "../../../api/queryKeys";
import { applyAdminWorkspaceRefreshHint } from "../../../api/queryInvalidation";
import {
  normalizeAdminCasesSearchState,
  resolveAdminAssignmentPlanSelection,
  sanitizeAdminCasesSearch,
} from "../workspace";
import { ErrorState, LoadingState } from "../../../components/common/PageScaffold";
import { formatActionErrorToast, useToast } from "../../../components/common/ToastProvider";
import { AdminCasesWorkspaceFrame } from "../components/AdminCasesWorkspaceFrame";
import {
  previewSurfaceCanMutate,
  previewSurfaceCanRead,
  type AdminCasesWorkspaceState,
} from "../useAdminCasesWorkspace";
import { LivePane } from "./LivePane";
import { PlannerReviewPanel } from "./PlannerReviewPanel";
import { PreviewPane } from "./PreviewPane";
import { TaskWorkspaceInspector } from "./TaskWorkspaceInspector";
import { TaskWorkspaceToolbarCard } from "./TaskWorkspaceToolbarCard";
import {
  buildTaskWorkspaceCapabilities,
  canConfirmTaskWorkspaceReleaseDialog,
  liveTaskReleaseAffordanceClassification,
  releaseAffordanceFromLifecycleAction,
  type TaskWorkspaceReleaseAffordanceUnavailableReason,
} from "./taskWorkspaceCapabilities";
import {
  applyPlannerInputMutationCompletion,
  useAdminTaskWorkspaceMutations,
  type PlannerInputMutationCompletion,
} from "./useAdminTaskWorkspaceMutations";
import { useAdminTaskWorkspaceNavigation } from "./useAdminTaskWorkspaceNavigation";
import { useAdminTaskWorkspaceQueries } from "./useAdminTaskWorkspaceQueries";
import { useAdminTaskWorkspaceViewModel } from "./useAdminTaskWorkspaceViewModel";
import { useTaskWorkspaceParticipantState } from "./useTaskWorkspaceParticipantState";
import { useTaskWorkspaceReleaseState } from "./useTaskWorkspaceReleaseState";
import { useTaskWorkspaceUiState } from "./useTaskWorkspaceUiState";
import { WorkspaceDialogs } from "./WorkspaceDialogs";
import { useRaterCorrectionController } from "../useRaterCorrectionController";
import { useAnesAStepReopenController } from "../useAnesAStepReopenController";
import { isMutableEvaluatorRole } from "./taskWorkspaceTypes";
import {
  buildLiveBrowseLifecycleReleaseAuthority,
  buildLiveBrowseLifecycleReleaseAuthorityKey,
  buildPlannerPreviewLiveLifecycleReleaseAuthorityKey,
} from "./taskWorkspaceReleaseAuthority";
import {
  liveTaskId,
  liveTaskInAdminQueue,
  liveTaskRowId,
  nextTaskWorkspaceStateForMode,
  previewFocusTaskId,
} from "./derivedData";
import type { useAdminCasesPlannerWorkspace } from "../useAdminCasesPlannerWorkspace";

function requirePreviewSnapshot(
  previewSurface: AdminCasesWorkspaceState["previewSurface"],
): AdminAssignmentPlan {
  if (!previewSurfaceCanRead(previewSurface)) {
    throw new Error("Preview surface must be renderable before rendering the task workspace.");
  }
  return previewSurface.assignmentPlanState;
}

export function AdminTaskWorkspaceCoordinator(props: {
  activeDraftIssueScope: import("./taskWorkspaceTypes").DraftIssueFocusState | null;
  clearDraftIssueFocus: () => void;
  onOpenDraftIssues: () => void;
  plannerReviewFocusRequestKey: number;
  plannerReviewTrayOpen: boolean;
  plannerWorkspace: ReturnType<typeof useAdminCasesPlannerWorkspace>;
  setPlannerReviewTrayOpen: (value: SetStateAction<boolean>) => void;
  workspace: AdminCasesWorkspaceState;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const { workspace } = props;
  const { search, view, mode, selectedBlockFromList, selectedCaseQuery } = workspace;

  const participantState = useTaskWorkspaceParticipantState();
  const {
    assignmentControlsTarget,
    concernResolutionReason,
    concernResolutionTarget,
    participantRemovalReason,
    participantRemovalTarget,
    participantSearch,
    setAssignmentControlsTarget,
    selectedParticipantUserId,
    setConcernResolutionReason,
    setConcernResolutionTarget,
    setParticipantRemovalReason,
    setParticipantRemovalTarget,
    setSelectedParticipantUserId,
  } = participantState;
  const { liveQuery, liveSurface } = useAdminTaskWorkspaceQueries({
    mode,
    resolvedBlockId: workspace.resolvedBlockId,
    search,
  });
  const runtimeSettingsQuery = useQuery({
    queryKey: queryKeys.admin.runtimeSettings(),
    queryFn: getRuntimeSettings,
    enabled: mode === "live",
  });

  const navigateToWorkspace = (
    next: Parameters<AdminCasesWorkspaceState["navigateToWorkspace"]>[0],
    replace = false,
  ) => workspace.navigateToWorkspace(next, replace);

  const preview = mode === "preview" ? requirePreviewSnapshot(workspace.previewSurface) : null;
  const live: AdminWorkspaceTaskListResponse = liveSurface.data ?? {
    summary: {
      open_count: 0,
      locked_count: 0,
      needs_reassignment_count: 0,
      overdue_count: 0,
    },
    items: [],
    total: 0,
    page: search.page ?? 1,
    page_size: 1,
    aggregates: {
      matrix_cells: [],
      rater_summaries: [],
      task_summaries: [],
    },
    filter_options: {
      blocks: [],
      assignment_attention_states: [],
      raters: [],
      roles: [],
      statuses: [],
      task_stages: [],
    },
  };
  const selectedBlock =
    selectedBlockFromList ?? (mode === "preview" ? preview?.block ?? null : null);
  const assignmentControlsSurfaceKey = [
    mode,
    workspace.workspace,
    workspace.resolvedBlockId ?? search.block_id ?? "",
    workspace.resolvedAcceptedVersionId ?? search.accepted_version_id ?? "",
  ].join(":");

  const viewModel = useAdminTaskWorkspaceViewModel({
    activeDraftIssueScope: props.activeDraftIssueScope,
    live,
    mode,
    participantSearch,
    participants: workspace.selectedCaseDetail?.participants,
    preview,
    raters: workspace.selectedCaseDetail?.available_participant_raters,
    search,
    selectableBlocks: workspace.selectableBlocks,
    selectedBlock,
    selectedTaskDetail: workspace.selectedTaskDetail,
    view,
  });
  const currentPageRowIds = useMemo(
    () => viewModel.visibleLiveRows.map((item) => liveTaskRowId(item)).filter(Boolean),
    [viewModel.visibleLiveRows],
  );
  const uiState = useTaskWorkspaceUiState({
    currentPageRowIds,
  });
  const previewActionsEnabled =
    mode !== "preview" || previewSurfaceCanMutate(workspace.previewSurface);
  const previewPlanSelection = resolveAdminAssignmentPlanSelection({
    accepted_version_id: workspace.resolvedAcceptedVersionId ?? search.accepted_version_id,
    mode,
    plan_selection: search.plan_selection,
  });
  const capabilities = buildTaskWorkspaceCapabilities({
    mode,
    previewActionsEnabled,
    previewPlanIsMutable:
      mode !== "preview" || previewPlanSelection === "working_draft",
    selectedCase: workspace.selectedCaseDetail?.case ?? null,
    selectedInspectorRole: viewModel.selectedInspectorRole,
    selectedLiveTask: viewModel.selectedLiveTask,
    selectedPreviewRow: viewModel.selectedPreviewRow,
    selectedTaskDetail: workspace.selectedTaskDetail,
    workspaceKey: workspace.workspace,
  });
  const selectedCaseIsBlockingLoad =
    workspace.selectedCaseQuery.isFetching &&
    !workspace.selectedCaseDetail &&
    !workspace.selectedCaseDetailErrorMessage;
  const selectedTaskDetailIsBlockingLoad =
    workspace.selectedTaskDetailQuery.isFetching &&
    !workspace.selectedTaskDetail &&
    !workspace.selectedTaskDetailErrorMessage;
  const liveReleaseAuthority = useMemo(() => {
    return buildLiveBrowseLifecycleReleaseAuthority({
      focusTaskId: search.focus_task_id,
      mode,
      selectedCaseDetail: workspace.selectedCaseDetail,
      selectedCaseDetailErrorMessage: workspace.selectedCaseDetailErrorMessage,
      selectedCaseDetailIsLoading: selectedCaseIsBlockingLoad,
      selectedInspectorRole: viewModel.selectedInspectorRole,
      selectedTaskDetail: workspace.selectedTaskDetail,
      selectedTaskDetailErrorMessage: workspace.selectedTaskDetailErrorMessage,
      selectedTaskDetailIsLoading: selectedTaskDetailIsBlockingLoad,
      workspaceKey: workspace.workspace,
    });
  }, [
    mode,
    search.focus_task_id,
    selectedCaseIsBlockingLoad,
    selectedTaskDetailIsBlockingLoad,
    viewModel.selectedInspectorRole,
    workspace.selectedCaseDetail,
    workspace.selectedCaseDetailErrorMessage,
    workspace.selectedTaskDetail,
    workspace.selectedTaskDetailErrorMessage,
    workspace.workspace,
  ]);
  const liveReleaseAuthorityKey = useMemo(
    () =>
      buildLiveBrowseLifecycleReleaseAuthorityKey({
        authority: liveReleaseAuthority,
        focusTaskId: search.focus_task_id,
        mode,
        selectedCaseDetail: workspace.selectedCaseDetail,
        selectedCaseDetailErrorMessage: workspace.selectedCaseDetailErrorMessage,
        selectedCaseDetailIsLoading: selectedCaseIsBlockingLoad,
        selectedInspectorRole: viewModel.selectedInspectorRole,
        selectedTaskDetail: workspace.selectedTaskDetail,
        selectedTaskDetailErrorMessage: workspace.selectedTaskDetailErrorMessage,
        selectedTaskDetailIsLoading: selectedTaskDetailIsBlockingLoad,
        workspaceKey: workspace.workspace,
      }),
    [
      liveReleaseAuthority,
      mode,
      search.focus_task_id,
      selectedCaseIsBlockingLoad,
      selectedTaskDetailIsBlockingLoad,
      viewModel.selectedInspectorRole,
      workspace.selectedCaseDetail,
      workspace.selectedCaseDetailErrorMessage,
      workspace.selectedTaskDetail,
      workspace.selectedTaskDetailErrorMessage,
      workspace.workspace,
    ],
  );
  const raterCorrectionUiEnabled =
    mode === "live" &&
    Boolean(runtimeSettingsQuery.data?.settings.rater_correction_ui_enabled);
  const raterCorrectionOpenEnabled =
    raterCorrectionUiEnabled &&
    Boolean(runtimeSettingsQuery.data?.settings.rater_correction_open_enabled);
  const raterCorrectionController = useRaterCorrectionController();
  const anesAStepReopenController = useAnesAStepReopenController();
  const plannerPreviewReleaseAuthorityKey = useMemo(
    () =>
      buildPlannerPreviewLiveLifecycleReleaseAuthorityKey({
        mode,
        selectedCaseDetail: workspace.selectedCaseDetail,
        selectedCaseDetailErrorMessage: workspace.selectedCaseDetailErrorMessage,
        selectedCaseDetailIsLoading: selectedCaseIsBlockingLoad,
        selectedTaskDetail: workspace.selectedTaskDetail,
        selectedTaskDetailErrorMessage: workspace.selectedTaskDetailErrorMessage,
        selectedTaskDetailIsLoading: selectedTaskDetailIsBlockingLoad,
        workspaceKey: workspace.workspace,
      }),
    [
      mode,
      selectedCaseIsBlockingLoad,
      selectedTaskDetailIsBlockingLoad,
      workspace.selectedCaseDetail,
      workspace.selectedCaseDetailErrorMessage,
      workspace.selectedTaskDetail,
      workspace.selectedTaskDetailErrorMessage,
      workspace.workspace,
    ],
  );
  const releaseAuthorityKey =
    workspace.workspace === "planner" && mode === "preview"
      ? plannerPreviewReleaseAuthorityKey
      : liveReleaseAuthorityKey;
  const restrictionMutationContext: AdminWorkspaceContextParams | undefined =
    mode === "preview" &&
    capabilities.canEditPlannerRestrictions &&
    workspace.resolvedBlockId
      ? {
          mode: "preview",
          block_id: workspace.resolvedBlockId,
          working_draft: true,
          working_draft_id: preview?.working_draft?.id,
          working_draft_token: preview?.working_draft?.review_token,
        }
      : undefined;
  const {
    addParticipantMutation,
    exposureOverrideMutation,
    removeParticipantMutation,
    resolveConcernMutation,
  } = useAdminTaskWorkspaceMutations({
    isPreviewActionable: capabilities.canRecomputePlannerDraft,
    mode,
    queryClient,
    resolvedAcceptedVersionId: workspace.resolvedAcceptedVersionId,
    resolvedBlockId: workspace.resolvedBlockId,
    search,
    workingDraftId: preview?.working_draft?.id,
    workingDraftToken: preview?.working_draft?.review_token,
    setConcernResolutionReason,
    setConcernResolutionTarget,
    setParticipantRemovalReason,
    setParticipantRemovalTarget,
    setSelectedParticipantUserId,
  });

  useEffect(() => {
    if (mode !== "preview" || capabilities.canRecomputePlannerDraft) {
      return;
    }
    setParticipantRemovalTarget(null);
    setConcernResolutionTarget(null);
  }, [
    capabilities.canRecomputePlannerDraft,
    mode,
    setConcernResolutionTarget,
    setParticipantRemovalTarget,
  ]);

  useEffect(() => {
    if (!assignmentControlsTarget) {
      return;
    }
    const targetStillFocused = search.focus_case_id === assignmentControlsTarget.caseId;
    const targetStillOnSurface =
      !assignmentControlsTarget.surfaceKey ||
      assignmentControlsTarget.surfaceKey === assignmentControlsSurfaceKey;
    if (targetStillFocused && targetStillOnSurface) {
      return;
    }
    setAssignmentControlsTarget(null);
    setParticipantRemovalTarget(null);
    setConcernResolutionTarget(null);
    setSelectedParticipantUserId("");
  }, [
    assignmentControlsTarget,
    assignmentControlsSurfaceKey,
    search.focus_case_id,
    setAssignmentControlsTarget,
    setConcernResolutionTarget,
    setParticipantRemovalTarget,
    setSelectedParticipantUserId,
  ]);

  const navigation = useAdminTaskWorkspaceNavigation({
    filteredPreviewRows: viewModel.filteredPreviewRows,
    filteredLiveRows: viewModel.filteredLiveRows,
    liveCurrentPage: viewModel.liveCurrentPage,
    mode,
    navigateToWorkspace,
    search,
    selectionReady: mode === "preview" ? true : liveSurface.state !== "loading",
    selectedLiveTask: viewModel.selectedLiveTask,
    selectedPreviewRow: viewModel.selectedPreviewRow,
    selectedTaskDetail: workspace.selectedTaskDetail,
    visibleLiveRows: viewModel.visibleLiveRows,
  });

  const selectedLiveTasks = viewModel.visibleLiveRows.filter((item) =>
    uiState.selectedRowIds.has(liveTaskRowId(item)),
  );
  const selectedBulkReleaseClassifications = selectedLiveTasks.map((item) =>
    liveTaskReleaseAffordanceClassification(item),
  );
  const selectedBulkReleaseAffordances = selectedBulkReleaseClassifications.flatMap(
    (classification) =>
      classification.status === "available" ? [classification.affordance] : [],
  );
  const selectedBulkReleaseTargets = selectedBulkReleaseAffordances.map(
    (affordance) => affordance.target,
  );
  const selectedBulkReleaseTaskIdList = selectedBulkReleaseTargets.map(
    (target) => target.taskId,
  );
  const selectedBulkReleaseApiTargets = selectedBulkReleaseAffordances.map(
    (affordance) => affordance.commandTarget,
  );
  const selectedBulkReleaseAuthorityKeyList = selectedBulkReleaseTargets.map((target) =>
    JSON.stringify({
      assigneeUserId: target.assigneeUserId,
      assignmentDecisionId: target.assignmentDecisionId,
      authorityKey: target.authorityKey,
      role: target.role,
      taskId: target.taskId,
      taskUuid: target.taskUuid,
      taskWorkArtifactId: target.taskWorkArtifactId,
    }),
  );
  const selectedBulkReleaseTaskIdSet = new Set(selectedBulkReleaseTaskIdList);
  const selectedVisibleRowIdList = selectedLiveTasks
    .map((item) => liveTaskRowId(item))
    .filter((rowId) => rowId.length > 0);
  const selectedTasksIncludeHiddenRows =
    uiState.selectedRowIds.size !== selectedVisibleRowIdList.length;
  const selectedBulkReleaseUnavailableReasonSet =
    new Set<TaskWorkspaceReleaseAffordanceUnavailableReason>(
      selectedBulkReleaseClassifications.flatMap((classification) =>
        classification.status === "unavailable" ? [classification.reasonCode] : [],
      ),
    );
  const selectedTasksIncludeNonMutableRole =
    selectedLiveTasks.some((item) => !isMutableEvaluatorRole(item.role)) ||
    selectedBulkReleaseUnavailableReasonSet.has("invalid_role");
  const lifecycleAuthorityUnavailableReasons = [
    "missing_lifecycle_action",
    "missing_task_id",
    "missing_task_uuid",
    "missing_assignment_decision_id",
    "missing_task_work_artifact_id",
    "missing_assignee_user_id",
    "missing_authority_key",
    "role_mismatch",
  ] satisfies TaskWorkspaceReleaseAffordanceUnavailableReason[];
  const selectedTasksIncludeMissingLifecycleAuthority =
    lifecycleAuthorityUnavailableReasons.some((reason) =>
      selectedBulkReleaseUnavailableReasonSet.has(reason),
    );
  const selectedTasksIncludeDisabledReleaseAction = [
    "not_enabled",
    "missing_restriction_effects",
  ].some((reason) =>
    selectedBulkReleaseUnavailableReasonSet.has(
      reason as TaskWorkspaceReleaseAffordanceUnavailableReason,
    ),
  );
  const selectedTasksIncludeDuplicateReleaseTarget =
    selectedBulkReleaseTaskIdSet.size !== selectedBulkReleaseTaskIdList.length;
  const liveSurfaceIsStale = mode === "live" && liveSurface.state === "stale";
  const liveReleaseAuthorityCanConfirm =
    mode === "live" && workspace.workspace === "browse"
      ? liveReleaseAuthority?.state === "ready" &&
        releaseAffordanceFromLifecycleAction(
          liveReleaseAuthority.action,
          liveReleaseAuthority.role,
        ) !== null
      : canConfirmTaskWorkspaceReleaseDialog({ capabilities, mode });
  const releaseDialogCanConfirm =
    workspace.workspace === "planner" && mode === "preview"
      ? capabilities.canReleaseTaskCards && Boolean(plannerPreviewReleaseAuthorityKey)
      : liveReleaseAuthorityCanConfirm;

  const releaseState = useTaskWorkspaceReleaseState({
    caseDetailContext: {
      accepted_version_id:
        mode === "preview" && workspace.assignmentPlanSelection === "accepted_version"
          ? workspace.resolvedAcceptedVersionId
          : mode === "live"
            ? search.accepted_version_id
            : undefined,
      block_id: mode === "preview" ? workspace.resolvedBlockId : search.block_id,
      latest_saved_version_id:
        mode === "preview" && workspace.assignmentPlanSelection === "latest_saved"
          ? workspace.resolvedAcceptedVersionId
          : undefined,
      mode,
      plan_selection: mode === "preview" ? workspace.assignmentPlanSelection : undefined,
    },
    canConfirmBulkReleaseDialog:
      mode === "live" &&
      selectedBulkReleaseTaskIdList.length > 0 &&
      !liveSurfaceIsStale &&
      !selectedTasksIncludeHiddenRows &&
      !selectedTasksIncludeNonMutableRole &&
      !selectedTasksIncludeMissingLifecycleAuthority &&
      !selectedTasksIncludeDisabledReleaseAction &&
      !selectedTasksIncludeDuplicateReleaseTarget,
    canConfirmReleaseDialog: releaseDialogCanConfirm,
    queryClient,
    releaseAuthorityKey,
    search,
    selectedBulkReleaseAuthorityKeyList,
    selectedTaskIdList: selectedBulkReleaseTaskIdList,
    setSelectedRowIds: uiState.setSelectedRowIds,
  });
  const taskWorkspaceSessionState = sanitizeAdminCasesSearch(search);
  const normalizedTaskWorkspaceState = normalizeAdminCasesSearchState(
    taskWorkspaceSessionState,
  );
  const selectedQueuedLiveTasks = selectedLiveTasks.filter(liveTaskInAdminQueue);
  const selectedQueuedBlockIds = new Set(
    selectedQueuedLiveTasks
      .map((item) => item.assignment_block_id ?? item.block_id)
      .filter((blockId): blockId is string => Boolean(blockId)),
  );
  const selectedQueuedBlockId =
    selectedQueuedBlockIds.size === 1 ? [...selectedQueuedBlockIds][0] : null;
  useEffect(() => {
    if (capabilities.canManageCaseParticipants) {
      return;
    }
    setParticipantRemovalTarget(null);
  }, [
    capabilities.canManageCaseParticipants,
    setParticipantRemovalTarget,
  ]);

  useEffect(() => {
    if (capabilities.canResolveAssignmentConcern) {
      return;
    }
    setConcernResolutionTarget(null);
  }, [capabilities.canResolveAssignmentConcern, setConcernResolutionTarget]);

  const recomputeQueuedBlockMutation = useMutation({
    mutationFn: async (blockId: string) =>
      recomputeAdminAssignmentPlanWorkingDraft(blockId, {}),
    onSuccess: async (data, blockId) => {
      await applyAdminWorkspaceRefreshHint(queryClient, {
        includeDashboard: false,
        refreshHint: data.refresh_hint,
      });
      uiState.setSelectedRowIds(new Set());
      await navigateToWorkspace((current) => ({
        ...nextTaskWorkspaceStateForMode(current, "preview"),
        accepted_version_id: undefined,
        block_id: blockId,
        view: "task",
      }));
      toast.success("Queued assignment plan recomputed. Review and apply the updated plan.");
    },
    onError: (error) => {
      toast.error(
        formatActionErrorToast(
          "recompute queued assignments",
          error,
          "Failed to recompute queued assignments.",
        ),
      );
    },
  });
  const handleRecomputeSelectedQueue = async () => {
    if (!selectedQueuedBlockId) {
      return;
    }
    await recomputeQueuedBlockMutation.mutateAsync(selectedQueuedBlockId);
  };
  const handlePlannerInputMutationCompleted = async (
    completion: PlannerInputMutationCompletion,
  ) => {
    await applyPlannerInputMutationCompletion(queryClient, {
      ...completion,
      blockId: mode === "preview" ? workspace.resolvedBlockId : search.block_id,
      caseDetailContext: {
        accepted_version_id:
          mode === "preview" && workspace.assignmentPlanSelection === "accepted_version"
            ? workspace.resolvedAcceptedVersionId
            : mode === "live"
              ? search.accepted_version_id
              : undefined,
        block_id: mode === "preview" ? workspace.resolvedBlockId : search.block_id,
        mode,
        plan_selection: mode === "preview" ? workspace.assignmentPlanSelection : undefined,
      },
      includeDashboard: true,
    });
  };

  if (mode === "live" && liveSurface.state === "loading") {
    return <LoadingState label="tasks" />;
  }
  if (mode === "live" && liveSurface.state === "error") {
    return <ErrorState message={liveSurface.errorMessage} />;
  }

  const inspector = (
    <TaskWorkspaceInspector
      mode={mode}
      capabilities={capabilities}
      workspaceKey={workspace.workspace}
      navigateToWorkspace={navigateToWorkspace}
      onClearFocusedSlice={navigation.clearFocusedSlice}
      onClearFocusedTask={navigation.clearFocusedTask}
      onLoadReleasePreview={releaseState.loadReleasePreviewForTarget}
      onOpenAnesAStepReopen={anesAStepReopenController.open}
      onOpenRaterCorrection={raterCorrectionController.open}
      onOpenAssignmentControls={(target) =>
        setAssignmentControlsTarget({
          ...target,
          surfaceKey: assignmentControlsSurfaceKey,
        })
      }
      onPlannerInputMutationCompleted={handlePlannerInputMutationCompleted}
      onOpenSelectedSliceByTask={navigation.openSelectedSliceByTask}
      raterCorrectionOpenEnabled={raterCorrectionOpenEnabled}
      raterCorrectionUiEnabled={raterCorrectionUiEnabled}
      liveBrowseReleaseAuthority={liveReleaseAuthority}
      search={search}
      searchState={taskWorkspaceSessionState}
      selectedCase={workspace.selectedCaseDetail?.case ?? workspace.selectedTaskDetail?.case ?? null}
      selectedCaseDetail={workspace.selectedCaseDetail}
      selectedCaseErrorMessage={workspace.selectedCaseDetailErrorMessage}
      selectedCaseIsLoading={selectedCaseIsBlockingLoad}
      selectedTaskDetail={workspace.selectedTaskDetail}
      selectedTaskDetailErrorMessage={workspace.selectedTaskDetailErrorMessage}
      selectedTaskDetailIsLoading={selectedTaskDetailIsBlockingLoad}
      selectedInspectorRole={viewModel.selectedInspectorRole}
      selectedLiveTask={viewModel.selectedLiveTask}
      selectedPreviewRow={viewModel.selectedPreviewRow}
      selectedSliceCount={viewModel.selectedSliceCount}
      selectedSliceItems={viewModel.selectedSliceItems}
      selectedSliceLabel={viewModel.selectedSliceLabel}
      onRetrySelectedCase={workspace.retrySelectedCaseDetail}
      onRetrySelectedTask={workspace.retrySelectedTaskDetail}
      toggleFocusedTask={navigation.toggleFocusedTask}
      view={view}
    />
  );
  const hasInspector =
    viewModel.selectedFocus.hasTaskFocus || viewModel.selectedFocus.hasSliceFocus;

  return (
    <>
      <AdminCasesWorkspaceFrame hasInspector={hasInspector} inspector={inspector}>
        <div className="admin-task-workspace-stack">
          <TaskWorkspaceToolbarCard
            activeFilterEntries={viewModel.activeFilterEntries}
            assignmentSubsetCases={viewModel.assignmentSubsetCases}
            assignmentTotalCases={viewModel.assignmentTotalCases}
            filteredPreviewRowCount={viewModel.filteredPreviewRows.length}
            hasActiveFilters={viewModel.hasActiveFilters}
            liveCurrentPage={viewModel.liveCurrentPage}
            livePageCount={viewModel.livePageCount}
            livePageSize={viewModel.livePageSize}
            liveTotalCount={viewModel.liveTotalCount}
            mode={mode}
            navigateToWorkspace={navigateToWorkspace}
            onOpenBlockPicker={() => uiState.setBlockPickerOpen(true)}
            search={search}
            selectedBlockLabel={viewModel.selectedBlockLabel}
            selectedBlockRange={viewModel.selectedBlockRange}
            selectedBlockStatusLabel={viewModel.selectedBlockStatusLabel}
            view={view}
          />

          {mode === "preview" ? (
            <PreviewPane
              activeDraftIssueScope={viewModel.activeDraftIssueScope}
              filteredPreviewRows={viewModel.filteredPreviewRows}
              highlightedRowKey={navigation.highlightedRowKey}
              navigateToWorkspace={navigateToWorkspace}
              onClearDraftIssueFocus={props.clearDraftIssueFocus}
              onOpenConstraints={(row) =>
                navigation.toggleFocusedTask({
                  caseId: row.case_id,
                  role: row.role as "B" | "C" | "D",
                  taskId: previewFocusTaskId(row),
                })
              }
              onSelectSummarySlice={navigation.selectSummarySlice}
              preview={preview!}
              previewCandidateOptions={viewModel.previewCandidateOptions}
              previewChangeOptions={viewModel.previewChangeOptions}
              previewCurrentRaterOptions={viewModel.previewCurrentRaterOptions}
              previewDateOptions={viewModel.previewDateOptions}
              previewMatrix={viewModel.previewMatrix}
              previewRaterOptions={viewModel.previewRaterOptions}
              previewRaterSummaries={viewModel.previewRaterSummaries}
              previewSpecialtyOptions={viewModel.previewSpecialtyOptions}
              previewStatusOptions={viewModel.previewStatusOptions}
              previewTaskSummaries={viewModel.previewTaskSummaries}
              rowRefs={navigation.rowRefs}
              search={search}
              selectedBlockLabel={viewModel.selectedBlockLabel}
              setBlockPickerOpen={uiState.setBlockPickerOpen}
              toggleFocusedTask={navigation.toggleFocusedTask}
              view={view}
            />
          ) : (
            <LivePane
              filteredLiveRows={viewModel.filteredLiveRows}
              highlightedRowKey={navigation.highlightedRowKey}
              live={live}
              liveCurrentPage={viewModel.liveCurrentPage}
              livePageCount={viewModel.livePageCount}
              liveStepOptions={viewModel.liveStepOptions}
              liveStaleErrorMessage={
                liveSurface.state === "stale" ? liveSurface.errorMessage : null
              }
              navigateToWorkspace={navigateToWorkspace}
              onLoadBulkReleasePreview={releaseState.loadBulkReleasePreview}
              onRecomputeSelectedQueue={handleRecomputeSelectedQueue}
              onRetryLive={liveSurface.retry}
              recomputeQueuedBlockPending={recomputeQueuedBlockMutation.isPending}
              rowRefs={navigation.rowRefs}
              search={search}
              selectedBlockLabel={viewModel.selectedBlockLabel}
              selectedBlockStatusLabel={viewModel.selectedBlockStatusLabel}
              selectedBulkReleaseTargets={selectedBulkReleaseApiTargets}
              selectedTaskIdList={selectedBulkReleaseTaskIdList}
              selectedRowIds={uiState.selectedRowIds}
              selectedQueuedBlockCount={selectedQueuedBlockIds.size}
              selectedQueuedTaskCount={selectedQueuedLiveTasks.length}
              selectedTasksIncludeNonMutableRole={selectedTasksIncludeNonMutableRole}
              selectedTasksIncludeMissingLifecycleAuthority={
                selectedTasksIncludeMissingLifecycleAuthority
              }
              selectedTasksIncludeDisabledReleaseAction={selectedTasksIncludeDisabledReleaseAction}
              selectedTasksIncludeDuplicateReleaseTarget={selectedTasksIncludeDuplicateReleaseTarget}
              selectedTasksIncludeHiddenRows={selectedTasksIncludeHiddenRows}
              setBlockPickerOpen={uiState.setBlockPickerOpen}
              setSelectedRowIds={uiState.setSelectedRowIds}
              toggleFocusedTask={navigation.toggleFocusedTask}
              view={view}
              visibleLiveRows={viewModel.visibleLiveRows}
            />
          )}
          {capabilities.canPublishPlannerDraft && preview ? (
            <PlannerReviewPanel
              focusRequestKey={props.plannerReviewFocusRequestKey}
              onConfirmPublish={(confirmedForceRelease) => {
                if (!capabilities.canPublishPlannerDraft) {
                  return;
                }
                void props.plannerWorkspace.publishPreviewMutation.mutateAsync(
                  confirmedForceRelease,
                );
              }}
              onDismiss={() => props.setPlannerReviewTrayOpen(false)}
              onOpenDraftIssues={
                capabilities.canOpenDraftIssues ? props.onOpenDraftIssues : undefined
              }
              onOpen={() => props.setPlannerReviewTrayOpen(true)}
              open={props.plannerReviewTrayOpen}
              onRetrySync={() => {
                void props.plannerWorkspace.retryPublishSync();
              }}
              preview={preview}
              publishPending={props.plannerWorkspace.publishPreviewMutation.isPending}
              retrySyncPending={props.plannerWorkspace.retryPublishSyncPending}
              selectedBlockLabel={viewModel.selectedBlockLabel}
              syncError={props.plannerWorkspace.publishedPreviewSyncError}
            />
          ) : null}
        </div>
      </AdminCasesWorkspaceFrame>

      {raterCorrectionController.dialog}
      {anesAStepReopenController.dialog}

      <WorkspaceDialogs
        addParticipantMutation={addParticipantMutation}
        assignmentControlsTarget={assignmentControlsTarget}
        blockPickerGroups={viewModel.blockPickerGroups}
        blockPickerOpen={uiState.blockPickerOpen}
        bulkReleaseDialog={releaseState.bulkReleaseDialog}
        bulkReleaseDialogCanConfirm={releaseState.bulkReleaseDialogCanConfirm}
        caseDetail={workspace.selectedCaseDetail}
        caseDetailQuery={{
          data: workspace.selectedCaseDetail ?? undefined,
          errorMessage: workspace.selectedCaseDetailErrorMessage,
          isError: Boolean(workspace.selectedCaseDetailErrorMessage),
          isFetching: selectedCaseQuery.isFetching,
          isLoading: selectedCaseQuery.isLoading,
          retry: workspace.retrySelectedCaseDetail,
        }}
        concernResolutionReason={concernResolutionReason}
        concernResolutionTarget={concernResolutionTarget}
        exposureOverrideMutation={exposureOverrideMutation}
        capabilities={capabilities}
        mode={mode}
        normalizedTaskWorkspaceState={normalizedTaskWorkspaceState}
        onConfirmBulkRelease={releaseState.confirmBulkRelease}
        onConfirmConcernResolution={() => {
          if (!concernResolutionTarget) {
            return;
          }
          void resolveConcernMutation.mutateAsync({
            taskId: concernResolutionTarget.taskId,
            decision: concernResolutionTarget.decision,
            reason: concernResolutionReason,
            blockId: concernResolutionTarget.blockId,
            caseId: concernResolutionTarget.caseId,
            role: concernResolutionTarget.role,
          });
        }}
        onConfirmParticipantRemoval={() => {
          if (!participantRemovalTarget || !assignmentControlsTarget) {
            return;
          }
          void removeParticipantMutation.mutateAsync({
            caseId: assignmentControlsTarget.caseId,
            displayName: participantRemovalTarget.displayName,
            userId: participantRemovalTarget.userId,
            reason: participantRemovalReason,
          });
        }}
        onConfirmRelease={releaseState.confirmRelease}
        participantRemovalReason={participantRemovalReason}
        participantRemovalTarget={participantRemovalTarget}
        preview={preview}
        previewUnassignableCases={viewModel.previewUnassignableCases}
        releaseDialog={releaseState.releaseDialog}
        releaseDialogCanConfirm={releaseState.releaseDialogCanConfirm}
        restrictionMutationContext={restrictionMutationContext}
        removeParticipantMutation={removeParticipantMutation}
        resolveConcernMutation={resolveConcernMutation}
        onPlannerInputMutationCompleted={handlePlannerInputMutationCompleted}
        search={search}
        selectedBlock={selectedBlock}
        selectedBlockLabel={viewModel.selectedBlockLabel}
        selectedParticipantUserId={selectedParticipantUserId}
        selectedTaskIdList={selectedBulkReleaseTaskIdList}
        setAssignmentControlsTarget={setAssignmentControlsTarget}
        setBlockPickerOpen={uiState.setBlockPickerOpen}
        setBulkReleaseDialog={releaseState.setBulkReleaseDialog}
        setConcernResolutionReason={setConcernResolutionReason}
        setConcernResolutionTarget={setConcernResolutionTarget}
        setParticipantRemovalReason={setParticipantRemovalReason}
        setParticipantRemovalTarget={setParticipantRemovalTarget}
        setReleaseDialog={releaseState.setReleaseDialog}
        setSelectedParticipantUserId={setSelectedParticipantUserId}
        setSelectedBlockIntakeHistoryTarget={uiState.setSelectedBlockIntakeHistoryTarget}
        selectedBlockIntakeHistoryTarget={uiState.selectedBlockIntakeHistoryTarget}
        workspace={workspace}
      />
    </>
  );
}
