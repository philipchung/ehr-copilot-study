import { ApiError } from "../../../../api/client";
import type { WorkflowActionBlocker } from "./workflowActionAvailability";
import { workflowReliabilityCopy } from "./workflowReliabilityCopy";
import {
  workflowReliabilityFromApiError,
  workflowReliabilityFromConnectivity,
  type WorkflowConnectivitySnapshot,
  type WorkflowReliabilityUserState,
} from "./workflowReliabilityPolicy";

export type { WorkflowConnectivitySnapshot } from "./workflowReliabilityPolicy";

export type WorkflowSubmitFailureClass =
  | "browser_offline"
  | "server_unreachable"
  | "degraded_connection"
  | "server_busy"
  | "server_error"
  | "request_timeout"
  | "unknown_transport"
  | "domain_error";

export type WorkflowSubmitFailureClassification = {
  connectivityQuality: NonNullable<WorkflowConnectivitySnapshot["quality"]> | null;
  kind: WorkflowSubmitFailureClass;
  statusCode: number | null;
};

const TRANSPORT_ERROR_MESSAGE_PATTERN =
  /\b(failed to fetch|network request failed|api server|reachable)\b/i;

function connectivityQuality(
  connectivity: WorkflowConnectivitySnapshot | null | undefined,
): NonNullable<WorkflowConnectivitySnapshot["quality"]> | null {
  if (!connectivity) {
    return null;
  }
  if (connectivity?.browserOnline === false) {
    return "offline";
  }
  const quality = connectivity?.quality ?? connectivity?.status ?? null;
  if (quality) {
    return quality;
  }
  if (connectivity?.apiReachable === false || connectivity?.serverReachable === false) {
    return "server_unreachable";
  }
  return null;
}

function isTransportLikeError(error: unknown) {
  if (error instanceof Error && error.name === "WorkflowTerminalActionTimeoutError") {
    return true;
  }
  if (error instanceof ApiError) {
    return (
      error.retryable ||
      error.timedOut ||
      error.status === 0 ||
      error.status === 408 ||
      error.status === 429 ||
      error.status >= 500
    );
  }
  return error instanceof Error && TRANSPORT_ERROR_MESSAGE_PATTERN.test(error.message);
}

function errorStatusCode(error: unknown) {
  return error instanceof ApiError ? error.status : null;
}

function workflowReliabilityStateFromSubmitFailureKind(
  kind: WorkflowSubmitFailureClass,
): WorkflowReliabilityUserState {
  if (kind === "browser_offline") {
    return "browser_offline";
  }
  if (kind === "server_unreachable") {
    return "server_unavailable";
  }
  if (kind === "degraded_connection") {
    return "server_degraded";
  }
  if (kind === "server_busy") {
    return "server_busy";
  }
  if (kind === "server_error") {
    return "server_error";
  }
  if (kind === "request_timeout") {
    return "request_timeout";
  }
  if (kind === "unknown_transport") {
    return "unknown_transport";
  }
  return "not_reliability_related";
}

function workflowSubmitFailureKindFromReliabilityState(
  state: WorkflowReliabilityUserState,
): WorkflowSubmitFailureClass | null {
  if (state === "request_timeout") {
    return "request_timeout";
  }
  if (state === "server_busy") {
    return "server_busy";
  }
  if (state === "server_error") {
    return "server_error";
  }
  if (state === "unknown_transport") {
    return "unknown_transport";
  }
  if (state === "server_unavailable") {
    return "server_unreachable";
  }
  return null;
}

export function classifyWorkflowSubmitFailure(options: {
  connectivity?: WorkflowConnectivitySnapshot | null;
  error: unknown;
}): WorkflowSubmitFailureClassification {
  const quality = connectivityQuality(options.connectivity);
  const statusCode = errorStatusCode(options.error);
  const isTransportLike = isTransportLikeError(options.error);
  if (!isTransportLike) {
    return {
      connectivityQuality: quality,
      kind: "domain_error",
      statusCode,
    };
  }
  if (quality === "offline") {
    return {
      connectivityQuality: quality,
      kind: "browser_offline",
      statusCode,
    };
  }
  if (quality === "server_unreachable") {
    return {
      connectivityQuality: quality,
      kind: "server_unreachable",
      statusCode,
    };
  }
  if (quality === "degraded") {
    return {
      connectivityQuality: quality,
      kind: "degraded_connection",
      statusCode,
    };
  }
  if (options.error instanceof ApiError) {
    const reliabilityKind = workflowSubmitFailureKindFromReliabilityState(
      workflowReliabilityFromApiError(options.error),
    );
    if (reliabilityKind) {
      return {
        connectivityQuality: quality,
        kind: reliabilityKind,
        statusCode,
      };
    }
  }
  if (
    options.error instanceof Error &&
    options.error.name === "WorkflowTerminalActionTimeoutError"
  ) {
    return {
      connectivityQuality: quality,
      kind: "request_timeout",
      statusCode,
    };
  }
  if (statusCode === 429) {
    return {
      connectivityQuality: quality,
      kind: "server_busy",
      statusCode,
    };
  }
  if (statusCode === 408) {
    return {
      connectivityQuality: quality,
      kind: "request_timeout",
      statusCode,
    };
  }
  if (statusCode !== null && statusCode >= 500) {
    return {
      connectivityQuality: quality,
      kind: "server_error",
      statusCode,
    };
  }
  return {
    connectivityQuality: quality,
    kind: "unknown_transport",
    statusCode,
  };
}

export function workflowSubmitConnectivityBlocker(options: {
  connectivity?: WorkflowConnectivitySnapshot | null;
  error: unknown;
}): WorkflowActionBlocker | null {
  const classification = classifyWorkflowSubmitFailure(options);
  if (classification.kind === "domain_error") {
    return null;
  }

  if (classification.kind === "browser_offline") {
    const copy = workflowReliabilityCopy("browser_offline", {
      localWorkSaved: true,
      operation: "workflow_submit",
    });
    return {
      code: "offline",
      title: copy.title,
      message: copy.message,
    };
  }
  const copy = workflowReliabilityCopy(
    workflowReliabilityStateFromSubmitFailureKind(classification.kind),
    {
      localWorkSaved: true,
      operation: "workflow_submit",
    },
  );
  return {
    code: "workflow_action_failed",
    title: copy.title,
    message: copy.message,
  };
}
