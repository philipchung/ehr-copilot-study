import { useMemo } from "react";

import type {
  ActiveRaterOption,
  AdminAssignmentPlan,
  AdminWorkspaceTaskListResponse,
  BlockSummary,
  CaseParticipantsResponse,
} from "../../../api/admin";
import type { AdminCasesSearch } from "../workspace";
import {
  buildSelectedTaskState,
  useSharedTaskWorkspaceViewModel,
} from "./taskWorkspaceViewModelShared";
import { useLiveTaskWorkspaceViewModel } from "./useLiveTaskWorkspaceViewModel";
import { usePreviewTaskWorkspaceViewModel } from "./usePreviewTaskWorkspaceViewModel";

export { type BlockPickerGroup } from "./taskWorkspaceViewModelShared";
export type {
  SecondaryRole,
  SelectedSliceItem,
} from "./taskWorkspaceTypes";

const EMPTY_PREVIEW_SNAPSHOT = {
  preview: {
    unassignable_cases: [],
  },
  publish_preview: {
    blocker_count: 0,
    blockers: [],
    warning_count: 0,
    warnings: [],
    issues: [],
    impact_rows: [],
    force_release_required_task_ids: [],
  },
  task_rows: [],
} as unknown as AdminAssignmentPlan;

function resolvePreviewSnapshot(args: {
  mode: NonNullable<AdminCasesSearch["mode"]>;
  preview: AdminAssignmentPlan | null;
}) {
  if (args.mode === "preview") {
    if (!args.preview) {
      throw new Error("Preview mode requires a ready assignment plan.");
    }
    return args.preview;
  }
  return args.preview ?? EMPTY_PREVIEW_SNAPSHOT;
}

export function useAdminTaskWorkspaceViewModel(args: {
  activeDraftIssueScope: import("./taskWorkspaceTypes").DraftIssueFocusState | null;
  live: AdminWorkspaceTaskListResponse;
  mode: NonNullable<AdminCasesSearch["mode"]>;
  participantSearch: string;
  participants: CaseParticipantsResponse | undefined;
  preview: AdminAssignmentPlan | null;
  raters: ActiveRaterOption[] | undefined;
  search: AdminCasesSearch;
  selectableBlocks: BlockSummary[];
  selectedBlock: BlockSummary | null;
  selectedTaskDetail?: import("../../../api/admin").AdminWorkspaceTaskDetail | null;
  view: NonNullable<AdminCasesSearch["view"]>;
}) {
  const previewSnapshot = resolvePreviewSnapshot({
    mode: args.mode,
    preview: args.preview,
  });
  const previewModel = usePreviewTaskWorkspaceViewModel({
    activeDraftIssueScope: args.activeDraftIssueScope,
    preview: previewSnapshot,
    search: args.search,
  });
  const liveModel = useLiveTaskWorkspaceViewModel({
    live: args.live,
    search: args.search,
  });

  const sharedModel = useSharedTaskWorkspaceViewModel({
    filteredLiveRows: liveModel.filteredLiveRows,
    filteredPreviewRows: previewModel.filteredPreviewRows,
    live: args.live,
    mode: args.mode,
    participantSearch: args.participantSearch,
    participants: args.participants,
    previewCurrentRaterOptions: previewModel.previewCurrentRaterOptions,
    previewRaterOptions: previewModel.previewRaterOptions,
    previewRaterSummaries: previewModel.previewRaterSummaries,
    raters: args.raters,
    search: args.search,
    selectableBlocks: args.selectableBlocks,
    selectedBlock: args.selectedBlock,
    view: args.view,
  });

  const selectedTaskState = useMemo(
    () =>
      buildSelectedTaskState({
        filteredLiveRows: liveModel.filteredLiveRows,
        filteredPreviewRows: previewModel.filteredPreviewRows,
        live: args.live,
        mode: args.mode,
        previewRaterSummaries: previewModel.previewRaterSummaries,
        search: args.search,
        selectedTaskDetail: args.selectedTaskDetail,
        view: args.view,
      }),
    [
      args.live,
      args.mode,
      args.search,
      args.selectedTaskDetail,
      args.view,
      liveModel.filteredLiveRows,
      previewModel.filteredPreviewRows,
      previewModel.previewRaterSummaries,
    ],
  );

  return {
    ...liveModel,
    ...previewModel,
    ...sharedModel,
    ...selectedTaskState,
  };
}
