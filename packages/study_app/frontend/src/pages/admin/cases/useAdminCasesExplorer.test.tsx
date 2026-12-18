import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { AdminCasesWorkspaceState } from "../useAdminCasesWorkspace";
import { useAdminCasesExplorer } from "./useAdminCasesExplorer";

const useQueryMock = vi.fn();

vi.mock("@tanstack/react-query", () => ({
  useQuery: (options: unknown) => useQueryMock(options),
}));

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
  overrides: Partial<AdminCasesWorkspaceState> = {},
): AdminCasesWorkspaceState {
  return {
    currentPhase1BlockId: null,
    assignmentPreviewBlockId: null,
    auth: {
      hasRequiredRole: true,
      isAuthenticated: true,
    } as AdminCasesWorkspaceState["auth"],
    blocks: [],
    dashboard: undefined,
    mode: "preview",
    navigateToWorkspace: vi.fn(async () => undefined),
    phase2FocusBlockId: null,
    assignmentPlanSelection: "accepted_version",
    previewSurface: {
      actions: [],
      kind: "idle",
      message: "",
      title: "",
      errorMessage: null,
      isActionable: true,
      state: "ready",
      assignmentPlanState: {} as never,
      isRefreshing: false,
      retry: vi.fn(async () => undefined),
    },
    requestedAcceptedVersionId: "accepted-1",
    resolvedAcceptedVersionId: "accepted-1",
    resolvedBlockId: "block-1",
    retrySharedData: vi.fn(async () => undefined),
    retrySelectedCaseDetail: vi.fn(async () => undefined),
    retrySelectedTaskDetail: vi.fn(async () => undefined),
    search: {
      accepted_version_id: "accepted-1",
      block_id: "block-1",
      mode: "preview",
      page: 1,
      view: "cases",
      workspace: "planner",
    },
    selectBlock: vi.fn(async () => undefined),
    selectedBlockFromList: null,
    selectedCaseDetail: null,
    selectedCaseDetailErrorMessage: null,
    selectedCaseQuery: {} as never,
    selectedTaskDetail: null,
    selectedTaskDetailErrorMessage: null,
    selectedTaskDetailQuery: {} as never,
    selectableBlocks: [],
    selectWorkspace: vi.fn(async () => undefined),
    selectWorkspaceMode: vi.fn(async () => undefined),
    selectWorkspaceView: vi.fn(async () => undefined),
    sharedError: false,
    sharedLoading: false,
    view: "cases",
    workspace: "planner",
    ...overrides,
  };
}

