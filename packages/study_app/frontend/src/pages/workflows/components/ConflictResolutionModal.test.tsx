import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { ConflictResolutionModal } from "./ConflictResolutionModal";

vi.mock("../../../components/common/Modal", () => ({
  Modal: (props: { title: string; children?: ReactNode }) => (
    <div aria-label={props.title} role="dialog">
      <h2>{props.title}</h2>
      {props.children}
    </div>
  ),
}));

describe("ConflictResolutionModal", () => {
  it("shows ChatEHR lookback differences between local and server drafts", () => {
    const onKeepMine = vi.fn();
    const onUseServer = vi.fn();

    render(
      <ConflictResolutionModal
        localDraft={{
          draftVersion: 2,
          baseFinalVersion: 1,
          planText: "Plan",
          formJson: {
            chat_ehr_chart_review: {
              raw_text: "Local raw",
              lookback: {
                option: "custom",
                custom_start_date: "2030-03-01",
                custom_end_date: "2030-03-05",
              },
              sections: [],
            },
            manual_chart_review: { sections: [] },
          },
          questionnaireJson: {},
        }}
        serverDraft={{
          draftVersion: 2,
          baseFinalVersion: 1,
          planText: "",
          formJson: {
            chat_ehr_chart_review: {
              raw_text: "Server raw",
              lookback: {
                option: "1_year",
                custom_start_date: "",
                custom_end_date: "",
              },
              sections: [],
            },
            manual_chart_review: { sections: [] },
          },
          questionnaireJson: {},
        }}
        onKeepMine={onKeepMine}
        onUseServer={onUseServer}
      />,
    );

    expect(screen.getByText("ChatEHR Time Lookback Period")).toBeInTheDocument();
    expect(screen.getByText("Custom: 2030-03-01 to 2030-03-05")).toBeInTheDocument();
    expect(screen.getByText("1 year")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Version context: local draft v2 / final v1; server draft v2 / final v1.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Reason" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Local only" })).toBeInTheDocument();
    expect(screen.getAllByRole("cell", { name: "Changed in both" }).length).toBeGreaterThan(0);
    expect(
      screen.getByText("Default: keep local copy for active edits made in this browser."),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Keep local copy" }));
    expect(onKeepMine).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Use server version" }));
    expect(onUseServer).toHaveBeenCalledTimes(1);
  });

  it("labels server-only differences", () => {
    render(
      <ConflictResolutionModal
        localDraft={{
          draftVersion: 2,
          baseFinalVersion: 1,
          planText: "",
          formJson: { manual_chart_review: { sections: [] } },
          questionnaireJson: {},
        }}
        serverDraft={{
          draftVersion: 3,
          baseFinalVersion: 1,
          planText: "Server-only plan",
          formJson: { manual_chart_review: { sections: [] } },
          questionnaireJson: {},
        }}
        onKeepMine={vi.fn()}
        onUseServer={vi.fn()}
      />,
    );

    expect(screen.getByRole("rowheader", { name: "Anesthetic Plan" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Server only" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Server-only plan" })).toBeInTheDocument();
  });
});
