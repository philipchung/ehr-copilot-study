import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { queryKeys } from "../../../api/queryKeys";
import { createDeferred } from "../../../test/async";
import { createTestQueryClient } from "../../../test/queryClient";
import { renderWithQueryClient } from "../../../test/render";
import { WorkspaceDialogs } from "./WorkspaceDialogs";

const getBlockIntakeHistoryMock = vi.fn();

vi.mock("../../../api/admin", async () => {
  const actual = await vi.importActual<typeof import("../../../api/admin")>("../../../api/admin");
  return {
    ...actual,
    getBlockIntakeHistory: (...args: unknown[]) => getBlockIntakeHistoryMock(...args),
  };
});

vi.mock("./TaskWorkspaceBlockPickerModal", () => ({
  TaskWorkspaceBlockPickerModal: () => <div data-testid="task-block-picker-modal" />,
}));

vi.mock("./TaskWorkspaceConcernResolutionModal", () => ({
  TaskWorkspaceConcernResolutionModal: () => <div data-testid="task-concern-resolution-modal" />,
}));

vi.mock("./TaskWorkspaceAssignmentControlsModal", () => ({
  TaskWorkspaceAssignmentControlsModal: (props: {
    canEditCaseParticipants: boolean;
    canEditRestrictions: boolean;
    canOverrideExposureBlocks: boolean;
    onClose: () => void;
    setExposureOverrideTarget: (target: {
      action: "fresh_assignment";
      caseId: string;
      reviewerDisplayName: string;
      reviewerUserId: string;
    }) => void;
    target: { caseLabel: string };
  }) => (
    <div data-testid="task-assignment-controls-modal">
      <span>{props.target.caseLabel}</span>
      <span>{props.canEditCaseParticipants ? "case-edit" : "case-readonly"}</span>
      <span>{props.canEditRestrictions ? "restrictions-edit" : "restrictions-readonly"}</span>
      <span>{props.canOverrideExposureBlocks ? "exposure-edit" : "exposure-readonly"}</span>
      <button
        type="button"
        onClick={() =>
          props.setExposureOverrideTarget({
            action: "fresh_assignment",
            caseId: "CASE001",
            reviewerDisplayName: "Dr. Exposure",
            reviewerUserId: "reviewer-1",
          })
        }
      >
        Open exposure override
      </button>
      <button type="button" onClick={props.onClose}>
        Close controls
      </button>
    </div>
  ),
}));

vi.mock("./TaskWorkspaceParticipantRemovalModal", () => ({
  TaskWorkspaceParticipantRemovalModal: () => <div data-testid="task-participant-removal-modal" />,
}));

vi.mock("../components/ReleaseImpactModal", () => ({
  ReleaseImpactModal: (props: {
    canConfirm?: boolean;
  }) => (
    <div data-testid="release-impact-modal">
      <span>{props.canConfirm ? "authority-valid" : "authority-invalid"}</span>
    </div>
  ),
}));

vi.mock("../../../components/admin/BulkReleaseModal", () => ({
  BulkReleaseModal: (props: {
    canConfirm?: boolean;
    taskIds: string[];
  }) => (
    <div data-testid="bulk-release-modal">
      {props.taskIds.join(",")}
      <span>{props.canConfirm ? "bulk-authority-valid" : "bulk-authority-invalid"}</span>
    </div>
  ),
}));

vi.mock("../AdminBlockIntakeHistoryModal", () => ({
  AdminBlockIntakeHistoryModal: (props: {
    blockLabel: string | null;
    isLoading: boolean;
    items: Array<{ reason?: string | null; actor_display_name?: string | null }>;
    isOpen: boolean;
  }) =>
    props.isOpen ? (
      <div>
        <div>{props.blockLabel}</div>
        {props.isLoading ? <div>Loading intake history…</div> : null}
        {props.items.map((item, index) => (
          <div key={index}>
            <span>{item.reason}</span>
            <span>{item.actor_display_name}</span>
          </div>
        ))}
      </div>
    ) : null,
}));

