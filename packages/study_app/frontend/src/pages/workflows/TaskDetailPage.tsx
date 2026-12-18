import { useEffect } from "react";

import { useQuery } from "@tanstack/react-query";
import { useNavigate, useParams, useSearch } from "@tanstack/react-router";

import { queryKeys } from "../../api/queryKeys";
import { getTaskContext } from "../../api/workflows";
import { ErrorState, LoadingState } from "../../components/common/PageScaffold";
import { SessionVerificationErrorState } from "../../components/common/SessionVerificationErrorState";
import { useProtectedPage } from "../../hooks/useProtectedPage";
import { buildWorkflowSearch } from "../../workflowRouting";
import { TaskDetailCore } from "./components/TaskDetailCore";
import { clearTaskDetailEntityUiState } from "./components/shared/workflowUiState";
import {
  isWorkflowAccessLossError,
  useWorkflowAccessLossRedirect,
} from "./workflowAccessLoss";

export function TaskDetailPage() {
  const auth = useProtectedPage();
  const navigate = useNavigate();
  const { taskId } = useParams({ from: "/tasks/$taskId" });
  const search = useSearch({ from: "/tasks/$taskId" });
  const taskContextQuery = useQuery({
    queryKey: queryKeys.tasks.context(taskId),
    queryFn: () => getTaskContext(taskId),
    enabled: auth.isAuthenticated,
  });
  const lostTaskAccess = isWorkflowAccessLossError(taskContextQuery.error);

  useEffect(() => {
    if (!lostTaskAccess) {
      return;
    }
    clearTaskDetailEntityUiState(taskId);
  }, [lostTaskAccess, taskId]);

  useEffect(() => {
    if (taskContextQuery.data?.task.role === "A") {
      void navigate({
        to: "/cases/$caseId",
        params: { caseId: taskContextQuery.data.case.case_id },
        search: buildWorkflowSearch({
          origin: search.origin,
          persona: search.persona,
          returnHref: search.return_href,
        }),
        replace: true,
      });
    }
  }, [navigate, search.origin, search.persona, search.return_href, taskContextQuery.data]);

  useWorkflowAccessLossRedirect({
    hasLostAccess: lostTaskAccess,
    message: "This case is no longer assigned to you.",
    persona: search.persona,
  });

  if (auth.isLoading || taskContextQuery.isLoading) {
    return <LoadingState label="task" />;
  }
  if (auth.isError) {
    return <SessionVerificationErrorState onRetry={auth.refetch} />;
  }
  if (!auth.isAuthenticated) {
    return null;
  }
  if (lostTaskAccess) {
    return <LoadingState label="task" />;
  }
  if (taskContextQuery.isError || !taskContextQuery.data) {
    return <ErrorState message="Unable to load task context." />;
  }
  if (taskContextQuery.data.task.role === "A") {
    return null;
  }
  if (!taskContextQuery.data.current_work_artifact) {
    return <ErrorState message="This task is not currently available." />;
  }

  return <TaskDetailCore context={taskContextQuery.data} />;
}
