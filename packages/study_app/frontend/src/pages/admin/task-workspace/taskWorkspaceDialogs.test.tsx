import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";

import { BulkReleaseModal } from "../../../components/admin/BulkReleaseModal";
import { createTestQueryClient } from "../../../test/queryClient";
import { ReleaseImpactModal } from "../components/ReleaseImpactModal";
import { TaskWorkspaceAssignmentControlsModal } from "./TaskWorkspaceAssignmentControlsModal";
import { TaskWorkspaceConcernResolutionModal } from "./TaskWorkspaceConcernResolutionModal";

vi.mock("@tanstack/react-router", () => ({
  Link: ({ children, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => (
    <a {...props}>{children}</a>
  ),
}));

vi.mock("../../../components/common/ToastProvider", () => ({
  ToastProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  useToast: () => ({
    error: vi.fn(),
    info: vi.fn(),
    show: vi.fn(),
    success: vi.fn(),
  }),
}));

describe("task workspace dialog components", () => {
  function stubLocalStorage() {
    Object.defineProperty(window, "localStorage", {
      configurable: true,
      value: {
        getItem: vi.fn(() => null),
        setItem: vi.fn(),
        removeItem: vi.fn(),
      },
    });
  }

  it("surfaces escalated assignment concern release actions from assignment controls", () => {
    const setConcernResolutionTarget = vi.fn();
    const caseDetail = {
      additional_restriction_blocked_evaluators: [],
      assignment_history: [],
      available_participant_raters: [],
      case: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        task_cards: [],
      },
      participants: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        case_owner_user_id: "owner-1",
        participants: [],
        impacted_tasks: [
          {
            task_id: "TASK-1",
            role: "B",
            status: "task_needs_reassignment",
            task_step: "task_started",
            assignee_display_name: "Dr. Fresh",
          },
        ],
        active_assignment_concerns: [
          {
            id: "concern-1",
            task_id: "TASK-1",
            reviewer_user_id: "reviewer-1",
            reviewer_display_name: "Dr. Fresh",
            status: "escalated_to_admin",
            response_due_at: "2026-03-02T00:00:00Z",
          },
        ],
        protocol_deviation_count: 0,
      },
      task_details: [],
    };

    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <TaskWorkspaceAssignmentControlsModal
          addParticipantMutation={{
            error: null,
            isError: false,
            isPending: false,
            mutateAsync: vi.fn().mockResolvedValue(undefined),
          }}
          canEditCaseParticipants={false}
          canEditRestrictions={false}
          canOverrideExposureBlocks={false}
          canResolveAssignmentConcern
          caseDetail={caseDetail as never}
          normalizedTaskWorkspaceState={{ mode: "live", workspace: "browse" }}
          onClose={vi.fn()}
          onPlannerInputMutationCompleted={vi.fn()}
          queryState={{
            errorMessage: null,
            isError: false,
            isFetching: false,
            isLoading: false,
            retry: vi.fn(),
          }}
          selectedParticipantUserId=""
          setConcernResolutionTarget={setConcernResolutionTarget}
          setExposureOverrideTarget={vi.fn()}
          setParticipantRemovalTarget={vi.fn()}
          setSelectedParticipantUserId={vi.fn()}
          target={{
            caseId: "CASE001",
            caseLabel: "CASE001 · Example",
            blockId: "block-1",
            initialRole: "B",
          }}
        />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Release and block evaluator" }));

    expect(setConcernResolutionTarget).toHaveBeenCalledWith({
      taskId: "TASK-1",
      reviewerDisplayName: "Dr. Fresh",
      blockId: "block-1",
      caseId: "CASE001",
      role: "B",
      decision: "release",
    });
  });

  it("renders additional blocked evaluators without treating them as participants", () => {
    const caseDetail = {
      additional_restriction_blocked_evaluators: [
        {
          restricted_user_id: "excluded-1",
          restricted_username: "freshp",
          restricted_display_name: "Dr. Fresh",
          roles: ["C"],
          task_keys: ["anes_c_evaluation"],
          restriction_count: 1,
          restrictions: [
            {
              id: "restriction-1",
              case_uuid: "case-uuid-1",
              task_key: "anes_c_evaluation",
              restricted_user_id: "excluded-1",
              role: "C",
              status: "active",
              source: "manual_admin",
              reason_code: "coverage_decision",
              reason_note: "I do not cover ENT cases.",
              created_at: "2026-03-02T00:00:00Z",
              created_by_display_name: "Dr. Admin",
            },
          ],
        },
      ],
      assignment_history: [],
      available_participant_raters: [],
      case: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        task_cards: [],
      },
      participants: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        case_owner_user_id: "owner-1",
        participants: [],
        impacted_tasks: [],
        active_assignment_concerns: [],
        protocol_deviation_count: 0,
      },
      task_details: [],
    };

    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <TaskWorkspaceAssignmentControlsModal
          addParticipantMutation={{
            error: null,
            isError: false,
            isPending: false,
            mutateAsync: vi.fn().mockResolvedValue(undefined),
          }}
          canEditCaseParticipants={false}
          canEditRestrictions={false}
          canOverrideExposureBlocks={false}
          canResolveAssignmentConcern={false}
          caseDetail={caseDetail as never}
          normalizedTaskWorkspaceState={{ mode: "live", workspace: "browse" }}
          onClose={vi.fn()}
          onPlannerInputMutationCompleted={vi.fn()}
          queryState={{
            errorMessage: null,
            isError: false,
            isFetching: false,
            isLoading: false,
            retry: vi.fn(),
          }}
          selectedParticipantUserId=""
          setConcernResolutionTarget={vi.fn()}
          setExposureOverrideTarget={vi.fn()}
          setParticipantRemovalTarget={vi.fn()}
          setSelectedParticipantUserId={vi.fn()}
          target={{
            caseId: "CASE001",
            caseLabel: "CASE001 · Example",
            blockId: "block-1",
            initialRole: "B",
          }}
        />
      </QueryClientProvider>,
    );

    expect(
      screen.getByRole("heading", { name: "B/C/D blocked evaluators" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Manage case-level blocked evaluators and B/C/D task restrictions that affect rater matching.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Dr. Fresh")).toBeInTheDocument();
    expect(screen.getAllByText("Insufficient expertise").length).toBeGreaterThan(0);
    expect(screen.getByText("Anes-C note: I do not cover ENT cases.")).toBeInTheDocument();
    expect(screen.getByText("No anesthetists recorded yet.")).toBeInTheDocument();
  });

  it("renders reviewer exposure blocks and opens override actions", () => {
    const setExposureOverrideTarget = vi.fn();
    const caseDetail = {
      additional_restriction_blocked_evaluators: [],
      assignment_history: [],
      available_participant_raters: [],
      case: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        task_cards: [],
      },
      exposure_blocked_evaluators: [
        {
          reviewer_user_id: "reviewer-1",
          reviewer_username: "freshp",
          reviewer_display_name: "Dr. Fresh",
          roles: ["B"],
          task_keys: ["anes_b_evaluation"],
          sources: [{ label: "Prior patient care attestation" }],
          evidence: [
            {
              task_key: "anes_b_evaluation",
              occurred_at: "2026-03-02T00:00:00Z",
              work_state_label: "Started, incomplete",
            },
          ],
          fresh_assignment_action: { available: true, task_id: "TASK-1", role: "B" },
          reinstate_prior_work_action: { available: true, task_id: "TASK-1", role: "B" },
        },
      ],
      participants: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        case_owner_user_id: "owner-1",
        participants: [],
        impacted_tasks: [],
        active_assignment_concerns: [],
        protocol_deviation_count: 0,
      },
      task_details: [],
    };

    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <TaskWorkspaceAssignmentControlsModal
          addParticipantMutation={{
            error: null,
            isError: false,
            isPending: false,
            mutateAsync: vi.fn().mockResolvedValue(undefined),
          }}
          canEditCaseParticipants={false}
          canEditRestrictions={false}
          canOverrideExposureBlocks
          canResolveAssignmentConcern={false}
          caseDetail={caseDetail as never}
          normalizedTaskWorkspaceState={{ mode: "live", workspace: "browse" }}
          onClose={vi.fn()}
          onPlannerInputMutationCompleted={vi.fn()}
          queryState={{
            errorMessage: null,
            isError: false,
            isFetching: false,
            isLoading: false,
            retry: vi.fn(),
          }}
          selectedParticipantUserId=""
          setConcernResolutionTarget={vi.fn()}
          setExposureOverrideTarget={setExposureOverrideTarget}
          setParticipantRemovalTarget={vi.fn()}
          setSelectedParticipantUserId={vi.fn()}
          target={{
            caseId: "CASE001",
            caseLabel: "CASE001 · Example",
            blockId: "block-1",
            initialRole: "B",
          }}
        />
      </QueryClientProvider>,
    );

    expect(screen.getByRole("heading", { name: "Exposure Blocks" })).toBeInTheDocument();
    expect(screen.getByText("Dr. Fresh")).toBeInTheDocument();
    expect(screen.getByText("Sources: Prior patient care attestation")).toBeInTheDocument();
    expect(
      screen.getByText("Evidence: Anes B Evaluation · Started, incomplete"),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Fresh Assignment" }));
    fireEvent.click(screen.getByRole("button", { name: "Reinstate Prior Work" }));

    expect(setExposureOverrideTarget).toHaveBeenCalledWith({
      action: "fresh_assignment",
      caseId: "CASE001",
      reviewerDisplayName: "Dr. Fresh",
      reviewerUserId: "reviewer-1",
    });
    expect(setExposureOverrideTarget).toHaveBeenCalledWith({
      action: "reinstate_prior_work",
      caseId: "CASE001",
      reviewerDisplayName: "Dr. Fresh",
      reviewerUserId: "reviewer-1",
    });
  });

  it("renders locked completed reviewer exposure rows as read-only", () => {
    const setExposureOverrideTarget = vi.fn();
    const lockedReason =
      "Completed locked reviewer work cannot be overridden from this workspace.";
    const caseDetail = {
      additional_restriction_blocked_evaluators: [],
      assignment_history: [],
      available_participant_raters: [],
      case: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        task_cards: [],
      },
      exposure_blocked_evaluators: [
        {
          reviewer_user_id: "reviewer-locked",
          reviewer_username: "lockedp",
          reviewer_display_name: "Dr. Locked",
          roles: ["C"],
          task_keys: ["anes_c_evaluation"],
          evidence: [
            {
              task_key: "anes_c_evaluation",
              work_state: "completed_locked",
              work_state_label: "Completed locked reviewer work",
            },
          ],
          fresh_assignment_action: {
            available: false,
            disabled_reason: lockedReason,
            role: "C",
            task_id: "TASK-LOCKED",
          },
          reinstate_prior_work_action: {
            available: false,
            disabled_reason: lockedReason,
            role: "C",
            task_id: "TASK-LOCKED",
          },
        },
      ],
      participants: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        case_owner_user_id: "owner-1",
        participants: [],
        impacted_tasks: [],
        active_assignment_concerns: [],
        protocol_deviation_count: 0,
      },
      task_details: [],
    };

    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <TaskWorkspaceAssignmentControlsModal
          addParticipantMutation={{
            error: null,
            isError: false,
            isPending: false,
            mutateAsync: vi.fn().mockResolvedValue(undefined),
          }}
          canEditCaseParticipants={false}
          canEditRestrictions={false}
          canOverrideExposureBlocks
          canResolveAssignmentConcern={false}
          caseDetail={caseDetail as never}
          normalizedTaskWorkspaceState={{ mode: "live", workspace: "browse" }}
          onClose={vi.fn()}
          onPlannerInputMutationCompleted={vi.fn()}
          queryState={{
            errorMessage: null,
            isError: false,
            isFetching: false,
            isLoading: false,
            retry: vi.fn(),
          }}
          selectedParticipantUserId=""
          setConcernResolutionTarget={vi.fn()}
          setExposureOverrideTarget={setExposureOverrideTarget}
          setParticipantRemovalTarget={vi.fn()}
          setSelectedParticipantUserId={vi.fn()}
          target={{
            caseId: "CASE001",
            caseLabel: "CASE001 · Example",
            blockId: "block-1",
            initialRole: "C",
          }}
        />
      </QueryClientProvider>,
    );

    expect(screen.getByText("Dr. Locked")).toBeInTheDocument();
    expect(
      screen.getByText("Evidence: Anes C Evaluation · Completed locked reviewer work"),
    ).toBeInTheDocument();
    expect(screen.getByText(`Override unavailable: ${lockedReason}`)).toBeInTheDocument();

    const freshButton = screen.getByRole("button", { name: "Fresh Assignment" });
    const reinstateButton = screen.getByRole("button", { name: "Reinstate Prior Work" });
    expect(freshButton).toBeDisabled();
    expect(freshButton).toHaveAttribute("title", lockedReason);
    expect(reinstateButton).toBeDisabled();
    expect(reinstateButton).toHaveAttribute("title", lockedReason);

    fireEvent.click(freshButton);
    fireEvent.click(reinstateButton);
    expect(setExposureOverrideTarget).not.toHaveBeenCalled();
  });

  it("uses the active B/C/D role detail to decide restriction editability", () => {
    const caseDetail = {
      additional_restriction_blocked_evaluators: [],
      assignment_history: [],
      available_participant_raters: [],
      case: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        task_cards: [],
      },
      participants: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        case_owner_user_id: "owner-1",
        participants: [],
        impacted_tasks: [],
        active_assignment_concerns: [],
        protocol_deviation_count: 0,
      },
      task_details: [
        {
          task_id: "TASK-B",
          task_key: "anes_b_evaluation",
          role: "B",
          label: "Anes-B Evaluation",
          immutable: true,
          active_restrictions: [],
          active_restriction_count: 0,
          candidate_users: [
            {
              user_id: "candidate-1",
              username: "candidate1",
              display_name: "Candidate One",
            },
          ],
          current: null,
          planned: null,
        },
        {
          task_id: "TASK-C",
          task_key: "anes_c_evaluation",
          role: "C",
          label: "Anes-C Evaluation",
          immutable: false,
          active_restrictions: [],
          active_restriction_count: 0,
          candidate_users: [
            {
              user_id: "candidate-2",
              username: "candidate2",
              display_name: "Candidate Two",
            },
          ],
          current: null,
          planned: null,
        },
      ],
    };

    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <TaskWorkspaceAssignmentControlsModal
          addParticipantMutation={{
            error: null,
            isError: false,
            isPending: false,
            mutateAsync: vi.fn().mockResolvedValue(undefined),
          }}
          canEditCaseParticipants={false}
          canEditRestrictions={true}
          canOverrideExposureBlocks={false}
          canResolveAssignmentConcern={false}
          caseDetail={caseDetail as never}
          normalizedTaskWorkspaceState={{ mode: "preview" }}
          onClose={vi.fn()}
          onPlannerInputMutationCompleted={vi.fn()}
          queryState={{
            errorMessage: null,
            isError: false,
            isFetching: false,
            isLoading: false,
            retry: vi.fn(),
          }}
          restrictionMutationContext={{
            mode: "preview",
            block_id: "block-1",
            working_draft: true,
            working_draft_id: "draft-1",
            working_draft_token: "draft-token-1",
          }}
          selectedParticipantUserId=""
          setConcernResolutionTarget={vi.fn()}
          setExposureOverrideTarget={vi.fn()}
          setParticipantRemovalTarget={vi.fn()}
          setSelectedParticipantUserId={vi.fn()}
          target={{
            caseId: "CASE001",
            caseLabel: "CASE001 · Example",
            blockId: "block-1",
            initialRole: "B",
          }}
        />
      </QueryClientProvider>,
    );

    expect(screen.queryByLabelText("Add restricted rater")).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "Anes-B task restrictions can only be edited while the task is mutable. Locked, submitted, or non-applicable tasks are not recomputed.",
      ),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Anes-C" }));

    expect(screen.getByLabelText("Add restricted rater")).toBeEnabled();
    expect(
      screen.queryByText(
        "Anes-B task restrictions can only be edited while the task is mutable. Locked, submitted, or non-applicable tasks are not recomputed.",
      ),
    ).not.toBeInTheDocument();
  });

  it("adds an Anes-A anesthetist through an explicit Add action", () => {
    const addParticipant = vi.fn().mockResolvedValue(undefined);
    const setSelectedParticipantUserId = vi.fn();
    const caseDetail = {
      additional_restriction_blocked_evaluators: [],
      assignment_history: [],
      available_participant_raters: [
        {
          id: "rater-1",
          username: "freshp",
          display_name: "Dr. Fresh",
        },
      ],
      case: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        task_cards: [],
      },
      participants: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        case_owner_user_id: "owner-1",
        participants: [],
        impacted_tasks: [],
        active_assignment_concerns: [],
        protocol_deviation_count: 0,
      },
      task_details: [],
    };

    const { rerender } = render(
      <QueryClientProvider client={createTestQueryClient()}>
        <TaskWorkspaceAssignmentControlsModal
          addParticipantMutation={{
            error: null,
            isError: false,
            isPending: false,
            mutateAsync: addParticipant,
          }}
          canEditCaseParticipants
          canEditRestrictions={false}
          canOverrideExposureBlocks={false}
          canResolveAssignmentConcern={false}
          caseDetail={caseDetail as never}
          normalizedTaskWorkspaceState={{ mode: "live", workspace: "browse" }}
          onClose={vi.fn()}
          onPlannerInputMutationCompleted={vi.fn()}
          queryState={{
            errorMessage: null,
            isError: false,
            isFetching: false,
            isLoading: false,
            retry: vi.fn(),
          }}
          selectedParticipantUserId=""
          setConcernResolutionTarget={vi.fn()}
          setExposureOverrideTarget={vi.fn()}
          setParticipantRemovalTarget={vi.fn()}
          setSelectedParticipantUserId={setSelectedParticipantUserId}
          target={{
            caseId: "CASE001",
            caseLabel: "CASE001 · Example",
            blockId: "block-1",
            initialRole: "B",
          }}
        />
      </QueryClientProvider>,
    );

    const participantSelect = screen.getByDisplayValue("Select anesthetist");
    expect(participantSelect).toBeEnabled();
    expect(screen.getByRole("button", { name: "Add" })).toBeDisabled();

    fireEvent.change(participantSelect, {
      target: { value: "rater-1" },
    });

    expect(setSelectedParticipantUserId).toHaveBeenCalledWith("rater-1");
    expect(addParticipant).not.toHaveBeenCalled();

    rerender(
      <QueryClientProvider client={createTestQueryClient()}>
        <TaskWorkspaceAssignmentControlsModal
          addParticipantMutation={{
            error: null,
            isError: false,
            isPending: false,
            mutateAsync: addParticipant,
          }}
          canEditCaseParticipants
          canEditRestrictions={false}
          canOverrideExposureBlocks={false}
          canResolveAssignmentConcern={false}
          caseDetail={caseDetail as never}
          normalizedTaskWorkspaceState={{ mode: "live", workspace: "browse" }}
          onClose={vi.fn()}
          onPlannerInputMutationCompleted={vi.fn()}
          queryState={{
            errorMessage: null,
            isError: false,
            isFetching: false,
            isLoading: false,
            retry: vi.fn(),
          }}
          selectedParticipantUserId="rater-1"
          setConcernResolutionTarget={vi.fn()}
          setExposureOverrideTarget={vi.fn()}
          setParticipantRemovalTarget={vi.fn()}
          setSelectedParticipantUserId={setSelectedParticipantUserId}
          target={{
            caseId: "CASE001",
            caseLabel: "CASE001 · Example",
            blockId: "block-1",
            initialRole: "B",
          }}
        />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Add" }));

    expect(addParticipant).toHaveBeenCalledWith({
      caseId: "CASE001",
      userId: "rater-1",
      displayName: "Dr. Fresh",
    });
  });

  it("allows removing secondary Anes-A anesthetists while protecting the primary assignee", () => {
    const setParticipantRemovalTarget = vi.fn();
    const caseDetail = {
      additional_restriction_blocked_evaluators: [],
      assignment_history: [],
      available_participant_raters: [],
      case: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        task_cards: [],
      },
      participants: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        case_owner_user_id: "owner-1",
        participants: [
          {
            user_id: "owner-1",
            username: "owner",
            display_name: "Dr. Owner",
            added_at: "2026-03-02T00:00:00Z",
            added_by_display_name: "System",
          },
          {
            user_id: "participant-1",
            username: "freshp",
            display_name: "Dr. Fresh",
            added_at: "2026-03-02T00:00:00Z",
            added_by_display_name: "Dr. Admin",
          },
        ],
        impacted_tasks: [],
        active_assignment_concerns: [],
        protocol_deviation_count: 0,
      },
      task_details: [],
    };

    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <TaskWorkspaceAssignmentControlsModal
          addParticipantMutation={{
            error: null,
            isError: false,
            isPending: false,
            mutateAsync: vi.fn().mockResolvedValue(undefined),
          }}
          canEditCaseParticipants
          canEditRestrictions={false}
          canOverrideExposureBlocks={false}
          canResolveAssignmentConcern={false}
          caseDetail={caseDetail as never}
          normalizedTaskWorkspaceState={{ mode: "live", workspace: "browse" }}
          onClose={vi.fn()}
          onPlannerInputMutationCompleted={vi.fn()}
          queryState={{
            errorMessage: null,
            isError: false,
            isFetching: false,
            isLoading: false,
            retry: vi.fn(),
          }}
          selectedParticipantUserId=""
          setConcernResolutionTarget={vi.fn()}
          setExposureOverrideTarget={vi.fn()}
          setParticipantRemovalTarget={setParticipantRemovalTarget}
          setSelectedParticipantUserId={vi.fn()}
          target={{
            caseId: "CASE001",
            caseLabel: "CASE001 · Example",
            blockId: "block-1",
            initialRole: "B",
          }}
        />
      </QueryClientProvider>,
    );

    expect(screen.getByText("Anes-A assignee")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Remove Dr. Owner from case anesthetists" }),
    ).not.toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "Remove Dr. Fresh from case anesthetists" }),
    );

    expect(setParticipantRemovalTarget).toHaveBeenCalledWith({
      userId: "participant-1",
      displayName: "Dr. Fresh",
    });
  });

  it("distinguishes read-only planner previews from stale planner previews", () => {
    const caseDetail = {
      additional_restriction_blocked_evaluators: [],
      assignment_history: [],
      available_participant_raters: [],
      case: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        task_cards: [],
      },
      participants: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        case_owner_user_id: "owner-1",
        participants: [],
        impacted_tasks: [],
        active_assignment_concerns: [],
        protocol_deviation_count: 0,
      },
      task_details: [],
    };
    const baseProps = {
      addParticipantMutation: {
        error: null,
        isError: false,
        isPending: false,
        mutateAsync: vi.fn().mockResolvedValue(undefined),
      },
      canEditCaseParticipants: false,
      canEditRestrictions: false,
      canOverrideExposureBlocks: false,
      canResolveAssignmentConcern: false,
      caseDetail: caseDetail as never,
      onClose: vi.fn(),
      onPlannerInputMutationCompleted: vi.fn(),
      queryState: {
        errorMessage: null,
        isError: false,
        isFetching: false,
        isLoading: false,
        retry: vi.fn(),
      },
      selectedParticipantUserId: "",
      setConcernResolutionTarget: vi.fn(),
      setExposureOverrideTarget: vi.fn(),
      setParticipantRemovalTarget: vi.fn(),
      setSelectedParticipantUserId: vi.fn(),
      target: {
        caseId: "CASE001",
        caseLabel: "CASE001 · Example",
        blockId: "block-1",
        initialRole: "B" as const,
      },
    };

    const { rerender } = render(
      <QueryClientProvider client={createTestQueryClient()}>
        <TaskWorkspaceAssignmentControlsModal
          {...baseProps}
          normalizedTaskWorkspaceState={{
            mode: "preview",
            plan_selection: "latest_saved",
            workspace: "planner",
          }}
        />
      </QueryClientProvider>,
    );

    expect(
      screen.getByText(
        "Switch from the latest saved plan to the current Planner Studio working draft before editing case anesthetists.",
      ),
    ).toBeInTheDocument();

    rerender(
      <QueryClientProvider client={createTestQueryClient()}>
        <TaskWorkspaceAssignmentControlsModal
          {...baseProps}
          normalizedTaskWorkspaceState={{
            mode: "preview",
            workspace: "planner",
          }}
        />
      </QueryClientProvider>,
    );

    expect(
      screen.getByText("Refresh the Assignment Plan before editing case anesthetists."),
    ).toBeInTheDocument();
  });

  it("explains when task restrictions are read-only because the selected task is immutable", () => {
    const caseDetail = {
      additional_restriction_blocked_evaluators: [],
      assignment_history: [],
      available_participant_raters: [],
      case: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        task_cards: [],
      },
      participants: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        case_owner_user_id: "owner-1",
        participants: [],
        impacted_tasks: [],
        active_assignment_concerns: [],
        protocol_deviation_count: 0,
      },
      task_details: [
        {
          active_restriction_count: 0,
          active_restrictions: [],
          candidate_count: 0,
          candidate_users: [],
          case_id: "CASE001",
          case_uuid: "case-uuid-1",
          immutable: true,
          label: "Anes-B Evaluation",
          role: "B",
          task_id: "TASK-1",
          task_key: "anes_b_evaluation",
        },
      ],
    };

    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <TaskWorkspaceAssignmentControlsModal
          addParticipantMutation={{
            error: null,
            isError: false,
            isPending: false,
            mutateAsync: vi.fn().mockResolvedValue(undefined),
          }}
          canEditCaseParticipants={false}
          canEditRestrictions
          canOverrideExposureBlocks={false}
          canResolveAssignmentConcern={false}
          caseDetail={caseDetail as never}
          normalizedTaskWorkspaceState={{
            mode: "preview",
            workspace: "planner",
          }}
          onClose={vi.fn()}
          onPlannerInputMutationCompleted={vi.fn()}
          queryState={{
            errorMessage: null,
            isError: false,
            isFetching: false,
            isLoading: false,
            retry: vi.fn(),
          }}
          restrictionMutationContext={{
            block_id: "block-1",
            mode: "preview",
            working_draft: true,
          }}
          selectedParticipantUserId=""
          setConcernResolutionTarget={vi.fn()}
          setExposureOverrideTarget={vi.fn()}
          setParticipantRemovalTarget={vi.fn()}
          setSelectedParticipantUserId={vi.fn()}
          target={{
            caseId: "CASE001",
            caseLabel: "CASE001 · Example",
            blockId: "block-1",
            initialRole: "B",
          }}
        />
      </QueryClientProvider>,
    );

    expect(
      screen.getByText(
        "Anes-B task restrictions can only be edited while the task is mutable. Locked, submitted, or non-applicable tasks are not recomputed.",
      ),
    ).toBeInTheDocument();
  });

  it("renders affected B/C/D tasks from task details with planned preview evaluator", () => {
    const caseDetail = {
      additional_restriction_blocked_evaluators: [],
      assignment_history: [],
      available_participant_raters: [],
      case: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        task_cards: [],
      },
      participants: {
        case_id: "CASE001",
        case_uuid: "case-uuid-1",
        case_display_name: "CASE001 · Example",
        case_owner_user_id: "owner-1",
        participants: [],
        impacted_tasks: [],
        active_assignment_concerns: [],
        protocol_deviation_count: 0,
      },
      task_details: [
        {
          active_assignment_concern_status: null,
          active_restriction_count: 0,
          active_restrictions: [],
          candidate_count: 1,
          candidate_users: [],
          current: {
            assignee_display_name: null,
            assignee_user_id: null,
            status: "task_needs_reassignment",
            task_id: "TASK-B",
            task_step: "assigned",
          },
          immutable: false,
          label: "Anes-B Evaluation",
          planned: {
            assignee_display_name: "Dr. Planned",
            assignee_user_id: "planned-1",
            status: "task_assigned",
            task_id: "TASK-B",
            task_step: "assigned",
          },
          role: "B",
          task_key: "anes_b_evaluation",
        },
        {
          active_assignment_concern_status: null,
          active_restriction_count: 0,
          active_restrictions: [],
          candidate_count: 0,
          candidate_users: [],
          current: {
            assignee_display_name: "Dr. Current",
            assignee_user_id: "current-1",
            status: "task_needs_reassignment",
            task_id: "TASK-D",
            task_step: "assigned",
          },
          immutable: false,
          label: "Anes-D Evaluation",
          planned: {
            assignee_display_name: null,
            assignee_user_id: null,
            status: "task_needs_assignment",
            task_id: "TASK-D",
            task_step: "assigned",
          },
          role: "D",
          task_key: "anes_d_evaluation",
        },
      ],
    };

    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <TaskWorkspaceAssignmentControlsModal
          addParticipantMutation={{
            error: null,
            isError: false,
            isPending: false,
            mutateAsync: vi.fn().mockResolvedValue(undefined),
          }}
          canEditCaseParticipants={false}
          canEditRestrictions={false}
          canOverrideExposureBlocks={false}
          canResolveAssignmentConcern={false}
          caseDetail={caseDetail as never}
          normalizedTaskWorkspaceState={{
            mode: "preview",
            workspace: "planner",
          }}
          onClose={vi.fn()}
          onPlannerInputMutationCompleted={vi.fn()}
          queryState={{
            errorMessage: null,
            isError: false,
            isFetching: false,
            isLoading: false,
            retry: vi.fn(),
          }}
          selectedParticipantUserId=""
          setConcernResolutionTarget={vi.fn()}
          setExposureOverrideTarget={vi.fn()}
          setParticipantRemovalTarget={vi.fn()}
          setSelectedParticipantUserId={vi.fn()}
          target={{
            caseId: "CASE001",
            caseLabel: "CASE001 · Example",
            blockId: "block-1",
            initialRole: "B",
          }}
        />
      </QueryClientProvider>,
    );

    expect(
      screen.getByRole("heading", { name: "Affected B/C/D tasks" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Current: Unassigned -> Planned: Dr. Planned"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Current: Dr. Current -> Planned: Needs Assignment"),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Open").length).toBeGreaterThan(0);
  });

  it("renders release and bulk-release confirmation flows", () => {
    stubLocalStorage();
    const onConfirmRelease = vi.fn();
    const onConfirmBulk = vi.fn();

    render(
      <>
        <ReleaseImpactModal
          title="Release Impact · Anes-B"
          reason="Needs Assignment"
          onReasonChange={vi.fn()}
          preview={{
            target_task: {
              task_id: "TASK-1",
              case_id: "CASE001",
              case_display_name: "CASE001 · Example",
              role: "B",
              assignee_display_name: "Dr. Reviewer",
            },
            affected_tasks: [],
            affected_assignments: [],
            affected_task_count: 1,
            affected_assignment_count: 1,
            requires_destructive_confirmation: true,
            started_work: true,
          } as never}
          loading={false}
          onConfirm={onConfirmRelease}
          onClose={vi.fn()}
        />
        <BulkReleaseModal
          taskIds={["TASK-1", "TASK-2"]}
          reason="Bulk reassignment"
          onReasonChange={vi.fn()}
          preview={{
            affected_tasks: [],
            affected_assignments: [],
            affected_task_count: 2,
            affected_assignment_count: 2,
            requires_destructive_confirmation: true,
            started_work: true,
          } as never}
          loading={false}
          onConfirm={onConfirmBulk}
          onClose={vi.fn()}
          roleLabel={(role) => `Anes-${role}`}
          formatDateTimeLabel={(value) => value ?? "—"}
        />
      </>,
    );

    expect(
      screen.getByText(
        "This release includes started or in-progress reviewer work. The task will be removed from the current rater and any unsubmitted local work in that browser will not be submitted.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "This bulk release includes started or in-progress reviewer work. The selected tasks will be removed from current raters and any unsubmitted local work in those browsers will not be submitted.",
      ),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm release" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm bulk release" }));

    expect(onConfirmRelease).toHaveBeenCalledTimes(1);
    expect(onConfirmBulk).toHaveBeenCalledTimes(1);
  });

  it("disables release confirmation when authority can no longer confirm", () => {
    render(
      <>
        <ReleaseImpactModal
          title="Release Impact · Anes-B"
          reason="Needs Assignment"
          canConfirm={false}
          onReasonChange={vi.fn()}
          preview={{
            target_task: {
              task_id: "TASK-1",
              case_id: "CASE001",
              case_display_name: "CASE001 · Example",
              role: "B",
              assignee_display_name: "Dr. Reviewer",
            },
            affected_tasks: [],
            affected_assignments: [],
            affected_task_count: 1,
            affected_assignment_count: 1,
          } as never}
          loading={false}
          onConfirm={vi.fn()}
          onClose={vi.fn()}
        />
        <BulkReleaseModal
          taskIds={["TASK-1", "TASK-2"]}
          reason="Bulk reassignment"
          canConfirm={false}
          onReasonChange={vi.fn()}
          preview={{
            affected_tasks: [],
            affected_assignments: [],
            affected_task_count: 2,
            affected_assignment_count: 2,
          } as never}
          loading={false}
          onConfirm={vi.fn()}
          onClose={vi.fn()}
          roleLabel={(role) => `Anes-${role}`}
          formatDateTimeLabel={(value) => value ?? "—"}
        />
      </>,
    );

    expect(screen.getByRole("button", { name: "Confirm release" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Confirm bulk release" })).toBeDisabled();
  });

  it("requires a reason before allowing assignment concern resolution", () => {
    render(
      <TaskWorkspaceConcernResolutionModal
        concernResolutionReason=""
        concernResolutionTarget={{
          taskId: "TASK-1",
          reviewerDisplayName: "Dr. Fresh",
          blockId: "block-1",
          caseId: "CASE001",
          role: "B",
          decision: "release",
        }}
        error={null}
        isPending={false}
        onConfirm={vi.fn()}
        setConcernResolutionReason={vi.fn()}
        setConcernResolutionTarget={vi.fn()}
      />,
    );

    expect(screen.getByRole("button", { name: "Release and Block Evaluator" })).toBeDisabled();
  });
});
