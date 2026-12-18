import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { AdminAssignmentPlan } from "../../../api/admin";
import { PreviewPane } from "./PreviewPane";
import type { PreviewTaskRow } from "./taskWorkspaceTypes";

const previewRow: PreviewTaskRow = {
  active_restriction_count: 1,
  active_restrictions: [
    {
      id: "restriction-1",
      case_uuid: "11111111-1111-4111-8111-111111111111",
      block_id: "block-1",
      role: "B",
      task_key: "anes_b_evaluation",
      restricted_user_id: "user-2",
      restricted_display_name: "Taylor Quinn",
      restricted_username: "tquinn",
      status: "active",
      source: "manual_admin",
      reason_code: "admin_override",
      reason_note: "Keep blocked",
      created_by_user_id: "admin-1",
      created_by_display_name: "Admin User",
      created_at: "2026-04-05T11:00:00.000Z",
      resolved_by_user_id: null,
      resolved_by_display_name: null,
      resolved_at: null,
      resolution_note: "",
    },
  ],
  candidate_count: 4,
  candidate_users: [],
  case_display_name: "CASE001 · Example",
  case_id: "CASE001",
  case_status: "case_phase_2_active",
  case_uuid: "11111111-1111-4111-8111-111111111111",
  current_assignee_display_name: null,
  current_assignee_user_id: null,
  due_at: null,
  restriction_blocked_user_ids: [],
  immutable: false,
  informational_only: false,
  is_changed_from_current: true,
  is_unassignable: false,
  label: "Anes-B Evaluation",
  locked_at: null,
  planned_assignee_display_name: "Jordan Patel",
  planned_assignee_user_id: "user-1",
  procedure_date: "2026-04-05",
  procedure_name: "Example Procedure",
  role: "B",
  status: "assigned",
  submitted_at: null,
  subset_selected: true,
  surgical_specialty: "General Surgery",
  task_id: "TASK-1",
  task_key: "anes_b_evaluation",
  task_stage: null,
  task_step: null,
  task_uuid: "task-uuid-1",
  workflow_step_id: null,
  workstream_id: null,
};

function buildPreview(rows: PreviewTaskRow[] = [previewRow]): AdminAssignmentPlan {
  return {
    accepted_versions: [],
    block: {} as never,
    working_draft: {
      generated_at: "2026-04-05T11:00:00.000Z",
    } as never,
    live_version: null,
    preview: null,
    publish_preview: null,
    selected_accepted_version: null,
    task_rows: rows,
    context: {
      accepted_version_id: null,
      block_id: "block-1",
      mode: "preview",
      plan_selection: "working_draft",
      preview_source: "working_draft",
      workspace: "planner",
    },
    initialized: true,
  } as AdminAssignmentPlan;
}

function buildPreviewRow(overrides: Partial<PreviewTaskRow>): PreviewTaskRow {
  return {
    ...previewRow,
    active_restriction_count: 0,
    active_restrictions: [],
    current_assignee_display_name: null,
    current_assignee_user_id: null,
    planned_assignee_display_name: null,
    planned_assignee_user_id: null,
    ...overrides,
  };
}

