import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  adminWorkspaceRefreshPresets,
  applyAdminWorkspaceRefreshHint,
} from "../../../api/queryInvalidation";
import { useToast } from "../../../components/common/ToastProvider";
import {
  previewBulkRelease,
  previewReleaseTask,
  releaseBulkTasks,
  releaseTask,
} from "../../../api/admin";
import type {
  AdminAssignmentPlanSelectionSource,
  ReleaseCommandTarget,
} from "../../../api/admin";
import type { QueryClient } from "@tanstack/react-query";
import type { AdminCasesSearch } from "../workspace";
import type {
  BulkReleaseDialogState,
  ReleaseDialogState,
  TaskWorkspaceReleaseTarget,
} from "./taskWorkspaceTypes";
import {
  bulkReleasePreviewCommandTargets,
  releaseCommandTargetToPreviewTarget,
  releaseTargetToPreviewTarget,
  releasePreviewCommandTarget,
} from "./taskWorkspaceCapabilities";

function taskIdListsMatch(left: string[], right: string[]) {
  return left.length === right.length && left.every((taskId, index) => taskId === right[index]);
}

export function useTaskWorkspaceReleaseState(args: {
  caseDetailContext?: {
    accepted_version_id?: string | null;
    block_id?: string;
    latest_saved_version_id?: string | null;
    mode?: "live" | "preview";
    plan_selection?: AdminAssignmentPlanSelectionSource | null;
  };
  canConfirmBulkReleaseDialog?: boolean;
  canConfirmReleaseDialog?: boolean;
  queryClient: QueryClient;
  releaseAuthorityKey?: string | null;
  search: AdminCasesSearch;
  selectedBulkReleaseAuthorityKeyList?: string[];
  selectedTaskIdList: string[];
  setSelectedRowIds: (value: Set<string>) => void;
}) {
  const {
    caseDetailContext,
    queryClient,
    releaseAuthorityKey,
    search,
    selectedTaskIdList,
    setSelectedRowIds,
  } = args;
  const selectedBulkReleaseAuthorityKeyList =
    args.selectedBulkReleaseAuthorityKeyList ?? selectedTaskIdList;
  const canConfirmReleaseDialog = args.canConfirmReleaseDialog ?? true;
  const canConfirmBulkReleaseDialog = args.canConfirmBulkReleaseDialog ?? true;
  const toast = useToast();
  const releasePreviewRequestIdRef = useRef(0);
  const bulkReleasePreviewRequestIdRef = useRef(0);
  const [releaseDialog, setReleaseDialog] = useState<ReleaseDialogState>(null);
  const [bulkReleaseDialog, setBulkReleaseDialog] = useState<BulkReleaseDialogState>(null);
  const planSelection = caseDetailContext?.plan_selection ?? search.plan_selection ?? null;
  const contextMode = caseDetailContext?.mode ?? search.mode ?? null;
  const sourceAcceptedVersionId =
    contextMode === "preview" && planSelection !== "accepted_version"
      ? null
      : caseDetailContext?.accepted_version_id ?? search.accepted_version_id ?? null;
  const latestSavedVersionId =
    contextMode === "preview" && planSelection === "latest_saved"
      ? caseDetailContext?.latest_saved_version_id ??
        caseDetailContext?.accepted_version_id ??
        search.accepted_version_id ??
        null
      : null;
  const refreshCaseDetailContext = useMemo(() => {
    if (!caseDetailContext) {
      return undefined;
    }
    if (caseDetailContext.mode !== "preview") {
      return caseDetailContext;
    }
    return {
      ...caseDetailContext,
      accepted_version_id:
        caseDetailContext.plan_selection === "accepted_version"
          ? caseDetailContext.accepted_version_id
          : undefined,
    };
  }, [
    caseDetailContext,
  ]);
  const releaseDialogContextKey = useMemo(
    () =>
      JSON.stringify({
        acceptedVersionId: sourceAcceptedVersionId,
        blockId: caseDetailContext?.block_id ?? search.block_id ?? null,
        focusCaseId: search.focus_case_id ?? null,
        focusRole: search.focus_role ?? null,
        focusTaskId: search.focus_task_id ?? null,
        latestSavedVersionId,
        mode: contextMode,
        planSelection,
        releaseAuthorityKey: releaseAuthorityKey ?? null,
        workspace: search.workspace ?? null,
      }),
    [
      caseDetailContext?.block_id,
      contextMode,
      latestSavedVersionId,
      planSelection,
      search.block_id,
      search.focus_case_id,
      search.focus_role,
      search.focus_task_id,
      releaseAuthorityKey,
      sourceAcceptedVersionId,
      search.workspace,
    ],
  );
  const bulkReleaseDialogContextKey = useMemo(
    () =>
      JSON.stringify({
        acceptedVersionId: sourceAcceptedVersionId,
        blockId: caseDetailContext?.block_id ?? search.block_id ?? null,
        latestSavedVersionId,
        mode: contextMode,
        planSelection,
        selectedBulkReleaseAuthorityKeys: selectedBulkReleaseAuthorityKeyList,
        selectedTaskIds: selectedTaskIdList,
        workspace: search.workspace ?? null,
      }),
    [
      caseDetailContext?.block_id,
      contextMode,
      latestSavedVersionId,
      planSelection,
      search.block_id,
      selectedBulkReleaseAuthorityKeyList,
      selectedTaskIdList,
      sourceAcceptedVersionId,
      search.workspace,
    ],
  );

  useEffect(() => {
    if (
      !releaseDialog ||
      (canConfirmReleaseDialog && releaseDialog.contextKey === releaseDialogContextKey)
    ) {
      return;
    }
    releasePreviewRequestIdRef.current += 1;
    setReleaseDialog(null);
  }, [canConfirmReleaseDialog, releaseDialog, releaseDialogContextKey]);

  useEffect(() => {
    if (
      !bulkReleaseDialog ||
      (canConfirmBulkReleaseDialog &&
        bulkReleaseDialog.contextKey === bulkReleaseDialogContextKey)
    ) {
      return;
    }
    bulkReleasePreviewRequestIdRef.current += 1;
    setBulkReleaseDialog(null);
  }, [
    bulkReleaseDialog,
    bulkReleaseDialogContextKey,
    canConfirmBulkReleaseDialog,
  ]);

  const loadReleasePreviewForTarget = useCallback(
    async (
      target: TaskWorkspaceReleaseTarget,
      reason = releaseDialog?.reason ?? "Manual release for reassignment review",
    ) => {
      if (!canConfirmReleaseDialog) {
        setReleaseDialog(null);
        toast.error("Release authority is no longer current. Reopen the release dialog and try again.");
        return;
      }
      const requestId = ++releasePreviewRequestIdRef.current;
      const contextKey = releaseDialogContextKey;
      setReleaseDialog({
        target,
        reason,
        contextKey,
        preview: null,
        loading: true,
        error: null,
      });
      try {
        const previewTarget = releaseTargetToPreviewTarget(target);
        if (!previewTarget) {
          throw new Error("Release target is no longer authoritative.");
        }
        const previewPayload = await previewReleaseTask(previewTarget);
        if (requestId !== releasePreviewRequestIdRef.current) {
          return;
        }
        if (!releasePreviewCommandTarget(previewPayload, target)) {
          setReleaseDialog((current) => current?.contextKey === contextKey ? {
            ...current,
            preview: null,
            loading: false,
            error: "Release authority changed. Reopen the release dialog and try again.",
          } : current);
          return;
        }
        setReleaseDialog((current) => current?.contextKey === contextKey ? {
          ...current,
          preview: previewPayload,
          loading: false,
          error: null,
        } : current);
      } catch (error) {
        if (requestId !== releasePreviewRequestIdRef.current) {
          return;
        }
        setReleaseDialog((current) => current?.contextKey === contextKey ? {
          ...current,
          preview: null,
          loading: false,
          error: error instanceof Error ? error.message : "Unable to load release impact.",
        } : current);
      }
    },
    [
      canConfirmReleaseDialog,
      releaseDialog?.reason,
      releaseDialogContextKey,
      toast,
    ],
  );

  const loadBulkReleasePreview = useCallback(async (targets: ReleaseCommandTarget[]) => {
    if (!canConfirmBulkReleaseDialog) {
      setBulkReleaseDialog(null);
      toast.error("Bulk release authority is no longer current. Reopen the release dialog and try again.");
      return;
    }
    const requestId = ++bulkReleasePreviewRequestIdRef.current;
    const contextKey = bulkReleaseDialogContextKey;
    const targetsSnapshot = targets.map((target) => ({ ...target }));
    const previewTargetsSnapshot = targetsSnapshot.map(
      releaseCommandTargetToPreviewTarget,
    );
    const taskIdsSnapshot = targetsSnapshot.map((target) => target.task_id);
    setBulkReleaseDialog((current) => ({
      taskIds: taskIdsSnapshot,
      targets: targetsSnapshot,
      reason: current?.reason ?? "Bulk admin release for reassignment review",
      contextKey,
      preview: null,
      loading: true,
      error: null,
    }));
    try {
      const previewPayload = await previewBulkRelease(previewTargetsSnapshot);
      if (requestId !== bulkReleasePreviewRequestIdRef.current) {
        return;
      }
      if (!bulkReleasePreviewCommandTargets(previewPayload, targetsSnapshot)) {
        setBulkReleaseDialog((current) => current?.contextKey === contextKey ? ({
          ...current,
          taskIds: taskIdsSnapshot,
          targets: targetsSnapshot,
          preview: null,
          loading: false,
          error: "Bulk release authority changed. Reopen the release dialog and try again.",
        }) : current);
        return;
      }
      setBulkReleaseDialog((current) => current?.contextKey === contextKey ? ({
        ...current,
        taskIds: taskIdsSnapshot,
        targets: targetsSnapshot,
        preview: previewPayload,
        loading: false,
        error: null,
      }) : current);
    } catch (error) {
      if (requestId !== bulkReleasePreviewRequestIdRef.current) {
        return;
      }
      setBulkReleaseDialog((current) => current?.contextKey === contextKey ? ({
        ...current,
        taskIds: taskIdsSnapshot,
        targets: targetsSnapshot,
        preview: null,
        loading: false,
        error:
          error instanceof Error
            ? error.message
            : "Unable to load bulk release impact.",
      }) : current);
    }
  }, [
    bulkReleaseDialogContextKey,
    canConfirmBulkReleaseDialog,
    toast,
  ]);

  const confirmRelease = useCallback(async () => {
    if (!releaseDialog) {
      return;
    }
    if (
      !canConfirmReleaseDialog ||
      releaseDialog.contextKey !== releaseDialogContextKey ||
      releaseDialog.loading ||
      !releaseDialog.reason.trim()
    ) {
      setReleaseDialog(null);
      toast.error("Release preview is no longer current. Reopen the release dialog and try again.");
      return;
    }
    const apiTarget = releasePreviewCommandTarget(
      releaseDialog.preview,
      releaseDialog.target,
    );
    if (!apiTarget) {
      setReleaseDialog(null);
      toast.error("Release preview is no longer current. Reopen the release dialog and try again.");
      return;
    }
    const result = await releaseTask(apiTarget, releaseDialog.reason, undefined);
    setReleaseDialog(null);
    await applyAdminWorkspaceRefreshHint(queryClient, {
      caseDetailContext: refreshCaseDetailContext,
      ...adminWorkspaceRefreshPresets.adminAction,
      refreshHint: result.refresh_hint,
    });
    toast.success(`Released ${apiTarget.task_id} for reassignment.`);
  }, [
    canConfirmReleaseDialog,
    queryClient,
    refreshCaseDetailContext,
    releaseDialog,
    releaseDialogContextKey,
    toast,
  ]);

  const confirmBulkRelease = useCallback(async () => {
    if (!bulkReleaseDialog) {
      return;
    }
    if (
      !canConfirmBulkReleaseDialog ||
      bulkReleaseDialog.contextKey !== bulkReleaseDialogContextKey ||
      !taskIdListsMatch(bulkReleaseDialog.taskIds, selectedTaskIdList) ||
      bulkReleaseDialog.loading ||
      !bulkReleaseDialog.reason.trim()
    ) {
      setBulkReleaseDialog(null);
      toast.error("Bulk release preview is no longer current. Reopen the release dialog and try again.");
      return;
    }
    const targetsSnapshot = bulkReleasePreviewCommandTargets(
      bulkReleaseDialog.preview,
      bulkReleaseDialog.targets,
    );
    if (!targetsSnapshot) {
      setBulkReleaseDialog(null);
      toast.error("Bulk release preview is no longer current. Reopen the release dialog and try again.");
      return;
    }
    const taskIdsSnapshot = targetsSnapshot.map((target) => target.task_id);
    const result = await releaseBulkTasks(
      targetsSnapshot,
      bulkReleaseDialog.reason,
    );
    setSelectedRowIds(new Set());
    setBulkReleaseDialog(null);
    await applyAdminWorkspaceRefreshHint(queryClient, {
      caseDetailContext: refreshCaseDetailContext,
      ...adminWorkspaceRefreshPresets.adminAction,
      refreshHint: result.refresh_hint,
    });
    toast.success(`Released ${taskIdsSnapshot.length} tasks for reassignment.`);
  }, [
    bulkReleaseDialog,
    bulkReleaseDialogContextKey,
    canConfirmBulkReleaseDialog,
    queryClient,
    refreshCaseDetailContext,
    selectedTaskIdList,
    setSelectedRowIds,
    toast,
  ]);

  const releaseDialogCanConfirm = Boolean(
    releaseDialog &&
      canConfirmReleaseDialog &&
      releaseDialog.contextKey === releaseDialogContextKey &&
      !releaseDialog.loading &&
      releaseDialog.reason.trim() &&
      releasePreviewCommandTarget(releaseDialog.preview, releaseDialog.target),
  );
  const bulkReleaseDialogCanConfirm = Boolean(
    bulkReleaseDialog &&
      canConfirmBulkReleaseDialog &&
      bulkReleaseDialog.contextKey === bulkReleaseDialogContextKey &&
      taskIdListsMatch(bulkReleaseDialog.taskIds, selectedTaskIdList) &&
      !bulkReleaseDialog.loading &&
      bulkReleaseDialog.reason.trim() &&
      bulkReleasePreviewCommandTargets(
        bulkReleaseDialog.preview,
        bulkReleaseDialog.targets,
      ),
  );

  return {
    bulkReleaseDialog,
    bulkReleaseDialogCanConfirm,
    confirmBulkRelease,
    confirmRelease,
    loadBulkReleasePreview,
    loadReleasePreviewForTarget,
    releaseDialog,
    releaseDialogCanConfirm,
    setBulkReleaseDialog,
    setReleaseDialog,
  };
}