function releaseTarget(overrides: {
  role?: "B" | "C" | "D";
  task_id?: string;
  task_uuid?: string;
} = {}) {
  const suffix = overrides.task_id === "TASK-2" ? "2" : "1";
  return {
    assignee_user_id: `user-${suffix}`,
    assignment_decision_id: `assignment-${suffix}`,
    authority_key: `authority-${suffix}`,
    role: overrides.role ?? "B",
    task_id: overrides.task_id ?? "TASK-1",
    task_uuid: overrides.task_uuid ?? "task-uuid-1",
    task_work_artifact_id: `artifact-${suffix}`,
  };
}

function workspaceReleaseTarget(overrides: {
  role?: "B" | "C" | "D";
  taskId?: string;
  taskUuid?: string;
  willEnsureRestrictions?: boolean;
} = {}) {
  const suffix = overrides.taskId === "TASK-2" ? "2" : "1";
  return {
    assigneeUserId: `user-${suffix}`,
    assignmentDecisionId: `assignment-${suffix}`,
    authorityKey: `authority-${suffix}`,
    taskId: overrides.taskId ?? "TASK-1",
    taskUuid: overrides.taskUuid ?? "task-uuid-1",
    taskWorkArtifactId: `artifact-${suffix}`,
    role: overrides.role ?? "B",
    caseId: "CASE001",
    caseDisplayName: "CASE001 · Example",
    willEnsureRestrictions: overrides.willEnsureRestrictions ?? false,
  };
}

function createQueryClient() {
  return createTestQueryClient();
}

type WorkspaceDialogsProps = Parameters<typeof WorkspaceDialogs>[0];

