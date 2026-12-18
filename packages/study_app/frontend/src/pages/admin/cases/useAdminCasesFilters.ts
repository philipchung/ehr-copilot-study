import {
  buildAdminCasesBrowseSearch,
  type AdminCaseSortKey,
  type AdminCasesSearch,
  persistedAdminCasesSearch,
} from "../workspace";
import { ROLE_ASSIGNEE_SEARCH_KEY, ROLE_STATUS_SEARCH_KEY, humanizeAdminActionStatus } from "../adminPageHelpers";
import { humanizeAdminWorkflowProgress, humanizeCaseStatus, roleLabel } from "../../../pageUtils";
import type { useAdminCasesExplorer } from "./useAdminCasesExplorer";
import type { useAdminCasesWorkspaceState } from "../useAdminCasesWorkspace";

function blockScopeForCaseFilter(
  current: AdminCasesSearch,
  next: Partial<AdminCasesSearch>,
) {
  if (next.block_scope === "all") {
    return { kind: "all" } as const;
  }
  if (next.block_id !== undefined || next.block_scope === "block") {
    return next.block_id
      ? ({ kind: "block", blockId: next.block_id } as const)
      : ({ kind: "all" } as const);
  }
  if (next.block_phase !== undefined || next.block_scope === "phase") {
    return next.block_phase
      ? ({ kind: "phase", phase: next.block_phase } as const)
      : ({ kind: "all" } as const);
  }
  if (current.block_scope === "block" && current.block_id) {
    return { kind: "block", blockId: current.block_id } as const;
  }
  if (current.block_scope === "phase" && current.block_phase) {
    return { kind: "phase", phase: current.block_phase } as const;
  }
  return { kind: "all" } as const;
}

