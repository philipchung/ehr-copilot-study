import { describe, expect, it } from "vitest";

import {
  buildAdminActionBadge,
  buildAdminCaseLifecycleActionDisplay,
  buildAnesAEvalDisplay,
  buildChartReviewPlanCreationDisplay,
  buildRoleEvalDisplay,
} from "./adminPageHelpers";

describe("buildAdminActionBadge", () => {
  it("treats protocol deviation as a danger badge", () => {
    expect(buildAdminActionBadge("protocol_deviation")).toEqual({
      label: "Protocol deviation",
      tone: "danger",
      kind: "primary",
    });
  });

  it("preserves the multiple action label and danger tone", () => {
    expect(buildAdminActionBadge("multiple")).toEqual({
      label: "Multiple",
      tone: "danger",
      kind: "primary",
    });
  });
});

describe("buildAdminCaseLifecycleActionDisplay", () => {
  it("builds the public admin action display from lifecycle summary", () => {
    const display = buildAdminCaseLifecycleActionDisplay({
      lifecycle_summary: {
        public_action_status: "needs_reassignment",
        public_action_bucket: "action_required",
        visible_reasons: ["Anes-B: Needs Reassignment"],
      },
    } as never);

    expect(display).toMatchObject({
      badge: {
        label: "Needs Assignment",
        tone: "danger",
        kind: "primary",
      },
      hasMeaningfulAdminAction: true,
      needsAdminAction: true,
      reasons: ["Anes-B: Needs Assignment"],
      status: "needs_reassignment",
    });
  });

  it("keeps hidden lifecycle issues out of public admin action display", () => {
    const display = buildAdminCaseLifecycleActionDisplay({
      lifecycle_summary: {
        public_action_status: "none",
        public_action_bucket: "no_action",
        visible_reasons: [],
        finding_summary: {
          status: "blocked",
          primary_code: "hidden_lifecycle_issue",
          categories: ["lifecycle"],
        },
      },
    } as never);

    expect(display).toEqual({
      badge: {
        label: "None",
        tone: "not-applicable",
        kind: "primary",
      },
      hasMeaningfulAdminAction: false,
      needsAdminAction: false,
      reasons: [],
      status: "none",
    });
  });
});

describe("buildRoleEvalDisplay", () => {
  it("folds candidate count into the unassigned preview title", () => {
    const display = buildRoleEvalDisplay(
      {
        case_id: "CASE-1",
        task_cards: [
          {
            role: "B",
            current: null,
            planned: {
              assignee_display_name: null,
              assignee_user_id: null,
              candidate_count: 9,
              informational_only: false,
              status: "unassigned",
              unassignable: false,
            },
          },
        ],
      } as never,
      "B",
      { mode: "preview" },
    );

    expect(display.title).toBe("Planned: No evaluator (9 candidates)");
    expect(display.badges[0]?.label).toBe("Planned Unassigned");
    expect(display.draftDetailLabel).toBe(
      "Current: Unassigned -> Planned: No evaluator (9 candidates)",
    );
  });

  it("drops the redundant live-assignee detail in preview", () => {
    const display = buildRoleEvalDisplay(
      {
        case_id: "CASE-1",
        task_cards: [
          {
            role: "B",
            current: {
              assignee_display_name: "Jordan Patel",
              assignee_user_id: "jpatel",
              due_at: null,
              draft_assignee_display_name: null,
              draft_assignee_user_id: null,
              draft_candidate_count: 0,
              draft_present: false,
              draft_status: null,
              draft_unassignable: false,
              locked_at: null,
              status: "task_assigned",
              submitted_at: null,
              task_id: "task-1",
              task_step: "task_started",
            },
            planned: {
              assignee_display_name: "Jordan Patel",
              assignee_user_id: "jpatel",
              candidate_count: 3,
              informational_only: false,
              status: "assigned",
              unassignable: false,
            },
          },
        ],
      } as never,
      "B",
      { mode: "preview" },
    );

    expect(display.title).toBe("Planned: Jordan Patel");
    expect(display.badges[0]?.label).toBe("Planned Assigned");
    expect(display.draftDetailLabel).toBeUndefined();
  });

  it("shows current to planned detail when preview changes evaluator", () => {
    const display = buildRoleEvalDisplay(
      {
        case_id: "CASE-1",
        task_cards: [
          {
            role: "C",
            current: {
              assignee_display_name: "Jordan Patel",
              assignee_user_id: "jpatel",
              due_at: null,
              draft_assignee_display_name: null,
              draft_assignee_user_id: null,
              draft_candidate_count: 0,
              draft_present: false,
              draft_status: null,
              draft_unassignable: false,
              locked_at: null,
              status: "task_assigned",
              submitted_at: null,
              task_id: "task-1",
              task_step: "task_started",
            },
            planned: {
              assignee_display_name: "Riley Chen",
              assignee_user_id: "rchen",
              candidate_count: 2,
              informational_only: false,
              status: "assigned",
              unassignable: false,
            },
          },
        ],
      } as never,
      "C",
      { mode: "preview" },
    );

    expect(display.title).toBe("Planned: Riley Chen");
    expect(display.draftDetailLabel).toBe(
      "Current: Jordan Patel -> Planned: Riley Chen",
    );
  });

  it("uses current labels in live mode even when a plan exists", () => {
    const display = buildRoleEvalDisplay(
      {
        case_id: "CASE-1",
        task_cards: [
          {
            role: "D",
            current: {
              assignee_display_name: "Jordan Patel",
              assignee_user_id: "jpatel",
              due_at: null,
              draft_assignee_display_name: null,
              draft_assignee_user_id: null,
              draft_candidate_count: 0,
              draft_present: false,
              draft_status: null,
              draft_unassignable: false,
              locked_at: null,
              status: "task_assigned",
              submitted_at: null,
              task_id: "task-1",
              task_step: "task_started",
            },
            planned: {
              assignee_display_name: "Riley Chen",
              assignee_user_id: "rchen",
              candidate_count: 2,
              informational_only: false,
              status: "assigned",
              unassignable: false,
            },
          },
        ],
      } as never,
      "D",
      { mode: "live" },
    );

    expect(display.title).toBe("Jordan Patel");
    expect(display.badges[0]?.label).toBe("Assigned");
    expect(display.draftDetailLabel).toBeUndefined();
  });
});

describe("Anes-A case column displays", () => {
  const row = {
    case_id: "CASE-1",
    owner_display_name: "Case Owner",
    owner_user_id: "owner-user",
    subset_selected: true,
    task_cards: [
      {
        role: "A",
        current: {
          assignee_display_name: "Task Assignee",
          assignee_user_id: "task-assignee",
          due_at: null,
          draft_assignee_display_name: null,
          draft_assignee_user_id: null,
          draft_candidate_count: 0,
          draft_present: false,
          draft_status: null,
          draft_unassignable: false,
          locked_at: null,
          status: "task_in_progress",
          submitted_at: null,
          task_id: "task-a",
          task_step: "manual_chart_review",
        },
        planned: null,
      },
    ],
  };

  it("uses the Anes-A task assignee for Chart Review & Plan Creation", () => {
    const display = buildChartReviewPlanCreationDisplay(row as never);

    expect(display.title).toBe("Task Assignee");
  });

  it("uses the Anes-A task assignee for Anes-A Evaluation", () => {
    const display = buildAnesAEvalDisplay({
      ...row,
      task_cards: [
        {
          ...row.task_cards[0],
          current: {
            ...row.task_cards[0]?.current,
            task_step: "utility_questionnaire",
          },
        },
      ],
    } as never);

    expect(display.title).toBe("Task Assignee");
  });
});
