import { describe, expect, it } from "vitest";

import { ApiError, ReliabilityCause, ReliabilityClass } from "../../../../../api/client";
import {
  workflowReliabilityFromApiError,
  workflowReliabilityFromConnectivity,
  workflowReliabilityFromSyncBatch,
  workflowReliabilityFromSyncFailureCause,
} from "../workflowReliabilityPolicy";

describe("workflowReliabilityPolicy", () => {
  it("maps connectivity states to rater-facing reliability states", () => {
    expect(workflowReliabilityFromConnectivity({ browserOnline: false })).toBe("browser_offline");
    expect(workflowReliabilityFromConnectivity({ quality: "offline" })).toBe("browser_offline");
    expect(workflowReliabilityFromConnectivity({ quality: "server_unreachable" })).toBe(
      "server_unavailable",
    );
    expect(workflowReliabilityFromConnectivity({ quality: "degraded" })).toBe("server_degraded");
    expect(workflowReliabilityFromConnectivity({ quality: "online", apiReachable: false })).toBeNull();
    expect(workflowReliabilityFromConnectivity({ apiReachable: false })).toBe("server_unavailable");
  });

  it("maps API errors without workflow-specific copy decisions", () => {
    expect(
      workflowReliabilityFromApiError(
        new ApiError(0, "Draft save timed out.", null, {
          causeCode: ReliabilityCause.Timeout,
          classCode: ReliabilityClass.Timeout,
          retryable: true,
          timedOut: true,
        }),
      ),
    ).toBe("request_timeout");
    expect(
      workflowReliabilityFromApiError(
        new ApiError(0, "Failed to fetch.", null, {
          causeCode: ReliabilityCause.NetworkFailure,
          classCode: ReliabilityClass.Network,
          retryable: true,
        }),
      ),
    ).toBe("unknown_transport");
    expect(workflowReliabilityFromApiError(new ApiError(429, "Too many requests."))).toBe(
      "server_busy",
    );
    expect(workflowReliabilityFromApiError(new ApiError(503, "Service unavailable."))).toBe(
      "server_error",
    );
    expect(workflowReliabilityFromApiError(new ApiError(401, "Unauthorized."))).toBe(
      "auth_required",
    );
    expect(workflowReliabilityFromApiError(new ApiError(409, "Conflict."))).toBe(
      "domain_conflict",
    );
    expect(workflowReliabilityFromApiError(new ApiError(400, "Bad request."))).toBe(
      "not_reliability_related",
    );
  });

  it("maps durable sync causes without changing persisted cause values", () => {
    expect(workflowReliabilityFromSyncFailureCause("server_unreachable")).toBe(
      "server_unavailable",
    );
    expect(workflowReliabilityFromSyncFailureCause("dependency_unavailable")).toBe(
      "server_unavailable",
    );
    expect(workflowReliabilityFromSyncFailureCause("unstable")).toBe("request_timeout");
    expect(workflowReliabilityFromSyncFailureCause("auth_session")).toBe("auth_required");
    expect(workflowReliabilityFromSyncFailureCause("server_conflict")).toBe("domain_conflict");
    expect(workflowReliabilityFromSyncFailureCause("obsolete_local_copy")).toBe(
      "local_state_mismatch",
    );
  });

  it("maps durable sync batches from failure causes, HTTP reasons, and diagnostics", () => {
    expect(
      workflowReliabilityFromSyncBatch({
        failureCause: "dependency_unavailable",
        status: "failed",
      }),
    ).toBe("server_unavailable");
    expect(
      workflowReliabilityFromSyncBatch({
        blockReason: "http_503",
        status: "failed",
      }),
    ).toBe("server_error");
    expect(
      workflowReliabilityFromSyncBatch({
        blockReason: "sync_timeout",
        lastError: "This local sync did not complete within 15 seconds.",
        status: "blocked",
      }),
    ).toBe("request_timeout");
    expect(
      workflowReliabilityFromSyncBatch({
        lastError: "TypeError: Failed to fetch",
        status: "failed",
      }),
    ).toBe("server_unavailable");
    expect(
      workflowReliabilityFromSyncBatch({
        failureCause: "server_unreachable",
        status: "pending",
      }),
    ).toBeNull();
  });
});
