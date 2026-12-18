import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AdminCasesExplorerTable } from "./AdminCasesExplorerTable";

function buildExplorer() {
  return {
    items: [],
    total: 0,
    page: 1,
    page_size: 50,
    summary: {},
    filter_options: {
      assignees_by_role: {
        A: [{ value: "user-a", label: "Demo Clinician" }],
        B: [{ value: "user-1", label: "Jordan Patel" }],
      },
      block_phases: [],
      blocks: [],
      case_statuses: [],
      specialties: [],
      task_statuses_by_role: {
        A: [
          { value: "task_assigned", label: "Assigned" },
          { value: "not_applicable", label: "Not applicable" },
        ],
        B: [{ value: "task_assigned", label: "Assigned" }],
      },
    },
  };
}

function renderTable(
  mode: "live" | "preview",
  options?: {
    onApplyFilter?: (next: Record<string, unknown>) => void;
    search?: Record<string, unknown>;
  },
) {
  const onApplyFilter = options?.onApplyFilter ?? vi.fn();
  render(
    <AdminCasesExplorerTable
      mode={mode}
      search={{ mode, ...options?.search }}
      explorer={buildExplorer() as never}
      casesSessionState={{ mode }}
      highlightedCaseId={null}
      selectedCaseId={undefined}
      rowRefs={{ current: {} }}
      renderToolbar={<div />}
      onToggleSort={vi.fn()}
      onApplyFilter={onApplyFilter as never}
      onToggleFocusedCase={vi.fn()}
    />,
  );
  return { onApplyFilter };
}

describe("AdminCasesExplorerTable", () => {
  it("labels B/C/D case filters as planned evaluator filters in preview mode", () => {
    renderTable("preview");

    fireEvent.click(screen.getByRole("button", { name: "Planned Anes-B Evaluation" }));

    expect(
      screen.getByRole("combobox", {
        name: "Filter cases by Planned Anes-B Evaluation planned evaluator",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("All planned evaluators")).toBeInTheDocument();
  });

  it("labels B/C/D case filters as current evaluator filters in live mode", () => {
    renderTable("live");

    fireEvent.click(screen.getByRole("button", { name: "Current Anes-B Evaluation" }));

    expect(
      screen.getByRole("combobox", {
        name: "Filter cases by Current Anes-B Evaluation current evaluator",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("All current evaluators")).toBeInTheDocument();
  });

  it("exposes current evaluator filters for both Anes-A case columns", () => {
    renderTable("live");

    fireEvent.click(screen.getByRole("button", { name: "Chart Review & Plan Creation" }));
    expect(
      screen.getByRole("combobox", {
        name: "Filter cases by Chart Review & Plan Creation current evaluator",
      }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Anes-A Evaluation" }));
    expect(
      screen.getByRole("combobox", {
        name: "Filter cases by Anes-A Evaluation current evaluator",
      }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("option", { name: "Not applicable" }).length).toBeGreaterThan(0);
  });

  it("keeps Anes-A evaluator filters current in preview mode", () => {
    renderTable("preview");

    fireEvent.click(screen.getByRole("button", { name: "Chart Review & Plan Creation" }));

    expect(
      screen.getByRole("combobox", {
        name: "Filter cases by Chart Review & Plan Creation current evaluator",
      }),
    ).toBeInTheDocument();
  });

  it("applies the role-A assignee filter from Anes-A case columns", () => {
    const { onApplyFilter } = renderTable("live");

    fireEvent.click(screen.getByRole("button", { name: "Chart Review & Plan Creation" }));
    fireEvent.change(
      screen.getByRole("combobox", {
        name: "Filter cases by Chart Review & Plan Creation current evaluator",
      }),
      { target: { value: "user-a" } },
    );

    expect(onApplyFilter).toHaveBeenCalledWith({ a_assignee: "user-a" });
  });
});