export function useAdminCasesFilters(options: {
  explorer: ReturnType<typeof useAdminCasesExplorer>["explorer"];
  navigateToWorkspace: ReturnType<typeof useAdminCasesWorkspaceState>["navigateToWorkspace"];
  search: ReturnType<typeof useAdminCasesWorkspaceState>["search"];
  selectedBlockLabel: string;
  selectedBlockPhaseLabel: string;
}) {
  const { explorer, navigateToWorkspace, search } = options;

  const activeFilterEntries = [
    search.block_scope === "block" && search.block_id
      ? {
          key: "block_id",
          display: `Block: ${options.selectedBlockLabel}`,
          clear: { block_scope: "all", block_id: undefined, block_phase: undefined },
        }
      : null,
    !search.block_id && search.block_scope === "phase" && search.block_phase
      ? {
          key: "block_phase",
          display: `Phase: ${
            explorer.filter_options.block_phases.find((option) => option.value === search.block_phase)?.label ??
            options.selectedBlockPhaseLabel
          }`,
          clear: { block_scope: "all", block_id: undefined, block_phase: undefined },
        }
      : null,
    search.search
      ? { key: "search", display: `Search: ${search.search}`, clear: { search: undefined } }
      : null,
    search.admin_action
      ? {
          key: "admin_action",
          display: `Admin action: ${humanizeAdminActionStatus(search.admin_action)}`,
          clear: { admin_action: undefined },
        }
      : null,
    search.subset_state && search.subset_state !== "all"
      ? {
          key: "subset_state",
          display: `Subset: ${search.subset_state === "yes" ? "Yes" : search.subset_state === "no" ? "No" : "Pending"}`,
          clear: { subset_state: "all" },
        }
      : null,
    search.case_status
      ? {
          key: "case_status",
          display: `Case: ${
            explorer.filter_options.case_statuses.find((option) => option.value === search.case_status)?.label ??
            humanizeCaseStatus(search.case_status)
          }`,
          clear: { case_status: undefined },
        }
      : null,
    search.specialty
      ? { key: "specialty", display: `Specialty: ${search.specialty}`, clear: { specialty: undefined } }
      : null,
    search.workflow_role
      ? { key: "workflow_role", display: `Workflow: ${roleLabel(search.workflow_role)}`, clear: { workflow_role: undefined } }
      : null,
    search.workflow_progress
      ? {
          key: "workflow_progress",
          display: `Progress: ${humanizeAdminWorkflowProgress(search.workflow_progress)}`,
          clear: { workflow_progress: undefined },
        }
      : null,
    ...(["A", "B", "C", "D"] as const).flatMap((role) => {
      const statusKey = ROLE_STATUS_SEARCH_KEY[role];
      const assigneeKey = ROLE_ASSIGNEE_SEARCH_KEY[role];
      const statusValue = search[statusKey];
      const assigneeValue = search[assigneeKey];
      const roleFilterLabel =
        role === "A"
          ? roleLabel(role)
          : `${search.mode === "preview" ? "Planned" : "Current"} ${roleLabel(role)}`;
      return [
        statusValue
          ? {
              key: `${role}-status`,
              display: `${roleFilterLabel} status: ${
                explorer.filter_options.task_statuses_by_role[role]?.find((option) => option.value === statusValue)
                  ?.label ?? statusValue
              }`,
              clear: { [statusKey]: undefined } as Partial<AdminCasesSearch>,
            }
          : null,
        assigneeValue === "unassigned"
          ? {
              key: `${role}-assignee`,
              display: `${roleFilterLabel} evaluator: Unassigned`,
              clear: { [assigneeKey]: undefined } as Partial<AdminCasesSearch>,
            }
          : assigneeValue
            ? {
                key: `${role}-assignee`,
                display: `${roleFilterLabel} evaluator: ${
                  explorer.filter_options.assignees_by_role[role]?.find((option) => option.value === assigneeValue)
                    ?.label ?? assigneeValue
                }`,
                clear: { [assigneeKey]: undefined } as Partial<AdminCasesSearch>,
              }
            : null,
      ];
    }),
  ].filter(
    (
      value,
    ): value is {
      key: string;
      display: string;
      clear: Partial<AdminCasesSearch>;
    } => Boolean(value),
  );

  return {
    activeFilterEntries,
    applyCaseFilter: (next: Partial<AdminCasesSearch>) =>
      void navigateToWorkspace(
        (current) => buildAdminCasesBrowseSearch({
          ...current,
          ...next,
          view: "cases",
          blockScope: blockScopeForCaseFilter(current, next),
          page: 1,
        }),
        true,
      ),
    canClearAllFilters: Boolean(activeFilterEntries.length),
    canClearFiltersInBlock: Boolean(
      activeFilterEntries.some((filter) => !["block_id", "block_phase"].includes(filter.key)),
    ),
    casesSessionState: persistedAdminCasesSearch(search),
    clearAllFilters: () =>
      void navigateToWorkspace(
        buildAdminCasesBrowseSearch({
          page: 1,
          sort_key: search.sort_key ?? "procedure_date",
          sort_direction: search.sort_direction ?? "desc",
          subset_state: "all",
          view: "cases",
          blockScope: { kind: "all" },
        }),
        true,
      ),
    clearFiltersInBlock: () =>
      void navigateToWorkspace(
        buildAdminCasesBrowseSearch({
          page: 1,
          sort_key: search.sort_key ?? "procedure_date",
          sort_direction: search.sort_direction ?? "desc",
          subset_state: "all",
          view: "cases",
          blockScope: search.block_id
            ? { kind: "block", blockId: search.block_id }
            : search.block_scope === "phase" && search.block_phase
              ? { kind: "phase", phase: search.block_phase }
              : { kind: "all" },
        }),
        true,
      ),
    toggleFocusedCase: (caseId: string) =>
      void navigateToWorkspace((current) =>
        buildAdminCasesBrowseSearch({
          ...current,
          view: "cases",
          focus_case_id: current.focus_case_id === caseId ? undefined : caseId,
          focus_role: undefined,
          focus_task_id: undefined,
        }),
      ),
    toggleSort: (nextKey: AdminCaseSortKey) =>
      void navigateToWorkspace(
        (current) => buildAdminCasesBrowseSearch({
          ...current,
          view: "cases",
          sort_key: nextKey,
          sort_direction:
            current.sort_key === nextKey
              ? current.sort_direction === "asc"
                ? "desc"
                : "asc"
              : nextKey === "procedure_date"
                ? "desc"
                : "asc",
          page: 1,
        }),
        true,
      ),
  };
}
