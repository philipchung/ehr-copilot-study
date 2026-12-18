import { ApiError, ReliabilityCause } from "../../../../api/client";

export type WorkflowReliabilityUserState =
  | "browser_offline"
  | "server_unavailable"
  | "server_degraded"
  | "request_timeout"
  | "server_busy"
  | "server_error"
  | "auth_required"
  | "domain_conflict"
  | "local_state_mismatch"
  | "unknown_transport"
  | "not_reliability_related";

export type WorkflowConnectivityStatus =
  | "unknown"
  | "online"
  | "degraded"
  | "server_unreachable"
  | "offline";

export type WorkflowConnectivitySnapshot = {
  apiReachable?: boolean | null;
  browserOnline?: boolean;
  quality?: WorkflowConnectivityStatus;
  serverReachable?: boolean | null;
  status?: WorkflowConnectivityStatus;
};

export type WorkflowSyncFailureCauseLike =
  | "server_unreachable"
  | "unstable"
  | "dependency_unavailable"
  | "auth_session"
  | "lease_changed"
  | "server_conflict"
  | "obsolete_local_copy"
  | "support_required";

export type WorkflowSyncBatchReliabilityInput = {
  blockReason?: string | null;
  failureCause?: WorkflowSyncFailureCauseLike | null;
  lastError?: string | null;
  status?: "pending" | "syncing" | "failed" | "blocked" | "cleanup_pending" | string;
};

function httpStatusFromBlockReason(blockReason: string | null | undefined) {
  const match = /^http_(\d+)$/.exec(blockReason ?? "");
  return match ? Number(match[1]) : null;
}

function workflowReliabilityFromHttpStatus(status: number): WorkflowReliabilityUserState {
  if (status === 0) {
    return "unknown_transport";
  }
  if (status === 401) {
    return "auth_required";
  }
  if (status === 409) {
    return "domain_conflict";
  }
  if (status === 408) {
    return "request_timeout";
  }
  if (status === 429) {
    return "server_busy";
  }
  if (status >= 500) {
    return "server_error";
  }
  if (status >= 400) {
    return "not_reliability_related";
  }
  return "not_reliability_related";
}

export function workflowReliabilityFromApiError(error: ApiError): WorkflowReliabilityUserState {
  if (error.timedOut || error.causeCode === ReliabilityCause.Timeout) {
    return "request_timeout";
  }
  if (error.causeCode === ReliabilityCause.NetworkFailure || error.status === 0) {
    return "unknown_transport";
  }
  if (error.causeCode === ReliabilityCause.RateLimited) {
    return "server_busy";
  }
  if (error.causeCode === ReliabilityCause.ServerError) {
    return "server_error";
  }
  if (error.causeCode === ReliabilityCause.Unauthorized) {
    return "auth_required";
  }
  if (error.causeCode === ReliabilityCause.Conflict) {
    return "domain_conflict";
  }
  return workflowReliabilityFromHttpStatus(error.status);
}

export function workflowReliabilityFromConnectivity(
  connectivity?: WorkflowConnectivitySnapshot | null,
): WorkflowReliabilityUserState | null {
  if (!connectivity) {
    return null;
  }
  if (connectivity.browserOnline === false) {
    return "browser_offline";
  }
  const quality = connectivity.quality ?? connectivity.status ?? null;
  if (quality === "offline") {
    return "browser_offline";
  }
  if (quality === "server_unreachable") {
    return "server_unavailable";
  }
  if (quality === "degraded") {
    return "server_degraded";
  }
  if (quality === "online" || quality === "unknown") {
    return null;
  }
  if (connectivity.apiReachable === false || connectivity.serverReachable === false) {
    return "server_unavailable";
  }
  return null;
}

export function workflowReliabilityFromSyncFailureCause(
  cause?: WorkflowSyncFailureCauseLike | null,
): WorkflowReliabilityUserState | null {
  if (cause === "server_unreachable" || cause === "dependency_unavailable") {
    return "server_unavailable";
  }
  if (cause === "unstable") {
    return "request_timeout";
  }
  if (cause === "auth_session") {
    return "auth_required";
  }
  if (cause === "server_conflict") {
    return "domain_conflict";
  }
  if (cause === "lease_changed" || cause === "obsolete_local_copy") {
    return "local_state_mismatch";
  }
  if (cause === "support_required") {
    return "not_reliability_related";
  }
  return null;
}

export function workflowReliabilityFromSyncBatch(
  batch: WorkflowSyncBatchReliabilityInput,
): WorkflowReliabilityUserState | null {
  if (batch.status !== "failed" && batch.status !== "blocked") {
    return null;
  }
  const causeState = workflowReliabilityFromSyncFailureCause(batch.failureCause);
  if (causeState) {
    return causeState;
  }
  const httpStatus = httpStatusFromBlockReason(batch.blockReason);
  if (httpStatus !== null) {
    return workflowReliabilityFromHttpStatus(httpStatus);
  }
  const diagnostic = [batch.blockReason, batch.lastError].filter(Boolean).join(" ").toLowerCase();
  if (!diagnostic) {
    return null;
  }
  if (
    diagnostic.includes("failed to fetch") ||
    diagnostic.includes("network request failed") ||
    diagnostic.includes("could not connect") ||
    diagnostic.includes("connection refused") ||
    diagnostic.includes("server unreachable")
  ) {
    return "server_unavailable";
  }
  if (
    diagnostic.includes("timeout") ||
    diagnostic.includes("timed out") ||
    diagnostic.includes("did not complete within")
  ) {
    return "request_timeout";
  }
  if (
    diagnostic.includes("service unavailable") ||
    diagnostic.includes("dependency unavailable") ||
    diagnostic.includes("database unavailable")
  ) {
    return "server_unavailable";
  }
  return null;
}
