import { describe, expect, it } from "vitest";

import { classifyTerminalWorkflowPreflight } from "../terminalWorkflowPreflightPolicy";

describe("terminalWorkflowPreflightPolicy", () => {
  it("allows pending same-scope timer work to be bundled by the terminal command", () => {
    const result = classifyTerminalWorkflowPreflight({
      pendingWork: {
        pendingRawTimerEventCount: 1,
        pendingTimerBatchCount: 1,
        status: "pending",
      },
      pendingWorkScanComplete: true,
    });

    expect(result.outcome).toBe("background_timer_bundleable");
    expect(result.terminalBlocking).toBe(false);
    expect(result.availabilityBlocking).toBe(false);
    expect(result.pendingBundleableTimerCount).toBe(2);
  });

  it("treats malformed owned timer data as degraded-possible rather than blocking", () => {
    const result = classifyTerminalWorkflowPreflight({
      pendingWork: {
        malformedOwnedTimerEventCount: 1,
        pendingTimerBatchCount: 0,
        status: "idle",
      },
      pendingWorkScanComplete: true,
    });

    expect(result.outcome).toBe("timing_evidence_degraded_possible");
    expect(result.terminalBlocking).toBe(false);
    expect(result.malformedOwnedTimerEventCount).toBe(1);
  });

  it("blocks terminal actions for support-required timer work", () => {
    const result = classifyTerminalWorkflowPreflight({
      pendingWork: {
        batches: [
          {
            batchId: "timer-batch",
            failureCause: "support_required",
            kind: "timer",
            resolutionKind: "support_required",
            status: "blocked",
          },
        ],
        status: "blocked",
      },
      pendingWorkScanComplete: true,
    });

    expect(result.outcome).toBe("unsafe_local_work_blocked");
    expect(result.terminalBlocking).toBe(true);
    expect(result.availabilityBlocking).toBe(true);
    expect(result.blockerCode).toBe("timer_sync_failed");
  });

  it("blocks terminal actions for blocked draft work", () => {
    const result = classifyTerminalWorkflowPreflight({
      pendingWork: {
        batches: [
          {
            batchId: "draft-batch",
            kind: "draft",
            status: "blocked",
          },
        ],
        status: "blocked",
      },
      pendingWorkScanComplete: true,
    });

    expect(result.outcome).toBe("unsafe_local_work_blocked");
    expect(result.terminalBlocking).toBe(true);
    expect(result.blockerCode).toBe("draft_sync_failed");
  });

  it("blocks when pending-work scan fails", () => {
    const result = classifyTerminalWorkflowPreflight({
      pendingWork: {
        scanErrors: ["IndexedDB unavailable"],
        scanFailed: true,
        status: "scan_failed",
      },
      pendingWorkScanComplete: true,
    });

    expect(result.outcome).toBe("scan_failed");
    expect(result.terminalBlocking).toBe(true);
    expect(result.availabilityBlocking).toBe(true);
  });
});
