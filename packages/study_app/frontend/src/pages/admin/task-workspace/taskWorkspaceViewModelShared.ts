import { useMemo } from "react";

import type {
  ActiveRaterOption,
  AdminWorkspaceTaskDetail,
  AdminWorkspaceTaskListResponse,
  BlockSummary,
  CaseParticipantsResponse,
} from "../../../api/admin";
import type { AdminCasesSearch } from "../workspace";
import {
  formatBlockRange,
  humanizeAdminBlockPhase,
  humanizeTaskStatus,
  roleLabel,
} from "../../../pageUtils";
import { countedTerm } from "../../../studyTerminology";
import { humanizeAdminActionStatus, TABLE_PAGE_SIZE } from "../adminPageHelpers";
import {
  type AssignmentFilterEntry,
  NEEDS_ASSIGNMENT_PREVIEW_LABEL,
  UNASSIGNED_PREVIEW_RATER_FILTER,
  humanizeAssignmentAttentionState,
  humanizePreviewChangeValue,
  humanizePreviewStatus,
  humanizeSubmittedStateLabel,
  humanizeSubsetStateLabel,
  liveTaskAssigneeDisplayName,
  liveTaskAssigneeUserId,
  liveTaskId,
  liveTaskStatus,
  matchesFocusedLiveTask,
  previewAssigneeBucketLabel,
  previewAssigneeBucketUserId,
  previewAssigneeDisplayLabel,
  previewChangeValue,
  previewDisplayTaskId,
  previewFocusTaskId,
  subsetStateValue,
} from "./derivedData";
import type {
  FilterOption,
  LiveTaskItem,
  PreviewRaterSummary,
  PreviewTaskRow,
  SelectedSliceItem,
  TaskWorkspaceRole,
} from "./taskWorkspaceTypes";
import { isTaskWorkspaceRole } from "./taskWorkspaceTypes";

export type BlockPickerGroup = {
  key: string;
  title: string;
  description: string;
  blocks: BlockSummary[];
};

export function buildPreviewRaterOptions(
  rows: PreviewTaskRow[],
  config: { planned: boolean },
): FilterOption[] {
  const labels = new Map<string, string>();
  for (const row of rows) {
    const userId = previewAssigneeBucketUserId(row, config);
    const label = previewAssigneeBucketLabel(row, config);
    if (userId && label) {
      labels.set(userId, label);
    }
  }
  const unassigned = labels.get(UNASSIGNED_PREVIEW_RATER_FILTER);
  labels.delete(UNASSIGNED_PREVIEW_RATER_FILTER);
  const options = Array.from(labels.entries())
    .sort((left, right) => left[1].localeCompare(right[1]))
    .map(([value, label]) => ({ value, label }));
  if (unassigned) {
    options.push({ value: UNASSIGNED_PREVIEW_RATER_FILTER, label: unassigned });
  }
  return options;
}

export function useAvailableParticipantRaters(args: {
  participantSearch: string;
  participants: CaseParticipantsResponse | undefined;
  raters: ActiveRaterOption[] | undefined;
}) {
  const activeParticipantIds = useMemo(
    () => new Set((args.participants?.participants ?? []).map((participant) => participant.user_id)),
    [args.participants?.participants],
  );
  return useMemo(() => {
    const query = args.participantSearch.trim().toLowerCase();
    return (args.raters ?? [])
      .filter((rater) => !activeParticipantIds.has(rater.id))
      .filter((rater) => {
        if (!query) {
          return true;
        }
        return [rater.display_name, rater.username].some((value) =>
          value.toLowerCase().includes(query),
        );
      });
  }, [activeParticipantIds, args.participantSearch, args.raters]);
}

