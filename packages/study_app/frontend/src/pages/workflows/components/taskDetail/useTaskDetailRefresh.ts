import { useQueryClient } from "@tanstack/react-query";

import { invalidateTaskGraph } from "../../../../api/queryInvalidation";
import { queryKeys } from "../../../../api/queryKeys";

export function useTaskDetailRefresh(taskId: string, caseId?: string | null) {
  const queryClient = useQueryClient();

  return {
    invalidateTaskGraph: async (options?: { clearTaskContext?: boolean }) => {
      await invalidateTaskGraph(queryClient, {
        taskId,
        caseId,
        clearTaskContext: options?.clearTaskContext,
      });
    },
    invalidateTaskSummary: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.tasks.context(taskId) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.tasks.all() }),
      ]);
    },
    refetchTaskContext: async () => {
      await queryClient.refetchQueries(
        { queryKey: queryKeys.tasks.context(taskId) },
        { throwOnError: true },
      );
    },
  };
}
