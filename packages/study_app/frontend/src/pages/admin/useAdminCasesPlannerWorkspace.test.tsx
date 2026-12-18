import { act, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as adminApi from "../../api/admin";
import { queryKeys } from "../../api/queryKeys";
import { createTestQueryClient } from "../../test/queryClient";
import { renderHookWithQueryClient } from "../../test/render";
import type {
  AdminAssignmentPlanPublishMutationResponse,
  AdminAssignmentPlan,
  AdminWorkspaceRefreshHint,
} from "../../api/admin";
import type { AdminCasesWorkspaceState } from "./useAdminCasesWorkspace";
import { useAdminCasesPlannerWorkspace } from "./useAdminCasesPlannerWorkspace";

const applyAdminWorkspaceRefreshHintMock = vi.fn();
const invalidateBlockGraphMock = vi.fn();
const publishAdminAssignmentPlanVersionMock = vi.fn();
const recomputeAdminAssignmentPlanWorkingDraftMock = vi.fn();
const saveBlockMock = vi.fn();
const saveAdminAssignmentPlanVersionMock = vi.fn();
const toastErrorMock = vi.fn();
const toastInfoMock = vi.fn();
const toastSuccessMock = vi.fn();

vi.mock("../../api/queryInvalidation", () => ({
  applyAdminWorkspaceRefreshHint: (...args: unknown[]) =>
    applyAdminWorkspaceRefreshHintMock(...args),
  invalidateBlockGraph: (...args: unknown[]) => invalidateBlockGraphMock(...args),
}));

vi.mock("../../components/common/ToastProvider", () => ({
  formatActionErrorToast: (_action: string, error: unknown, fallbackMessage: string) =>
    error instanceof Error && error.message.trim() ? error.message : fallbackMessage,
  useToast: () => ({
    error: toastErrorMock,
    info: toastInfoMock,
    success: toastSuccessMock,
  }),
}));

function buildPreviewSnapshot(): AdminAssignmentPlan {
  return {
    accepted_versions: [
      {
        accepted_at: "2026-03-30T23:07:29Z",
        accepted_by_display_name: "Admin User",
        accepted_by_user_id: "admin-1",
        base_accepted_version_id: "accepted-version-1",
        block_id: "block-2",
        exclusions_json: {},
        id: "accepted-version-3",
        is_live: false,
        is_stale: false,
        planned_assignments_json: {},
        published_at: null,
        published_by_display_name: null,
        published_by_user_id: null,
        source_block_updated_at: null,
        source_preview_generated_at: "2026-03-30T23:07:29Z",
        source_preview_snapshot_id: "snapshot-3",
        version_number: 3,
      } as never,
    ],
    block: {
      id: "block-2",
      display_label: "Block 2",
      phase: "phase_2_queue",
    } as never,
    context: {
      accepted_version_id: null,
      block_id: "block-2",
      mode: "preview",
      plan_selection: "working_draft",
      preview_source: "working_draft",
      workspace: "planner",
    },
    initialized: true,
    live_version: null,
    preview: null,
    publish_preview: {
      accepted_version_id: "accepted-version-3",
      accepted_version_number: 3,
      assign_count: 2,
      blocker_count: 0,
      blockers: [],
      change_count: 2,
      force_release_required_count: 0,
      force_release_required_confirmation_keys: [],
      has_changes: true,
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
    selected_accepted_version: {
      accepted_at: "2026-03-30T23:07:29Z",
      accepted_by_display_name: "Admin User",
      accepted_by_user_id: "admin-1",
      base_accepted_version_id: "accepted-version-1",
      block_id: "block-2",
      exclusions_json: {},
      id: "accepted-version-3",
      is_live: false,
      is_stale: false,
      planned_assignments_json: {},
      published_at: null,
      published_by_display_name: null,
      published_by_user_id: null,
      source_block_updated_at: null,
      source_preview_generated_at: "2026-03-30T23:07:29Z",
      source_preview_snapshot_id: "snapshot-3",
      version_number: 3,
    } as never,
    task_rows: [],
    working_draft: {
      base_accepted_version_id: "accepted-version-3",
      block_id: "block-2",
      exclusions_json: {},
      generated_at: "2026-03-30T23:07:29Z",
      generated_by_display_name: "Admin User",
      generated_by_user_id: "admin-1",
      id: "draft-1",
      is_current_with_preview: true,
      planned_assignments_json: {},
      review_token: "draft-token-1",
      source_block_updated_at: null,
      source_preview_generated_at: "2026-03-30T23:07:29Z",
      source_preview_snapshot_id: "snapshot-3",
    } as never,
  } as AdminAssignmentPlan;
}

function buildPublishResponse(
  options?: {
    blockPhase?: "phase_2_queue" | "phase_2_active";
    publishedCount?: number;
    queuedCount?: number;
  },
  refreshHint: AdminWorkspaceRefreshHint = {
    affected_block_ids: ["block-2"],
    affected_case_ids: [],
    affected_task_ids: [],
    invalidate_case_lists: true,
    invalidate_planner: true,
    invalidate_task_lists: true,
  },
): AdminAssignmentPlanPublishMutationResponse {
  const blockPhase = options?.blockPhase ?? "phase_2_active";
  const publishedCount = options?.publishedCount ?? 2;
  const queuedCount = options?.queuedCount ?? 0;
  const assignmentPlan = {
    ...buildPreviewSnapshot(),
    block: {
      ...buildPreviewSnapshot().block,
      phase: blockPhase,
    } as never,
    context: {
      accepted_version_id: "accepted-version-3",
      block_id: "block-2",
      mode: "preview",
      plan_selection: "accepted_version",
      preview_source: "accepted_version",
      workspace: "planner",
    },
    live_version: {
      accepted_at: "2026-03-31T00:00:00Z",
      accepted_by_display_name: "Admin User",
      accepted_by_user_id: "admin-1",
      base_accepted_version_id: "accepted-version-1",
      block_id: "block-2",
      exclusions_json: {},
      id: "accepted-version-3",
      is_live: true,
      is_stale: false,
      planned_assignments_json: {},
      published_at: "2026-03-31T00:01:00Z",
      published_by_display_name: "Admin User",
      published_by_user_id: "admin-1",
      source_block_updated_at: null,
      source_preview_generated_at: "2026-03-30T23:07:29Z",
      source_preview_snapshot_id: "snapshot-3",
      version_number: 3,
    } as never,
  } as AdminAssignmentPlan;
  return {
    assignment_plan: assignmentPlan,
    publish: {
      accepted_version_id: "accepted-version-3",
      live_version_id: "accepted-version-3",
      published_count: publishedCount,
      queued_count: queuedCount,
      force_released_task_ids: [],
    } as never,
    refresh_hint: refreshHint,
  } as AdminAssignmentPlanPublishMutationResponse;
}

function buildSaveResponse(versionNumber = 4) {
  const assignmentPlan = {
    ...buildPreviewSnapshot(),
    accepted_versions: [
      ...buildPreviewSnapshot().accepted_versions,
      {
        ...buildPreviewSnapshot().accepted_versions[0],
        id: `accepted-version-${versionNumber}`,
        version_number: versionNumber,
      } as never,
    ],
    selected_accepted_version: {
      ...buildPreviewSnapshot().selected_accepted_version,
      id: `accepted-version-${versionNumber}`,
      version_number: versionNumber,
    } as never,
    context: {
      accepted_version_id: `accepted-version-${versionNumber}`,
      block_id: "block-2",
      mode: "preview",
      plan_selection: "accepted_version",
      preview_source: "accepted_version",
      workspace: "planner",
    },
  } as AdminAssignmentPlan;
  return {
    assignment_plan: assignmentPlan,
    refresh_hint: {
      affected_block_ids: ["block-2"],
      affected_case_ids: [],
      affected_task_ids: [],
      invalidate_case_lists: false,
      invalidate_planner: true,
      invalidate_task_lists: false,
    },
  };
}

type AcceptedVersionWithOptionalScoringMetadata =
  AdminAssignmentPlan["accepted_versions"][number] & {
    has_current_scoring_weights?: boolean | null;
  };

function buildPreviewSnapshotWithLatestAcceptedVersion(
  acceptedVersionOverrides: Partial<AcceptedVersionWithOptionalScoringMetadata>,
) {
  const baseSnapshot = buildPreviewSnapshot();
  const latestAcceptedVersion = {
    ...baseSnapshot.accepted_versions[baseSnapshot.accepted_versions.length - 1],
    ...acceptedVersionOverrides,
  } as AcceptedVersionWithOptionalScoringMetadata;
  return {
    ...baseSnapshot,
    accepted_versions: [latestAcceptedVersion],
    selected_accepted_version: latestAcceptedVersion,
  } as AdminAssignmentPlan;
}

function buildPlannerRefreshHint(): AdminWorkspaceRefreshHint {
  return {
    affected_block_ids: ["block-2"],
    affected_case_ids: [],
    affected_task_ids: [],
    invalidate_case_lists: false,
    invalidate_planner: true,
    invalidate_task_lists: false,
  };
}

function previewSurfaceMeta<
  TKind extends AdminCasesWorkspaceState["previewSurface"]["kind"] = "idle",
>(overrides: {
  actions?: AdminCasesWorkspaceState["previewSurface"]["actions"];
  kind?: TKind;
  message?: string;
  title?: string;
} = {}): {
  actions: AdminCasesWorkspaceState["previewSurface"]["actions"];
  kind: TKind;
  message: string;
  title: string;
} {
  return {
    actions: overrides.actions ?? [],
    kind: overrides.kind ?? ("idle" as TKind),
    message: overrides.message ?? "",
    title: overrides.title ?? "",
  };
}

function buildWorkspace(
  selectWorkspace: AdminCasesWorkspaceState["selectWorkspace"],
): AdminCasesWorkspaceState {
  return {
    currentPhase1BlockId: null,
    assignmentPreviewBlockId: null,
    auth: { isAuthenticated: true } as AdminCasesWorkspaceState["auth"],
    blocks: [],
    dashboard: undefined,
    mode: "preview",
    navigateToWorkspace: vi.fn().mockResolvedValue(undefined),
    phase2FocusBlockId: null,
    assignmentPlanSelection: "working_draft",
    previewSurface: {
      actions: [],
      kind: "idle",
      message: "",
      title: "",
      errorMessage: null,
      isActionable: true,
      state: "ready",
      assignmentPlanState: buildPreviewSnapshot(),
      isRefreshing: false,
      retry: vi.fn(async () => undefined),
    },
    requestedAcceptedVersionId: undefined,
    resolvedAcceptedVersionId: undefined,
    resolvedBlockId: "block-2",
    retrySharedData: vi.fn().mockResolvedValue(undefined),
    retrySelectedCaseDetail: vi.fn().mockResolvedValue(undefined),
    retrySelectedTaskDetail: vi.fn().mockResolvedValue(undefined),
    search: {
      accepted_version_id: undefined,
      block_id: "block-2",
      view: "cases",
      workspace: "planner",
    },
    selectBlock: vi.fn().mockResolvedValue(undefined),
    selectedBlockFromList: null,
    selectedCaseDetail: null,
    selectedCaseDetailErrorMessage: null,
    selectedCaseQuery: {} as never,
    selectedTaskDetail: null,
    selectedTaskDetailErrorMessage: null,
    selectedTaskDetailQuery: {} as never,
    selectableBlocks: [],
    selectWorkspace,
    selectWorkspaceMode: vi.fn().mockResolvedValue(undefined),
    selectWorkspaceView: vi.fn().mockResolvedValue(undefined),
    sharedError: false,
    sharedLoading: false,
    view: "cases",
    workspace: "planner",
  } as AdminCasesWorkspaceState;
}

describe("useAdminCasesPlannerWorkspace", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(adminApi, "publishAdminAssignmentPlanVersion").mockImplementation((...args) =>
      publishAdminAssignmentPlanVersionMock(...args),
    );
    vi.spyOn(adminApi, "recomputeAdminAssignmentPlanWorkingDraft").mockImplementation((...args) =>
      recomputeAdminAssignmentPlanWorkingDraftMock(...args),
    );
    vi.spyOn(adminApi, "saveBlock").mockImplementation((...args) => saveBlockMock(...args));
    vi.spyOn(adminApi, "saveAdminAssignmentPlanVersion").mockImplementation((...args) =>
      saveAdminAssignmentPlanVersionMock(...args),
    );
    publishAdminAssignmentPlanVersionMock.mockResolvedValue(buildPublishResponse());
    recomputeAdminAssignmentPlanWorkingDraftMock.mockResolvedValue({
      assignment_plan: buildPreviewSnapshot(),
      refresh_hint: {
        affected_block_ids: ["block-2"],
        affected_case_ids: [],
        affected_task_ids: [],
        invalidate_case_lists: false,
        invalidate_planner: true,
        invalidate_task_lists: false,
      },
    });
    saveAdminAssignmentPlanVersionMock.mockResolvedValue(buildSaveResponse());
    saveBlockMock.mockResolvedValue({
      block_id: "block-2",
      display_label: "Block 2",
    } as never);
    invalidateBlockGraphMock.mockResolvedValue(undefined);
    applyAdminWorkspaceRefreshHintMock.mockResolvedValue(undefined);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("publishes and completes the client resync before closing the modal", async () => {
    const queryClient = createTestQueryClient();
    const onPublishSuccess = vi.fn();
    const selectWorkspaceMock = vi.fn().mockResolvedValue(undefined);
    const workspace = buildWorkspace(selectWorkspaceMock);

    const { result } = renderHookWithQueryClient(
      () =>
        useAdminCasesPlannerWorkspace({
          workspace,
          onPublishSuccess,
        }),
      { queryClient },
    );

    await act(async () => {
      await result.current.publishPreviewMutation.mutateAsync(["confirm-key-1"]);
    });

    expect(publishAdminAssignmentPlanVersionMock).toHaveBeenCalledTimes(1);
    expect(publishAdminAssignmentPlanVersionMock).toHaveBeenCalledWith(
      "block-2",
      "accepted-version-3",
      {
        confirmed_force_release_confirmation_keys: ["confirm-key-1"],
      },
    );
    expect(applyAdminWorkspaceRefreshHintMock).toHaveBeenCalledWith(queryClient, {
      includeDashboard: true,
      refreshHint: buildPublishResponse().refresh_hint,
    });
    expect(selectWorkspaceMock).toHaveBeenCalledWith("browse", undefined);
    expect(onPublishSuccess).toHaveBeenCalledTimes(1);
    expect(result.current.publishedPreviewSyncError).toBeNull();
    expect(result.current.retryPublishSyncPending).toBe(false);
    expect(
      queryClient.getQueryData(
        queryKeys.adminAssignmentPlan.plan("block-2", {
          acceptedVersionId: "accepted-version-3",
          source: "accepted_version",
        }),
      ),
    ).toEqual(buildPublishResponse().assignment_plan);
    expect(
      queryClient.getQueryData(
        queryKeys.adminAssignmentPlan.plan("block-2", { source: "working_draft" }),
      ),
    ).toBeUndefined();
    expect(
      queryClient.getQueryData(
        queryKeys.adminAssignmentPlan.plan("block-2", { source: "latest_saved" }),
      ),
    ).toEqual(buildPublishResponse().assignment_plan);
    expect(toastSuccessMock).toHaveBeenCalledWith("Applied Assignment Plan v3 live.");
  });

  it("keeps queue-only publish outcomes in Assignment Plan after refresh", async () => {
    const queryClient = createTestQueryClient();
    const onPublishSuccess = vi.fn();
    const selectWorkspaceMock = vi.fn().mockResolvedValue(undefined);
    const workspace = buildWorkspace(selectWorkspaceMock);
    publishAdminAssignmentPlanVersionMock.mockResolvedValue(
      buildPublishResponse({
        blockPhase: "phase_2_queue",
        publishedCount: 0,
        queuedCount: 2,
      }),
    );

    const { result } = renderHookWithQueryClient(
      () =>
        useAdminCasesPlannerWorkspace({
          workspace,
          onPublishSuccess,
        }),
      { queryClient },
    );

    await act(async () => {
      await result.current.publishPreviewMutation.mutateAsync([]);
    });

    expect(applyAdminWorkspaceRefreshHintMock).toHaveBeenCalledTimes(1);
    expect(selectWorkspaceMock).not.toHaveBeenCalled();
    expect(workspace.navigateToWorkspace).not.toHaveBeenCalled();
    expect(onPublishSuccess).toHaveBeenCalledTimes(1);
    expect(result.current.publishedPreviewSyncError).toBeNull();
    expect(toastSuccessMock).toHaveBeenCalledWith(
      "Applied Assignment Plan v3. No live assignments were published; 2 row(s) remain in the admin queue.",
    );
  });

  it("returns to live when an unchanged accepted version becomes the live version", async () => {
    const queryClient = createTestQueryClient();
    const selectWorkspaceMock = vi.fn().mockResolvedValue(undefined);
    const workspace = buildWorkspace(selectWorkspaceMock);
    publishAdminAssignmentPlanVersionMock.mockResolvedValue(
      buildPublishResponse({
        blockPhase: "phase_2_queue",
        publishedCount: 0,
        queuedCount: 0,
      }),
    );

    const { result } = renderHookWithQueryClient(
      () => useAdminCasesPlannerWorkspace({ workspace }),
      { queryClient },
    );

    await act(async () => {
      await result.current.publishPreviewMutation.mutateAsync([]);
    });

    expect(selectWorkspaceMock).toHaveBeenCalledWith("browse", undefined);
    expect(workspace.navigateToWorkspace).not.toHaveBeenCalled();
    expect(toastSuccessMock).toHaveBeenCalledWith("Applied Assignment Plan v3 live.");
  });

  it("keeps mixed publish outcomes coherent by switching to live and reporting queued rows", async () => {
    const queryClient = createTestQueryClient();
    const selectWorkspaceMock = vi.fn().mockResolvedValue(undefined);
    const workspace = buildWorkspace(selectWorkspaceMock);
    publishAdminAssignmentPlanVersionMock.mockResolvedValue(
      buildPublishResponse({
        blockPhase: "phase_2_active",
        publishedCount: 2,
        queuedCount: 1,
      }),
    );

    const { result } = renderHookWithQueryClient(
      () => useAdminCasesPlannerWorkspace({ workspace }),
      { queryClient },
    );

    await act(async () => {
      await result.current.publishPreviewMutation.mutateAsync([]);
    });

    expect(selectWorkspaceMock).toHaveBeenCalledWith("browse", undefined);
    expect(workspace.navigateToWorkspace).not.toHaveBeenCalled();
    expect(toastSuccessMock).toHaveBeenCalledWith(
      "Applied Assignment Plan v3 live. 1 row(s) remain in the admin queue.",
    );
  });

  it("returns to live when queue-only work is applied on an already-active block", async () => {
    const queryClient = createTestQueryClient();
    const selectWorkspaceMock = vi.fn().mockResolvedValue(undefined);
    const workspace = buildWorkspace(selectWorkspaceMock);
    publishAdminAssignmentPlanVersionMock.mockResolvedValue(
      buildPublishResponse({
        blockPhase: "phase_2_active",
        publishedCount: 0,
        queuedCount: 1,
      }),
    );

    const { result } = renderHookWithQueryClient(
      () => useAdminCasesPlannerWorkspace({ workspace }),
      { queryClient },
    );

    await act(async () => {
      await result.current.publishPreviewMutation.mutateAsync([]);
    });

    expect(selectWorkspaceMock).toHaveBeenCalledWith("browse", undefined);
    expect(workspace.navigateToWorkspace).not.toHaveBeenCalled();
    expect(toastSuccessMock).toHaveBeenCalledWith(
      "Applied Assignment Plan v3. No live assignments were published; 1 row(s) remain in the admin queue.",
    );
  });

  it("preserves a retryable client-resync state when publish succeeds but navigation fails", async () => {
    const queryClient = createTestQueryClient();
    const onPublishSuccess = vi.fn();
    const selectWorkspaceMock = vi.fn().mockRejectedValue(new Error("Navigation failed"));
    const workspace = buildWorkspace(selectWorkspaceMock);

    const { result } = renderHookWithQueryClient(
      () =>
        useAdminCasesPlannerWorkspace({
          workspace,
          onPublishSuccess,
        }),
      { queryClient },
    );

    await act(async () => {
      await result.current.publishPreviewMutation.mutateAsync([]);
    });

    await waitFor(() => {
      expect(result.current.publishedPreviewSyncError).toBe(
        "Applied assignments successfully, but failed to refresh the workspace: Navigation failed",
      );
    });

    expect(publishAdminAssignmentPlanVersionMock).toHaveBeenCalledTimes(1);
    expect(onPublishSuccess).not.toHaveBeenCalled();
    expect(toastErrorMock).toHaveBeenCalledWith(
      "Applied assignments successfully, but failed to refresh the workspace: Navigation failed",
    );
    expect(
      queryClient.getQueryData(
        queryKeys.adminAssignmentPlan.plan("block-2", {
          acceptedVersionId: "accepted-version-3",
          source: "accepted_version",
        }),
      ),
    ).toEqual(buildPublishResponse().assignment_plan);
  });

  it("retries only the client resync after a publish-side success", async () => {
    const queryClient = createTestQueryClient();
    const onPublishSuccess = vi.fn();
    const selectWorkspaceMock = vi
      .fn()
      .mockRejectedValueOnce(new Error("Navigation failed"))
      .mockResolvedValueOnce(undefined);
    const workspace = buildWorkspace(selectWorkspaceMock);

    const { result } = renderHookWithQueryClient(
      () =>
        useAdminCasesPlannerWorkspace({
          workspace,
          onPublishSuccess,
        }),
      { queryClient },
    );

    await act(async () => {
      await result.current.publishPreviewMutation.mutateAsync([]);
    });

    await waitFor(() => {
      expect(result.current.publishedPreviewSyncError).not.toBeNull();
    });

    await act(async () => {
      await result.current.retryPublishSync();
    });

    await waitFor(() => {
      expect(result.current.publishedPreviewSyncError).toBeNull();
    });

    expect(publishAdminAssignmentPlanVersionMock).toHaveBeenCalledTimes(1);
    expect(applyAdminWorkspaceRefreshHintMock).toHaveBeenCalledTimes(2);
    expect(selectWorkspaceMock).toHaveBeenCalledTimes(2);
    expect(onPublishSuccess).toHaveBeenCalledTimes(1);
    expect(toastSuccessMock).toHaveBeenCalledWith("Applied Assignment Plan v3 live.");
  });

  it("blocks preview-changing actions while the preview surface is stale", async () => {
    const queryClient = createTestQueryClient();
    const workspace = {
      ...buildWorkspace(vi.fn().mockResolvedValue(undefined)),
      previewSurface: {
        ...previewSurfaceMeta({
          kind: "refresh_failed",
          message: "Preview refresh failed. refresh failed",
          title: "Preview refresh failed",
        }),
        state: "stale" as const,
        assignmentPlanState: buildPreviewSnapshot(),
        error: new Error("refresh failed"),
        errorMessage: "Preview refresh failed. refresh failed",
        isActionable: false,
        retry: vi.fn(async () => undefined),
      },
    };

    const { result } = renderHookWithQueryClient(
      () => useAdminCasesPlannerWorkspace({ workspace }),
      { queryClient },
    );

    await act(async () => {
      await expect(result.current.publishPreviewMutation.mutateAsync([])).rejects.toThrow(
        "Refresh the Assignment Plan before making changes.",
      );
      await expect(
        result.current.recomputeAndSavePreviewMutation.mutateAsync("block-2"),
      ).rejects.toThrow("Refresh the Assignment Plan before making changes.");
    });

    expect(publishAdminAssignmentPlanVersionMock).not.toHaveBeenCalled();
    expect(recomputeAdminAssignmentPlanWorkingDraftMock).not.toHaveBeenCalled();
    expect(saveAdminAssignmentPlanVersionMock).not.toHaveBeenCalled();
    expect(workspace.navigateToWorkspace).not.toHaveBeenCalled();
  });

  it("allows stale preview surfaces to recover through recompute", async () => {
    const queryClient = createTestQueryClient();
    const workspace = {
      ...buildWorkspace(vi.fn().mockResolvedValue(undefined)),
      previewSurface: {
        ...previewSurfaceMeta({
          kind: "stale_snapshot",
          message: "Preview refresh failed. stale accepted version",
          title: "Preview needs refresh",
        }),
        state: "stale" as const,
        assignmentPlanState: buildPreviewSnapshot(),
        error: new Error("stale accepted version"),
        errorMessage: "Preview refresh failed. stale accepted version",
        isActionable: false,
        retry: vi.fn(async () => undefined),
      },
    };

    const { result } = renderHookWithQueryClient(
      () => useAdminCasesPlannerWorkspace({ workspace }),
      { queryClient },
    );

    await act(async () => {
      await result.current.recomputePreviewMutation.mutateAsync("block-2");
    });

    expect(recomputeAdminAssignmentPlanWorkingDraftMock).toHaveBeenCalledWith("block-2", {});
    expect(
      queryClient.getQueryData(
        queryKeys.adminAssignmentPlan.plan("block-2", { source: "working_draft" }),
      ),
    ).toEqual(buildPreviewSnapshot());
    expect(workspace.navigateToWorkspace).not.toHaveBeenCalled();
  });

  it.each([
    ["accepted_version", { accepted_version_id: "accepted-version-3" }],
    ["latest_saved", { accepted_version_id: undefined }],
  ] as const)(
    "recovers stale %s preview by switching to the recomputed working draft",
    async (planSelection, searchOverrides) => {
      const queryClient = createTestQueryClient();
      const navigateToWorkspace = vi.fn().mockResolvedValue(undefined);
      const savedPreview = {
        ...buildPreviewSnapshot(),
        context: {
          ...buildPreviewSnapshot().context,
          accepted_version_id: searchOverrides.accepted_version_id ?? "accepted-version-3",
          plan_selection: planSelection,
          preview_source: planSelection,
        },
      } as AdminAssignmentPlan;
      const workspace = {
        ...buildWorkspace(vi.fn().mockResolvedValue(undefined)),
        navigateToWorkspace,
        assignmentPlanSelection: planSelection,
        requestedAcceptedVersionId: searchOverrides.accepted_version_id,
        resolvedAcceptedVersionId: searchOverrides.accepted_version_id,
        search: {
          ...buildWorkspace(vi.fn().mockResolvedValue(undefined)).search,
          ...searchOverrides,
          plan_selection: planSelection,
        },
        previewSurface: {
          ...previewSurfaceMeta({
            kind: "stale_snapshot",
            message: "Preview refresh failed. saved preview is stale",
            title: "Preview needs refresh",
          }),
          state: "stale" as const,
          assignmentPlanState: savedPreview,
          error: new Error("saved preview is stale"),
          errorMessage: "Preview refresh failed. saved preview is stale",
          isActionable: false,
          retry: vi.fn(async () => undefined),
        },
      };

      const { result } = renderHookWithQueryClient(
      () => useAdminCasesPlannerWorkspace({ workspace }),
      { queryClient },
    );

      await act(async () => {
        await result.current.recomputePreviewMutation.mutateAsync("block-2");
      });

      expect(recomputeAdminAssignmentPlanWorkingDraftMock).toHaveBeenCalledWith("block-2", {});
      expect(saveAdminAssignmentPlanVersionMock).not.toHaveBeenCalled();
      expect(navigateToWorkspace).toHaveBeenCalledTimes(1);
      const [navigateUpdater, replace] = navigateToWorkspace.mock.calls[0] ?? [];
      expect(replace).toBe(true);
      expect(typeof navigateUpdater).toBe("function");
      expect(
        (navigateUpdater as (current: AdminCasesWorkspaceState["search"]) => AdminCasesWorkspaceState["search"])(
          {
            accepted_version_id: searchOverrides.accepted_version_id,
            block_id: "block-2",
            page: 5,
            plan_selection: planSelection,
            view: "cases",
            workspace: "planner",
          },
        ),
      ).toMatchObject({
        accepted_version_id: undefined,
        block_id: "block-2",
        page: 1,
        plan_selection: "working_draft",
      });
    },
  );

  it("recomputes without client-supplied exclusions", async () => {
    const queryClient = createTestQueryClient();
    const workspace = buildWorkspace(vi.fn().mockResolvedValue(undefined));
    workspace.previewSurface = {
      ...workspace.previewSurface,
      assignmentPlanState: {
        ...buildPreviewSnapshot(),
        working_draft: {
          ...buildPreviewSnapshot().working_draft,
          exclusions_json: {
            "case-uuid-9": {
              anes_b_evaluation: ["user-9"],
            },
          },
        } as never,
      },
    } as AdminCasesWorkspaceState["previewSurface"];

    const { result } = renderHookWithQueryClient(
      () => useAdminCasesPlannerWorkspace({ workspace }),
      { queryClient },
    );

    await act(async () => {
      await result.current.recomputePreviewMutation.mutateAsync("block-2");
    });

    expect(recomputeAdminAssignmentPlanWorkingDraftMock).toHaveBeenCalledWith("block-2", {});
  });

  it("invalidates the centralized block graph after saving a block", async () => {
    const queryClient = createTestQueryClient();
    const workspace = buildWorkspace(vi.fn().mockResolvedValue(undefined));

    const { result } = renderHookWithQueryClient(
      () => useAdminCasesPlannerWorkspace({ workspace }),
      { queryClient },
    );

    await act(async () => {
      await result.current.saveBlockMutation.mutateAsync({
        display_label: "Block 2",
      } as never);
    });

    expect(saveBlockMock.mock.calls[0]?.[0]).toEqual({
      display_label: "Block 2",
    });
    expect(invalidateBlockGraphMock).toHaveBeenCalledWith(queryClient);
    expect(toastSuccessMock).toHaveBeenCalledWith("Saved block Block 2.");
  });

  it("recomputes and automatically saves a new snapshot from the updated draft", async () => {
    const queryClient = createTestQueryClient();
    const workspace = buildWorkspace(vi.fn().mockResolvedValue(undefined));
    const recomputedSnapshot = {
      ...buildPreviewSnapshot(),
      working_draft: {
        ...buildPreviewSnapshot().working_draft,
        planned_assignments_json: {
          "case-uuid-7": {
            anes_b_evaluation: "user-7",
          },
        },
      } as never,
    } as AdminAssignmentPlan;
    recomputeAdminAssignmentPlanWorkingDraftMock.mockResolvedValue({
      assignment_plan: recomputedSnapshot,
      refresh_hint: {
        affected_block_ids: ["block-2"],
        affected_case_ids: [],
        affected_task_ids: [],
        invalidate_case_lists: false,
        invalidate_planner: true,
        invalidate_task_lists: false,
      },
    });

    const { result } = renderHookWithQueryClient(
      () => useAdminCasesPlannerWorkspace({ workspace }),
      { queryClient },
    );

    await act(async () => {
      await result.current.recomputeAndSavePreviewMutation.mutateAsync("block-2");
    });

    expect(recomputeAdminAssignmentPlanWorkingDraftMock).toHaveBeenCalledWith("block-2", {});
    expect(saveAdminAssignmentPlanVersionMock).toHaveBeenCalledWith("block-2", {
      reviewed_working_draft_id: "draft-1",
      reviewed_working_draft_token: "draft-token-1",
    });
    expect(workspace.navigateToWorkspace).toHaveBeenCalled();
    expect(toastSuccessMock).toHaveBeenCalledWith(
      "Current plan recomputed and saved as Assignment Plan v4.",
    );
  });

  it.each([
    ["accepted version is stale", { is_stale: true }],
    ["scoring weights are stale", { has_current_scoring_weights: false }],
  ] as const)(
    "recomputes and saves an identical plan when the latest %s",
    async (_label, acceptedVersionOverrides) => {
      const queryClient = createTestQueryClient();
      const workspace = buildWorkspace(vi.fn().mockResolvedValue(undefined));
      const recomputedSnapshot =
        buildPreviewSnapshotWithLatestAcceptedVersion(acceptedVersionOverrides);
      recomputeAdminAssignmentPlanWorkingDraftMock.mockResolvedValue({
        assignment_plan: recomputedSnapshot,
        refresh_hint: buildPlannerRefreshHint(),
      });

      const { result } = renderHookWithQueryClient(
      () => useAdminCasesPlannerWorkspace({ workspace }),
      { queryClient },
    );

      await act(async () => {
        await result.current.recomputeAndSavePreviewMutation.mutateAsync("block-2");
      });

      expect(saveAdminAssignmentPlanVersionMock).toHaveBeenCalledWith("block-2", {
        reviewed_working_draft_id: "draft-1",
        reviewed_working_draft_token: "draft-token-1",
      });
      expect(toastInfoMock).not.toHaveBeenCalledWith(
        "Current plan recomputed. No differences from the latest saved plan. A new plan was not created.",
      );
    },
  );

  it.each([
    ["accepted version is stale", { is_stale: true }],
    ["scoring weights are stale", { has_current_scoring_weights: false }],
  ] as const)(
    "accepts an identical current plan when the latest %s",
    async (_label, acceptedVersionOverrides) => {
      const queryClient = createTestQueryClient();
      const workspace = buildWorkspace(vi.fn().mockResolvedValue(undefined));
      workspace.previewSurface = {
        ...workspace.previewSurface,
        assignmentPlanState:
          buildPreviewSnapshotWithLatestAcceptedVersion(acceptedVersionOverrides),
      } as AdminCasesWorkspaceState["previewSurface"];

      const { result } = renderHookWithQueryClient(
      () => useAdminCasesPlannerWorkspace({ workspace }),
      { queryClient },
    );

      await act(async () => {
        await result.current.maybeAcceptLatestPreviewVersion();
      });

      expect(saveAdminAssignmentPlanVersionMock).toHaveBeenCalledWith("block-2", {
        reviewed_working_draft_id: "draft-1",
        reviewed_working_draft_token: "draft-token-1",
      });
      expect(toastInfoMock).not.toHaveBeenCalledWith(
        "No differences from the latest saved plan. A new plan was not created.",
      );
    },
  );
});
