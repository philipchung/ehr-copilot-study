import { describe, expect, it, vi } from "vitest";

import type { AdminWorkspaceCaseListItem } from "../../api/admin";
import { buildRaterCorrectionTaskCardActions } from "./raterCorrectionActions";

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
    current_assignment_decision_id?: string | null;
    current_work_artifact_id?: string | null;
    locked_at?: string | null;
    planned?: unknown | null;
    status?: string | null;
    submitted_at?: string | null;
    task_id?: string | null;
    task_uuid?: string | null;
    work_kind?: string;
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
      current_assignment_decision_id:
        overrides.current_assignment_decision_id ?? null,
      current_work_artifact_id: overrides.current_work_artifact_id ?? null,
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
      task_uuid:
        overrides.task_uuid === undefined
          ? `task-uuid-${role.toLowerCase()}`
          : overrides.task_uuid,
      unassignable: false,
      work_kind: overrides.work_kind ?? "standard",
      workflow_step_id: null,
      workstream_id: null,
    },
    planned: overrides.planned ?? null,
  };
}

function buildCase(
  taskCards: ReturnType<typeof buildTaskCard>[],
): AdminWorkspaceCaseListItem {
  return {
    accrual_block_id: null,
    accrual_block_label: null,
    assignment_block_id: "block-1",
    assignment_block_label: "Block 1",
    block_id: "block-1",
    block_label: "Block 1",
    block_phase: "phase_1_active",
    case_display_name: "CASE001 · Example",
    case_id: "CASE001",
    case_status: "case_phase_1_active",
    case_uuid: "11111111-1111-4111-8111-111111111111",
    index_accrued_at: null,
    is_carry_forward: false,
    lifecycle_summary: defaultLifecycleSummary,
    owner_display_name: "Owner",
    owner_user_id: "22222222-2222-4222-8222-222222222222",
    patient_age_years_at_accrual: 55,
    patient_mrn: "MRN-1",
    procedure_date: "2026-04-05",
    procedure_name: "Example Procedure",
    subset_locked_at: null,
    subset_selected: true,
    surgical_specialty: "General Surgery",
    task_cards: taskCards,
  } as AdminWorkspaceCaseListItem;
}

function buildActions(args: {
  mode?: "live" | "preview";
  openEnabled?: boolean;
  selectedCase?: AdminWorkspaceCaseListItem | null;
  uiEnabled?: boolean;
}) {
  return buildRaterCorrectionTaskCardActions({
    mode: args.mode ?? "live",
    onOpenRaterCorrection: vi.fn(),
    openEnabled: args.openEnabled ?? true,
    selectedCase: args.selectedCase ?? buildCase([]),
    uiEnabled: args.uiEnabled ?? true,
  });
}