function buildProps(): WorkspaceDialogsProps {
  return {
    addParticipantMutation: {
      error: null,
      isError: false,
      isPending: false,
      mutateAsync: vi.fn(),
    },
    assignmentControlsTarget: null,
    blockPickerGroups: [],
    blockPickerOpen: false,
    bulkReleaseDialog: null,
    bulkReleaseDialogCanConfirm: false,
    caseDetail: null,
    caseDetailQuery: {
      data: undefined,
      isError: false,
      isFetching: false,
      isLoading: false,
      retry: vi.fn(),
    },
    capabilities: {
      canEditPlannerRestrictions: false,
      canOpenDraftIssues: false,
      canRecomputePlannerDraft: false,
      canPublishPlannerDraft: false,
      canReleaseLiveTask: true,
      canReleaseTaskCards: false,
      canManageCaseParticipants: true,
      canResolveAssignmentConcern: true,
    },
    concernResolutionReason: "",
    concernResolutionTarget: null,
    exposureOverrideMutation: {
      error: null,
      isError: false,
      isPending: false,
      mutateAsync: vi.fn(),
    },
    mode: "live",
    normalizedTaskWorkspaceState: { mode: "live" } as never,
    onConfirmBulkRelease: vi.fn(),
    onConfirmConcernResolution: vi.fn(),
    onConfirmParticipantRemoval: vi.fn(),
    onConfirmRelease: vi.fn(),
    onPlannerInputMutationCompleted: vi.fn(),
    participantRemovalReason: "",
    participantRemovalTarget: null,
    preview: null,
    previewUnassignableCases: [],
    releaseDialog: null,
    releaseDialogCanConfirm: false,
    removeParticipantMutation: {
      error: null,
      isError: false,
      isPending: false,
      mutateAsync: vi.fn(),
    },
    resolveConcernMutation: {
      error: null,
      isError: false,
      isPending: false,
      mutateAsync: vi.fn(),
    },
    search: {} as never,
    selectedBlock: null,
    selectedBlockIntakeHistoryTarget: null,
    selectedBlockLabel: "Older Block",
    selectedParticipantUserId: "",
    selectedTaskIdList: [],
    setAssignmentControlsTarget: vi.fn(),
    setBlockPickerOpen: vi.fn(),
    setBulkReleaseDialog: vi.fn(),
    setConcernResolutionReason: vi.fn(),
    setConcernResolutionTarget: vi.fn(),
    setParticipantRemovalReason: vi.fn(),
    setParticipantRemovalTarget: vi.fn(),
    setReleaseDialog: vi.fn(),
    setSelectedBlockIntakeHistoryTarget: vi.fn(),
    setSelectedParticipantUserId: vi.fn(),
    workspace: {} as never,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("WorkspaceDialogs", () => {
  it("renders the assignment controls modal without case-participant edit capability", () => {
    renderWithQueryClient(
      <WorkspaceDialogs
        {...buildProps()}
        capabilities={{
          canEditPlannerRestrictions: true,
          canOpenDraftIssues: true,
          canRecomputePlannerDraft: false,
          canPublishPlannerDraft: false,
          canReleaseLiveTask: false,
          canReleaseTaskCards: false,
          canManageCaseParticipants: false,
          canResolveAssignmentConcern: false,
        }}
        mode="live"
        assignmentControlsTarget={{
          caseId: "CASE001",
          caseLabel: "CASE001 · Example",
          blockId: "block-1",
        }}
      />,
    );

    expect(screen.getByTestId("task-assignment-controls-modal")).toHaveTextContent(
      "CASE001 · Example",
    );
    expect(screen.getByTestId("task-assignment-controls-modal")).toHaveTextContent(
      "case-readonly",
    );
  });

  it("passes edit capabilities into the assignment controls modal", () => {
    renderWithQueryClient(
      <WorkspaceDialogs
        {...buildProps()}
        mode="preview"
        capabilities={{
          ...buildProps().capabilities,
          canEditPlannerRestrictions: true,
          canManageCaseParticipants: true,
        }}
        assignmentControlsTarget={{
          caseId: "CASE001",
          caseLabel: "CASE001 · Example",
          blockId: "block-1",
        }}
      />,
    );

    expect(screen.getByTestId("task-assignment-controls-modal")).toHaveTextContent(
      "case-edit",
    );
    expect(screen.getByTestId("task-assignment-controls-modal")).toHaveTextContent(
      "restrictions-edit",
    );
    expect(screen.getByTestId("task-assignment-controls-modal")).toHaveTextContent(
      "exposure-edit",
    );
  });

  it("requires a reason before confirming exposure override actions", () => {
    const mutateAsync = vi.fn().mockResolvedValue(undefined);

    renderWithQueryClient(
      <WorkspaceDialogs
        {...buildProps()}
        capabilities={{
          ...buildProps().capabilities,
          canEditPlannerRestrictions: true,
        }}
        exposureOverrideMutation={{
          error: null,
          isError: false,
          isPending: false,
          mutateAsync,
        }}
        assignmentControlsTarget={{
          caseId: "CASE001",
          caseLabel: "CASE001 · Example",
          blockId: "block-1",
        }}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Open exposure override" }));

    expect(screen.getByRole("button", { name: "Fresh Assignment" })).toBeDisabled();

    fireEvent.change(screen.getByPlaceholderText("Override reason"), {
      target: { value: "Reviewer should restart from a clean assignment." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Fresh Assignment" }));

    expect(mutateAsync).toHaveBeenCalledWith({
      action: "fresh_assignment",
      caseId: "CASE001",
      reviewerDisplayName: "Dr. Exposure",
      reviewerUserId: "reviewer-1",
      reason: "Reviewer should restart from a clean assignment.",
    });
  });

  it("clears participant add mutation state when closing assignment controls", () => {
    const reset = vi.fn();
    const setAssignmentControlsTarget = vi.fn();
    const setSelectedParticipantUserId = vi.fn();

    renderWithQueryClient(
      <WorkspaceDialogs
        {...buildProps()}
        addParticipantMutation={{
          error: new Error("Stale participant add failure"),
          isError: true,
          isPending: false,
          mutateAsync: vi.fn(),
          reset,
        }}
        assignmentControlsTarget={{
          caseId: "CASE001",
          caseLabel: "CASE001 · Example",
          blockId: "block-1",
        }}
        setAssignmentControlsTarget={setAssignmentControlsTarget}
        setSelectedParticipantUserId={setSelectedParticipantUserId}
      />,
    );

    screen.getByRole("button", { name: "Close controls" }).click();

    expect(setAssignmentControlsTarget).toHaveBeenCalledWith(null);
    expect(setSelectedParticipantUserId).toHaveBeenCalledWith("");
    expect(reset).toHaveBeenCalled();
  });

  it("gates participant removal and concern dialogs with capabilities", () => {
    const targetProps = {
      concernResolutionTarget: {
        taskId: "TASK-1",
        reviewerDisplayName: "Dr. Fresh",
        blockId: "block-1",
        caseId: "CASE001",
        role: "B",
        decision: "release",
      },
      participantRemovalTarget: {
        userId: "user-1",
        displayName: "Dr. Fresh",
      },
      assignmentControlsTarget: {
        caseId: "CASE001",
        caseLabel: "CASE001 · Example",
        blockId: "block-1",
      },
    } satisfies Partial<WorkspaceDialogsProps>;
    const { rerender } = renderWithQueryClient(
      <WorkspaceDialogs
        {...buildProps()}
        {...targetProps}
        capabilities={{
          canEditPlannerRestrictions: true,
          canOpenDraftIssues: true,
          canRecomputePlannerDraft: false,
          canPublishPlannerDraft: false,
          canReleaseLiveTask: false,
          canReleaseTaskCards: false,
          canManageCaseParticipants: false,
          canResolveAssignmentConcern: false,
        }}
      />,
    );

    expect(screen.queryByTestId("task-participant-removal-modal")).not.toBeInTheDocument();
    expect(screen.queryByTestId("task-concern-resolution-modal")).not.toBeInTheDocument();

    rerender(<WorkspaceDialogs {...buildProps()} {...targetProps} />);

    expect(screen.getByTestId("task-participant-removal-modal")).toBeInTheDocument();
    expect(screen.getByTestId("task-concern-resolution-modal")).toBeInTheDocument();
  });

  it("passes single release hook canConfirm into the modal", () => {
    renderWithQueryClient(
      <WorkspaceDialogs
        {...buildProps()}
        releaseDialogCanConfirm
        releaseDialog={{
          target: workspaceReleaseTarget(),
          reason: "Manual release",
          preview: null,
          loading: true,
          error: null,
        }}
      />,
    );

    expect(screen.getByTestId("release-impact-modal")).toHaveTextContent("authority-valid");
  });

  it("passes single release hook canConfirm false into the modal", () => {
    renderWithQueryClient(
      <WorkspaceDialogs
        {...buildProps()}
        releaseDialog={{
          target: workspaceReleaseTarget({ willEnsureRestrictions: true }),
          reason: "Manual release",
          preview: {
            release_action: {
              kind: "enabled",
              task_id: "TASK-1",
              task_uuid: "task-uuid-1",
              role: "B",
              assignment_decision_id: "assignment-1",
              task_work_artifact_id: "artifact-1",
              assignee_user_id: "user-1",
              reason_code: null,
              reason: null,
              restriction_effects: {
                will_ensure_restrictions: true,
                ensure_count: 1,
                create_new_count: 1,
                reuse_existing_count: 0,
                restricted_user_ids: ["user-1"],
              },
            },
          } as never,
          loading: false,
          error: null,
        }}
      />,
    );

    expect(screen.getByTestId("release-impact-modal")).toHaveTextContent("authority-invalid");
  });

  it("renders bulk release with the dialog task ID snapshot", () => {
    renderWithQueryClient(
      <WorkspaceDialogs
        {...buildProps()}
        bulkReleaseDialog={{
          taskIds: ["TASK-1", "TASK-2"],
          targets: [
            releaseTarget(),
            releaseTarget({ task_id: "TASK-2", task_uuid: "task-uuid-2", role: "C" }),
          ],
          reason: "Bulk admin release for reassignment review",
          preview: null,
          loading: true,
          error: null,
        }}
        selectedTaskIdList={["TASK-3"]}
      />,
    );

    expect(screen.getByTestId("bulk-release-modal")).toHaveTextContent("TASK-1,TASK-2");
  });

  it("passes bulk release hook canConfirm into the modal", () => {
    renderWithQueryClient(
      <WorkspaceDialogs
        {...buildProps()}
        bulkReleaseDialogCanConfirm
        bulkReleaseDialog={{
          taskIds: ["TASK-1", "TASK-2"],
          targets: [
            releaseTarget(),
            releaseTarget({ task_id: "TASK-2", task_uuid: "task-uuid-2", role: "C" }),
          ],
          reason: "Bulk admin release for reassignment review",
          preview: null,
          loading: true,
          error: null,
        }}
      />,
    );

    expect(screen.getByTestId("bulk-release-modal")).toHaveTextContent("bulk-authority-valid");
  });

  it("passes bulk release hook canConfirm false into the modal", () => {
    renderWithQueryClient(
      <WorkspaceDialogs
        {...buildProps()}
        bulkReleaseDialog={{
          taskIds: ["TASK-1", "TASK-2"],
          targets: [
            releaseTarget(),
            releaseTarget({ task_id: "TASK-2", task_uuid: "task-uuid-2", role: "C" }),
          ],
          reason: "Bulk admin release for reassignment review",
          preview: {
            release_actions: [
              {
                kind: "enabled",
                task_id: "TASK-1",
                task_uuid: "task-uuid-1",
                role: "B",
                assignment_decision_id: "assignment-1",
                task_work_artifact_id: "artifact-1",
                assignee_user_id: "user-1",
                reason_code: null,
                reason: null,
              },
              {
                kind: "enabled",
                task_id: "TASK-2",
                task_uuid: "task-uuid-2",
                role: "C",
                assignment_decision_id: "assignment-2",
                task_work_artifact_id: "artifact-2",
                assignee_user_id: "user-2",
                reason_code: null,
                reason: null,
              },
            ],
          } as never,
          loading: false,
          error: null,
        }}
      />,
    );

    expect(screen.getByTestId("bulk-release-modal")).toHaveTextContent(
      "bulk-authority-invalid",
    );
  });

  it("loads block intake history for the selected task-workspace block target", async () => {
    getBlockIntakeHistoryMock.mockResolvedValue({
      block: {
        id: "older-block",
        block_id: "OLDER-BLOCK",
        display_label: "Older Block",
      },
      items: [
        {
          id: "evt-older-1",
          occurred_at: "2030-03-24T08:00:00Z",
          event_type: "BLOCK_INTAKE_CLOSED",
          intake_enabled: false,
          source: "admin_action",
          reason: "Closed after rollover.",
          actor_display_name: "Admin User",
        },
      ],
    });

    renderWithQueryClient(
      <WorkspaceDialogs
        {...buildProps()}
        selectedBlockIntakeHistoryTarget={{
          id: "older-block",
          display_label: "Older Block",
        } as never}
      />,
    );

    await waitFor(() => {
      expect(getBlockIntakeHistoryMock).toHaveBeenCalledWith("older-block");
    });
    expect(await screen.findByText("Older Block")).toBeInTheDocument();
    expect(screen.getByText("Closed after rollover.")).toBeInTheDocument();
    expect(screen.getByText("Admin User")).toBeInTheDocument();
  });

  it("hides stale intake history rows while a refetch is in flight", async () => {
    const queryClient = createQueryClient();
    queryClient.setQueryData(queryKeys.blocks.intakeHistory("older-block"), {
      block: {
        id: "older-block",
        block_id: "OLDER-BLOCK",
        display_label: "Older Block",
      },
      items: [
        {
          id: "evt-stale",
          occurred_at: "2030-03-20T08:00:00Z",
          event_type: "BLOCK_INTAKE_CLOSED",
          intake_enabled: false,
          source: "admin_action",
          reason: "Stale cached reason.",
          actor_display_name: "Stale Admin",
        },
      ],
    });
    const deferred = createDeferred<{
      block: {
        id: string;
        block_id: string;
        display_label: string;
      };
      items: Array<{
        id: string;
        occurred_at: string;
        event_type: string;
        intake_enabled: boolean;
        source: string;
        reason: string;
        actor_display_name: string;
      }>;
    }>();
    getBlockIntakeHistoryMock.mockReturnValueOnce(deferred.promise);

    renderWithQueryClient(
      <WorkspaceDialogs
        {...buildProps()}
        selectedBlockIntakeHistoryTarget={{
          id: "older-block",
          display_label: "Older Block",
        } as never}
      />,
      { queryClient },
    );

    expect(screen.getByText("Loading intake history…")).toBeInTheDocument();
    expect(screen.queryByText("Stale cached reason.")).not.toBeInTheDocument();

    deferred.resolve({
      block: {
        id: "older-block",
        block_id: "OLDER-BLOCK",
        display_label: "Older Block",
      },
      items: [
        {
          id: "evt-fresh",
          occurred_at: "2030-03-25T08:00:00Z",
          event_type: "BLOCK_INTAKE_OPENED",
          intake_enabled: true,
          source: "admin_action",
          reason: "Fresh reopened reason.",
          actor_display_name: "Fresh Admin",
        },
      ],
    });

    expect(await screen.findByText("Fresh reopened reason.")).toBeInTheDocument();
    expect(screen.queryByText("Stale cached reason.")).not.toBeInTheDocument();
  });
});
