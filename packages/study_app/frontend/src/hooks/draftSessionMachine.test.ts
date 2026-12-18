import { describe, expect, it } from "vitest";

import { ApiError } from "../api/client";
import {
  createDraftSessionState,
  getNextSyncToken,
  reduceDraftSession,
  selectHasPendingSync,
  selectIsSyncing,
  type DraftSessionState,
} from "./draftSessionMachine";
import type { DraftSessionIdentity, DraftServerSnapshot } from "../pages/workflows/components/shared/draftSession";
import type { DraftState } from "../pages/workflows/components/workflowTypes";

function buildDraft(overrides: Partial<DraftState> = {}): DraftState {
  return {
    draftVersion: overrides.draftVersion ?? 1,
    baseFinalVersion: overrides.baseFinalVersion ?? 0,
    planText: overrides.planText ?? "Draft",
    formJson: overrides.formJson ?? {},
    questionnaireJson: overrides.questionnaireJson ?? {},
  };
}

function buildIdentity(overrides: Partial<DraftSessionIdentity> = {}): DraftSessionIdentity {
  const taskId = overrides.taskId ?? "task-1";
  const draftVersion = overrides.draftVersion ?? 1;
  const finalVersion = overrides.finalVersion ?? 0;
  const draftPresent = overrides.draftPresent ?? true;
  const taskWorkArtifactId = overrides.taskWorkArtifactId ?? "artifact-1";
  const taskStep = overrides.taskStep ?? "plan";
  const status = overrides.status ?? "task_in_progress";
  const assigneeUserId = overrides.assigneeUserId ?? "user-1";
  return {
    taskId,
    draftVersion,
    finalVersion,
    draftPresent,
    taskWorkArtifactId,
    taskStep,
    status,
    assigneeUserId,
    sessionKey:
      overrides.sessionKey ??
      [
        taskId,
        draftVersion,
        finalVersion,
        draftPresent ? "draft" : "no-draft",
        taskWorkArtifactId,
        taskStep,
        status,
        assigneeUserId,
      ].join(":"),
  };
}

function buildSnapshot(overrides: Partial<DraftServerSnapshot> = {}): DraftServerSnapshot {
  const identity = buildIdentity({
    taskId: overrides.taskId,
    draftVersion: overrides.taskDraftVersion,
    finalVersion: overrides.taskFinalVersion,
    draftPresent: overrides.draftPresent,
    taskWorkArtifactId: overrides.taskWorkArtifactId,
    sessionKey: overrides.sessionKey,
  });
  return {
    taskId: identity.taskId,
    taskDraftVersion: identity.draftVersion,
    taskFinalVersion: identity.finalVersion,
    draftPresent: identity.draftPresent,
    taskWorkArtifactId: identity.taskWorkArtifactId,
    sessionKey: identity.sessionKey,
  };
}

function createState(args?: {
  taskId?: string | null;
  identity?: DraftSessionIdentity | null;
  snapshot?: DraftServerSnapshot | null;
  serverDraft?: DraftState | null;
}): DraftSessionState {
  return createDraftSessionState({
    taskId: args?.taskId ?? args?.identity?.taskId ?? args?.snapshot?.taskId ?? "task-1",
    identity: args?.identity ?? buildIdentity(),
    snapshot: args?.snapshot ?? buildSnapshot(),
    serverDraft: args?.serverDraft ?? buildDraft(),
  });
}

