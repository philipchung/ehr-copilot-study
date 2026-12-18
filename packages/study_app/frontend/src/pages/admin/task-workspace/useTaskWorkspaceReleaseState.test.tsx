import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  previewBulkRelease,
  previewReleaseTask,
  releaseBulkTasks,
  releaseTask,
} from "../../../api/admin";
import { applyAdminWorkspaceRefreshHint } from "../../../api/queryInvalidation";
import type {
  AdminWorkspaceTaskListItem,
  BulkReleasePreviewResponse,
  ReleasePreviewResponse,
  ReleaseCommandTarget,
} from "../../../api/admin";
import { createTestQueryClient } from "../../../test/queryClient";
import { useTaskWorkspaceReleaseState } from "./useTaskWorkspaceReleaseState";

const toastMocks = vi.hoisted(() => ({
  error: vi.fn(),
  info: vi.fn(),
  show: vi.fn(),
  success: vi.fn(),
}));

vi.mock("../../../api/admin", async () => {
  const actual = await vi.importActual<typeof import("../../../api/admin")>(
    "../../../api/admin",
  );
  return {
    ...actual,
    previewBulkRelease: vi.fn(),
    previewReleaseTask: vi.fn(),
    releaseBulkTasks: vi.fn(),
    releaseTask: vi.fn(),
  };
});

vi.mock("../../../api/queryInvalidation", () => ({
  adminWorkspaceRefreshPresets: {
    adminAction: {
      includeAdminActionSurfaces: true,
    },
  },
  applyAdminWorkspaceRefreshHint: vi.fn(),
}));

vi.mock("../../../components/common/ToastProvider", () => ({
  useToast: () => toastMocks,
}));

const previewReleaseTaskMock = vi.mocked(previewReleaseTask);
const previewBulkReleaseMock = vi.mocked(previewBulkRelease);
const releaseTaskMock = vi.mocked(releaseTask);
const releaseBulkTasksMock = vi.mocked(releaseBulkTasks);
const applyAdminWorkspaceRefreshHintMock = vi.mocked(applyAdminWorkspaceRefreshHint);

const refreshHint = {
  affected_block_ids: ["block-preview"],
  affected_case_ids: ["CASE001"],
  affected_task_ids: ["TASK-1"],
  invalidate_case_lists: true,
  invalidate_planner: true,
  invalidate_task_lists: true,
};

function deferredPromise<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, reject, resolve };
}

function buildTask(
  overrides: Partial<AdminWorkspaceTaskListItem> = {},
): AdminWorkspaceTaskListItem {
  return {
    case_id: "CASE001",
    case_uuid: "case-uuid-1",
    case_display_name: "CASE001 · Example",
    block_id: "block-live",
    block_label: "Block Live",
    assignment_block_id: "block-preview",
    assignment_block_label: "Block Preview",
    accrual_block_id: "block-accrual",
    accrual_block_label: "Block Accrual",
    index_accrued_at: "2026-03-01T00:00:00Z",
    is_carry_forward: false,
    subset_selected: true,
    role: "B",
    case_status: "case_phase_2_active",
    participant_count: 0,
    assignment_attention_state: "clear",
    active_assignment_concern_status: null,
    has_protocol_deviation: false,
    current: {
      task_id: "TASK-1",
      task_uuid: "task-uuid-1",
      workstream_id: "WS-1",
      workflow_step_id: "STEP-1",
      assignee_user_id: "user-1",
      current_assignment_decision_id: "assignment-1",
      current_work_artifact_id: "artifact-1",
      assignee_display_name: "Dr. Reviewer",
      status: "task_assigned",
      task_step: "task_started",
      due_at: "2026-03-02T00:00:00Z",
      opened_at: null,
      started_at: null,
      submitted_at: null,
      locked_at: null,
      candidate_count: 0,
      informational_only: false,
      unassignable: false,
    },
    lifecycle: {
      release_action: {
        kind: "enabled",
        assignee_user_id: "user-1",
        assignment_decision_id: "assignment-1",
        task_id: "TASK-1",
        task_uuid: "task-uuid-1",
        task_work_artifact_id: "artifact-1",
        role: "B",
        reason_code: null,
        reason: null,
        authority_key: "authority-1",
        restriction_effects: {
          will_ensure_restrictions: true,
          ensure_count: 1,
          create_new_count: 1,
          reuse_existing_count: 0,
          restricted_user_ids: ["user-1"],
        },
      },
      findings: [],
      finding_summary: {
        status: "none",
        primary_code: null,
        categories: [],
      },
    },
    ...overrides,
  } as AdminWorkspaceTaskListItem;
}

const restrictionEffects = {
  will_ensure_restrictions: true,
  ensure_count: 1,
  create_new_count: 1,
  reuse_existing_count: 0,
  restricted_user_ids: ["user-1"],
};

const bulkTargets: ReleaseCommandTarget[] = [
  {
    assignee_user_id: "user-1",
    assignment_decision_id: "assignment-1",
    authority_key: "authority-1",
    task_id: "TASK-1",
    task_uuid: "task-uuid-1",
    task_work_artifact_id: "artifact-1",
    role: "B",
  },
  {
    assignee_user_id: "user-2",
    assignment_decision_id: "assignment-2",
    authority_key: "authority-2",
    task_id: "TASK-2",
    task_uuid: "task-uuid-2",
    task_work_artifact_id: "artifact-2",
    role: "C",
  },
];

const thirdBulkTarget: ReleaseCommandTarget = {
  assignee_user_id: "user-3",
  assignment_decision_id: "assignment-3",
  authority_key: "authority-3",
  task_id: "TASK-3",
  task_uuid: "task-uuid-3",
  task_work_artifact_id: "artifact-3",
  role: "D",
};

