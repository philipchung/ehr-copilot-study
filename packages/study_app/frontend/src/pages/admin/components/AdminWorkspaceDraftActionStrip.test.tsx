import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { AdminAssignmentPlan } from "../../../api/admin";
import { AdminWorkspaceDraftActionStrip } from "./AdminWorkspaceDraftActionStrip";

function buildPreview(options?: {
  publishStatus?: "ready" | "warnings" | "blocked" | "requires_confirmation" | "partial";
  unsaved?: boolean;
}): AdminAssignmentPlan {
  const selectedVersionId = "accepted-version-3";
  const basePlannedAssignments = {
    "case-1": {
      anes_b_evaluation: "user-b",
    },
  };
  const draftPlannedAssignments = options?.unsaved
    ? {
        "case-1": {
          anes_b_evaluation: "user-c",
        },
      }
    : basePlannedAssignments;

  const issues =
    options?.publishStatus === "warnings"
      ? [
          {
            code: "ineligible_reviewer_rows",
            severity: "warning",
            title: "Planned reviewers are no longer eligible",
            detail: "Planned reviewer is no longer eligible and will remain queued.",
            action_label: "Show affected tasks",
            affected_case_ids: ["CASE401"],
            affected_task_ids: ["TASK-401"],
            affected_roles: ["D"],
            affected_rows: [
              {
                case_id: "CASE401",
                case_uuid: "case-uuid-401",
                current_assignment_decision_id: null,
                force_release_confirmation_key: null,
                role: "D",
                task_key: "anes_d_evaluation",
                task_id: "TASK-401",
                task_uuid: "task-uuid-401",
              },
            ],
            row_scoped: true,
          },
        ]
      : options?.publishStatus === "blocked"
        ? [
            {
              code: "unassignable_evaluator_rows",
              severity: "blocker",
              title: "Unassignable evaluator rows",
              detail: "Resolve unassignable evaluator rows before publishing this version.",
              action_label: "Show affected tasks",
              affected_case_ids: ["CASE001"],
              affected_task_ids: ["TASK-1"],
              affected_roles: ["B"],
              affected_rows: [],
              row_scoped: true,
            },
          ]
        : [];

  return {
    accepted_versions: [
      {
        accepted_at: "2026-03-30T19:30:00Z",
        accepted_by_display_name: "Admin User",
        accepted_by_user_id: "admin-1",
        base_accepted_version_id: "accepted-version-2",
        block_id: "block-2",
        exclusions_json: {},
        planner_inputs_json: {},
        id: selectedVersionId,
        is_live: false,
        is_stale: false,
        planned_assignments_json: basePlannedAssignments,
        published_at: null,
        published_by_display_name: null,
        published_by_user_id: null,
        source_block_updated_at: null,
        source_preview_generated_at: "2026-03-30T19:29:00Z",
        source_preview_snapshot_id: "snapshot-1",
        version_number: 3,
      } as never,
    ],
    block: {} as never,
    working_draft: {
      base_accepted_version_id: selectedVersionId,
      block_id: "block-2",
      exclusions_json: {},
      planner_inputs_json: {},
      generated_at: "2026-03-30T19:47:07Z",
      generated_by_display_name: "Admin User",
      generated_by_user_id: "admin-1",
      id: "draft-1",
      is_current_with_preview: true,
      planned_assignments_json: draftPlannedAssignments,
      source_block_updated_at: null,
      source_preview_generated_at: "2026-03-30T19:47:07Z",
      source_preview_snapshot_id: "snapshot-1",
    } as never,
    live_version: {
      accepted_at: "2026-03-30T19:10:00Z",
      accepted_by_display_name: "Admin User",
      accepted_by_user_id: "admin-1",
      base_accepted_version_id: null,
      block_id: "block-2",
      exclusions_json: {},
      planner_inputs_json: {},
      id: "accepted-version-1",
      is_live: true,
      is_stale: false,
      planned_assignments_json: basePlannedAssignments,
      published_at: "2026-03-30T19:12:00Z",
      published_by_display_name: "Admin User",
      published_by_user_id: "admin-1",
      source_block_updated_at: null,
      source_preview_generated_at: "2026-03-30T19:10:00Z",
      source_preview_snapshot_id: "snapshot-0",
      version_number: 1,
    } as never,
    preview: null,
    publish_preview: {
      accepted_version_id: selectedVersionId,
      accepted_version_number: 3,
      assign_count: 0,
      blocker_count: issues.filter((issue) => issue.severity === "blocker").length,
      blockers: issues
        .filter((issue) => issue.severity === "blocker")
        .map((issue) => issue.detail),
      change_count: 0,
      confirmation_required_count: options?.publishStatus === "requires_confirmation" ? 1 : 0,
      force_release_required_count: 0,
      force_release_required_task_ids: [],
      global_blocker_codes: [],
      global_blocker_count: 0,
      has_global_blockers: false,
      has_changes: false,
      impact_rows: [],
      issues,
      live_version_id: "accepted-version-1",
      live_version_number: 1,
      publish_gate_status:
        options?.publishStatus === "blocked"
          ? "blocked"
          : options?.publishStatus === "requires_confirmation"
            ? "requires_confirmation"
            : options?.publishStatus === "partial"
              ? "partially_publishable"
              : "ready",
      publishable_count: 0,
      queued_count: options?.publishStatus === "partial" ? 1 : 0,
      queued_without_confirmation_count: options?.publishStatus === "partial" ? 1 : 0,
      reassign_count: 0,
      release_count: 0,
      unassignable_count: 0,
      hard_blocked_count: 0,
      unchanged_count: 6,
      warning_count: issues.filter((issue) => issue.severity === "warning").length,
      warnings: issues
        .filter((issue) => issue.severity === "warning")
        .map((issue) => issue.detail),
    } as never,
    selected_accepted_version: {
      accepted_at: "2026-03-30T19:30:00Z",
      accepted_by_display_name: "Admin User",
      accepted_by_user_id: "admin-1",
      base_accepted_version_id: "accepted-version-2",
      block_id: "block-2",
      exclusions_json: {},
      id: selectedVersionId,
      is_live: false,
      is_stale: false,
      planned_assignments_json: basePlannedAssignments,
      published_at: null,
      published_by_display_name: null,
      published_by_user_id: null,
      source_block_updated_at: null,
      source_preview_generated_at: "2026-03-30T19:29:00Z",
      source_preview_snapshot_id: "snapshot-1",
      version_number: 3,
    } as never,
    task_rows: [],
    context: {
      accepted_version_id: selectedVersionId,
      block_id: "block-2",
      mode: "preview",
      plan_selection: "working_draft",
      preview_source: "working_draft",
      workspace: "planner",
    },
    initialized: true,
  } as AdminAssignmentPlan;
}

