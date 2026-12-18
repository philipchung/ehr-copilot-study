import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { WorkflowStatusPanel } from "./WorkflowStatusPanel";

describe("WorkflowStatusPanel", () => {
  const steps = [
    {
      can_edit: true,
      can_view: true,
      is_complete: false,
      is_current: true,
      key: "manual_chart_review",
      label: "Manual Chart Review & Plan",
      workflow_step_id: "workflow-step-1",
      workstream_id: "workflow",
    },
    {
      can_edit: false,
      can_view: true,
      is_complete: false,
      is_current: false,
      key: "utility_questionnaire",
      label: "Utility Questionnaire",
      workflow_step_id: "workflow-step-2",
      workstream_id: "workflow",
    },
  ];

  it("renders the roadmap in full mode", () => {
    render(
      <WorkflowStatusPanel
        steps={steps}
        activeStep="manual_chart_review"
        variant="full"
      />,
    );

    expect(screen.getByLabelText("Workflow progress")).toBeInTheDocument();
    expect(screen.getByTestId("workflow-step-manual_chart_review")).toBeInTheDocument();
    expect(screen.getByTestId("workflow-step-utility_questionnaire")).toBeInTheDocument();
  });

  it("renders only the active step label in compact mode", () => {
    render(
      <WorkflowStatusPanel
        steps={steps}
        activeStep="manual_chart_review"
        variant="compact"
      />,
    );

    expect(screen.getByTestId("workflow-status-panel-compact")).toBeInTheDocument();
    expect(screen.getByText("Manual Chart Review & Plan")).toBeInTheDocument();
    expect(screen.queryByLabelText("Workflow progress")).not.toBeInTheDocument();
    expect(screen.queryByText("Utility Questionnaire")).not.toBeInTheDocument();
  });
});
