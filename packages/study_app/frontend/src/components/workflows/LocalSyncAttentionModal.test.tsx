import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { LocalSyncAttentionModal } from "./LocalSyncAttentionModal";
import type { LocalSyncAttentionState } from "../../pages/workflows/components/shared/workflowActionAvailability";
import {
  WORKFLOW_SYNC_DIAGNOSTIC_EVENT,
  type WorkflowSyncDiagnosticPayload,
} from "../../pages/workflows/components/shared/workflowSyncDiagnostics";

const supportApiMocks = vi.hoisted(() => ({
  sendLocalDiscardDiagnostic: vi.fn(async (_payload: unknown) => ({
    diagnostic_id: "visible-modal-id-1",
    recorded: true,
  })),
  sendSyncIssueReport: vi.fn(async (_payload: unknown) => ({
    diagnostic_id: "visible-modal-id-1",
    sent: true,
  })),
}));

vi.mock("../../api/support", () => supportApiMocks);

const diagnosticId = "visible-modal-id-1";

function state(overrides?: Partial<LocalSyncAttentionState>): LocalSyncAttentionState {
  return {
    actions: {
      refreshWorkflow: vi.fn(),
      retrySync: vi.fn(),
    },
    canDiscardSafeLocalCopy: false,
    canRefresh: true,
    canRetry: true,
    issues: [
      {
        details: ["Resolution: Refresh to review the server version.", "draft-batch-1: Reason: server_conflict"],
        key: "draft",
        kind: "draft",
        resolutionKind: "refresh_server_wins",
        severity: "attention",
        summary: "This browser has older locally saved draft data than the server.",
        title: "Draft sync did not complete",
      },
    ],
    key: "local-sync",
    message:
      "Some locally saved work could not sync. Submission is paused until this is resolved so local timing or draft data is not lost.",
    primaryAction: "refresh_workflow",
    title: "Local Sync Needs Attention",
    ...overrides,
  };
}

