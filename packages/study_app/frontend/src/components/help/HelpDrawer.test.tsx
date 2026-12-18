import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { HelpDrawer } from "./HelpDrawer";

function buildHref(props: {
  to: string;
  params?: Record<string, string>;
  search?: Record<string, string | undefined>;
}) {
  let href = props.to;
  for (const [key, value] of Object.entries(props.params ?? {})) {
    href = href.replace(`$${key}`, value);
  }
  const searchParams = new URLSearchParams();
  for (const [key, value] of Object.entries(props.search ?? {})) {
    if (value) {
      searchParams.set(key, value);
    }
  }
  const query = searchParams.toString();
  return query ? `${href}?${query}` : href;
}

function serializeLinkState(state: unknown) {
  if (typeof state === "function") {
    return JSON.stringify(state({}));
  }
  return state ? JSON.stringify(state) : undefined;
}

vi.mock("@tanstack/react-router", () => ({
  Link: (props: {
    to: string;
    params?: Record<string, string>;
    search?: Record<string, string | undefined>;
    state?: unknown;
    children: ReactNode;
    className?: string;
  }) => (
    <a
      href={buildHref(props)}
      className={props.className}
      data-state={serializeLinkState(props.state)}
    >
      {props.children}
    </a>
  ),
  useLocation: () => ({
    pathname: "/cases/CASE-1001",
    href: "/cases/CASE-1001?persona=rater",
    state: {},
  }),
}));

describe("HelpDrawer", () => {
  it("renders dashboard help content with a deep link into the tutorial", () => {
    render(
      <HelpDrawer
        open
        onToggle={() => undefined}
        surfaceId="dashboard"
        tutorialSectionId="dashboard"
        tutorialStepId="dashboard_overview"
      />,
    );

    expect(screen.getByLabelText("Task Dashboard Help")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open matching Tutorial section" })).toHaveAttribute(
      "href",
      "/tutorial/dashboard?step=dashboard_overview",
    );
    expect(screen.getByRole("link", { name: "Open matching Tutorial section" })).toHaveAttribute(
      "data-state",
      JSON.stringify({ tutorialReturnHref: "/cases/CASE-1001?persona=rater" }),
    );
    expect(screen.getByText("Dashboard Overview")).toBeInTheDocument();
    expect(screen.getByText("Pending and Completed Tasks")).toBeInTheDocument();
  });

  it("switches content when the active help surface changes", () => {
    const view = render(
      <HelpDrawer
        open
        onToggle={() => undefined}
        surfaceId="task.utility_questionnaire"
        tutorialSectionId="anes_b"
      />,
    );

    expect(screen.getByLabelText("Reviewer Utility Questionnaire Help")).toBeInTheDocument();
    expect(
      screen.getByText(
        "For each of the 15 chart review sections, compare ChatEHR Chart Review with Manual Chart Review. Rate ChatEHR utility as Helpful, Not Helpful, or Harmful.",
      ),
    ).toBeInTheDocument();

    view.rerender(
      <HelpDrawer
        open
        onToggle={() => undefined}
        surfaceId="task.efficiency_questionnaire"
        tutorialSectionId="anes_d"
      />,
    );

    expect(screen.getByLabelText("Efficiency Questionnaire Help")).toBeInTheDocument();
    expect(
      screen.getByText("Review the ChatEHR Chart Review and the submitted Anesthetic Plan."),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Evaluate clinical value section by section against the source content provided in the task."),
    ).not.toBeInTheDocument();
  });

  it("uses the current tutorial section to resolve reviewer help content", () => {
    render(
      <HelpDrawer
        open
        onToggle={() => undefined}
        surfaceId="task.plan"
        tutorialSectionId="anes_c"
      />,
    );

    expect(
      screen.getByText(
        "Review and compare the Manual Chart Review and ChatEHR Chart Review created by another clinician who took care of this patient.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "During any manual EHR review, ignore notes, labs, tests, and other data after the Anesthesia Case start. Use only information that would have been available to the anesthetist who completed the Manual Chart Review or generated the ChatEHR Chart Review.",
      ),
    ).toBeInTheDocument();
  });

  it("renders the manual chart review lead text and updated instructions", () => {
    render(
      <HelpDrawer
        open
        onToggle={() => undefined}
        surfaceId="anes_a.manual_chart_review"
        tutorialSectionId="anes_a"
        tutorialStepId="anes_a_manual_chart_review"
      />,
    );

    expect(
      screen.getByText(
        "This combined baseline workspace must be completed before ChatEHR Chart Review becomes available.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Enter synthesized notes in all 15 Manual Chart Review sections. Avoid direct copy/paste from the chart when possible; summarize clinically relevant information that affects perioperative risk assessment and anesthetic planning.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Use the bottom Anesthetic Plan drawer to draft the plan in parallel with the Manual Chart Review. The drawer can be opened or collapsed, resized from its top edge, and maximized or restored from the upper-right drawer control.",
      ),
    ).toBeInTheDocument();
  });
});
