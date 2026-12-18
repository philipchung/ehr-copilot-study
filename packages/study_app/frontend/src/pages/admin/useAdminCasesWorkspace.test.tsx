import { act, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type {
  AdminDashboardSummary,
  AdminAssignmentPlan,
  BlockSummary,
} from "../../api/admin";
import { queryKeys } from "../../api/queryKeys";
import { createDeferred } from "../../test/async";
import { createTestQueryClient } from "../../test/queryClient";
import { renderHookWithQueryClient } from "../../test/render";
import { useAdminCasesWorkspaceState } from "./useAdminCasesWorkspace";
import type { AdminAssignmentPlanSelectionMode } from "./workspace/searchState";

const ADMIN_CASES_SESSION_STORAGE_KEY = "study-app:admin-workspace:v10:cases";

const navigateMock = vi.fn().mockResolvedValue(undefined);
const useProtectedPageMock = vi.fn();
const listBlocksMock = vi.fn();
const getAdminDashboardMock = vi.fn();
const getAdminAssignmentPlanMock = vi.fn();
const getAdminWorkspaceCaseDetailMock = vi.fn();
const getAdminWorkspaceTaskDetailMock = vi.fn();
const ensureAdminAssignmentPlanWorkingDraftMock = vi.fn();

let currentSearch: Record<string, unknown> = {};

vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => navigateMock,
  useSearch: () => currentSearch,
}));

vi.mock("../../hooks/useProtectedPage", () => ({
  useProtectedPage: () => useProtectedPageMock(),
}));

vi.mock("../../api/admin", async () => {
  const actual =
    await vi.importActual<typeof import("../../api/admin")>("../../api/admin");
  return {
    ...actual,
    ensureAdminAssignmentPlanWorkingDraft: (...args: unknown[]) =>
      ensureAdminAssignmentPlanWorkingDraftMock(...args),
    listBlocks: (...args: unknown[]) => listBlocksMock(...args),
    getAdminDashboard: (...args: unknown[]) => getAdminDashboardMock(...args),
    getAdminAssignmentPlan: (...args: unknown[]) =>
      getAdminAssignmentPlanMock(...args),
    getAdminWorkspaceCaseDetail: (...args: unknown[]) =>
      getAdminWorkspaceCaseDetailMock(...args),
    getAdminWorkspaceTaskDetail: (...args: unknown[]) =>
      getAdminWorkspaceTaskDetailMock(...args),
  };
});

function makeBlock(overrides: Partial<BlockSummary>): BlockSummary {
  return {
    accepted_version_count: 0,
    block_id: "block-1",
    close_grace_minutes: 30,
    default_view_mode: "live",
    display_label: "Block 1",
    draft_view_available: false,
    end_at: "2030-03-08T23:59:00Z",
    has_unpublished_accepted_version: false,
    id: "block-uuid-1",
    latest_accepted_at: null,
    live_admin_action_counts: {
      assignment_concern_escalated: 0,
      needs_reassignment: 0,
      protocol_deviation: 0,
    },
    live_admin_intervention_count: 0,
    live_version_published_at: null,
    live_view_available: true,
    phase: "phase_1_active",
    preview_finalized_case_count: 0,
    preview_generated_at: null,
    preview_is_stale: false,
    preview_source_block_updated_at: null,
    preview_unassignable_count: 0,
    preview_warning_count: 0,
    start_at: "2030-03-02T00:00:00Z",
    ...overrides,
  } as BlockSummary;
}

function makeDashboard(
  overrides: {
    currentPhase1BlockId?: string | null;
    assignmentPreviewBlockId?: string | null;
    phase2FocusBlockId?: string | null;
  } = {},
): AdminDashboardSummary {
  return {
    completion_series: [],
    notifications: [],
    overview: {},
    phase_focus: {
      current_phase_1_block: overrides.currentPhase1BlockId
        ? { id: overrides.currentPhase1BlockId }
        : null,
      assignment_preview_block: overrides.assignmentPreviewBlockId
        ? { id: overrides.assignmentPreviewBlockId }
        : null,
      assignment_preview_status: null,
      phase_2_focus_block: overrides.phase2FocusBlockId
        ? { id: overrides.phase2FocusBlockId }
        : null,
    },
  } as unknown as AdminDashboardSummary;
}

function nextSearchFromNavigateCall(callIndex = 0) {
  const navigateArgs = navigateMock.mock.calls[callIndex]?.[0] as
    | { search?: unknown }
    | undefined;
  if (!navigateArgs?.search) {
    return {};
  }
  return typeof navigateArgs.search === "function"
    ? navigateArgs.search(currentSearch)
    : navigateArgs.search;
}

function writeCasesSessionState(args: {
  browse?: {
    casesFilters?: Record<string, unknown>;
    liveTaskFilters?: Record<string, unknown>;
  };
  plannerByBlock?: Record<
    string,
    {
      accepted_version_id?: string;
      plan_selection: AdminAssignmentPlanSelectionMode;
      previewTaskFilters?: Record<string, unknown>;
      view?: "task" | "matrix" | "rater";
    }
  >;
  shell?: Record<string, unknown>;
}) {
  const shellWorkspace =
    args.shell?.workspace === "planner" || args.shell?.mode === "preview"
      ? "planner"
      : "browse";
  const shellBlockId =
    typeof args.shell?.block_id === "string" ? args.shell.block_id : undefined;
  const shellView =
    args.shell?.view === "matrix" ||
    args.shell?.view === "rater" ||
    args.shell?.view === "task"
      ? args.shell.view
      : shellWorkspace === "planner"
        ? "task"
        : "cases";
  window.sessionStorage.setItem(
    ADMIN_CASES_SESSION_STORAGE_KEY,
    JSON.stringify({
      browse: {
        casesFilters: args.browse?.casesFilters ?? {},
        liveTaskFilters: args.browse?.liveTaskFilters ?? {},
      },
      planner: {
        byBlock: Object.fromEntries(
          Object.entries(args.plannerByBlock ?? {}).map(([blockId, value]) => [
            blockId,
            {
              acceptedVersionId: value.accepted_version_id,
              planSelection: value.plan_selection,
              previewTaskFilters: value.previewTaskFilters ?? {},
              view: value.view ?? "task",
            },
          ]),
        ),
        selectedBlockId:
          shellWorkspace === "planner" ? shellBlockId : undefined,
      },
      shell: {
        blockScope: shellBlockId
          ? { kind: "block", blockId: shellBlockId }
          : { kind: "all" },
        view: shellView,
        workspace: shellWorkspace,
      },
      version: 10,
    }),
  );
}

function makePreviewSnapshot(
  overrides: Partial<AdminAssignmentPlan> = {},
): AdminAssignmentPlan {
  return {
    accepted_versions: [],
    block: { id: "preview-block", display_label: "Preview Block" } as never,
    context: {
      accepted_version_id: null,
      block_id: "preview-block",
      mode: "preview",
      plan_selection: "working_draft",
      preview_source: "working_draft",
    },
    initialized: true,
    live_version: null,
    preview: null,
    publish_preview: {
      accepted_version_id: null,
      accepted_version_number: null,
      assign_count: 0,
      blocker_count: 0,
      blockers: [],
      change_count: 0,
      force_release_required_count: 0,
      force_release_required_task_ids: [],
      has_changes: false,
      impact_rows: [],
      issues: [],
      live_version_id: null,
      live_version_number: null,
      reassign_count: 0,
      release_count: 0,
      unassignable_count: 0,
      unchanged_count: 0,
      warning_count: 0,
      warnings: [],
    } as never,
    selected_accepted_version: null,
    task_rows: [],
    working_draft: {
      base_accepted_version_id: null,
      block_id: "preview-block",
      exclusions_json: {},
      generated_at: "2030-03-02T12:00:00Z",
      generated_by_display_name: "Admin User",
      generated_by_user_id: "admin-1",
      id: "draft-1",
      is_current_with_preview: true,
      planned_assignments_json: {},
      source_block_updated_at: null,
      source_preview_generated_at: "2030-03-02T12:00:00Z",
      source_preview_snapshot_id: "snapshot-1",
    } as never,
    ...overrides,
  } as AdminAssignmentPlan;
}

