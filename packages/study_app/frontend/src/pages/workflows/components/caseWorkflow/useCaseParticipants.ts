import { useMemo, useState } from "react";

import { useMutation, useQuery } from "@tanstack/react-query";

import { queryKeys } from "../../../../api/queryKeys";
import {
  addCaseParticipant,
  getCaseParticipants,
  listActiveRaters,
  removeCaseParticipant,
} from "../../../../api/workflows";
import { useToast } from "../../../../components/common/ToastProvider";

export type ParticipantRemovalTarget = {
  displayName: string;
  userId: string;
};

export function useCaseParticipants(args: {
  caseId: string;
  caseOwnerUserId?: string | null;
  isAdminView: boolean;
  onParticipantsChanged: () => Promise<void>;
}) {
  const toast = useToast();
  const [selectedParticipantUserId, setSelectedParticipantUserId] = useState("");
  const [participantRemovalTarget, setParticipantRemovalTarget] =
    useState<ParticipantRemovalTarget | null>(null);
  const [participantRemovalReason, setParticipantRemovalReason] = useState("");

  const participantsQuery = useQuery({
    queryKey: queryKeys.cases.participants(args.caseId),
    queryFn: () => getCaseParticipants(args.caseId),
    enabled: !args.isAdminView,
  });
  const ratersQuery = useQuery({
    queryKey: queryKeys.tasks.activeRaters(),
    queryFn: listActiveRaters,
    enabled: !args.isAdminView,
  });

  const addParticipantMutation = useMutation({
    mutationFn: (variables: { userId: string; displayName: string }) =>
      addCaseParticipant(args.caseId, variables.userId),
    onSuccess: async (_data, variables) => {
      setSelectedParticipantUserId("");
      await args.onParticipantsChanged();
      toast.success(`Added ${variables.displayName} to the case anesthetist list.`);
    },
  });
  const removeParticipantMutation = useMutation({
    mutationFn: (variables: { userId: string; reason: string; displayName: string }) =>
      removeCaseParticipant(args.caseId, variables.userId, variables.reason),
    onSuccess: async (_data, variables) => {
      setParticipantRemovalTarget(null);
      setParticipantRemovalReason("");
      await args.onParticipantsChanged();
      toast.success(`Removed ${variables.displayName} from the case anesthetist list.`);
    },
  });

  const activeParticipants = participantsQuery.data?.participants ?? [];
  const caseOwnerUserId =
    participantsQuery.data?.case_owner_user_id ?? args.caseOwnerUserId ?? null;
  const activeParticipantsSorted = useMemo(() => {
    return [...activeParticipants].sort((left, right) => {
      if (left.user_id === caseOwnerUserId) {
        return -1;
      }
      if (right.user_id === caseOwnerUserId) {
        return 1;
      }
      return left.display_name.localeCompare(right.display_name);
    });
  }, [activeParticipants, caseOwnerUserId]);
  const activeParticipantIds = new Set(activeParticipants.map((participant) => participant.user_id));
  const availableRaters = useMemo(
    () =>
      [...(ratersQuery.data ?? [])]
        .filter((rater) => !activeParticipantIds.has(rater.id))
        .sort((left, right) => left.display_name.localeCompare(right.display_name)),
    [activeParticipantIds, ratersQuery.data],
  );

  return {
    activeParticipantsSorted,
    addParticipantMutation,
    availableRaters,
    caseOwnerUserId,
    participantRemovalReason,
    participantRemovalTarget,
    participantsQuery,
    ratersQuery,
    removeParticipantMutation,
    selectedParticipantUserId,
    setParticipantRemovalReason,
    setParticipantRemovalTarget,
    setSelectedParticipantUserId,
  };
}

export type CaseParticipantsController = ReturnType<typeof useCaseParticipants>;
