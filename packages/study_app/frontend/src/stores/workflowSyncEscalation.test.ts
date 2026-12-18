import { describe, expect, it } from "vitest";

import {
  isRecoverableWorkflowSyncStatus,
  isWorkflowSyncInactivePastGrace,
  isWorkflowSyncStale,
  nextWorkflowSyncStaleAt,
  shouldNotifyLocalSyncRecovered,
  WORKFLOW_SYNC_INACTIVE_RESET_GRACE_MS,
  WORKFLOW_SYNC_STALE_MS,
  WORKFLOW_SYNC_STALE_SECONDS,
} from "./workflowSyncEscalation";

describe("workflowSyncEscalation", () => {
  it("classifies stale sync timing at the configured threshold boundary", () => {
    const startedAt = 1_000;

    expect(nextWorkflowSyncStaleAt(startedAt)).toBe(startedAt + WORKFLOW_SYNC_STALE_MS);
    expect(WORKFLOW_SYNC_STALE_SECONDS).toBe(15);
    expect(isWorkflowSyncStale(startedAt, startedAt + WORKFLOW_SYNC_STALE_MS - 1)).toBe(false);
    expect(isWorkflowSyncStale(startedAt, startedAt + WORKFLOW_SYNC_STALE_MS)).toBe(true);
    expect(isWorkflowSyncStale(startedAt, startedAt + WORKFLOW_SYNC_STALE_MS + 1)).toBe(true);
  });

  it("classifies inactive reset timing at the configured grace boundary", () => {
    const inactiveStartedAt = 2_000;

    expect(
      isWorkflowSyncInactivePastGrace(
        inactiveStartedAt,
        inactiveStartedAt + WORKFLOW_SYNC_INACTIVE_RESET_GRACE_MS - 1,
      ),
    ).toBe(false);
    expect(
      isWorkflowSyncInactivePastGrace(
        inactiveStartedAt,
        inactiveStartedAt + WORKFLOW_SYNC_INACTIVE_RESET_GRACE_MS,
      ),
    ).toBe(true);
  });

  it.each(["failed", "blocked", "scan_failed"])(
    "treats %s as a recoverable workflow sync status",
    (status) => {
      expect(isRecoverableWorkflowSyncStatus(status)).toBe(true);
    },
  );

  it.each([null, undefined, "idle", "pending", "syncing", "cleanup_pending", "unknown"])(
    "does not treat %s as a recoverable workflow sync status",
    (status) => {
      expect(isRecoverableWorkflowSyncStatus(status)).toBe(false);
    },
  );

  it("only notifies recovery after a seen recoverable problem reaches server synced", () => {
    expect(
      shouldNotifyLocalSyncRecovered({
        canNotify: true,
        hasRecoverableProblem: false,
        recoverableProblemSeen: true,
        serverSynced: true,
      }),
    ).toBe(true);
    expect(
      shouldNotifyLocalSyncRecovered({
        canNotify: true,
        hasRecoverableProblem: true,
        recoverableProblemSeen: true,
        serverSynced: true,
      }),
    ).toBe(false);
    expect(
      shouldNotifyLocalSyncRecovered({
        canNotify: true,
        hasRecoverableProblem: false,
        recoverableProblemSeen: false,
        serverSynced: true,
      }),
    ).toBe(false);
    expect(
      shouldNotifyLocalSyncRecovered({
        canNotify: true,
        hasRecoverableProblem: false,
        recoverableProblemSeen: true,
        serverSynced: false,
      }),
    ).toBe(false);
    expect(
      shouldNotifyLocalSyncRecovered({
        canNotify: false,
        hasRecoverableProblem: false,
        recoverableProblemSeen: true,
        serverSynced: true,
      }),
    ).toBe(false);
  });
});
