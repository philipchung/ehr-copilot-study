import { afterEach, describe, expect, it, vi } from "vitest";

import type { LocalSyncAttentionState } from "../workflowActionAvailability";
import {
  createWorkflowSyncDiagnosticId,
  emitWorkflowSyncDiagnosticEvent,
  WORKFLOW_SYNC_DIAGNOSTIC_EVENT,
  workflowSyncAttentionDiagnosticSummary,
  type WorkflowSyncDiagnosticPayload,
} from "../workflowSyncDiagnostics";

function attentionState(overrides?: Partial<LocalSyncAttentionState>): LocalSyncAttentionState {
  return {
    actions: {},
    canDiscardSafeLocalCopy: false,
    canRefresh: true,
    canRetry: false,
    issues: [
      {
        details: ["raw batch detail that must not be emitted"],
        key: "draft:task-123",
        kind: "draft",
        resolutionKind: "refresh_server_wins",
        severity: "attention",
        summary: "summary that must not be emitted",
        title: "title that must not be emitted",
      },
      {
        details: [],
        key: "timer:task-123",
        kind: "timer",
        severity: "attention",
        summary: "timer summary that must not be emitted",
        title: "timer title that must not be emitted",
      },
    ],
    key: JSON.stringify({
      details: ["raw batch detail that must not be emitted"],
      taskId: "task-123",
    }),
    message: "message that must not be emitted",
    primaryAction: "refresh_workflow",
    title: "Local Sync Needs Attention",
    ...overrides,
  };
}

describe("workflowSyncDiagnostics", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("dispatches diagnostic payloads as window custom events", () => {
    const events: WorkflowSyncDiagnosticPayload[] = [];
    const listener = (event: Event) => {
      events.push((event as CustomEvent<WorkflowSyncDiagnosticPayload>).detail);
    };
    window.addEventListener(WORKFLOW_SYNC_DIAGNOSTIC_EVENT, listener);

    emitWorkflowSyncDiagnosticEvent({ event: "local_sync_recovered" });

    window.removeEventListener(WORKFLOW_SYNC_DIAGNOSTIC_EVENT, listener);
    expect(events).toEqual([{ event: "local_sync_recovered" }]);
  });

  it("summarizes attention state with an opaque diagnostic id and without raw keys, messages, or issue details", () => {
    const diagnosticId = "visible-modal-diagnostic-id";
    const summary = workflowSyncAttentionDiagnosticSummary(
      attentionState(),
      diagnosticId,
    );
    const serialized = JSON.stringify(summary);

    expect(summary).toEqual({
      diagnosticId,
      issueCount: 2,
      issueCountsByKind: {
        draft: 1,
        scan: 0,
        timer: 1,
      },
      issueKinds: ["draft", "timer"],
      primaryAction: "refresh_workflow",
    });
    expect(serialized).not.toContain("task-123");
    expect(serialized).not.toContain("raw batch detail");
    expect(serialized).not.toContain("summary that must not be emitted");
    expect(serialized).not.toContain("title that must not be emitted");
  });

  it("generates diagnostic ids without hashing raw attention state", () => {
    const randomUUID = vi.fn(() => "opaque-random-id");
    vi.stubGlobal("crypto", { randomUUID });

    expect(createWorkflowSyncDiagnosticId()).toBe("opaque-random-id");
    expect(randomUUID).toHaveBeenCalledTimes(1);
  });

  it("no-ops safely outside the browser", () => {
    vi.stubGlobal("window", undefined);

    expect(() =>
      emitWorkflowSyncDiagnosticEvent({ event: "local_sync_recovered" }),
    ).not.toThrow();
  });
});