export function buildBlockPickerGroups(selectableBlocks: BlockSummary[]): BlockPickerGroup[] {
  return [
    {
      key: "phase-1",
      title: "Phase 1 - Anes-A Window",
      description:
        "Blocks in the Anes-A collection window. Intake may be open or paused while downstream evaluator work remains in the Assignment Planner only.",
      blocks: selectableBlocks.filter((block) => block.phase === "phase_1_active"),
    },
    {
      key: "phase-2-queue",
      title: "Phase 2 - Queue",
      description:
        "Blocks whose Anes-A window has ended and whose evaluator assignments remain in the queue and can be recomputed in the Assignment Planner.",
      blocks: selectableBlocks.filter((block) => block.phase === "phase_2_queue"),
    },
    {
      key: "phase-2-active",
      title: "Phase 2 - Active",
      description: "Blocks with live evaluator assignments currently underway.",
      blocks: selectableBlocks.filter((block) => block.phase === "phase_2_active"),
    },
    {
      key: "complete",
      title: "Complete",
      description: "Historical blocks whose Phase 2 work is complete.",
      blocks: selectableBlocks.filter((block) => block.phase === "complete"),
    },
  ];
}

export function buildActiveFilterEntries(args: {
  live: AdminWorkspaceTaskListResponse;
  previewCurrentRaterOptions: FilterOption[];
  previewRaterOptions: FilterOption[];
  search: AdminCasesSearch;
  mode: NonNullable<AdminCasesSearch["mode"]>;
}): AssignmentFilterEntry[] {
  return [
    args.search.case_id
      ? {
          key: "case_id",
          display: `Case focus: ${args.search.case_id}`,
          clear: { case_id: undefined },
        }
      : null,
    args.search.role
      ? {
          key: "role",
          display: `Task: ${roleLabel(args.search.role)}`,
          clear: { role: undefined },
        }
      : null,
    args.search.admin_action
      ? {
          key: "admin_action",
          display: `Admin action: ${humanizeAdminActionStatus(args.search.admin_action)}`,
          clear: { admin_action: undefined },
        }
      : null,
    args.search.admin_queue
      ? {
          key: "admin_queue",
          display:
            args.search.admin_queue === "yes"
              ? "Admin queue: In queue"
              : "Admin queue: Not in queue",
          clear: { admin_queue: undefined },
        }
      : null,
    args.search.rater_user_id
      ? {
          key: "rater_user_id",
          display: `Evaluator: ${
            args.search.rater_user_id === UNASSIGNED_PREVIEW_RATER_FILTER
              ? args.mode === "preview"
                ? NEEDS_ASSIGNMENT_PREVIEW_LABEL
                : "Unassigned"
              : args.live.filter_options.raters.find(
                    (option) => option.value === args.search.rater_user_id,
                  )?.label ??
                args.previewRaterOptions.find(
                  (option) => option.value === args.search.rater_user_id,
                )?.label ??
                args.search.rater_user_id
          }`,
          clear: { rater_user_id: undefined },
        }
      : null,
    args.search.current_rater_user_id
      ? {
          key: "current_rater_user_id",
          display: `Current evaluator: ${
            args.search.current_rater_user_id === UNASSIGNED_PREVIEW_RATER_FILTER
              ? NEEDS_ASSIGNMENT_PREVIEW_LABEL
              : args.previewCurrentRaterOptions.find(
                    (option) => option.value === args.search.current_rater_user_id,
                  )?.label ?? args.search.current_rater_user_id
          }`,
          clear: { current_rater_user_id: undefined },
        }
      : null,
    args.mode === "live" && args.search.live_task_status
      ? {
          key: "live_task_status",
          display: `Status: ${humanizeTaskStatus(args.search.live_task_status)}`,
          clear: { live_task_status: undefined },
        }
      : null,
    args.mode === "preview" && args.search.status
      ? {
          key: "status",
          display: `Status: ${humanizePreviewStatus(args.search.status)}`,
          clear: { status: undefined },
        }
      : null,
    args.search.completion_state
      ? {
          key: "completion_state",
          display: `Completion: ${
            args.search.completion_state === "completed" ? "Completed" : "Pending"
          }`,
          clear: { completion_state: undefined },
        }
      : null,
    args.search.assignment_attention_state
      ? {
          key: "assignment_attention_state",
          display: `Assignment attention: ${humanizeAssignmentAttentionState(args.search.assignment_attention_state)}`,
          clear: { assignment_attention_state: undefined },
        }
      : null,
    args.search.specialty
      ? {
          key: "specialty",
          display: `Specialty: ${args.search.specialty}`,
          clear: { specialty: undefined },
        }
      : null,
    args.search.procedure_query
      ? {
          key: "procedure_query",
          display: `Procedure: ${args.search.procedure_query}`,
          clear: { procedure_query: undefined },
        }
      : null,
    args.search.procedure_date
      ? {
          key: "procedure_date",
          display: `Date: ${args.search.procedure_date}`,
          clear: { procedure_date: undefined },
        }
      : null,
    args.search.candidate_count
      ? {
          key: "candidate_count",
          display: `Candidates: ${args.search.candidate_count}`,
          clear: { candidate_count: undefined },
        }
      : null,
    args.search.subset_state
      ? {
          key: "subset_state",
          display: `Subset: ${humanizeSubsetStateLabel(args.search.subset_state)}`,
          clear: { subset_state: undefined },
        }
      : null,
    args.search.change
      ? {
          key: "change",
          display: `Change: ${humanizePreviewChangeValue(args.search.change)}`,
          clear: { change: undefined },
        }
      : null,
    args.search.task_stage
      ? {
          key: "task_stage",
          display: `Stage: ${
            args.live.filter_options.task_stages.find(
              (option) => option.value === args.search.task_stage,
            )?.label ?? args.search.task_stage
          }`,
          clear: { task_stage: undefined },
        }
      : null,
    args.search.due_state
      ? {
          key: "due_state",
          display: `Due: ${
            args.search.due_state === "overdue"
              ? "Overdue"
              : args.search.due_state === "scheduled"
                ? "Scheduled"
                : "No due date"
          }`,
          clear: { due_state: undefined },
        }
      : null,
    args.search.submitted_state
      ? {
          key: "submitted_state",
          display: `Submitted: ${humanizeSubmittedStateLabel(args.search.submitted_state)}`,
          clear: { submitted_state: undefined },
        }
      : null,
    args.search.changed_only
      ? {
          key: "changed_only",
          display: "Changed only",
          clear: { changed_only: undefined },
        }
      : null,
    args.search.unassignable_only
      ? {
          key: "unassignable_only",
          display: "Unassignable only",
          clear: { unassignable_only: undefined },
        }
      : null,
  ].filter(Boolean) as AssignmentFilterEntry[];
}

