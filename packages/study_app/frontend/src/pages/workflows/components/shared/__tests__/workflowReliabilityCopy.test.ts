import { describe, expect, it } from "vitest";

import { workflowReliabilityCopy } from "../workflowReliabilityCopy";
import type { WorkflowReliabilityUserState } from "../workflowReliabilityPolicy";

const bannedServerSidePhrases = [
  "stable internet",
  "check your connection",
  "your connection is stable",
  "cannot connect to the internet",
];

describe("workflowReliabilityCopy", () => {
  it("uses neutral server-side wording for server and timeout states", () => {
    const serverSideStates: WorkflowReliabilityUserState[] = [
      "server_unavailable",
      "server_degraded",
      "request_timeout",
      "server_busy",
      "server_error",
      "unknown_transport",
    ];

    for (const state of serverSideStates) {
      const copy = workflowReliabilityCopy(state, {
        localWorkSaved: true,
        operation: "workflow_submit",
      });
      const text = `${copy.title} ${copy.shortLabel} ${copy.message} ${copy.actionHint}`.toLowerCase();
      expect(text).toContain("not confirmed local workflow changes on the server");
      for (const phrase of bannedServerSidePhrases) {
        expect(text).not.toContain(phrase);
      }
    }
  });

  it("allows browser-offline copy to tell the rater to reconnect", () => {
    const copy = workflowReliabilityCopy("browser_offline", {
      localWorkSaved: true,
      operation: "workflow_submit",
    });

    expect(copy.title).toBe("Workflow action unavailable offline");
    expect(copy.message).toContain("Your browser is offline.");
    expect(copy.message).toContain("Reconnect before submitting workflow progress.");
  });

  it("varies retry hints by workflow operation", () => {
    expect(
      workflowReliabilityCopy("server_unavailable", { operation: "workflow_submit" }).actionHint,
    ).toBe("Wait a moment, refresh workflow status, then retry submission.");
    expect(workflowReliabilityCopy("server_unavailable", { operation: "lease_check" }).actionHint).toBe(
      "Wait a moment, then refresh edit ownership.",
    );
    expect(workflowReliabilityCopy("server_unavailable", { operation: "draft_sync" }).actionHint).toBe(
      "Wait a moment, then retry sync.",
    );
  });
});
