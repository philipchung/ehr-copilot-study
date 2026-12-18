import { useMemo, useState } from "react";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import {
  applyAdminWorkspaceRefreshHint,
  invalidateBlockGraph,
} from "../../api/queryInvalidation";
import {
  queryKeys,
  type AdminAssignmentPlanSelectionKey,
} from "../../api/queryKeys";
import {
  publishAdminAssignmentPlanVersion,
  recomputeAdminAssignmentPlanWorkingDraft,
  resetAdminAssignmentPlanWorkingDraft,
  restoreAdminAssignmentPlanVersion,
  saveAdminAssignmentPlanVersion,
  saveBlock,
  type AdminAssignmentPlan,
  type AdminWorkspaceRefreshHint,
} from "../../api/admin";
import { formatActionErrorToast, useToast } from "../../components/common/ToastProvider";
import {
  nextTaskWorkspaceStateForMode,
  previewDraftMatchesMetadataFreshAcceptedVersion,
} from "./task-workspace/derivedData";
import {
  previewSurfaceCanMutate,
  previewSurfaceCanRead,
  previewSurfaceCanRecover,
  type AdminCasesWorkspaceState,
} from "./useAdminCasesWorkspace";

type AdminAssignmentPlanState = AdminAssignmentPlan;
type AssignmentPlanPreviewSource = "accepted_version" | "latest_saved" | "working_draft";

type PublishedPreviewSyncState = {
  acceptedVersionId: string;
  blockId: string;
  blockPhase: AdminAssignmentPlan["block"]["phase"] | null | undefined;
  assignmentPlanState: AdminAssignmentPlanState;
  publishedVersionNumber: number | null;
  publishedCount: number;
  queuedCount: number;
  refreshHint: AdminWorkspaceRefreshHint;
  syncError: string | null;
};

function publishedPreviewSyncErrorMessage(error: unknown) {
  if (error instanceof Error && error.message.trim()) {
    return `Applied assignments successfully, but failed to refresh the workspace: ${error.message}`;
  }
  return "Applied assignments successfully, but failed to refresh the workspace. Retry sync.";
}

function isQueueOnlyPublishOutcome(syncState: PublishedPreviewSyncState) {
  return syncState.publishedCount === 0 && syncState.queuedCount > 0;
}

function shouldReturnToLiveAfterPublish(syncState: PublishedPreviewSyncState) {
  const selectedVersionIsLive =
    syncState.assignmentPlanState.live_version?.id === syncState.acceptedVersionId;
  return (
    syncState.blockPhase === "phase_2_active" ||
    syncState.publishedCount > 0 ||
    (selectedVersionIsLive && syncState.queuedCount === 0)
  );
}

function publishedAssignmentsToast(syncState: PublishedPreviewSyncState) {
  const planLabel = syncState.publishedVersionNumber
    ? `Applied Assignment Plan v${syncState.publishedVersionNumber}`
    : "Applied the selected plan";
  if (isQueueOnlyPublishOutcome(syncState)) {
    return `${planLabel}. No live assignments were published; ${syncState.queuedCount} row(s) remain in the admin queue.`;
  }
  const liveLabel = syncState.publishedVersionNumber
    ? `Applied Assignment Plan v${syncState.publishedVersionNumber} live.`
    : "Applied the selected plan live.";
  if (syncState.queuedCount > 0) {
    return `${liveLabel} ${syncState.queuedCount} row(s) remain in the admin queue.`;
  }
  return liveLabel;
}

