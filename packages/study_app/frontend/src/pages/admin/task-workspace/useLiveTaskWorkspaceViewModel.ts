import { useMemo } from "react";

import type { AdminWorkspaceTaskListResponse } from "../../../api/admin";
import type { AdminCasesSearch } from "../workspace";
import { liveTaskNeedsAdminAction } from "./taskWorkspaceCapabilities";

export function useLiveTaskWorkspaceViewModel(args: {
  live: AdminWorkspaceTaskListResponse;
  search: AdminCasesSearch;
}) {
  const { live } = args;
  const liveStepOptions = useMemo(
    () => live.filter_options.task_stages ?? [],
    [live.filter_options.task_stages],
  );

  const filteredLiveRows = live.items;
  const livePageSize = Math.max(1, live.page_size);
  const liveTotalCount = live.total;
  const livePageCount = Math.max(1, Math.ceil(liveTotalCount / livePageSize));
  const liveCurrentPage = Math.min(Math.max(1, live.page), livePageCount);
  const visibleLiveRows = filteredLiveRows;
  const blockInterventionCount = live.items.filter(liveTaskNeedsAdminAction).length;

  return {
    blockInterventionCount,
    filteredLiveRows,
    liveCurrentPage,
    livePageCount,
    livePageSize,
    liveStepOptions,
    liveTotalCount,
    visibleLiveRows,
  };
}
