import { ErrorState, LoadingState } from "../../../components/common/PageScaffold";
import { ToolsIcon } from "../../../components/Icons";
import {
  AdminCaseInspectorPanel,
  type AdminCaseTaskCardAction,
} from "../adminPageHelpers";
import type { AdminCasesPageController } from "./useAdminCasesPageController";

export function AdminCasesInspector(
  props: Pick<AdminCasesPageController, "search" | "workspace" | "workspaceMode"> & {
    casesSessionState: AdminCasesPageController["explorer"]["casesSessionState"];
    inspectorBreadcrumbs: AdminCasesPageController["selection"]["inspectorBreadcrumbs"];
    onOpenTimeline: (target: { caseDisplayName: string; caseId: string }) => void;
    onClose: () => void;
    selectedCase: AdminCasesPageController["selection"]["selectedCase"];
    taskCardActionsByRole?: Partial<
      Record<"A" | "B" | "C" | "D", AdminCaseTaskCardAction[]>
    >;
  },
) {
  if (!props.search.focus_case_id) {
    return null;
  }

  if (props.workspace.selectedCaseQuery.isLoading && !props.selectedCase) {
    return (
      <aside className="page-card admin-case-inspector-panel">
        <LoadingState label="selected case" />
      </aside>
    );
  }

  if (!props.selectedCase) {
    return (
      <aside className="page-card admin-case-inspector-panel">
        <ErrorState message="Unable to load the selected case." />
      </aside>
    );
  }

  const selectedCase = props.selectedCase;

  return (
    <AdminCaseInspectorPanel
      caseItem={selectedCase}
      mode={props.workspaceMode}
      searchState={props.casesSessionState}
      onClose={props.onClose}
      focusRole={props.search.focus_role}
      breadcrumbs={props.inspectorBreadcrumbs}
      taskCardActionsByRole={props.taskCardActionsByRole}
      toolsLauncher={
        <button
          type="button"
          className="icon-button admin-case-inspector-tools-button"
          aria-label="Assignment History"
          title="Assignment History"
          onClick={() =>
            props.onOpenTimeline({
              caseDisplayName: selectedCase.case_display_name,
              caseId: selectedCase.case_id,
            })
          }
        >
          <ToolsIcon />
        </button>
      }
    />
  );
}
