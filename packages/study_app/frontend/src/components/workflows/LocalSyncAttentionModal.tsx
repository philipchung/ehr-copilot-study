import { useEffect, useRef, useState } from "react";

import { Modal } from "../common/Modal";
import { sendLocalDiscardDiagnostic, sendSyncIssueReport } from "../../api/support";
import type {
  LocalSyncAttentionPrimaryAction,
  LocalSyncAttentionState,
} from "../../pages/workflows/components/shared/workflowActionAvailability";
import {
  emitWorkflowSyncDiagnosticEvent,
  type WorkflowSyncRecoveryAction,
} from "../../pages/workflows/components/shared/workflowSyncDiagnostics";

const CLEAR_LOCAL_COPY_CONFIRM_MESSAGE =
  "Clear locally saved data in this browser for this workflow and reload the server copy? This does not delete data already saved on the Study App server. Any edits or timer activity saved only in this browser may be lost. This cannot be undone.";

function primaryActionLabel(action: LocalSyncAttentionPrimaryAction) {
  if (action === "acknowledge") {
    return "Close";
  }
  return "Try again";
}

function issueKindLabel(kind: LocalSyncAttentionState["issues"][number]["kind"]) {
  if (kind === "draft") {
    return "Draft";
  }
  if (kind === "timer") {
    return "Timer";
  }
  return "Local storage";
}

function shouldShowCopyDiagnostics(state: LocalSyncAttentionState) {
  return state.issues.some(
    (issue) =>
      issue.severity === "support" ||
      issue.resolutionKind === "support_required",
  );
}

export type LocalSyncConnectivityDiagnostics = {
  apiReachable: boolean | null;
  browserOnline: boolean;
  consecutiveFailures?: number;
  lastLatencyMs: number | null;
  lastProbeAt: number | null;
  quality: string;
  recentFailureCount: number;
};

export type LocalSyncSupportReportContext = {
  browser?: Record<string, unknown>;
  caseId?: string | null;
  editLease?: Record<string, unknown>;
  pendingWork?: Record<string, unknown>;
  syncStatus?: string | null;
  taskId?: string | null;
  taskWorkArtifactId?: string | null;
  terminalCommandJournal?: Record<string, unknown>;
  timerQueue?: Record<string, unknown>;
};

type LocalSyncLikelyCause =
  | "browser_offline"
  | "server_unreachable"
  | "degraded_connection"
  | "local_server_mismatch"
  | "support_required"
  | "local_sync_pending";

function localSyncLikelyCauseLabel(cause: LocalSyncLikelyCause) {
  if (cause === "browser_offline") {
    return "Browser is offline.";
  }
  if (cause === "server_unreachable") {
    return "Study App server is unavailable.";
  }
  if (cause === "degraded_connection") {
    return "Sync is taking longer than usual.";
  }
  if (cause === "support_required") {
    return "Local sync state needs support review.";
  }
  if (cause === "local_server_mismatch") {
    return "Local copy no longer matches the server record.";
  }
  return "Local work needs to sync before submission.";
}

function deriveLocalSyncLikelyCause(options: {
  connectivity?: LocalSyncConnectivityDiagnostics | null;
  state: LocalSyncAttentionState;
}): LocalSyncLikelyCause {
  if (options.connectivity?.quality === "offline" || options.connectivity?.browserOnline === false) {
    return "browser_offline";
  }
  if (options.connectivity?.quality === "server_unreachable") {
    return "server_unreachable";
  }
  if (options.connectivity?.quality === "degraded") {
    return "degraded_connection";
  }
  if (
    options.state.issues.some(
      (issue) => issue.severity === "support" || issue.resolutionKind === "support_required",
    )
  ) {
    return "support_required";
  }
  if (
    options.state.issues.some((issue) => issue.resolutionKind === "refresh_server_wins")
  ) {
    return "local_server_mismatch";
  }
  return "local_sync_pending";
}

function buildSupportDiagnosticsPayload(options: {
  connectivity?: LocalSyncConnectivityDiagnostics | null;
  diagnosticId: string;
  state: LocalSyncAttentionState;
}) {
  return {
    connectivity: options.connectivity
      ? {
          apiReachable: options.connectivity.apiReachable,
          browserOnline: options.connectivity.browserOnline,
          consecutiveFailures: options.connectivity.consecutiveFailures ?? null,
          lastLatencyMs: options.connectivity.lastLatencyMs,
          lastProbeAt: options.connectivity.lastProbeAt,
          quality: options.connectivity.quality,
          recentFailureCount: options.connectivity.recentFailureCount,
        }
      : null,
    diagnosticId: options.diagnosticId,
    online: typeof navigator === "undefined" ? null : navigator.onLine,
    title: options.state.title,
    message: options.state.message,
    issues: options.state.issues.map((issue) => ({
      kind: issue.kind,
      resolutionKind: issue.resolutionKind ?? null,
      severity: issue.severity,
      title: issue.title,
    })),
  };
}

