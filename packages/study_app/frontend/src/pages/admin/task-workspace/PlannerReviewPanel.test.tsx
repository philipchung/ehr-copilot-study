import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { AdminAssignmentPlan } from "../../../api/admin";
import type {
  TaskWorkspacePublishImpactRow,
  TaskWorkspacePublishIssue,
  TaskWorkspacePublishPreview,
} from "../../../api/types";
import { PlannerReviewPanel } from "./PlannerReviewPanel";

function buildPublishImpactRow(
  overrides: Partial<TaskWorkspacePublishImpactRow> = {},
): TaskWorkspacePublishImpactRow {
  return {
    apply_policy: "publish",
    case_display_name: "CASE001 · Example",
    case_id: "CASE001",
    case_uuid: "case-uuid-1",
    change_type: "assign",
    current_assignee_display_name: null,
    current_assignee_user_id: null,
    current_assignment_decision_id: null,
    force_release_confirmation_key: null,
    force_release_required: false,
    force_release_required_task_ids: [],
    ownership_resolution_failed: false,
    ownership_resolution_issue: null,
    planned_assignee_display_name: "Jordan Patel",
    planned_assignee_user_id: "user-1",
    policy_reason_code: "planned_assignment",
    requires_confirmation: false,
    role: "B",
    task_id: "task-1",
    task_key: "anes_b_evaluation",
    task_uuid: "task-uuid-1",
    will_publish: true,
    will_queue: false,
    ...overrides,
  };
}

function buildPublishIssue(
  overrides: Partial<TaskWorkspacePublishIssue> = {},
): TaskWorkspacePublishIssue {
  return {
    action_label: null,
    affected_case_ids: [],
    affected_roles: [],
    affected_rows: [],
    affected_task_ids: [],
    code: "warning-1",
    detail: "Selected accepted version predates the latest block inputs.",
    row_scoped: false,
    severity: "warning",
    title: "Accepted version is stale",
    ...overrides,
  };
}

function buildPublishPreview(
  overrides: Partial<TaskWorkspacePublishPreview> = {},
): TaskWorkspacePublishPreview {
  return {
    accepted_version_id: "accepted-version-1",
    accepted_version_number: 1,
    assign_count: 1,
    blocker_count: 0,
    blockers: [],
    change_count: 1,
    confirmation_required_count: 0,
    force_release_required_confirmation_keys: [],
    force_release_required_count: 0,
    force_release_required_task_ids: [],
    global_blocker_codes: [],
    global_blocker_count: 0,
    hard_blocked_count: 0,
    has_changes: true,
    has_global_blockers: false,
    impact_rows: [buildPublishImpactRow()],
    issues: [],
    live_version_id: null,
    live_version_number: null,
    publish_gate_status: "ready",
    publishable_count: 1,
    queued_count: 0,
    queued_without_confirmation_count: 0,
    reassign_count: 0,
    release_count: 0,
    unassignable_count: 0,
    unchanged_count: 0,
    warning_count: 0,
    warnings: [],
    ...overrides,
  };
}

function updatePublishPreview(
  preview: AdminAssignmentPlan,
  overrides: Partial<TaskWorkspacePublishPreview>,
) {
  if (!preview.publish_preview) {
    throw new Error("Expected publish preview fixture.");
  }
  preview.publish_preview = buildPublishPreview({
    ...preview.publish_preview,
    ...overrides,
  });
}

function buildPreview(): AdminAssignmentPlan {
  return {
    accepted_versions: [
      {
        accepted_at: "2026-04-18T15:20:00Z",
        accepted_by_display_name: "Admin",
        accepted_by_user_id: "admin-1",
        base_accepted_version_id: null,
        block_id: "block-1",
        exclusions_json: {},
        planner_inputs_json: {},
        id: "accepted-version-1",
        is_live: false,
        is_stale: false,
        planned_assignments_json: {},
        published_at: null,
        published_by_display_name: null,
        published_by_user_id: null,
        source_block_updated_at: null,
        source_preview_generated_at: "2026-04-18T15:20:00Z",
        source_preview_snapshot_id: "snapshot-1",
        version_number: 1,
      } as never,
    ],
    block: {} as never,
    context: {
      accepted_version_id: "accepted-version-1",
      block_id: "block-1",
      mode: "preview",
      plan_selection: "accepted_version",
      preview_source: "accepted_version",
      workspace: "planner",
    },
    initialized: true,
    live_version: null,
    preview: null,
    publish_preview: buildPublishPreview(),
    selected_accepted_version: {
      id: "accepted-version-1",
      version_number: 1,
      accepted_at: "2026-04-18T15:20:00Z",
      planned_assignments_json: {},
      exclusions_json: {},
      planner_inputs_json: {},
      is_live: false,
      is_stale: false,
    } as never,
    task_rows: [],
    working_draft: {
      generated_at: "2026-04-18T15:20:00Z",
    } as never,
  } as AdminAssignmentPlan;
}