describe("AdminWorkspaceDraftActionStrip", () => {

  it("renders a dense two-row command bar with unified button variants", () => {
    const { container } = render(
      <AdminWorkspaceDraftActionStrip
        onOpenDraftIssues={vi.fn()}
        onRecomputePreview={vi.fn()}
        onSelectAssignmentPlan={vi.fn()}
        onOpenPlannerReview={vi.fn()}
        preview={buildPreview()}
        publishPending={false}
        recomputePending={false}
        search={{ block_id: "block-2", accepted_version_id: "accepted-version-3" } as never}
      />,
    );

    expect(screen.getByTestId("draft-command-summary-row")).toBeInTheDocument();
    expect(screen.getByTestId("draft-command-actions-row")).toBeInTheDocument();
    expect(within(container).queryByText(/Planner Draft is editable\./)).not.toBeInTheDocument();
    expect(screen.queryByText("Publish warnings")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Draft command bar help")).not.toBeInTheDocument();

    expect(screen.getByTestId("draft-publish-status-chip")).toHaveTextContent("Ready");
    expect(screen.getByText("Live Plan v1")).toBeInTheDocument();
    expect(screen.queryByText("Planner Draft")).not.toBeInTheDocument();
    expect(screen.queryByText(/Updated /)).not.toBeInTheDocument();
    expect(screen.queryByText("Selected Snapshot v3")).not.toBeInTheDocument();

    const recomputePlanButton = screen.getByRole("button", { name: "Recompute Assignment Plan" });
    const publishButton = screen.getByRole("button", {
      name: "Review and Apply",
    });

    expect(recomputePlanButton).toHaveTextContent("Recompute");
    expect(recomputePlanButton.className).toContain("action-button--outline");
    expect(recomputePlanButton.className).toContain("action-button--dense");
    expect(
      screen.queryByRole("button", { name: "Save Planner Draft as Snapshot" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reset Planner Draft" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Restore Selected Snapshot as Planner Draft" }),
    ).not.toBeInTheDocument();
    expect(publishButton).toHaveTextContent("Review & Apply");
    expect(publishButton.className).toContain("action-button--primary");

    const versionSelect = screen.getByRole("combobox", {
      name: "Saved assignment plan",
    });
    expect(versionSelect).toBeVisible();
    expect(within(versionSelect).getByRole("option", { name: "Current working draft" })).toBeVisible();
    expect(within(versionSelect).getByRole("option", { name: "Latest saved plan" })).toBeVisible();
    expect(within(versionSelect).getByRole("option", { name: /v3 · Saved/i })).toBeVisible();
  });

  it("distinguishes current working draft from latest saved plan in selector state", () => {
    const onSelectAssignmentPlan = vi.fn();
    render(
      <AdminWorkspaceDraftActionStrip
        onOpenDraftIssues={vi.fn()}
        onRecomputePreview={vi.fn()}
        onSelectAssignmentPlan={onSelectAssignmentPlan}
        onOpenPlannerReview={vi.fn()}
        preview={buildPreview()}
        publishPending={false}
        recomputePending={false}
        search={{
          block_id: "block-2",
          plan_selection: "working_draft",
        } as never}
      />,
    );

    const versionSelect = screen.getByRole("combobox", {
      name: "Saved assignment plan",
    });
    expect(versionSelect).toHaveValue("__working_draft__");

    fireEvent.change(versionSelect, { target: { value: "__latest_saved__" } });
    expect(onSelectAssignmentPlan).toHaveBeenCalledWith({
      planSelection: "latest_saved",
    });

    fireEvent.change(versionSelect, { target: { value: "accepted-version-3" } });
    expect(onSelectAssignmentPlan).toHaveBeenCalledWith({
      acceptedVersionId: "accepted-version-3",
      planSelection: "accepted_version",
    });
  });

  it("disables Review and Apply when the backend publish gate is blocked", () => {
    const onOpenDraftIssues = vi.fn();
    const onOpenPlannerReview = vi.fn();

    render(
      <AdminWorkspaceDraftActionStrip
        onOpenDraftIssues={onOpenDraftIssues}
        onRecomputePreview={vi.fn()}
        onSelectAssignmentPlan={vi.fn()}
        onOpenPlannerReview={onOpenPlannerReview}
        preview={buildPreview({ publishStatus: "blocked" })}
        publishPending={false}
        recomputePending={false}
        search={{ block_id: "block-2", accepted_version_id: "accepted-version-3" } as never}
      />,
    );

    expect(screen.getByRole("button", { name: "Review and Apply" })).toBeDisabled();
    expect(screen.getByTestId("draft-publish-status-chip")).toHaveTextContent("Blocked (1)");

    screen.getByRole("button", { name: "Blocked (1)" }).click();

    expect(onOpenDraftIssues).toHaveBeenCalledTimes(1);
    expect(onOpenPlannerReview).not.toHaveBeenCalled();
  });

  it("keeps recompute available but disables review actions when preview actions are not ready", () => {
    const onRecomputePreview = vi.fn();
    const onOpenPlannerReview = vi.fn();

    render(
      <AdminWorkspaceDraftActionStrip
        onOpenDraftIssues={vi.fn()}
        onRecomputePreview={onRecomputePreview}
        onSelectAssignmentPlan={vi.fn()}
        onOpenPlannerReview={onOpenPlannerReview}
        preview={buildPreview({ publishStatus: "warnings" })}
        previewActionsEnabled={false}
        publishPending={false}
        recomputePending={false}
        search={{ block_id: "block-2", accepted_version_id: "accepted-version-3" } as never}
      />,
    );

    const recomputePlanButton = screen.getByRole("button", { name: "Recompute Assignment Plan" });
    expect(recomputePlanButton).toBeEnabled();
    fireEvent.click(recomputePlanButton);
    expect(onRecomputePreview).toHaveBeenCalledTimes(1);

    expect(screen.getByRole("button", { name: "Review and Apply" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Warnings (1)" })).not.toBeInTheDocument();
    expect(screen.getByTestId("draft-publish-status-chip")).toHaveTextContent("Warnings (1)");
    expect(onOpenPlannerReview).not.toHaveBeenCalled();
  });

  it("shows the warning status chip when the working draft diverges", () => {
    const onOpenDraftIssues = vi.fn();
    render(
      <AdminWorkspaceDraftActionStrip
        onOpenDraftIssues={onOpenDraftIssues}
        onRecomputePreview={vi.fn()}
        onSelectAssignmentPlan={vi.fn()}
        onOpenPlannerReview={vi.fn()}
        preview={buildPreview({ publishStatus: "warnings", unsaved: true })}
        publishPending={false}
        recomputePending={false}
        search={{ block_id: "block-2", accepted_version_id: "accepted-version-3" } as never}
      />,
    );

    screen.getByRole("button", { name: "Warnings (1)" }).click();
    expect(onOpenDraftIssues).toHaveBeenCalledTimes(1);
  });

  it("routes publish-status clicks to publish review when blocker or warning details are summary-only", () => {
    const onOpenDraftIssues = vi.fn();
    const onOpenPlannerReview = vi.fn();
    const preview = buildPreview({ publishStatus: "warnings" });
    preview.publish_preview = {
      ...preview.publish_preview,
      issues: [],
      warning_count: 1,
      warnings: ["Planned reviewer is no longer eligible and will remain queued."],
    } as never;

    render(
      <AdminWorkspaceDraftActionStrip
        onOpenDraftIssues={onOpenDraftIssues}
        onRecomputePreview={vi.fn()}
        onSelectAssignmentPlan={vi.fn()}
        onOpenPlannerReview={onOpenPlannerReview}
        preview={preview}
        publishPending={false}
        recomputePending={false}
        search={{ block_id: "block-2", accepted_version_id: "accepted-version-3" } as never}
      />,
    );

    screen.getByRole("button", { name: "Warnings (1)" }).click();

    expect(onOpenDraftIssues).not.toHaveBeenCalled();
    expect(onOpenPlannerReview).toHaveBeenCalledTimes(1);
  });

  it("shows blocker counts on the status chip", () => {
    render(
      <AdminWorkspaceDraftActionStrip
        onOpenDraftIssues={vi.fn()}
        onRecomputePreview={vi.fn()}
        onSelectAssignmentPlan={vi.fn()}
        onOpenPlannerReview={vi.fn()}
        preview={buildPreview({ publishStatus: "blocked" })}
        publishPending={false}
        recomputePending={false}
        search={{ block_id: "block-2", accepted_version_id: "accepted-version-3" } as never}
      />,
    );

    expect(screen.getByRole("button", { name: "Blocked (1)" })).toBeInTheDocument();
  });

  it("opens review from the confirmation status chip", () => {
    const onOpenPlannerReview = vi.fn();

    render(
      <AdminWorkspaceDraftActionStrip
        onOpenDraftIssues={vi.fn()}
        onRecomputePreview={vi.fn()}
        onSelectAssignmentPlan={vi.fn()}
        onOpenPlannerReview={onOpenPlannerReview}
        preview={buildPreview({ publishStatus: "requires_confirmation" })}
        publishPending={false}
        recomputePending={false}
        search={{ block_id: "block-2", accepted_version_id: "accepted-version-3" } as never}
      />,
    );

    screen.getByRole("button", { name: "Confirm (1)" }).click();

    expect(onOpenPlannerReview).toHaveBeenCalledTimes(1);
  });

  it("opens planner review for confirmation status even when issue details exist", () => {
    const onOpenDraftIssues = vi.fn();
    const onOpenPlannerReview = vi.fn();
    const preview = buildPreview({ publishStatus: "requires_confirmation" });
    preview.publish_preview = {
      ...preview.publish_preview,
      issues: [
        {
          code: "force_release_confirmation_required",
          severity: "warning",
          title: "Started live tasks need confirmation",
          detail: "Started live tasks need confirmation before force release.",
          action_label: "Show affected tasks",
          affected_case_ids: ["CASE101"],
          affected_task_ids: ["TASK-101"],
          affected_roles: ["B"],
          affected_rows: [
            {
              case_id: "CASE101",
              case_uuid: "case-uuid-101",
              current_assignment_decision_id: "decision-101",
              force_release_confirmation_key: "force-release-101",
              role: "B",
              task_key: "anes_b_evaluation",
              task_id: "TASK-101",
              task_uuid: "task-uuid-101",
            },
          ],
          row_scoped: true,
        },
      ],
      warning_count: 1,
      warnings: ["Started live tasks need confirmation before force release."],
    } as never;

    render(
      <AdminWorkspaceDraftActionStrip
        onOpenDraftIssues={onOpenDraftIssues}
        onRecomputePreview={vi.fn()}
        onSelectAssignmentPlan={vi.fn()}
        onOpenPlannerReview={onOpenPlannerReview}
        preview={preview}
        publishPending={false}
        recomputePending={false}
        search={{ block_id: "block-2", accepted_version_id: "accepted-version-3" } as never}
      />,
    );

    screen.getByRole("button", { name: "Confirm (1)" }).click();

    expect(onOpenDraftIssues).not.toHaveBeenCalled();
    expect(onOpenPlannerReview).toHaveBeenCalledTimes(1);
  });

  it("surfaces partial status from row-level apply policies when summary warnings lag", () => {
    const onOpenPlannerReview = vi.fn();
    const preview = buildPreview();
    preview.publish_preview = {
      ...preview.publish_preview,
      publish_gate_status: "partially_publishable",
      warning_count: 0,
      warnings: [],
      issues: [],
      queued_count: 1,
      queued_without_confirmation_count: 1,
      impact_rows: [
        {
          case_id: "CASE401",
          case_uuid: "case-uuid-401",
          case_display_name: "CASE401 · Example",
          role: "D",
          task_key: "anes_d_evaluation",
          task_id: "TASK-401",
          task_uuid: "task-uuid-401",
          current_assignee_user_id: null,
          current_assignee_display_name: null,
          planned_assignee_user_id: null,
          planned_assignee_display_name: null,
          change_type: "no_evaluator_available",
          force_release_required: false,
          apply_policy: "queue",
        } as never,
      ],
    } as never;

    render(
      <AdminWorkspaceDraftActionStrip
        onOpenDraftIssues={vi.fn()}
        onRecomputePreview={vi.fn()}
        onSelectAssignmentPlan={vi.fn()}
        onOpenPlannerReview={onOpenPlannerReview}
        preview={preview}
        publishPending={false}
        recomputePending={false}
        search={{ block_id: "block-2", accepted_version_id: "accepted-version-3" } as never}
      />,
    );

    screen.getByRole("button", { name: "Partial (1)" }).click();

    expect(onOpenPlannerReview).toHaveBeenCalledTimes(1);
  });

  it("opens planner review for partial status even when issue details exist", () => {
    const onOpenDraftIssues = vi.fn();
    const onOpenPlannerReview = vi.fn();
    const preview = buildPreview({ publishStatus: "partial" });
    preview.publish_preview = {
      ...preview.publish_preview,
      issues: [
        {
          code: "ineligible_reviewer_rows",
          severity: "warning",
          title: "Planned reviewers are no longer eligible",
          detail: "Planned reviewer is no longer eligible and will remain queued.",
          action_label: "Show affected tasks",
          affected_case_ids: ["CASE401"],
          affected_task_ids: ["TASK-401"],
          affected_roles: ["D"],
          affected_rows: [
            {
              case_id: "CASE401",
              case_uuid: "case-uuid-401",
              current_assignment_decision_id: null,
              force_release_confirmation_key: null,
              role: "D",
              task_key: "anes_d_evaluation",
              task_id: "TASK-401",
              task_uuid: "task-uuid-401",
            },
          ],
          row_scoped: true,
        },
      ],
      warning_count: 1,
      warnings: ["Planned reviewer is no longer eligible and will remain queued."],
    } as never;

    render(
      <AdminWorkspaceDraftActionStrip
        onOpenDraftIssues={onOpenDraftIssues}
        onRecomputePreview={vi.fn()}
        onSelectAssignmentPlan={vi.fn()}
        onOpenPlannerReview={onOpenPlannerReview}
        preview={preview}
        publishPending={false}
        recomputePending={false}
        search={{ block_id: "block-2", accepted_version_id: "accepted-version-3" } as never}
      />,
    );

    screen.getByRole("button", { name: "Partial (1)" }).click();

    expect(onOpenDraftIssues).not.toHaveBeenCalled();
    expect(onOpenPlannerReview).toHaveBeenCalledTimes(1);
  });

  it("keeps ready gate status non-interactive when stale blocker counts are present", () => {
    const preview = buildPreview();
    preview.publish_preview = {
      ...preview.publish_preview,
      blocker_count: 1,
      blockers: ["Stale detail from an older preview."],
      issues: [],
      publish_gate_status: "ready",
      warning_count: 0,
      warnings: [],
    } as never;

    render(
      <AdminWorkspaceDraftActionStrip
        onOpenDraftIssues={vi.fn()}
        onRecomputePreview={vi.fn()}
        onSelectAssignmentPlan={vi.fn()}
        onOpenPlannerReview={vi.fn()}
        preview={preview}
        publishPending={false}
        recomputePending={false}
        search={{ block_id: "block-2", accepted_version_id: "accepted-version-3" } as never}
      />,
    );

    expect(screen.getByTestId("draft-publish-status-chip")).toHaveTextContent("Ready");
    expect(screen.queryByRole("button", { name: "Ready" })).not.toBeInTheDocument();
  });

  it("opens review from the top CTA when the gate is fully clean", () => {
    const onOpenPlannerReview = vi.fn();

    render(
      <AdminWorkspaceDraftActionStrip
        onOpenDraftIssues={vi.fn()}
        onRecomputePreview={vi.fn()}
        onSelectAssignmentPlan={vi.fn()}
        onOpenPlannerReview={onOpenPlannerReview}
        preview={buildPreview()}
        publishPending={false}
        recomputePending={false}
        search={{ block_id: "block-2", accepted_version_id: "accepted-version-3" } as never}
      />,
    );

    screen.getByRole("button", { name: "Review and Apply" }).click();

    expect(onOpenPlannerReview).toHaveBeenCalledTimes(1);
  });

  it("opens review from the top CTA when the publish gate needs review", () => {
    const onOpenPlannerReview = vi.fn();

    render(
      <AdminWorkspaceDraftActionStrip
        onOpenDraftIssues={vi.fn()}
        onRecomputePreview={vi.fn()}
        onSelectAssignmentPlan={vi.fn()}
        onOpenPlannerReview={onOpenPlannerReview}
        preview={buildPreview({ publishStatus: "warnings" })}
        publishPending={false}
        recomputePending={false}
        search={{ block_id: "block-2", accepted_version_id: "accepted-version-3" } as never}
      />,
    );

    screen.getByRole("button", { name: "Review and Apply" }).click();

    expect(onOpenPlannerReview).toHaveBeenCalledTimes(1);
  });
});
