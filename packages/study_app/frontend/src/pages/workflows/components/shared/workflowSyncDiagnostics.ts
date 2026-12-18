import type {
  LocalSyncAttentionIssueKind,
  LocalSyncAttentionPrimaryAction,
  LocalSyncAttentionState,
} from "./workflowActionAvailability";

export const WORKFLOW_SYNC_DIAGNOSTIC_EVENT = "workflow-sync-diagnostic";

export type WorkflowSyncAttentionReason =
  | "manual_badge_review"
  | "submission_blocked"
  | "plan_submission_blocked"
  | "questionnaire_submission_blocked";
export type WorkflowSyncAttentionSource = "passive_review" | "explicit_blocker";
export type WorkflowSyncRecoveryAction =
  | "recover_sync"
  | "retry_sync"
  | "refresh_workflow"
  | "send_report"
  | "use_server_copy"
  | "acknowledge";

type WorkflowSyncAttentionDiagnosticSummary = {
  diagnosticId: string;
  issueCount: number;
  issueCountsByKind: Record<LocalSyncAttentionIssueKind, number>;
  issueKinds: LocalSyncAttentionIssueKind[];
  primaryAction: LocalSyncAttentionPrimaryAction;
};

export type WorkflowSyncDiagnosticPayload =
  | ({
      event: "local_sync_attention_opened";
      reason: WorkflowSyncAttentionReason;
      source: WorkflowSyncAttentionSource;
    } & WorkflowSyncAttentionDiagnosticSummary)
  | {
      diagnosticId: string;
      event: "local_sync_attention_dismissed";
      reason: WorkflowSyncAttentionReason;
      source: WorkflowSyncAttentionSource;
    }
  | {
      action: WorkflowSyncRecoveryAction;
      diagnosticId: string;
      event: "local_sync_recovery_action";
    }
  | {
      event: "local_sync_recovered";
    }
  | {
      event: "offline_local_edits_notice_visible";
    }
  | {
      activityCount: number;
      batchCount: number;
      blockReasonCounts: Record<string, number>;
      event: "background_obsolete_timer_cleanup";
      outcome:
        | "attempted"
        | "succeeded"
        | "skipped_confirmation_required"
        | "failed";
      resolutionKind: string;
    };

export function createWorkflowSyncDiagnosticId() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `workflow-sync-diagnostic-${Math.random().toString(36).slice(2)}-${Date.now().toString(36)}`;
}

// Sync diagnostics can be observed outside this component tree, so keep IDs
// opaque per modal instance and payloads aggregate-only. Do not derive emitted
// values from issue details, workflow/task IDs, server errors, or state.key.
export function workflowSyncAttentionDiagnosticSummary(
  state: LocalSyncAttentionState,
  diagnosticId: string,
): WorkflowSyncAttentionDiagnosticSummary {
  const issueCountsByKind: Record<LocalSyncAttentionIssueKind, number> = {
    draft: 0,
    scan: 0,
    timer: 0,
  };
  state.issues.forEach((issue) => {
    issueCountsByKind[issue.kind] += 1;
  });
  return {
    diagnosticId,
    issueCount: state.issues.length,
    issueCountsByKind,
    issueKinds: Object.entries(issueCountsByKind)
      .filter(([, count]) => count > 0)
      .map(([kind]) => kind as LocalSyncAttentionIssueKind),
    primaryAction: state.primaryAction,
  };
}

export function emitWorkflowSyncDiagnosticEvent(
  payload: WorkflowSyncDiagnosticPayload,
) {
  if (typeof window === "undefined" || !window.dispatchEvent) {
    return;
  }
  window.dispatchEvent(new CustomEvent(WORKFLOW_SYNC_DIAGNOSTIC_EVENT, {
    detail: payload,
  }));
}