describe("PlannerReviewPanel", () => {

  it("renders as an open bottom tray and applies the selected snapshot", () => {
    const onConfirmPublish = vi.fn();
    const onDismiss = vi.fn();

    render(
      <PlannerReviewPanel
        focusRequestKey={0}
        onConfirmPublish={onConfirmPublish}
        onDismiss={onDismiss}
        onOpen={vi.fn()}
        open
        onRetrySync={vi.fn()}
        preview={buildPreview()}
        publishPending={false}
        selectedBlockLabel="Block 1"
      />,
    );

    expect(screen.getByTestId("planner-review-panel")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Review & Apply" })).toBeInTheDocument();
    expect(
      screen.getByText(/review live impact, confirm started-work rows/i),
    ).toBeInTheDocument();
    expect(
      screen.getAllByText(
        (_, element) =>
          element?.textContent === "Needs Assignment -> Jordan Patel",
      ).length,
    ).toBeGreaterThan(0);
    expect(screen.getByText("Needs Assignment")).toHaveClass(
      "assignment-preview-impact-needs-assignment",
    );
    expect(screen.getByText("Confirmed")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Apply Plan" }));

    expect(onConfirmPublish).toHaveBeenCalledWith([]);
    expect(onDismiss).not.toHaveBeenCalled();
  });

  it("requests open when focus is requested while the tray is closed", () => {
    const onOpen = vi.fn();
    const onConfirmPublish = vi.fn();
    const onRetrySync = vi.fn();

    const { rerender } = render(
      <PlannerReviewPanel
        focusRequestKey={0}
        onConfirmPublish={onConfirmPublish}
        onDismiss={vi.fn()}
        onOpen={onOpen}
        open={false}
        onRetrySync={onRetrySync}
        preview={buildPreview()}
        publishPending={false}
        selectedBlockLabel="Block 1"
      />,
    );

    expect(screen.queryByTestId("planner-review-panel")).not.toBeInTheDocument();

    rerender(
      <PlannerReviewPanel
        focusRequestKey={0}
        onConfirmPublish={onConfirmPublish}
        onDismiss={vi.fn()}
        onOpen={onOpen}
        open={false}
        onRetrySync={onRetrySync}
        preview={buildPreview()}
        publishPending={false}
        selectedBlockLabel="Block 1"
      />,
    );

    rerender(
      <PlannerReviewPanel
        focusRequestKey={1}
        onConfirmPublish={onConfirmPublish}
        onDismiss={vi.fn()}
        onOpen={onOpen}
        open={false}
        onRetrySync={onRetrySync}
        preview={buildPreview()}
        publishPending={false}
        selectedBlockLabel="Block 1"
      />,
    );

    expect(onOpen).toHaveBeenCalledWith();
  });

  it("dismisses the tray with the close button", () => {
    const onDismiss = vi.fn();

    render(
      <PlannerReviewPanel
        focusRequestKey={0}
        onConfirmPublish={vi.fn()}
        onDismiss={onDismiss}
        onOpen={vi.fn()}
        open
        onRetrySync={vi.fn()}
        preview={buildPreview()}
        publishPending={false}
        selectedBlockLabel="Block 1"
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Dismiss Review & Apply" }));

    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it("does not render the warning prose list in the review tray", () => {
    const preview = buildPreview();
    updatePublishPreview(preview, {
      warning_count: 2,
      warnings: [
        "Selected accepted version predates the latest block inputs.",
        "One or more planned evaluator assignments are now blocked by assignment attention state or an active task restriction.",
      ],
    });

    render(
      <PlannerReviewPanel
        focusRequestKey={0}
        onConfirmPublish={vi.fn()}
        onDismiss={vi.fn()}
        onOpen={vi.fn()}
        open
        onRetrySync={vi.fn()}
        preview={preview}
        publishPending={false}
        selectedBlockLabel="Block 1"
      />,
    );

    expect(screen.queryByRole("heading", { name: "Warnings" })).not.toBeInTheDocument();
    expect(screen.queryByText(/predates the latest block inputs/i)).not.toBeInTheDocument();
    expect(
      screen.queryByText(/planned evaluator assignments are now blocked/i),
    ).not.toBeInTheDocument();
  });

  it("uses the clickable warning chip to open details from the tray header", () => {
    const preview = buildPreview();
    const onOpenDraftIssues = vi.fn();
    updatePublishPreview(preview, {
      warning_count: 2,
      issues: [
        buildPublishIssue({
          code: "warning-1",
          detail: "Selected accepted version predates the latest block inputs.",
          severity: "warning",
          row_scoped: false,
        }),
        buildPublishIssue({
          code: "warning-2",
          detail: "One or more planned evaluator assignments are now blocked.",
          severity: "warning",
          row_scoped: false,
        }),
      ],
      warnings: [
        "Selected accepted version predates the latest block inputs.",
        "One or more planned evaluator assignments are now blocked.",
      ],
    });

    render(
      <PlannerReviewPanel
        focusRequestKey={0}
        onConfirmPublish={vi.fn()}
        onOpenDraftIssues={onOpenDraftIssues}
        onDismiss={vi.fn()}
        onOpen={vi.fn()}
        open
        onRetrySync={vi.fn()}
        preview={preview}
        publishPending={false}
        selectedBlockLabel="Block 1"
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Warnings (2)" }));

    expect(onOpenDraftIssues).toHaveBeenCalledTimes(1);
  });

  it("shows unchanged blocked rows in the blocked bucket", () => {
    const preview = buildPreview();
    updatePublishPreview(preview, {
      blocker_count: 1,
      hard_blocked_count: 1,
      impact_rows: [
        buildPublishImpactRow({
          case_id: "CASE002",
          case_uuid: "case-uuid-2",
          case_display_name: "CASE002 · Completed",
          change_type: "unchanged",
          current_assignee_display_name: "Jordan Patel",
          current_assignee_user_id: "user-1",
          force_release_required: false,
          planned_assignee_display_name: "Jordan Patel",
          planned_assignee_user_id: "user-1",
          role: "B",
          task_id: "task-2",
          task_key: "anes_b_evaluation",
          task_uuid: "task-uuid-2",
          apply_policy: "blocked",
          policy_reason_code: "task_locked_or_submitted",
          requires_confirmation: false,
          will_queue: false,
          will_publish: false,
        }),
      ],
      issues: [
        buildPublishIssue({
          code: "locked_or_submitted_rows",
          detail: "Completed rows cannot be replaced.",
          severity: "blocker",
          row_scoped: true,
        }),
      ],
      publish_gate_status: "blocked",
      publishable_count: 0,
      queued_count: 0,
      queued_without_confirmation_count: 0,
    });

    render(
      <PlannerReviewPanel
        focusRequestKey={0}
        onConfirmPublish={vi.fn()}
        onDismiss={vi.fn()}
        onOpen={vi.fn()}
        open
        onRetrySync={vi.fn()}
        preview={preview}
        publishPending={false}
        selectedBlockLabel="Block 1"
      />,
    );

    expect(screen.getByRole("heading", { name: "Blocked rows" })).toBeInTheDocument();
    expect(screen.getByText("CASE002 · Anes-B")).toBeInTheDocument();
    expect(screen.getByText("Completed or submitted task")).toBeInTheDocument();
    expect(screen.queryByText("task_locked_or_submitted")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Apply Plan" })).toBeDisabled();
  });

  it("disables publish and shows the Anes-A intake lifecycle blocker", () => {
    const preview = buildPreview();
    const onConfirmPublish = vi.fn();
    updatePublishPreview(preview, {
      blocker_count: 1,
      global_blocker_count: 1,
      global_blocker_codes: ["anes_a_intake_open"],
      has_global_blockers: true,
      issues: [
        buildPublishIssue({
          code: "anes_a_intake_open",
          detail: "Assignment Plan publish is available only after Anes-A intake is closed.",
          severity: "blocker",
          title: "Anes-A intake is open",
        }),
      ],
      publish_gate_status: "blocked",
    });

    render(
      <PlannerReviewPanel
        focusRequestKey={0}
        onConfirmPublish={onConfirmPublish}
        onDismiss={vi.fn()}
        onOpen={vi.fn()}
        open
        onRetrySync={vi.fn()}
        preview={preview}
        publishPending={false}
        selectedBlockLabel="Block 1"
      />,
    );

    const applyButton = screen.getByRole("button", { name: "Apply Plan" });
    expect(applyButton).toBeDisabled();
    expect(
      screen.getByText("Assignment Plan publish is available only after Anes-A intake is closed."),
    ).toBeInTheDocument();

    fireEvent.click(applyButton);

    expect(onConfirmPublish).not.toHaveBeenCalled();
  });

  it("tracks checkbox selection by force release confirmation key", () => {
    const preview = buildPreview();
    const onConfirmPublish = vi.fn();
    updatePublishPreview(preview, {
      confirmation_required_count: 1,
      force_release_required_count: 1,
      force_release_required_confirmation_keys: ["case-uuid-1:anes_b_evaluation:user-1"],
      impact_rows: [
        buildPublishImpactRow({
          case_id: "CASE001",
          case_uuid: "case-uuid-1",
          case_display_name: "CASE001 · Example",
          change_type: "reassign",
          current_assignee_display_name: "Jordan Patel",
          current_assignee_user_id: "user-1",
          force_release_confirmation_key: "case-uuid-1:anes_b_evaluation:user-1",
          force_release_required: true,
          planned_assignee_display_name: "Avery Chen",
          planned_assignee_user_id: "user-2",
          role: "B",
          task_id: "task-1",
          task_key: "anes_b_evaluation",
          task_uuid: "task-uuid-1",
          apply_policy: "publish_with_confirmation",
          policy_reason_code: "started_work_confirmation_required",
          requires_confirmation: true,
          will_queue: true,
          will_publish: false,
        }),
      ],
      publish_gate_status: "requires_confirmation",
      publishable_count: 0,
      warning_count: 1,
    });

    render(
      <PlannerReviewPanel
        focusRequestKey={0}
        onConfirmPublish={onConfirmPublish}
        onDismiss={vi.fn()}
        onOpen={vi.fn()}
        open
        onRetrySync={vi.fn()}
        preview={preview}
        publishPending={false}
        selectedBlockLabel="Block 1"
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /CASE001.*Unconfirmed/i }));
    expect(screen.getByRole("button", { name: /CASE001.*Confirmed/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Apply Plan" }));

    expect(onConfirmPublish).toHaveBeenCalledWith(["case-uuid-1:anes_b_evaluation:user-1"]);
  });

  it("renders started-work confirmation toggles only for backend-required confirmation keys", () => {
    const preview = buildPreview();
    const onConfirmPublish = vi.fn();
    updatePublishPreview(preview, {
      confirmation_required_count: 2,
      force_release_required_count: 1,
      force_release_required_confirmation_keys: ["case-uuid-1:anes_b_evaluation:user-1"],
      impact_rows: [
        buildPublishImpactRow({
          case_id: "CASE001",
          case_uuid: "case-uuid-1",
          case_display_name: "CASE001 · Example",
          change_type: "reassign",
          current_assignee_display_name: "Jordan Patel",
          current_assignee_user_id: "user-1",
          force_release_confirmation_key: "case-uuid-1:anes_b_evaluation:user-1",
          force_release_required: true,
          planned_assignee_display_name: "Avery Chen",
          planned_assignee_user_id: "user-2",
          role: "B",
          task_id: "task-1",
          task_key: "anes_b_evaluation",
          task_uuid: "task-uuid-1",
          apply_policy: "publish_with_confirmation",
          policy_reason_code: "started_work_confirmation_required",
          requires_confirmation: true,
          will_queue: true,
          will_publish: false,
        }),
        buildPublishImpactRow({
          case_id: "CASE002",
          case_uuid: "case-uuid-2",
          case_display_name: "CASE002 · Example",
          change_type: "reassign",
          current_assignee_display_name: "Morgan Lee",
          current_assignee_user_id: "user-3",
          force_release_confirmation_key: "case-uuid-2:anes_b_evaluation:user-3",
          force_release_required: true,
          planned_assignee_display_name: "Avery Chen",
          planned_assignee_user_id: "user-2",
          role: "B",
          task_id: "task-2",
          task_key: "anes_b_evaluation",
          task_uuid: "task-uuid-2",
          apply_policy: "publish_with_confirmation",
          policy_reason_code: "started_work_confirmation_required",
          requires_confirmation: true,
          will_queue: true,
          will_publish: false,
        }),
      ],
      publish_gate_status: "requires_confirmation",
      publishable_count: 0,
      warning_count: 1,
    });

    render(
      <PlannerReviewPanel
        focusRequestKey={0}
        onConfirmPublish={onConfirmPublish}
        onDismiss={vi.fn()}
        onOpen={vi.fn()}
        open
        onRetrySync={vi.fn()}
        preview={preview}
        publishPending={false}
        selectedBlockLabel="Block 1"
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /CASE001.*Unconfirmed/i }));
    expect(screen.getByRole("button", { name: /CASE001.*Confirmed/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /CASE002.*Unconfirmed/i })).not.toBeInTheDocument();
    expect(screen.getByText(/CASE002/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Apply Plan" }));

    expect(onConfirmPublish).toHaveBeenCalledWith(["case-uuid-1:anes_b_evaluation:user-1"]);
  });

  it("defensively does not derive force release checkboxes from row keys missing from the preview gate", () => {
    const preview = buildPreview();
    const onConfirmPublish = vi.fn();
    updatePublishPreview(preview, {
      confirmation_required_count: 1,
      force_release_required_count: 0,
      force_release_required_confirmation_keys: [],
      impact_rows: [
        buildPublishImpactRow({
          case_id: "CASE001",
          case_uuid: "case-uuid-1",
          case_display_name: "CASE001 · Example",
          change_type: "reassign",
          current_assignee_display_name: "Jordan Patel",
          current_assignee_user_id: "user-1",
          force_release_confirmation_key: "case-uuid-1:anes_b_evaluation:user-1",
          force_release_required: true,
          planned_assignee_display_name: "Avery Chen",
          planned_assignee_user_id: "user-2",
          role: "B",
          task_id: "task-1",
          task_key: "anes_b_evaluation",
          task_uuid: "task-uuid-1",
          apply_policy: "publish_with_confirmation",
          policy_reason_code: "started_work_confirmation_required",
          requires_confirmation: true,
          will_queue: true,
          will_publish: false,
        }),
      ],
      publish_gate_status: "requires_confirmation",
      publishable_count: 0,
      warning_count: 1,
    });

    render(
      <PlannerReviewPanel
        focusRequestKey={0}
        onConfirmPublish={onConfirmPublish}
        onDismiss={vi.fn()}
        onOpen={vi.fn()}
        open
        onRetrySync={vi.fn()}
        preview={preview}
        publishPending={false}
        selectedBlockLabel="Block 1"
      />,
    );

    expect(screen.queryByRole("button", { name: /CASE001.*Unconfirmed/i })).not.toBeInTheDocument();
    expect(screen.getByText(/CASE001/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Apply Plan" }));

    expect(onConfirmPublish).toHaveBeenCalledWith([]);
  });

  it("keeps apply enabled when display blocker counts exist but the backend gate is ready", () => {
    const preview = buildPreview();
    const onConfirmPublish = vi.fn();
    updatePublishPreview(preview, {
      blocker_count: 2,
      global_blocker_count: 1,
      hard_blocked_count: 1,
      has_global_blockers: true,
      publish_gate_status: "ready",
    });

    render(
      <PlannerReviewPanel
        focusRequestKey={0}
        onConfirmPublish={onConfirmPublish}
        onDismiss={vi.fn()}
        onOpen={vi.fn()}
        open
        onRetrySync={vi.fn()}
        preview={preview}
        publishPending={false}
        selectedBlockLabel="Block 1"
      />,
    );

    const applyButton = screen.getByRole("button", { name: "Apply Plan" });
    expect(applyButton).toBeEnabled();

    fireEvent.click(applyButton);

    expect(onConfirmPublish).toHaveBeenCalledWith([]);
  });
});