function releasePreviewTarget(target: ReleaseCommandTarget) {
  const { authority_key: _authorityKey, ...previewTarget } = target;
  return previewTarget;
}

function buildReleasePreview(
  task: AdminWorkspaceTaskListItem,
  overrides: Partial<ReleasePreviewResponse> & {
    command_target?: ReleaseCommandTarget | null;
  } = {},
): ReleasePreviewResponse {
  const action = task.lifecycle?.release_action;
  if (!action) {
    throw new Error("Test release preview requires lifecycle release authority.");
  }
  const commandTarget = {
    assignee_user_id: action.assignee_user_id!,
    assignment_decision_id: action.assignment_decision_id!,
    authority_key: action.authority_key!,
    task_id: action.task_id!,
    task_uuid: action.task_uuid!,
    task_work_artifact_id: action.task_work_artifact_id!,
    role: action.role,
  };
  return {
    release_action: {
      kind: action.kind,
      assignee_user_id: action.assignee_user_id,
      assignment_decision_id: action.assignment_decision_id,
      authority_key: action.authority_key,
      task_id: action.task_id,
      task_uuid: action.task_uuid,
      task_work_artifact_id: action.task_work_artifact_id,
      role: action.role,
      reason_code: action.reason_code,
      reason: action.reason,
      restriction_effects: action.restriction_effects,
    },
    target_task: {
      task_id: task.current.task_id ?? "TASK-1",
      task_uuid: task.current.task_uuid ?? "task-uuid-1",
      case_id: task.case_id,
      case_uuid: task.case_uuid,
      case_display_name: task.case_display_name,
      workstream_id: task.current.workstream_id ?? "WS-1",
      workflow_step_id: task.current.workflow_step_id ?? "STEP-1",
      role: task.role,
      assignee_user_id: task.current.assignee_user_id,
      assignee_display_name: task.current.assignee_display_name,
      status: (task.current.status ?? "task_assigned") as ReleasePreviewResponse["target_task"]["status"],
      task_step: (task.current.task_step ??
        "task_started") as ReleasePreviewResponse["target_task"]["task_step"],
      due_at: task.current.due_at,
    },
    affected_tasks: [],
    affected_assignments: [],
    affected_task_count: 1,
    affected_assignment_count: 1,
    restriction_effects: restrictionEffects,
    command_target: commandTarget,
    ...overrides,
  } as ReleasePreviewResponse;
}

function releaseTargetFromTask(task: AdminWorkspaceTaskListItem) {
  const action = task.lifecycle?.release_action;
  if (!action?.task_id || !action.task_uuid) {
    throw new Error("Test release target requires lifecycle release authority.");
  }
  return {
    caseDisplayName: task.case_display_name,
    caseId: task.case_id,
    role: task.role,
    assigneeUserId: action.assignee_user_id!,
    assignmentDecisionId: action.assignment_decision_id!,
    authorityKey: action.authority_key!,
    willEnsureRestrictions:
      action?.restriction_effects?.will_ensure_restrictions ?? false,
    taskId: action.task_id,
    taskUuid: action.task_uuid,
    taskWorkArtifactId: action.task_work_artifact_id!,
  };
}

function buildBulkReleasePreview(
  overrides: Partial<BulkReleasePreviewResponse> & {
    command_targets?: ReleaseCommandTarget[] | null;
  } = {},
): BulkReleasePreviewResponse {
  const releaseActions = overrides.release_actions ?? bulkTargets.map((target) => ({
    kind: "enabled" as const,
    assignee_user_id: target.assignee_user_id,
    assignment_decision_id: target.assignment_decision_id,
    authority_key: target.authority_key,
    task_id: target.task_id,
    task_uuid: target.task_uuid,
    task_work_artifact_id: target.task_work_artifact_id,
    role: target.role,
    reason_code: null,
    reason: null,
    restriction_effects: restrictionEffects,
  }));
  const hasCommandTargetsOverride = Object.prototype.hasOwnProperty.call(
    overrides,
    "command_targets",
  );
  const commandTargets = hasCommandTargetsOverride
    ? overrides.command_targets
    : releaseActions.map((action) => ({
        assignee_user_id: action.assignee_user_id!,
        assignment_decision_id: action.assignment_decision_id!,
        authority_key: action.authority_key!,
        task_id: action.task_id!,
        task_uuid: action.task_uuid!,
        task_work_artifact_id: action.task_work_artifact_id!,
        role: action.role,
      }));
  return {
    release_actions: releaseActions,
    affected_tasks: [],
    affected_assignments: [],
    affected_task_count: 2,
    affected_assignment_count: 2,
    restriction_effects: restrictionEffects,
    ...overrides,
    command_targets: commandTargets,
  } as BulkReleasePreviewResponse;
}

