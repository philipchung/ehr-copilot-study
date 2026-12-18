import { beforeEach, describe, expect, it, vi } from "vitest";

import { localBrowserStorage, sessionBrowserStorage } from "../browserStorage";
import {
  WORKFLOW_EDIT_SESSION_LOCK_TTL_MS,
  acquireWorkflowEditSessionLock,
  buildWorkflowEditSessionLockKey,
  getWorkflowEditSessionLockState,
  readWorkflowEditSessionLock,
  releaseWorkflowEditSessionLock,
  subscribeWorkflowEditSessionLock,
  type WorkflowEditSessionLockIdentity,
} from "./workflowEditSessionLock";

const identity: WorkflowEditSessionLockIdentity = {
  authenticatedUserId: "user-1",
  clientDeviceId: "device-1",
  clientSessionId: "session-1",
  taskId: "task-1",
  taskWorkArtifactId: "artifact-1",
};

describe("workflowEditSessionLock", () => {
  beforeEach(() => {
    localBrowserStorage.clear();
    sessionBrowserStorage.clear();
  });

  it("allows one same-device tab to own a task edit session and blocks another", () => {
    const firstTab = acquireWorkflowEditSessionLock({
      identity,
      now: 1_000,
      tabInstanceId: "tab-a",
      tabRuntimeId: "runtime-a",
    });
    const secondTab = getWorkflowEditSessionLockState({
      identity,
      now: 1_000,
      tabInstanceId: "tab-b",
      tabRuntimeId: "runtime-b",
    });

    expect(firstTab.status).toBe("owned");
    expect(firstTab.canEdit).toBe(true);
    expect(firstTab.lock?.schemaVersion).toBe(2);
    expect(firstTab.lock?.tabRuntimeId).toBe("runtime-a");
    expect(secondTab.status).toBe("blocked");
    expect(secondTab.canEdit).toBe(false);
    expect(secondTab.lock?.tabInstanceId).toBe("tab-a");
  });

  it("blocks a duplicated tab that has the same stored tab id but a different runtime", () => {
    acquireWorkflowEditSessionLock({
      identity,
      now: 1_000,
      tabInstanceId: "tab-a",
      tabRuntimeId: "runtime-a",
    });

    const duplicateTab = getWorkflowEditSessionLockState({
      identity,
      now: 1_000,
      tabInstanceId: "tab-a",
      tabRuntimeId: "runtime-duplicate",
    });

    expect(duplicateTab.status).toBe("blocked");
    expect(duplicateTab.canEdit).toBe(false);
    expect(duplicateTab.lock?.tabRuntimeId).toBe("runtime-a");
  });

  it("lets a reload recover its same-tab lock after the live-peer handshake settles", () => {
    acquireWorkflowEditSessionLock({
      identity,
      now: 1_000,
      tabInstanceId: "tab-a",
      tabRuntimeId: "runtime-before-reload",
    });

    const reloadTab = acquireWorkflowEditSessionLock({
      allowSameTabInstanceLockRecovery: true,
      identity,
      now: 2_000,
      tabInstanceId: "tab-a",
      tabRuntimeId: "runtime-after-reload",
    });

    expect(reloadTab.status).toBe("owned");
    expect(readWorkflowEditSessionLock(identity)?.tabRuntimeId).toBe(
      "runtime-after-reload",
    );
  });

  it("ignores legacy v1 local lock records", () => {
    localBrowserStorage.setJson(buildWorkflowEditSessionLockKey(identity), {
      schemaVersion: 1,
      ...identity,
      acquiredAt: 1_000,
      heartbeatAt: 1_000,
      tabInstanceId: "tab-a",
    });

    expect(readWorkflowEditSessionLock(identity)).toBeNull();
    expect(
      getWorkflowEditSessionLockState({
        identity,
        now: 1_000,
        tabInstanceId: "tab-a",
        tabRuntimeId: "runtime-a",
      }).status,
    ).toBe("available");
  });

  it("lets a blocked same-device tab explicitly take over the edit session", () => {
    acquireWorkflowEditSessionLock({
      identity,
      now: 1_000,
      tabInstanceId: "tab-a",
      tabRuntimeId: "runtime-a",
    });

    const takeover = acquireWorkflowEditSessionLock({
      force: true,
      identity,
      now: 2_000,
      tabInstanceId: "tab-b",
      tabRuntimeId: "runtime-b",
    });
    const firstTabAfterTakeover = getWorkflowEditSessionLockState({
      identity,
      now: 2_000,
      tabInstanceId: "tab-a",
      tabRuntimeId: "runtime-a",
    });

    expect(takeover.status).toBe("owned");
    if (takeover.status !== "owned") {
      throw new Error("Expected takeover tab to own the edit session lock.");
    }
    expect(takeover.lock.tabInstanceId).toBe("tab-b");
    expect(takeover.lock.acquiredAt).toBe(2_000);
    expect(firstTabAfterTakeover.status).toBe("blocked");
    expect(firstTabAfterTakeover.lock?.tabInstanceId).toBe("tab-b");
  });

  it("treats stale locks as replaceable after the TTL", () => {
    acquireWorkflowEditSessionLock({
      identity,
      now: 1_000,
      tabInstanceId: "tab-a",
      tabRuntimeId: "runtime-a",
    });

    const staleState = getWorkflowEditSessionLockState({
      identity,
      now: 1_000 + WORKFLOW_EDIT_SESSION_LOCK_TTL_MS + 1,
      tabInstanceId: "tab-b",
      tabRuntimeId: "runtime-b",
    });
    const replacement = acquireWorkflowEditSessionLock({
      identity,
      now: 1_000 + WORKFLOW_EDIT_SESSION_LOCK_TTL_MS + 1,
      tabInstanceId: "tab-b",
      tabRuntimeId: "runtime-b",
    });

    expect(staleState.status).toBe("stale");
    expect(staleState.canTakeOver).toBe(true);
    expect(replacement.status).toBe("owned");
    expect(readWorkflowEditSessionLock(identity)?.tabInstanceId).toBe("tab-b");
  });

  it("notifies same-tab subscribers when the local lock changes", () => {
    const listener = vi.fn();
    const unsubscribe = subscribeWorkflowEditSessionLock(listener);

    acquireWorkflowEditSessionLock({
      identity,
      now: 1_000,
      tabInstanceId: "tab-a",
      tabRuntimeId: "runtime-a",
    });
    releaseWorkflowEditSessionLock({
      identity,
      tabInstanceId: "tab-a",
      tabRuntimeId: "runtime-a",
    });
    unsubscribe();

    expect(listener).toHaveBeenCalledTimes(2);
  });
});
