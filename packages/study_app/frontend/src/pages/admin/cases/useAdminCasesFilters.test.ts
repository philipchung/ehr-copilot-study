import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { useAdminCasesFilters } from "./useAdminCasesFilters";

function buildExplorer() {
  return {
    filter_options: {
      assignees_by_role: {
        A: [{ value: "user-a", label: "Demo Clinician" }],
        B: [{ value: "user-1", label: "Jordan Patel" }],
      },
      block_phases: [],
      case_statuses: [],
      task_statuses_by_role: {
        A: [{ value: "task_assigned", label: "Assigned" }],
        B: [{ value: "task_assigned", label: "Assigned" }],
      },
    },
  };
}

function renderFilters(search: Record<string, unknown>) {
  return renderHook(() =>
    useAdminCasesFilters({
      explorer: buildExplorer() as never,
      navigateToWorkspace: vi.fn(),
      search: search as never,
      selectedBlockLabel: "Block 1",
      selectedBlockPhaseLabel: "Phase 2",
    }),
  );
}

describe("useAdminCasesFilters", () => {
  it("labels active B/C/D filters as planned filters in preview mode", () => {
    const { result } = renderFilters({
      mode: "preview",
      b_assignee: "user-1",
      b_status: "task_assigned",
    });

    expect(result.current.activeFilterEntries.map((entry) => entry.display)).toEqual([
      "Planned Anes-B status: Assigned",
      "Planned Anes-B evaluator: Jordan Patel",
    ]);
  });

  it("labels active B/C/D filters as current filters in live mode", () => {
    const { result } = renderFilters({
      mode: "live",
      b_assignee: "unassigned",
      b_status: "task_assigned",
    });

    expect(result.current.activeFilterEntries.map((entry) => entry.display)).toEqual([
      "Current Anes-B status: Assigned",
      "Current Anes-B evaluator: Unassigned",
    ]);
  });

  it("labels active Anes-A evaluator filters against the role-A assignee", () => {
    const { result } = renderFilters({
      mode: "live",
      a_assignee: "user-a",
      a_status: "task_assigned",
    });

    expect(result.current.activeFilterEntries.map((entry) => entry.display)).toEqual([
      "Anes-A status: Assigned",
      "Anes-A evaluator: Demo Clinician",
    ]);
  });
});
