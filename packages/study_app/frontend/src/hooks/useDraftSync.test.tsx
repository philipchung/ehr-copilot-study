import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/client";
import { getTaskContext, saveTaskDraft } from "../api/workflows";
import {
  draftSessionStorageKey,
  type DraftSessionCacheEnvelope,
  type DraftSessionIdentity,
  type DraftServerSnapshot,
} from "../pages/workflows/components/shared/draftSession";
import type { DraftState } from "../pages/workflows/components/workflowTypes";
import { clearDraftCache, loadDraftCache, saveDraftCache } from "../stores/draftCache";
import type { ClientIdentity } from "../stores/clientIdentity";
import {
  deleteWorkflowSyncBatchMetadata,
  markWorkflowSyncBatchStatus,
  saveWorkflowSyncBatchMetadata,
} from "../stores/workflowSyncQueue";
import { useDraftSync } from "./useDraftSync";

type DraftSyncBatchMetadataOptions = {
  clientIdentity: ClientIdentity;
  draft: DraftState;
  draftCacheKey: string;
  identity: DraftSessionIdentity;
  status?: "pending" | "syncing" | "failed" | "blocked" | "cleanup_pending";
};

vi.mock("../stores/draftCache", () => ({
  DRAFT_SESSION_CACHE_KEY_PREFIX: "study_app:draft-session:",
  clearDraftCache: vi.fn(async () => undefined),
  loadDraftCache: vi.fn(async () => undefined),
  saveDraftCache: vi.fn(async () => undefined),
}));

vi.mock("../stores/clientIdentity", () => ({
  ensureClientIdentity: vi.fn(() => ({
    clientDeviceId: "device-test",
    clientSessionId: "session-test",
    authenticatedUserId: "user-1",
  })),
}));

vi.mock("../stores/workflowSyncQueue", () => {
  const createDraftSyncBatchMetadata = vi.fn((options: DraftSyncBatchMetadataOptions) => ({
    schemaVersion: 1,
    batchId: `draft:${options.identity.sessionKey}`,
    idempotencyKey: `draft:${options.identity.sessionKey}`,
    kind: "draft",
    taskId: options.identity.taskId,
    taskWorkArtifactId: options.identity.taskWorkArtifactId,
    clientDeviceId: options.clientIdentity.clientDeviceId,
    clientSessionId: options.clientIdentity.clientSessionId,
    authenticatedUserId: options.clientIdentity.authenticatedUserId ?? null,
    createdAt: Date.now(),
    updatedAt: Date.now(),
    lastAttemptAt: null,
    attemptCount: 0,
    status: options.status ?? "pending",
    draftCacheKey: options.draftCacheKey,
    draftSessionKey: options.identity.sessionKey,
    draftVersion: options.draft.draftVersion,
    baseFinalVersion: options.draft.baseFinalVersion,
  }));
  return {
    buildDraftSyncBatchId: vi.fn((identity: DraftSessionIdentity) => `draft:${identity.sessionKey}`),
    createDraftSyncBatchMetadata,
    deleteWorkflowSyncBatchMetadata: vi.fn(async () => undefined),
    markWorkflowSyncBatchStatus: vi.fn(async () => undefined),
    saveWorkflowSyncBatchMetadata: vi.fn(async () => undefined),
    WORKFLOW_SYNC_STALE_MS: 15_000,
  };
});

vi.mock("../api/workflows", () => ({
  getTaskContext: vi.fn(),
  saveTaskDraft: vi.fn(),
}));

function createDeferred<TValue>() {
  let resolve!: (value: TValue) => void;
  let reject!: (error?: unknown) => void;
  const promise = new Promise<TValue>((nextResolve, nextReject) => {
    resolve = nextResolve;
    reject = nextReject;
  });
  return { promise, reject, resolve };
}

function buildDraft(overrides: Partial<DraftState> = {}): DraftState {
  return {
    draftVersion: overrides.draftVersion ?? 1,
    baseFinalVersion: overrides.baseFinalVersion ?? 0,
    planText: overrides.planText ?? "Draft",
    formJson: overrides.formJson ?? {},
    questionnaireJson: overrides.questionnaireJson ?? {},
  };
}

function buildSnapshot(overrides: {
  draftPresent?: boolean;
  sessionKey?: string;
  taskDraftVersion?: number;
  taskFinalVersion?: number;
  taskId?: string;
  taskStep?: string;
  status?: string;
  assigneeUserId?: string | null;
  taskWorkArtifactId?: string | null;
} = {}): DraftServerSnapshot {
  const taskId = overrides.taskId ?? "task-1";
  const taskDraftVersion = overrides.taskDraftVersion ?? 1;
  const taskFinalVersion = overrides.taskFinalVersion ?? 0;
  const draftPresent = overrides.draftPresent ?? true;
  const taskStep = overrides.taskStep ?? "plan";
  const status = overrides.status ?? "task_in_progress";
  const assigneeUserId = overrides.assigneeUserId ?? "user-1";
  const taskWorkArtifactId = overrides.taskWorkArtifactId ?? "artifact-1";
  return {
    taskId,
    taskDraftVersion,
    taskFinalVersion,
    draftPresent,
    taskWorkArtifactId,
    sessionKey:
      overrides.sessionKey ??
      [
        taskId,
        taskDraftVersion,
        taskFinalVersion,
        draftPresent ? "draft" : "no-draft",
        taskWorkArtifactId ?? "no-work-artifact",
        taskStep,
        status,
        assigneeUserId ?? "unassigned",
      ].join(":"),
  };
}

function buildIdentity(
  snapshot: DraftServerSnapshot,
  overrides: Partial<DraftSessionIdentity> = {},
): DraftSessionIdentity {
  const parts = snapshot.sessionKey.split(":");
  return {
    taskId: overrides.taskId ?? snapshot.taskId,
    draftVersion: overrides.draftVersion ?? snapshot.taskDraftVersion,
    finalVersion: overrides.finalVersion ?? snapshot.taskFinalVersion,
    draftPresent: overrides.draftPresent ?? snapshot.draftPresent,
    taskWorkArtifactId: overrides.taskWorkArtifactId ?? snapshot.taskWorkArtifactId,
    taskStep: overrides.taskStep ?? parts[5] ?? "plan",
    status: overrides.status ?? parts[6] ?? "task_in_progress",
    assigneeUserId: overrides.assigneeUserId ?? parts[7] ?? null,
    sessionKey: overrides.sessionKey ?? snapshot.sessionKey,
  };
}

function buildEnvelope(
  session: DraftSessionIdentity,
  draft: DraftState,
): DraftSessionCacheEnvelope {
  return {
    schemaVersion: 4,
    savedAt: Date.now(),
    owner: {
      authenticatedUserId: "user-1",
      clientDeviceId: "device-test",
      clientSessionId: "session-test",
    },
    session,
    draft,
  };
}

function buildContext(options: {
  draft: DraftState | null;
  taskId?: string;
  taskDraftVersion?: number;
  taskFinalVersion?: number;
  draftPresent?: boolean;
  sessionKey?: string;
  taskWorkArtifactId?: string | null;
}) {
  const snapshot = buildSnapshot({
    draftPresent: options.draftPresent ?? Boolean(options.draft),
    sessionKey: options.sessionKey,
    taskDraftVersion: options.taskDraftVersion,
    taskFinalVersion: options.taskFinalVersion,
    taskId: options.taskId,
    taskWorkArtifactId: options.taskWorkArtifactId,
  });
  return {
    case_artifact: {},
    assignment_history: [],
    case: {},
    current_work_artifact:
      snapshot.taskWorkArtifactId === null
        ? null
        : {
            adjusted_active_seconds: 0,
            chat_ehr_chart_review_completed_at: null,
            created_by_assignment_id: null,
            current_assignment_id: null,
            draft_version: snapshot.taskDraftVersion,
            final_version: snapshot.taskFinalVersion,
            id: snapshot.taskWorkArtifactId,
            initial_plan_active_seconds: 0,
            initial_plan_completed_at: null,
            initial_plan_raw_elapsed_seconds: 0,
            last_released_at: null,
            last_resumed_at: null,
            locked_at: null,
            manual_chart_review_completed_at: null,
            milestone_timings_json: {},
            opened_at: null,
            elapsed_timer_anchor_at: null,
            owner_display_name: "Rater One",
            owner_user_id: "user-1",
            plan_completed_at: null,
            plan_completion_active_seconds: 0,
            plan_completion_raw_elapsed_seconds: 0,
            questionnaire_started_at: null,
            raw_elapsed_seconds: 0,
            resumed_from_artifact_id: null,
            self_reported_inactive_seconds: 0,
            started_at: null,
            status: "active",
            submitted_at: null,
            system_active_seconds: 0,
            task_id: snapshot.taskId,
            task_step: "plan",
            task_uuid: "task-uuid-1",
            timer_state: "not_started",
            updated_plan_completed_at: null,
          },
    draft: options.draft
      ? {
          base_final_version: options.draft.baseFinalVersion,
          draft_version: options.draft.draftVersion,
          form_json: options.draft.formJson,
          id: "draft-1",
          last_autosaved_at: "2026-04-05T00:00:00Z",
          plan_text: options.draft.planText,
          questionnaire_json: options.draft.questionnaireJson,
          task_id: snapshot.taskId,
          task_uuid: "task-uuid-1",
        }
      : null,
    final_history: [],
    assignment_concern: null,
    latest_final: null,
    task: {
      assignee_user_id: "user-1",
      case_id: "case-1",
      case_uuid: "case-uuid-1",
      current_work_artifact_id: snapshot.taskWorkArtifactId,
      due_at: null,
      id: snapshot.taskId,
      ownership_time_seconds: 0,
      role: "B",
      status: "task_in_progress",
      task_id: "TASK-1",
      task_uuid: "task-uuid-1",
    },
    workflow: {},
  };
}

