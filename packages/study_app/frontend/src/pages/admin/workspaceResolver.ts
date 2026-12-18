import {
  adminCasesBlockScopeFromSearch,
  type AdminCasesBlockScope,
  type AdminCasesSearch,
} from "./workspace";
import type { BlockSummary } from "../../api/admin";

export function blockModeForPhase(
  block: BlockSummary | string | null | undefined,
): NonNullable<AdminCasesSearch["mode"]> {
  if (block && typeof block === "object") {
    return block.default_view_mode === "preview" && block.draft_view_available
      ? "preview"
      : "live";
  }
  return block === "phase_2_queue" ? "preview" : "live";
}

export type DashboardFocus = {
  currentPhase1BlockId: string | null;
  assignmentPreviewBlockId: string | null;
  phase2FocusBlockId: string | null;
};

export type AdminWorkspaceSelection = {
  blockScope: AdminCasesBlockScope;
  currentBlock: BlockSummary | null;
  effectiveBlock: BlockSummary | null;
  expectedMode: NonNullable<AdminCasesSearch["mode"]>;
  fallbackBlockId: string | null;
  nextBlockId: string | null;
  requestedBlockId: string | null;
  workspace: NonNullable<AdminCasesSearch["workspace"]>;
};

export function blockSupportsMode(
  block: BlockSummary | string | null | undefined,
  mode: NonNullable<AdminCasesSearch["mode"]>,
) {
  if (block && typeof block === "object") {
    return mode === "preview" ? block.draft_view_available : block.live_view_available;
  }
  if (mode === "preview") {
    return (
      block === "phase_1_active" ||
      block === "phase_2_queue" ||
      block === "phase_2_active"
    );
  }
  return block === "phase_1_active" || block === "phase_2_active" || block === "complete";
}

export function resolveAdminWorkspaceSelection(args: {
  blocks: BlockSummary[];
  dashboardFocus: DashboardFocus;
  search: AdminCasesSearch;
}): AdminWorkspaceSelection {
  const requestedWorkspace =
    args.search.workspace ?? (args.search.mode === "preview" ? "planner" : "browse");
  const requestedView = args.search.view ?? (requestedWorkspace === "planner" ? "task" : "cases");
  const requestedScope = adminCasesBlockScopeFromSearch(args.search);
  const blockIdIsValid = args.blocks.some((block) => block.id === args.search.block_id);
  const currentBlock = blockIdIsValid
    ? args.blocks.find((block) => block.id === args.search.block_id) ?? null
    : null;
  const requestedBrowseBlockIsInvalid =
    requestedWorkspace === "browse" &&
    requestedScope.kind === "block" &&
    Boolean(args.search.block_id) &&
    !currentBlock;
  const fallbackBlockId =
    args.dashboardFocus.phase2FocusBlockId ??
    args.dashboardFocus.assignmentPreviewBlockId ??
    args.dashboardFocus.currentPhase1BlockId ??
    args.blocks[0]?.id ??
    null;
  const requestedBlockId =
    requestedScope.kind === "block" ? currentBlock?.id ?? requestedScope.blockId : null;
  const plannerFallbackBlockId =
    args.dashboardFocus.assignmentPreviewBlockId ??
    args.dashboardFocus.phase2FocusBlockId ??
    args.dashboardFocus.currentPhase1BlockId ??
    args.blocks.find((block) => block.draft_view_available)?.id ??
    fallbackBlockId;
  const nextBlockId =
    requestedBrowseBlockIsInvalid
      ? null
      : requestedWorkspace === "browse" && requestedScope.kind !== "block"
      ? null
      : currentBlock?.id ?? (requestedWorkspace === "planner" ? plannerFallbackBlockId : fallbackBlockId);
  const effectiveBlock = args.blocks.find((block) => block.id === nextBlockId) ?? null;
  const targetWorkspace =
    requestedWorkspace === "planner" && effectiveBlock && !blockSupportsMode(effectiveBlock, "preview")
      ? "browse"
      : requestedWorkspace === "browse" &&
          requestedScope.kind === "block" &&
          effectiveBlock &&
          !blockSupportsMode(effectiveBlock, "live") &&
          blockSupportsMode(effectiveBlock, "preview")
        ? "planner"
        : requestedWorkspace;
  const expectedMode = targetWorkspace === "planner" ? "preview" : "live";
  const effectiveBlockScope =
    requestedBrowseBlockIsInvalid
      ? ({ kind: "all" } satisfies AdminCasesBlockScope)
      : requestedScope.kind === "block"
      ? effectiveBlock
        ? ({ kind: "block", blockId: effectiveBlock.id } satisfies AdminCasesBlockScope)
        : ({ kind: "all" } satisfies AdminCasesBlockScope)
      : requestedScope;
  const blockScope =
    targetWorkspace === "planner"
      ? effectiveBlock
        ? ({ kind: "block", blockId: effectiveBlock.id } satisfies AdminCasesBlockScope)
        : ({ kind: "all" } satisfies AdminCasesBlockScope)
      : requestedView === "cases"
        ? effectiveBlockScope
        : effectiveBlockScope.kind === "block"
          ? effectiveBlockScope
          : ({ kind: "all" } satisfies AdminCasesBlockScope);
  return {
    blockScope,
    currentBlock,
    effectiveBlock,
    expectedMode,
    fallbackBlockId,
    nextBlockId,
    requestedBlockId,
    workspace: targetWorkspace,
  };
}
