import { useEffect, type SetStateAction } from "react";

import { useElementHeight } from "../../../hooks/useElementHeight";
import { adminPageMetadata } from "../../../pageMetadata";
import { useAdminCasesPageState } from "../useAdminCasesPageState";
import { useAdminCasesWorkspaceState } from "../useAdminCasesWorkspace";

export function useAdminCasesShellController() {
  const page = adminPageMetadata("Cases");
  const workspace = useAdminCasesWorkspaceState();
  const toolbar = useElementHeight<HTMLDivElement>();
  const pageState = useAdminCasesPageState();
  const { search, mode: workspaceMode, workspace: workspaceKey } = workspace;

  useEffect(() => {
    pageState.setActiveDraftIssueScope(null);
  }, [
    pageState.setActiveDraftIssueScope,
    search.accepted_version_id,
    search.plan_selection,
    search.block_id,
    workspaceKey,
    workspaceMode,
  ]);

  return {
    auth: workspace.auth,
    page,
    search,
    toolbar,
    workspace,
    workspaceKey,
    workspaceMode,
    pageState,
    view: workspace.view,
  };
}

export type AdminCasesShellController = ReturnType<typeof useAdminCasesShellController>;

export function guardedBooleanSetter(
  setter: (value: SetStateAction<boolean>) => void,
  enabled: boolean,
  currentValue: boolean,
) {
  return (value: SetStateAction<boolean>) => {
    const nextValue = typeof value === "function" ? value(currentValue) : value;
    if (nextValue && !enabled) {
      return;
    }
    setter(value);
  };
}
