import { apiFetch } from "./client";
import type {
  LocalDiscardDiagnosticRequest,
  LocalDiscardDiagnosticResponse,
  SyncIssueReportRequest,
  SyncIssueReportResponse,
} from "./types";

export type SyncIssueReportPayload = SyncIssueReportRequest;
export type LocalDiscardDiagnosticPayload = LocalDiscardDiagnosticRequest;

export async function sendSyncIssueReport(payload: SyncIssueReportPayload) {
  return apiFetch<SyncIssueReportResponse>("/api/support/sync-issue", {
    method: "POST",
    body: JSON.stringify(payload),
    operationLabel: "Send sync issue report",
    timeoutMs: 15_000,
  });
}

export async function sendLocalDiscardDiagnostic(payload: LocalDiscardDiagnosticPayload) {
  return apiFetch<LocalDiscardDiagnosticResponse>("/api/support/local-discard-diagnostic", {
    method: "POST",
    body: JSON.stringify(payload),
    operationLabel: "Record local discard diagnostic",
    timeoutMs: 5_000,
  });
}