type SaveTaskDraftPayload = Parameters<typeof saveTaskDraft>[1];
type SaveTaskDraftResponse = Awaited<ReturnType<typeof saveTaskDraft>>;

const leaseIdentity = {
  client_device_id: "device-1",
  client_session_id: "session-1",
  tab_instance_id: "tab-1",
  task_work_artifact_id: "artifact-1",
};

function buildSaveResponse(
  taskId: string,
  payload: SaveTaskDraftPayload,
  overrides: {
    draftVersion?: number;
    planText?: string;
    formJson?: Record<string, unknown>;
    questionnaireJson?: Record<string, unknown>;
  } = {},
): SaveTaskDraftResponse {
  const draftVersion = overrides.draftVersion ?? payload.draft_version + 1;
  return {
    current_work_artifact: {
      adjusted_active_seconds: 0,
      chat_ehr_chart_review_completed_at: null,
      correction_request_id: null,
      created_by_assignment_id: null,
      current_assignment_id: null,
      draft_version: draftVersion,
      final_version: 0,
      id: "artifact-1",
      initial_plan_active_seconds: 0,
      initial_plan_completed_at: null,
      initial_plan_raw_elapsed_seconds: 0,
      last_released_at: null,
      last_resumed_at: null,
      locked_at: null,
      manual_chart_review_completed_at: null,
      milestone_timings_json: {},
      opened_at: null,
      elapsed_timer_anchor_at: null,
      owner_display_name: "Rater One",
      owner_user_id: "user-1",
      plan_completed_at: null,
      plan_completion_active_seconds: 0,
      plan_completion_raw_elapsed_seconds: 0,
      questionnaire_started_at: null,
      raw_elapsed_seconds: 0,
      resumed_from_artifact_id: null,
      self_reported_inactive_seconds: 0,
      started_at: null,
      status: "active",
      submitted_at: null,
      system_active_seconds: 0,
      task_id: taskId,
      task_step: "plan",
      task_uuid: "task-uuid-1",
      timer_state: "not_started",
      timing_evidence: {
        assigned_at: null,
        contract: "strict",
        has_client_authored_task_started: false,
        legacy_timing_acceptance_reason: null,
        legacy_timing_acceptance_source: null,
        legacy_timing_accepted_at: null,
        legacy_timing_accepted_by_user_id: null,
        legacy_timing_export_run_id: null,
        legacy_timing_exported_at: null,
        reason: null,
        reason_code: null,
        requirement: "none",
        source: "none",
        status: "not_required",
      },
      updated_plan_completed_at: null,
      work_kind: "standard",
    },
    task: {
      assignee_user_id: "user-1",
      case_id: "case-1",
      case_uuid: "case-uuid-1",
      current_assignment_decision_id: null,
      current_correction_request_id: null,
      current_work_artifact_id: "artifact-1",
      current_work_kind: "standard",
      due_at: null,
      id: taskId,
      ownership_time_seconds: 0,
      role: "B",
      source_anes_a_final_id: null,
      status: "task_in_progress",
      task_id: "TASK-1",
      task_uuid: "task-uuid-1",
    },
    draft: {
      base_final_version: payload.base_final_version,
      draft_version: draftVersion,
      form_json: overrides.formJson ?? payload.form_json ?? {},
      id: "draft-saved",
      last_autosaved_at: "2026-04-05T00:00:00Z",
      plan_text: overrides.planText ?? payload.plan_text,
      questionnaire_json: overrides.questionnaireJson ?? payload.questionnaire_json ?? {},
      task_id: taskId,
      task_uuid: "task-uuid-1",
      task_work_artifact_id: "artifact-1",
    },
    latest_final: null,
  };
}

type DraftSyncTestProps = {
  localDraftsEnabled?: boolean;
  syncEnabled?: boolean;
  taskId: string;
  serverDraft: DraftState | null;
  serverSnapshot: DraftServerSnapshot;
  serverIdentity?: DraftSessionIdentity;
  leaseIdentity?: SaveTaskDraftPayload["lease_identity"] | null;
};

function renderDraftSync(props: DraftSyncTestProps) {
  return renderHook(
    (currentProps: DraftSyncTestProps) =>
      useDraftSync({
        localDraftsEnabled: currentProps.localDraftsEnabled,
        syncEnabled: currentProps.syncEnabled,
        leaseIdentity: currentProps.leaseIdentity ?? leaseIdentity,
        taskId: currentProps.taskId,
        serverDraft: currentProps.serverDraft,
        serverIdentity:
          currentProps.serverIdentity ?? buildIdentity(currentProps.serverSnapshot),
        serverSnapshot: currentProps.serverSnapshot,
      }),
    { initialProps: props },
  );
}

