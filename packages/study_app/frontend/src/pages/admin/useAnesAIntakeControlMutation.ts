import { useMutation, useQueryClient } from "@tanstack/react-query";

import { updateAnesAIntakeControl } from "../../api/admin";
import { invalidateAnesAIntakeControlGraph } from "../../api/queryInvalidation";
import { formatActionErrorToast, useToast } from "../../components/common/ToastProvider";

export function useAnesAIntakeControlMutation() {
  const queryClient = useQueryClient();
  const toast = useToast();

  const invalidateAnesAIntakeQueries = async () => {
    await invalidateAnesAIntakeControlGraph(queryClient);
  };

  const mutation = useMutation({
    mutationFn: async (args: { intakeEnabled: boolean; reason: string }) =>
      updateAnesAIntakeControl({
        intake_enabled: args.intakeEnabled,
        reason: args.reason,
      }),
    onSuccess: async (_saved, variables) => {
      await invalidateAnesAIntakeQueries();
      toast.success(
        variables.intakeEnabled
          ? "Opened Anes-A intake."
          : "Paused Anes-A intake.",
      );
    },
    onError: (error, variables) => {
      toast.error(
        formatActionErrorToast(
          variables.intakeEnabled ? "open Anes-A intake" : "pause Anes-A intake",
          error,
          variables.intakeEnabled
            ? "Failed to open Anes-A intake."
            : "Failed to pause Anes-A intake.",
        ),
      );
    },
  });

  return {
    invalidateAnesAIntakeQueries,
    mutation,
  };
}