describe("useAdminCasesWorkspaceState", () => {
  beforeEach(() => {
    currentSearch = {};
    navigateMock.mockClear();
    useProtectedPageMock.mockReturnValue({
      data: {
        id: "admin-1",
        roles: ["admin"],
      },
      hasRequiredRole: true,
      isAuthenticated: true,
      isError: false,
      isForbidden: false,
      isLoading: false,
      refetch: vi.fn(),
      status: "authenticated",
    });
    listBlocksMock.mockReset();
    getAdminDashboardMock.mockReset();
    getAdminAssignmentPlanMock.mockReset();
    getAdminWorkspaceCaseDetailMock.mockReset();
    getAdminWorkspaceTaskDetailMock.mockReset();
    getAdminWorkspaceCaseDetailMock.mockImplementation((caseId: string) =>
      Promise.resolve({ id: caseId }),
    );
    getAdminWorkspaceTaskDetailMock.mockImplementation(
      (
        taskId: string | null | undefined,
        context: { case_id?: string; task_key?: string } | undefined,
      ) =>
        Promise.resolve({
          case_id: context?.case_id ?? "case-1",
          role: "B",
          task_id: taskId ?? "task-1",
          task_key: context?.task_key ?? "anes_b_evaluation",
        }),
    );
    ensureAdminAssignmentPlanWorkingDraftMock.mockReset();
    ensureAdminAssignmentPlanWorkingDraftMock.mockResolvedValue({
      status: "ok",
    });
    getAdminAssignmentPlanMock.mockResolvedValue(makePreviewSnapshot());
    window.sessionStorage.clear();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("normalizes a cold-load route to all-block Browse without waiting for dashboard focus", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      display_label: "Preview Block",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    const dashboardDeferred = createDeferred<AdminDashboardSummary>();
    listBlocksMock.mockResolvedValue([liveBlock, previewBlock]);
    getAdminDashboardMock.mockReturnValue(dashboardDeferred.promise);

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.blocks).toHaveLength(2);
    });
    expect(result.current.sharedLoading).toBe(false);
    expect(nextSearchFromNavigateCall()).toMatchObject({
      block_scope: "all",
      mode: "live",
      view: "cases",
      workspace: "browse",
    });

    await act(async () => {
      dashboardDeferred.resolve(
        makeDashboard({
          phase2FocusBlockId: previewBlock.id,
        }),
      );
      await dashboardDeferred.promise;
    });
  });

  it("does not wait for dashboard focus when the route already pins a block", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    const dashboardDeferred = createDeferred<AdminDashboardSummary>();
    currentSearch = {
      block_id: liveBlock.id,
    };
    listBlocksMock.mockResolvedValue([liveBlock]);
    getAdminDashboardMock.mockReturnValue(dashboardDeferred.promise);

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    expect(nextSearchFromNavigateCall()).toMatchObject({
      block_id: liveBlock.id,
      mode: "live",
      view: "cases",
    });
  });

  it("preserves explicit all-block browse routes instead of falling back to the dashboard focus block", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    currentSearch = {
      workspace: "browse",
      mode: "live",
      view: "task",
      rater_user_id: "rater-1",
      role: "A",
      completion_state: "completed",
      page: 1,
    };
    listBlocksMock.mockResolvedValue([liveBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: liveBlock.id,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    expect(result.current.resolvedBlockId).toBeUndefined();
    expect(result.current.selectedBlockFromList).toBeNull();
    expect(nextSearchFromNavigateCall()).toMatchObject({
      block_scope: "all",
      mode: "live",
      view: "task",
      workspace: "browse",
    });
  });

  it("treats task-filter-only explicit routes as live Browse task state", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    currentSearch = {
      due_state: "overdue",
    };
    listBlocksMock.mockResolvedValue([liveBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: liveBlock.id,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    expect(result.current.workspace).toBe("browse");
    expect(result.current.mode).toBe("live");
    expect(result.current.view).toBe("task");
    expect(result.current.search).toMatchObject({
      block_scope: "all",
      due_state: "overdue",
      mode: "live",
      view: "task",
      workspace: "browse",
    });

    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalled();
    });
    expect(nextSearchFromNavigateCall()).toMatchObject({
      block_scope: "all",
      due_state: "overdue",
      mode: "live",
      view: "task",
      workspace: "browse",
    });
  });

  it("keeps task-filter-only route intent ahead of stale Planner session state", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      display_label: "Preview Block",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      due_state: "overdue",
    };
    writeCasesSessionState({
      shell: {
        block_id: previewBlock.id,
        mode: "preview",
        view: "matrix",
        workspace: "planner",
      },
    });
    listBlocksMock.mockResolvedValue([liveBlock, previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        currentPhase1BlockId: liveBlock.id,
        phase2FocusBlockId: previewBlock.id,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    expect(result.current.workspace).toBe("browse");
    expect(result.current.mode).toBe("live");
    expect(result.current.view).toBe("task");
    expect(result.current.search).toMatchObject({
      block_scope: "all",
      due_state: "overdue",
      mode: "live",
      view: "task",
      workspace: "browse",
    });
    expect(result.current.search.block_id).toBeUndefined();
  });

  it("canonicalizes invalid Browse block routes to all-block scope without dashboard focus", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    const dashboardDeferred = createDeferred<AdminDashboardSummary>();
    currentSearch = {
      workspace: "browse",
      mode: "live",
      view: "cases",
      block_scope: "block",
      block_id: "stale-block",
      search: "CABG",
    };
    listBlocksMock.mockResolvedValue([liveBlock]);
    getAdminDashboardMock.mockReturnValue(dashboardDeferred.promise);

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    expect(result.current.resolvedBlockId).toBeUndefined();
    const normalizedSearch = nextSearchFromNavigateCall();
    expect(normalizedSearch).toMatchObject({
      block_scope: "all",
      mode: "live",
      search: "CABG",
      view: "cases",
      workspace: "browse",
    });
    expect(normalizedSearch.block_id).toBeUndefined();

    await act(async () => {
      dashboardDeferred.resolve(
        makeDashboard({
          phase2FocusBlockId: liveBlock.id,
        }),
      );
      await dashboardDeferred.promise;
    });
  });

  it("does not canonicalize block-scoped routes when block metadata fails to load", async () => {
    currentSearch = {
      workspace: "browse",
      mode: "live",
      view: "cases",
      block_scope: "block",
      block_id: "requested-block",
      search: "CABG",
    };
    listBlocksMock.mockRejectedValue(new Error("blocks unavailable"));
    getAdminDashboardMock.mockResolvedValue(makeDashboard());

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedError).toBe(true);
    });

    expect(result.current.sharedLoading).toBe(false);
    expect(result.current.search).toMatchObject({
      block_id: "requested-block",
      block_scope: "block",
      mode: "live",
      search: "CABG",
      view: "cases",
      workspace: "browse",
    });
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("does not restore or canonicalize block-scoped sessions when block metadata fails to load", async () => {
    writeCasesSessionState({
      shell: {
        block_id: "stored-block",
        mode: "live",
        view: "cases",
        workspace: "browse",
      },
      browse: {
        casesFilters: {
          search: "CABG",
        },
      },
    });
    listBlocksMock.mockRejectedValue(new Error("blocks unavailable"));
    getAdminDashboardMock.mockResolvedValue(makeDashboard());

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedError).toBe(true);
    });

    expect(result.current.sharedLoading).toBe(false);
    expect(result.current.search).toMatchObject({
      block_id: "stored-block",
      block_scope: "block",
      mode: "live",
      search: "CABG",
      view: "cases",
      workspace: "browse",
    });
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("does not load mutable task detail for focused Anes-A live tasks", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    currentSearch = {
      workspace: "planner",
      mode: "live",
      view: "task",
      block_id: liveBlock.id,
      focus_case_id: "case-1",
      focus_role: "A",
      focus_task_id: "task-a",
    };
    listBlocksMock.mockResolvedValue([liveBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: liveBlock.id,
      }),
    );
    getAdminWorkspaceCaseDetailMock.mockResolvedValue({ id: "case-1" });

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    expect(getAdminWorkspaceCaseDetailMock).toHaveBeenCalled();
    expect(getAdminWorkspaceTaskDetailMock).not.toHaveBeenCalled();
  });

  it("loads focused mutable live task detail in Browse for read-only inspection", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    currentSearch = {
      workspace: "browse",
      mode: "live",
      view: "task",
      block_id: liveBlock.id,
      focus_case_id: "case-1",
      focus_role: "B",
      focus_task_id: "task-b",
    };
    listBlocksMock.mockResolvedValue([liveBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: liveBlock.id,
      }),
    );
    getAdminWorkspaceCaseDetailMock.mockResolvedValue({ id: "case-1" });
    getAdminWorkspaceTaskDetailMock.mockResolvedValue({
      case_id: "case-1",
      role: "B",
      task_id: "task-b",
      task_key: "anes_b_evaluation",
    });

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(getAdminWorkspaceTaskDetailMock).toHaveBeenCalledWith("task-b", {
        accepted_version_id: undefined,
        block_id: liveBlock.id,
        case_id: "case-1",
        mode: "live",
        task_key: undefined,
      });
    });

    await waitFor(() => {
      expect(result.current.selectedTaskDetail).toMatchObject({
        task_id: "task-b",
        role: "B",
      });
    });
  });

  it("loads task-id-only mutable live task detail and restores selected case authority", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    currentSearch = {
      workspace: "browse",
      mode: "live",
      view: "task",
      block_id: liveBlock.id,
      focus_task_id: "00000102",
    };
    listBlocksMock.mockResolvedValue([liveBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: liveBlock.id,
      }),
    );
    getAdminWorkspaceTaskDetailMock.mockResolvedValue({
      case: {
        case_id: "case-1",
        task_cards: [],
      },
      case_id: "case-1",
      role: "B",
      task_id: "00000102",
      task_key: "anes_b_evaluation",
    });
    getAdminWorkspaceCaseDetailMock.mockResolvedValue({
      case: {
        case_id: "case-1",
        task_cards: [],
      },
    });

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(getAdminWorkspaceTaskDetailMock).toHaveBeenCalledWith(
        "00000102",
        {
          accepted_version_id: undefined,
          block_id: liveBlock.id,
          case_id: undefined,
          mode: "live",
          task_key: undefined,
        },
      );
    });
    await waitFor(() => {
      expect(getAdminWorkspaceCaseDetailMock).toHaveBeenCalledWith("case-1", {
        accepted_version_id: undefined,
        block_id: liveBlock.id,
        mode: "live",
      });
      expect(result.current.selectedTaskDetail).toMatchObject({
        role: "B",
        task_id: "00000102",
      });
      expect(result.current.selectedCaseDetail).toMatchObject({
        case: { case_id: "case-1" },
      });
    });
  });

  it("does not let synthetic task ids override an explicit Anes-A live focus", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    currentSearch = {
      workspace: "browse",
      mode: "live",
      view: "task",
      block_id: liveBlock.id,
      focus_case_id: "case-1",
      focus_role: "A",
      focus_task_id: "CASE-1:anes_b_evaluation",
    };
    listBlocksMock.mockResolvedValue([liveBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: liveBlock.id,
      }),
    );
    getAdminWorkspaceCaseDetailMock.mockResolvedValue({
      case: {
        case_id: "case-1",
        task_cards: [],
      },
    });

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    expect(getAdminWorkspaceCaseDetailMock).toHaveBeenCalledWith("case-1", {
      accepted_version_id: undefined,
      block_id: liveBlock.id,
      mode: "live",
    });
    expect(getAdminWorkspaceTaskDetailMock).not.toHaveBeenCalled();
  });

  it("does not expose stale selected case or task detail after refetch errors", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    currentSearch = {
      workspace: "browse",
      mode: "live",
      view: "task",
      block_id: liveBlock.id,
      focus_case_id: "case-1",
      focus_role: "B",
      focus_task_id: "task-b",
    };
    listBlocksMock.mockResolvedValue([liveBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: liveBlock.id,
      }),
    );
    getAdminWorkspaceCaseDetailMock.mockResolvedValueOnce({
      case: {
        case_id: "case-1",
        task_cards: [],
      },
    });
    getAdminWorkspaceTaskDetailMock.mockResolvedValueOnce({
      case_id: "case-1",
      role: "B",
      task_id: "task-b",
      task_key: "anes_b_evaluation",
    });

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.selectedCaseDetail).toMatchObject({
        case: { case_id: "case-1" },
      });
      expect(result.current.selectedTaskDetail).toMatchObject({
        task_id: "task-b",
      });
    });

    getAdminWorkspaceCaseDetailMock.mockRejectedValueOnce(new Error("case detail failed"));
    getAdminWorkspaceTaskDetailMock.mockRejectedValueOnce(new Error("task detail failed"));

    await act(async () => {
      await Promise.all([
        result.current.retrySelectedCaseDetail(),
        result.current.retrySelectedTaskDetail(),
      ]);
    });

    await waitFor(() => {
      expect(result.current.selectedCaseDetailErrorMessage).toContain(
        "Unable to load the selected case.",
      );
      expect(result.current.selectedTaskDetailErrorMessage).toContain(
        "Unable to load the selected task.",
      );
    });
    expect(result.current.selectedCaseDetail).toBeNull();
    expect(result.current.selectedTaskDetail).toBeNull();
  });

  it("does not wait for dashboard focus when restored v10 session state pins a block", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    const dashboardDeferred = createDeferred<AdminDashboardSummary>();
    writeCasesSessionState({
      shell: {
        block_id: liveBlock.id,
        mode: "live",
        view: "cases",
      },
    });
    listBlocksMock.mockResolvedValue([liveBlock]);
    getAdminDashboardMock.mockReturnValue(dashboardDeferred.promise);

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalled();
    });
    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    expect(nextSearchFromNavigateCall()).toMatchObject({
      block_id: liveBlock.id,
      mode: "live",
      view: "cases",
    });
  });

  it("restores the saved latest assignment-plan selection for a preview block from the v10 session model", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      display_label: "Preview Block",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    writeCasesSessionState({
      plannerByBlock: {
        [previewBlock.id]: {
          plan_selection: "latest_saved",
        },
      },
      shell: {
        block_id: previewBlock.id,
        mode: "preview",
        view: "task",
        workspace: "planner",
      },
    });
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );
    getAdminAssignmentPlanMock.mockResolvedValue(
      makePreviewSnapshot({
        accepted_versions: [
          {
            id: "accepted-version-2",
            version_number: 2,
          } as never,
        ],
        selected_accepted_version: {
          id: "accepted-version-2",
          version_number: 2,
        } as never,
      }),
    );

    const { result, rerender } = renderHookWithQueryClient(
      () => useAdminCasesWorkspaceState(),
    );

    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalled();
    });

    currentSearch = {
      block_id: previewBlock.id,
      mode: "preview",
      plan_selection: "latest_saved",
      view: "task",
      workspace: "planner",
    };
    rerender();

    await waitFor(() => {
      expect(result.current.previewSurface.state).toBe("ready");
    });

    expect(getAdminAssignmentPlanMock).toHaveBeenCalledWith(
      previewBlock.id,
      { source: "latest_saved" },
    );
    expect(result.current.assignmentPlanSelection).toBe("latest_saved");
    expect(result.current.search).toMatchObject({
      block_id: previewBlock.id,
      mode: "preview",
      plan_selection: "latest_saved",
      view: "task",
      workspace: "planner",
    });
    expect(result.current.resolvedAcceptedVersionId).toBe("accepted-version-2");
  });

  it("does not restore stored session state over an explicit route state", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      display_label: "Preview Block",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      view: "cases",
      mode: "live",
      block_id: liveBlock.id,
    };
    writeCasesSessionState({
      shell: {
        block_id: previewBlock.id,
        mode: "preview",
        view: "matrix",
        workspace: "planner",
      },
    });
    listBlocksMock.mockResolvedValue([liveBlock, previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        currentPhase1BlockId: liveBlock.id,
        phase2FocusBlockId: previewBlock.id,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    expect(result.current.search).toMatchObject({
      view: "cases",
      mode: "live",
      block_id: liveBlock.id,
    });
    expect(result.current.search.block_id).not.toBe(previewBlock.id);
  });

  it("does not restore inactive Browse case filters for explicit Browse routes", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      display_label: "Preview Block",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      block_scope: "all",
      mode: "live",
      view: "cases",
      workspace: "browse",
    };
    writeCasesSessionState({
      browse: {
        casesFilters: {
          sort_key: "surgical_specialty",
          specialty: "Cardiothoracic",
        },
      },
      shell: {
        block_id: previewBlock.id,
        mode: "preview",
        view: "matrix",
        workspace: "planner",
      },
    });
    listBlocksMock.mockResolvedValue([liveBlock, previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        currentPhase1BlockId: liveBlock.id,
        phase2FocusBlockId: previewBlock.id,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    expect(result.current.search).toMatchObject({
      block_scope: "all",
      mode: "live",
      view: "cases",
      workspace: "browse",
    });
    expect(result.current.search.sort_key).toBeUndefined();
    expect(result.current.search.specialty).toBeUndefined();
  });

  it("does not restore inactive Planner block state for explicit Planner routes", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      display_label: "Preview Block",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      block_id: previewBlock.id,
      block_scope: "block",
      mode: "preview",
      workspace: "planner",
    };
    writeCasesSessionState({
      plannerByBlock: {
        [previewBlock.id]: {
          plan_selection: "latest_saved",
          previewTaskFilters: {
            sort_key: "due_at",
            status: "task_assigned",
          },
          view: "rater",
        },
      },
      shell: {
        block_scope: "all",
        mode: "live",
        view: "cases",
        workspace: "browse",
      },
    });
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.previewSurface.state).toBe("ready");
    });

    expect(result.current.search).toMatchObject({
      block_id: previewBlock.id,
      block_scope: "block",
      mode: "preview",
      plan_selection: "working_draft",
      view: "task",
      workspace: "planner",
    });
    expect(result.current.search.sort_key).toBeUndefined();
    expect(result.current.search.status).toBeUndefined();
  });

  it("does not require dashboard bootstrap for the default all-block Browse route", async () => {
    listBlocksMock.mockResolvedValue([
      makeBlock({
        id: "live-block",
        block_id: "live-block",
      }),
    ]);
    getAdminDashboardMock.mockRejectedValue(new Error("dashboard unavailable"));

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedError).toBe(false);
    });

    await waitFor(() => {
      expect(nextSearchFromNavigateCall()).toMatchObject({
        block_scope: "all",
        mode: "live",
        view: "cases",
        workspace: "browse",
      });
    });
  });

  it("does not start admin workspace queries for forbidden sessions", async () => {
    useProtectedPageMock.mockReturnValue({
      data: {
        id: "rater-1",
        roles: ["rater"],
      },
      hasRequiredRole: false,
      isAuthenticated: true,
      isError: false,
      isForbidden: true,
      isLoading: false,
      refetch: vi.fn(),
      status: "authenticated",
    });

    renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(listBlocksMock).not.toHaveBeenCalled();
      expect(getAdminDashboardMock).not.toHaveBeenCalled();
    });

    expect(navigateMock).not.toHaveBeenCalled();
  });

  it("clears block-scoped filters and focus when selecting a new block", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
    });
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      display_label: "Preview Block",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      view: "task",
      mode: "preview",
      block_id: previewBlock.id,
      accepted_version_id: "accepted-version-1",
      block_phase: "phase_2_queue",
      focus_case_id: "case-1",
      focus_role: "B",
      focus_task_id: "task-1",
      focus_rater_user_id: "rater-1",
      page: 4,
    };
    listBlocksMock.mockResolvedValue([liveBlock, previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        currentPhase1BlockId: liveBlock.id,
        phase2FocusBlockId: previewBlock.id,
      }),
    );
    getAdminWorkspaceCaseDetailMock.mockResolvedValue({ id: "case-1" });

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    await act(async () => {
      await result.current.selectBlock(liveBlock.id);
    });

    const nextSearch = nextSearchFromNavigateCall(
      navigateMock.mock.calls.length - 1,
    );

    expect(nextSearch).toMatchObject({
      block_id: liveBlock.id,
      mode: "live",
      page: 1,
    });
    expect(nextSearch.accepted_version_id).toBeUndefined();
    expect(nextSearch.block_phase).toBeUndefined();
    expect(nextSearch.focus_case_id).toBeUndefined();
    expect(nextSearch.focus_role).toBeUndefined();
    expect(nextSearch.focus_task_id).toBeUndefined();
    expect(nextSearch.focus_rater_user_id).toBeUndefined();
  });

  it("restores a preview block's saved planner selection when switching back to it", async () => {
    const previewBlockA = makeBlock({
      id: "preview-block-a",
      block_id: "preview-block-a",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
      start_at: "2030-02-01T00:00:00Z",
    });
    const previewBlockB = makeBlock({
      id: "preview-block-b",
      block_id: "preview-block-b",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
      start_at: "2030-03-01T00:00:00Z",
    });
    currentSearch = {
      block_id: previewBlockA.id,
      mode: "preview",
      view: "task",
      workspace: "planner",
    };
    writeCasesSessionState({
      plannerByBlock: {
        [previewBlockB.id]: {
          plan_selection: "latest_saved",
        },
      },
    });
    listBlocksMock.mockResolvedValue([previewBlockA, previewBlockB]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlockA.id,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    await act(async () => {
      await result.current.selectBlock(previewBlockB.id);
    });

    const nextSearch = nextSearchFromNavigateCall(
      navigateMock.mock.calls.length - 1,
    );
    expect(nextSearch).toMatchObject({
      block_id: previewBlockB.id,
      mode: "preview",
      plan_selection: "latest_saved",
      workspace: "planner",
    });
    expect(nextSearch.accepted_version_id).toBeUndefined();
  });

  it("switches from a preview-only Planner block to all-block Browse instead of bouncing back", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      block_id: previewBlock.id,
      block_scope: "block",
      mode: "preview",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        assignmentPreviewBlockId: previewBlock.id,
        phase2FocusBlockId: previewBlock.id,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    await act(async () => {
      await result.current.selectWorkspace("browse");
    });

    const nextSearch = nextSearchFromNavigateCall(
      navigateMock.mock.calls.length - 1,
    );
    expect(nextSearch).toMatchObject({
      block_scope: "all",
      mode: "live",
      view: "task",
      workspace: "browse",
    });
    expect(nextSearch.block_id).toBeUndefined();
  });

  it("switches live mode on preview-only blocks to all-block Browse and clears planner focus", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      accepted_version_id: "accepted-version-1",
      block_id: previewBlock.id,
      block_scope: "block",
      focus_case_id: "case-1",
      focus_role: "B",
      focus_task_id: "task-1",
      focus_rater_user_id: "rater-1",
      mode: "preview",
      plan_selection: "accepted_version",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        assignmentPreviewBlockId: previewBlock.id,
        phase2FocusBlockId: previewBlock.id,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    await act(async () => {
      await result.current.selectWorkspaceMode("live");
    });

    const nextSearch = nextSearchFromNavigateCall(
      navigateMock.mock.calls.length - 1,
    );
    expect(nextSearch).toMatchObject({
      block_scope: "all",
      mode: "live",
      view: "task",
      workspace: "browse",
    });
    expect(nextSearch.block_id).toBeUndefined();
    expect(nextSearch.accepted_version_id).toBeUndefined();
    expect(nextSearch.plan_selection).toBeUndefined();
    expect(nextSearch.focus_case_id).toBeUndefined();
    expect(nextSearch.focus_role).toBeUndefined();
    expect(nextSearch.focus_task_id).toBeUndefined();
    expect(nextSearch.focus_rater_user_id).toBeUndefined();
  });

  it("keeps block scope when live mode targets a live-capable block", async () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      default_view_mode: "live",
      draft_view_available: true,
      live_view_available: true,
      phase: "phase_2_active",
    });
    currentSearch = {
      block_id: liveBlock.id,
      block_scope: "block",
      focus_case_id: "case-1",
      mode: "preview",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([liveBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: liveBlock.id,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    await act(async () => {
      await result.current.selectWorkspaceMode("live");
    });

    const nextSearch = nextSearchFromNavigateCall(
      navigateMock.mock.calls.length - 1,
    );
    expect(nextSearch).toMatchObject({
      block_id: liveBlock.id,
      block_scope: "block",
      focus_case_id: "case-1",
      mode: "live",
      view: "task",
      workspace: "browse",
    });
  });

  it("selects preview-only blocks directly into Planner from Browse", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      block_scope: "all",
      mode: "live",
      view: "task",
      workspace: "browse",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        assignmentPreviewBlockId: previewBlock.id,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.sharedLoading).toBe(false);
    });

    await act(async () => {
      await result.current.selectBlock(previewBlock.id);
    });

    const nextSearch = nextSearchFromNavigateCall(
      navigateMock.mock.calls.length - 1,
    );
    expect(nextSearch).toMatchObject({
      block_id: previewBlock.id,
      block_scope: "block",
      mode: "preview",
      view: "task",
      workspace: "planner",
    });
  });

  it("surfaces preview bootstrap errors and retries bootstrap from the workspace root", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      block_id: previewBlock.id,
      focus_case_id: "case-1",
      focus_role: "B",
      mode: "preview",
      view: "task",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );
    ensureAdminAssignmentPlanWorkingDraftMock
      .mockRejectedValueOnce(new Error("preview unavailable"))
      .mockResolvedValueOnce({ status: "ok" });

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.previewSurface.state).toBe("error");
    });

    expect(result.current.previewSurface).toMatchObject({
      state: "error",
      stage: "bootstrap",
    });

    await act(async () => {
      if (result.current.previewSurface.state === "idle") {
        throw new Error("Expected preview surface to be retryable.");
      }
      await result.current.previewSurface.retry();
    });

    await waitFor(() => {
      expect(ensureAdminAssignmentPlanWorkingDraftMock).toHaveBeenCalledTimes(
        2,
      );
    });
  });

  it("waits for dashboard focus before bootstrapping preview from a stale route block", async () => {
    const olderPreviewBlock = makeBlock({
      id: "older-preview-block",
      block_id: "older-preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      display_label: "Older Preview Block",
      live_view_available: false,
      phase: "phase_2_queue",
      start_at: "2030-02-01T00:00:00Z",
    });
    const focusedPreviewBlock = makeBlock({
      id: "focused-preview-block",
      block_id: "focused-preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
      start_at: "2030-03-01T00:00:00Z",
    });
    const dashboardDeferred = createDeferred<AdminDashboardSummary>();
    currentSearch = {
      block_id: "stale-preview-block",
      mode: "preview",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([olderPreviewBlock, focusedPreviewBlock]);
    getAdminDashboardMock.mockReturnValue(dashboardDeferred.promise);
    getAdminAssignmentPlanMock.mockImplementation((blockId: string) =>
      Promise.resolve(
        makePreviewSnapshot({
          block: {
            id: blockId,
            display_label: "Focused Preview Block",
          } as never,
          context: {
            accepted_version_id: null,
            block_id: blockId,
            mode: "preview",
            plan_selection: "working_draft",
      preview_source: "working_draft",
          } as never,
          working_draft: {
            ...makePreviewSnapshot().working_draft,
            block_id: blockId,
          } as never,
        }),
      ),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        state: "loading",
        stage: "bootstrap",
      });
    });
    expect(ensureAdminAssignmentPlanWorkingDraftMock).not.toHaveBeenCalled();

    await act(async () => {
      dashboardDeferred.resolve(
        makeDashboard({
          phase2FocusBlockId: focusedPreviewBlock.id,
        }),
      );
      await dashboardDeferred.promise;
    });

    await waitFor(() => {
      expect(result.current.previewSurface.state).toBe("ready");
    });

    expect(ensureAdminAssignmentPlanWorkingDraftMock).toHaveBeenCalledWith(
      focusedPreviewBlock.id,
    );
    expect(getAdminAssignmentPlanMock).toHaveBeenCalledWith(
      focusedPreviewBlock.id,
      { source: "working_draft" },
    );

    const normalizedSearch = nextSearchFromNavigateCall();
    expect(normalizedSearch).toMatchObject({
      block_id: focusedPreviewBlock.id,
      mode: "preview",
      workspace: "planner",
    });
  });

  it("drops stale accepted version and focus when preview block normalization remaps the route", async () => {
    const olderPreviewBlock = makeBlock({
      id: "older-preview-block",
      block_id: "older-preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
      start_at: "2030-02-01T00:00:00Z",
    });
    const focusedPreviewBlock = makeBlock({
      id: "focused-preview-block",
      block_id: "focused-preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
      start_at: "2030-03-01T00:00:00Z",
    });
    currentSearch = {
      accepted_version_id: "accepted-version-stale",
      block_id: "stale-preview-block",
      focus_case_id: "case-1",
      focus_role: "B",
      focus_task_id: "task-1",
      mode: "preview",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([olderPreviewBlock, focusedPreviewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: focusedPreviewBlock.id,
      }),
    );

    renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(ensureAdminAssignmentPlanWorkingDraftMock).toHaveBeenCalledWith(
        focusedPreviewBlock.id,
      );
    });
    expect(getAdminAssignmentPlanMock).toHaveBeenCalledWith(
      focusedPreviewBlock.id,
      { source: "working_draft" },
    );

    const normalizedSearch = nextSearchFromNavigateCall();
    expect(normalizedSearch).toMatchObject({
      block_id: focusedPreviewBlock.id,
      mode: "preview",
      page: 1,
      workspace: "planner",
    });
    expect(normalizedSearch.accepted_version_id).toBeUndefined();
    expect(normalizedSearch.block_phase).toBeUndefined();
    expect(normalizedSearch.focus_case_id).toBeUndefined();
    expect(normalizedSearch.focus_role).toBeUndefined();
    expect(normalizedSearch.focus_task_id).toBeUndefined();
  });

  it("auto-recovers from an invalid accepted version on the current preview block", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      accepted_version_id: "accepted-version-stale",
      block_id: previewBlock.id,
      focus_case_id: "case-1",
      focus_role: "B",
      focus_task_id: "task-1",
      mode: "preview",
      plan_selection: "accepted_version",
      workspace: "planner",
      view: "task",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );
    getAdminAssignmentPlanMock.mockRejectedValue(
      new Error("Accepted assignment version not found for this block."),
    );

    renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    let recoveredSearch: Record<string, unknown> | undefined;
    await waitFor(() => {
      const searches = navigateMock.mock.calls.map((_, index) =>
        nextSearchFromNavigateCall(index),
      );
      recoveredSearch = searches.find(
        (candidate) =>
          candidate.focus_case_id === undefined &&
          candidate.focus_role === undefined &&
          candidate.focus_task_id === undefined &&
          candidate.accepted_version_id === undefined,
      );
      expect(recoveredSearch).toBeTruthy();
    });

    recoveredSearch = recoveredSearch!;
    expect(recoveredSearch.focus_case_id).toBeUndefined();
    expect(recoveredSearch.focus_role).toBeUndefined();
    expect(recoveredSearch.focus_task_id).toBeUndefined();
    expect(recoveredSearch.accepted_version_id).toBeUndefined();
    expect(recoveredSearch.page ?? 1).toBe(1);
  });

  it("surfaces snapshot loading, snapshot errors, and snapshot retries from the workspace root", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    const snapshotDeferred = createDeferred<AdminAssignmentPlan>();
    currentSearch = {
      block_id: previewBlock.id,
      mode: "preview",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );
    getAdminAssignmentPlanMock
      .mockReturnValueOnce(snapshotDeferred.promise)
      .mockResolvedValueOnce(makePreviewSnapshot());

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(getAdminAssignmentPlanMock).toHaveBeenCalled();
    });

    await act(async () => {
      snapshotDeferred.reject(new Error("snapshot unavailable"));
      try {
        await snapshotDeferred.promise;
      } catch {}
    });

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        errorMessage: "Preview refresh failed. snapshot unavailable",
        isActionable: false,
        state: "error",
        stage: "assignment_plan",
        assignmentPlanState: null,
      });
    });

    await act(async () => {
      if (result.current.previewSurface.state === "idle") {
        throw new Error("Expected preview surface to be retryable.");
      }
      await result.current.previewSurface.retry();
    });

    await waitFor(() => {
      expect(result.current.previewSurface.state).toBe("ready");
    });
    expect(getAdminAssignmentPlanMock).toHaveBeenCalledTimes(2);
  });

  it("fails closed when planner preview has no valid block", async () => {
    currentSearch = {
      mode: "preview",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([]);
    getAdminDashboardMock.mockResolvedValue(makeDashboard());

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        actions: [{ kind: "switch_to_browse", label: "Open Browse" }],
        assignmentPlanState: null,
        isActionable: false,
        kind: "missing_block",
        state: "error",
        title: "No preview block selected",
      });
    });
    expect(ensureAdminAssignmentPlanWorkingDraftMock).not.toHaveBeenCalled();
    expect(getAdminAssignmentPlanMock).not.toHaveBeenCalled();
    expect(getAdminWorkspaceCaseDetailMock).not.toHaveBeenCalled();
    expect(getAdminWorkspaceTaskDetailMock).not.toHaveBeenCalled();
  });

  it("does not treat mismatched accepted-version preview data as ready", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      accepted_version_id: "accepted-version-requested",
      block_id: previewBlock.id,
      focus_case_id: "case-1",
      mode: "preview",
      plan_selection: "accepted_version",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );
    getAdminAssignmentPlanMock.mockResolvedValue(
      makePreviewSnapshot({
        context: {
          accepted_version_id: "accepted-version-old",
          block_id: previewBlock.id,
          mode: "preview",
          plan_selection: "accepted_version",
      preview_source: "accepted_version",
        } as never,
        selected_accepted_version: {
          id: "accepted-version-old",
          version_number: 1,
        } as never,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        assignmentPlanState: null,
        isActionable: false,
        state: "error",
        stage: "assignment_plan",
      });
    });
    expect(ensureAdminAssignmentPlanWorkingDraftMock).not.toHaveBeenCalled();
    expect(getAdminAssignmentPlanMock).toHaveBeenCalledWith(previewBlock.id, {
      acceptedVersionId: "accepted-version-requested",
      source: "accepted_version",
    });
    expect(result.current.previewSurface.state).not.toBe("ready");
    expect(getAdminWorkspaceCaseDetailMock).not.toHaveBeenCalled();
  });

  it("does not treat accepted-version preview data as ready for the working-draft route", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      block_id: previewBlock.id,
      focus_case_id: "case-1",
      mode: "preview",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );
    getAdminAssignmentPlanMock.mockResolvedValue(
      makePreviewSnapshot({
        context: {
          accepted_version_id: "accepted-version-cached",
          block_id: previewBlock.id,
          mode: "preview",
          plan_selection: "accepted_version",
      preview_source: "accepted_version",
        } as never,
        selected_accepted_version: {
          id: "accepted-version-cached",
          version_number: 2,
        } as never,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        assignmentPlanState: null,
        isActionable: false,
        state: "error",
        stage: "assignment_plan",
      });
    });
    expect(result.current.previewSurface.state).not.toBe("ready");
    expect(getAdminWorkspaceCaseDetailMock).not.toHaveBeenCalled();
  });

  it("fails closed for invalid selected preview detail sources without falling back to working draft", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      block_id: previewBlock.id,
      focus_case_id: "case-1",
      focus_role: "B",
      focus_task_id: "case-1:anes_b_evaluation",
      mode: "preview",
      plan_selection: "accepted_version",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );
    const queryClient = createTestQueryClient();
    queryClient.setQueryData(
      queryKeys.adminWorkspace.caseDetail("case-1", {
        accepted_version_id: undefined,
        block_id: previewBlock.id,
        mode: "preview",
        plan_selection: "working_draft",
      }),
      { case: { case_id: "case-1" }, stale: true },
    );
    queryClient.setQueryData(
      queryKeys.adminWorkspace.taskDetail({
        accepted_version_id: undefined,
        block_id: previewBlock.id,
        case_id: "case-1",
        mode: "preview",
        plan_selection: "working_draft",
        task_key: "anes_b_evaluation",
      }),
      { case_id: "case-1", stale: true },
    );

    const { result } = renderHookWithQueryClient(
      () => useAdminCasesWorkspaceState(),
      { queryClient },
    );

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        isActionable: false,
        state: "error",
        stage: "assignment_plan",
      });
    });
    expect(result.current.selectedCaseDetail).toBeNull();
    expect(result.current.selectedTaskDetail).toBeNull();
    expect(
      queryClient.getQueryData(
        queryKeys.adminWorkspace.caseDetail("case-1", {
          accepted_version_id: undefined,
          block_id: previewBlock.id,
          mode: "preview",
          plan_selection: "working_draft",
        }),
      ),
    ).toMatchObject({ stale: true });
    expect(
      queryClient.getQueryData(
        queryKeys.adminWorkspace.taskDetail({
          accepted_version_id: undefined,
          block_id: previewBlock.id,
          case_id: "case-1",
          mode: "preview",
          plan_selection: "working_draft",
          task_key: "anes_b_evaluation",
        }),
      ),
    ).toMatchObject({ stale: true });
    expect(result.current.selectedCaseDetailErrorMessage).toBeNull();
    expect(result.current.selectedTaskDetailErrorMessage).toBeNull();
    expect(getAdminWorkspaceCaseDetailMock).not.toHaveBeenCalled();
    expect(getAdminWorkspaceTaskDetailMock).not.toHaveBeenCalled();
    expect(getAdminAssignmentPlanMock).not.toHaveBeenCalled();

    const caseRefetch = await result.current.selectedCaseQuery.refetch();
    const taskRefetch = await result.current.selectedTaskDetailQuery.refetch();

    expect(caseRefetch.error).toEqual(
      new Error("Accepted-version preview source requires accepted_version_id."),
    );
    expect(taskRefetch.error).toEqual(
      new Error("Accepted-version preview source requires accepted_version_id."),
    );
    expect(getAdminWorkspaceCaseDetailMock).not.toHaveBeenCalled();
    expect(getAdminWorkspaceTaskDetailMock).not.toHaveBeenCalled();

    await act(async () => {
      if (result.current.previewSurface.state === "idle") {
        throw new Error("Expected preview source error to be retryable.");
      }
      await result.current.previewSurface.retry();
    });

    expect(getAdminAssignmentPlanMock).not.toHaveBeenCalled();
  });

  it("fails closed for unknown preview source selections without loading working draft", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      block_id: previewBlock.id,
      focus_case_id: "case-1",
      focus_role: "B",
      focus_task_id: "case-1:anes_b_evaluation",
      mode: "preview",
      plan_selection: "server_default",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );

    const queryClient = createTestQueryClient();
    const { result } = renderHookWithQueryClient(
      () => useAdminCasesWorkspaceState(),
      { queryClient },
    );

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        isActionable: false,
        state: "error",
        stage: "assignment_plan",
      });
    });
    expect(result.current.assignmentPlanSelection).toBeUndefined();
    expect(result.current.previewSurface.errorMessage).toContain(
      "Preview source selection is invalid.",
    );
    expect(ensureAdminAssignmentPlanWorkingDraftMock).not.toHaveBeenCalled();
    expect(getAdminAssignmentPlanMock).not.toHaveBeenCalled();
    expect(getAdminWorkspaceCaseDetailMock).not.toHaveBeenCalled();
    expect(getAdminWorkspaceTaskDetailMock).not.toHaveBeenCalled();

    const queryKeysInCache = queryClient
      .getQueryCache()
      .getAll()
      .map((query) => query.queryKey);
    expect(queryKeysInCache).toContainEqual(
      queryKeys.adminAssignmentPlan.plan(result.current.resolvedBlockId, {
        source: "server_default",
      }),
    );
    expect(queryKeysInCache).toContainEqual(
      queryKeys.adminWorkspace.caseDetail("case-1", {
        block_id: result.current.resolvedBlockId,
        mode: "preview",
        plan_selection: "server_default",
      }),
    );
    expect(queryKeysInCache).toContainEqual(
      queryKeys.adminWorkspace.taskDetail({
        block_id: result.current.resolvedBlockId,
        case_id: "case-1",
        mode: "preview",
        plan_selection: "server_default",
        task_key: "anes_b_evaluation",
      }),
    );
    expect(JSON.stringify(queryKeysInCache)).not.toContain("working_draft");
  });

  it("fails closed for unknown preview source selections when the planner route uses the default block", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      mode: "preview",
      plan_selection: "server_default",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );

    const { result, rerender } = renderHookWithQueryClient(
      () => useAdminCasesWorkspaceState(),
    );

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        isActionable: false,
        state: "error",
        stage: "assignment_plan",
      });
    });
    expect(result.current.assignmentPlanSelection).toBeUndefined();
    expect(result.current.previewSurface.errorMessage).toContain(
      "Preview source selection is invalid.",
    );
    expect(ensureAdminAssignmentPlanWorkingDraftMock).not.toHaveBeenCalled();
    expect(getAdminAssignmentPlanMock).not.toHaveBeenCalled();

    await waitFor(() => {
      expect(navigateMock).toHaveBeenCalled();
    });
    const normalizedSearch = nextSearchFromNavigateCall();
    expect(normalizedSearch).toMatchObject({
      block_id: previewBlock.id,
      mode: "preview",
      plan_selection: "server_default",
      workspace: "planner",
    });

    currentSearch = normalizedSearch;
    rerender();

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        isActionable: false,
        state: "error",
        stage: "assignment_plan",
      });
    });
    expect(ensureAdminAssignmentPlanWorkingDraftMock).not.toHaveBeenCalled();
    expect(getAdminAssignmentPlanMock).not.toHaveBeenCalled();
  });

  it.each([
    {
      expectedQuerySelection: { source: "working_draft" },
      selection: "working_draft",
      usesBootstrap: true,
    },
    {
      expectedQuerySelection: { source: "latest_saved" },
      selection: "latest_saved",
      usesBootstrap: false,
    },
  ] as const)(
    "keeps canonical $selection preview source when the planner route uses the default block",
    async ({ expectedQuerySelection, selection, usesBootstrap }) => {
      const previewBlock = makeBlock({
        id: "preview-block",
        block_id: "preview-block",
        default_view_mode: "preview",
        draft_view_available: true,
        live_view_available: false,
        phase: "phase_2_queue",
      });
      currentSearch = {
        mode: "preview",
        plan_selection: selection,
        workspace: "planner",
      };
      listBlocksMock.mockResolvedValue([previewBlock]);
      getAdminDashboardMock.mockResolvedValue(
        makeDashboard({
          phase2FocusBlockId: previewBlock.id,
        }),
      );
      getAdminAssignmentPlanMock.mockResolvedValue(
        makePreviewSnapshot({
          block: {
            id: previewBlock.id,
            display_label: "Preview Block",
          } as never,
          context: {
            accepted_version_id: null,
            block_id: previewBlock.id,
            mode: "preview",
            plan_selection: selection,
            preview_source: selection,
          } as never,
          selected_accepted_version:
            selection === "latest_saved"
              ? ({
                  id: "accepted-version-2",
                  version_number: 2,
                } as never)
              : null,
          working_draft: {
            ...makePreviewSnapshot().working_draft,
            block_id: previewBlock.id,
          } as never,
        }),
      );

      const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

      await waitFor(() => {
        expect(getAdminAssignmentPlanMock).toHaveBeenCalledWith(
          previewBlock.id,
          expectedQuerySelection,
        );
      });
      expect(result.current.assignmentPlanSelection).toBe(selection);
      expect(ensureAdminAssignmentPlanWorkingDraftMock).toHaveBeenCalledTimes(
        usesBootstrap ? 1 : 0,
      );

      await waitFor(() => {
        expect(navigateMock).toHaveBeenCalled();
      });
      expect(nextSearchFromNavigateCall()).toMatchObject({
        block_id: previewBlock.id,
        mode: "preview",
        plan_selection: selection,
        workspace: "planner",
      });
    },
  );

  it("does not treat stale working-draft preview data as mutation-ready but still loads read-only detail", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    const staleSnapshot = makePreviewSnapshot();
    currentSearch = {
      block_id: previewBlock.id,
      focus_case_id: "case-1",
      mode: "preview",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );
    getAdminAssignmentPlanMock.mockResolvedValue(
      makePreviewSnapshot({
        working_draft: {
          ...staleSnapshot.working_draft,
          is_current_with_preview: false,
        } as never,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        isActionable: false,
        state: "stale",
      });
    });
    expect(result.current.previewSurface.state).not.toBe("ready");
    await waitFor(() => {
      expect(getAdminWorkspaceCaseDetailMock).toHaveBeenCalledWith("case-1", {
        accepted_version_id: undefined,
        block_id: previewBlock.id,
        mode: "preview",
        plan_selection: "working_draft",
      });
    });
  });

  it("does not treat stale accepted-version preview data as mutation-ready but still loads read-only detail", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    const staleAcceptedVersion = {
      id: "accepted-version-3",
      is_stale: true,
      has_current_scoring_weights: true,
      version_number: 3,
    } as never;
    currentSearch = {
      accepted_version_id: "accepted-version-3",
      block_id: previewBlock.id,
      focus_case_id: "case-1",
      focus_role: "B",
      focus_task_id: "case-1:anes_b_evaluation",
      mode: "preview",
      plan_selection: "accepted_version",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );
    getAdminAssignmentPlanMock.mockResolvedValue(
      makePreviewSnapshot({
        accepted_versions: [staleAcceptedVersion],
        context: {
          accepted_version_id: "accepted-version-3",
          block_id: previewBlock.id,
          mode: "preview",
          plan_selection: "accepted_version",
          preview_source: "accepted_version",
        } as never,
        selected_accepted_version: staleAcceptedVersion,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        errorMessage:
          "Selected saved assignment plan is stale because reviewer reassignment activity, restrictions, block contents, assignment history, reviewer pool, or scoring weights changed after it was saved. It is read-only; recompute the working draft from the current queue before saving or applying a new plan.",
        isActionable: false,
        state: "stale",
        title: "Saved plan needs refresh",
      });
    });
    expect(result.current.previewSurface.actions.map((action) => action.kind)).toEqual([
      "recompute_working_draft",
      "switch_to_working_draft",
    ]);
    expect(result.current.previewSurface.state).not.toBe("ready");
    expect(ensureAdminAssignmentPlanWorkingDraftMock).not.toHaveBeenCalled();
    expect(getAdminAssignmentPlanMock).toHaveBeenCalledWith(previewBlock.id, {
      acceptedVersionId: "accepted-version-3",
      source: "accepted_version",
    });
    await waitFor(() => {
      expect(getAdminWorkspaceCaseDetailMock).toHaveBeenCalledWith("case-1", {
        accepted_version_id: "accepted-version-3",
        block_id: previewBlock.id,
        mode: "preview",
        plan_selection: "accepted_version",
      });
      expect(getAdminWorkspaceTaskDetailMock).toHaveBeenCalledWith(undefined, {
        accepted_version_id: "accepted-version-3",
        block_id: previewBlock.id,
        case_id: "case-1",
        mode: "preview",
        plan_selection: "accepted_version",
        task_key: "anes_b_evaluation",
      });
    });
  });

  it("does not treat stale latest-saved preview data as mutation-ready but still loads read-only detail", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    const staleAcceptedVersion = {
      id: "accepted-version-3",
      is_stale: true,
      has_current_scoring_weights: true,
      version_number: 3,
    } as never;
    currentSearch = {
      block_id: previewBlock.id,
      focus_case_id: "case-1",
      focus_role: "B",
      focus_task_id: "case-1:anes_b_evaluation",
      mode: "preview",
      plan_selection: "latest_saved",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );
    getAdminAssignmentPlanMock.mockResolvedValue(
      makePreviewSnapshot({
        accepted_versions: [staleAcceptedVersion],
        context: {
          accepted_version_id: "accepted-version-3",
          block_id: previewBlock.id,
          mode: "preview",
          plan_selection: "latest_saved",
          preview_source: "latest_saved",
        } as never,
        selected_accepted_version: staleAcceptedVersion,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        errorMessage:
          "Selected saved assignment plan is stale because reviewer reassignment activity, restrictions, block contents, assignment history, reviewer pool, or scoring weights changed after it was saved. It is read-only; recompute the working draft from the current queue before saving or applying a new plan.",
        isActionable: false,
        state: "stale",
        title: "Saved plan needs refresh",
      });
    });
    expect(result.current.previewSurface.actions.map((action) => action.kind)).toEqual([
      "recompute_working_draft",
      "switch_to_working_draft",
    ]);
    expect(result.current.previewSurface.state).not.toBe("ready");
    expect(ensureAdminAssignmentPlanWorkingDraftMock).not.toHaveBeenCalled();
    expect(getAdminAssignmentPlanMock).toHaveBeenCalledWith(previewBlock.id, {
      source: "latest_saved",
    });
    await waitFor(() => {
      expect(getAdminWorkspaceCaseDetailMock).toHaveBeenCalledWith("case-1", {
        accepted_version_id: undefined,
        block_id: previewBlock.id,
        mode: "preview",
        plan_selection: "latest_saved",
      });
      expect(getAdminWorkspaceTaskDetailMock).toHaveBeenCalledWith(undefined, {
        accepted_version_id: undefined,
        block_id: previewBlock.id,
        case_id: "case-1",
        mode: "preview",
        plan_selection: "latest_saved",
        task_key: "anes_b_evaluation",
      });
    });
  });

  it("keeps latest saved preview ready when only the working draft is stale", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    const staleSnapshot = makePreviewSnapshot();
    const selectedAcceptedVersion = {
      id: "accepted-version-3",
      is_stale: false,
      has_current_scoring_weights: true,
      version_number: 3,
    } as never;
    currentSearch = {
      block_id: previewBlock.id,
      focus_case_id: "case-1",
      mode: "preview",
      plan_selection: "latest_saved",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );
    getAdminAssignmentPlanMock.mockResolvedValue(
      makePreviewSnapshot({
        accepted_versions: [selectedAcceptedVersion],
        context: {
          accepted_version_id: "accepted-version-3",
          block_id: previewBlock.id,
          mode: "preview",
          plan_selection: "latest_saved",
          preview_source: "latest_saved",
        } as never,
        selected_accepted_version: selectedAcceptedVersion,
        working_draft: {
          ...staleSnapshot.working_draft,
          is_current_with_preview: false,
        } as never,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        isActionable: true,
        state: "ready",
      });
    });
    expect(ensureAdminAssignmentPlanWorkingDraftMock).not.toHaveBeenCalled();
    expect(getAdminAssignmentPlanMock).toHaveBeenCalledWith(previewBlock.id, {
      source: "latest_saved",
    });
    await waitFor(() => {
      expect(getAdminWorkspaceCaseDetailMock).toHaveBeenCalledWith("case-1", {
        accepted_version_id: undefined,
        block_id: previewBlock.id,
        mode: "preview",
        plan_selection: "latest_saved",
      });
    });
  });

  it("keeps working-draft preview actionable when only base accepted-version metadata is stale", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      block_id: previewBlock.id,
      focus_case_id: "case-1",
      mode: "preview",
      view: "task",
      workspace: "planner",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );
    getAdminAssignmentPlanMock.mockResolvedValue(
      makePreviewSnapshot({
        accepted_versions: [
          {
            id: "accepted-version-base",
            is_stale: true,
            has_current_scoring_weights: false,
            version_number: 2,
          } as never,
        ],
        context: {
          accepted_version_id: null,
          block_id: previewBlock.id,
          mode: "preview",
          plan_selection: "working_draft",
          preview_source: "working_draft",
        } as never,
        selected_accepted_version: {
          id: "accepted-version-base",
          is_stale: true,
          has_current_scoring_weights: false,
          version_number: 2,
        } as never,
      }),
    );

    const { result } = renderHookWithQueryClient(() => useAdminCasesWorkspaceState());

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        isActionable: true,
        state: "ready",
      });
    });
    await waitFor(() => {
      expect(getAdminWorkspaceCaseDetailMock).toHaveBeenCalledWith("case-1", {
        accepted_version_id: undefined,
        block_id: previewBlock.id,
        mode: "preview",
        plan_selection: "working_draft",
      });
    });
  });

  it("marks the preview surface stale when a background assignment-plan refetch fails with cached data", async () => {
    const previewBlock = makeBlock({
      id: "preview-block",
      block_id: "preview-block",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    currentSearch = {
      block_id: previewBlock.id,
      mode: "preview",
      view: "cases",
    };
    listBlocksMock.mockResolvedValue([previewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: previewBlock.id,
      }),
    );
    getAdminAssignmentPlanMock
      .mockResolvedValueOnce(makePreviewSnapshot())
      .mockRejectedValueOnce(new Error("refresh failed"))
      .mockResolvedValueOnce(makePreviewSnapshot());
    getAdminWorkspaceCaseDetailMock.mockResolvedValue({ id: "case-1" });
    getAdminWorkspaceTaskDetailMock.mockResolvedValue({
      case_id: "case-1",
      role: "B",
      task_key: "anes_b_evaluation",
    });

    const queryClient = createTestQueryClient();
    const { result, rerender } = renderHookWithQueryClient(
      () => useAdminCasesWorkspaceState(),
      { queryClient },
    );

    await waitFor(() => {
      expect(result.current.previewSurface.state).toBe("ready");
    });

    await act(async () => {
      if (result.current.previewSurface.state !== "ready") {
        throw new Error(
          "Expected preview surface to stay ready before refetch retry.",
        );
      }
      await result.current.previewSurface.retry();
    });

    await waitFor(() => {
      expect(result.current.previewSurface.state).toBe("stale");
    });
    expect(
      result.current.previewSurface.state === "stale" &&
        result.current.previewSurface.isActionable === false &&
        result.current.previewSurface.assignmentPlanState.context.block_id ===
          previewBlock.id,
    ).toBe(true);
    getAdminWorkspaceCaseDetailMock.mockClear();
    getAdminWorkspaceTaskDetailMock.mockClear();
    currentSearch = {
      ...currentSearch,
      focus_case_id: "case-2",
    };
    rerender();

    await waitFor(() => {
      expect(result.current.previewSurface.state).toBe("stale");
    });
    await waitFor(() => {
      expect(getAdminWorkspaceCaseDetailMock).toHaveBeenCalledWith("case-2", {
        accepted_version_id: undefined,
        block_id: previewBlock.id,
        mode: "preview",
        plan_selection: "working_draft",
      });
    });
    expect(getAdminWorkspaceTaskDetailMock).not.toHaveBeenCalled();

    await act(async () => {
      if (result.current.previewSurface.state !== "stale") {
        throw new Error("Expected a stale preview surface before retry.");
      }
      await result.current.previewSurface.retry();
    });

    await waitFor(() => {
      expect(result.current.previewSurface.state).toBe("ready");
    });
  });

  it("does not treat a previous preview snapshot as ready after switching preview context", async () => {
    const firstPreviewBlock = makeBlock({
      id: "preview-block-1",
      block_id: "preview-block-1",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    const secondPreviewBlock = makeBlock({
      id: "preview-block-2",
      block_id: "preview-block-2",
      default_view_mode: "preview",
      draft_view_available: true,
      live_view_available: false,
      phase: "phase_2_queue",
    });
    const secondSnapshotDeferred = createDeferred<AdminAssignmentPlan>();
    currentSearch = {
      block_id: firstPreviewBlock.id,
      mode: "preview",
      view: "cases",
    };
    listBlocksMock.mockResolvedValue([firstPreviewBlock, secondPreviewBlock]);
    getAdminDashboardMock.mockResolvedValue(
      makeDashboard({
        phase2FocusBlockId: firstPreviewBlock.id,
      }),
    );
    getAdminAssignmentPlanMock.mockImplementation((blockId: string) => {
      if (blockId === firstPreviewBlock.id) {
        return Promise.resolve(
          makePreviewSnapshot({
            block: {
              id: firstPreviewBlock.id,
              display_label: firstPreviewBlock.display_label,
            } as never,
            context: {
              accepted_version_id: null,
              block_id: firstPreviewBlock.id,
              mode: "preview",
              plan_selection: "working_draft",
      preview_source: "working_draft",
            } as never,
            working_draft: {
              ...makePreviewSnapshot().working_draft,
              block_id: firstPreviewBlock.id,
            } as never,
          }),
        );
      }
      if (blockId === secondPreviewBlock.id) {
        return secondSnapshotDeferred.promise;
      }
      throw new Error(`Unexpected assignment plan request for ${blockId}`);
    });

    const { result, rerender } = renderHookWithQueryClient(
      () => useAdminCasesWorkspaceState(),
    );

    await waitFor(() => {
      expect(result.current.previewSurface.state).toBe("ready");
    });

    if (result.current.previewSurface.state !== "ready") {
      throw new Error("Expected the first preview surface to be ready.");
    }
    expect(
      result.current.previewSurface.assignmentPlanState.context.block_id,
    ).toBe(firstPreviewBlock.id);

    await act(async () => {
      currentSearch = {
        block_id: secondPreviewBlock.id,
        mode: "preview",
        view: "cases",
      };
      rerender();
    });

    await waitFor(() => {
      expect(result.current.previewSurface).toMatchObject({
        state: "loading",
        stage: "assignment_plan",
      });
    });

    expect(
      result.current.previewSurface.state === "ready" &&
        result.current.previewSurface.assignmentPlanState.context.block_id ===
          firstPreviewBlock.id,
    ).toBe(false);

    await act(async () => {
      secondSnapshotDeferred.resolve(
        makePreviewSnapshot({
          block: {
            id: secondPreviewBlock.id,
            display_label: secondPreviewBlock.display_label,
          } as never,
          context: {
            accepted_version_id: null,
            block_id: secondPreviewBlock.id,
            mode: "preview",
            plan_selection: "working_draft",
      preview_source: "working_draft",
          } as never,
          working_draft: {
            ...makePreviewSnapshot().working_draft,
            block_id: secondPreviewBlock.id,
          } as never,
        }),
      );
      await secondSnapshotDeferred.promise;
    });

    await waitFor(() => {
      expect(result.current.previewSurface.state).toBe("ready");
    });

    if (
      result.current.previewSurface !== null &&
      result.current.previewSurface.state !== "ready"
    ) {
      throw new Error("Expected the second preview surface to become ready.");
    }
    expect(
      result.current.previewSurface.state === "ready" &&
        result.current.previewSurface.assignmentPlanState.context.block_id,
    ).toBe(secondPreviewBlock.id);
  });
});
