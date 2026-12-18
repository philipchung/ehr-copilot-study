import { fireEvent, render, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { describe, expect, it, vi } from "vitest";

import type { AdminWorkspaceCaseListItem } from "../../../api/admin";
import { createPageNavBarMock } from "../../../test/uiMocks";
import { AdminCasesInspector } from "./AdminCasesInspector";

vi.mock("../../../components/PageNavBar", () => createPageNavBarMock());

vi.mock("@tanstack/react-router", async () => {
  const React = await import("react");
  return {
    Link: ({
      children,
      ...props
    }: React.AnchorHTMLAttributes<HTMLAnchorElement> & {
      children: React.ReactNode;
    }) => React.createElement("a", props, children),
  };
});

const defaultLifecycleSummary = {
  public_action_status: "none",
  public_action_bucket: "no_action",
  visible_reasons: [],
  finding_summary: {
    status: "none",
    primary_code: null,
    categories: [],
  },
  public_lifecycle_issue_status: "none",
  has_visible_lifecycle_finding: false,
  has_visible_lifecycle_action: false,
  has_visible_needs_reassignment: false,
  has_visible_assignment_concern_escalated: false,
  has_visible_protocol_deviation: false,
  has_visible_blocking_integrity: false,
  has_visible_lifecycle_issue: false,
};

function buildTaskCard(role: "A" | "B" | "C" | "D", status = "task_locked") {
  return {
    role,
    current: {
      assignee_display_name: "Jordan Patel",
      assignee_user_id: "user-1",
      candidate_count: 0,
      correction_request_id: null,
      current_assignment_decision_id: null,
      current_work_artifact_id: null,
      due_at: null,
      informational_only: false,
      locked_at: status === "task_locked" ? "2026-04-01T12:00:00Z" : null,
      opened_at: null,
      ownership_time_seconds: 0,
      started_at: null,
      status,
      submitted_at: status === "task_locked" ? "2026-04-01T12:00:00Z" : null,
      task_id: `task-${role.toLowerCase()}`,
      task_stage: "submitted",
      task_step: "submitted",
      task_uuid: `task-uuid-${role.toLowerCase()}`,
      unassignable: false,
      work_kind: "standard",
      workflow_step_id: null,
      workstream_id: null,
    },
    planned: null,
  };
}

function buildCase(): AdminWorkspaceCaseListItem {
  return {
    accrual_block_id: null,
    accrual_block_label: null,
    assignment_block_id: "block-1",
    assignment_block_label: "Block 1",
    block_id: "block-1",
    block_label: "Block 1",
    block_phase: "phase_1_active",
    case_display_name: "CASE001 · Example",
    case_id: "CASE001",
    case_status: "case_phase_1_active",
    case_uuid: "11111111-1111-4111-8111-111111111111",
    index_accrued_at: null,
    is_carry_forward: false,
    lifecycle_summary: defaultLifecycleSummary,
    owner_display_name: "Owner",
    owner_user_id: "22222222-2222-4222-8222-222222222222",
    patient_age_years_at_accrual: 55,
    patient_mrn: "MRN-1",
    procedure_date: "2026-04-05",
    procedure_name: "Example Procedure",
    subset_locked_at: null,
    subset_selected: true,
    surgical_specialty: "General Surgery",
    task_cards: [buildTaskCard("A"), buildTaskCard("B")],
  } as AdminWorkspaceCaseListItem;
}

function renderInspector(args: {
  taskCardActionsByRole?: ComponentProps<
    typeof AdminCasesInspector
  >["taskCardActionsByRole"];
}) {
  render(
    <AdminCasesInspector
      casesSessionState={{}}
      inspectorBreadcrumbs={[]}
      onClose={vi.fn()}
      onOpenTimeline={vi.fn()}
      search={{
        focus_case_id: "CASE001",
        mode: "live",
        view: "cases",
        workspace: "browse",
      }}
      selectedCase={buildCase()}
      taskCardActionsByRole={args.taskCardActionsByRole}
      workspace={
        {
          selectedCaseQuery: {
            isLoading: false,
          },
        } as never
      }
      workspaceMode="live"
    />,
  );
}

function taskCardForHeading(name: string) {
  const heading = screen.getByRole("heading", { name });
  const card = heading.closest(".admin-case-inspector-task-card");
  if (!card) {
    throw new Error(`No task card found for ${name}.`);
  }
  return within(card as HTMLElement);
}

describe("AdminCasesInspector", () => {
  it("renders Anes-A correction action on the Chart Review & Plan Creation card only", () => {
    const onSelect = vi.fn();
    renderInspector({
      taskCardActionsByRole: {
        A: [
          {
            ariaLabel: "Request rater correction for Anes-A task",
            label: "Request Correction",
            onSelect,
          },
        ],
      },
    });

    fireEvent.click(
      taskCardForHeading("Chart Review & Plan Creation").getByRole("button", {
        name: "Request rater correction for Anes-A task",
      }),
    );
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(
      taskCardForHeading("Anes-A Evaluation").queryByRole("button", {
        name: "Request rater correction for Anes-A task",
      }),
    ).not.toBeInTheDocument();
  });

  it("renders secondary correction actions on their matching task cards", () => {
    const onSelect = vi.fn();
    renderInspector({
      taskCardActionsByRole: {
        B: [
          {
            ariaLabel: "Request rater correction for Anes-B task",
            label: "Request Correction",
            onSelect,
          },
        ],
      },
    });

    fireEvent.click(
      taskCardForHeading("Anes-B Evaluation").getByRole("button", {
        name: "Request rater correction for Anes-B task",
      }),
    );

    expect(onSelect).toHaveBeenCalledTimes(1);
  });
});
