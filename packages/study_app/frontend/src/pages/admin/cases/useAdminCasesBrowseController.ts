import { formatBlockRange, humanizeAdminBlockPhase } from "../../../pageUtils";
import { buildAdminReturnHref } from "../adminPageHelpers";
import type { AdminCasesSearch } from "../workspace";
import type { AdminCasesShellController } from "./useAdminCasesShellController";
import { useAdminCasesExplorer } from "./useAdminCasesExplorer";
import { useAdminCasesFilters } from "./useAdminCasesFilters";

export function useAdminCasesBrowseController(args: {
  shell: Pick<
    AdminCasesShellController,
    "pageState" | "search" | "view" | "workspace"
  >;
}) {
  const { pageState, search, workspace } = args.shell;
  const { casesQuery, timelineQuery, explorer } = useAdminCasesExplorer({
    workspace,
    timelineTarget: pageState.timelineTarget,
  });
  const selectedBlock = workspace.selectedBlockFromList;
  const selectedBlockContext = explorer.summary.block_context;
  const selectedBlockLabel =
    selectedBlockContext?.display_label ?? selectedBlock?.display_label ?? "All blocks";
  const selectedBlockRange =
    selectedBlockContext
      ? formatBlockRange(selectedBlockContext.start_at, selectedBlockContext.end_at)
      : selectedBlock
        ? formatBlockRange(selectedBlock.start_at, selectedBlock.end_at)
        : "All block dates";
  const selectedBlockPhaseLabel =
    selectedBlockContext?.phase_label ??
    (selectedBlock
      ? humanizeAdminBlockPhase({
          phase: selectedBlock.phase,
        })
      : search.block_phase
        ? explorer.filter_options.block_phases.find((option) => option.value === search.block_phase)
            ?.label ?? "Mixed"
        : "Mixed");
  const filters = useAdminCasesFilters({
    explorer,
    navigateToWorkspace: workspace.navigateToWorkspace,
    search,
    selectedBlockLabel,
    selectedBlockPhaseLabel,
  });
  const casesSessionState: AdminCasesSearch = filters.casesSessionState;
  const selectedCase =
    explorer.items.find((row) => row.case_id === search.focus_case_id) ??
    workspace.selectedCaseDetail?.case ??
    null;
  const inspectorBreadcrumbs = selectedCase
    ? [
        {
          label: "Cases",
          href: buildAdminReturnHref("/admin/cases", {
            ...casesSessionState,
            focus_case_id: undefined,
            focus_role: undefined,
            focus_task_id: undefined,
          }),
        },
        { label: selectedCase.case_display_name },
      ]
    : [];

  return {
    casesQuery,
    casesSessionState,
    explorer,
    filters,
    inspectorBreadcrumbs,
    selectedBlockLabel,
    selectedBlockPhaseLabel,
    selectedBlockRange,
    selectedCase,
    timelineQuery,
  };
}

export type AdminCasesBrowseController = ReturnType<typeof useAdminCasesBrowseController>;
