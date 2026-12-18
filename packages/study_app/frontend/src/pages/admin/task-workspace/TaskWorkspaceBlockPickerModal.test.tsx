import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import type { BlockSummary } from "../../../api/admin";
import { TaskWorkspaceBlockPickerModal } from "./TaskWorkspaceBlockPickerModal";

vi.mock("../../../components/common/Modal", () => ({
  Modal: (props: { children?: ReactNode; title: string }) => (
    <section>
      <h1>{props.title}</h1>
      {props.children}
    </section>
  ),
}));

vi.mock("../../../components/common/PageScaffold", () => ({
  InlineHelpLabel: (props: { label: ReactNode }) => <>{props.label}</>,
}));

function makeBlock(overrides: Partial<BlockSummary>): BlockSummary {
  return {
    accepted_version_count: 0,
    block_id: "block-1",
    close_grace_minutes: 30,
    default_view_mode: "live",
    display_label: "Block 1",
    draft_view_available: false,
    end_at: "2030-03-08T23:59:00Z",
    has_unpublished_accepted_version: false,
    id: "block-uuid-1",
    intake_enabled: false,
    latest_accepted_at: null,
    live_admin_action_counts: {
      assignment_concern_escalated: 0,
      needs_reassignment: 0,
      protocol_deviation: 0,
    },
    live_admin_intervention_count: 0,
    live_version_published_at: null,
    live_view_available: true,
    phase: "phase_1_active",
    preview_finalized_case_count: 0,
    preview_generated_at: null,
    preview_is_stale: false,
    preview_source_block_updated_at: null,
    preview_unassignable_count: 0,
    preview_warning_count: 0,
    start_at: "2030-03-02T00:00:00Z",
    ...overrides,
  } as BlockSummary;
}

describe("TaskWorkspaceBlockPickerModal", () => {
  it("shows phase 1 intake status and exposes view-history without adding a mutation control", () => {
    const onViewIntakeHistory = vi.fn();
    const selectBlock = vi.fn();

    render(
      <TaskWorkspaceBlockPickerModal
        blockPickerGroups={[
          {
            key: "phase-1",
            title: "Phase 1 - Anes-A Window",
            description: "Phase 1 blocks",
            blocks: [
              makeBlock({
                id: "block-open",
                block_id: "BLOCK-OPEN",
                display_label: "Block Open",
                intake_enabled: true,
                phase: "phase_1_active",
              }),
              makeBlock({
                id: "block-draft",
                block_id: "BLOCK-DRAFT",
                display_label: "Block Draft",
                intake_enabled: false,
                phase: "phase_2_queue",
              }),
            ],
          },
        ]}
        onViewIntakeHistory={onViewIntakeHistory}
        searchBlockId={undefined}
        setBlockPickerOpen={vi.fn()}
        workspace={
          {
            assignmentPreviewBlockId: null,
            currentPhase1BlockId: "block-open",
            phase2FocusBlockId: null,
            selectBlock,
          } as never
        }
      />,
    );

    expect(screen.getByText("Intake open")).toBeInTheDocument();
    expect(screen.queryByText("Intake paused")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Pause Intake/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Open Intake/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "View intake history for Block Open" }));
    expect(onViewIntakeHistory).toHaveBeenCalledWith(
      expect.objectContaining({ id: "block-open" }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Select Block Open" }));
    expect(selectBlock).toHaveBeenCalledWith("block-open");

    expect(screen.getByRole("button", { name: "Select Block Open" })).toHaveClass(
      "assignment-block-picker-card",
    );
  });
});