describe("useAdminCasesExplorer", () => {
  beforeEach(() => {
    useQueryMock.mockReset();
  });

  it("keeps preview case and timeline queries disabled until preview bootstrap succeeds", () => {
    useQueryMock.mockImplementation((options: { enabled?: boolean }) => ({
      data: undefined,
      isError: false,
      isFetching: false,
      isLoading: false,
      isSuccess: false,
      ...options,
    }));

    renderHook(() =>
      useAdminCasesExplorer({
        timelineTarget: {
          caseDisplayName: "Case 1",
          caseId: "case-1",
        },
        workspace: buildWorkspace({
          previewSurface: {
            ...previewSurfaceMeta({
              kind: "loading_assignment_plan",
              message: "Loading preview.",
              title: "Loading Assignment Plan preview",
            }),
            errorMessage: null,
            isActionable: false,
            retry: vi.fn(async () => undefined),
            assignmentPlanState: null,
            stage: "assignment_plan",
            state: "loading",
          },
        }),
      }),
    );

    expect(useQueryMock).toHaveBeenCalledTimes(2);
    expect(useQueryMock.mock.calls.every(([options]) => options.enabled === false)).toBe(true);
  });

  it("does not throw while building case and timeline keys for invalid accepted-version route state", () => {
    useQueryMock.mockImplementation((options: { enabled?: boolean }) => ({
      data: undefined,
      isError: false,
      isFetching: false,
      isLoading: false,
      isSuccess: false,
      ...options,
    }));

    expect(() =>
      renderHook(() =>
        useAdminCasesExplorer({
          timelineTarget: {
            caseDisplayName: "Case 1",
            caseId: "case-1",
          },
          workspace: buildWorkspace({
            assignmentPlanSelection: "accepted_version",
            previewSurface: {
              ...previewSurfaceMeta({
                kind: "invalid_source",
                message:
                  "Preview refresh failed. Accepted-version preview source requires accepted_version_id.",
                title: "Preview source needs attention",
              }),
              error: new Error("Accepted-version preview source requires accepted_version_id."),
              errorMessage:
                "Preview refresh failed. Accepted-version preview source requires accepted_version_id.",
              isActionable: false,
              retry: vi.fn(async () => undefined),
              assignmentPlanState: null,
              stage: "assignment_plan",
              state: "error",
            },
            requestedAcceptedVersionId: undefined,
            resolvedAcceptedVersionId: undefined,
            search: {
              block_id: "block-1",
              mode: "preview",
              page: 1,
              plan_selection: "accepted_version",
              view: "cases",
              workspace: "planner",
            },
          }),
        }),
      ),
    ).not.toThrow();

    expect(useQueryMock).toHaveBeenCalledTimes(2);
    expect(useQueryMock.mock.calls.every(([options]) => options.enabled === false)).toBe(true);
    expect(useQueryMock.mock.calls[1]?.[0].queryKey[1]).toMatchObject({
      acceptedVersionId: null,
      planSelection: "invalid",
    });
  });

  it("preserves invalid explicit preview source state in disabled case keys and placeholder context", () => {
    useQueryMock.mockImplementation((options: { enabled?: boolean }) => ({
      data: undefined,
      isError: false,
      isFetching: false,
      isLoading: false,
      isSuccess: false,
      ...options,
    }));

    const { result } = renderHook(() =>
      useAdminCasesExplorer({
        timelineTarget: {
          caseDisplayName: "Case 1",
          caseId: "case-1",
        },
        workspace: buildWorkspace({
          assignmentPlanSelection: undefined,
          previewSurface: {
            ...previewSurfaceMeta({
              kind: "invalid_source",
              message: "Preview refresh failed. Preview source selection is invalid.",
              title: "Preview source needs attention",
            }),
            error: new Error("Preview source selection is invalid."),
            errorMessage: "Preview refresh failed. Preview source selection is invalid.",
            isActionable: false,
            retry: vi.fn(async () => undefined),
            assignmentPlanState: null,
            stage: "assignment_plan",
            state: "error",
          },
          requestedAcceptedVersionId: undefined,
          resolvedAcceptedVersionId: undefined,
          search: {
            block_id: "block-1",
            mode: "preview",
            page: 1,
            plan_selection: "server_default" as never,
            view: "cases",
            workspace: "planner",
          },
        }),
      }),
    );

    expect(useQueryMock).toHaveBeenCalledTimes(2);
    expect(useQueryMock.mock.calls.every(([options]) => options.enabled === false)).toBe(true);
    expect(useQueryMock.mock.calls[0]?.[0].queryKey[1]).toMatchObject({
      plan_selection: "server_default",
    });
    expect(useQueryMock.mock.calls[0]?.[0].queryKey[1]).not.toMatchObject({
      plan_selection: "working_draft",
    });
    expect(useQueryMock.mock.calls[1]?.[0].queryKey[1]).toMatchObject({
      planSelection: "invalid",
      previewSource: {
        plan_selection: "invalid",
        requested_plan_selection: "server_default",
      },
    });
    expect(result.current.explorer.context).toMatchObject({
      plan_selection: "server_default",
      preview_source: "server_default",
    });
  });

  it("keeps read-only preview case and timeline queries enabled while the preview surface is stale", () => {
    useQueryMock.mockImplementation((options: { enabled?: boolean }) => ({
      data: undefined,
      isError: false,
      isFetching: false,
      isLoading: false,
      isSuccess: false,
      ...options,
    }));

    renderHook(() =>
      useAdminCasesExplorer({
        timelineTarget: {
          caseDisplayName: "Case 1",
          caseId: "case-1",
        },
        workspace: buildWorkspace({
          previewSurface: {
            ...previewSurfaceMeta({
              kind: "stale_snapshot",
              message: "Preview needs refresh.",
              title: "Preview needs refresh",
            }),
            error: new Error("Preview needs refresh."),
            errorMessage: "Preview needs refresh.",
            isActionable: false,
            retry: vi.fn(async () => undefined),
            assignmentPlanState: {} as never,
            state: "stale",
          },
        }),
      }),
    );

    expect(useQueryMock).toHaveBeenCalledTimes(2);
    expect(useQueryMock.mock.calls.every(([options]) => options.enabled === true)).toBe(true);
  });

  it("serializes live case filters through the live status domain", () => {
    useQueryMock.mockImplementation((options: { enabled?: boolean }) => ({
      data: undefined,
      isError: false,
      isFetching: false,
      isLoading: false,
      isSuccess: false,
      ...options,
    }));

    renderHook(() =>
      useAdminCasesExplorer({
        timelineTarget: null,
        workspace: buildWorkspace({
          mode: "live",
          previewSurface: {
            actions: [],
            kind: "idle",
            message: "",
            title: "",
            errorMessage: null,
            isActionable: false,
            retry: vi.fn(async () => undefined),
            assignmentPlanState: null,
            state: "idle",
          },
          search: {
            a_status: "not_applicable",
            b_status: "not_applicable",
            c_status: "not_applicable",
            d_status: "not_applicable",
            block_id: "block-1",
            mode: "live",
            page: 1,
            view: "cases",
            workspace: "browse",
          },
          view: "cases",
          workspace: "browse",
        }),
      }),
    );

    const caseQueryKey = useQueryMock.mock.calls[0][0].queryKey;
    expect(caseQueryKey[1]).toMatchObject({
      a_status: "not_applicable",
      b_status: undefined,
      c_status: undefined,
      d_status: undefined,
    });
  });
});
