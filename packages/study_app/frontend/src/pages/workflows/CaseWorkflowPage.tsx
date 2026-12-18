import { useEffect } from "react";

import { useQuery } from "@tanstack/react-query";
import { useParams, useSearch } from "@tanstack/react-router";

import { queryKeys } from "../../api/queryKeys";
import { getCase, getTaskContext } from "../../api/workflows";
import { ErrorState, LoadingState } from "../../components/common/PageScaffold";
import { SessionVerificationErrorState } from "../../components/common/SessionVerificationErrorState";
import { useProtectedPage } from "../../hooks/useProtectedPage";
import { CaseWorkflowCore } from "./components/CaseWorkflowCore";
import { clearCaseWorkflowEntityUiState } from "./components/shared/workflowUiState";
import {
  isWorkflowAccessLossError,
  useWorkflowAccessLossRedirect,
} from "./workflowAccessLoss";

export function CaseWorkflowPage() {
  const auth = useProtectedPage();
  const { caseId } = useParams({ from: "/cases/$caseId" });
  const search = useSearch({ from: "/cases/$caseId" });
  const caseQuery = useQuery({
    queryKey: queryKeys.cases.detail(caseId),
    queryFn: () => getCase(caseId),
    enabled: auth.isAuthenticated,
  });
  const taskContextQuery = useQuery({
    queryKey: queryKeys.tasks.contextByCase(caseId, caseQuery.data?.anes_a_workflow_task_id),
    queryFn: () => getTaskContext(caseQuery.data!.anes_a_workflow_task_id!),
    enabled: auth.isAuthenticated && Boolean(caseQuery.data?.anes_a_workflow_task_id),
  });
  const lostCaseWorkflowAccess =
    isWorkflowAccessLossError(caseQuery.error) || isWorkflowAccessLossError(taskContextQuery.error);

  useEffect(() => {
    if (!lostCaseWorkflowAccess) {
      return;
    }
    clearCaseWorkflowEntityUiState(caseId);
  }, [caseId, lostCaseWorkflowAccess]);

  useWorkflowAccessLossRedirect({
    hasLostAccess: lostCaseWorkflowAccess,
    message: "This Anes-A workflow is no longer available.",
    persona: search.persona,
  });

  if (auth.isLoading || caseQuery.isLoading || taskContextQuery.isLoading) {
    return <LoadingState label="case workflow" />;
  }
  if (auth.isError) {
    return <SessionVerificationErrorState onRetry={auth.refetch} />;
  }
  if (!auth.isAuthenticated) {
    return null;
  }
  if (lostCaseWorkflowAccess) {
    return <LoadingState label="case workflow" />;
  }
  if (caseQuery.isError || taskContextQuery.isError || !caseQuery.data || !taskContextQuery.data) {
    return <ErrorState message="Unable to load the Anes-A workflow." />;
  }
  if (!taskContextQuery.data.current_work_artifact) {
    return <ErrorState message="This Anes-A workflow is not currently available." />;
  }

  return <CaseWorkflowCore caseItem={caseQuery.data} context={taskContextQuery.data} />;
}