describe("draftSessionMachine", () => {
  it("adopts a newer server draft while clean in the same session", () => {
    const initial = createState();
    const nextServerDraft = buildDraft({ draftVersion: 2, planText: "Server refresh" });

    const next = reduceDraftSession(initial, {
      type: "SESSION_SEEN",
      taskId: "task-1",
      identity: buildIdentity({ draftVersion: 2, sessionKey: buildIdentity().sessionKey }),
      snapshot: buildSnapshot({ taskDraftVersion: 2, sessionKey: buildIdentity().sessionKey }),
      serverDraft: nextServerDraft,
    });

    expect(next.mode).toBe("clean");
    expect(next.visibleDraft).toEqual(nextServerDraft);
  });

  it("transitions clean to dirty on first local edit", () => {
    const next = reduceDraftSession(createState(), {
      type: "EDIT_APPLIED",
      draft: buildDraft({ planText: "Local edit" }),
    });

    expect(next.mode).toBe("dirty");
    expect(next.queuedDraft?.planText).toBe("Local edit");
    expect(selectHasPendingSync(next)).toBe(true);
  });

  it("marks same-task session drift as invalidated while preserving local work", () => {
    const dirtyState = reduceDraftSession(createState(), {
      type: "EDIT_APPLIED",
      draft: buildDraft({ planText: "Unsaved local edit" }),
    });
    const nextIdentity = buildIdentity({ draftVersion: 2 });

    const next = reduceDraftSession(dirtyState, {
      type: "SESSION_SEEN",
      taskId: "task-1",
      identity: nextIdentity,
      snapshot: buildSnapshot({ taskDraftVersion: 2 }),
      serverDraft: buildDraft({ draftVersion: 2, planText: "Server refresh" }),
    });

    expect(next.epoch).toBe(dirtyState.epoch + 1);
    expect(next.identity).toEqual(nextIdentity);
    expect(next.mode).toBe("invalidated");
    expect(next.visibleDraft?.planText).toBe("Unsaved local edit");
    expect(next.queuedDraft?.planText).toBe("Unsaved local edit");
    expect(next.queuedDraft?.draftVersion).toBe(1);
  });

  it("reconciles invalidated identical content back to clean", () => {
    const dirtyState = reduceDraftSession(createState(), {
      type: "EDIT_APPLIED",
      draft: buildDraft({ draftVersion: 1, planText: "Same content" }),
    });
    const invalidated = reduceDraftSession(dirtyState, {
      type: "SESSION_SEEN",
      taskId: "task-1",
      identity: buildIdentity({ draftVersion: 2 }),
      snapshot: buildSnapshot({ taskDraftVersion: 2 }),
      serverDraft: buildDraft({ draftVersion: 2, planText: "Server refresh" }),
    });

    const reconciled = reduceDraftSession(invalidated, {
      type: "RECONCILE_SUCCEEDED",
      epoch: invalidated.epoch,
      identity: buildIdentity({ draftVersion: 2 }),
      snapshot: buildSnapshot({ taskDraftVersion: 2 }),
      serverDraft: buildDraft({ draftVersion: 2, planText: "Same content" }),
    });

    expect(reconciled.mode).toBe("clean");
    expect(reconciled.visibleDraft?.draftVersion).toBe(2);
  });

  it("reconciles same authored content with structured metadata drift back to clean", () => {
    const localQuestionnaireJson = {
      sections: [
        {
          key: "patient_info",
          rating: "Helpful",
          rationale: { value: "Same content", explicit_blank: false },
        },
      ],
    };
    const serverQuestionnaireJson = {
      sections: [
        {
          key: "patient_info",
          label: "Patient Info",
          rating: "Helpful",
          rationale: {
            label: "Rationale",
            value: "Same content",
            explicit_blank: false,
          },
        },
      ],
      near_miss: null,
    };
    const dirtyState = reduceDraftSession(createState(), {
      type: "EDIT_APPLIED",
      draft: buildDraft({
        draftVersion: 1,
        baseFinalVersion: 0,
        planText: "Same plan",
        questionnaireJson: localQuestionnaireJson,
      }),
    });
    const invalidated = reduceDraftSession(dirtyState, {
      type: "SESSION_SEEN",
      taskId: "task-1",
      identity: buildIdentity({ draftVersion: 2, finalVersion: 1 }),
      snapshot: buildSnapshot({ taskDraftVersion: 2, taskFinalVersion: 1 }),
      serverDraft: buildDraft({
        draftVersion: 2,
        baseFinalVersion: 1,
        planText: "Server refresh",
      }),
    });

    const reconciled = reduceDraftSession(invalidated, {
      type: "RECONCILE_SUCCEEDED",
      epoch: invalidated.epoch,
      identity: buildIdentity({ draftVersion: 2, finalVersion: 1 }),
      snapshot: buildSnapshot({ taskDraftVersion: 2, taskFinalVersion: 1 }),
      serverDraft: buildDraft({
        draftVersion: 2,
        baseFinalVersion: 1,
        planText: "Same plan",
        questionnaireJson: serverQuestionnaireJson,
      }),
    });

    expect(reconciled.mode).toBe("clean");
    expect(reconciled.conflict).toBeNull();
    expect(reconciled.visibleDraft?.questionnaireJson).toEqual(serverQuestionnaireJson);
    expect(reconciled.visibleDraft?.baseFinalVersion).toBe(1);
  });

  it("ignores non-authored form metadata when reconciling same draft content", () => {
    const manualChartReview = {
      sections: [
        {
          key: "patient_info",
          label: "Patient Info",
          entry: { value: "Same manual note", explicit_blank: false },
        },
      ],
    };
    const dirtyState = reduceDraftSession(createState(), {
      type: "EDIT_APPLIED",
      draft: buildDraft({
        draftVersion: 1,
        baseFinalVersion: 0,
        planText: "Same plan",
        formJson: {
          manual_chart_review: manualChartReview,
          local_render_metadata: "client-only",
        },
      }),
    });
    const invalidated = reduceDraftSession(dirtyState, {
      type: "SESSION_SEEN",
      taskId: "task-1",
      identity: buildIdentity({ draftVersion: 2 }),
      snapshot: buildSnapshot({ taskDraftVersion: 2 }),
      serverDraft: buildDraft({
        draftVersion: 2,
        planText: "Same plan",
        formJson: {
          manual_chart_review: manualChartReview,
          server_render_metadata: "server-only",
        },
      }),
    });

    const reconciled = reduceDraftSession(invalidated, {
      type: "RECONCILE_SUCCEEDED",
      epoch: invalidated.epoch,
      identity: buildIdentity({ draftVersion: 2 }),
      snapshot: buildSnapshot({ taskDraftVersion: 2 }),
      serverDraft: buildDraft({
        draftVersion: 2,
        planText: "Same plan",
        formJson: {
          manual_chart_review: manualChartReview,
          server_render_metadata: "server-only",
        },
      }),
    });

    expect(reconciled.mode).toBe("clean");
    expect(reconciled.conflict).toBeNull();
  });

  it("reconciles no-content metadata drift back to clean", () => {
    const dirtyState = reduceDraftSession(createState(), {
      type: "EDIT_APPLIED",
      draft: buildDraft({
        draftVersion: 1,
        planText: "",
        formJson: {},
        questionnaireJson: { sections: [] },
      }),
    });
    const invalidated = reduceDraftSession(dirtyState, {
      type: "SESSION_SEEN",
      taskId: "task-1",
      identity: buildIdentity({ draftVersion: 2 }),
      snapshot: buildSnapshot({ taskDraftVersion: 2 }),
      serverDraft: buildDraft({ draftVersion: 2, planText: "Server refresh" }),
    });
    const serverDraft = buildDraft({
      draftVersion: 2,
      planText: "",
      formJson: {
        chat_ehr_chart_review: {
          sections: [{ key: "allergies", label: "Allergies", entry: { value: "", explicit_blank: false } }],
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
    });

    const reconciled = reduceDraftSession(invalidated, {
      type: "RECONCILE_SUCCEEDED",
      epoch: invalidated.epoch,
      identity: buildIdentity({ draftVersion: 2 }),
      snapshot: buildSnapshot({ taskDraftVersion: 2 }),
      serverDraft,
    });

    expect(reconciled.mode).toBe("clean");
    expect(reconciled.conflict).toBeNull();
    expect(reconciled.visibleDraft).toEqual(serverDraft);
  });

  it("reconciles invalidated missing server draft into a rebased dirty draft", () => {
    const dirtyState = reduceDraftSession(createState(), {
      type: "EDIT_APPLIED",
      draft: buildDraft({ planText: "Local only" }),
    });
    const invalidated = reduceDraftSession(dirtyState, {
      type: "SESSION_SEEN",
      taskId: "task-1",
      identity: buildIdentity({ draftVersion: 0, finalVersion: 2, draftPresent: false }),
      snapshot: buildSnapshot({
        taskDraftVersion: 0,
        taskFinalVersion: 2,
        draftPresent: false,
        sessionKey: buildIdentity({
          draftVersion: 0,
          finalVersion: 2,
          draftPresent: false,
        }).sessionKey,
      }),
      serverDraft: null,
    });

    const reconciled = reduceDraftSession(invalidated, {
      type: "RECONCILE_SUCCEEDED",
      epoch: invalidated.epoch,
      identity: buildIdentity({ draftVersion: 0, finalVersion: 2, draftPresent: false }),
      snapshot: buildSnapshot({
        taskDraftVersion: 0,
        taskFinalVersion: 2,
        draftPresent: false,
        sessionKey: buildIdentity({
          draftVersion: 0,
          finalVersion: 2,
          draftPresent: false,
        }).sessionKey,
      }),
      serverDraft: null,
    });

    expect(reconciled.mode).toBe("dirty");
    expect(reconciled.visibleDraft?.draftVersion).toBe(0);
    expect(reconciled.visibleDraft?.baseFinalVersion).toBe(2);
  });

  it("rebases local first edits onto a blank starter server draft without conflict", () => {
    const initialIdentity = buildIdentity({ draftVersion: 0, draftPresent: false });
    const initialSnapshot = buildSnapshot({ taskDraftVersion: 0, draftPresent: false });
    const dirtyState = reduceDraftSession(
      createState({
        identity: initialIdentity,
        snapshot: initialSnapshot,
        serverDraft: null,
      }),
      {
        type: "EDIT_APPLIED",
        draft: buildDraft({
          draftVersion: 0,
          baseFinalVersion: 0,
          planText: "First local plan text",
        }),
      },
    );
    const starterServerDraft = buildDraft({
      draftVersion: 1,
      baseFinalVersion: 0,
      planText: "",
    });
    const invalidated = reduceDraftSession(dirtyState, {
      type: "SESSION_SEEN",
      taskId: "task-1",
      identity: buildIdentity({ draftVersion: 1, draftPresent: true }),
      snapshot: buildSnapshot({ taskDraftVersion: 1, draftPresent: true }),
      serverDraft: starterServerDraft,
    });

    const reconciled = reduceDraftSession(invalidated, {
      type: "RECONCILE_SUCCEEDED",
      epoch: invalidated.epoch,
      identity: buildIdentity({ draftVersion: 1, draftPresent: true }),
      snapshot: buildSnapshot({ taskDraftVersion: 1, draftPresent: true }),
      serverDraft: starterServerDraft,
    });

    expect(reconciled.mode).toBe("dirty");
    expect(reconciled.conflict).toBeNull();
    expect(reconciled.visibleDraft?.planText).toBe("First local plan text");
    expect(reconciled.visibleDraft?.draftVersion).toBe(1);
    expect(reconciled.queuedDraft?.draftVersion).toBe(1);
  });

  it("rebases a form-only first edit onto a blank starter server draft without conflict", () => {
    const dirtyState = reduceDraftSession(
      createState({
        identity: buildIdentity({ draftVersion: 0, draftPresent: false }),
        snapshot: buildSnapshot({ taskDraftVersion: 0, draftPresent: false }),
        serverDraft: null,
      }),
      {
        type: "EDIT_APPLIED",
        draft: buildDraft({
          draftVersion: 0,
          baseFinalVersion: 0,
          planText: "",
          formJson: { preop: { asa: "II" } },
          questionnaireJson: { sections: [] },
        }),
      },
    );
    const starterServerDraft = buildDraft({
      draftVersion: 1,
      baseFinalVersion: 0,
      planText: "",
      formJson: {},
      questionnaireJson: { sections: [] },
    });
    const invalidated = reduceDraftSession(dirtyState, {
      type: "SESSION_SEEN",
      taskId: "task-1",
      identity: buildIdentity({ draftVersion: 1, draftPresent: true }),
      snapshot: buildSnapshot({ taskDraftVersion: 1, draftPresent: true }),
      serverDraft: starterServerDraft,
    });

    const reconciled = reduceDraftSession(invalidated, {
      type: "RECONCILE_SUCCEEDED",
      epoch: invalidated.epoch,
      identity: buildIdentity({ draftVersion: 1, draftPresent: true }),
      snapshot: buildSnapshot({ taskDraftVersion: 1, draftPresent: true }),
      serverDraft: starterServerDraft,
    });

    expect(reconciled.mode).toBe("dirty");
    expect(reconciled.conflict).toBeNull();
    expect(reconciled.visibleDraft?.formJson).toEqual({ preop: { asa: "II" } });
    expect(reconciled.visibleDraft?.draftVersion).toBe(1);
  });

  it("rebases a questionnaire-only first edit onto a blank starter server draft without conflict", () => {
    const questionnaireJson = {
      sections: [
        {
          key: "patient_info",
          rating: "Helpful",
          rationale: { value: "Structured first edit", explicit_blank: false },
        },
      ],
    };
    const dirtyState = reduceDraftSession(
      createState({
        identity: buildIdentity({ draftVersion: 0, draftPresent: false }),
        snapshot: buildSnapshot({ taskDraftVersion: 0, draftPresent: false }),
        serverDraft: null,
      }),
      {
        type: "EDIT_APPLIED",
        draft: buildDraft({
          draftVersion: 0,
          baseFinalVersion: 0,
          planText: "",
          formJson: {},
          questionnaireJson,
        }),
      },
    );
    const starterServerDraft = buildDraft({
      draftVersion: 1,
      baseFinalVersion: 0,
      planText: "",
      formJson: {},
      questionnaireJson: { sections: [] },
    });
    const invalidated = reduceDraftSession(dirtyState, {
      type: "SESSION_SEEN",
      taskId: "task-1",
      identity: buildIdentity({ draftVersion: 1, draftPresent: true }),
      snapshot: buildSnapshot({ taskDraftVersion: 1, draftPresent: true }),
      serverDraft: starterServerDraft,
    });

    const reconciled = reduceDraftSession(invalidated, {
      type: "RECONCILE_SUCCEEDED",
      epoch: invalidated.epoch,
      identity: buildIdentity({ draftVersion: 1, draftPresent: true }),
      snapshot: buildSnapshot({ taskDraftVersion: 1, draftPresent: true }),
      serverDraft: starterServerDraft,
    });

    expect(reconciled.mode).toBe("dirty");
    expect(reconciled.conflict).toBeNull();
    expect(reconciled.visibleDraft?.questionnaireJson).toEqual(questionnaireJson);
    expect(reconciled.visibleDraft?.draftVersion).toBe(1);
  });

  it("rebases a questionnaire first edit when the server starter contains empty section metadata", () => {
    const localQuestionnaireJson = {
      sections: [
        {
          key: "patient_info",
          rating: "Helpful",
          rationale: { value: "Structured first edit", explicit_blank: false },
        },
      ],
      near_miss: null,
      near_miss_rationale: { value: "", explicit_blank: false },
    };
    const starterQuestionnaireJson = {
      sections: [
        {
          key: "patient_info",
          label: "Patient Info",
          rating: null,
          rationale: { value: "", explicit_blank: false },
        },
      ],
      near_miss: null,
      near_miss_rationale: { value: "", explicit_blank: false },
    };
    const dirtyState = reduceDraftSession(
      createState({
        identity: buildIdentity({ draftVersion: 0, draftPresent: false }),
        snapshot: buildSnapshot({ taskDraftVersion: 0, draftPresent: false }),
        serverDraft: null,
      }),
      {
        type: "EDIT_APPLIED",
        draft: buildDraft({
          draftVersion: 0,
          baseFinalVersion: 0,
          planText: "",
          formJson: {},
          questionnaireJson: localQuestionnaireJson,
        }),
      },
    );
    const starterServerDraft = buildDraft({
      draftVersion: 1,
      baseFinalVersion: 0,
      planText: "",
      formJson: {},
      questionnaireJson: starterQuestionnaireJson,
    });
    const invalidated = reduceDraftSession(dirtyState, {
      type: "SESSION_SEEN",
      taskId: "task-1",
      identity: buildIdentity({ draftVersion: 1, draftPresent: true }),
      snapshot: buildSnapshot({ taskDraftVersion: 1, draftPresent: true }),
      serverDraft: starterServerDraft,
    });

    const reconciled = reduceDraftSession(invalidated, {
      type: "RECONCILE_SUCCEEDED",
      epoch: invalidated.epoch,
      identity: buildIdentity({ draftVersion: 1, draftPresent: true }),
      snapshot: buildSnapshot({ taskDraftVersion: 1, draftPresent: true }),
      serverDraft: starterServerDraft,
    });

    expect(reconciled.mode).toBe("dirty");
    expect(reconciled.conflict).toBeNull();
    expect(reconciled.visibleDraft?.questionnaireJson).toEqual(localQuestionnaireJson);
    expect(reconciled.visibleDraft?.draftVersion).toBe(1);
  });

  it("does not treat a nonblank server version 1 draft as a blank starter draft", () => {
    const dirtyState = reduceDraftSession(
      createState({
        identity: buildIdentity({ draftVersion: 0, draftPresent: false }),
        snapshot: buildSnapshot({ taskDraftVersion: 0, draftPresent: false }),
        serverDraft: null,
      }),
      {
        type: "EDIT_APPLIED",
        draft: buildDraft({
          draftVersion: 0,
          baseFinalVersion: 0,
          planText: "First local plan text",
        }),
      },
    );
    const serverDraft = buildDraft({
      draftVersion: 1,
      baseFinalVersion: 0,
      planText: "Existing server text",
    });
    const invalidated = reduceDraftSession(dirtyState, {
      type: "SESSION_SEEN",
      taskId: "task-1",
      identity: buildIdentity({ draftVersion: 1, draftPresent: true }),
      snapshot: buildSnapshot({ taskDraftVersion: 1, draftPresent: true }),
      serverDraft,
    });

    const reconciled = reduceDraftSession(invalidated, {
      type: "RECONCILE_SUCCEEDED",
      epoch: invalidated.epoch,
      identity: buildIdentity({ draftVersion: 1, draftPresent: true }),
      snapshot: buildSnapshot({ taskDraftVersion: 1, draftPresent: true }),
      serverDraft,
    });

    expect(reconciled.mode).toBe("conflict");
    expect(reconciled.conflict?.serverDraft.planText).toBe("Existing server text");
  });

  it("reconciles differing content into conflict", () => {
    const dirtyState = reduceDraftSession(createState(), {
      type: "EDIT_APPLIED",
      draft: buildDraft({ planText: "Local edit" }),
    });
    const invalidated = reduceDraftSession(dirtyState, {
      type: "SESSION_SEEN",
      taskId: "task-1",
      identity: buildIdentity({ draftVersion: 2 }),
      snapshot: buildSnapshot({ taskDraftVersion: 2 }),
      serverDraft: buildDraft({ draftVersion: 2, planText: "Server refresh" }),
    });

    const reconciled = reduceDraftSession(invalidated, {
      type: "RECONCILE_SUCCEEDED",
      epoch: invalidated.epoch,
      identity: buildIdentity({ draftVersion: 2 }),
      snapshot: buildSnapshot({ taskDraftVersion: 2 }),
      serverDraft: buildDraft({ draftVersion: 2, planText: "Conflicting server" }),
    });

    expect(reconciled.mode).toBe("conflict");
    expect(reconciled.conflict?.localDraft.planText).toBe("Local edit");
  });

  it("returns to clean after a successful sync with no queued follow-up draft", () => {
    const dirtyState = reduceDraftSession(createState(), {
      type: "EDIT_APPLIED",
      draft: buildDraft({ planText: "Local edit" }),
    });
    const token = getNextSyncToken(dirtyState);
    expect(token).not.toBeNull();

    const syncing = reduceDraftSession(dirtyState, {
      type: "SYNC_STARTED",
      token: token!,
      draft: dirtyState.queuedDraft!,
      startedAtMs: 1_000,
    });
    const synced = reduceDraftSession(syncing, {
      type: "SYNC_SUCCEEDED",
      token: token!,
      draft: buildDraft({ draftVersion: 2, planText: "Canonical saved edit" }),
    });

    expect(selectIsSyncing(syncing)).toBe(true);
    expect(synced.mode).toBe("clean");
    expect(synced.visibleDraft?.draftVersion).toBe(2);
    expect(synced.visibleDraft?.planText).toBe("Canonical saved edit");
    expect(synced.identity?.draftVersion).toBe(2);
    expect(synced.identity?.taskWorkArtifactId).toBe("artifact-1");
    expect(synced.snapshot?.taskDraftVersion).toBe(2);
    expect(synced.snapshot?.sessionKey).toBe(synced.identity?.sessionKey);
  });

  it("preserves a queued follow-up draft across sync success", () => {
    const dirtyState = reduceDraftSession(createState(), {
      type: "EDIT_APPLIED",
      draft: buildDraft({ planText: "First edit" }),
    });
    const token = getNextSyncToken(dirtyState)!;
    const syncing = reduceDraftSession(dirtyState, {
      type: "SYNC_STARTED",
      token,
      draft: dirtyState.queuedDraft!,
      startedAtMs: 1_000,
    });
    const syncingWithFollowUp = reduceDraftSession(syncing, {
      type: "EDIT_APPLIED",
      draft: buildDraft({ planText: "Second edit" }),
    });
    const synced = reduceDraftSession(syncingWithFollowUp, {
      type: "SYNC_SUCCEEDED",
      token,
      draft: buildDraft({ draftVersion: 2, planText: "Canonical first edit" }),
    });

    expect(synced.mode).toBe("dirty");
    expect(synced.queuedDraft?.planText).toBe("Second edit");
    expect(synced.queuedDraft?.draftVersion).toBe(2);
  });

  it("keeps the first active sync timestamp across failed retry cycles", () => {
    const dirtyState = reduceDraftSession(createState(), {
      type: "EDIT_APPLIED",
      draft: buildDraft({ planText: "Retrying edit" }),
    });
    const firstToken = getNextSyncToken(dirtyState)!;
    const firstSync = reduceDraftSession(dirtyState, {
      type: "SYNC_STARTED",
      token: firstToken,
      draft: dirtyState.queuedDraft!,
      startedAtMs: 1_000,
    });
    const failed = reduceDraftSession(firstSync, {
      type: "SYNC_FAILED",
      token: firstToken,
      error: new Error("Timed out"),
    });
    const retryToken = getNextSyncToken(failed)!;
    const retrying = reduceDraftSession(failed, {
      type: "SYNC_STARTED",
      token: retryToken,
      draft: failed.queuedDraft!,
      startedAtMs: 5_000,
    });

    expect(failed.mode).toBe("dirty");
    expect(failed.activeSyncStartedAtMs).toBe(1_000);
    expect(retrying.mode).toBe("syncing");
    expect(retrying.activeSyncStartedAtMs).toBe(1_000);
  });

  it("rebases and returns to dirty when keeping the local side of a conflict", () => {
    const conflicted = reduceDraftSession(
      {
        ...createState(),
        mode: "conflict",
        conflict: {
          localDraft: buildDraft({ draftVersion: 1, planText: "Local draft" }),
          serverDraft: buildDraft({ draftVersion: 4, baseFinalVersion: 2, planText: "Server draft" }),
        },
        visibleDraft: buildDraft({ draftVersion: 1, planText: "Local draft" }),
      },
      { type: "CONFLICT_KEEP_MINE" },
    );

    expect(conflicted.mode).toBe("dirty");
    expect(conflicted.queuedDraft?.draftVersion).toBe(4);
    expect(conflicted.queuedDraft?.baseFinalVersion).toBe(2);
  });

  it("adopts the server side of a conflict when requested", () => {
    const serverDraft = buildDraft({ draftVersion: 4, planText: "Server draft" });
    const conflicted = reduceDraftSession(
      {
        ...createState(),
        mode: "conflict",
        conflict: {
          localDraft: buildDraft({ draftVersion: 1, planText: "Local draft" }),
          serverDraft,
        },
        visibleDraft: buildDraft({ draftVersion: 1, planText: "Local draft" }),
      },
      { type: "CONFLICT_USE_SERVER" },
    );

    expect(conflicted.mode).toBe("clean");
    expect(conflicted.visibleDraft).toEqual(serverDraft);
  });

  it("ignores stale async completions whose token no longer matches", () => {
    const dirtyState = reduceDraftSession(createState(), {
      type: "EDIT_APPLIED",
      draft: buildDraft({ planText: "Local edit" }),
    });
    const token = getNextSyncToken(dirtyState)!;
    const syncing = reduceDraftSession(dirtyState, {
      type: "SYNC_STARTED",
      token,
      draft: dirtyState.queuedDraft!,
      startedAtMs: 1_000,
    });
    const switched = reduceDraftSession(syncing, {
      type: "SESSION_SEEN",
      taskId: "task-2",
      identity: buildIdentity({ taskId: "task-2", draftVersion: 5, finalVersion: 2 }),
      snapshot: buildSnapshot({
        taskId: "task-2",
        taskDraftVersion: 5,
        taskFinalVersion: 2,
        sessionKey: buildIdentity({
          taskId: "task-2",
          draftVersion: 5,
          finalVersion: 2,
        }).sessionKey,
      }),
      serverDraft: buildDraft({ draftVersion: 5, baseFinalVersion: 2, planText: "Task 2" }),
    });

    const staleSuccess = reduceDraftSession(switched, {
      type: "SYNC_SUCCEEDED",
      token,
      draft: buildDraft({ draftVersion: 2 }),
    });
    const staleFailure = reduceDraftSession(switched, {
      type: "SYNC_FAILED",
      token,
      error: new ApiError(409, "conflict"),
    });
    const staleReconcile = reduceDraftSession(switched, {
      type: "RECONCILE_SUCCEEDED",
      epoch: token.epoch,
      identity: buildIdentity({ draftVersion: 3 }),
      snapshot: buildSnapshot({ taskDraftVersion: 3 }),
      serverDraft: buildDraft({ draftVersion: 3, planText: "Stale reconcile" }),
    });

    expect(staleSuccess).toEqual(switched);
    expect(staleFailure).toEqual(switched);
    expect(staleReconcile).toEqual(switched);
  });
});
