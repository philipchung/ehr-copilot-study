import { fireEvent, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { renderWithQueryClient } from "../../../test/render";
import { createPageNavBarMock } from "../../../test/uiMocks";
import { buildLiveBrowseLifecycleReleaseAuthority } from "./taskWorkspaceReleaseAuthority";
import { TaskWorkspaceInspector } from "./TaskWorkspaceInspector";
import type {
  AssignmentControlsTarget,
  LiveTaskItem,
  PreviewTaskRow,
  RaterCorrectionTarget,
  TaskWorkspaceReleaseTarget,
} from "./taskWorkspaceTypes";

vi.mock("../../../components/PageNavBar", () => createPageNavBarMock());

vi.mock("@tanstack/react-router", async () => {
  const React = await import("react");
  return {
    Link: ({
      children,
      ...props
    }: React.AnchorHTMLAttributes<HTMLAnchorElement> & {
      children: React.ReactNode;
    }) => React.createElement("a", props, children),
  };
});

const previewRow: PreviewTaskRow = {
  candidate_count: 4,
  candidate_users: [],
  case_display_name: "CASE001 · Example",
  case_id: "CASE001",
  case_status: "case_phase_2_active",
  case_uuid: "11111111-1111-4111-8111-111111111111",
  current_assignee_display_name: null,
  current_assignee_user_id: null,
  due_at: null,
  active_restriction_count: 0,
  active_restrictions: [],
  restriction_blocked_user_ids: [],
  immutable: false,
  informational_only: false,
  is_changed_from_current: true,
  is_unassignable: false,
  label: "Anes-B Evaluation",
  locked_at: null,
  planned_assignee_display_name: "Jordan Patel",
  planned_assignee_user_id: "user-1",
  procedure_date: "2026-04-05",
  procedure_name: "Example Procedure",
  role: "B",
  status: "assigned",
  submitted_at: null,
  subset_selected: true,
  surgical_specialty: "General Surgery",
  task_id: null,
  task_key: "anes_b_evaluation",
  task_stage: null,
  task_step: null,
  task_uuid: null,
  workflow_step_id: null,
  workstream_id: null,
};

const liveTask = {
  active_assignment_concern_status: null,
  assignment_block_id: "block-1",
  assignment_block_label: "Block 1",
  block_id: "block-1",
  block_label: "Block 1",
  case_display_name: "CASE001 · Example",
  case_id: "CASE001",
  case_uuid: "11111111-1111-4111-8111-111111111111",
  current: {
    assignee_display_name: "Jordan Patel",
    assignee_user_id: "user-1",
    status: "assigned",
    task_id: "task-1",
    task_uuid: "task-uuid-1",
  },
  role: "B",
} as LiveTaskItem;

const releaseRestrictionEffects = {
  will_ensure_restrictions: true,
  ensure_count: 1,
  create_new_count: 1,
  reuse_existing_count: 0,
  restricted_user_ids: ["user-1"],
};

const expectedReleaseCommandFields = {
  assigneeUserId: "user-1",
  assignmentDecisionId: "assignment-1",
  authorityKey: "authority-1",
  taskWorkArtifactId: "artifact-1",
};

const defaultLifecycleSummary = {
  public_action_status: "none",
  public_action_bucket: "no_action",
  visible_reasons: [],
  finding_summary: {
    status: "none",
    primary_code: null,
    categories: [],
  },
  public_lifecycle_issue_status: "none",
  has_visible_lifecycle_finding: false,
  has_visible_lifecycle_action: false,
  has_visible_needs_reassignment: false,
  has_visible_assignment_concern_escalated: false,
  has_visible_protocol_deviation: false,
  has_visible_blocking_integrity: false,
  has_visible_lifecycle_issue: false,
};

function buildTaskCard(
  role: "A" | "B" | "C" | "D",
  overrides: {
    correction_request_id?: string | null;
    locked_at?: string | null;
    submitted_at?: string | null;
    task_id?: string | null;
    status?: string;
    work_kind?: string | null;
  } = {},
) {
  return {
    role,
    current: {
      assignee_display_name: "Jordan Patel",
      assignee_user_id: "user-1",
      candidate_count: 0,
      correction_request_id:
        overrides.correction_request_id === undefined
          ? null
          : overrides.correction_request_id,
      current_assignment_decision_id: null,
      current_work_artifact_id: null,
      due_at: null,
      informational_only: false,
      locked_at: overrides.locked_at ?? null,
      opened_at: null,
      ownership_time_seconds: 0,
      started_at: null,
      status: overrides.status ?? "task_assigned",
      submitted_at: overrides.submitted_at ?? null,
      task_id:
        overrides.task_id === undefined
          ? `task-${role.toLowerCase()}`
          : overrides.task_id,
      task_stage: "assigned",
      task_step: null,
      task_uuid: `task-uuid-${role.toLowerCase()}`,
      unassignable: false,
      work_kind: overrides.work_kind ?? "standard",
      workflow_step_id: null,
      workstream_id: null,
    },
    planned: null,
  };
}

function renderPlannerPreviewInspector(args: {
  onLoadReleasePreview?: (target: TaskWorkspaceReleaseTarget) => void;
	  onOpenAssignmentControls?: (
	    target: Exclude<AssignmentControlsTarget, null>,
	  ) => void;
	  selectedCaseDetail?: unknown | null;
	  selectedTaskDetail?: unknown | null;
	  taskCards: unknown[];
	}) {
  const onLoadReleasePreview = args.onLoadReleasePreview ?? vi.fn();
  const onOpenAssignmentControls = args.onOpenAssignmentControls ?? vi.fn();
  renderWithQueryClient(
    <TaskWorkspaceInspector
      mode="preview"
      capabilities={{
        canEditPlannerRestrictions: true,
        canOpenDraftIssues: false,
        canRecomputePlannerDraft: false,
        canPublishPlannerDraft: false,
        canReleaseLiveTask: false,
        canReleaseTaskCards: true,
        canManageCaseParticipants: false,
        canResolveAssignmentConcern: false,
      }}
      workspaceKey="planner"
      navigateToWorkspace={vi.fn()}
      onClearFocusedSlice={vi.fn()}
      onClearFocusedTask={vi.fn()}
      onLoadReleasePreview={onLoadReleasePreview}
      onOpenAssignmentControls={onOpenAssignmentControls}
      onPlannerInputMutationCompleted={vi.fn()}
      onRetrySelectedCase={vi.fn()}
      onRetrySelectedTask={vi.fn()}
      onOpenSelectedSliceByTask={vi.fn()}
      search={{
        focus_case_id: "CASE001",
        focus_role: "B",
        focus_task_id: "task-1",
        mode: "preview",
        view: "task",
        workspace: "planner",
      }}
      searchState={{
        focus_case_id: "CASE001",
        focus_role: "B",
        focus_task_id: "task-1",
        mode: "preview",
        view: "task",
        workspace: "planner",
      }}
      selectedCaseDetail={(args.selectedCaseDetail ?? null) as never}
      selectedCase={
        {
          accrual_block_id: null,
          accrual_block_label: null,
          lifecycle_summary: defaultLifecycleSummary,
          assignment_block_id: "block-1",
          assignment_block_label: "Block 1",
          block_id: "block-1",
          block_label: "Block 1",
          block_phase: "phase_2_active",
          case_display_name: "CASE001 · Example",
          case_id: "CASE001",
          case_status: "case_phase_2_active",
          case_uuid: "11111111-1111-4111-8111-111111111111",
          index_accrued_at: null,
          is_carry_forward: false,
          owner_display_name: "Owner",
          owner_user_id: "owner-1",
          patient_age_years_at_accrual: 55,
          patient_mrn: "MRN-1",
          procedure_date: "2026-04-05",
          procedure_name: "Example Procedure",
          subset_locked_at: null,
          subset_selected: true,
          surgical_specialty: "General Surgery",
          task_cards: args.taskCards,
        } as never
      }
      selectedCaseErrorMessage={null}
      selectedCaseIsLoading={false}
	      selectedTaskDetail={(args.selectedTaskDetail ?? null) as never}
      selectedTaskDetailErrorMessage={null}
      selectedTaskDetailIsLoading={false}
      selectedInspectorRole="B"
      selectedLiveTask={liveTask}
      selectedPreviewRow={null}
      selectedSliceCount={0}
      selectedSliceItems={[]}
      selectedSliceLabel={null}
      toggleFocusedTask={vi.fn()}
      view="task"
    />,
  );
  return { onLoadReleasePreview, onOpenAssignmentControls };
}

function renderBrowseLiveInspector(args: {
  focusCaseId?: string | null;
  focusTaskId?: string | null;
  onLoadReleasePreview?: (target: TaskWorkspaceReleaseTarget) => void;
  onOpenRaterCorrection?: (target: NonNullable<RaterCorrectionTarget>) => void;
  onRetrySelectedTask?: () => void;
  raterCorrectionOpenEnabled?: boolean;
  raterCorrectionUiEnabled?: boolean;
  selectedCase?: unknown | null;
  selectedCaseDetail?: unknown | null;
  selectedCaseErrorMessage?: string | null;
  selectedCaseIsLoading?: boolean;
  onRetrySelectedCase?: () => void;
  selectedTaskDetail?: unknown | null;
  selectedTaskDetailErrorMessage?: string | null;
  selectedTaskDetailIsLoading?: boolean;
  selectedLiveTask?: unknown | null;
  taskCards: unknown[];
}) {
  const onLoadReleasePreview = args.onLoadReleasePreview ?? vi.fn();
  const onOpenRaterCorrection = args.onOpenRaterCorrection ?? vi.fn();
  const onRetrySelectedCase = args.onRetrySelectedCase ?? vi.fn();
  const onRetrySelectedTask = args.onRetrySelectedTask ?? vi.fn();
  const focusCaseId =
    args.focusCaseId === undefined ? "CASE001" : args.focusCaseId;
  const focusTaskId =
    args.focusTaskId === undefined ? "task-1" : args.focusTaskId;
  const defaultSelectedCase = {
    accrual_block_id: null,
    accrual_block_label: null,
    lifecycle_summary: defaultLifecycleSummary,
    assignment_block_id: "block-1",
    assignment_block_label: "Block 1",
    block_id: "block-1",
    block_label: "Block 1",
    block_phase: "phase_2_active",
    case_display_name: "CASE001 · Example",
    case_id: "CASE001",
    case_status: "case_phase_2_active",
    case_uuid: "11111111-1111-4111-8111-111111111111",
    index_accrued_at: null,
    is_carry_forward: false,
    owner_display_name: "Owner",
    owner_user_id: "owner-1",
    patient_age_years_at_accrual: 55,
    patient_mrn: "MRN-1",
    procedure_date: "2026-04-05",
    procedure_name: "Example Procedure",
    subset_locked_at: null,
    subset_selected: true,
    surgical_specialty: "General Surgery",
    task_cards: args.taskCards,
  } as never;
  const selectedCase =
    args.selectedCase === undefined ? defaultSelectedCase : args.selectedCase;
  const selectedTaskDetailIsLoading = args.selectedTaskDetailIsLoading ?? false;
  const liveBrowseReleaseAuthority = buildLiveBrowseLifecycleReleaseAuthority({
    focusTaskId,
    mode: "live",
    selectedCaseDetail: (args.selectedCaseDetail ?? null) as never,
    selectedCaseDetailErrorMessage: args.selectedCaseErrorMessage ?? null,
    selectedCaseDetailIsLoading: args.selectedCaseIsLoading ?? false,
    selectedInspectorRole: "B",
    selectedTaskDetail: (args.selectedTaskDetail ?? null) as never,
    selectedTaskDetailErrorMessage: args.selectedTaskDetailErrorMessage ?? null,
    selectedTaskDetailIsLoading,
    workspaceKey: "browse",
  });
  renderWithQueryClient(
    <TaskWorkspaceInspector
      mode="live"
      capabilities={{
        canEditPlannerRestrictions: false,
        canOpenDraftIssues: false,
        canRecomputePlannerDraft: false,
        canPublishPlannerDraft: false,
        canReleaseLiveTask: false,
        canReleaseTaskCards: false,
        canManageCaseParticipants: true,
        canResolveAssignmentConcern: false,
      }}
      workspaceKey="browse"
      navigateToWorkspace={vi.fn()}
      onClearFocusedSlice={vi.fn()}
      onClearFocusedTask={vi.fn()}
      onLoadReleasePreview={onLoadReleasePreview}
      onOpenRaterCorrection={onOpenRaterCorrection}
      onOpenAssignmentControls={vi.fn()}
      onPlannerInputMutationCompleted={vi.fn()}
      onRetrySelectedCase={onRetrySelectedCase}
      onRetrySelectedTask={onRetrySelectedTask}
      onOpenSelectedSliceByTask={vi.fn()}
      raterCorrectionOpenEnabled={args.raterCorrectionOpenEnabled ?? false}
      raterCorrectionUiEnabled={args.raterCorrectionUiEnabled ?? false}
      liveBrowseReleaseAuthority={liveBrowseReleaseAuthority}
      search={{
        focus_case_id: focusCaseId ?? undefined,
        focus_role: "B",
        focus_task_id: focusTaskId ?? undefined,
        mode: "live",
        view: "task",
        workspace: "browse",
      }}
      searchState={{
        focus_case_id: focusCaseId ?? undefined,
        focus_role: "B",
        focus_task_id: focusTaskId ?? undefined,
        mode: "live",
        view: "task",
        workspace: "browse",
      }}
      selectedCaseDetail={(args.selectedCaseDetail ?? null) as never}
      selectedCase={selectedCase as never}
      selectedCaseErrorMessage={args.selectedCaseErrorMessage ?? null}
      selectedCaseIsLoading={args.selectedCaseIsLoading ?? false}
      selectedTaskDetail={(args.selectedTaskDetail ?? null) as never}
      selectedTaskDetailErrorMessage={
        args.selectedTaskDetailErrorMessage ?? null
      }
      selectedTaskDetailIsLoading={selectedTaskDetailIsLoading}
      selectedInspectorRole="B"
      selectedLiveTask={
        (args.selectedLiveTask === undefined
          ? liveTask
          : args.selectedLiveTask) as never
      }
      selectedPreviewRow={null}
      selectedSliceCount={0}
      selectedSliceItems={[]}
      selectedSliceLabel={null}
      toggleFocusedTask={vi.fn()}
      view="task"
    />,
  );
  return {
    onLoadReleasePreview,
    onOpenRaterCorrection,
    onRetrySelectedCase,
    onRetrySelectedTask,
  };
}

function renderSliceInspector(mode: "preview" | "live") {
  renderWithQueryClient(
    <TaskWorkspaceInspector
      mode={mode}
      capabilities={{
        canEditPlannerRestrictions: false,
        canOpenDraftIssues: false,
        canRecomputePlannerDraft: false,
        canPublishPlannerDraft: false,
        canReleaseLiveTask: false,
        canReleaseTaskCards: false,
        canManageCaseParticipants: false,
        canResolveAssignmentConcern: false,
      }}
      workspaceKey={mode === "preview" ? "planner" : "browse"}
      navigateToWorkspace={vi.fn()}
      onClearFocusedSlice={vi.fn()}
      onClearFocusedTask={vi.fn()}
      onLoadReleasePreview={vi.fn()}
      onOpenAssignmentControls={vi.fn()}
      onPlannerInputMutationCompleted={vi.fn()}
      onRetrySelectedCase={vi.fn()}
      onRetrySelectedTask={vi.fn()}
      onOpenSelectedSliceByTask={vi.fn()}
      search={{
        focus_rater_user_id: "user-1",
        mode,
        view: "rater",
        workspace: mode === "preview" ? "planner" : "browse",
      }}
      searchState={{
        focus_rater_user_id: "user-1",
        mode,
        view: "rater",
        workspace: mode === "preview" ? "planner" : "browse",
      }}
      selectedCaseDetail={null}
      selectedCase={null}
      selectedCaseErrorMessage={null}
      selectedCaseIsLoading={false}
      selectedTaskDetail={null}
      selectedTaskDetailErrorMessage={null}
      selectedTaskDetailIsLoading={false}
      selectedInspectorRole={undefined}
      selectedLiveTask={null}
      selectedPreviewRow={null}
      selectedSliceCount={1}
      selectedSliceItems={[
        {
          rowKey: "task-1",
          caseId: "CASE001",
          caseDisplayName: "CASE001 · Example",
          caseLabel: "CASE001",
          role: "B",
          statusLabel: "Assigned",
          assigneeLabel: "Jordan Patel",
          taskId: "task-1",
          displayTaskId: "TASK-1",
        },
      ]}
      selectedSliceLabel="Jordan Patel"
      toggleFocusedTask={vi.fn()}
      view="rater"
    />,
  );
}

type TestReleaseActionBase = {
  assignee_user_id?: string | null;
  assignment_decision_id?: string | null;
  authority_key?: string | null;
  task_id: string | null;
  task_uuid: string | null;
  role: "B" | "C" | "D";
  reason_code: string | null;
  reason: string | null;
  restriction_effects: {
    will_ensure_restrictions: boolean;
    ensure_count: number;
    create_new_count: number;
    reuse_existing_count: number;
    restricted_user_ids: string[];
  } | null | undefined;
};

type TestEnabledReleaseAction = TestReleaseActionBase & {
  kind: "enabled";
  task_work_artifact_id: string;
};

type TestDisabledReleaseAction = TestReleaseActionBase & {
  kind: "disabled" | "no_target" | "not_applicable";
  task_work_artifact_id?: string | null;
};

type TestReleaseAction = TestEnabledReleaseAction | TestDisabledReleaseAction;

function buildSelectedTaskDetailWithLifecycle(
  lifecycle: {
    release_action: TestReleaseAction;
    findings: unknown[];
    finding_summary: {
      status: string;
      primary_code: string | null;
      categories: string[];
    };
  } | null,
) {
  const releaseAction = lifecycle?.release_action
    ? {
        assignee_user_id:
          lifecycle.release_action.kind === "enabled" ? "user-1" : null,
        assignment_decision_id:
          lifecycle.release_action.kind === "enabled" ? "assignment-1" : null,
        authority_key:
          lifecycle.release_action.kind === "enabled" ? "authority-1" : null,
        task_work_artifact_id:
          lifecycle.release_action.kind === "enabled" ? "artifact-1" : null,
        ...lifecycle.release_action,
      }
    : null;
  return {
    role: "B",
    lifecycle: lifecycle ? { ...lifecycle, release_action: releaseAction } : null,
    live_lifecycle: lifecycle ? { ...lifecycle, release_action: releaseAction } : null,
  };
}

function buildSelectedCaseDetailWithTaskLifecycle(
  role: "B" | "C" | "D",
  lifecycle: {
    release_action: TestReleaseAction;
    findings: unknown[];
    finding_summary: {
      status: string;
      primary_code: string | null;
      categories: string[];
    };
  } | null,
) {
  const detail = buildSelectedTaskDetailWithLifecycle(lifecycle);
  return {
    task_details: [
      {
        role,
        lifecycle: detail.lifecycle,
        live_lifecycle: detail.live_lifecycle,
      },
    ],
  };
}

describe("TaskWorkspaceInspector", () => {
  it("uses selected task detail admin signal fields before the selected live task", () => {
    renderBrowseLiveInspector({
      selectedLiveTask: {
        ...liveTask,
        assignment_attention_state: "protocol_deviation",
        has_protocol_deviation: true,
      },
      selectedTaskDetail: {
        ...buildSelectedTaskDetailWithLifecycle(null),
        assignment_attention_state: "clear",
        has_protocol_deviation: false,
      },
      taskCards: [],
    });

    expect(
      screen.queryByRole("heading", { name: "Admin signal" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("Protocol Deviation")).not.toBeInTheDocument();
  });

  it("renders selected task detail admin signal when the live row is stale", () => {
    renderBrowseLiveInspector({
      selectedLiveTask: {
        ...liveTask,
        assignment_attention_state: "clear",
        has_protocol_deviation: false,
      },
      selectedTaskDetail: {
        ...buildSelectedTaskDetailWithLifecycle(null),
        assignment_attention_state: "escalated_to_admin",
        has_protocol_deviation: false,
      },
      taskCards: [],
    });

    expect(
      screen.getByRole("heading", { name: "Admin signal" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Escalated To Admin")).toBeInTheDocument();
    expect(
      screen.queryByText(/protocol deviation recorded/i),
    ).not.toBeInTheDocument();
  });

  it("derives selected task detail protocol deviation from lifecycle findings", () => {
    renderBrowseLiveInspector({
      selectedLiveTask: {
        ...liveTask,
        assignment_attention_state: "clear",
        has_protocol_deviation: false,
      },
      selectedTaskDetail: buildSelectedTaskDetailWithLifecycle({
        release_action: {
          kind: "no_target",
          task_id: null,
          task_uuid: null,
          role: "B",
          reason_code: "task_missing",
          reason: null,
          restriction_effects: null,
        },
        findings: [
          {
            code: "protocol_deviation_recorded",
          },
        ],
        finding_summary: {
          status: "action_required",
          primary_code: "protocol_deviation_recorded",
          categories: ["protocol"],
        },
      }),
      taskCards: [],
    });

    expect(
      screen.getByRole("heading", { name: "Admin signal" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Protocol Deviation")).toBeInTheDocument();
    expect(screen.getByText(/protocol deviation recorded/i)).toBeInTheDocument();
  });

  it("opens assignment controls from the inspector tools button", () => {
    const onOpenAssignmentControls = vi.fn();
    renderWithQueryClient(
      <TaskWorkspaceInspector
        mode="preview"
        capabilities={{
          canEditPlannerRestrictions: false,
          canOpenDraftIssues: false,
          canRecomputePlannerDraft: false,
          canPublishPlannerDraft: false,
          canReleaseLiveTask: false,
          canReleaseTaskCards: false,
          canManageCaseParticipants: false,
          canResolveAssignmentConcern: false,
        }}
        workspaceKey="browse"
        navigateToWorkspace={vi.fn()}
        onClearFocusedSlice={vi.fn()}
        onClearFocusedTask={vi.fn()}
        onLoadReleasePreview={vi.fn()}
        onOpenAssignmentControls={onOpenAssignmentControls}
        onPlannerInputMutationCompleted={vi.fn()}
        onRetrySelectedCase={vi.fn()}
        onRetrySelectedTask={vi.fn()}
        onOpenSelectedSliceByTask={vi.fn()}
        search={{
          block_id: "block-1",
          focus_case_id: "CASE001",
          focus_role: "B",
          focus_task_id: "CASE001:anes_b_evaluation",
          mode: "preview",
          view: "task",
        }}
        searchState={{
          block_id: "block-1",
          focus_case_id: "CASE001",
          focus_role: "B",
          focus_task_id: "CASE001:anes_b_evaluation",
          mode: "preview",
          view: "task",
        }}
        selectedCaseDetail={null}
        selectedCase={
          {
            accrual_block_id: null,
            accrual_block_label: null,
            lifecycle_summary: defaultLifecycleSummary,
            assignment_block_id: "block-1",
            assignment_block_label: "Block 1",
            block_id: "block-1",
            block_label: "Block 1",
            block_phase: "phase_2_queue",
            case_display_name: "CASE001 · Example",
            case_id: "CASE001",
            case_status: "case_phase_2_active",
            case_uuid: "11111111-1111-4111-8111-111111111111",
            index_accrued_at: null,
            is_carry_forward: false,
            owner_display_name: "Owner",
            owner_user_id: "owner-1",
            patient_age_years_at_accrual: 55,
            patient_mrn: "MRN-1",
            procedure_date: "2026-04-05",
            procedure_name: "Example Procedure",
            subset_locked_at: null,
            subset_selected: true,
            surgical_specialty: "General Surgery",
            task_cards: [],
          } as never
        }
        selectedCaseErrorMessage={null}
        selectedCaseIsLoading={false}
        selectedTaskDetail={
          buildSelectedTaskDetailWithLifecycle({
            release_action: {
              kind: "enabled",
              task_id: "release-action-live-task",
              task_uuid: "33333333-3333-4333-8333-333333333333",
              task_work_artifact_id: "artifact-1",
              role: "B",
              reason_code: null,
              reason: null,
              restriction_effects: releaseRestrictionEffects,
            },
            findings: [],
            finding_summary: {
              status: "none",
              primary_code: null,
              categories: [],
            },
          }) as never
        }
        selectedTaskDetailErrorMessage={null}
        selectedTaskDetailIsLoading={false}
        selectedInspectorRole="B"
        selectedLiveTask={null}
        selectedPreviewRow={previewRow}
        selectedSliceCount={0}
        selectedSliceItems={[]}
        selectedSliceLabel={null}
        toggleFocusedTask={vi.fn()}
        view="task"
      />,
    );

    expect(
      screen.getByRole("button", { name: "Open assignment controls" }),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Anes-B/C/D Task Restrictions" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Anes-A Anesthetists" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Release task/i }),
    ).not.toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "Open assignment controls" }),
    );

    expect(onOpenAssignmentControls).toHaveBeenCalledWith({
      blockId: "block-1",
      caseId: "CASE001",
      caseLabel: "CASE001 · Example (CASE001)",
      initialRole: "B",
    });
  });

  it("renders a fallback case overview when row context exists but case detail fails", () => {
    renderWithQueryClient(
      <TaskWorkspaceInspector
        mode="preview"
        capabilities={{
          canEditPlannerRestrictions: false,
          canOpenDraftIssues: false,
          canRecomputePlannerDraft: false,
          canPublishPlannerDraft: false,
          canReleaseLiveTask: false,
          canReleaseTaskCards: false,
          canManageCaseParticipants: false,
          canResolveAssignmentConcern: false,
        }}
        workspaceKey="browse"
        navigateToWorkspace={vi.fn()}
        onClearFocusedSlice={vi.fn()}
        onClearFocusedTask={vi.fn()}
        onLoadReleasePreview={vi.fn()}
        onOpenAssignmentControls={vi.fn()}
        onPlannerInputMutationCompleted={vi.fn()}
        onRetrySelectedCase={vi.fn()}
        onRetrySelectedTask={vi.fn()}
        onOpenSelectedSliceByTask={vi.fn()}
        search={{
          block_id: "block-1",
          focus_case_id: "CASE001",
          focus_role: "B",
          focus_task_id: "CASE001:anes_b_evaluation",
          mode: "preview",
          view: "task",
        }}
        searchState={{
          block_id: "block-1",
          focus_case_id: "CASE001",
          focus_role: "B",
          focus_task_id: "CASE001:anes_b_evaluation",
          mode: "preview",
          view: "task",
        }}
        selectedCaseDetail={null}
        selectedCase={null}
        selectedCaseErrorMessage="Unable to load the selected case. Network error"
        selectedCaseIsLoading={false}
        selectedTaskDetail={null}
        selectedTaskDetailErrorMessage={null}
        selectedTaskDetailIsLoading={false}
        selectedInspectorRole="B"
        selectedLiveTask={null}
        selectedPreviewRow={previewRow}
        selectedSliceCount={0}
        selectedSliceItems={[]}
        selectedSliceLabel={null}
        toggleFocusedTask={vi.fn()}
        view="task"
      />,
    );

    expect(screen.getByText("Case overview")).toBeVisible();
    expect(
      screen.getByText(/Unable to load the selected case. Network error/i),
    ).toBeVisible();
    expect(screen.getByText("CASE001 · Example")).toBeVisible();
    expect(
      screen.getByText("Current: Unassigned -> Planned: Jordan Patel"),
    ).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Retry case details" }),
    ).toBeVisible();
  });

  it("uses the live assignee user id when fallback live context lacks a display name", () => {
    renderWithQueryClient(
      <TaskWorkspaceInspector
        mode="live"
        capabilities={{
          canEditPlannerRestrictions: false,
          canOpenDraftIssues: false,
          canRecomputePlannerDraft: false,
          canPublishPlannerDraft: false,
          canReleaseLiveTask: false,
          canReleaseTaskCards: false,
          canManageCaseParticipants: false,
          canResolveAssignmentConcern: false,
        }}
        workspaceKey="browse"
        navigateToWorkspace={vi.fn()}
        onClearFocusedSlice={vi.fn()}
        onClearFocusedTask={vi.fn()}
        onLoadReleasePreview={vi.fn()}
        onOpenAssignmentControls={vi.fn()}
        onPlannerInputMutationCompleted={vi.fn()}
        onRetrySelectedCase={vi.fn()}
        onRetrySelectedTask={vi.fn()}
        onOpenSelectedSliceByTask={vi.fn()}
        search={{
          focus_case_id: "CASE001",
          focus_role: "B",
          focus_task_id: "task-1",
          mode: "live",
          view: "task",
        }}
        searchState={{
          focus_case_id: "CASE001",
          focus_role: "B",
          focus_task_id: "task-1",
          mode: "live",
          view: "task",
        }}
        selectedCaseDetail={null}
        selectedCase={null}
        selectedCaseErrorMessage="Unable to load the selected case. Network error"
        selectedCaseIsLoading={false}
        selectedTaskDetail={null}
        selectedTaskDetailErrorMessage={null}
        selectedTaskDetailIsLoading={false}
        selectedInspectorRole="B"
        selectedLiveTask={{
          ...liveTask,
          current: {
            ...liveTask.current,
            assignee_display_name: null,
            assignee_user_id: "user-only-id",
          },
        }}
        selectedPreviewRow={null}
        selectedSliceCount={0}
        selectedSliceItems={[]}
        selectedSliceLabel={null}
        toggleFocusedTask={vi.fn()}
        view="task"
      />,
    );

    expect(screen.getByText("Current evaluator: user-only-id")).toBeVisible();
  });

  it("prefixes selected preview slice evaluators as planned evaluators", () => {
    renderSliceInspector("preview");

    expect(screen.getByText("Planned evaluator: Jordan Patel")).toBeVisible();
    expect(screen.queryByText("Current evaluator: Jordan Patel")).not.toBeInTheDocument();
  });

  it("prefixes selected live slice evaluators as current evaluators", () => {
    renderSliceInspector("live");

    expect(screen.getByText("Current evaluator: Jordan Patel")).toBeVisible();
    expect(screen.queryByText("Planned evaluator: Jordan Patel")).not.toBeInTheDocument();
  });

  it("keeps planner preview participant tools in assignment controls and restrictions out of the inspector", () => {
    const onLoadReleasePreview = vi.fn();
    const onOpenAssignmentControls = vi.fn();

    renderWithQueryClient(
      <TaskWorkspaceInspector
        mode="preview"
        capabilities={{
          canEditPlannerRestrictions: true,
          canOpenDraftIssues: true,
          canRecomputePlannerDraft: true,
          canPublishPlannerDraft: true,
          canReleaseLiveTask: false,
          canReleaseTaskCards: false,
          canManageCaseParticipants: false,
          canResolveAssignmentConcern: false,
        }}
        workspaceKey="planner"
        navigateToWorkspace={vi.fn()}
        onClearFocusedSlice={vi.fn()}
        onClearFocusedTask={vi.fn()}
        onLoadReleasePreview={onLoadReleasePreview}
        onOpenAssignmentControls={onOpenAssignmentControls}
        onPlannerInputMutationCompleted={vi.fn()}
        onRetrySelectedCase={vi.fn()}
        onRetrySelectedTask={vi.fn()}
        onOpenSelectedSliceByTask={vi.fn()}
        search={{
          block_id: "block-1",
          focus_case_id: "CASE001",
          focus_role: "B",
          focus_task_id: "task-1",
          mode: "preview",
          view: "task",
          workspace: "planner",
        }}
        searchState={{
          block_id: "block-1",
          focus_case_id: "CASE001",
          focus_role: "B",
          focus_task_id: "task-1",
          mode: "preview",
          view: "task",
          workspace: "planner",
        }}
        selectedCaseDetail={null}
        selectedCase={
          {
            accrual_block_id: null,
            accrual_block_label: null,
            lifecycle_summary: defaultLifecycleSummary,
            assignment_block_id: "block-1",
            assignment_block_label: "Block 1",
            block_id: "block-1",
            block_label: "Block 1",
            block_phase: "phase_2_queue",
            case_display_name: "CASE001 · Example",
            case_id: "CASE001",
            case_status: "case_phase_2_active",
            case_uuid: "11111111-1111-4111-8111-111111111111",
            index_accrued_at: null,
            is_carry_forward: false,
            owner_display_name: "Owner",
            owner_user_id: "owner-1",
            patient_age_years_at_accrual: 55,
            patient_mrn: "MRN-1",
            procedure_date: "2026-04-05",
            procedure_name: "Example Procedure",
            subset_locked_at: null,
            subset_selected: true,
            surgical_specialty: "General Surgery",
            task_cards: [],
          } as never
        }
        selectedCaseErrorMessage={null}
        selectedCaseIsLoading={false}
        selectedTaskDetail={null}
        selectedTaskDetailErrorMessage={null}
        selectedTaskDetailIsLoading={true}
        selectedInspectorRole="B"
        selectedLiveTask={liveTask}
        selectedPreviewRow={previewRow}
        selectedSliceCount={0}
        selectedSliceItems={[]}
        selectedSliceLabel={null}
        toggleFocusedTask={vi.fn()}
        view="task"
      />,
    );

    expect(
      screen.getByRole("button", { name: "Open assignment controls" }),
    ).toBeVisible();
    expect(
      screen.queryByText(/Loading task detail and restrictions/i),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Release task/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("dialog", { name: /Tools/i }),
    ).not.toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "Open assignment controls" }),
    );
    expect(onOpenAssignmentControls).toHaveBeenCalledWith({
      blockId: "block-1",
      caseId: "CASE001",
      caseLabel: "CASE001 · Example (CASE001)",
      initialRole: "B",
    });
  });

  it("shows Planner Studio release from live lifecycle and keeps it out of tools", () => {
    const onLoadReleasePreview = vi.fn();
    const onOpenAssignmentControls = vi.fn();

    renderWithQueryClient(
      <TaskWorkspaceInspector
        mode="preview"
        capabilities={{
          canEditPlannerRestrictions: true,
          canOpenDraftIssues: false,
          canRecomputePlannerDraft: false,
          canPublishPlannerDraft: false,
          canReleaseLiveTask: false,
          canReleaseTaskCards: true,
          canManageCaseParticipants: false,
          canResolveAssignmentConcern: false,
        }}
        workspaceKey="planner"
        navigateToWorkspace={vi.fn()}
        onClearFocusedSlice={vi.fn()}
        onClearFocusedTask={vi.fn()}
        onLoadReleasePreview={onLoadReleasePreview}
        onOpenAssignmentControls={onOpenAssignmentControls}
        onPlannerInputMutationCompleted={vi.fn()}
        onRetrySelectedCase={vi.fn()}
        onRetrySelectedTask={vi.fn()}
        onOpenSelectedSliceByTask={vi.fn()}
        search={{
          focus_case_id: "CASE001",
          focus_role: "B",
          focus_task_id: "task-1",
          mode: "preview",
          view: "task",
          workspace: "planner",
        }}
        searchState={{
          focus_case_id: "CASE001",
          focus_role: "B",
          focus_task_id: "task-1",
          mode: "preview",
          view: "task",
          workspace: "planner",
        }}
        selectedCaseDetail={null}
        selectedCase={
          {
            accrual_block_id: null,
            accrual_block_label: null,
            lifecycle_summary: defaultLifecycleSummary,
            assignment_block_id: "block-1",
            assignment_block_label: "Block 1",
            block_id: "block-1",
            block_label: "Block 1",
            block_phase: "phase_2_active",
            case_display_name: "CASE001 · Example",
            case_id: "CASE001",
            case_status: "case_phase_2_active",
            case_uuid: "11111111-1111-4111-8111-111111111111",
            index_accrued_at: null,
            is_carry_forward: false,
            owner_display_name: "Owner",
            owner_user_id: "owner-1",
            patient_age_years_at_accrual: 55,
            patient_mrn: "MRN-1",
            procedure_date: "2026-04-05",
            procedure_name: "Example Procedure",
            subset_locked_at: null,
            subset_selected: true,
            surgical_specialty: "General Surgery",
            task_cards: [
              buildTaskCard("B", {
                task_id: "current-task-1",
              }),
            ],
          } as never
        }
        selectedCaseErrorMessage={null}
        selectedCaseIsLoading={false}
        selectedTaskDetail={
          buildSelectedTaskDetailWithLifecycle({
            release_action: {
              kind: "enabled",
              task_id: "release-action-task-1",
              task_uuid: "11111111-1111-4111-8111-111111111111",
              task_work_artifact_id: "artifact-1",
              role: "B",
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
            findings: [],
            finding_summary: {
              status: "none",
              primary_code: null,
              categories: [],
            },
          }) as never
        }
        selectedTaskDetailErrorMessage={null}
        selectedTaskDetailIsLoading={false}
        selectedInspectorRole="B"
        selectedLiveTask={liveTask}
        selectedPreviewRow={null}
        selectedSliceCount={0}
        selectedSliceItems={[]}
        selectedSliceLabel={null}
        toggleFocusedTask={vi.fn()}
        view="task"
      />,
    );

    const releaseButton = screen.getByRole("button", {
      name: "Release Anes-B task",
    });
    expect(releaseButton).toBeVisible();

    expect(
      screen.getByRole("button", { name: "Open assignment controls" }),
    ).toBeVisible();
    expect(screen.queryByText(/Task restrictions/i)).not.toBeInTheDocument();

    fireEvent.click(releaseButton);
    expect(onLoadReleasePreview).toHaveBeenCalledWith({
      ...expectedReleaseCommandFields,
      caseDisplayName: "CASE001 · Example",
      caseId: "CASE001",
      role: "B",
      willEnsureRestrictions: true,
      taskId: "release-action-task-1",
      taskUuid: "11111111-1111-4111-8111-111111111111",
    });

    fireEvent.click(
      screen.getByRole("button", { name: "Open assignment controls" }),
    );
    expect(onOpenAssignmentControls).toHaveBeenCalledWith({
      blockId: "block-1",
      caseId: "CASE001",
      caseLabel: "CASE001 · Example (CASE001)",
      initialRole: "B",
    });
  });

  it("launches Planner Studio release from live lifecycle without restriction effects", () => {
    const onLoadReleasePreview = vi.fn();

    renderPlannerPreviewInspector({
      onLoadReleasePreview,
      selectedTaskDetail: buildSelectedTaskDetailWithLifecycle({
        release_action: {
          kind: "enabled",
          task_id: "release-action-task-1",
          task_uuid: "11111111-1111-4111-8111-111111111111",
          task_work_artifact_id: "artifact-1",
          role: "B",
          reason_code: null,
          reason: null,
          restriction_effects: undefined,
        },
        findings: [],
        finding_summary: {
          status: "none",
          primary_code: null,
          categories: [],
        },
      }),
      taskCards: [
        buildTaskCard("B", {
          task_id: "current-task-1",
        }),
      ],
    });

    const releaseButton = screen.getByRole("button", {
      name: "Release Anes-B task",
    });
    expect(releaseButton).toBeEnabled();

    fireEvent.click(releaseButton);
    expect(onLoadReleasePreview).toHaveBeenCalledWith({
      ...expectedReleaseCommandFields,
      caseDisplayName: "CASE001 · Example",
      caseId: "CASE001",
      role: "B",
      willEnsureRestrictions: false,
      taskId: "release-action-task-1",
      taskUuid: "11111111-1111-4111-8111-111111111111",
    });
  });

  it("shows Browse release for the focused live task from release actions", () => {
    const onLoadReleasePreview = vi.fn();
    const selectedTaskDetail = buildSelectedTaskDetailWithLifecycle({
      release_action: {
        kind: "enabled",
        task_id: "release-action-live-task",
        task_uuid: "33333333-3333-4333-8333-333333333333",
        task_work_artifact_id: "artifact-1",
        role: "B",
        reason_code: null,
        reason: null,
        restriction_effects: releaseRestrictionEffects,
      },
      findings: [],
      finding_summary: {
        status: "none",
        primary_code: null,
        categories: [],
      },
    });
    renderWithQueryClient(
      <TaskWorkspaceInspector
        mode="live"
        capabilities={{
          canEditPlannerRestrictions: false,
          canOpenDraftIssues: false,
          canRecomputePlannerDraft: false,
          canPublishPlannerDraft: false,
          canReleaseLiveTask: true,
          canReleaseTaskCards: false,
          canManageCaseParticipants: true,
          canResolveAssignmentConcern: false,
        }}
        workspaceKey="browse"
        navigateToWorkspace={vi.fn()}
        onClearFocusedSlice={vi.fn()}
        onClearFocusedTask={vi.fn()}
        onLoadReleasePreview={onLoadReleasePreview}
        onOpenAssignmentControls={vi.fn()}
        onPlannerInputMutationCompleted={vi.fn()}
        onRetrySelectedCase={vi.fn()}
        onRetrySelectedTask={vi.fn()}
        onOpenSelectedSliceByTask={vi.fn()}
        liveBrowseReleaseAuthority={
          buildLiveBrowseLifecycleReleaseAuthority({
            focusTaskId: "task-1",
            mode: "live",
            selectedCaseDetail: null,
            selectedCaseDetailErrorMessage: null,
            selectedCaseDetailIsLoading: false,
            selectedInspectorRole: "B",
            selectedTaskDetail: selectedTaskDetail as never,
            selectedTaskDetailErrorMessage: null,
            selectedTaskDetailIsLoading: false,
            workspaceKey: "browse",
          })
        }
        search={{
          focus_case_id: "CASE001",
          focus_role: "B",
          focus_task_id: "task-1",
          mode: "live",
          view: "task",
          workspace: "browse",
        }}
        searchState={{
          focus_case_id: "CASE001",
          focus_role: "B",
          focus_task_id: "task-1",
          mode: "live",
          view: "task",
          workspace: "browse",
        }}
        selectedCaseDetail={null}
        selectedCase={
          {
            accrual_block_id: null,
            accrual_block_label: null,
            lifecycle_summary: defaultLifecycleSummary,
            assignment_block_id: "block-1",
            assignment_block_label: "Block 1",
            block_id: "block-1",
            block_label: "Block 1",
            block_phase: "phase_2_active",
            case_display_name: "CASE001 · Example",
            case_id: "CASE001",
            case_status: "case_phase_2_active",
            case_uuid: "11111111-1111-4111-8111-111111111111",
            index_accrued_at: null,
            is_carry_forward: false,
            owner_display_name: "Owner",
            owner_user_id: "owner-1",
            patient_age_years_at_accrual: 55,
            patient_mrn: "MRN-1",
            procedure_date: "2026-04-05",
            procedure_name: "Example Procedure",
            subset_locked_at: null,
            subset_selected: true,
            surgical_specialty: "General Surgery",
            task_cards: [buildTaskCard("B", { task_id: "task-1" })],
          } as never
        }
        selectedCaseErrorMessage={null}
        selectedCaseIsLoading={false}
        selectedTaskDetail={selectedTaskDetail as never}
        selectedTaskDetailErrorMessage={null}
        selectedTaskDetailIsLoading={false}
        selectedInspectorRole="B"
        selectedLiveTask={liveTask}
        selectedPreviewRow={null}
        selectedSliceCount={0}
        selectedSliceItems={[]}
        selectedSliceLabel={null}
        toggleFocusedTask={vi.fn()}
        view="task"
      />,
    );

    fireEvent.click(
      screen.getByRole("button", { name: "Release Anes-B task" }),
    );

    expect(onLoadReleasePreview).toHaveBeenCalledWith({
      ...expectedReleaseCommandFields,
      caseDisplayName: "CASE001 · Example",
      caseId: "CASE001",
      role: "B",
      willEnsureRestrictions: true,
      taskId: "release-action-live-task",
      taskUuid: "33333333-3333-4333-8333-333333333333",
    });
  });

  it("does not fall back to task-card release when live case detail lifecycle is unavailable", () => {
    renderBrowseLiveInspector({
      focusTaskId: null,
      selectedLiveTask: null,
      taskCards: [
        buildTaskCard("B", {
          task_id: "current-card-task",
        }),
      ],
    });

    expect(
      screen.queryByRole("button", { name: "Release Anes-B task" }),
    ).not.toBeInTheDocument();
  });

  it("does not use cached case detail lifecycle release when live case detail is errored", () => {
    renderBrowseLiveInspector({
      focusTaskId: null,
      selectedCaseErrorMessage: "Unable to load the selected case",
      selectedLiveTask: null,
      selectedCaseDetail: buildSelectedCaseDetailWithTaskLifecycle("B", {
        release_action: {
          kind: "enabled",
          task_id: "stale-lifecycle-card-task",
          task_uuid: "stale-lifecycle-card-task-uuid",
          task_work_artifact_id: "artifact-1",
          role: "B",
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
        findings: [],
        finding_summary: {
          status: "none",
          primary_code: null,
          categories: [],
        },
      }),
      taskCards: [
        buildTaskCard("B", {
          task_id: "current-card-task",
        }),
      ],
    });

    expect(
      screen.queryByRole("button", { name: "Release Anes-B task" }),
    ).not.toBeInTheDocument();
  });

  it("uses selected case detail lifecycle release action for live case-detail cards", () => {
    const { onLoadReleasePreview } = renderBrowseLiveInspector({
      focusTaskId: null,
      selectedLiveTask: null,
      selectedCaseDetail: buildSelectedCaseDetailWithTaskLifecycle("B", {
        release_action: {
          kind: "enabled",
          task_id: "lifecycle-card-task",
          task_uuid: "lifecycle-card-task-uuid",
          task_work_artifact_id: "artifact-1",
          role: "B",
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
        findings: [],
        finding_summary: {
          status: "none",
          primary_code: null,
          categories: [],
        },
      }),
      taskCards: [
        buildTaskCard("B", {
          task_id: "legacy-card-task",
        }),
      ],
    });

    fireEvent.click(
      screen.getByRole("button", { name: "Release Anes-B task" }),
    );

    expect(onLoadReleasePreview).toHaveBeenCalledWith({
      ...expectedReleaseCommandFields,
      caseDisplayName: "CASE001 · Example",
      caseId: "CASE001",
      role: "B",
      willEnsureRestrictions: true,
      taskId: "lifecycle-card-task",
      taskUuid: "lifecycle-card-task-uuid",
    });
  });

  it("does not fall back to legacy card release when live case detail lifecycle has no target", () => {
    renderBrowseLiveInspector({
      focusTaskId: null,
      selectedLiveTask: null,
      selectedCaseDetail: buildSelectedCaseDetailWithTaskLifecycle("B", {
        release_action: {
          kind: "no_target",
          task_id: null,
          task_uuid: null,
          role: "B",
          reason_code: "task_missing",
          reason: null,
          restriction_effects: null,
        },
        findings: [],
        finding_summary: {
          status: "none",
          primary_code: null,
          categories: [],
        },
      }),
      taskCards: [buildTaskCard("B", { task_id: "legacy-card-task" })],
    });

    expect(
      screen.queryByRole("button", { name: "Release Anes-B task" }),
    ).not.toBeInTheDocument();
  });

  it("uses selected live detail lifecycle release action for focused live tasks", () => {
    const selectedLiveTask = { ...liveTask };
    const { onLoadReleasePreview } = renderBrowseLiveInspector({
      selectedLiveTask,
      selectedTaskDetail: buildSelectedTaskDetailWithLifecycle({
        release_action: {
          kind: "enabled",
          task_id: "lifecycle-detail-task",
          task_uuid: "lifecycle-detail-task-uuid",
          task_work_artifact_id: "artifact-1",
          role: "B",
          reason_code: null,
          reason: null,
          restriction_effects: releaseRestrictionEffects,
        },
        findings: [],
        finding_summary: {
          status: "none",
          primary_code: null,
          categories: [],
        },
      }),
      taskCards: [buildTaskCard("B", { task_id: "legacy-card-task" })],
    });

    fireEvent.click(
      screen.getByRole("button", { name: "Release Anes-B task" }),
    );

    expect(onLoadReleasePreview).toHaveBeenCalledWith({
      ...expectedReleaseCommandFields,
      caseDisplayName: "CASE001 · Example",
      caseId: "CASE001",
      role: "B",
      willEnsureRestrictions: true,
      taskId: "lifecycle-detail-task",
      taskUuid: "lifecycle-detail-task-uuid",
    });
  });

  it("launches Browse release from an enabled lifecycle action without restriction effects", () => {
    const onLoadReleasePreview = vi.fn();
    renderBrowseLiveInspector({
      onLoadReleasePreview,
      selectedTaskDetail: buildSelectedTaskDetailWithLifecycle({
        release_action: {
          kind: "enabled",
          task_id: "lifecycle-detail-task",
          task_uuid: "lifecycle-detail-task-uuid",
          task_work_artifact_id: "artifact-1",
          role: "B",
          reason_code: null,
          reason: null,
          restriction_effects: undefined,
        },
        findings: [],
        finding_summary: {
          status: "none",
          primary_code: null,
          categories: [],
        },
      }),
      selectedLiveTask: { ...liveTask },
      taskCards: [buildTaskCard("B", { task_id: "legacy-card-task" })],
    });

    const releaseButton = screen.getByRole("button", {
      name: "Release Anes-B task",
    });
    expect(releaseButton).toBeEnabled();

    fireEvent.click(releaseButton);
    expect(onLoadReleasePreview).toHaveBeenCalledWith({
      ...expectedReleaseCommandFields,
      caseDisplayName: "CASE001 · Example",
      caseId: "CASE001",
      role: "B",
      willEnsureRestrictions: false,
      taskId: "lifecycle-detail-task",
      taskUuid: "lifecycle-detail-task-uuid",
    });
  });

  it("does not fall back when selected live detail lifecycle has no target", () => {
    renderBrowseLiveInspector({
      selectedTaskDetail: buildSelectedTaskDetailWithLifecycle({
        release_action: {
          kind: "no_target",
          task_id: null,
          task_uuid: null,
          role: "B",
          reason_code: "task_missing",
          reason: null,
          restriction_effects: null,
        },
        findings: [],
        finding_summary: {
          status: "none",
          primary_code: null,
          categories: [],
        },
      }),
      selectedLiveTask: { ...liveTask },
      taskCards: [buildTaskCard("B", { task_id: "legacy-card-task" })],
    });

    expect(
      screen.queryByRole("button", { name: "Release Anes-B task" }),
    ).not.toBeInTheDocument();
  });

  it("does not render Browse release for a not-applicable lifecycle action", () => {
    renderBrowseLiveInspector({
      selectedTaskDetail: buildSelectedTaskDetailWithLifecycle({
        release_action: {
          kind: "not_applicable",
          task_id: null,
          task_uuid: null,
          role: "B",
          reason_code: "unsupported_role",
          reason: null,
          restriction_effects: null,
        },
        findings: [],
        finding_summary: {
          status: "none",
          primary_code: null,
          categories: [],
        },
      }),
      selectedLiveTask: { ...liveTask },
      taskCards: [buildTaskCard("B", { task_id: "legacy-card-task" })],
    });

    expect(
      screen.queryByRole("button", { name: "Release Anes-B task" }),
    ).not.toBeInTheDocument();
  });

  it("does not render Browse release for a malformed enabled action missing authority", () => {
    const onLoadReleasePreview = vi.fn();
    renderBrowseLiveInspector({
      onLoadReleasePreview,
      selectedTaskDetail: buildSelectedTaskDetailWithLifecycle({
        release_action: {
          kind: "enabled",
          authority_key: null,
          task_id: "lifecycle-detail-task",
          task_uuid: "lifecycle-detail-task-uuid",
          task_work_artifact_id: "artifact-1",
          role: "B",
          reason_code: null,
          reason: null,
          restriction_effects: releaseRestrictionEffects,
        },
        findings: [],
        finding_summary: {
          status: "none",
          primary_code: null,
          categories: [],
        },
      }),
      selectedLiveTask: { ...liveTask },
      taskCards: [buildTaskCard("B", { task_id: "legacy-card-task" })],
    });

    expect(
      screen.queryByRole("button", { name: "Release Anes-B task" }),
    ).not.toBeInTheDocument();
    expect(onLoadReleasePreview).not.toHaveBeenCalled();
  });

  it("shows a retryable task-detail error instead of using stale lifecycle authority", () => {
    const onRetrySelectedTask = vi.fn();
    renderBrowseLiveInspector({
      onRetrySelectedTask,
      selectedTaskDetail: buildSelectedTaskDetailWithLifecycle({
        release_action: {
          kind: "enabled",
          task_id: "stale-lifecycle-task",
          task_uuid: "stale-lifecycle-task-uuid",
          task_work_artifact_id: "artifact-1",
          role: "B",
          reason_code: null,
          reason: null,
          restriction_effects: releaseRestrictionEffects,
        },
        findings: [],
        finding_summary: {
          status: "none",
          primary_code: null,
          categories: [],
        },
      }),
      selectedTaskDetailErrorMessage: "Unable to load task details.",
      selectedLiveTask: { ...liveTask },
      taskCards: [buildTaskCard("B", { task_id: "legacy-card-task" })],
    });

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Unable to load task details.",
    );
    expect(
      screen.queryByRole("button", { name: "Release Anes-B task" }),
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry task details" }));

    expect(onRetrySelectedTask).toHaveBeenCalledOnce();
  });

  it("renders task-id-only focus loading before case context hydrates", () => {
    renderBrowseLiveInspector({
      focusCaseId: null,
      selectedCase: null,
      selectedLiveTask: null,
      selectedTaskDetail: null,
      selectedTaskDetailIsLoading: true,
      taskCards: [],
    });

    expect(screen.getByText("Loading selected task")).toBeInTheDocument();
  });

  it("renders task-id-only focus error with retry before case context hydrates", () => {
    const onRetrySelectedTask = vi.fn();
    renderBrowseLiveInspector({
      focusCaseId: null,
      onRetrySelectedTask,
      selectedCase: null,
      selectedLiveTask: null,
      selectedTaskDetail: null,
      selectedTaskDetailErrorMessage: "Unable to load task details.",
      taskCards: [],
    });

    expect(screen.getByText("Unable to load task details.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry task details" }));

    expect(onRetrySelectedTask).toHaveBeenCalledOnce();
  });

  it("routes task-id-only hydrated case errors to case retry", () => {
    const onRetrySelectedCase = vi.fn();
    const onRetrySelectedTask = vi.fn();
    renderBrowseLiveInspector({
      focusCaseId: null,
      onRetrySelectedCase,
      onRetrySelectedTask,
      selectedCase: null,
      selectedCaseErrorMessage: "Unable to load case details.",
      selectedLiveTask: null,
      selectedTaskDetail: {
        case: { case_id: "CASE001" },
        role: "B",
      },
      taskCards: [],
    });

    expect(screen.getByText("Unable to load case details.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry case details" }));

    expect(onRetrySelectedCase).toHaveBeenCalledOnce();
    expect(onRetrySelectedTask).not.toHaveBeenCalled();
  });

  it("does not fall back to task-card release action when the selected live task has null release action", () => {
    const selectedLiveTask = { ...liveTask, lifecycle: null };
    renderBrowseLiveInspector({
      selectedLiveTask,
      taskCards: [buildTaskCard("B", { task_id: "task-1" })],
    });

    expect(
      screen.queryByRole("button", { name: "Release Anes-B task" }),
    ).not.toBeInTheDocument();
  });

  it("does not render Browse release from task-card state alone", () => {
    renderBrowseLiveInspector({
      selectedLiveTask: null,
      taskCards: [
        buildTaskCard("B", {
          task_id: "task-1",
        }),
      ],
    });

    expect(
      screen.queryByRole("button", { name: "Release Anes-B task" }),
    ).not.toBeInTheDocument();
  });

  it("does not render Browse release when only a task-card is selected", () => {
    renderBrowseLiveInspector({
      selectedLiveTask: null,
      taskCards: [buildTaskCard("B", { task_id: "task-1" })],
    });

    expect(
      screen.queryByRole("button", { name: "Release Anes-B task" }),
    ).not.toBeInTheDocument();
  });

  it("does not render Browse release for a disabled focused live task release action", () => {
    const onLoadReleasePreview = vi.fn();
    const selectedTaskDetail = buildSelectedTaskDetailWithLifecycle({
      release_action: {
        kind: "disabled",
        task_id: "release-action-disabled-live-task",
        task_uuid: "44444444-4444-4444-8444-444444444444",
        role: "B",
        reason_code: "task_terminal",
        reason:
          "Completed or submitted tasks cannot be released for reassignment.",
        restriction_effects: null,
      },
      findings: [],
      finding_summary: {
        status: "none",
        primary_code: null,
        categories: [],
      },
    });
    renderWithQueryClient(
      <TaskWorkspaceInspector
        mode="live"
        capabilities={{
          canEditPlannerRestrictions: false,
          canOpenDraftIssues: false,
          canRecomputePlannerDraft: false,
          canPublishPlannerDraft: false,
          canReleaseLiveTask: false,
          canReleaseTaskCards: false,
          canManageCaseParticipants: true,
          canResolveAssignmentConcern: false,
        }}
        workspaceKey="browse"
        navigateToWorkspace={vi.fn()}
        onClearFocusedSlice={vi.fn()}
        onClearFocusedTask={vi.fn()}
        onLoadReleasePreview={onLoadReleasePreview}
        onOpenAssignmentControls={vi.fn()}
        onPlannerInputMutationCompleted={vi.fn()}
        onRetrySelectedCase={vi.fn()}
        onRetrySelectedTask={vi.fn()}
        onOpenSelectedSliceByTask={vi.fn()}
        liveBrowseReleaseAuthority={
          buildLiveBrowseLifecycleReleaseAuthority({
            focusTaskId: "task-1",
            mode: "live",
            selectedCaseDetail: null,
            selectedCaseDetailErrorMessage: null,
            selectedCaseDetailIsLoading: false,
            selectedInspectorRole: "B",
            selectedTaskDetail: selectedTaskDetail as never,
            selectedTaskDetailErrorMessage: null,
            selectedTaskDetailIsLoading: false,
            workspaceKey: "browse",
          })
        }
        search={{
          focus_case_id: "CASE001",
          focus_role: "B",
          focus_task_id: "task-1",
          mode: "live",
          view: "task",
          workspace: "browse",
        }}
        searchState={{
          focus_case_id: "CASE001",
          focus_role: "B",
          focus_task_id: "task-1",
          mode: "live",
          view: "task",
          workspace: "browse",
        }}
        selectedCaseDetail={null}
        selectedCase={
          {
            accrual_block_id: null,
            accrual_block_label: null,
            lifecycle_summary: defaultLifecycleSummary,
            assignment_block_id: "block-1",
            assignment_block_label: "Block 1",
            block_id: "block-1",
            block_label: "Block 1",
            block_phase: "phase_2_active",
            case_display_name: "CASE001 · Example",
            case_id: "CASE001",
            case_status: "case_phase_2_active",
            case_uuid: "11111111-1111-4111-8111-111111111111",
            index_accrued_at: null,
            is_carry_forward: false,
            owner_display_name: "Owner",
            owner_user_id: "owner-1",
            patient_age_years_at_accrual: 55,
            patient_mrn: "MRN-1",
            procedure_date: "2026-04-05",
            procedure_name: "Example Procedure",
            subset_locked_at: null,
            subset_selected: true,
            surgical_specialty: "General Surgery",
            task_cards: [buildTaskCard("B", { task_id: "task-1" })],
          } as never
        }
        selectedCaseErrorMessage={null}
        selectedCaseIsLoading={false}
        selectedTaskDetail={selectedTaskDetail as never}
        selectedTaskDetailErrorMessage={null}
        selectedTaskDetailIsLoading={false}
        selectedInspectorRole="B"
        selectedLiveTask={liveTask}
        selectedPreviewRow={null}
        selectedSliceCount={0}
        selectedSliceItems={[]}
        selectedSliceLabel={null}
        toggleFocusedTask={vi.fn()}
        view="task"
      />,
    );

    expect(
      screen.queryByRole("button", { name: "Release Anes-B task" }),
    ).not.toBeInTheDocument();
    expect(onLoadReleasePreview).not.toHaveBeenCalled();
  });

  it("does not render Planner Studio release from disabled live lifecycle actions", () => {
    renderPlannerPreviewInspector({
      selectedCaseDetail: {
        task_details: [
          {
            role: "B",
            live_lifecycle: {
              release_action: {
                kind: "disabled",
                task_id: "release-action-task-b",
                task_uuid: "11111111-1111-4111-8111-111111111111",
                role: "B",
                reason_code: "task_not_assigned",
                reason:
                  "This task is not currently assigned and cannot be released.",
                restriction_effects: null,
              },
              findings: [],
              finding_summary: {
                status: "none",
                primary_code: null,
                categories: [],
              },
            },
          },
          {
            role: "C",
            live_lifecycle: {
              release_action: {
                kind: "disabled",
                task_id: "release-action-task-c",
                task_uuid: "22222222-2222-4222-8222-222222222222",
                role: "C",
                reason_code: "task_terminal",
                reason:
                  "Completed or submitted tasks cannot be released for reassignment.",
                restriction_effects: null,
              },
              findings: [],
              finding_summary: {
                status: "none",
                primary_code: null,
                categories: [],
              },
            },
          },
        ],
      },
      taskCards: [
        buildTaskCard("B"),
        buildTaskCard("C"),
        buildTaskCard("D", { task_id: null }),
      ],
    });

    expect(
      screen.queryByRole("button", { name: "Release Anes-B task" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Release Anes-C task" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Release Anes-D task" }),
    ).not.toBeInTheDocument();
  });

  it("does not use case-detail release authority when focused Planner detail is missing live lifecycle", () => {
    const onLoadReleasePreview = vi.fn();

    renderPlannerPreviewInspector({
      onLoadReleasePreview,
      selectedTaskDetail: {
        role: "B",
      },
      selectedCaseDetail: {
        task_details: [
          {
            role: "B",
            live_lifecycle: {
              release_action: {
                kind: "enabled",
                task_id: "case-detail-task-b",
                task_uuid: "11111111-1111-4111-8111-111111111111",
                task_work_artifact_id: "artifact-1",
                role: "B",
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
              findings: [],
              finding_summary: {
                status: "none",
                primary_code: null,
                categories: [],
              },
            },
          },
        ],
      },
      taskCards: [buildTaskCard("B")],
    });

    expect(
      screen.queryByRole("button", { name: "Release Anes-B task" }),
    ).not.toBeInTheDocument();
    expect(onLoadReleasePreview).not.toHaveBeenCalled();
  });

  it("hides rater correction actions unless the feature is enabled", () => {
    renderBrowseLiveInspector({
      raterCorrectionUiEnabled: false,
      taskCards: [
        buildTaskCard("B", {
          status: "task_locked",
          task_id: "task-b",
        }),
      ],
    });

    expect(
      screen.queryByRole("button", {
        name: "Request rater correction for Anes-B task",
      }),
    ).not.toBeInTheDocument();
  });

  it("opens rater correction actions when enabled for locked secondary tasks", () => {
    const onOpenRaterCorrection = vi.fn();
    renderBrowseLiveInspector({
      onOpenRaterCorrection,
      raterCorrectionOpenEnabled: true,
      raterCorrectionUiEnabled: true,
      taskCards: [
        buildTaskCard("B", {
          status: "task_locked",
          task_id: "task-b",
        }),
      ],
    });

    fireEvent.click(
      screen.getByRole("button", {
        name: "Request rater correction for Anes-B task",
      }),
    );

    expect(onOpenRaterCorrection).toHaveBeenCalledWith(
      expect.objectContaining({
        action: "open",
        role: "B",
        taskId: "task-b",
      }),
    );
  });

  it("hides new rater correction requests when opening corrections is disabled", () => {
    renderBrowseLiveInspector({
      raterCorrectionOpenEnabled: false,
      raterCorrectionUiEnabled: true,
      taskCards: [
        buildTaskCard("B", {
          status: "task_locked",
          task_id: "task-b",
        }),
      ],
    });

    expect(
      screen.queryByRole("button", {
        name: "Request rater correction for Anes-B task",
      }),
    ).not.toBeInTheDocument();
  });

  it("opens rater correction actions when enabled for locked Anes-A tasks without downstream evidence", () => {
    const onOpenRaterCorrection = vi.fn();
    renderBrowseLiveInspector({
      onOpenRaterCorrection,
      raterCorrectionOpenEnabled: true,
      raterCorrectionUiEnabled: true,
      taskCards: [
        buildTaskCard("A", {
          status: "task_locked",
          task_id: "task-a",
        }),
      ],
    });

    fireEvent.click(
      screen.getByRole("button", {
        name: "Request rater correction for Anes-A task",
      }),
    );

    expect(onOpenRaterCorrection).toHaveBeenCalledWith(
      expect.objectContaining({
        action: "open",
        role: "A",
        taskId: "task-a",
      }),
    );
  });

  it("opens cancel rater correction actions for open correction tasks", () => {
    const onOpenRaterCorrection = vi.fn();
    renderBrowseLiveInspector({
      onOpenRaterCorrection,
      raterCorrectionOpenEnabled: false,
      raterCorrectionUiEnabled: true,
      taskCards: [
        buildTaskCard("D", {
          correction_request_id: "correction-request-d",
          status: "task_assigned",
          task_id: "task-d",
          work_kind: "rater_correction",
        }),
      ],
    });

    fireEvent.click(
      screen.getByRole("button", {
        name: "Cancel rater correction for Anes-D task",
      }),
    );

    expect(onOpenRaterCorrection).toHaveBeenCalledWith(
      expect.objectContaining({
        action: "cancel",
        role: "D",
        taskId: "task-d",
      }),
    );
  });

  it("opens a new rater correction request for locked submitted correction tasks", () => {
    const onOpenRaterCorrection = vi.fn();
    renderBrowseLiveInspector({
      onOpenRaterCorrection,
      raterCorrectionOpenEnabled: true,
      raterCorrectionUiEnabled: true,
      taskCards: [
        buildTaskCard("C", {
          status: "task_locked",
          task_id: "task-c",
          work_kind: "rater_correction",
        }),
      ],
    });

    fireEvent.click(
      screen.getByRole("button", {
        name: "Request rater correction for Anes-C task",
      }),
    );

    expect(
      screen.queryByRole("button", {
        name: "Cancel rater correction for Anes-C task",
      }),
    ).not.toBeInTheDocument();
    expect(onOpenRaterCorrection).toHaveBeenCalledWith(
      expect.objectContaining({
        action: "open",
        role: "C",
        taskId: "task-c",
      }),
    );
  });

  it("hides Anes-A rater correction when downstream task-card evidence exists", () => {
    renderBrowseLiveInspector({
      raterCorrectionOpenEnabled: true,
      raterCorrectionUiEnabled: true,
      taskCards: [
        buildTaskCard("A", {
          status: "task_locked",
          task_id: "task-a",
        }),
        buildTaskCard("B", {
          status: "task_assigned",
          task_id: "task-b",
        }),
      ],
    });

    expect(
      screen.queryByRole("button", {
        name: "Request rater correction for Anes-A task",
      }),
    ).not.toBeInTheDocument();
  });
});