export function useAdminCasesPlannerWorkspace(args: {
  workspace: AdminCasesWorkspaceState;
  onPublishSuccess?: () => void;
}) {
  const { workspace } = args;
  const { search, view } = workspace;
  const activeBlockId =
    workspace.mode === "preview" ? workspace.resolvedBlockId ?? search.block_id : search.block_id;
  const activeAcceptedVersionId =
    workspace.mode === "preview"
      ? workspace.resolvedAcceptedVersionId
      : search.accepted_version_id;
  const queryClient = useQueryClient();
  const toast = useToast();
  const [publishedPreviewSyncState, setPublishedPreviewSyncState] =
    useState<PublishedPreviewSyncState | null>(null);
  const preview = previewSurfaceCanRead(workspace.previewSurface)
    ? workspace.previewSurface.assignmentPlanState
    : null;
  const previewActionsEnabled = previewSurfaceCanMutate(workspace.previewSurface);
  const previewRecoveryActionsEnabled = previewSurfaceCanRecover(workspace.previewSurface);

  const ensureActionablePreviewSurface = () => {
    if (previewActionsEnabled) {
      return;
    }
    throw new Error("Refresh the Assignment Plan before making changes.");
  };

  const ensureRecoverablePreviewSurface = () => {
    if (previewRecoveryActionsEnabled) {
      return;
    }
    throw new Error("Refresh the Assignment Plan before making changes.");
  };

  const cacheSelectionForAssignmentPlanState = (
    assignmentPlanState: AdminAssignmentPlanState,
  ): AdminAssignmentPlanSelectionKey => {
    const previewSource = assignmentPlanState.context.preview_source as
      | "accepted_version"
      | "latest_saved"
      | "working_draft"
      | null
      | undefined;
    const selectedAcceptedVersionId =
      assignmentPlanState.selected_accepted_version?.id ??
      assignmentPlanState.context.accepted_version_id;
    if (previewSource === "accepted_version" && selectedAcceptedVersionId) {
      return {
        acceptedVersionId: selectedAcceptedVersionId,
        source: "accepted_version",
      };
    }
    if (previewSource === "latest_saved") {
      return { source: "latest_saved" };
    }
    return { source: "working_draft" };
  };

  const activeStalePreviewSource = (): AssignmentPlanPreviewSource | null => {
    if (workspace.previewSurface.state !== "stale") {
      return null;
    }
    const previewSource = preview?.context.preview_source;
    if (previewSource === "accepted_version" || previewSource === "latest_saved") {
      return previewSource;
    }
    return "working_draft";
  };

  const recoverSavedPreviewSource = async () => {
    const previewSource = activeStalePreviewSource();
    if (
      workspace.mode !== "preview" ||
      previewSource === null ||
      previewSource === "working_draft"
    ) {
      return;
    }
    await workspace.navigateToWorkspace(
      (current) => ({
        ...current,
        accepted_version_id: undefined,
        plan_selection: "working_draft",
        page: 1,
      }),
      true,
    );
  };

  const saveBlockMutation = useMutation({
    mutationFn: saveBlock,
    onSuccess: async (saved) => {
      await invalidateBlockGraph(queryClient);
      toast.success(`Saved block ${saved.display_label}.`);
    },
  });

  const writeAssignmentPlanStateCache = (args: {
    blockId: string;
    assignmentPlanState: AdminAssignmentPlanState;
  }) => {
    const selectedAcceptedVersionId = args.assignmentPlanState.selected_accepted_version?.id;
    const latestAcceptedVersionId =
      args.assignmentPlanState.accepted_versions[
        args.assignmentPlanState.accepted_versions.length - 1
      ]?.id;
    queryClient.setQueryData(
      queryKeys.adminAssignmentPlan.plan(
        args.blockId,
        cacheSelectionForAssignmentPlanState(args.assignmentPlanState),
      ),
      args.assignmentPlanState,
    );
    if (selectedAcceptedVersionId && selectedAcceptedVersionId === latestAcceptedVersionId) {
      queryClient.setQueryData(
        queryKeys.adminAssignmentPlan.plan(args.blockId, { source: "latest_saved" }),
        args.assignmentPlanState,
      );
    }
  };

  const persistAcceptedAssignmentPlan = async (args: {
    blockId: string;
    refreshHint: AdminWorkspaceRefreshHint;
    assignmentPlanState: AdminAssignmentPlanState;
    successMessage: string;
  }) => {
    const selectedAcceptedVersionId = args.assignmentPlanState.selected_accepted_version?.id ?? null;
    writeAssignmentPlanStateCache({
      blockId: args.blockId,
      assignmentPlanState: args.assignmentPlanState,
    });
    await workspace.navigateToWorkspace(
      (current) => ({
        ...current,
        accepted_version_id: selectedAcceptedVersionId ?? undefined,
        plan_selection: selectedAcceptedVersionId ? "accepted_version" : "working_draft",
      }),
      true,
    );
    await applyAdminWorkspaceRefreshHint(queryClient, {
      includeDashboard: true,
      refreshHint: args.refreshHint,
    });
    toast.success(args.successMessage);
  };

  const finalizePublishedPreview = async (syncState: PublishedPreviewSyncState) => {
    writeAssignmentPlanStateCache({
      blockId: syncState.blockId,
      assignmentPlanState: syncState.assignmentPlanState,
    });
    try {
      await applyAdminWorkspaceRefreshHint(queryClient, {
        includeDashboard: true,
        refreshHint: syncState.refreshHint,
      });
      if (shouldReturnToLiveAfterPublish(syncState)) {
        await workspace.selectWorkspace(
          "browse",
          view === "cases"
            ? undefined
            : (current) => nextTaskWorkspaceStateForMode(current, "live"),
        );
      }
      setPublishedPreviewSyncState(null);
      args.onPublishSuccess?.();
      toast.success(publishedAssignmentsToast(syncState));
      return true;
    } catch (error) {
      const syncError = publishedPreviewSyncErrorMessage(error);
      setPublishedPreviewSyncState({
        ...syncState,
        syncError,
      });
      toast.error(syncError);
      return false;
    }
  };

  const retryPublishSyncMutation = useMutation({
    mutationFn: async () => {
      if (!publishedPreviewSyncState) {
        return;
      }
      await finalizePublishedPreview({
        ...publishedPreviewSyncState,
        syncError: null,
      });
    },
  });

  const recomputePreviewMutation = useMutation({
    mutationFn: (blockId: string) =>
      (() => {
        ensureRecoverablePreviewSurface();
        return recomputeAdminAssignmentPlanWorkingDraft(blockId, {});
      })(),
    onSuccess: async (data, blockId) => {
      writeAssignmentPlanStateCache({
        blockId,
        assignmentPlanState: data.assignment_plan,
      });
      await recoverSavedPreviewSource();
      await applyAdminWorkspaceRefreshHint(queryClient, {
        includeDashboard: false,
        refreshHint: data.refresh_hint,
      });
      toast.success("Current plan recomputed.");
    },
    onError: (error) => {
      toast.error(
        formatActionErrorToast(
          "recompute the current plan",
          error,
          "Failed to recompute the current plan.",
        ),
      );
    },
  });

  const resetPreviewMutation = useMutation({
    mutationFn: (blockId: string) =>
      (() => {
        ensureRecoverablePreviewSurface();
        return resetAdminAssignmentPlanWorkingDraft(blockId, {
          accepted_version_id: activeAcceptedVersionId ?? null,
        });
      })(),
    onSuccess: async (data, blockId) => {
      writeAssignmentPlanStateCache({
        blockId,
        assignmentPlanState: data.assignment_plan,
      });
      await applyAdminWorkspaceRefreshHint(queryClient, {
        includeDashboard: false,
        refreshHint: data.refresh_hint,
      });
      toast.success("Current plan reset.");
    },
    onError: (error) => {
      toast.error(
        formatActionErrorToast(
          "reset the current plan",
          error,
          "Failed to reset the current plan.",
        ),
      );
    },
  });

  const acceptPreviewMutation = useMutation({
    mutationFn: async (blockId: string) => {
      ensureActionablePreviewSurface();
      const previewDraft = preview?.working_draft;
      if (!previewDraft) {
        throw new Error("No current plan is available to save.");
      }
      return saveAdminAssignmentPlanVersion(blockId, {
        reviewed_working_draft_id: previewDraft.id,
        reviewed_working_draft_token: previewDraft.review_token,
      });
    },
    onSuccess: async (data, blockId) => {
      const savedVersionNumber = data.assignment_plan.selected_accepted_version?.version_number;
      await persistAcceptedAssignmentPlan({
        blockId,
        refreshHint: data.refresh_hint,
        assignmentPlanState: data.assignment_plan,
        successMessage: savedVersionNumber
          ? `Saved Assignment Plan v${savedVersionNumber}.`
          : "Saved a new Assignment Plan.",
      });
    },
    onError: (error) => {
      toast.error(
        formatActionErrorToast(
          "save a new Assignment Plan",
          error,
          "Failed to save a new Assignment Plan.",
        ),
      );
    },
  });

  const revertAcceptedVersionMutation = useMutation({
    mutationFn: async (blockId: string) => {
      ensureActionablePreviewSurface();
      const acceptedVersionId = preview?.selected_accepted_version?.id;
      if (!acceptedVersionId) {
        throw new Error("No saved plan is selected.");
      }
      return restoreAdminAssignmentPlanVersion(blockId, acceptedVersionId);
    },
    onSuccess: async (data, blockId) => {
      const restoredVersionNumber =
        data.assignment_plan.selected_accepted_version?.version_number ?? null;
      await persistAcceptedAssignmentPlan({
        blockId,
        refreshHint: data.refresh_hint,
        assignmentPlanState: data.assignment_plan,
        successMessage: restoredVersionNumber
          ? `Restored selected plan as Assignment Plan v${restoredVersionNumber}.`
          : "Restored the selected plan as a new Assignment Plan.",
      });
    },
    onError: (error) => {
      toast.error(
        formatActionErrorToast(
          "restore the selected plan",
          error,
          "Failed to restore the selected plan.",
        ),
      );
    },
  });

  const publishPreviewMutation = useMutation({
    mutationFn: async (confirmedForceReleaseConfirmationKeys: string[]) => {
      ensureActionablePreviewSurface();
      const blockId = activeBlockId;
      const acceptedVersionId = preview?.selected_accepted_version?.id;
      if (!blockId || !acceptedVersionId) {
        throw new Error("No saved plan is selected to apply.");
      }
      const response = await publishAdminAssignmentPlanVersion(blockId, acceptedVersionId, {
        confirmed_force_release_confirmation_keys: confirmedForceReleaseConfirmationKeys,
      });
      return { acceptedVersionId, blockId, response };
    },
    onSuccess: async ({ acceptedVersionId, blockId, response }) => {
      await finalizePublishedPreview({
        acceptedVersionId,
        blockId,
        blockPhase: response.assignment_plan.block.phase,
        assignmentPlanState: response.assignment_plan,
        publishedVersionNumber:
          response.assignment_plan.live_version?.version_number ?? null,
        publishedCount: response.publish.published_count,
        queuedCount: response.publish.queued_count,
        refreshHint: response.refresh_hint,
        syncError: null,
      });
    },
    onError: (error) => {
      toast.error(
        error instanceof Error
          ? `Apply assignments failed: ${error.message}`
          : "Apply assignments failed. Refresh the selected plan and try again.",
      );
    },
  });

  const recomputeAndSavePreviewMutation = useMutation({
    mutationFn: async (blockId: string) => {
      ensureActionablePreviewSurface();
      const recomputed = await recomputeAdminAssignmentPlanWorkingDraft(blockId, {});
      return { blockId, recomputed };
    },
    onSuccess: async ({ blockId, recomputed }) => {
      const recomputedAssignmentPlanState = recomputed.assignment_plan;
      writeAssignmentPlanStateCache({
        blockId,
        assignmentPlanState: recomputedAssignmentPlanState,
      });
      await applyAdminWorkspaceRefreshHint(queryClient, {
        includeDashboard: false,
        refreshHint: recomputed.refresh_hint,
      });

      const latestAcceptedVersion =
        recomputedAssignmentPlanState.accepted_versions[
          recomputedAssignmentPlanState.accepted_versions.length - 1
        ] ?? null;
      if (
        previewDraftMatchesMetadataFreshAcceptedVersion(
          recomputedAssignmentPlanState.working_draft,
          latestAcceptedVersion,
        )
      ) {
        if (
          latestAcceptedVersion &&
          (activeAcceptedVersionId ?? null) !== latestAcceptedVersion.id
        ) {
          await workspace.navigateToWorkspace(
            (current) => ({
              ...current,
              accepted_version_id: undefined,
              plan_selection: "latest_saved",
              page: 1,
            }),
            true,
          );
        }
        toast.info(
          "Current plan recomputed. No differences from the latest saved plan. A new plan was not created.",
        );
        return;
      }

      const previewDraft = recomputedAssignmentPlanState.working_draft;
      if (!previewDraft) {
        throw new Error("No recomputed plan is available to save.");
      }
      const saved = await saveAdminAssignmentPlanVersion(blockId, {
        reviewed_working_draft_id: previewDraft.id,
        reviewed_working_draft_token: previewDraft.review_token,
      });
      const savedVersionNumber =
        saved.assignment_plan.selected_accepted_version?.version_number ?? null;
      await persistAcceptedAssignmentPlan({
        blockId,
        refreshHint: saved.refresh_hint,
        assignmentPlanState: saved.assignment_plan,
        successMessage: savedVersionNumber
          ? `Current plan recomputed and saved as Assignment Plan v${savedVersionNumber}.`
          : "Current plan recomputed and saved as a new Assignment Plan.",
      });
    },
    onError: (error) => {
      toast.error(
        formatActionErrorToast(
          "recompute and save the current plan",
          error,
          "Failed to recompute and save the current plan.",
        ),
      );
    },
  });

  return {
    acceptPreviewMutation,
    publishPreviewMutation,
    recomputeAndSavePreviewMutation,
    retryPublishSync: async () => {
      await retryPublishSyncMutation.mutateAsync();
    },
    retryPublishSyncPending: retryPublishSyncMutation.isPending,
    recomputePreviewMutation,
    resetPreviewMutation,
    revertAcceptedVersionMutation,
    saveBlockMutation,
    publishedPreviewSyncError: publishedPreviewSyncState?.syncError ?? null,
    maybeAcceptLatestPreviewVersion: async () => {
      if (!activeBlockId) {
        return;
      }
      ensureActionablePreviewSurface();
      const latestAcceptedVersion =
        preview?.accepted_versions[preview.accepted_versions.length - 1] ?? null;
      if (
        previewDraftMatchesMetadataFreshAcceptedVersion(
          preview?.working_draft,
          latestAcceptedVersion,
        )
      ) {
        if (
          latestAcceptedVersion &&
          (activeAcceptedVersionId ?? null) !== latestAcceptedVersion.id
        ) {
          await workspace.navigateToWorkspace(
            (current) => ({
              ...current,
              accepted_version_id: undefined,
              plan_selection: "latest_saved",
              page: 1,
            }),
            true,
          );
        }
        toast.info(
          "No differences from the latest saved plan. A new plan was not created.",
        );
        return;
      }
      await acceptPreviewMutation.mutateAsync(activeBlockId);
    },
  };
}
