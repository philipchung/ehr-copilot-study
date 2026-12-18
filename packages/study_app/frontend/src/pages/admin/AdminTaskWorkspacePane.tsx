import type { SetStateAction } from "react";

import type { AdminCasesWorkspaceState } from "./useAdminCasesWorkspace";
import type { useAdminCasesPlannerWorkspace } from "./useAdminCasesPlannerWorkspace";
import { AdminTaskWorkspaceCoordinator } from "./task-workspace/AdminTaskWorkspaceCoordinator";
import type { DraftIssueFocusState } from "./task-workspace/taskWorkspaceTypes";

export function AdminTaskWorkspacePane(props: {
  activeDraftIssueScope: DraftIssueFocusState | null;
  clearDraftIssueFocus: () => void;
  onOpenDraftIssues: () => void;
  plannerReviewFocusRequestKey: number;
  plannerReviewTrayOpen: boolean;
  plannerWorkspace: ReturnType<typeof useAdminCasesPlannerWorkspace>;
  setPlannerReviewTrayOpen: (value: SetStateAction<boolean>) => void;
  workspace: AdminCasesWorkspaceState;
}) {
  return <AdminTaskWorkspaceCoordinator {...props} />;
}