describe("useDraftSync", () => {
  let isOnline = true;

  beforeEach(() => {
    isOnline = true;
    vi.spyOn(window.navigator, "onLine", "get").mockImplementation(() => isOnline);
    vi.mocked(clearDraftCache).mockReset();
    vi.mocked(loadDraftCache).mockReset();
    vi.mocked(saveDraftCache).mockReset();
    vi.mocked(deleteWorkflowSyncBatchMetadata).mockReset();
    vi.mocked(markWorkflowSyncBatchStatus).mockReset();
    vi.mocked(saveWorkflowSyncBatchMetadata).mockReset();
    vi.mocked(getTaskContext).mockReset();
    vi.mocked(saveTaskDraft).mockReset();
    vi.mocked(clearDraftCache).mockResolvedValue(undefined);
    vi.mocked(loadDraftCache).mockResolvedValue(undefined);
    vi.mocked(saveDraftCache).mockResolvedValue(undefined);
    vi.mocked(deleteWorkflowSyncBatchMetadata).mockResolvedValue(undefined);
    vi.mocked(markWorkflowSyncBatchStatus).mockResolvedValue(undefined);
    vi.mocked(saveWorkflowSyncBatchMetadata).mockResolvedValue(undefined);
    vi.mocked(saveTaskDraft).mockImplementation(
      async (taskId: string, payload: SaveTaskDraftPayload) =>
        buildSaveResponse(taskId, payload),
    );
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("restores cached local edits as the authoritative draft before syncing", async () => {
    const serverDraft = buildDraft({
      draftVersion: 7,
      baseFinalVersion: 2,
      planText: "Server draft",
      formJson: { source: "server" },
    });
    const cachedDraft = buildDraft({
      draftVersion: 7,
      baseFinalVersion: 2,
      planText: "Local cached draft",
      formJson: { source: "cache" },
      questionnaireJson: { note: "local" },
    });
    const serverSnapshot = buildSnapshot({
      taskDraftVersion: 7,
      taskFinalVersion: 2,
    });
    const serverIdentity = buildIdentity(serverSnapshot);
    const canonicalKey = draftSessionStorageKey(serverIdentity);

    isOnline = false;
    vi.mocked(loadDraftCache).mockImplementation(async (key) =>
      key === canonicalKey ? buildEnvelope(serverIdentity, cachedDraft) : undefined,
    );

    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity,
    });

    await waitFor(() => {
      expect(result.current.draftState?.planText).toBe("Local cached draft");
    });
    expect(result.current.hasPendingSync).toBe(true);

    isOnline = true;
    await act(async () => {
      const flushResult = await result.current.flushDraft();
      expect(flushResult).toEqual(
        expect.objectContaining({
          status: "saved",
          draft: expect.objectContaining({
            draftVersion: 8,
            planText: "Local cached draft",
          }),
        }),
      );
    });

    expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        draft_version: 7,
        plan_text: "Local cached draft",
        form_json: { source: "cache" },
        questionnaire_json: { note: "local" },
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
  });

  it("does not hydrate, persist, or sync when local drafts are disabled", async () => {
    vi.useFakeTimers();
    const serverDraft = buildDraft({
      draftVersion: 3,
      baseFinalVersion: 1,
      planText: "Server display draft",
    });
    const serverSnapshot = buildSnapshot({
      taskDraftVersion: 3,
      taskFinalVersion: 1,
    });
    const { result } = renderDraftSync({
      localDraftsEnabled: false,
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity: buildIdentity(serverSnapshot),
    });

    await act(async () => {
      await result.current.queueDraft({
        ...serverDraft,
        planText: "Ignored local edit",
      });
      vi.advanceTimersByTime(1000);
      await Promise.resolve();
    });

    expect(result.current.draftState).toEqual(serverDraft);
    expect(result.current.hasPendingSync).toBe(false);
    expect(vi.mocked(loadDraftCache)).not.toHaveBeenCalled();
    expect(vi.mocked(saveDraftCache)).not.toHaveBeenCalled();
    expect(vi.mocked(clearDraftCache)).not.toHaveBeenCalled();
    expect(vi.mocked(saveTaskDraft)).not.toHaveBeenCalled();

    await act(async () => {
      const flushResult = await result.current.flushDraft();
      expect(flushResult).toEqual({ status: "clean", draft: serverDraft });
    });
    expect(vi.mocked(saveTaskDraft)).not.toHaveBeenCalled();
  });

  it("keeps dirty local state but stops POSTs when sync is disabled for the same session", async () => {
    vi.useFakeTimers();
    const serverDraft = buildDraft({
      draftVersion: 3,
      baseFinalVersion: 1,
      planText: "Server draft",
    });
    const serverSnapshot = buildSnapshot({
      taskDraftVersion: 3,
      taskFinalVersion: 1,
    });
    const serverIdentity = buildIdentity(serverSnapshot);
    const { result, rerender } = renderDraftSync({
      localDraftsEnabled: true,
      syncEnabled: true,
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity,
    });

    await act(async () => {
      await result.current.queueDraft({
        ...serverDraft,
        planText: "Dirty local draft",
      });
    });

    expect(result.current.draftState?.planText).toBe("Dirty local draft");

    rerender({
      localDraftsEnabled: true,
      syncEnabled: false,
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity,
    });

    expect(result.current.draftState?.planText).toBe("Dirty local draft");
    expect(result.current.hasPendingSync).toBe(false);
    await act(async () => {
      vi.advanceTimersByTime(1000);
      await Promise.resolve();
    });
    expect(vi.mocked(saveTaskDraft)).not.toHaveBeenCalled();

    rerender({
      localDraftsEnabled: true,
      syncEnabled: true,
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity,
    });
    await act(async () => {
      vi.advanceTimersByTime(500);
      await Promise.resolve();
    });
    expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        draft_version: 3,
        plan_text: "Dirty local draft",
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
  });

  it("rebases a first local plan edit onto a blank starter draft before saving", async () => {
    const initialSnapshot = buildSnapshot({
      draftPresent: false,
      taskDraftVersion: 0,
      taskFinalVersion: 0,
    });
    const initialIdentity = buildIdentity(initialSnapshot);
    const starterDraft = buildDraft({
      draftVersion: 1,
      baseFinalVersion: 0,
      planText: "",
      questionnaireJson: { sections: [] },
    });
    const starterSnapshot = buildSnapshot({
      draftPresent: true,
      taskDraftVersion: 1,
      taskFinalVersion: 0,
    });
    const starterIdentity = buildIdentity(starterSnapshot);
    vi.mocked(getTaskContext).mockResolvedValue(
      buildContext({
        draft: starterDraft,
        taskDraftVersion: 1,
        taskFinalVersion: 0,
      }) as unknown as Awaited<ReturnType<typeof getTaskContext>>,
    );
    const { result, rerender } = renderDraftSync({
      taskId: "task-1",
      serverDraft: null,
      serverSnapshot: initialSnapshot,
      serverIdentity: initialIdentity,
    });

    await act(async () => {
      await result.current.queueDraft({
        draftVersion: 0,
        baseFinalVersion: 0,
        planText: "First local plan text",
        formJson: {},
        questionnaireJson: { sections: [] },
      });
    });

    rerender({
      taskId: "task-1",
      serverDraft: starterDraft,
      serverSnapshot: starterSnapshot,
      serverIdentity: starterIdentity,
    });

    await act(async () => {
      const flushResult = await result.current.flushDraft();
      expect(flushResult).toEqual(
        expect.objectContaining({
          status: "saved",
          draft: expect.objectContaining({
            draftVersion: 2,
            planText: "First local plan text",
          }),
        }),
      );
    });

    expect(result.current.conflict).toBeNull();
    expect(vi.mocked(getTaskContext)).toHaveBeenCalledWith("task-1");
    expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        draft_version: 1,
        base_final_version: 0,
        plan_text: "First local plan text",
        form_json: {},
        questionnaire_json: { sections: [] },
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
  });

  it("rebases structured first edits onto a blank starter draft before flushing", async () => {
    const initialSnapshot = buildSnapshot({
      draftPresent: false,
      taskDraftVersion: 0,
      taskFinalVersion: 0,
    });
    const initialIdentity = buildIdentity(initialSnapshot);
    const starterDraft = buildDraft({
      draftVersion: 1,
      baseFinalVersion: 0,
      planText: "",
      formJson: {},
      questionnaireJson: { sections: [] },
    });
    const starterSnapshot = buildSnapshot({
      draftPresent: true,
      taskDraftVersion: 1,
      taskFinalVersion: 0,
    });
    const starterIdentity = buildIdentity(starterSnapshot);
    const formJson = {
      chat_ehr_chart_review: {
        sections: [{ key: "allergies", entry: { value: "NKDA", explicit_blank: false } }],
      },
    };
    const questionnaireJson = {
      sections: [
        {
          key: "patient_info",
          rating: "Helpful",
          rationale: { value: "Useful summary", explicit_blank: false },
        },
      ],
    };
    vi.mocked(getTaskContext).mockResolvedValue(
      buildContext({
        draft: starterDraft,
        taskDraftVersion: 1,
        taskFinalVersion: 0,
      }) as unknown as Awaited<ReturnType<typeof getTaskContext>>,
    );
    const { result, rerender } = renderDraftSync({
      taskId: "task-1",
      serverDraft: null,
      serverSnapshot: initialSnapshot,
      serverIdentity: initialIdentity,
    });

    await act(async () => {
      await result.current.queueDraft({
        draftVersion: 0,
        baseFinalVersion: 0,
        planText: "",
        formJson,
        questionnaireJson,
      });
    });

    rerender({
      taskId: "task-1",
      serverDraft: starterDraft,
      serverSnapshot: starterSnapshot,
      serverIdentity: starterIdentity,
    });

    await act(async () => {
      const flushResult = await result.current.flushDraft();
      expect(flushResult).toEqual(
        expect.objectContaining({
          status: "saved",
          draft: expect.objectContaining({
            draftVersion: 2,
            formJson,
            questionnaireJson,
          }),
        }),
      );
    });

    expect(result.current.conflict).toBeNull();
    expect(vi.mocked(getTaskContext)).toHaveBeenCalledWith("task-1");
    expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        draft_version: 1,
        base_final_version: 0,
        plan_text: "",
        form_json: formJson,
        questionnaire_json: questionnaireJson,
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
  });

  it("forwards ChatEHR-rich draft payloads unchanged during flush", async () => {
    const serverDraft = buildDraft({
      draftVersion: 5,
      baseFinalVersion: 1,
      planText: "Server draft",
    });
    const serverSnapshot = buildSnapshot({
      taskDraftVersion: 5,
      taskFinalVersion: 1,
    });
    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity: buildIdentity(serverSnapshot),
    });

    await act(async () => {
      await result.current.queueDraft({
        draftVersion: 5,
        baseFinalVersion: 1,
        planText: "Local ChatEHR draft",
        formJson: {
          chat_ehr_chart_review: {
            raw_text: "ChatEHR Allergies\nLocal content",
            lookback: {
              option: "custom",
              custom_start_date: "2030-03-01",
              custom_end_date: "2030-03-05",
            },
            sections: [{ key: "allergies", entry: { value: "NKDA", explicit_blank: false } }],
          },
          initial_plan_snapshot: "Initial plan",
          updated_plan_snapshot: "Updated plan",
        },
        questionnaireJson: {
          sections: [
            {
              key: "patient_info",
              rating: "Helpful",
              rationale: { value: "Useful summary", explicit_blank: false },
            },
          ],
        },
      });
    });

    await act(async () => {
      await result.current.flushDraft();
    });

    expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledWith(
      "task-1",
      expect.objectContaining({
        draft_version: 5,
        plan_text: "Local ChatEHR draft",
        form_json: {
          chat_ehr_chart_review: {
            raw_text: "ChatEHR Allergies\nLocal content",
            lookback: {
              option: "custom",
              custom_start_date: "2030-03-01",
              custom_end_date: "2030-03-05",
            },
            sections: [{ key: "allergies", entry: { value: "NKDA", explicit_blank: false } }],
          },
          initial_plan_snapshot: "Initial plan",
          updated_plan_snapshot: "Updated plan",
        },
        questionnaire_json: {
          sections: [
            {
              key: "patient_info",
              rating: "Helpful",
              rationale: { value: "Useful summary", explicit_blank: false },
            },
          ],
        },
      }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
  });

  it("waits for durable draft cache cleanup before resolving a successful flush", async () => {
    const cacheSave = createDeferred<void>();
    vi.mocked(saveDraftCache).mockImplementationOnce(() => cacheSave.promise);
    const serverDraft = buildDraft({
      draftVersion: 1,
      baseFinalVersion: 0,
      planText: "Server draft",
    });
    const serverSnapshot = buildSnapshot({
      taskDraftVersion: 1,
      taskFinalVersion: 0,
    });
    const serverIdentity = buildIdentity(serverSnapshot);
    const canonicalKey = draftSessionStorageKey(serverIdentity);

    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity,
    });

    await act(async () => {
      await result.current.queueDraft({
        ...serverDraft,
        planText: "Terminal action edit",
      });
    });
    await waitFor(() => {
      expect(vi.mocked(saveDraftCache)).toHaveBeenCalledWith(
        canonicalKey,
        expect.objectContaining({
          draft: expect.objectContaining({ planText: "Terminal action edit" }),
        }),
      );
    });

    vi.mocked(clearDraftCache).mockClear();
    vi.mocked(markWorkflowSyncBatchStatus).mockClear();

    let flushResult: Awaited<ReturnType<typeof result.current.flushDraft>> | undefined;
    let flushSettled = false;
    const flushPromise = result.current.flushDraft().then((value) => {
      flushResult = value;
      flushSettled = true;
      return value;
    });

    await waitFor(() => {
      expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledWith(
        "task-1",
        expect.objectContaining({
          draft_version: 1,
          plan_text: "Terminal action edit",
        }),
        expect.objectContaining({ signal: expect.any(AbortSignal) }),
      );
    });
    await Promise.resolve();
    await Promise.resolve();

    expect(flushSettled).toBe(false);
    expect(vi.mocked(markWorkflowSyncBatchStatus)).not.toHaveBeenCalled();

    cacheSave.resolve();
    await act(async () => {
      await flushPromise;
    });

    expect(flushResult).toEqual(
      expect.objectContaining({
        status: "saved",
        draft: expect.objectContaining({ planText: "Terminal action edit" }),
      }),
    );
    expect(vi.mocked(clearDraftCache)).toHaveBeenCalledWith(canonicalKey);
    expect(vi.mocked(markWorkflowSyncBatchStatus)).toHaveBeenCalledWith(
      `draft:${serverIdentity.sessionKey}`,
      "cleanup_pending",
    );
    expect(vi.mocked(deleteWorkflowSyncBatchMetadata)).toHaveBeenCalledWith(
      `draft:${serverIdentity.sessionKey}`,
    );
  });

  it("leaves accepted draft metadata cleanup pending when cache cleanup fails", async () => {
    const serverDraft = buildDraft({
      draftVersion: 1,
      baseFinalVersion: 0,
      planText: "Server draft",
    });
    const serverSnapshot = buildSnapshot({
      taskDraftVersion: 1,
      taskFinalVersion: 0,
    });
    const serverIdentity = buildIdentity(serverSnapshot);
    const canonicalKey = draftSessionStorageKey(serverIdentity);

    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity,
    });

    await act(async () => {
      await result.current.queueDraft({
        ...serverDraft,
        planText: "Accepted edit with cleanup failure",
      });
    });
    await waitFor(() => {
      expect(vi.mocked(saveDraftCache)).toHaveBeenCalledWith(
        canonicalKey,
        expect.objectContaining({
          draft: expect.objectContaining({ planText: "Accepted edit with cleanup failure" }),
        }),
      );
    });

    vi.mocked(clearDraftCache).mockRejectedValueOnce(new Error("IndexedDB cleanup failed"));

    let flushResult!: Awaited<ReturnType<typeof result.current.flushDraft>>;
    await act(async () => {
      flushResult = await result.current.flushDraft();
    });

    expect(flushResult).toMatchObject({
      status: "failed",
      draft: expect.objectContaining({ planText: "Accepted edit with cleanup failure" }),
    });
    expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledTimes(1);
    const acceptedIdentity = buildIdentity(
      buildSnapshot({ taskDraftVersion: 2, taskFinalVersion: 0 }),
    );
    const acceptedBatchId = `draft:${acceptedIdentity.sessionKey}`;
    expect(vi.mocked(markWorkflowSyncBatchStatus)).toHaveBeenCalledWith(
      acceptedBatchId,
      "cleanup_pending",
    );
    expect(vi.mocked(clearDraftCache)).toHaveBeenCalledWith(
      draftSessionStorageKey(acceptedIdentity),
    );
    expect(
      vi
        .mocked(markWorkflowSyncBatchStatus)
        .mock.calls.filter(([, status]) => status === "cleanup_pending")
        .map(([batchId]) => batchId),
    ).toContain(acceptedBatchId);
  });

  it("returns offline status without attempting a flush while offline", async () => {
    const serverDraft = buildDraft({
      draftVersion: 5,
      baseFinalVersion: 1,
      planText: "Server draft",
    });
    const serverSnapshot = buildSnapshot({
      taskDraftVersion: 5,
      taskFinalVersion: 1,
    });
    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity: buildIdentity(serverSnapshot),
    });

    await act(async () => {
      await result.current.queueDraft({
        ...serverDraft,
        planText: "Offline edit",
      });
    });

    isOnline = false;

    await act(async () => {
      const flushResult = await result.current.flushDraft();
      expect(flushResult).toEqual({
        status: "offline",
        draft: expect.objectContaining({
          planText: "Offline edit",
        }),
      });
    });
    expect(vi.mocked(saveTaskDraft)).not.toHaveBeenCalled();
  });

  it("returns failed status when the server save fails without a conflict", async () => {
    const failure = new Error("save failed");
    vi.mocked(saveTaskDraft).mockRejectedValueOnce(failure);
    const serverDraft = buildDraft({
      draftVersion: 5,
      baseFinalVersion: 1,
      planText: "Server draft",
    });
    const serverSnapshot = buildSnapshot({
      taskDraftVersion: 5,
      taskFinalVersion: 1,
    });
    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity: buildIdentity(serverSnapshot),
    });

    await act(async () => {
      await result.current.queueDraft({
        ...serverDraft,
        planText: "Failing edit",
      });
    });

    await act(async () => {
      const flushResult = await result.current.flushDraft();
      expect(flushResult).toEqual({
        status: "failed",
        draft: expect.objectContaining({
          planText: "Failing edit",
        }),
        error: failure,
      });
    });
  });

  it("marks the active durable draft batch failed when an online save cannot reach the server", async () => {
    const failure = new TypeError("Failed to fetch");
    vi.mocked(saveTaskDraft).mockRejectedValueOnce(failure);
    const serverDraft = buildDraft({
      draftVersion: 5,
      baseFinalVersion: 1,
      planText: "Server draft",
    });
    const serverSnapshot = buildSnapshot({
      taskDraftVersion: 5,
      taskFinalVersion: 1,
    });
    const serverIdentity = buildIdentity(serverSnapshot);
    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity,
    });

    await act(async () => {
      await result.current.queueDraft({
        ...serverDraft,
        planText: "Network failing edit",
      });
    });

    await act(async () => {
      const flushResult = await result.current.flushDraft();
      expect(flushResult).toEqual({
        status: "failed",
        draft: expect.objectContaining({
          planText: "Network failing edit",
        }),
        error: failure,
      });
    });

    expect(vi.mocked(markWorkflowSyncBatchStatus)).toHaveBeenCalledWith(
      `draft:${serverIdentity.sessionKey}`,
      "failed",
      { lastError: "Failed to fetch" },
    );
  });

  it("does not mark the active durable draft batch failed for 409 conflicts", async () => {
    vi.mocked(saveTaskDraft).mockRejectedValueOnce(new ApiError(409, "conflict"));
    const serverDraft = buildDraft({
      draftVersion: 5,
      baseFinalVersion: 1,
      planText: "Server draft",
    });
    const serverSnapshot = buildSnapshot({
      taskDraftVersion: 5,
      taskFinalVersion: 1,
    });
    vi.mocked(getTaskContext).mockResolvedValueOnce(
      buildContext({
        draft: buildDraft({
          draftVersion: 6,
          baseFinalVersion: 1,
          planText: "Conflicting server draft",
        }),
        taskDraftVersion: 6,
        taskFinalVersion: 1,
      }) as unknown as Awaited<ReturnType<typeof getTaskContext>>,
    );
    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity: buildIdentity(serverSnapshot),
    });

    await act(async () => {
      await result.current.queueDraft({
        ...serverDraft,
        planText: "Conflicting local edit",
      });
    });

    await act(async () => {
      const flushResult = await result.current.flushDraft();
      expect(flushResult).toEqual({
        status: "conflict",
        draft: expect.objectContaining({
          planText: "Conflicting local edit",
        }),
      });
    });

    expect(vi.mocked(markWorkflowSyncBatchStatus)).not.toHaveBeenCalledWith(
      expect.any(String),
      "failed",
      expect.anything(),
    );
  });

  it("blocks lease-conflict 409 drafts without entering the rebase retry loop", async () => {
    const leaseError = new ApiError(409, "Task edit lease has expired.");
    vi.mocked(saveTaskDraft).mockRejectedValueOnce(leaseError);
    const serverDraft = buildDraft({
      draftVersion: 5,
      baseFinalVersion: 1,
      planText: "Server draft",
    });
    const serverSnapshot = buildSnapshot({
      taskDraftVersion: 5,
      taskFinalVersion: 1,
    });
    const serverIdentity = buildIdentity(serverSnapshot);
    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity,
    });

    await act(async () => {
      await result.current.queueDraft({
        ...serverDraft,
        planText: "Lease-conflicted local edit",
      });
    });

    await act(async () => {
      const flushResult = await result.current.flushDraft();
      expect(flushResult).toEqual({
        status: "failed",
        draft: expect.objectContaining({
          planText: "Lease-conflicted local edit",
        }),
        error: leaseError,
      });
    });

    expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(getTaskContext)).not.toHaveBeenCalled();
    expect(vi.mocked(markWorkflowSyncBatchStatus)).toHaveBeenCalledWith(
      `draft:${serverIdentity.sessionKey}`,
      "blocked",
      {
        blockReason: "lease_conflict",
        lastError: "Task edit lease has expired.",
      },
    );
  });

  it("rejects stale cached drafts when the server session snapshot changes", async () => {
    const serverSnapshot = buildSnapshot({
      draftPresent: false,
      taskDraftVersion: 0,
      taskFinalVersion: 0,
      taskWorkArtifactId: "artifact-2",
      sessionKey: "task-1:0:0:no-draft:artifact-2:task_started:task_assigned:user-2",
    });
    const serverIdentity = buildIdentity(serverSnapshot, {
      taskStep: "task_started",
      status: "task_assigned",
      assigneeUserId: "user-2",
      taskWorkArtifactId: "artifact-2",
    });
    const canonicalKey = draftSessionStorageKey(serverIdentity);
    const staleSnapshot = buildSnapshot({
      taskDraftVersion: 3,
      taskFinalVersion: 0,
      taskWorkArtifactId: "artifact-1",
    });
    const staleIdentity = buildIdentity(staleSnapshot);

    vi.mocked(loadDraftCache).mockImplementation(async (key) => {
      if (key === canonicalKey) {
        return buildEnvelope(
          {
            ...staleIdentity,
            sessionKey: serverIdentity.sessionKey,
          },
          buildDraft({ draftVersion: 3, planText: "Reset me" }),
        );
      }
      return undefined;
    });

    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft: null,
      serverSnapshot,
      serverIdentity,
    });

    await waitFor(() => {
      expect(vi.mocked(clearDraftCache)).toHaveBeenCalledWith(canonicalKey);
    });
    expect(result.current.draftState).toBeNull();
    expect(result.current.hasPendingSync).toBe(false);
  });

  it("preserves owner-mismatched cache entries during hydration", async () => {
    const serverDraft = buildDraft({ planText: "Server draft" });
    const serverSnapshot = buildSnapshot();
    const serverIdentity = buildIdentity(serverSnapshot);
    const canonicalKey = draftSessionStorageKey(serverIdentity);
    const ownerMismatchedEnvelope = {
      ...buildEnvelope(serverIdentity, buildDraft({ planText: "Other user cache" })),
      owner: {
        authenticatedUserId: "user-2",
        clientDeviceId: "device-test",
        clientSessionId: "session-other",
      },
    };

    vi.mocked(loadDraftCache).mockImplementation(async (key) =>
      key === canonicalKey ? ownerMismatchedEnvelope : undefined,
    );

    renderDraftSync({
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity,
    });

    await waitFor(() => {
      expect(vi.mocked(loadDraftCache)).toHaveBeenCalledWith(canonicalKey);
    });
    await act(async () => undefined);

    expect(vi.mocked(clearDraftCache)).not.toHaveBeenCalledWith(canonicalKey);
  });

  it("preserves malformed cache entries during hydration", async () => {
    const serverDraft = buildDraft({ planText: "Server draft" });
    const serverSnapshot = buildSnapshot();
    const serverIdentity = buildIdentity(serverSnapshot);
    const canonicalKey = draftSessionStorageKey(serverIdentity);

    vi.mocked(loadDraftCache).mockImplementation(async (key) =>
      key === canonicalKey ? { schemaVersion: 4, savedAt: Date.now() } : undefined,
    );

    renderDraftSync({
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity,
    });

    await waitFor(() => {
      expect(vi.mocked(loadDraftCache)).toHaveBeenCalledWith(canonicalKey);
    });
    await act(async () => undefined);

    expect(vi.mocked(clearDraftCache)).not.toHaveBeenCalledWith(canonicalKey);
  });

  it("does not hydrate cached drafts after the user has started editing", async () => {
    const cacheDeferred = createDeferred<DraftSessionCacheEnvelope | undefined>();
    const serverDraft = buildDraft({
      draftVersion: 4,
      baseFinalVersion: 1,
      planText: "Server draft",
    });
    const serverSnapshot = buildSnapshot({
      taskDraftVersion: 4,
      taskFinalVersion: 1,
    });
    const serverIdentity = buildIdentity(serverSnapshot);
    const canonicalKey = draftSessionStorageKey(serverIdentity);
    const cachedDraft = buildDraft({
      draftVersion: 5,
      baseFinalVersion: 1,
      planText: "Late cached draft",
      formJson: { source: "cache" },
    });
    vi.mocked(loadDraftCache).mockImplementation(async (key) =>
      key === canonicalKey ? cacheDeferred.promise : undefined,
    );

    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity,
    });

    await act(async () => {
      await result.current.queueDraft({
        ...serverDraft,
        planText: "Local edit",
      });
    });

    await act(async () => {
      cacheDeferred.resolve(buildEnvelope(serverIdentity, cachedDraft));
      await cacheDeferred.promise;
    });

    expect(result.current.draftState?.planText).toBe("Local edit");
  });

  it("ignores a late cache hydration after local draft state is cleared", async () => {
    const cacheDeferred = createDeferred<DraftSessionCacheEnvelope | undefined>();
    const serverDraft = buildDraft({
      draftVersion: 4,
      baseFinalVersion: 1,
      planText: "Server draft",
    });
    const serverSnapshot = buildSnapshot({
      taskDraftVersion: 4,
      taskFinalVersion: 1,
    });
    const serverIdentity = buildIdentity(serverSnapshot);
    const canonicalKey = draftSessionStorageKey(serverIdentity);
    const cachedDraft = buildDraft({
      draftVersion: 5,
      baseFinalVersion: 1,
      planText: "Late cached draft",
      formJson: { source: "cache" },
    });
    vi.mocked(loadDraftCache).mockImplementation(async (key) =>
      key === canonicalKey ? cacheDeferred.promise : undefined,
    );

    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft,
      serverSnapshot,
      serverIdentity,
    });

    await act(async () => {
      await result.current.clearLocalDraft();
    });

    await act(async () => {
      cacheDeferred.resolve(buildEnvelope(serverIdentity, cachedDraft));
      await cacheDeferred.promise;
    });

    expect(result.current.draftState?.planText).toBe("Server draft");
    expect(result.current.hasPendingSync).toBe(false);
  });

  it("ignores a late canonical cache hydration after rerendering into a reset session", async () => {
    const cacheDeferred = createDeferred<DraftSessionCacheEnvelope | undefined>();
    const initialServerDraft = buildDraft({
      draftVersion: 4,
      baseFinalVersion: 1,
      planText: "Server draft",
    });
    const initialSnapshot = buildSnapshot({
      taskDraftVersion: 4,
      taskFinalVersion: 1,
    });
    const initialIdentity = buildIdentity(initialSnapshot);
    const initialCanonicalKey = draftSessionStorageKey(initialIdentity);

    const resetSnapshot = buildSnapshot({
      draftPresent: false,
      taskDraftVersion: 0,
      taskFinalVersion: 2,
    });
    const resetIdentity = buildIdentity(resetSnapshot, {
      draftVersion: 0,
      finalVersion: 2,
      draftPresent: false,
      sessionKey: resetSnapshot.sessionKey,
    });
    const cachedDraft = buildDraft({
      draftVersion: 5,
      baseFinalVersion: 1,
      planText: "Late cached draft",
      formJson: { source: "cache" },
    });

    vi.mocked(loadDraftCache).mockImplementation(async (key) =>
      key === initialCanonicalKey ? cacheDeferred.promise : undefined,
    );

    const { result, rerender } = renderHook(
      (props: DraftSyncTestProps) =>
        useDraftSync({
          taskId: props.taskId,
          leaseIdentity,
          serverDraft: props.serverDraft,
          serverIdentity: props.serverIdentity ?? null,
          serverSnapshot: props.serverSnapshot,
        }),
      {
        initialProps: {
          taskId: "task-1",
          serverDraft: initialServerDraft,
          serverSnapshot: initialSnapshot,
          serverIdentity: initialIdentity,
        } as DraftSyncTestProps,
      },
    );

    rerender({
      taskId: "task-1",
      serverDraft: null,
      serverSnapshot: resetSnapshot,
      serverIdentity: resetIdentity,
    });

    await act(async () => {
      cacheDeferred.resolve(buildEnvelope(initialIdentity, cachedDraft));
      await cacheDeferred.promise;
    });

    expect(result.current.draftState).toBeNull();
    expect(result.current.hasPendingSync).toBe(false);
  });

  it("ignores late save completions after a task switch", async () => {
    vi.useFakeTimers();
    const saveDeferred = createDeferred<SaveTaskDraftResponse>();
    vi.mocked(saveTaskDraft).mockReturnValueOnce(saveDeferred.promise);

    const task1Snapshot = buildSnapshot({ taskDraftVersion: 1, taskFinalVersion: 0 });
    const task2Snapshot = buildSnapshot({
      taskId: "task-2",
      taskDraftVersion: 4,
      taskFinalVersion: 2,
    });
    const task1ServerDraft = buildDraft({ draftVersion: 1, planText: "Task 1" });
    const task2ServerDraft = buildDraft({
      draftVersion: 4,
      baseFinalVersion: 2,
      planText: "Task 2 server",
      formJson: { task: 2 },
    });

    const { result, rerender } = renderHook(
      (props: {
        taskId: string;
        serverDraft: DraftState | null;
        serverSnapshot: DraftServerSnapshot;
        serverIdentity: DraftSessionIdentity;
      }) =>
        useDraftSync({
          taskId: props.taskId,
          leaseIdentity,
          serverDraft: props.serverDraft,
          serverIdentity: props.serverIdentity,
          serverSnapshot: props.serverSnapshot,
        }),
      {
        initialProps: {
          taskId: "task-1",
          serverDraft: task1ServerDraft,
          serverSnapshot: task1Snapshot,
          serverIdentity: buildIdentity(task1Snapshot),
        },
      },
    );

    await act(async () => {
      await result.current.queueDraft({
        ...task1ServerDraft,
        planText: "Task 1 local edit",
      });
    });
    await act(async () => {
      vi.advanceTimersByTime(500);
      await Promise.resolve();
    });

    rerender({
      taskId: "task-2",
      serverDraft: task2ServerDraft,
      serverSnapshot: task2Snapshot,
      serverIdentity: buildIdentity(task2Snapshot),
    });

    await act(async () => {
      const payload = vi.mocked(saveTaskDraft).mock.calls[0]?.[1];
      expect(payload).toBeDefined();
      saveDeferred.resolve(buildSaveResponse("task-1", payload!, { draftVersion: 2 }));
      await saveDeferred.promise;
      await Promise.resolve();
    });

    expect(result.current.draftState).toEqual(task2ServerDraft);
    expect(result.current.hasPendingSync).toBe(false);
  });

  it("moves dirty same-task persistence to the new canonical session key", async () => {
    const initialSnapshot = buildSnapshot({ taskDraftVersion: 1, taskFinalVersion: 0 });
    const initialIdentity = buildIdentity(initialSnapshot);
    const nextSnapshot = buildSnapshot({
      taskDraftVersion: 2,
      taskFinalVersion: 0,
    });
    const nextIdentity = buildIdentity(nextSnapshot, {
      draftVersion: 2,
      sessionKey: nextSnapshot.sessionKey,
    });
    const initialDraft = buildDraft({ draftVersion: 1, planText: "Initial" });

    const { result, rerender } = renderHook(
      (props: {
        taskId: string;
        serverDraft: DraftState | null;
        serverSnapshot: DraftServerSnapshot;
        serverIdentity: DraftSessionIdentity;
      }) =>
        useDraftSync({
          taskId: props.taskId,
          leaseIdentity,
          serverDraft: props.serverDraft,
          serverIdentity: props.serverIdentity,
          serverSnapshot: props.serverSnapshot,
        }),
      {
        initialProps: {
          taskId: "task-1",
          serverDraft: initialDraft,
          serverSnapshot: initialSnapshot,
          serverIdentity: initialIdentity,
        },
      },
    );

    await act(async () => {
      await result.current.queueDraft({
        ...initialDraft,
        planText: "Unsaved local edit",
      });
    });

    vi.mocked(saveDraftCache).mockClear();
    vi.mocked(clearDraftCache).mockClear();
    isOnline = false;

    rerender({
      taskId: "task-1",
      serverDraft: buildDraft({
        draftVersion: 2,
        planText: "Server refresh",
      }),
      serverSnapshot: nextSnapshot,
      serverIdentity: nextIdentity,
    });

    await waitFor(() => {
      expect(vi.mocked(saveDraftCache)).toHaveBeenCalledWith(
        draftSessionStorageKey(nextIdentity),
        expect.objectContaining({
          schemaVersion: 4,
          session: nextIdentity,
          draft: expect.objectContaining({
            planText: "Unsaved local edit",
          }),
        }),
      );
    });

    expect(vi.mocked(clearDraftCache)).toHaveBeenCalledWith(
      draftSessionStorageKey(initialIdentity),
    );
    expect(result.current.draftState?.planText).toBe("Unsaved local edit");
    expect(result.current.hasPendingSync).toBe(true);
  });

  it("keeps autosave single-flight with one queued follow-up draft", async () => {
    vi.useFakeTimers();
    const firstSave = createDeferred<SaveTaskDraftResponse>();
    vi.mocked(saveTaskDraft)
      .mockReturnValueOnce(firstSave.promise)
      .mockImplementationOnce(async (taskId: string, payload: SaveTaskDraftPayload) =>
        buildSaveResponse(taskId, payload, { draftVersion: 3 }),
      );

    const initialDraft = buildDraft({ draftVersion: 1, planText: "Initial" });
    const serverSnapshot = buildSnapshot({ taskDraftVersion: 1, taskFinalVersion: 0 });

    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft: initialDraft,
      serverSnapshot,
      serverIdentity: buildIdentity(serverSnapshot),
    });

    await act(async () => {
      await result.current.queueDraft({
        ...initialDraft,
        planText: "First local change",
      });
    });
    await act(async () => {
      vi.advanceTimersByTime(500);
      await Promise.resolve();
    });
    expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledTimes(1);

    await act(async () => {
      await result.current.queueDraft({
        ...initialDraft,
        planText: "Second local change",
      });
    });
    await act(async () => {
      vi.advanceTimersByTime(500);
      await Promise.resolve();
    });
    expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledTimes(1);

    await act(async () => {
      const payload = vi.mocked(saveTaskDraft).mock.calls[0]?.[1];
      expect(payload).toBeDefined();
      firstSave.resolve(buildSaveResponse("task-1", payload!, { draftVersion: 2 }));
      await firstSave.promise;
      await Promise.resolve();
    });
    await act(async () => {
      await vi.runAllTimersAsync();
    });

    expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledTimes(2);
    expect(vi.mocked(saveTaskDraft).mock.calls[1]?.[1]).toEqual(
      expect.objectContaining({
        draft_version: 2,
        plan_text: "Second local change",
      }),
    );
  });

  it("separates queued local changes from active network sync timestamps", async () => {
    vi.useFakeTimers();
    try {
      const firstSave = createDeferred<SaveTaskDraftResponse>();
      const secondSave = createDeferred<SaveTaskDraftResponse>();
      vi.mocked(saveTaskDraft).mockReturnValueOnce(firstSave.promise);
      vi.mocked(saveTaskDraft).mockReturnValueOnce(secondSave.promise);
      vi.spyOn(performance, "now").mockReturnValueOnce(1_000).mockReturnValueOnce(2_000);

      const initialDraft = buildDraft({ draftVersion: 1, planText: "Initial" });
      const serverSnapshot = buildSnapshot({ taskDraftVersion: 1, taskFinalVersion: 0 });

      const { result } = renderDraftSync({
        taskId: "task-1",
        serverDraft: initialDraft,
        serverSnapshot,
        serverIdentity: buildIdentity(serverSnapshot),
      });

      await act(async () => {
        await result.current.queueDraft({
          ...initialDraft,
          planText: "Queued local change",
        });
      });

      expect(result.current.hasPendingSync).toBe(true);
      expect(result.current.hasQueuedLocalChanges).toBe(true);
      expect(result.current.activeSyncStartedAtMs).toBeNull();

      await act(async () => {
        vi.advanceTimersByTime(500);
        await Promise.resolve();
      });

      expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledTimes(1);
      expect(result.current.hasPendingSync).toBe(true);
      expect(result.current.hasQueuedLocalChanges).toBe(false);
      expect(result.current.activeSyncStartedAtMs).toBe(1_000);

      await act(async () => {
        const payload = vi.mocked(saveTaskDraft).mock.calls[0]?.[1];
        expect(payload).toBeDefined();
        firstSave.resolve(buildSaveResponse("task-1", payload!, { draftVersion: 2 }));
        await firstSave.promise;
        await Promise.resolve();
      });

      expect(result.current.hasPendingSync).toBe(false);
      expect(result.current.hasQueuedLocalChanges).toBe(false);
      expect(result.current.activeSyncStartedAtMs).toBeNull();

      await act(async () => {
        await result.current.queueDraft({
          ...initialDraft,
          draftVersion: 2,
          planText: "Second queued change",
        });
      });

      expect(result.current.hasPendingSync).toBe(true);
      expect(result.current.hasQueuedLocalChanges).toBe(true);
      expect(result.current.activeSyncStartedAtMs).toBeNull();

      await act(async () => {
        vi.advanceTimersByTime(500);
        await Promise.resolve();
      });

      expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledTimes(2);
      expect(result.current.hasPendingSync).toBe(true);
      expect(result.current.hasQueuedLocalChanges).toBe(false);
      expect(result.current.activeSyncStartedAtMs).toBe(2_000);

      await act(async () => {
        const payload = vi.mocked(saveTaskDraft).mock.calls[1]?.[1];
        expect(payload).toBeDefined();
        secondSave.resolve(buildSaveResponse("task-1", payload!, { draftVersion: 3 }));
        await secondSave.promise;
        await Promise.resolve();
      });

      expect(result.current.hasPendingSync).toBe(false);
      expect(result.current.hasQueuedLocalChanges).toBe(false);
      expect(result.current.activeSyncStartedAtMs).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps a scheduled autosave when parent renders replace stable lease objects", async () => {
    vi.useFakeTimers();
    try {
      const initialDraft = buildDraft({ draftVersion: 1, planText: "Initial" });
      const serverSnapshot = buildSnapshot({ taskDraftVersion: 1, taskFinalVersion: 0 });
      const props = {
        taskId: "task-1",
        serverDraft: initialDraft,
        serverSnapshot,
        serverIdentity: buildIdentity(serverSnapshot),
        leaseIdentity: { ...leaseIdentity },
      };
      const { result, rerender } = renderDraftSync(props);

      await act(async () => {
        await result.current.queueDraft({
          ...initialDraft,
          planText: "Queued local change",
        });
      });

      rerender({
        ...props,
        leaseIdentity: { ...leaseIdentity },
      });

      await act(async () => {
        vi.advanceTimersByTime(500);
        await Promise.resolve();
      });

      expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledTimes(1);
      expect(vi.mocked(saveTaskDraft).mock.calls[0]?.[1]).toEqual(
        expect.objectContaining({
          plan_text: "Queued local change",
        }),
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps reconciliation single-flight while the session is invalidated", async () => {
    const saveDeferred = createDeferred<never>();
    const contextDeferred = createDeferred<ReturnType<typeof buildContext>>();
    vi.mocked(saveTaskDraft).mockReturnValueOnce(saveDeferred.promise);
    vi.mocked(getTaskContext).mockReturnValueOnce(contextDeferred.promise as never);

    const initialDraft = buildDraft({ draftVersion: 1, planText: "Initial" });
    const serverSnapshot = buildSnapshot({ taskDraftVersion: 1, taskFinalVersion: 0 });
    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft: initialDraft,
      serverSnapshot,
      serverIdentity: buildIdentity(serverSnapshot),
    });

    await act(async () => {
      await result.current.queueDraft({
        ...initialDraft,
        planText: "Local edit",
      });
    });

    const firstFlush = result.current.flushDraft();

    await act(async () => {
      saveDeferred.reject(new ApiError(409, "conflict"));
      try {
        await saveDeferred.promise;
      } catch {
        // Expected by the hook.
      }
      await Promise.resolve();
    });

    await waitFor(() => {
      expect(vi.mocked(getTaskContext)).toHaveBeenCalledTimes(1);
    });

    const secondFlush = result.current.flushDraft();
    expect(vi.mocked(getTaskContext)).toHaveBeenCalledTimes(1);

    await act(async () => {
      contextDeferred.resolve(
        buildContext({
          draft: buildDraft({
            draftVersion: 2,
            baseFinalVersion: 0,
            planText: "Server draft",
          }),
          taskDraftVersion: 2,
          taskFinalVersion: 0,
        }),
      );
      await contextDeferred.promise;
      await firstFlush;
      await secondFlush;
      await Promise.resolve();
    });

    expect(vi.mocked(getTaskContext)).toHaveBeenCalledTimes(1);
    expect(result.current.conflict?.localDraft.planText).toBe("Local edit");
  });

  it("ignores a late save completion after local draft state is cleared", async () => {
    vi.useFakeTimers();
    const saveDeferred = createDeferred<SaveTaskDraftResponse>();
    vi.mocked(saveTaskDraft).mockReturnValueOnce(saveDeferred.promise);

    const initialDraft = buildDraft({ draftVersion: 1, planText: "Initial" });
    const serverSnapshot = buildSnapshot({ taskDraftVersion: 1, taskFinalVersion: 0 });

    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft: initialDraft,
      serverSnapshot,
      serverIdentity: buildIdentity(serverSnapshot),
    });

    await act(async () => {
      await result.current.queueDraft({
        ...initialDraft,
        planText: "Local edit",
      });
    });
    await act(async () => {
      vi.advanceTimersByTime(500);
      await Promise.resolve();
    });

    await act(async () => {
      await result.current.clearLocalDraft();
    });
    vi.mocked(saveDraftCache).mockClear();

    await act(async () => {
      const payload = vi.mocked(saveTaskDraft).mock.calls[0]?.[1];
      expect(payload).toBeDefined();
      saveDeferred.resolve(buildSaveResponse("task-1", payload!, { draftVersion: 2 }));
      await saveDeferred.promise;
      await Promise.resolve();
    });

    expect(result.current.hasPendingSync).toBe(false);
    expect(vi.mocked(saveDraftCache)).not.toHaveBeenCalled();
  });

  it("starts a fresh autosave after clearing local state while a prior autosave is hung", async () => {
    vi.useFakeTimers();
    try {
      const hungSave = createDeferred<SaveTaskDraftResponse>();
      vi.mocked(saveTaskDraft)
        .mockReturnValueOnce(hungSave.promise)
        .mockImplementationOnce(async (taskId: string, payload: SaveTaskDraftPayload) =>
          buildSaveResponse(taskId, payload, { draftVersion: 16 }),
        );

      const staleDraft = buildDraft({
        draftVersion: 14,
        planText: "Stale local basis",
        questionnaireJson: { stale: true },
      });
      const freshDraft = buildDraft({
        draftVersion: 15,
        planText: "Server copy",
        questionnaireJson: { server: true },
      });
      const staleSnapshot = buildSnapshot({ taskDraftVersion: 14, taskFinalVersion: 0 });
      vi.mocked(getTaskContext).mockResolvedValueOnce(
        buildContext({
          draft: freshDraft,
          taskDraftVersion: 15,
          taskFinalVersion: 0,
        }) as unknown as Awaited<ReturnType<typeof getTaskContext>>,
      );

      const { result } = renderDraftSync({
        taskId: "task-1",
        serverDraft: staleDraft,
        serverSnapshot: staleSnapshot,
        serverIdentity: buildIdentity(staleSnapshot),
      });

      await act(async () => {
        await result.current.queueDraft({
          ...staleDraft,
          questionnaireJson: { stale: true, local: "before clear" },
        });
        await vi.advanceTimersByTimeAsync(500);
        await Promise.resolve();
      });

      expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledTimes(1);
      expect(result.current.hasPendingSync).toBe(true);

      await act(async () => {
        await result.current.clearLocalDraft();
      });

      expect(result.current.draftState).toEqual(freshDraft);
      expect(result.current.hasPendingSync).toBe(false);

      await act(async () => {
        await result.current.queueDraft({
          ...freshDraft,
          questionnaireJson: { server: true, local: "after clear" },
        });
        await vi.advanceTimersByTimeAsync(500);
        await Promise.resolve();
        await Promise.resolve();
      });

      expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledTimes(2);
      expect(vi.mocked(saveTaskDraft).mock.calls[1]?.[1]).toEqual(
        expect.objectContaining({
          draft_version: 15,
          questionnaire_json: { server: true, local: "after clear" },
        }),
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it("abandons a stale active autosave before retrying a draft flush", async () => {
    vi.useFakeTimers();
    try {
      const hungSave = createDeferred<SaveTaskDraftResponse>();
      vi.mocked(saveTaskDraft)
        .mockReturnValueOnce(hungSave.promise)
        .mockImplementationOnce(async (taskId: string, payload: SaveTaskDraftPayload) =>
          buildSaveResponse(taskId, payload, { draftVersion: 2 }),
        );

      const initialDraft = buildDraft({ draftVersion: 1, planText: "Initial" });
      const serverSnapshot = buildSnapshot({ taskDraftVersion: 1, taskFinalVersion: 0 });
      const { result } = renderDraftSync({
        taskId: "task-1",
        serverDraft: initialDraft,
        serverSnapshot,
        serverIdentity: buildIdentity(serverSnapshot),
      });

      await act(async () => {
        await result.current.queueDraft({
          ...initialDraft,
          planText: "Local edit",
        });
        await vi.advanceTimersByTimeAsync(500);
        await Promise.resolve();
      });

      expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledTimes(1);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(15_000);
      });

      let flushResult!: Awaited<ReturnType<typeof result.current.flushDraft>>;
      await act(async () => {
        flushResult = await result.current.flushDraft();
      });

      expect(flushResult.status).toBe("saved");
      expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledTimes(2);
      expect(vi.mocked(saveTaskDraft).mock.calls[0]?.[2]?.signal?.aborted).toBe(true);
      expect(vi.mocked(saveTaskDraft).mock.calls[1]?.[1]).toEqual(
        expect.objectContaining({
          draft_version: 1,
          plan_text: "Local edit",
        }),
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it("waits for durable draft cache and sync batch cleanup before clearLocalDraft resolves", async () => {
    const cacheSave = createDeferred<void>();
    vi.mocked(saveDraftCache).mockImplementationOnce(() => cacheSave.promise);
    const initialDraft = buildDraft({ draftVersion: 1, planText: "Initial" });
    const serverSnapshot = buildSnapshot({ taskDraftVersion: 1, taskFinalVersion: 0 });
    const serverIdentity = buildIdentity(serverSnapshot);
    const canonicalKey = draftSessionStorageKey(serverIdentity);

    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft: initialDraft,
      serverSnapshot,
      serverIdentity,
    });

    await act(async () => {
      await result.current.queueDraft({
        ...initialDraft,
        planText: "Local edit to clear",
      });
    });
    await waitFor(() => {
      expect(vi.mocked(saveDraftCache)).toHaveBeenCalledWith(
        canonicalKey,
        expect.objectContaining({
          draft: expect.objectContaining({ planText: "Local edit to clear" }),
        }),
      );
    });

    vi.mocked(clearDraftCache).mockClear();
    vi.mocked(markWorkflowSyncBatchStatus).mockClear();

    let clearSettled = false;
    let clearPromise!: Promise<void>;
    act(() => {
      clearPromise = result.current.clearLocalDraft().then(() => {
        clearSettled = true;
      });
    });
    await Promise.resolve();
    await Promise.resolve();

    expect(clearSettled).toBe(false);
    expect(vi.mocked(clearDraftCache)).not.toHaveBeenCalledWith(canonicalKey);
    expect(vi.mocked(markWorkflowSyncBatchStatus)).not.toHaveBeenCalledWith(
      `draft:${serverIdentity.sessionKey}`,
      "cleanup_pending",
    );

    await act(async () => {
      cacheSave.resolve();
      await clearPromise;
    });

    expect(clearSettled).toBe(true);
    expect(vi.mocked(clearDraftCache)).toHaveBeenCalledWith(canonicalKey);
    expect(vi.mocked(markWorkflowSyncBatchStatus)).toHaveBeenCalledWith(
      `draft:${serverIdentity.sessionKey}`,
      "cleanup_pending",
    );
    expect(vi.mocked(deleteWorkflowSyncBatchMetadata)).toHaveBeenCalledWith(
      `draft:${serverIdentity.sessionKey}`,
    );
    expect(result.current.draftState).toEqual(initialDraft);
    expect(result.current.hasPendingSync).toBe(false);
  });

  it("adopts the latest server draft after clearing local work before accepting new edits", async () => {
    vi.useFakeTimers();
    try {
      const staleServerDraft = buildDraft({
        draftVersion: 14,
        planText: "Stale server draft",
        questionnaireJson: { stale: true },
      });
      const freshServerDraft = buildDraft({
        draftVersion: 15,
        planText: "Fresh server draft",
        questionnaireJson: { fresh: true },
      });
      const staleSnapshot = buildSnapshot({
        taskDraftVersion: 14,
        taskFinalVersion: 0,
      });
      const freshContext = buildContext({
        draft: freshServerDraft,
        taskDraftVersion: 15,
        taskFinalVersion: 0,
      });
      vi.mocked(getTaskContext).mockResolvedValueOnce(
        freshContext as unknown as Awaited<ReturnType<typeof getTaskContext>>,
      );

      const { result } = renderDraftSync({
        taskId: "task-1",
        serverDraft: staleServerDraft,
        serverSnapshot: staleSnapshot,
        serverIdentity: buildIdentity(staleSnapshot),
      });

      await act(async () => {
        await result.current.clearLocalDraft();
      });

      expect(result.current.draftState).toEqual(freshServerDraft);
      expect(result.current.hasPendingSync).toBe(false);

      await act(async () => {
        await result.current.queueDraft({
          ...freshServerDraft,
          questionnaireJson: { fresh: true, local: "new edit" },
        });
        await vi.advanceTimersByTimeAsync(500);
        await Promise.resolve();
        await Promise.resolve();
      });

      expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledWith(
        "task-1",
        expect.objectContaining({
          draft_version: 15,
          questionnaire_json: { fresh: true, local: "new edit" },
        }),
        expect.objectContaining({ signal: expect.any(AbortSignal) }),
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it("auto-resolves an active-session 409 when only draft metadata drifted", async () => {
    vi.mocked(saveTaskDraft).mockRejectedValueOnce(new ApiError(409, "conflict"));
    const initialDraft = buildDraft({ draftVersion: 1, planText: "Initial" });
    const serverSnapshot = buildSnapshot({ taskDraftVersion: 1, taskFinalVersion: 0 });
    vi.mocked(getTaskContext).mockResolvedValueOnce(
      buildContext({
        draft: buildDraft({
          draftVersion: 2,
          baseFinalVersion: 1,
          planText: "Same authored content",
          questionnaireJson: {
            sections: [
              {
                key: "patient_info",
                label: "Patient Info",
                rating: "Helpful",
                rationale: {
                  label: "Rationale",
                  value: "Same rationale",
                  explicit_blank: false,
                },
              },
            ],
          },
        }),
        taskDraftVersion: 2,
        taskFinalVersion: 1,
      }) as unknown as Awaited<ReturnType<typeof getTaskContext>>,
    );
    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft: initialDraft,
      serverSnapshot,
      serverIdentity: buildIdentity(serverSnapshot),
    });

    await act(async () => {
      await result.current.queueDraft({
        ...initialDraft,
        baseFinalVersion: 0,
        planText: "Same authored content",
        questionnaireJson: {
          sections: [
            {
              key: "patient_info",
              rating: "Helpful",
              rationale: { value: "Same rationale", explicit_blank: false },
            },
          ],
        },
      });
    });

    await act(async () => {
      const flushResult = await result.current.flushDraft();
      expect(flushResult).toEqual(
        expect.objectContaining({
          status: "saved",
          draft: expect.objectContaining({
            draftVersion: 2,
            baseFinalVersion: 1,
            planText: "Same authored content",
          }),
        }),
      );
    });

    expect(result.current.conflict).toBeNull();
    expect(result.current.hasPendingSync).toBe(false);
    expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(getTaskContext)).toHaveBeenCalledWith("task-1");
  });

  it("retries an active-session 409 after rebasing local content over a no-content server draft", async () => {
    vi.mocked(saveTaskDraft).mockRejectedValueOnce(new ApiError(409, "conflict"));
    const initialDraft = buildDraft({ draftVersion: 1, planText: "Initial" });
    const serverSnapshot = buildSnapshot({ taskDraftVersion: 1, taskFinalVersion: 0 });
    vi.mocked(getTaskContext).mockResolvedValueOnce(
      buildContext({
        draft: buildDraft({
          draftVersion: 2,
          baseFinalVersion: 0,
          planText: "",
          formJson: {
            chat_ehr_chart_review: {
              sections: [
                {
                  key: "allergies",
                  label: "Allergies",
                  entry: { value: "", explicit_blank: false },
                },
              ],
            },
          },
          questionnaireJson: {
            sections: [
              {
                key: "patient_info",
                label: "Patient Info",
                rating: null,
                rationale: { value: "", explicit_blank: false },
              },
            ],
          },
        }),
        taskDraftVersion: 2,
        taskFinalVersion: 0,
      }) as unknown as Awaited<ReturnType<typeof getTaskContext>>,
    );
    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft: initialDraft,
      serverSnapshot,
      serverIdentity: buildIdentity(serverSnapshot),
    });

    await act(async () => {
      await result.current.queueDraft({
        ...initialDraft,
        planText: "Local content after metadata race",
      });
    });

    await act(async () => {
      const flushResult = await result.current.flushDraft();
      expect(flushResult).toEqual(
        expect.objectContaining({
          status: "saved",
          draft: expect.objectContaining({
            draftVersion: 3,
            planText: "Local content after metadata race",
          }),
        }),
      );
    });

    expect(result.current.conflict).toBeNull();
    expect(vi.mocked(saveTaskDraft)).toHaveBeenCalledTimes(2);
    expect(vi.mocked(saveTaskDraft).mock.calls[1]?.[1]).toEqual(
      expect.objectContaining({
        draft_version: 2,
        plan_text: "Local content after metadata race",
      }),
    );
  });

  it("reconciles an active-session 409 into conflict state", async () => {
    vi.useFakeTimers();
    const saveDeferred = createDeferred<never>();
    vi.mocked(saveTaskDraft).mockReturnValueOnce(saveDeferred.promise);
    const contextDeferred = createDeferred<ReturnType<typeof buildContext>>();
    vi.mocked(getTaskContext).mockReturnValueOnce(contextDeferred.promise as never);

    const initialDraft = buildDraft({ draftVersion: 1, planText: "Initial" });
    const serverSnapshot = buildSnapshot({ taskDraftVersion: 1, taskFinalVersion: 0 });
    const { result } = renderDraftSync({
      taskId: "task-1",
      serverDraft: initialDraft,
      serverSnapshot,
      serverIdentity: buildIdentity(serverSnapshot),
    });

    await act(async () => {
      await result.current.queueDraft({
        ...initialDraft,
        planText: "Local conflict change",
        formJson: {
          chat_ehr_chart_review: {
            raw_text: "Local ChatEHR conflict",
            lookback: {
              option: "custom",
              custom_start_date: "2030-03-01",
              custom_end_date: "2030-03-05",
            },
            sections: [{ key: "allergies", entry: { value: "NKDA", explicit_blank: false } }],
          },
        },
      });
    });
    await act(async () => {
      vi.advanceTimersByTime(500);
      await Promise.resolve();
    });

    await act(async () => {
      saveDeferred.reject(new ApiError(409, "conflict"));
      try {
        await saveDeferred.promise;
      } catch {
        // Expected by the hook.
      }
      await Promise.resolve();
    });

    await act(async () => {
      contextDeferred.resolve(
        buildContext({
          draft: buildDraft({
            draftVersion: 3,
            baseFinalVersion: 0,
            planText: "Server conflict",
            formJson: {
              chat_ehr_chart_review: {
                raw_text: "Server ChatEHR conflict",
                lookback: {
                  option: "7_days",
                  custom_start_date: null,
                  custom_end_date: null,
                },
                sections: [{ key: "allergies", entry: { value: "Penicillin", explicit_blank: false } }],
              },
            },
          }),
          taskDraftVersion: 3,
          taskFinalVersion: 0,
        }),
      );
      await contextDeferred.promise;
      await Promise.resolve();
    });

    expect(result.current.conflict).not.toBeNull();
    expect(result.current.conflict?.localDraft.planText).toBe("Local conflict change");
    expect(result.current.conflict?.serverDraft.planText).toBe("Server conflict");
    expect(result.current.conflict?.localDraft.formJson).toEqual({
      chat_ehr_chart_review: {
        raw_text: "Local ChatEHR conflict",
        lookback: {
          option: "custom",
          custom_start_date: "2030-03-01",
          custom_end_date: "2030-03-05",
        },
        sections: [{ key: "allergies", entry: { value: "NKDA", explicit_blank: false } }],
      },
    });
  });
});
