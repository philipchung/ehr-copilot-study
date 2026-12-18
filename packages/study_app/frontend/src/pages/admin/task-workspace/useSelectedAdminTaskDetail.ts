import { useMemo } from "react";

import {
  type AdminTaskWorkspaceTaskDetail,
  type AdminWorkspaceCaseListItem,
  type AdminWorkspaceTaskDetail,
} from "../../../api/admin";
import type { AdminCasesSearch } from "../workspace";
import { previewRowRestrictionUserIds } from "./derivedData";
import { normalizeSelectedAdminTaskDetail } from "./selectedTaskDetailModel";
import type {
  LiveTaskItem,
  PreviewTaskRow,
  TaskWorkspaceRole,
} from "./taskWorkspaceTypes";
import { isMutableEvaluatorRole } from "./taskWorkspaceTypes";

export type SelectedAdminTaskDetailState = {
  canEditRestrictions: boolean;
  candidateLabels: string[];
  currentRestrictionLabels: string[];
  isFallback: boolean;
  isLoading: boolean;
  errorMessage: string | null;
  retry: () => void | Promise<void>;
  restrictionCount: number;
  taskDetail: AdminTaskWorkspaceTaskDetail | null;
};

export function useSelectedAdminTaskDetail(args: {
  canEditPlannerRestrictions: boolean;
  mode: NonNullable<AdminCasesSearch["mode"]>;
  workspaceKey: NonNullable<AdminCasesSearch["workspace"]>;
  onRetrySelectedTask: () => void | Promise<void>;
  selectedCase: AdminWorkspaceCaseListItem | null;
  selectedInspectorRole: TaskWorkspaceRole | undefined;
  selectedLiveTask: LiveTaskItem | null;
  selectedPreviewRow: PreviewTaskRow | null;
  selectedTaskDetail: AdminWorkspaceTaskDetail | null;
  selectedTaskDetailErrorMessage: string | null;
  selectedTaskDetailIsLoading: boolean;
}): SelectedAdminTaskDetailState {
  const selectedTaskDetail = args.selectedTaskDetailErrorMessage
    ? null
    : args.selectedTaskDetail;
  const hasAuthoritativeTaskDetail = Boolean(selectedTaskDetail);
  const taskDetail = useMemo(
    () => {
      if (args.selectedTaskDetailErrorMessage) {
        return null;
      }
      return normalizeSelectedAdminTaskDetail({
        taskDetail: selectedTaskDetail,
        liveTask: args.selectedLiveTask,
        previewRow: args.selectedPreviewRow,
        role: args.selectedInspectorRole,
        selectedCase: args.selectedCase,
      });
    },
    [
      args.selectedCase,
      args.selectedInspectorRole,
      args.selectedLiveTask,
      args.selectedPreviewRow,
      args.selectedTaskDetailErrorMessage,
      selectedTaskDetail,
    ],
  );

  const fallbackRestrictionUserIds = useMemo(
    () =>
      args.selectedPreviewRow
        ? previewRowRestrictionUserIds(args.selectedPreviewRow)
        : [],
    [args.selectedPreviewRow],
  );
  const candidateLabels = useMemo(
    () =>
      (taskDetail?.candidateUsers ?? []).map((candidate) =>
        candidate.display_name
          ? `${candidate.display_name} (${candidate.username})`
          : candidate.username,
      ),
    [taskDetail?.candidateUsers],
  );
  const currentRestrictionLabels = useMemo(() => {
    const activeRestrictions = taskDetail?.activeRestrictions ?? [];
    if (activeRestrictions.length) {
      return activeRestrictions.map((restriction) =>
        restriction.restricted_display_name ??
        restriction.restricted_username ??
        restriction.restricted_user_id,
      );
    }
    return fallbackRestrictionUserIds;
  }, [fallbackRestrictionUserIds, taskDetail?.activeRestrictions]);
  const canEditRestrictions = Boolean(
    hasAuthoritativeTaskDetail &&
      taskDetail &&
      args.canEditPlannerRestrictions &&
      !selectedTaskDetail?.immutable &&
      isMutableEvaluatorRole(taskDetail.role),
  );

  return {
    canEditRestrictions,
    candidateLabels,
    currentRestrictionLabels,
    isFallback:
      !args.selectedTaskDetailErrorMessage &&
      !selectedTaskDetail &&
      Boolean(taskDetail),
    isLoading:
      args.selectedTaskDetailIsLoading && Boolean(args.selectedLiveTask || args.selectedPreviewRow),
    errorMessage: args.selectedTaskDetailErrorMessage,
    retry: args.onRetrySelectedTask,
    restrictionCount:
      taskDetail?.activeRestrictionCount ??
      fallbackRestrictionUserIds.length,
    taskDetail,
  };
}
