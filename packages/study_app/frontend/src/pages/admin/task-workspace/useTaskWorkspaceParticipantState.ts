import { useState } from "react";

import type {
  AssignmentControlsTarget,
  ConcernResolutionTarget,
  ParticipantRemovalTarget,
} from "./taskWorkspaceTypes";

export function useTaskWorkspaceParticipantState() {
  const [assignmentControlsTarget, setAssignmentControlsTarget] =
    useState<AssignmentControlsTarget>(null);
  const [participantSearch, setParticipantSearch] = useState("");
  const [selectedParticipantUserId, setSelectedParticipantUserId] = useState("");
  const [participantRemovalTarget, setParticipantRemovalTarget] =
    useState<ParticipantRemovalTarget>(null);
  const [participantRemovalReason, setParticipantRemovalReason] = useState("");
  const [concernResolutionTarget, setConcernResolutionTarget] =
    useState<ConcernResolutionTarget>(null);
  const [concernResolutionReason, setConcernResolutionReason] = useState("");

  return {
    assignmentControlsTarget,
    concernResolutionReason,
    concernResolutionTarget,
    participantRemovalReason,
    participantRemovalTarget,
    participantSearch,
    selectedParticipantUserId,
    setAssignmentControlsTarget,
    setConcernResolutionReason,
    setConcernResolutionTarget,
    setParticipantRemovalReason,
    setParticipantRemovalTarget,
    setParticipantSearch,
    setSelectedParticipantUserId,
  };
}
