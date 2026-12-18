import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { AdminAssignmentPlan } from "../../../api/admin";
import { TaskWorkspaceDraftIssuesModal } from "./TaskWorkspaceDraftIssuesModal";

function buildPreview(): AdminAssignmentPlan {
  return {
    accepted_versions: [],
    block: {} as never,
    working_draft: {
      generated_at: "2026-03-30T21:11:58Z",
    } as never,
    live_version: {
      version_number: 1,
    } as never,
    preview: null,
    publish_preview: {
      accepted_version_id: "accepted-version-3",
      accepted_version_number: 3,
      blocker_count: 1,
      warning_count: 1,
      blockers: ["Resolve unassignable evaluator rows before publishing this version."],
      warnings: ["Selected accepted version predates the latest block inputs."],
      issues: [
        {
          code: "unassignable_evaluator_rows",
          severity: "blocker",
          title: "Unassignable evaluator rows",
          detail: "Resolve unassignable evaluator rows before publishing this version.",
          action_label: "Show affected tasks",
          affected_case_ids: ["CASE002"],
          affected_task_ids: ["TASK-2"],
          affected_roles: ["C"],
          affected_rows: [
            {
              case_id: "CASE002",
              case_uuid: "case-uuid-2",
              current_assignment_decision_id: null,
              force_release_confirmation_key: null,
              role: "C",
              task_key: "anes_c_evaluation",
              task_id: "TASK-2",
              task_uuid: "task-uuid-2",
            },
          ],
          row_scoped: true,
        },
        {
          code: "stale_accepted_version",
          severity: "warning",
          title: "Accepted version is stale",
          detail: "Selected accepted version predates the latest block inputs.",
          action_label: "Recompute Assignments",
          affected_case_ids: [],
          affected_task_ids: [],
          affected_roles: [],
          affected_rows: [],
          row_scoped: false,
        },
      ],
    } as never,
    selected_accepted_version: {
      id: "accepted-version-3",
      version_number: 3,
    } as never,
    task_rows: [],
    context: {
      accepted_version_id: "accepted-version-3",
      block_id: "block-2",
      mode: "preview",
      plan_selection: "working_draft",
      preview_source: "working_draft",
      workspace: "planner",
    },
    initialized: true,
  } as AdminAssignmentPlan;
}

describe("TaskWorkspaceDraftIssuesModal", () => {

  it("renders grouped structured issues and routes per-issue actions", async () => {
    const onClose = vi.fn();
    const onOpenPublishReview = vi.fn();
    const onRecomputeAssignments = vi.fn();
    const onShowAffectedTasks = vi.fn();

    render(
      <TaskWorkspaceDraftIssuesModal
        onClose={onClose}
        onOpenPublishReview={onOpenPublishReview}
        onRecomputeAssignments={onRecomputeAssignments}
        onShowAffectedTasks={onShowAffectedTasks}
        preview={buildPreview()}
        selectedBlockLabel="Block 2"
      />,
    );

    expect(screen.getByRole("dialog", { name: "Assignment Plan Issues" })).toBeVisible();
    expect(screen.getByTestId("draft-issue-card-unassignable_evaluator_rows")).toBeVisible();
    expect(screen.getByTestId("draft-issue-card-stale_accepted_version")).toBeVisible();
    expect(screen.getByRole("heading", { name: "Warnings" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Blockers" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Show affected tasks/i }));
    expect(onShowAffectedTasks).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Recompute Assignments" }));
    expect(onRecomputeAssignments).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getAllByRole("button", { name: /Open Plan Review/i })[0]!);
    expect(onOpenPublishReview).toHaveBeenCalledTimes(1);
  });

  it("falls back to publish review when summary counts exist without structured issues", () => {
    const preview = buildPreview();
    preview.publish_preview = {
      ...preview.publish_preview,
      issues: [],
    } as never;
    const onOpenPublishReview = vi.fn();

    render(
      <TaskWorkspaceDraftIssuesModal
        onClose={vi.fn()}
        onOpenPublishReview={onOpenPublishReview}
        onRecomputeAssignments={vi.fn()}
        onShowAffectedTasks={vi.fn()}
        preview={preview}
        selectedBlockLabel="Block 2"
      />,
    );

    expect(
      screen.getByText(/Detailed assignment plan issues are unavailable for this view/i),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Open Plan Review" }));
    expect(onOpenPublishReview).toHaveBeenCalledTimes(1);
  });
});