export function buildSelectedTaskState(args: {
  filteredLiveRows: LiveTaskItem[];
  filteredPreviewRows: PreviewTaskRow[];
  live: AdminWorkspaceTaskListResponse;
  mode: NonNullable<AdminCasesSearch["mode"]>;
  previewRaterSummaries: PreviewRaterSummary[];
  search: AdminCasesSearch;
  selectedTaskDetail?: AdminWorkspaceTaskDetail | null;
  view: NonNullable<AdminCasesSearch["view"]>;
}) {
  const selectedPreviewRow =
    args.mode === "preview"
      ? args.filteredPreviewRows.find((row) => {
          const selectedTaskId = previewFocusTaskId(row);
          if (args.search.focus_task_id && selectedTaskId !== args.search.focus_task_id) {
            return false;
          }
          if (args.search.focus_case_id && row.case_id !== args.search.focus_case_id) {
            return false;
          }
          if (args.search.focus_role && row.role !== args.search.focus_role) {
            return false;
          }
          return Boolean(args.search.focus_case_id || args.search.focus_task_id);
        }) ?? null
      : null;

  const matchedLiveTaskForPreview =
    args.mode === "preview" && selectedPreviewRow
      ? args.filteredLiveRows.find((task) => {
          if (
            selectedPreviewRow.task_id &&
            task.current?.task_id === selectedPreviewRow.task_id
          ) {
            return true;
          }
          return (
            task.case_id === selectedPreviewRow.case_id &&
            task.role === selectedPreviewRow.role
          );
        }) ?? null
      : null;
  const focusedLiveRowIndex =
    args.mode === "live"
      ? args.filteredLiveRows.findIndex((task) => matchesFocusedLiveTask(task, args.search))
      : -1;
  const focusedLivePage =
    focusedLiveRowIndex >= 0 ? Math.floor(focusedLiveRowIndex / TABLE_PAGE_SIZE) + 1 : null;
  const selectedLiveTask =
    args.mode === "live"
      ? focusedLiveRowIndex >= 0
        ? args.filteredLiveRows[focusedLiveRowIndex] ?? null
        : null
      : matchedLiveTaskForPreview;

  const selectedInspectorRole =
    args.search.focus_role ??
    (isTaskWorkspaceRole(selectedLiveTask?.role)
      ? selectedLiveTask.role
      : isTaskWorkspaceRole(selectedPreviewRow?.role)
        ? selectedPreviewRow.role
        : isTaskWorkspaceRole(args.selectedTaskDetail?.role)
          ? args.selectedTaskDetail.role
          : undefined);
  const selectedFocus = {
    caseId:
      args.search.focus_case_id ??
      args.selectedTaskDetail?.case?.case_id ??
      selectedLiveTask?.case_id ??
      selectedPreviewRow?.case_id ??
      null,
    hasSliceFocus:
      (args.view === "matrix" || args.view === "rater") &&
      Boolean(args.search.focus_rater_user_id),
    hasTaskFocus: Boolean(args.search.focus_case_id || args.search.focus_task_id),
    raterUserId: args.search.focus_rater_user_id ?? null,
    role: selectedInspectorRole,
    taskId:
      args.search.focus_task_id ??
      selectedLiveTask?.current?.task_id ??
      selectedPreviewRow?.task_id ??
      null,
  };

  const selectedPreviewSliceRows =
    args.view === "matrix" || args.view === "rater"
      ? args.filteredPreviewRows.filter((row) => {
          if (
            args.search.focus_rater_user_id &&
            previewAssigneeBucketUserId(row, { planned: true }) !== args.search.focus_rater_user_id
          ) {
            return false;
          }
          if (args.view === "matrix" && args.search.focus_role && row.role !== args.search.focus_role) {
            return false;
          }
          return Boolean(args.search.focus_rater_user_id);
        })
      : [];

  const selectedLiveSliceRows =
    args.view === "matrix" || args.view === "rater"
      ? args.filteredLiveRows.filter((task) => {
          if (
            args.search.focus_rater_user_id &&
            (liveTaskAssigneeUserId(task) ?? UNASSIGNED_PREVIEW_RATER_FILTER) !==
              args.search.focus_rater_user_id
          ) {
            return false;
          }
          if (args.view === "matrix" && args.search.focus_role && task.role !== args.search.focus_role) {
            return false;
          }
          return Boolean(args.search.focus_rater_user_id);
        })
      : [];

  const selectedSliceCount =
    args.mode === "preview" ? selectedPreviewSliceRows.length : selectedLiveSliceRows.length;
  const selectedSliceLabel =
    args.view === "matrix"
      ? args.search.focus_rater_user_id && args.search.focus_role
        ? `${roleLabel(args.search.focus_role)} · ${
            args.search.focus_rater_user_id === UNASSIGNED_PREVIEW_RATER_FILTER
              ? args.mode === "preview"
                ? NEEDS_ASSIGNMENT_PREVIEW_LABEL
                : "Unassigned"
              : args.mode === "preview"
                ? args.previewRaterSummaries.find(
                    (item) => item.userId === args.search.focus_rater_user_id,
                  )?.label ?? args.search.focus_rater_user_id
                : args.live.aggregates.rater_summaries.find(
                    (item) => item.user_id === args.search.focus_rater_user_id,
                  )?.display_name ?? args.search.focus_rater_user_id
          }`
        : null
      : args.search.focus_rater_user_id
        ? args.mode === "preview"
          ? args.previewRaterSummaries.find(
              (item) => item.userId === args.search.focus_rater_user_id,
            )?.label ?? args.search.focus_rater_user_id
          : args.live.aggregates.rater_summaries.find(
              (item) => item.user_id === args.search.focus_rater_user_id,
            )?.display_name ?? args.search.focus_rater_user_id
        : null;

  const selectedSliceItems: SelectedSliceItem[] =
    args.mode === "preview"
      ? selectedPreviewSliceRows.map((row) => ({
          rowKey: previewFocusTaskId(row),
          caseId: row.case_id,
          caseDisplayName: row.case_display_name,
          caseLabel: row.case_id,
          role: row.role as TaskWorkspaceRole,
          statusLabel: humanizePreviewStatus(row.status),
          assigneeLabel: previewAssigneeDisplayLabel(row, { planned: true }),
          taskId: previewFocusTaskId(row),
          displayTaskId: previewDisplayTaskId(row),
        }))
      : selectedLiveSliceRows.map((row) => ({
          rowKey: liveTaskId(row),
          caseId: row.case_id,
          caseDisplayName: row.case_display_name,
          caseLabel: row.case_id,
          role: row.role as TaskWorkspaceRole,
          statusLabel: humanizeTaskStatus(String(liveTaskStatus(row))),
          assigneeLabel: liveTaskAssigneeDisplayName(row) ?? "Unassigned",
          taskId: liveTaskId(row),
          displayTaskId: liveTaskId(row),
        }));

  return {
    focusedLivePage,
    selectedInspectorRole,
    selectedFocus,
    selectedLiveTask,
    selectedPreviewRow,
    selectedSliceCount,
    selectedSliceItems,
    selectedSliceLabel,
  };
}