describe("LocalSyncAttentionModal", () => {
  beforeEach(() => {
    supportApiMocks.sendLocalDiscardDiagnostic.mockClear();
    supportApiMocks.sendLocalDiscardDiagnostic.mockResolvedValue({
      diagnostic_id: diagnosticId,
      recorded: true,
    });
    supportApiMocks.sendSyncIssueReport.mockClear();
    supportApiMocks.sendSyncIssueReport.mockResolvedValue({
      diagnostic_id: diagnosticId,
      sent: true,
    });
  });

  it("renders concise issues and hides diagnostics by default", () => {
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state()}
        onDismiss={vi.fn()}
      />,
    );

    expect(screen.getByRole("dialog", { name: "Local Sync Needs Attention" })).toBeInTheDocument();
    expect(screen.getByText("Likely cause:")).toBeInTheDocument();
    expect(
      screen.getByText("Local copy no longer matches the server record."),
    ).toBeInTheDocument();
    expect(screen.getByText("Draft sync did not complete")).toBeInTheDocument();
    expect(
      screen.getByText("This browser has older locally saved draft data than the server."),
    ).toBeInTheDocument();
    expect(screen.queryByText("What the buttons do")).not.toBeInTheDocument();
    expect(screen.queryByText("draft-batch-1: Reason: server_conflict")).not.toBeInTheDocument();
  });

  it("expands diagnostics on request", () => {
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state()}
        onDismiss={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Show details" }));

    expect(screen.getByText(/draft-batch-1: Reason: server_conflict/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Hide details" })).toBeInTheDocument();
  });

  it("runs primary and secondary actions", async () => {
    const refreshWorkflow = vi.fn();
    const retrySync = vi.fn();
    const onDismiss = vi.fn();
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state({ actions: { refreshWorkflow, retrySync } })}
        onDismiss={onDismiss}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => {
      expect(onDismiss).toHaveBeenCalledTimes(1);
    });

    expect(refreshWorkflow).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Retry sync" }));
    await waitFor(() => {
      expect(onDismiss).toHaveBeenCalledTimes(2);
    });
    expect(retrySync).toHaveBeenCalledTimes(1);
  });

  it("keeps the modal open and shows an error when a recovery action fails", async () => {
    const refreshWorkflow = vi.fn(async () => {
      throw new Error("server unavailable");
    });
    const onDismiss = vi.fn();
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state({ actions: { refreshWorkflow, retrySync: vi.fn() } })}
        onDismiss={onDismiss}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Try again did not complete. Try again when Study App is reachable.",
    );
    expect(screen.getByRole("dialog", { name: "Local Sync Needs Attention" })).toBeInTheDocument();
    expect(onDismiss).not.toHaveBeenCalled();
  });

  it("emits recovery diagnostics with the visible modal id only", () => {
    const events: WorkflowSyncDiagnosticPayload[] = [];
    const listener = (event: Event) => {
      events.push((event as CustomEvent<WorkflowSyncDiagnosticPayload>).detail);
    };
    window.addEventListener(WORKFLOW_SYNC_DIAGNOSTIC_EVENT, listener);
    render(
      <LocalSyncAttentionModal
        connectivity={{
          apiReachable: false,
          browserOnline: true,
          lastLatencyMs: null,
          lastProbeAt: 1_795_000_000_000,
          quality: "server_unreachable",
          recentFailureCount: 2,
        }}
        diagnosticId={diagnosticId}
        state={state({
          key: JSON.stringify({
            detail: "draft-batch-1: Reason: server_conflict",
            taskId: "task-123",
          }),
        })}
        onDismiss={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));

    window.removeEventListener(WORKFLOW_SYNC_DIAGNOSTIC_EVENT, listener);
    expect(events).toEqual([
      {
        action: "refresh_workflow",
        diagnosticId,
        event: "local_sync_recovery_action",
      },
    ]);
    const serialized = JSON.stringify(events);
    expect(serialized).not.toContain("task-123");
    expect(serialized).not.toContain("draft-batch-1");
    expect(serialized).not.toContain("local-sync-attention:");
  });

  it.each([
    {
      actionName: "Try again",
      expectedAction: "recover",
      primaryAction: "recover_sync" as const,
      stateFlags: { canRefresh: true, canRetry: true },
    },
    {
      actionName: "Try again",
      expectedAction: "refresh",
      primaryAction: "refresh_workflow" as const,
      stateFlags: { canRefresh: true, canRetry: false },
    },
    {
      actionName: "Try again",
      expectedAction: "retry",
      primaryAction: "retry_sync" as const,
      stateFlags: { canRefresh: true, canRetry: true },
    },
    {
      actionName: "Close",
      expectedAction: "dismiss",
      primaryAction: "acknowledge" as const,
      stateFlags: { canRefresh: false, canRetry: false },
    },
  ])(
    "runs the $actionName primary action for the local sync contract",
    async ({ actionName, expectedAction, primaryAction, stateFlags }) => {
      const onDismiss = vi.fn();
      const recoverSync = vi.fn();
      const refreshWorkflow = vi.fn();
      const retrySync = vi.fn();
      render(
        <LocalSyncAttentionModal
          diagnosticId={diagnosticId}
          state={state({
            actions: { recoverSync, refreshWorkflow, retrySync },
            ...stateFlags,
            primaryAction,
          })}
          onDismiss={onDismiss}
        />,
      );

      fireEvent.click(screen.getByRole("button", { name: actionName }));

      expect(recoverSync).toHaveBeenCalledTimes(expectedAction === "recover" ? 1 : 0);
      expect(refreshWorkflow).toHaveBeenCalledTimes(expectedAction === "refresh" ? 1 : 0);
      expect(retrySync).toHaveBeenCalledTimes(expectedAction === "retry" ? 1 : 0);
      await waitFor(() => {
        expect(onDismiss).toHaveBeenCalledTimes(1);
      });
    },
  );

  it("only shows clear-local-copy when safe and requires confirmation", () => {
    const discardSafeLocalCopy = vi.fn();
    const confirmSpy = vi
      .spyOn(window, "confirm")
      .mockReturnValueOnce(false)
      .mockReturnValueOnce(true);
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state({
          actions: { discardSafeLocalCopy, refreshWorkflow: vi.fn(), retrySync: vi.fn() },
          canDiscardSafeLocalCopy: true,
        })}
        onDismiss={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Clear local copy" }));
    expect(discardSafeLocalCopy).not.toHaveBeenCalled();
    expect(supportApiMocks.sendLocalDiscardDiagnostic).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Clear local copy" }));
    expect(discardSafeLocalCopy).toHaveBeenCalledTimes(1);
    expect(supportApiMocks.sendLocalDiscardDiagnostic).toHaveBeenCalledTimes(1);
    expect(confirmSpy).toHaveBeenCalledWith(
      "Clear locally saved data in this browser for this workflow and reload the server copy? This does not delete data already saved on the Study App server. Any edits or timer activity saved only in this browser may be lost. This cannot be undone.",
    );
    confirmSpy.mockRestore();
  });

  it("awaits clear-local-copy discard before dismissing", async () => {
    let resolveDiscard: (() => void) | undefined;
    const discardSafeLocalCopy = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          resolveDiscard = resolve;
        }),
    );
    const onDismiss = vi.fn();
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValueOnce(true);
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state({
          actions: { discardSafeLocalCopy, refreshWorkflow: vi.fn() },
          canDiscardSafeLocalCopy: true,
          canRetry: false,
          primaryAction: "use_server_copy",
        })}
        onDismiss={onDismiss}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Clear local copy" }));

    expect(discardSafeLocalCopy).toHaveBeenCalledTimes(1);
    expect(onDismiss).not.toHaveBeenCalled();
    expect(
      screen.getByRole("button", { name: "Clearing local copy..." }),
    ).toBeDisabled();

    resolveDiscard?.();

    await waitFor(() => expect(onDismiss).toHaveBeenCalledTimes(1));
    confirmSpy.mockRestore();
  });

  it("keeps the modal open and shows a generic failure when discard fails", async () => {
    const discardSafeLocalCopy = vi.fn(async () => {
      throw new Error("raw patient-specific discard detail");
    });
    const onDismiss = vi.fn();
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValueOnce(true);
    const consoleErrorSpy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state({
          actions: { discardSafeLocalCopy, refreshWorkflow: vi.fn() },
          canDiscardSafeLocalCopy: true,
          canRetry: false,
          primaryAction: "use_server_copy",
        })}
        onDismiss={onDismiss}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Clear local copy" }));

    await waitFor(() =>
      expect(screen.getByText(/Local copy could not be cleared/)).toBeInTheDocument(),
    );
    expect(onDismiss).not.toHaveBeenCalled();
    expect(
      screen.getByRole("dialog", { name: "Local Sync Needs Attention" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Clear local copy" })).not.toBeDisabled();
    expect(screen.queryByText(/raw patient-specific discard detail/)).not.toBeInTheDocument();
    expect(consoleErrorSpy).toHaveBeenCalledWith(
      "Local discard failed.",
      expect.any(Error),
    );
    confirmSpy.mockRestore();
    consoleErrorSpy.mockRestore();
  });

  it("does not let synchronous diagnostic failures block local clearing", async () => {
    const discardSafeLocalCopy = vi.fn();
    const onDismiss = vi.fn();
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValueOnce(true);
    const consoleErrorSpy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    supportApiMocks.sendLocalDiscardDiagnostic.mockImplementationOnce(() => {
      throw new Error("diagnostic helper failed");
    });
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state({
          actions: { discardSafeLocalCopy, refreshWorkflow: vi.fn() },
          canDiscardSafeLocalCopy: true,
          canRetry: false,
          primaryAction: "use_server_copy",
        })}
        onDismiss={onDismiss}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Clear local copy" }));

    expect(discardSafeLocalCopy).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(onDismiss).toHaveBeenCalledTimes(1));
    expect(consoleErrorSpy).toHaveBeenCalledWith(
      "Local discard diagnostic failed.",
      expect.any(Error),
    );
    confirmSpy.mockRestore();
    consoleErrorSpy.mockRestore();
  });

  it("orders recovery, report, close, and clear-local-copy actions by risk", () => {
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state({
          actions: {
            discardSafeLocalCopy: vi.fn(),
            refreshWorkflow: vi.fn(),
            retrySync: vi.fn(),
          },
          canDiscardSafeLocalCopy: true,
        })}
        onDismiss={vi.fn()}
      />,
    );

    const actionLabels = Array.from(
      document.querySelectorAll(".modal-actions button"),
    ).map((button) => button.textContent);

    expect(actionLabels).toEqual([
      "Try again",
      "Send report to study team",
      "Retry sync",
      "Close",
      "Clear local copy",
    ]);
    expect(screen.getByRole("button", { name: "Clear local copy" })).toHaveClass(
      "danger-button",
    );
  });

  it("does not show clear-local-copy for retryable sync failures", () => {
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state({
          actions: {
            recoverSync: vi.fn(),
            refreshWorkflow: vi.fn(),
            retrySync: vi.fn(),
          },
          canDiscardSafeLocalCopy: false,
          canRefresh: true,
          canRetry: true,
          issues: [
            {
              details: ["Resolution: Refresh and retry sync."],
              key: "timer-timeout",
              kind: "timer",
              resolutionKind: "retry_after_reauth",
              severity: "attention",
              summary:
                "The sync attempt failed before the server accepted or rejected the local work.",
              title: "Timer sync did not complete",
            },
          ],
          primaryAction: "recover_sync",
        })}
        onDismiss={vi.fn()}
      />,
    );

    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Clear local copy" })).not.toBeInTheDocument();
  });

  it("shows server-unreachable copy without destructive recovery actions", () => {
    render(
      <LocalSyncAttentionModal
        connectivity={{
          apiReachable: false,
          browserOnline: true,
          consecutiveFailures: 2,
          lastLatencyMs: null,
          lastProbeAt: 1_795_000_000_000,
          quality: "server_unreachable",
          recentFailureCount: 2,
        }}
        diagnosticId={diagnosticId}
        state={state({
          canDiscardSafeLocalCopy: false,
          canRefresh: true,
          canRetry: true,
          issues: [
            {
              details: ["Resolution: Retry when the server is available."],
              key: "draft-network",
              kind: "draft",
              resolutionKind: "retry_after_reauth",
              severity: "attention",
              summary:
                "Study App server is unavailable. Your work is saved in this browser.",
              title: "Draft sync did not complete",
            },
          ],
          message:
            "Local work is saved in this browser, but Study App server is unavailable.",
          primaryAction: "recover_sync",
        })}
        onDismiss={vi.fn()}
      />,
    );

    expect(screen.getAllByText(/server is unavailable/).length).toBeGreaterThan(0);
    expect(
      screen.getByText("Study App server is unavailable."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Close" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Clear local copy" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Use server copy" })).not.toBeInTheDocument();
  });

  it("copies sanitized diagnostics only for support issues", async () => {
    const writeText = vi.fn(async (_value: string) => undefined);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });
    render(
      <LocalSyncAttentionModal
        connectivity={{
          apiReachable: false,
          browserOnline: true,
          consecutiveFailures: 2,
          lastLatencyMs: null,
          lastProbeAt: 1_795_000_000_000,
          quality: "server_unreachable",
          recentFailureCount: 2,
        }}
        diagnosticId={diagnosticId}
        state={state({
          issues: [
            {
              details: ["Resolution: support_required", "Reason: unclassified storage state"],
              key: JSON.stringify({
                authoredContent: "Draft plan text should not be copied",
                taskId: "task-123",
              }),
              kind: "scan",
              resolutionKind: "support_required",
              severity: "support",
              summary: "Study App cannot safely resolve this local sync problem automatically.",
              title: "Could not check locally saved work",
            },
          ],
          primaryAction: "acknowledge",
        })}
        onDismiss={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Copy diagnostics" }));

    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1));
    expect(screen.getByRole("button", { name: "Diagnostics copied" })).toBeInTheDocument();
    const copiedText = writeText.mock.calls[0]?.[0] ?? "{}";
    const payload = JSON.parse(copiedText) as {
      diagnosticId?: string;
      connectivity?: {
        apiReachable?: boolean | null;
        browserOnline?: boolean;
        consecutiveFailures?: number | null;
        quality?: string;
        recentFailureCount?: number;
      } | null;
      issues?: Array<{ details?: string[]; resolutionKind?: string; title?: string }>;
      online?: boolean | null;
    };
    expect(payload.diagnosticId).toBe(diagnosticId);
    expect(payload.online).toBe(navigator.onLine);
    expect(payload.connectivity).toMatchObject({
      apiReachable: false,
      browserOnline: true,
      consecutiveFailures: 2,
      quality: "server_unreachable",
      recentFailureCount: 2,
    });
    expect(payload.issues?.[0]).toMatchObject({
      resolutionKind: "support_required",
      title: "Could not check locally saved work",
    });
    const serializedPayload = JSON.stringify(payload);
    expect(serializedPayload).not.toContain("Draft plan text should not be copied");
    expect(serializedPayload).not.toContain("task-123");
    expect(serializedPayload).not.toContain("Reason: unclassified storage state");
  });

  it("does not show copy diagnostics for retryable connection issues", () => {
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state({
          issues: [
            {
              details: ["Resolution: Retry when the server is reachable."],
              key: "draft-network",
              kind: "draft",
              resolutionKind: "retry_after_reauth",
              severity: "attention",
              summary:
                "Study App server is unavailable. Your work is saved in this browser.",
              title: "Draft sync did not complete",
            },
          ],
          primaryAction: "recover_sync",
        })}
        onDismiss={vi.fn()}
      />,
    );

    expect(screen.queryByRole("button", { name: "Copy diagnostics" })).not.toBeInTheDocument();
  });

  it.each([
    {
      connectivity: {
        apiReachable: false,
        browserOnline: false,
        lastLatencyMs: null,
        lastProbeAt: 1_795_000_000_000,
        quality: "offline",
        recentFailureCount: 0,
      },
      expected: "Browser is offline.",
      name: "offline connectivity",
    },
    {
      connectivity: {
        apiReachable: true,
        browserOnline: true,
        lastLatencyMs: 2_300,
        lastProbeAt: 1_795_000_000_000,
        quality: "degraded",
        recentFailureCount: 1,
      },
      expected: "Sync is taking longer than usual.",
      name: "degraded connectivity",
    },
  ])("shows likely cause for $name", ({ connectivity, expected }) => {
    render(
      <LocalSyncAttentionModal
        connectivity={connectivity}
        diagnosticId={diagnosticId}
        state={state({
          issues: [
            {
              details: ["Resolution: Retry when the server is available."],
              key: "draft-network",
              kind: "draft",
              resolutionKind: "retry_after_reauth",
              severity: "attention",
              summary: "The local draft could not be synced.",
              title: "Draft sync did not complete",
            },
          ],
        })}
        onDismiss={vi.fn()}
      />,
    );

    expect(screen.getByText(expected)).toBeInTheDocument();
  });

  it("shows support likely cause when connectivity is healthy", () => {
    render(
      <LocalSyncAttentionModal
        connectivity={{
          apiReachable: true,
          browserOnline: true,
          lastLatencyMs: 80,
          lastProbeAt: 1_795_000_000_000,
          quality: "online",
          recentFailureCount: 0,
        }}
        diagnosticId={diagnosticId}
        state={state({
          issues: [
            {
              details: ["Resolution: support_required"],
              key: "support",
              kind: "scan",
              resolutionKind: "support_required",
              severity: "support",
              summary: "Study App cannot safely resolve this local sync problem automatically.",
              title: "Could not check locally saved work",
            },
          ],
        })}
        onDismiss={vi.fn()}
      />,
    );

    expect(screen.getByText("Local sync state needs support review.")).toBeInTheDocument();
  });

  it("restores focus to the active field after a recovery action dismisses the modal", async () => {
    function Harness(props: { open: boolean; onDismiss: () => void }) {
      return (
        <>
          <textarea aria-label="Active plan field" defaultValue="Draft plan" />
          {props.open ? (
            <LocalSyncAttentionModal
              diagnosticId={diagnosticId}
              state={state({ actions: { refreshWorkflow: vi.fn(), retrySync: vi.fn() } })}
              onDismiss={props.onDismiss}
            />
          ) : null}
        </>
      );
    }

    const onDismiss = vi.fn();
    const { rerender } = render(<Harness open={false} onDismiss={onDismiss} />);
    const textarea = screen.getByLabelText("Active plan field");
    textarea.focus();
    rerender(<Harness open onDismiss={onDismiss} />);

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => {
      expect(onDismiss).toHaveBeenCalledTimes(1);
    });
    rerender(<Harness open={false} onDismiss={onDismiss} />);

    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: "Local Sync Needs Attention" })).not.toBeInTheDocument();
      expect(document.activeElement).toBe(textarea);
    });
  });

  it("keeps clear local copy as a confirmed danger action", () => {
    const discardSafeLocalCopy = vi.fn();
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValueOnce(true);
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state({
          actions: { discardSafeLocalCopy, refreshWorkflow: vi.fn() },
          canDiscardSafeLocalCopy: true,
          canRetry: false,
          primaryAction: "use_server_copy",
        })}
        onDismiss={vi.fn()}
      />,
    );

    const clearLocalCopyButtons = screen.getAllByRole("button", { name: "Clear local copy" });
    expect(clearLocalCopyButtons).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();

    fireEvent.click(clearLocalCopyButtons[0]);

    expect(discardSafeLocalCopy).toHaveBeenCalledTimes(1);
    confirmSpy.mockRestore();
  });

  it("sends aggregate discard diagnostics and does not block local clearing on diagnostic failure", async () => {
    const discardSafeLocalCopy = vi.fn();
    const onDismiss = vi.fn();
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValueOnce(true);
    const consoleErrorSpy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    supportApiMocks.sendLocalDiscardDiagnostic.mockRejectedValueOnce(
      new Error("server unavailable with raw detail"),
    );
    render(
      <LocalSyncAttentionModal
        connectivity={{
          apiReachable: true,
          browserOnline: true,
          lastLatencyMs: 40,
          lastProbeAt: 1_795_000_000_000,
          quality: "online",
          recentFailureCount: 0,
        }}
        diagnosticId={diagnosticId}
        reportContext={{
          browser: {
            online: true,
            userAgent: "test-browser",
            screenshot: "screenshot-binary-data",
          },
          caseId: "00001D00",
          pendingWork: {
            blockedBatchCount: 2,
            failedBatchCount: 0,
            pendingBatchCount: 2,
            pendingDraftBatchCount: 1,
            pendingTimerBatchCount: 1,
            scanFailed: false,
            status: "blocked",
          },
          taskId: "00001D01",
          taskWorkArtifactId: "artifact-1",
          timerQueue: {
            activityIds: ["activity-1"],
            malformedOwnedTimerEventCount: 1,
            malformedTimerEventCount: 1,
            malformedUnknownOwnerTimerEventCount: 0,
            pendingTimerBatchCount: 4,
            pendingTimerEventCount: 3,
          },
        }}
        state={state({
          actions: { discardSafeLocalCopy, refreshWorkflow: vi.fn() },
          canDiscardSafeLocalCopy: true,
          canRetry: false,
          issues: [
            {
              details: ["Last error: raw server error", "activity-1"],
              key: JSON.stringify({ patientName: "Example Patient", taskId: "task-123" }),
              kind: "timer",
              resolutionKind: "local_discard_confirmation",
              severity: "attention",
              summary: "The server rejected this timer activity as obsolete or invalid.",
              title: "Timer sync did not complete",
            },
          ],
          primaryAction: "use_server_copy",
        })}
        onDismiss={onDismiss}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Clear local copy" }));

    expect(discardSafeLocalCopy).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(onDismiss).toHaveBeenCalledTimes(1));
    expect(supportApiMocks.sendLocalDiscardDiagnostic).toHaveBeenCalledTimes(1);
    const payload = supportApiMocks.sendLocalDiscardDiagnostic.mock.calls[0]?.[0];
    expect(payload).toMatchObject({
      diagnostic_id: diagnosticId,
      discarded_work: {
        kind: "timer",
        issueCount: 1,
        timerIssueCount: 1,
        issues: [
          {
            kind: "timer",
            resolutionKind: "local_discard_confirmation",
            severity: "attention",
          },
        ],
      },
      pending_work: {
        blockedBatchCount: 2,
        pendingBatchCount: 2,
      },
      timer_queue: {
        malformedOwnedTimerEventCount: 1,
        malformedTimerEventCount: 1,
        malformedUnknownOwnerTimerEventCount: 0,
        pendingTimerBatchCount: 4,
        pendingTimerEventCount: 3,
      },
    });
    const serializedPayload = JSON.stringify(payload);
    expect(serializedPayload).not.toContain("Example Patient");
    expect(serializedPayload).not.toContain("raw server error");
    expect(serializedPayload).not.toContain("task-123");
    expect(serializedPayload).not.toContain("activity-1");
    expect(serializedPayload).not.toContain("screenshot-binary-data");

    await waitFor(() =>
      expect(consoleErrorSpy).toHaveBeenCalledWith(
        "Local discard diagnostic failed.",
        expect.any(Error),
      ),
    );
    confirmSpy.mockRestore();
    consoleErrorSpy.mockRestore();
  });

  it("dismisses without taking sync actions", () => {
    const onDismiss = vi.fn();
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state()}
        onDismiss={onDismiss}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Close" }));

    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it("uses Close as the primary action for acknowledgement-only states", () => {
    const onDismiss = vi.fn();
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state({
          actions: {},
          canRefresh: false,
          canRetry: false,
          primaryAction: "acknowledge",
        })}
        onDismiss={onDismiss}
      />,
    );

    expect(screen.queryByText("Retry sync:")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Close" }));

    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it("uses one default recovery action without duplicate retry or refresh buttons", () => {
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state({
          actions: {
            recoverSync: vi.fn(),
            refreshWorkflow: vi.fn(),
            retrySync: vi.fn(),
          },
          primaryAction: "recover_sync",
        })}
        onDismiss={vi.fn()}
      />,
    );

    expect(screen.getAllByRole("button", { name: "Try again" })).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Retry sync" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Refresh workflow" })).not.toBeInTheDocument();
  });

  it("keeps offline recovery close-only while explaining local work is saved", () => {
    render(
      <LocalSyncAttentionModal
        diagnosticId={diagnosticId}
        state={state({
          actions: {},
          canDiscardSafeLocalCopy: false,
          canRefresh: false,
          canRetry: false,
          message:
            "Local work is saved in this browser. Reconnect to the internet and retry sync before submitting.",
          primaryAction: "acknowledge",
        })}
        onDismiss={vi.fn()}
      />,
    );

    expect(screen.getByText(/Local work is saved in this browser/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Close" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry sync" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Clear local copy" })).not.toBeInTheDocument();
  });
});
