import { useEffect, useRef, useState } from "react";

import type { AdminCasesSearch } from "../workspace";
import type { AdminWorkspaceTaskDetail } from "../../../api/admin";
import {
  type NavigateToWorkspace,
  liveTaskId,
  previewFocusTaskId,
} from "./derivedData";
import type { LiveTaskItem, PreviewTaskRow, TaskWorkspaceRole } from "./taskWorkspaceTypes";

export function useAdminTaskWorkspaceNavigation(args: {
  filteredPreviewRows: PreviewTaskRow[];
  filteredLiveRows: LiveTaskItem[];
  liveCurrentPage: number;
  mode: NonNullable<AdminCasesSearch["mode"]>;
  navigateToWorkspace: NavigateToWorkspace;
  search: AdminCasesSearch;
  selectionReady: boolean;
  selectedLiveTask: LiveTaskItem | null;
  selectedPreviewRow: PreviewTaskRow | null;
  selectedTaskDetail?: AdminWorkspaceTaskDetail | null;
  visibleLiveRows: LiveTaskItem[];
}) {
  const [highlightedRowKey, setHighlightedRowKey] = useState<string | null>(null);
  const rowRefs = useRef<Record<string, HTMLElement | null>>({});
  const {
    filteredPreviewRows,
    mode,
    navigateToWorkspace,
    search,
    selectionReady,
    selectedLiveTask,
    selectedPreviewRow,
    selectedTaskDetail,
    visibleLiveRows,
  } = args;

  const toggleFocusedTask = (task: {
    caseId: string;
    role?: TaskWorkspaceRole;
    taskId?: string | null;
  }) =>
    void navigateToWorkspace((current) => {
      const nextTaskId = task.taskId ?? undefined;
      const isSameSelection =
        current.focus_case_id === task.caseId &&
        current.focus_role === task.role &&
        current.focus_task_id === nextTaskId;
      return {
        ...current,
        focus_case_id: isSameSelection ? undefined : task.caseId,
        focus_role: isSameSelection ? undefined : task.role,
        focus_task_id: isSameSelection ? undefined : nextTaskId,
      };
    });

  const selectSummarySlice = (slice: { raterUserId: string; role?: TaskWorkspaceRole }) =>
    void navigateToWorkspace((current) => {
      const sameSelection =
        current.focus_rater_user_id === slice.raterUserId &&
        current.focus_role === slice.role &&
        !current.focus_case_id &&
        !current.focus_task_id;
      return {
        ...current,
        focus_rater_user_id: sameSelection ? undefined : slice.raterUserId,
        focus_role: sameSelection ? undefined : slice.role,
        focus_case_id: undefined,
        focus_task_id: undefined,
        page: 1,
      };
    });

  const clearFocusedSlice = () =>
    void navigateToWorkspace(
      (current) => ({ ...current, focus_rater_user_id: undefined, focus_role: undefined }),
      true,
    );

  const openSelectedSliceByTask = () => {
    if (!search.focus_rater_user_id) {
      return;
    }
    void navigateToWorkspace(
      (current) => ({
        ...current,
        view: "task",
        rater_user_id: current.focus_rater_user_id,
        role: current.focus_role,
        focus_rater_user_id: undefined,
        focus_case_id: undefined,
        focus_task_id: undefined,
        page: 1,
      }),
      true,
    );
  };

  const clearFocusedTask = () =>
    void navigateToWorkspace(
      (current) => ({
        ...current,
        focus_case_id: undefined,
        focus_role: current.focus_rater_user_id ? current.focus_role : undefined,
        focus_task_id: undefined,
      }),
      true,
    );

  useEffect(() => {
    if (!selectionReady || !search.focus_case_id || search.focus_task_id) {
      return;
    }
    if (mode === "live") {
      return;
    }
    if (mode === "preview" && selectedPreviewRow) {
      return;
    }
    void navigateToWorkspace(
      (current) => ({
        ...current,
        focus_case_id: undefined,
        focus_role: current.focus_rater_user_id ? current.focus_role : undefined,
        focus_task_id: undefined,
      }),
      true,
    );
  }, [
    mode,
    navigateToWorkspace,
    search.focus_case_id,
    search.focus_task_id,
    selectionReady,
    selectedLiveTask,
    selectedPreviewRow,
  ]);

  useEffect(() => {
    if (
      mode === "live" &&
      search.focus_task_id &&
      selectedTaskDetail &&
      (search.focus_case_id !== selectedTaskDetail.case.case_id ||
        search.focus_role !== selectedTaskDetail.role)
    ) {
      void navigateToWorkspace(
        (current) => ({
          ...current,
          focus_case_id: selectedTaskDetail.case.case_id,
          focus_role: selectedTaskDetail.role,
        }),
        true,
      );
      return;
    }
    if (search.focus_case_id || !search.focus_task_id) {
      return;
    }
    if (mode === "live" && selectedLiveTask) {
      void navigateToWorkspace(
        (current) => ({
          ...current,
          focus_case_id: selectedLiveTask.case_id,
          focus_role: current.focus_role ?? selectedLiveTask.role,
        }),
        true,
      );
      return;
    }
    if (mode === "preview" && selectedPreviewRow) {
      void navigateToWorkspace(
        (current) => ({
          ...current,
          focus_case_id: selectedPreviewRow.case_id,
          focus_role: current.focus_role ?? selectedPreviewRow.role ?? undefined,
        }),
        true,
      );
    }
  }, [
    mode,
    navigateToWorkspace,
    search.focus_case_id,
    search.focus_role,
    search.focus_task_id,
    selectedLiveTask,
    selectedPreviewRow,
    selectedTaskDetail,
  ]);

  useEffect(() => {
    if (!search.case_id) {
      return;
    }
    let rowKey: string | null = null;
    if (mode === "live") {
      const targetRow = visibleLiveRows.find(
        (task) =>
          task.case_id === search.case_id &&
          (!search.role || task.role === search.role),
      );
      if (targetRow) {
        rowKey = `live:${liveTaskId(targetRow)}`;
      }
    } else {
      const targetRow = filteredPreviewRows.find(
        (row) => row.case_id === search.case_id && (!search.role || row.role === search.role),
      );
      if (targetRow) {
        rowKey = `preview:${previewFocusTaskId(targetRow)}`;
      }
    }
    if (!rowKey) {
      return;
    }
    const row = rowRefs.current[rowKey];
    if (!row) {
      return;
    }
    row.scrollIntoView({ block: "center", behavior: "smooth" });
    setHighlightedRowKey(rowKey);
    const clearHighlight = window.setTimeout(() => {
      setHighlightedRowKey((current) => (current === rowKey ? null : current));
    }, 2800);
    return () => window.clearTimeout(clearHighlight);
  }, [
    filteredPreviewRows,
    mode,
    search.case_id,
    search.role,
    visibleLiveRows,
  ]);

  useEffect(() => {
    if (!search.focus_case_id && !search.focus_task_id) {
      return;
    }
    let rowKey: string | null = null;
    if (mode === "live") {
      if (selectedLiveTask) {
        rowKey = `live:${liveTaskId(selectedLiveTask)}`;
      }
    } else {
      const row =
        filteredPreviewRows.find(
          (item) => previewFocusTaskId(item) === search.focus_task_id,
        ) ??
        filteredPreviewRows.find(
          (item) =>
            item.case_id === search.focus_case_id &&
            (!search.focus_role || item.role === search.focus_role),
        );
      if (row) {
        rowKey = `preview:${previewFocusTaskId(row)}`;
      }
    }
    if (!rowKey) {
      return;
    }
    const row = rowRefs.current[rowKey];
    if (!row) {
      return;
    }
    row.scrollIntoView({ block: "center", behavior: "smooth" });
    setHighlightedRowKey(rowKey);
    const clearHighlight = window.setTimeout(() => {
      setHighlightedRowKey((current) => (current === rowKey ? null : current));
    }, 2800);
    return () => window.clearTimeout(clearHighlight);
  }, [
    filteredPreviewRows,
    mode,
    search.focus_case_id,
    search.focus_role,
    search.focus_task_id,
    selectedLiveTask,
  ]);

  return {
    clearFocusedSlice,
    clearFocusedTask,
    highlightedRowKey,
    openSelectedSliceByTask,
    rowRefs,
    selectSummarySlice,
    toggleFocusedTask,
  };
}
