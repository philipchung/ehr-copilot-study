import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useLocalSyncAttentionController } from "../useLocalSyncAttentionController";
import {
  WORKFLOW_SYNC_DIAGNOSTIC_EVENT,
  type WorkflowSyncDiagnosticPayload,
} from "../workflowSyncDiagnostics";
import type {
  WorkflowActionAvailability,
  WorkflowActionBlocker,
} from "../workflowActionAvailability";

const syncBadge = {
  label: "Server Synced",
  testId: "sync-status-badge",
};

function availabilityWith(blockers: WorkflowActionBlocker[]): WorkflowActionAvailability {
  return {
    available: blockers.length === 0,
    blockers,
    primaryBlocker: blockers[0] ?? null,
  };
}

const retryableLocalSyncBlocker: WorkflowActionBlocker = {
  code: "draft_sync_failed",
  title: "Draft sync did not complete",
  message: "The local draft could not sync.",
  resolutionKind: "retry_after_reauth",
  resolutionMessage: "Retry sync.",
  actions: [
    {
      label: "Retry sync",
      onClick: vi.fn(),
      variant: "primary",
    },
    {
      label: "Refresh status",
      onClick: vi.fn(),
      variant: "secondary",
    },
  ],
};

const pendingTimerOnlyBlocker: WorkflowActionBlocker = {
  code: "timer_sync_pending",
  title: "Timer sync is still pending",
  message:
    "Background timer sync is pending. If timer work cannot be safely bundled with this workflow action, recover timer sync before submitting.",
};