describe("PreviewPane", () => {
  it("uses selected-plan and planned-evaluator wording in planner preview labels", () => {
    render(
      <PreviewPane
        activeDraftIssueScope={null}
        filteredPreviewRows={[previewRow]}
        highlightedRowKey={null}
        navigateToWorkspace={vi.fn()}
        onClearDraftIssueFocus={vi.fn()}
        onOpenConstraints={vi.fn()}
        onSelectSummarySlice={vi.fn()}
        preview={buildPreview()}
        previewCandidateOptions={[]}
        previewChangeOptions={[]}
        previewCurrentRaterOptions={[]}
        previewDateOptions={[]}
        previewMatrix={[]}
        previewRaterOptions={[{ value: "user-1", label: "Jordan Patel" }]}
        previewRaterSummaries={[]}
        previewSpecialtyOptions={[]}
        previewStatusOptions={[]}
        previewTaskSummaries={[]}
        rowRefs={{ current: {} }}
        search={{ block_id: "block-1", mode: "preview", view: "task" }}
        selectedBlockLabel="Block 1"
        setBlockPickerOpen={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
      />,
    );

    expect(
      screen.getByRole("table", { name: "Selected-plan task detail table" }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Planned evaluator" }));

    expect(screen.getByText("All planned evaluators")).toBeInTheDocument();
    expect(screen.queryByText("All evaluators")).not.toBeInTheDocument();
  });

  it("opens task restrictions directly from the planner table", () => {
    const onOpenConstraints = vi.fn();
    const toggleFocusedTask = vi.fn();

    render(
      <PreviewPane
        activeDraftIssueScope={null}
        filteredPreviewRows={[previewRow]}
        highlightedRowKey={null}
        navigateToWorkspace={vi.fn()}
        onClearDraftIssueFocus={vi.fn()}
        onOpenConstraints={onOpenConstraints}
        onSelectSummarySlice={vi.fn()}
        preview={buildPreview()}
        previewCandidateOptions={[]}
        previewChangeOptions={[]}
        previewCurrentRaterOptions={[]}
        previewDateOptions={[]}
        previewMatrix={[]}
        previewRaterOptions={[]}
        previewRaterSummaries={[]}
        previewSpecialtyOptions={[]}
        previewStatusOptions={[]}
        previewTaskSummaries={[]}
        rowRefs={{ current: {} }}
        search={{ block_id: "block-1", mode: "preview", view: "task" }}
        selectedBlockLabel="Block 1"
        setBlockPickerOpen={vi.fn()}
        toggleFocusedTask={toggleFocusedTask}
        view="task"
      />,
    );

    const restrictionsButton = screen.getByRole("button", { name: "1 blocked" });
    expect(restrictionsButton).toHaveAttribute(
      "title",
      "1 active evaluator restriction(s) block reassignment to this task.",
    );
    fireEvent.click(restrictionsButton);

    expect(onOpenConstraints).toHaveBeenCalledWith(previewRow);
    expect(toggleFocusedTask).not.toHaveBeenCalled();
  });

  it("shows eligible candidate counts separately from blocked candidates", () => {
    const row = buildPreviewRow({
      candidate_count: 1,
      candidate_users: [
        {
          user_id: "user-2",
          username: "tquinn",
          display_name: "Taylor Quinn",
          excluded: true,
        },
      ],
    });

    render(
      <PreviewPane
        activeDraftIssueScope={null}
        filteredPreviewRows={[row]}
        highlightedRowKey={null}
        navigateToWorkspace={vi.fn()}
        onClearDraftIssueFocus={vi.fn()}
        onOpenConstraints={vi.fn()}
        onSelectSummarySlice={vi.fn()}
        preview={buildPreview([row])}
        previewCandidateOptions={[]}
        previewChangeOptions={[]}
        previewCurrentRaterOptions={[]}
        previewDateOptions={[]}
        previewMatrix={[]}
        previewRaterOptions={[]}
        previewRaterSummaries={[]}
        previewSpecialtyOptions={[]}
        previewStatusOptions={[]}
        previewTaskSummaries={[]}
        rowRefs={{ current: {} }}
        search={{ block_id: "block-1", mode: "preview", view: "task" }}
        selectedBlockLabel="Block 1"
        setBlockPickerOpen={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
      />,
    );

    expect(screen.getByText("0 eligible / 1 total")).toHaveAttribute(
      "title",
      "0 eligible candidate(s); 1 excluded by task restrictions, manual exclusions, or another B/C/D assignment on this case; 1 total after hard case-exposure exclusions.",
    );
  });

  it("labels not-applicable Anes-C/D rows separately from true unassigned rows", () => {
    const notApplicableRow = buildPreviewRow({
      case_display_name: "CASE002 · Not subset",
      case_id: "CASE002",
      case_uuid: "22222222-2222-4222-8222-222222222222",
      label: "Anes-C Evaluation",
      role: "C",
      status: "not_applicable",
      subset_selected: false,
      task_id: "TASK-NA",
      task_key: "anes_c_evaluation",
      task_uuid: "task-uuid-na",
    });
    const unassignedRow = buildPreviewRow({
      case_display_name: "CASE003 · Needs evaluator",
      case_id: "CASE003",
      case_uuid: "33333333-3333-4333-8333-333333333333",
      label: "Anes-D Evaluation",
      is_unassignable: true,
      role: "D",
      status: "task_needs_assignment",
      subset_selected: true,
      task_id: "TASK-UNASSIGNED",
      task_key: "anes_d_evaluation",
      task_uuid: "task-uuid-unassigned",
    });

    const { container } = render(
      <PreviewPane
        activeDraftIssueScope={null}
        filteredPreviewRows={[notApplicableRow, unassignedRow]}
        highlightedRowKey={null}
        navigateToWorkspace={vi.fn()}
        onClearDraftIssueFocus={vi.fn()}
        onOpenConstraints={vi.fn()}
        onSelectSummarySlice={vi.fn()}
        preview={buildPreview([notApplicableRow, unassignedRow])}
        previewCandidateOptions={[]}
        previewChangeOptions={[]}
        previewCurrentRaterOptions={[{ value: "__unassigned__", label: "Needs Assignment" }]}
        previewDateOptions={[]}
        previewMatrix={[]}
        previewRaterOptions={[{ value: "__unassigned__", label: "Needs Assignment" }]}
        previewRaterSummaries={[]}
        previewSpecialtyOptions={[]}
        previewStatusOptions={[
          { value: "not_applicable", label: "Not applicable" },
          { value: "task_needs_assignment", label: "Needs Assignment" },
        ]}
        previewTaskSummaries={[]}
        rowRefs={{ current: {} }}
        search={{ block_id: "block-1", mode: "preview", view: "task" }}
        selectedBlockLabel="Block 1"
        setBlockPickerOpen={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
      />,
    );

    const rowText = (rowKey: string) =>
      Array.from(container.querySelectorAll(`[data-row-key="preview:${rowKey}"]`))
        .map((element) => element.textContent ?? "")
        .join(" ");
    const cellText = (rowKey: string, columnKey: string) =>
      Array.from(
        container.querySelectorAll(
          `[data-row-key="preview:${rowKey}"] [data-column-key="${columnKey}"]`,
        ),
      )
        .map((element) => element.textContent ?? "")
        .join(" ");

    expect(screen.getByText("TASK-NA")).toBeVisible();
    expect(screen.getByText("TASK-UNASSIGNED")).toBeVisible();
    expect(rowText("TASK-NA")).toContain("Not applicable");
    expect(cellText("TASK-NA", "current")).toBe("--");
    expect(cellText("TASK-NA", "planned")).toBe("--");
    expect(rowText("TASK-NA")).toContain("--");
    expect(rowText("TASK-NA")).not.toContain("Unassigned");
    expect(rowText("TASK-NA")).not.toContain("Clear");
    expect(rowText("TASK-UNASSIGNED")).toContain("Needs Assignment");
    expect(rowText("TASK-UNASSIGNED")).toContain("No evaluator available");
    expect(
      container.querySelectorAll(
        '[data-row-key="preview:TASK-UNASSIGNED"] .assignment-preview-needs-assignment',
      ).length,
    ).toBeGreaterThan(0);
    expect(
      container.querySelectorAll(
        '[data-row-key="preview:TASK-UNASSIGNED"] .assignment-preview-status-badge.status-danger',
      ).length,
    ).toBeGreaterThan(0);
    expect(
      container.querySelectorAll(
        '[data-row-key="preview:TASK-UNASSIGNED"] .assignment-preview-change-text.status-danger',
      ).length,
    ).toBeGreaterThan(0);
  });

  it("maps planner preview status and change values to app tone classes", () => {
    const rows = [
      buildPreviewRow({
        current_assignee_display_name: "Dr. Same",
        current_assignee_user_id: "user-same",
        planned_assignee_display_name: "Dr. Same",
        planned_assignee_user_id: "user-same",
        status: "assigned",
        task_id: "TASK-UNCHANGED",
      }),
      buildPreviewRow({
        planned_assignee_display_name: "Dr. New",
        planned_assignee_user_id: "user-new",
        status: "assigned",
        task_id: "TASK-WILL-ASSIGN",
      }),
      buildPreviewRow({
        current_assignee_display_name: "Dr. Release",
        current_assignee_user_id: "user-release",
        is_changed_from_current: true,
        status: "unassigned",
        task_id: "TASK-WILL-RELEASE",
      }),
      buildPreviewRow({
        current_assignee_display_name: "Dr. Old",
        current_assignee_user_id: "user-old",
        is_changed_from_current: true,
        planned_assignee_display_name: "Dr. Next",
        planned_assignee_user_id: "user-next",
        status: "assigned",
        task_id: "TASK-WILL-REASSIGN",
      }),
      buildPreviewRow({
        is_unassignable: true,
        status: "unassigned",
        task_id: "TASK-NO-EVALUATOR",
      }),
      buildPreviewRow({
        status: "locked",
        task_id: "TASK-LOCKED",
      }),
      buildPreviewRow({
        status: "not_applicable",
        task_id: "TASK-NOT-APPLICABLE",
      }),
    ];

    const { container } = render(
      <PreviewPane
        activeDraftIssueScope={null}
        filteredPreviewRows={rows}
        highlightedRowKey={null}
        navigateToWorkspace={vi.fn()}
        onClearDraftIssueFocus={vi.fn()}
        onOpenConstraints={vi.fn()}
        onSelectSummarySlice={vi.fn()}
        preview={buildPreview(rows)}
        previewCandidateOptions={[]}
        previewChangeOptions={[]}
        previewCurrentRaterOptions={[]}
        previewDateOptions={[]}
        previewMatrix={[]}
        previewRaterOptions={[]}
        previewRaterSummaries={[]}
        previewSpecialtyOptions={[]}
        previewStatusOptions={[]}
        previewTaskSummaries={[]}
        rowRefs={{ current: {} }}
        search={{ block_id: "block-1", mode: "preview", view: "task" }}
        selectedBlockLabel="Block 1"
        setBlockPickerOpen={vi.fn()}
        toggleFocusedTask={vi.fn()}
        view="task"
      />,
    );
    const hasClass = (rowKey: string, selector: string) =>
      container.querySelector(`[data-row-key="preview:${rowKey}"] ${selector}`) !== null;

    expect(hasClass("TASK-UNCHANGED", ".assignment-preview-status-badge.status-assigned")).toBe(true);
    expect(hasClass("TASK-UNCHANGED", ".assignment-preview-change-text.status-not-applicable")).toBe(true);
    expect(hasClass("TASK-WILL-ASSIGN", ".assignment-preview-change-text.status-assigned")).toBe(true);
    expect(hasClass("TASK-WILL-RELEASE", ".assignment-preview-status-badge.status-danger")).toBe(true);
    expect(hasClass("TASK-WILL-RELEASE", ".assignment-preview-change-text.status-unassigned")).toBe(true);
    expect(hasClass("TASK-WILL-REASSIGN", ".assignment-preview-change-text.status-unassigned")).toBe(true);
    expect(hasClass("TASK-NO-EVALUATOR", ".assignment-preview-change-text.status-danger")).toBe(true);
    expect(hasClass("TASK-LOCKED", ".assignment-preview-status-badge.status-locked")).toBe(true);
    expect(hasClass("TASK-NOT-APPLICABLE", ".assignment-preview-status-badge.status-not-applicable")).toBe(true);
  });
});
