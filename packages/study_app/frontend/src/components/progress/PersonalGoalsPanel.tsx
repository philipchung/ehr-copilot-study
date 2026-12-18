import type { RaterDashboardResponse } from "../../api/workflows";
import { ProgressPanelCard } from "./ProgressPanelCard";

function cappedPercentage(completed: number, goal: number) {
  if (goal <= 0) {
    return 0;
  }
  return Math.min((completed / goal) * 100, 100);
}

function GoalProgressTile(props: {
  title: string;
  completed: number;
  goal: number;
  goalMet: boolean;
  isDisabled: boolean;
  testId: string;
}) {
  const ratio = props.isDisabled ? `${props.completed} / No Goal` : `${props.completed} / ${props.goal}`;
  return (
    <article
      className={`personal-goals-tile${props.isDisabled ? " is-disabled" : ""}`}
      data-testid={props.testId}
    >
      <div className="personal-goals-tile-header">
        <span className="personal-goals-tile-label">{props.title}</span>
        <strong className="personal-goals-tile-ratio">{ratio}</strong>
      </div>
      <div className="personal-goals-track-shell">
        <div
          className={`personal-goals-track${props.isDisabled ? " is-disabled" : ""}`}
          aria-hidden="true"
        >
          <span
            className={`personal-goals-track-fill${props.isDisabled ? " is-disabled" : ""}`}
            data-testid={`${props.testId}-fill`}
            style={{ width: `${cappedPercentage(props.completed, props.goal)}%` }}
          />
          {props.isDisabled ? (
            <span className="personal-goals-track-label">No Goal</span>
          ) : props.goalMet ? (
            <span className="personal-goals-track-label">Goal Met</span>
          ) : null}
        </div>
      </div>
    </article>
  );
}

export function PersonalGoalsPanel(props: {
  goalProgress: RaterDashboardResponse["personal_goal_progress"];
}) {
  return (
    <ProgressPanelCard
      title="Personal Goal"
      titleHelp="Number of cases in each Role vs. Personal Target across the entire study."
      className="page-card-fill personal-goals-panel"
    >
      <div className="personal-goals-grid">
        {props.goalProgress.roles.map((roleProgress) => (
          <GoalProgressTile
            key={roleProgress.workflow_role}
            title={roleProgress.label}
            completed={roleProgress.completed_case_count}
            goal={roleProgress.goal_case_count}
            goalMet={roleProgress.goal_met}
            isDisabled={roleProgress.is_disabled}
            testId={`personal-goals-${roleProgress.workflow_role.toLowerCase()}`}
          />
        ))}
        <GoalProgressTile
          title="Overall"
          completed={props.goalProgress.total_completed_case_count}
          goal={props.goalProgress.total_goal_case_count}
          goalMet={props.goalProgress.total_goal_met}
          isDisabled={props.goalProgress.total_goal_case_count === 0}
          testId="personal-goals-overall"
        />
      </div>
    </ProgressPanelCard>
  );
}