describe("useLocalSyncAttentionController", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("keeps passive local sync attention hidden until the badge is clicked", () => {
    const onClearExplicitLocalSyncBlocker = vi.fn();
    const { result } = renderHook(() =>
      useLocalSyncAttentionController({
        explicitLocalSyncBlocker: null,
        onClearExplicitLocalSyncBlocker,
        resetKey: "task-1",
        syncBadge,
        workflowActionAvailability: availabilityWith([retryableLocalSyncBlocker]),
      }),
    );

    expect(result.current.localSyncAttention).not.toBeNull();
    expect(result.current.localSyncAttentionProps).toBeNull();

    act(() => {
      result.current.syncBadgeForHeader.onClick?.();
    });

    expect(result.current.localSyncAttentionProps?.state.title).toBe(
      "Local Sync Needs Attention",
    );
    expect(result.current.localSyncAttentionProps?.state.canDiscardSafeLocalCopy).toBe(false);

    act(() => {
      result.current.localSyncAttentionProps?.onDismiss();
    });

    expect(result.current.localSyncAttentionProps).toBeNull();
  });

  it("opens local sync attention for an explicit submit-time local sync blocker", () => {
    const onClearExplicitLocalSyncBlocker = vi.fn();
    const { result } = renderHook(() =>
      useLocalSyncAttentionController({
        explicitLocalSyncBlocker: retryableLocalSyncBlocker,
        onClearExplicitLocalSyncBlocker,
        resetKey: "task-1",
        syncBadge,
        workflowActionAvailability: availabilityWith([]),
      }),
    );

    expect(result.current.localSyncAttentionProps?.state.title).toBe(
      "Local Sync Needs Attention",
    );
    expect(result.current.localSyncAttentionProps?.state.canDiscardSafeLocalCopy).toBe(false);
  });

  it("opens local sync attention with plan submission blocked copy on request", () => {
    const onClearExplicitLocalSyncBlocker = vi.fn();
    const { result } = renderHook(() =>
      useLocalSyncAttentionController({
        explicitLocalSyncBlocker: null,
        onClearExplicitLocalSyncBlocker,
        resetKey: "task-1",
        syncBadge,
        workflowActionAvailability: availabilityWith([retryableLocalSyncBlocker]),
      }),
    );

    act(() => {
      result.current.openLocalSyncAttention({ reason: "plan_submission_blocked" });
    });

    expect(result.current.localSyncAttentionProps?.state.title).toBe(
      "Resolve Local Sync Before Submitting Plan",
    );
    expect(result.current.localSyncAttentionProps?.state.message).toBe(
      "Your plan cannot be submitted until locally saved work is recovered or cleared. Review the sync issue below, then retry submission.",
    );
  });

  it("lets callers provide a local sync blocker and questionnaire submission blocked copy", () => {
    const onClearExplicitLocalSyncBlocker = vi.fn();
    const { result } = renderHook(() =>
      useLocalSyncAttentionController({
        explicitLocalSyncBlocker: null,
        onClearExplicitLocalSyncBlocker,
        resetKey: "task-1",
        syncBadge,
        workflowActionAvailability: availabilityWith([]),
      }),
    );

    act(() => {
      result.current.openLocalSyncAttention({
        blocker: retryableLocalSyncBlocker,
        reason: "questionnaire_submission_blocked",
      });
    });

    expect(result.current.localSyncAttentionProps?.state.title).toBe(
      "Resolve Local Sync Before Submitting Questionnaire",
    );
    expect(result.current.localSyncAttentionProps?.state.message).toBe(
      "Your questionnaire cannot be submitted until locally saved work is recovered or cleared. Review the sync issue below, then retry submission.",
    );
  });

  it("keeps pending timer-only submission copy aligned with terminal bundling", () => {
    const onClearExplicitLocalSyncBlocker = vi.fn();
    const { result } = renderHook(() =>
      useLocalSyncAttentionController({
        explicitLocalSyncBlocker: null,
        onClearExplicitLocalSyncBlocker,
        resetKey: "task-1",
        syncBadge,
        workflowActionAvailability: availabilityWith([pendingTimerOnlyBlocker]),
      }),
    );

    act(() => {
      result.current.openLocalSyncAttention({ reason: "questionnaire_submission_blocked" });
    });

    expect(result.current.localSyncAttentionProps?.state.title).toBe("Submission paused");
    expect(result.current.localSyncAttentionProps?.state.message).toContain(
      "Same-workflow timer activity can be included with submission",
    );
    expect(result.current.localSyncAttentionProps?.state.message).not.toContain(
      "must finish syncing",
    );
  });

  it("does not emit attention-opened diagnostics for pending sync review", () => {
    const events: WorkflowSyncDiagnosticPayload[] = [];
    const listener = (event: Event) => {
      events.push((event as CustomEvent<WorkflowSyncDiagnosticPayload>).detail);
    };
    window.addEventListener(WORKFLOW_SYNC_DIAGNOSTIC_EVENT, listener);
    const onClearExplicitLocalSyncBlocker = vi.fn();
    const { result, rerender } = renderHook(() =>
      useLocalSyncAttentionController({
        explicitLocalSyncBlocker: null,
        onClearExplicitLocalSyncBlocker,
        resetKey: "task-1",
        syncBadge,
        workflowActionAvailability: availabilityWith([pendingTimerOnlyBlocker]),
      }),
    );

    act(() => {
      result.current.syncBadgeForHeader.onClick?.();
    });
    rerender();

    expect(result.current.localSyncAttentionProps?.state.title).toBe("Sync in progress");

    act(() => {
      result.current.localSyncAttentionProps?.onDismiss();
    });

    expect(events.filter((event) => event.event === "local_sync_attention_opened"))
      .toHaveLength(0);
    expect(events.filter((event) => event.event === "local_sync_attention_dismissed"))
      .toHaveLength(0);
    window.removeEventListener(WORKFLOW_SYNC_DIAGNOSTIC_EVENT, listener);
  });

  it("reopens dismissed local sync attention for an explicit blocker", () => {
    const onClearExplicitLocalSyncBlocker = vi.fn();
    const { result, rerender } = renderHook(
      ({ explicitLocalSyncBlocker }) =>
        useLocalSyncAttentionController({
          explicitLocalSyncBlocker,
          onClearExplicitLocalSyncBlocker,
          resetKey: "task-1",
          syncBadge,
          workflowActionAvailability: availabilityWith([retryableLocalSyncBlocker]),
        }),
      { initialProps: { explicitLocalSyncBlocker: null as WorkflowActionBlocker | null } },
    );

    act(() => {
      result.current.syncBadgeForHeader.onClick?.();
    });
    act(() => {
      result.current.localSyncAttentionProps?.onDismiss();
    });

    expect(result.current.localSyncAttentionProps).toBeNull();

    rerender({ explicitLocalSyncBlocker: retryableLocalSyncBlocker });

    expect(result.current.localSyncAttentionProps?.state.title).toBe(
      "Local Sync Needs Attention",
    );
  });

  it("clears an explicit local sync blocker when availability no longer supports its identity", () => {
    const onClearExplicitLocalSyncBlocker = vi.fn();
    const { rerender } = renderHook(
      ({ availability, explicitLocalSyncBlocker }) =>
        useLocalSyncAttentionController({
          explicitLocalSyncBlocker,
          onClearExplicitLocalSyncBlocker,
          resetKey: "task-1",
          syncBadge,
          workflowActionAvailability: availability,
        }),
      {
        initialProps: {
          availability: availabilityWith([retryableLocalSyncBlocker]),
          explicitLocalSyncBlocker: retryableLocalSyncBlocker,
        },
      },
    );
    onClearExplicitLocalSyncBlocker.mockClear();

    rerender({
      availability: availabilityWith([]),
      explicitLocalSyncBlocker: retryableLocalSyncBlocker,
    });

    expect(onClearExplicitLocalSyncBlocker).toHaveBeenCalledTimes(1);
  });

  it("keeps an explicit local sync blocker while availability still has the same identity", () => {
    const onClearExplicitLocalSyncBlocker = vi.fn();
    const { rerender } = renderHook(
      ({ availability, explicitLocalSyncBlocker }) =>
        useLocalSyncAttentionController({
          explicitLocalSyncBlocker,
          onClearExplicitLocalSyncBlocker,
          resetKey: "task-1",
          syncBadge,
          workflowActionAvailability: availability,
        }),
      {
        initialProps: {
          availability: availabilityWith([retryableLocalSyncBlocker]),
          explicitLocalSyncBlocker: retryableLocalSyncBlocker,
        },
      },
    );
    onClearExplicitLocalSyncBlocker.mockClear();

    rerender({
      availability: availabilityWith([retryableLocalSyncBlocker]),
      explicitLocalSyncBlocker: retryableLocalSyncBlocker,
    });

    expect(onClearExplicitLocalSyncBlocker).not.toHaveBeenCalled();
  });

  it("resets dismissed attention when the workflow scope changes", () => {
    const onClearExplicitLocalSyncBlocker = vi.fn();
    const { result, rerender } = renderHook(
      ({ resetKey }) =>
        useLocalSyncAttentionController({
          explicitLocalSyncBlocker: null,
          onClearExplicitLocalSyncBlocker,
          resetKey,
          syncBadge,
          workflowActionAvailability: availabilityWith([retryableLocalSyncBlocker]),
        }),
      { initialProps: { resetKey: "task-1" } },
    );

    act(() => {
      result.current.syncBadgeForHeader.onClick?.();
    });
    act(() => {
      result.current.localSyncAttentionProps?.onDismiss();
    });

    expect(result.current.localSyncAttentionProps).toBeNull();

    rerender({ resetKey: "task-2" });
    act(() => {
      result.current.syncBadgeForHeader.onClick?.();
    });

    expect(result.current.localSyncAttentionProps).not.toBeNull();
  });

  it("emits diagnostic events when local sync attention opens and dismisses", () => {
    vi.stubGlobal("crypto", { randomUUID: vi.fn(() => "visible-modal-id-1") });
    const events: WorkflowSyncDiagnosticPayload[] = [];
    const listener = (event: Event) => {
      events.push((event as CustomEvent<WorkflowSyncDiagnosticPayload>).detail);
    };
    window.addEventListener(WORKFLOW_SYNC_DIAGNOSTIC_EVENT, listener);
    const onClearExplicitLocalSyncBlocker = vi.fn();
    const { result, rerender } = renderHook(() =>
      useLocalSyncAttentionController({
        explicitLocalSyncBlocker: null,
        onClearExplicitLocalSyncBlocker,
        resetKey: "task-1",
        syncBadge,
        workflowActionAvailability: availabilityWith([retryableLocalSyncBlocker]),
      }),
    );

    act(() => {
      result.current.syncBadgeForHeader.onClick?.();
    });
    rerender();

    expect(events.filter((event) => event.event === "local_sync_attention_opened"))
      .toHaveLength(1);
    expect(events[0]).toMatchObject({
      diagnosticId: "visible-modal-id-1",
      event: "local_sync_attention_opened",
      issueCount: 1,
      issueCountsByKind: {
        draft: 1,
        scan: 0,
        timer: 0,
      },
      issueKinds: ["draft"],
      primaryAction: "recover_sync",
      reason: "manual_badge_review",
      source: "passive_review",
    });
    expect(JSON.stringify(events[0])).not.toContain("Draft sync did not complete");
    expect(JSON.stringify(events[0])).not.toContain("The local draft could not sync.");
    expect(JSON.stringify(events[0])).not.toContain("local-sync-attention:");

    act(() => {
      result.current.localSyncAttentionProps?.onDismiss();
    });

    expect(events[1]).toMatchObject({
      diagnosticId: (events[0] as Extract<
        WorkflowSyncDiagnosticPayload,
        { event: "local_sync_attention_opened" }
      >).diagnosticId,
      event: "local_sync_attention_dismissed",
      reason: "manual_badge_review",
      source: "passive_review",
    });
    expect(JSON.stringify(events[1])).not.toContain("Draft sync did not complete");
    expect(JSON.stringify(events[1])).not.toContain("local-sync-attention:");
    window.removeEventListener(WORKFLOW_SYNC_DIAGNOSTIC_EVENT, listener);
  });

  it("emits a new diagnostic open event when the visible attention reason changes", () => {
    vi.stubGlobal("crypto", {
      randomUUID: vi
        .fn()
        .mockReturnValueOnce("visible-modal-id-1")
        .mockReturnValueOnce("visible-modal-id-2"),
    });
    const events: WorkflowSyncDiagnosticPayload[] = [];
    const listener = (event: Event) => {
      events.push((event as CustomEvent<WorkflowSyncDiagnosticPayload>).detail);
    };
    window.addEventListener(WORKFLOW_SYNC_DIAGNOSTIC_EVENT, listener);
    const onClearExplicitLocalSyncBlocker = vi.fn();
    const { result, rerender } = renderHook(() =>
      useLocalSyncAttentionController({
        explicitLocalSyncBlocker: null,
        onClearExplicitLocalSyncBlocker,
        resetKey: "task-1",
        syncBadge,
        workflowActionAvailability: availabilityWith([retryableLocalSyncBlocker]),
      }),
    );

    act(() => {
      result.current.syncBadgeForHeader.onClick?.();
    });
    rerender();

    act(() => {
      result.current.openLocalSyncAttention({
        blocker: retryableLocalSyncBlocker,
        reason: "plan_submission_blocked",
      });
    });
    rerender();

    const openedEvents = events.filter(
      (event) => event.event === "local_sync_attention_opened",
    );
    expect(openedEvents).toHaveLength(2);
    expect(openedEvents[0]).toMatchObject({
      diagnosticId: "visible-modal-id-1",
      reason: "manual_badge_review",
      source: "passive_review",
    });
    expect(openedEvents[1]).toMatchObject({
      diagnosticId: "visible-modal-id-2",
      reason: "plan_submission_blocked",
      source: "explicit_blocker",
    });

    act(() => {
      result.current.localSyncAttentionProps?.onDismiss();
    });

    expect(events[events.length - 1]).toMatchObject({
      diagnosticId: "visible-modal-id-2",
      event: "local_sync_attention_dismissed",
      reason: "plan_submission_blocked",
      source: "explicit_blocker",
    });
    expect(JSON.stringify(events)).not.toContain("Draft sync did not complete");
    expect(JSON.stringify(events)).not.toContain("The local draft could not sync.");
    window.removeEventListener(WORKFLOW_SYNC_DIAGNOSTIC_EVENT, listener);
  });
});