export function useSharedTaskWorkspaceViewModel(args: {
  filteredLiveRows: LiveTaskItem[];
  filteredPreviewRows: PreviewTaskRow[];
  live: AdminWorkspaceTaskListResponse;
  mode: NonNullable<AdminCasesSearch["mode"]>;
  participantSearch: string;
  participants: CaseParticipantsResponse | undefined;
  previewCurrentRaterOptions: FilterOption[];
  previewRaterOptions: FilterOption[];
  previewRaterSummaries: PreviewRaterSummary[];
  raters: ActiveRaterOption[] | undefined;
  search: AdminCasesSearch;
  selectableBlocks: BlockSummary[];
  selectedBlock: BlockSummary | null;
  view: NonNullable<AdminCasesSearch["view"]>;
}) {
  const availableParticipantRaters = useAvailableParticipantRaters({
    participantSearch: args.participantSearch,
    participants: args.participants,
    raters: args.raters,
  });
  const selectedBlockLabel = args.selectedBlock?.display_label ?? "No block selected";
  const selectedBlockRange = args.selectedBlock
    ? formatBlockRange(args.selectedBlock.start_at, args.selectedBlock.end_at)
    : "—";
  const selectedBlockStatusLabel = humanizeAdminBlockPhase({
    phase: args.selectedBlock?.phase,
  });
  const blockPickerGroups = useMemo(
    () => buildBlockPickerGroups(args.selectableBlocks),
    [args.selectableBlocks],
  );

  const hasActiveFilters = Boolean(
    args.search.case_id ||
      args.search.rater_user_id ||
      args.search.current_rater_user_id ||
      args.search.role ||
      args.search.status ||
      args.search.live_task_status ||
      args.search.completion_state ||
      args.search.assignment_attention_state ||
      args.search.admin_action ||
      args.search.specialty ||
      args.search.procedure_query ||
      args.search.procedure_date ||
      args.search.candidate_count ||
      args.search.subset_state ||
      args.search.change ||
      args.search.task_stage ||
      args.search.due_state ||
      args.search.submitted_state ||
      args.search.changed_only ||
      args.search.unassignable_only,
  );

  const activeFilterEntries = useMemo(
    () =>
      buildActiveFilterEntries({
        live: args.live,
        previewCurrentRaterOptions: args.previewCurrentRaterOptions,
        previewRaterOptions: args.previewRaterOptions,
        search: args.search,
        mode: args.mode,
      }),
    [
      args.live,
      args.mode,
      args.previewCurrentRaterOptions,
      args.previewRaterOptions,
      args.search,
    ],
  );

  const assignmentSourceRows =
    args.mode === "preview" ? args.filteredPreviewRows : args.filteredLiveRows;
  const assignmentCaseIds = new Set(assignmentSourceRows.map((row) => row.case_id));
  const assignmentSubsetCaseIds = new Set(
    assignmentSourceRows
      .filter((row) => "subset_selected" in row && row.subset_selected === true)
      .map((row) => row.case_id),
  );

  return {
    activeFilterEntries,
    assignmentSubsetCases: assignmentSubsetCaseIds.size,
    assignmentTotalCases: assignmentCaseIds.size,
    availableParticipantRaters,
    blockPickerGroups,
    hasActiveFilters,
    selectedBlockLabel,
    selectedBlockRange,
    selectedBlockStatusLabel,
  };
}
