import { useQuery } from "@tanstack/react-query";

import { queryKeys } from "../../../api/queryKeys";
import { listAdminWorkspaceTasks } from "../../../api/admin";
import type {
  AdminWorkspaceTaskListParams,
  AdminWorkspaceTaskListResponse,
} from "../../../api/admin";
import {
  adminTaskWorkspaceLiveSearch,
  type AdminCasesSearch,
} from "../workspace";
import { TABLE_PAGE_SIZE } from "../adminPageHelpers";
import { queryHasHardError } from "./taskWorkspaceQueryState";

export type LiveTaskWorkspaceSurface =
  | {
      data: null;
      errorMessage: null;
      isRefreshing: false;
      retry: () => Promise<unknown>;
      state: "idle" | "loading";
    }
  | {
      data: null;
      errorMessage: string;
      isRefreshing: false;
      retry: () => Promise<unknown>;
      state: "error";
    }
  | {
      data: AdminWorkspaceTaskListResponse;
      errorMessage: null;
      isRefreshing: boolean;
      retry: () => Promise<unknown>;
      state: "ready";
    }
  | {
      data: AdminWorkspaceTaskListResponse;
      errorMessage: string;
      isRefreshing: false;
      retry: () => Promise<unknown>;
      state: "stale";
    };

function liveTaskWorkspaceSurface(args: {
  mode: NonNullable<AdminCasesSearch["mode"]>;
  query: {
    data?: AdminWorkspaceTaskListResponse;
    isError: boolean;
    isFetching: boolean;
    isLoading: boolean;
    refetch: () => Promise<unknown>;
  };
}): LiveTaskWorkspaceSurface {
  if (args.mode !== "live") {
    return {
      data: null,
      errorMessage: null,
      isRefreshing: false,
      retry: args.query.refetch,
      state: "idle",
    };
  }
  if (args.query.isLoading && args.query.data === undefined) {
    return {
      data: null,
      errorMessage: null,
      isRefreshing: false,
      retry: args.query.refetch,
      state: "loading",
    };
  }
  if (queryHasHardError(args.query)) {
    return {
      data: null,
      errorMessage: "Unable to load live tasks.",
      isRefreshing: false,
      retry: args.query.refetch,
      state: "error",
    };
  }
  if (args.query.isError && args.query.data !== undefined) {
    return {
      data: args.query.data,
      errorMessage: "Unable to refresh live tasks.",
      isRefreshing: false,
      retry: args.query.refetch,
      state: "stale",
    };
  }
  if (args.query.data !== undefined) {
    return {
      data: args.query.data,
      errorMessage: null,
      isRefreshing: args.query.isFetching,
      retry: args.query.refetch,
      state: "ready",
    };
  }
  return {
    data: null,
    errorMessage: null,
    isRefreshing: false,
    retry: args.query.refetch,
    state: "loading",
  };
}

export function useAdminTaskWorkspaceQueries(args: {
  mode: NonNullable<AdminCasesSearch["mode"]>;
  resolvedBlockId?: string;
  search: AdminCasesSearch;
}) {
  const liveSearch = adminTaskWorkspaceLiveSearch({
    ...args.search,
    block_id: args.mode === "live" ? args.resolvedBlockId : args.search.block_id,
  });
  const { role: liveRole, ...liveSearchWithoutRole } = liveSearch;
  const liveServerSearch: AdminWorkspaceTaskListParams = {
    ...liveSearchWithoutRole,
    admin_action: liveSearch.admin_action === "multiple" ? undefined : liveSearch.admin_action,
    page: liveSearch.page ?? 1,
    page_size: TABLE_PAGE_SIZE,
    sort_key: liveSearch.sort_key ?? "locked_at",
    sort_direction: liveSearch.sort_direction ?? "desc",
  };
  if (liveRole && liveRole !== "A") {
    liveServerSearch.role = liveRole;
  }

  const liveRawQuery = useQuery({
    queryKey: queryKeys.adminWorkspace.taskList(liveServerSearch),
    queryFn: () => listAdminWorkspaceTasks(liveServerSearch),
    enabled: args.mode === "live",
  });
  const liveQuery = liveRawQuery;
  const liveSurface = liveTaskWorkspaceSurface({
    mode: args.mode,
    query: liveQuery,
  });

  return {
    liveQuery,
    liveSurface,
    liveServerSearch,
  };
}
