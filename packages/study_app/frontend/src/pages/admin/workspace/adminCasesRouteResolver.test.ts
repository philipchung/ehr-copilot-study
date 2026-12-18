import { describe, expect, it } from "vitest";

import type { BlockSummary } from "../../../api/admin";
import {
  hasExplicitAdminCasesRouteSearch,
  resolveAdminCasesRouteSessionState,
  resolveAdminCasesWorkspaceRouteState,
} from "./adminCasesRouteResolver";

function makeBlock(overrides: Partial<BlockSummary>): BlockSummary {
  return {
    accepted_version_count: 0,
    block_id: "block-1",
    close_grace_minutes: 30,
    default_view_mode: "live",
    display_label: "Block 1",
    draft_view_available: true,
    end_at: "2030-03-08T23:59:00Z",
    has_unpublished_accepted_version: false,
    id: "block-1",
    latest_accepted_at: null,
    live_admin_action_counts: {
      assignment_concern_escalated: 0,
      needs_reassignment: 0,
      protocol_deviation: 0,
    },
    live_admin_intervention_count: 0,
    live_version_published_at: null,
    live_view_available: true,
    phase: "phase_2_active",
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

describe("adminCasesRouteResolver", () => {
  it("treats explicit false filter keys as an explicit route and ignores session restore", () => {
    const routeSearch = {
      changed_only: false,
      unassignable_only: false,
    };

    expect(hasExplicitAdminCasesRouteSearch(routeSearch)).toBe(true);

    const resolved = resolveAdminCasesRouteSessionState({
      rawRouteSearch: routeSearch,
      sessionSearch: {
        block_id: "stored-block",
        block_scope: "block",
        mode: "preview",
        workspace: "planner",
      },
    });

    expect(resolved.hasExplicitRouteSearch).toBe(true);
    expect(resolved.shouldRestoreRoute).toBe(false);
    expect(resolved.search).toMatchObject({
      block_scope: "all",
      mode: "live",
      view: "cases",
      workspace: "browse",
    });
  });

  it("restores an empty route from session plus stored planner block selection", () => {
    const resolved = resolveAdminCasesRouteSessionState({
      plannerBlockSearch: {
        accepted_version_id: "accepted-version-1",
        block_id: "block-1",
        plan_selection: "accepted_version",
        view: "task",
      },
      rawRouteSearch: {},
      sessionSearch: {
        block_id: "block-1",
        block_scope: "block",
        mode: "preview",
        plan_selection: "latest_saved",
        view: "task",
        workspace: "planner",
      },
    });

    expect(resolved.hasExplicitRouteSearch).toBe(false);
    expect(resolved.shouldRestoreRoute).toBe(true);
    expect(resolved.search).toMatchObject({
      block_id: "block-1",
      mode: "preview",
      plan_selection: "latest_saved",
      workspace: "planner",
    });
    expect(resolved.restoredRouteSearch).toMatchObject({
      accepted_version_id: "accepted-version-1",
      block_id: "block-1",
      mode: "preview",
      plan_selection: "accepted_version",
      workspace: "planner",
    });
  });

  it("ignores inactive planner block state for explicit planner routes", () => {
    const resolved = resolveAdminCasesRouteSessionState({
      plannerBlockSearch: {
        accepted_version_id: "accepted-version-1",
        block_id: "preview-block",
        change: "will_assign",
        plan_selection: "accepted_version",
        status: "unassigned",
        view: "rater",
      },
      rawRouteSearch: {
        block_id: "preview-block",
        block_scope: "block",
        workspace: "planner",
      },
      sessionSearch: {
        block_id: "preview-block",
        block_scope: "block",
        mode: "preview",
        plan_selection: "latest_saved",
        view: "rater",
        workspace: "planner",
      },
    });

    expect(resolved.hasExplicitRouteSearch).toBe(true);
    expect(resolved.shouldRestoreRoute).toBe(false);
    expect(resolved.search).toMatchObject({
      block_id: "preview-block",
      block_scope: "block",
      mode: "preview",
      view: "task",
      workspace: "planner",
    });
    expect(resolved.search.accepted_version_id).toBeUndefined();
    expect(resolved.search.change).toBeUndefined();
    expect(resolved.search.status).toBeUndefined();
  });

  it("does not inherit a stale case_id filter for focus-only routes", () => {
    const resolved = resolveAdminCasesRouteSessionState({
      rawRouteSearch: {
        focus_case_id: "CASE-NEW",
        focus_task_id: "CASE-NEW:anes_b_evaluation",
      },
      sessionSearch: {
        case_id: "CASE-OLD",
        mode: "live",
        role: "B",
        view: "task",
        workspace: "browse",
      },
    });

    expect(resolved.hasExplicitRouteSearch).toBe(true);
    expect(resolved.search).toMatchObject({
      block_scope: "all",
      focus_case_id: "CASE-NEW",
      focus_task_id: "CASE-NEW:anes_b_evaluation",
      mode: "live",
      view: "cases",
      workspace: "browse",
    });
    expect(resolved.search.case_id).toBeUndefined();
    expect(resolved.search.role).toBeUndefined();
  });

  it("lets explicit block_scope=all clear a stored block", () => {
    const resolved = resolveAdminCasesRouteSessionState({
      rawRouteSearch: {
        block_scope: "all",
        mode: "live",
        view: "task",
        workspace: "browse",
      },
      sessionSearch: {
        block_id: "block-1",
        block_scope: "block",
        due_state: "overdue",
        mode: "live",
        view: "task",
        workspace: "browse",
      },
    });

    expect(resolved.hasExplicitRouteSearch).toBe(true);
    expect(resolved.search).toMatchObject({
      block_scope: "all",
      mode: "live",
      view: "task",
      workspace: "browse",
    });
    expect(resolved.search.block_id).toBeUndefined();
    expect(resolved.search.due_state).toBeUndefined();
  });

  it("canonicalizes a blank explicit browse route to all live cases without borrowing a block", () => {
    const resolved = resolveAdminCasesRouteSessionState({
      rawRouteSearch: {
        changed_only: false,
        unassignable_only: false,
      },
    });
    const route = resolveAdminCasesWorkspaceRouteState({
      blocks: [makeBlock({ id: "block-1" })],
      dashboardFocus: {
        assignmentPreviewBlockId: "block-1",
        currentPhase1BlockId: null,
        phase2FocusBlockId: "block-1",
      },
      invalidRequestedBlockId: false,
      rawRouteSearch: {
        changed_only: false,
        unassignable_only: false,
      },
      routeState: resolved,
    });

    expect(route.workspaceSelection.workspace).toBe("browse");
    expect(route.workspaceSelection.nextBlockId).toBeNull();
    expect(route.replacementSearch).toMatchObject({
      block_scope: "all",
      mode: "live",
      view: "cases",
      workspace: "browse",
    });
  });

  it("canonicalizes planner routes without a block to the dashboard preview block", () => {
    const previewBlock = makeBlock({
      default_view_mode: "preview",
      draft_view_available: true,
      id: "preview-block",
      live_view_available: false,
      phase: "phase_2_queue",
    });
    const resolved = resolveAdminCasesRouteSessionState({
      rawRouteSearch: {
        mode: "preview",
        view: "task",
        workspace: "planner",
      },
    });
    const route = resolveAdminCasesWorkspaceRouteState({
      blocks: [previewBlock],
      dashboardFocus: {
        assignmentPreviewBlockId: "preview-block",
        currentPhase1BlockId: null,
        phase2FocusBlockId: null,
      },
      invalidRequestedBlockId: false,
      rawRouteSearch: {
        mode: "preview",
        view: "task",
        workspace: "planner",
      },
      routeState: resolved,
    });

    expect(route.workspaceSelection.workspace).toBe("planner");
    expect(route.workspaceSelection.nextBlockId).toBe("preview-block");
    expect(route.blockScope).toMatchObject({ kind: "block", blockId: "preview-block" });
  });

  it("falls back to all browse cases for an invalid browse block", () => {
    const resolved = resolveAdminCasesRouteSessionState({
      rawRouteSearch: {
        block_id: "missing-block",
        block_scope: "block",
        mode: "live",
        view: "cases",
        workspace: "browse",
      },
    });
    const route = resolveAdminCasesWorkspaceRouteState({
      blocks: [makeBlock({ id: "block-1" })],
      dashboardFocus: {
        assignmentPreviewBlockId: null,
        currentPhase1BlockId: "block-1",
        phase2FocusBlockId: null,
      },
      invalidRequestedBlockId: true,
      rawRouteSearch: {
        block_id: "missing-block",
        block_scope: "block",
        mode: "live",
        view: "cases",
        workspace: "browse",
      },
      routeState: resolved,
    });

    expect(route.workspaceSelection.workspace).toBe("browse");
    expect(route.workspaceSelection.nextBlockId).toBeNull();
    expect(route.replacementSearch).toMatchObject({
      block_scope: "all",
      mode: "live",
      page: 1,
      view: "cases",
      workspace: "browse",
    });
    expect(route.replacementSearch?.block_id).toBeUndefined();
  });

  it("canonicalizes a restored stale Browse block before replacing the route", () => {
    const resolved = resolveAdminCasesRouteSessionState({
      rawRouteSearch: {},
      sessionSearch: {
        block_id: "missing-block",
        block_scope: "block",
        mode: "live",
        view: "cases",
        workspace: "browse",
      },
    });
    const route = resolveAdminCasesWorkspaceRouteState({
      blocks: [makeBlock({ id: "block-1" })],
      dashboardFocus: {
        assignmentPreviewBlockId: null,
        currentPhase1BlockId: "block-1",
        phase2FocusBlockId: null,
      },
      invalidRequestedBlockId: true,
      rawRouteSearch: {},
      routeState: resolved,
    });

    expect(route.replacementReason).toBe("session_restore");
    expect(route.workspaceSelection.workspace).toBe("browse");
    expect(route.workspaceSelection.nextBlockId).toBeNull();
    expect(route.replacementSearch).toMatchObject({
      block_scope: "all",
      mode: "live",
      page: 1,
      view: "cases",
      workspace: "browse",
    });
    expect(route.replacementSearch?.block_id).toBeUndefined();
  });

  it("canonicalizes a restored stale Planner block to the dashboard preview block", () => {
    const previewBlock = makeBlock({
      default_view_mode: "preview",
      draft_view_available: true,
      id: "preview-block",
      live_view_available: false,
      phase: "phase_2_queue",
    });
    const resolved = resolveAdminCasesRouteSessionState({
      plannerBlockSearch: {
        accepted_version_id: "accepted-version-stale",
        block_id: "missing-block",
        plan_selection: "accepted_version",
        view: "task",
      },
      rawRouteSearch: {},
      sessionSearch: {
        block_id: "missing-block",
        block_scope: "block",
        mode: "preview",
        plan_selection: "accepted_version",
        view: "task",
        workspace: "planner",
      },
    });
    const route = resolveAdminCasesWorkspaceRouteState({
      blocks: [previewBlock],
      dashboardFocus: {
        assignmentPreviewBlockId: previewBlock.id,
        currentPhase1BlockId: null,
        phase2FocusBlockId: null,
      },
      invalidRequestedBlockId: true,
      rawRouteSearch: {},
      routeState: resolved,
    });

    expect(route.replacementReason).toBe("session_restore");
    expect(route.workspaceSelection.workspace).toBe("planner");
    expect(route.workspaceSelection.nextBlockId).toBe(previewBlock.id);
    expect(route.replacementSearch).toMatchObject({
      block_id: previewBlock.id,
      block_scope: "block",
      mode: "preview",
      page: 1,
      plan_selection: "working_draft",
      view: "task",
      workspace: "planner",
    });
    expect(route.replacementSearch?.accepted_version_id).toBeUndefined();
  });
});
