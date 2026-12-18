import { describe, expect, it } from "vitest";

import type { BlockSummary } from "../../api/admin";
import { blockModeForPhase, blockSupportsMode, resolveAdminWorkspaceSelection } from "./workspaceResolver";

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

describe("workspaceResolver", () => {
  it("treats phase 1 blocks as live-default with preview support", () => {
    const phase1Block = makeBlock({
      phase: "phase_1_active",
      live_view_available: true,
      draft_view_available: true,
      default_view_mode: "live",
    });

    expect(blockModeForPhase(phase1Block)).toBe("live");
    expect(blockSupportsMode(phase1Block, "live")).toBe(true);
    expect(blockSupportsMode(phase1Block, "preview")).toBe(true);
  });

  it("treats phase 2 queue blocks as planner-only until live is published", () => {
    const phase2QueueBlock = makeBlock({
      phase: "phase_2_queue",
      live_view_available: false,
      draft_view_available: true,
      default_view_mode: "preview",
    });

    expect(blockModeForPhase(phase2QueueBlock)).toBe("preview");
    expect(blockSupportsMode(phase2QueueBlock, "preview")).toBe(true);
    expect(blockSupportsMode(phase2QueueBlock, "live")).toBe(false);
  });

  it("coerces unsupported requested modes back to the block default", () => {
    const phase1Block = makeBlock({
      id: "phase-1",
      block_id: "phase-1",
      display_label: "Block 1",
      phase: "phase_1_active",
      live_view_available: true,
      draft_view_available: true,
      default_view_mode: "live",
    });
    const phase2QueueBlock = makeBlock({
      id: "phase-2-queue",
      block_id: "phase-2-queue",
      display_label: "Block 2",
      phase: "phase_2_queue",
      live_view_available: false,
      draft_view_available: true,
      default_view_mode: "preview",
    });

    expect(
      resolveAdminWorkspaceSelection({
        blocks: [phase1Block, phase2QueueBlock],
        dashboardFocus: {
          currentPhase1BlockId: phase1Block.id,
          assignmentPreviewBlockId: phase2QueueBlock.id,
          phase2FocusBlockId: phase2QueueBlock.id,
        },
        search: {
          block_id: phase1Block.id,
          mode: "preview",
          view: "cases",
        },
      }).expectedMode,
    ).toBe("preview");

    expect(
      resolveAdminWorkspaceSelection({
        blocks: [phase1Block, phase2QueueBlock],
        dashboardFocus: {
          currentPhase1BlockId: phase1Block.id,
          assignmentPreviewBlockId: phase2QueueBlock.id,
          phase2FocusBlockId: phase2QueueBlock.id,
        },
        search: {
          block_id: phase2QueueBlock.id,
          mode: "live",
          view: "task",
        },
      }).expectedMode,
    ).toBe("preview");
  });

  it("supports preview for phase 1 string fallbacks while preserving live as the default", () => {
    expect(blockModeForPhase("phase_1_active")).toBe("live");
    expect(blockSupportsMode("phase_1_active", "preview")).toBe(true);
    expect(blockSupportsMode("phase_1_active", "live")).toBe(true);
  });

  it("canonicalizes stale Browse block ids to all-block scope", () => {
    const liveBlock = makeBlock({
      id: "live-block",
      block_id: "live-block",
      display_label: "Live Block",
      live_view_available: true,
    });

    const selection = resolveAdminWorkspaceSelection({
      blocks: [liveBlock],
      dashboardFocus: {
        currentPhase1BlockId: liveBlock.id,
        assignmentPreviewBlockId: null,
        phase2FocusBlockId: null,
      },
      search: {
        workspace: "browse",
        mode: "live",
        view: "cases",
        block_scope: "block",
        block_id: "stale-block",
      },
    });

    expect(selection.workspace).toBe("browse");
    expect(selection.expectedMode).toBe("live");
    expect(selection.nextBlockId).toBeNull();
    expect(selection.blockScope).toEqual({ kind: "all" });
  });

  it("keeps Browse phase scope only for Case View", () => {
    const liveBlock = makeBlock({ id: "live-block" });

    expect(
      resolveAdminWorkspaceSelection({
        blocks: [liveBlock],
        dashboardFocus: {
          currentPhase1BlockId: liveBlock.id,
          assignmentPreviewBlockId: null,
          phase2FocusBlockId: null,
        },
        search: {
          workspace: "browse",
          mode: "live",
          view: "cases",
          block_scope: "phase",
          block_phase: "phase_2_active",
        },
      }).blockScope,
    ).toEqual({ kind: "phase", phase: "phase_2_active" });

    expect(
      resolveAdminWorkspaceSelection({
        blocks: [liveBlock],
        dashboardFocus: {
          currentPhase1BlockId: liveBlock.id,
          assignmentPreviewBlockId: null,
          phase2FocusBlockId: null,
        },
        search: {
          workspace: "browse",
          mode: "live",
          view: "task",
          block_scope: "phase",
          block_phase: "phase_2_active",
        },
      }).blockScope,
    ).toEqual({ kind: "all" });
  });
});