describe("useTaskWorkspaceReleaseState", () => {
  beforeEach(() => {
    previewReleaseTaskMock.mockReset();
    previewBulkReleaseMock.mockReset();
    releaseTaskMock.mockReset();
    releaseBulkTasksMock.mockReset();
    applyAdminWorkspaceRefreshHintMock.mockReset();
    toastMocks.error.mockReset();
    toastMocks.info.mockReset();
    toastMocks.show.mockReset();
    toastMocks.success.mockReset();
  });

  it("loads release impact and invalidates admin-action surfaces after release", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask();
    const preview = buildReleasePreview(task);
    previewReleaseTaskMock.mockResolvedValue(preview);
    releaseTaskMock.mockResolvedValue({
      status: "released",
      affected_task_count: 1,
      refresh_hint: refreshHint,
    });
    applyAdminWorkspaceRefreshHintMock.mockResolvedValue(undefined);

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: [task.current.task_id!],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadReleasePreviewForTarget(releaseTargetFromTask(task));
    });

    await waitFor(() => {
      expect(result.current.releaseDialog?.loading).toBe(false);
    });

    expect(result.current.releaseDialog?.preview).toEqual(preview);
    expect(previewReleaseTaskMock).toHaveBeenCalledWith({
      assignee_user_id: "user-1",
      assignment_decision_id: "assignment-1",
      task_id: "TASK-1",
      task_uuid: "task-uuid-1",
      task_work_artifact_id: "artifact-1",
      role: "B",
    });

    await act(async () => {
      await result.current.confirmRelease();
    });

    expect(releaseTaskMock).toHaveBeenCalledWith(
      {
        assignee_user_id: "user-1",
        assignment_decision_id: "assignment-1",
        authority_key: "authority-1",
        task_id: "TASK-1",
        task_uuid: "task-uuid-1",
        task_work_artifact_id: "artifact-1",
        role: "B",
      },
      "Manual release for reassignment review",
      undefined,
    );
    expect(applyAdminWorkspaceRefreshHintMock).toHaveBeenCalledWith(expect.any(QueryClient), {
      caseDetailContext: undefined,
      includeAdminActionSurfaces: true,
      refreshHint,
    });
    expect(toastMocks.success).toHaveBeenCalledWith("Released TASK-1 for reassignment.");
  });

  it("canonicalizes latest-saved release refresh context without a preview-source accepted version", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask();
    previewReleaseTaskMock.mockResolvedValue(buildReleasePreview(task));
    releaseTaskMock.mockResolvedValue({
      status: "released",
      affected_task_count: 1,
      refresh_hint: refreshHint,
    });
    applyAdminWorkspaceRefreshHintMock.mockResolvedValue(undefined);

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        caseDetailContext: {
          accepted_version_id: "accepted-version-3",
          block_id: "block-preview",
          latest_saved_version_id: "accepted-version-3",
          mode: "preview",
          plan_selection: "latest_saved",
        },
        queryClient: createTestQueryClient(),
        search: {
          block_id: "block-preview",
          mode: "preview",
          plan_selection: "latest_saved",
          workspace: "planner",
        },
        selectedTaskIdList: [task.current.task_id!],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadReleasePreviewForTarget(releaseTargetFromTask(task));
    });
    await waitFor(() => {
      expect(result.current.releaseDialog?.loading).toBe(false);
    });

    await act(async () => {
      await result.current.confirmRelease();
    });

    expect(applyAdminWorkspaceRefreshHintMock).toHaveBeenCalledWith(expect.any(QueryClient), {
      caseDetailContext: {
        accepted_version_id: undefined,
        block_id: "block-preview",
        latest_saved_version_id: "accepted-version-3",
        mode: "preview",
        plan_selection: "latest_saved",
      },
      includeAdminActionSurfaces: true,
      refreshHint,
    });
  });

  it("preserves accepted-version release refresh context ids", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask();
    previewReleaseTaskMock.mockResolvedValue(buildReleasePreview(task));
    releaseTaskMock.mockResolvedValue({
      status: "released",
      affected_task_count: 1,
      refresh_hint: refreshHint,
    });
    applyAdminWorkspaceRefreshHintMock.mockResolvedValue(undefined);

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        caseDetailContext: {
          accepted_version_id: "accepted-version-3",
          block_id: "block-preview",
          mode: "preview",
          plan_selection: "accepted_version",
        },
        queryClient: createTestQueryClient(),
        search: {
          block_id: "block-preview",
          mode: "preview",
          plan_selection: "accepted_version",
          workspace: "planner",
        },
        selectedTaskIdList: [task.current.task_id!],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadReleasePreviewForTarget(releaseTargetFromTask(task));
    });
    await waitFor(() => {
      expect(result.current.releaseDialog?.loading).toBe(false);
    });

    await act(async () => {
      await result.current.confirmRelease();
    });

    expect(applyAdminWorkspaceRefreshHintMock).toHaveBeenCalledWith(expect.any(QueryClient), {
      caseDetailContext: {
        accepted_version_id: "accepted-version-3",
        block_id: "block-preview",
        mode: "preview",
        plan_selection: "accepted_version",
      },
      includeAdminActionSurfaces: true,
      refreshHint,
    });
  });

  it("loads single-task release preview from the release action task id", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask({
      lifecycle: {
        release_action: {
          kind: "enabled",
          assignee_user_id: "user-1",
          assignment_decision_id: "assignment-1",
          authority_key: "authority-1",
          task_id: "RELEASE-ACTION-TASK-1",
          task_uuid: "release-action-task-uuid-1",
          task_work_artifact_id: "artifact-1",
          role: "B",
          reason_code: null,
          reason: null,
          restriction_effects: {
            will_ensure_restrictions: true,
            ensure_count: 1,
            create_new_count: 1,
            reuse_existing_count: 0,
            restricted_user_ids: ["user-1"],
          },
        },
        findings: [],
        finding_summary: {
          status: "none",
          primary_code: null,
          categories: [],
        },
      },
    });
    previewReleaseTaskMock.mockResolvedValue(buildReleasePreview(task));

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: [task.current.task_id!],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadReleasePreviewForTarget(releaseTargetFromTask(task));
    });

    expect(previewReleaseTaskMock).toHaveBeenCalledWith({
      assignee_user_id: "user-1",
      assignment_decision_id: "assignment-1",
      task_id: "RELEASE-ACTION-TASK-1",
      task_uuid: "release-action-task-uuid-1",
      task_work_artifact_id: "artifact-1",
      role: "B",
    });
    expect(result.current.releaseDialog?.target.taskId).toBe("RELEASE-ACTION-TASK-1");
  });

  it("loads single-task release preview from lifecycle authority without restriction effects", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask({
      lifecycle: {
        release_action: {
          kind: "enabled",
          assignee_user_id: "user-1",
          assignment_decision_id: "assignment-1",
          authority_key: "authority-1",
          task_id: "RELEASE-ACTION-TASK-1",
          task_uuid: "release-action-task-uuid-1",
          task_work_artifact_id: "artifact-1",
          role: "B",
          reason_code: null,
          reason: null,
          restriction_effects: undefined as never,
        },
        findings: [],
        finding_summary: {
          status: "none",
          primary_code: null,
          categories: [],
        },
      },
    });
    previewReleaseTaskMock.mockResolvedValue(
      buildReleasePreview(task, {
        release_action: {
          kind: "enabled",
          assignee_user_id: "user-1",
          assignment_decision_id: "assignment-1",
          authority_key: "authority-1",
          task_id: "RELEASE-ACTION-TASK-1",
          task_uuid: "release-action-task-uuid-1",
          task_work_artifact_id: "artifact-1",
          role: "B",
          reason_code: null,
          reason: null,
          restriction_effects: restrictionEffects,
        },
      }),
    );

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: [task.current.task_id!],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadReleasePreviewForTarget(releaseTargetFromTask(task));
    });

    expect(previewReleaseTaskMock).toHaveBeenCalledWith({
      assignee_user_id: "user-1",
      assignment_decision_id: "assignment-1",
      task_id: "RELEASE-ACTION-TASK-1",
      task_uuid: "release-action-task-uuid-1",
      task_work_artifact_id: "artifact-1",
      role: "B",
    });
    expect(result.current.releaseDialog?.loading).toBe(false);
    expect(result.current.releaseDialog?.preview?.release_action.restriction_effects).toEqual(
      restrictionEffects,
    );
    expect(result.current.releaseDialogCanConfirm).toBe(true);
  });

  it("rejects single-task release previews without matching executable authority", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask();
    previewReleaseTaskMock.mockResolvedValue(
      buildReleasePreview(task, {
        release_action: {
          ...buildReleasePreview(task).release_action,
          task_uuid: "stale-preview-task-uuid",
        },
      }),
    );

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: [task.current.task_id!],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadReleasePreviewForTarget(releaseTargetFromTask(task));
    });

    expect(result.current.releaseDialog?.loading).toBe(false);
    expect(result.current.releaseDialog?.preview).toBeNull();
    expect(result.current.releaseDialog?.error).toBe(
      "Release authority changed. Reopen the release dialog and try again.",
    );

    await act(async () => {
      await result.current.confirmRelease();
    });

    expect(releaseTaskMock).not.toHaveBeenCalled();
  });

  it("keeps single-task release preview confirmation unavailable without refreshed restriction effects", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask();
    previewReleaseTaskMock.mockResolvedValue(
      buildReleasePreview(task, {
        release_action: {
          ...buildReleasePreview(task).release_action,
          restriction_effects: undefined,
        },
      }),
    );

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: [task.current.task_id!],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadReleasePreviewForTarget(releaseTargetFromTask(task));
    });

    expect(result.current.releaseDialog?.preview).toBeNull();
    expect(result.current.releaseDialogCanConfirm).toBe(false);

    await act(async () => {
      await result.current.confirmRelease();
    });

    expect(releaseTaskMock).not.toHaveBeenCalled();
  });

  it("revalidates single-task release preview authority before confirm", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask();
    previewReleaseTaskMock.mockResolvedValue(buildReleasePreview(task));
    releaseTaskMock.mockResolvedValue({
      status: "released",
      affected_task_count: 1,
      refresh_hint: refreshHint,
    });

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: [task.current.task_id!],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadReleasePreviewForTarget(releaseTargetFromTask(task));
    });

    await act(async () => {
      result.current.setReleaseDialog((current) =>
        current && current.preview
          ? {
              ...current,
              preview: {
                ...current.preview,
                release_action: {
                  ...current.preview.release_action,
                  kind: "disabled",
                  reason_code: "task_terminal",
                },
              },
            }
          : current,
      );
    });

    await act(async () => {
      await result.current.confirmRelease();
    });

    expect(releaseTaskMock).not.toHaveBeenCalled();
    expect(toastMocks.error).toHaveBeenCalledWith(
      "Release preview is no longer current. Reopen the release dialog and try again.",
    );
  });

  it("loads release impact from a case-detail release target", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask();
    const preview = buildReleasePreview(task);
    previewReleaseTaskMock.mockResolvedValue(preview);

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: [],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadReleasePreviewForTarget({
        assigneeUserId: "user-1",
        assignmentDecisionId: "assignment-1",
        authorityKey: "authority-1",
        caseDisplayName: "CASE001 · Example",
        caseId: "CASE001",
        role: "B",
        willEnsureRestrictions: true,
        taskId: "TASK-1",
        taskUuid: "task-uuid-1",
        taskWorkArtifactId: "artifact-1",
      });
    });

    await waitFor(() => {
      expect(result.current.releaseDialog?.loading).toBe(false);
    });

    expect(previewReleaseTaskMock).toHaveBeenCalledWith({
      assignee_user_id: "user-1",
      assignment_decision_id: "assignment-1",
      task_id: "TASK-1",
      task_uuid: "task-uuid-1",
      task_work_artifact_id: "artifact-1",
      role: "B",
    });
    expect(result.current.releaseDialog?.target).toEqual({
      assigneeUserId: "user-1",
      assignmentDecisionId: "assignment-1",
      authorityKey: "authority-1",
      caseDisplayName: "CASE001 · Example",
      caseId: "CASE001",
      role: "B",
      willEnsureRestrictions: true,
      taskId: "TASK-1",
      taskUuid: "task-uuid-1",
      taskWorkArtifactId: "artifact-1",
    });
    expect(result.current.releaseDialog?.preview).toEqual(preview);
  });

  it("ignores stale single-task release preview responses", async () => {
    const setSelectedRowIds = vi.fn();
    const firstTask = buildTask();
    const secondTask = buildTask({
      case_id: "CASE002",
      case_uuid: "case-uuid-2",
      case_display_name: "CASE002 · Example",
      current: {
        ...buildTask().current,
        assignee_user_id: "user-2",
        current_assignment_decision_id: "assignment-2",
        current_work_artifact_id: "artifact-2",
        task_id: "TASK-2",
        task_uuid: "task-uuid-2",
      },
      lifecycle: {
        release_action: {
          kind: "enabled",
          assignee_user_id: "user-2",
          assignment_decision_id: "assignment-2",
          authority_key: "authority-2",
          task_id: "TASK-2",
          task_uuid: "task-uuid-2",
          task_work_artifact_id: "artifact-2",
          role: "B",
          reason_code: null,
          reason: null,
          restriction_effects: {
            will_ensure_restrictions: true,
            ensure_count: 1,
            create_new_count: 1,
            reuse_existing_count: 0,
            restricted_user_ids: ["user-2"],
          },
        },
        findings: [],
        finding_summary: {
          status: "none",
          primary_code: null,
          categories: [],
        },
      },
    });
    const firstDeferred = deferredPromise<ReleasePreviewResponse>();
    const secondDeferred = deferredPromise<ReleasePreviewResponse>();
    const firstPreview = buildReleasePreview(firstTask);
    const secondPreview = buildReleasePreview(secondTask);
    previewReleaseTaskMock
      .mockReturnValueOnce(firstDeferred.promise)
      .mockReturnValueOnce(secondDeferred.promise);

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: [firstTask.current.task_id!],
        setSelectedRowIds,
      }),
    );

    let firstLoad!: Promise<void>;
    let secondLoad!: Promise<void>;
    act(() => {
      firstLoad = result.current.loadReleasePreviewForTarget(releaseTargetFromTask(firstTask));
    });
    act(() => {
      secondLoad = result.current.loadReleasePreviewForTarget(releaseTargetFromTask(secondTask));
    });

    await act(async () => {
      secondDeferred.resolve(secondPreview);
      await secondLoad;
    });
    expect(result.current.releaseDialog?.target.taskId).toBe("TASK-2");
    expect(result.current.releaseDialog?.preview).toEqual(secondPreview);

    await act(async () => {
      firstDeferred.resolve(firstPreview);
      await firstLoad;
    });
    expect(result.current.releaseDialog?.target.taskId).toBe("TASK-2");
    expect(result.current.releaseDialog?.preview).toEqual(secondPreview);
  });

  it("does not reopen single-task release dialog after close before preview resolves", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask();
    const deferred = deferredPromise<ReleasePreviewResponse>();
    previewReleaseTaskMock.mockReturnValueOnce(deferred.promise);

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: [task.current.task_id!],
        setSelectedRowIds,
      }),
    );

    let load!: Promise<void>;
    act(() => {
      load = result.current.loadReleasePreviewForTarget(releaseTargetFromTask(task));
    });
    act(() => {
      result.current.setReleaseDialog(null);
    });

    await act(async () => {
      deferred.resolve(buildReleasePreview(task));
      await load;
    });

    expect(result.current.releaseDialog).toBeNull();
  });

  it("closes a Planner release dialog when release task-card capability is lost", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask();
    previewReleaseTaskMock.mockResolvedValue(buildReleasePreview(task));
    const queryClient = createTestQueryClient();

    const { result, rerender } = renderHook(
      ({ canConfirmReleaseDialog }: { canConfirmReleaseDialog: boolean }) =>
        useTaskWorkspaceReleaseState({
          canConfirmReleaseDialog,
          caseDetailContext: {
            block_id: "block-preview",
            mode: "preview",
          },
          queryClient,
          search: {
            block_id: "block-preview",
            focus_case_id: "CASE001",
            mode: "preview",
            workspace: "planner",
          },
          selectedTaskIdList: [task.current.task_id!],
          setSelectedRowIds,
        }),
      { initialProps: { canConfirmReleaseDialog: true } },
    );

    await act(async () => {
      await result.current.loadReleasePreviewForTarget(releaseTargetFromTask(task));
    });
    await waitFor(() => {
      expect(result.current.releaseDialog?.loading).toBe(false);
    });

    rerender({ canConfirmReleaseDialog: false });

    await waitFor(() => {
      expect(result.current.releaseDialog).toBeNull();
    });

    await act(async () => {
      await result.current.confirmRelease();
    });

    expect(releaseTaskMock).not.toHaveBeenCalled();
  });

  it("does not launch a single-task release preview when release authority is unavailable", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask();

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        canConfirmReleaseDialog: false,
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: [task.current.task_id!],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadReleasePreviewForTarget(releaseTargetFromTask(task));
    });

    expect(previewReleaseTaskMock).not.toHaveBeenCalled();
    expect(result.current.releaseDialog).toBeNull();
  });

  it("closes single-task release dialog when the live workspace context drifts", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask();
    previewReleaseTaskMock.mockResolvedValue(buildReleasePreview(task));
    const queryClient = createTestQueryClient();

    const { result, rerender } = renderHook(
      ({ blockId }: { blockId: string }) =>
        useTaskWorkspaceReleaseState({
          caseDetailContext: {
            block_id: blockId,
            mode: "live",
          },
          queryClient,
          search: {
            block_id: blockId,
            mode: "live",
            workspace: "browse",
          },
          selectedTaskIdList: [task.current.task_id!],
          setSelectedRowIds,
        }),
      { initialProps: { blockId: "block-live" } },
    );

    await act(async () => {
      await result.current.loadReleasePreviewForTarget(releaseTargetFromTask(task));
    });
    await waitFor(() => {
      expect(result.current.releaseDialog?.loading).toBe(false);
    });

    rerender({ blockId: "block-live-2" });

    await waitFor(() => {
      expect(result.current.releaseDialog).toBeNull();
    });

    await act(async () => {
      await result.current.confirmRelease();
    });

    expect(releaseTaskMock).not.toHaveBeenCalled();
  });

  it("closes single-task release dialog when focused lifecycle authority changes", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask();
    previewReleaseTaskMock.mockResolvedValue(buildReleasePreview(task));
    const queryClient = createTestQueryClient();

    const { result, rerender } = renderHook(
      ({ releaseAuthorityKey }: { releaseAuthorityKey: string }) =>
        useTaskWorkspaceReleaseState({
          caseDetailContext: {
            block_id: "block-live",
            mode: "live",
          },
          queryClient,
          releaseAuthorityKey,
          search: {
            block_id: "block-live",
            focus_case_id: "CASE001",
            focus_role: "B",
            focus_task_id: "TASK-1",
            mode: "live",
            workspace: "browse",
          },
          selectedTaskIdList: [task.current.task_id!],
          setSelectedRowIds,
        }),
      { initialProps: { releaseAuthorityKey: "enabled:TASK-1" } },
    );

    await act(async () => {
      await result.current.loadReleasePreviewForTarget(releaseTargetFromTask(task));
    });
    await waitFor(() => {
      expect(result.current.releaseDialog?.loading).toBe(false);
    });

    rerender({ releaseAuthorityKey: "error" });

    await waitFor(() => {
      expect(result.current.releaseDialog).toBeNull();
    });

    await act(async () => {
      await result.current.confirmRelease();
    });

    expect(releaseTaskMock).not.toHaveBeenCalled();
  });

  it("closes Planner preview release dialog when live lifecycle authority changes", async () => {
    const setSelectedRowIds = vi.fn();
    const task = buildTask();
    previewReleaseTaskMock.mockResolvedValue(buildReleasePreview(task));
    const queryClient = createTestQueryClient();

    const { result, rerender } = renderHook(
      ({ releaseAuthorityKey }: { releaseAuthorityKey: string }) =>
        useTaskWorkspaceReleaseState({
          canConfirmReleaseDialog: true,
          caseDetailContext: {
            block_id: "block-preview",
            mode: "preview",
          },
          queryClient,
          releaseAuthorityKey,
          search: {
            block_id: "block-preview",
            focus_case_id: "CASE001",
            focus_role: "B",
            mode: "preview",
            workspace: "planner",
          },
          selectedTaskIdList: [],
          setSelectedRowIds,
        }),
      {
        initialProps: {
          releaseAuthorityKey: JSON.stringify({
            surface: "planner_preview_live_lifecycle",
            state: "ready",
            entries: [{ role: "B", taskId: "TASK-1", taskUuid: "task-uuid-1" }],
          }),
        },
      },
    );

    await act(async () => {
      await result.current.loadReleasePreviewForTarget(releaseTargetFromTask(task));
    });
    await waitFor(() => {
      expect(result.current.releaseDialog?.loading).toBe(false);
    });

    rerender({
      releaseAuthorityKey: JSON.stringify({
        surface: "planner_preview_live_lifecycle",
        state: "ready",
        entries: [
          {
            role: "B",
            taskId: "TASK-1",
            taskUuid: "task-uuid-1",
            kind: "disabled",
            reason_code: "task_terminal",
          },
        ],
      }),
    });

    await waitFor(() => {
      expect(result.current.releaseDialog).toBeNull();
    });

    await act(async () => {
      await result.current.confirmRelease();
    });

    expect(releaseTaskMock).not.toHaveBeenCalled();
  });

  it("confirms bulk release and clears the current selection", async () => {
    const setSelectedRowIds = vi.fn();
    previewBulkReleaseMock.mockResolvedValue(buildBulkReleasePreview());
    releaseBulkTasksMock.mockResolvedValue({
      status: "released",
      affected_task_count: 2,
      refresh_hint: {
        ...refreshHint,
        affected_task_ids: ["TASK-1", "TASK-2"],
      },
    });
    applyAdminWorkspaceRefreshHintMock.mockResolvedValue(undefined);

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: ["TASK-1", "TASK-2"],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadBulkReleasePreview(bulkTargets);
    });
    expect(previewBulkReleaseMock).toHaveBeenCalledWith(
      bulkTargets.map(releasePreviewTarget),
    );

    await act(async () => {
      await result.current.confirmBulkRelease();
    });

    expect(releaseBulkTasksMock).toHaveBeenCalledWith(
      bulkTargets,
      "Bulk admin release for reassignment review",
    );
    expect(setSelectedRowIds).toHaveBeenCalledWith(new Set());
    expect(applyAdminWorkspaceRefreshHintMock).toHaveBeenCalledWith(expect.any(QueryClient), {
      caseDetailContext: undefined,
      includeAdminActionSurfaces: true,
      refreshHint: {
        ...refreshHint,
        affected_task_ids: ["TASK-1", "TASK-2"],
      },
    });
    expect(toastMocks.success).toHaveBeenCalledWith("Released 2 tasks for reassignment.");
  });

  it("does not launch bulk release preview when bulk release authority is unavailable", async () => {
    const setSelectedRowIds = vi.fn();

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        canConfirmBulkReleaseDialog: false,
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: ["TASK-1", "TASK-2"],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadBulkReleasePreview(bulkTargets);
    });

    expect(previewBulkReleaseMock).not.toHaveBeenCalled();
    expect(result.current.bulkReleaseDialog).toBeNull();
  });

  it("previews and submits bulk release with authoritative preview actions", async () => {
    const setSelectedRowIds = vi.fn();
    previewBulkReleaseMock.mockResolvedValue(buildBulkReleasePreview());
    releaseBulkTasksMock.mockResolvedValue({
      status: "released",
      affected_task_count: 2,
      refresh_hint: {
        ...refreshHint,
        affected_task_ids: ["TASK-1", "TASK-2"],
      },
    });
    applyAdminWorkspaceRefreshHintMock.mockResolvedValue(undefined);

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: ["TASK-1", "TASK-2"],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadBulkReleasePreview(bulkTargets);
    });
    expect(previewBulkReleaseMock).toHaveBeenCalledWith(
      bulkTargets.map(releasePreviewTarget),
    );

    await act(async () => {
      await result.current.confirmBulkRelease();
    });

    expect(releaseBulkTasksMock).toHaveBeenCalledWith(
      bulkTargets,
      "Bulk admin release for reassignment review",
    );
  });

  it("submits bulk release targets derived from preview release actions", async () => {
    const setSelectedRowIds = vi.fn();
    const reversedPreviewTargets = [...bulkTargets].reverse();
    previewBulkReleaseMock.mockResolvedValue(
      buildBulkReleasePreview({
        release_actions: reversedPreviewTargets.map((target) => ({
          kind: "enabled",
          assignee_user_id: target.assignee_user_id,
          assignment_decision_id: target.assignment_decision_id,
          authority_key: target.authority_key,
          task_id: target.task_id,
          task_uuid: target.task_uuid,
          task_work_artifact_id: target.task_work_artifact_id,
          role: target.role,
          reason_code: null,
          reason: null,
          restriction_effects: restrictionEffects,
        })),
      }),
    );
    releaseBulkTasksMock.mockResolvedValue({
      status: "released",
      affected_task_count: 2,
      refresh_hint: {
        ...refreshHint,
        affected_task_ids: ["TASK-1", "TASK-2"],
      },
    });
    applyAdminWorkspaceRefreshHintMock.mockResolvedValue(undefined);

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: ["TASK-1", "TASK-2"],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadBulkReleasePreview(bulkTargets);
    });
    expect(result.current.bulkReleaseDialogCanConfirm).toBe(true);

    await act(async () => {
      await result.current.confirmBulkRelease();
    });

    expect(releaseBulkTasksMock).toHaveBeenCalledWith(
      reversedPreviewTargets,
      "Bulk admin release for reassignment review",
    );
  });

  it("rejects bulk release previews without matching executable authority", async () => {
    const setSelectedRowIds = vi.fn();
    previewBulkReleaseMock.mockResolvedValue(
      buildBulkReleasePreview({
        release_actions: [
          {
            kind: "enabled",
            assignee_user_id: "user-1",
            assignment_decision_id: "assignment-1",
            authority_key: "authority-1",
            task_id: "TASK-1",
            task_uuid: "task-uuid-1",
            task_work_artifact_id: "artifact-1",
            role: "B",
            reason_code: null,
            reason: null,
            restriction_effects: restrictionEffects,
          },
          {
            kind: "enabled",
            assignee_user_id: "user-2",
            assignment_decision_id: "assignment-2",
            authority_key: "authority-2",
            task_id: "TASK-2",
            task_uuid: "stale-task-uuid-2",
            task_work_artifact_id: "artifact-2",
            role: "C",
            reason_code: null,
            reason: null,
            restriction_effects: restrictionEffects,
          },
        ],
      }),
    );

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: ["TASK-1", "TASK-2"],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadBulkReleasePreview(bulkTargets);
    });

    expect(result.current.bulkReleaseDialog?.loading).toBe(false);
    expect(result.current.bulkReleaseDialog?.preview).toBeNull();
    expect(result.current.bulkReleaseDialog?.error).toBe(
      "Bulk release authority changed. Reopen the release dialog and try again.",
    );

    await act(async () => {
      await result.current.confirmBulkRelease();
    });

    expect(releaseBulkTasksMock).not.toHaveBeenCalled();
  });

  it("revalidates bulk release preview authority before confirm", async () => {
    const setSelectedRowIds = vi.fn();
    previewBulkReleaseMock.mockResolvedValue(buildBulkReleasePreview());
    releaseBulkTasksMock.mockResolvedValue({
      status: "released",
      affected_task_count: 2,
      refresh_hint: {
        ...refreshHint,
        affected_task_ids: ["TASK-1", "TASK-2"],
      },
    });

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: ["TASK-1", "TASK-2"],
        setSelectedRowIds,
      }),
    );

    await act(async () => {
      await result.current.loadBulkReleasePreview(bulkTargets);
    });

    await act(async () => {
      result.current.setBulkReleaseDialog((current) =>
        current && current.preview
          ? {
              ...current,
              preview: {
                ...current.preview,
                release_actions: current.preview.release_actions.map((action, index) =>
                  index === 0
                    ? {
                        ...action,
                        kind: "disabled",
                        reason_code: "task_terminal",
                      }
                    : action,
                ),
              },
            }
          : current,
      );
    });

    await act(async () => {
      await result.current.confirmBulkRelease();
    });

    expect(releaseBulkTasksMock).not.toHaveBeenCalled();
    expect(setSelectedRowIds).not.toHaveBeenCalled();
    expect(toastMocks.error).toHaveBeenCalledWith(
      "Bulk release preview is no longer current. Reopen the release dialog and try again.",
    );
  });

  it("closes bulk release when the validated selection changes before confirm", async () => {
    const setSelectedRowIds = vi.fn();
    previewBulkReleaseMock.mockResolvedValue(buildBulkReleasePreview());
    releaseBulkTasksMock.mockResolvedValue({
      status: "released",
      affected_task_count: 2,
      refresh_hint: {
        ...refreshHint,
        affected_task_ids: ["TASK-1", "TASK-2"],
      },
    });
    applyAdminWorkspaceRefreshHintMock.mockResolvedValue(undefined);

    const { result, rerender } = renderHook(
      ({ selectedTaskIdList }: { selectedTaskIdList: string[] }) =>
        useTaskWorkspaceReleaseState({
          queryClient: createTestQueryClient(),
          search: { block_id: "block-preview" },
          selectedTaskIdList,
          setSelectedRowIds,
        }),
      { initialProps: { selectedTaskIdList: ["TASK-1", "TASK-2"] } },
    );

    await act(async () => {
      await result.current.loadBulkReleasePreview(bulkTargets);
    });
    expect(result.current.bulkReleaseDialog?.taskIds).toEqual(["TASK-1", "TASK-2"]);

    rerender({ selectedTaskIdList: ["TASK-3"] });

    await waitFor(() => {
      expect(result.current.bulkReleaseDialog).toBeNull();
    });

    await act(async () => {
      await result.current.confirmBulkRelease();
    });

    expect(releaseBulkTasksMock).not.toHaveBeenCalled();
    expect(toastMocks.success).not.toHaveBeenCalled();
  });

  it("ignores stale bulk release preview responses", async () => {
    const setSelectedRowIds = vi.fn();
    const firstDeferred = deferredPromise<BulkReleasePreviewResponse>();
    const secondDeferred = deferredPromise<BulkReleasePreviewResponse>();
    const firstPreview = buildBulkReleasePreview({ affected_task_count: 2 });
    const secondPreview = buildBulkReleasePreview({
      affected_task_count: 1,
      release_actions: [
        {
          kind: "enabled",
          assignee_user_id: "user-3",
          assignment_decision_id: "assignment-3",
          authority_key: "authority-3",
          task_id: "TASK-3",
          task_uuid: "task-uuid-3",
          task_work_artifact_id: "artifact-3",
          role: "D",
          reason_code: null,
          reason: null,
          restriction_effects: restrictionEffects,
        },
      ],
    });
    previewBulkReleaseMock
      .mockReturnValueOnce(firstDeferred.promise)
      .mockReturnValueOnce(secondDeferred.promise);

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: ["TASK-1", "TASK-2"],
        setSelectedRowIds,
      }),
    );

    let firstLoad!: Promise<void>;
    let secondLoad!: Promise<void>;
    act(() => {
      firstLoad = result.current.loadBulkReleasePreview(bulkTargets);
    });
    act(() => {
      secondLoad = result.current.loadBulkReleasePreview([thirdBulkTarget]);
    });

    await act(async () => {
      secondDeferred.resolve(secondPreview);
      await secondLoad;
    });
    expect(result.current.bulkReleaseDialog?.taskIds).toEqual(["TASK-3"]);
    expect(result.current.bulkReleaseDialog?.preview).toEqual(secondPreview);

    await act(async () => {
      firstDeferred.resolve(firstPreview);
      await firstLoad;
    });
    expect(result.current.bulkReleaseDialog?.taskIds).toEqual(["TASK-3"]);
    expect(result.current.bulkReleaseDialog?.preview).toEqual(secondPreview);
  });

  it("does not reopen bulk release dialog after close before preview resolves", async () => {
    const setSelectedRowIds = vi.fn();
    const deferred = deferredPromise<BulkReleasePreviewResponse>();
    previewBulkReleaseMock.mockReturnValueOnce(deferred.promise);

    const { result } = renderHook(() =>
      useTaskWorkspaceReleaseState({
        queryClient: createTestQueryClient(),
        search: { block_id: "block-preview" },
        selectedTaskIdList: ["TASK-1", "TASK-2"],
        setSelectedRowIds,
      }),
    );

    let load!: Promise<void>;
    act(() => {
      load = result.current.loadBulkReleasePreview(bulkTargets);
    });
    act(() => {
      result.current.setBulkReleaseDialog(null);
    });

    await act(async () => {
      deferred.resolve(buildBulkReleasePreview());
      await load;
    });

    expect(result.current.bulkReleaseDialog).toBeNull();
  });

  it("closes bulk release dialog when the live workspace context drifts", async () => {
    const setSelectedRowIds = vi.fn();
    previewBulkReleaseMock.mockResolvedValue(buildBulkReleasePreview());
    const queryClient = createTestQueryClient();

    const { result, rerender } = renderHook(
      ({ blockId }: { blockId: string }) =>
        useTaskWorkspaceReleaseState({
          caseDetailContext: {
            block_id: blockId,
            mode: "live",
          },
          queryClient,
          search: {
            block_id: blockId,
            mode: "live",
            workspace: "browse",
          },
          selectedTaskIdList: ["TASK-1", "TASK-2"],
          setSelectedRowIds,
        }),
      { initialProps: { blockId: "block-live" } },
    );

    await act(async () => {
      await result.current.loadBulkReleasePreview(bulkTargets);
    });
    await waitFor(() => {
      expect(result.current.bulkReleaseDialog?.loading).toBe(false);
    });

    rerender({ blockId: "block-live-2" });

    await waitFor(() => {
      expect(result.current.bulkReleaseDialog).toBeNull();
    });

    await act(async () => {
      await result.current.confirmBulkRelease();
    });

    expect(releaseBulkTasksMock).not.toHaveBeenCalled();
    expect(setSelectedRowIds).not.toHaveBeenCalled();
  });
});