describe("buildRaterCorrectionTaskCardActions", () => {
  it("returns no actions when UI is disabled, in preview mode, or without a selected case", () => {
    expect(
      buildActions({
        uiEnabled: false,
        selectedCase: buildCase([
          buildTaskCard("B", { status: "task_locked" }),
        ]),
      }),
    ).toBeUndefined();
    expect(
      buildActions({
        mode: "preview",
        selectedCase: buildCase([
          buildTaskCard("B", { status: "task_locked" }),
        ]),
      }),
    ).toBeUndefined();
    expect(buildActions({ selectedCase: null })).toBeUndefined();
  });

  it("hides new request actions when opening corrections is disabled", () => {
    const actions = buildActions({
      openEnabled: false,
      selectedCase: buildCase([
        buildTaskCard("B", { status: "task_locked", task_id: "task-b" }),
      ]),
    });

    expect(actions?.B).toBeUndefined();
  });

  it("offers request correction for locked secondary tasks", () => {
    const actions = buildActions({
      selectedCase: buildCase([
        buildTaskCard("B", { status: "task_locked", task_id: "task-b" }),
      ]),
    });

    expect(actions?.B?.[0]).toMatchObject({
      ariaLabel: "Request rater correction for Anes-B task",
      label: "Request Correction",
    });
  });

  it("offers request correction for locked Anes-A tasks without downstream evidence", () => {
    const actions = buildActions({
      selectedCase: buildCase([
        buildTaskCard("A", { status: "task_locked", task_id: "task-a" }),
      ]),
    });

    expect(actions?.A?.[0]).toMatchObject({
      ariaLabel: "Request rater correction for Anes-A task",
      label: "Request Correction",
    });
  });

  it("blocks Anes-A correction when downstream secondary task evidence exists", () => {
    const downstreamVariants = [
      buildTaskCard("B", { status: "task_assigned", task_id: "task-b" }),
      buildTaskCard("B", { current_assignment_decision_id: "assignment-b" }),
      buildTaskCard("B", { current_work_artifact_id: "artifact-b" }),
      buildTaskCard("B", { locked_at: "2026-04-01T12:00:00Z" }),
      buildTaskCard("B", { submitted_at: "2026-04-01T12:00:00Z" }),
      buildTaskCard("B", { task_uuid: "task-uuid-b" }),
      buildTaskCard("B", { planned: { status: "assigned" } }),
    ];

    for (const downstreamCard of downstreamVariants) {
      expect(
        buildActions({
          selectedCase: buildCase([
            buildTaskCard("A", {
              status: "task_locked",
              task_id: "task-a",
            }),
            downstreamCard,
          ]),
        })?.A,
      ).toBeUndefined();
    }
  });

  it("offers cancel correction only for open non-locked rater correction tasks", () => {
    const actions = buildActions({
      selectedCase: buildCase([
        buildTaskCard("D", {
          correction_request_id: "correction-request-d",
          status: "task_assigned",
          task_id: "task-d",
          work_kind: "rater_correction",
        }),
      ]),
    });

    expect(actions?.D?.[0]).toMatchObject({
      ariaLabel: "Cancel rater correction for Anes-D task",
      label: "Cancel Correction",
    });
  });

  it("keeps cancel correction available when opening new corrections is disabled", () => {
    const actions = buildActions({
      openEnabled: false,
      selectedCase: buildCase([
        buildTaskCard("D", {
          correction_request_id: "correction-request-d",
          status: "task_assigned",
          task_id: "task-d",
          work_kind: "rater_correction",
        }),
      ]),
    });

    expect(actions?.D?.[0]).toMatchObject({
      ariaLabel: "Cancel rater correction for Anes-D task",
      label: "Cancel Correction",
    });
  });

  it("does not offer cancel for rater correction work without a correction request id", () => {
    const actions = buildActions({
      selectedCase: buildCase([
        buildTaskCard("D", {
          correction_request_id: null,
          status: "task_assigned",
          task_id: "task-d",
          work_kind: "rater_correction",
        }),
      ]),
    });

    expect(actions?.D).toBeUndefined();
  });

  it("offers a new request for locked submitted correction tasks instead of cancel", () => {
    const actions = buildActions({
      selectedCase: buildCase([
        buildTaskCard("C", {
          status: "task_locked",
          task_id: "task-c",
          work_kind: "rater_correction",
        }),
      ]),
    });

    expect(actions?.C?.[0]).toMatchObject({
      ariaLabel: "Request rater correction for Anes-C task",
      label: "Request Correction",
    });
  });

  it("offers a new request for locked submitted Anes-A correction tasks without downstream evidence", () => {
    const actions = buildActions({
      selectedCase: buildCase([
        buildTaskCard("A", {
          correction_request_id: "correction-request-a",
          status: "task_locked",
          task_id: "task-a",
          work_kind: "rater_correction",
        }),
      ]),
    });

    expect(actions?.A?.[0]).toMatchObject({
      ariaLabel: "Request rater correction for Anes-A task",
      label: "Request Correction",
    });
  });

  it("does not offer a new request for locked submitted correction tasks when opening is disabled", () => {
    const actions = buildActions({
      openEnabled: false,
      selectedCase: buildCase([
        buildTaskCard("C", {
          correction_request_id: "correction-request-c",
          status: "task_locked",
          task_id: "task-c",
          work_kind: "rater_correction",
        }),
      ]),
    });

    expect(actions?.C).toBeUndefined();
  });

  it("passes the selected task context to the opener", () => {
    const onOpenRaterCorrection = vi.fn();
    const actions = buildRaterCorrectionTaskCardActions({
      mode: "live",
      onOpenRaterCorrection,
      openEnabled: true,
      selectedCase: buildCase([
        buildTaskCard("B", { status: "task_locked", task_id: "task-b" }),
      ]),
      uiEnabled: true,
    });

    actions?.B?.[0]?.onSelect();

    expect(onOpenRaterCorrection).toHaveBeenCalledWith({
      action: "open",
      assigneeDisplayName: "Jordan Patel",
      caseDisplayName: "CASE001 · Example",
      caseId: "CASE001",
      role: "B",
      taskId: "task-b",
    });
  });
});
