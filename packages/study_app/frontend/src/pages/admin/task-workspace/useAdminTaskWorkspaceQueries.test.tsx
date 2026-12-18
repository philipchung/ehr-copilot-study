import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { listAdminWorkspaceTasks } from "../../../api/admin";
import { useAdminTaskWorkspaceQueries } from "./useAdminTaskWorkspaceQueries";

const useQueryMock = vi.fn();

vi.mock("@tanstack/react-query", () => ({
  useQuery: (options: unknown) => useQueryMock(options),
}));

vi.mock("../../../api/admin", () => ({
  listAdminWorkspaceTasks: vi.fn(),
}));

describe("useAdminTaskWorkspaceQueries", () => {
  beforeEach(() => {
    useQueryMock.mockReset();
    vi.mocked(listAdminWorkspaceTasks).mockReset();
  });

  it("loads only the live task list; case detail stays owned by the workspace selection query", () => {
    useQueryMock.mockImplementation((options: { queryKey: unknown[] }) => ({
      data: undefined,
      isError: false,
      isFetching: false,
      isLoading: false,
      isSuccess: false,
      options,
      refetch: vi.fn(),
    }));

    const { result } = renderHook(() =>
      useAdminTaskWorkspaceQueries({
        mode: "live",
        resolvedBlockId: "resolved-block",
        search: {
          block_id: "route-block",
          mode: "live",
          view: "task",
          workspace: "browse",
        },
      }),
    );

    expect(result.current).toHaveProperty("liveQuery");
    expect(result.current).toHaveProperty("liveSurface");
    expect(result.current).toHaveProperty("liveServerSearch");
    expect(useQueryMock).toHaveBeenCalledTimes(1);
    const taskListOptions = useQueryMock.mock.calls[0]?.[0] as
      | { enabled?: boolean; queryKey?: unknown[] }
      | undefined;
    expect(taskListOptions?.enabled).toBe(true);
    expect(JSON.stringify(taskListOptions?.queryKey)).toContain(
      "admin-workspace-task-list",
    );
    expect(JSON.stringify(taskListOptions?.queryKey)).not.toContain(
      "admin-workspace-case-detail",
    );
    expect(result.current.liveServerSearch.block_id).toBe("resolved-block");
    expect(result.current.liveSurface.state).toBe("loading");
  });

  it("keeps the live task list enabled for all-block browse routes", async () => {
    useQueryMock.mockImplementation((options: { queryKey: unknown[] }) => ({
      data: undefined,
      isError: false,
      isFetching: false,
      isLoading: false,
      isSuccess: false,
      options,
      refetch: vi.fn(),
    }));

    renderHook(() =>
      useAdminTaskWorkspaceQueries({
        mode: "live",
        search: {
          admin_queue: "yes",
          mode: "live",
          view: "task",
          workspace: "browse",
          role: "A",
          rater_user_id: "rater-1",
          live_task_status: "task_locked",
          completion_state: "completed",
        },
      }),
    );

    const taskListCall = useQueryMock.mock.calls.find(([options]) =>
      JSON.stringify(options.queryKey).includes("admin-workspace-task-list"),
    );
    const taskListOptions = taskListCall?.[0] as
      | { enabled?: boolean; queryFn?: () => unknown; queryKey?: unknown[] }
      | undefined;
    expect(taskListOptions?.enabled).toBe(true);
    expect(taskListOptions?.queryKey?.[1]).toMatchObject({
      admin_queue: "yes",
      live_task_status: "task_locked",
    });
    expect(taskListOptions?.queryKey?.[1]).not.toHaveProperty("role");
    expect(taskListOptions?.queryKey?.[1]).not.toHaveProperty("status");

    await taskListOptions?.queryFn?.();

    expect(listAdminWorkspaceTasks).toHaveBeenCalledWith(
      expect.objectContaining({
        admin_queue: "yes",
        live_task_status: "task_locked",
      }),
    );
    expect(vi.mocked(listAdminWorkspaceTasks).mock.calls[0]?.[0]).not.toHaveProperty(
      "status",
    );
  });

  it("disables the live task list in preview mode", () => {
    useQueryMock.mockImplementation((options: { enabled?: boolean; queryKey: unknown[] }) => ({
      data: undefined,
      isError: false,
      isFetching: false,
      isLoading: false,
      isSuccess: false,
      options,
      refetch: vi.fn(),
    }));

    renderHook(() =>
      useAdminTaskWorkspaceQueries({
        mode: "preview",
        resolvedBlockId: "block-1",
        search: {
          accepted_version_id: "accepted-1",
          block_id: "block-1",
          mode: "preview",
          view: "task",
        },
      }),
    );

    const taskListOptions = useQueryMock.mock.calls[0]?.[0] as
      | { enabled?: boolean; queryKey?: unknown[] }
      | undefined;
    expect(taskListOptions?.enabled).toBe(false);
    expect(JSON.stringify(taskListOptions?.queryKey)).toContain(
      "admin-workspace-task-list",
    );
  });

  it("keeps cached live data visible when a background refresh fails", () => {
    const cachedData = {
      items: [],
      total: 0,
      page: 1,
      page_size: 50,
      summary: {
        open_count: 0,
        locked_count: 0,
        needs_reassignment_count: 0,
        overdue_count: 0,
      },
      aggregates: {
        matrix_cells: [],
        rater_summaries: [],
        task_summaries: [],
      },
      filter_options: {
        assignment_attention_states: [],
        blocks: [],
        raters: [],
        roles: [],
        statuses: [],
        task_stages: [],
      },
    };
    useQueryMock.mockImplementation((options: { queryKey: unknown[] }) => ({
      data: cachedData,
      isError: true,
      isFetching: false,
      isLoading: false,
      isSuccess: false,
      options,
      refetch: vi.fn(),
    }));

    const { result } = renderHook(() =>
      useAdminTaskWorkspaceQueries({
        mode: "live",
        resolvedBlockId: "resolved-block",
        search: {
          block_id: "route-block",
          mode: "live",
          view: "task",
          workspace: "browse",
        },
      }),
    );

    expect(result.current.liveSurface).toMatchObject({
      data: cachedData,
      errorMessage: "Unable to refresh live tasks.",
      isRefreshing: false,
      state: "stale",
    });
  });

  it("reports a hard live error only when no cached data is available", () => {
    useQueryMock.mockImplementation((options: { queryKey: unknown[] }) => ({
      data: undefined,
      isError: true,
      isFetching: false,
      isLoading: false,
      isSuccess: false,
      options,
      refetch: vi.fn(),
    }));

    const { result } = renderHook(() =>
      useAdminTaskWorkspaceQueries({
        mode: "live",
        resolvedBlockId: "resolved-block",
        search: {
          block_id: "route-block",
          mode: "live",
          view: "task",
          workspace: "browse",
        },
      }),
    );

    expect(result.current.liveSurface).toMatchObject({
      data: null,
      errorMessage: "Unable to load live tasks.",
      isRefreshing: false,
      state: "error",
    });
  });
});
