import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { RaterDashboardResponse } from "../../api/workflows";
import { PersonalGoalsPanel } from "./PersonalGoalsPanel";

function buildGoalProgress(
  overrides: Partial<RaterDashboardResponse["personal_goal_progress"]> = {},
): RaterDashboardResponse["personal_goal_progress"] {
  return {
    roles: [
      {
        workflow_role: "A",
        label: "Anes-A",
        completed_case_count: 12,
        goal_case_count: 10,
        remaining_case_count: 0,
        goal_met: true,
        is_disabled: false,
      },
      {
        workflow_role: "B",
        label: "Anes-B",
        completed_case_count: 1,
        goal_case_count: 2,
        remaining_case_count: 1,
        goal_met: false,
        is_disabled: false,
      },
      {
        workflow_role: "C",
        label: "Anes-C",
        completed_case_count: 0,
        goal_case_count: 2,
        remaining_case_count: 2,
        goal_met: false,
        is_disabled: false,
      },
      {
        workflow_role: "D",
        label: "Anes-D",
        completed_case_count: 2,
        goal_case_count: 2,
        remaining_case_count: 0,
        goal_met: true,
        is_disabled: false,
      },
    ],
    total_completed_case_count: 15,
    total_goal_case_count: 20,
    total_remaining_case_count: 1,
    total_goal_met: false,
    ...overrides,
  };
}

describe("PersonalGoalsPanel", () => {

  it("renders enabled role and overall tiles with ratios and goal-met labels", () => {
    render(<PersonalGoalsPanel goalProgress={buildGoalProgress()} />);

    expect(screen.getByText("Personal Goal")).toBeInTheDocument();
    expect(screen.getByLabelText("Personal Goal help")).toBeInTheDocument();
    expect(screen.getByText("Anes-A")).toBeInTheDocument();
    expect(screen.getByText("Anes-B")).toBeInTheDocument();
    expect(screen.getByText("Anes-C")).toBeInTheDocument();
    expect(screen.getByText("Anes-D")).toBeInTheDocument();
    expect(screen.getByText("Overall")).toBeInTheDocument();

    expect(screen.getByText("12 / 10")).toBeInTheDocument();
    expect(screen.getByText("1 / 2")).toBeInTheDocument();
    expect(screen.getByText("0 / 2")).toBeInTheDocument();
    expect(screen.getByText("2 / 2")).toBeInTheDocument();
    expect(screen.getByText("15 / 20")).toBeInTheDocument();

    expect(screen.getAllByText("Goal Met")).toHaveLength(2);
    expect(screen.queryByText("No Goal")).not.toBeInTheDocument();
  });

  it("renders disabled role tiles with explicit disabled state and muted progress", () => {
    render(
      <PersonalGoalsPanel
        goalProgress={buildGoalProgress({
          roles: [
            {
              workflow_role: "A",
              label: "Anes-A",
              completed_case_count: 11,
              goal_case_count: 0,
              remaining_case_count: 0,
              goal_met: false,
              is_disabled: true,
            },
            ...buildGoalProgress().roles.slice(1),
          ],
          total_completed_case_count: 3,
          total_goal_case_count: 6,
          total_remaining_case_count: 3,
        })}
      />,
    );

    expect(screen.getByText("11 / No Goal")).toBeInTheDocument();
    expect(screen.getAllByText("No Goal")).toHaveLength(1);
    expect(screen.getByTestId("personal-goals-a")).toHaveClass("is-disabled");
    expect(screen.getByTestId("personal-goals-a-fill")).toHaveStyle({ width: "0%" });
    expect(screen.getAllByText("Goal Met")).toHaveLength(1);
  });

  it("renders the overall tile as disabled when all roles are disabled", () => {
    render(
      <PersonalGoalsPanel
        goalProgress={buildGoalProgress({
          roles: [
            {
              workflow_role: "A",
              label: "Anes-A",
              completed_case_count: 5,
              goal_case_count: 0,
              remaining_case_count: 0,
              goal_met: false,
              is_disabled: true,
            },
            {
              workflow_role: "B",
              label: "Anes-B",
              completed_case_count: 2,
              goal_case_count: 0,
              remaining_case_count: 0,
              goal_met: false,
              is_disabled: true,
            },
            {
              workflow_role: "C",
              label: "Anes-C",
              completed_case_count: 1,
              goal_case_count: 0,
              remaining_case_count: 0,
              goal_met: false,
              is_disabled: true,
            },
            {
              workflow_role: "D",
              label: "Anes-D",
              completed_case_count: 4,
              goal_case_count: 0,
              remaining_case_count: 0,
              goal_met: false,
              is_disabled: true,
            },
          ],
          total_completed_case_count: 0,
          total_goal_case_count: 0,
          total_remaining_case_count: 0,
          total_goal_met: false,
        })}
      />,
    );

    expect(screen.getByText("0 / No Goal")).toBeInTheDocument();
    expect(screen.getAllByText("No Goal")).toHaveLength(5);
    expect(screen.getByTestId("personal-goals-overall")).toHaveClass("is-disabled");
    expect(screen.getByTestId("personal-goals-overall-fill")).toHaveStyle({ width: "0%" });
    expect(screen.queryByText("Goal Met")).not.toBeInTheDocument();
  });
});
