import type { CaseSummary, TaskContextResponse } from "../../../api/workflows";
import { CaseWorkflowCoordinator } from "./caseWorkflow/CaseWorkflowCoordinator";

export function CaseWorkflowCore(props: {
  caseItem: CaseSummary;
  context: TaskContextResponse;
}) {
  return <CaseWorkflowCoordinator {...props} />;
}
