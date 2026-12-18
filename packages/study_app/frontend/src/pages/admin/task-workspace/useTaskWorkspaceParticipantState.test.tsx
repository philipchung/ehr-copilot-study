import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { useTaskWorkspaceParticipantState } from "./useTaskWorkspaceParticipantState";

describe("useTaskWorkspaceParticipantState", () => {
  it("tracks participant search, removals, and concern resolution state", () => {
    const { result } = renderHook(() => useTaskWorkspaceParticipantState());

    act(() => {
      result.current.setParticipantSearch("alice");
      result.current.setSelectedParticipantUserId("user-1");
      result.current.setParticipantRemovalTarget({
        userId: "user-2",
        displayName: "Dr. Remove",
      });
      result.current.setParticipantRemovalReason("Later identified as a participant.");
      result.current.setConcernResolutionTarget({
        taskId: "TASK-1",
        reviewerDisplayName: "Dr. Fresh",
        blockId: "block-1",
        caseId: "CASE001",
        role: "B",
        decision: "release",
      });
      result.current.setConcernResolutionReason("Protocol requires release.");
    });

    expect(result.current.participantSearch).toBe("alice");
    expect(result.current.selectedParticipantUserId).toBe("user-1");
    expect(result.current.participantRemovalTarget?.displayName).toBe("Dr. Remove");
    expect(result.current.participantRemovalReason).toBe(
      "Later identified as a participant.",
    );
    expect(result.current.concernResolutionTarget?.taskId).toBe("TASK-1");
    expect(result.current.concernResolutionReason).toBe(
      "Protocol requires release.",
    );
  });
});
