import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { WorkflowActionProgressPanel } from "./WorkflowActionProgressPanel";

describe("WorkflowActionProgressPanel", () => {
  it("keeps routine submission check details collapsed until expanded", () => {
    const { container } = render(
      <WorkflowActionProgressPanel
        progress={{
          active: true,
          title: "Submit case",
          message: "Submitting workflow.",
          status: "running",
          steps: [
            {
              id: "sync",
              label: "Sync local work",
              status: "completed",
              detail: "Draft and timer events are current.",
            },
            {
              id: "submit",
              label: "Submit workflow",
              status: "running",
              description: "Sends the final workflow action.",
            },
          ],
          events: [
            {
              id: "event-1",
              createdAt: "2026-05-18T12:00:00.000Z",
              label: "Local work synced",
              message: "No local work remains.",
              status: "running",
              stepId: "sync",
            },
          ],
        }}
      />,
    );

    expect(screen.getByRole("region", { name: "Submit case" })).toBeInTheDocument();
    expect(screen.getByText("Submit case")).toBeInTheDocument();
    expect(screen.getByText("Submitting workflow.")).toBeInTheDocument();
    expect(screen.getAllByText("In progress")).toHaveLength(2);

    const details = container.querySelector(".workflow-action-progress-details");
    expect(details).not.toHaveAttribute("open");

    fireEvent.click(screen.getByText("Show submission check details"));
    expect(details).toHaveAttribute("open");

    const checklist = screen.getAllByRole("list")[0];
    expect(within(checklist).getByText("Sync local work")).toBeInTheDocument();
    expect(within(checklist).getByText("Done")).toBeInTheDocument();
    expect(within(checklist).getByText("Submit workflow")).toBeInTheDocument();
    expect(within(checklist).getByText("Sends the final workflow action.")).toBeInTheDocument();
    expect(screen.getByText("Event details")).toBeInTheDocument();
    expect(screen.getByText("Local work synced")).toBeInTheDocument();
    expect(screen.getByText("No local work remains.")).toBeInTheDocument();
  });

  it("renders idle empty state and reset action", () => {
    const onReset = vi.fn();
    render(
      <WorkflowActionProgressPanel
        progress={{
          active: false,
          title: "Workflow action progress",
          status: "idle",
          steps: [],
          events: [],
        }}
        onReset={onReset}
      />,
    );

    expect(screen.getByText("Not started")).toBeInTheDocument();
    expect(screen.getByText("No workflow action has started.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Reset" }));
    expect(onReset).toHaveBeenCalledTimes(1);
  });

  it("shows in progress when running progress has a running step", () => {
    render(
      <WorkflowActionProgressPanel
        progress={{
          active: true,
          title: "Submission checks",
          status: "running",
          steps: [
            { id: "sync", label: "Sync local work", status: "completed" },
            { id: "submit", label: "Submit workflow", status: "running" },
          ],
          events: [],
        }}
      />,
    );

    expect(screen.getAllByText("In progress")).toHaveLength(2);
  });

  it("shows ready when running progress has pending work but no running step", () => {
    render(
      <WorkflowActionProgressPanel
        progress={{
          active: true,
          title: "Submission checks",
          status: "running",
          steps: [
            { id: "sync", label: "Sync local work", status: "completed" },
            { id: "submit", label: "Submit workflow", status: "pending" },
          ],
          events: [],
        }}
      />,
    );

    expect(screen.getByText("Ready")).toBeInTheDocument();
    expect(screen.getByText("Pending")).toBeInTheDocument();
    expect(screen.queryByText("In progress")).not.toBeInTheDocument();
  });

  it("uses needs attention panel copy for failed progress", () => {
    render(
      <WorkflowActionProgressPanel
        progress={{
          active: true,
          title: "Complete workflow",
          message: "Completion request failed.",
          error: "Completion request failed.",
          status: "failed",
          steps: [{ id: "complete", label: "Complete workflow", status: "failed" }],
          events: [],
        }}
      />,
    );

    expect(screen.getByText("Needs attention")).toBeInTheDocument();
    expect(screen.getByText("Failed")).toBeInTheDocument();
    expect(screen.getByText("Completion request failed.")).toBeInTheDocument();
    expect(screen.getAllByText("Complete workflow")).toHaveLength(2);
  });

  it("shows completed for completed progress", () => {
    render(
      <WorkflowActionProgressPanel
        progress={{
          active: false,
          title: "Complete workflow",
          message: "Workflow completed.",
          status: "completed",
          steps: [{ id: "complete", label: "Complete workflow", status: "completed" }],
          events: [],
        }}
      />,
    );

    expect(screen.getByText("Completed")).toBeInTheDocument();
    expect(screen.getByText("Done")).toBeInTheDocument();
    expect(screen.getByText("Workflow completed.")).toBeInTheDocument();
  });

  it("automatically expands details when progress fails after starting collapsed", () => {
    const { container, rerender } = render(
      <WorkflowActionProgressPanel
        progress={{
          active: true,
          title: "Submission checks",
          message: "Checking submission.",
          status: "running",
          steps: [{ id: "draft-sync", label: "Draft synced", status: "running" }],
          events: [],
        }}
      />,
    );

    const details = container.querySelector(".workflow-action-progress-details");
    expect(details).not.toHaveAttribute("open");

    rerender(
      <WorkflowActionProgressPanel
        progress={{
          active: true,
          title: "Submission checks",
          message: "Draft sync did not complete.",
          error: "Draft sync did not complete.",
          status: "failed",
          steps: [{ id: "draft-sync", label: "Draft synced", status: "failed" }],
          events: [
            {
              id: "event-1",
              createdAt: "2026-05-18T12:00:00.000Z",
              label: "Draft sync needs retry",
              status: "failed",
              stepId: "draft-sync",
            },
          ],
        }}
      />,
    );

    expect(details).toHaveAttribute("open");
    expect(screen.getAllByRole("list")).toHaveLength(2);
    expect(screen.getByText("Draft synced")).toBeInTheDocument();
    expect(screen.getByText("Draft sync needs retry")).toBeInTheDocument();
  });
});
