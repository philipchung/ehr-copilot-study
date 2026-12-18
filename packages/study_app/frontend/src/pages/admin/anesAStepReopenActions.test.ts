import { describe, expect, it, vi } from "vitest";

import type { AdminWorkspaceCaseListItem } from "../../api/admin";
import {
  buildAnesAStepReopenTaskCardActions,
  type AnesAStepReopenActionTarget,
} from "./anesAStepReopenActions";

function buildCase(overrides: {
  assignee_user_id?: string | null;
  current_work_artifact_id?: string | null;
  mode?: "live" | "preview";
  status?: string | null;
  task_id?: string | null;
  task_step?: string | null;
  work_kind?: string;
} = {}) {
  return {
    case_display_name: "CASE001 · Example",
    case_id: "CASE001",
    task_cards: [
      {
        role: "A",
        current: {
          assignee_display_name: "Jordan Patel",
          assignee_user_id:
            overrides.assignee_user_id === undefined
              ? "user-1"
              : overrides.assignee_user_id,
          current_work_artifact_id:
            overrides.current_work_artifact_id === undefined
              ? "artifact-a"
              : overrides.current_work_artifact_id,
          status: overrides.status ?? "task_in_progress",
          task_id:
            overrides.task_id === undefined ? "task-a" : overrides.task_id,
          task_step: overrides.task_step ?? "utility_questionnaire",
          work_kind: overrides.work_kind ?? "standard",
        },
      },
    ],
  } as AdminWorkspaceCaseListItem;
}

function buildActions(args: {
  mode?: "live" | "preview";
  selectedCase?: AdminWorkspaceCaseListItem | null;
  onOpen?: (target: NonNullable<AnesAStepReopenActionTarget>) => void;
} = {}) {
  return buildAnesAStepReopenTaskCardActions({
    mode: args.mode ?? "live",
    onOpenAnesAStepReopen: args.onOpen ?? vi.fn(),
    selectedCase: "selectedCase" in args ? (args.selectedCase ?? null) : buildCase(),
  });
}

describe("buildAnesAStepReopenTaskCardActions", () => {
  it("offers reopen for active standard Anes-A workflow steps", () => {
    const onOpen = vi.fn();
    const actions = buildActions({ onOpen });

    expect(actions?.A?.[0]).toMatchObject({
      ariaLabel: "Reopen active Anes-A workflow step",
      label: "Reopen Step",
    });

    actions?.A?.[0]?.onSelect();
    expect(onOpen).toHaveBeenCalledWith({
      assigneeDisplayName: "Jordan Patel",
      caseDisplayName: "CASE001 · Example",
      caseId: "CASE001",
      currentStep: "utility_questionnaire",
      expectedTaskWorkArtifactId: "artifact-a",
      taskId: "task-a",
    });
  });

  it("hides reopen outside live mode or without a selected case", () => {
    expect(buildActions({ mode: "preview" })).toBeUndefined();
    expect(buildActions({ selectedCase: null })).toBeUndefined();
  });

  it("hides reopen for submitted, correction, missing, or non-reopenable states", () => {
    expect(
      buildActions({ selectedCase: buildCase({ status: "task_locked" }) }),
    ).toBeUndefined();
    expect(
      buildActions({ selectedCase: buildCase({ work_kind: "rater_correction" }) }),
    ).toBeUndefined();
    expect(
      buildActions({ selectedCase: buildCase({ task_id: null }) }),
    ).toBeUndefined();
    expect(
      buildActions({
        selectedCase: buildCase({ current_work_artifact_id: null }),
      }),
    ).toBeUndefined();
    expect(
      buildActions({ selectedCase: buildCase({ assignee_user_id: null }) }),
    ).toBeUndefined();
    expect(
      buildActions({
        selectedCase: buildCase({ task_step: "manual_chart_review" }),
      }),
    ).toBeUndefined();
  });
});
