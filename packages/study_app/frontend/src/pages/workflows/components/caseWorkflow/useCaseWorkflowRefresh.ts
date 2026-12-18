import { useQueryClient } from "@tanstack/react-query";

import { invalidateCaseGraph } from "../../../../api/queryInvalidation";
import { queryKeys } from "../../../../api/queryKeys";

export function useCaseWorkflowRefresh(caseId: string, taskId: string) {
  const queryClient = useQueryClient();

  return {
    refetchCaseContext: async () => {
      await Promise.all([
        queryClient.refetchQueries(
          { queryKey: queryKeys.cases.detail(caseId) },
          { throwOnError: true },
        ),
        queryClient.refetchQueries(
          {
            queryKey: queryKeys.tasks.contextByCase(caseId, taskId),
          },
          { throwOnError: true },
        ),
      ]);
    },
    refreshAssignmentConcernQueries: async () => {
      await invalidateCaseGraph(queryClient, { caseId, taskId });
    },
    invalidateCaseWorkflowGraph: async () => {
      await invalidateCaseGraph(queryClient, { caseId, taskId });
    },
    invalidateCaseWorkflowSummary: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.cases.detail(caseId) }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.tasks.contextByCase(caseId, taskId),
        }),
        queryClient.invalidateQueries({ queryKey: queryKeys.tasks.all() }),
      ]);
    },
  };
}
