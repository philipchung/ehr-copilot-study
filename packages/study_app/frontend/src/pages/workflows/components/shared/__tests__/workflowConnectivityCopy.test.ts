import { describe, expect, it } from "vitest";

import { ApiError, ReliabilityCause, ReliabilityClass } from "../../../../../api/client";
import {
  classifyWorkflowSubmitFailure,
  workflowSubmitConnectivityBlocker,
  type WorkflowConnectivitySnapshot,
} from "../workflowConnectivityCopy";

const connectivity = (
  quality: WorkflowConnectivitySnapshot["quality"],
  overrides: Partial<WorkflowConnectivitySnapshot> = {},
): WorkflowConnectivitySnapshot => ({
  apiReachable:
    quality === "unknown"
      ? null
      : quality === "offline" || quality === "server_unreachable"
        ? false
        : true,
  browserOnline: quality !== "offline",
  quality,
  ...overrides,
});

describe("workflow connectivity copy policy", () => {
  const terminalTimeoutError = () =>
    Object.assign(new Error("The workflow action did not finish within 30 seconds."), {
      name: "WorkflowTerminalActionTimeoutError",
    });

  it("maps transport failures to offline submit copy", () => {
    expect(
      workflowSubmitConnectivityBlocker({
        connectivity: connectivity("offline"),
        error: new ApiError(0, "Network request failed."),
      }),
    ).toMatchObject({
      code: "offline",
      title: "Workflow action unavailable offline",
      message: expect.stringContaining("Reconnect before submitting"),
    });
  });

  it("maps transport failures to server-unreachable submit copy", () => {
    expect(
      workflowSubmitConnectivityBlocker({
        connectivity: connectivity("server_unreachable"),
        error: new ApiError(0, "Failed to fetch"),
      }),
    ).toMatchObject({
      code: "workflow_action_failed",
      title: "Study App server unavailable",
      message: expect.stringContaining("server is unavailable or cannot be reached"),
    });
  });

  it("maps transport failures to degraded submit copy", () => {
    expect(
      workflowSubmitConnectivityBlocker({
        connectivity: connectivity("degraded"),
        error: new ApiError(503, "Service unavailable"),
      }),
    ).toMatchObject({
      code: "workflow_action_failed",
      title: "Study App server is slow",
      message: expect.stringContaining("server is responding slowly"),
    });
  });

  it("maps online server busy responses without unreachable copy", () => {
    const blocker = workflowSubmitConnectivityBlocker({
      connectivity: connectivity("online"),
      error: new ApiError(429, "Too many requests"),
    });

    expect(blocker).toMatchObject({
      code: "workflow_action_failed",
      title: "Study App is temporarily busy",
      message: expect.stringContaining("temporarily busy"),
    });
    expect(blocker?.title).not.toContain("unreachable");
    expect(blocker?.message).not.toContain("cannot reach");
  });

  it("maps online server errors without unreachable copy", () => {
    const blocker = workflowSubmitConnectivityBlocker({
      connectivity: connectivity("online"),
      error: new ApiError(500, "Internal server error"),
    });

    expect(blocker).toMatchObject({
      code: "workflow_action_failed",
      title: "Study App server error",
      message: expect.stringContaining("server did not complete"),
    });
    expect(blocker?.title).not.toContain("unreachable");
    expect(blocker?.message).not.toContain("cannot reach");
  });

  it("maps unknown server errors without unreachable copy", () => {
    const blocker = workflowSubmitConnectivityBlocker({
      connectivity: connectivity("unknown"),
      error: new ApiError(503, "Service unavailable"),
    });

    expect(blocker).toMatchObject({
      code: "workflow_action_failed",
      title: "Study App server error",
      message: expect.stringContaining("server did not complete"),
    });
    expect(blocker?.title).not.toContain("unreachable");
    expect(blocker?.message).not.toContain("cannot reach");
  });

  it("keeps explicit online and unknown quality from relabeling status failures as unreachable", () => {
    expect(
      classifyWorkflowSubmitFailure({
        connectivity: connectivity("online", { apiReachable: false }),
        error: new ApiError(429, "Too many requests"),
      }).kind,
    ).toBe("server_busy");
    expect(
      classifyWorkflowSubmitFailure({
        connectivity: connectivity("unknown", { apiReachable: false }),
        error: new ApiError(503, "Service unavailable"),
      }).kind,
    ).toBe("server_error");
  });

  it("maps online request timeouts to timeout copy", () => {
    expect(
      workflowSubmitConnectivityBlocker({
        connectivity: connectivity("online"),
        error: new ApiError(408, "Request timeout"),
      }),
    ).toMatchObject({
      code: "workflow_action_failed",
      title: "Study App did not respond in time",
      message: expect.stringContaining("did not respond in time"),
    });
  });

  it("maps ApiError timeout metadata through the canonical reliability policy", () => {
    expect(
      classifyWorkflowSubmitFailure({
        connectivity: connectivity("online"),
        error: new ApiError(0, "Submitting workflow command timed out.", null, {
          causeCode: ReliabilityCause.Timeout,
          classCode: ReliabilityClass.Timeout,
          retryable: true,
          timedOut: true,
        }),
      }).kind,
    ).toBe("request_timeout");
    expect(
      workflowSubmitConnectivityBlocker({
        connectivity: connectivity("online"),
        error: new ApiError(0, "Submitting workflow command timed out.", null, {
          causeCode: ReliabilityCause.Timeout,
          classCode: ReliabilityClass.Timeout,
          retryable: true,
          timedOut: true,
        }),
      }),
    ).toMatchObject({
      code: "workflow_action_failed",
      title: "Study App did not respond in time",
      message: expect.stringContaining("did not respond in time"),
    });
  });

  it("classifies terminal action timeout errors as transport-like with connectivity precedence", () => {
    expect(
      classifyWorkflowSubmitFailure({
        connectivity: connectivity("offline"),
        error: terminalTimeoutError(),
      }).kind,
    ).toBe("browser_offline");
    expect(
      classifyWorkflowSubmitFailure({
        connectivity: connectivity("server_unreachable"),
        error: terminalTimeoutError(),
      }).kind,
    ).toBe("server_unreachable");
    expect(
      classifyWorkflowSubmitFailure({
        connectivity: connectivity("degraded"),
        error: terminalTimeoutError(),
      }).kind,
    ).toBe("degraded_connection");
    expect(
      classifyWorkflowSubmitFailure({
        connectivity: connectivity("online"),
        error: terminalTimeoutError(),
      }).kind,
    ).toBe("request_timeout");
  });

  it("uses connectivity-aware copy for terminal action timeouts", () => {
    expect(
      workflowSubmitConnectivityBlocker({
        connectivity: connectivity("offline"),
        error: terminalTimeoutError(),
      }),
    ).toMatchObject({
      code: "offline",
      title: "Workflow action unavailable offline",
      message: expect.stringContaining("Reconnect before submitting"),
    });
    expect(
      workflowSubmitConnectivityBlocker({
        connectivity: connectivity("server_unreachable"),
        error: terminalTimeoutError(),
      }),
    ).toMatchObject({
      code: "workflow_action_failed",
      title: "Study App server unavailable",
      message: expect.stringContaining("server is unavailable or cannot be reached"),
    });
  });

  it("maps unknown fetch failures to generic transport copy", () => {
    expect(
      workflowSubmitConnectivityBlocker({
        connectivity: connectivity("unknown"),
        error: new ApiError(0, "Failed to fetch"),
      }),
    ).toMatchObject({
      code: "workflow_action_failed",
      title: "Workflow request did not complete",
      message: expect.stringContaining("Wait a moment, refresh workflow status"),
    });
  });

  it("classifies submit failures before copy is mapped", () => {
    expect(
      classifyWorkflowSubmitFailure({
        connectivity: connectivity("offline"),
        error: new ApiError(500, "Internal server error"),
      }).kind,
    ).toBe("browser_offline");
    expect(
      classifyWorkflowSubmitFailure({
        connectivity: connectivity("server_unreachable"),
        error: new ApiError(500, "Internal server error"),
      }).kind,
    ).toBe("server_unreachable");
    expect(
      classifyWorkflowSubmitFailure({
        connectivity: connectivity("online"),
        error: new ApiError(429, "Too many requests"),
      }).kind,
    ).toBe("server_busy");
    expect(
      classifyWorkflowSubmitFailure({
        connectivity: connectivity("online"),
        error: new ApiError(500, "Internal server error"),
      }).kind,
    ).toBe("server_error");
    expect(
      classifyWorkflowSubmitFailure({
        connectivity: connectivity("online"),
        error: new ApiError(409, "Conflict"),
      }).kind,
    ).toBe("domain_error");
  });

  it("does not override non-transport API errors", () => {
    for (const status of [400, 401, 409]) {
      expect(
        workflowSubmitConnectivityBlocker({
          connectivity: connectivity("server_unreachable"),
          error: new ApiError(status, "Domain error"),
        }),
      ).toBeNull();
    }
  });

});
