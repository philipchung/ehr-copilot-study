import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import type { BlockSummary } from "../../../api/admin";
import { AdminCasesBlockPickerModal } from "./AdminCasesBlockPickerModal";

vi.mock("../../../components/common/Modal", () => ({
  Modal: (props: { children?: ReactNode; title: string }) => (
    <section>
      <h1>{props.title}</h1>
      {props.children}
    </section>
  ),
}));

vi.mock("../../../components/common/PageScaffold", () => ({
  FieldLabel: (props: { label: string }) => <span>{props.label}</span>,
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

describe("AdminCasesBlockPickerModal", () => {
  it("shows intake status and history without per-block intake controls", () => {
    const onViewIntakeHistory = vi.fn();
    render(
      <AdminCasesBlockPickerModal
        isOpen
        blocks={[
          makeBlock({
            id: "block-open",
            block_id: "block-open",
            display_label: "Block Open",
            intake_enabled: true,
          }),
          makeBlock({
            id: "block-paused",
            block_id: "block-paused",
            display_label: "Block Paused",
            intake_enabled: false,
          }),
        ]}
        search={{ page: 1 } as never}
        onClose={vi.fn()}
        onNavigateAllBlocks={vi.fn()}
        onNavigatePhase={vi.fn()}
        onSelectBlock={vi.fn()}
        onViewIntakeHistory={onViewIntakeHistory}
        onModifyBlock={vi.fn()}
      />,
    );

    expect(screen.getByRole("heading", { name: "Phase 1 - Anes-A Window" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Search")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Filter cases by block status")).not.toBeInTheDocument();
    expect(screen.getAllByText("Edit Block")).toHaveLength(2);
    expect(screen.getByText("Intake open")).toBeInTheDocument();
    expect(screen.getByText("Intake paused")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Pause intake for/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Open intake for/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "View intake history for Block Open" }));
    expect(onViewIntakeHistory).toHaveBeenCalledWith(
      expect.objectContaining({ id: "block-open" }),
    );
  });
});