function localDiscardBooleanOrNull(value: unknown) {
  return typeof value === "boolean" ? value : null;
}

function localDiscardNumberOrNull(value: unknown) {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function buildLocalDiscardPendingWork(value: Record<string, unknown>) {
  return {
    status: typeof value.status === "string" ? value.status : null,
    issueCount: localDiscardNumberOrNull(value.issueCount),
    pendingBatchCount: localDiscardNumberOrNull(value.pendingBatchCount),
    pendingDraftBatchCount: localDiscardNumberOrNull(value.pendingDraftBatchCount),
    pendingTimerBatchCount: localDiscardNumberOrNull(value.pendingTimerBatchCount),
    failedBatchCount: localDiscardNumberOrNull(value.failedBatchCount),
    blockedBatchCount: localDiscardNumberOrNull(value.blockedBatchCount),
    scanFailed: localDiscardBooleanOrNull(value.scanFailed),
  };
}

function buildLocalDiscardTimerQueue(value: Record<string, unknown>) {
  return {
    batchCount: localDiscardNumberOrNull(value.batchCount),
    eventCount: localDiscardNumberOrNull(value.eventCount),
    malformedOwnedTimerEventCount: localDiscardNumberOrNull(value.malformedOwnedTimerEventCount),
    malformedTimerEventCount: localDiscardNumberOrNull(value.malformedTimerEventCount),
    malformedUnknownOwnerTimerEventCount: localDiscardNumberOrNull(
      value.malformedUnknownOwnerTimerEventCount,
    ),
    pendingRawTimerEventCount: localDiscardNumberOrNull(value.pendingRawTimerEventCount),
    pendingTimerBatchCount: localDiscardNumberOrNull(value.pendingTimerBatchCount),
    pendingTimerEventCount: localDiscardNumberOrNull(value.pendingTimerEventCount),
    scanFailed: localDiscardBooleanOrNull(value.scanFailed),
    syncMetadataUpdated: localDiscardBooleanOrNull(value.syncMetadataUpdated),
  };
}

function buildLocalDiscardBrowser(value: Record<string, unknown> | undefined) {
  const fallbackUserAgent =
    typeof navigator === "undefined" ? null : navigator.userAgent;
  return {
    online: localDiscardBooleanOrNull(
      value?.online ?? (typeof navigator === "undefined" ? null : navigator.onLine),
    ),
    userAgentPresent:
      typeof value?.userAgentPresent === "boolean"
        ? value.userAgentPresent
        : typeof (value?.userAgent ?? fallbackUserAgent) === "string" &&
          String(value?.userAgent ?? fallbackUserAgent).length > 0,
  };
}

function buildLocalDiscardDiagnosticPayload(options: {
  connectivity?: LocalSyncConnectivityDiagnostics | null;
  diagnosticId: string;
  reportContext?: LocalSyncSupportReportContext | null;
  state: LocalSyncAttentionState;
}) {
  const issueCounts = options.state.issues.reduce(
    (counts, issue) => ({
      draft: counts.draft + (issue.kind === "draft" ? 1 : 0),
      scan: counts.scan + (issue.kind === "scan" ? 1 : 0),
      timer: counts.timer + (issue.kind === "timer" ? 1 : 0),
    }),
    { draft: 0, scan: 0, timer: 0 },
  );
  const discardedKind =
    issueCounts.draft > 0 && issueCounts.timer > 0
      ? "mixed"
      : issueCounts.draft > 0
        ? "draft"
        : issueCounts.timer > 0
          ? "timer"
          : "unknown";
  const pendingWork = options.reportContext?.pendingWork ?? {};
  const aggregatePendingWork = buildLocalDiscardPendingWork(pendingWork);
  return {
    diagnostic_id: options.diagnosticId,
    case_id: options.reportContext?.caseId ?? null,
    task_id: options.reportContext?.taskId ?? null,
    task_work_artifact_id: options.reportContext?.taskWorkArtifactId ?? null,
    connectivity: buildSupportDiagnosticsPayload({
      connectivity: options.connectivity,
      diagnosticId: options.diagnosticId,
      state: options.state,
    }).connectivity ?? {},
    pending_work: aggregatePendingWork,
    timer_queue: buildLocalDiscardTimerQueue(options.reportContext?.timerQueue ?? {}),
    terminal_command_journal: options.reportContext?.terminalCommandJournal ?? {},
    edit_lease: options.reportContext?.editLease ?? {},
    browser: buildLocalDiscardBrowser(options.reportContext?.browser),
    discarded_work: {
      kind: discardedKind,
      issueCount: options.state.issues.length,
      draftIssueCount: issueCounts.draft,
      timerIssueCount: issueCounts.timer,
      scanIssueCount: issueCounts.scan,
      pendingBatchCount: aggregatePendingWork.pendingBatchCount,
      pendingDraftBatchCount: aggregatePendingWork.pendingDraftBatchCount,
      pendingTimerBatchCount: aggregatePendingWork.pendingTimerBatchCount,
      failedBatchCount: aggregatePendingWork.failedBatchCount,
      blockedBatchCount: aggregatePendingWork.blockedBatchCount,
      issues: options.state.issues.map((issue) => ({
        kind: issue.kind,
        resolutionKind: issue.resolutionKind ?? null,
        severity: issue.severity,
      })),
    },
  };
}

export function LocalSyncAttentionModal(props: {
  connectivity?: LocalSyncConnectivityDiagnostics | null;
  diagnosticId: string;
  onDismiss: () => void;
  reportContext?: LocalSyncSupportReportContext | null;
  state: LocalSyncAttentionState;
}) {
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [diagnosticsCopied, setDiagnosticsCopied] = useState(false);
  const [reportStatus, setReportStatus] = useState<"idle" | "sending" | "sent" | "failed">("idle");
  const [discardStatus, setDiscardStatus] = useState<"idle" | "discarding" | "failed">("idle");
  const [recoveryActionError, setRecoveryActionError] = useState<string | null>(null);
  const [pendingRecoveryActionLabel, setPendingRecoveryActionLabel] =
    useState<string | null>(null);
  const autoRefreshInFlightRef = useRef(false);
  const primaryAction =
    props.state.primaryAction === "use_server_copy"
      ? props.state.canRefresh
        ? "refresh_workflow"
        : "acknowledge"
      : props.state.primaryAction;
  const primaryLabel = primaryActionLabel(primaryAction);
  const likelyCause = deriveLocalSyncLikelyCause({
    connectivity: props.connectivity,
    state: props.state,
  });
  const clipboardWriteText =
    typeof navigator === "undefined" ? undefined : navigator.clipboard?.writeText;
  const canCopyDiagnostics =
    shouldShowCopyDiagnostics(props.state) && typeof clipboardWriteText === "function";
  const emitRecoveryAction = (action: WorkflowSyncRecoveryAction) => {
    emitWorkflowSyncDiagnosticEvent({
      action,
      diagnosticId: props.diagnosticId,
      event: "local_sync_recovery_action",
    });
  };
  const dismissWithAcknowledge = () => {
    emitRecoveryAction("acknowledge");
    props.onDismiss();
  };
  const confirmUseServerCopy = async () => {
    if (
      !window.confirm(CLEAR_LOCAL_COPY_CONFIRM_MESSAGE)
    ) {
      return;
    }
    setDiscardStatus("discarding");
    emitRecoveryAction("use_server_copy");
    try {
      void sendLocalDiscardDiagnostic(
        buildLocalDiscardDiagnosticPayload({
          connectivity: props.connectivity,
          diagnosticId: props.diagnosticId,
          reportContext: props.reportContext,
          state: props.state,
        }),
      ).catch((error) => {
        console.error("Local discard diagnostic failed.", error);
      });
    } catch (error) {
      console.error("Local discard diagnostic failed.", error);
    }
    try {
      await props.state.actions.discardSafeLocalCopy?.();
      props.onDismiss();
    } catch (error) {
      console.error("Local discard failed.", error);
      setDiscardStatus("failed");
    }
  };
  const runRecoveryAction = async (
    diagnosticAction: WorkflowSyncRecoveryAction,
    action: (() => void | Promise<void>) | undefined,
    label?: string,
  ) => {
    emitRecoveryAction(diagnosticAction);
    if (!action) {
      props.onDismiss();
      return;
    }
    setRecoveryActionError(null);
    const actionLabel = label ?? (
      diagnosticAction === "retry_sync"
        ? "Retry sync"
        : diagnosticAction === "refresh_workflow"
          ? "Refresh workflow"
          : primaryLabel
    );
    setPendingRecoveryActionLabel(actionLabel);
    try {
      await action();
      props.onDismiss();
    } catch (error) {
      console.error("Local sync recovery action failed.", error);
      setRecoveryActionError(
        `${actionLabel} did not complete. Try again when Study App is reachable.`,
      );
    } finally {
      setPendingRecoveryActionLabel(null);
    }
  };
  const runPrimaryAction = async () => {
    if (primaryAction === "recover_sync") {
      await runRecoveryAction("recover_sync", props.state.actions.recoverSync, primaryLabel);
      return;
    }
    if (primaryAction === "refresh_workflow") {
      await runRecoveryAction(
        "refresh_workflow",
        props.state.actions.refreshWorkflow,
        primaryLabel,
      );
      return;
    }
    if (primaryAction === "retry_sync") {
      await runRecoveryAction("retry_sync", props.state.actions.retrySync, primaryLabel);
      return;
    }
    dismissWithAcknowledge();
  };
  const copyDiagnostics = async () => {
    const payload = buildSupportDiagnosticsPayload({
      connectivity: props.connectivity,
      diagnosticId: props.diagnosticId,
      state: props.state,
    });
    if (!clipboardWriteText) {
      return;
    }
    await clipboardWriteText.call(navigator.clipboard, JSON.stringify(payload, null, 2));
    setDiagnosticsCopied(true);
  };
  const sendReport = async () => {
    setReportStatus("sending");
    emitRecoveryAction("send_report");
    try {
      await sendSyncIssueReport({
        diagnostic_id: props.diagnosticId,
        case_id: props.reportContext?.caseId ?? null,
        task_id: props.reportContext?.taskId ?? null,
        task_work_artifact_id: props.reportContext?.taskWorkArtifactId ?? null,
        sync_status: props.reportContext?.syncStatus ?? null,
        connectivity: buildSupportDiagnosticsPayload({
          connectivity: props.connectivity,
          diagnosticId: props.diagnosticId,
          state: props.state,
        }).connectivity ?? {},
        pending_work: props.reportContext?.pendingWork ?? {
          issueCount: props.state.issues.length,
          issues: props.state.issues.map((issue) => ({
            kind: issue.kind,
            resolutionKind: issue.resolutionKind ?? null,
            severity: issue.severity,
            title: issue.title,
          })),
        },
        timer_queue: props.reportContext?.timerQueue ?? {},
        terminal_command_journal:
          props.reportContext?.terminalCommandJournal ?? {},
        edit_lease: props.reportContext?.editLease ?? {},
        browser: props.reportContext?.browser ?? {
          online: typeof navigator === "undefined" ? null : navigator.onLine,
          userAgent: typeof navigator === "undefined" ? null : navigator.userAgent,
        },
      });
      setReportStatus("sent");
    } catch (error) {
      console.error("Sync issue report failed.", error);
      setReportStatus("failed");
    }
  };
  const primaryDisabled =
    primaryAction === "recover_sync"
      ? !props.state.actions.recoverSync
      : primaryAction === "refresh_workflow"
      ? !props.state.actions.refreshWorkflow
      : primaryAction === "retry_sync"
        ? !props.state.actions.retrySync
        : false;
  const showRetrySecondary =
    props.state.canRetry &&
    primaryAction !== "retry_sync" &&
    primaryAction !== "recover_sync";
  const showRefreshSecondary =
    props.state.canRefresh &&
    primaryAction !== "refresh_workflow" &&
    primaryAction !== "recover_sync";
  const showDismissSecondary = primaryAction !== "acknowledge";

  useEffect(() => {
    if (!props.state.canRefresh || !props.state.actions.refreshWorkflow) {
      return;
    }
    const refreshWorkflow = props.state.actions.refreshWorkflow;
    const intervalId = window.setInterval(() => {
      if (autoRefreshInFlightRef.current) {
        return;
      }
      autoRefreshInFlightRef.current = true;
      void Promise.resolve(refreshWorkflow()).finally(() => {
        autoRefreshInFlightRef.current = false;
      });
    }, 5_000);
    return () => window.clearInterval(intervalId);
  }, [props.state.actions.refreshWorkflow, props.state.canRefresh]);

  return (
    <Modal
      title={props.state.title}
      onClose={dismissWithAcknowledge}
      panelClassName="modal-panel-medium"
      blocking
    >
      <div className="field-stack local-sync-attention-modal">
        <p>{props.state.message}</p>
        <div className="local-sync-attention-likely-cause">
          <strong>Likely cause:</strong> {localSyncLikelyCauseLabel(likelyCause)}
        </div>
        <div className="local-sync-attention-issues" aria-label="Local sync issues">
          {props.state.issues.map((issue) => (
            <article
              key={issue.key}
              className={`local-sync-attention-issue ${
                issue.severity === "support" ? "is-support" : ""
              }`.trim()}
            >
              <div className="local-sync-attention-issue-kind">
                {issueKindLabel(issue.kind)}
              </div>
              <div className="field-stack">
                <strong>{issue.title}</strong>
                <p>{issue.summary}</p>
              </div>
            </article>
          ))}
        </div>
        <button
          type="button"
          className="ghost-button local-sync-attention-details-toggle"
          aria-expanded={detailsOpen}
          onClick={() => setDetailsOpen((current) => !current)}
        >
          {detailsOpen ? "Hide details" : "Show details"}
        </button>
        {detailsOpen ? (
          <ul className="workflow-action-blocker-details local-sync-attention-details">
            {props.state.issues.flatMap((issue) =>
              issue.details.length
                ? issue.details.map((detail) => (
                    <li key={`${issue.key}:${detail}`}>
                      <strong>{issueKindLabel(issue.kind)}:</strong> {detail}
                    </li>
                  ))
                : [
                    <li key={`${issue.key}:none`}>
                      <strong>{issueKindLabel(issue.kind)}:</strong> No additional
                      diagnostics reported.
                    </li>,
                  ],
            )}
          </ul>
        ) : null}
        {canCopyDiagnostics ? (
          <button
            type="button"
            className="ghost-button local-sync-attention-copy-diagnostics"
            onClick={() => void copyDiagnostics()}
          >
            {diagnosticsCopied ? "Diagnostics copied" : "Copy diagnostics"}
          </button>
        ) : null}
        {reportStatus === "sent" ? (
          <p className="form-help-text">
            Report sent. Study team will be in touch regarding next steps.
          </p>
        ) : reportStatus === "failed" ? (
          <p className="form-error-text">
            Report could not be sent. Try again when Study App is reachable.
          </p>
        ) : null}
        {discardStatus === "failed" ? (
          <p className="form-error-text">
            Local copy could not be cleared. Try again or refresh the workflow before
            continuing.
          </p>
        ) : null}
        {recoveryActionError ? (
          <p className="form-error-text" role="alert">
            {recoveryActionError}
          </p>
        ) : null}
        <div className="modal-actions">
          <button
            type="button"
            className="primary-button"
            disabled={primaryDisabled || Boolean(pendingRecoveryActionLabel)}
            onClick={() => void runPrimaryAction()}
          >
            {pendingRecoveryActionLabel === primaryLabel
              ? `${primaryLabel}...`
              : primaryLabel}
          </button>
          <button
            type="button"
            className="ghost-button"
            disabled={reportStatus === "sending" || reportStatus === "sent"}
            onClick={() => void sendReport()}
          >
            {reportStatus === "sending" ? "Sending report..." : "Send report to study team"}
          </button>
          {showRetrySecondary ? (
            <button
              type="button"
              className="ghost-button"
              disabled={Boolean(pendingRecoveryActionLabel)}
              onClick={() => void runRecoveryAction("retry_sync", props.state.actions.retrySync)}
            >
              {pendingRecoveryActionLabel === "Retry sync" ? "Retry sync..." : "Retry sync"}
            </button>
          ) : null}
          {showRefreshSecondary ? (
            <button
              type="button"
              className="ghost-button"
              disabled={Boolean(pendingRecoveryActionLabel)}
              onClick={() =>
                void runRecoveryAction("refresh_workflow", props.state.actions.refreshWorkflow)
              }
            >
              {pendingRecoveryActionLabel === "Refresh workflow"
                ? "Refresh workflow..."
                : "Refresh workflow"}
            </button>
          ) : null}
          {showDismissSecondary ? (
            <button type="button" className="ghost-button" onClick={dismissWithAcknowledge}>
              Close
            </button>
          ) : null}
          {props.state.canDiscardSafeLocalCopy ? (
            <button
              type="button"
              className="danger-button"
              disabled={discardStatus === "discarding"}
              onClick={() => void confirmUseServerCopy()}
            >
              {discardStatus === "discarding" ? "Clearing local copy..." : "Clear local copy"}
            </button>
          ) : null}
        </div>
      </div>
    </Modal>
  );
}
